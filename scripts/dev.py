"""本地开发联调单命令入口：并发拉起 Python FastAPI 后端与前端开发服务（或 Tauri 桌面容器）。"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"


def resolve_python() -> str:
    venv_py = BACKEND_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if venv_py.is_file():
        return str(venv_py)
    return sys.executable


def wait_for_backend(url: str, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Start PixelFlow Studio backend + frontend dev environment")
    parser.add_argument("--library-root", default="", help="Override PIXELFLOW_LIBRARY_ROOT")
    parser.add_argument("--port", type=int, default=8000, help="Backend FastAPI port")
    parser.add_argument("--tauri", action="store_true", help="Launch Tauri desktop shell (requires Rust cargo)")
    args = parser.parse_args()

    py_bin = resolve_python()
    pnpm_bin = shutil.which("pnpm") or shutil.which("npm")
    if not pnpm_bin:
        print("Error: pnpm or npm not found in PATH.", file=sys.stderr)
        return 1

    backend_env = os.environ.copy()
    backend_env["PYTHONPATH"] = str(BACKEND_DIR)
    if args.library_root:
        backend_env["PIXELFLOW_LIBRARY_ROOT"] = str(Path(args.library_root).expanduser().resolve())

    print(f"[dev] Starting FastAPI backend on http://127.0.0.1:{args.port} ...")
    backend_proc = subprocess.Popen(
        [
            py_bin,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
            "--reload",
        ],
        cwd=str(BACKEND_DIR),
        env=backend_env,
        start_new_session=(os.name != "nt"),
    )

    frontend_proc: subprocess.Popen[bytes] | None = None

    def _stop_proc(proc: subprocess.Popen | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name != "nt":
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            else:
                proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                if os.name != "nt":
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                else:
                    proc.kill()
            except Exception:
                pass

    def cleanup(*_args: object) -> None:
        _stop_proc(frontend_proc)
        _stop_proc(backend_proc)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    try:
        if not wait_for_backend(f"http://127.0.0.1:{args.port}/api/health", timeout=25.0):
            print("[dev] Backend failed to start within 25s.", file=sys.stderr)
            cleanup()
            return 1

        use_tauri = args.tauri and shutil.which("cargo") is not None
        if args.tauri and not use_tauri:
            print("[dev] Warning: Rust `cargo` not found, falling back to browser Vite mode.")

        frontend_env = os.environ.copy()
        frontend_env["VITE_BACKEND_URL"] = f"http://127.0.0.1:{args.port}"
        cmd = [pnpm_bin, "tauri", "dev"] if use_tauri else [pnpm_bin, "dev"]
        print(f"[dev] Starting frontend ({' '.join(cmd)}) -> http://127.0.0.1:1420")
        frontend_proc = subprocess.Popen(
            cmd,
            cwd=str(FRONTEND_DIR),
            env=frontend_env,
            start_new_session=(os.name != "nt"),
        )

        while True:
            if backend_proc.poll() is not None or frontend_proc.poll() is not None:
                break
            time.sleep(0.5)
    finally:
        cleanup()

    return 0


if __name__ == "__main__":
    sys.exit(main())
