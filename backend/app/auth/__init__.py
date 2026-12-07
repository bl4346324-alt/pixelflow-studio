"""本地鉴权底座包：Supabase JWKS 缓存验签、7 天离线宽限与局域网设备会话。"""

from .store import LocalAuthStore, default_auth_db_path, hash_secret_token
from .verifier import (
    DEFAULT_SUPABASE_URL,
    LAN_TOKEN_PREFIX,
    OFFLINE_TOKEN_PREFIX,
    AuthenticatedUser,
    AuthError,
    SupabaseAuthService,
    resolve_supabase_url,
)

__all__ = [
    "AuthError",
    "AuthenticatedUser",
    "DEFAULT_SUPABASE_URL",
    "LAN_TOKEN_PREFIX",
    "LocalAuthStore",
    "OFFLINE_TOKEN_PREFIX",
    "SupabaseAuthService",
    "default_auth_db_path",
    "hash_secret_token",
    "resolve_supabase_url",
]
