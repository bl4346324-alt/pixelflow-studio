"""FR-300 本地执行环境与依赖自检：异步探测 agent-desktop、Photoshop/Darktable 与系统权限 (<300ms)。"""

from __future__ import annotations

import asyncio
import ctypes
import importlib.util
import os
import platform
import plistlib
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class HostAppInfo(BaseModel):
    name: str
    kind: Literal["photoshop", "darktable"]
    installed: bool
    path: str | None = None
    version: str | None = None


class AgentDesktopInfo(BaseModel):
    installed: bool
    path: str | None = None
    version: str | None = None
    channel: str | None = None


class PermissionCheck(BaseModel):
    key: Literal["automation", "accessibility", "screen_recording"]
    label: str
    status: Literal["granted", "denied", "unknown", "not_applicable"]
    settings_uri: str | None = None
    detail: str


class EnvCheckReport(BaseModel):
    ready: bool
    badge: Literal["ready", "agent_missing", "host_missing", "permission_missing"]
    badge_label: str
    platform: str
    agent_desktop: AgentDesktopInfo
    host_apps: list[HostAppInfo] = Field(default_factory=list)
    preferred_host: HostAppInfo | None = None
    permissions: list[PermissionCheck] = Field(default_factory=list)
    guidance: list[str] = Field(default_factory=list)
    elapsed_ms: float
    checked_at: str


def _detect_agent_desktop(custom_path: str | None = None) -> AgentDesktopInfo:
    candidates: list[str] = []
    if custom_path and custom_path.strip():
        custom_candidate = Path(custom_path.strip()).expanduser()
        if custom_candidate.is_file():
            candidates.append(str(custom_candidate.resolve()))
        else:
            found = shutil.which(custom_path.strip())
            if found:
                candidates.append(found)

    which_bin = shutil.which("agent-desktop")
    if which_bin:
        candidates.append(which_bin)

    for extra in (
        Path.home() / ".local" / "bin" / "agent-desktop",
        Path.home() / "AppData" / "Roaming" / "npm" / "agent-desktop.cmd",
        Path("/opt/homebrew/bin/agent-desktop"),
        Path("/usr/local/bin/agent-desktop"),
    ):
        if extra.is_file():
            candidates.append(str(extra))

    if candidates:
        bin_path = candidates[0]
        version = None
        try:
            proc = subprocess.run(
                [bin_path, "--version"],
                capture_output=True,
                text=True,
                timeout=0.12,
                check=False,
            )
            out = (proc.stdout or proc.stderr or "").strip()
            if out:
                version = out.splitlines()[0][:64]
        except Exception:
            pass
        return AgentDesktopInfo(installed=True, path=bin_path, version=version, channel="cli")

    spec = importlib.util.find_spec("agent_desktop")
    if spec is not None:
        return AgentDesktopInfo(
            installed=True,
            path=spec.origin,
            version=None,
            channel="python_module",
        )

    return AgentDesktopInfo(installed=False, path=None, version=None, channel=None)


def _read_macos_app_version(app_path: Path) -> str | None:
    plist_path = app_path / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return None
    try:
        with plist_path.open("rb") as fh:
            data = plistlib.load(fh)
        return str(data.get("CFBundleShortVersionString") or data.get("CFBundleVersion") or "") or None
    except Exception:
        return None


def _detect_hosts_macos(custom_ps_path: str | None = None) -> list[HostAppInfo]:
    hosts: list[HostAppInfo] = []
    search_roots = [Path("/Applications"), Path.home() / "Applications"]

    photoshop_found: Path | None = None
    darktable_found: Path | None = None

    if custom_ps_path and custom_ps_path.strip():
        custom_p = Path(custom_ps_path.strip()).expanduser()
        if custom_p.exists():
            photoshop_found = custom_p

    if photoshop_found is None:
        for root in search_roots:
            if not root.is_dir():
                continue
            try:
                with os.scandir(root) as it:
                    for entry in it:
                        name_lower = entry.name.lower()
                        if entry.is_dir() and "adobe photoshop" in name_lower:
                            # 可能是文件夹 `/Applications/Adobe Photoshop 2025/Adobe Photoshop 2025.app` 或直接 `.app`
                            p = Path(entry.path)
                            if p.suffix.lower() == ".app":
                                photoshop_found = p
                            else:
                                for child in p.iterdir():
                                    if child.suffix.lower() == ".app" and "photoshop" in child.name.lower():
                                        photoshop_found = child
                                        break
                        elif entry.is_dir() and name_lower == "darktable.app":
                            darktable_found = Path(entry.path)
            except OSError:
                continue

    # 若常见目录未命中，用极短超时 mdfind 兜底探测（确保总体仍 < 300ms）
    if photoshop_found is None:
        try:
            proc = subprocess.run(
                ["mdfind", "kMDItemCFBundleIdentifier == 'com.adobe.Photoshop'"],
                capture_output=True,
                text=True,
                timeout=0.14,
                check=False,
            )
            for line in (proc.stdout or "").splitlines():
                candidate = Path(line.strip())
                if candidate.exists() and candidate.suffix.lower() == ".app":
                    photoshop_found = candidate
                    break
        except Exception:
            pass

    if photoshop_found is not None:
        hosts.append(
            HostAppInfo(
                name="Adobe Photoshop",
                kind="photoshop",
                installed=True,
                path=str(photoshop_found),
                version=_read_macos_app_version(photoshop_found),
            )
        )
    else:
        hosts.append(HostAppInfo(name="Adobe Photoshop", kind="photoshop", installed=False))

    if darktable_found is not None:
        hosts.append(
            HostAppInfo(
                name="Darktable",
                kind="darktable",
                installed=True,
                path=str(darktable_found),
                version=_read_macos_app_version(darktable_found),
            )
        )
    else:
        hosts.append(HostAppInfo(name="Darktable", kind="darktable", installed=False))

    return hosts


def _detect_hosts_windows(custom_ps_path: str | None = None) -> list[HostAppInfo]:
    hosts: list[HostAppInfo] = []
    ps_path: Path | None = None
    dt_path: Path | None = None

    if custom_ps_path and custom_ps_path.strip():
        custom_p = Path(custom_ps_path.strip()).expanduser()
        if custom_p.is_file():
            ps_path = custom_p

    if ps_path is None:
        try:
            import winreg  # type: ignore[import-not-found]

            for reg_path in (
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe",
                r"SOFTWARE\Adobe\Photoshop",
            ):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as key:
                        val, _ = winreg.QueryValueEx(key, "")
                        if val and Path(val).exists():
                            ps_path = Path(val)
                            break
                except OSError:
                    continue
        except ImportError:
            pass

    if ps_path is None:
        adobe_dir = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Adobe"
        if adobe_dir.is_dir():
            for d in sorted(adobe_dir.glob("Adobe Photoshop*"), reverse=True):
                exe = d / "Photoshop.exe"
                if exe.is_file():
                    ps_path = exe
                    break

    dt_candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "darktable" / "bin" / "darktable.exe"
    if dt_candidate.is_file():
        dt_path = dt_candidate

    hosts.append(
        HostAppInfo(
            name="Adobe Photoshop",
            kind="photoshop",
            installed=ps_path is not None,
            path=str(ps_path) if ps_path else None,
        )
    )
    hosts.append(
        HostAppInfo(
            name="Darktable",
            kind="darktable",
            installed=dt_path is not None,
            path=str(dt_path) if dt_path else None,
        )
    )
    return hosts


def _detect_macos_permissions(photoshop_installed: bool) -> list[PermissionCheck]:
    ax_status: Literal["granted", "denied", "unknown"] = "unknown"
    try:
        app_svc = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        app_svc.AXIsProcessTrusted.restype = ctypes.c_bool
        ax_status = "granted" if app_svc.AXIsProcessTrusted() else "denied"
    except Exception:
        ax_status = "unknown"

    sr_status: Literal["granted", "denied", "unknown"] = "unknown"
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        sr_status = "granted" if cg.CGPreflightScreenCaptureAccess() else "denied"
    except Exception:
        sr_status = "unknown"

    # Automation (AppleEvents) 权限受 macOS TCC 保护，未运行时不应强行拉起 PS 弹窗
    auto_status: Literal["granted", "denied", "unknown", "not_applicable"] = (
        "unknown" if photoshop_installed else "not_applicable"
    )
    auto_detail = (
        "首次向 Adobe Photoshop 发送 AppleEvents 时由 macOS 授权，或在隐私设置中预先开启"
        if photoshop_installed
        else "尚未检测到 Adobe Photoshop，待安装宿主软件后校验自动化权限"
    )

    return [
        PermissionCheck(
            key="automation",
            label="自动化控制 (Automation)",
            status=auto_status,
            settings_uri="x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
            detail=auto_detail,
        ),
        PermissionCheck(
            key="accessibility",
            label="辅助功能 (Accessibility)",
            status=ax_status,
            settings_uri="x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
            detail="用于 GUI 视觉兜底时模拟键鼠操作" if ax_status != "granted" else "已授予辅助功能控制权限",
        ),
        PermissionCheck(
            key="screen_recording",
            label="屏幕录制 (Screen Recording)",
            status=sr_status,
            settings_uri="x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
            detail="用于第三方面板弹窗时的视觉截图定位" if sr_status != "granted" else "已授予屏幕录制权限",
        ),
    ]


def check_environment(
    *,
    custom_agent_path: str | None = None,
    custom_photoshop_path: str | None = None,
) -> EnvCheckReport:
    """同步执行 FR-300 本地依赖与权限自检，常规耗时 < 80ms。"""
    t0 = time.perf_counter()
    sys_name = platform.system()

    agent_info = _detect_agent_desktop(custom_agent_path)
    if sys_name == "Darwin":
        hosts = _detect_hosts_macos(custom_photoshop_path)
    elif sys_name == "Windows":
        hosts = _detect_hosts_windows(custom_photoshop_path)
    else:
        ps_custom = Path(custom_photoshop_path).expanduser() if custom_photoshop_path else None
        hosts = [
            HostAppInfo(
                name="Adobe Photoshop",
                kind="photoshop",
                installed=bool(ps_custom and ps_custom.exists()),
                path=str(ps_custom) if (ps_custom and ps_custom.exists()) else None,
            ),
            HostAppInfo(
                name="Darktable",
                kind="darktable",
                installed=shutil.which("darktable") is not None,
                path=shutil.which("darktable"),
            ),
        ]

    ps_host = next((h for h in hosts if h.kind == "photoshop" and h.installed), None)
    dt_host = next((h for h in hosts if h.kind == "darktable" and h.installed), None)
    preferred_host = ps_host or dt_host

    if sys_name == "Darwin":
        permissions = _detect_macos_permissions(ps_host is not None)
    else:
        permissions = [
            PermissionCheck(
                key="automation",
                label="COM / 脚本自动化",
                status="not_applicable",
                detail="非 macOS 平台无需 TCC 隐私授权",
            )
        ]

    guidance: list[str] = []
    if not agent_info.installed:
        badge: Literal["ready", "agent_missing", "host_missing", "permission_missing"] = "agent_missing"
        badge_label = "未安装 Agent"
        ready = False
        guidance.append("未检测到 `agent-desktop` 组件，请安装配置或先使用内置极速渲染引擎 A。")
    elif ps_host is None:
        badge = "host_missing"
        badge_label = "未检测到 Photoshop"
        ready = False
        guidance.append("未在本机检测到 Adobe Photoshop，请确认安装路径或切换至引擎 A。")
    elif any(p.status == "denied" for p in permissions):
        badge = "permission_missing"
        badge_label = "缺少系统权限"
        ready = False
        for p in permissions:
            if p.status == "denied":
                guidance.append(f"请在 macOS 系统设置中授予「{p.label}」权限。")
    else:
        badge = "ready"
        badge_label = "已就绪"
        ready = True

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return EnvCheckReport(
        ready=ready,
        badge=badge,
        badge_label=badge_label,
        platform=sys_name,
        agent_desktop=agent_info,
        host_apps=hosts,
        preferred_host=preferred_host,
        permissions=permissions,
        guidance=guidance,
        elapsed_ms=elapsed_ms,
        checked_at=datetime.now(timezone.utc).isoformat(),
    )


async def async_check_environment(
    *,
    custom_agent_path: str | None = None,
    custom_photoshop_path: str | None = None,
) -> EnvCheckReport:
    """异步包装器，避免阻塞 FastAPI 事件循环。"""
    return await asyncio.to_thread(
        check_environment,
        custom_agent_path=custom_agent_path,
        custom_photoshop_path=custom_photoshop_path,
    )
