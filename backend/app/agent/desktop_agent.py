"""基于 `vercel-labs/agent-desktop` 的 GUI 桌面代理封装与 VLM Observe-Think-Act 循环。"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import platform
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np
from PIL import Image

from app.core import WorkspacePaths
from app.grading import BuiltinGradingEngine, GradingParams

from .agent_config import AgentSettings
from .vlm_client import VLMClient, VLMDecision

logger = logging.getLogger(__name__)

EventPublisher = Callable[[str, dict[str, Any]], None]


@dataclass
class DesktopSnapshot:
    snapshot_id: str
    app_name: str
    elements: list[dict[str, Any]]
    raw_json: dict[str, Any] = field(default_factory=dict)

    def to_compact_text(self, max_items: int = 80) -> str:
        if not self.elements:
            return f"(snapshot={self.snapshot_id}, app={self.app_name}, 未识别到可访问性交互控件，请优先结合截图或快捷键)"
        lines = [f"snapshot_id={self.snapshot_id}, app={self.app_name}, elements={len(self.elements)}"]
        for el in self.elements[:max_items]:
            ref = el.get("ref_id") or el.get("ref") or el.get("id") or ""
            role = el.get("role") or el.get("type") or "Control"
            name = str(el.get("name") or el.get("title") or el.get("label") or "").strip().replace("\n", " ")[:60]
            val = str(el.get("value") or "").strip().replace("\n", " ")[:40]
            actions = el.get("available_actions") or el.get("actions") or []
            act_str = ",".join(str(a) for a in actions[:4]) if isinstance(actions, list) else str(actions)
            lines.append(f"{ref} | {role} | {name or '-'} | val={val or '-'} | actions=[{act_str}]")
        return "\n".join(lines)


class DesktopBridgeProtocol(Protocol):
    is_simulated: bool

    def open_document(self, original_path: Path, host_app_path: str | None = None) -> tuple[bool, str]: ...
    def snapshot(self, app_name: str) -> DesktopSnapshot: ...
    def screenshot_b64(self, tmp_path: Path, app_name: str | None = None) -> str | None: ...
    def click(self, ref: str) -> tuple[bool, str]: ...
    def type_text(self, ref: str, text: str) -> tuple[bool, str]: ...
    def set_value(self, ref: str, value: str) -> tuple[bool, str]: ...
    def press(self, keys: str) -> tuple[bool, str]: ...
    def focus_window(self, target: str) -> tuple[bool, str]: ...
    def launch_app(self, target: str) -> tuple[bool, str]: ...


def _flatten_ax_nodes(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, list):
        for item in node:
            _flatten_ax_nodes(item, out)
        return
    if not isinstance(node, dict):
        return
    ref = node.get("ref_id") or node.get("ref")
    if ref or node.get("role") or node.get("name"):
        out.append(node)
    for child_key in ("children", "elements", "nodes", "items"):
        if child_key in node:
            _flatten_ax_nodes(node[child_key], out)


def _encode_image_file_b64(path: Path, max_dim: int = 1280) -> str | None:
    if not path.is_file():
        return None
    try:
        with Image.open(path) as img:
            rgb = img.convert("RGB")
            w, h = rgb.size
            if max(w, h) > max_dim:
                rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=78)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


class AgentDesktopCLI:
    """`vercel-labs/agent-desktop` CLI 真实适配层（支持 HEADLESS / `--headed` 与 JSON 快照解析）。"""

    is_simulated = False

    def __init__(
        self,
        bin_path: str = "agent-desktop",
        *,
        headed: bool = True,
        cmd_timeout: float = 10.0,
    ) -> None:
        self.bin_path = bin_path
        self.headed = headed
        self.cmd_timeout = cmd_timeout

    def _run(self, args: list[str]) -> tuple[bool, str, dict[str, Any] | None]:
        cmd = [self.bin_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.cmd_timeout,
                check=False,
            )
        except Exception as exc:
            return False, f"Failed running {' '.join(cmd)}: {exc}", None

        raw_out = (proc.stdout or proc.stderr or "").strip()
        parsed: dict[str, Any] | None = None
        if raw_out.startswith("{"):
            try:
                val = json.loads(raw_out)
                if isinstance(val, dict):
                    parsed = val
            except Exception:
                parsed = None
        ok = proc.returncode == 0 and not (parsed and parsed.get("ok") is False)
        return ok, raw_out[:500], parsed

    def open_document(self, original_path: Path, host_app_path: str | None = None) -> tuple[bool, str]:
        resolved = str(original_path.resolve())
        sys_name = platform.system()
        try:
            if sys_name == "Windows":
                if host_app_path and Path(host_app_path).is_file():
                    subprocess.Popen([host_app_path, resolved])
                else:
                    os.startfile(resolved)  # type: ignore[attr-defined]
            elif sys_name == "Darwin":
                app = host_app_path or "Adobe Photoshop"
                subprocess.Popen(["open", "-a", app, resolved])
            else:
                subprocess.Popen(["xdg-open", resolved])
            return True, f"Dispatched open document: {original_path.name}"
        except Exception as exc:
            return False, f"Open document error: {exc}"

    def snapshot(self, app_name: str) -> DesktopSnapshot:
        ok, raw, parsed = self._run(["snapshot", "--app", app_name, "-i"])
        if not ok or not parsed:
            ok, raw, parsed = self._run(["snapshot", "-i"])
        if not parsed:
            return DesktopSnapshot(snapshot_id="unknown", app_name=app_name, elements=[], raw_json={"raw": raw})

        data = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
        snap_id = str(data.get("snapshot_id") or data.get("id") or "live")
        elements: list[dict[str, Any]] = []
        _flatten_ax_nodes(data.get("tree") or data.get("elements") or data.get("nodes") or data, elements)
        return DesktopSnapshot(snapshot_id=snap_id, app_name=app_name, elements=elements, raw_json=parsed)

    def screenshot_b64(self, tmp_path: Path, app_name: str | None = None) -> str | None:
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        args = ["screenshot", str(tmp_path)]
        if app_name:
            ok, _, _ = self._run([*args, "--app", app_name])
            if not ok or not tmp_path.is_file():
                self._run(args)
        else:
            self._run(args)
        return _encode_image_file_b64(tmp_path)

    def click(self, ref: str) -> tuple[bool, str]:
        args = ["click", ref]
        if self.headed:
            args.append("--headed")
        ok, raw, _ = self._run(args)
        return ok, raw

    def type_text(self, ref: str, text: str) -> tuple[bool, str]:
        ok, raw, _ = self._run(["type", ref, text])
        return ok, raw

    def set_value(self, ref: str, value: str) -> tuple[bool, str]:
        ok, raw, _ = self._run(["set-value", ref, value])
        return ok, raw

    def press(self, keys: str) -> tuple[bool, str]:
        ok, raw, _ = self._run(["press", keys])
        return ok, raw

    def focus_window(self, target: str) -> tuple[bool, str]:
        ok, raw, _ = self._run(["focus-window", target])
        return ok, raw

    def launch_app(self, target: str) -> tuple[bool, str]:
        ok, raw, _ = self._run(["launch", target])
        return ok, raw


class MockDesktopSimulator:
    """无 PS / 无 API Key 演练模拟器：模拟 `agent-desktop` AX 树快照与步进交互。"""

    is_simulated = True

    def __init__(self) -> None:
        self._step = 0

    def open_document(self, original_path: Path, host_app_path: str | None = None) -> tuple[bool, str]:
        return True, f"[Mock] 已只读加载原图上下文: {original_path.name}"

    def snapshot(self, app_name: str) -> DesktopSnapshot:
        self._step += 1
        elements = [
            {"ref_id": f"@sim{self._step}:e1", "role": "MenuItem", "name": "滤镜 (Filter) -> Camera Raw 滤镜...", "available_actions": ["press"]},
            {"ref_id": f"@sim{self._step}:e2", "role": "MenuItem", "name": "图层 -> 新建调整图层 -> 曝光度 / 曲线", "available_actions": ["press"]},
            {"ref_id": f"@sim{self._step}:e3", "role": "Button", "name": "确定 (Apply)", "available_actions": ["press"]},
            {"ref_id": f"@sim{self._step}:e4", "role": "MenuItem", "name": "文件 -> 导出 -> 导出为 JPG / 存储为 PSD", "available_actions": ["press"]},
        ]
        return DesktopSnapshot(snapshot_id=f"sim{self._step}", app_name=app_name or "Adobe Photoshop", elements=elements)

    def screenshot_b64(self, tmp_path: Path, app_name: str | None = None) -> str | None:
        return None

    def click(self, ref: str) -> tuple[bool, str]:
        return True, f"[Mock] agent-desktop click {ref}"

    def type_text(self, ref: str, text: str) -> tuple[bool, str]:
        return True, f"[Mock] agent-desktop type {ref} len={len(text)}"

    def set_value(self, ref: str, value: str) -> tuple[bool, str]:
        return True, f"[Mock] agent-desktop set-value {ref}={value}"

    def press(self, keys: str) -> tuple[bool, str]:
        return True, f"[Mock] agent-desktop press {keys}"

    def focus_window(self, target: str) -> tuple[bool, str]:
        return True, f"[Mock] agent-desktop focus-window {target}"

    def launch_app(self, target: str) -> tuple[bool, str]:
        return True, f"[Mock] agent-desktop launch {target}"


@dataclass
class VisionAgentOutcome:
    success: bool
    simulated: bool
    render_path: Path
    psd_path: Path | None
    steps: list[dict[str, Any]]
    error_reason: str | None = None
    message: str = ""


class PhotoshopVisionAgentRunner:
    """调度「VLM 多模态大脑 ↔ agent-desktop CLI」在 Photoshop 中执行 GUI 视觉精修与异常兜底。"""

    def __init__(
        self,
        paths: WorkspacePaths,
        builtin_engine: BuiltinGradingEngine,
        *,
        vlm_client: VLMClient | None = None,
        event_publisher: EventPublisher | None = None,
    ) -> None:
        self.paths = paths
        self.builtin_engine = builtin_engine
        self.vlm_client = vlm_client or VLMClient()
        self.event_publisher = event_publisher

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.event_publisher is not None:
            try:
                self.event_publisher(event_type, payload)
            except Exception as exc:  # pragma: no cover
                logger.warning("Vision agent event error (%s): %s", event_type, exc)

    @staticmethod
    def _build_goal_prompt(
        params: GradingParams,
        *,
        original_path: Path,
        output_psd_path: Path,
        output_jpg_path: Path,
        user_instruction: str | None,
    ) -> str:
        extra = f"\n用户附加指令: {user_instruction.strip()}" if user_instruction and user_instruction.strip() else ""
        return (
            f"在 Adobe Photoshop 中对照片完成非破坏性精修并导出:\n"
            f"- 只读原图路径 (严禁覆写!): {original_path.resolve()}\n"
            f"- 目标预设: {params.preset_name} ({params.preset_id})\n"
            f"- 关键参考参数: EV={params.exposure:+.2f}, Contrast={params.contrast:+.0f}, "
            f"Highlights={params.highlights:+.0f}, Shadows={params.shadows:+.0f}, "
            f"Temp={params.temperature:+.0f}, Vibrance={params.vibrance:+.0f}, LUT={params.lut_id or '无'}\n"
            f"- 可选工程输出路径 (.psd): {output_psd_path.resolve()}\n"
            f"- 必须导出的成片预览路径 (.jpg): {output_jpg_path.resolve()}{extra}"
        )

    @staticmethod
    def _guard_action_against_original(decision: VLMDecision, original_path: Path) -> str | None:
        orig_str = str(original_path.resolve()).lower()
        for candidate in (decision.text, decision.value):
            if candidate and orig_str in candidate.strip().lower():
                return "Blocked GUI action attempting to write onto read-only original photo path"
        return None

    def run_takeover(
        self,
        *,
        photo_id: str,
        original_path: Path,
        rgb_preview: np.ndarray,
        params: GradingParams,
        settings: AgentSettings,
        bridge: DesktopBridgeProtocol,
        host_app_path: str | None,
        output_psd_path: Path,
        output_jpg_path: Path,
        instruction: str | None = None,
        overall_timeout_seconds: float = 45.0,
    ) -> VisionAgentOutcome:
        t0 = time.monotonic()
        self.paths.ensure_not_original(output_psd_path, original_path)
        self.paths.ensure_not_original(output_jpg_path, original_path)
        output_jpg_path.parent.mkdir(parents=True, exist_ok=True)
        output_psd_path.parent.mkdir(parents=True, exist_ok=True)

        goal_prompt = self._build_goal_prompt(
            params,
            original_path=original_path,
            output_psd_path=output_psd_path,
            output_jpg_path=output_jpg_path,
            user_instruction=instruction,
        )

        history: list[dict[str, Any]] = []
        steps_trace: list[dict[str, Any]] = []

        # Step 0: 只读通知 PS 打开目标文件
        opened_ok, opened_msg = bridge.open_document(original_path, host_app_path)
        init_step = {
            "photo_id": photo_id,
            "step": 0,
            "max_steps": settings.max_steps,
            "action": "open_document",
            "thought": "以只读方式在 Photoshop 中唤起并加载原图上下文。",
            "target": original_path.name,
            "ok": opened_ok,
            "output": opened_msg,
            "simulated": bridge.is_simulated,
        }
        steps_trace.append(init_step)
        self._emit("agent.ps.step", init_step)

        if not bridge.is_simulated:
            time.sleep(0.8)

        temp_shot = self.paths.projects_dir / f".{photo_id}_agent_shot.png"
        app_query = "Adobe Photoshop"

        try:
            for step_idx in range(1, settings.max_steps + 1):
                if time.monotonic() - t0 > overall_timeout_seconds:
                    raise TimeoutError(f"Vision agent exceeded {overall_timeout_seconds:.0f}s budget")

                snap = bridge.snapshot(app_query)
                ax_summary = snap.to_compact_text()
                shot_b64 = (
                    bridge.screenshot_b64(temp_shot, app_query)
                    if settings.use_screenshots
                    else None
                )

                decision = self.vlm_client.decide_next_action(
                    settings,
                    goal_prompt=goal_prompt,
                    step_idx=step_idx,
                    max_steps=settings.max_steps,
                    history=history,
                    ax_snapshot_summary=ax_summary,
                    screenshot_b64=shot_b64,
                )

                guard_err = self._guard_action_against_original(decision, original_path)
                if guard_err:
                    step_rec = {
                        "photo_id": photo_id,
                        "step": step_idx,
                        "max_steps": settings.max_steps,
                        "action": decision.action,
                        "thought": decision.thought,
                        "target": decision.summary(),
                        "ok": False,
                        "output": guard_err,
                        "simulated": bridge.is_simulated,
                    }
                    steps_trace.append(step_rec)
                    self._emit("agent.ps.step", step_rec)
                    raise PermissionError(guard_err)

                if decision.action == "finish":
                    done_step = {
                        "photo_id": photo_id,
                        "step": step_idx,
                        "max_steps": settings.max_steps,
                        "action": "finish",
                        "thought": decision.thought,
                        "target": decision.message or "完成",
                        "ok": True,
                        "output": decision.message or "AI Agent 汇报完成",
                        "simulated": bridge.is_simulated,
                    }
                    steps_trace.append(done_step)
                    self._emit("agent.ps.step", done_step)

                    if bridge.is_simulated and not output_jpg_path.is_file():
                        # 演练模式下用引擎 A 同步产出可视成片用于演示界面效果，但不伪装真实 .psd
                        self.builtin_engine.grade_and_render(
                            rgb_preview,
                            preset_id=params.preset_id,
                            skip_artistic_grading=params.skip_artistic_grading,
                            faces=None,
                            output_render_path=output_jpg_path,
                            custom_params=params,
                        )
                    if not output_jpg_path.is_file() or output_jpg_path.stat().st_size == 0:
                        return VisionAgentOutcome(
                            success=False,
                            simulated=bridge.is_simulated,
                            render_path=output_jpg_path,
                            psd_path=output_psd_path if output_psd_path.is_file() else None,
                            steps=steps_trace,
                            error_reason="gui_agent_no_output_jpg",
                            message="AI Agent 结束但未检测到 PS 输出的成片 JPG，将自动降级引擎 A 兜底。",
                        )
                    return VisionAgentOutcome(
                        success=True,
                        simulated=bridge.is_simulated,
                        render_path=output_jpg_path,
                        psd_path=output_psd_path if output_psd_path.is_file() else None,
                        steps=steps_trace,
                        message=decision.message or "AI Agent 通过 agent-desktop 完成 PS 操作。",
                    )

                if decision.action == "fail":
                    fail_step = {
                        "photo_id": photo_id,
                        "step": step_idx,
                        "max_steps": settings.max_steps,
                        "action": "fail",
                        "thought": decision.thought,
                        "target": decision.message or "无法继续",
                        "ok": False,
                        "output": decision.message or "VLM returned fail",
                        "simulated": bridge.is_simulated,
                    }
                    steps_trace.append(fail_step)
                    self._emit("agent.ps.step", fail_step)
                    return VisionAgentOutcome(
                        success=False,
                        simulated=bridge.is_simulated,
                        render_path=output_jpg_path,
                        psd_path=None,
                        steps=steps_trace,
                        error_reason=f"gui_agent_fail:{decision.message or 'aborted'}",
                        message=decision.message or "AI Agent 主动中止操作。",
                    )

                ok, act_out = self._dispatch_bridge_action(bridge, decision, temp_shot, app_query)
                step_rec = {
                    "photo_id": photo_id,
                    "step": step_idx,
                    "max_steps": settings.max_steps,
                    "action": decision.action,
                    "thought": decision.thought,
                    "target": decision.summary(),
                    "snapshot_count": len(snap.elements),
                    "has_screenshot": bool(shot_b64),
                    "ok": ok,
                    "output": act_out,
                    "simulated": bridge.is_simulated,
                }
                steps_trace.append(step_rec)
                history.append({"step": step_idx, "action": decision.summary(), "ok": ok, "output": act_out[:160]})
                self._emit("agent.ps.step", step_rec)

                if not bridge.is_simulated:
                    time.sleep(0.25)

            return VisionAgentOutcome(
                success=False,
                simulated=bridge.is_simulated,
                render_path=output_jpg_path,
                psd_path=None,
                steps=steps_trace,
                error_reason="gui_agent_max_steps_reached",
                message=f"超过最大交互步数 ({settings.max_steps}) 仍未完成导出。",
            )
        except Exception as exc:
            return VisionAgentOutcome(
                success=False,
                simulated=bridge.is_simulated,
                render_path=output_jpg_path,
                psd_path=None,
                steps=steps_trace,
                error_reason=f"gui_agent_error:{exc}",
                message=str(exc),
            )
        finally:
            if temp_shot.is_file():
                try:
                    temp_shot.unlink()
                except OSError:
                    pass

    @staticmethod
    def _dispatch_bridge_action(
        bridge: DesktopBridgeProtocol,
        decision: VLMDecision,
        temp_shot: Path,
        app_query: str,
    ) -> tuple[bool, str]:
        act = decision.action
        if act == "click" and decision.ref:
            return bridge.click(decision.ref)
        if act == "type" and decision.ref and decision.text is not None:
            return bridge.type_text(decision.ref, decision.text)
        if act == "set_value" and decision.ref and decision.value is not None:
            return bridge.set_value(decision.ref, decision.value)
        if act == "press" and decision.keys:
            return bridge.press(decision.keys)
        if act == "focus_window":
            return bridge.focus_window(decision.target or app_query)
        if act == "launch":
            return bridge.launch_app(decision.target or app_query)
        if act == "screenshot":
            b64 = bridge.screenshot_b64(temp_shot, app_query)
            return bool(b64), "Captured visual screenshot" if b64 else "No screenshot produced"
        if act == "wait":
            secs = decision.wait_seconds or 1.0
            time.sleep(secs)
            return True, f"Waited {secs:.1f}s"
        return False, f"Invalid/incomplete action payload: {decision.summary()}"
