"""SD 卡 / 可移动存储自动去重导入与 AI 初筛路由 (/api/sd-import)。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core import save_config

router = APIRouter(prefix="/api/sd-import", tags=["sd-import"])


class UpdateSdConfigRequest(BaseModel):
    enabled: bool | None = None
    scan_scope: Literal["dcim_only", "all_removable"] | None = None
    auto_culling_after_import: bool | None = None
    poll_interval_seconds: float | None = Field(default=None, ge=0.5, le=10.0)
    include_non_removable_usb: bool | None = None


class TriggerSdScanRequest(BaseModel):
    mount_path: str | None = None
    force_rehash: bool = False


@router.get("/status")
def get_sd_import_status(request: Request) -> dict[str, Any]:
    """查询 SD 卡自动导入配置、当前挂载存储卡列表及实时/最近任务状态。"""
    runtime = request.app.state.runtime
    return runtime.sd_service.get_status()


@router.put("/config")
def update_sd_import_config(body: UpdateSdConfigRequest, request: Request) -> dict[str, Any]:
    """更新 SD 卡自动导入策略并持久化至 `.pixelflow/config.yaml`。"""
    runtime = request.app.state.runtime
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
