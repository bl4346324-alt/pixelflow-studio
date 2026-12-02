"""系统健康检查与 FR-300 本地执行环境自检路由。"""

from __future__ import annotations

import ipaddress
import os
import platform
import re
import socket
import subprocess
import threading
import time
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

_LAN_NETWORKS = (
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("100.64.0.0/10"),  # Tailscale / CGNAT 虚拟组网网段
)
_LAN_CACHE_LOCK = threading.Lock()
_LAN_CACHE_IPS: list[str] = []
_LAN_CACHE_AT = 0.0
_LAN_CACHE_TTL = 15.0


def _is_usable_lan_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return addr.version == 4 and any(addr in net for net in _LAN_NETWORKS)


def _ip_sort_key(ip_str: str) -> tuple[int, str]:
    if ip_str.startswith("192.168."):
        return (0, ip_str)
    if ip_str.startswith("10."):
        return (1, ip_str)
    if ip_str.startswith("172."):
        return (2, ip_str)
    return (3, ip_str)


def detect_lan_ips() -> list[str]:
    """快速探测本机局域网 / Tailscale IPv4 地址（避开 TUN 代理假 IP 与阻塞性 mDNS 查询）。"""
    now = time.monotonic()
    with _LAN_CACHE_LOCK:
        if _LAN_CACHE_AT > 0 and (now - _LAN_CACHE_AT) < _LAN_CACHE_TTL:
            return list(_LAN_CACHE_IPS)

    candidates: set[str] = set()
    sys_name = platform.system()

    # 1) 网卡表提取（Windows/macOS/Linux 均在数毫秒内返回，无网络阻塞）
    cmd_args: list[str] | None = None
    if sys_name == "Darwin":
        cmd_args = ["ifconfig"]
    elif sys_name == "Linux":
        cmd_args = ["ip", "-4", "-o", "addr", "show", "scope", "global"]
    elif sys_name == "Windows":
        cmd_args = ["ipconfig"]

    if cmd_args:
        try:
            extra_kwargs: dict[str, Any] = {}
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                extra_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW")
            out = subprocess.check_output(cmd_args, text=True, timeout=1.0, errors="ignore", **extra_kwargs)
            if sys_name == "Windows":
                for line in out.splitlines():
                    low = line.lower()
                    if "ipv4" in low or "ip address" in low:
                        for match in re.findall(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line):
                            if _is_usable_lan_ip(match):
                                candidates.add(match)
            else:
                for match in re.findall(r"\binet\s+(\d{1,3}(?:\.\d{1,3}){3})(?:/|\b)", out):
                    if _is_usable_lan_ip(match):
                        candidates.add(match)
        except Exception:
            pass

    # 2) UDP 路由表探测兜底（Linux 无 iproute2 时也能拿到出口网卡 IP）
    for probe_target in ("192.168.1.1", "10.0.0.1", "100.100.100.100", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe_target, 80))
                ip_str = s.getsockname()[0]
                if _is_usable_lan_ip(ip_str):
                    candidates.add(ip_str)
        except OSError:
            pass

    ordered = sorted(candidates, key=_ip_sort_key)
    with _LAN_CACHE_LOCK:
        globals()["_LAN_CACHE_IPS"] = ordered
        globals()["_LAN_CACHE_AT"] = time.monotonic()
    return ordered


def detect_lan_urls(port: int = 8000) -> list[str]:
    return [f"http://{ip}:{port}" for ip in detect_lan_ips()]


class OpenSettingsRequest(BaseModel):
    uri: str


@router.get("/health")
def health_check(request: Request) -> dict:
    runtime = request.app.state.runtime
    raw_port = os.environ.get("PIXELFLOW_PORT")
    port = int(raw_port) if raw_port and raw_port.isdigit() else (request.url.port or 8000)
    return {
        "status": "ok",
        "library_root": str(runtime.library_root),
        "watcher_running": runtime.watcher.is_running,
        "classifier": runtime.classifier.status,
        "lan_urls": detect_lan_urls(port),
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
