"""物理目录归档流水线与拖拽改分类联动闭环。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np

from app.core import (
    AppConfig,
    CategoryRule,
    Database,
    WorkspacePaths,
    atomic_move_file,
    compute_file_md5,
    get_category_rule,
    load_config,
)
from app.culling import analyze_photo_quality

from .metadata import extract_photo_metadata, generate_webp_thumbnail, is_supported_image, load_image_rgb

logger = logging.getLogger(__name__)


@dataclass
class ClassificationOutput:
    category: str
    confidence: float
    embedding: bytes | None = None
    faces: list[dict[str, Any]] | None = None


class ClassifierProtocol(Protocol):
    def classify_rgb(
        self,
        rgb: np.ndarray,
        config: AppConfig,
        *,
        has_camera_exif: bool = True,
    ) -> ClassificationOutput: ...


class GraderProtocol(Protocol):
    def grade_and_render(
        self,
        rgb: np.ndarray,
        *,
        preset_id: str,
        skip_artistic_grading: bool,
        faces: list[dict[str, Any]] | None,
        output_render_path: Path,
        preview_max_dim: int = 1920,
    ) -> dict[str, Any]: ...


EventPublisher = Callable[[str, dict[str, Any]], None]


def _default_classifier(rgb: np.ndarray, config: AppConfig, *, has_camera_exif: bool = True) -> ClassificationOutput:
    """在未注入 AI 模型前的轻量兜底分类器，保障流程完整可测试。"""
    return ClassificationOutput(
        category=config.pending_folder,
        confidence=0.0,
        embedding=None,
        faces=[],
    )


def _default_grader(
    rgb: np.ndarray,
    *,
    preset_id: str,
    skip_artistic_grading: bool,
    faces: list[dict[str, Any]] | None,
    output_render_path: Path,
    preview_max_dim: int = 1920,
) -> dict[str, Any]:
    """在未注入调色引擎前的直通渲染兜底（保存标准预览 JPG）。"""
    from PIL import Image

    h, w = rgb.shape[:2]
    scale = min(1.0, preview_max_dim / float(max(h, w)))
    out_rgb = rgb
    if scale < 1.0:
        import cv2

        out_rgb = cv2.resize(
            rgb,
            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    output_render_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_render_path.with_suffix(".jpg.tmp")
    Image.fromarray(out_rgb, mode="RGB").save(tmp_path, format="JPEG", quality=92)
    tmp_path.replace(output_render_path)
    return {
        "preset_id": preset_id,
        "skip_artistic_grading": skip_artistic_grading,
        "exposure": 0.0,
        "contrast": 0.0,
    }


class IngestionPipeline:
    """统一执行照片入库、物理归档、默认调色渲染与拖拽改分类联动。"""

    def __init__(
        self,
        paths: WorkspacePaths,
        db: Database,
        *,
        config: AppConfig | None = None,
        classifier: ClassifierProtocol | None = None,
        grader: GraderProtocol | None = None,
        event_publisher: EventPublisher | None = None,
        internal_move_hook: Callable[[Path], None] | None = None,
    ) -> None:
        self.paths = paths
        self.db = db
        self._config = config
        self.classifier = classifier
        self.grader = grader
        self.event_publisher = event_publisher
        self.internal_move_hook = internal_move_hook

    @property
    def config(self) -> AppConfig:
        if self._config is None:
            self._config = load_config(self.paths.config_path)
        return self._config

    def reload_config(self) -> AppConfig:
        self._config = load_config(self.paths.config_path)
        return self._config

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.event_publisher is not None:
            try:
                self.event_publisher(event_type, payload)
            except Exception as exc:  # pragma: no cover
                logger.warning("Event publisher error (%s): %s", event_type, exc)

    def resolve_target_dir(self, category: str, year_month: str) -> tuple[Path, CategoryRule | None]:
        cfg = self.config
        if category == cfg.pending_folder:
            return self.paths.pending_dir, None

        rule = get_category_rule(cfg, category)
        if rule is None:
            return self.paths.root / year_month / category, None

        if rule.use_year_month:
            return self.paths.root / year_month / rule.folder_name, rule
        return self.paths.root / rule.folder_name, rule

    def ingest_file(self, source_path: Path, *, copy_instead_of_move: bool = False) -> dict[str, Any]:
        """
        导入并归档单张照片（或来自图库外部拖拽的文件）。

        - 若文件在图库根目录外部且 `copy_instead_of_move=True`，先以只读拷贝方式导入，不破坏用户外部原目录。
        - 若文件已在图库内（如 `Inbox_Mobile/` 或根目录），计算 MD5 去重后原子移动归档至对应目录。
        """
        src = source_path.resolve()
        if not is_supported_image(src):
            return {"status": "skipped", "reason": "unsupported_format", "path": str(src)}

        if self.paths.is_in_pixelflow(src):
            return {"status": "skipped", "reason": "inside_pixelflow", "path": str(src)}

        photo_id = compute_file_md5(src)
        existing = self.db.get_photo(photo_id)
        if existing is not None:
            existing_abs = self.paths.resolve_rel(existing["original_path"])
            if existing_abs.exists():
                return {"status": "duplicate", "photo": existing}

        # 1. 只读解析 EXIF 与图像
        meta = extract_photo_metadata(src)
        rgb_preview, orig_w, orig_h = load_image_rgb(src, max_dim=1920, prefer_raw_thumb=True)
        width = meta.width or orig_w
        height = meta.height or orig_h

        # 2. 离线场景分类（YuNet + MobileCLIP / SigLIP ONNX）
        if self.classifier is not None:
            cls_out = self.classifier.classify_rgb(
                rgb_preview,
                self.config,
                has_camera_exif=bool(meta.camera_info.get("has_camera_exif")),
            )
        else:
            cls_out = _default_classifier(
                rgb_preview,
                self.config,
                has_camera_exif=bool(meta.camera_info.get("has_camera_exif")),
            )

        # 3. 确定目标物理归档目录并原子移动（严禁修改原图内容）
        target_dir, rule = self.resolve_target_dir(cls_out.category, meta.year_month)
        target_dir.mkdir(parents=True, exist_ok=True)

        if copy_instead_of_move and self.paths.root not in src.parents:
            from app.core.file_ops import resolve_non_conflicting_path
            import shutil

            dst = resolve_non_conflicting_path(target_dir, src.name)
            if self.internal_move_hook:
                self.internal_move_hook(dst)
            tmp = dst.with_name(f".{dst.name}.pixelflow.tmp")
            try:
                shutil.copy2(src, tmp)
                tmp.replace(dst)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            archived_path = dst
        else:
            if self.internal_move_hook:
                from app.core.file_ops import resolve_non_conflicting_path

                predicted = resolve_non_conflicting_path(target_dir, src.name, current_src=src)
                self.internal_move_hook(predicted)
            archived_path = atomic_move_file(src, target_dir)
            if self.internal_move_hook:
                self.internal_move_hook(archived_path)

        # 4. 生成缩略图到 .pixelflow/thumbnails/
        thumb_abs = self.paths.thumbnails_dir / f"{photo_id}.webp"
        self.paths.ensure_not_original(thumb_abs, archived_path)
        generate_webp_thumbnail(rgb_preview, thumb_abs)

        # 5. 根据分类绑定默认调色预设与渲染成片到 .pixelflow/renders/
        preset_id = rule.default_preset if rule else "airy_japanese"
        skip_artistic = rule.skip_artistic_grading if rule else False
        is_hidden = rule.hide_from_timeline if rule else False

        # 5.5 V3 AI 废片初筛（清晰度 + 曝光诊断 + 持久化人脸/关键点坐标）
        quality = analyze_photo_quality(
            rgb_preview,
            cls_out.faces,
            blur_threshold=self.config.blur_threshold,
            skip_artistic_grading=(skip_artistic or is_hidden),
        )

        render_abs = self.paths.renders_dir / f"{photo_id}_builtin.jpg"
        self.paths.ensure_not_original(render_abs, archived_path)

        if self.grader is not None:
            grading_dict = self.grader.grade_and_render(
                rgb_preview,
                preset_id=preset_id,
                skip_artistic_grading=skip_artistic,
                faces=cls_out.faces,
                output_render_path=render_abs,
                preview_max_dim=1920,
            )
        else:
            grading_dict = _default_grader(
                rgb_preview,
                preset_id=preset_id,
                skip_artistic_grading=skip_artistic,
                faces=cls_out.faces,
                output_render_path=render_abs,
                preview_max_dim=1920,
            )

        record = self.db.upsert_photo(
            {
                "id": photo_id,
                "original_path": self.paths.to_rel(archived_path),
                "thumb_path": self.paths.to_rel(thumb_abs),
                "render_path": self.paths.to_rel(render_abs),
                "category": cls_out.category,
                "confidence": cls_out.confidence,
                "active_preset": preset_id,
                "active_engine": "builtin",
                "grading_json": grading_dict,
                "exif_taken_at": meta.exif_taken_at,
                "camera_info": meta.camera_info,
                "embedding": cls_out.embedding,
                "year_month": meta.year_month,
                "is_hidden_timeline": is_hidden,
                "width": width,
                "height": height,
                "file_size": meta.file_size,
                "cull_score": quality.cull_score,
                "sharpness_score": quality.sharpness_score,
                "eye_status": quality.eye_status,
                "exposure_status": quality.exposure_status,
                "reject_reasons": quality.reject_reasons,
                "faces_json": cls_out.faces or [],
            }
        )
        self._emit("photo.ingested", {"photo": record})
        return {"status": "ingested", "photo": record}

    def _relocate_and_regrade_photo(
        self,
        photo: dict[str, Any],
        target_category: str,
        *,
        cfg: AppConfig,
        confidence: float,
        faces: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        photo_id = photo["id"]
        old_abs = self.paths.resolve_rel(photo["original_path"])
        if not old_abs.is_file():
            raise FileNotFoundError(f"Original file missing on disk: {old_abs}")

        target_dir, rule = self.resolve_target_dir(target_category, photo["year_month"])
        if self.internal_move_hook:
            from app.core.file_ops import resolve_non_conflicting_path

            predicted = resolve_non_conflicting_path(target_dir, old_abs.name, current_src=old_abs)
            self.internal_move_hook(predicted)

        new_abs = atomic_move_file(old_abs, target_dir)
        if self.internal_move_hook:
            self.internal_move_hook(new_abs)

        preset_id = rule.default_preset if rule else "airy_japanese"
        skip_artistic = rule.skip_artistic_grading if rule else False
        is_hidden = rule.hide_from_timeline if rule else False

        rgb_preview, _, _ = load_image_rgb(new_abs, max_dim=1920, prefer_raw_thumb=True)
        render_abs = self.paths.renders_dir / f"{photo_id}_builtin.jpg"
        self.paths.ensure_not_original(render_abs, new_abs)

        if self.grader is not None:
            grading_dict = self.grader.grade_and_render(
                rgb_preview,
                preset_id=preset_id,
                skip_artistic_grading=skip_artistic,
                faces=faces,
                output_render_path=render_abs,
                preview_max_dim=1920,
            )
        else:
            grading_dict = _default_grader(
                rgb_preview,
                preset_id=preset_id,
                skip_artistic_grading=skip_artistic,
                faces=faces,
                output_render_path=render_abs,
                preview_max_dim=1920,
            )

        return self.db.update_category_and_grading(
            photo_id,
            original_path=self.paths.to_rel(new_abs),
            category=target_category,
            is_hidden_timeline=is_hidden,
            active_preset=preset_id,
            active_engine="builtin",
            grading_json=grading_dict,
            render_path=self.paths.to_rel(render_abs),
            confidence=confidence,
        )

    def move_photo_category(self, photo_id: str, new_category: str) -> dict[str, Any]:
        """
        FR-104 界面拖拽纠偏闭环：
        1. 将物理原图从原目录移动至新分类目录；
        2. 更新数据库分类标签；
        3. 自动切换为新分类绑定的默认调色预设并重新渲染预览成片。
        """
        photo = self.db.get_photo(photo_id)
        if photo is None:
            raise KeyError(f"Photo not found: {photo_id}")

        cfg = self.reload_config()
        if new_category != cfg.pending_folder and get_category_rule(cfg, new_category) is None:
            raise ValueError(f"Unknown category: {new_category}")

        updated = self._relocate_and_regrade_photo(
            photo,
            new_category,
            cfg=cfg,
            confidence=1.0,
            faces=None,
        )
        self._emit("photo.recategorized", {"photo": updated, "previous_category": photo["category"]})
        return updated

    def reclassify_photo(self, photo_id: str) -> tuple[dict[str, Any], bool]:
        """使用最新分类器与提示词重新判别单张照片分类（必要时同步物理归档与默认调色）。"""
        photo = self.db.get_photo(photo_id)
        if photo is None:
            raise KeyError(f"Photo not found: {photo_id}")

        cfg = self.reload_config()
        orig_abs = self.paths.resolve_rel(photo["original_path"])
        if not orig_abs.is_file():
            raise FileNotFoundError(f"Original file missing on disk: {orig_abs}")

        rgb_preview, _, _ = load_image_rgb(orig_abs, max_dim=1920, prefer_raw_thumb=True)
        has_cam = bool((photo.get("camera_info") or {}).get("has_camera_exif"))
        if self.classifier is not None:
            cls_out = self.classifier.classify_rgb(rgb_preview, cfg, has_camera_exif=has_cam)
        else:
            cls_out = _default_classifier(rgb_preview, cfg, has_camera_exif=has_cam)

        if cls_out.category == photo["category"]:
            return photo, False

        updated = self._relocate_and_regrade_photo(
            photo,
            cls_out.category,
            cfg=cfg,
            confidence=cls_out.confidence,
            faces=cls_out.faces,
        )
        return updated, True
