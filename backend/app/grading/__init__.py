"""智能调色渲染层：负责 AI 直方图动态算参、5 套调色方案管理及 OpenCV + 3D LUT 渲染。"""

from .auto_params import ImageDiagnostics, analyze_image_diagnostics, compute_dynamic_grading_params
from .engine_builtin import BuiltinGradingEngine
from .luts import apply_3d_lut_trilinear, ensure_builtin_luts, load_lut_cached, parse_cube_lut, write_cube_lut
from .presets import BUILTIN_PRESETS, SCREENSHOT_CLEAN_PRESET, get_preset_params, list_preset_cards
from .schema import (
    ColorBalanceParams,
    ColorBalanceZone,
    GradingParams,
    HSLChannel,
    HSLParams,
    PresetCard,
    RGBCurveParams,
)

__all__ = [
    "BUILTIN_PRESETS",
    "BuiltinGradingEngine",
    "ColorBalanceParams",
    "ColorBalanceZone",
    "GradingParams",
    "HSLChannel",
    "HSLParams",
    "ImageDiagnostics",
    "PresetCard",
    "RGBCurveParams",
    "SCREENSHOT_CLEAN_PRESET",
    "analyze_image_diagnostics",
    "apply_3d_lut_trilinear",
    "compute_dynamic_grading_params",
    "ensure_builtin_luts",
    "get_preset_params",
    "list_preset_cards",
    "load_lut_cached",
    "parse_cube_lut",
    "write_cube_lut",
]
