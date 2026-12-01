"""Python 后端 Sidecar 打包脚本占位（不含具体实现代码）。

预期职责边界：
1. 将 `backend/app/main.py` 及其运行时依赖、静态资产打包为独立可执行文件。
2. 按当前宿主机的目标平台三元组 (Target Triple) 命名输出产物。
3. 将生成的 Sidecar 可执行文件放置到 `frontend/src-tauri/binaries/` 供 Tauri 嵌入分发。
"""
