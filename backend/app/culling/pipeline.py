"""AI 初筛与连拍聚类公共执行流水线（供 /api/culling 与 SD 卡自动导入复用）。"""

from __future__ import annotations

import time
from typing import Any

from .analyzer import analyze_photo_quality
from .clustering import cluster_and_rank_bursts


def run_culling_pipeline(
    runtime: Any,
    *,
    photo_ids: list[str] | None = None,
    recompute_quality: bool = True,
    max_seconds: float | None = None,
    min_similarity: float | None = None,
) -> dict[str, Any]:
    """对图库（或指定照片）重算清晰度/曝光/闭眼诊断并执行连拍聚类选 Best，最后广播 `culling.analyzed`。"""
    t0 = time.perf_counter()
    from app.watcher.metadata import load_image_rgb

    cfg = runtime.reload_config()

    photos, emb_map = runtime.db.list_photos_for_culling()
    target_set = set(photo_ids) if photo_ids else None

    quality_by_id: dict[str, dict[str, Any]] = {}
    analyzed_count = 0

    for photo in photos:
        pid = photo["id"]
        if photo.get("is_hidden_timeline"):
            continue
        if target_set is not None and pid not in target_set:
            continue
        if not recompute_quality:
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

    max_sec = max_seconds if max_seconds is not None else cfg.burst_max_seconds
    min_sim = min_similarity if min_similarity is not None else cfg.burst_min_similarity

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
