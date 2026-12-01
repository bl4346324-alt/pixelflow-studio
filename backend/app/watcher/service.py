"""基于 watchdog 的图库监听服务：支持写入防抖与内部归档移动屏蔽，防止死循环。"""

from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path
from typing import Any

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.core import WorkspacePaths

from .archiver import IngestionPipeline
from .metadata import is_supported_image

logger = logging.getLogger(__name__)


class _DebouncedImageHandler(FileSystemEventHandler):
    def __init__(self, service: "LibraryWatcherService") -> None:
        super().__init__()
        self.service = service

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self.service.schedule_path(Path(str(event.src_path)))

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory and hasattr(event, "dest_path"):
            self.service.schedule_path(Path(str(event.dest_path)))

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self.service.schedule_path(Path(str(event.src_path)))


class LibraryWatcherService:
    """后台监听根目录与 `Inbox_Mobile/`，防抖消费新入库照片。"""

    def __init__(self, paths: WorkspacePaths, pipeline: IngestionPipeline, debounce_seconds: float = 0.6) -> None:
        self.paths = paths
        self.pipeline = pipeline
        self.debounce_seconds = debounce_seconds
        self.pipeline.internal_move_hook = self.mark_internal_path

        self._observer: Observer | None = None
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._pending: dict[Path, float] = {}
        self._ignored: dict[Path, float] = {}
        self._wake_queue: queue.Queue[None] = queue.Queue()
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def mark_internal_path(self, path: Path, ttl_seconds: float = 5.0) -> None:
        resolved = path.resolve()
        with self._lock:
            self._ignored[resolved] = time.monotonic() + ttl_seconds

    def _is_ignored(self, path: Path) -> bool:
        resolved = path.resolve()
        if self.paths.is_in_pixelflow(resolved):
            return True
        if resolved.name.startswith(".") or resolved.name.endswith(".tmp"):
            return True
        now = time.monotonic()
        with self._lock:
            expired = [p for p, exp in self._ignored.items() if exp < now]
            for p in expired:
                self._ignored.pop(p, None)
            if resolved in self._ignored:
                return True
        return False

    def schedule_path(self, path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        if self._is_ignored(resolved):
            return
        if not is_supported_image(resolved):
            return
        # 若该文件路径已经在数据库中登记过原图路径，则无需重复入库
        try:
            rel = self.paths.to_rel(resolved)
            if self.pipeline.db.get_photo_by_original_path(rel) is not None:
                return
        except ValueError:
            return

        with self._lock:
            self._pending[resolved] = time.monotonic() + self.debounce_seconds
        self._wake_queue.put(None)

    def scan_inbox_and_root(self) -> list[dict[str, Any]]:
        """扫描根目录直放文件及 `Inbox_Mobile/` 中尚未入库的照片。"""
        results: list[dict[str, Any]] = []
        scan_dirs = [self.paths.root, self.paths.inbox_mobile_dir]
        seen: set[Path] = set()
        for folder in scan_dirs:
            if not folder.exists():
                continue
            for item in sorted(folder.iterdir()):
                if not item.is_file():
                    continue
                resolved = item.resolve()
                if resolved in seen or not is_supported_image(resolved):
                    continue
                seen.add(resolved)
                rel = self.paths.to_rel(resolved)
                if self.pipeline.db.get_photo_by_original_path(rel) is not None:
                    continue
                results.append(self.pipeline.ingest_file(resolved))
        return results

    def _wait_file_stable(self, path: Path, check_interval: float = 0.15) -> bool:
        if not path.exists() or not path.is_file():
            return False
        try:
            size1 = path.stat().st_size
            time.sleep(check_interval)
            if not path.exists():
                return False
            size2 = path.stat().st_size
            return size1 == size2 and size2 > 0
        except OSError:
            return False

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            ready_paths: list[Path] = []
            now = time.monotonic()
            with self._lock:
                for p, due in list(self._pending.items()):
                    if due <= now:
                        ready_paths.append(p)
                        self._pending.pop(p, None)

            for path in ready_paths:
                if self._stop_event.is_set():
                    break
                if self._is_ignored(path):
                    continue
                if not self._wait_file_stable(path):
                    if path.exists():
                        with self._lock:
                            self._pending[path] = time.monotonic() + self.debounce_seconds
                    continue
                try:
                    self.pipeline.ingest_file(path)
                except Exception as exc:  # pragma: no cover
                    logger.exception("Watcher failed to ingest %s: %s", path, exc)

            try:
                self._wake_queue.get(timeout=0.2)
            except queue.Empty:
                continue

    def start(self) -> None:
        if self._running:
            return
        self._stop_event.clear()
        handler = _DebouncedImageHandler(self)
        observer = Observer()
        observer.schedule(handler, str(self.paths.root), recursive=True)
        observer.start()
        self._observer = observer

        self._worker_thread = threading.Thread(target=self._worker_loop, name="pixelflow-watcher", daemon=True)
        self._worker_thread.start()
        self._running = True

    def stop(self) -> None:
        if not self._running:
            return
        self._stop_event.set()
        self._wake_queue.put(None)
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=3.0)
            self._observer = None
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=3.0)
            self._worker_thread = None
        self._running = False
