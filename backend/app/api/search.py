"""离线自然语言搜图路由 (FR-404)。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/search", tags=["search"])


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=256)
    top_k: int = Field(default=24, ge=1, le=200)
    include_hidden: bool = False
    cull_status: Literal["unreviewed", "pick", "reject"] | None = None
    min_similarity: float = Field(default=-1.0, ge=-1.0, le=1.0)


@router.post("")
def search_photos_by_text(body: SearchRequest, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    if not runtime.classifier.clip_engine.is_available:
        raise HTTPException(
            status_code=503,
            detail="Offline CLIP/SigLIP ONNX text encoder is not ready. Run scripts/download_models.py first.",
        )
    fetch_k = body.top_k * 3 if body.cull_status else body.top_k
    hits = runtime.classifier.search_photos(
        runtime.db,
        body.query,
        top_k=fetch_k,
        include_hidden=body.include_hidden,
        min_similarity=body.min_similarity,
    )
    if body.cull_status:
        hits = [h for h in hits if (h.photo.get("cull_status") or "unreviewed") == body.cull_status][: body.top_k]
    return {
        "query": body.query,
        "total": len(hits),
        "hits": [{"photo": h.photo, "score": h.score} for h in hits],
    }
