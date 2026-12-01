"""Task B2 目录监听、EXIF/HEIC/RAW 解析与物理归档测试。"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import rawpy
from PIL import Image

from app.core import AppConfig, init_workspace
from app.watcher import (
    HEIF_SUPPORTED,
    ClassificationOutput,
    IngestionPipeline,
    LibraryWatcherService,
    extract_photo_metadata,
    is_raw_file,
    load_image_rgb,
)


def _create_jpeg_with_exif(path: Path, *, width: int = 800, height: int = 600, orientation: int = 6) -> None:
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    arr[:, :, 0] = 120
    arr[:, :, 1] = 180
    arr[:, :, 2] = 220
    img = Image.fromarray(arr, mode="RGB")

    exif = Image.Exif()
    exif[271] = "Sony"  # Make
    exif[272] = "ILCE-7M4"  # Model
    exif[274] = orientation  # Orientation (6 = Rotate 90 CW)
    exif[306] = "2026:11:18 16:45:00"  # DateTime
    exif[36867] = "2026:11:18 16:45:00"  # DateTimeOriginal
    img.save(path, format="JPEG", exif=exif, quality=92)


class _MockRuleClassifier:
    def __init__(self, target_cat: str, confidence: float = 0.85) -> None:
        self.target_cat = target_cat
        self.confidence = confidence

    def classify_rgb(
        self,
        rgb: np.ndarray,
        config: AppConfig,
        *,
        has_camera_exif: bool = True,
    ) -> ClassificationOutput:
        return ClassificationOutput(category=self.target_cat, confidence=self.confidence, faces=[])


def test_exif_heic_and_raw_capability(tmp_path: Path) -> None:
    assert HEIF_SUPPORTED is True
    assert hasattr(rawpy, "imread")
    assert is_raw_file(Path("DSC001.ARW"))
    assert is_raw_file(Path("IMG_001.CR3"))

    jpg_path = tmp_path / "portrait_exif.jpg"
    _create_jpeg_with_exif(jpg_path, width=800, height=600, orientation=6)

    meta = extract_photo_metadata(jpg_path)
    assert meta.exif_taken_at == "2026-11-18T16:45:00"
    assert meta.year_month == "2026-11"
    assert meta.camera_info["make"] == "Sony"
    assert meta.camera_info["model"] == "ILCE-7M4"
    assert meta.camera_info["has_camera_exif"] is True
    # Orientation=6 swaps 800x600 -> 600x800
    assert (meta.width, meta.height) == (600, 800)

    rgb, orig_w, orig_h = load_image_rgb(jpg_path, max_dim=400)
    assert (orig_w, orig_h) == (600, 800)
    assert rgb.shape[:2] == (400, 300)

    # 验证 HEIC 真编码+解码可行性及 ExifIFD 镜头/光圈/快门/ISO 解析
    heic_path = tmp_path / "iphone_shot.heic"
    heic_exif = Image.Exif()
    heic_exif[271] = "Apple"
    heic_exif[272] = "iPhone 16 Pro"
    heic_sub = heic_exif.get_ifd(0x8769)
    heic_sub[36867] = "2026:11:25 14:30:00"
    heic_sub[33437] = (178, 100)
    heic_sub[33434] = (1, 250)
    heic_sub[34855] = 125
    heic_sub[37386] = (24, 1)
    heic_sub[42036] = "iPhone 16 Pro back camera"
    Image.fromarray(np.full((300, 400, 3), 150, dtype=np.uint8), mode="RGB").save(
        heic_path, format="HEIF", exif=heic_exif
    )
    heic_meta = extract_photo_metadata(heic_path)
    assert heic_meta.exif_taken_at == "2026-11-25T14:30:00"
    assert heic_meta.camera_info["make"] == "Apple"
    assert heic_meta.camera_info["lens"] == "iPhone 16 Pro back camera"
    assert heic_meta.camera_info["aperture"] == "f/1.8"
    assert heic_meta.camera_info["shutter_speed"] == "1/250s"
    assert heic_meta.camera_info["iso"] == "125"

    # 验证微信剥离 EXIF 文件名时间戳解析兜底
    wx_path = tmp_path / "微信图片_20261017154341_1553_1.jpg"
    Image.fromarray(np.full((200, 200, 3), 120, dtype=np.uint8), mode="RGB").save(wx_path, format="JPEG")
    wx_meta = extract_photo_metadata(wx_path)
    assert wx_meta.exif_taken_at == "2026-10-17T15:43:41"
    assert wx_meta.year_month == "2026-10"
    assert wx_meta.camera_info["date_source"] == "filename"

    # 验证小米私有 JSON Tag (0x889E / 34974) 与 35mm 等效焦距 (41989) 兜底解析
    mi_path = tmp_path / "xiaomi_custom.jpg"
    mi_exif = Image.Exif()
    mi_sub = mi_exif.get_ifd(0x8769)
    mi_sub[37386] = (7, 1)
    mi_sub[41989] = 23
    mi_sub[34974] = '{"waterLogo":"XIAOMI","waterName":"17 Pro","cvLensName":"Leica Summilux"}'
    Image.fromarray(np.full((240, 320, 3), 140, dtype=np.uint8), mode="RGB").save(
        mi_path, format="JPEG", exif=mi_exif
    )
    mi_meta = extract_photo_metadata(mi_path)
    assert mi_meta.camera_info["make"] == "Xiaomi"
    assert mi_meta.camera_info["model"] == "Xiaomi 17 Pro"
    assert mi_meta.camera_info["lens"] == "Leica Summilux"
    assert mi_meta.camera_info["focal_length"] == "7mm"
    assert mi_meta.camera_info["focal_length_35mm"] == "23mm"

    heic_rgb, hw, hh = load_image_rgb(heic_path)
    assert (hw, hh) == (400, 300)
    assert heic_rgb.shape == (300, 400, 3)


def test_ingestion_dedup_and_recategorize_loop(tmp_path: Path) -> None:
    paths, cfg, db = init_workspace(tmp_path / "PixelFlow")
    pipeline = IngestionPipeline(
        paths,
        db,
        config=cfg,
        classifier=_MockRuleClassifier("自然风光", 0.91),
    )

    inbox_file = paths.inbox_mobile_dir / "IMG_1001.JPG"
    _create_jpeg_with_exif(inbox_file, width=640, height=480, orientation=1)
    raw_bytes = inbox_file.read_bytes()

    res1 = pipeline.ingest_file(inbox_file)
    assert res1["status"] == "ingested"
    photo = res1["photo"]
    assert photo["original_path"] == "2026-11/自然风光/IMG_1001.JPG"
    assert photo["active_preset"] == "vivid_landscape"
    assert photo["is_hidden_timeline"] is False
    assert (paths.root / photo["original_path"]).read_bytes() == raw_bytes
    assert (paths.root / photo["thumb_path"]).is_file()
    assert (paths.root / photo["render_path"]).is_file()

    # 重复文件测试（复制同内容文件再次导入应识别为 duplicate）
    dup_file = paths.root / "IMG_1001_copy.JPG"
    dup_file.write_bytes(raw_bytes)
    res2 = pipeline.ingest_file(dup_file)
    assert res2["status"] == "duplicate"
    assert db.get_sidebar_stats()["total_all"] == 1

    # FR-104 拖拽纠偏：改为“截图与文档”，物理移动到 归档/截图与文档/ 并隐藏出主时间轴
    moved = pipeline.move_photo_category(photo["id"], "截图与文档")
    assert moved["category"] == "截图与文档"
    assert moved["original_path"] == "归档/截图与文档/IMG_1001.JPG"
    assert moved["active_preset"] == "screenshot_clean"
    assert moved["is_hidden_timeline"] is True
    assert not (paths.root / "2026-11/自然风光/IMG_1001.JPG").exists()
    assert (paths.root / "归档/截图与文档/IMG_1001.JPG").read_bytes() == raw_bytes


def test_watchdog_live_auto_ingest(tmp_path: Path) -> None:
    paths, cfg, db = init_workspace(tmp_path / "LiveAlbum")
    events: list[tuple[str, dict]] = []
    pipeline = IngestionPipeline(
        paths,
        db,
        config=cfg,
        classifier=_MockRuleClassifier("街拍", 0.78),
        event_publisher=lambda et, payload: events.append((et, payload)),
    )
    watcher = LibraryWatcherService(paths, pipeline, debounce_seconds=0.2)
    watcher.start()
    try:
        drop_file = paths.inbox_mobile_dir / "street_01.jpg"
        _create_jpeg_with_exif(drop_file, width=500, height=500, orientation=1)

        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            stats = db.get_sidebar_stats()
            if stats["total_all"] >= 1:
                break
            time.sleep(0.1)

        assert db.get_sidebar_stats()["total_all"] == 1
        items, _ = db.list_photos()
        assert items[0]["original_path"] == "2026-11/街拍/street_01.jpg"
        assert any(et == "photo.ingested" for et, _ in events)
    finally:
        watcher.stop()
