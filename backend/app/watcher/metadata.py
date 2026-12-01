"""图像解码、EXIF/RAW 元数据提取与 WebP 缩略图生成（严格只读打开原图）。"""

from __future__ import annotations

import io
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import exifread
import numpy as np
import rawpy
from PIL import Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_SUPPORTED = True
except Exception:  # pragma: no cover
    HEIF_SUPPORTED = False

STANDARD_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
RAW_EXTENSIONS = {".arw", ".cr2", ".cr3", ".nef", ".raf", ".dng"}
SUPPORTED_EXTENSIONS = STANDARD_EXTENSIONS | RAW_EXTENSIONS


@dataclass
class PhotoMetadata:
    exif_taken_at: str
    year_month: str
    width: int
    height: int
    file_size: int
    camera_info: dict[str, Any] = field(default_factory=dict)


def is_supported_image(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS and not path.name.startswith(".")


def is_raw_file(path: Path) -> bool:
    return path.suffix.lower() in RAW_EXTENSIONS


def _parse_exif_datetime(raw_value: str) -> datetime | None:
    cleaned = raw_value.strip().replace("\x00", "")
    match = re.match(r"(\d{4})[:\-](\d{2})[:\-](\d{2})\s+(\d{2}):(\d{2}):(\d{2})", cleaned)
    if not match:
        return None
    try:
        return datetime(
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6)),
        )
    except ValueError:
        return None


def _ratio_to_float(val: Any) -> float | None:
    try:
        if hasattr(val, "values") and val.values:
            v = val.values[0]
            if hasattr(v, "num") and hasattr(v, "den") and v.den:
                return float(v.num) / float(v.den)
            return float(v)
        return float(val)
    except Exception:
        return None


def _format_shutter(val: Any) -> str | None:
    try:
        if hasattr(val, "values") and val.values:
            v = val.values[0]
            if hasattr(v, "num") and hasattr(v, "den") and v.den:
                sec = float(v.num) / float(v.den)
                if sec <= 0:
                    return None
                if sec < 1.0:
                    denom = round(1.0 / sec)
                    return f"1/{denom}s"
                return f"{sec:.1f}s".rstrip("0").rstrip(".") + "s"
    except Exception:
        pass
    return str(val).strip() if val else None


def _parse_datetime_from_filename(stem: str) -> datetime | None:
    """从微信/相机命名（如 `微信图片_20261017154341`、`IMG_20261017_154341`）中兜底解析拍摄时间。"""
    patterns = (
        r"(?<!\d)(20\d{2}|19\d{2})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?!\d)",
        r"(?<!\d)(20\d{2}|19\d{2})[-_](\d{2})[-_](\d{2})[-_ T](\d{2})[-_:](\d{2})[-_:](\d{2})(?!\d)",
    )
    for pat in patterns:
        m = re.search(pat, stem)
        if not m:
            continue
        try:
            year, month, day, hour, minute, second = (int(m.group(i)) for i in range(1, 7))
            if 1995 <= year <= 2035:
                return datetime(year, month, day, hour, minute, second)
        except ValueError:
            continue
    return None


def _fallback_file_datetime(path: Path) -> datetime:
    by_name = _parse_datetime_from_filename(path.stem)
    if by_name is not None:
        return by_name
    stat = path.stat()
    ts = getattr(stat, "st_birthtime", None) or stat.st_mtime
    return datetime.fromtimestamp(ts)


def _pillow_ratio_to_float(val: Any) -> float | None:
    try:
        if isinstance(val, tuple) and len(val) == 2 and val[1]:
            return float(val[0]) / float(val[1])
        return float(val)
    except Exception:
        return None


def _format_pillow_shutter(val: Any) -> str | None:
    sec = _pillow_ratio_to_float(val)
    if sec is None or sec <= 0:
        return None
    if sec < 1.0:
        denom = max(1, round(1.0 / sec))
        return f"1/{denom}s"
    return f"{sec:.1f}s".rstrip("0").rstrip(".") + "s"


def _format_focal_mm(raw_val: Any) -> str | None:
    fl = _ratio_to_float(raw_val)
    if fl is None or fl <= 0:
        return None
    return f"{round(fl)}mm"


def _apply_vendor_json_hints(raw_val: Any, camera_info: dict[str, Any]) -> None:
    """从小米等厂商私有 JSON EXIF（如 Tag 0x889E / 34974）兜底补充机身与光学镜头名称。"""
    if not raw_val:
        return
    try:
        text = raw_val.decode("utf-8", errors="ignore") if isinstance(raw_val, (bytes, bytearray)) else str(raw_val)
        payload = json.loads(text)
    except Exception:
        return
    if not isinstance(payload, dict):
        return

    logo = str(payload.get("waterLogo") or "").strip()
    wname = str(payload.get("waterName") or "").strip()
    if logo and not camera_info.get("make"):
        camera_info["make"] = "Xiaomi" if logo.upper() == "XIAOMI" else logo
    if wname and not camera_info.get("model"):
        make_val = str(camera_info.get("make") or "").strip()
        if make_val and not wname.lower().startswith(make_val.lower()):
            camera_info["model"] = f"{make_val} {wname}".strip()
        else:
            camera_info["model"] = wname

    cv_lens = str(payload.get("cvLensName") or "").strip()
    if cv_lens and cv_lens != "??" and not camera_info.get("lens"):
        camera_info["lens"] = cv_lens


def extract_photo_metadata(path: Path) -> PhotoMetadata:
    """只读提取 EXIF/XMP/IFD 拍摄时间、相机参数与图像尺寸；无 EXIF 时依次从文件名与文件时间降级。"""
    stat = path.stat()
    file_size = int(stat.st_size)

    taken_dt: datetime | None = None
    date_source = "file_time"
    camera_info: dict[str, Any] = {
        "make": None,
        "model": None,
        "lens": None,
        "aperture": None,
        "shutter_speed": None,
        "iso": None,
        "focal_length": None,
        "focal_length_35mm": None,
        "software": None,
        "has_camera_exif": False,
        "is_raw": is_raw_file(path),
        "format": path.suffix.lstrip(".").upper(),
        "date_source": "file_time",
    }

    # 1. 使用 exifread 只读提取 EXIF（兼容 JPG/TIFF/ARW/CR2/NEF/DNG/RAF）
    try:
        with path.open("rb") as fh:
            tags = exifread.process_file(fh, details=False)
    except Exception:
        tags = {}

    for key in ("EXIF DateTimeOriginal", "EXIF DateTimeDigitized", "Image DateTime"):
        if key in tags:
            taken_dt = _parse_exif_datetime(str(tags[key]))
            if taken_dt is not None:
                date_source = "exif"
                break

    for make_key in ("Image Make", "Thumbnail Make", "EXIF CameraOwnerName"):
        if make_key in tags and str(tags[make_key]).strip():
            camera_info["make"] = str(tags[make_key]).strip()
            break

    for model_key in ("Image Model", "Image Tag 0x9A00", "Thumbnail Model"):
        if model_key in tags and str(tags[model_key]).strip():
            camera_info["model"] = str(tags[model_key]).strip()
            break

    if "EXIF LensModel" in tags and str(tags["EXIF LensModel"]).strip():
        camera_info["lens"] = str(tags["EXIF LensModel"]).strip()
    if "Image Software" in tags and str(tags["Image Software"]).strip():
        camera_info["software"] = str(tags["Image Software"]).strip()
    if "EXIF ISOSpeedRatings" in tags:
        iso_str = str(tags["EXIF ISOSpeedRatings"]).strip()
        if iso_str:
            camera_info["iso"] = iso_str
    if "EXIF FNumber" in tags:
        fnum = _ratio_to_float(tags["EXIF FNumber"])
        if fnum:
            camera_info["aperture"] = f"f/{fnum:.1f}".replace(".0", "")
    if "EXIF ExposureTime" in tags:
        camera_info["shutter_speed"] = _format_shutter(tags["EXIF ExposureTime"])
    if "EXIF FocalLength" in tags:
        camera_info["focal_length"] = _format_focal_mm(tags["EXIF FocalLength"])
    if "EXIF FocalLengthIn35mmFilm" in tags:
        camera_info["focal_length_35mm"] = _format_focal_mm(tags["EXIF FocalLengthIn35mmFilm"])
    if "EXIF Tag 0x889E" in tags:
        _apply_vendor_json_hints(str(tags["EXIF Tag 0x889E"]), camera_info)

    # 2. 补充 Pillow IFD0 + ExifIFD (0x8769) + XMP 提取（重点覆盖 HEIC/WebP/小米自定义 Tag 等）
    width = 0
    height = 0
    if is_raw_file(path):
        try:
            with rawpy.imread(str(path)) as raw:
                sizes = raw.sizes
                width = int(getattr(sizes, "width", 0) or getattr(sizes, "raw_width", 0))
                height = int(getattr(sizes, "height", 0) or getattr(sizes, "raw_height", 0))
        except Exception:
            pass
    else:
        try:
            with Image.open(path) as img:
                exif = img.getexif()
                orientation = exif.get(274, 1) if exif else 1
                w, h = img.size
                if orientation in (5, 6, 7, 8):
                    width, height = h, w
                else:
                    width, height = w, h

                if exif:
                    if not camera_info["make"] and exif.get(271):
                        camera_info["make"] = str(exif.get(271)).strip()
                    if not camera_info["model"]:
                        for m_tag in (272, 39424):  # Model, Xiaomi 0x9A00
                            if exif.get(m_tag):
                                camera_info["model"] = str(exif.get(m_tag)).strip()
                                break
                    if not camera_info["software"] and exif.get(305):
                        camera_info["software"] = str(exif.get(305)).strip()

                    sub_ifd = exif.get_ifd(0x8769)
                    if sub_ifd:
                        if not camera_info["lens"] and sub_ifd.get(42036):
                            camera_info["lens"] = str(sub_ifd.get(42036)).strip()
                        if not camera_info["aperture"] and sub_ifd.get(33437):
                            fnum = _pillow_ratio_to_float(sub_ifd.get(33437))
                            if fnum:
                                camera_info["aperture"] = f"f/{fnum:.1f}".replace(".0", "")
                        if not camera_info["shutter_speed"] and sub_ifd.get(33434):
                            camera_info["shutter_speed"] = _format_pillow_shutter(sub_ifd.get(33434))
                        if not camera_info["iso"] and sub_ifd.get(34855):
                            iso_v = sub_ifd.get(34855)
                            camera_info["iso"] = str(iso_v[0] if isinstance(iso_v, (list, tuple)) else iso_v)
                        if not camera_info["focal_length"] and sub_ifd.get(37386):
                            fl = _pillow_ratio_to_float(sub_ifd.get(37386))
                            if fl:
                                camera_info["focal_length"] = f"{round(fl)}mm"
                        if not camera_info["focal_length_35mm"] and sub_ifd.get(41989):
                            fl35 = _pillow_ratio_to_float(sub_ifd.get(41989))
                            if fl35 and fl35 > 0:
                                camera_info["focal_length_35mm"] = f"{round(fl35)}mm"
                        if sub_ifd.get(34974):
                            _apply_vendor_json_hints(sub_ifd.get(34974), camera_info)

                    if taken_dt is None:
                        for src_dict in (sub_ifd or {}, exif):
                            for tag_id in (36867, 36868, 306):
                                raw_dt = src_dict.get(tag_id)
                                if raw_dt:
                                    taken_dt = _parse_exif_datetime(str(raw_dt))
                                    if taken_dt is not None:
                                        date_source = "exif"
                                        break
                            if taken_dt is not None:
                                break
        except Exception:
            pass

    # 若 model 含品牌（例如小米 0x9A00='Xiaomi 17 Pro'）且 make 为空，补齐 make
    if not camera_info["make"] and camera_info["model"]:
        first_word = str(camera_info["model"]).split()[0]
        if first_word in {"Xiaomi", "Redmi", "Apple", "iPhone", "Sony", "Canon", "Nikon", "Fujifilm", "Leica", "vivo", "OPPO", "HUAWEI"}:
            camera_info["make"] = "Apple" if first_word == "iPhone" else first_word

    camera_info["has_camera_exif"] = bool(
        camera_info["make"]
        or camera_info["model"]
        or camera_info["lens"]
        or camera_info["aperture"]
        or camera_info["shutter_speed"]
        or camera_info["iso"]
        or camera_info["is_raw"]
    )

    if taken_dt is None:
        by_name = _parse_datetime_from_filename(path.stem)
        if by_name is not None:
            taken_dt = by_name
            date_source = "filename"
        else:
            taken_dt = _fallback_file_datetime(path)
            date_source = "file_time"

    camera_info["date_source"] = date_source

    iso_dt = taken_dt.strftime("%Y-%m-%dT%H:%M:%S")
    return PhotoMetadata(
        exif_taken_at=iso_dt,
        year_month=taken_dt.strftime("%Y-%m"),
        width=width,
        height=height,
        file_size=file_size,
        camera_info=camera_info,
    )


def _resize_max_dim_rgb(rgb: np.ndarray, max_dim: int) -> np.ndarray:
    h, w = rgb.shape[:2]
    longest = max(h, w)
    if longest <= max_dim:
        return rgb
    scale = max_dim / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_AREA)


def load_image_rgb(
    path: Path,
    *,
    max_dim: int | None = None,
    prefer_raw_thumb: bool = False,
) -> tuple[np.ndarray, int, int]:
    """
    只读解码图像为 `uint8 RGB` ndarray，返回 `(rgb, orig_width, orig_height)`。

    - 标准图：自动执行 EXIF Orientation 旋转校正。
    - RAW：预览/分类可优先提取内嵌 JPEG 或 `half_size=True` 加速解码；全尺寸导出使用完整解拜耳。
    """
    if is_raw_file(path):
        with rawpy.imread(str(path)) as raw:
            orig_w = int(getattr(raw.sizes, "width", 0) or getattr(raw.sizes, "raw_width", 0))
            orig_h = int(getattr(raw.sizes, "height", 0) or getattr(raw.sizes, "raw_height", 0))
            if prefer_raw_thumb:
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        with Image.open(io.BytesIO(thumb.data)) as img:
                            img = ImageOps.exif_transpose(img).convert("RGB")
                            arr = np.asarray(img, dtype=np.uint8)
                            if max_dim is not None:
                                arr = _resize_max_dim_rgb(arr, max_dim)
                            return arr, orig_w or arr.shape[1], orig_h or arr.shape[0]
                except Exception:
                    pass
            half_size = max_dim is not None and max_dim <= 2048
            rgb = raw.postprocess(
                half_size=half_size,
                use_camera_wb=True,
                no_auto_bright=False,
                output_bps=8,
            )
            if orig_w == 0 or orig_h == 0:
                orig_h, orig_w = rgb.shape[:2]
            if max_dim is not None:
                rgb = _resize_max_dim_rgb(rgb, max_dim)
            return np.ascontiguousarray(rgb, dtype=np.uint8), orig_w, orig_h

    with Image.open(path) as img:
        transposed = ImageOps.exif_transpose(img)
        orig_w, orig_h = transposed.size
        if max_dim is not None and max(orig_w, orig_h) > max_dim:
            transposed.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        rgb_img = transposed.convert("RGB")
        arr = np.asarray(rgb_img, dtype=np.uint8)
        return np.ascontiguousarray(arr), orig_w, orig_h


def generate_webp_thumbnail(rgb_or_path: np.ndarray | Path, dst_path: Path, max_dim: int = 512, quality: int = 82) -> Path:
    """生成轻量 WebP 缩略图至 `.pixelflow/thumbnails/`。"""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(rgb_or_path, Path):
        rgb, _, _ = load_image_rgb(rgb_or_path, max_dim=max_dim, prefer_raw_thumb=True)
    else:
        rgb = _resize_max_dim_rgb(rgb_or_path, max_dim)
    tmp_path = dst_path.with_suffix(".webp.tmp")
    Image.fromarray(rgb, mode="RGB").save(tmp_path, format="WEBP", quality=quality, method=4)
    os.replace(tmp_path, dst_path)
    return dst_path
