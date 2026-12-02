"""跨平台打包统一调度脚本：支持环境检查、macOS/Windows 桌面端打包与 Android APK 构建准备。"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"
ANDROID_GEN_DIR = FRONTEND_DIR / "src-tauri" / "gen" / "android"
ANDROID_MANIFEST = ANDROID_GEN_DIR / "app" / "src" / "main" / "AndroidManifest.xml"


def _resolve_python() -> str:
    venv_py = BACKEND_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv_py if venv_py.is_file() else Path(sys.executable))


def _resolve_pnpm_or_npm() -> list[str]:
    pnpm = shutil.which("pnpm")
    if pnpm:
        return [pnpm, "exec"]
    npm = shutil.which("npm")
    if npm:
        return [npm, "exec", "--"]
    raise RuntimeError("Neither pnpm nor npm found in PATH.")


def patch_android_manifest(manifest_path: Path = ANDROID_MANIFEST) -> bool:
    """为 Tauri 生成的 AndroidManifest.xml 开启明文局域网 HTTP 访问权限，使手机可直连电脑端 http://192.168.x.x:8000。"""
    if not manifest_path.is_file():
        return False
    content = manifest_path.read_text(encoding="utf-8")
    if "usesCleartextTraffic" in content:
        return False
    updated, count = re.subn(
        r"(<application\b[^>]*)(>)",
        r'\1\n        android:usesCleartextTraffic="true"\2',
        content,
        count=1,
    )
    if count == 0:
        return False
    manifest_path.write_text(updated, encoding="utf-8")
    return True


def _detect_android_sdk() -> Path | None:
    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_key)
        if val and Path(val).expanduser().is_dir():
            return Path(val).expanduser().resolve()
    candidates = [
        Path.home() / "Library" / "Android" / "sdk",
        Path.home() / "Android" / "Sdk",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" if os.environ.get("LOCALAPPDATA") else None,
    ]
    for cand in candidates:
        if cand and cand.is_dir():
            return cand
    return None


def inspect_environment() -> dict[str, object]:
    py_bin = _resolve_python()
    has_pyinstaller = (
        subprocess.run([py_bin, "-m", "PyInstaller", "--version"], capture_output=True).returncode == 0
    )
    has_cargo = shutil.which("cargo") is not None
    has_rustc = shutil.which("rustc") is not None
    has_java = shutil.which("java") is not None
    android_sdk = _detect_android_sdk()
    ndk_home = os.environ.get("NDK_HOME") or ""
    if not ndk_home and android_sdk and (android_sdk / "ndk").is_dir():
        versions = sorted((android_sdk / "ndk").iterdir())
        if versions:
            ndk_home = str(versions[-1])

    rust_targets: list[str] = []
    if shutil.which("rustup"):
        res = subprocess.run(["rustup", "target", "list", "--installed"], capture_output=True, text=True)
        if res.returncode == 0:
            rust_targets = [line.strip() for line in res.stdout.splitlines() if line.strip()]

    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": py_bin,
        "pyinstaller_ready": has_pyinstaller,
        "cargo_ready": has_cargo,
        "rustc_ready": has_rustc,
        "icons_ready": (FRONTEND_DIR / "src-tauri" / "icons" / "icon.png").is_file(),
        "java_ready": has_java,
        "android_sdk": str(android_sdk) if android_sdk else None,
        "ndk_home": ndk_home or None,
        "rust_android_targets": [t for t in rust_targets if "android" in t],
        "android_initialized": ANDROID_GEN_DIR.is_dir(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PixelFlow Studio cross-platform package helper")
    parser.add_argument(
        "--target",
        choices=["check", "desktop", "android"],
        default="check",
        help="Target packaging workflow",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate commands without building binaries")
    args = parser.parse_args(argv)

    env = inspect_environment()
    if args.target == "check":
        print("=== PixelFlow Studio Packaging Readiness ===")
        for k, v in env.items():
            print(f"  {k}: {v}")
        return 0

    exec_prefix = _resolve_pnpm_or_npm()
    py_bin = str(env["python"])

    if args.target == "desktop":
        if not env["icons_ready"]:
            subprocess.run([py_bin, str(ROOT / "scripts" / "generate_icons.py")], check=True)
        if args.dry_run:
            subprocess.run([py_bin, str(ROOT / "scripts" / "build_sidecar.py"), "--bundle-frontend", "--dry-run"], check=True)
            print("Would run: pnpm build && pnpm exec tauri build")
            return 0
        if not (env["cargo_ready"] and env["rustc_ready"]):
            print("Missing Rust cargo/rustc. Install from https://rustup.rs/", file=sys.stderr)
            return 1
        subprocess.run(["pnpm", "build"], cwd=str(FRONTEND_DIR), check=True)
        subprocess.run([py_bin, str(ROOT / "scripts" / "build_sidecar.py"), "--bundle-frontend"], check=True)
        subprocess.run([*exec_prefix, "tauri", "build"], cwd=str(FRONTEND_DIR), check=True)
        return 0

    # android
    if args.dry_run:
        print("Would run: pnpm build && pnpm exec tauri android init (if missing) && patch manifest && pnpm exec tauri android build --apk")
        return 0
    if not (env["cargo_ready"] and env["rustc_ready"] and env["android_sdk"] and env["ndk_home"]):
        print("Missing Rust or Android SDK/NDK environment. Run `--target check` for details.", file=sys.stderr)
        return 1
    subprocess.run(["pnpm", "build"], cwd=str(FRONTEND_DIR), check=True)
    if not ANDROID_GEN_DIR.is_dir():
        subprocess.run([*exec_prefix, "tauri", "android", "init"], cwd=str(FRONTEND_DIR), check=True)
    if patch_android_manifest():
        print(f"Patched AndroidManifest.xml (usesCleartextTraffic=true): {ANDROID_MANIFEST}")
    subprocess.run([*exec_prefix, "tauri", "android", "build", "--apk"], cwd=str(FRONTEND_DIR), check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
