"""SD 卡 / 可移动存储自动去重导入与 AI 初筛路由 (/api/sd-import)。"""

from __future__ import annotations

import asyncio
import platform
import subprocess
import threading
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core import IgnoredSdDevice, save_config

router = APIRouter(prefix="/api/sd-import", tags=["sd-import"])
_CONFIG_WRITE_LOCK = threading.Lock()
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class UpdateSdConfigRequest(BaseModel):
    enabled: bool | None = None
    scan_scope: Literal["dcim_only", "all_removable"] | None = None
    auto_culling_after_import: bool | None = None
    poll_interval_seconds: float | None = Field(default=None, ge=0.5, le=10.0)
    include_non_removable_usb: bool | None = None


class TriggerSdScanRequest(BaseModel):
    mount_path: str | None = None
    force_rehash: bool = False


class IgnoreSdDeviceRequest(BaseModel):
    card_fingerprint: str = Field(..., min_length=1, max_length=256)
    label: str = ""
    device_model: str = ""


class UnignoreSdDeviceRequest(BaseModel):
    card_fingerprint: str = Field(..., min_length=1, max_length=256)


class TriggerDirectoryScanRequest(BaseModel):
    directory_path: str = Field(..., min_length=1)
    force_rehash: bool = False
    run_culling: bool = True


def _is_loopback_request(request: Request) -> bool:
    client_host = (request.client.host if request.client else "").strip()
    if client_host not in _LOOPBACK_HOSTS:
        return False
    raw_xff = (request.headers.get("x-forwarded-for") or "").strip()
    if raw_xff:
        first_hop = raw_xff.split(",")[0].strip()
        if first_hop not in _LOOPBACK_HOSTS:
            return False
    return True


def _run_native_directory_picker() -> str | None:
    """唤起本机系统原生文件夹选择框；用户取消时返回 None。"""
    sys_name = platform.system()
    if sys_name == "Darwin":
        proc = subprocess.run(
            [
                "osascript",
                "-e",
                'POSIX path of (choose folder with prompt "选择要导入并 AI 初筛的文件夹")',
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            stderr = (proc.stderr or "").lower()
            if "cancel" in stderr or "-128" in stderr:
                return None
            raise RuntimeError((proc.stderr or "无法打开文件夹选择框").strip())
        picked = (proc.stdout or "").strip()
        if len(picked) > 1 and picked.endswith("/"):
            picked = picked.rstrip("/")
        return picked or None

    if sys_name == "Windows":
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$dlg.Description = '选择要导入并 AI 初筛的文件夹'; "
            "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }"
        )
        extra: dict[str, Any] = {}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW")
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
            **extra,
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or "无法打开 Windows 目录选择框").strip())
        picked = (proc.stdout or "").strip()
        return picked or None

    raise NotImplementedError("当前操作系统不支持原生目录选择对话框，请直接输入文件夹路径")


@router.get("/status")
def get_sd_import_status(request: Request) -> dict[str, Any]:
    """查询 SD 卡自动导入配置、当前挂载存储卡列表及实时/最近任务状态。"""
    runtime = request.app.state.runtime
    return runtime.sd_service.get_status()


@router.put("/config")
def update_sd_import_config(body: UpdateSdConfigRequest, request: Request) -> dict[str, Any]:
    """更新 SD 卡自动导入策略并持久化至 `.pixelflow/config.yaml`。"""
    runtime = request.app.state.runtime
    with _CONFIG_WRITE_LOCK:
        cfg = runtime.reload_config()
        sd_cfg = cfg.sd_auto_import

        if body.enabled is not None:
            sd_cfg.enabled = body.enabled
        if body.scan_scope is not None:
            sd_cfg.scan_scope = body.scan_scope
        if body.auto_culling_after_import is not None:
            sd_cfg.auto_culling_after_import = body.auto_culling_after_import
        if body.poll_interval_seconds is not None:
            sd_cfg.poll_interval_seconds = body.poll_interval_seconds
        if body.include_non_removable_usb is not None:
            sd_cfg.include_non_removable_usb = body.include_non_removable_usb

        save_config(cfg, runtime.paths.config_path)
        runtime.reload_config()
    runtime.sd_service.notify_config_updated()

    return {
        "config": runtime.config.sd_auto_import.model_dump(mode="json"),
        "status": runtime.sd_service.get_status(),
    }


@router.post("/scan")
def trigger_sd_scan(body: TriggerSdScanRequest, request: Request) -> dict[str, Any]:
    """手动触发一次 SD 卡扫描、去重导入与 AI 初筛流水线。"""
    runtime = request.app.state.runtime
    try:
        job = runtime.sd_service.trigger_scan_volume(
            body.mount_path,
            force_rehash=body.force_rehash,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job": job.to_dict()}


@router.post("/cancel")
def cancel_sd_scan(request: Request) -> dict[str, Any]:
    """中止当前正在进行的 SD 卡导入任务（已入库照片保持有效）。"""
    runtime = request.app.state.runtime
    cancelled = runtime.sd_service.cancel_active_job()
    status = runtime.sd_service.get_status()
    return {
        "cancelled": cancelled,
        "job": status.get("active_job") or status.get("last_job"),
    }


@router.post("/ignore")
def ignore_sd_device(body: IgnoreSdDeviceRequest, request: Request) -> dict[str, Any]:
    """将指定设备指纹加入自动导入忽略名单并持久化到 `config.yaml`。"""
    runtime = request.app.state.runtime
    fp = body.card_fingerprint.strip()
    with _CONFIG_WRITE_LOCK:
        cfg = runtime.reload_config()
        sd_cfg = cfg.sd_auto_import

        existing = next((d for d in sd_cfg.ignored_devices if d.card_fingerprint == fp), None)
        if existing is not None:
            if body.label.strip():
                existing.label = body.label.strip()
            if body.device_model.strip():
                existing.device_model = body.device_model.strip()
        else:
            sd_cfg.ignored_devices.append(
                IgnoredSdDevice(
                    card_fingerprint=fp,
                    label=body.label.strip(),
                    device_model=body.device_model.strip(),
                    ignored_at=datetime.now(timezone.utc).isoformat(),
                )
            )

        save_config(cfg, runtime.paths.config_path)
        runtime.reload_config()
    runtime.sd_service.notify_config_updated()

    return {
        "config": runtime.config.sd_auto_import.model_dump(mode="json"),
        "status": runtime.sd_service.get_status(),
    }


@router.post("/unignore")
def unignore_sd_device(body: UnignoreSdDeviceRequest, request: Request) -> dict[str, Any]:
    """将指定设备指纹移出忽略名单并恢复自动识别。"""
    runtime = request.app.state.runtime
    fp = body.card_fingerprint.strip()
    with _CONFIG_WRITE_LOCK:
        cfg = runtime.reload_config()
        sd_cfg = cfg.sd_auto_import

        sd_cfg.ignored_devices = [d for d in sd_cfg.ignored_devices if d.card_fingerprint != fp]
        save_config(cfg, runtime.paths.config_path)
        runtime.reload_config()
    runtime.sd_service.clear_auto_handled_for_fingerprint(fp)
    runtime.sd_service.notify_config_updated()

    return {
        "config": runtime.config.sd_auto_import.model_dump(mode="json"),
        "status": runtime.sd_service.get_status(),
    }


@router.post("/scan-directory")
def trigger_directory_scan(body: TriggerDirectoryScanRequest, request: Request) -> dict[str, Any]:
    """手动选定本地或外接目录，执行只读拷贝、两级去重与 AI 初筛。"""
    runtime = request.app.state.runtime
    try:
        job = runtime.sd_service.trigger_scan_directory(
            body.directory_path,
            force_rehash=body.force_rehash,
            run_culling=body.run_culling,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (NotADirectoryError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job": job.to_dict()}


@router.post("/pick-directory")
async def pick_directory(request: Request) -> dict[str, Any]:
    """仅限本机回环调用系统原生文件夹选择框，用户取消时返回 `{path: null, cancelled: true}`。"""
    if not _is_loopback_request(request):
        raise HTTPException(status_code=403, detail="仅本机桌面端可直接唤起系统目录选择框")
    try:
        picked = await asyncio.to_thread(_run_native_directory_picker)
    except NotImplementedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "path": picked,
        "cancelled": picked is None,
    }
