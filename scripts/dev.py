"""本地开发联调单命令入口：并发拉起 Python FastAPI 后端与前端开发服务（或 Tauri 桌面容器）。"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"


def detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def resolve_python() -> str:
    venv_py = BACKEND_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if venv_py.is_file():
        return str(venv_py)
    return sys.executable


def wait_for_backend(
    url: str,
    timeout: float = 20.0,
    proc: subprocess.Popen[bytes] | None = None,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _build_frontend_cmd(use_tauri: bool, *, expose_lan: bool = False) -> list[str] | None:
    """Resolve frontend dev command safely across Windows/macOS/Linux (handles npm fallback & pnpm script-shell=cmd.exe)."""
    npm_bin = shutil.which("npm")
    pnpm_bin = shutil.which("pnpm")
    if not pnpm_bin and not npm_bin:
        return None

    if use_tauri:
        if pnpm_bin:
            return [pnpm_bin, "exec", "tauri", "dev"]
        return [npm_bin, "exec", "--", "tauri", "dev"]  # type: ignore[list-item]

    vite_host_args = ["--host", "0.0.0.0"] if expose_lan else []
    # On Windows, `pnpm dev` hangs inside an interactive cmd.exe prompt when user `.npmrc` sets `script-shell=cmd.exe`.
    if os.name == "nt" and npm_bin:
        return [npm_bin, "run", "dev", "--", *vite_host_args] if vite_host_args else [npm_bin, "run", "dev"]
    if pnpm_bin:
        return [pnpm_bin, "exec", "vite", "--port", "1420", "--strictPort", *vite_host_args]
    return [npm_bin, "run", "dev", "--", *vite_host_args] if vite_host_args else [npm_bin, "run", "dev"]  # type: ignore[list-item]


def main() -> int:
    parser = argparse.ArgumentParser(description="Start PixelFlow Studio backend + frontend dev environment")
    parser.add_argument("--library-root", default="", help="Override PIXELFLOW_LIBRARY_ROOT")
    parser.add_argument("--port", type=int, default=8000, help="Backend FastAPI port")
    parser.add_argument("--tauri", action="store_true", help="Launch Tauri desktop shell (requires Rust cargo)")
    parser.add_argument("--lan", action="store_true", help="Bind 0.0.0.0 for Android/iOS LAN connection")
    args = parser.parse_args()

    py_bin = resolve_python()
    use_tauri = args.tauri and shutil.which("cargo") is not None
    if args.tauri and not use_tauri:
        print("[dev] Warning: Rust `cargo` not found, falling back to browser Vite mode.")

    frontend_cmd = _build_frontend_cmd(use_tauri, expose_lan=args.lan)
    if not frontend_cmd:
        print("Error: pnpm or npm not found in PATH.", file=sys.stderr)
        return 1

    bind_host = "0.0.0.0" if args.lan else "127.0.0.1"
    backend_env = os.environ.copy()
    backend_env["PYTHONPATH"] = str(BACKEND_DIR)
    if args.library_root:
        backend_env["PIXELFLOW_LIBRARY_ROOT"] = str(Path(args.library_root).expanduser().resolve())

    print(f"[dev] Starting FastAPI backend on http://{bind_host}:{args.port} ...")
    if args.lan:
        lan_ip = detect_lan_ip()
        print(f"[dev] LAN mobile access ready -> API/Web UI: http://{lan_ip}:{args.port}")
    backend_proc = subprocess.Popen(
        [
            py_bin,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            bind_host,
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
        if not wait_for_backend(
            f"http://127.0.0.1:{args.port}/api/health",
            timeout=25.0,
            proc=backend_proc,
        ):
            if backend_proc.poll() is not None:
                print(
                    f"[dev] 后端未能启动（端口 {args.port} 可能已被正在运行的 PixelFlow Studio 占用了，请先退出桌面端或关闭占用的进程）。",
                    file=sys.stderr,
                )
            else:
                print("[dev] Backend failed to start within 25s.", file=sys.stderr)
            cleanup()
            return 1

        frontend_env = os.environ.copy()
        frontend_env["VITE_BACKEND_URL"] = f"http://127.0.0.1:{args.port}"
        print(f"[dev] Starting frontend ({' '.join(frontend_cmd)}) -> http://127.0.0.1:1420")
        frontend_proc = subprocess.Popen(
            frontend_cmd,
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
