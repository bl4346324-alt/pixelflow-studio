"""AI 动态算参引擎 (FR-202)：基于直方图分布、高光/阴影溢出、色温偏移与人脸掩码动态微调参数。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from .presets import get_preset_params
from .schema import GradingParams


@dataclass
class ImageDiagnostics:
    mean_luma: float
    p10_luma: float
    p90_luma: float
    highlight_clip_ratio: float
    shadow_clip_ratio: float
    temp_bias: float  # >0 表示偏暖偏黄，<0 表示偏冷偏蓝
    tint_bias: float  # >0 表示偏品红，<0 表示偏绿
    face_mean_luma: float | None
    has_faces: bool


def analyze_image_diagnostics(
    rgb: np.ndarray,
    faces: list[dict[str, Any]] | None = None,
) -> ImageDiagnostics:
    """快速下采样统计图像亮度直方图、溢出率、平均色温偏移与人脸区域亮度。"""
    h, w = rgb.shape[:2]
    scale = min(1.0, 320.0 / float(max(h, w)))
    if scale < 1.0:
        small = cv2.resize(
            rgb,
            (max(16, int(round(w * scale))), max(16, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        small = rgb

    arr = small.astype(np.float32) / 255.0
    luma = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]

    mean_luma = float(np.mean(luma))
    p10_luma = float(np.percentile(luma, 10))
    p90_luma = float(np.percentile(luma, 90))
    highlight_clip = float(np.mean(luma > 0.96))
    shadow_clip = float(np.mean(luma < 0.04))

    # 灰世界白平衡偏差估算（剔除过曝与死黑极值像素）
    valid_mask = (luma > 0.06) & (luma < 0.94)
    if np.any(valid_mask):
        mean_r = float(np.mean(arr[..., 0][valid_mask]))
        mean_g = float(np.mean(arr[..., 1][valid_mask]))
        mean_b = float(np.mean(arr[..., 2][valid_mask]))
    else:
        mean_r = float(np.mean(arr[..., 0]))
        mean_g = float(np.mean(arr[..., 1]))
        mean_b = float(np.mean(arr[..., 2]))

    temp_bias = (mean_r - mean_b) / max(mean_g, 0.05)
    tint_bias = ((mean_r + mean_b) * 0.5 - mean_g) / max(mean_g, 0.05)

    face_mean_luma: float | None = None
    sh, sw = luma.shape
    if faces:
        face_lumas: list[float] = []
        for f in faces:
            bbox = f.get("bbox_norm")
            if not bbox or len(bbox) != 4:
                continue
            bx, by, bw, bh = bbox
            x1 = max(0, int(bx * sw))
            y1 = max(0, int(by * sh))
            x2 = min(sw, int((bx + bw) * sw))
            y2 = min(sh, int((by + bh) * sh))
            if x2 > x1 and y2 > y1:
                face_lumas.append(float(np.mean(luma[y1:y2, x1:x2])))
        if face_lumas:
            face_mean_luma = float(np.mean(face_lumas))

    return ImageDiagnostics(
        mean_luma=mean_luma,
        p10_luma=p10_luma,
        p90_luma=p90_luma,
        highlight_clip_ratio=highlight_clip,
        shadow_clip_ratio=shadow_clip,
        temp_bias=temp_bias,
        tint_bias=tint_bias,
        face_mean_luma=face_mean_luma,
        has_faces=bool(faces),
    )


def compute_dynamic_grading_params(
    rgb: np.ndarray,
    *,
    preset_id: str,
    skip_artistic_grading: bool = False,
    faces: list[dict[str, Any]] | None = None,
) -> GradingParams:
    """
    基于预设基准与图像直方图/人脸掩码特征动态计算无损调色参数 `GradingParams`。
    """
    if skip_artistic_grading or preset_id == "screenshot_clean":
        return get_preset_params("screenshot_clean")

    params = get_preset_params(preset_id)
    diag = analyze_image_diagnostics(rgb, faces=faces)

    adjustments: dict[str, float] = {}
    notes: list[str] = []

    # 1. 动态曝光补偿（若存在人脸掩码，优先把人脸主体亮度校准到健康区间 0.50~0.62）
    target_luma = 0.56 if diag.face_mean_luma is not None else 0.46
    measured_luma = diag.face_mean_luma if diag.face_mean_luma is not None else diag.mean_luma
    ev_delta = float(np.clip((target_luma - measured_luma) * 1.4, -0.65, 0.75))

    # 若高光本身已经大量溢出，抑制正向曝光补偿避免过曝
    if diag.highlight_clip_ratio > 0.04 and ev_delta > 0:
        ev_delta *= 0.25
        notes.append(f"检测到高光溢出率 {diag.highlight_clip_ratio:.1%}，已限制提亮防止过曝")

    if abs(ev_delta) >= 0.05:
        params.exposure = float(np.clip(round(params.exposure + ev_delta, 3), -2.5, 2.5))
        adjustments["exposure_delta"] = round(ev_delta, 3)
        if diag.face_mean_luma is not None:
            notes.append(f"结合人脸掩码亮度({diag.face_mean_luma:.2f})自适应调整曝光 {ev_delta:+.2f} EV")
        else:
            notes.append(f"结合直方图均值({diag.mean_luma:.2f})自适应调整曝光 {ev_delta:+.2f} EV")

    # 2. 高光溢出抑制
    if diag.highlight_clip_ratio > 0.03 or diag.p90_luma > 0.88:
        hl_delta = -float(np.clip(diag.highlight_clip_ratio * 280.0 + max(0.0, diag.p90_luma - 0.85) * 120.0, 6.0, 38.0))
        params.highlights = float(np.clip(round(params.highlights + hl_delta, 1), -100.0, 100.0))
        adjustments["highlights_delta"] = round(hl_delta, 1)
        notes.append(f"高光压低 {hl_delta:+.1f} 保护亮部细节")

    # 3. 阴影死黑提亮
    if diag.shadow_clip_ratio > 0.05 or diag.p10_luma < 0.12:
        sh_delta = float(np.clip(diag.shadow_clip_ratio * 240.0 + max(0.0, 0.14 - diag.p10_luma) * 140.0, 5.0, 36.0))
        params.shadows = float(np.clip(round(params.shadows + sh_delta, 1), -100.0, 100.0))
        adjustments["shadows_delta"] = round(sh_delta, 1)
        notes.append(f"暗部提亮 {sh_delta:+.1f} 避免死黑")

    # 4. 极端偏色轻度自动白平衡拉回（保留预设本身的色温基调，不做过度纠正）
    if not params.is_grayscale and abs(diag.temp_bias) > 0.18:
        wb_corr = float(np.clip(-diag.temp_bias * 18.0, -12.0, 12.0))
        params.temperature = float(np.clip(round(params.temperature + wb_corr, 1), -50.0, 50.0))
        adjustments["temperature_delta"] = round(wb_corr, 1)
        notes.append(f"检测到画面色温偏移，微调色温 {wb_corr:+.1f}")

    # 5. 人脸肤色保护权重提升
    if diag.has_faces:
        boosted = max(params.skin_protection, 0.82)
        if boosted > params.skin_protection:
            adjustments["skin_protection_boost"] = round(boosted - params.skin_protection, 2)
            params.skin_protection = boosted
        notes.append(f"已启用人像肤色保护权重 ({params.skin_protection:.2f})")

    params.ai_adjustments = adjustments
    params.ai_notes = notes
    return params
