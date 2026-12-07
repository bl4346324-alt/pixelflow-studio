"""PRD V3 Phase 2 核心测试：轻量闭眼 ONNX 检测、防误杀门控、连拍选 Best 与接口闭环。"""

from __future__ import annotations

import base64
import time
from pathlib import Path

import cv2
import jwt
import numpy as np
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PIL import Image

from app.core.paths import get_models_dir
from app.culling import OCEC_FILENAME, EyeStateDetector, analyze_photo_quality, get_eye_detector
from app.main import create_app


def _b64u_int(val: int, length: int = 32) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).decode("ascii").rstrip("=")


def _make_portrait_rgb(*, eyes_open: bool, w: int = 640, h: int = 640) -> tuple[np.ndarray, list[dict]]:
    """构造含标准比例人脸与可调节睁/闭眼状态的人像测试图及对应 YuNet 归一化关键点。"""
    img = np.full((h, w, 3), (78, 92, 112), dtype=np.uint8)
    # 头肩与皮肤轮廓
    cv2.ellipse(img, (w // 2, int(h * 0.92)), (190, 140), 0, 180, 360, (44, 62, 82), -1)
    cv2.ellipse(img, (w // 2, int(h * 0.45)), (118, 152), 0, 0, 360, (218, 178, 152), -1)

    re_cx, re_cy = int(w * 0.41), int(h * 0.40)
    le_cx, le_cy = int(w * 0.59), int(h * 0.40)
    nose_x, nose_y = int(w * 0.50), int(h * 0.49)

    for cx, cy in ((re_cx, re_cy), (le_cx, le_cy)):
        # 眉弓
        cv2.ellipse(img, (cx, cy - 22), (24, 6), 0, 180, 360, (52, 38, 30), 3)
        if eyes_open:
            cv2.ellipse(img, (cx, cy), (20, 9), 0, 0, 360, (245, 245, 245), -1)
            cv2.circle(img, (cx, cy), 7, (40, 28, 22), -1)
            cv2.circle(img, (cx - 2, cy - 2), 2, (255, 255, 255), -1)
            cv2.ellipse(img, (cx, cy), (20, 9), 0, 180, 360, (32, 24, 20), 2)
        else:
            cv2.ellipse(img, (cx, cy - 2), (19, 6), 0, 10, 170, (48, 36, 30), 2)
            for dx in range(-12, 13, 4):
                cv2.line(img, (cx + dx, cy + 4), (cx + dx, cy + 7), (42, 32, 26), 1)

    # 鼻影与嘴唇
    cv2.line(img, (nose_x, re_cy + 8), (nose_x, nose_y), (188, 146, 122), 2)
    cv2.ellipse(img, (w // 2, int(h * 0.58)), (28, 9), 0, 0, 360, (175, 92, 96), -1)

    bx = (w // 2 - 118) / w
    by = (int(h * 0.45) - 152) / h
    bw = 236 / w
    bh = 304 / h
    faces = [
        {
            "bbox_norm": [round(bx, 4), round(by, 4), round(bw, 4), round(bh, 4)],
            "area_ratio": round(bw * bh, 4),
            "confidence": 0.96,
            "landmarks_norm": [
                [round(re_cx / w, 4), round(re_cy / h, 4)],
                [round(le_cx / w, 4), round(le_cy / h, 4)],
                [round(nose_x / w, 4), round(nose_y / h, 4)],
                [0.43, 0.58],
                [0.57, 0.58],
            ],
        }
    ]
    return img, faces


def test_eye_state_onnx_model_bundle_and_open_closed_inference() -> None:
    model_path = get_models_dir() / OCEC_FILENAME
    assert model_path.is_file(), f"Missing lightweight eye model: {model_path}"
    assert model_path.stat().st_size < 2 * 1024 * 1024

    det = EyeStateDetector(model_path=model_path)
    assert det.is_available

    open_img, open_faces = _make_portrait_rgb(eyes_open=True)
    closed_img, closed_faces = _make_portrait_rgb(eyes_open=False)

    open_res = det.detect_face_eyes(open_img, open_faces)
    assert open_res.eye_status == "open"
    assert open_res.eye_probs is not None and min(open_res.eye_probs) > 0.60

    closed_res = det.detect_face_eyes(closed_img, closed_faces)
    assert closed_res.eye_status == "closed"
    assert closed_res.eye_probs is not None and max(closed_res.eye_probs) < 0.45

    # FR-202 防误杀门控验证：小人脸 (< 1.5%)、大侧脸、缺失关键点均跳过闭眼判定
    tiny_face = [{**closed_faces[0], "area_ratio": 0.01}]
    assert det.detect_face_eyes(closed_img, tiny_face).skip_reason == "face_too_small"
    assert det.detect_face_eyes(closed_img, tiny_face).eye_status == "unknown"

    profile_face = [
        {
            **closed_faces[0],
            "landmarks_norm": [
                [0.41, 0.40],
                [0.59, 0.40],
                [0.72, 0.49],  # 鼻尖大幅偏出双眼中心（侧脸）
            ],
        }
    ]
    assert det.detect_face_eyes(closed_img, profile_face).skip_reason == "steep_profile"
    assert det.detect_face_eyes(closed_img, profile_face).eye_status == "unknown"

    no_lm_face = [{"bbox_norm": closed_faces[0]["bbox_norm"], "area_ratio": 0.2, "confidence": 0.95}]
    assert det.detect_face_eyes(closed_img, no_lm_face).eye_status == "unknown"


def test_eye_blink_analyzer_nfr_latency_and_api_burst_best(tmp_path: Path) -> None:
    open_img, open_faces = _make_portrait_rgb(eyes_open=True)
    closed_img, closed_faces = _make_portrait_rgb(eyes_open=False)

    # 预热一次 ONNX Session
    _ = analyze_photo_quality(open_img, open_faces, eye_detector=get_eye_detector())

    t0 = time.perf_counter()
    m_open = analyze_photo_quality(open_img, open_faces, eye_detector=get_eye_detector())
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 120.0
    assert m_open.eye_status == "open"
    assert "eyes_closed" not in m_open.reject_reasons

    m_closed = analyze_photo_quality(closed_img, closed_faces, eye_detector=get_eye_detector())
    assert m_closed.eye_status == "closed"
    assert "eyes_closed" in m_closed.reject_reasons
    assert m_open.cull_score > m_closed.cull_score + 15.0

    # E2E 验证：将睁眼与闭眼连拍入库，通过 API 重新初筛应识别闭眼并选出睁眼作为 Best
    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    jwks = {
        "keys": [
            {
                "kty": "EC",
                "crv": "P-256",
                "alg": "ES256",
                "use": "sig",
                "kid": "p2-kid",
                "x": _b64u_int(nums.x, 32),
                "y": _b64u_int(nums.y, 32),
            }
        ]
    }
    now = int(time.time())
    supa_url = "https://mockproj.supabase.co"
    token = jwt.encode(
        {
            "iss": f"{supa_url}/auth/v1",
            "sub": "phase2-user",
            "aud": "authenticated",
            "email": "p2@pixelflow.studio",
            "iat": now,
            "exp": now + 3600,
        },
        priv,
        algorithm="ES256",
        headers={"kid": "p2-kid"},
    )

    src_dir = tmp_path / "PortraitBurst"
    src_dir.mkdir(parents=True)
    for idx, arr in enumerate((closed_img, open_img)):
        exif = Image.Exif()
        exif[271] = "Sony"
        exif[272] = "A7M4"
        exif[36867] = f"2026:12:05 11:00:{10 + idx:02d}"
        Image.fromarray(arr, mode="RGB").save(src_dir / f"PORT_{idx + 1}.JPG", format="JPEG", exif=exif, quality=94)

    app = create_app(
        library_root=tmp_path / "LibP2",
        enable_watcher=False,
        require_auth=True,
        auth_db_path=tmp_path / "auth_p2.db",
        supabase_url=supa_url,
        jwks_fetcher=lambda _u: jwks,
    )
    with TestClient(app) as client:
        assert client.post("/api/auth/verify", json={"access_token": token}).status_code == 200
        headers = {"Authorization": f"Bearer {token}"}
        imp = client.post(
            "/api/workspace/import-paths",
            json={"paths": [str(src_dir)], "copy_outside_files": True},
            headers=headers,
        )
        assert imp.status_code == 200 and imp.json()["ingested"] == 2

        # 人造模拟补写 YuNet 关键点前先验证标准 API 结构；再直接写入标准 landmarks 验证闭眼门控与接口联动
        rows = client.get("/api/photos", headers=headers).json()["items"]
        assert len(rows) == 2
        id_closed = next(r["id"] for r in rows if "PORT_1" in r["original_path"])
        id_open = next(r["id"] for r in rows if "PORT_2" in r["original_path"])
        app.state.runtime.db.apply_culling_analysis(
            [
                {
                    "id": id_closed,
                    "cull_score": m_closed.cull_score,
                    "sharpness_score": m_closed.sharpness_score,
                    "eye_status": m_closed.eye_status,
                    "exposure_status": m_closed.exposure_status,
                    "reject_reasons": m_closed.reject_reasons,
                    "faces_json": closed_faces,
                    "burst_group_id": "burst_p2demo",
                    "is_burst_best": False,
                },
                {
                    "id": id_open,
                    "cull_score": m_open.cull_score,
                    "sharpness_score": m_open.sharpness_score,
                    "eye_status": m_open.eye_status,
                    "exposure_status": m_open.exposure_status,
                    "reject_reasons": m_open.reject_reasons,
                    "faces_json": open_faces,
                    "burst_group_id": "burst_p2demo",
                    "is_burst_best": True,
                },
            ]
        )

        # 不重算质量仅重聚连拍组，确认接口保留闭眼状态并推送给前端漏斗筛选
        analyze_res = client.post("/api/culling/analyze", json={"recompute_quality": False}, headers=headers)
        assert analyze_res.status_code == 200
        cull_stats = analyze_res.json()["culling"]
        assert cull_stats["eyes_closed"] == 1
        assert cull_stats["burst_groups"] == 1

        closed_items = client.get("/api/photos?reject_reason=eyes_closed", headers=headers).json()["items"]
        assert len(closed_items) == 1 and closed_items[0]["id"] == id_closed
        groups = client.get("/api/culling/groups", headers=headers).json()["groups"]
        assert len(groups) == 1
        assert groups[0]["best_photo"]["id"] == id_open
