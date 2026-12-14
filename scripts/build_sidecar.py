"""Python 后端 Sidecar 打包脚本：将 FastAPI + AI 模型 + RAW/HEIF/3D LUT 打包为 Tauri 所需的目标三元组二进制。"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIST_DIR = ROOT / "frontend" / "dist"
BINARIES_DIR = ROOT / "frontend" / "src-tauri" / "binaries"
SIDECAR_DIR = ROOT / "frontend" / "src-tauri" / "sidecar"

# PyInstaller 显式隐藏导入与原生动态库收集清单（覆盖 uvicorn、ONNX Runtime、LibRaw、HEIF、Watchdog）
HIDDEN_IMPORTS: tuple[str, ...] = (
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    "anyio._backends._asyncio",
    "h11",
    "httptools",
    "httpx",
    "httpcore",
    "yaml",
    "exifread",
    "multipart",
    "python_multipart",
    "jwt",
    "jwt.algorithms",
)

COLLECT_SUBMODULES: tuple[str, ...] = (
    "app",
    "cv2",
    "watchdog",
)

COLLECT_ALL_PACKAGES: tuple[str, ...] = (
    "rawpy",
    "pillow_heif",
    "onnxruntime",
    "tokenizers",
    "cryptography",
)


def get_host_target_triple(system_name: str | None = None, machine_name: str | None = None) -> str:
    sys_name = system_name or platform.system()
    machine = (machine_name or platform.machine()).lower()
    if sys_name == "Darwin":
        arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"{arch}-apple-darwin"
    if sys_name == "Windows":
        arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"{arch}-pc-windows-msvc"
    arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
    return f"{arch}-unknown-linux-gnu"


def resolve_python() -> str:
    venv_py = BACKEND_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv_py if venv_py.is_file() else Path(sys.executable))


def build_pyinstaller_cmd(
    py_bin: str,
    *,
    bundle_frontend: bool = False,
    onefile: bool = False,
    data_sep: str = os.pathsep,
) -> list[str]:
    entry = BACKEND_DIR / "app" / "sidecar_entry.py"
    cmd = [
        py_bin,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile" if onefile else "--onedir",
        "--noupx",
        "--name",
        "pixelflow-backend",
        "--paths",
        str(BACKEND_DIR),
        "--add-data",
        f"{BACKEND_DIR / 'assets'}{data_sep}assets",
    ]
    if bundle_frontend and (FRONTEND_DIST_DIR / "index.html").is_file():
        cmd.extend(["--add-data", f"{FRONTEND_DIST_DIR}{data_sep}frontend_dist"])

    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    for pkg in COLLECT_SUBMODULES:
        cmd.extend(["--collect-submodules", pkg])
    for pkg in COLLECT_ALL_PACKAGES:
        cmd.extend(["--collect-all", pkg])

    cmd.append(str(entry))
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build PixelFlow Studio Python Sidecar binary via PyInstaller")
    parser.add_argument("--bundle-frontend", action="store_true", help="Also bundle built frontend/dist for LAN SPA access")
    parser.add_argument("--onefile", action="store_true", help="Build legacy single-file executable (slower startup)")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved PyInstaller command without executing")
    args = parser.parse_args(argv)

    py_bin = resolve_python()
    triple = get_host_target_triple()
    ext = ".exe" if platform.system() == "Windows" else ""
    out_name = f"pixelflow-backend-{triple}{ext}"
    cmd = build_pyinstaller_cmd(py_bin, bundle_frontend=args.bundle_frontend, onefile=args.onefile)

    if args.dry_run:
        target_desc = str(BINARIES_DIR / out_name) if args.onefile else str(SIDECAR_DIR)
        print(f"Target sidecar: {target_desc}")
        print("Command:", " ".join(cmd))
        return 0

    try:
        subprocess.run([py_bin, "-m", "PyInstaller", "--version"], check=True, capture_output=True)
    except Exception:
        print("PyInstaller is not installed in backend/.venv. Install via: uv pip install pyinstaller", file=sys.stderr)
        return 1

    subprocess.run(cmd, cwd=str(BACKEND_DIR), check=True)

    if args.onefile:
        built = BACKEND_DIR / "dist" / f"pixelflow-backend{ext}"
        BINARIES_DIR.mkdir(parents=True, exist_ok=True)
        target = BINARIES_DIR / out_name
        shutil.copy2(built, target)
        if platform.system() == "Darwin" and shutil.which("codesign"):
            subprocess.run(["codesign", "--force", "--sign", "-", str(target)], check=True)
        print(f"Sidecar built (onefile): {target}")
        return 0

    built_dir = BACKEND_DIR / "dist" / "pixelflow-backend"
    if SIDECAR_DIR.exists():
        shutil.rmtree(SIDECAR_DIR)
    shutil.copytree(built_dir, SIDECAR_DIR, symlinks=True)
    (SIDECAR_DIR / ".gitkeep").touch()
    target_exe = SIDECAR_DIR / f"pixelflow-backend{ext}"
    if platform.system() == "Darwin" and shutil.which("codesign"):
        subprocess.run(["codesign", "--force", "--sign", "-", str(target_exe)], check=True)
    print(f"Sidecar built (onedir): {SIDECAR_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
