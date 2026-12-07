"""Supabase JWKS 本地验签、7 天离线宽限校验与本地恢复令牌服务 (FR-002 / FR-005)。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
import jwt
from jwt import PyJWK

from app.core.paths import get_backend_root

from .store import LocalAuthStore, utc_now

logger = logging.getLogger(__name__)

DEFAULT_SUPABASE_URL = "https://prjkxtuwvqdadvijqkwd.supabase.co"
OFFLINE_TOKEN_PREFIX = "pf_offline_v1."
LAN_TOKEN_PREFIX = "pf_lan_"


class AuthError(Exception):
    """鉴权失败异常，统一映射 HTTP 401。"""


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str
    display_name: str
    offline_grace: bool = False
    via_device_session: bool = False
    grace_expires_at: str | None = None
    library_root: str | None = None


def resolve_supabase_url(explicit_url: str | None = None) -> str:
    """按显式参数 -> 环境变量 -> frontend/.env.local -> 默认项目地址顺序解析 Supabase 根域名。"""
    candidates = [
        explicit_url,
        os.environ.get("PIXELFLOW_SUPABASE_URL"),
        os.environ.get("VITE_SUPABASE_URL"),
    ]
    for item in candidates:
        if item and item.strip():
            return _clean_supabase_root(item)

    env_local = get_backend_root().parent / "frontend" / ".env.local"
    if env_local.is_file():
        for line in env_local.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("VITE_SUPABASE_URL="):
                val = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                if val:
                    return _clean_supabase_root(val)

    return DEFAULT_SUPABASE_URL


def _clean_supabase_root(url: str) -> str:
    clean = url.strip().rstrip("/")
    for suffix in ("/rest/v1", "/auth/v1"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
    return clean


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _is_snapshot_within_grace(snapshot: dict[str, Any] | None) -> tuple[bool, float]:
    if not snapshot or not snapshot.get("is_active"):
        return False, 0.0
    exp = _parse_iso_dt(snapshot.get("grace_expires_at"))
    if exp is None:
        return False, 0.0
    remaining_sec = (exp - utc_now()).total_seconds()
    if remaining_sec <= 0:
        return False, 0.0
    return True, round(remaining_sec / 86400.0, 2)


class SupabaseAuthService:
    """结合 Supabase JWKS 缓存验签、7 天离线宽限与局域网设备令牌校验的服务中枢。"""

    def __init__(
        self,
        store: LocalAuthStore | None = None,
        *,
        supabase_url: str | None = None,
        jwks_fetcher: Callable[[str], dict[str, Any]] | None = None,
        grace_days: int = 7,
    ) -> None:
        self.store = store or LocalAuthStore()
        self.supabase_url = resolve_supabase_url(supabase_url)
        self.expected_issuer = f"{self.supabase_url}/auth/v1"
        self.jwks_url = f"{self.expected_issuer}/.well-known/jwks.json"
        self.jwks_fetcher = jwks_fetcher
        self.grace_days = grace_days
        self._jwks_lock = threading.Lock()

    @staticmethod
    def _fetch_jwks_http(url: str) -> dict[str, Any]:
        """拉取远端 JWKS，兼容跨境慢速 TLS、macOS/Windows 系统代理及缺失 socksio 时的代理回退。"""
        timeout = httpx.Timeout(10.0, connect=6.0)
        env_proxies = [
            os.environ.get(k, "").strip()
            for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
        ]
        has_env_proxy = any(env_proxies)

        attempts: list[dict[str, Any]] = [{"trust_env": True}]
        sys_proxies = urllib.request.getproxies()
        sys_http_proxy = (sys_proxies.get("https") or sys_proxies.get("http") or "").strip()
        if sys_http_proxy.lower().startswith(("http://", "https://")) and sys_http_proxy not in env_proxies:
            attempts.append({"proxy": sys_http_proxy, "trust_env": False})
        if has_env_proxy:
            attempts.append({"trust_env": False})

        last_exc: Exception | None = None
        for idx, cfg in enumerate(attempts):
            max_tries = 2 if idx == 0 else 1
            for attempt_no in range(max_tries):
                try:
                    with httpx.Client(timeout=timeout, follow_redirects=True, **cfg) as client:
                        resp = client.get(url)
                        resp.raise_for_status()
                        return resp.json()
                except ImportError as exc:
                    # 常见于设置了 ALL_PROXY=socks5://... 但运行环境未安装 socksio
                    last_exc = exc
                    break
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    if attempt_no + 1 < max_tries:
                        time.sleep(0.3)
                        continue
                    break
                except Exception as exc:
                    last_exc = exc
                    break

        assert last_exc is not None
        raise last_exc

    def _fetch_remote_jwks(self) -> dict[str, Any]:
        if self.jwks_fetcher is not None:
            payload = self.jwks_fetcher(self.jwks_url)
        else:
            payload = self._fetch_jwks_http(self.jwks_url)
        if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
            raise AuthError("Supabase JWKS 返回格式无效")
        self.store.save_jwks(self.expected_issuer, payload)
        return payload

    def _find_jwk_with_error(
        self, kid: str | None, *, allow_remote_refresh: bool = True
    ) -> tuple[dict[str, Any] | None, Exception | None]:
        with self._jwks_lock:
            cached = self.store.get_jwks(self.expected_issuer)
            matched = self._match_key_in_jwks(cached, kid)
            if matched is not None or not allow_remote_refresh:
                return matched, None
            try:
                fresh = self._fetch_remote_jwks()
            except Exception as exc:
                logger.warning("Failed to fetch Supabase JWKS from %s: %s", self.jwks_url, exc)
                return matched, exc
            return self._match_key_in_jwks(fresh, kid), None

    def _find_jwk(self, kid: str | None, *, allow_remote_refresh: bool = True) -> dict[str, Any] | None:
        matched, _ = self._find_jwk_with_error(kid, allow_remote_refresh=allow_remote_refresh)
        return matched

    @staticmethod
    def _match_key_in_jwks(jwks: dict[str, Any] | None, kid: str | None) -> dict[str, Any] | None:
        if not jwks or not isinstance(jwks.get("keys"), list):
            return None
        keys: list[dict[str, Any]] = jwks["keys"]
        if kid:
            for item in keys:
                if item.get("kid") == kid:
                    return item
            return None
        return keys[0] if keys else None

    @staticmethod
    def _extract_identity(claims: dict[str, Any]) -> tuple[str, str, str]:
        user_id = str(claims.get("sub") or "").strip()
        if not user_id:
            raise AuthError("JWT 缺少用户标识 (sub)")
        email = str(claims.get("email") or "").strip()
        meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
        display_name = str(
            meta.get("display_name")
            or meta.get("full_name")
            or meta.get("name")
            or (email.split("@", 1)[0] if email else user_id[:8])
        ).strip()
        return user_id, email, display_name

    def verify_supabase_jwt(
        self,
        token: str,
        *,
        persist_snapshot: bool = False,
        library_root: str | None = None,
    ) -> AuthenticatedUser:
        """校验 Supabase JWT；若签名可信但已过短期 exp，则在 7 天有效快照内降级放行。"""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError(f"无效的令牌头: {exc}") from exc

        kid = header.get("kid")
        alg = str(header.get("alg") or "")
        if alg not in {"ES256", "RS256", "EdDSA"}:
            raise AuthError(f"不支持的签名算法: {alg or 'unknown'}")

        jwk_dict, fetch_err = self._find_jwk_with_error(kid, allow_remote_refresh=True)
        if jwk_dict is None:
            if fetch_err is not None:
                detail = str(fetch_err).strip() or type(fetch_err).__name__
                raise AuthError(
                    f"无法获取匹配的 Supabase JWKS 公钥（{detail}），请检查网络或代理后重试"
                ) from fetch_err
            raise AuthError("无法获取匹配的 Supabase JWKS 公钥，请先联网登录一次")

        signing_key = PyJWK.from_dict(jwk_dict).key
        try:
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=[alg],
                issuer=self.expected_issuer,
                options={"verify_aud": False},
            )
            user_id, email, display_name = self._extract_identity(claims)
            snapshot = self.store.get_snapshot(user_id)
            if persist_snapshot or snapshot is None or not snapshot.get("is_active"):
                snapshot = self.store.upsert_auth_snapshot(
                    user_id=user_id,
                    email=email,
                    display_name=display_name,
                    raw_token=token,
                    claims=claims,
                    grace_days=self.grace_days,
                    library_root=library_root,
                )
            elif library_root and snapshot.get("library_root") != library_root:
                snapshot = self.store.set_user_library_root(user_id, library_root)

            return AuthenticatedUser(
                user_id=user_id,
                email=email,
                display_name=display_name,
                offline_grace=False,
                grace_expires_at=snapshot.get("grace_expires_at") if snapshot else None,
                library_root=snapshot.get("library_root") if snapshot else library_root,
            )
        except jwt.ExpiredSignatureError as exc:
            # 断网场景：仅在本地验签仍然通过且处于 7 天有效离线宽限快照内时放行
            try:
                claims = jwt.decode(
                    token,
                    signing_key,
                    algorithms=[alg],
                    issuer=self.expected_issuer,
                    options={"verify_exp": False, "verify_aud": False},
                )
            except jwt.PyJWTError as sig_exc:
                raise AuthError(f"JWT 签名校验失败: {sig_exc}") from sig_exc

            user_id, email, display_name = self._extract_identity(claims)
            snapshot = self.store.get_snapshot(user_id)
            grace_ok, _ = _is_snapshot_within_grace(snapshot)
            if not grace_ok or snapshot is None:
                raise AuthError("登录已过期且本地 7 天离线宽限已失效，请联网重新登录") from exc

            return AuthenticatedUser(
                user_id=user_id,
                email=email or str(snapshot.get("email") or ""),
                display_name=display_name or str(snapshot.get("display_name") or ""),
                offline_grace=True,
                grace_expires_at=snapshot.get("grace_expires_at"),
                library_root=snapshot.get("library_root"),
            )
        except jwt.PyJWTError as exc:
            raise AuthError(f"JWT 验签失败: {exc}") from exc

    def issue_offline_resume_token(self) -> tuple[str, AuthenticatedUser]:
        """当前端在无网环境下启动且本机尚在 7 天离线宽限期内时，签发本机离线会话令牌。"""
        snapshot = self.store.get_active_snapshot()
        grace_ok, _ = _is_snapshot_within_grace(snapshot)
        if not grace_ok or snapshot is None:
            raise AuthError("本机暂无可用的 7 天离线宽限会话，请先联网登录")

        payload = {
            "sub": snapshot["supabase_user_id"],
            "grace_expires_at": snapshot["grace_expires_at"],
        }
        payload_b64 = base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).decode("ascii").rstrip("=")
        secret = self.store.get_or_create_signing_secret().encode("utf-8")
        sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
        token = f"{OFFLINE_TOKEN_PREFIX}{payload_b64}.{sig}"
        user = AuthenticatedUser(
            user_id=snapshot["supabase_user_id"],
            email=snapshot.get("email") or "",
            display_name=snapshot.get("display_name") or "",
            offline_grace=True,
            grace_expires_at=snapshot.get("grace_expires_at"),
            library_root=snapshot.get("library_root"),
        )
        return token, user

    def _verify_offline_resume_token(self, token: str) -> AuthenticatedUser:
        body = token[len(OFFLINE_TOKEN_PREFIX) :]
        if "." not in body:
            raise AuthError("离线会话令牌格式无效")
        payload_b64, sig_hex = body.split(".", 1)
        secret = self.store.get_or_create_signing_secret().encode("utf-8")
        expected_sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig_hex, expected_sig):
            raise AuthError("离线会话令牌签名无效")

        pad = "=" * (-len(payload_b64) % 4)
        try:
            payload = json.loads(base64.urlsafe_b64decode((payload_b64 + pad).encode("ascii")))
        except Exception as exc:
            raise AuthError("离线会话令牌载荷损坏") from exc

        user_id = str(payload.get("sub") or "")
        snapshot = self.store.get_snapshot(user_id)
        grace_ok, _ = _is_snapshot_within_grace(snapshot)
        if not grace_ok or snapshot is None:
            raise AuthError("7 天离线宽限期已失效或已退出登录")
        return AuthenticatedUser(
            user_id=user_id,
            email=snapshot.get("email") or "",
            display_name=snapshot.get("display_name") or "",
            offline_grace=True,
            grace_expires_at=snapshot.get("grace_expires_at"),
            library_root=snapshot.get("library_root"),
        )

    def authenticate_request_token(self, token: str | None) -> AuthenticatedUser:
        """统一校验每个 API/WebSocket 请求携带的 Supabase JWT、离线恢复令牌或局域网设备令牌。"""
        if not token or not token.strip():
            raise AuthError("未提供身份认证凭据")
        clean = token.strip()
        if clean.startswith("Bearer "):
            clean = clean[7:].strip()

        if clean.startswith(OFFLINE_TOKEN_PREFIX):
            return self._verify_offline_resume_token(clean)

        if clean.startswith(LAN_TOKEN_PREFIX):
            dev = self.store.get_valid_device_session(clean)
            if dev is None:
                raise AuthError("局域网设备令牌无效、已过期或已被撤销")
            snap = self.store.get_snapshot(dev["supabase_user_id"])
            return AuthenticatedUser(
                user_id=dev["supabase_user_id"],
                email=snap.get("email", "") if snap else "",
                display_name=dev["device_name"],
                offline_grace=False,
                via_device_session=True,
                grace_expires_at=snap.get("grace_expires_at") if snap else None,
                library_root=snap.get("library_root") if snap else None,
            )

        return self.verify_supabase_jwt(clean, persist_snapshot=False)

    def get_offline_status(self) -> dict[str, Any]:
        snapshot = self.store.get_active_snapshot()
        valid, days_remaining = _is_snapshot_within_grace(snapshot)
        if not snapshot:
            return {
                "has_offline_session": False,
                "valid": False,
                "user_id": None,
                "email": None,
                "display_name": None,
                "verified_at": None,
                "grace_expires_at": None,
                "days_remaining": 0.0,
                "library_root": None,
            }
        return {
            "has_offline_session": True,
            "valid": valid,
            "user_id": snapshot["supabase_user_id"],
            "email": snapshot.get("email") or "",
            "display_name": snapshot.get("display_name") or "",
            "verified_at": snapshot.get("verified_at"),
            "grace_expires_at": snapshot.get("grace_expires_at"),
            "days_remaining": days_remaining,
            "library_root": snapshot.get("library_root"),
        }

    def create_lan_pairing(self, user_id: str, *, ttl_seconds: int = 180) -> dict[str, Any]:
        """为当前桌面已登录账号签发 3 分钟单次有效的 6 位配对码与扫码 Token。"""
        if not user_id.strip():
            raise AuthError("请先在桌面端登录账号，再生成手机配对码")
        return self.store.create_pairing_code(user_id.strip(), ttl_seconds=ttl_seconds)

    def _record_pairing_failure(self, client_ip: str) -> None:
        from time import monotonic

        now = monotonic()
        attempts_map = getattr(self, "_pairing_failures", None)
        if attempts_map is None:
            attempts_map = {}
            setattr(self, "_pairing_failures", attempts_map)
        recent = [ts for ts in attempts_map.get(client_ip, []) if (now - ts) < 60.0]
        recent.append(now)
        attempts_map[client_ip] = recent

    def _is_pairing_rate_limited(self, client_ip: str) -> bool:
        from time import monotonic

        now = monotonic()
        attempts_map = getattr(self, "_pairing_failures", None)
        if not attempts_map:
            return False
        recent = [ts for ts in attempts_map.get(client_ip, []) if (now - ts) < 60.0]
        attempts_map[client_ip] = recent
        return len(recent) >= 12

    def exchange_lan_pairing(
        self,
        *,
        code: str | None = None,
        qr_token: str | None = None,
        device_name: str = "手机端设备",
        ip_address: str = "unknown",
        ttl_days: int = 30,
    ) -> tuple[str, AuthenticatedUser, dict[str, Any]]:
        """校验 6 位配对码或 QR Token（3 分钟内单次消费），兑换 30 天局域网设备 Token。"""
        clean_ip = (ip_address or "unknown").strip() or "unknown"
        if not qr_token and self._is_pairing_rate_limited(clean_ip):
            raise AuthError("配对码尝试次数过多，请稍后再试或在桌面端重新生成")

        consumed = self.store.consume_pairing_code(code=code, qr_token=qr_token)
        if consumed is None:
            self._record_pairing_failure(clean_ip)
            raise AuthError("配对码无效、已过期或已被使用，请在桌面端重新生成")

        user_id = str(consumed["supabase_user_id"])
        raw_token, session_row = self.store.create_device_session(
            user_id=user_id,
            device_name=device_name,
            ip_address=clean_ip,
            ttl_days=ttl_days,
        )
        snap = self.store.get_snapshot(user_id)
        user = AuthenticatedUser(
            user_id=user_id,
            email=snap.get("email", "") if snap else "",
            display_name=session_row["device_name"],
            offline_grace=False,
            via_device_session=True,
            grace_expires_at=snap.get("grace_expires_at") if snap else None,
            library_root=snap.get("library_root") if snap else None,
        )
        return raw_token, user, session_row
