"""桌面自动化层：负责 FR-300 环境自检、agent-desktop + VLM 视觉调度及 Photoshop .jsx 脚本编译。"""

from .agent_config import (
    AgentSettings,
    AgentSettingsUpdate,
    load_agent_settings,
    save_agent_settings,
    to_public_agent_settings,
)
from .desktop_agent import (
    AgentDesktopCLI,
    DesktopBridgeProtocol,
    MockDesktopSimulator,
    PhotoshopVisionAgentRunner,
)
from .env_check import (
    AgentDesktopInfo,
    EnvCheckReport,
    HostAppInfo,
    PermissionCheck,
    async_check_environment,
    check_environment,
)
from .executor import AgentExecutionResult, PhotoshopAgentExecutor, RunnerProtocol, SystemPsRunner, open_psd_in_system
from .jsx_compiler import compile_grading_to_jsx
from .vlm_client import VLMClient, VLMDecision

__all__ = [
    "AgentDesktopCLI",
    "AgentDesktopInfo",
    "AgentExecutionResult",
    "AgentSettings",
    "AgentSettingsUpdate",
    "DesktopBridgeProtocol",
    "EnvCheckReport",
    "HostAppInfo",
    "MockDesktopSimulator",
    "PermissionCheck",
    "PhotoshopAgentExecutor",
    "PhotoshopVisionAgentRunner",
    "RunnerProtocol",
    "SystemPsRunner",
    "VLMClient",
    "VLMDecision",
    "async_check_environment",
    "check_environment",
    "compile_grading_to_jsx",
    "load_agent_settings",
    "open_psd_in_system",
    "save_agent_settings",
    "to_public_agent_settings",
]
