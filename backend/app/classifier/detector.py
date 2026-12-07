"""OpenCV YuNet 人脸前置检测器：服务 FR-102 极速人像判别与 FR-202 肤色掩码保护。"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.core import get_models_dir

YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"


@dataclass
class FaceDetection:
    bbox_norm: tuple[float, float, float, float]  # (x, y, w, h) in [0, 1]
    area_ratio: float
    confidence: float
    landmarks_norm: list[list[float]] | None = None  # [right_eye, left_eye, nose, right_mouth, left_mouth]

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "bbox_norm": list(self.bbox_norm),
            "area_ratio": round(self.area_ratio, 6),
            "confidence": round(self.confidence, 4),
        }
        if self.landmarks_norm is not None:
            payload["landmarks_norm"] = self.landmarks_norm
        return payload


class YuNetFaceDetector:
    """线程安全的 YuNet ONNX 人脸检测封装（通过缩小长边至 640px 保证 <15ms 极速检测）。"""

    def __init__(
        self,
        model_path: Path | None = None,
        *,
        score_threshold: float = 0.65,
        nms_threshold: float = 0.3,
        max_detect_dim: int = 640,
    ) -> None:
        self.model_path = model_path or (get_models_dir() / YUNET_FILENAME)
        self.score_threshold = score_threshold
        self.nms_threshold = nms_threshold
        self.max_detect_dim = max_detect_dim
        self._lock = threading.Lock()
        self._detector: cv2.FaceDetectorYN | None = None

    @property
    def is_available(self) -> bool:
        return self.model_path.is_file() and self.model_path.stat().st_size > 1024

    def _get_detector(self, width: int, height: int) -> cv2.FaceDetectorYN:
        if self._detector is None:
            if not self.is_available:
                raise FileNotFoundError(f"YuNet model missing: {self.model_path}")
            self._detector = cv2.FaceDetectorYN.create(
                str(self.model_path),
                "",
                (width, height),
                self.score_threshold,
                self.nms_threshold,
                5000,
            )
        else:
            self._detector.setInputSize((width, height))
        return self._detector

    def detect_rgb(self, rgb: np.ndarray, *, score_threshold: float | None = None) -> list[FaceDetection]:
        """输入 `RGB uint8` 图像，输出按面积降序排列的归一化人脸框列表。"""
        if not self.is_available or rgb.size == 0:
            return []

        h, w = rgb.shape[:2]
        scale = min(1.0, self.max_detect_dim / float(max(h, w)))
        if scale < 1.0:
            dw = max(32, int(round(w * scale)))
            dh = max(32, int(round(h * scale)))
            resized = cv2.resize(rgb, (dw, dh), interpolation=cv2.INTER_AREA)
        else:
            dw, dh = w, h
            resized = rgb

        bgr = cv2.cvtColor(resized, cv2.COLOR_RGB2BGR)
        with self._lock:
            det = self._get_detector(dw, dh)
            if score_threshold is not None:
                det.setScoreThreshold(score_threshold)
            else:
                det.setScoreThreshold(self.score_threshold)
            _, raw_faces = det.detect(bgr)

        if raw_faces is None or len(raw_faces) == 0:
            return []

        img_area = float(dw * dh)
        results: list[FaceDetection] = []
        for row in raw_faces:
            fx, fy, fw, fh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
            score = float(row[-1])
            if fw <= 0 or fh <= 0:
                continue
            area_ratio = max(0.0, min(1.0, (fw * fh) / img_area))
            bx = max(0.0, min(1.0, fx / dw))
            by = max(0.0, min(1.0, fy / dh))
            bw = max(0.0, min(1.0 - bx, fw / dw))
            bh = max(0.0, min(1.0 - by, fh / dh))
            landmarks: list[list[float]] | None = None
            if len(row) >= 14:
                landmarks = [
                    [
                        round(max(0.0, min(1.0, float(row[idx]) / dw)), 5),
                        round(max(0.0, min(1.0, float(row[idx + 1]) / dh)), 5),
                    ]
                    for idx in (4, 6, 8, 10, 12)
                ]
            results.append(
                FaceDetection(
                    bbox_norm=(bx, by, bw, bh),
                    area_ratio=area_ratio,
                    confidence=score,
                    landmarks_norm=landmarks,
                )
            )
        results.sort(key=lambda d: d.area_ratio, reverse=True)
        return results
