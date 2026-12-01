"""标准 Adobe `.cube` 3D LUT 读取、生成与高速向量化三线性插值引擎。"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Callable

import numpy as np

from app.core import get_luts_dir


def parse_cube_lut(cube_path: Path) -> np.ndarray:
    """
    解析标准 `.cube` 3D LUT 文件，返回 shape `(N, N, N, 3)` float32 数组（RGB 顺序，值域 [0, 1]）。

    注意 Adobe `.cube` 规范中：Red 变化最快（内层），Green 次之，Blue 最慢（外层）。
    这里将输出重排为索引 `[r_idx, g_idx, b_idx, 3]` 便于直接以 RGB 坐标查表。
    """
    size: int | None = None
    domain_min = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    domain_max = np.array([1.0, 1.0, 1.0], dtype=np.float32)
    rows: list[list[float]] = []

    with cube_path.open("r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            upper = line.upper()
            if upper.startswith("TITLE"):
                continue
            if upper.startswith("DOMAIN_MIN"):
                parts = line.split()[1:4]
                domain_min = np.array([float(x) for x in parts], dtype=np.float32)
                continue
            if upper.startswith("DOMAIN_MAX"):
                parts = line.split()[1:4]
                domain_max = np.array([float(x) for x in parts], dtype=np.float32)
                continue
            if upper.startswith("LUT_3D_SIZE"):
                size = int(line.split()[1])
                continue
            parts = line.split()
            if len(parts) == 3:
                rows.append([float(parts[0]), float(parts[1]), float(parts[2])])

    if size is None:
        raise ValueError(f"Missing LUT_3D_SIZE in {cube_path}")
    expected = size * size * size
    if len(rows) != expected:
        raise ValueError(f"Expected {expected} LUT entries in {cube_path}, got {len(rows)}")

    arr = np.asarray(rows, dtype=np.float32)
    # 规范归一化到 [0, 1]
    span = np.maximum(domain_max - domain_min, 1e-6)
    arr = np.clip((arr - domain_min) / span, 0.0, 1.0)
    # CUBE 顺序是 B 外层 -> G 中层 -> R 内层；reshape(B, G, R, 3) 后 transpose(2, 1, 0, 3) -> [R, G, B, 3]
    lut_bgr_order = arr.reshape((size, size, size, 3))
    return np.ascontiguousarray(lut_bgr_order.transpose(2, 1, 0, 3))


def write_cube_lut(cube_path: Path, title: str, lut_rgb_grid: np.ndarray) -> Path:
    """将 `[R, G, B, 3]` 的 float32 3D LUT 写入标准 Adobe `.cube` 文件（兼容 OpenCV 与 Photoshop）。"""
    size = lut_rgb_grid.shape[0]
    if lut_rgb_grid.shape != (size, size, size, 3):
        raise ValueError(f"Invalid LUT grid shape: {lut_rgb_grid.shape}")

    cube_path.parent.mkdir(parents=True, exist_ok=True)
    # 写回 Adobe .cube 规范顺序：B 外层，G 中层，R 内层
    ordered = np.clip(lut_rgb_grid.transpose(2, 1, 0, 3), 0.0, 1.0).reshape(-1, 3)
    lines = [
        f'TITLE "{title}"',
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
        f"LUT_3D_SIZE {size}",
        "",
    ]
    lines.extend(f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in ordered)
    cube_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cube_path


def _generate_identity_grid(size: int = 33) -> np.ndarray:
    axis = np.linspace(0.0, 1.0, size, dtype=np.float32)
    r, g, b = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack([r, g, b], axis=-1)


def _luma(rgb: np.ndarray) -> np.ndarray:
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def _lut_airy_japanese(grid: np.ndarray) -> np.ndarray:
    """日系空气感：提亮阴影微青蓝、柔和降低高光反差、通透清淡肤色。"""
    y = _luma(grid)[..., None]
    out = grid.copy()
    # 柔和抬黑与高光压缩
    out = out * 0.90 + 0.055 * (1.0 - out)
    # 阴影注入微青蓝，高光保持清透微暖
    shadow_w = np.clip(1.0 - y * 1.8, 0.0, 1.0)
    highlight_w = np.clip((y - 0.55) * 1.8, 0.0, 1.0)
    out[..., 0] += -0.020 * shadow_w[..., 0] + 0.015 * highlight_w[..., 0]
    out[..., 1] += 0.012 * shadow_w[..., 0] + 0.008 * highlight_w[..., 0]
    out[..., 2] += 0.038 * shadow_w[..., 0] + 0.010 * highlight_w[..., 0]
    # 轻微降饱和以获得空气清透感
    y_new = _luma(out)[..., None]
    out = y_new + 0.88 * (out - y_new)
    return np.clip(out, 0.0, 1.0)


def _lut_kodak_portra(grid: np.ndarray) -> np.ndarray:
    """柯达胶片感 (Portra)：暖调奶油高光、柔和 S 曲线、温柔红橙肤色。"""
    y = _luma(grid)[..., None]
    out = grid.copy()
    # 柔和胶片肩部曲线
    out = np.power(np.clip(out, 0.0, 1.0), 0.96)
    out = out - 0.025 * np.sin(2.0 * np.pi * out)
    # 暖金高光 + 微青绿暗部（典型胶片特征）
    highlight_w = np.clip((y - 0.45) * 1.6, 0.0, 1.0)
    shadow_w = np.clip(1.0 - y * 2.2, 0.0, 1.0)
    out[..., 0] += 0.036 * highlight_w[..., 0] - 0.006 * shadow_w[..., 0]
    out[..., 1] += 0.018 * highlight_w[..., 0] + 0.010 * shadow_w[..., 0]
    out[..., 2] += -0.028 * highlight_w[..., 0] + 0.006 * shadow_w[..., 0]
    return np.clip(out, 0.0, 1.0)


def _lut_vivid_landscape(grid: np.ndarray) -> np.ndarray:
    """通透风光 (Vivid)：提升天空蓝与植被绿的通透度，适度拉开明暗微反差。"""
    out = grid.copy()
    # 轻微 S 型反差增强
    out = out - 0.04 * np.sin(2.0 * np.pi * out)
    y = _luma(out)[..., None]
    # 整体自然饱和增强，同时对蓝色天空和绿色植被赋予额外分离度
    sat_boost = 1.18
    out = y + sat_boost * (out - y)
    blue_dom = np.clip(grid[..., 2] - np.maximum(grid[..., 0], grid[..., 1]), 0.0, 1.0)
    green_dom = np.clip(grid[..., 1] - np.maximum(grid[..., 0], grid[..., 2]), 0.0, 1.0)
    out[..., 2] += 0.055 * blue_dom
    out[..., 1] += 0.035 * green_dom
    out[..., 0] -= 0.020 * blue_dom
    return np.clip(out, 0.0, 1.0)


def _lut_black_gold(grid: np.ndarray) -> np.ndarray:
    """黑金电影感：压暗中间调与深邃冷青阴影，橙金高光撞色。"""
    y = _luma(grid)[..., None]
    out = grid.copy()
    # 压暗中灰强化电影厚重感
    out = np.power(np.clip(out, 0.0, 1.0), 1.08)
    shadow_w = np.clip(1.0 - y * 1.7, 0.0, 1.0)
    highlight_w = np.clip((y - 0.42) * 1.6, 0.0, 1.0)
    # 阴影 Teal (青蓝), 高光 Gold (橙金)
    out[..., 0] += -0.045 * shadow_w[..., 0] + 0.055 * highlight_w[..., 0]
    out[..., 1] += 0.012 * shadow_w[..., 0] + 0.022 * highlight_w[..., 0]
    out[..., 2] += 0.048 * shadow_w[..., 0] - 0.058 * highlight_w[..., 0]
    # 抑制无关杂色饱和度，突出橙青两极
    y_new = _luma(out)[..., None]
    out = y_new + 0.85 * (out - y_new)
    return np.clip(out, 0.0, 1.0)


def _lut_bw_contrast(grid: np.ndarray) -> np.ndarray:
    """高反差人文黑白：分通道经典黑白权重（模拟轻度黄橙滤镜压暗天空、提亮肤色）+ 强 S 曲线。"""
    gray = 0.34 * grid[..., 0] + 0.54 * grid[..., 1] + 0.12 * grid[..., 2]
    # 强 S 型银盐对比曲线
    contrasted = gray - 0.085 * np.sin(2.0 * np.pi * gray)
    contrasted = np.clip((contrasted - 0.5) * 1.15 + 0.5, 0.0, 1.0)
    return np.stack([contrasted, contrasted, contrasted], axis=-1).astype(np.float32)


LUT_BUILDERS: dict[str, tuple[str, Callable[[np.ndarray], np.ndarray]]] = {
    "airy_japanese": ("PixelFlow Airy Japanese", _lut_airy_japanese),
    "kodak_portra": ("PixelFlow Kodak Portra", _lut_kodak_portra),
    "vivid_landscape": ("PixelFlow Vivid Landscape", _lut_vivid_landscape),
    "black_gold": ("PixelFlow Black Gold Cinema", _lut_black_gold),
    "bw_contrast": ("PixelFlow High Contrast B&W", _lut_bw_contrast),
}


def ensure_builtin_luts(luts_dir: Path | None = None, size: int = 33) -> dict[str, Path]:
    """确保 5 套内置标准 `.cube` 3D LUT 文件已落盘至 `backend/assets/luts/`。"""
    target_dir = luts_dir or get_luts_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    generated: dict[str, Path] = {}
    base_grid = _generate_identity_grid(size)
    for lut_id, (title, builder) in LUT_BUILDERS.items():
        path = target_dir / f"{lut_id}.cube"
        if not path.is_file() or path.stat().st_size < 1024:
            lut_grid = builder(base_grid)
            write_cube_lut(path, title, lut_grid)
        generated[lut_id] = path
    return generated


@functools.lru_cache(maxsize=16)
def load_lut_cached(lut_path_str: str) -> np.ndarray:
    return parse_cube_lut(Path(lut_path_str))


def apply_3d_lut_trilinear(rgb_float01: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """
    向量化 NumPy 3D LUT 三线性插值（扁平索引 + 逐维线性插值）。
    输入输出均为 `float32 [0, 1]` RGB 图像，针对 24MP 图像保持极低内存拷贝与高吞吐。
    """
    n = lut.shape[0]
    scale = float(n - 1)
    flat_lut = lut.reshape(-1, 3)

    h, w, _ = rgb_float01.shape
    pixels = np.clip(rgb_float01.reshape(-1, 3), 0.0, 1.0)

    scaled = pixels * scale
    idx0 = np.floor(scaled).astype(np.int32)
    np.minimum(idx0, n - 2, out=idx0)
    frac = scaled - idx0

    r0 = idx0[:, 0]
    g0 = idx0[:, 1]
    b0 = idx0[:, 2]
    dr = frac[:, 0:1]
    dg = frac[:, 1:2]
    db = frac[:, 2:3]

    n2 = n * n
    base = r0 * n2 + g0 * n + b0

    # 沿着 B -> G -> R 依次进行三线性融合，减少中间大数组驻留
    c00 = flat_lut[base] * (1.0 - db) + flat_lut[base + 1] * db
    c01 = flat_lut[base + n] * (1.0 - db) + flat_lut[base + n + 1] * db
    c10 = flat_lut[base + n2] * (1.0 - db) + flat_lut[base + n2 + 1] * db
    c11 = flat_lut[base + n2 + n] * (1.0 - db) + flat_lut[base + n2 + n + 1] * db

    c0 = c00 * (1.0 - dg) + c01 * dg
    c1 = c10 * (1.0 - dg) + c11 * dg

    out = c0 * (1.0 - dr) + c1 * dr
    return out.reshape(h, w, 3)
