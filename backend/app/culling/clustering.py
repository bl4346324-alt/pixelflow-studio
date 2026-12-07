"""时间 + SigLIP2 视觉双维连拍聚类与组内自动选 Best 引擎 (FR-204)。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np


def _parse_taken_dt(raw: str | None) -> datetime:
    if not raw:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    clean = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(clean)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _decode_unit_embedding(blob: bytes | None) -> np.ndarray | None:
    if not blob:
        return None
    vec = np.frombuffer(blob, dtype=np.float32)
    if vec.size == 0:
        return None
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-8:
        return None
    return (vec / norm).astype(np.float32, copy=False)


def cluster_and_rank_bursts(
    photos: list[dict[str, Any]],
    embeddings_by_id: dict[str, bytes] | None = None,
    *,
    max_seconds: float = 8.0,
    min_similarity: float = 0.88,
) -> list[dict[str, Any]]:
    """
    基于拍摄时间接近度 + SigLIP2 视觉相似度聚合并选出每组最佳 (Best) 照片。

    返回每个参与照片的更新字典列表：`[{"id", "burst_group_id", "is_burst_best"}, ...]`。
    """
    reviewable: list[tuple[datetime, dict[str, Any]]] = []
    hidden_updates: list[dict[str, Any]] = []

    for item in photos:
        if item.get("is_hidden_timeline"):
            hidden_updates.append({"id": item["id"], "burst_group_id": None, "is_burst_best": 0})
            continue
        reviewable.append((_parse_taken_dt(item.get("exif_taken_at")), item))

    reviewable.sort(key=lambda pair: (pair[0], str(pair[1].get("created_at") or ""), str(pair[1]["id"])))

    emb_map: dict[str, np.ndarray | None] = {}
    if embeddings_by_id:
        for pid, blob in embeddings_by_id.items():
            emb_map[pid] = _decode_unit_embedding(blob)

    clusters: list[list[dict[str, Any]]] = []
    prev_dt: datetime | None = None
    prev_vec: np.ndarray | None = None

    for dt, photo in reviewable:
        pid = str(photo["id"])
        vec = emb_map.get(pid)
        joined = False

        if clusters and prev_dt is not None:
            gap = abs((dt - prev_dt).total_seconds())
            if gap <= max_seconds:
                if vec is not None and prev_vec is not None and vec.shape == prev_vec.shape:
                    sim = float(np.dot(vec, prev_vec))
                    joined = sim >= min_similarity
                else:
                    # 无向量时若在极短时间窗口（<= 2.5s）连续连拍，也视作同一连拍组
                    joined = gap <= min(2.5, max_seconds)

        if joined:
            clusters[-1].append(photo)
        else:
            clusters.append([photo])

        prev_dt = dt
        prev_vec = vec

    updates: list[dict[str, Any]] = list(hidden_updates)
    for members in clusters:
        if len(members) < 2:
            only = members[0]
            updates.append({"id": only["id"], "burst_group_id": None, "is_burst_best": 0})
            continue

        group_id = f"burst_{members[0]['id'][:10]}"
        valid_candidates = [m for m in members if not (m.get("reject_reasons") or [])]
        pool = valid_candidates or members
        best = max(
            pool,
            key=lambda m: (
                float(m.get("cull_score") or 0.0),
                float(m.get("sharpness_score") or 0.0),
                str(m["id"]),
            ),
        )
        best_id = best["id"]
        for m in members:
            updates.append(
                {
                    "id": m["id"],
                    "burst_group_id": group_id,
                    "is_burst_best": 1 if m["id"] == best_id else 0,
                }
            )

    return updates
