"""Task B5 FR-300 本地自检、JSX 脚本生成与超时降级护栏测试。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.agent import (
    AgentDesktopInfo,
    EnvCheckReport,
    HostAppInfo,
    PhotoshopAgentExecutor,
    check_environment,
    compile_grading_to_jsx,
)
from app.core import init_workspace
from app.grading import BuiltinGradingEngine, get_preset_params


def test_fr300_real_env_check_under_300ms() -> None:
    report = check_environment()
    assert report.elapsed_ms < 300.0, f"FR-300 self-check exceeded 300ms: {report.elapsed_ms}ms"
    assert report.platform == "Darwin"
    assert report.badge in {"ready", "agent_missing", "host_missing", "permission_missing"}
    assert len(report.permissions) == 3
    assert any(p.key == "automation" for p in report.permissions)


def test_jsx_compiler_layers_and_readonly_guard(tmp_path: Path) -> None:
    orig = tmp_path / "IMG_4021.JPG"
    psd = tmp_path / ".pixelflow" / "projects" / "abc.psd"
    jpg = tmp_path / ".pixelflow" / "renders" / "abc.jpg"

    params = get_preset_params("kodak_portra")
    jsx = compile_grading_to_jsx(params, original_path=orig, output_psd_path=psd, output_jpg_path=jpg)

    assert "SECURITY_VIOLATION" in jsx
    assert "createExposureLayer" in jsx
    assert "createCurvesLayer" in jsx
    assert "createColorBalanceLayer" in jsx
    assert "createHueSaturationLayer" in jsx
    assert "createColorLookupLayer" in jsx
    assert "kodak_portra.cube" in jsx
    assert "SaveOptions.DONOTSAVECHANGES" in jsx

    with pytest.raises(PermissionError):
        compile_grading_to_jsx(params, original_path=orig, output_psd_path=orig, output_jpg_path=jpg)


def _fake_ready_env() -> EnvCheckReport:
    return EnvCheckReport(
        ready=True,
        badge="ready",
        badge_label="已就绪",
        platform="Darwin",
        agent_desktop=AgentDesktopInfo(installed=True, path="/usr/local/bin/agent-desktop", version="1.0.0"),
        host_apps=[HostAppInfo(name="Adobe Photoshop", kind="photoshop", installed=True, path="/Applications/Adobe Photoshop.app")],
        preferred_host=HostAppInfo(name="Adobe Photoshop", kind="photoshop", installed=True, path="/Applications/Adobe Photoshop.app"),
        permissions=[],
        guidance=[],
        elapsed_ms=12.0,
        checked_at="2026-12-01T00:00:00Z",
    )


class _TimeoutRunner:
    def execute_jsx(self, jsx_path: Path, *, host_app_path: str | None, timeout_seconds: float) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(cmd="osascript", timeout=timeout_seconds)


class _SuccessRunner:
    def __init__(self, psd_out: Path, jpg_out: Path) -> None:
        self.psd_out = psd_out
        self.jpg_out = jpg_out

    def execute_jsx(self, jsx_path: Path, *, host_app_path: str | None, timeout_seconds: float) -> tuple[int, str]:
        self.psd_out.parent.mkdir(parents=True, exist_ok=True)
        self.jpg_out.parent.mkdir(parents=True, exist_ok=True)
        self.psd_out.write_bytes(b"8BPS-mock-psd")
        Image.fromarray(np.full((120, 160, 3), 180, dtype=np.uint8), mode="RGB").save(self.jpg_out, format="JPEG")
        return 0, "OK"


def test_agent_executor_success_and_timeout_fallback(tmp_path: Path) -> None:
    paths, _, _ = init_workspace(tmp_path / "Album")
    engine = BuiltinGradingEngine(luts_dir=tmp_path / "luts")

    orig = paths.root / "2026-12" / "人像" / "IMG_1.JPG"
    orig.parent.mkdir(parents=True, exist_ok=True)
    rgb = np.full((300, 400, 3), 130, dtype=np.uint8)
    Image.fromarray(rgb, mode="RGB").save(orig, format="JPEG")
    params = get_preset_params("airy_japanese")

    events: list[tuple[str, dict]] = []

    # 1. 成功路径（Mock PS Runner）
    ok_exec = PhotoshopAgentExecutor(
        paths,
        engine,
        runner=_SuccessRunner(paths.projects_dir / "p1.psd", paths.renders_dir / "p1.jpg"),
        env_checker=_fake_ready_env,
        event_publisher=lambda et, payload: events.append((et, payload)),
    )
    ok_res = ok_exec.execute_with_fallback(
        photo_id="p1",
        original_path=orig,
        rgb_preview=rgb,
        params=params,
        timeout_seconds=30.0,
    )
    assert ok_res.engine_used == "agent_ps"
    assert ok_res.fallback_triggered is False
    assert ok_res.psd_path is not None and ok_res.psd_path.is_file()
    assert ok_res.render_path.is_file()
    assert any(et == "agent.ps.locked" for et, _ in events)
    assert any(et == "agent.ps.completed" for et, _ in events)

    # 2. 超时 (>30s) 自动降级路径
    events.clear()
    timeout_exec = PhotoshopAgentExecutor(
        paths,
        engine,
        runner=_TimeoutRunner(),
        env_checker=_fake_ready_env,
        event_publisher=lambda et, payload: events.append((et, payload)),
    )
    fb_res = timeout_exec.execute_with_fallback(
        photo_id="p2",
        original_path=orig,
        rgb_preview=rgb,
        params=params,
        timeout_seconds=30.0,
    )
    assert fb_res.engine_used == "builtin"
    assert fb_res.fallback_triggered is True
    assert fb_res.fallback_reason == "timeout"
    assert fb_res.render_path.is_file()
    assert any(et == "agent.ps.fallback" for et, _ in events)
