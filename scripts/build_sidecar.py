"""Python 后端 Sidecar 打包脚本：将 FastAPI 后端打包为 Tauri 所需的目标三元组独立可执行文件。"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
BINARIES_DIR = ROOT / "frontend" / "src-tauri" / "binaries"


def get_host_target_triple() -> str:
    sys_name = platform.system()
    machine = platform.machine().lower()
    if sys_name == "Darwin":
        arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"{arch}-apple-darwin"
    if sys_name == "Windows":
        arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"{arch}-pc-windows-msvc"
    arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
    return f"{arch}-unknown-linux-gnu"


def main() -> int:
    venv_py = BACKEND_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    py_bin = str(venv_py if venv_py.is_file() else Path(sys.executable))

    try:
        subprocess.run([py_bin, "-m", "PyInstaller", "--version"], check=True, capture_output=True)
    except Exception:
        print("PyInstaller is not installed in backend/.venv. Install via: uv pip install pyinstaller", file=sys.stderr)
        return 1

    triple = get_host_target_triple()
    ext = ".exe" if platform.system() == "Windows" else ""
    out_name = f"pixelflow-backend-{triple}{ext}"

    entry = BACKEND_DIR / "app" / "sidecar_entry.py"
    if not entry.exists():
        entry.write_text(
            "import uvicorn\nfrom app.main import app\n\nif __name__ == '__main__':\n"
            "    uvicorn.run(app, host='127.0.0.1', port=8000, log_level='info')\n",
            encoding="utf-8",
        )

    dist_dir = BACKEND_DIR / "dist"
    cmd = [
        py_bin,
        "-m",
        "PyInstaller",
        "--onefile",
        "--name",
        "pixelflow-backend",
        "--paths",
        str(BACKEND_DIR),
        "--add-data",
        f"{BACKEND_DIR / 'assets'}{os.pathsep}assets",
        str(entry),
    ]
    subprocess.run(cmd, cwd=str(BACKEND_DIR), check=True)

    built = dist_dir / f"pixelflow-backend{ext}"
    BINARIES_DIR.mkdir(parents=True, exist_ok=True)
    target = BINARIES_DIR / out_name
    shutil.copy2(built, target)
    print(f"Sidecar built: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
