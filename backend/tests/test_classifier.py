"""Task B3 离线 AI 视觉分类 (YuNet + SigLIP2 ONNX) 与中文自然语言搜图测试。"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

from app.classifier import OfflineSceneClassifier
from app.core import init_workspace
from app.watcher import IngestionPipeline


def _make_sunset_scene(w: int = 640, h: int = 480) -> np.ndarray:
    img = np.zeros((h, w, 3), dtype=np.uint8)
    for y in range(h):
        if y < int(h * 0.58):
            r = min(255, int(60 + (y / (h * 0.58)) * 185))
            g = min(255, int(80 + (y / (h * 0.58)) * 110))
            b = max(40, int(210 - (y / (h * 0.58)) * 120))
            img[y, :] = (r, g, b)
        else:
            img[y, :] = (22, 78, 155)
    cv2.circle(img, (w // 2, int(h * 0.52)), 44, (255, 225, 130), -1)
    return img


def _make_ui_screenshot(w: int = 640, h: int = 480) -> np.ndarray:
    shot = np.full((h, w, 3), 246, dtype=np.uint8)
    cv2.rectangle(shot, (0, 0), (w, 48), (44, 48, 56), -1)
    cv2.putText(shot, "PixelFlow Settings  14:30", (20, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (240, 240, 240), 2)
    cv2.rectangle(shot, (28, 84), (360, 148), (212, 234, 255), -1)
    cv2.putText(shot, "Chat message: Meeting at 3 PM", (42, 124), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 35, 45), 1)
    cv2.rectangle(shot, (220, 180), (600, 244), (168, 232, 148), -1)
    cv2.putText(shot, "Confirmed! Exporting document PDF", (236, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (20, 40, 20), 1)
    return shot


def test_offline_classifier_models_ready_and_under_100ms() -> None:
    clf = OfflineSceneClassifier()
    assert clf.status["ready"] is True, f"Offline models not ready: {clf.status}"

    cfg_sunset = _make_sunset_scene()
    from app.core import build_default_config

    cfg = build_default_config()
    # 预热一次加载 ONNX Session 与分类文本提示词缓存
    _ = clf.classify_rgb(cfg_sunset, cfg, has_camera_exif=True)

    t0 = time.perf_counter()
    out_sunset = clf.classify_rgb(cfg_sunset, cfg, has_camera_exif=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert elapsed_ms < 100.0, f"Classification latency exceeded 100ms NFR: {elapsed_ms:.1f}ms"
    assert out_sunset.category == "自然风光"
    assert out_sunset.confidence >= 0.45
    assert out_sunset.embedding is not None and len(out_sunset.embedding) == 768 * 4

    # 截图识别
    shot = _make_ui_screenshot()
    out_shot = clf.classify_rgb(shot, cfg, has_camera_exif=False)
    assert out_shot.category == "截图与文档"
    assert out_shot.confidence >= 0.45

    # 低相关性纯噪点与纯色图，低于阈值 0.45 自动进入 待确认
    noise = np.full((240, 240, 3), 128, dtype=np.uint8)
    out_noise = clf.classify_rgb(noise, cfg, has_camera_exif=True)
    assert out_noise.category == cfg.pending_folder
    assert out_noise.confidence < cfg.confidence_threshold

    rand_noise = np.random.default_rng(7).integers(0, 255, (240, 240, 3), dtype=np.uint8)
    out_rand = clf.classify_rgb(rand_noise, cfg, has_camera_exif=True)
    assert out_rand.category == cfg.pending_folder


def test_offline_chinese_natural_language_search_end_to_end(tmp_path: Path) -> None:
    from PIL import Image

    paths, cfg, db = init_workspace(tmp_path / "SearchAlbum")
    clf = OfflineSceneClassifier()
    pipeline = IngestionPipeline(paths, db, config=cfg, classifier=clf)

    sunset_path = paths.inbox_mobile_dir / "sunset.jpg"
    Image.fromarray(_make_sunset_scene(), mode="RGB").save(sunset_path, format="JPEG")

    shot_path = paths.inbox_mobile_dir / "chat_ui.png"
    Image.fromarray(_make_ui_screenshot(), mode="RGB").save(shot_path, format="PNG")

    res_sunset = pipeline.ingest_file(sunset_path)
    res_shot = pipeline.ingest_file(shot_path)
    assert res_sunset["photo"]["category"] == "自然风光"
    assert res_shot["photo"]["category"] == "截图与文档"

    # FR-404 中文语义检索
    hits_sunset = clf.search_photos(db, "大海日落风景", top_k=5, include_hidden=True, min_similarity=-1.0)
    assert len(hits_sunset) == 2
    assert hits_sunset[0].photo["id"] == res_sunset["photo"]["id"]
    assert hits_sunset[0].score > hits_sunset[1].score

    hits_shot = clf.search_photos(db, "手机聊天截图界面", top_k=5, include_hidden=True, min_similarity=-1.0)
    assert len(hits_shot) == 2
    assert hits_shot[0].photo["id"] == res_shot["photo"]["id"]
    assert hits_shot[0].score > hits_shot[1].score


def test_pet_category_blocks_yunet_false_face_shortcut() -> None:
    from types import SimpleNamespace

    from app.core import build_default_config

    class _FakePetFaceDetector:
        is_available = True

        def detect_rgb(self, rgb: np.ndarray, *, score_threshold: float = 0.65):
            return [SimpleNamespace(area_ratio=0.08, confidence=0.82, to_dict=lambda: {"x": 10, "y": 10, "w": 60, "h": 60})]

    class _FakeAnimalClipEngine:
        is_available = True

        def encode_image_rgb(self, rgb: np.ndarray) -> np.ndarray:
            vec = np.zeros(4, dtype=np.float32)
            vec[0] = 1.0
            return vec

        def get_prompt_matrix(self, category_prompts: list[tuple[str, list[str]]]):
            names = [name for name, _ in category_prompts]
            mat = np.zeros((len(names), 4), dtype=np.float32)
            for idx, name in enumerate(names):
                if name in {"__animal__", "宠物"}:
                    mat[idx, 0] = 0.90
                elif name in {"__human__", "人像"}:
                    mat[idx, 0] = 0.15
                else:
                    mat[idx, 0] = 0.05
            return names, mat

    cfg = build_default_config()
    clf = OfflineSceneClassifier(
        face_detector=_FakePetFaceDetector(),  # type: ignore[arg-type]
        clip_engine=_FakeAnimalClipEngine(),  # type: ignore[arg-type]
    )
    out = clf.classify_rgb(np.zeros((120, 120, 3), dtype=np.uint8), cfg, has_camera_exif=True)
    assert out.category == "宠物"
    assert out.confidence >= cfg.confidence_threshold
    assert out.faces == []
