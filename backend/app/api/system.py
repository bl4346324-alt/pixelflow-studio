"""系统健康检查与 FR-300 本地执行环境自检路由。"""

from __future__ import annotations

import platform
import subprocess

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.agent import (
    AgentSettingsUpdate,
    EnvCheckReport,
    VLMClient,
    async_check_environment,
    load_agent_settings,
    save_agent_settings,
    to_public_agent_settings,
)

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
        cfg = load_agent_settings(runtime.paths.pixelflow_dir)
        runtime.last_env_report = await async_check_environment(
            custom_agent_path=cfg.agent_desktop_path or None,
            custom_photoshop_path=cfg.photoshop_path or None,
        )
    return runtime.last_env_report


@router.post("/system/env-check/refresh", response_model=EnvCheckReport)
async def refresh_env_check(request: Request) -> EnvCheckReport:
    runtime = request.app.state.runtime
    cfg = load_agent_settings(runtime.paths.pixelflow_dir)
    runtime.last_env_report = await async_check_environment(
        custom_agent_path=cfg.agent_desktop_path or None,
        custom_photoshop_path=cfg.photoshop_path or None,
    )
    return runtime.last_env_report


@router.get("/system/agent-config")
def get_agent_config(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    cfg = load_agent_settings(runtime.paths.pixelflow_dir)
    return to_public_agent_settings(cfg)


@router.put("/system/agent-config")
async def update_agent_config(body: AgentSettingsUpdate, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    cfg = load_agent_settings(runtime.paths.pixelflow_dir)

    if body.provider is not None:
        cfg.provider = body.provider
    if body.model is not None:
        cfg.model = body.model.strip()
    if body.base_url is not None:
        cfg.base_url = body.base_url.strip()
    if body.clear_api_key:
        cfg.api_key = ""
    elif body.api_key is not None and body.api_key.strip():
        cfg.api_key = body.api_key.strip()
    if body.agent_desktop_path is not None:
        cfg.agent_desktop_path = body.agent_desktop_path.strip()
    if body.photoshop_path is not None:
        cfg.photoshop_path = body.photoshop_path.strip()
    if body.use_screenshots is not None:
        cfg.use_screenshots = body.use_screenshots
    if body.headed_mode is not None:
        cfg.headed_mode = body.headed_mode
    if body.max_steps is not None:
        cfg.max_steps = body.max_steps
    if body.step_timeout_seconds is not None:
        cfg.step_timeout_seconds = body.step_timeout_seconds

    saved = save_agent_settings(runtime.paths.pixelflow_dir, cfg)
    runtime.last_env_report = await async_check_environment(
        custom_agent_path=saved.agent_desktop_path or None,
        custom_photoshop_path=saved.photoshop_path or None,
    )
    return {
        "config": to_public_agent_settings(saved),
        "env_report": runtime.last_env_report.model_dump(mode="json"),
    }


@router.post("/system/agent-config/test-vlm")
def test_agent_vlm_connection(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    cfg = load_agent_settings(runtime.paths.pixelflow_dir)
    return VLMClient().test_connection(cfg)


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
