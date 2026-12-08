"""Supabase JWT 本地验签、7 天离线宽限、账户注销与设备会话路由 (/api/auth)。"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.auth import AuthError, SupabaseAuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])

AUTH_COOKIE_NAME = "pf_auth_token"


class VerifyAuthRequest(BaseModel):
    access_token: str | None = None
    library_root: str | None = None


def extract_request_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    query_token = request.query_params.get("token")
    if query_token:
        return query_token.strip()
    cookie_token = request.cookies.get(AUTH_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


def _is_loopback_client(request: Request) -> bool:
    host = (request.client.host if request.client else "") or ""
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=7 * 24 * 3600,
        httponly=True,
        samesite="lax",
    )


@router.post("/verify")
def verify_auth_session(body: VerifyAuthRequest, request: Request, response: Response) -> dict[str, Any]:
    """桌面端提交 Supabase JWT，本地验签并刷新 7 天离线宽限快照 (FR-002)。"""
    auth_service: SupabaseAuthService = request.app.state.auth_service
    runtime = request.app.state.runtime

    token = (body.access_token or "").strip() or (extract_request_token(request) or "")
    if not token:
        raise HTTPException(status_code=401, detail="缺少 access_token")

    requested_root = str(Path(body.library_root).expanduser().resolve()) if body.library_root else None
    try:
        user = auth_service.verify_supabase_jwt(
            token,
            persist_snapshot=True,
            library_root=requested_root,
        )
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    target_root = user.library_root
    if target_root and str(runtime.library_root) != str(Path(target_root).expanduser().resolve()):
        runtime.switch_library_root(target_root)
    runtime.sd_service.set_workspace_ready(target_root is not None)

    _set_auth_cookie(response, token)
    return {
        "user": asdict(user),
        "needs_library_setup": target_root is None,
        "library_root": str(runtime.library_root),
        "offline_status": auth_service.get_offline_status(),
    }


@router.get("/offline-status")
def get_offline_status(request: Request) -> dict[str, Any]:
    """查询本机当前是否处于 7 天离线宽限有效期内；仅允许本机回环或已鉴权请求访问。"""
    auth_service: SupabaseAuthService = request.app.state.auth_service
    if not _is_loopback_client(request):
        token = extract_request_token(request)
        try:
            auth_service.authenticate_request_token(token)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
    return auth_service.get_offline_status()


@router.post("/offline-resume")
def resume_offline_session(request: Request, response: Response) -> dict[str, Any]:
    """在无网情况下凭本机有效 7 天离线宽限快照解锁桌面工作台 (FR-002)。"""
    if not _is_loopback_client(request):
        raise HTTPException(status_code=403, detail="仅本机桌面端可直接激活离线宽限会话")

    auth_service: SupabaseAuthService = request.app.state.auth_service
    runtime = request.app.state.runtime
    try:
        token, user = auth_service.issue_offline_resume_token()
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if user.library_root and str(runtime.library_root) != str(Path(user.library_root).expanduser().resolve()):
        runtime.switch_library_root(user.library_root)
    runtime.sd_service.set_workspace_ready(user.library_root is not None)

    _set_auth_cookie(response, token)
    return {
        "access_token": token,
        "user": asdict(user),
        "needs_library_setup": user.library_root is None,
        "library_root": str(runtime.library_root),
        "offline_status": auth_service.get_offline_status(),
    }


@router.get("/me")
def get_current_user(request: Request) -> dict[str, Any]:
    auth_service: SupabaseAuthService = request.app.state.auth_service
    user = getattr(request.state, "user", None)
    return {
        "user": asdict(user) if user is not None else None,
        "offline_status": auth_service.get_offline_status(),
    }


@router.post("/logout")
def logout_current_session(request: Request, response: Response) -> dict[str, Any]:
    auth_service: SupabaseAuthService = request.app.state.auth_service
    runtime = request.app.state.runtime
    user = getattr(request.state, "user", None)
    auth_service.store.revoke_active_sessions(user.user_id if user is not None else None)
    runtime.sd_service.set_workspace_ready(False)
    runtime.sd_service.cancel_active_job(wait=True, timeout=3.0)
    response.delete_cookie(AUTH_COOKIE_NAME)
    return {"logged_out": True}


class PairExchangeRequest(BaseModel):
    code: str | None = None
    qr_token: str | None = None
    device_name: str | None = None


def _extract_client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _infer_device_name(request: Request, requested_name: str | None) -> str:
    clean = (requested_name or "").strip()
    if clean:
        return clean[:64]
    ua = (request.headers.get("user-agent") or "").lower()
    if "iphone" in ua:
        return "iPhone 手机端"
    if "ipad" in ua:
        return "iPad 平板端"
    if "android" in ua:
        return "Android 手机端"
    if "macintosh" in ua or "mac os" in ua:
        return "Mac 浏览器"
    return "手机端设备"


@router.post("/pair/create")
def create_lan_pairing_code(request: Request) -> dict[str, Any]:
    """FR-003：由已认证的桌面端生成 6 位配对码 + 高熵扫码 Token（3 分钟单次有效）。"""
    import os
    from app.api.system import detect_lan_urls

    auth_service = request.app.state.auth_service
    user = getattr(request.state, "user", None)
    if user is None:
        if request.app.state.require_auth:
            raise HTTPException(status_code=401, detail="请先登录桌面端账号，再生成手机配对码")
        active = auth_service.store.get_active_snapshot()
        user_id = str(active["supabase_user_id"]) if active else "local-dev-user"
    else:
        user_id = user.user_id

    pairing = auth_service.create_lan_pairing(user_id, ttl_seconds=180)
    raw_port = os.environ.get("PIXELFLOW_PORT")
    port = int(raw_port) if raw_port and raw_port.isdigit() else (request.url.port or 8000)
    return {
        **pairing,
        "lan_urls": detect_lan_urls(port),
    }


@router.post("/pair/exchange")
def exchange_lan_pairing_code(
    payload: PairExchangeRequest,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    """FR-003/FR-004：移动端凭 6 位配对码或高熵 QR Token 兑换 30 天局域网设备 Token。"""
    if not (payload.code or "").strip() and not (payload.qr_token or "").strip():
        raise HTTPException(status_code=400, detail="请提供 6 位配对码或扫码凭据")

    auth_service = request.app.state.auth_service
    runtime = request.app.state.runtime
    try:
        raw_token, user, session_row = auth_service.exchange_lan_pairing(
            code=payload.code,
            qr_token=payload.qr_token,
            device_name=_infer_device_name(request, payload.device_name),
            ip_address=_extract_client_ip(request),
        )
    except AuthError as exc:
        status_code = 429 if "过多" in str(exc) else 401
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=30 * 86400,
    )
    return {
        "access_token": raw_token,
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "display_name": user.display_name,
            "offline_grace": user.offline_grace,
            "via_device_session": getattr(user, "via_device_session", True),
            "grace_expires_at": user.grace_expires_at,
            "library_root": user.library_root,
        },
        "needs_library_setup": not bool(user.library_root),
        "library_root": user.library_root or str(runtime.library_root),
        "offline_status": auth_service.get_offline_status(),
        "session_id": session_row["id"],
        "expires_at": session_row["expires_at"],
    }


@router.post("/lan-devices/self/revoke")
def revoke_current_lan_device(request: Request, response: Response) -> dict[str, Any]:
    """移动端主动断开当前配对设备，仅吊销自身 pf_lan_ 会话而不影响桌面端登录态。"""
    token = extract_request_token(request)
    revoked = False
    if token:
        revoked = request.app.state.auth_service.store.revoke_device_session_by_token(token)
    response.delete_cookie(key=AUTH_COOKIE_NAME, path="/")
    return {"revoked": revoked}


@router.get("/lan-devices")
def list_lan_devices(request: Request) -> dict[str, Any]:
    auth_service: SupabaseAuthService = request.app.state.auth_service
    user = getattr(request.state, "user", None)
    if user is None:
        return {"devices": []}
    return {"devices": auth_service.store.list_device_sessions(user.user_id)}


@router.delete("/lan-devices/{session_id}")
def revoke_lan_device(session_id: str, request: Request) -> dict[str, Any]:
    auth_service: SupabaseAuthService = request.app.state.auth_service
    user = getattr(request.state, "user", None)
    user_id = user.user_id if user is not None else None
    revoked = auth_service.store.revoke_device_session(session_id, user_id=user_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="Device session not found")
    return {"revoked": True, "session_id": session_id}
