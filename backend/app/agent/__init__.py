"""桌面自动化层：负责 FR-300 环境自检、agent-desktop 调度及 Photoshop .jsx 脚本编译。"""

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

__all__ = [
    "AgentDesktopInfo",
    "AgentExecutionResult",
    "EnvCheckReport",
    "HostAppInfo",
    "PermissionCheck",
    "PhotoshopAgentExecutor",
    "RunnerProtocol",
    "SystemPsRunner",
    "async_check_environment",
    "check_environment",
    "compile_grading_to_jsx",
    "open_psd_in_system",
]
