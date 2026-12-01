"""离线场景分类流水线 (FR-102) 与离线自然语言搜图检索服务 (FR-404)。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.core import AppConfig, Database
from app.watcher import ClassificationOutput

from .detector import YuNetFaceDetector
from .siglip_engine import SigLIP2Engine

logger = logging.getLogger(__name__)

_PORTRAIT_GUARD_PROMPTS: list[tuple[str, list[str]]] = [
    (
        "__human__",
        [
            "a portrait photo of a human person face, man, woman, child",
            "真人人脸照片，人物面部特写",
        ],
    ),
    (
        "__animal__",
        [
            "a photo of a dog, cat, pet, or animal",
            "宠物动物照片，小狗小猫动物特写",
        ],
    ),
]


@dataclass
class SearchHit:
    photo: dict[str, Any]
    score: float


class OfflineSceneClassifier:
    """
    结合 YuNet 人脸前置检测 + SigLIP2 ONNX 零样本图文匹配的两级离线分类器。

    - 若清晰人脸面积占比 >= `config.face_area_threshold`，直接判定为 `人像`（并附带人脸掩码供后续调色）。
    - 其余图像经 SigLIP2 提取特征向量，计算与 `config.yaml` 各分类提示词的余弦相似度，
      经温度缩放 Softmax 转化为 [0, 1] 置信度；低于 `config.confidence_threshold`（默认 0.45）归入 `待确认`。
    - 始终输出 768 维 L2 归一化特征向量 `embedding` 存入 SQLite 支撑离线搜图。
    """

    def __init__(
        self,
        *,
        face_detector: YuNetFaceDetector | None = None,
        clip_engine: SigLIP2Engine | None = None,
        logit_scale: float = 30.0,
    ) -> None:
        self.face_detector = face_detector or YuNetFaceDetector()
        self.clip_engine = clip_engine or SigLIP2Engine()
        self.logit_scale = logit_scale

    @property
    def status(self) -> dict[str, Any]:
        return {
            "yunet_available": self.face_detector.is_available,
            "clip_available": self.clip_engine.is_available,
            "ready": self.face_detector.is_available and self.clip_engine.is_available,
        }

    def classify_rgb(
        self,
        rgb: np.ndarray,
        config: AppConfig,
        *,
        has_camera_exif: bool = True,
    ) -> ClassificationOutput:
        t0 = time.perf_counter()
        # 1. YuNet 前置人脸检测
        faces = (
            self.face_detector.detect_rgb(rgb, score_threshold=config.face_score_threshold)
            if self.face_detector.is_available
            else []
        )
        face_dicts = [f.to_dict() for f in faces]

        # 2. 提取图像 CLIP 特征向量（即使直判人像也提取 embedding 供 FR-404 搜图）
        image_vec: np.ndarray | None = None
        emb_bytes: bytes | None = None
        if self.clip_engine.is_available:
            image_vec = self.clip_engine.encode_image_rgb(rgb)
            emb_bytes = image_vec.astype(np.float32).tobytes()

        # 2.5 动物/宠物防误判护栏：若用户未自定义宠物分类，过滤 YuNet 在猫狗脸上的误触发
        has_pet_category = any(
            ("宠" in c.name or "动物" in c.name or "pet" in c.name.lower() or "animal" in c.name.lower())
            for c in config.categories
        )
        is_animal_subject = False
        animal_sim = 0.0
        if image_vec is not None and not has_pet_category:
            _, guard_mat = self.clip_engine.get_prompt_matrix(_PORTRAIT_GUARD_PROMPTS)
            guard_sims = (guard_mat @ image_vec).astype(np.float32)
            human_sim = float(guard_sims[0])
            animal_sim = float(guard_sims[1])
            if animal_sim > human_sim + 0.015:
                is_animal_subject = True
                face_dicts = []

        # 3. 人脸面积阈值前置短路判定为“人像”
        portrait_rule = next((c for c in config.categories if c.name == "人像"), None)
        if portrait_rule is not None and faces and not is_animal_subject:
            max_face = faces[0]
            if max_face.area_ratio >= config.face_area_threshold and max_face.confidence >= config.face_score_threshold:
                conf = min(0.99, round(0.80 + max_face.confidence * 0.18, 4))
                logger.debug(
                    "Classifier YuNet hit 人像 (conf=%.3f, area=%.4f) in %.1fms",
                    conf,
                    max_face.area_ratio,
                    (time.perf_counter() - t0) * 1000.0,
                )
                return ClassificationOutput(
                    category=portrait_rule.name,
                    confidence=conf,
                    embedding=emb_bytes,
                    faces=face_dicts,
                )

        # 4. 零样本图文匹配
        if image_vec is None or not config.categories:
            return ClassificationOutput(
                category=config.pending_folder,
                confidence=0.0,
                embedding=emb_bytes,
                faces=face_dicts,
            )

        cat_prompts = [(c.name, c.prompts) for c in config.categories]
        cat_names, text_matrix = self.clip_engine.get_prompt_matrix(cat_prompts)

        raw_sims = (text_matrix @ image_vec).astype(np.float32)

        # 动物主体在无“宠物”分类时压制“人像”相似度，使其归入待确认而非误判人像
        if is_animal_subject and "人像" in cat_names:
            idx_portrait = cat_names.index("人像")
            if animal_sim > float(raw_sims[idx_portrait]):
                raw_sims[idx_portrait] -= (animal_sim - float(raw_sims[idx_portrait])) * 1.15

        # 结合相机 EXIF 先验：有相机 EXIF 的照片降低误判为截图的概率，无 EXIF 时微幅辅助截图先验
        if "截图与文档" in cat_names:
            idx_shot = cat_names.index("截图与文档")
            raw_sims[idx_shot] += -0.012 if has_camera_exif else 0.004

        max_raw_sim = float(np.max(raw_sims))
        logits = raw_sims * self.logit_scale
        exp_l = np.exp(logits - np.max(logits))
        probs = exp_l / np.sum(exp_l)

        best_idx = int(np.argmax(probs))
        best_cat = cat_names[best_idx]
        best_prob = float(probs[best_idx])

        # 若图像与所有预设语义毫无相关性（最大原始余弦相似度过低），强制压低置信度进待确认
        if max_raw_sim < 0.02:
            best_prob = min(best_prob, 0.25)

        final_cat = best_cat if best_prob >= config.confidence_threshold else config.pending_folder
        logger.debug(
            "Classifier SigLIP2 -> %s (prob=%.3f, raw=%.4f) in %.1fms",
            final_cat,
            best_prob,
            max_raw_sim,
            (time.perf_counter() - t0) * 1000.0,
        )
        return ClassificationOutput(
            category=final_cat,
            confidence=round(best_prob, 4),
            embedding=emb_bytes,
            faces=face_dicts,
        )

    def search_photos(
        self,
        db: Database,
        query: str,
        *,
        top_k: int = 24,
        include_hidden: bool = False,
        min_similarity: float = 0.0,
    ) -> list[SearchHit]:
        """FR-404 离线自然语言搜图：编码查询文本并与 SQLite 图像向量执行余弦相似度排序。"""
        clean_query = query.strip()
        if not clean_query or not self.clip_engine.is_available:
            return []

        query_vec = self.clip_engine.encode_texts([clean_query])[0]
        dim = query_vec.shape[0]
        rows = db.list_photo_embeddings(include_hidden=include_hidden)
        if not rows:
            return []

        valid_metas: list[dict[str, Any]] = []
        vecs: list[np.ndarray] = []
        for meta, blob in rows:
            arr = np.frombuffer(blob, dtype=np.float32)
            if arr.shape[0] != dim:
                continue
            valid_metas.append(meta)
            vecs.append(arr)

        if not vecs:
            return []

        mat = np.stack(vecs, axis=0)
        sims = (mat @ query_vec).astype(np.float32)
        order = np.argsort(-sims)

        hits: list[SearchHit] = []
        for idx in order[:top_k]:
            score = float(sims[idx])
            if score < min_similarity:
                continue
            hits.append(SearchHit(photo=valid_metas[idx], score=round(score, 4)))
        return hits
