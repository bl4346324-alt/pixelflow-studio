"""SigLIP2 ONNX 离线双模态编码器：支持中英文零样本场景匹配 (FR-102) 与离线自然语言搜图 (FR-404)。"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from app.core import get_models_dir

if TYPE_CHECKING:
    import onnxruntime as ort
    from tokenizers import Tokenizer

DEFAULT_SIGLIP_DIR = "siglip2-base"


class SigLIP2Engine:
    """线程安全的 SigLIP2 INT8 ONNX 图像与多语言文本编码引擎。"""

    def __init__(self, model_dir: Path | None = None) -> None:
        self.model_dir = model_dir or (get_models_dir() / DEFAULT_SIGLIP_DIR)
        self.vision_path = self.model_dir / "vision_model_int8.onnx"
        self.text_path = self.model_dir / "text_model_int8.onnx"
        self.tokenizer_path = self.model_dir / "tokenizer.json"

        self._lock = threading.Lock()
        self._vision_sess: ort.InferenceSession | None = None
        self._text_sess: ort.InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None
        self._text_cache: dict[str, np.ndarray] = {}

    @property
    def is_available(self) -> bool:
        return (
            self.vision_path.is_file()
            and self.text_path.is_file()
            and self.tokenizer_path.is_file()
        )

    def _ensure_vision(self) -> ort.InferenceSession:
        if self._vision_sess is None:
            if not self.vision_path.is_file():
                raise FileNotFoundError(f"Vision ONNX model missing: {self.vision_path}")
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._vision_sess = ort.InferenceSession(
                str(self.vision_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
        return self._vision_sess

    def _ensure_text(self) -> tuple[ort.InferenceSession, Tokenizer]:
        if self._text_sess is None or self._tokenizer is None:
            if not self.text_path.is_file() or not self.tokenizer_path.is_file():
                raise FileNotFoundError(f"Text ONNX model or tokenizer missing in {self.model_dir}")
            import onnxruntime as ort
            from tokenizers import Tokenizer

            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._text_sess = ort.InferenceSession(
                str(self.text_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._tokenizer = Tokenizer.from_file(str(self.tokenizer_path))
        return self._text_sess, self._tokenizer

    @staticmethod
    def _l2_normalize(vecs: np.ndarray) -> np.ndarray:
        norms = np.linalg.norm(vecs, axis=-1, keepdims=True)
        return (vecs / np.maximum(norms, 1e-8)).astype(np.float32)

    @staticmethod
    def _preprocess_rgb(rgb: np.ndarray, size: int = 224) -> np.ndarray:
        resized = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_AREA)
        # SigLIP2 预处理: rescale 1/255, mean=0.5, std=0.5 -> [-1, 1]
        arr = resized.astype(np.float32) * (1.0 / 127.5) - 1.0
        chw = np.transpose(arr, (2, 0, 1))
        return np.ascontiguousarray(chw[None, ...], dtype=np.float32)

    def encode_image_rgb(self, rgb: np.ndarray) -> np.ndarray:
        """编码单张 `uint8 RGB` 图像，返回 L2 归一化的 1D `float32` 向量 (768 维)。"""
        pixel_values = self._preprocess_rgb(rgb)
        with self._lock:
            sess = self._ensure_vision()
            input_name = sess.get_inputs()[0].name
            pooler = sess.run(["pooler_output"], {input_name: pixel_values})[0]
        return self._l2_normalize(pooler)[0]

    def encode_texts(self, texts: list[str]) -> np.ndarray:
        """批量编码多语言文本（支持中文/英文），返回 L2 归一化 `(N, D)` `float32` 矩阵。"""
        if not texts:
            return np.zeros((0, 768), dtype=np.float32)

        with self._lock:
            sess, tok = self._ensure_text()
            missing = [t for t in texts if t not in self._text_cache]
            if missing:
                encodings = tok.encode_batch(missing)
                input_ids = np.array([e.ids for e in encodings], dtype=np.int64)
                outputs = sess.run(["pooler_output"], {"input_ids": input_ids})[0]
                normed = self._l2_normalize(outputs)
                for text_str, vec in zip(missing, normed):
                    self._text_cache[text_str] = vec

            return np.stack([self._text_cache[t] for t in texts], axis=0).astype(np.float32)

    def get_prompt_matrix(self, category_prompts: list[tuple[str, list[str]]]) -> tuple[list[str], np.ndarray]:
        """将分类及其提示词列表编码并缓存为每个分类的代表向量矩阵。"""
        cat_names: list[str] = []
        cat_vecs: list[np.ndarray] = []
        all_prompts: list[str] = []
        slices: list[tuple[int, int]] = []

        cursor = 0
        for name, prompts in category_prompts:
            valid = [p.strip() for p in prompts if p.strip()]
            if not valid:
                valid = [name]
            cat_names.append(name)
            all_prompts.extend(valid)
            slices.append((cursor, cursor + len(valid)))
            cursor += len(valid)

        prompt_embs = self.encode_texts(all_prompts)
        for start, end in slices:
            # 同一分类的多条提示词均值融合后重新 L2 归一化
            mean_vec = np.mean(prompt_embs[start:end], axis=0, keepdims=True)
            cat_vecs.append(self._l2_normalize(mean_vec)[0])

        return cat_names, np.stack(cat_vecs, axis=0).astype(np.float32)

    @staticmethod
    def fingerprint_categories(category_prompts: list[tuple[str, list[str]]]) -> str:
        raw = json.dumps(category_prompts, ensure_ascii=False)
        return hashlib.md5(raw.encode("utf-8")).hexdigest()
