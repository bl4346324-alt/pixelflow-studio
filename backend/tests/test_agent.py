"""Task B5 FR-300 本地自检、JSX 脚本生成与超时降级护栏测试。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.agent import (
    AgentDesktopInfo,
    AgentSettings,
    EnvCheckReport,
    HostAppInfo,
    MockDesktopSimulator,
    PhotoshopAgentExecutor,
    PhotoshopVisionAgentRunner,
    VLMDecision,
    check_environment,
    compile_grading_to_jsx,
    load_agent_settings,
    save_agent_settings,
    to_public_agent_settings,
)
from app.agent.desktop_agent import DesktopSnapshot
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


def test_agent_config_custom_path_and_vision_loop(tmp_path: Path) -> None:
    paths, _, _ = init_workspace(tmp_path / "AgentVisionAlbum")
    engine = BuiltinGradingEngine(luts_dir=tmp_path / "luts")

    # 1. 验证自定义路径保存与脱敏展示
    fake_cli = tmp_path / "agent-desktop"
    fake_cli.write_text("#!/bin/sh\necho '0.9.0'\n", encoding="utf-8")
    fake_cli.chmod(0o755)
    saved = save_agent_settings(
        paths.pixelflow_dir,
        AgentSettings(
            provider="gemini",
            model="gemini-2.5-flash",
            api_key="AIzaSyFakeSecret1234",
            agent_desktop_path=str(fake_cli),
        ),
    )
    loaded = load_agent_settings(paths.pixelflow_dir)
    assert loaded.api_key == "AIzaSyFakeSecret1234"
    pub = to_public_agent_settings(saved)
    assert "api_key" not in pub
    assert pub["has_api_key"] is True
    assert pub["api_key_masked"] == "AIza...1234"

    env_with_custom = check_environment(custom_agent_path=str(fake_cli))
    assert env_with_custom.agent_desktop.installed is True
    assert env_with_custom.agent_desktop.path == str(fake_cli.resolve())

    # 2. 验证 VLM -> agent-desktop Observe/Think/Act 循环与原图只读保护
    orig = paths.root / "2026-12" / "街拍" / "IMG_VLM.JPG"
    orig.parent.mkdir(parents=True, exist_ok=True)
    rgb = np.full((200, 300, 3), 120, dtype=np.uint8)
    Image.fromarray(rgb, mode="RGB").save(orig, format="JPEG")
    orig_bytes = orig.read_bytes()

    render_out = paths.renders_dir / "vlm_agent_ps.jpg"
    psd_out = paths.projects_dir / "vlm.psd"

    class _FakeBridge:
        is_simulated = False

        def __init__(self) -> None:
            self.actions: list[str] = []

        def open_document(self, original_path: Path, host_app_path: str | None = None):
            self.actions.append(f"open:{original_path.name}")
            return True, "opened"

        def snapshot(self, app_name: str) -> DesktopSnapshot:
            return DesktopSnapshot(
                snapshot_id="s99",
                app_name=app_name,
                elements=[{"ref_id": "@s99:e1", "role": "MenuItem", "name": "Camera Raw"}],
            )

        def screenshot_b64(self, tmp_png: Path, app_name: str | None = None) -> str | None:
            return "ZmFrZS1qcGc="

        def click(self, ref: str):
            self.actions.append(f"click:{ref}")
            return True, f"clicked {ref}"

        def type_text(self, ref: str, text: str):
            self.actions.append(f"type:{ref}:{text}")
            return True, "typed"

        def set_value(self, ref: str, value: str):
            return True, "set"

        def press(self, keys: str):
            self.actions.append(f"press:{keys}")
            if keys == "Ctrl+Alt+Shift+S":
                psd_out.parent.mkdir(parents=True, exist_ok=True)
                render_out.parent.mkdir(parents=True, exist_ok=True)
                psd_out.write_bytes(b"8BPS-vlm")
                Image.fromarray(rgb, mode="RGB").save(render_out, format="JPEG")
            return True, f"pressed {keys}"

        def focus_window(self, target: str):
            return True, "focused"

        def launch_app(self, target: str):
            return True, "launched"

    class _ScriptedVLM:
        def __init__(self, malicious: bool = False) -> None:
            self.malicious = malicious

        def decide_next_action(self, settings, *, goal_prompt, step_idx, max_steps, history, ax_snapshot_summary, screenshot_b64=None):
            if self.malicious:
                return VLMDecision(
                    thought="trying to overwrite original",
                    action="type",
                    ref="@s99:e1",
                    text=str(orig.resolve()),
                )
            if step_idx == 1:
                return VLMDecision(thought="click Camera Raw", action="click", ref="@s99:e1")
            if step_idx == 2:
                return VLMDecision(thought="export via shortcut", action="press", keys="Ctrl+Alt+Shift+S")
            return VLMDecision(thought="done", action="finish", message="saved")

    events: list[tuple[str, dict]] = []
    runner = PhotoshopVisionAgentRunner(
        paths,
        engine,
        vlm_client=_ScriptedVLM(malicious=False),  # type: ignore[arg-type]
        event_publisher=lambda et, payload: events.append((et, payload)),
    )
    bridge = _FakeBridge()
    outcome = runner.run_takeover(
        photo_id="vlm1",
        original_path=orig,
        rgb_preview=rgb,
        params=get_preset_params("black_gold"),
        settings=AgentSettings(provider="openai_compat", model="gpt-4o-mini", api_key="sk-test", max_steps=6),
        bridge=bridge,
        host_app_path="Photoshop.exe",
        output_psd_path=psd_out,
        output_jpg_path=render_out,
        instruction="开启黑金胶片风格并导出",
    )
    assert outcome.success is True
    assert outcome.simulated is False
    assert outcome.psd_path == psd_out
    assert outcome.render_path == render_out
    assert "click:@s99:e1" in bridge.actions
    assert any(et == "agent.ps.step" for et, _ in events)

    # 3. 拦截企图覆写原图路径的动作
    mal_runner = PhotoshopVisionAgentRunner(
        paths,
        engine,
        vlm_client=_ScriptedVLM(malicious=True),  # type: ignore[arg-type]
    )
    mal_out = mal_runner.run_takeover(
        photo_id="vlm_mal",
        original_path=orig,
        rgb_preview=rgb,
        params=get_preset_params("black_gold"),
        settings=AgentSettings(provider="openai_compat", model="gpt-4o-mini", api_key="sk-test"),
        bridge=_FakeBridge(),
        host_app_path=None,
        output_psd_path=psd_out,
        output_jpg_path=render_out,
    )
    assert mal_out.success is False
    assert "Blocked GUI action" in (mal_out.error_reason or "")
    assert orig.read_bytes() == orig_bytes

    # 4. Executor mock_demo 全接管演练路径
    demo_exec = PhotoshopAgentExecutor(
        paths,
        engine,
        env_checker=_fake_ready_env,
        settings_loader=lambda: AgentSettings(provider="mock_demo"),
        bridge_factory=lambda s, r: MockDesktopSimulator(),
    )
    sim_res = demo_exec.execute_with_fallback(
        photo_id="vlm_sim",
        original_path=orig,
        rgb_preview=rgb,
        params=get_preset_params("airy_japanese"),
        agent_mode="desktop_gui_agent",
        instruction="Camera Raw 柔和提亮",
    )
    assert sim_res.engine_used == "agent_ps"
    assert sim_res.simulated is True
    assert len(sim_res.agent_steps) >= 5
