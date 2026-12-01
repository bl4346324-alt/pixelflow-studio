"""图库工作区初始化器：创建物理目录树、预留远期同步位并初始化数据库与配置。"""

from __future__ import annotations

from pathlib import Path

from .config import AppConfig, load_config
from .database import Database
from .paths import WorkspacePaths

DEFAULT_STIGNORE = """# PixelFlow Studio Syncthing Filter Rules (Phase 5 Reserved)
# Ignore large RAW originals and heavy PSD project files during mobile sync
(?i)*.arw
(?i)*.cr2
(?i)*.cr3
(?i)*.nef
(?i)*.raf
(?i)*.dng
(?i)*.psd
.pixelflow/library.db-wal
.pixelflow/library.db-shm
"""


def init_workspace(library_root: Path | str) -> tuple[WorkspacePaths, AppConfig, Database]:
    """初始化标准物理目录规范、`config.yaml` 与 `library.db`。"""
    paths = WorkspacePaths.from_root(library_root)

    for directory in (
        paths.root,
        paths.pixelflow_dir,
        paths.thumbnails_dir,
        paths.renders_dir,
        paths.tasks_dir,
        paths.projects_dir,
        paths.inbox_mobile_dir,
        paths.pending_dir,
        paths.archive_screenshots_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    if not paths.stignore_path.exists():
        paths.stignore_path.write_text(DEFAULT_STIGNORE, encoding="utf-8")

    config = load_config(paths.config_path)
    db = Database(paths.db_path)
    return paths, config, db
