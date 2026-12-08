"""目录监听与归档层：负责 watchdog 目录监听、EXIF/RAW 解析及物理目录自动归档。"""

from .archiver import ClassificationOutput, GraderProtocol, IngestionPipeline
from .metadata import (
    HEIF_SUPPORTED,
    RAW_EXTENSIONS,
    STANDARD_EXTENSIONS,
    SUPPORTED_EXTENSIONS,
    PhotoMetadata,
    extract_photo_metadata,
    generate_webp_thumbnail,
    is_raw_file,
    is_supported_image,
    load_image_rgb,
)
from .sd_monitor import (
    MACOS_REMOVABLE_VOLUMES_URI,
    DarwinVolumeProbe,
    RemovableVolume,
    SdImportJobState,
    SdImportService,
    VolumeProbe,
    Win32VolumeBackend,
    WindowsVolumeProbe,
    evaluate_auto_block_reason,
    has_camera_directory,
)
from .service import LibraryWatcherService

__all__ = [
    "ClassificationOutput",
    "DarwinVolumeProbe",
    "GraderProtocol",
    "HEIF_SUPPORTED",
    "IngestionPipeline",
    "LibraryWatcherService",
    "MACOS_REMOVABLE_VOLUMES_URI",
    "PhotoMetadata",
    "RAW_EXTENSIONS",
    "RemovableVolume",
    "STANDARD_EXTENSIONS",
    "SUPPORTED_EXTENSIONS",
    "SdImportJobState",
    "SdImportService",
    "VolumeProbe",
    "Win32VolumeBackend",
    "WindowsVolumeProbe",
    "evaluate_auto_block_reason",
    "extract_photo_metadata",
    "generate_webp_thumbnail",
    "has_camera_directory",
    "is_raw_file",
    "is_supported_image",
    "load_image_rgb",
]
