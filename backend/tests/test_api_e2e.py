"""Task B6 FastAPI 全套路由、WebSocket 事件总线与端到端业务闭环集成测试。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app


def _write_sample_sunset_exif(path: Path) -> bytes:
    w, h = 640, 480
    img = np.zeros((h, w, 3), dtype=np.uint8)
    for y in range(h):
        if y < int(h * 0.58):
            img[y, :] = (
                min(255, int(60 + (y / (h * 0.58)) * 185)),
                min(255, int(80 + (y / (h * 0.58)) * 110)),
                max(40, int(210 - (y / (h * 0.58)) * 120)),
            )
        else:
            img[y, :] = (22, 78, 155)
    cv2.circle(img, (w // 2, int(h * 0.52)), 44, (255, 225, 130), -1)

    exif = Image.Exif()
    exif[271] = "Fujifilm"
    exif[272] = "X-T5"
    exif[274] = 1
    exif[36867] = "2026:10:05 17:32:10"
    Image.fromarray(img, mode="RGB").save(path, format="JPEG", exif=exif, quality=94)
    return path.read_bytes()


def _write_sample_screenshot(path: Path) -> None:
    w, h = 640, 480
    shot = np.full((h, w, 3), 246, dtype=np.uint8)
    cv2.rectangle(shot, (0, 0), (w, 48), (44, 48, 56), -1)
    cv2.putText(shot, "System Settings  09:15", (20, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (240, 240, 240), 2)
    cv2.rectangle(shot, (28, 84), (360, 148), (212, 234, 255), -1)
    cv2.putText(shot, "Chat message: Meeting at 3 PM", (42, 124), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 35, 45), 1)
    cv2.rectangle(shot, (220, 180), (600, 244), (168, 232, 148), -1)
    cv2.putText(shot, "Invoice document attached", (236, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (20, 40, 20), 1)
    Image.fromarray(shot, mode="RGB").save(path, format="PNG")


def test_full_backend_api_and_websocket_e2e(tmp_path: Path) -> None:
    library_root = tmp_path / "PixelFlowLibrary"
    drop_source = tmp_path / "ExternalCameraRoll"
    drop_source.mkdir(parents=True)
    export_dir = tmp_path / "ExportedAlbum"

    sunset_src = drop_source / "DSCF0101.JPG"
    sunset_bytes = _write_sample_sunset_exif(sunset_src)
    shot_src = drop_source / "Screenshot_2026.png"
    _write_sample_screenshot(shot_src)

    app = create_app(
        library_root=library_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "local_auth.db",
    )
    with TestClient(app) as client:
        # 1. 健康检查与 FR-300 环境自检
        health = client.get("/api/health")
        assert health.status_code == 200
        h_json = health.json()
        assert h_json["status"] == "ok"
        assert h_json["classifier"]["ready"] is True

        env_res = client.get("/api/system/env-check")
        assert env_res.status_code == 200
        assert env_res.json()["elapsed_ms"] < 300.0

        # 2. WebSocket 实时事件连接 + 心跳测试
        with client.websocket_connect("/ws/events") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "ws.connected"
            ws.send_text("ping")
            assert ws.receive_json()["type"] == "pong"

            # 3. FR-101 拖拽导入外部目录
            imp = client.post(
                "/api/workspace/import-paths",
                json={"paths": [str(drop_source)], "copy_outside_files": True},
            )
            assert imp.status_code == 200
            imp_data = imp.json()
            assert imp_data["ingested"] == 2

            # 收到两条入库广播
            evt1 = ws.receive_json()
            evt2 = ws.receive_json()
            assert {evt1["type"], evt2["type"]} == {"photo.ingested"}

        # 外部源文件毫发无损
        assert sunset_src.read_bytes() == sunset_bytes

        # 4. 侧边栏统计 & 相册列表查询（截图默认不在主时间轴）
        stats = client.get("/api/photos/stats").json()
        assert stats["total_all"] == 2
        assert stats["total_visible"] == 1
        assert stats["hidden_screenshots"] == 1
        assert "2026-10" in stats["year_months"]

        visible_list = client.get("/api/photos").json()
        assert visible_list["total"] == 1
        sunset_photo = visible_list["items"][0]
        assert sunset_photo["category"] == "自然风光"
        assert sunset_photo["original_path"] == "2026-10/自然风光/DSCF0101.JPG"
        assert sunset_photo["camera_info"]["make"] == "Fujifilm"
        pid = sunset_photo["id"]

        # 5. FR-402 文件流读取（含浏览器兼容 original_preview）与 RGB 直方图
        for kind in ("thumb", "render", "original", "original_preview"):
            r_file = client.get(f"/api/photos/{pid}/file", params={"kind": kind})
            assert r_file.status_code == 200
            assert len(r_file.content) > 100

        tree_res = client.get("/api/workspace/tree")
        assert tree_res.status_code == 200
        assert ".pixelflow/" in tree_res.json()["tree_text"]

        proto_res = client.get(f"/api/grading/photos/{pid}/protocol")
        assert proto_res.status_code == 200
        assert "createColorLookupLayer" in proto_res.json()["jsx_script"]

        hist_res = client.get(f"/api/photos/{pid}/histogram")
        assert hist_res.status_code == 200
        assert len(hist_res.json()["render"]["r"]) == 256

        # 6. FR-201 调色方案列表 & 卡片预览图 & AI 动态算参切换预设
        presets_res = client.get("/api/grading/presets")
        assert presets_res.status_code == 200
        assert len(presets_res.json()["presets"]) == 5

        preview_res = client.get("/api/grading/presets/black_gold/preview")
        assert preview_res.status_code == 200
        assert preview_res.headers["content-type"].startswith("image/jpeg")

        photo_preview_res = client.get(f"/api/grading/presets/black_gold/preview?photo_id={pid}")
        assert photo_preview_res.status_code == 200
        assert photo_preview_res.headers["content-type"].startswith("image/jpeg")
        assert photo_preview_res.content != preview_res.content

        grade_a = client.post(
            f"/api/grading/photos/{pid}/apply",
            json={"preset_id": "kodak_portra", "engine": "builtin", "recompute_ai_params": True},
        )
        assert grade_a.status_code == 200
        assert grade_a.json()["engine_used"] == "builtin"
        assert grade_a.json()["photo"]["active_preset"] == "kodak_portra"

        batch_apply = client.post(
            "/api/grading/batch-apply",
            json={"photo_ids": [pid], "preset_id": "vivid_landscape", "recompute_ai_params": True},
        )
        assert batch_apply.status_code == 200
        assert batch_apply.json()["updated_count"] == 1

        # 7. FR-302 & FR-303 切换引擎 B（当前环境无 PS 时自动无缝降级回引擎 A）
        grade_b = client.post(
            f"/api/grading/photos/{pid}/apply",
            json={"preset_id": "black_gold", "engine": "agent_ps", "recompute_ai_params": True},
        )
        assert grade_b.status_code == 200
        gb_data = grade_b.json()
        assert gb_data["fallback_triggered"] is True
        assert gb_data["engine_used"] == "builtin"
        assert (library_root / ".pixelflow" / "projects" / f"{pid}.jsx").is_file()

        # 8. FR-104 界面拖拽修改分类联动闭环
        recat = client.patch(f"/api/photos/{pid}/category", json={"category": "街拍"})
        assert recat.status_code == 200
        recat_data = recat.json()
        assert recat_data["category"] == "街拍"
        assert recat_data["original_path"] == "2026-10/街拍/DSCF0101.JPG"
        assert recat_data["active_preset"] == "black_gold"
        assert not (library_root / "2026-10/自然风光/DSCF0101.JPG").exists()
        assert (library_root / "2026-10/街拍/DSCF0101.JPG").read_bytes() == sunset_bytes

        # 8.5 手动补充/修改 EXIF 元数据与拍摄时间（原图只读，目录同步年月）
        meta_upd = client.patch(
            f"/api/photos/{pid}/metadata",
            json={
                "make": "Leica",
                "model": "Leica Q3",
                "lens": "Summilux 28mm f/1.7",
                "aperture": "f/1.7",
                "shutter_speed": "1/500s",
                "iso": "100",
                "exif_taken_at": "2026-09-12 18:20:00",
                "sync_folder_month": True,
            },
        )
        assert meta_upd.status_code == 200
        mu = meta_upd.json()
        assert mu["camera_info"]["model"] == "Leica Q3"
        assert mu["camera_info"]["lens"] == "Summilux 28mm f/1.7"
        assert mu["year_month"] == "2026-09"
        assert mu["original_path"] == "2026-09/街拍/DSCF0101.JPG"
        assert (library_root / "2026-09/街拍/DSCF0101.JPG").read_bytes() == sunset_bytes

        reparse = client.post(f"/api/photos/{pid}/reparse-exif")
        assert reparse.status_code == 200
        assert reparse.json()["camera_info"]["make"] == "Fujifilm"
        assert reparse.json()["year_month"] == "2026-10"

        # 手动补充后触发全库 EXIF 重扫，应保护 manual_edited 字段不被抹掉；全库重算分类跳过人工锁定照片
        client.patch(
            f"/api/photos/{pid}/metadata",
            json={"model": "X-T5 Manual", "focal_length_35mm": "35mm", "sync_folder_month": False},
        )
        reparse_all = client.post("/api/photos/reparse-exif-all", json={"overwrite_manual": False})
        assert reparse_all.status_code == 200
        assert reparse_all.json()["scanned_count"] == 2
        assert client.get(f"/api/photos/{pid}").json()["camera_info"]["model"] == "X-T5 Manual"
        assert client.get(f"/api/photos/{pid}").json()["camera_info"]["focal_length_35mm"] == "35mm"

        reclassify_all = client.post(
            "/api/photos/reclassify-all",
            json={"include_manual_locked": False, "sync_builtin_prompts": True},
        )
        assert reclassify_all.status_code == 200
        rc_data = reclassify_all.json()
        assert rc_data["scanned_count"] == 2
        assert rc_data["skipped_manual_count"] == 1
        assert client.get(f"/api/photos/{pid}").json()["category"] == "街拍"

        # 9. FR-404 离线中文自然语言搜图
        search_res = client.post(
            "/api/search",
            json={"query": "日落大海风景", "top_k": 5, "include_hidden": True},
        )
        assert search_res.status_code == 200
        hits = search_res.json()["hits"]
        assert len(hits) == 2
        assert hits[0]["photo"]["id"] == pid

        # 10. FR-105 自定义分类配置 CRUD
        add_cat = client.post(
            "/api/config/categories",
            json={
                "name": "萌宠",
                "folder_name": "萌宠",
                "prompts": ["cute cat or dog pet photo", "可爱宠物猫狗"],
                "default_preset": "kodak_portra",
            },
        )
        assert add_cat.status_code == 200
        assert any(c["name"] == "萌宠" for c in add_cat.json()["categories"])

        del_builtin = client.delete("/api/config/categories/人像")
        assert del_builtin.status_code == 400
        del_custom = client.delete("/api/config/categories/萌宠")
        assert del_custom.status_code == 200

        # 11. FR-403 批量导出（保留 EXIF 并生成无损独立成片）
        exp_res = client.post(
            "/api/photos/export",
            json={
                "photo_ids": [pid],
                "output_dir": str(export_dir),
                "max_dimension": 1280,
                "jpeg_quality": 95,
                "preserve_exif": True,
            },
        )
        assert exp_res.status_code == 200
        exp_data = exp_res.json()
        assert exp_data["exported_count"] == 1
        exported_file = Path(exp_data["exported"][0]["exported_path"])
        assert exported_file.is_file()
        with Image.open(exported_file) as exp_img:
            assert exp_img.getexif().get(271) == "Fujifilm"


def test_dual_engine_renders_and_delete_endpoints(tmp_path: Path) -> None:
    from app.agent import AgentDesktopInfo, EnvCheckReport, HostAppInfo

    library_root = tmp_path / "PixelFlowDual"
    drop_source = tmp_path / "Drop"
    drop_source.mkdir(parents=True)
    src = drop_source / "IMG_DUAL.JPG"
    _write_sample_sunset_exif(src)

    app = create_app(
        library_root=library_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "local_auth.db",
    )

    class _FakePsRunner:
        def execute_jsx(self, jsx_path: Path, *, host_app_path: str | None, timeout_seconds: float):
            psd_path = library_root / ".pixelflow" / "projects" / f"{jsx_path.stem}.psd"
            render_path = library_root / ".pixelflow" / "renders" / f"{jsx_path.stem}_agent_ps.jpg"
            psd_path.parent.mkdir(parents=True, exist_ok=True)
            render_path.parent.mkdir(parents=True, exist_ok=True)
            psd_path.write_bytes(b"8BPS-ps-mock")
            Image.fromarray(np.full((120, 160, 3), 210, dtype=np.uint8), mode="RGB").save(render_path, format="JPEG")
            return 0, "OK"

    def _ready_env() -> EnvCheckReport:
        return EnvCheckReport(
            ready=True,
            badge="ready",
            badge_label="已就绪",
            platform="Windows",
            agent_desktop=AgentDesktopInfo(installed=True, path="agent-desktop"),
            host_apps=[HostAppInfo(name="Adobe Photoshop", kind="photoshop", installed=True, path="Photoshop.exe")],
            preferred_host=HostAppInfo(name="Adobe Photoshop", kind="photoshop", installed=True, path="Photoshop.exe"),
            permissions=[],
            guidance=[],
            elapsed_ms=5.0,
            checked_at="2026-12-01T00:00:00Z",
        )

    with TestClient(app) as client:
        runtime = app.state.runtime
        runtime.agent_executor.runner = _FakePsRunner()
        runtime.agent_executor.env_checker = _ready_env

        imp = client.post(
            "/api/workspace/import-paths",
            json={"paths": [str(src)], "copy_outside_files": True},
        )
        assert imp.status_code == 200
        pid = imp.json()["results"][0]["photo"]["id"]

        # 1. Apply Engine A
        res_a = client.post(
            f"/api/grading/photos/{pid}/apply",
            json={"preset_id": "kodak_portra", "engine": "builtin", "recompute_ai_params": False},
        )
        assert res_a.status_code == 200
        assert len(res_a.json()["photo"]["renders"]) == 1
        assert res_a.json()["photo"]["renders"][0]["engine"] == "builtin"

        # 2. Apply Engine B -> both Engine A and Engine B renders remain
        res_b = client.post(
            f"/api/grading/photos/{pid}/apply",
            json={"preset_id": "black_gold", "engine": "agent_ps", "recompute_ai_params": False},
        )
        assert res_b.status_code == 200
        assert res_b.json()["engine_used"] == "agent_ps"
        renders = res_b.json()["photo"]["renders"]
        assert {r["engine"] for r in renders} == {"builtin", "agent_ps"}

        # Both render files are readable independently
        r_a = client.get(f"/api/photos/{pid}/file", params={"kind": "render", "engine": "builtin"})
        r_b = client.get(f"/api/photos/{pid}/file", params={"kind": "render", "engine": "agent_ps"})
        assert r_a.status_code == 200 and r_b.status_code == 200
        assert r_a.content != r_b.content

        # Filter by engine returns the photo for both
        assert client.get("/api/photos", params={"engine": "builtin"}).json()["total"] == 1
        assert client.get("/api/photos", params={"engine": "agent_ps"}).json()["total"] == 1

        # 3. Delete Engine B render only -> Engine A and original remain intact
        del_b = client.delete(f"/api/photos/{pid}/renders/agent_ps")
        assert del_b.status_code == 200
        rem_photo = del_b.json()["photo"]
        assert [r["engine"] for r in rem_photo["renders"]] == ["builtin"]
        assert not (library_root / ".pixelflow" / "projects" / f"{pid}.psd").exists()
        assert not (library_root / ".pixelflow" / "renders" / f"{pid}_agent_ps.jpg").exists()
        assert (library_root / ".pixelflow" / "renders" / f"{pid}_builtin.jpg").is_file()
        orig_abs = runtime.paths.resolve_rel(rem_photo["original_path"])
        assert orig_abs.is_file()

        # 4. Delete full photo including original file on disk
        del_all = client.delete(f"/api/photos/{pid}", params={"delete_original": "true"})
        assert del_all.status_code == 200
        assert del_all.json()["deleted_original"] is True
        assert not orig_abs.exists()
        assert client.get(f"/api/photos/{pid}").status_code == 404


def test_agent_config_and_gui_takeover_simulator_endpoints(tmp_path: Path) -> None:
    library_root = tmp_path / "PixelFlowGuiAgent"
    drop_source = tmp_path / "DropGui"
    drop_source.mkdir(parents=True)
    src = drop_source / "IMG_AGENT.JPG"
    _write_sample_sunset_exif(src)

    app = create_app(
        library_root=library_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "local_auth.db",
    )
    with TestClient(app) as client:
        imp = client.post(
            "/api/workspace/import-paths",
            json={"paths": [str(drop_source)], "copy_outside_files": True},
        )
        assert imp.status_code == 200
        pid = imp.json()["results"][0]["photo"]["id"]

        cfg_res = client.get("/api/system/agent-config")
        assert cfg_res.status_code == 200
        assert "hardware_guidance" in cfg_res.json()

        upd = client.put(
            "/api/system/agent-config",
            json={
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "api_key": "AIzaSyDemoKey6789",
            },
        )
        assert upd.status_code == 200
        assert upd.json()["config"]["api_key_masked"] == "AIza...6789"

        # 切换到无 Key 演练模式并测试 VLM + desktop_gui_agent 全接管接口
        client.put("/api/system/agent-config", json={"provider": "mock_demo"})
        test_vlm = client.post("/api/system/agent-config/test-vlm")
        assert test_vlm.status_code == 200
        assert test_vlm.json()["ok"] is True

        gui_res = client.post(
            f"/api/grading/photos/{pid}/apply",
            json={
                "preset_id": "kodak_portra",
                "engine": "agent_ps",
                "agent_mode": "desktop_gui_agent",
                "instruction": "打开 Camera Raw 去雾并提亮阴影",
                "recompute_ai_params": True,
            },
        )
        assert gui_res.status_code == 200
        gdata = gui_res.json()
        assert gdata["agent_mode"] == "desktop_gui_agent"
        assert gdata["simulated"] is True
        assert gdata["engine_used"] == "agent_ps"
        assert len(gdata["agent_steps"]) >= 5
