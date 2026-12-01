"""Task B4 调色协议、5 套预设与 .cube 3D LUT、AI 动态算参及性能测试。"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from app.grading import (
    BuiltinGradingEngine,
    compute_dynamic_grading_params,
    ensure_builtin_luts,
    list_preset_cards,
    parse_cube_lut,
)


def test_five_presets_and_cube_luts(tmp_path: Path) -> None:
    luts_dir = tmp_path / "luts"
    generated = ensure_builtin_luts(luts_dir)
    assert set(generated.keys()) == {
        "airy_japanese",
        "kodak_portra",
        "vivid_landscape",
        "black_gold",
        "bw_contrast",
    }
    for lut_id, path in generated.items():
        cube = parse_cube_lut(path)
        assert cube.shape == (33, 33, 33, 3), f"Invalid shape for {lut_id}"
        assert 0.0 <= float(cube.min()) and float(cube.max()) <= 1.0

    cards = list_preset_cards()
    assert len(cards) == 5


def test_ai_dynamic_grading_protects_dark_faces_and_blown_highlights() -> None:
    # 1. 人像偏暗场景：背景偏亮但人脸区域偏暗，AI 动态算参应提亮曝光并提升肤色保护权重
    portrait = np.full((400, 400, 3), 160, dtype=np.uint8)
    portrait[100:260, 120:280] = (55, 45, 40)  # 偏暗人脸框
    faces = [{"bbox_norm": [0.3, 0.25, 0.4, 0.4], "area_ratio": 0.16, "confidence": 0.95}]
    params = compute_dynamic_grading_params(portrait, preset_id="airy_japanese", faces=faces)
    assert params.ai_adjustments.get("exposure_delta", 0.0) > 0.0
    assert params.skin_protection >= 0.80
    assert len(params.ai_notes) >= 2

    # 2. 高光溢出风景：超过 10% 像素过曝 (>245)，应压低高光防止进一步过曝
    overexposed = np.full((300, 300, 3), 140, dtype=np.uint8)
    overexposed[:100, :] = 252
    params_hl = compute_dynamic_grading_params(overexposed, preset_id="vivid_landscape")
    assert params_hl.ai_adjustments.get("highlights_delta", 0.0) < 0.0

    # 3. 截图跳过艺术调色
    shot_params = compute_dynamic_grading_params(
        overexposed, preset_id="vivid_landscape", skip_artistic_grading=True
    )
    assert shot_params.skip_artistic_grading is True
    assert shot_params.lut_id is None


def test_builtin_engine_renders_distinct_looks_and_meets_nfr_speed(tmp_path: Path) -> None:
    engine = BuiltinGradingEngine(luts_dir=tmp_path / "luts")

    # 构造带色彩渐变与暗部细节的 1080P 测试图
    x = np.linspace(20, 230, 1920, dtype=np.uint8)
    row = np.stack([x, np.roll(x, 300), 255 - x], axis=-1)
    img_1080 = np.broadcast_to(row[None, :, :], (1080, 1920, 3)).copy()

    # 校验黑白预设确为纯灰度输出
    bw_params = compute_dynamic_grading_params(img_1080, preset_id="bw_contrast")
    bw_out = engine.render_rgb(img_1080, bw_params)
    assert np.allclose(bw_out[..., 0], bw_out[..., 1], atol=4)
    assert np.allclose(bw_out[..., 1], bw_out[..., 2], atol=4)

    # 校验 NFR 性能: 1080P < 500ms, 24MP < 1500ms
    vivid_params = compute_dynamic_grading_params(img_1080, preset_id="vivid_landscape")
    # 预热一次 LUT 烘焙缓存
    _ = engine.render_rgb(img_1080[:120, :160], vivid_params)

    t0 = time.perf_counter()
    p_dyn = compute_dynamic_grading_params(img_1080, preset_id="vivid_landscape")
    out_1080 = engine.render_rgb(img_1080, p_dyn)
    t1 = time.perf_counter()
    elapsed_1080_ms = (t1 - t0) * 1000.0
    assert out_1080.shape == (1080, 1920, 3)
    assert elapsed_1080_ms < 500.0, f"1080P render too slow: {elapsed_1080_ms:.1f}ms"

    img_24mp = np.broadcast_to(
        np.linspace(10, 240, 6000, dtype=np.uint8)[None, :, None], (4000, 6000, 3)
    ).copy()
    t2 = time.perf_counter()
    out_24mp = engine.render_rgb(img_24mp, vivid_params)
    t3 = time.perf_counter()
    elapsed_24mp_ms = (t3 - t2) * 1000.0
    assert out_24mp.shape == (4000, 6000, 3)
    assert elapsed_24mp_ms < 1500.0, f"24MP render too slow: {elapsed_24mp_ms:.1f}ms"

    # 校验直方图计算
    hist = engine.compute_rgb_histogram(out_1080)
    assert len(hist["r"]) == 256 and sum(hist["luma"]) == 1080 * 1920
