"""FastAPI 服务与 WebSocket 实时事件总线入口（架构占位，不含具体实现代码）。

预期职责边界：
1. 初始化 FastAPI 应用与生命周期钩子（SQLite 迁移、config.yaml 加载、Watcher 启停）。
2. 挂载 `api/` 下各业务路由模块（相册列表、调色触发、分类变更、FR-300 环境自检）。
3. 暴露 WebSocket 实时事件总线，向 Tauri 前端推送入库、分类、调色与 PS 执行进度。
"""
