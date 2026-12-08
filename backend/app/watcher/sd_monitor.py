"""跨平台 SD 卡 / 可移动存储插入监听、两级去重导入与 AI 初筛流水线。"""

from __future__ import annotations

import hashlib
import logging
import os
import platform
import plistlib
import queue
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal, Protocol

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.core.config import SdImportConfig
from app.culling import run_culling_pipeline

from .metadata import is_supported_image

if TYPE_CHECKING:
    from app.runtime import AppRuntime

logger = logging.getLogger(__name__)

MACOS_REMOVABLE_VOLUMES_URI = (
    "x-apple.systempreferences:com.apple.preference.security?Privacy_RemovableVolumes"
)

_IGNORED_DIR_NAMES = {
    ".trashes",
    ".spotlight-v100",
    ".fseventsd",
    ".temporaryitems",
    "system volume information",
    "$recycle.bin",
    ".pixelflow",
    "__macosx",
}

_EXCLUDED_MACOS_FS = {"smbfs", "nfs", "afpfs", "webdav", "cifs"}
_NON_CAMERA_FS_TYPES = frozenset({"apfs", "ntfs", "hfs", "hfs+", "refs"})
_SSD_MODEL_KEYWORDS = (
    "portable ssd",
    "extreme ssd",
    "nvme",
    "t5",
    "t7",
    "t9",
    "my passport ssd",
    "ssd ",
)

_DRIVE_REMOVABLE = 2
_DRIVE_FIXED = 3
_BUS_TYPE_USB = 0x07
_BUS_TYPE_SD = 0x0C
_BUS_TYPE_MMC = 0x0D


def _normalize_fs_type(raw: str) -> str:
    low = (raw or "").strip().lower()
    if not low:
        return ""
    if "apfs" in low:
        return "apfs"
    if "ntfs" in low:
        return "ntfs"
    if "hfs" in low or "mac os extended" in low:
        return "hfs"
    if "refs" in low:
        return "refs"
    if "exfat" in low:
        return "exfat"
    if "ms-dos" in low or "msdos" in low:
        return "msdos"
    if "fat32" in low or low == "fat" or "vfat" in low:
        return "fat32"
    return low


def _join_unique_model(*parts: str) -> str:
    cleaned: list[str] = []
    for raw in parts:
        val = " ".join((raw or "").strip().split())
        if not val:
            continue
        if any(val.lower() == existing.lower() or val.lower() in existing.lower() for existing in cleaned):
            continue
        if cleaned and cleaned[-1].lower() in val.lower():
            cleaned[-1] = val
        else:
            cleaned.append(val)
    return " ".join(cleaned)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_child_ci(parent: Path, target_lower: str) -> Path | None:
    """在目录中按大小写不敏感匹配子目录。"""
    for entry in parent.iterdir():
        if entry.name.lower() == target_lower and entry.is_dir():
            return entry
    return None


def has_camera_directory(mount_path: Path) -> bool:
    """判断挂载卷是否包含相机标准目录（DCIM / PRIVATE/M4ROOT / PRIVATE/AVCHD）。"""
    if _find_child_ci(mount_path, "dcim") is not None:
        return True
    private_dir = _find_child_ci(mount_path, "private")
    if private_dir is not None:
        for cam_sub in ("m4root", "avchd"):
            if _find_child_ci(private_dir, cam_sub) is not None:
                return True
    return False


@dataclass(frozen=True)
class RemovableVolume:
    mount_path: Path
    label: str
    card_fingerprint: str
    bus_type: str  # "SD" | "USB" | "Removable" | "FixedUSB" | "Folder"
    has_dcim: bool
    total_bytes: int | None = None
    free_bytes: int | None = None
    permission_denied: bool = False
    fs_type: str = ""
    is_removable_media: bool = True
    is_solid_state: bool | None = None
    device_model: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mount_path": str(self.mount_path),
            "label": self.label,
            "card_fingerprint": self.card_fingerprint,
            "bus_type": self.bus_type,
            "has_dcim": self.has_dcim,
            "total_bytes": self.total_bytes,
            "free_bytes": self.free_bytes,
            "permission_denied": self.permission_denied,
            "fs_type": self.fs_type,
            "is_removable_media": self.is_removable_media,
            "is_solid_state": self.is_solid_state,
            "device_model": self.device_model,
        }


def evaluate_auto_block_reason(
    vol: RemovableVolume,
    cfg: SdImportConfig,
    *,
    overlapping: bool = False,
) -> str | None:
    """评估存储卷是否应跳过自动触发导入（手动点击仍可按安全底线放行）。"""
    ignored_fps = {item.card_fingerprint for item in cfg.ignored_devices}
    if vol.card_fingerprint in ignored_fps:
        return "ignored_device"
    if vol.permission_denied:
        return "permission_denied"
    if overlapping:
        return "self_overlap"
    if (vol.fs_type or "").lower() in _NON_CAMERA_FS_TYPES:
        return "non_camera_fs"
    if vol.bus_type != "SD" and not vol.is_removable_media:
        if vol.is_solid_state is True or vol.bus_type == "FixedUSB":
            return "suspected_ssd"
        model_low = (vol.device_model or "").lower()
        if any(kw in model_low for kw in _SSD_MODEL_KEYWORDS) or model_low.endswith("ssd"):
            return "suspected_ssd"
    if cfg.scan_scope == "dcim_only" and not vol.has_dcim:
        return "no_dcim"
    return None


@dataclass
class SdImportJobState:
    job_id: str
    card_fingerprint: str
    mount_path: str
    label: str
    phase: Literal["idle", "scanning", "importing", "culling", "completed", "cancelled", "error"]
    total_files: int = 0
    processed_files: int = 0
    ingested_count: int = 0
    duplicate_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    current_file: str = ""
    error_code: str | None = None
    error_message: str | None = None
    culling_summary: dict[str, Any] | None = None
    started_at: str | None = None
    finished_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class VolumeProbe(Protocol):
    def list_volumes(self, *, include_non_removable_usb: bool = False) -> list[RemovableVolume]: ...


def _default_diskutil_runner(mount_path: Path) -> dict[str, Any]:
    raw = subprocess.check_output(
        ["diskutil", "info", "-plist", str(mount_path)],
        timeout=3.0,
    )
    parsed = plistlib.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


class DarwinVolumeProbe:
    """macOS 可移动卷探测器：基于 `/Volumes` 与 `diskutil info -plist`。"""

    def __init__(
        self,
        volumes_root: Path | None = None,
        diskutil_runner: Callable[[Path], dict[str, Any]] | None = None,
    ) -> None:
        self.volumes_root = volumes_root or Path("/Volumes")
        self._diskutil_runner = diskutil_runner or _default_diskutil_runner

    def list_volumes(self, *, include_non_removable_usb: bool = False) -> list[RemovableVolume]:
        del include_non_removable_usb  # macOS 上外部卷均通过 RemovableMediaOrExternalDevice / Internal=False 判定
        if not self.volumes_root.exists():
            return []

        volumes: list[RemovableVolume] = []
        try:
            entries = sorted(self.volumes_root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return []

        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if not entry.is_dir():
                    continue
                if entry.resolve() == Path("/"):
                    continue
            except OSError:
                continue

            try:
                info = self._diskutil_runner(entry)
            except Exception as exc:
                logger.debug("diskutil info failed for %s: %s", entry, exc)
                continue

            if not info:
                continue

            mount_point = str(info.get("MountPoint") or entry)
            if mount_point == "/":
                continue

            bus_protocol = str(info.get("BusProtocol") or "")
            virtual_or_phys = str(info.get("VirtualOrPhysical") or "")
            raw_fs = str(info.get("FilesystemType") or info.get("FilesystemName") or "")
            fs_type = _normalize_fs_type(raw_fs)

            if bus_protocol.lower() == "disk image" or virtual_or_phys.lower() == "virtual":
                continue
            if fs_type in _EXCLUDED_MACOS_FS:
                continue

            is_removable_device = bool(
                info.get("RemovableMediaOrExternalDevice")
                or info.get("RemovableMedia")
                or (info.get("Internal") is False)
            )
            if not is_removable_device:
                continue

            is_removable_media = bool(info["RemovableMedia"]) if "RemovableMedia" in info else True
            raw_ssd = info.get("SolidState")
            is_solid_state = raw_ssd if isinstance(raw_ssd, bool) else None
            device_model = _join_unique_model(
                str(info.get("MediaName") or ""),
                str(info.get("IORegistryEntryName") or ""),
            )

            bus_hint = " ".join(
                str(info.get(k) or "")
                for k in ("BusProtocol", "MediaName", "DeviceTreePath", "IORegistryEntryName")
            ).lower()
            if any(tok in bus_hint for tok in ("secure digital", "sdxc", "sdhc", "sd card", "card reader")) or bus_protocol.lower() == "sd":
                bus_type = "SD"
            elif "usb" in bus_protocol.lower():
                bus_type = "USB"
            else:
                bus_type = "Removable"

            vol_uuid = str(info.get("VolumeUUID") or "").strip()
            vol_name = str(info.get("VolumeName") or entry.name).strip() or entry.name
            total_bytes = info.get("TotalSize") or info.get("Size")
            free_bytes = info.get("FreeSpace") or info.get("APFSContainerFree")
            if free_bytes is None:
                try:
                    usage = shutil.disk_usage(entry)
                    total_bytes = total_bytes or usage.total
                    free_bytes = usage.free
                except OSError:
                    pass

            if vol_uuid:
                fingerprint = f"mac:{vol_uuid}"
            else:
                seed = f"{info.get('DeviceNode', '')}|{vol_name}|{total_bytes or ''}"
                digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
                fingerprint = f"mac:h:{digest}"

            perm_denied = False
            dcim_ok = False
            try:
                dcim_ok = has_camera_directory(entry)
            except PermissionError:
                perm_denied = True
            except OSError:
                dcim_ok = False

            volumes.append(
                RemovableVolume(
                    mount_path=entry,
                    label=vol_name,
                    card_fingerprint=fingerprint,
                    bus_type=bus_type,
                    has_dcim=dcim_ok,
                    total_bytes=int(total_bytes) if total_bytes is not None else None,
                    free_bytes=int(free_bytes) if free_bytes is not None else None,
                    permission_denied=perm_denied,
                    fs_type=fs_type,
                    is_removable_media=is_removable_media,
                    is_solid_state=is_solid_state,
                    device_model=device_model,
                )
            )
        return volumes


class Win32VolumeBackend(Protocol):
    """Windows `kernel32.dll` 卷查询抽象（便于在 macOS/Linux 上 Mock 单元测试）。"""

    def get_system_drive(self) -> str: ...

    def get_logical_drives(self) -> int: ...

    def get_drive_type(self, root_path: str) -> int: ...

    def get_volume_information(self, root_path: str) -> tuple[str, int, str] | None: ...

    def get_disk_free_space(self, root_path: str) -> tuple[int, int] | None: ...

    def get_storage_bus_type(self, drive_letter: str) -> int | None: ...

    def get_storage_descriptor(self, drive_letter: str) -> tuple[int | None, bool | None, str]: ...


def _parse_storage_descriptor(
    raw_bytes: bytes,
    *,
    declared_size: int,
    bus_type: int,
    removable_media_byte: int,
    vendor_offset: int,
    product_offset: int,
) -> tuple[int | None, bool | None, str]:
    """安全解析 Windows STORAGE_DEVICE_DESCRIPTOR 变长厂商/型号字符串（严格校验偏移边界）。"""
    limit = min(len(raw_bytes), declared_size) if declared_size > 0 else len(raw_bytes)

    def _extract_cstr(offset: int) -> str:
        if offset <= 0 or offset >= limit:
            return ""
        end = raw_bytes.find(b"\x00", offset, limit)
        slice_bytes = raw_bytes[offset : (end if end != -1 else limit)]
        return " ".join(slice_bytes.decode("ascii", errors="ignore").strip().split())

    vendor = _extract_cstr(vendor_offset)
    product = _extract_cstr(product_offset)
    device_model = _join_unique_model(vendor, product)
    return (int(bus_type), bool(removable_media_byte), device_model)


def _bind_kernel32(kernel32: Any) -> Any:
    """为独立的 kernel32 WinDLL 实例显式绑定 64 位安全的 argtypes 与 restype。"""
    import ctypes
    from ctypes import wintypes

    kernel32.GetLogicalDrives.argtypes = []
    kernel32.GetLogicalDrives.restype = wintypes.DWORD

    kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetDriveTypeW.restype = wintypes.UINT

    kernel32.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    kernel32.GetVolumeInformationW.restype = wintypes.BOOL

    kernel32.GetDiskFreeSpaceExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.POINTER(ctypes.c_uint64),
    ]
    kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL

    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE

    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPDWORD,
        wintypes.LPVOID,
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    return kernel32


class _CtypesWin32Backend:
    """纯标准库 ctypes 调用独立 kernel32 WinDLL 实例实现零依赖 Windows 卷枚举。"""

    def __init__(self, kernel32: Any | None = None) -> None:
        self._injected_kernel32 = kernel32
        self._bound_kernel32: Any | None = None

    def _get_kernel32(self) -> Any:
        if self._bound_kernel32 is None:
            import ctypes

            raw = (
                self._injected_kernel32
                if self._injected_kernel32 is not None
                else ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
            )
            self._bound_kernel32 = _bind_kernel32(raw)
        return self._bound_kernel32

    def get_system_drive(self) -> str:
        return (os.environ.get("SystemDrive") or "C:").rstrip("\\/").upper()

    def get_logical_drives(self) -> int:
        return int(self._get_kernel32().GetLogicalDrives())

    def get_drive_type(self, root_path: str) -> int:
        return int(self._get_kernel32().GetDriveTypeW(root_path))

    def get_volume_information(self, root_path: str) -> tuple[str, int, str] | None:
        import ctypes
        from ctypes import wintypes

        vol_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD(0)
        max_comp = wintypes.DWORD(0)
        flags = wintypes.DWORD(0)
        ok = self._get_kernel32().GetVolumeInformationW(
            root_path,
            vol_buf,
            261,
            ctypes.byref(serial),
            ctypes.byref(max_comp),
            ctypes.byref(flags),
            fs_buf,
            261,
        )
        if not ok:
            return None
        return (vol_buf.value, int(serial.value), fs_buf.value)

    def get_disk_free_space(self, root_path: str) -> tuple[int, int] | None:
        import ctypes

        free_avail = ctypes.c_uint64(0)
        total_bytes = ctypes.c_uint64(0)
        total_free = ctypes.c_uint64(0)
        ok = self._get_kernel32().GetDiskFreeSpaceExW(
            root_path,
            ctypes.byref(free_avail),
            ctypes.byref(total_bytes),
            ctypes.byref(total_free),
        )
        if not ok:
            return None
        return (int(total_bytes.value), int(free_avail.value))

    def get_storage_descriptor(self, drive_letter: str) -> tuple[int | None, bool | None, str]:
        import ctypes
        from ctypes import wintypes

        # STORAGE_PROPERTY_QUERY: PropertyId=0 (StorageDeviceProperty), QueryType=0 (PropertyStandardQuery)
        class _StoragePropertyQuery(ctypes.Structure):
            _fields_ = [
                ("PropertyId", ctypes.c_uint32),
                ("QueryType", ctypes.c_uint32),
                ("AdditionalParameters", ctypes.c_ubyte * 1),
            ]

        class _StorageDeviceDescriptor(ctypes.Structure):
            _fields_ = [
                ("Version", ctypes.c_uint32),
                ("Size", ctypes.c_uint32),
                ("DeviceType", ctypes.c_ubyte),
                ("DeviceTypeModifier", ctypes.c_ubyte),
                ("RemovableMedia", ctypes.c_ubyte),
                ("CommandQueueing", ctypes.c_ubyte),
                ("VendorIdOffset", ctypes.c_uint32),
                ("ProductIdOffset", ctypes.c_uint32),
                ("ProductRevisionOffset", ctypes.c_uint32),
                ("SerialNumberOffset", ctypes.c_uint32),
                ("BusType", ctypes.c_uint32),
                ("RawPropertiesLength", ctypes.c_uint32),
                ("RawDeviceProperties", ctypes.c_ubyte * 512),
            ]

        FILE_SHARE_READ = 0x00000001
        FILE_SHARE_WRITE = 0x00000002
        OPEN_EXISTING = 3
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
        IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400

        kernel32 = self._get_kernel32()
        clean_drive = drive_letter.rstrip(":\\/")
        dev_path = f"\\\\.\\{clean_drive}:"
        # 元数据总线属性查询仅需 dwDesiredAccess=0，避免非管理员桌面账户被 ERROR_ACCESS_DENIED 拒绝
        handle = kernel32.CreateFileW(
            dev_path,
            0,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if not handle or handle == INVALID_HANDLE_VALUE:
            return (None, None, "")
        try:
            query = _StoragePropertyQuery(0, 0)
            out_desc = _StorageDeviceDescriptor()
            bytes_ret = wintypes.DWORD(0)
            ok = kernel32.DeviceIoControl(
                handle,
                IOCTL_STORAGE_QUERY_PROPERTY,
                ctypes.byref(query),
                ctypes.sizeof(query),
                ctypes.byref(out_desc),
                ctypes.sizeof(out_desc),
                ctypes.byref(bytes_ret),
                None,
            )
            if not ok:
                return (None, None, "")
            return _parse_storage_descriptor(
                bytes(out_desc),
                declared_size=int(out_desc.Size),
                bus_type=int(out_desc.BusType),
                removable_media_byte=int(out_desc.RemovableMedia),
                vendor_offset=int(out_desc.VendorIdOffset),
                product_offset=int(out_desc.ProductIdOffset),
            )
        finally:
            kernel32.CloseHandle(handle)

    def get_storage_bus_type(self, drive_letter: str) -> int | None:
        bus_type, _, _ = self.get_storage_descriptor(drive_letter)
        return bus_type


class WindowsVolumeProbe:
    """Windows 可移动磁盘与高速 SD/USB 读卡器探测器。"""

    def __init__(self, backend: Win32VolumeBackend | None = None) -> None:
        self._backend: Win32VolumeBackend = backend or _CtypesWin32Backend()

    def list_volumes(self, *, include_non_removable_usb: bool = False) -> list[RemovableVolume]:
        bitmask = self._backend.get_logical_drives()
        sys_drive = self._backend.get_system_drive()
        volumes: list[RemovableVolume] = []

        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            drive_letter = f"{chr(ord('A') + idx)}:"
            if drive_letter == sys_drive:
                continue

            root_str = f"{drive_letter}\\"
            dtype = self._backend.get_drive_type(root_str)
            if dtype not in (_DRIVE_REMOVABLE, _DRIVE_FIXED):
                continue

            if hasattr(self._backend, "get_storage_descriptor"):
                raw_bus, desc_removable, device_model = self._backend.get_storage_descriptor(drive_letter)
            else:
                raw_bus = self._backend.get_storage_bus_type(drive_letter)
                desc_removable, device_model = None, ""
            if dtype == _DRIVE_FIXED:
                if raw_bus in (_BUS_TYPE_SD, _BUS_TYPE_MMC):
                    bus_type = "SD"
                elif raw_bus == _BUS_TYPE_USB and include_non_removable_usb:
                    bus_type = "FixedUSB"
                else:
                    continue
            else:
                if raw_bus in (_BUS_TYPE_SD, _BUS_TYPE_MMC):
                    bus_type = "SD"
                elif raw_bus == _BUS_TYPE_USB:
                    bus_type = "USB"
                else:
                    bus_type = "Removable"

            vol_info = self._backend.get_volume_information(root_str)
            if vol_info is None:
                # 读卡器空卡槽（无卡介质）
                continue
            vol_name, serial, fs_name = vol_info
            fs_type = _normalize_fs_type(fs_name)
            is_removable_media = (
                desc_removable if desc_removable is not None else (dtype == _DRIVE_REMOVABLE)
            )

            space = self._backend.get_disk_free_space(root_str)
            total_bytes, free_bytes = space if space is not None else (None, None)

            label = vol_name.strip() or f"可移动磁盘 ({drive_letter})"
            if serial:
                fingerprint = f"win:{serial:08x}:{label}:{fs_name}"
            else:
                seed = f"{root_str}|{label}|{fs_name}|{total_bytes or ''}"
                fingerprint = f"win:h:{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]}"

            mount_path = Path(root_str)
            perm_denied = False
            dcim_ok = False
            try:
                dcim_ok = has_camera_directory(mount_path)
            except PermissionError:
                perm_denied = True
            except OSError:
                dcim_ok = False

            volumes.append(
                RemovableVolume(
                    mount_path=mount_path,
                    label=label,
                    card_fingerprint=fingerprint,
                    bus_type=bus_type,
                    has_dcim=dcim_ok,
                    total_bytes=total_bytes,
                    free_bytes=free_bytes,
                    permission_denied=perm_denied,
                    fs_type=fs_type,
                    is_removable_media=is_removable_media,
                    is_solid_state=None,
                    device_model=device_model,
                )
            )
        return volumes


class _NullVolumeProbe:
    def list_volumes(self, *, include_non_removable_usb: bool = False) -> list[RemovableVolume]:
        del include_non_removable_usb
        return []


def build_default_volume_probe() -> VolumeProbe:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return DarwinVolumeProbe()
    if sys_name == "Windows":
        return WindowsVolumeProbe()
    return _NullVolumeProbe()


class _VolumesMountHandler(FileSystemEventHandler):
    def __init__(self, on_change: Callable[[], None]) -> None:
        super().__init__()
        self._on_change = on_change

    def on_any_event(self, event: FileSystemEvent) -> None:
        del event
        self._on_change()


@dataclass
class _QueuedScan:
    volume: RemovableVolume
    force_rehash: bool
    job_id: str
    workspace_epoch: int
    run_culling_override: bool | None = None


class SdImportService:
    """后台监听 SD 卡插拔并串行执行：两级去重 -> 只读归档 -> 质量初筛 -> 连拍聚类选 Best。"""

    def __init__(
        self,
        runtime: AppRuntime,
        probe: VolumeProbe | None = None,
    ) -> None:
        self.runtime = runtime
        self.probe: VolumeProbe = probe or build_default_volume_probe()

        self._lock = threading.RLock()
        self._execution_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._cancel_event = threading.Event()
        self._wake_event = threading.Event()
        self._job_queue: queue.Queue[_QueuedScan] = queue.Queue()

        self._running = False
        self._workspace_ready = False
        self._switching = False
        self._workspace_epoch = 0
        self._known_volumes: dict[str, RemovableVolume] = {}
        self._auto_handled: dict[str, str] = {}
        self._active_job: SdImportJobState | None = None
        self._last_job: SdImportJobState | None = None

        self._monitor_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._observer: Observer | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def workspace_ready(self) -> bool:
        with self._lock:
            return self._workspace_ready

    def set_workspace_ready(self, ready: bool) -> None:
        with self._lock:
            changed = self._workspace_ready != ready
            self._workspace_ready = ready
        if changed and ready:
            self._wake_event.set()

    def begin_workspace_switch(self) -> None:
        """进入工作区切换门禁：中止活动/排队任务并等待工作线程彻底退出后才允许替换图库组件。"""
        with self._lock:
            self._switching = True
            self._workspace_epoch += 1
            self._cancel_event.set()
            self._auto_handled.clear()
            while True:
                try:
                    queued = self._job_queue.get_nowait()
                except queue.Empty:
                    break
                else:
                    if self._active_job is not None and self._active_job.job_id == queued.job_id:
                        self._active_job.phase = "cancelled"
                        self._active_job.finished_at = _utc_now_iso()
                        self._last_job = self._active_job
                        self._active_job = None
                    self._job_queue.task_done()
        self._job_queue.join()
        self._execution_lock.acquire()

    def end_workspace_switch(self) -> None:
        """退出工作区切换门禁并唤醒监听线程重新评估已插卡。"""
        with self._lock:
            self._switching = False
        if self._execution_lock.locked():
            self._execution_lock.release()
        self._wake_event.set()

    def on_workspace_switched(self) -> None:
        """工作区切换时安全中止活动任务并重置挂载触发状态，确保新图库可独立接入已插卡。"""
        self.begin_workspace_switch()
        self.end_workspace_switch()

    def clear_auto_handled_for_fingerprint(self, card_fingerprint: str) -> None:
        """清除指定设备指纹的已处理记忆（用于取消忽略后恢复自动识别）。"""
        with self._lock:
            to_remove = [k for k, v in self._auto_handled.items() if v == card_fingerprint]
            for k in to_remove:
                self._auto_handled.pop(k, None)

    def notify_config_updated(self) -> None:
        """配置更新后唤醒监听线程重新评估已挂载存储卡。"""
        self._wake_event.set()

    def start(self) -> None:
        if self._running:
            return
        self._stop_event.clear()
        self._cancel_event.clear()

        if platform.system() == "Darwin":
            volumes_dir = getattr(self.probe, "volumes_root", Path("/Volumes"))
            if isinstance(volumes_dir, Path) and volumes_dir.exists():
                try:
                    obs = Observer()
                    obs.schedule(
                        _VolumesMountHandler(self._wake_event.set),
                        str(volumes_dir),
                        recursive=False,
                    )
                    obs.start()
                    self._observer = obs
                except Exception as exc:
                    logger.warning("Failed to start /Volumes watchdog observer: %s", exc)

        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            name="pixelflow-sd-monitor",
            daemon=True,
        )
        self._ensure_worker_started()
        self._monitor_thread.start()
        self._running = True

    def _ensure_worker_started(self) -> None:
        with self._lock:
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                name="pixelflow-sd-worker",
                daemon=True,
            )
            self._worker_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._cancel_event.set()
        self._wake_event.set()
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=3.0)
            self._observer = None
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=3.0)
            self._monitor_thread = None
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=3.0)
            self._worker_thread = None
        self._running = False

    def list_current_volumes(self) -> list[RemovableVolume]:
        """只读查询当前挂载的外部卷，不修改 `_known_volumes` 与插拔事件状态机。"""
        cfg = self.runtime.config.sd_auto_import
        return self.probe.list_volumes(include_non_removable_usb=cfg.include_non_removable_usb)

    def get_status(self) -> dict[str, Any]:
        cfg = self.runtime.config.sd_auto_import
        vols = self.list_current_volumes()
        ignored_fps = {item.card_fingerprint for item in cfg.ignored_devices}
        annotated_vols: list[dict[str, Any]] = []
        for vol in vols:
            reason = evaluate_auto_block_reason(
                vol,
                cfg,
                overlapping=self._is_overlapping_with_library(vol.mount_path),
            )
            item = vol.to_dict()
            item["is_ignored"] = vol.card_fingerprint in ignored_fps
            item["auto_block_reason"] = reason
            item["auto_eligible"] = reason is None
            annotated_vols.append(item)

        with self._lock:
            return {
                "enabled": cfg.enabled,
                "workspace_ready": self._workspace_ready,
                "monitor_running": self._running,
                "platform": platform.system(),
                "permission_settings_uri": (
                    MACOS_REMOVABLE_VOLUMES_URI if platform.system() == "Darwin" else None
                ),
                "config": cfg.model_dump(mode="json"),
                "volumes": annotated_vols,
                "active_job": self._active_job.to_dict() if self._active_job else None,
                "last_job": self._last_job.to_dict() if self._last_job else None,
            }

    def trigger_scan_volume(
        self,
        mount_path: str | None = None,
        *,
        force_rehash: bool = False,
        wait: bool = False,
    ) -> SdImportJobState:
        with self._lock:
            if not self._workspace_ready:
                raise RuntimeError("请先完成账号登录与图库目录绑定后再执行 SD 卡导入")
            if self._active_job is not None and self._active_job.phase in {"scanning", "importing", "culling"}:
                raise RuntimeError("当前已有正在进行的 SD 卡导入任务，请等待完成或先取消")

        vols = self.list_current_volumes()
        cfg = self.runtime.config.sd_auto_import
        target: RemovableVolume | None = None
        if mount_path:
            norm_target = str(Path(mount_path).expanduser().resolve())
            for v in vols:
                if str(v.mount_path.resolve()) == norm_target or str(v.mount_path) == mount_path:
                    target = v
                    break
            if target is None:
                raise FileNotFoundError(f"未找到已挂载的可移动卷: {mount_path}")
        else:
            # 优先匹配含相机目录的卷，否则取首个已挂载卷
            dcim_vols = [v for v in vols if v.has_dcim]
            if cfg.scan_scope == "dcim_only" and dcim_vols:
                target = dcim_vols[0]
            elif vols:
                target = dcim_vols[0] if dcim_vols else vols[0]
            if target is None:
                raise FileNotFoundError("当前未检测到已插入的 SD 卡或可移动存储设备")

        if target.permission_denied:
            job = self._record_permission_denied(target)
            raise PermissionError(job.error_message or "没有访问可移动宗卷的权限")

        job = self._enqueue_volume(target, force_rehash=force_rehash)
        if wait:
            self._wait_job_done(job.job_id)
            with self._lock:
                if self._last_job and self._last_job.job_id == job.job_id:
                    return self._last_job
        return job

    def trigger_scan_directory(
        self,
        directory_path: str,
        *,
        force_rehash: bool = False,
        run_culling: bool = True,
        wait: bool = False,
    ) -> SdImportJobState:
        """手动选定任意本地/外接目录执行只读拷贝、两级去重与 AI 初筛。"""
        with self._lock:
            if self._switching:
                raise RuntimeError("图库工作区正在切换中，请稍后再试")
            if not self._workspace_ready:
                raise RuntimeError("请先完成账号登录与图库目录绑定后再执行目录导入")
            if self._active_job is not None and self._active_job.phase in {"scanning", "importing", "culling"}:
                raise RuntimeError("当前已有正在进行的 SD 卡或目录导入任务，请等待完成或先取消")

        raw = (directory_path or "").strip()
        if not raw:
            raise ValueError("请输入或选择有效目录路径")
        target_dir = Path(raw).expanduser().resolve()
        if not target_dir.exists():
            raise FileNotFoundError(f"目录不存在: {target_dir}")
        if not target_dir.is_dir():
            raise NotADirectoryError(f"所选路径不是文件夹: {target_dir}")
        if self._is_overlapping_with_library(target_dir):
            raise ValueError("所选目录与图库根目录存在包含关系，已禁止自导入")

        # 第一层目录可读性预检，确保 macOS/系统无权限时即时返回 403
        next(target_dir.iterdir(), None)

        digest = hashlib.sha256(str(target_dir).encode("utf-8")).hexdigest()[:16]
        virtual_vol = RemovableVolume(
            mount_path=target_dir,
            label=target_dir.name or str(target_dir),
            card_fingerprint=f"dir:{digest}",
            bus_type="Folder",
            has_dcim=True,
        )
        job = self._enqueue_volume(
            virtual_vol,
            force_rehash=force_rehash,
            run_culling=run_culling,
            mark_auto_handled=False,
        )
        if wait:
            self._wait_job_done(job.job_id)
            with self._lock:
                if self._last_job and self._last_job.job_id == job.job_id:
                    return self._last_job
        return job

    def cancel_active_job(self, *, wait: bool = False, timeout: float = 3.0) -> bool:
        with self._lock:
            active = self._active_job
            if active is None or active.phase not in {"scanning", "importing", "culling"}:
                return False
            job_id = active.job_id
            self._cancel_event.set()
        if wait:
            self._wait_job_done(job_id, timeout=timeout)
        return True

    def _wait_job_done(self, job_id: str, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                active = self._active_job
                if active is None or active.job_id != job_id:
                    return
                if active.phase in {"completed", "cancelled", "error"}:
                    return
            time.sleep(0.03)

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        try:
            self.runtime.event_bus.publish(event_type, payload)
        except Exception as exc:  # pragma: no cover
            logger.debug("SD event emit failed (%s): %s", event_type, exc)

    def _record_permission_denied(self, volume: RemovableVolume) -> SdImportJobState:
        job = SdImportJobState(
            job_id=uuid.uuid4().hex[:12],
            card_fingerprint=volume.card_fingerprint,
            mount_path=str(volume.mount_path),
            label=volume.label,
            phase="error",
            error_code="permission_denied",
            error_message=(
                f"系统拒绝访问存储卷「{volume.label}」，请在 macOS 系统设置 -> 隐私与安全性 -> 文件与文件夹/可移动宗卷中授权后重试"
            ),
            started_at=_utc_now_iso(),
            finished_at=_utc_now_iso(),
        )
        with self._lock:
            self._last_job = job
        self._emit("sd.import_failed", job.to_dict())
        return job

    def _enqueue_volume(
        self,
        volume: RemovableVolume,
        *,
        force_rehash: bool = False,
        run_culling: bool | None = None,
        mark_auto_handled: bool = True,
    ) -> SdImportJobState:
        job_id = uuid.uuid4().hex[:12]
        job = SdImportJobState(
            job_id=job_id,
            card_fingerprint=volume.card_fingerprint,
            mount_path=str(volume.mount_path),
            label=volume.label,
            phase="scanning",
            started_at=_utc_now_iso(),
        )
        with self._lock:
            if self._switching:
                raise RuntimeError("图库工作区正在切换中，请稍后再试")
            if not self._workspace_ready:
                raise RuntimeError("请先完成账号登录与图库目录绑定后再执行 SD 卡导入")
            if self._active_job is not None and self._active_job.phase in {"scanning", "importing", "culling"}:
                raise RuntimeError("当前已有正在进行的 SD 卡导入任务，请等待完成或先取消")
            self._cancel_event.clear()
            self._active_job = job
            if mark_auto_handled:
                self._auto_handled[str(volume.mount_path)] = volume.card_fingerprint
            epoch = self._workspace_epoch
            self._ensure_worker_started()
            self._job_queue.put(
                _QueuedScan(
                    volume=volume,
                    force_rehash=force_rehash,
                    job_id=job_id,
                    workspace_epoch=epoch,
                    run_culling_override=run_culling,
                )
            )
        self._emit("sd.import_progress", job.to_dict())
        return job

    def poll_once(self) -> None:
        """执行一次挂载卷对比、拔卡清理与自动导入判定（可供单元测试直接同步驱动）。"""
        with self._lock:
            if self._switching:
                return
        cfg = self.runtime.config.sd_auto_import
        vols = self.probe.list_volumes(include_non_removable_usb=cfg.include_non_removable_usb)
        current_map = {str(v.mount_path): v for v in vols}

        removed: list[RemovableVolume] = []
        newly_detected: list[RemovableVolume] = []

        with self._lock:
            if self._switching:
                return
            for prev_path, prev_vol in list(self._known_volumes.items()):
                if prev_path not in current_map:
                    removed.append(prev_vol)
                    self._known_volumes.pop(prev_path, None)
                    self._auto_handled.pop(prev_path, None)

            for path_key, vol in current_map.items():
                prev_vol = self._known_volumes.get(path_key)
                if prev_vol is None or prev_vol.card_fingerprint != vol.card_fingerprint:
                    self._auto_handled.pop(path_key, None)
                    newly_detected.append(vol)
                self._known_volumes[path_key] = vol

            workspace_ready = self._workspace_ready

        for rem in removed:
            self._emit(
                "sd.volume_removed",
                {"card_fingerprint": rem.card_fingerprint, "mount_path": str(rem.mount_path)},
            )

        for vol in newly_detected:
            reason: str | None = None
            if not workspace_ready:
                reason = "workspace_not_ready"
            elif not cfg.enabled:
                reason = "auto_import_disabled"
            else:
                reason = evaluate_auto_block_reason(
                    vol,
                    cfg,
                    overlapping=self._is_overlapping_with_library(vol.mount_path),
                )

            will_auto_start = reason is None
            self._emit(
                "sd.volume_detected",
                {
                    "volume": vol.to_dict(),
                    "auto_started": will_auto_start,
                    **({"reason": reason} if reason else {}),
                },
            )

        if not workspace_ready or not cfg.enabled:
            return

        # 对新插入（或刚满足就绪条件但尚未处理）的卷触发自动流水线
        for path_key, vol in current_map.items():
            with self._lock:
                if self._switching or not self._workspace_ready:
                    return
                if path_key in self._auto_handled:
                    continue
                busy = self._active_job is not None and self._active_job.phase in {
                    "scanning",
                    "importing",
                    "culling",
                }
            if busy:
                continue

            block_reason = evaluate_auto_block_reason(
                vol,
                cfg,
                overlapping=self._is_overlapping_with_library(vol.mount_path),
            )
            if block_reason == "permission_denied":
                with self._lock:
                    self._auto_handled[path_key] = vol.card_fingerprint
                self._record_permission_denied(vol)
                continue

            if block_reason == "self_overlap":
                with self._lock:
                    self._auto_handled[path_key] = vol.card_fingerprint
                self._record_overlap_error(vol)
                continue

            if block_reason is not None:
                # ignored_device / non_camera_fs / suspected_ssd / no_dcim 均静默跳过自动导入
                continue

            try:
                self._enqueue_volume(vol, force_rehash=False)
            except RuntimeError:
                # 并发触发或工作区切换时已有活动任务，本轮安全跳过
                continue

    def _record_overlap_error(self, volume: RemovableVolume) -> SdImportJobState:
        job = SdImportJobState(
            job_id=uuid.uuid4().hex[:12],
            card_fingerprint=volume.card_fingerprint,
            mount_path=str(volume.mount_path),
            label=volume.label,
            phase="error",
            error_code="self_overlap",
            error_message="当前图库根目录与存储卡路径存在包含关系，已禁止自动扫描以防循环导入",
            started_at=_utc_now_iso(),
            finished_at=_utc_now_iso(),
        )
        with self._lock:
            self._last_job = job
        self._emit("sd.import_failed", job.to_dict())
        return job

    def _is_overlapping_with_library(self, mount_path: Path) -> bool:
        try:
            m = mount_path.resolve()
            lib = self.runtime.paths.root.resolve()
        except OSError:
            return False
        return m == lib or m in lib.parents or lib in m.parents

    def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:  # pragma: no cover
                logger.exception("SD monitor poll failed: %s", exc)
            interval = float(self.runtime.config.sd_auto_import.poll_interval_seconds)
            self._wake_event.wait(timeout=max(0.5, interval))
            self._wake_event.clear()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                task = self._job_queue.get(timeout=0.3)
            except queue.Empty:
                continue
            try:
                with self._execution_lock:
                    with self._lock:
                        stale = self._switching or task.workspace_epoch != self._workspace_epoch
                        if stale and self._active_job and self._active_job.job_id == task.job_id:
                            self._active_job.phase = "cancelled"
                            self._active_job.finished_at = _utc_now_iso()
                            self._last_job = self._active_job
                            self._active_job = None
                    if not stale:
                        self._execute_scan_job(task)
            except Exception as exc:  # pragma: no cover
                logger.exception("SD import job failed unexpectedly: %s", exc)
            finally:
                self._job_queue.task_done()

    def _collect_media_files(self, mount_path: Path) -> list[Path]:
        files: list[Path] = []
        for root_str, dirnames, filenames in os.walk(mount_path, topdown=True):
            # 过滤系统/隐藏目录，不进入 .Trashes / .Spotlight-V100 / System Volume Information 等
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not d.startswith(".") and d.lower() not in _IGNORED_DIR_NAMES
            )
            root_path = Path(root_str)
            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                candidate = root_path / fname
                if is_supported_image(candidate):
                    files.append(candidate)
        return files

    def _execute_scan_job(self, task: _QueuedScan) -> None:
        vol = task.volume
        with self._lock:
            job = self._active_job
            if job is None or job.job_id != task.job_id:
                job = SdImportJobState(
                    job_id=task.job_id,
                    card_fingerprint=vol.card_fingerprint,
                    mount_path=str(vol.mount_path),
                    label=vol.label,
                    phase="scanning",
                    started_at=_utc_now_iso(),
                )
                self._active_job = job

        if self._is_overlapping_with_library(vol.mount_path):
            job.phase = "error"
            job.error_code = "self_overlap"
            job.error_message = "当前图库根目录与存储卡路径存在包含关系，已禁止自导入"
            job.finished_at = _utc_now_iso()
            self._finish_job(job, event_type="sd.import_failed")
            return

        try:
            candidates = self._collect_media_files(vol.mount_path)
        except PermissionError as exc:
            job.phase = "error"
            job.error_code = "permission_denied"
            job.error_message = f"系统拒绝读取存储卡目录 ({exc})"
            job.finished_at = _utc_now_iso()
            self._finish_job(job, event_type="sd.import_failed")
            return
        except OSError as exc:
            job.phase = "error"
            job.error_code = "device_removed"
            job.error_message = f"读取存储卡目录失败，设备可能已拔出 ({exc})"
            job.finished_at = _utc_now_iso()
            self._finish_job(job, event_type="sd.import_failed")
            return

        job.total_files = len(candidates)
        job.phase = "importing"
        self._emit("sd.import_progress", job.to_dict())

        last_emit_at = time.monotonic()
        device_removed = False
        perm_denied = False
        last_error_msg: str | None = None

        for idx, file_path in enumerate(candidates, start=1):
            if self._stop_event.is_set() or self._cancel_event.is_set():
                job.phase = "cancelled"
                break

            try:
                rel_path = file_path.relative_to(vol.mount_path).as_posix()
            except ValueError:
                rel_path = file_path.name
            job.current_file = rel_path

            try:
                st = file_path.stat()
                if not task.force_rehash:
                    rec = self.runtime.db.get_sd_record(vol.card_fingerprint, rel_path)
                    if (
                        rec is not None
                        and int(rec["file_size"]) == st.st_size
                        and int(rec["mtime_ns"]) == st.st_mtime_ns
                    ):
                        existing = self.runtime.db.get_photo(rec["photo_id"])
                        if existing is not None:
                            try:
                                orig_abs = self.runtime.paths.resolve_rel(existing["original_path"])
                                if orig_abs.exists():
                                    job.duplicate_count += 1
                                    job.processed_files = idx
                                    now_t = time.monotonic()
                                    if idx % 2 == 0 or (now_t - last_emit_at) >= 0.3 or idx == len(candidates):
                                        self._emit("sd.import_progress", job.to_dict())
                                        last_emit_at = now_t
                                    continue
                            except ValueError:
                                pass

                res = self.runtime.pipeline.ingest_file(file_path, copy_instead_of_move=True)
                status = res.get("status")
                if status == "ingested":
                    photo = res.get("photo") or {}
                    if photo.get("id"):
                        self.runtime.db.upsert_sd_record(
                            vol.card_fingerprint,
                            rel_path,
                            st.st_size,
                            st.st_mtime_ns,
                            str(photo["id"]),
                        )
                    job.ingested_count += 1
                elif status == "duplicate":
                    photo = res.get("photo") or {}
                    if photo.get("id"):
                        self.runtime.db.upsert_sd_record(
                            vol.card_fingerprint,
                            rel_path,
                            st.st_size,
                            st.st_mtime_ns,
                            str(photo["id"]),
                        )
                    job.duplicate_count += 1
                else:
                    job.skipped_count += 1

            except PermissionError as exc:
                perm_denied = True
                last_error_msg = str(exc)
                job.failed_count += 1
                job.processed_files = idx
                break
            except (FileNotFoundError, OSError) as exc:
                job.failed_count += 1
                last_error_msg = str(exc)
                if not vol.mount_path.exists():
                    device_removed = True
                    job.processed_files = idx
                    break
                logger.warning("SD file access error %s: %s", file_path, exc)
            except Exception as exc:
                job.failed_count += 1
                logger.warning("Failed to ingest SD photo %s: %s", file_path, exc)

            job.processed_files = idx
            now_t = time.monotonic()
            if idx % 2 == 0 or (now_t - last_emit_at) >= 0.3 or idx == len(candidates):
                self._emit("sd.import_progress", job.to_dict())
                last_emit_at = now_t

        # 若已完整入库至少 1 张且开启初筛，即使中途取消或拔卡也对已入库子集执行连拍聚类
        cfg = self.runtime.config.sd_auto_import
        should_cull = (
            cfg.auto_culling_after_import
            if task.run_culling_override is None
            else task.run_culling_override
        )
        if job.ingested_count > 0 and should_cull and not perm_denied:
            prev_phase = job.phase
            job.phase = "culling"
            job.current_file = "AI 初筛与连拍聚类..."
            self._emit("sd.import_progress", job.to_dict())
            try:
                culling_summary = run_culling_pipeline(
                    self.runtime,
                    recompute_quality=False,
                )
                job.culling_summary = culling_summary
            except Exception as exc:
                logger.warning("Post-SD-import culling failed: %s", exc)
            if prev_phase == "cancelled":
                job.phase = "cancelled"

        job.current_file = ""
        job.finished_at = _utc_now_iso()

        if perm_denied:
            job.phase = "error"
            job.error_code = "permission_denied"
            job.error_message = f"读取存储卡权限不足 ({last_error_msg or 'PermissionError'})"
            self._finish_job(job, event_type="sd.import_failed")
        elif device_removed:
            job.phase = "error"
            job.error_code = "device_removed"
            job.error_message = (
                f"导入过程中存储卡已拔出，已保留完整入库的 {job.ingested_count} 张照片"
            )
            self._finish_job(job, event_type="sd.import_failed")
        elif job.phase == "cancelled":
            self._finish_job(job, event_type="sd.import_completed")
        else:
            job.phase = "completed"
            self._finish_job(job, event_type="sd.import_completed")

    def _finish_job(self, job: SdImportJobState, *, event_type: str) -> None:
        with self._lock:
            self._last_job = job
            if self._active_job and self._active_job.job_id == job.job_id:
                self._active_job = None
        self._emit(event_type, job.to_dict())
