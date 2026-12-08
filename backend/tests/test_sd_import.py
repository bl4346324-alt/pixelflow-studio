"""跨平台 SD 卡自动去重导入与 AI 初筛流水线完整单元测试与 API 集成测试。"""

from __future__ import annotations

import base64
import shutil
import time
from pathlib import Path
from typing import Any

import cv2
import jwt
import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PIL import Image

from app.core import AppConfig, Database, init_workspace, load_config
from app.main import create_app
from app.watcher import (
    DarwinVolumeProbe,
    RemovableVolume,
    SdImportService,
    WindowsVolumeProbe,
)
from app.watcher.sd_monitor import _BUS_TYPE_SD, _BUS_TYPE_USB, _DRIVE_FIXED, _DRIVE_REMOVABLE


def _write_test_jpeg(
    path: Path,
    *,
    taken_at: str = "2026:12:08 10:15:00",
    sharp: bool = True,
    seed: int = 1,
    overexposed: bool = False,
) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 480, 360
    if overexposed:
        img = np.full((h, w, 3), 252, dtype=np.uint8)
    else:
        img = np.zeros((h, w, 3), dtype=np.uint8)
        for y in range(h):
            if y < int(h * 0.58):
                img[y, :] = (
                    min(255, int(60 + (y / (h * 0.58)) * 185)),
                    min(255, int(80 + (y / (h * 0.58)) * 110)),
                    max(40, int(210 - (y / (h * 0.58)) * 120)),
                )
            else:
                img[y, :] = (22, 78 + (seed * 3) % 40, 155)
        cv2.circle(img, (w // 2, int(h * 0.52)), 44, (255, 225, 130), -1)
        if sharp:
            for x in range(60, w - 60, 18):
                cv2.line(img, (x, int(h * 0.62)), (x, int(h * 0.92)), (18, 48, 96), 2)
        else:
            img = cv2.GaussianBlur(img, (11, 11), 3.0)

    exif = Image.Exif()
    exif[271] = "Sony"
    exif[272] = "A7M4"
    exif[36867] = taken_at
    Image.fromarray(img, mode="RGB").save(path, format="JPEG", exif=exif, quality=92)
    return path.read_bytes()


class _FakeProbe:
    def __init__(self, volumes: list[RemovableVolume] | None = None) -> None:
        self.volumes: list[RemovableVolume] = list(volumes or [])

    def list_volumes(self, *, include_non_removable_usb: bool = False) -> list[RemovableVolume]:
        del include_non_removable_usb
        return list(self.volumes)


def test_darwin_volume_probe_filters_dmg_network_internal_and_permission_error(tmp_path: Path) -> None:
    volumes_root = tmp_path / "Volumes"
    sd_dir = volumes_root / "EOS_DIGITAL"
    (sd_dir / "DCIM" / "100CANON").mkdir(parents=True)
    usb_dir = volumes_root / "WORK_USB"
    usb_dir.mkdir(parents=True)
    dmg_dir = volumes_root / "InstallerDMG"
    dmg_dir.mkdir(parents=True)
    nas_dir = volumes_root / "StudioNAS"
    nas_dir.mkdir(parents=True)
    mac_hd = volumes_root / "Macintosh HD"
    mac_hd.mkdir(parents=True)
    locked_dir = volumes_root / "LOCKED_SD"
    locked_dir.mkdir(parents=True)

    plist_map: dict[str, dict[str, Any]] = {
        "EOS_DIGITAL": {
            "MountPoint": str(sd_dir),
            "VolumeName": "EOS_DIGITAL",
            "VolumeUUID": "SD-UUID-001",
            "BusProtocol": "USB",
            "MediaName": "Apple SDXC Reader",
            "RemovableMediaOrExternalDevice": True,
            "Internal": False,
            "TotalSize": 64_000_000_000,
            "FreeSpace": 32_000_000_000,
            "FilesystemType": "exfat",
        },
        "WORK_USB": {
            "MountPoint": str(usb_dir),
            "VolumeName": "WORK_USB",
            "VolumeUUID": "USB-UUID-002",
            "BusProtocol": "USB",
            "RemovableMediaOrExternalDevice": True,
            "Internal": False,
            "TotalSize": 16_000_000_000,
            "FreeSpace": 8_000_000_000,
            "FilesystemType": "msdos",
        },
        "InstallerDMG": {
            "MountPoint": str(dmg_dir),
            "VolumeName": "InstallerDMG",
            "BusProtocol": "Disk Image",
            "VirtualOrPhysical": "Virtual",
            "RemovableMediaOrExternalDevice": True,
        },
        "StudioNAS": {
            "MountPoint": str(nas_dir),
            "VolumeName": "StudioNAS",
            "FilesystemType": "smbfs",
            "Internal": False,
        },
        "Macintosh HD": {
            "MountPoint": str(mac_hd),
            "VolumeName": "Macintosh HD",
            "Internal": True,
            "RemovableMediaOrExternalDevice": False,
            "RemovableMedia": False,
        },
        "LOCKED_SD": {
            "MountPoint": str(locked_dir),
            "VolumeName": "LOCKED_SD",
            "VolumeUUID": "LOCKED-UUID-003",
            "BusProtocol": "SD",
            "RemovableMediaOrExternalDevice": True,
        },
    }

    probe = DarwinVolumeProbe(
        volumes_root=volumes_root,
        diskutil_runner=lambda p: plist_map.get(p.name, {}),
    )

    real_has_cam = __import__("app.watcher.sd_monitor", fromlist=["has_camera_directory"]).has_camera_directory

    def _patched_has_cam(path: Path) -> bool:
        if path.name == "LOCKED_SD":
            raise PermissionError("Operation not permitted")
        return real_has_cam(path)

    import app.watcher.sd_monitor as sd_mod

    orig_has_cam = sd_mod.has_camera_directory
    sd_mod.has_camera_directory = _patched_has_cam
    try:
        vols = probe.list_volumes()
    finally:
        sd_mod.has_camera_directory = orig_has_cam

    by_name = {v.label: v for v in vols}
    assert set(by_name.keys()) == {"EOS_DIGITAL", "WORK_USB", "LOCKED_SD"}
    assert by_name["EOS_DIGITAL"].has_dcim is True
    assert by_name["EOS_DIGITAL"].bus_type == "SD"
    assert by_name["EOS_DIGITAL"].card_fingerprint == "mac:SD-UUID-001"
    assert by_name["WORK_USB"].has_dcim is False
    assert by_name["WORK_USB"].bus_type == "USB"
    assert by_name["LOCKED_SD"].permission_denied is True


def test_windows_volume_probe_with_mocked_win32_backend(tmp_path: Path) -> None:
    d_root = tmp_path / "D_DRIVE"
    (d_root / "DCIM").mkdir(parents=True)

    class _MockWin32:
        def get_system_drive(self) -> str:
            return "C:"

        def get_logical_drives(self) -> int:
            # C: (bit 2), D: (bit 3 removable), E: (bit 4 empty reader), F: (bit 5 fixed SD), G: (bit 6 fixed USB), H: (bit 7 fixed SATA)
            return (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7)

        def get_drive_type(self, root_path: str) -> int:
            if root_path.startswith(("D:", "E:")):
                return _DRIVE_REMOVABLE
            return _DRIVE_FIXED

        def get_volume_information(self, root_path: str) -> tuple[str, int, str] | None:
            if root_path.startswith("E:"):
                return None  # 空卡槽无媒体
            if root_path.startswith("D:"):
                return ("SONY_SD", 0xABCD1234, "exFAT")
            if root_path.startswith("F:"):
                return ("UHSII_READER", 0x11223344, "exFAT")
            if root_path.startswith("G:"):
                return ("USB_FIXED_CARD", 0x55667788, "exFAT")
            return ("DATA_DISK", 0x99999999, "NTFS")

        def get_disk_free_space(self, root_path: str) -> tuple[int, int] | None:
            del root_path
            return (128_000_000_000, 64_000_000_000)

        def get_storage_bus_type(self, drive_letter: str) -> int | None:
            if drive_letter in ("D:", "F:"):
                return _BUS_TYPE_SD
            if drive_letter == "G:":
                return _BUS_TYPE_USB
            return 0x0B  # SATA

    import app.watcher.sd_monitor as sd_mod

    orig_has_cam = sd_mod.has_camera_directory
    sd_mod.has_camera_directory = lambda p: str(p).startswith("D:")
    try:
        probe = WindowsVolumeProbe(backend=_MockWin32())
        vols_default = probe.list_volumes(include_non_removable_usb=False)
        assert {v.label for v in vols_default} == {"SONY_SD", "UHSII_READER"}
        sony = next(v for v in vols_default if v.label == "SONY_SD")
        assert sony.card_fingerprint == "win:abcd1234:SONY_SD:exFAT"
        assert sony.bus_type == "SD"
        assert sony.has_dcim is True

        vols_with_fixed_usb = probe.list_volumes(include_non_removable_usb=True)
        assert {v.label for v in vols_with_fixed_usb} == {"SONY_SD", "UHSII_READER", "USB_FIXED_CARD"}
        fixed_usb = next(v for v in vols_with_fixed_usb if v.label == "USB_FIXED_CARD")
        assert fixed_usb.bus_type == "FixedUSB"
    finally:
        sd_mod.has_camera_directory = orig_has_cam


def test_config_backward_compatibility_and_db_v4_sd_records(tmp_path: Path) -> None:
    cfg_path = tmp_path / "legacy_config.yaml"
    cfg_path.write_text("version: 1\nconfidence_threshold: 0.5\n", encoding="utf-8")
    cfg = load_config(cfg_path)
    assert isinstance(cfg, AppConfig)
    assert cfg.sd_auto_import.enabled is True
    assert cfg.sd_auto_import.scan_scope == "dcim_only"
    assert cfg.sd_auto_import.auto_culling_after_import is True

    db = Database(tmp_path / "test_v4.db")
    db.upsert_sd_record("mac:SD-1", "DCIM/100/A.JPG", 12345, 999888777, "md5_abc")
    rec = db.get_sd_record("mac:SD-1", "DCIM/100/A.JPG")
    assert rec is not None
    assert rec["photo_id"] == "md5_abc"
    assert rec["file_size"] == 12345


def test_sd_import_two_level_dedup_readonly_and_auto_culling(tmp_path: Path, monkeypatch) -> None:
    lib_root = tmp_path / "Library"
    card_root = tmp_path / "MockCard"
    dcim_dir = card_root / "DCIM" / "100SONY"
    trashes_dir = card_root / ".Trashes"
    sys_vol_dir = card_root / "System Volume Information"
    trashes_dir.mkdir(parents=True)
    sys_vol_dir.mkdir(parents=True)

    # 隐藏/系统目录内图片必须被忽略
    _write_test_jpeg(trashes_dir / "TRASH_01.JPG", seed=99)
    _write_test_jpeg(sys_vol_dir / "SYS_01.JPG", seed=98)

    # 10 张以上测试照片（含连拍组 + 模糊图 + 过曝图）
    expected_bytes: dict[Path, bytes] = {}
    expected_mtimes: dict[Path, int] = {}

    # 3 张连拍组（同时间戳区间、视觉高度一致，其中第 2 张最清晰）
    for idx, sharp in enumerate((False, True, False), start=1):
        p = dcim_dir / f"BURST_{idx:02d}.JPG"
        expected_bytes[p] = _write_test_jpeg(
            p,
            taken_at=f"2026:12:08 11:00:0{idx}",
            sharp=sharp,
            seed=10,
        )

    # 1 张过曝图 + 7 张不同时间点常规图（共 11 张，保证 >= 10 张）
    p_over = dcim_dir / "OVER_01.JPG"
    expected_bytes[p_over] = _write_test_jpeg(
        p_over,
        taken_at="2026:12:08 11:05:00",
        overexposed=True,
    )
    for idx in range(1, 8):
        p = dcim_dir / f"SCENIC_{idx:02d}.JPG"
        expected_bytes[p] = _write_test_jpeg(
            p,
            taken_at=f"2026:12:08 12:{idx:02d}:00",
            sharp=True,
            seed=20 + idx,
        )

    for p in expected_bytes:
        expected_mtimes[p] = p.stat().st_mtime_ns

    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        vol = RemovableVolume(
            mount_path=card_root,
            label="SONY_A7M4",
            card_fingerprint="mac:TEST-CARD-001",
            bus_type="SD",
            has_dcim=True,
        )
        fake_probe = _FakeProbe([vol])
        runtime.sd_service.probe = fake_probe

        # 第一次通过 poll_once 自动识别并导入 + 跑完 AI 初筛
        runtime.sd_service.poll_once()
        # 等待队列中后台任务执行完成
        runtime.sd_service._job_queue.join()
        status1 = client.get("/api/sd-import/status").json()
        last1 = status1["last_job"]
        assert last1 is not None
        assert last1["phase"] == "completed"
        assert last1["ingested_count"] == 11
        assert last1["duplicate_count"] == 0
        assert last1["culling_summary"] is not None
        assert last1["culling_summary"]["culling"]["burst_groups"] >= 1

        # 验证 SD 卡源文件 100% 只读无改动
        for p, raw in expected_bytes.items():
            assert p.read_bytes() == raw
            assert p.stat().st_mtime_ns == expected_mtimes[p]

        # 验证无需手动点重新初筛，数据库与选片漏斗接口已具备完整评分与连拍 Best 标记
        groups_res = client.get("/api/culling/groups").json()
        burst_groups = [g for g in groups_res["groups"] if g["kind"] == "burst"]
        assert len(burst_groups) >= 1
        best_photo = burst_groups[0]["best_photo"]
        assert "BURST_02.JPG" in best_photo["original_path"]
        assert best_photo["is_burst_best"] is True

        # 同一挂载期间再次 poll_once 应防重入，不启动新任务
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        assert client.get("/api/sd-import/status").json()["last_job"]["job_id"] == last1["job_id"]

        # 第二次手动触发同一张卡导入：验证一级快速索引命中，compute_file_md5 零调用
        import app.watcher.archiver as archiver_mod

        md5_calls = 0
        orig_md5 = archiver_mod.compute_file_md5

        def _spy_md5(path: Path) -> str:
            nonlocal md5_calls
            md5_calls += 1
            return orig_md5(path)

        monkeypatch.setattr(archiver_mod, "compute_file_md5", _spy_md5)
        job2 = runtime.sd_service.trigger_scan_volume(str(card_root), wait=True)
        assert job2.phase == "completed"
        assert job2.ingested_count == 0
        assert job2.duplicate_count == 11
        assert md5_calls == 0

        # 拔卡重插并新增 1 张 + 修改 1 张同名文件内容 + 复制 1 张不同路径同内容图
        monkeypatch.setattr(archiver_mod, "compute_file_md5", orig_md5)
        fake_probe.volumes = []
        runtime.sd_service.poll_once()  # 触发 sd.volume_removed 清理挂载记忆

        # 同名文件重写新内容（模拟卡格式化后编号重用）
        _write_test_jpeg(
            dcim_dir / "SCENIC_01.JPG",
            taken_at="2026:12:08 14:00:00",
            sharp=True,
            seed=77,
        )
        # 不同路径同 MD5 副本 -> 必须走二级 MD5 兜底去重
        shutil.copy2(dcim_dir / "SCENIC_02.JPG", card_root / "DCIM" / "101SONY_DUP.JPG")
        # 新增 1 张照片
        _write_test_jpeg(
            dcim_dir / "SCENIC_NEW.JPG",
            taken_at="2026:12:08 14:05:00",
            sharp=True,
            seed=88,
        )

        fake_probe.volumes = [vol]
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        last3 = client.get("/api/sd-import/status").json()["last_job"]
        assert last3["phase"] == "completed"
        assert last3["ingested_count"] == 2  # SCENIC_01(新内容) + SCENIC_NEW
        assert last3["duplicate_count"] == 11  # 10 张旧图(快速索引) + 1 张跨路径同 MD5 副本


def test_sd_import_mid_removal_cleans_tmp_and_keeps_ingested_subset(tmp_path: Path, monkeypatch) -> None:
    lib_root = tmp_path / "LibraryMid"
    card_root = tmp_path / "RemovableMid"
    dcim_dir = card_root / "DCIM" / "100MEDIA"
    _write_test_jpeg(dcim_dir / "IMG_01.JPG", taken_at="2026:12:08 15:00:01", seed=1)
    _write_test_jpeg(dcim_dir / "IMG_02.JPG", taken_at="2026:12:08 15:00:02", seed=2)

    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_mid.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        vol = RemovableVolume(
            mount_path=card_root,
            label="MID_PULL",
            card_fingerprint="mac:MID-001",
            bus_type="SD",
            has_dcim=True,
        )
        runtime.sd_service.probe = _FakeProbe([vol])

        orig_copy2 = shutil.copy2
        copy_count = 0

        def _failing_copy2(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal copy_count
            copy_count += 1
            if copy_count == 2:
                # 写入半截 .tmp 后模拟拔卡导致的目录消失与 FileNotFoundError
                Path(dst).write_bytes(b"partial-data")
                shutil.rmtree(card_root, ignore_errors=True)
                raise FileNotFoundError("Device disconnected")
            return orig_copy2(src, dst, *args, **kwargs)

        monkeypatch.setattr(shutil, "copy2", _failing_copy2)

        job = runtime.sd_service.trigger_scan_volume(str(card_root), wait=True)
        assert job.phase == "error"
        assert job.error_code == "device_removed"
        assert job.ingested_count == 1
        assert job.failed_count == 1

        # 确认无遗留 .pixelflow.tmp 临时文件
        leftover_tmps = list(lib_root.rglob("*.pixelflow.tmp"))
        assert leftover_tmps == []
        # 已完整入库的 1 张仍保留
        assert client.get("/api/photos").json()["total"] == 1


def test_sd_import_auth_gate_scope_overlap_and_api_ws_contract(tmp_path: Path) -> None:
    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    jwks = {
        "keys": [
            {
                "kty": "EC",
                "crv": "P-256",
                "alg": "ES256",
                "use": "sig",
                "kid": "sd-kid",
                "x": base64.urlsafe_b64encode(nums.x.to_bytes(32, "big")).decode("ascii").rstrip("="),
                "y": base64.urlsafe_b64encode(nums.y.to_bytes(32, "big")).decode("ascii").rstrip("="),
            }
        ]
    }
    now = int(time.time())
    supa_url = "https://mockproj.supabase.co"
    token = jwt.encode(
        {
            "iss": f"{supa_url}/auth/v1",
            "sub": "sd-auth-user",
            "aud": "authenticated",
            "email": "sd@pixelflow.studio",
            "iat": now,
            "exp": now + 3600,
        },
        priv,
        algorithm="ES256",
        headers={"kid": "sd-kid"},
    )

    lib_root = tmp_path / "AuthLibrary"
    plain_usb = tmp_path / "PlainUSB"
    _write_test_jpeg(plain_usb / "photo_root.jpg", seed=5)

    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=True,
        auth_db_path=tmp_path / "auth_sd.db",
        supabase_url=supa_url,
        jwks_fetcher=lambda _u: jwks,
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        usb_vol = RemovableVolume(
            mount_path=plain_usb,
            label="PLAIN_USB",
            card_fingerprint="mac:USB-PLAIN",
            bus_type="USB",
            has_dcim=False,
        )
        runtime.sd_service.probe = _FakeProbe([usb_vol])

        # 未登录前不得自动入库
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        assert runtime.sd_service.workspace_ready is False
        assert runtime.db.get_sidebar_stats()["total_all"] == 0

        # 登录后并绑定图库目录 -> workspace_ready=True
        verify = client.post(
            "/api/auth/verify",
            json={"access_token": token, "library_root": str(lib_root)},
        )
        assert verify.status_code == 200
        headers = {"Authorization": f"Bearer {token}"}

        # 默认 dcim_only 会忽略无 DCIM 的普通 U 盘
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        assert client.get("/api/photos", headers=headers).json()["total"] == 0

        # 切换为 all_removable 后通过 WebSocket 接收 sd.* 事件完成导入
        with client.websocket_connect(f"/ws/events?token={token}") as ws:
            assert ws.receive_json()["type"] == "ws.connected"
            upd = client.put(
                "/api/sd-import/config",
                json={"scan_scope": "all_removable"},
                headers=headers,
            )
            assert upd.status_code == 200
            assert upd.json()["config"]["scan_scope"] == "all_removable"

            runtime.sd_service.poll_once()
            runtime.sd_service._job_queue.join()

            seen_types: set[str] = set()
            for _ in range(10):
                try:
                    msg = ws.receive_json()
                    seen_types.add(msg["type"])
                    if "sd.import_completed" in seen_types:
                        break
                except Exception:
                    break
            assert "sd.import_completed" in seen_types

        assert client.get("/api/photos", headers=headers).json()["total"] == 1

        # 自包含路径防护：当存储卷与图库根目录重叠时拒绝导入
        overlap_vol = RemovableVolume(
            mount_path=lib_root / "2026-12",
            label="OVERLAP_VOL",
            card_fingerprint="mac:OVERLAP",
            bus_type="USB",
            has_dcim=True,
        )
        runtime.sd_service.probe = _FakeProbe([overlap_vol])
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        st = client.get("/api/sd-import/status", headers=headers).json()
        assert st["last_job"]["phase"] == "error"
        assert st["last_job"]["error_code"] == "self_overlap"


def test_sd_import_corrupted_file_tolerance_and_cancel_endpoint(tmp_path: Path) -> None:
    lib_root = tmp_path / "LibraryEdge"
    card_root = tmp_path / "EdgeCard"
    dcim_dir = card_root / "DCIM" / "100EDGE"
    _write_test_jpeg(dcim_dir / "VALID_01.JPG", taken_at="2026:12:08 16:00:01", seed=11)
    # 写入损坏的图片文件（有效扩展名但非图像二进制）
    (dcim_dir / "CORRUPT_02.JPG").write_bytes(b"not-a-valid-jpeg-payload-at-all")
    _write_test_jpeg(dcim_dir / "VALID_03.JPG", taken_at="2026:12:08 16:00:03", seed=11)

    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_edge.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        # 无卡时手动扫描返回 404
        runtime.sd_service.probe = _FakeProbe([])
        empty_scan = client.post("/api/sd-import/scan", json={})
        assert empty_scan.status_code == 404

        vol = RemovableVolume(
            mount_path=card_root,
            label="EDGE_SD",
            card_fingerprint="mac:EDGE-001",
            bus_type="SD",
            has_dcim=True,
        )
        runtime.sd_service.probe = _FakeProbe([vol])
        scan_res = client.post("/api/sd-import/scan", json={"mount_path": str(card_root)})
        assert scan_res.status_code == 200
        runtime.sd_service._job_queue.join()

        st = client.get("/api/sd-import/status").json()
        last = st["last_job"]
        assert last["phase"] == "completed"
        assert last["ingested_count"] == 2
        assert last["failed_count"] == 1
        assert client.get("/api/photos").json()["total"] == 2

        # 空闲时调用 cancel 返回 cancelled=False
        cancel_idle = client.post("/api/sd-import/cancel")
        assert cancel_idle.status_code == 200
        assert cancel_idle.json()["cancelled"] is False


def test_ctypes_win32_backend_64bit_handle_and_invalid_handle_guard() -> None:
    import ctypes
    from ctypes import wintypes

    from app.watcher.sd_monitor import _CtypesWin32Backend

    class _FakeKernel32:
        def __init__(self) -> None:
            self.create_calls: list[tuple[Any, ...]] = []
            self.ioctl_handles: list[int] = []
            self.closed_handles: list[int] = []
            self.next_handle: Any = ctypes.c_void_p(-1).value

            def _GetLogicalDrives() -> int:
                return 0

            def _GetDriveTypeW(_p: Any) -> int:
                return _DRIVE_REMOVABLE

            def _GetVolumeInformationW(*_a: Any) -> int:
                return 0

            def _GetDiskFreeSpaceExW(*_a: Any) -> int:
                return 0

            def _CreateFileW(*args: Any) -> Any:
                self.create_calls.append(args)
                return self.next_handle

            def _DeviceIoControl(handle: int, _code: int, _in: Any, _insz: int, out_ptr: Any, _outsz: int, bytes_ret: Any, _ov: Any) -> int:
                self.ioctl_handles.append(handle)
                # 写入 _StorageDeviceDescriptor.BusType（offset=28, uint32）
                raw = (ctypes.c_ubyte * 32).from_address(ctypes.addressof(out_ptr._obj))
                ctypes.c_uint32.from_buffer(raw, 28).value = _BUS_TYPE_SD
                bytes_ret._obj.value = 32
                return 1

            def _CloseHandle(handle: int) -> int:
                self.closed_handles.append(handle)
                return 1

            self.GetLogicalDrives = _GetLogicalDrives
            self.GetDriveTypeW = _GetDriveTypeW
            self.GetVolumeInformationW = _GetVolumeInformationW
            self.GetDiskFreeSpaceExW = _GetDiskFreeSpaceExW
            self.CreateFileW = _CreateFileW
            self.DeviceIoControl = _DeviceIoControl
            self.CloseHandle = _CloseHandle

    fake_k32 = _FakeKernel32()
    backend = _CtypesWin32Backend(kernel32=fake_k32)

    # 1. INVALID_HANDLE_VALUE 拦截：不调用 DeviceIoControl / CloseHandle，且 dwDesiredAccess == 0
    assert backend.get_storage_bus_type("D:") is None
    assert fake_k32.create_calls[-1][1] == 0
    assert fake_k32.ioctl_handles == []
    assert fake_k32.closed_handles == []

    # 验证所有 Win32 函数均声明了显式 argtypes / restype
    for fn_name in (
        "GetLogicalDrives",
        "GetDriveTypeW",
        "GetVolumeInformationW",
        "GetDiskFreeSpaceExW",
        "CreateFileW",
        "DeviceIoControl",
        "CloseHandle",
    ):
        fn = getattr(fake_k32, fn_name)
        assert hasattr(fn, "argtypes")
        assert hasattr(fn, "restype")
    assert fake_k32.CreateFileW.restype is wintypes.HANDLE

    # 2. NULL 句柄拦截
    fake_k32.next_handle = None
    assert backend.get_storage_bus_type("D:") is None
    assert fake_k32.ioctl_handles == []
    assert fake_k32.closed_handles == []

    # 3. 超过 32 位有符号范围的 64 位 HANDLE 必须完整透传且 CloseHandle
    handle_64 = 0x00000123_80000040
    fake_k32.next_handle = handle_64
    assert backend.get_storage_bus_type("D:") == _BUS_TYPE_SD
    assert fake_k32.ioctl_handles == [handle_64]
    assert fake_k32.closed_handles == [handle_64]


def test_sd_status_readonly_preserves_poll_events_and_prevents_concurrent_overwrite(tmp_path: Path) -> None:
    lib_root = tmp_path / "LibRace"
    card_root = tmp_path / "CardRace"
    _write_test_jpeg(card_root / "DCIM" / "100RACE" / "IMG_1.JPG", seed=3)

    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_race.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        events: list[str] = []
        orig_publish = runtime.event_bus.publish

        def _capture(ev_type: str, payload: dict[str, Any]) -> None:
            events.append(ev_type)
            orig_publish(ev_type, payload)

        runtime.event_bus.publish = _capture

        vol = RemovableVolume(
            mount_path=card_root,
            label="RACE_SD",
            card_fingerprint="mac:RACE-001",
            bus_type="SD",
            has_dcim=True,
        )
        fake_probe = _FakeProbe([vol])
        runtime.sd_service.probe = fake_probe

        # 轮询前先调用 get_status()（内部调 list_current_volumes()），不得吞掉后续 sd.volume_detected
        st_before = client.get("/api/sd-import/status").json()
        assert len(st_before["volumes"]) == 1
        assert "sd.volume_detected" not in events

        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        assert "sd.volume_detected" in events
        assert "sd.import_completed" in events

        # 拔卡后先调用 get_status()，不得吞掉后续 sd.volume_removed
        fake_probe.volumes = []
        st_after_pull = client.get("/api/sd-import/status").json()
        assert st_after_pull["volumes"] == []
        assert "sd.volume_removed" not in events

        runtime.sd_service.poll_once()
        assert "sd.volume_removed" in events

        # 活动任务运行期间，_enqueue_volume 持锁二次校验禁止覆盖活动任务
        fake_probe.volumes = [vol]
        with runtime.sd_service._lock:
            from app.watcher.sd_monitor import SdImportJobState

            active = SdImportJobState(
                job_id="active-lock-1",
                card_fingerprint=vol.card_fingerprint,
                mount_path=str(vol.mount_path),
                label=vol.label,
                phase="importing",
            )
            runtime.sd_service._active_job = active
        try:
            import pytest

            with pytest.raises(RuntimeError):
                runtime.sd_service._enqueue_volume(vol)
            assert runtime.sd_service._active_job.job_id == "active-lock-1"
        finally:
            with runtime.sd_service._lock:
                runtime.sd_service._active_job = None


def test_sd_workspace_switch_waits_for_worker_and_logout_cancels_active_job(tmp_path: Path, monkeypatch) -> None:
    import threading

    lib1 = tmp_path / "LibOne"
    lib2 = tmp_path / "LibTwo"
    card_root = tmp_path / "CardSwitch"
    _write_test_jpeg(card_root / "DCIM" / "100SW" / "SW_01.JPG", seed=41)
    _write_test_jpeg(card_root / "DCIM" / "100SW" / "SW_02.JPG", seed=42)

    app = create_app(
        library_root=lib1,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_sw.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        vol = RemovableVolume(
            mount_path=card_root,
            label="SWITCH_SD",
            card_fingerprint="mac:SW-001",
            bus_type="SD",
            has_dcim=True,
        )
        runtime.sd_service.probe = _FakeProbe([vol])

        entered = threading.Event()
        release = threading.Event()
        orig_ingest = runtime.pipeline.ingest_file

        def _slow_ingest(src: Path, *, copy_instead_of_move: bool = False) -> dict[str, Any]:
            entered.set()
            release.wait(timeout=2.0)
            return orig_ingest(src, copy_instead_of_move=copy_instead_of_move)

        monkeypatch.setattr(runtime.pipeline, "ingest_file", _slow_ingest)

        runtime.sd_service.trigger_scan_volume(str(card_root))
        assert entered.wait(timeout=2.0)

        switch_done = threading.Event()

        def _do_switch() -> None:
            runtime.switch_library_root(lib2)
            switch_done.set()

        t_sw = threading.Thread(target=_do_switch)
        t_sw.start()
        # 工作线程尚未退出 _execute_scan_job 前，switch_library_root 必须保持阻塞等待
        time.sleep(0.1)
        assert not switch_done.is_set()

        release.set()
        t_sw.join(timeout=5.0)
        assert switch_done.is_set()
        # 切换后的新图库数据库不得被旧工作区的半途任务污染
        assert runtime.db.get_sidebar_stats()["total_all"] == 0

        # 验证 logout 会置 workspace_ready=False 并中止活动任务
        runtime.sd_service.set_workspace_ready(True)
        res = client.post("/api/auth/logout")
        assert res.status_code == 200
        assert runtime.sd_service.workspace_ready is False


def test_macos_ssd_protection_blocks_ssd_without_false_positive_on_usbc_reader(tmp_path: Path) -> None:
    volumes_root = tmp_path / "VolumesMac"
    apfs_ssd = volumes_root / "APFS_SSD"
    exfat_ssd = volumes_root / "T7_EXFAT"
    usbc_reader = volumes_root / "USBC_READER"
    sd_reader = volumes_root / "SD_READER"
    for v in (apfs_ssd, exfat_ssd, usbc_reader, sd_reader):
        (v / "DCIM" / "100TEST").mkdir(parents=True)

    _write_test_jpeg(apfs_ssd / "DCIM" / "100TEST" / "APFS_1.JPG", seed=1)
    _write_test_jpeg(exfat_ssd / "DCIM" / "100TEST" / "SSD_1.JPG", seed=2)
    _write_test_jpeg(usbc_reader / "DCIM" / "100TEST" / "USBC_1.JPG", seed=3)
    _write_test_jpeg(sd_reader / "DCIM" / "100TEST" / "SD_1.JPG", seed=4)

    plist_map: dict[str, dict[str, Any]] = {
        "APFS_SSD": {
            "MountPoint": str(apfs_ssd),
            "VolumeName": "APFS_SSD",
            "VolumeUUID": "UUID-APFS-SSD",
            "BusProtocol": "USB",
            "MediaName": "Samsung Portable SSD T7",
            "FilesystemType": "apfs",
            "Internal": False,
            "RemovableMedia": False,
            "SolidState": True,
        },
        "T7_EXFAT": {
            "MountPoint": str(exfat_ssd),
            "VolumeName": "T7_EXFAT",
            "VolumeUUID": "UUID-EXFAT-SSD",
            "BusProtocol": "USB",
            "MediaName": "Samsung Portable SSD T7",
            "FilesystemType": "exfat",
            "Internal": False,
            "RemovableMedia": False,
            "SolidState": True,
        },
        "USBC_READER": {
            "MountPoint": str(usbc_reader),
            "VolumeName": "USBC_READER",
            "VolumeUUID": "UUID-USBC-READER",
            "BusProtocol": "USB",
            "MediaName": "Generic USB3.0 Mass Storage",
            "FilesystemType": "exfat",
            "Internal": False,
            "RemovableMedia": False,
        },
        "SD_READER": {
            "MountPoint": str(sd_reader),
            "VolumeName": "SD_READER",
            "VolumeUUID": "UUID-SD-READER",
            "BusProtocol": "SD",
            "MediaName": "Apple SDXC Reader",
            "FilesystemType": "exfat",
            "Internal": False,
            "RemovableMedia": True,
        },
    }

    lib_root = tmp_path / "MacSsdLib"
    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_mac_ssd.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime
        runtime.sd_service.probe = DarwinVolumeProbe(
            volumes_root=volumes_root,
            diskutil_runner=lambda p: plist_map.get(p.name, {}),
        )

        st = client.get("/api/sd-import/status").json()
        by_label = {v["label"]: v for v in st["volumes"]}
        assert by_label["APFS_SSD"]["auto_eligible"] is False
        assert by_label["APFS_SSD"]["auto_block_reason"] == "non_camera_fs"
        assert by_label["T7_EXFAT"]["auto_eligible"] is False
        assert by_label["T7_EXFAT"]["auto_block_reason"] == "suspected_ssd"
        assert by_label["USBC_READER"]["auto_eligible"] is True
        assert by_label["USBC_READER"]["auto_block_reason"] is None
        assert by_label["SD_READER"]["auto_eligible"] is True
        assert by_label["SD_READER"]["auto_block_reason"] is None

        # poll_once 连续执行 2 轮（每轮串行消费一个符合条件的设备），仅 USBC_READER 与 SD_READER 自动入库
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()
        runtime.sd_service.poll_once()
        runtime.sd_service._job_queue.join()

        photos = client.get("/api/photos").json()["items"]
        imported_names = {Path(p["original_path"]).name for p in photos}
        assert imported_names == {"USBC_1.JPG", "SD_1.JPG"}

        # 被自动拦截的 SSD 仍支持手动点击导入放行
        manual_res = client.post("/api/sd-import/scan", json={"mount_path": str(exfat_ssd)})
        assert manual_res.status_code == 200
        runtime.sd_service._job_queue.join()
        photos_after = client.get("/api/photos").json()["items"]
        assert {Path(p["original_path"]).name for p in photos_after} == {"USBC_1.JPG", "SD_1.JPG", "SSD_1.JPG"}


def test_windows_descriptor_parsing_bounds_and_ssd_filtering(tmp_path: Path) -> None:
    from app.watcher.sd_monitor import _parse_storage_descriptor

    # 越界偏移防护：偏移超出声明长度或缓冲总长时必须安全返回空串不抛异常
    raw_buf = bytearray(80)
    raw_buf[40:48] = b"Samsung\x00"
    raw_buf[48:64] = b"Portable SSD T7\x00"
    bus_ok, rem_ok, model_ok = _parse_storage_descriptor(
        bytes(raw_buf),
        declared_size=80,
        bus_type=_BUS_TYPE_USB,
        removable_media_byte=0,
        vendor_offset=40,
        product_offset=48,
    )
    assert bus_ok == _BUS_TYPE_USB
    assert rem_ok is False
    assert model_ok == "Samsung Portable SSD T7"

    _, _, model_oob = _parse_storage_descriptor(
        bytes(raw_buf),
        declared_size=44,  # 截断于 product_offset 之前
        bus_type=_BUS_TYPE_USB,
        removable_media_byte=1,
        vendor_offset=40,
        product_offset=999,
    )
    assert model_oob == "Sams"

    class _MockWinSsdBackend:
        def get_system_drive(self) -> str:
            return "C:"

        def get_logical_drives(self) -> int:
            # D: NTFS 移动硬盘, E: FixedUSB exFAT SSD (RemovableMedia=0), F: Removable FAT32 读卡器
            return (1 << 3) | (1 << 4) | (1 << 5)

        def get_drive_type(self, root_path: str) -> int:
            if root_path.startswith("E:"):
                return _DRIVE_FIXED
            return _DRIVE_REMOVABLE

        def get_volume_information(self, root_path: str) -> tuple[str, int, str] | None:
            if root_path.startswith("D:"):
                return ("WIN_NTFS_HDD", 0x10101010, "NTFS")
            if root_path.startswith("E:"):
                return ("WIN_EXFAT_SSD", 0x20202020, "exFAT")
            return ("CAM_FAT32_SD", 0x30303030, "FAT32")

        def get_disk_free_space(self, root_path: str) -> tuple[int, int] | None:
            del root_path
            return (128_000_000_000, 90_000_000_000)

        def get_storage_bus_type(self, drive_letter: str) -> int | None:
            return self.get_storage_descriptor(drive_letter)[0]

        def get_storage_descriptor(self, drive_letter: str) -> tuple[int | None, bool | None, str]:
            if drive_letter == "D:":
                return (_BUS_TYPE_USB, False, "WD My Passport")
            if drive_letter == "E:":
                return (_BUS_TYPE_USB, False, "Samsung Portable SSD T7")
            return (_BUS_TYPE_SD, True, "Realtek SD Reader")

    import app.watcher.sd_monitor as sd_mod

    orig_has_cam = sd_mod.has_camera_directory
    sd_mod.has_camera_directory = lambda _p: True
    try:
        probe = WindowsVolumeProbe(backend=_MockWinSsdBackend())
        vols = probe.list_volumes(include_non_removable_usb=True)
        from app.core.config import SdImportConfig
        from app.watcher import evaluate_auto_block_reason

        cfg = SdImportConfig(include_non_removable_usb=True)
        reasons = {v.label: evaluate_auto_block_reason(v, cfg) for v in vols}
        assert reasons["WIN_NTFS_HDD"] == "non_camera_fs"
        assert reasons["WIN_EXFAT_SSD"] == "suspected_ssd"
        assert reasons["CAM_FAT32_SD"] is None
    finally:
        sd_mod.has_camera_directory = orig_has_cam


def test_sd_ignore_list_persistence_and_unignore_recovery(tmp_path: Path) -> None:
    lib_root = tmp_path / "LibIgnore"
    card_root = tmp_path / "CardIgnore"
    _write_test_jpeg(card_root / "DCIM" / "100IG" / "IG_01.JPG", seed=5)

    vol = RemovableVolume(
        mount_path=card_root,
        label="MY_SSD",
        card_fingerprint="mac:IGNORE-FP-1",
        bus_type="USB",
        has_dcim=True,
        fs_type="exfat",
        device_model="External Backup",
    )

    app1 = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_ig.db",
    )
    with TestClient(app1) as client1:
        app1.state.runtime.sd_service.probe = _FakeProbe([vol])
        ig_res = client1.post(
            "/api/sd-import/ignore",
            json={
                "card_fingerprint": vol.card_fingerprint,
                "label": vol.label,
                "device_model": vol.device_model,
            },
        )
        assert ig_res.status_code == 200
        assert ig_res.json()["volumes"][0]["is_ignored"] if "volumes" in ig_res.json() else True
        st1 = ig_res.json()["status"]
        assert st1["volumes"][0]["is_ignored"] is True
        assert st1["volumes"][0]["auto_eligible"] is False
        assert st1["volumes"][0]["auto_block_reason"] == "ignored_device"

    # 重建应用实例（从 .pixelflow/config.yaml 重载配置），忽略名单必须持久化生效
    app2 = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_ig2.db",
    )
    with TestClient(app2) as client2:
        runtime2 = app2.state.runtime
        runtime2.sd_service.probe = _FakeProbe([vol])
        runtime2.sd_service.poll_once()
        runtime2.sd_service._job_queue.join()
        assert client2.get("/api/photos").json()["total"] == 0

        # 取消忽略后恢复自动识别并入库
        unig_res = client2.post(
            "/api/sd-import/unignore",
            json={"card_fingerprint": vol.card_fingerprint},
        )
        assert unig_res.status_code == 200
        assert unig_res.json()["status"]["volumes"][0]["auto_eligible"] is True

        runtime2.sd_service.poll_once()
        runtime2.sd_service._job_queue.join()
        assert client2.get("/api/photos").json()["total"] == 1


def test_manual_directory_scan_dedup_culling_boundaries_and_pick_directory(tmp_path: Path, monkeypatch) -> None:
    lib_root = tmp_path / "LibDirScan"
    src_dir = tmp_path / "ManualShootDir"
    dup_dir = tmp_path / "AnotherBackupDir"
    not_a_dir_file = tmp_path / "single_file.jpg"
    _write_test_jpeg(not_a_dir_file, seed=7)

    # 连拍 3 张 + 常规 1 张（其中第 2 张最清晰）
    src_bytes: dict[Path, bytes] = {}
    for idx, sharp in enumerate((False, True, False), start=1):
        p = src_dir / "Day1" / f"BURST_{idx:02d}.JPG"
        src_bytes[p] = _write_test_jpeg(
            p,
            taken_at=f"2026:12:08 17:00:0{idx}",
            sharp=sharp,
            seed=12,
        )
    p_extra = src_dir / "Day1" / "EXTRA_04.JPG"
    src_bytes[p_extra] = _write_test_jpeg(p_extra, taken_at="2026:12:08 17:10:00", sharp=True, seed=31)

    # 在另一备份目录放置同内容副本用于验证跨目录二级 MD5 去重
    dup_dir.mkdir(parents=True)
    shutil.copy2(src_dir / "Day1" / "EXTRA_04.JPG", dup_dir / "BACKUP_COPY.JPG")

    # 1. 未就绪门禁测试（require_auth=True 未登录返回 409）
    locked_app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=True,
        auth_db_path=tmp_path / "auth_locked_dir.db",
    )
    with TestClient(locked_app) as locked_client:
        with pytest.raises(RuntimeError):
            locked_app.state.runtime.sd_service.trigger_scan_directory(str(src_dir))
        assert locked_client  # silence unused

    # 2. 完整流程 + 边界测试
    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_dir.db",
    )
    with TestClient(app) as client:
        runtime = app.state.runtime

        # 不存在目录 -> 404
        assert client.post("/api/sd-import/scan-directory", json={"directory_path": str(tmp_path / "MissingDir")}).status_code == 404
        # 传文件而非目录 -> 400
        assert client.post("/api/sd-import/scan-directory", json={"directory_path": str(not_a_dir_file)}).status_code == 400
        # 与图库父子包含 -> 400
        assert client.post("/api/sd-import/scan-directory", json={"directory_path": str(lib_root)}).status_code == 400
        assert client.post("/api/sd-import/scan-directory", json={"directory_path": str(tmp_path)}).status_code == 400

        # 权限拒绝 -> 403
        orig_iterdir = Path.iterdir

        def _deny_iterdir(self_p: Path):
            if self_p.resolve() == dup_dir.resolve():
                raise PermissionError("Access denied")
            return orig_iterdir(self_p)

        monkeypatch.setattr(Path, "iterdir", _deny_iterdir)
        assert client.post("/api/sd-import/scan-directory", json={"directory_path": str(dup_dir)}).status_code == 403
        monkeypatch.setattr(Path, "iterdir", orig_iterdir)

        # 正常导入并跑完 AI 初筛与连拍聚类
        scan1 = client.post("/api/sd-import/scan-directory", json={"directory_path": str(src_dir)})
        assert scan1.status_code == 200
        runtime.sd_service._job_queue.join()
        st1 = client.get("/api/sd-import/status").json()
        last1 = st1["last_job"]
        assert last1["phase"] == "completed"
        assert last1["ingested_count"] == 4
        assert last1["culling_summary"]["culling"]["burst_groups"] >= 1
        assert runtime.sd_service._auto_handled == {}  # 不污染物理卡自动挂载状态机

        # 源目录文件 100% 只读无修改
        for p, raw in src_bytes.items():
            assert p.read_bytes() == raw

        groups = client.get("/api/culling/groups").json()["groups"]
        bursts = [g for g in groups if g["kind"] == "burst"]
        assert len(bursts) >= 1
        assert "BURST_02.JPG" in bursts[0]["best_photo"]["original_path"]

        # 二次扫描同一目录：命中一级快速索引，compute_file_md5 零调用
        import app.watcher.archiver as archiver_mod

        md5_calls = 0
        orig_md5 = archiver_mod.compute_file_md5

        def _spy_md5(path: Path) -> str:
            nonlocal md5_calls
            md5_calls += 1
            return orig_md5(path)

        monkeypatch.setattr(archiver_mod, "compute_file_md5", _spy_md5)
        scan2 = client.post("/api/sd-import/scan-directory", json={"directory_path": str(src_dir)})
        assert scan2.status_code == 200
        runtime.sd_service._job_queue.join()
        st2 = client.get("/api/sd-import/status").json()
        assert st2["last_job"]["ingested_count"] == 0
        assert st2["last_job"]["duplicate_count"] == 4
        assert md5_calls == 0

        # 跨目录同内容文件必须由二级 MD5 兜底去重
        monkeypatch.setattr(archiver_mod, "compute_file_md5", orig_md5)
        scan3 = client.post("/api/sd-import/scan-directory", json={"directory_path": str(dup_dir)})
        assert scan3.status_code == 200
        runtime.sd_service._job_queue.join()
        st3 = client.get("/api/sd-import/status").json()
        assert st3["last_job"]["ingested_count"] == 0
        assert st3["last_job"]["duplicate_count"] == 1

        # 并发冲突 -> 409
        from app.watcher.sd_monitor import SdImportJobState

        with runtime.sd_service._lock:
            runtime.sd_service._active_job = SdImportJobState(
                job_id="busy-dir-1",
                card_fingerprint="dir:busy",
                mount_path=str(src_dir),
                label="busy",
                phase="importing",
            )
        try:
            assert client.post("/api/sd-import/scan-directory", json={"directory_path": str(src_dir)}).status_code == 409
        finally:
            with runtime.sd_service._lock:
                runtime.sd_service._active_job = None

        # pick-directory 鉴权与取消/选中返回契约
        import app.api.sd_import as sd_api_mod

        remote_res = client.post(
            "/api/sd-import/pick-directory",
            headers={"x-forwarded-for": "192.168.1.88"},
        )
        assert remote_res.status_code == 403

        monkeypatch.setattr(sd_api_mod, "_run_native_directory_picker", lambda: None)
        cancel_pick = client.post("/api/sd-import/pick-directory")
        assert cancel_pick.status_code == 200
        assert cancel_pick.json() == {"path": None, "cancelled": True}

        monkeypatch.setattr(sd_api_mod, "_run_native_directory_picker", lambda: "/Volumes/SSD/Shoot")
        ok_pick = client.post("/api/sd-import/pick-directory")
        assert ok_pick.status_code == 200
        assert ok_pick.json() == {"path": "/Volumes/SSD/Shoot", "cancelled": False}


def test_pick_directory_rejects_xff_spoof_from_non_loopback_and_ssd_keyword_boundaries(tmp_path: Path) -> None:
    import asyncio
    import httpx
    from app.core.config import SdImportConfig
    from app.watcher import evaluate_auto_block_reason

    lib_root = tmp_path / "LibSpoof"
    app = create_app(
        library_root=lib_root,
        enable_watcher=False,
        require_auth=False,
        auth_db_path=tmp_path / "auth_spoof.db",
    )

    async def _send_spoofed_request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, client=("192.168.1.88", 54321))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as ac:
            return await ac.post(
                "/api/sd-import/pick-directory",
                headers={"X-Forwarded-For": "127.0.0.1"},
            )

    with TestClient(app):
        resp = asyncio.run(_send_spoofed_request())
        assert resp.status_code == 403

    cfg = SdImportConfig()
    for ssd_model in (
        "Samsung Portable SSD T7",
        "Samsung T5",
        "SanDisk Extreme SSD",
        "Crucial X9 NVMe",
        "PSSD T9",
    ):
        vol = RemovableVolume(
            mount_path=tmp_path / "VolSsd",
            label="SSD_VOL",
            card_fingerprint="mac:ssd-kw",
            bus_type="USB",
            has_dcim=True,
            fs_type="exfat",
            is_removable_media=False,
            device_model=ssd_model,
        )
        assert evaluate_auto_block_reason(vol, cfg) == "suspected_ssd", ssd_model

    for reader_model in (
        "Fujifilm X-T5 Reader",
        "USB3.0 Port7 Card Reader",
        "Generic T7 Card Reader",
        "Lexar Dual Slot Reader",
    ):
        vol = RemovableVolume(
            mount_path=tmp_path / "VolReader",
            label="READER_VOL",
            card_fingerprint="mac:reader-kw",
            bus_type="USB",
            has_dcim=True,
            fs_type="exfat",
            is_removable_media=False,
            device_model=reader_model,
        )
        assert evaluate_auto_block_reason(vol, cfg) is None, reader_model
