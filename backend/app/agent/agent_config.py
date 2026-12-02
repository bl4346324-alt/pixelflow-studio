"""AI Agent 与 `agent-desktop` 隔离配置管理（保存在 `.pixelflow/agent_config.json`，受 `.gitignore` 保护）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

AgentProvider = Literal["gemini", "openai_compat", "ollama", "mock_demo"]

PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": "gemini-2.5-flash",
    },
    "ollama": {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen3-vl:2b",
    },
    "openai_compat": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "mock_demo": {
        "base_url": "",
        "model": "mock-desktop-simulator",
    },
}

HARDWARE_GUIDANCE: list[dict[str, str]] = [
    {
        "id": "gemini",
        "title": "Google Gemini 原生 API（推荐 · 零本地显存）",
        "model": "gemini-2.5-flash",
        "note": "不占用笔记本 RTX 3050 Ti 4GB 显存与 16GB 内存，Photoshop 保留全部 GPU 加速且界面定位最准。",
    },
    {
        "id": "ollama",
        "title": "本地 Ollama 极轻视觉模型（Windows 16GB + RTX 3050 Ti 4GB）",
        "model": "qwen3-vl:2b",
        "note": "4GB 显存与 PS 共存建议优先选 `qwen3-vl:2b`（约 1.9-2.5GB 显存）；`qwen3-vl:4b`/`qwen2.5vl:3b` 与 PS 同开较易触发共享内存降速。",
    },
    {
        "id": "openai_compat",
        "title": "OpenAI 兼容多模态接口",
        "model": "gpt-4o-mini / qwen-vl-max",
        "note": "支持填写 DashScope 千问 VL、OneAPI、OpenRouter 或自建 vLLM 服务地址。",
    },
    {
        "id": "mock_demo",
        "title": "无 Key 演练模式 (Simulator)",
        "model": "mock-desktop-simulator",
        "note": "无需 API Key，在界面完整演示 `snapshot -> screenshot -> click/press -> .psd` Agent 接管轨迹。",
    },
]


class AgentSettings(BaseModel):
    provider: AgentProvider = "gemini"
    model: str = "gemini-2.5-flash"
    base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    api_key: str = ""
    agent_desktop_path: str = ""
    photoshop_path: str = ""
    use_screenshots: bool = True
    headed_mode: bool = True
    max_steps: int = Field(default=16, ge=3, le=50)
    step_timeout_seconds: float = Field(default=10.0, ge=2.0, le=60.0)


class AgentSettingsUpdate(BaseModel):
    provider: AgentProvider | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    agent_desktop_path: str | None = None
    photoshop_path: str | None = None
    use_screenshots: bool | None = None
    headed_mode: bool | None = None
    max_steps: int | None = Field(default=None, ge=3, le=50)
    step_timeout_seconds: float | None = Field(default=None, ge=2.0, le=60.0)


def _mask_secret(secret: str) -> str:
    clean = secret.strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def get_agent_config_path(pixelflow_dir: Path) -> Path:
    return pixelflow_dir / "agent_config.json"


def resolve_effective_api_key(settings: AgentSettings) -> str:
    if settings.api_key.strip():
        return settings.api_key.strip()
    if settings.provider == "gemini":
        return (os.environ.get("PIXELFLOW_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if settings.provider in ("openai_compat", "ollama"):
        return (os.environ.get("PIXELFLOW_OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    return ""


def load_agent_settings(pixelflow_dir: Path) -> AgentSettings:
    cfg_path = get_agent_config_path(pixelflow_dir)
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            settings = AgentSettings.model_validate(raw)
        except Exception:
            settings = AgentSettings()
    else:
        settings = AgentSettings()

    if not settings.agent_desktop_path.strip():
        env_agent = os.environ.get("PIXELFLOW_AGENT_DESKTOP_PATH", "").strip()
        if env_agent:
            settings.agent_desktop_path = env_agent
    if not settings.photoshop_path.strip():
        env_ps = os.environ.get("PIXELFLOW_PHOTOSHOP_PATH", "").strip()
        if env_ps:
            settings.photoshop_path = env_ps
    return settings


def save_agent_settings(pixelflow_dir: Path, settings: AgentSettings) -> AgentSettings:
    cfg_path = get_agent_config_path(pixelflow_dir)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(settings.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp_path.replace(cfg_path)
    return settings


def to_public_agent_settings(settings: AgentSettings) -> dict[str, Any]:
    effective_key = resolve_effective_api_key(settings)
    data = settings.model_dump(mode="json", exclude={"api_key"})
    data["has_api_key"] = bool(effective_key)
    data["api_key_masked"] = _mask_secret(effective_key)
    data["key_source"] = "file" if settings.api_key.strip() else ("env" if effective_key else "none")
    data["provider_defaults"] = PROVIDER_DEFAULTS
    data["hardware_guidance"] = HARDWARE_GUIDANCE
    return data
