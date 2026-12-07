"""PRD V3 Phase 1 全栈核心测试：Supabase ES256 JWKS 验签、7 天离线宽限、DB v3 迁移、AI 废片初筛与连拍聚类。"""

from __future__ import annotations

import base64
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import jwt
import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from app.core import Database, SCHEMA_VERSION, init_workspace
from app.culling import analyze_photo_quality, cluster_and_rank_bursts
from app.main import create_app


def _b64u_int(val: int, length: int = 32) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).decode("ascii").rstrip("=")


def _generate_es256_keypair(kid: str = "test-es256-kid"):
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
    kid: str = "test-es256-kid",
    issuer: str = "https://mockproj.supabase.co/auth/v1",
    sub: str = "user-1234",
    email: str = "photog@example.com",
    display_name: str = "Photographer",
    exp_offset_sec: int = 3600,
) -> str:
    now = int(time.time())
    payload = {
        "iss": issuer,
        "sub": sub,
        "aud": "authenticated",
        "email": email,
        "user_metadata": {"display_name": display_name},
        "iat": now,
        "exp": now + exp_offset_sec,
    }
    return jwt.encode(payload, priv, algorithm="ES256", headers={"kid": kid})


def _make_sharp_image(w: int = 800, h: int = 600) -> np.ndarray:
    img = np.full((h, w, 3), 120, dtype=np.uint8)
    for y in range(40, h - 40, 24):
        for x in range(40, w - 40, 24):
            if ((x + y) // 24) % 2 == 0:
                img[y : y + 12, x : x + 12] = (235, 225, 210)
            else:
                img[y : y + 12, x : x + 12] = (32, 38, 46)
    cv2.putText(img, "PIXELFLOW FOCUS TEST", (90, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 210, 90), 3)
    return img


def test_supabase_es256_auth_offline_grace_and_api_enforcement(tmp_path: Path) -> None:
    priv, jwks_payload = _generate_es256_keypair()
    other_priv, _ = _generate_es256_keypair(kid="wrong-kid")
    supa_url = "https://mockproj.supabase.co"
    issuer = f"{supa_url}/auth/v1"
    auth_db = tmp_path / "local_auth.db"
    lib_default = tmp_path / "DefaultLib"
    lib_user = tmp_path / "AliceLib"

    online_enabled = {"ok": True}

    def _jwks_loader(_url: str) -> dict:
        if not online_enabled["ok"]:
            raise RuntimeError("Network offline")
        return jwks_payload

    app = create_app(
        library_root=lib_default,
        enable_watcher=False,
        require_auth=True,
        auth_db_path=auth_db,
        supabase_url=supa_url,
        jwks_fetcher=_jwks_loader,
    )

    with TestClient(app) as client:
        # 1. /api/health 公开放行；其余受保护接口与 WebSocket 未授权均拦截 401/4401
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/photos").status_code == 401
        assert client.get("/api/culling/groups").status_code == 401
        assert client.get("/api/workspace").status_code == 401
        with pytest.raises(WebSocketDisconnect) as ws_exc:
            with client.websocket_connect("/ws/events"):
                pass
        assert ws_exc.value.code == 4401

        # 2. 伪造密钥签名拒绝 401
        forged = _sign_supabase_jwt(other_priv, kid="wrong-kid", issuer=issuer)
        forged_res = client.post("/api/auth/verify", json={"access_token": forged})
        assert forged_res.status_code == 401
        assert "无法获取匹配的 Supabase JWKS 公钥" in forged_res.json()["detail"]

        # 3. 真实 ES256 JWT 验签成功，绑定独立用户图库并写入 7 天离线快照
        valid_jwt = _sign_supabase_jwt(priv, issuer=issuer, sub="user-alice", email="alice@pixelflow.dev")
        v_res = client.post(
            "/api/auth/verify",
            json={"access_token": valid_jwt, "library_root": str(lib_user)},
        )
        assert v_res.status_code == 200
        v_json = v_res.json()
        assert v_json["user"]["user_id"] == "user-alice"
        assert v_json["user"]["offline_grace"] is False
        assert v_json["offline_status"]["valid"] is True
        assert v_json["offline_status"]["days_remaining"] > 6.5

        # 带 Token 可正常访问 REST API 与 WebSocket
        authed_headers = {"Authorization": f"Bearer {valid_jwt}"}
        assert client.get("/api/photos", headers=authed_headers).status_code == 200
        with client.websocket_connect(f"/ws/events?token={valid_jwt}") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "ws.connected"
            assert Path(msg["payload"]["library_root"]) == lib_user.resolve()

        # 4. 模拟断网且短期 access_token 已过期 -> 凭借本地缓存 JWKS + 7 天离线宽限继续放行
        online_enabled["ok"] = False
        expired_jwt = _sign_supabase_jwt(
            priv,
            issuer=issuer,
            sub="user-alice",
            email="alice@pixelflow.dev",
            exp_offset_sec=-1800,
        )
        off_res = client.get("/api/photos", headers={"Authorization": f"Bearer {expired_jwt}"})
        assert off_res.status_code == 200
        me_off = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_jwt}"}).json()
        assert me_off["user"]["offline_grace"] is True

        # 离线无网启动还可通过 /api/auth/offline-resume 恢复工作台会话
        resumed = client.post("/api/auth/offline-resume")
        assert resumed.status_code == 200
        resume_token = resumed.json()["access_token"]
        assert client.get("/api/photos", headers={"Authorization": f"Bearer {resume_token}"}).status_code == 200

        # 5. 超过 7 天宽限期后，离线会话与过期 JWT 全部拒绝 401
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        with app.state.auth_service.store.connection() as conn:
            conn.execute(
                "UPDATE auth_snapshots SET grace_expires_at = ? WHERE supabase_user_id = ?",
                (past, "user-alice"),
            )
        assert client.get("/api/photos", headers={"Authorization": f"Bearer {expired_jwt}"}).status_code == 401
        assert client.get("/api/photos", headers={"Authorization": f"Bearer {resume_token}"}).status_code == 401
        assert client.post("/api/auth/offline-resume").status_code == 401

        # 6. 恢复在线发新 JWT -> 重置 7 天宽限，随后退出登录彻底吊销本地快照
        fresh_jwt = _sign_supabase_jwt(priv, issuer=issuer, sub="user-alice")
        assert client.post("/api/auth/verify", json={"access_token": fresh_jwt}).status_code == 200
        assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {fresh_jwt}"}).status_code == 200
        assert client.get("/api/auth/offline-status").json()["valid"] is False
        assert client.get("/api/photos", headers={"Authorization": f"Bearer {expired_jwt}"}).status_code == 401


def test_database_v2_to_v3_migration_preserves_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v2.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
        INSERT INTO schema_migrations (version, applied_at) VALUES (1, '2026-12-01T00:00:00Z');
        INSERT INTO schema_migrations (version, applied_at) VALUES (2, '2026-12-02T00:00:00Z');
        CREATE TABLE photos (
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
        CREATE TABLE photo_renders (
            id TEXT PRIMARY KEY,
            photo_id TEXT NOT NULL,
            engine TEXT NOT NULL,
            preset_id TEXT NOT NULL,
            grading_json TEXT NOT NULL,
            render_path TEXT NOT NULL,
            psd_path TEXT,
            jsx_path TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO photos (
            id, original_path, thumb_path, render_path, category, confidence,
            active_preset, active_engine, grading_json, exif_taken_at, year_month, created_at, updated_at
        ) VALUES (
            'legacy1', '2026-10/自然风光/IMG_1.JPG', '.pixelflow/thumbnails/legacy1.webp',
            '.pixelflow/renders/legacy1_builtin.jpg', '自然风光', 0.91, 'vivid_landscape', 'builtin',
            '{}', '2026-10-01T12:00:00', '2026-10', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    assert SCHEMA_VERSION == 3
    migrated = db.get_photo("legacy1")
    assert migrated is not None
    assert migrated["cull_status"] == "unreviewed"
    assert migrated["sharpness_score"] == 0.0
    assert migrated["reject_reasons"] == []
    assert migrated["faces_json"] == []
    assert migrated["is_burst_best"] is False


def test_ai_quality_sharpness_bokeh_exposure_and_burst_clustering_nfr() -> None:
    sharp_rgb = _make_sharp_image(800, 600)
    blur_rgb = cv2.GaussianBlur(sharp_rgb, (31, 31), sigmaX=9.0)

    t0 = time.perf_counter()
    sharp_m = analyze_photo_quality(sharp_rgb)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 120.0
    assert sharp_m.sharpness_score > 60.0
    assert "blur" not in sharp_m.reject_reasons

    blur_m = analyze_photo_quality(blur_rgb)
    assert blur_m.sharpness_score < 25.0
    assert "blur" in blur_m.reject_reasons

    # 大光圈浅景深防误杀：75% 外围全虚化背景 + 中心区域极其锐利主体
    bokeh = np.full((600, 800, 3), 65, dtype=np.uint8)
    bokeh[200:380, 260:520] = sharp_rgb[200:380, 260:520]
    bokeh_m = analyze_photo_quality(bokeh)
    assert bokeh_m.sharpness_score > 45.0
    assert "blur" not in bokeh_m.reject_reasons

    # 严重过曝 / 欠曝检测
    over_rgb = np.full((320, 480, 3), 252, dtype=np.uint8)
    over_m = analyze_photo_quality(over_rgb)
    assert over_m.exposure_status == "overexposed"
    assert "overexposed" in over_m.reject_reasons

    under_rgb = np.full((320, 480, 3), 6, dtype=np.uint8)
    under_m = analyze_photo_quality(under_rgb)
    assert under_m.exposure_status == "underexposed"
    assert "underexposed" in under_m.reject_reasons

    # NFR 性能验证：1,000 张连拍聚类耗时 < 500ms
    base_vec = np.ones(768, dtype=np.float32)
    base_vec /= np.linalg.norm(base_vec)
    other_vec = np.zeros(768, dtype=np.float32)
    other_vec[0] = 1.0
    other_vec /= np.linalg.norm(other_vec)

    photos = []
    embs = {}
    base_dt = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    for idx in range(1000):
        # 每 5 张构成一个间隔 1s、视觉高度相似的连拍组；组间间隔 30s 且语义切换
        grp_idx = idx // 5
        in_grp = idx % 5
        ts = (base_dt + timedelta(seconds=grp_idx * 40 + in_grp)).isoformat()
        pid = f"p{idx:04d}"
        is_best_cand = in_grp == 2
        photos.append(
            {
                "id": pid,
                "exif_taken_at": ts,
                "created_at": ts,
                "is_hidden_timeline": False,
                "cull_score": 88.0 if is_best_cand else (42.0 + in_grp * 5.0),
                "sharpness_score": 85.0 if is_best_cand else 40.0,
                "reject_reasons": ["blur"] if in_grp == 0 else [],
            }
        )
        embs[pid] = (base_vec if grp_idx % 2 == 0 else other_vec).tobytes()

    t1 = time.perf_counter()
    updates = cluster_and_rank_bursts(photos, embs, max_seconds=8.0, min_similarity=0.88)
    cluster_ms = (time.perf_counter() - t1) * 1000.0
    assert cluster_ms < 500.0
    assert len(updates) == 1000
    assert len({u["burst_group_id"] for u in updates if u["burst_group_id"]}) == 200
    assert sum(int(u["is_burst_best"]) for u in updates) == 200


def _make_natural_scene(w: int = 800, h: int = 600) -> np.ndarray:
    nat = np.zeros((h, w, 3), dtype=np.uint8)
    for y in range(h):
        nat[y, :, 0] = np.clip(220 - y // 4, 20, 255)
        nat[y, :, 1] = np.clip(140 - y // 6, 30, 255)
        nat[y, :, 2] = np.clip(90 + y // 8, 40, 255)
    pts = np.array([[0, int(h * 0.7)], [int(w * 0.22), int(h * 0.43)], [int(w * 0.43), int(h * 0.6)], [int(w * 0.65), int(h * 0.35)], [int(w * 0.85), int(h * 0.55)], [w, int(h * 0.48)], [w, h], [0, h]])
    cv2.fillPoly(nat, [pts], (45, 72, 58))
    rng = np.random.default_rng(42)
    for _ in range(360):
        cx = int(rng.integers(40, w - 40))
        cy = int(rng.integers(int(h * 0.52), h - 20))
        cv2.line(nat, (cx, cy), (cx + int(rng.integers(-12, 12)), cy - int(rng.integers(8, 22))), (185, 210, 140), 2)
    return nat


def test_culling_api_analyze_groups_and_keyboard_status_flow(tmp_path: Path) -> None:
    priv, jwks_payload = _generate_es256_keypair()
    supa_url = "https://mockproj.supabase.co"
    issuer = f"{supa_url}/auth/v1"
    valid_jwt = _sign_supabase_jwt(priv, issuer=issuer, sub="user-cull")

    lib = tmp_path / "CullLib"
    src_dir = tmp_path / "IncomingBurst"
    src_dir.mkdir(parents=True)

    sharp_img = _make_natural_scene(800, 600)
    blur_img = cv2.GaussianBlur(sharp_img, (25, 25), sigmaX=7.0)
    p1 = src_dir / "IMG_1001.JPG"
    p2 = src_dir / "IMG_1002.JPG"

    for idx, (path, arr) in enumerate([(p1, blur_img), (p2, sharp_img)]):
        exif = Image.Exif()
        exif[271] = "Sony"
        exif[272] = "A7M4"
        exif[36867] = f"2026:11:15 14:20:{10 + idx:02d}"
        Image.fromarray(arr, mode="RGB").save(path, format="JPEG", exif=exif, quality=94)

    app = create_app(
        library_root=lib,
        enable_watcher=False,
        require_auth=True,
        auth_db_path=tmp_path / "auth.db",
        supabase_url=supa_url,
        jwks_fetcher=lambda _u: jwks_payload,
    )

    with TestClient(app) as client:
        assert client.post("/api/auth/verify", json={"access_token": valid_jwt}).status_code == 200
        headers = {"Authorization": f"Bearer {valid_jwt}"}

        imp = client.post(
            "/api/workspace/import-paths",
            json={"paths": [str(src_dir)], "copy_outside_files": True},
            headers=headers,
        )
        assert imp.status_code == 200
        assert imp.json()["ingested"] == 2

        analyze_res = client.post("/api/culling/analyze", json={"recompute_quality": True}, headers=headers)
        assert analyze_res.status_code == 200
        cull_summary = analyze_res.json()["culling"]
        assert cull_summary["total_reviewable"] == 2
        assert cull_summary["burst_groups"] == 1
        assert cull_summary["blur"] >= 1
        assert cull_summary["ai_recommended"] == 1

        # 查询连拍折叠组与 AI 推荐精选筛选
        groups_res = client.get("/api/culling/groups", headers=headers)
        assert groups_res.status_code == 200
        groups = groups_res.json()["groups"]
        assert len(groups) == 1
        assert groups[0]["kind"] == "burst"
        assert groups[0]["count"] == 2
        best_id = groups[0]["best_photo"]["id"]
        other_id = next(p["id"] for p in groups[0]["photos"] if p["id"] != best_id)
        assert groups[0]["best_photo"]["sharpness_score"] > 50.0

        # 键盘流打标 Pick / Reject (PATCH /api/culling/status)
        pick_res = client.patch(
            "/api/culling/status",
            json={"photo_ids": [best_id], "cull_status": "pick"},
            headers=headers,
        )
        assert pick_res.status_code == 200
        rej_res = client.patch(
            "/api/culling/status",
            json={"photo_ids": [other_id], "cull_status": "reject"},
            headers=headers,
        )
        assert rej_res.status_code == 200

        picked = client.get("/api/photos?cull_status=pick", headers=headers).json()["items"]
        assert len(picked) == 1 and picked[0]["id"] == best_id
        suspect = client.get("/api/photos?reject_reason=blur", headers=headers).json()["items"]
        assert len(suspect) >= 1 and other_id in [x["id"] for x in suspect]


def test_jwks_fetch_surfaces_reason_and_falls_back_on_socks_proxy_error(tmp_path: Path, monkeypatch) -> None:
    from app.auth import AuthError, LocalAuthStore, SupabaseAuthService

    priv, jwks_payload = _generate_es256_keypair()
    supa_url = "https://mockproj.supabase.co"
    issuer = f"{supa_url}/auth/v1"
    token = _sign_supabase_jwt(priv, issuer=issuer, sub="user-proxy")

    # 1. JWKS 拉取失败且无缓存时，错误信息应透出具体原因而非静默吞掉
    failing_svc = SupabaseAuthService(
        LocalAuthStore(tmp_path / "fail_auth.db"),
        supabase_url=supa_url,
        jwks_fetcher=lambda _u: (_ for _ in ()).throw(TimeoutError("jwks timed out")),
    )
    with pytest.raises(AuthError) as exc_info:
        failing_svc.verify_supabase_jwt(token)
    assert "jwks timed out" in str(exc_info.value)

    # 2. 当环境变量存在 socks5:// 且缺少 socksio 导致 trust_env=True 抛 ImportError 时，应自动回退直连成功验签
    import httpx
    import urllib.request

    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:7890")
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})

    seen_trust_env: list[bool] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return jwks_payload

    class _FakeClient:
        def __init__(self, *, trust_env: bool = True, **_kwargs):
            seen_trust_env.append(trust_env)
            if trust_env:
                raise ImportError("Using SOCKS proxy, but the 'socksio' package is not installed.")

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, _url: str):
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)

    fallback_svc = SupabaseAuthService(
        LocalAuthStore(tmp_path / "fallback_auth.db"),
        supabase_url=supa_url,
    )
    user = fallback_svc.verify_supabase_jwt(token, persist_snapshot=True)
    assert user.user_id == "user-proxy"
    assert seen_trust_env == [True, False]
