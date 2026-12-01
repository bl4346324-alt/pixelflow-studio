"""API 路由层：负责相册列表查询、触发调色、拖拽改分类、语义搜图、配置管理与 FR-300 环境自检接口。"""

from .config import router as config_router
from .grading import router as grading_router
from .photos import router as photos_router
from .search import router as search_router
from .system import router as system_router
from .workspace import router as workspace_router

__all__ = [
    "config_router",
    "grading_router",
    "photos_router",
    "search_router",
    "system_router",
    "workspace_router",
]
