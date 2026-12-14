"""运行时上下文、WebSocket 事件总线与模块依赖编排中心。"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import WebSocket

from app.agent import (
    EnvCheckReport,
    PhotoshopAgentExecutor,
    async_check_environment,
    check_environment,
    load_agent_settings,
)
from app.classifier import OfflineSceneClassifier
from app.core import AppConfig, Database, WorkspacePaths, init_workspace, load_config
from app.grading import BuiltinGradingEngine
from app.watcher import IngestionPipeline, LibraryWatcherService, SdImportService

logger = logging.getLogger(__name__)


class WebSocketEventBus:
    """线程安全的 WebSocket 事件广播总线：支持从同步后台线程安全推送至 asyncio 客户端。"""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        with self._lock:
            self._connections.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        with self._lock:
            self._connections.discard(ws)

    async def _broadcast_async(self, message: dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._connections)
        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        if stale:
            with self._lock:
                for ws in stale:
                    self._connections.discard(ws)

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        message = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None

            if running_loop is loop:
                loop.create_task(self._broadcast_async(message))
            else:
                asyncio.run_coroutine_threadsafe(self._broadcast_async(message), loop)


class AppRuntime:
    """统一管理当前图库工作区、AI 分类器、双模调色引擎与目录监听器。"""

    def __init__(
        self,
        library_root: Path | str | None = None,
        *,
        enable_watcher: bool = True,
        defer_init: bool = False,
    ) -> None:
        default_root = Path(
            os.environ.get("PIXELFLOW_LIBRARY_ROOT") or (Path.home() / "Pictures" / "PixelFlow")
        )
        self.library_root = Path(library_root or default_root).expanduser().resolve()
        self.enable_watcher = enable_watcher
        self._initialized = False

        self.event_bus = WebSocketEventBus()
        self.classifier = OfflineSceneClassifier()
        self.grading_engine = BuiltinGradingEngine()

        self.paths: WorkspacePaths = WorkspacePaths.from_root(self.library_root)
        self.config: AppConfig
        self.db: Database
        self.pipeline: IngestionPipeline
        self.watcher: LibraryWatcherService
        self.agent_executor: PhotoshopAgentExecutor
        self.sd_service = SdImportService(self)
        self.last_env_report: EnvCheckReport | None = None
        self._env_check_task: asyncio.Task[EnvCheckReport] | None = None

        if not defer_init:
            self._init_workspace_components(self.library_root)

    def _init_workspace_components(self, root: Path) -> None:
        paths, config, db = init_workspace(root)
        self.library_root = paths.root
        self.paths = paths
        self.config = config
        self.db = db

        self.pipeline = IngestionPipeline(
            paths,
            db,
            config=config,
            classifier=self.classifier,
            grader=self.grading_engine,
            event_publisher=self.event_bus.publish,
        )
        self.watcher = LibraryWatcherService(
            paths,
            self.pipeline,
            debounce_seconds=config.watch_debounce_seconds,
        )
        self.agent_executor = PhotoshopAgentExecutor(
            paths,
            self.grading_engine,
            event_publisher=self.event_bus.publish,
        )
        self._initialized = True

    def reload_config(self) -> AppConfig:
        self.config = load_config(self.paths.config_path)
        self.pipeline._config = self.config
        self.watcher.debounce_seconds = self.config.watch_debounce_seconds
        return self.config

    def switch_library_root(self, new_root: Path | str, *, start_watcher: bool | None = None) -> WorkspacePaths:
        self.watcher.stop()
        self.sd_service.begin_workspace_switch()
        try:
            self._init_workspace_components(Path(new_root).expanduser().resolve())
            should_watch = self.enable_watcher if start_watcher is None else start_watcher
            if should_watch:
                self.watcher.start()
            return self.paths
        finally:
            self.sd_service.end_workspace_switch()

    async def _warm_env_report(self) -> EnvCheckReport:
        agent_cfg = load_agent_settings(self.paths.pixelflow_dir)
        report = await async_check_environment(
            custom_agent_path=agent_cfg.agent_desktop_path or None,
            custom_photoshop_path=agent_cfg.photoshop_path or None,
        )
        self.last_env_report = report
        return report

    async def ensure_env_report(self, *, refresh: bool = False) -> EnvCheckReport:
        if not refresh and self.last_env_report is not None:
            return self.last_env_report
        if not refresh and self._env_check_task is not None and not self._env_check_task.done():
            return await asyncio.shield(self._env_check_task)
        return await self._warm_env_report()

    async def startup(self) -> None:
        if not self._initialized:
            self._init_workspace_components(self.library_root)
        self.event_bus.bind_loop(asyncio.get_running_loop())
        if self.enable_watcher:
            self.watcher.start()
            self.sd_service.start()
        # FR-300 后台异步预热探测，不阻塞 FastAPI lifespan 端口监听与首屏 /api/health
        if self._env_check_task is None or self._env_check_task.done():
            self._env_check_task = asyncio.create_task(self._warm_env_report())

    async def shutdown(self) -> None:
        if self._env_check_task is not None and not self._env_check_task.done():
            self._env_check_task.cancel()
            try:
                await self._env_check_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self.sd_service.stop()
        if self._initialized:
            self.watcher.stop()

    def refresh_env_report(self) -> EnvCheckReport:
        agent_cfg = load_agent_settings(self.paths.pixelflow_dir)
        self.last_env_report = check_environment(
            custom_agent_path=agent_cfg.agent_desktop_path or None,
            custom_photoshop_path=agent_cfg.photoshop_path or None,
        )
        return self.last_env_report
