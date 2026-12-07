"""本地鉴权持久化层 (`~/.pixelflow-studio/local_auth.db`)：JWKS 缓存、7 天离线宽限快照与局域网设备会话。"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def default_auth_db_path() -> Path:
    env_override = os.environ.get("PIXELFLOW_AUTH_DB_PATH")
    if env_override:
        return Path(env_override).expanduser().resolve()
    return (Path.home() / ".pixelflow-studio" / "local_auth.db").resolve()


def hash_secret_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


LOCAL_AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jwks_cache (
    issuer TEXT PRIMARY KEY,
    jwks_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_snapshots (
    supabase_user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL,
    claims_json TEXT NOT NULL DEFAULT '{}',
    verified_at TEXT NOT NULL,
    grace_expires_at TEXT NOT NULL,
    library_root TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lan_pairing_codes (
    code TEXT PRIMARY KEY,
    supabase_user_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);

CREATE TABLE IF NOT EXISTS lan_device_sessions (
    id TEXT PRIMARY KEY,
    supabase_user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    device_name TEXT NOT NULL,
    ip_address TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    last_active_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lan_device_token_hash ON lan_device_sessions(token_hash);
CREATE INDEX IF NOT EXISTS idx_lan_device_user ON lan_device_sessions(supabase_user_id);
"""


class LocalAuthStore:
    """线程安全的本地鉴权 SQLite WAL 存储（独立于单图库，跨多账号切换持久化）。"""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path).expanduser().resolve() if db_path else default_auth_db_path()
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=10.0,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("PRAGMA busy_timeout=5000;")
                yield conn
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self.connection() as conn:
            conn.executescript(LOCAL_AUTH_SCHEMA)

    def get_or_create_signing_secret(self) -> str:
        """获取本机离线恢复令牌签名密钥，首次调用时自动随机生成。"""
        with self.connection() as conn:
            row = conn.execute("SELECT value FROM auth_meta WHERE key = 'offline_hmac_secret'").fetchone()
            if row is not None and row["value"]:
                return str(row["value"])
            secret_val = secrets.token_hex(32)
            conn.execute(
                "INSERT OR REPLACE INTO auth_meta (key, value) VALUES ('offline_hmac_secret', ?)",
                (secret_val,),
            )
            return secret_val

    def save_jwks(self, issuer: str, jwks_dict: dict[str, Any]) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO jwks_cache (issuer, jwks_json, fetched_at)
                VALUES (?, ?, ?)
                ON CONFLICT(issuer) DO UPDATE SET
                    jwks_json = excluded.jwks_json,
                    fetched_at = excluded.fetched_at
                """,
                (issuer, json.dumps(jwks_dict), utc_now_iso()),
            )

    def get_jwks(self, issuer: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT jwks_json FROM jwks_cache WHERE issuer = ?", (issuer,)).fetchone()
            if row is None:
                return None
            try:
                return json.loads(row["jwks_json"])
            except json.JSONDecodeError:
                return None

    def upsert_auth_snapshot(
        self,
        *,
        user_id: str,
        email: str,
        display_name: str,
        raw_token: str,
        claims: dict[str, Any],
        grace_days: int = 7,
        library_root: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        now_iso = now.isoformat()
        grace_iso = (now + timedelta(days=grace_days)).isoformat()
        token_hash = hash_secret_token(raw_token)
        claims_str = json.dumps(claims, ensure_ascii=False)

        with self.connection() as conn:
            conn.execute("UPDATE auth_snapshots SET is_active = 0 WHERE supabase_user_id != ?", (user_id,))
            conn.execute(
                """
                INSERT INTO auth_snapshots (
                    supabase_user_id, email, display_name, token_hash, claims_json,
                    verified_at, grace_expires_at, library_root, is_active, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(supabase_user_id) DO UPDATE SET
                    email = excluded.email,
                    display_name = CASE
                        WHEN excluded.display_name != '' THEN excluded.display_name
                        ELSE auth_snapshots.display_name
                    END,
                    token_hash = excluded.token_hash,
                    claims_json = excluded.claims_json,
                    verified_at = excluded.verified_at,
                    grace_expires_at = excluded.grace_expires_at,
                    library_root = COALESCE(excluded.library_root, auth_snapshots.library_root),
                    is_active = 1,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    email,
                    display_name,
                    token_hash,
                    claims_str,
                    now_iso,
                    grace_iso,
                    library_root,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM auth_snapshots WHERE supabase_user_id = ?", (user_id,)
            ).fetchone()
        assert row is not None
        return self._snapshot_row_to_dict(row)

    @staticmethod
    def _snapshot_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_active"] = bool(d.get("is_active", 0))
        try:
            d["claims"] = json.loads(d.pop("claims_json", "{}") or "{}")
        except json.JSONDecodeError:
            d["claims"] = {}
        return d

    def get_snapshot(self, user_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM auth_snapshots WHERE supabase_user_id = ?", (user_id,)
            ).fetchone()
            return self._snapshot_row_to_dict(row) if row is not None else None

    def get_active_snapshot(self) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM auth_snapshots
                WHERE is_active = 1
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ).fetchone()
            return self._snapshot_row_to_dict(row) if row is not None else None

    def set_user_library_root(self, user_id: str, library_root: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE auth_snapshots
                SET library_root = ?, updated_at = ?
                WHERE supabase_user_id = ?
                """,
                (library_root, utc_now_iso(), user_id),
            )
        return self.get_snapshot(user_id)

    def revoke_active_sessions(self, user_id: str | None = None) -> None:
        now_iso = utc_now_iso()
        with self.connection() as conn:
            if user_id:
                conn.execute(
                    "UPDATE auth_snapshots SET is_active = 0, updated_at = ? WHERE supabase_user_id = ?",
                    (now_iso, user_id),
                )
            else:
                conn.execute("UPDATE auth_snapshots SET is_active = 0, updated_at = ?", (now_iso,))

    def get_valid_device_session(self, raw_token: str) -> dict[str, Any] | None:
        token_hash = hash_secret_token(raw_token)
        now = utc_now()
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM lan_device_sessions
                WHERE token_hash = ? AND revoked_at IS NULL
                """,
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            try:
                exp_dt = datetime.fromisoformat(str(row["expires_at"]))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                return None
            if exp_dt <= now:
                return None
            conn.execute(
                "UPDATE lan_device_sessions SET last_active_at = ? WHERE id = ?",
                (now.isoformat(), row["id"]),
            )
            return dict(row)

    def list_device_sessions(self, user_id: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, supabase_user_id, device_name, ip_address, expires_at, revoked_at, last_active_at
                FROM lan_device_sessions
                WHERE supabase_user_id = ?
                ORDER BY last_active_at DESC
                """,
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def revoke_device_session(self, session_id: str, *, user_id: str | None = None) -> bool:
        now_iso = utc_now_iso()
        with self.connection() as conn:
            if user_id:
                cur = conn.execute(
                    "UPDATE lan_device_sessions SET revoked_at = ? WHERE id = ? AND supabase_user_id = ?",
                    (now_iso, session_id, user_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE lan_device_sessions SET revoked_at = ? WHERE id = ?",
                    (now_iso, session_id),
                )
            return cur.rowcount > 0

    def revoke_device_session_by_token(self, raw_token: str) -> bool:
        token_hash = hash_secret_token(raw_token)
        now_iso = utc_now_iso()
        with self.connection() as conn:
            cur = conn.execute(
                "UPDATE lan_device_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (now_iso, token_hash),
            )
            return cur.rowcount > 0

    def _ensure_pairing_columns(self, conn: Any) -> None:
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(lan_pairing_codes)").fetchall()}
        if "qr_token_hash" not in cols:
            conn.execute("ALTER TABLE lan_pairing_codes ADD COLUMN qr_token_hash TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_lan_pairing_qr_hash ON lan_pairing_codes(qr_token_hash)"
            )

    def create_pairing_code(
        self,
        user_id: str,
        *,
        ttl_seconds: int = 180,
    ) -> dict[str, Any]:
        """生成 6 位配对码与高熵扫码 Token，默认 3 分钟有效且单次消费。"""
        from datetime import timedelta

        now = utc_now()
        now_iso = now.isoformat()
        expires_at = (now + timedelta(seconds=max(30, int(ttl_seconds)))).isoformat()
        qr_token = f"pfqr_{secrets.token_urlsafe(24)}"
        qr_hash = hash_secret_token(qr_token)

        with self.connection() as conn:
            self._ensure_pairing_columns(conn)
            # 清理已过期/已使用旧记录，并将同一用户尚未使用的旧码失效，避免旧码堆积与冲突
            conn.execute(
                "DELETE FROM lan_pairing_codes WHERE used_at IS NOT NULL OR expires_at <= ?",
                (now_iso,),
            )
            conn.execute(
                "UPDATE lan_pairing_codes SET used_at = ? WHERE supabase_user_id = ? AND used_at IS NULL",
                (now_iso, user_id),
            )
            code = ""
            for _ in range(16):
                candidate = f"{secrets.randbelow(1_000_000):06d}"
                exists = conn.execute(
                    "SELECT 1 FROM lan_pairing_codes WHERE code = ?",
                    (candidate,),
                ).fetchone()
                if exists is None:
                    code = candidate
                    break
            if not code:
                raise RuntimeError("无法生成唯一的 6 位局域网配对码")
            conn.execute(
                """
                INSERT INTO lan_pairing_codes (code, supabase_user_id, expires_at, used_at, qr_token_hash)
                VALUES (?, ?, ?, NULL, ?)
                """,
                (code, user_id, expires_at, qr_hash),
            )
        return {
            "code": code,
            "qr_token": qr_token,
            "expires_at": expires_at,
            "expires_in_seconds": max(30, int(ttl_seconds)),
        }

    def consume_pairing_code(
        self,
        *,
        code: str | None = None,
        qr_token: str | None = None,
    ) -> dict[str, Any] | None:
        """原子性校验并单次消费 6 位配对码或高熵 QR Token。"""
        clean_code = "".join(ch for ch in (code or "") if ch.isdigit())
        clean_qr = (qr_token or "").strip()
        if not clean_code and not clean_qr:
            return None

        now_iso = utc_now_iso()
        with self.connection() as conn:
            self._ensure_pairing_columns(conn)
            if clean_qr:
                qr_hash = hash_secret_token(clean_qr)
                row = conn.execute(
                    """
                    SELECT code, supabase_user_id, expires_at
                    FROM lan_pairing_codes
                    WHERE qr_token_hash = ? AND used_at IS NULL AND expires_at > ?
                    """,
                    (qr_hash, now_iso),
                ).fetchone()
            else:
                if len(clean_code) != 6:
                    return None
                row = conn.execute(
                    """
                    SELECT code, supabase_user_id, expires_at
                    FROM lan_pairing_codes
                    WHERE code = ? AND used_at IS NULL AND expires_at > ?
                    """,
                    (clean_code, now_iso),
                ).fetchone()
            if row is None:
                return None

            cur = conn.execute(
                """
                UPDATE lan_pairing_codes
                SET used_at = ?
                WHERE code = ? AND used_at IS NULL AND expires_at > ?
                """,
                (now_iso, str(row["code"]), now_iso),
            )
            if cur.rowcount != 1:
                return None
            return dict(row)

    def create_device_session(
        self,
        *,
        user_id: str,
        device_name: str,
        ip_address: str,
        ttl_days: int = 30,
    ) -> tuple[str, dict[str, Any]]:
        """签发并持久化 30 天局域网设备免密访问令牌（仅存 SHA-256 哈希）。"""
        from datetime import timedelta

        now = utc_now()
        now_iso = now.isoformat()
        expires_at = (now + timedelta(days=max(1, int(ttl_days)))).isoformat()
        session_id = f"dev_{secrets.token_hex(12)}"
        raw_token = f"pf_lan_{secrets.token_urlsafe(32)}"
        token_hash = hash_secret_token(raw_token)
        clean_name = (device_name or "手机端设备").strip()[:64] or "手机端设备"
        clean_ip = (ip_address or "unknown").strip()[:64] or "unknown"

        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO lan_device_sessions (
                    id, supabase_user_id, token_hash, device_name, ip_address, expires_at, revoked_at, last_active_at
                )
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (session_id, user_id, token_hash, clean_name, clean_ip, expires_at, now_iso),
            )
        return raw_token, {
            "id": session_id,
            "supabase_user_id": user_id,
            "device_name": clean_name,
            "ip_address": clean_ip,
            "expires_at": expires_at,
            "revoked_at": None,
            "last_active_at": now_iso,
        }
