"""FastAPI 服务与 WebSocket 实时事件总线入口。"""

from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api import (
    config_router,
    grading_router,
    photos_router,
    search_router,
    system_router,
    workspace_router,
)
from app.core import get_backend_root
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
        version="0.1.7",
        description="本地智能分类与双引擎 AI 修图工作台后端服务",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    cors_kwargs: dict[str, object] = {
        "allow_origins": [
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ],
        "allow_origin_regex": (
            r"^https?://("
            r"localhost|127\.0\.0\.1|tauri\.localhost|"
            r"192\.168\.\d+\.\d+|"
            r"10\.\d+\.\d+\.\d+|"
            r"172\.(?:1[6-9]|2\d|3[0-1])\.\d+\.\d+|"
            r"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+|"
            r"[a-zA-Z0-9-]+\.local|"
            r"[a-zA-Z0-9.-]+\.ts\.net"
            r")(:\d+)?$"
        ),
        "allow_credentials": True,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
    }
    if "allow_private_network" in inspect.signature(CORSMiddleware.__init__).parameters:
        cors_kwargs["allow_private_network"] = True
    else:
        @app.middleware("http")
        async def allow_private_network_middleware(request, call_next):
            response = await call_next(request)
            if request.headers.get("access-control-request-private-network", "").lower() == "true":
                response.headers["Access-Control-Allow-Private-Network"] = "true"
            return response

    app.add_middleware(CORSMiddleware, **cors_kwargs)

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

    dist_candidates = [
        get_backend_root() / "frontend_dist",
        get_backend_root().parent / "frontend" / "dist",
    ]
    dist_dir = next((d for d in dist_candidates if (d / "index.html").is_file()), None)
    if dist_dir is not None:
        resolved_dist = dist_dir.resolve()

        @app.get("/", include_in_schema=False)
        async def serve_spa_index() -> FileResponse:
            return FileResponse(resolved_dist / "index.html")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa_fallback(full_path: str) -> FileResponse:
            if full_path in {"api", "ws", "docs", "redoc", "openapi.json"} or full_path.startswith(("api/", "ws/")):
                raise HTTPException(status_code=404, detail="Not Found")
            candidate = (resolved_dist / full_path).resolve()
            if (
                resolved_dist in candidate.parents
                and candidate.is_file()
            ):
                return FileResponse(candidate)
            return FileResponse(resolved_dist / "index.html")

    return app


app = create_app(defer_init=True)
