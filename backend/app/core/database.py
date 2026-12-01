"""SQLite 数据库持久化层：支持 WAL 模式防并发锁、自动迁移、PRD 2.3 `photos` 表契约及离线向量索引。"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS photos (
        id TEXT PRIMARY KEY,
        original_path TEXT NOT NULL UNIQUE,
        thumb_path TEXT NOT NULL,
        render_path TEXT NOT NULL,
        psd_path TEXT,
        category TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0.0,
        active_preset TEXT NOT NULL,
        active_engine TEXT NOT NULL DEFAULT 'builtin',
        grading_json TEXT NOT NULL,
        exif_taken_at TEXT NOT NULL,
        camera_info TEXT NOT NULL DEFAULT '{}',
        embedding BLOB,
        year_month TEXT NOT NULL,
        is_hidden_timeline INTEGER NOT NULL DEFAULT 0,
        width INTEGER NOT NULL DEFAULT 0,
        height INTEGER NOT NULL DEFAULT 0,
        file_size INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_photos_category ON photos(category);
    CREATE INDEX IF NOT EXISTS idx_photos_year_month ON photos(year_month);
    CREATE INDEX IF NOT EXISTS idx_photos_exif_taken ON photos(exif_taken_at DESC);
    CREATE INDEX IF NOT EXISTS idx_photos_hidden ON photos(is_hidden_timeline);
    """
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """线程安全的 SQLite WAL 连接与照片索引仓库。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=15.0,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("PRAGMA foreign_keys=ON;")
                conn.execute("PRAGMA busy_timeout=5000;")
                yield conn
            finally:
                conn.close()

    def migrate(self) -> None:
        with self.connection() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for version in sorted(MIGRATIONS):
                if version not in applied:
                    conn.executescript(MIGRATIONS[version])
                    conn.execute(
                        "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, utc_now_iso()),
                    )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["is_hidden_timeline"] = bool(d.get("is_hidden_timeline", 0))
        try:
            d["camera_info"] = json.loads(d.get("camera_info") or "{}")
        except json.JSONDecodeError:
            d["camera_info"] = {}
        try:
            d["grading_json"] = json.loads(d.get("grading_json") or "{}")
        except json.JSONDecodeError:
            d["grading_json"] = {}
        # 默认序列化不返回大体积二进制向量
        d["has_embedding"] = d.get("embedding") is not None
        d.pop("embedding", None)
        return d

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
            return self._row_to_dict(row)

    def get_photo_by_original_path(self, original_path: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM photos WHERE original_path = ?", (original_path,)
            ).fetchone()
            return self._row_to_dict(row)

    def exists(self, photo_id: str) -> bool:
        with self.connection() as conn:
            row = conn.execute("SELECT 1 FROM photos WHERE id = ?", (photo_id,)).fetchone()
            return row is not None

    def upsert_photo(self, record: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        camera_info_str = (
            record["camera_info"]
            if isinstance(record.get("camera_info"), str)
            else json.dumps(record.get("camera_info") or {}, ensure_ascii=False)
        )
        grading_str = (
            record["grading_json"]
            if isinstance(record.get("grading_json"), str)
            else json.dumps(record.get("grading_json") or {}, ensure_ascii=False)
        )
        exif_taken_at = record["exif_taken_at"]
        year_month = record.get("year_month") or str(exif_taken_at)[:7]
        is_hidden = 1 if record.get("is_hidden_timeline") else 0

        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO photos (
                    id, original_path, thumb_path, render_path, psd_path,
                    category, confidence, active_preset, active_engine, grading_json,
                    exif_taken_at, camera_info, embedding, year_month, is_hidden_timeline,
                    width, height, file_size, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    original_path = excluded.original_path,
                    thumb_path = excluded.thumb_path,
                    render_path = excluded.render_path,
                    psd_path = COALESCE(excluded.psd_path, photos.psd_path),
                    category = excluded.category,
                    confidence = excluded.confidence,
                    active_preset = excluded.active_preset,
                    active_engine = excluded.active_engine,
                    grading_json = excluded.grading_json,
                    exif_taken_at = excluded.exif_taken_at,
                    camera_info = excluded.camera_info,
                    embedding = COALESCE(excluded.embedding, photos.embedding),
                    year_month = excluded.year_month,
                    is_hidden_timeline = excluded.is_hidden_timeline,
                    width = excluded.width,
                    height = excluded.height,
                    file_size = excluded.file_size,
                    updated_at = excluded.updated_at
                """,
                (
                    record["id"],
                    record["original_path"],
                    record["thumb_path"],
                    record["render_path"],
                    record.get("psd_path"),
                    record["category"],
                    float(record.get("confidence", 0.0)),
                    record["active_preset"],
                    record.get("active_engine", "builtin"),
                    grading_str,
                    exif_taken_at,
                    camera_info_str,
                    record.get("embedding"),
                    year_month,
                    is_hidden,
                    int(record.get("width", 0)),
                    int(record.get("height", 0)),
                    int(record.get("file_size", 0)),
                    record.get("created_at") or now,
                    now,
                ),
            )
        result = self.get_photo(record["id"])
        assert result is not None
        return result

    def list_photos(
        self,
        *,
        category: str | None = None,
        year_month: str | None = None,
        engine: str | None = None,
        include_hidden: bool = False,
        only_hidden: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        where_clauses: list[str] = []
        params: list[Any] = []

        if only_hidden:
            where_clauses.append("is_hidden_timeline = 1")
        elif not include_hidden and category is None:
            where_clauses.append("is_hidden_timeline = 0")

        if category is not None:
            where_clauses.append("category = ?")
            params.append(category)
        if year_month is not None:
            where_clauses.append("year_month = ?")
            params.append(year_month)
        if engine is not None:
            where_clauses.append("active_engine = ?")
            params.append(engine)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        with self.connection() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM photos {where_sql}", params
            ).fetchone()["cnt"]
            rows = conn.execute(
                f"""
                SELECT * FROM photos
                {where_sql}
                ORDER BY exif_taken_at DESC, created_at DESC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()
        return [self._row_to_dict(r) for r in rows if r is not None], int(total)

    def get_sidebar_stats(self) -> dict[str, Any]:
        """聚合左侧边栏所需统计数据（全部照片、年月分布、各场景分类角标、待确认、截图/文档）。"""
        with self.connection() as conn:
            total_visible = conn.execute(
                "SELECT COUNT(*) AS cnt FROM photos WHERE is_hidden_timeline = 0"
            ).fetchone()["cnt"]
            total_all = conn.execute("SELECT COUNT(*) AS cnt FROM photos").fetchone()["cnt"]
            hidden_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM photos WHERE is_hidden_timeline = 1"
            ).fetchone()["cnt"]
            cat_rows = conn.execute(
                "SELECT category, COUNT(*) AS cnt FROM photos GROUP BY category ORDER BY cnt DESC"
            ).fetchall()
            ym_rows = conn.execute(
                """
                SELECT year_month, COUNT(*) AS cnt
                FROM photos
                WHERE is_hidden_timeline = 0
                GROUP BY year_month
                ORDER BY year_month DESC
                """
            ).fetchall()
        return {
            "total_visible": int(total_visible),
            "total_all": int(total_all),
            "hidden_screenshots": int(hidden_count),
            "categories": {r["category"]: int(r["cnt"]) for r in cat_rows},
            "year_months": {r["year_month"]: int(r["cnt"]) for r in ym_rows},
        }

    def update_category_and_grading(
        self,
        photo_id: str,
        *,
        original_path: str,
        category: str,
        is_hidden_timeline: bool,
        active_preset: str,
        active_engine: str,
        grading_json: dict[str, Any],
        render_path: str,
        confidence: float | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            if confidence is None:
                conn.execute(
                    """
                    UPDATE photos SET
                        original_path = ?,
                        category = ?,
                        is_hidden_timeline = ?,
                        active_preset = ?,
                        active_engine = ?,
                        grading_json = ?,
                        render_path = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        original_path,
                        category,
                        1 if is_hidden_timeline else 0,
                        active_preset,
                        active_engine,
                        json.dumps(grading_json, ensure_ascii=False),
                        render_path,
                        now,
                        photo_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE photos SET
                        original_path = ?,
                        category = ?,
                        confidence = ?,
                        is_hidden_timeline = ?,
                        active_preset = ?,
                        active_engine = ?,
                        grading_json = ?,
                        render_path = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        original_path,
                        category,
                        float(confidence),
                        1 if is_hidden_timeline else 0,
                        active_preset,
                        active_engine,
                        json.dumps(grading_json, ensure_ascii=False),
                        render_path,
                        now,
                        photo_id,
                    ),
                )
        updated = self.get_photo(photo_id)
        if updated is None:
            raise KeyError(f"Photo not found: {photo_id}")
        return updated

    def update_grading_result(
        self,
        photo_id: str,
        *,
        active_preset: str,
        active_engine: str,
        grading_json: dict[str, Any],
        render_path: str,
        psd_path: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE photos SET
                    active_preset = ?,
                    active_engine = ?,
                    grading_json = ?,
                    render_path = ?,
                    psd_path = COALESCE(?, psd_path),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    active_preset,
                    active_engine,
                    json.dumps(grading_json, ensure_ascii=False),
                    render_path,
                    psd_path,
                    now,
                    photo_id,
                ),
            )
        updated = self.get_photo(photo_id)
        if updated is None:
            raise KeyError(f"Photo not found: {photo_id}")
        return updated

    def update_photo_metadata(
        self,
        photo_id: str,
        *,
        camera_info: dict[str, Any],
        exif_taken_at: str,
        year_month: str,
        original_path: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE photos SET
                    camera_info = ?,
                    exif_taken_at = ?,
                    year_month = ?,
                    original_path = COALESCE(?, original_path),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(camera_info, ensure_ascii=False),
                    exif_taken_at,
                    year_month,
                    original_path,
                    now,
                    photo_id,
                ),
            )
        updated = self.get_photo(photo_id)
        if updated is None:
            raise KeyError(f"Photo not found: {photo_id}")
        return updated

    def list_photo_embeddings(self, include_hidden: bool = True) -> list[tuple[dict[str, Any], bytes]]:
        where = "" if include_hidden else "AND is_hidden_timeline = 0"
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM photos WHERE embedding IS NOT NULL {where} ORDER BY exif_taken_at DESC"
            ).fetchall()
        results: list[tuple[dict[str, Any], bytes]] = []
        for row in rows:
            blob = row["embedding"]
            meta = self._row_to_dict(row)
            if meta is not None and blob:
                results.append((meta, blob))
        return results
