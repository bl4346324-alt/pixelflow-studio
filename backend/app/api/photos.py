"""相册查询、统计、文件只读服务、直方图、拖拽改分类 (FR-104) 与批量导出 (FR-403) 路由。"""

from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from PIL import Image
from pydantic import BaseModel, Field

from app.agent import open_psd_in_system
from app.core.config import default_categories, save_config
from app.core.file_ops import atomic_move_file, resolve_non_conflicting_path
from app.grading import BuiltinGradingEngine, GradingParams
from app.watcher import extract_photo_metadata, is_raw_file, load_image_rgb

router = APIRouter(prefix="/api/photos", tags=["photos"])


class RecategorizeRequest(BaseModel):
    category: str = Field(..., min_length=1)


class UpdateMetadataRequest(BaseModel):
    make: str | None = None
    model: str | None = None
    lens: str | None = None
    aperture: str | None = None
    shutter_speed: str | None = None
    iso: str | None = None
    focal_length: str | None = None
    focal_length_35mm: str | None = None
    exif_taken_at: str | None = None
    sync_folder_month: bool = True


class BatchReparseExifRequest(BaseModel):
    overwrite_manual: bool = False


class BatchReclassifyRequest(BaseModel):
    include_manual_locked: bool = False
    sync_builtin_prompts: bool = False


class BatchExportRequest(BaseModel):
    photo_ids: list[str] = Field(..., min_length=1)
    output_dir: str = Field(..., min_length=1)
    max_dimension: int | None = Field(default=None, ge=320, le=12000)
    jpeg_quality: int = Field(default=92, ge=50, le=100)
    preserve_exif: bool = True


@router.get("")
def list_photos(
    request: Request,
    category: str | None = None,
    year_month: str | None = None,
    engine: str | None = None,
    include_hidden: bool = False,
    only_hidden: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    runtime = request.app.state.runtime
    items, total = runtime.db.list_photos(
        category=category,
        year_month=year_month,
        engine=engine,
        include_hidden=include_hidden,
        only_hidden=only_hidden,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/stats")
def get_sidebar_stats(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    stats = runtime.db.get_sidebar_stats()
    stats["configured_categories"] = [c.model_dump(mode="json") for c in runtime.config.categories]
    stats["pending_folder"] = runtime.config.pending_folder
    return stats


@router.get("/{photo_id}")
def get_photo_detail(photo_id: str, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    return photo


@router.get("/{photo_id}/file")
def get_photo_file(
    photo_id: str,
    request: Request,
    kind: Literal["thumb", "render", "original", "original_preview"] = "render",
):
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    if kind == "original_preview":
        try:
            orig_abs = runtime.paths.resolve_rel(photo["original_path"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not orig_abs.is_file():
            raise HTTPException(status_code=404, detail="original file missing on disk")
        # 统一只读解码为 EXIF 正置后的标准 JPEG，确保 RAW/HEIC 在浏览器与对比器中可正常像素对齐展示
        rgb, _, _ = load_image_rgb(orig_abs, max_dim=1920, prefer_raw_thumb=True)
        buf = BytesIO()
        Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=92)
        return Response(content=buf.getvalue(), media_type="image/jpeg")

    rel_key = {"thumb": "thumb_path", "render": "render_path", "original": "original_path"}[kind]
    try:
        file_path = runtime.paths.resolve_rel(photo[rel_key])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"{kind} file missing on disk")
    return FileResponse(path=str(file_path))


@router.get("/{photo_id}/histogram")
def get_photo_histogram(photo_id: str, request: Request) -> dict[str, Any]:
    """FR-402 返回原图与成片的 RGB + Luma 直方图。"""
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    orig_abs = runtime.paths.resolve_rel(photo["original_path"])
    render_abs = runtime.paths.resolve_rel(photo["render_path"])
    if not orig_abs.is_file() or not render_abs.is_file():
        raise HTTPException(status_code=404, detail="Photo files missing on disk")

    orig_rgb, _, _ = load_image_rgb(orig_abs, max_dim=512, prefer_raw_thumb=True)
    render_rgb, _, _ = load_image_rgb(render_abs, max_dim=512)
    return {
        "photo_id": photo_id,
        "original": BuiltinGradingEngine.compute_rgb_histogram(orig_rgb),
        "render": BuiltinGradingEngine.compute_rgb_histogram(render_rgb),
    }


@router.patch("/{photo_id}/category")
def recategorize_photo(photo_id: str, body: RecategorizeRequest, request: Request) -> dict[str, Any]:
    """FR-104 拖拽修改分类闭环：移动物理文件 + 更新 SQLite + 切换预设并重渲染。"""
    runtime = request.app.state.runtime
    try:
        updated = runtime.pipeline.move_photo_category(photo_id, body.category)
        runtime.reload_config()
        return updated
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _normalize_taken_at(raw_dt: str) -> tuple[str, str]:
    clean = raw_dt.strip().replace(" ", "T")
    m = re.match(r"^(\d{4})[-:](\d{2})[-:](\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?$", clean)
    if not m:
        raise ValueError("拍摄时间格式应为 YYYY-MM-DD HH:MM 或 YYYY-MM-DDTHH:MM:SS")
    y, mo, d = m.group(1), m.group(2), m.group(3)
    hh = m.group(4) or "00"
    mm = m.group(5) or "00"
    ss = m.group(6) or "00"
    return f"{y}-{mo}-{d}T{hh}:{mm}:{ss}", f"{y}-{mo}"


_EXIF_EDITABLE_FIELDS = (
    "make",
    "model",
    "lens",
    "aperture",
    "shutter_speed",
    "iso",
    "focal_length",
    "focal_length_35mm",
)


def _has_camera_exif(cam: dict[str, Any]) -> bool:
    return bool(
        cam.get("make")
        or cam.get("model")
        or cam.get("lens")
        or cam.get("aperture")
        or cam.get("shutter_speed")
        or cam.get("iso")
        or cam.get("is_raw")
    )


def _sync_month_folder_if_needed(
    runtime: Any,
    photo: dict[str, Any],
    target_year_month: str,
) -> str | None:
    if target_year_month == photo["year_month"]:
        return None
    orig_abs = runtime.paths.resolve_rel(photo["original_path"])
    target_dir, rule = runtime.pipeline.resolve_target_dir(photo["category"], target_year_month)
    if orig_abs.is_file() and (rule is None or rule.use_year_month) and photo["category"] != runtime.config.pending_folder:
        runtime.watcher.mark_internal_path(orig_abs)
        moved = atomic_move_file(orig_abs, target_dir)
        runtime.watcher.mark_internal_path(moved)
        return runtime.paths.to_rel(moved)
    return None


def _merge_camera_info(
    existing_cam: dict[str, Any],
    parsed_cam: dict[str, Any],
    *,
    preserve_manual: bool,
) -> dict[str, Any]:
    merged = dict(parsed_cam)
    if preserve_manual and existing_cam.get("manual_edited"):
        for field in _EXIF_EDITABLE_FIELDS:
            if existing_cam.get(field):
                merged[field] = existing_cam[field]
        merged["manual_edited"] = True
    merged["has_camera_exif"] = _has_camera_exif(merged)
    return merged


@router.post("/reparse-exif-all")
def reparse_all_photos_exif(
    request: Request,
    body: BatchReparseExifRequest | None = None,
) -> dict[str, Any]:
    """一键使用最新 EXIF/XMP/文件名时间解析规则重新扫描全库照片（不破坏手动补全字段）。"""
    runtime = request.app.state.runtime
    opts = body or BatchReparseExifRequest()

    all_items: list[dict[str, Any]] = []
    offset = 0
    while True:
        chunk, total = runtime.db.list_photos(include_hidden=True, limit=500, offset=offset)
        if not chunk:
            break
        all_items.extend(chunk)
        offset += len(chunk)
        if offset >= total:
            break

    updated_count = 0
    moved_count = 0
    errors: list[dict[str, str]] = []

    for photo in all_items:
        orig_abs = runtime.paths.resolve_rel(photo["original_path"])
        if not orig_abs.is_file():
            errors.append({"photo_id": photo["id"], "error": "Original file missing"})
            continue

        try:
            meta = extract_photo_metadata(orig_abs)
            existing_cam = dict(photo.get("camera_info") or {})
            manual_locked = bool(existing_cam.get("manual_edited")) and not opts.overwrite_manual
            merged_cam = _merge_camera_info(existing_cam, meta.camera_info, preserve_manual=manual_locked)

            target_taken = photo["exif_taken_at"] if manual_locked else meta.exif_taken_at
            target_ym = photo["year_month"] if manual_locked else meta.year_month

            new_rel_path = _sync_month_folder_if_needed(runtime, photo, target_ym)
            if new_rel_path is not None:
                moved_count += 1

            changed = (
                merged_cam != existing_cam
                or target_taken != photo["exif_taken_at"]
                or target_ym != photo["year_month"]
                or new_rel_path is not None
            )
            if changed:
                runtime.db.update_photo_metadata(
                    photo["id"],
                    camera_info=merged_cam,
                    exif_taken_at=target_taken,
                    year_month=target_ym,
                    original_path=new_rel_path,
                )
                updated_count += 1
        except Exception as exc:
            errors.append({"photo_id": photo["id"], "error": str(exc)})

    runtime.event_bus.publish(
        "photos.metadata_refreshed",
        {"scanned_count": len(all_items), "updated_count": updated_count, "moved_count": moved_count},
    )
    return {
        "scanned_count": len(all_items),
        "updated_count": updated_count,
        "moved_count": moved_count,
        "errors": errors,
    }


@router.post("/reclassify-all")
def reclassify_all_photos(
    request: Request,
    body: BatchReclassifyRequest | None = None,
) -> dict[str, Any]:
    """一键按最新场景分类规则与动物/人脸护栏重算全库分类，默认跳过人工拖拽纠偏过的照片。"""
    runtime = request.app.state.runtime
    opts = body or BatchReclassifyRequest()

    if opts.sync_builtin_prompts:
        cfg = runtime.config
        defaults_by_name = {c.name: c.prompts for c in default_categories()}
        for rule in cfg.categories:
            if rule.builtin and rule.name in defaults_by_name:
                rule.prompts = list(defaults_by_name[rule.name])
        save_config(cfg, runtime.paths.config_path)
        runtime.reload_config()

    all_items: list[dict[str, Any]] = []
    offset = 0
    while True:
        chunk, total = runtime.db.list_photos(include_hidden=True, limit=500, offset=offset)
        if not chunk:
            break
        all_items.extend(chunk)
        offset += len(chunk)
        if offset >= total:
            break

    changed_count = 0
    skipped_manual_count = 0
    errors: list[dict[str, str]] = []

    for photo in all_items:
        # 人工拖拽纠偏会写入 confidence=1.0；默认尊重人工结果避免覆盖用户整理过的分类
        if not opts.include_manual_locked and float(photo.get("confidence", 0.0)) >= 0.9999:
            skipped_manual_count += 1
            continue
        try:
            _, moved = runtime.pipeline.reclassify_photo(photo["id"])
            if moved:
                changed_count += 1
        except Exception as exc:
            errors.append({"photo_id": photo["id"], "error": str(exc)})

    runtime.event_bus.publish(
        "photos.reclassified",
        {"scanned_count": len(all_items), "changed_count": changed_count},
    )
    return {
        "scanned_count": len(all_items),
        "changed_count": changed_count,
        "skipped_manual_count": skipped_manual_count,
        "errors": errors,
    }


@router.patch("/{photo_id}/metadata")
def update_photo_metadata(photo_id: str, body: UpdateMetadataRequest, request: Request) -> dict[str, Any]:
    """手动补充/修改照片的机身、镜头、曝光参数与拍摄时间（原图本身绝对只读，仅更新索引库并按需同步年月目录）。"""
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    cam = dict(photo.get("camera_info") or {})
    for field in _EXIF_EDITABLE_FIELDS:
        val = getattr(body, field)
        if val is not None:
            cleaned = val.strip()
            cam[field] = cleaned if cleaned else None

    cam["manual_edited"] = True
    cam["has_camera_exif"] = _has_camera_exif(cam)

    exif_taken_at = photo["exif_taken_at"]
    year_month = photo["year_month"]
    if body.exif_taken_at is not None and body.exif_taken_at.strip():
        try:
            exif_taken_at, year_month = _normalize_taken_at(body.exif_taken_at)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    new_rel_path = _sync_month_folder_if_needed(runtime, photo, year_month) if body.sync_folder_month else None

    updated = runtime.db.update_photo_metadata(
        photo_id,
        camera_info=cam,
        exif_taken_at=exif_taken_at,
        year_month=year_month,
        original_path=new_rel_path,
    )
    runtime.event_bus.publish("photo.metadata_updated", {"photo": updated})
    return updated


@router.post("/{photo_id}/reparse-exif")
def reparse_photo_exif(photo_id: str, request: Request) -> dict[str, Any]:
    """使用增强版 EXIF/XMP/文件名解析器重新读取单张原图元数据。"""
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    orig_abs = runtime.paths.resolve_rel(photo["original_path"])
    if not orig_abs.is_file():
        raise HTTPException(status_code=404, detail="Original file missing on disk")

    meta = extract_photo_metadata(orig_abs)
    new_rel_path = _sync_month_folder_if_needed(runtime, photo, meta.year_month)

    updated = runtime.db.update_photo_metadata(
        photo_id,
        camera_info=meta.camera_info,
        exif_taken_at=meta.exif_taken_at,
        year_month=meta.year_month,
        original_path=new_rel_path,
    )
    runtime.event_bus.publish("photo.metadata_updated", {"photo": updated})
    return updated


@router.post("/{photo_id}/open-psd")
def open_photo_psd(photo_id: str, request: Request) -> dict[str, Any]:
    """FR-403 一键调用系统关联打开 `.psd` 工程文件。"""
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    if not photo.get("psd_path"):
        raise HTTPException(status_code=400, detail="Photo has no associated PSD project yet")

    psd_abs = runtime.paths.resolve_rel(photo["psd_path"])
    try:
        open_psd_in_system(psd_abs)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"opened": True, "psd_path": photo["psd_path"]}


def _extract_sanitized_exif_bytes(orig_path: Path) -> bytes | None:
    """读取原图 EXIF 元数据并将 Orientation 重置为 1（因为成片像素已正置），防止导出后重复旋转。"""
    if is_raw_file(orig_path):
        return None
    try:
        with Image.open(orig_path) as img:
            exif = img.getexif()
            if not exif:
                return None
            if 274 in exif:
                exif[274] = 1
            return exif.tobytes()
    except Exception:
        return None


@router.post("/export")
def batch_export_photos(body: BatchExportRequest, request: Request) -> dict[str, Any]:
    """FR-403 批量全尺寸/自定义分辨率导出成片，支持 JPG 质量与 EXIF 保留开关。"""
    runtime = request.app.state.runtime
    out_dir = Path(body.output_dir).expanduser().resolve()

    # NFR 安全校验：导出目标目录严禁直接指向存在原图的图库归档目录或 .pixelflow 内部
    if runtime.paths.is_in_pixelflow(out_dir):
        raise HTTPException(status_code=400, detail="Export output_dir cannot be inside .pixelflow")

    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []

    for pid in body.photo_ids:
        photo = runtime.db.get_photo(pid)
        if photo is None:
            errors.append({"photo_id": pid, "error": "Photo not found"})
            continue

        orig_abs = runtime.paths.resolve_rel(photo["original_path"])
        if not orig_abs.is_file():
            errors.append({"photo_id": pid, "error": "Original file missing"})
            continue

        try:
            rgb, _, _ = load_image_rgb(orig_abs, max_dim=body.max_dimension, prefer_raw_thumb=False)
            params = GradingParams.model_validate(photo["grading_json"])
            rendered = runtime.grading_engine.render_rgb(rgb, params, max_dim=body.max_dimension)

            out_name = f"{orig_abs.stem}_pixelflow.jpg"
            dst = resolve_non_conflicting_path(out_dir, out_name)
            runtime.paths.ensure_not_original(dst, orig_abs)

            save_kwargs: dict[str, Any] = {"format": "JPEG", "quality": body.jpeg_quality}
            if body.preserve_exif:
                exif_bytes = _extract_sanitized_exif_bytes(orig_abs)
                if exif_bytes:
                    save_kwargs["exif"] = exif_bytes

            tmp = dst.with_name(f".{dst.name}.export.tmp")
            Image.fromarray(rendered, mode="RGB").save(tmp, **save_kwargs)
            tmp.replace(dst)
            exported.append({"photo_id": pid, "exported_path": str(dst)})
        except Exception as exc:
            errors.append({"photo_id": pid, "error": str(exc)})

    return {
        "output_dir": str(out_dir),
        "exported_count": len(exported),
        "exported": exported,
        "errors": errors,
    }
