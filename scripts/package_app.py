"""跨平台打包统一调度脚本：支持环境检查、macOS/Windows 桌面端打包与 Android APK 构建准备。"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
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


NETWORK_SECURITY_CONFIG_XML = """<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <base-config cleartextTrafficPermitted="true">
        <trust-anchors>
            <certificates src="system" />
            <certificates src="user" />
        </trust-anchors>
    </base-config>
</network-security-config>
"""


def patch_android_manifest(manifest_path: Path = ANDROID_MANIFEST) -> bool:
    """为 Tauri 生成的 AndroidManifest.xml 开启明文局域网 HTTP 访问权限，使手机可直连电脑端 http://192.168.x.x:8000。"""
    if not manifest_path.is_file():
        return False
    content = manifest_path.read_text(encoding="utf-8")
    updated = content

    for extra_perm in (
        "android.permission.ACCESS_NETWORK_STATE",
        "android.permission.ACCESS_LOCAL_NETWORK",
        "android.permission.CAMERA",
    ):
        if extra_perm not in updated:
            updated, perm_added = re.subn(
                r'(<uses-permission\s+android:name="android\.permission\.INTERNET"\s*/>)',
                rf'\1\n    <uses-permission android:name="{extra_perm}" />',
                updated,
                count=1,
            )
            if perm_added == 0:
                updated = re.sub(
                    r"(<manifest\b[^>]*>)",
                    rf'\1\n    <uses-permission android:name="{extra_perm}" />',
                    updated,
                    count=1,
                )

    if "android.hardware.camera" not in updated:
        updated, _ = re.subn(
            r'(<uses-permission\s+android:name="android\.permission\.CAMERA"\s*/>)',
            r'\1\n    <uses-feature android:name="android.hardware.camera" android:required="false" />',
            updated,
            count=1,
        )

    if not re.search(r'android:usesCleartextTraffic\s*=\s*["\']true["\']', updated):
        # Tauri v2 默认模板自带 `android:usesCleartextTraffic="${usesCleartextTraffic}"`，
        # Release 构建下该占位符默认为 false，必须显式替换为 `"true"` 才允许局域网 HTTP 请求。
        updated, replaced = re.subn(
            r'android:usesCleartextTraffic\s*=\s*["\'][^"\']*["\']',
            'android:usesCleartextTraffic="true"',
            updated,
            count=1,
        )
        if replaced == 0:
            updated, _ = re.subn(
                r"(<application\b[^>]*)(>)",
                r'\1\n        android:usesCleartextTraffic="true"\2',
                updated,
                count=1,
            )

    if "android:networkSecurityConfig" not in updated:
        updated, _ = re.subn(
            r"(<application\b[^>]*)(>)",
            r'\1\n        android:networkSecurityConfig="@xml/network_security_config"\2',
            updated,
            count=1,
        )

    if updated == content:
        return False
    manifest_path.write_text(updated, encoding="utf-8")
    return True


def patch_android_project(android_gen_dir: Path = ANDROID_GEN_DIR) -> bool:
    """全面修补 Android 工程：Manifest + network_security_config + Gradle Release 明文 HTTP 占位符。"""
    changed = False
    manifest_path = android_gen_dir / "app" / "src" / "main" / "AndroidManifest.xml"
    if patch_android_manifest(manifest_path):
        changed = True

    net_sec_path = android_gen_dir / "app" / "src" / "main" / "res" / "xml" / "network_security_config.xml"
    if android_gen_dir.is_dir():
        net_sec_path.parent.mkdir(parents=True, exist_ok=True)
        if not net_sec_path.is_file() or net_sec_path.read_text(encoding="utf-8") != NETWORK_SECURITY_CONFIG_XML:
            net_sec_path.write_text(NETWORK_SECURITY_CONFIG_XML, encoding="utf-8")
            changed = True

    gradle_path = android_gen_dir / "app" / "build.gradle.kts"
    if gradle_path.is_file():
        gradle_text = gradle_path.read_text(encoding="utf-8")
        patched_gradle = gradle_text.replace(
            'manifestPlaceholders["usesCleartextTraffic"] = "false"',
            'manifestPlaceholders["usesCleartextTraffic"] = "true"',
        )
        # Android 17 (API 37) 默认拦截所有未通过动态弹窗授权的局域网请求（LNP 直接丢包超时）；
        # 将 targetSdk 锁定为 35（Android 15），在保持原生兼容性的同时让 INTERNET 隐式允许局域网直连。
        patched_gradle = re.sub(
            r"\btargetSdk\s*=\s*(?:3[6-9]|[4-9]\d)\b",
            "targetSdk = 35",
            patched_gradle,
        )
        if patched_gradle != gradle_text:
            gradle_path.write_text(patched_gradle, encoding="utf-8")
            changed = True

    return changed


def _read_tauri_version() -> str:
    conf_path = FRONTEND_DIR / "src-tauri" / "tauri.conf.json"
    try:
        data = json.loads(conf_path.read_text(encoding="utf-8"))
        return str(data.get("version") or "0.1.0")
    except Exception:
        return "0.1.0"


def sign_and_verify_macos_app(
    app_bundle: Path,
    entitlements: Path | None = None,
    identity: str = "-",
) -> None:
    """确保 macOS `.app` 与内嵌 PyInstaller Sidecar 具备一致签名并通过 `--strict` 校验。"""
    if not app_bundle.is_dir():
        raise FileNotFoundError(f"macOS app bundle not found: {app_bundle}")

    sign_cmd = ["codesign", "--force", "--deep", "--sign", identity]
    if identity != "-":
        sign_cmd.extend(["--options", "runtime"])
    if entitlements and entitlements.is_file():
        sign_cmd.extend(["--entitlements", str(entitlements)])
    sign_cmd.append(str(app_bundle))

    subprocess.run(sign_cmd, check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app_bundle)], check=True)


def create_macos_dmg(app_bundle: Path, dmg_path: Path, vol_name: str = "PixelFlow Studio") -> Path:
    """通过 `hdiutil` 无 AppleScript 依赖地打包干净的拖拽安装 `.dmg`。"""
    dmg_path.parent.mkdir(parents=True, exist_ok=True)
    if dmg_path.exists():
        dmg_path.unlink()

    with tempfile.TemporaryDirectory(prefix="pf-dmg-") as tmp_dir:
        stage = Path(tmp_dir)
        staged_app = stage / app_bundle.name
        subprocess.run(["ditto", str(app_bundle), str(staged_app)], check=True)
        (stage / "Applications").symlink_to("/Applications")
        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                vol_name,
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDZO",
                str(dmg_path),
            ],
            check=True,
        )
    return dmg_path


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

        if platform.system() == "Darwin":
            subprocess.run([*exec_prefix, "tauri", "build", "--bundles", "app"], cwd=str(FRONTEND_DIR), check=True)
            bundle_dir = FRONTEND_DIR / "src-tauri" / "target" / "release" / "bundle"
            app_bundle = bundle_dir / "macos" / "PixelFlow Studio.app"
            entitlements = FRONTEND_DIR / "src-tauri" / "Entitlements.plist"
            identity = os.environ.get("APPLE_SIGNING_IDENTITY") or "-"
            sign_and_verify_macos_app(app_bundle, entitlements=entitlements, identity=identity)
            arch = "arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "x64"
            dmg_out = bundle_dir / "dmg" / f"PixelFlow-Studio-v{_read_tauri_version()}-macos-{arch}.dmg"
            create_macos_dmg(app_bundle, dmg_out)
            print(f"macOS package ready:\n  App: {app_bundle}\n  DMG: {dmg_out}")
        else:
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
    if patch_android_project():
        print(f"Patched AndroidManifest.xml & network_security_config: {ANDROID_MANIFEST}")
    subprocess.run([*exec_prefix, "tauri", "android", "build", "--apk"], cwd=str(FRONTEND_DIR), check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
