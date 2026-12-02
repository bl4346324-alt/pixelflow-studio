"""调色方案库 (FR-201)、AI 动态算参 (FR-202) 与双引擎调色执行路由 (FR-301/302/303)。"""

from __future__ import annotations

import io
from typing import Any, Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, Field

from app.agent import compile_grading_to_jsx
from app.grading import (
    GradingParams,
    compute_dynamic_grading_params,
    get_preset_params,
    list_preset_cards,
)
from app.watcher import load_image_rgb

router = APIRouter(prefix="/api/grading", tags=["grading"])


class ApplyGradingRequest(BaseModel):
    preset_id: str | None = None
    engine: Literal["builtin", "agent_ps"] = "builtin"
    agent_mode: Literal["jsx_hybrid", "desktop_gui_agent"] = "jsx_hybrid"
    instruction: str | None = None
    custom_params: GradingParams | None = None
    recompute_ai_params: bool = True
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=300.0)


class BatchApplyPresetRequest(BaseModel):
    photo_ids: list[str] = Field(..., min_length=1)
    preset_id: str = Field(..., min_length=1)
    recompute_ai_params: bool = True


@router.get("/presets")
def get_presets() -> dict[str, Any]:
    cards = [card.model_dump(mode="json") for card in list_preset_cards()]
    return {"presets": cards}


@router.get("/presets/{preset_id}/preview")
def get_preset_preview_image(
    preset_id: str,
    request: Request,
    photo_id: str | None = None,
) -> Response:
    """为 5 套调色方案卡片生成代表预览图：传入 `photo_id` 时使用当前选中照片实时渲染 5 套方案效果。"""
    runtime = request.app.state.runtime
    sample: np.ndarray | None = None

    if photo_id:
        photo = runtime.db.get_photo(photo_id)
        if photo is not None:
            thumb_rel = photo.get("thumb_path") or photo.get("original_path")
            if thumb_rel:
                try:
                    img_abs = runtime.paths.resolve_rel(thumb_rel)
                    if img_abs.is_file():
                        sample, _, _ = load_image_rgb(img_abs, max_dim=280, prefer_raw_thumb=True)
                except Exception:
                    sample = None

    if sample is None:
        w, h = 240, 160
        sample = np.zeros((h, w, 3), dtype=np.uint8)
        sample[:80, :120] = (70, 145, 225)     # 天空蓝
        sample[:80, 120:] = (80, 165, 95)      # 植被绿
        sample[80:, :120] = (224, 178, 150)    # 肤色暖调
        sample[80:, 120:] = (42, 46, 54)       # 暗部阴影

    params = get_preset_params(preset_id)
    rendered = runtime.grading_engine.render_rgb(sample, params, max_dim=280)
    buf = io.BytesIO()
    Image.fromarray(rendered, mode="RGB").save(buf, format="JPEG", quality=86)
    return Response(
        content=buf.getvalue(),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.post("/photos/{photo_id}/apply")
def apply_grading_to_photo(
    photo_id: str,
    body: ApplyGradingRequest,
    request: Request,
) -> dict[str, Any]:
    """触发调色方案 / AI 动态算参 / 微调滑杆，并按选定引擎（A 或 B+降级）生成预览成片。"""
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    orig_abs = runtime.paths.resolve_rel(photo["original_path"])
    if not orig_abs.is_file():
        raise HTTPException(status_code=404, detail="Original photo missing on disk")

    rgb_preview, _, _ = load_image_rgb(orig_abs, max_dim=1920, prefer_raw_thumb=True)
    rule = next((c for c in runtime.config.categories if c.name == photo["category"]), None)
    skip_artistic = rule.skip_artistic_grading if rule else False

    preset_id = body.preset_id or photo["active_preset"]
    if body.custom_params is not None:
        params = body.custom_params
        preset_id = params.preset_id or preset_id
    elif body.recompute_ai_params:
        faces = (
            [f.to_dict() for f in runtime.classifier.face_detector.detect_rgb(rgb_preview)]
            if runtime.classifier.face_detector.is_available
            else []
        )
        params = compute_dynamic_grading_params(
            rgb_preview,
            preset_id=preset_id,
            skip_artistic_grading=skip_artistic,
            faces=faces,
        )
    else:
        params = get_preset_params(preset_id)

    builtin_render_abs = runtime.paths.renders_dir / f"{photo_id}_builtin.jpg"
    ps_render_abs = runtime.paths.renders_dir / f"{photo_id}_agent_ps.jpg"
    runtime.paths.ensure_not_original(builtin_render_abs, orig_abs)
    runtime.paths.ensure_not_original(ps_render_abs, orig_abs)

    fallback_triggered = False
    fallback_reason: str | None = None
    engine_used: str = body.engine
    psd_rel: str | None = None
    jsx_rel: str | None = None
    final_render_abs = builtin_render_abs
    agent_steps: list[dict[str, Any]] = []
    simulated = False

    if body.engine == "agent_ps":
        timeout_sec = body.timeout_seconds or float(runtime.config.ps_timeout_seconds)
        res = runtime.agent_executor.execute_with_fallback(
            photo_id=photo_id,
            original_path=orig_abs,
            rgb_preview=rgb_preview,
            params=params,
            timeout_seconds=timeout_sec,
            output_render_path=ps_render_abs,
            fallback_render_path=builtin_render_abs,
            agent_mode=body.agent_mode,
            instruction=body.instruction,
        )
        engine_used = res.engine_used
        fallback_triggered = res.fallback_triggered
        fallback_reason = res.fallback_reason
        grading_dict = res.grading_json
        final_render_abs = res.render_path
        agent_steps = res.agent_steps
        simulated = res.simulated
        if res.psd_path is not None:
            psd_rel = runtime.paths.to_rel(res.psd_path)
        if res.jsx_path is not None and not res.fallback_triggered:
            jsx_rel = runtime.paths.to_rel(res.jsx_path)
    else:
        grading_dict = runtime.grading_engine.grade_and_render(
            rgb_preview,
            preset_id=preset_id,
            skip_artistic_grading=skip_artistic,
            faces=None,
            output_render_path=builtin_render_abs,
            custom_params=params,
        )

    updated = runtime.db.update_grading_result(
        photo_id,
        active_preset=preset_id,
        active_engine=engine_used,
        grading_json=grading_dict,
        render_path=runtime.paths.to_rel(final_render_abs),
        psd_path=psd_rel,
        jsx_path=jsx_rel,
    )
    runtime.event_bus.publish(
        "photo.graded",
        {
            "photo": updated,
            "engine_used": engine_used,
            "fallback_triggered": fallback_triggered,
            "fallback_reason": fallback_reason,
            "agent_mode": body.agent_mode,
            "simulated": simulated,
        },
    )
    return {
        "photo": updated,
        "engine_used": engine_used,
        "fallback_triggered": fallback_triggered,
        "fallback_reason": fallback_reason,
        "agent_mode": body.agent_mode,
        "simulated": simulated,
        "agent_steps": agent_steps,
    }


@router.get("/photos/{photo_id}/protocol")
def get_photo_grading_protocol(
    photo_id: str,
    request: Request,
    engine: Literal["builtin", "agent_ps"] | None = None,
) -> dict[str, Any]:
    """返回照片当前实时生效的 Grading JSON 协议与编译后的 PS `.jsx` 脚本预览 (FR-203 & FR-302)。"""
    runtime = request.app.state.runtime
    photo = runtime.db.get_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    target_engine = engine or photo.get("active_engine") or "builtin"
    render_entry = runtime.db.get_render(photo_id, target_engine) if engine else None
    raw_grading = render_entry["grading_json"] if render_entry else photo["grading_json"]
    params = GradingParams.model_validate(raw_grading)
    orig_abs = runtime.paths.resolve_rel(photo["original_path"])
    psd_abs = runtime.paths.projects_dir / f"{photo_id}.psd"
    jpg_abs = runtime.paths.renders_dir / f"{photo_id}_{target_engine}.jpg"
    jsx_script = compile_grading_to_jsx(
        params,
        original_path=orig_abs,
        output_psd_path=psd_abs,
        output_jpg_path=jpg_abs,
        luts_dir=runtime.grading_engine.luts_dir,
    )
    return {
        "photo_id": photo_id,
        "original_path": photo["original_path"],
        "grading_json": params.model_dump(mode="json"),
        "jsx_script": jsx_script,
    }


@router.post("/batch-apply")
def batch_apply_preset(body: BatchApplyPresetRequest, request: Request) -> dict[str, Any]:
    """将选定调色方案批量应用到多张照片并触发引擎 A AI 动态算参渲染（自动跳过截图与文档）。"""
    runtime = request.app.state.runtime
    updated_photos: list[dict[str, Any]] = []
    skipped: list[str] = []

    for pid in body.photo_ids:
        photo = runtime.db.get_photo(pid)
        if photo is None:
            continue
        rule = next((c for c in runtime.config.categories if c.name == photo["category"]), None)
        if rule and rule.skip_artistic_grading:
            skipped.append(pid)
            continue

        orig_abs = runtime.paths.resolve_rel(photo["original_path"])
        if not orig_abs.is_file():
            continue
        rgb_preview, _, _ = load_image_rgb(orig_abs, max_dim=1920, prefer_raw_thumb=True)
        if body.recompute_ai_params:
            faces = (
                [f.to_dict() for f in runtime.classifier.face_detector.detect_rgb(rgb_preview)]
                if runtime.classifier.face_detector.is_available
                else []
            )
            params = compute_dynamic_grading_params(
                rgb_preview,
                preset_id=body.preset_id,
                skip_artistic_grading=False,
                faces=faces,
            )
        else:
            params = get_preset_params(body.preset_id)

        render_abs = runtime.paths.renders_dir / f"{pid}_builtin.jpg"
        runtime.paths.ensure_not_original(render_abs, orig_abs)
        grading_dict = runtime.grading_engine.grade_and_render(
            rgb_preview,
            preset_id=body.preset_id,
            skip_artistic_grading=False,
            faces=None,
            output_render_path=render_abs,
            custom_params=params,
        )
        updated = runtime.db.update_grading_result(
            pid,
            active_preset=body.preset_id,
            active_engine="builtin",
            grading_json=grading_dict,
            render_path=runtime.paths.to_rel(render_abs),
        )
        updated_photos.append(updated)

    runtime.event_bus.publish("photos.batch_graded", {"count": len(updated_photos), "preset_id": body.preset_id})
    return {"updated_count": len(updated_photos), "skipped_ids": skipped, "photos": updated_photos}
