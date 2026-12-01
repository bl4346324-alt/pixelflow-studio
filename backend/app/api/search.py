"""离线自然语言搜图路由 (FR-404)。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/search", tags=["search"])


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=256)
    top_k: int = Field(default=24, ge=1, le=200)
    include_hidden: bool = False
    min_similarity: float = Field(default=-1.0, ge=-1.0, le=1.0)


@router.post("")
def search_photos_by_text(body: SearchRequest, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    if not runtime.classifier.clip_engine.is_available:
        raise HTTPException(
            status_code=503,
            detail="Offline CLIP/SigLIP ONNX text encoder is not ready. Run scripts/download_models.py first.",
        )
    hits = runtime.classifier.search_photos(
        runtime.db,
        body.query,
        top_k=body.top_k,
        include_hidden=body.include_hidden,
        min_similarity=body.min_similarity,
    )
    return {
        "query": body.query,
        "total": len(hits),
        "hits": [{"photo": h.photo, "score": h.score} for h in hits],
    }
