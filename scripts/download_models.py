"""离线 ONNX 模型权重下载脚本：拉取 YuNet 人脸模型与 SigLIP2 多语言视觉/文本模型（支持断点续传与 HF Hub）。"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import httpx
from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "backend" / "assets" / "models"

SIGLIP_REPO = "onnx-community/siglip2-base-patch16-224-ONNX"
SIGLIP_FILES: list[tuple[str, str]] = [
    ("onnx/vision_model_int8.onnx", "vision_model_int8.onnx"),
    ("onnx/text_model_int8.onnx", "text_model_int8.onnx"),
    ("tokenizer.json", "tokenizer.json"),
    ("tokenizer_config.json", "tokenizer_config.json"),
    ("preprocessor_config.json", "preprocessor_config.json"),
]
OCEC_FILENAME = "ocec_c.onnx"
OCEC_URL = "https://github.com/PINTO0309/OCEC/releases/download/onnx/ocec_c.onnx"


def download_yunet() -> None:
    dst = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
    if dst.is_file() and dst.stat().st_size > 100_000:
        print(f"[skip] {dst.relative_to(ROOT)} ({dst.stat().st_size / 1024:.1f} KB)")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    url = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
    tmp = dst.with_suffix(".onnx.tmp")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_bytes(65536):
                fh.write(chunk)
    tmp.replace(dst)
    print(f"[done] {dst.relative_to(ROOT)}")


def download_siglip2() -> None:
    siglip_dir = MODELS_DIR / "siglip2-base"
    siglip_dir.mkdir(parents=True, exist_ok=True)
    for repo_file, local_name in SIGLIP_FILES:
        dst = siglip_dir / local_name
        if dst.is_file() and dst.stat().st_size > 100:
            print(f"[skip] {dst.relative_to(ROOT)} ({dst.stat().st_size / 1024 / 1024:.2f} MB)")
            continue
        print(f"[download] {SIGLIP_REPO}/{repo_file} -> {dst.relative_to(ROOT)}")
        cached_path = Path(hf_hub_download(repo_id=SIGLIP_REPO, filename=repo_file))
        tmp = dst.with_suffix(dst.suffix + ".tmp")
        shutil.copy2(cached_path, tmp)
        tmp.replace(dst)
        print(f"[done] {dst.relative_to(ROOT)} ({dst.stat().st_size / 1024 / 1024:.2f} MB)")


def download_eye_state() -> None:
    dst = MODELS_DIR / OCEC_FILENAME
    if dst.is_file() and dst.stat().st_size > 100_000:
        print(f"[skip] {dst.relative_to(ROOT)} ({dst.stat().st_size / 1024:.1f} KB)")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".onnx.tmp")
    print(f"[download] {OCEC_URL} -> {dst.relative_to(ROOT)}")
    with httpx.stream("GET", OCEC_URL, follow_redirects=True, timeout=120) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_bytes(65536):
                fh.write(chunk)
    tmp.replace(dst)
    print(f"[done] {dst.relative_to(ROOT)} ({dst.stat().st_size / 1024:.1f} KB)")


def main() -> int:
    download_yunet()
    download_siglip2()
    download_eye_state()
    print("All offline models ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
