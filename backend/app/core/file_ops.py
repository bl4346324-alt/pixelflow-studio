"""文件只读哈希与原子物理移动工具，保障原图永不损坏或覆盖。"""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
from pathlib import Path


def compute_file_md5(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """分块只读计算文件 MD5 哈希，适用于百兆级相机 RAW 文件。"""
    digest = hashlib.md5()
    with file_path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_non_conflicting_path(dst_dir: Path, filename: str, current_src: Path | None = None) -> Path:
    """若目标目录已存在同名文件，则追加 `_1`、`_2` 等后缀防止静默覆盖。"""
    candidate = dst_dir / filename
    if current_src is not None and candidate.resolve() == current_src.resolve():
        return candidate
    if not candidate.exists():
        return candidate

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    idx = 1
    while True:
        alt = dst_dir / f"{stem}_{idx}{suffix}"
        if current_src is not None and alt.resolve() == current_src.resolve():
            return alt
        if not alt.exists():
            return alt
        idx += 1


def atomic_move_file(src: Path, dst_dir: Path, filename: str | None = None) -> Path:
    """
    将文件原子移动至目标目录（仅移动文件位置，绝不修改原图内容）。

    - 同分区优先使用 `os.replace`。
    - 跨磁盘分区（EXDEV）先流式拷贝至同目录临时文件、落盘 `fsync`、原子替换后再删除源文件。
    """
    src_resolved = src.resolve()
    if not src_resolved.is_file():
        raise FileNotFoundError(f"Source file does not exist: {src}")

    dst_dir.mkdir(parents=True, exist_ok=True)
    target_name = filename or src_resolved.name
    dst = resolve_non_conflicting_path(dst_dir, target_name, current_src=src_resolved)

    if dst.resolve() == src_resolved:
        return dst

    try:
        os.replace(src_resolved, dst)
        return dst
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise

    tmp_dst = dst_dir / f".{dst.name}.pixelflow.tmp"
    try:
        shutil.copy2(src_resolved, tmp_dst)
        with tmp_dst.open("rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp_dst, dst)
        src_resolved.unlink()
        return dst
    except Exception:
        if tmp_dst.exists():
            tmp_dst.unlink(missing_ok=True)
        raise
