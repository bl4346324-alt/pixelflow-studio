"""自定义分类配置与参数规则 CRUD 路由 (FR-105)。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core import CategoryRule, save_config

router = APIRouter(prefix="/api/config", tags=["config"])


class UpdateSettingsRequest(BaseModel):
    confidence_threshold: float | None = Field(default=None, ge=0.05, le=0.95)
    face_area_threshold: float | None = Field(default=None, ge=0.002, le=0.5)
    default_engine: Literal["builtin", "agent_ps"] | None = None
    ps_timeout_seconds: int | None = Field(default=None, ge=5, le=300)


@router.get("")
def get_app_config(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    return runtime.config.model_dump(mode="json")


@router.put("")
def update_app_settings(body: UpdateSettingsRequest, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    cfg = runtime.config
    if body.confidence_threshold is not None:
        cfg.confidence_threshold = body.confidence_threshold
    if body.face_area_threshold is not None:
        cfg.face_area_threshold = body.face_area_threshold
    if body.default_engine is not None:
        cfg.default_engine = body.default_engine
    if body.ps_timeout_seconds is not None:
        cfg.ps_timeout_seconds = body.ps_timeout_seconds

    save_config(cfg, runtime.paths.config_path)
    runtime.reload_config()
    return cfg.model_dump(mode="json")


@router.post("/categories")
def upsert_category_rule(rule: CategoryRule, request: Request) -> dict[str, Any]:
    """FR-105 新增或更新自定义场景分类、提示词、目录名与默认调色预设。"""
    runtime = request.app.state.runtime
    cfg = runtime.config

    existing_idx = next((i for i, c in enumerate(cfg.categories) if c.name == rule.name), None)
    if existing_idx is not None:
        # 保留内置标记防误删
        rule.builtin = cfg.categories[existing_idx].builtin
        cfg.categories[existing_idx] = rule
    else:
        cfg.categories.append(rule)

    save_config(cfg, runtime.paths.config_path)
    runtime.reload_config()
    return {"categories": [c.model_dump(mode="json") for c in cfg.categories]}


@router.delete("/categories/{category_name}")
def delete_category_rule(category_name: str, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    cfg = runtime.config
    target = next((c for c in cfg.categories if c.name == category_name), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Category not found")
    if target.builtin:
        raise HTTPException(status_code=400, detail="Built-in category cannot be deleted")

    cfg.categories = [c for c in cfg.categories if c.name != category_name]
    save_config(cfg, runtime.paths.config_path)
    runtime.reload_config()
    return {"categories": [c.model_dump(mode="json") for c in cfg.categories]}
