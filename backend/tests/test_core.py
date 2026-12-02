"""Task B1 核心基础设施与存储底座单元测试。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from app.core import (
    CategoryRule,
    atomic_move_file,
    compute_file_md5,
    init_workspace,
    load_config,
    save_config,
)


def test_workspace_initialization_and_paths(tmp_path: Path) -> None:
    paths, cfg, db = init_workspace(tmp_path / "MyAlbum")

    assert paths.pixelflow_dir.is_dir()
    assert paths.thumbnails_dir.is_dir()
    assert paths.renders_dir.is_dir()
    assert paths.tasks_dir.is_dir()
    assert paths.projects_dir.is_dir()
    assert paths.inbox_mobile_dir.is_dir()
    assert paths.pending_dir.is_dir()
    assert paths.archive_screenshots_dir.is_dir()
    assert paths.stignore_path.is_file()
    assert paths.config_path.is_file()
    assert paths.db_path.is_file()

    assert len(cfg.categories) == 6
    assert any(c.name == "宠物" and c.default_preset == "kodak_portra" for c in cfg.categories)
    assert cfg.confidence_threshold == 0.45

    with pytest.raises(ValueError):
        paths.resolve_rel("../escape.jpg")

    orig_file = paths.root / "2026-12" / "人像" / "IMG_1.JPG"
    orig_file.parent.mkdir(parents=True, exist_ok=True)
    orig_file.write_bytes(b"rawbytes")
    with pytest.raises(PermissionError):
        paths.ensure_not_original(orig_file, "2026-12/人像/IMG_1.JPG")


def test_config_custom_category_persistence(tmp_path: Path) -> None:
    paths, cfg, _ = init_workspace(tmp_path)
    cfg.categories.append(
        CategoryRule(
            name="萌宠",
            folder_name="萌宠",
            prompts=["cute cat or dog pet photo", "可爱猫咪狗狗宠物照片"],
            default_preset="kodak_portra",
        )
    )
    save_config(cfg, paths.config_path)

    reloaded = load_config(paths.config_path)
    assert any(c.name == "萌宠" and c.default_preset == "kodak_portra" for c in reloaded.categories)

    # 模拟旧版 5 分类配置，重新加载时应自动把内置“宠物”插回“截图与文档”之前
    reloaded.categories = [c for c in reloaded.categories if c.name != "宠物"]
    save_config(reloaded, paths.config_path)
    migrated = load_config(paths.config_path)
    names = [c.name for c in migrated.categories]
    assert "宠物" in names
    assert names.index("宠物") < names.index("截图与文档")


def test_md5_and_atomic_move_collision_safe(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    dst_dir = tmp_path / "dst"
    src_dir.mkdir()
    dst_dir.mkdir()

    existing = dst_dir / "IMG_4021.JPG"
    existing.write_bytes(b"existing-original")

    incoming = src_dir / "IMG_4021.JPG"
    incoming.write_bytes(b"new-photo-bytes")
    md5_before = compute_file_md5(incoming)

    moved = atomic_move_file(incoming, dst_dir)
    assert moved.name == "IMG_4021_1.JPG"
    assert moved.read_bytes() == b"new-photo-bytes"
    assert existing.read_bytes() == b"existing-original"
    assert not incoming.exists()
    assert compute_file_md5(moved) == md5_before


def test_sqlite_wal_concurrent_writes_and_stats(tmp_path: Path) -> None:
    paths, _, db = init_workspace(tmp_path)

    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for j in range(5):
                pid = f"hash_{idx}_{j}"
                is_shot = (idx + j) % 3 == 0
                db.upsert_photo(
                    {
                        "id": pid,
                        "original_path": (
                            f"归档/截图与文档/{pid}.png" if is_shot else f"2026-12/自然风光/{pid}.jpg"
                        ),
                        "thumb_path": f".pixelflow/thumbnails/{pid}.webp",
                        "render_path": f".pixelflow/renders/{pid}.jpg",
                        "category": "截图与文档" if is_shot else "自然风光",
                        "confidence": 0.88,
                        "active_preset": "screenshot_clean" if is_shot else "vivid_landscape",
                        "active_engine": "builtin",
                        "grading_json": {"exposure": 0.1},
                        "exif_taken_at": "2026-12-01T10:00:00",
                        "camera_info": {"make": "Sony"},
                        "is_hidden_timeline": is_shot,
                        "width": 4000,
                        "height": 3000,
                        "file_size": 1024000,
                    }
                )
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    stats = db.get_sidebar_stats()
    assert stats["total_all"] == 20
    assert stats["total_visible"] + stats["hidden_screenshots"] == 20

    visible, total_visible = db.list_photos(include_hidden=False)
    assert total_visible == stats["total_visible"]
    assert all(not p["is_hidden_timeline"] for p in visible)

    # 验证 embedding 检索契约
    p0 = db.get_photo("hash_0_0")
    assert p0 is not None and p0["has_embedding"] is False
    db.upsert_photo({**p0, "grading_json": json.dumps(p0["grading_json"]), "embedding": b"\x00\x01\x02\x03"})
    assert len(db.list_photo_embeddings()) == 1
