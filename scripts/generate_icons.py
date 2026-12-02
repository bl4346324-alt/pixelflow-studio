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


def main() -> int:
    ICON_SRC_DIR.mkdir(parents=True, exist_ok=True)
    fg = _render_foreground()
    desktop_icon = _render_desktop_base(fg)
    android_bg = _render_android_bg()

    default_path = ICON_SRC_DIR / "app-icon.png"
    fg_path = ICON_SRC_DIR / "app-icon-fg.png"
    bg_path = ICON_SRC_DIR / "app-icon-bg.png"
    manifest_path = ICON_SRC_DIR / "app-icon-manifest.json"

    desktop_icon.save(default_path, format="PNG")
    fg.save(fg_path, format="PNG")
    android_bg.save(bg_path, format="PNG")

    manifest = {
        "default": "app-icon.png",
        "bg_color": "#0f172a",
        "android_fg": "app-icon-fg.png",
        "android_bg": "app-icon-bg.png",
        "android_fg_scale": 82,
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
