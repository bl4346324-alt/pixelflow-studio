"""生成 PixelFlow Studio 跨平台高分辨率源图标，并通过 `tauri icon` 导出全套桌面与 Android 图标。"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC_TAURI = ROOT / "frontend" / "src-tauri"
ICON_SRC_DIR = ROOT / "scripts" / "assets"
BASE_SIZE = 1024
SUPERSAMPLE = 2048


def _render_foreground(size: int = SUPERSAMPLE) -> Image.Image:
    """绘制超采样抗锯齿的光圈棱镜前景图形（透明底，适配 Android 自适应图标安全区）。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cx = cy = size / 2.0

    # 背景柔和光晕（青蓝 -> 靛蓝）
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (size * 0.42)
    glow_alpha = np.clip(1.0 - dist, 0.0, 1.0) ** 2.2
    glow = np.zeros((size, size, 4), dtype=np.uint8)
    glow[..., 0] = 56
    glow[..., 1] = 189
    glow[..., 2] = 248
    glow[..., 3] = (glow_alpha * 72).astype(np.uint8)
    img = Image.alpha_composite(img, Image.fromarray(glow, mode="RGBA"))

    draw = ImageDraw.Draw(img, "RGBA")

    # 外圆光环（多段品牌撞色弧：晴空蓝、紫罗兰、琥珀橙、青绿）
    ring_r = size * 0.295
    ring_w = int(size * 0.036)
    bbox = [cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r]
    segments = [
        (215, 315, (56, 189, 248, 255)),   # Sky blue
        (322, 42, (139, 92, 246, 255)),    # Violet
        (49, 138, (251, 146, 60, 255)),    # Kodak Amber
        (145, 208, (52, 211, 153, 255)),   # Emerald
    ]
    for start, end, color in segments:
        draw.arc(bbox, start=start, end=end, fill=color, width=ring_w)

    # 6 片精密镜头光圈叶片
    blade_outer = size * 0.23
    blade_inner = size * 0.105
    for idx in range(6):
        a0 = math.radians(idx * 60 - 90)
        a1 = math.radians(idx * 60 - 30)
        a2 = math.radians(idx * 60 - 65)
        p0 = (cx + math.cos(a0) * blade_outer, cy + math.sin(a0) * blade_outer)
        p1 = (cx + math.cos(a1) * blade_outer * 0.92, cy + math.sin(a1) * blade_outer * 0.92)
        p2 = (cx + math.cos(a2) * blade_inner * 1.18, cy + math.sin(a2) * blade_inner * 1.18)
        p3 = (cx + math.cos(a0) * blade_inner, cy + math.sin(a0) * blade_inner)
        shade = 226 + (idx % 2) * 20
        tint = (240, 248, 255, 235) if idx % 2 == 0 else (186, 230, 253, 225)
        if idx == 4:
            tint = (253, 186, 116, 235)
        draw.polygon([p0, p1, p2, p3], fill=tint, outline=(shade, 245, 255, 255))

    # 中心宝石高光圆点
    core_r = size * 0.056
    draw.ellipse(
        [cx - core_r, cy - core_r, cx + core_r, cy + core_r],
        fill=(15, 23, 42, 255),
        outline=(125, 211, 252, 255),
        width=max(4, int(size * 0.012)),
    )
    dot_r = size * 0.022
    draw.ellipse(
        [cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r],
        fill=(56, 189, 248, 255),
    )

    return img.resize((BASE_SIZE, BASE_SIZE), Image.Resampling.LANCZOS)


def _render_desktop_base(fg: Image.Image) -> Image.Image:
    """绘制桌面端 1024x1024 圆角深空背景 + 光圈前景图标。"""
    canvas = Image.new("RGBA", (BASE_SIZE, BASE_SIZE), (0, 0, 0, 0))
    yy, xx = np.mgrid[0:BASE_SIZE, 0:BASE_SIZE].astype(np.float32) / BASE_SIZE
    bg = np.zeros((BASE_SIZE, BASE_SIZE, 4), dtype=np.uint8)
    # 渐变深空灰蓝 (#0f172a -> #1e1b4b)
    bg[..., 0] = np.clip(13 + yy * 20 + xx * 10, 0, 255).astype(np.uint8)
    bg[..., 1] = np.clip(21 + yy * 10 + (1.0 - xx) * 8, 0, 255).astype(np.uint8)
    bg[..., 2] = np.clip(42 + yy * 34 + xx * 16, 0, 255).astype(np.uint8)
    bg[..., 3] = 255

    mask = Image.new("L", (BASE_SIZE, BASE_SIZE), 0)
    mask_draw = ImageDraw.Draw(mask)
    pad = 44
    radius = 220
    mask_draw.rounded_rectangle([pad, pad, BASE_SIZE - pad, BASE_SIZE - pad], radius=radius, fill=255)

    bg_img = Image.fromarray(bg, mode="RGBA")
    bg_img.putalpha(mask)

    # 细腻内描边
    border = Image.new("RGBA", (BASE_SIZE, BASE_SIZE), (0, 0, 0, 0))
    border_draw = ImageDraw.Draw(border)
    border_draw.rounded_rectangle(
        [pad + 2, pad + 2, BASE_SIZE - pad - 2, BASE_SIZE - pad - 2],
        radius=radius - 2,
        outline=(148, 163, 184, 58),
        width=6,
    )
    canvas = Image.alpha_composite(canvas, bg_img)
    canvas = Image.alpha_composite(canvas, border)

    # 在圆角底座上叠加清晰前景（轻微放大到桌面视觉饱满度）
    fg_scaled = fg.resize((int(BASE_SIZE * 1.12), int(BASE_SIZE * 1.12)), Image.Resampling.LANCZOS)
    offset = (BASE_SIZE - fg_scaled.width) // 2
    canvas.alpha_composite(fg_scaled, dest=(offset, offset))
    return canvas


def _render_android_bg() -> Image.Image:
    """Android Adaptive Icon 纯正满幅渐变背景（不可带圆角透明边）。"""
    yy, xx = np.mgrid[0:BASE_SIZE, 0:BASE_SIZE].astype(np.float32) / BASE_SIZE
    bg = np.zeros((BASE_SIZE, BASE_SIZE, 4), dtype=np.uint8)
    bg[..., 0] = np.clip(14 + yy * 18 + xx * 8, 0, 255).astype(np.uint8)
    bg[..., 1] = np.clip(22 + yy * 10 + (1.0 - xx) * 6, 0, 255).astype(np.uint8)
    bg[..., 2] = np.clip(44 + yy * 32 + xx * 14, 0, 255).astype(np.uint8)
    bg[..., 3] = 255
    return Image.fromarray(bg, mode="RGBA")


def _superellipse_mask(size: int, box_size: int, exponent: float = 4.6) -> Image.Image:
    """生成符合 macOS Big Sur+ 视觉规范的超椭圆蒙版（824/1024 标准 Dock 比例）。"""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    half = box_size / 2.0
    cx = cy = size / 2.0
    nx = np.abs(xx - cx) / half
    ny = np.abs(yy - cy) / half
    dist = np.power(np.power(nx, exponent) + np.power(ny, exponent), 1.0 / exponent)
    # 约 1.8px 超平滑抗锯齿过渡
    edge_px = 1.8 / half
    alpha = np.clip((1.0 - dist) / edge_px + 0.5, 0.0, 1.0)
    return Image.fromarray((alpha * 255.0).astype(np.uint8), mode="L")


def _detect_lens_geometry(arr_rgb: np.ndarray) -> tuple[float, float, float]:
    """探测光学光圈中心与外环半径，确保桌面与 Android 前景精确居中。"""
    h, w, _ = arr_rgb.shape
    luma = 0.2126 * arr_rgb[..., 0] + 0.7152 * arr_rgb[..., 1] + 0.0722 * arr_rgb[..., 2]
    mid_y, mid_x = h // 2, w // 2
    xs = np.where(luma[mid_y, :] > 60.0)[0]
    ys = np.where(luma[:, mid_x] > 60.0)[0]
    if xs.size >= 2 and ys.size >= 2:
        cx = float(xs[0] + xs[-1]) / 2.0
        cy = float(ys[0] + ys[-1]) / 2.0
        rx = float(xs[-1] - xs[0]) / 2.0
        ry = float(ys[-1] - ys[0]) / 2.0
        if abs(cx - w / 2.0) <= 64.0 and abs(cy - h / 2.0) <= 64.0 and 200.0 <= max(rx, ry) <= w * 0.45:
            return cx, cy, max(rx, ry)
    return w / 2.0, h / 2.0, w * 0.32


def _center_source_artwork(src: Image.Image, cx: float, cy: float) -> Image.Image:
    """将源图按光学圆心对齐到 1024x1024 正中心，避免上下偏移。"""
    work = src.convert("RGBA").resize((BASE_SIZE, BASE_SIZE), Image.Resampling.LANCZOS)
    dx = int(round(BASE_SIZE / 2.0 - cx * (BASE_SIZE / max(1, src.width))))
    dy = int(round(BASE_SIZE / 2.0 - cy * (BASE_SIZE / max(1, src.height))))
    arr = np.asarray(work, dtype=np.uint8)
    yy, xx = np.mgrid[0:BASE_SIZE, 0:BASE_SIZE]
    sy = np.clip(yy - dy, 0, BASE_SIZE - 1)
    sx = np.clip(xx - dx, 0, BASE_SIZE - 1)
    return Image.fromarray(arr[sy, sx], mode="RGBA")


def _build_from_source(source_path: Path) -> tuple[Image.Image, Image.Image, Image.Image]:
    """从高精源图标生成 macOS 超椭圆桌面图标、Android 自适应前景与无缝暗色背景。"""
    src_raw = Image.open(source_path).convert("RGB")
    arr_rgb = np.asarray(src_raw, dtype=np.float32)
    cx, cy, radius = _detect_lens_geometry(arr_rgb)
    centered = _center_source_artwork(src_raw, cx, cy)
    centered_arr = np.asarray(centered, dtype=np.float32)

    # 1) 桌面端 1024x1024：824x824 Apple 标准超椭圆蒙版 + 细腻玻璃高光描边 + 柔和落地投影
    box_size = 824
    mask = _superellipse_mask(BASE_SIZE, box_size=box_size, exponent=4.6)

    tile = Image.new("RGBA", (BASE_SIZE, BASE_SIZE), (0, 0, 0, 0))
    tile.paste(centered, (0, 0), mask)

    # 微妙内缘玻璃高光描边（仅边缘 2px 内圈，提升深色桌面与 Dock 边界层次）
    inner_mask = _superellipse_mask(BASE_SIZE, box_size=box_size - 4, exponent=4.6)
    rim_alpha = np.clip(
        np.asarray(mask, dtype=np.float32) - np.asarray(inner_mask, dtype=np.float32),
        0.0,
        255.0,
    )
    rim = np.zeros((BASE_SIZE, BASE_SIZE, 4), dtype=np.uint8)
    rim[..., 0] = 196
    rim[..., 1] = 220
    rim[..., 2] = 255
    rim[..., 3] = np.clip(rim_alpha * 0.24, 0.0, 255.0).astype(np.uint8)

    shadow = Image.new("RGBA", (BASE_SIZE, BASE_SIZE), (0, 0, 0, 0))
    shadow_alpha = (np.asarray(mask, dtype=np.float32) * 0.34).astype(np.uint8)
    shadow_layer = Image.new("RGBA", (BASE_SIZE, BASE_SIZE), (4, 8, 20, 0))
    shadow_layer.putalpha(Image.fromarray(shadow_alpha, mode="L"))
    shadow.paste(shadow_layer, (0, 12))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=16))

    desktop_icon = Image.alpha_composite(shadow, tile)
    desktop_icon = Image.alpha_composite(desktop_icon, Image.fromarray(rim, mode="RGBA"))

    # 2) Android Adaptive Foreground：紧贴金属玻璃外圈边缘柔和羽化，杜绝暗色外环接缝
    yy, xx = np.mgrid[0:BASE_SIZE, 0:BASE_SIZE].astype(np.float32)
    dist = np.sqrt((xx - BASE_SIZE / 2.0) ** 2 + (yy - BASE_SIZE / 2.0) ** 2)
    scaled_r = radius * (BASE_SIZE / max(1, src_raw.width))
    r_inner = scaled_r - 2.0
    r_outer = scaled_r + 12.0
    t = np.clip((dist - r_inner) / max(1.0, r_outer - r_inner), 0.0, 1.0)
    fg_alpha = 1.0 - (t * t * (3.0 - 2.0 * t))
    fg_arr = centered_arr.copy()
    fg_arr[..., 3] = np.clip(fg_alpha * 255.0, 0.0, 255.0)
    android_fg = Image.fromarray(fg_arr.astype(np.uint8), mode="RGBA")

    # 3) Android Adaptive Background：与源图中心暗调和四角蓝光完全一致的平滑渐变底图
    tl = arr_rgb[0:64, 0:64].mean(axis=(0, 1))
    br = arr_rgb[-64:, -64:].mean(axis=(0, 1))
    nx = xx / float(BASE_SIZE - 1)
    ny = yy / float(BASE_SIZE - 1)
    tl_glow = np.exp(-((nx ** 2 + ny ** 2) * 3.8))[..., None]
    br_glow = np.exp(-(((1.0 - nx) ** 2 + (1.0 - ny) ** 2) * 3.8))[..., None]
    base_rgb = np.array([5.0, 9.0, 20.0], dtype=np.float32).reshape(1, 1, 3)
    bg_rgb = np.clip(base_rgb + tl_glow * (tl - base_rgb) + br_glow * (br - base_rgb), 0.0, 255.0)
    bg_rgba = np.dstack([bg_rgb.astype(np.uint8), np.full((BASE_SIZE, BASE_SIZE, 1), 255, dtype=np.uint8)])
    android_bg = Image.fromarray(bg_rgba, mode="RGBA")

    return desktop_icon, android_fg, android_bg


def main() -> int:
    ICON_SRC_DIR.mkdir(parents=True, exist_ok=True)
    source_path = ICON_SRC_DIR / "app-icon-source.png"
    if source_path.is_file():
        desktop_icon, fg, android_bg = _build_from_source(source_path)
        fg_scale = 88
    else:
        fg = _render_foreground()
        desktop_icon = _render_desktop_base(fg)
        android_bg = _render_android_bg()
        fg_scale = 82

    default_path = ICON_SRC_DIR / "app-icon.png"
    fg_path = ICON_SRC_DIR / "app-icon-fg.png"
    bg_path = ICON_SRC_DIR / "app-icon-bg.png"
    manifest_path = ICON_SRC_DIR / "app-icon-manifest.json"
    web_icon_path = ROOT / "frontend" / "public" / "icon.png"

    desktop_icon.save(default_path, format="PNG")
    fg.save(fg_path, format="PNG")
    android_bg.save(bg_path, format="PNG")
    web_icon_path.parent.mkdir(parents=True, exist_ok=True)
    tight_crop = (100, 100, BASE_SIZE - 100, BASE_SIZE - 100) if source_path.is_file() else (44, 44, BASE_SIZE - 44, BASE_SIZE - 44)
    desktop_icon.crop(tight_crop).resize((256, 256), Image.Resampling.LANCZOS).save(web_icon_path, format="PNG")

    manifest = {
        "default": "app-icon.png",
        "bg_color": "#060b18",
        "android_fg": "app-icon-fg.png",
        "android_bg": "app-icon-bg.png",
        "android_fg_scale": fg_scale,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    icons_dir = SRC_TAURI / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)

    cmd = ["pnpm", "exec", "tauri", "icon", str(manifest_path), "-o", str(icons_dir)]
    print(f"Running: {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(ROOT / "frontend"), check=True)
    print(f"Icons generated under {icons_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
