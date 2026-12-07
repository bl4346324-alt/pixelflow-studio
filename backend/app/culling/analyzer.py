"""AI 废片初筛质量分析器 (FR-201 / FR-203)：主体锐度检测（防浅景深误杀）与曝光健康度诊断。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np


@dataclass
class PhotoQualityMetrics:
    sharpness_score: float
    exposure_status: str  # "normal" | "overexposed" | "underexposed"
    eye_status: str       # Phase 1 默认 "unknown"，Phase 2 接入眼部开闭模型
    reject_reasons: list[str]
    cull_score: float
    exposure_health: float
    face_area_ratio: float


def _score_roi_sharpness_raw(gray_f32: np.ndarray) -> float:
    """融合二阶 Laplacian 方差与低权重 Tenengrad 梯度评估局部细节锐度（防柔和渐变/高对比模糊边缘高估）。"""
    if gray_f32.size < 16 or gray_f32.shape[0] < 4 or gray_f32.shape[1] < 4:
        return 0.0
    lap = cv2.Laplacian(gray_f32, cv2.CV_32F, ksize=3)
    lap_var = float(np.var(lap))
    gx = cv2.Sobel(gray_f32, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_f32, cv2.CV_32F, 0, 1, ksize=3)
    tenengrad = float(np.mean(gx * gx + gy * gy))
    return 0.85 * lap_var + 0.15 * (tenengrad / 24.0)


def _compute_sharpness_score(gray_f32: np.ndarray, faces: list[dict[str, Any]] | None) -> float:
    h, w = gray_f32.shape
    raw_metric = 0.0

    if faces:
        primary = faces[0]
        bbox = primary.get("bbox_norm")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            bx, by, bw, bh = [float(v) for v in bbox]
            x1 = max(0, int(round(bx * w)))
            y1 = max(0, int(round(by * h)))
            x2 = min(w, int(round((bx + bw) * w)))
            y2 = min(h, int(round((by + bh) * h)))
            if (x2 - x1) >= 12 and (y2 - y1) >= 12:
                face_roi = gray_f32[y1:y2, x1:x2]
                fh = face_roi.shape[0]
                eye_y1 = int(fh * 0.14)
                eye_y2 = max(eye_y1 + 4, int(fh * 0.60))
                eye_band = face_roi[eye_y1:eye_y2, :]
                full_m = _score_roi_sharpness_raw(face_roi)
                eye_m = _score_roi_sharpness_raw(eye_band) if eye_band.size >= 16 else full_m
                raw_metric = 0.60 * eye_m + 0.40 * full_m

    if raw_metric <= 0.0:
        # 无人脸时切分 4×4 网格，取最清晰的 Top 25%（4 块）均值，避免大光圈虚化背景被误杀
        if h >= 32 and w >= 32:
            block_scores: list[float] = []
            row_edges = np.linspace(0, h, 5, dtype=int)
            col_edges = np.linspace(0, w, 5, dtype=int)
            for r in range(4):
                for c in range(4):
                    tile = gray_f32[row_edges[r] : row_edges[r + 1], col_edges[c] : col_edges[c + 1]]
                    block_scores.append(_score_roi_sharpness_raw(tile))
            block_scores.sort(reverse=True)
            top_k = max(1, len(block_scores) // 4)
            raw_metric = float(np.mean(block_scores[:top_k]))
        else:
            raw_metric = _score_roi_sharpness_raw(gray_f32)

    score = 100.0 * raw_metric / (raw_metric + 75.0) if raw_metric > 0.0 else 0.0
    return round(float(np.clip(score, 0.0, 100.0)), 2)


def _compute_exposure_metrics(
    rgb: np.ndarray,
    faces: list[dict[str, Any]] | None,
) -> tuple[str, float, float]:
    h, w = rgb.shape[:2]
    scale = min(1.0, 320.0 / float(max(h, w)))
    small = (
        cv2.resize(rgb, (max(16, int(round(w * scale))), max(16, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
        if scale < 1.0
        else rgb
    )
    arr = small.astype(np.float32) / 255.0
    luma = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]

    mean_luma = float(np.mean(luma))
    highlight_clip = float(np.mean(luma > 0.96))
    shadow_clip = float(np.mean(luma < 0.04))

    face_luma: float | None = None
    face_area = 0.0
    if faces:
        primary = faces[0]
        face_area = float(primary.get("area_ratio") or 0.0)
        bbox = primary.get("bbox_norm")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            sh, sw = luma.shape
            bx, by, bw, bh = [float(v) for v in bbox]
            x1 = max(0, int(bx * sw))
            y1 = max(0, int(by * sh))
            x2 = min(sw, int((bx + bw) * sw))
            y2 = min(sh, int((by + bh) * sh))
            if x2 > x1 and y2 > y1:
                face_luma = float(np.mean(luma[y1:y2, x1:x2]))

    overexposed = (face_luma is not None and face_luma > 0.90) or highlight_clip > 0.25 or mean_luma > 0.92
    underexposed = (face_luma is not None and face_luma < 0.15) or shadow_clip > 0.35 or mean_luma < 0.10

    if overexposed and not underexposed:
        exp_status = "overexposed"
    elif underexposed and not overexposed:
        exp_status = "underexposed"
    elif overexposed and underexposed:
        exp_status = "overexposed" if highlight_clip >= shadow_clip else "underexposed"
    else:
        exp_status = "normal"

    # 曝光健康度 0..100：目标中心亮度 ~0.50，受极值死白/死黑率扣分
    target_luma = face_luma if face_luma is not None else mean_luma
    luma_penalty = abs(target_luma - 0.50) * 115.0
    clip_penalty = (highlight_clip + shadow_clip) * 120.0
    health = float(np.clip(100.0 - luma_penalty - clip_penalty, 0.0, 100.0))
    return exp_status, round(health, 2), round(face_area, 4)


def analyze_photo_quality(
    rgb: np.ndarray,
    faces: list[dict[str, Any]] | None = None,
    *,
    blur_threshold: float = 25.0,
    skip_artistic_grading: bool = False,
    eye_detector: Any | None = None,
    detect_eyes: bool = True,
) -> PhotoQualityMetrics:
    """对单张解码图执行 CPU 轻量锐度 + 闭眼检测 + 曝光健康度综合评估 (< 120ms)。"""
    if skip_artistic_grading or rgb.size == 0:
        return PhotoQualityMetrics(
            sharpness_score=0.0,
            exposure_status="normal",
            eye_status="unknown",
            reject_reasons=[],
            cull_score=0.0,
            exposure_health=100.0,
            face_area_ratio=0.0,
        )

    h, w = rgb.shape[:2]
    scale = min(1.0, 960.0 / float(max(h, w)))
    work = (
        cv2.resize(rgb, (max(16, int(round(w * scale))), max(16, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
        if scale < 1.0
        else rgb
    )
    gray = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY).astype(np.float32)

    sharpness = _compute_sharpness_score(gray, faces)
    exp_status, exp_health, face_area = _compute_exposure_metrics(rgb, faces)

    eye_status = "unknown"
    if detect_eyes and faces:
        from .eye_detector import get_eye_detector

        det = eye_detector if eye_detector is not None else get_eye_detector()
        eye_res = det.detect_face_eyes(rgb, faces)
        eye_status = eye_res.eye_status

    reasons: list[str] = []
    if sharpness < blur_threshold:
        reasons.append("blur")
    if eye_status == "closed":
        reasons.append("eyes_closed")
    if exp_status in {"overexposed", "underexposed"}:
        reasons.append(exp_status)

    if eye_status == "open":
        eye_score = 100.0
    elif eye_status == "closed":
        eye_score = 10.0
    else:
        eye_score = 75.0

    # 构图人脸占比得分：适中构图 (5%~35%) 最高，无人脸给予中性分 60
    if face_area <= 0.0:
        face_comp = 60.0
    elif face_area >= 0.04 and face_area <= 0.40:
        face_comp = 100.0
    else:
        face_comp = float(np.clip(55.0 + min(face_area, 0.5) * 90.0, 50.0, 90.0))

    cull_score = 0.45 * sharpness + 0.30 * eye_score + 0.15 * exp_health + 0.10 * face_comp
    return PhotoQualityMetrics(
        sharpness_score=sharpness,
        exposure_status=exp_status,
        eye_status=eye_status,
        reject_reasons=reasons,
        cull_score=round(float(np.clip(cull_score, 0.0, 100.0)), 2),
        exposure_health=exp_health,
        face_area_ratio=face_area,
    )
