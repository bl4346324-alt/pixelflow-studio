"""PRD V3 Phase 4 测试：桌面端 QR / 6 位配对码生成、单次兑换、30 天局域网设备令牌、踢下线与移动端快捷选片。"""

from __future__ import annotations

import base64
import io
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from app.api.auth import AUTH_COOKIE_NAME
from app.main import create_app


def _b64u_int(val: int, length: int = 32) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).decode("ascii").rstrip("=")


def _generate_es256_keypair(kid: str = "phase4-es256-kid"):
    priv = ec.generate_private_key(ec.SECP256R1())
    pub_nums = priv.public_key().public_numbers()
    jwk_dict = {
        "kty": "EC",
        "crv": "P-256",
        "alg": "ES256",
        "use": "sig",
        "ext": True,
        "kid": kid,
        "x": _b64u_int(pub_nums.x, 32),
        "y": _b64u_int(pub_nums.y, 32),
    }
    return priv, {"keys": [jwk_dict]}


def _sign_supabase_jwt(
    priv,
    *,
    kid: str = "phase4-es256-kid",
    issuer: str = "https://mockproj.supabase.co/auth/v1",
    sub: str = "user-phase4",
    email: str = "studio@example.com",
    display_name: str = "Studio Owner",
) -> str:
    now = int(time.time())
    payload = {
        "iss": issuer,
        "sub": sub,
        "aud": "authenticated",
        "email": email,
        "user_metadata": {"display_name": display_name},
        "iat": now,
        "exp": now + 3600,
    }
    return jwt.encode(payload, priv, algorithm="ES256", headers={"kid": kid})


def _make_sample_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    arr = np.zeros((640, 960, 3), dtype=np.uint8)
    arr[:, :, 0] = np.linspace(45, 220, 960, dtype=np.uint8)
    arr[:, :, 1] = np.linspace(80, 165, 640, dtype=np.uint8)[:, None]
    arr[:, :, 2] = 140
    Image.fromarray(arr, mode="RGB").save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _create_authed_client(tmp_path: Path):
    priv, jwks_payload = _generate_es256_keypair()
    supa_url = "https://mockproj.supabase.co"
    auth_db = tmp_path / "local_auth.db"
    lib_root = tmp_path / "Library"
    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=True,
        auth_db_path=auth_db,
        supabase_url=supa_url,
        jwks_fetcher=lambda _url: jwks_payload,
    )
    jwt_token = _sign_supabase_jwt(priv)
    return app, jwt_token, auth_db, lib_root


def test_pair_create_requires_desktop_auth_and_invalidates_prior_code(tmp_path: Path) -> None:
    app, jwt_token, _auth_db, lib_root = _create_authed_client(tmp_path)
    with TestClient(app) as client:
        unauth = client.post("/api/auth/pair/create")
        assert unauth.status_code == 401

        verified = client.post(
            "/api/auth/verify",
            json={"access_token": jwt_token, "library_root": str(lib_root)},
        )
        assert verified.status_code == 200

        first = client.post(
            "/api/auth/pair/create",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        assert first.status_code == 200
        first_data = first.json()
        assert len(first_data["code"]) == 6
        assert first_data["code"].isdigit()
        assert first_data["qr_token"].startswith("pfqr_")
        assert first_data["expires_in_seconds"] == 180
        assert isinstance(first_data["lan_urls"], list)

        # 重新生成后旧配对码自动作废
        second = client.post(
            "/api/auth/pair/create",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        assert second.status_code == 200
        second_data = second.json()
        assert second_data["qr_token"] != first_data["qr_token"]

        stale_exchange = client.post(
            "/api/auth/pair/exchange",
            json={"code": first_data["code"], "device_name": "Old Try"},
        )
        assert stale_exchange.status_code == 401


def test_pair_exchange_code_single_use_expiry_and_mobile_culling(tmp_path: Path) -> None:
    app, jwt_token, auth_db, lib_root = _create_authed_client(tmp_path)
    with TestClient(app) as client:
        client.post(
            "/api/auth/verify",
            json={"access_token": jwt_token, "library_root": str(lib_root)},
        )
        desktop_headers = {"Authorization": f"Bearer {jwt_token}"}

        # 上传 1 张样本照片，验证手机令牌可检索与快捷精选
        up = client.post(
            "/api/workspace/upload",
            headers=desktop_headers,
            files={"file": ("sample.jpg", _make_sample_jpeg_bytes(), "image/jpeg")},
        )
        assert up.status_code == 200
        photo_id = up.json()["photo"]["id"]

        created = client.post("/api/auth/pair/create", headers=desktop_headers).json()

        # 手机用 6 位配对码（故意带空格）公开兑换，无需登录态
        client.cookies.clear()
        spaced_code = f"{created['code'][:3]} {created['code'][3:]}"
        ex = client.post(
            "/api/auth/pair/exchange",
            json={"code": spaced_code, "device_name": "测试 iPhone"},
        )
        assert ex.status_code == 200
        ex_data = ex.json()
        lan_token = ex_data["access_token"]
        assert lan_token.startswith("pf_lan_")
        assert ex_data["user"]["via_device_session"] is True
        assert ex_data["user"]["display_name"] == "测试 iPhone"
        assert ex.cookies.get(AUTH_COOKIE_NAME) == lan_token

        # 单次消费校验：同一配对码与对应的 QR Token 均不能二次兑换
        client.cookies.clear()
        assert client.post("/api/auth/pair/exchange", json={"code": created["code"]}).status_code == 401
        assert client.post("/api/auth/pair/exchange", json={"qr_token": created["qr_token"]}).status_code == 401

        # 过期的配对码也必须被拒绝
        expired_create = client.post("/api/auth/pair/create", headers=desktop_headers).json()
        with sqlite3.connect(auth_db) as conn:
            past_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
            conn.execute(
                "UPDATE lan_pairing_codes SET expires_at = ? WHERE code = ?",
                (past_iso, expired_create["code"]),
            )
            conn.commit()
        assert client.post("/api/auth/pair/exchange", json={"code": expired_create["code"]}).status_code == 401

        # 使用 pf_lan_ 令牌访问受保护接口、WebSocket 与快捷精选
        mob_headers = {"Authorization": f"Bearer {lan_token}"}
        me = client.get("/api/auth/me", headers=mob_headers)
        assert me.status_code == 200
        assert me.json()["user"]["via_device_session"] is True

        photos_resp = client.get("/api/photos?include_hidden=true", headers=mob_headers)
        assert photos_resp.status_code == 200
        assert photos_resp.json()["total"] == 1

        cull_resp = client.patch(
            "/api/culling/status",
            headers=mob_headers,
            json={"photo_ids": [photo_id], "cull_status": "pick"},
        )
        assert cull_resp.status_code == 200
        assert client.get(f"/api/photos/{photo_id}", headers=mob_headers).json()["cull_status"] == "pick"

        with client.websocket_connect(f"/ws/events?token={lan_token}") as ws:
            evt = ws.receive_json()
            assert evt["type"] == "ws.connected"


def test_qr_token_device_list_kick_off_and_self_revoke(tmp_path: Path) -> None:
    app, jwt_token, _auth_db, lib_root = _create_authed_client(tmp_path)
    with TestClient(app) as client:
        client.post(
            "/api/auth/verify",
            json={"access_token": jwt_token, "library_root": str(lib_root)},
        )
        desktop_headers = {"Authorization": f"Bearer {jwt_token}"}

        # 绑定第 1 台设备（扫码）
        c1 = client.post("/api/auth/pair/create", headers=desktop_headers).json()
        client.cookies.clear()
        dev1 = client.post(
            "/api/auth/pair/exchange",
            headers={"X-Forwarded-For": "192.168.1.51"},
            json={"qr_token": c1["qr_token"], "device_name": "摄影师 iPhone"},
        ).json()

        # 绑定第 2 台设备（扫码）
        c2 = client.post("/api/auth/pair/create", headers=desktop_headers).json()
        client.cookies.clear()
        dev2 = client.post(
            "/api/auth/pair/exchange",
            headers={"X-Forwarded-For": "192.168.1.52"},
            json={"qr_token": c2["qr_token"], "device_name": "助理 Android"},
        ).json()

        listed = client.get("/api/auth/lan-devices", headers=desktop_headers).json()["devices"]
        active = [d for d in listed if d["revoked_at"] is None]
        assert len(active) == 2
        assert {d["device_name"] for d in active} == {"摄影师 iPhone", "助理 Android"}
        assert {d["ip_address"] for d in active} == {"192.168.1.51", "192.168.1.52"}

        # 桌面端一键踢掉第 1 台手机
        kick = client.delete(f"/api/auth/lan-devices/{dev1['session_id']}", headers=desktop_headers)
        assert kick.status_code == 200
        assert kick.json()["revoked"] is True

        # 被踢手机立即收到 401 且 WebSocket 断开
        assert client.get("/api/photos", headers={"Authorization": f"Bearer {dev1['access_token']}"}).status_code == 401
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {dev1['access_token']}"}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/events?token={dev1['access_token']}"):
                pass

        # 未被踢的第 2 台手机依然可用
        dev2_headers = {"Authorization": f"Bearer {dev2['access_token']}"}
        assert client.get("/api/photos", headers=dev2_headers).status_code == 200

        # 第 2 台手机主动退出（只注销自身设备，不影响桌面端离线宽限凭证）
        client.cookies.clear()
        self_rev = client.post("/api/auth/lan-devices/self/revoke", headers=dev2_headers)
        assert self_rev.status_code == 200
        assert self_rev.json()["revoked"] is True
        assert client.get("/api/photos", headers=dev2_headers).status_code == 401

        offline = client.get("/api/auth/offline-status").json()
        assert offline["valid"] is True

        # 安全防线：远端局域网 IP 禁止调用 offline-resume 绕过配对
        lan_resume = client.post(
            "/api/auth/offline-resume",
            headers={"X-Forwarded-For": "192.168.1.99"},
        )
        assert lan_resume.status_code == 403


def test_pair_exchange_rate_limit_blocks_otp_bruteforce(tmp_path: Path) -> None:
    app, jwt_token, _auth_db, lib_root = _create_authed_client(tmp_path)
    with TestClient(app) as client:
        client.post(
            "/api/auth/verify",
            json={"access_token": jwt_token, "library_root": str(lib_root)},
        )
        headers = {"X-Forwarded-For": "192.168.88.99"}
        for _ in range(12):
            resp = client.post("/api/auth/pair/exchange", headers=headers, json={"code": "999999"})
            assert resp.status_code == 401

        blocked = client.post("/api/auth/pair/exchange", headers=headers, json={"code": "999999"})
        assert blocked.status_code == 429
