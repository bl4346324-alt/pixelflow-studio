"""SQLite 数据库持久化层：支持 WAL 模式防并发锁、自动迁移、PRD 2.3 `photos` 表契约及离线向量索引。"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 4

V3_PHOTO_COLUMNS: tuple[tuple[str, str], ...] = (
    ("cull_status", "TEXT NOT NULL DEFAULT 'unreviewed'"),
    ("cull_score", "REAL NOT NULL DEFAULT 0.0"),
    ("sharpness_score", "REAL NOT NULL DEFAULT 0.0"),
    ("eye_status", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("exposure_status", "TEXT NOT NULL DEFAULT 'normal'"),
    ("reject_reasons", "TEXT NOT NULL DEFAULT '[]'"),
    ("faces_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("burst_group_id", "TEXT"),
    ("is_burst_best", "INTEGER NOT NULL DEFAULT 0"),
)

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
    """,
    2: """
    CREATE TABLE IF NOT EXISTS photo_renders (
        id TEXT PRIMARY KEY,
        photo_id TEXT NOT NULL,
        engine TEXT NOT NULL,
        preset_id TEXT NOT NULL,
        grading_json TEXT NOT NULL,
        render_path TEXT NOT NULL,
        psd_path TEXT,
        jsx_path TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(photo_id, engine),
        FOREIGN KEY(photo_id) REFERENCES photos(id) ON DELETE CASCADE
    );

    CREATE INDEX IF NOT EXISTS idx_photo_renders_photo ON photo_renders(photo_id);
    """,
    3: """
    CREATE INDEX IF NOT EXISTS idx_photos_cull_status ON photos(cull_status);
    CREATE INDEX IF NOT EXISTS idx_photos_burst_group ON photos(burst_group_id);
    CREATE INDEX IF NOT EXISTS idx_photos_cull_score ON photos(cull_score DESC);
    CREATE INDEX IF NOT EXISTS idx_photos_burst_best ON photos(is_burst_best);
    """,
    4: """
    CREATE TABLE IF NOT EXISTS sd_import_records (
        card_fingerprint TEXT NOT NULL,
        rel_path TEXT NOT NULL,
        file_size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        photo_id TEXT NOT NULL,
        imported_at TEXT NOT NULL,
        PRIMARY KEY (card_fingerprint, rel_path)
    );

    CREATE INDEX IF NOT EXISTS idx_sd_import_photo ON sd_import_records(photo_id);
    """,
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
                    if version == 3:
                        self._ensure_v3_columns(conn)
                    conn.executescript(MIGRATIONS[version])
                    if version == 2:
                        self._backfill_photo_renders(conn)
                    conn.execute(
                        "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, utc_now_iso()),
                    )

    @staticmethod
    def _ensure_v3_columns(conn: sqlite3.Connection) -> None:
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(photos)").fetchall()}
        for col_name, col_def in V3_PHOTO_COLUMNS:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE photos ADD COLUMN {col_name} {col_def}")

    @staticmethod
    def _backfill_photo_renders(conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            """
            SELECT id, active_engine, active_preset, grading_json, render_path, psd_path, created_at, updated_at
            FROM photos
            WHERE render_path != ''
            """
        ).fetchall()
        for row in rows:
            engine = row["active_engine"] or "builtin"
            conn.execute(
                """
                INSERT OR IGNORE INTO photo_renders (
                    id, photo_id, engine, preset_id, grading_json,
                    render_path, psd_path, jsx_path, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{row['id']}:{engine}",
                    row["id"],
                    engine,
                    row["active_preset"],
                    row["grading_json"],
                    row["render_path"],
                    row["psd_path"] if engine == "agent_ps" else None,
                    None,
                    row["created_at"],
                    row["updated_at"],
                ),
            )

    @staticmethod
    def _render_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["grading_json"] = json.loads(d.get("grading_json") or "{}")
        except json.JSONDecodeError:
            d["grading_json"] = {}
        return d

    @classmethod
    def _attach_renders(cls, conn: sqlite3.Connection, photos: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not photos:
            return photos
        ids = [p["id"] for p in photos]
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"""
            SELECT * FROM photo_renders
            WHERE photo_id IN ({placeholders})
            ORDER BY CASE engine WHEN 'builtin' THEN 0 ELSE 1 END, updated_at DESC
            """,
            ids,
        ).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = {pid: [] for pid in ids}
        for row in rows:
            grouped.setdefault(row["photo_id"], []).append(cls._render_row_to_dict(row))
        for p in photos:
            p["renders"] = grouped.get(p["id"], [])
        return photos

    @staticmethod
    def _upsert_render_row(
        conn: sqlite3.Connection,
        *,
        photo_id: str,
        engine: str,
        preset_id: str,
        grading_json_str: str,
        render_path: str,
        psd_path: str | None = None,
        jsx_path: str | None = None,
        now: str,
    ) -> None:
        render_id = f"{photo_id}:{engine}"
        conn.execute(
            """
            INSERT INTO photo_renders (
                id, photo_id, engine, preset_id, grading_json,
                render_path, psd_path, jsx_path, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(photo_id, engine) DO UPDATE SET
                preset_id = excluded.preset_id,
                grading_json = excluded.grading_json,
                render_path = excluded.render_path,
                psd_path = COALESCE(excluded.psd_path, photo_renders.psd_path),
                jsx_path = COALESCE(excluded.jsx_path, photo_renders.jsx_path),
                updated_at = excluded.updated_at
            """,
            (
                render_id,
                photo_id,
                engine,
                preset_id,
                grading_json_str,
                render_path,
                psd_path,
                jsx_path,
                now,
                now,
            ),
        )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["is_hidden_timeline"] = bool(d.get("is_hidden_timeline", 0))
        d["is_burst_best"] = bool(d.get("is_burst_best", 0))
        d["cull_status"] = d.get("cull_status") or "unreviewed"
        d["cull_score"] = float(d.get("cull_score") or 0.0)
        d["sharpness_score"] = float(d.get("sharpness_score") or 0.0)
        d["eye_status"] = d.get("eye_status") or "unknown"
        d["exposure_status"] = d.get("exposure_status") or "normal"
        try:
            d["camera_info"] = json.loads(d.get("camera_info") or "{}")
        except json.JSONDecodeError:
            d["camera_info"] = {}
        try:
            d["grading_json"] = json.loads(d.get("grading_json") or "{}")
        except json.JSONDecodeError:
            d["grading_json"] = {}
        for json_arr_key in ("reject_reasons", "faces_json"):
            try:
                parsed = json.loads(d.get(json_arr_key) or "[]")
                d[json_arr_key] = parsed if isinstance(parsed, list) else []
            except json.JSONDecodeError:
                d[json_arr_key] = []
        # 默认序列化不返回大体积二进制向量
        d["has_embedding"] = d.get("embedding") is not None
        d.pop("embedding", None)
        return d

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
            photo = self._row_to_dict(row)
            if photo is None:
                return None
            self._attach_renders(conn, [photo])
            return photo

    def get_photo_by_original_path(self, original_path: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM photos WHERE original_path = ?", (original_path,)
            ).fetchone()
            photo = self._row_to_dict(row)
            if photo is None:
                return None
            self._attach_renders(conn, [photo])
            return photo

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
        cull_status = str(record.get("cull_status") or "unreviewed")
        cull_score = float(record.get("cull_score", 0.0))
        sharpness_score = float(record.get("sharpness_score", 0.0))
        eye_status = str(record.get("eye_status") or "unknown")
        exposure_status = str(record.get("exposure_status") or "normal")
        reject_reasons_str = (
            record["reject_reasons"]
            if isinstance(record.get("reject_reasons"), str)
            else json.dumps(record.get("reject_reasons") or [], ensure_ascii=False)
        )
        faces_json_str = (
            record["faces_json"]
            if isinstance(record.get("faces_json"), str)
            else json.dumps(record.get("faces_json") or [], ensure_ascii=False)
        )
        burst_group_id = record.get("burst_group_id")
        is_burst_best = 1 if record.get("is_burst_best") else 0

        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO photos (
                    id, original_path, thumb_path, render_path, psd_path,
                    category, confidence, active_preset, active_engine, grading_json,
                    exif_taken_at, camera_info, embedding, year_month, is_hidden_timeline,
                    width, height, file_size,
                    cull_status, cull_score, sharpness_score, eye_status, exposure_status,
                    reject_reasons, faces_json, burst_group_id, is_burst_best,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    cull_score = excluded.cull_score,
                    sharpness_score = excluded.sharpness_score,
                    eye_status = excluded.eye_status,
                    exposure_status = excluded.exposure_status,
                    reject_reasons = excluded.reject_reasons,
                    faces_json = excluded.faces_json,
                    burst_group_id = COALESCE(excluded.burst_group_id, photos.burst_group_id),
                    is_burst_best = COALESCE(excluded.is_burst_best, photos.is_burst_best),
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
                    cull_status,
                    cull_score,
                    sharpness_score,
                    eye_status,
                    exposure_status,
                    reject_reasons_str,
                    faces_json_str,
                    burst_group_id,
                    is_burst_best,
                    record.get("created_at") or now,
                    now,
                ),
            )
            self._upsert_render_row(
                conn,
                photo_id=record["id"],
                engine=record.get("active_engine", "builtin"),
                preset_id=record["active_preset"],
                grading_json_str=grading_str,
                render_path=record["render_path"],
                psd_path=record.get("psd_path"),
                jsx_path=record.get("jsx_path"),
                now=now,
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
        cull_status: str | None = None,
        ai_recommended: bool = False,
        suspect_reject: bool = False,
        reject_reason: str | None = None,
        burst_group_id: str | None = None,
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
            where_clauses.append(
                "(EXISTS (SELECT 1 FROM photo_renders pr WHERE pr.photo_id = photos.id AND pr.engine = ?)"
                " OR (NOT EXISTS (SELECT 1 FROM photo_renders pr2 WHERE pr2.photo_id = photos.id) AND active_engine = ?))"
            )
            params.extend([engine, engine])
        if cull_status is not None:
            where_clauses.append("cull_status = ?")
            params.append(cull_status)
        if ai_recommended:
            where_clauses.append(
                "is_hidden_timeline = 0 AND (is_burst_best = 1 OR (burst_group_id IS NULL AND cull_score >= 65.0 AND reject_reasons = '[]'))"
            )
        if suspect_reject:
            where_clauses.append("is_hidden_timeline = 0 AND reject_reasons != '[]' AND reject_reasons != ''")
        if reject_reason in {"blur", "overexposed", "underexposed", "eyes_closed"}:
            where_clauses.append("is_hidden_timeline = 0 AND reject_reasons LIKE ?")
            params.append(f'%"{reject_reason}"%')
        elif reject_reason == "exposure":
            where_clauses.append(
                "is_hidden_timeline = 0 AND (reject_reasons LIKE '%\"overexposed\"%' OR reject_reasons LIKE '%\"underexposed\"%')"
            )
        if burst_group_id is not None:
            where_clauses.append("burst_group_id = ?")
            params.append(burst_group_id)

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
            items = [self._row_to_dict(r) for r in rows if r is not None]
            self._attach_renders(conn, [item for item in items if item is not None])
        return [item for item in items if item is not None], int(total)

    def get_sidebar_stats(self) -> dict[str, Any]:
        """聚合左侧边栏所需统计数据（全部照片、选片漏斗、年月分布、各场景分类角标、待确认、截图/文档）。"""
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
            cull_row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN is_hidden_timeline = 0 THEN 1 ELSE 0 END) AS total_reviewable,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND (is_burst_best = 1 OR (burst_group_id IS NULL AND cull_score >= 65.0 AND reject_reasons = '[]')) THEN 1 ELSE 0 END) AS ai_recommended,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND cull_status = 'pick' THEN 1 ELSE 0 END) AS pick_cnt,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND cull_status = 'reject' THEN 1 ELSE 0 END) AS reject_cnt,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND cull_status = 'unreviewed' THEN 1 ELSE 0 END) AS unreviewed_cnt,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND reject_reasons != '[]' AND reject_reasons != '' THEN 1 ELSE 0 END) AS suspect_total,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND reject_reasons LIKE '%"blur"%' THEN 1 ELSE 0 END) AS blur_cnt,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND reject_reasons LIKE '%"overexposed"%' THEN 1 ELSE 0 END) AS overexposed_cnt,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND reject_reasons LIKE '%"underexposed"%' THEN 1 ELSE 0 END) AS underexposed_cnt,
                    SUM(CASE WHEN is_hidden_timeline = 0 AND reject_reasons LIKE '%"eyes_closed"%' THEN 1 ELSE 0 END) AS eyes_closed_cnt,
                    COUNT(DISTINCT CASE WHEN is_hidden_timeline = 0 AND burst_group_id IS NOT NULL THEN burst_group_id END) AS burst_groups
                FROM photos
                """
            ).fetchone()
        return {
            "total_visible": int(total_visible),
            "total_all": int(total_all),
            "hidden_screenshots": int(hidden_count),
            "categories": {r["category"]: int(r["cnt"]) for r in cat_rows},
            "year_months": {r["year_month"]: int(r["cnt"]) for r in ym_rows},
            "culling": {
                "total_reviewable": int(cull_row["total_reviewable"] or 0),
                "ai_recommended": int(cull_row["ai_recommended"] or 0),
                "pick": int(cull_row["pick_cnt"] or 0),
                "reject": int(cull_row["reject_cnt"] or 0),
                "unreviewed": int(cull_row["unreviewed_cnt"] or 0),
                "suspect_total": int(cull_row["suspect_total"] or 0),
                "blur": int(cull_row["blur_cnt"] or 0),
                "overexposed": int(cull_row["overexposed_cnt"] or 0),
                "underexposed": int(cull_row["underexposed_cnt"] or 0),
                "eyes_closed": int(cull_row["eyes_closed_cnt"] or 0),
                "burst_groups": int(cull_row["burst_groups"] or 0),
            },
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
        grading_str = json.dumps(grading_json, ensure_ascii=False)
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
                        grading_str,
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
                        grading_str,
                        render_path,
                        now,
                        photo_id,
                    ),
                )
            self._upsert_render_row(
                conn,
                photo_id=photo_id,
                engine=active_engine,
                preset_id=active_preset,
                grading_json_str=grading_str,
                render_path=render_path,
                now=now,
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
        jsx_path: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        grading_str = json.dumps(grading_json, ensure_ascii=False)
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
                    grading_str,
                    render_path,
                    psd_path,
                    now,
                    photo_id,
                ),
            )
            self._upsert_render_row(
                conn,
                photo_id=photo_id,
                engine=active_engine,
                preset_id=active_preset,
                grading_json_str=grading_str,
                render_path=render_path,
                psd_path=psd_path,
                jsx_path=jsx_path,
                now=now,
            )
        updated = self.get_photo(photo_id)
        if updated is None:
            raise KeyError(f"Photo not found: {photo_id}")
        return updated

    def get_render(self, photo_id: str, engine: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM photo_renders WHERE photo_id = ? AND engine = ?",
                (photo_id, engine),
            ).fetchone()
            return self._render_row_to_dict(row) if row is not None else None

    def delete_render(
        self,
        photo_id: str,
        engine: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        now = utc_now_iso()
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM photo_renders WHERE photo_id = ? AND engine = ?",
                (photo_id, engine),
            ).fetchone()
            if row is None:
                return None, self.get_photo(photo_id)
            deleted = self._render_row_to_dict(row)
            conn.execute(
                "DELETE FROM photo_renders WHERE photo_id = ? AND engine = ?",
                (photo_id, engine),
            )
            remaining = conn.execute(
                """
                SELECT * FROM photo_renders
                WHERE photo_id = ?
                ORDER BY updated_at DESC
                """,
                (photo_id,),
            ).fetchall()
            if remaining:
                fb = remaining[0]
                conn.execute(
                    """
                    UPDATE photos SET
                        active_engine = ?,
                        active_preset = ?,
                        grading_json = ?,
                        render_path = ?,
                        psd_path = CASE WHEN ? = 'agent_ps' THEN NULL ELSE psd_path END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        fb["engine"],
                        fb["preset_id"],
                        fb["grading_json"],
                        fb["render_path"],
                        engine,
                        now,
                        photo_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE photos SET
                        render_path = '',
                        psd_path = CASE WHEN ? = 'agent_ps' THEN NULL ELSE psd_path END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (engine, now, photo_id),
                )
        return deleted, self.get_photo(photo_id)

    def delete_photo(self, photo_id: str) -> dict[str, Any] | None:
        photo = self.get_photo(photo_id)
        if photo is None:
            return None
        with self.connection() as conn:
            conn.execute("DELETE FROM sd_import_records WHERE photo_id = ?", (photo_id,))
            conn.execute("DELETE FROM photo_renders WHERE photo_id = ?", (photo_id,))
            conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
        return photo

    def get_sd_record(self, card_fingerprint: str, rel_path: str) -> dict[str, Any] | None:
        """查询 SD 卡内指定相对路径的快速去重索引记录。"""
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT card_fingerprint, rel_path, file_size, mtime_ns, photo_id, imported_at
                FROM sd_import_records
                WHERE card_fingerprint = ? AND rel_path = ?
                """,
                (card_fingerprint, rel_path),
            ).fetchone()
            return dict(row) if row is not None else None

    def upsert_sd_record(
        self,
        card_fingerprint: str,
        rel_path: str,
        file_size: int,
        mtime_ns: int,
        photo_id: str,
    ) -> None:
        """写入或刷新 SD 卡文件快速去重索引记录。"""
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO sd_import_records (
                    card_fingerprint, rel_path, file_size, mtime_ns, photo_id, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(card_fingerprint, rel_path) DO UPDATE SET
                    file_size = excluded.file_size,
                    mtime_ns = excluded.mtime_ns,
                    photo_id = excluded.photo_id,
                    imported_at = excluded.imported_at
                """,
                (card_fingerprint, rel_path, int(file_size), int(mtime_ns), photo_id, now),
            )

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
        metas: list[dict[str, Any]] = []
        blobs: list[bytes] = []
        for row in rows:
            blob = row["embedding"]
            meta = self._row_to_dict(row)
            if meta is not None and blob:
                metas.append(meta)
                blobs.append(blob)
        with self.connection() as conn:
            self._attach_renders(conn, metas)
        for meta, blob in zip(metas, blobs):
            results.append((meta, blob))
        return results

    def list_photos_for_culling(self, photo_ids: list[str] | None = None) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
        """返回供 AI 选片质量与连拍聚类使用的照片元数据与向量映射。"""
        with self.connection() as conn:
            if photo_ids:
                placeholders = ",".join("?" for _ in photo_ids)
                rows = conn.execute(
                    f"SELECT * FROM photos WHERE id IN ({placeholders}) ORDER BY exif_taken_at ASC, created_at ASC",
                    photo_ids,
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM photos ORDER BY exif_taken_at ASC, created_at ASC"
                ).fetchall()
            metas: list[dict[str, Any]] = []
            emb_map: dict[str, bytes] = {}
            for row in rows:
                blob = row["embedding"]
                meta = self._row_to_dict(row)
                if meta is not None:
                    metas.append(meta)
                    if blob:
                        emb_map[meta["id"]] = bytes(blob)
            self._attach_renders(conn, metas)
        return metas, emb_map

    def apply_culling_analysis(self, records: list[dict[str, Any]]) -> None:
        """批量写回 AI 锐度、曝光、人脸关键点与连拍聚类结果。"""
        if not records:
            return
        now = utc_now_iso()
        with self.connection() as conn:
            for item in records:
                pid = item["id"]
                if "sharpness_score" in item:
                    reasons_str = (
                        item["reject_reasons"]
                        if isinstance(item.get("reject_reasons"), str)
                        else json.dumps(item.get("reject_reasons") or [], ensure_ascii=False)
                    )
                    faces_str = (
                        item["faces_json"]
                        if isinstance(item.get("faces_json"), str)
                        else json.dumps(item.get("faces_json") or [], ensure_ascii=False)
                    )
                    conn.execute(
                        """
                        UPDATE photos SET
                            cull_score = ?,
                            sharpness_score = ?,
                            eye_status = ?,
                            exposure_status = ?,
                            reject_reasons = ?,
                            faces_json = ?,
                            burst_group_id = ?,
                            is_burst_best = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            float(item.get("cull_score", 0.0)),
                            float(item.get("sharpness_score", 0.0)),
                            str(item.get("eye_status") or "unknown"),
                            str(item.get("exposure_status") or "normal"),
                            reasons_str,
                            faces_str,
                            item.get("burst_group_id"),
                            1 if item.get("is_burst_best") else 0,
                            now,
                            pid,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE photos SET
                            burst_group_id = ?,
                            is_burst_best = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            item.get("burst_group_id"),
                            1 if item.get("is_burst_best") else 0,
                            now,
                            pid,
                        ),
                    )

    def update_culling_status(self, photo_ids: list[str], cull_status: str) -> list[dict[str, Any]]:
        """批量更新选片标记 (`pick` / `reject` / `unreviewed`) 并返回更新后的完整照片记录。"""
        if not photo_ids:
            return []
        now = utc_now_iso()
        placeholders = ",".join("?" for _ in photo_ids)
        with self.connection() as conn:
            conn.execute(
                f"UPDATE photos SET cull_status = ?, updated_at = ? WHERE id IN ({placeholders})",
                [cull_status, now, *photo_ids],
            )
            rows = conn.execute(
                f"SELECT * FROM photos WHERE id IN ({placeholders})",
                photo_ids,
            ).fetchall()
            items = [self._row_to_dict(r) for r in rows if r is not None]
            self._attach_renders(conn, [it for it in items if it is not None])
        return [it for it in items if it is not None]
