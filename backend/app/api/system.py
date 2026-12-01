"""系统健康检查与 FR-300 本地执行环境自检路由。"""

from __future__ import annotations

import platform
import subprocess

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.agent import EnvCheckReport, async_check_environment

router = APIRouter(prefix="/api", tags=["system"])


class OpenSettingsRequest(BaseModel):
    uri: str


@router.get("/health")
def health_check(request: Request) -> dict:
    runtime = request.app.state.runtime
    return {
        "status": "ok",
        "library_root": str(runtime.library_root),
        "watcher_running": runtime.watcher.is_running,
        "classifier": runtime.classifier.status,
    }


@router.get("/system/env-check", response_model=EnvCheckReport)
async def get_env_check(request: Request, refresh: bool = False) -> EnvCheckReport:
    runtime = request.app.state.runtime
    if refresh or runtime.last_env_report is None:
        runtime.last_env_report = await async_check_environment()
    return runtime.last_env_report


@router.post("/system/env-check/refresh", response_model=EnvCheckReport)
async def refresh_env_check(request: Request) -> EnvCheckReport:
    runtime = request.app.state.runtime
    runtime.last_env_report = await async_check_environment()
    return runtime.last_env_report


@router.post("/system/open-settings")
def open_system_settings(body: OpenSettingsRequest) -> dict:
    """FR-300 授权跳转入口（严格白名单校验 macOS System Settings URI）。"""
    allowed_prefixes = ("x-apple.systempreferences:com.apple.preference.security?",)
    if not body.uri.startswith(allowed_prefixes):
        raise HTTPException(status_code=400, detail="Unsupported settings URI")
    if platform.system() != "Darwin":
        raise HTTPException(status_code=400, detail="System Settings deep link is only supported on macOS")
    subprocess.Popen(["open", body.uri])
    return {"opened": True, "uri": body.uri}
