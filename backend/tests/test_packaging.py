"""跨平台打包配置、PyInstaller 参数、Android Manifest 修补与 LAN CORS 回归测试。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]


def _load_script_module(name: str, rel_path: str):
    path = ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_tauri_icons_and_platform_split_configs() -> None:
    tauri_dir = ROOT / "frontend" / "src-tauri"
    icons_dir = tauri_dir / "icons"

    for rel in (
        "icon.png",
        "icon.icns",
        "icon.ico",
        "32x32.png",
        "128x128.png",
        "128x128@2x.png",
        "android/mipmap-xxxhdpi/ic_launcher.png",
        "android/mipmap-xxxhdpi/ic_launcher_foreground.png",
        "android/mipmap-xxxhdpi/ic_launcher_background.png",
    ):
        assert (icons_dir / rel).is_file(), f"Missing generated Tauri icon: {rel}"

    base_conf = json.loads((tauri_dir / "tauri.conf.json").read_text(encoding="utf-8"))
    assert "externalBin" not in base_conf.get("bundle", {}), "Base tauri.conf.json must not force externalBin on Android"
    assert "icons/icon.icns" in base_conf["bundle"]["icon"]
    assert "icons/icon.ico" in base_conf["bundle"]["icon"]

    for plat in ("macos", "windows", "linux"):
        plat_conf = json.loads((tauri_dir / f"tauri.{plat}.conf.json").read_text(encoding="utf-8"))
        assert plat_conf["bundle"]["resources"] == {"sidecar": "sidecar"}

    mac_conf = json.loads((tauri_dir / "tauri.macos.conf.json").read_text(encoding="utf-8"))
    assert mac_conf["bundle"]["macOS"]["signingIdentity"] == "-"
    assert mac_conf["bundle"]["macOS"]["hardenedRuntime"] is False
    assert mac_conf["bundle"]["macOS"]["entitlements"] == "Entitlements.plist"

    ent_plist = (tauri_dir / "Entitlements.plist").read_text(encoding="utf-8")
    assert "com.apple.security.cs.allow-jit" in ent_plist
    assert "com.apple.security.cs.disable-library-validation" in ent_plist

    android_conf = json.loads((tauri_dir / "tauri.android.conf.json").read_text(encoding="utf-8"))
    assert android_conf["bundle"]["android"]["minSdkVersion"] >= 24

    default_cap = json.loads((tauri_dir / "capabilities" / "default.json").read_text(encoding="utf-8"))
    assert "core:default" in default_cap["permissions"]
    desktop_cap = json.loads((tauri_dir / "capabilities" / "desktop.json").read_text(encoding="utf-8"))
    assert desktop_cap["platforms"] == ["macOS", "windows", "linux"]


def test_sidecar_builder_and_manifest_patch(tmp_path: Path) -> None:
    build_sidecar = _load_script_module("pf_build_sidecar", "scripts/build_sidecar.py")
    assert build_sidecar.get_host_target_triple("Darwin", "arm64") == "aarch64-apple-darwin"
    assert build_sidecar.get_host_target_triple("Windows", "AMD64") == "x86_64-pc-windows-msvc"

    cmd = build_sidecar.build_pyinstaller_cmd("python", bundle_frontend=False, data_sep=":")
    joined = " ".join(cmd)
    for required in (
        "--onedir",
        "uvicorn.loops.auto",
        "uvicorn.protocols.websockets.auto",
        "rawpy",
        "pillow_heif",
        "onnxruntime",
        "tokenizers",
        "watchdog",
        "cv2",
        "sidecar_entry.py",
    ):
        assert required in joined

    onefile_cmd = build_sidecar.build_pyinstaller_cmd("python", bundle_frontend=False, onefile=True, data_sep=":")
    assert "--onefile" in onefile_cmd

    from app.sidecar_entry import parse_args

    default_parsed = parse_args([])
    assert default_parsed.host == "0.0.0.0"

    parsed = parse_args(["--host", "0.0.0.0", "--port", "9010", "--library-root", str(tmp_path)])
    assert parsed.host == "0.0.0.0"
    assert parsed.port == 9010
    assert parsed.library_root == str(tmp_path)

    lib_rs = (ROOT / "frontend" / "src-tauri" / "src" / "lib.rs").read_text(encoding="utf-8")
    assert '"--host"' in lib_rs and '"0.0.0.0"' in lib_rs

    pkg_mod = _load_script_module("pf_package_app", "scripts/package_app.py")
    manifest = tmp_path / "AndroidManifest.xml"
    manifest.write_text(
        "<manifest><application android:label='PixelFlow Studio'></application></manifest>",
        encoding="utf-8",
    )
    assert pkg_mod.patch_android_manifest(manifest) is True
    assert 'android:usesCleartextTraffic="true"' in manifest.read_text(encoding="utf-8")
    assert pkg_mod.patch_android_manifest(manifest) is False

    manifest_placeholder = tmp_path / "AndroidManifestPlaceholder.xml"
    manifest_placeholder.write_text(
        '<manifest><application android:label="PixelFlow Studio" android:usesCleartextTraffic="${usesCleartextTraffic}"></application></manifest>',
        encoding="utf-8",
    )
    assert pkg_mod.patch_android_manifest(manifest_placeholder) is True
    text_after = manifest_placeholder.read_text(encoding="utf-8")
    assert 'android:usesCleartextTraffic="true"' in text_after
    assert 'android:networkSecurityConfig="@xml/network_security_config"' in text_after
    assert "${usesCleartextTraffic}" not in text_after
    assert pkg_mod.patch_android_manifest(manifest_placeholder) is False

    gen_android = tmp_path / "gen_android"
    app_main = gen_android / "app" / "src" / "main"
    app_main.mkdir(parents=True, exist_ok=True)
    (app_main / "AndroidManifest.xml").write_text(
        '<manifest><uses-permission android:name="android.permission.INTERNET" /><application android:usesCleartextTraffic="${usesCleartextTraffic}"></application></manifest>',
        encoding="utf-8",
    )
    (gen_android / "app" / "build.gradle.kts").write_text(
        'defaultConfig { targetSdk = 37; manifestPlaceholders["usesCleartextTraffic"] = "false" }',
        encoding="utf-8",
    )
    assert pkg_mod.patch_android_project(gen_android) is True
    assert (app_main / "res" / "xml" / "network_security_config.xml").is_file()
    gradle_after = (gen_android / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    assert 'manifestPlaceholders["usesCleartextTraffic"] = "true"' in gradle_after
    assert "targetSdk = 35" in gradle_after
    manifest_after = (app_main / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert "android.permission.ACCESS_LOCAL_NETWORK" in manifest_after
    assert "android.permission.CAMERA" in manifest_after


def test_android_tauri_and_lan_cors_headers(tmp_path: Path) -> None:
    from app.api.system import _is_usable_lan_ip

    assert _is_usable_lan_ip("192.168.10.116") is True
    assert _is_usable_lan_ip("100.88.12.34") is True
    assert _is_usable_lan_ip("198.18.0.1") is False
    assert _is_usable_lan_ip("127.0.0.1") is False

    app = create_app(library_root=tmp_path / "CorsLib", enable_watcher=False)
    with TestClient(app) as client:
        for origin in (
            "http://tauri.localhost",
            "https://tauri.localhost",
            "http://192.168.1.88:1420",
            "http://100.88.12.34:1420",
            "https://studio-mac.ts.net:8000",
        ):
            resp = client.get("/api/health", headers={"Origin": origin})
            assert resp.status_code == 200
            assert resp.headers.get("access-control-allow-origin") == origin
            assert isinstance(resp.json().get("lan_urls"), list)

        pna = client.options(
            "/api/health",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        assert pna.status_code == 200
        assert pna.headers.get("access-control-allow-private-network") == "true"


def test_github_release_workflow_yaml_valid() -> None:
    import yaml

    wf_path = ROOT / ".github" / "workflows" / "release.yml"
    assert wf_path.is_file()
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    assert "jobs" in data
    assert {"build-desktop", "build-android", "publish-release"}.issubset(data["jobs"].keys())
    raw_text = wf_path.read_text(encoding="utf-8")
    assert "scripts/download_models.py" in raw_text
    assert "scripts/build_sidecar.py" in raw_text
    assert "patch_android_project" in raw_text
    assert "softprops/action-gh-release@v2" in raw_text
