"""引擎 B (`agent-desktop` 驱动 PS) 执行桥接与 FR-303 安全降级护栏。"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

import numpy as np

from app.core import WorkspacePaths
from app.grading import BuiltinGradingEngine, GradingParams

from .agent_config import AgentSettings, load_agent_settings, resolve_effective_api_key
from .desktop_agent import (
    AgentDesktopCLI,
    DesktopBridgeProtocol,
    MockDesktopSimulator,
    PhotoshopVisionAgentRunner,
)
from .env_check import EnvCheckReport, check_environment
from .jsx_compiler import compile_grading_to_jsx

logger = logging.getLogger(__name__)

EventPublisher = Callable[[str, dict[str, Any]], None]


class RunnerProtocol(Protocol):
    """可注入的底层脚本执行器（支持真实 osascript / agent-desktop / 测试替身）。"""

    def execute_jsx(
        self,
        jsx_path: Path,
        *,
        host_app_path: str | None,
        timeout_seconds: float,
    ) -> tuple[int, str]: ...


class SystemPsRunner:
    """默认跨平台脚本执行器：支持 `agent-desktop`、macOS `osascript` 与 Windows COM。"""

    def execute_jsx(
        self,
        jsx_path: Path,
        *,
        host_app_path: str | None,
        timeout_seconds: float,
    ) -> tuple[int, str]:
        sys_name = platform.system()
        if sys_name == "Darwin":
            app_target = host_app_path or "Adobe Photoshop"
            script = (
                f'tell application "{app_target}"\n'
                f'    do javascript file POSIX file "{jsx_path.resolve()}"\n'
                f"end tell"
            )
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            return proc.returncode, (proc.stdout or proc.stderr or "").strip()

        if sys_name == "Windows":
            ps_cmd = (
                "$app = New-Object -ComObject Photoshop.Application; "
                f'$app.DoJavaScriptFile("{jsx_path.resolve()}")'
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            return proc.returncode, (proc.stdout or proc.stderr or "").strip()

        raise RuntimeError(f"Unsupported OS for Photoshop scripting: {sys_name}")


@dataclass
class AgentExecutionResult:
    engine_used: str  # "agent_ps" | "builtin"
    render_path: Path
    psd_path: Path | None
    jsx_path: Path | None
    fallback_triggered: bool
    fallback_reason: str | None
    grading_json: dict[str, Any]
    agent_mode: str = "jsx_hybrid"
    simulated: bool = False
    agent_steps: list[dict[str, Any]] = field(default_factory=list)


class PhotoshopAgentExecutor:
    """FR-302 & FR-303：执行 Photoshop `.jsx` 非破坏性渲染，支持 AI + agent-desktop 视觉接管与超时降级。"""

    def __init__(
        self,
        paths: WorkspacePaths,
        builtin_engine: BuiltinGradingEngine,
        *,
        runner: RunnerProtocol | None = None,
        env_checker: Callable[[], EnvCheckReport] | None = None,
        event_publisher: EventPublisher | None = None,
        settings_loader: Callable[[], AgentSettings] | None = None,
        vision_runner: PhotoshopVisionAgentRunner | None = None,
        bridge_factory: Callable[[AgentSettings, EnvCheckReport], DesktopBridgeProtocol] | None = None,
    ) -> None:
        self.paths = paths
        self.builtin_engine = builtin_engine
        self.runner = runner or SystemPsRunner()
        self.env_checker = env_checker or self._default_env_check
        self.event_publisher = event_publisher
        self._settings_loader = settings_loader
        self.vision_runner = vision_runner or PhotoshopVisionAgentRunner(
            paths,
            builtin_engine,
            event_publisher=event_publisher,
        )
        self._bridge_factory = bridge_factory

    def _get_settings(self) -> AgentSettings:
        if self._settings_loader is not None:
            return self._settings_loader()
        return load_agent_settings(self.paths.pixelflow_dir)

    def _default_env_check(self) -> EnvCheckReport:
        settings = self._get_settings()
        return check_environment(
            custom_agent_path=settings.agent_desktop_path or None,
            custom_photoshop_path=settings.photoshop_path or None,
        )

    def _build_bridge(self, settings: AgentSettings, report: EnvCheckReport) -> DesktopBridgeProtocol:
        if self._bridge_factory is not None:
            return self._bridge_factory(settings, report)
        if settings.provider == "mock_demo":
            return MockDesktopSimulator()
        bin_path = report.agent_desktop.path or settings.agent_desktop_path.strip() or "agent-desktop"
        return AgentDesktopCLI(
            bin_path=bin_path,
            headed=settings.headed_mode,
            cmd_timeout=settings.step_timeout_seconds,
        )

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.event_publisher is not None:
            try:
                self.event_publisher(event_type, payload)
            except Exception as exc:  # pragma: no cover
                logger.warning("Agent event emit error (%s): %s", event_type, exc)

    def _can_run_vision_rescue(self, settings: AgentSettings, report: EnvCheckReport) -> bool:
        if not report.ready:
            return False
        if settings.provider == "mock_demo":
            return False
        if settings.provider in ("gemini", "openai_compat") and not resolve_effective_api_key(settings):
            return False
        return True

    def execute_with_fallback(
        self,
        *,
        photo_id: str,
        original_path: Path,
        rgb_preview: np.ndarray,
        params: GradingParams,
        timeout_seconds: float = 30.0,
        faces: list[dict[str, Any]] | None = None,
        output_render_path: Path | None = None,
        fallback_render_path: Path | None = None,
        agent_mode: Literal["jsx_hybrid", "desktop_gui_agent"] = "jsx_hybrid",
        instruction: str | None = None,
    ) -> AgentExecutionResult:
        """
        尝试调度引擎 B：
        - `jsx_hybrid`: 先走快速 `.jsx` 脚本通道；若执行超时/异常且配置了 VLM + agent-desktop，先视觉接管兜底，再保底降级引擎 A；
        - `desktop_gui_agent`: 强制由 VLM 大模型通过 `agent-desktop` 逐步观测并操作 Photoshop（无 Key 时支持演练模式）。
        """
        render_abs = output_render_path or (self.paths.renders_dir / f"{photo_id}.jpg")
        fallback_abs = fallback_render_path or render_abs
        psd_abs = self.paths.projects_dir / f"{photo_id}.psd"
        jsx_abs = self.paths.projects_dir / f"{photo_id}.jsx"
        status_abs = self.paths.projects_dir / f"{photo_id}.jsx.status"

        # 1. NFR 绝对只读防线
        self.paths.ensure_not_original(render_abs, original_path)
        self.paths.ensure_not_original(fallback_abs, original_path)
        self.paths.ensure_not_original(psd_abs, original_path)
        self.paths.ensure_not_original(jsx_abs, original_path)

        # 2. 编译 `.jsx` 脚本落盘（即便采用视觉接管，也同步保留协议脚本供查看）
        jsx_abs.parent.mkdir(parents=True, exist_ok=True)
        jsx_code = compile_grading_to_jsx(
            params,
            original_path=original_path,
            output_psd_path=psd_abs,
            output_jpg_path=render_abs,
            luts_dir=self.builtin_engine.luts_dir,
            status_file_path=status_abs,
        )
        jsx_abs.write_text(jsx_code, encoding="utf-8")

        settings = self._get_settings()
        report = self.env_checker()

        # 2.5 若用户显式触发 AI 全接管 (`desktop_gui_agent`)
        if agent_mode == "desktop_gui_agent":
            return self._execute_desktop_gui_agent(
                photo_id=photo_id,
                original_path=original_path,
                rgb_preview=rgb_preview,
                params=params,
                settings=settings,
                report=report,
                render_abs=render_abs,
                fallback_abs=fallback_abs,
                psd_abs=psd_abs,
                jsx_abs=jsx_abs,
                faces=faces,
                instruction=instruction,
                timeout_seconds=max(timeout_seconds, 45.0),
            )

        # 3. FR-300 环境强校验
        if not report.ready:
            reason = f"env_not_ready:{report.badge}"
            return self._fallback_to_builtin(
                photo_id=photo_id,
                rgb_preview=rgb_preview,
                params=params,
                render_abs=fallback_abs,
                jsx_abs=jsx_abs,
                faces=faces,
                reason=reason,
                message=f"本地环境未就绪 ({report.badge_label})，已自动切换引擎 A 完成渲染。",
                agent_mode=agent_mode,
            )

        # 4. 锁定状态提示并执行 `.jsx`
        self._emit(
            "agent.ps.locked",
            {
                "photo_id": photo_id,
                "status": "running",
                "agent_mode": "jsx_hybrid",
                "message": "Desktop Agent 正在操作 Photoshop (.jsx 主通道)",
                "timeout_seconds": timeout_seconds,
            },
        )

        host_path = report.preferred_host.path if report.preferred_host else None
        fb_reason = ""
        fb_message = ""
        rescue_instruction: str | None = None
        try:
            code, output = self.runner.execute_jsx(
                jsx_abs,
                host_app_path=host_path,
                timeout_seconds=timeout_seconds,
            )
            if code != 0:
                raise RuntimeError(f"PS runner exited with code {code}: {output}")
            if not render_abs.is_file() or render_abs.stat().st_size == 0:
                raise RuntimeError("Photoshop did not generate output preview render")

            self._emit(
                "agent.ps.completed",
                {
                    "photo_id": photo_id,
                    "agent_mode": "jsx_hybrid",
                    "simulated": False,
                    "psd_path": self.paths.to_rel(psd_abs) if psd_abs.is_file() else None,
                    "render_path": self.paths.to_rel(render_abs),
                },
            )
            return AgentExecutionResult(
                engine_used="agent_ps",
                render_path=render_abs,
                psd_path=psd_abs if psd_abs.is_file() else None,
                jsx_path=jsx_abs,
                fallback_triggered=False,
                fallback_reason=None,
                grading_json=params.model_dump(mode="json"),
                agent_mode="jsx_hybrid",
                simulated=False,
                agent_steps=[],
            )
        except subprocess.TimeoutExpired:
            fb_reason = "timeout"
            fb_message = f"Photoshop 执行超过 {timeout_seconds:.0f} 秒超时，已自动降级使用引擎 A 完成渲染。"
            rescue_instruction = "检测到 Photoshop 脚本执行超时或弹窗阻塞，请接管检查当前界面弹窗并继续完成保存与导出。"
        except Exception as exc:
            fb_reason = f"execution_error:{exc}"
            fb_message = f"Photoshop 执行异常 ({exc})，已自动降级使用引擎 A 完成渲染。"
            rescue_instruction = f"Photoshop 脚本主通道遇到异常 ({str(exc)[:80]})，请接管处理桌面弹窗或交互并保存输出。"

        if self._can_run_vision_rescue(settings, report) and rescue_instruction is not None:
            return self._execute_desktop_gui_agent(
                photo_id=photo_id,
                original_path=original_path,
                rgb_preview=rgb_preview,
                params=params,
                settings=settings,
                report=report,
                render_abs=render_abs,
                fallback_abs=fallback_abs,
                psd_abs=psd_abs,
                jsx_abs=jsx_abs,
                faces=faces,
                instruction=rescue_instruction,
                timeout_seconds=45.0,
                origin_mode="jsx_hybrid",
            )
        return self._fallback_to_builtin(
            photo_id=photo_id,
            rgb_preview=rgb_preview,
            params=params,
            render_abs=fallback_abs,
            jsx_abs=jsx_abs,
            faces=faces,
            reason=fb_reason,
            message=fb_message,
            agent_mode="jsx_hybrid",
        )

    def _execute_desktop_gui_agent(
        self,
        *,
        photo_id: str,
        original_path: Path,
        rgb_preview: np.ndarray,
        params: GradingParams,
        settings: AgentSettings,
        report: EnvCheckReport,
        render_abs: Path,
        fallback_abs: Path,
        psd_abs: Path,
        jsx_abs: Path,
        faces: list[dict[str, Any]] | None,
        instruction: str | None,
        timeout_seconds: float,
        origin_mode: str = "desktop_gui_agent",
    ) -> AgentExecutionResult:
        is_sim = settings.provider == "mock_demo"
        if not is_sim:
            if not report.ready:
                return self._fallback_to_builtin(
                    photo_id=photo_id,
                    rgb_preview=rgb_preview,
                    params=params,
                    render_abs=fallback_abs,
                    jsx_abs=jsx_abs,
                    faces=faces,
                    reason=f"env_not_ready:{report.badge}",
                    message=f"真实 GUI Agent 需要本机安装 agent-desktop 与 Photoshop（当前: {report.badge_label}），可切换至「无 Key 演练模式」演示轨迹；当前已降级引擎 A。",
                    agent_mode=origin_mode,
                )
            if settings.provider in ("gemini", "openai_compat") and not resolve_effective_api_key(settings):
                return self._fallback_to_builtin(
                    photo_id=photo_id,
                    rgb_preview=rgb_preview,
                    params=params,
                    render_abs=fallback_abs,
                    jsx_abs=jsx_abs,
                    faces=faces,
                    reason=f"missing_api_key:{settings.provider}",
                    message=f"{settings.provider} 尚未配置 API Key，已降级引擎 A。可在「自检与 Agent 配置」填写 Key 或切到演练模式。",
                    agent_mode=origin_mode,
                )

        self._emit(
            "agent.ps.locked",
            {
                "photo_id": photo_id,
                "status": "running",
                "agent_mode": origin_mode,
                "simulated": is_sim,
                "message": (
                    "正在运行「AI + agent-desktop」演练模拟轨迹..."
                    if is_sim
                    else f"正在由 {settings.provider} ({settings.model}) 通过 agent-desktop 接管 Photoshop..."
                ),
                "timeout_seconds": timeout_seconds,
            },
        )

        bridge = self._build_bridge(settings, report)
        host_path = report.preferred_host.path if report.preferred_host else None
        outcome = self.vision_runner.run_takeover(
            photo_id=photo_id,
            original_path=original_path,
            rgb_preview=rgb_preview,
            params=params,
            settings=settings,
            bridge=bridge,
            host_app_path=host_path,
            output_psd_path=psd_abs,
            output_jpg_path=render_abs,
            instruction=instruction,
            overall_timeout_seconds=timeout_seconds,
        )

        if outcome.success:
            self._emit(
                "agent.ps.completed",
                {
                    "photo_id": photo_id,
                    "agent_mode": origin_mode,
                    "simulated": outcome.simulated,
                    "psd_path": self.paths.to_rel(outcome.psd_path) if outcome.psd_path else None,
                    "render_path": self.paths.to_rel(outcome.render_path),
                    "steps_count": len(outcome.steps),
                },
            )
            return AgentExecutionResult(
                engine_used="agent_ps",
                render_path=outcome.render_path,
                psd_path=outcome.psd_path,
                jsx_path=jsx_abs,
                fallback_triggered=False,
                fallback_reason=None,
                grading_json=params.model_dump(mode="json"),
                agent_mode=origin_mode,
                simulated=outcome.simulated,
                agent_steps=outcome.steps,
            )

        return self._fallback_to_builtin(
            photo_id=photo_id,
            rgb_preview=rgb_preview,
            params=params,
            render_abs=fallback_abs,
            jsx_abs=jsx_abs,
            faces=faces,
            reason=outcome.error_reason or "gui_agent_failed",
            message=f"GUI Agent 接管未完成（{outcome.message}），已触发 FR-303 安全降级至引擎 A。",
            agent_mode=origin_mode,
            simulated=outcome.simulated,
            agent_steps=outcome.steps,
        )

    def _fallback_to_builtin(
        self,
        *,
        photo_id: str,
        rgb_preview: np.ndarray,
        params: GradingParams,
        render_abs: Path,
        jsx_abs: Path,
        faces: list[dict[str, Any]] | None,
        reason: str,
        message: str,
        agent_mode: str = "jsx_hybrid",
        simulated: bool = False,
        agent_steps: list[dict[str, Any]] | None = None,
    ) -> AgentExecutionResult:
        grading_dict = self.builtin_engine.grade_and_render(
            rgb_preview,
            preset_id=params.preset_id,
            skip_artistic_grading=params.skip_artistic_grading,
            faces=faces,
            output_render_path=render_abs,
            custom_params=params,
        )
        self._emit(
            "agent.ps.fallback",
            {
                "photo_id": photo_id,
                "reason": reason,
                "message": message,
                "engine_used": "builtin",
                "agent_mode": agent_mode,
                "simulated": simulated,
            },
        )
        return AgentExecutionResult(
            engine_used="builtin",
            render_path=render_abs,
            psd_path=None,
            jsx_path=jsx_abs,
            fallback_triggered=True,
            fallback_reason=reason,
            grading_json=grading_dict,
            agent_mode=agent_mode,
            simulated=simulated,
            agent_steps=agent_steps or [],
        )


def open_psd_in_system(psd_path: Path) -> None:
    """FR-403 调用系统关联程序打开 `.psd` 工程文件。"""
    resolved = psd_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"PSD project file not found: {resolved}")
    sys_name = platform.system()
    if sys_name == "Darwin":
        subprocess.Popen(["open", str(resolved)])
    elif sys_name == "Windows":
        os.startfile(str(resolved))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(resolved)])
