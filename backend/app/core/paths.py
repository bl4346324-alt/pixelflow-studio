"""路径与工作区边界管理：确保所有路径相对图库根目录可控、隔离衍生区与只读原图。"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


def get_backend_root() -> Path:
    """获取 backend 根目录（兼容开发环境与 PyInstaller Sidecar 打包环境）。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parents[2]


def get_assets_dir() -> Path:
    return get_backend_root() / "assets"


def get_models_dir() -> Path:
    return get_assets_dir() / "models"


def get_luts_dir() -> Path:
    return get_assets_dir() / "luts"


@dataclass(frozen=True)
class WorkspacePaths:
    """图库根目录及 `.pixelflow/` 隐藏工作区的标准路径集合。"""

    root: Path
    pixelflow_dir: Path
    db_path: Path
    config_path: Path
    thumbnails_dir: Path
    renders_dir: Path
    tasks_dir: Path
    projects_dir: Path
    inbox_mobile_dir: Path
    stignore_path: Path
    pending_dir: Path
    archive_screenshots_dir: Path

    @classmethod
    def from_root(cls, root: Path | str) -> "WorkspacePaths":
        resolved_root = Path(root).expanduser().resolve()
        pf = resolved_root / ".pixelflow"
        return cls(
            root=resolved_root,
            pixelflow_dir=pf,
            db_path=pf / "library.db",
            config_path=pf / "config.yaml",
            thumbnails_dir=pf / "thumbnails",
            renders_dir=pf / "renders",
            tasks_dir=pf / "tasks",
            projects_dir=pf / "projects",
            inbox_mobile_dir=resolved_root / "Inbox_Mobile",
            stignore_path=resolved_root / ".stignore",
            pending_dir=resolved_root / "待确认",
            archive_screenshots_dir=resolved_root / "归档" / "截图与文档",
        )

    def to_rel(self, path: Path | str) -> str:
        """将绝对路径转为相对图库根目录的 POSIX 路径。"""
        abs_path = Path(path).resolve()
        rel = abs_path.relative_to(self.root)
        return rel.as_posix()

    def resolve_rel(self, rel_path: str) -> Path:
        """安全解析相对图库根目录的路径，严禁目录穿越。"""
        candidate = (self.root / rel_path).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError(f"Unsafe path escapes library root: {rel_path}")
        return candidate

    def is_in_pixelflow(self, path: Path) -> bool:
        resolved = path.resolve()
        return resolved == self.pixelflow_dir or self.pixelflow_dir in resolved.parents

    def ensure_not_original(self, target_path: Path, original_rel_or_abs: str | Path) -> None:
        """NFR 安全底线：禁止向任何原图路径执行写入覆盖。"""
        target_resolved = target_path.resolve()
        orig = Path(original_rel_or_abs)
        if not orig.is_absolute():
            orig = self.resolve_rel(str(original_rel_or_abs))
        else:
            orig = orig.resolve()
        if target_resolved == orig:
            raise PermissionError(f"Forbidden write to read-only original file: {orig}")
