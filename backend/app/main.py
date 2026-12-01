"""FastAPI 服务与 WebSocket 实时事件总线入口。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    config_router,
    grading_router,
    photos_router,
    search_router,
    system_router,
    workspace_router,
)
from app.runtime import AppRuntime


def create_app(
    *,
    library_root: Path | str | None = None,
    enable_watcher: bool = True,
    defer_init: bool = False,
) -> FastAPI:
    """创建并装配完整的 PixelFlow Studio 后端 FastAPI 应用。"""
    runtime = AppRuntime(
        library_root=library_root,
        enable_watcher=enable_watcher,
        defer_init=defer_init,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await runtime.startup()
        try:
            yield
        finally:
            await runtime.shutdown()

    app = FastAPI(
        title="PixelFlow Studio Backend",
        version="0.1.0",
        description="本地智能分类与双引擎 AI 修图工作台后端服务",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "tauri://localhost",
            "https://tauri.localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(system_router)
    app.include_router(workspace_router)
    app.include_router(photos_router)
    app.include_router(grading_router)
    app.include_router(search_router)
    app.include_router(config_router)

    @app.websocket("/ws/events")
    async def websocket_events(websocket: WebSocket) -> None:
        await runtime.event_bus.connect(websocket)
        try:
            await websocket.send_json({"type": "ws.connected", "payload": {"library_root": str(runtime.library_root)}})
            while True:
                # 维持长连接并响应心跳 ping
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_json({"type": "pong"})
        except WebSocketDisconnect:
            runtime.event_bus.disconnect(websocket)
        except Exception:
            runtime.event_bus.disconnect(websocket)

    return app


app = create_app(defer_init=True)
