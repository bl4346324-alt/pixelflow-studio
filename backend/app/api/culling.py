"""AI 废片初筛、连拍聚类与键盘流选片打标路由 (/api/culling)。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.culling import run_culling_pipeline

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
    runtime = request.app.state.runtime
    return run_culling_pipeline(
        runtime,
        photo_ids=body.photo_ids,
        recompute_quality=body.recompute_quality,
        max_seconds=body.max_seconds,
        min_similarity=body.min_similarity,
    )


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
