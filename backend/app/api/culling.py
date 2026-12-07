"""AI 废片初筛、连拍聚类与键盘流选片打标路由 (/api/culling)。"""

from __future__ import annotations

import time
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.culling import analyze_photo_quality, cluster_and_rank_bursts
from app.watcher import load_image_rgb

router = APIRouter(prefix="/api/culling", tags=["culling"])


class AnalyzeCullingRequest(BaseModel):
    photo_ids: list[str] | None = None
    recompute_quality: bool = True
    max_seconds: float | None = Field(default=None, ge=0.5, le=60.0)
    min_similarity: float | None = Field(default=None, ge=0.5, le=0.999)


class UpdateCullStatusRequest(BaseModel):
    photo_ids: list[str] = Field(..., min_length=1)
    cull_status: Literal["pick", "reject", "unreviewed"]


@router.post("/analyze")
def analyze_culling(body: AnalyzeCullingRequest, request: Request) -> dict[str, Any]:
    """FR-201/203/204：对图库（或指定照片）重算清晰度、曝光诊断与连拍聚类推荐。"""
    t0 = time.perf_counter()
    runtime = request.app.state.runtime
    cfg = runtime.reload_config()

    photos, emb_map = runtime.db.list_photos_for_culling()
    target_set = set(body.photo_ids) if body.photo_ids else None

    quality_by_id: dict[str, dict[str, Any]] = {}
    analyzed_count = 0

    for photo in photos:
        pid = photo["id"]
        if photo.get("is_hidden_timeline"):
            continue
        if target_set is not None and pid not in target_set:
            continue
        if not body.recompute_quality:
            continue

        try:
            orig_abs = runtime.paths.resolve_rel(photo["original_path"])
        except ValueError:
            continue
        if not orig_abs.is_file():
            continue

        rgb_preview, _, _ = load_image_rgb(orig_abs, max_dim=1280, prefer_raw_thumb=True)
        rule = next((c for c in cfg.categories if c.name == photo["category"]), None)
        skip_artistic = bool(rule.skip_artistic_grading) if rule else False

        faces = photo.get("faces_json") or []
        needs_face_refresh = (not faces) or (
            isinstance(faces[0], dict) and "landmarks_norm" not in faces[0]
        )
        if needs_face_refresh and runtime.classifier.face_detector.is_available and not skip_artistic:
            detected = runtime.classifier.face_detector.detect_rgb(
                rgb_preview,
                score_threshold=cfg.face_score_threshold,
            )
            faces = [f.to_dict() for f in detected]

        metrics = analyze_photo_quality(
            rgb_preview,
            faces,
            blur_threshold=cfg.blur_threshold,
            skip_artistic_grading=skip_artistic,
        )
        photo["cull_score"] = metrics.cull_score
        photo["sharpness_score"] = metrics.sharpness_score
        photo["eye_status"] = metrics.eye_status
        photo["exposure_status"] = metrics.exposure_status
        photo["reject_reasons"] = metrics.reject_reasons
        photo["faces_json"] = faces

        quality_by_id[pid] = {
            "id": pid,
            "cull_score": metrics.cull_score,
            "sharpness_score": metrics.sharpness_score,
            "eye_status": metrics.eye_status,
            "exposure_status": metrics.exposure_status,
            "reject_reasons": metrics.reject_reasons,
            "faces_json": faces,
        }
        analyzed_count += 1

    max_sec = body.max_seconds if body.max_seconds is not None else cfg.burst_max_seconds
    min_sim = body.min_similarity if body.min_similarity is not None else cfg.burst_min_similarity

    burst_updates = cluster_and_rank_bursts(
        photos,
        emb_map,
        max_seconds=max_sec,
        min_similarity=min_sim,
    )

    merged_updates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for b_upd in burst_updates:
        pid = b_upd["id"]
        seen_ids.add(pid)
        q_upd = quality_by_id.get(pid)
        if q_upd is not None:
            merged_updates.append({**q_upd, **b_upd})
        else:
            merged_updates.append(b_upd)
    for pid, q_upd in quality_by_id.items():
        if pid not in seen_ids:
            merged_updates.append(q_upd)

    runtime.db.apply_culling_analysis(merged_updates)
    stats = runtime.db.get_sidebar_stats()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    runtime.event_bus.publish(
        "culling.analyzed",
        {
            "analyzed_count": analyzed_count,
            "culling": stats.get("culling", {}),
            "elapsed_ms": elapsed_ms,
        },
    )
    return {
        "analyzed_count": analyzed_count,
        "total_clustered": len(burst_updates),
        "culling": stats.get("culling", {}),
        "elapsed_ms": elapsed_ms,
    }


@router.get("/groups")
def get_culling_groups(
    request: Request,
    cull_status: Literal["unreviewed", "pick", "reject"] | None = None,
    ai_recommended: bool = False,
    suspect_reject: bool = False,
    reject_reason: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """返回折叠后的连拍组与单张混合列表，支持按选片漏斗筛选。"""
    runtime = request.app.state.runtime
    items, total = runtime.db.list_photos(
        cull_status=cull_status,
        ai_recommended=ai_recommended,
        suspect_reject=suspect_reject,
        reject_reason=reject_reason,
        limit=limit,
        offset=offset,
    )

    groups_by_id: dict[str, list[dict[str, Any]]] = {}
    ordered_tokens: list[tuple[str, dict[str, Any]]] = []
    seen_bursts: set[str] = set()

    for photo in items:
        gid = photo.get("burst_group_id")
        if gid:
            groups_by_id.setdefault(gid, []).append(photo)
            if gid not in seen_bursts:
                seen_bursts.add(gid)
                ordered_tokens.append(("burst", photo))
        else:
            ordered_tokens.append(("single", photo))

    output_groups: list[dict[str, Any]] = []
    for kind, item in ordered_tokens:
        if kind == "single":
            output_groups.append(
                {
                    "kind": "single",
                    "burst_group_id": None,
                    "count": 1,
                    "best_photo": item,
                    "photos": [item],
                }
            )
            continue
        gid = str(item["burst_group_id"])
        members = groups_by_id.get(gid, [])
        best = next((m for m in members if m.get("is_burst_best")), None) or (
            max(members, key=lambda m: float(m.get("cull_score") or 0.0)) if members else item
        )
        output_groups.append(
            {
                "kind": "burst",
                "burst_group_id": gid,
                "count": len(members),
                "best_photo": best,
                "photos": members,
            }
        )

    return {
        "total_photos": total,
        "total_groups": len(output_groups),
        "groups": output_groups,
    }


@router.patch("/status")
def patch_culling_status(body: UpdateCullStatusRequest, request: Request) -> dict[str, Any]:
    """单张或批量标记精选/淘汰/未审 (`pick` / `reject` / `unreviewed`)。"""
    runtime = request.app.state.runtime
    updated = runtime.db.update_culling_status(body.photo_ids, body.cull_status)
    stats = runtime.db.get_sidebar_stats()
    runtime.event_bus.publish(
        "culling.status_updated",
        {
            "cull_status": body.cull_status,
            "photo_ids": [p["id"] for p in updated],
            "photos": updated,
            "culling": stats.get("culling", {}),
        },
    )
    return {
        "updated_count": len(updated),
        "cull_status": body.cull_status,
        "photos": updated,
        "culling": stats.get("culling", {}),
    }
