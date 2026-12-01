"""引擎 B (`agent-desktop` 驱动 PS) 执行桥接与 FR-303 安全降级护栏。"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np

from app.core import WorkspacePaths
from app.grading import BuiltinGradingEngine, GradingParams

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


class PhotoshopAgentExecutor:
    """FR-302 & FR-303：执行 Photoshop `.jsx` 非破坏性渲染，超时 (>30s) 或异常时自动降级回引擎 A。"""

    def __init__(
        self,
        paths: WorkspacePaths,
        builtin_engine: BuiltinGradingEngine,
        *,
        runner: RunnerProtocol | None = None,
        env_checker: Callable[[], EnvCheckReport] | None = None,
        event_publisher: EventPublisher | None = None,
    ) -> None:
        self.paths = paths
        self.builtin_engine = builtin_engine
        self.runner = runner or SystemPsRunner()
        self.env_checker = env_checker or check_environment
        self.event_publisher = event_publisher

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.event_publisher is not None:
            try:
                self.event_publisher(event_type, payload)
            except Exception as exc:  # pragma: no cover
                logger.warning("Agent event emit error (%s): %s", event_type, exc)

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
    ) -> AgentExecutionResult:
        """
        尝试调度引擎 B (`agent-desktop` + Photoshop `.jsx`)；
        若未通过 FR-300 自检、执行超时或外部异常，无缝降级回引擎 A 输出有效预览成片。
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

        # 2. 编译 `.jsx` 脚本落盘（即使当前环境未装 PS，也能校验脚本可生成且可读）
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

        # 3. FR-300 环境强校验
        report = self.env_checker()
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
            )

        # 4. 锁定状态提示并执行 `.jsx`
        self._emit(
            "agent.ps.locked",
            {
                "photo_id": photo_id,
                "status": "running",
                "message": "Desktop Agent 正在操作 Photoshop",
                "timeout_seconds": timeout_seconds,
            },
        )

        host_path = report.preferred_host.path if report.preferred_host else None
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
            )
        except subprocess.TimeoutExpired:
            return self._fallback_to_builtin(
                photo_id=photo_id,
                rgb_preview=rgb_preview,
                params=params,
                render_abs=fallback_abs,
                jsx_abs=jsx_abs,
                faces=faces,
                reason="timeout",
                message=f"Photoshop 执行超过 {timeout_seconds:.0f} 秒超时，已自动降级使用引擎 A 完成渲染。",
            )
        except Exception as exc:
            return self._fallback_to_builtin(
                photo_id=photo_id,
                rgb_preview=rgb_preview,
                params=params,
                render_abs=fallback_abs,
                jsx_abs=jsx_abs,
                faces=faces,
                reason=f"execution_error:{exc}",
                message=f"Photoshop 执行异常 ({exc})，已自动降级使用引擎 A 完成渲染。",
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
