"""多模态 VLM 决策大脑客户端：支持 Google Gemini 原生 API、OpenAI 兼容接口（含本地 Ollama）与演练模拟器。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx

from .agent_config import PROVIDER_DEFAULTS, AgentSettings, resolve_effective_api_key

SYSTEM_INSTRUCTION = """你是 PixelFlow Studio 的桌面自动化视觉代理（Desktop GUI Agent），正在通过 `agent-desktop` 控制 Adobe Photoshop。
你的职责是在安全边界内逐步完成修图与导出任务：

严格规则：
1. 【原图绝对只读】严禁保存、覆盖、另存为到原始照片路径（original_path）。`.psd` 只能保存到 output_psd_path，预览 JPG 只能保存到 output_jpg_path。
2. 【动作格式】每次只返回一个 JSON 对象，字段如下：
{
  "thought": "简短说明你从当前截图/UI树看到了什么，为什么做这一步",
  "action": "click | type | set_value | press | focus_window | launch | wait | screenshot | finish | fail",
  "ref": "当 action 为 click/type/set_value 时填 UI 树里的 @snapshotID:eN 引用",
  "text": "当 action 为 type 时填输入文本",
  "value": "当 action 为 set_value 时填值",
  "keys": "当 action 为 press 时填快捷键，如 Ctrl+Shift+A / Return / Ctrl+Alt+Shift+S",
  "target": "当 action 为 focus_window 或 launch 时填目标窗口/应用名",
  "wait_seconds": 1.0,
  "message": "当 action 为 finish 或 fail 时填结果说明"
}
3. 若发现意外弹窗（如缺失字体、版权确认、欢迎页、未预期对话框），优先处理或关闭弹窗再继续任务；
4. 仅当已确认生成目标成片（或已保存到指定路径）后才返回 `"action": "finish"`；若无法完成返回 `"action": "fail"`。"""


@dataclass
class VLMDecision:
    thought: str
    action: str
    ref: str | None = None
    text: str | None = None
    value: str | None = None
    keys: str | None = None
    target: str | None = None
    wait_seconds: float | None = None
    message: str | None = None
    raw_text: str = ""

    def summary(self) -> str:
        parts = [self.action]
        if self.ref:
            parts.append(self.ref)
        if self.keys:
            parts.append(f"keys={self.keys}")
        if self.text:
            parts.append(f"text={self.text[:32]}")
        if self.value:
            parts.append(f"value={self.value[:24]}")
        if self.target:
            parts.append(f"target={self.target}")
        if self.message:
            parts.append(self.message[:48])
        return " | ".join(parts)


def _extract_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            text = text[brace_start : brace_end + 1]
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError("VLM response JSON is not an object")
    return obj


def _to_decision(obj: dict[str, Any], raw_text: str) -> VLMDecision:
    action = str(obj.get("action") or "fail").strip().lower()
    valid_actions = {
        "click",
        "type",
        "set_value",
        "press",
        "focus_window",
        "launch",
        "wait",
        "screenshot",
        "finish",
        "fail",
    }
    if action not in valid_actions:
        action = "fail"
    wait_raw = obj.get("wait_seconds")
    wait_val: float | None = None
    if wait_raw is not None:
        try:
            wait_val = max(0.2, min(5.0, float(wait_raw)))
        except Exception:
            wait_val = 1.0
    return VLMDecision(
        thought=str(obj.get("thought") or "").strip(),
        action=action,
        ref=str(obj["ref"]).strip() if obj.get("ref") else None,
        text=str(obj["text"]) if obj.get("text") is not None else None,
        value=str(obj["value"]) if obj.get("value") is not None else None,
        keys=str(obj["keys"]).strip() if obj.get("keys") else None,
        target=str(obj["target"]).strip() if obj.get("target") else None,
        wait_seconds=wait_val,
        message=str(obj["message"]).strip() if obj.get("message") else None,
        raw_text=raw_text,
    )


class VLMClient:
    """统一的多模态决策客户端，支持 Gemini / OpenAI 兼容 / Ollama / Mock 演练。"""

    def decide_next_action(
        self,
        settings: AgentSettings,
        *,
        goal_prompt: str,
        step_idx: int,
        max_steps: int,
        history: list[dict[str, Any]],
        ax_snapshot_summary: str,
        screenshot_b64: str | None = None,
    ) -> VLMDecision:
        if settings.provider == "mock_demo":
            return self._decide_mock_demo(
                step_idx=step_idx,
                goal_prompt=goal_prompt,
                ax_snapshot_summary=ax_snapshot_summary,
            )

        api_key = resolve_effective_api_key(settings)
        if settings.provider in ("gemini", "openai_compat") and not api_key:
            raise RuntimeError(f"{settings.provider} 未配置 API Key，请先在「Agent 自检与配置」中填写或切换至本地 Ollama / 演练模式")

        user_prompt = (
            f"当前进度: 第 {step_idx}/{max_steps} 步\n"
            f"任务目标:\n{goal_prompt}\n\n"
            f"最近历史动作:\n{json.dumps(history[-5:], ensure_ascii=False)}\n\n"
            f"当前 agent-desktop 可访问性树元素快照:\n{ax_snapshot_summary}\n\n"
            "请结合截图（如有）和 UI 元素引用，输出下一步 JSON 决策。"
        )

        if settings.provider == "gemini":
            return self._call_gemini(settings, api_key, user_prompt, screenshot_b64)
        return self._call_openai_compat(settings, api_key, user_prompt, screenshot_b64)

    def test_connection(self, settings: AgentSettings) -> dict[str, Any]:
        if settings.provider == "mock_demo":
            return {
                "ok": True,
                "provider": settings.provider,
                "model": settings.model,
                "detail": "演练模拟器就绪（不发起外部模型请求，可演示完整 Desktop Agent 步进流）。",
            }

        api_key = resolve_effective_api_key(settings)
        timeout = httpx.Timeout(12.0, connect=6.0)

        if settings.provider == "gemini":
            if not api_key:
                return {"ok": False, "provider": settings.provider, "model": settings.model, "detail": "缺少 Gemini API Key"}
            base = (settings.base_url or PROVIDER_DEFAULTS["gemini"]["base_url"]).rstrip("/")
            url = f"{base}/models/{settings.model}"
            with httpx.Client(timeout=timeout) as client:
                resp = client.get(url, params={"key": api_key})
            if resp.status_code == 200:
                data = resp.json()
                return {
                    "ok": True,
                    "provider": settings.provider,
                    "model": data.get("name", settings.model),
                    "detail": "Gemini API 连通正常，可用于视觉定位与 Photoshop Agent 调度。",
                }
            return {
                "ok": False,
                "provider": settings.provider,
                "model": settings.model,
                "detail": f"Gemini HTTP {resp.status_code}: {resp.text[:200]}",
            }

        # ollama / openai_compat
        default_base = PROVIDER_DEFAULTS.get(settings.provider, {}).get("base_url", "https://api.openai.com/v1")
        base = (settings.base_url or default_base).rstrip("/")
        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        with httpx.Client(timeout=timeout) as client:
            resp = client.get(f"{base}/models", headers=headers)
        if resp.status_code == 200:
            payload = resp.json()
            ids = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
            has_model = settings.model in ids if ids else True
            hint = (
                f"连通正常（已检测到模型 {settings.model}）"
                if has_model
                else f"服务连通，但列表未找到 `{settings.model}`，可用模型示例: {', '.join(str(x) for x in ids[:4])}"
            )
            return {
                "ok": True,
                "provider": settings.provider,
                "model": settings.model,
                "detail": hint,
            }
        return {
            "ok": False,
            "provider": settings.provider,
            "model": settings.model,
            "detail": f"HTTP {resp.status_code}: {resp.text[:200]}",
        }

    def _call_gemini(
        self,
        settings: AgentSettings,
        api_key: str,
        user_prompt: str,
        screenshot_b64: str | None,
    ) -> VLMDecision:
        base = (settings.base_url or PROVIDER_DEFAULTS["gemini"]["base_url"]).rstrip("/")
        url = f"{base}/models/{settings.model}:generateContent"

        parts: list[dict[str, Any]] = [{"text": user_prompt}]
        if screenshot_b64:
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": screenshot_b64}})

        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
                "maxOutputTokens": 600,
            },
        }

        with httpx.Client(timeout=httpx.Timeout(30.0, connect=8.0)) as client:
            resp = client.post(url, params={"key": api_key}, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")

        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini returned empty candidates: {data}")
        text_parts = [
            p.get("text", "")
            for p in candidates[0].get("content", {}).get("parts", [])
            if isinstance(p, dict) and p.get("text")
        ]
        raw_text = "\n".join(text_parts).strip()
        return _to_decision(_extract_json_object(raw_text), raw_text)

    def _call_openai_compat(
        self,
        settings: AgentSettings,
        api_key: str,
        user_prompt: str,
        screenshot_b64: str | None,
    ) -> VLMDecision:
        default_base = PROVIDER_DEFAULTS.get(settings.provider, {}).get("base_url", "https://api.openai.com/v1")
        base = (settings.base_url or default_base).rstrip("/")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        user_content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
        if screenshot_b64:
            user_content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{screenshot_b64}", "detail": "low"},
                }
            )

        payload: dict[str, Any] = {
            "model": settings.model,
            "temperature": 0.1,
            "max_tokens": 500,
            "messages": [
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": user_content},
            ],
        }
        if settings.provider == "openai_compat":
            payload["response_format"] = {"type": "json_object"}

        with httpx.Client(timeout=httpx.Timeout(40.0, connect=8.0)) as client:
            resp = client.post(f"{base}/chat/completions", headers=headers, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"VLM endpoint error ({resp.status_code}): {resp.text[:300]}")

        data = resp.json()
        raw_text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        if not raw_text:
            raise RuntimeError("VLM returned empty message content")
        return _to_decision(_extract_json_object(raw_text), raw_text)

    @staticmethod
    def _decide_mock_demo(
        *,
        step_idx: int,
        goal_prompt: str,
        ax_snapshot_summary: str,
    ) -> VLMDecision:
        has_cam_raw = "Camera Raw" in ax_snapshot_summary
        if step_idx == 1:
            return VLMDecision(
                thought="观察到 Adobe Photoshop 窗口已前置，准备通过快捷键唤醒 Camera Raw / 调整图层菜单开始非破坏性修图。",
                action="focus_window",
                target="Adobe Photoshop",
            )
        if step_idx == 2:
            # 从快照查找第一个按钮/菜单引用演示真实 ref 操作
            ref_match = re.search(r"(@[^\s|]+)", ax_snapshot_summary)
            first_ref = ref_match.group(1) if ref_match else "@mock:e1"
            return VLMDecision(
                thought=f"已定位 UI 树交互控件 {first_ref}（Camera Raw / 滤镜入口），通过 agent-desktop click 触发。",
                action="click" if has_cam_raw else "press",
                ref=first_ref if has_cam_raw else None,
                keys=None if has_cam_raw else "Ctrl+Shift+A",
            )
        if step_idx == 3:
            return VLMDecision(
                thought="Camera Raw / 调整面板已展开，结合目标调色参数应用影调与局部微反差，并按 Return 确认返回文档。",
                action="press",
                keys="Return",
            )
        if step_idx == 4:
            return VLMDecision(
                thought="主画布非破坏图层调整已完成，准备执行导出预览成片与保存 .psd 工程文件（严格隔离不覆写原图）。",
                action="press",
                keys="Ctrl+Alt+Shift+S",
            )
        return VLMDecision(
            thought="已完成演练流程中的窗口观察、菜单触发、参数确认与安全输出验证。",
            action="finish",
            message=f"演练模式已完成目标：{goal_prompt.splitlines()[0][:40]}",
        )
