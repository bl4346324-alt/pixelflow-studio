"""人像闭眼检测引擎 (FR-202)：基于 PINTO0309/OCEC 轻量级 ONNX (<2MB) 与 YuNet 关键点门控。"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Sequence

import cv2
import numpy as np

from app.core.paths import get_models_dir

if TYPE_CHECKING:
    import onnxruntime as ort

logger = logging.getLogger(__name__)

OCEC_FILENAME = "ocec_c.onnx"
EYE_INPUT_HEIGHT = 24
EYE_INPUT_WIDTH = 40
MIN_FACE_AREA_RATIO = 0.015  # FR-202 防误杀门控：仅检查占比 >= 1.5% 的主人物
EYE_VERTICAL_OFFSETS = (0.0, 0.015, 0.020)  # 实拍兜底：消除微笑/眉眼褶皱引起的轻微上移偏差


@dataclass(frozen=True)
class EyeStateResult:
    """单张照片的眼部开闭判定结果。"""

    eye_status: Literal["open", "closed", "unknown"]
    eye_probs: tuple[float, float] | None = None  # (right_eye_open_prob, left_eye_open_prob)
    skip_reason: str | None = None


def _crop_eye_patch(
    rgb: np.ndarray,
    cx: float,
    cy: float,
    crop_w: int,
    crop_h: int,
    roll_deg: float,
) -> np.ndarray | None:
    """围绕眼中心裁剪标准矩形区域；若人脸倾斜超过 8° 则先做局部仿射拉平。"""
    h, w = rgb.shape[:2]
    if crop_w < 8 or crop_h < 6 or h < 16 or w < 16:
        return None

    if abs(roll_deg) > 8.0:
        mat = cv2.getRotationMatrix2D((cx, cy), roll_deg, 1.0)
        mat[0, 2] += crop_w * 0.5 - cx
        mat[1, 2] += crop_h * 0.5 - cy
        patch = cv2.warpAffine(
            rgb,
            mat,
            (crop_w, crop_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        return patch if patch.size > 0 else None

    half_w = crop_w * 0.5
    half_h = crop_h * 0.5
    x1 = max(0, int(round(cx - half_w)))
    y1 = max(0, int(round(cy - half_h)))
    x2 = min(w, int(round(cx + half_w)))
    y2 = min(h, int(round(cy + half_h)))
    if (x2 - x1) < 6 or (y2 - y1) < 4:
        return None
    return rgb[y1:y2, x1:x2]


def _preprocess_eye_patches(rgb_patches: Sequence[np.ndarray]) -> np.ndarray:
    """将若干 RGB 眼部切片批量转为 OCEC 所需的 [N, 3, 24, 40] float32 NCHW 张量。"""
    tensors: list[np.ndarray] = []
    for patch in rgb_patches:
        ph, pw = patch.shape[:2]
        interp = cv2.INTER_AREA if (pw > EYE_INPUT_WIDTH or ph > EYE_INPUT_HEIGHT) else cv2.INTER_LINEAR
        resized = cv2.resize(patch, (EYE_INPUT_WIDTH, EYE_INPUT_HEIGHT), interpolation=interp)
        arr = resized.astype(np.float32) / 255.0
        tensors.append(np.transpose(arr, (2, 0, 1)))
    return np.ascontiguousarray(np.stack(tensors, axis=0), dtype=np.float32)


class EyeStateDetector:
    """PINTO0309 OCEC 轻量眼部开闭二分类 ONNX 推理封装（CPU < 1ms/eye）。"""

    def __init__(
        self,
        model_path: Path | None = None,
        *,
        closed_threshold: float = 0.42,
    ) -> None:
        self.model_path = Path(model_path) if model_path is not None else (get_models_dir() / OCEC_FILENAME)
        self.closed_threshold = float(closed_threshold)
        self._lock = threading.Lock()
        self._session: ort.InferenceSession | None = None
        self._input_name: str = "images"

    @property
    def is_available(self) -> bool:
        return self.model_path.is_file() and self.model_path.stat().st_size > 10_000

    def _ensure_session(self) -> ort.InferenceSession | None:
        if self._session is not None:
            return self._session
        if not self.is_available:
            return None
        with self._lock:
            if self._session is not None:
                return self._session
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = 2
            sess = ort.InferenceSession(
                str(self.model_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._input_name = sess.get_inputs()[0].name
            self._session = sess
            return sess

    def predict_eye_patches(self, rgb_patches: Sequence[np.ndarray]) -> list[float]:
        """对一批 RGB 眼部切片返回睁眼概率 list[prob_open] (0.0=闭眼 .. 1.0=睁眼)。"""
        if not rgb_patches:
            return []
        sess = self._ensure_session()
        if sess is None:
            return []
        batch = _preprocess_eye_patches(rgb_patches)
        outputs = sess.run(None, {self._input_name: batch})[0]
        probs = np.asarray(outputs, dtype=np.float32).reshape(-1)
        return [float(np.clip(p, 0.0, 1.0)) for p in probs]

    def detect_face_eyes(
        self,
        rgb: np.ndarray,
        faces: list[dict[str, Any]] | None,
    ) -> EyeStateResult:
        """
        基于主人物的 YuNet 人脸框与 5 关键点判定睁眼 / 闭眼状态。

        触发防误杀门控：
        - 主人物 `area_ratio < 1.5%` 或无关键点：跳过，返回 `"unknown"`
        - 眼间距过小（< 14px）或大角度侧脸（鼻尖明显偏出双眼跨度）：跳过，返回 `"unknown"`
        """
        if rgb.size == 0 or not faces:
            return EyeStateResult(eye_status="unknown", skip_reason="no_face")
        if not self.is_available:
            return EyeStateResult(eye_status="unknown", skip_reason="model_missing")

        primary = faces[0]
        area_ratio = float(primary.get("area_ratio") or 0.0)
        if area_ratio < MIN_FACE_AREA_RATIO:
            return EyeStateResult(eye_status="unknown", skip_reason="face_too_small")

        bbox = primary.get("bbox_norm")
        landmarks = primary.get("landmarks_norm")
        if (
            not isinstance(bbox, (list, tuple))
            or len(bbox) != 4
            or not isinstance(landmarks, (list, tuple))
            or len(landmarks) < 3
        ):
            return EyeStateResult(eye_status="unknown", skip_reason="landmarks_missing")

        re_pt, le_pt, nose_pt = landmarks[0], landmarks[1], landmarks[2]
        if len(re_pt) < 2 or len(le_pt) < 2 or len(nose_pt) < 2:
            return EyeStateResult(eye_status="unknown", skip_reason="landmarks_invalid")

        bbox_w = float(bbox[2])
        re_x, re_y = float(re_pt[0]), float(re_pt[1])
        le_x, le_y = float(le_pt[0]), float(le_pt[1])
        nose_x, nose_y = float(nose_pt[0]), float(nose_pt[1])

        eye_dx_norm = le_x - re_x
        eye_dy_norm = le_y - re_y
        eye_span_norm = math.hypot(eye_dx_norm, eye_dy_norm)
        if eye_span_norm < 0.015 or (bbox_w > 0 and eye_span_norm < 0.14 * bbox_w):
            return EyeStateResult(eye_status="unknown", skip_reason="profile_or_tiny")

        # 大角度侧脸门控：鼻尖横向偏离双眼中心超过 0.55 倍眼距（即偏出眼睛连线），或鼻尖明显高于双眼中心时视作侧脸跳过
        mid_eye_x = (re_x + le_x) * 0.5
        mid_eye_y = (re_y + le_y) * 0.5
        hx_span = max(abs(eye_dx_norm), eye_span_norm * 0.5, 1e-4)
        nose_asym = abs(nose_x - mid_eye_x) / hx_span
        if nose_asym > 0.55 or nose_y < (mid_eye_y - 0.15 * eye_span_norm):
            return EyeStateResult(eye_status="unknown", skip_reason="steep_profile")

        img_h, img_w = rgb.shape[:2]
        re_px = (re_x * img_w, re_y * img_h)
        le_px = (le_x * img_w, le_y * img_h)
        dx_px = le_px[0] - re_px[0]
        dy_px = le_px[1] - re_px[1]
        eye_span_px = math.hypot(dx_px, dy_px)
        if eye_span_px < 14.0:
            return EyeStateResult(eye_status="unknown", skip_reason="eye_span_too_small")

        roll_deg = math.degrees(math.atan2(dy_px, dx_px))
        # OCEC 训练集均为紧密包裹睑裂与睫毛的眼框（约 40:24 -> 0.36:0.18）
        crop_w = max(20, int(round(0.36 * eye_span_px)))
        crop_h = max(12, int(round(0.18 * eye_span_px)))

        patches: list[np.ndarray] = []
        # 将右眼与左眼按多组微偏对齐切片一次性送入 ONNX 批推理 (<1ms)，兼顾正常睁眼与微笑压眼皮场景
        ux = dx_px / max(eye_span_px, 1e-4)
        uy = dy_px / max(eye_span_px, 1e-4)
        # 垂直向下法线（图像 Y 轴向下）：若脸部朝向常规，(nx, ny) 指向下脸颊
        nx, ny = -uy, ux
        if ny < 0:
            nx, ny = -nx, -ny

        for dy_ratio in EYE_VERTICAL_OFFSETS:
            shift_px = dy_ratio * eye_span_px
            re_patch = _crop_eye_patch(
                rgb, re_px[0] + nx * shift_px, re_px[1] + ny * shift_px, crop_w, crop_h, roll_deg
            )
            le_patch = _crop_eye_patch(
                rgb, le_px[0] + nx * shift_px, le_px[1] + ny * shift_px, crop_w, crop_h, roll_deg
            )
            if re_patch is not None and le_patch is not None:
                patches.extend((re_patch, le_patch))

        if not patches:
            return EyeStateResult(eye_status="unknown", skip_reason="crop_out_of_bounds")

        probs = self.predict_eye_patches(patches)
        if len(probs) != len(patches) or len(probs) < 2:
            return EyeStateResult(eye_status="unknown", skip_reason="inference_unavailable")

        p_right = max(probs[0::2])
        p_left = max(probs[1::2])
        mean_prob = (p_right + p_left) * 0.5
        max_prob = max(p_right, p_left)

        # 闭眼判定：双目平均睁眼概率低且无任意一只眼明确睁开，或两眼最大概率也低于 0.36
        is_closed = (mean_prob < self.closed_threshold and max_prob < 0.62) or (max_prob < 0.36)
        status: Literal["open", "closed"] = "closed" if is_closed else "open"
        return EyeStateResult(eye_status=status, eye_probs=(round(p_right, 4), round(p_left, 4)))


_DEFAULT_LOCK = threading.Lock()
_DEFAULT_DETECTOR: EyeStateDetector | None = None


def get_eye_detector() -> EyeStateDetector:
    """获取进程级共享的轻量眼部开闭检测器实例。"""
    global _DEFAULT_DETECTOR
    if _DEFAULT_DETECTOR is not None:
        return _DEFAULT_DETECTOR
    with _DEFAULT_LOCK:
        if _DEFAULT_DETECTOR is None:
            _DEFAULT_DETECTOR = EyeStateDetector()
        return _DEFAULT_DETECTOR
