# PixelFlow Studio PRD 任务拆解总览

> 基于 [docs/PRD.md](../PRD.md) (V2.2) 与 [docs/ARCHITECTURE.md](../ARCHITECTURE.md) 拆解。  
> **当前执行策略**：**优先完成并验证全部后端任务（B1–B6），确保核心算法、离线模型、图像渲染、RAW/EXIF 解析、环境自检与 API 契约在真实本机环境可行**；前端交互页面（F1–F4）暂缓开发，待后端验收通过后再启动。

---

## 1. 阶段与任务总览

### 第一部分：后端核心与可行性验证（当前执行范围）

| 任务编号 | 任务名称 | 对应 PRD 需求 | 所属模块 | 关键技术可行性验证点 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **B1** | 运行时环境与核心存储底座 | 2.2, 2.3, FR-105, NFR | `backend/app/core/`, `requirements.txt` | Python 3.11 `.venv` 依赖可安装性（含 `rawpy`/`onnxruntime`/`opencv`）；SQLite WAL 并发防锁；原子只读移动防覆盖；预留目录初始化 | 已完成并验证 |
| **B2** | 目录监听、EXIF/RAW 解码与物理归档 | FR-101, FR-103, NFR | `backend/app/watcher/` | `JPG/PNG/WebP/HEIC` 及 `ARW/CR2/CR3/NEF/RAF/DNG` 解析可行性；`watchdog` 大文件拷贝防抖；自移动死循环规避；EXIF 方向修正 WebP 缩略图 | 已完成并验证 |
| **B3** | 离线 AI 视觉分类与语义搜图底座 | FR-102, FR-404, NFR | `backend/app/classifier/` | 真实 ONNX 模型获取与推理（YuNet 人脸 + 轻量 CLIP/多语言语义向量）；CPU 单张推理 **< 100ms**；中英文搜图与阈值 `< 0.45` 分流 | 已完成并验证 |
| **B4** | 调色协议、AI 动态算参、LUT 与极速渲染 | FR-201, FR-202, FR-203, FR-301, NFR | `backend/app/grading/`, `assets/luts/` | 标准 `Grading JSON` 契约；5 套预设 + `.cube` 3D LUT 资产；直方图与人脸掩码动态算参；1080P **< 500ms**、24MP **< 1.5s** 渲染性能 | 已完成并验证 |
| **B5** | FR-300 环境自检与 Photoshop Agent 桥接 | FR-300, FR-302, FR-303, NFR | `backend/app/agent/` | **< 300ms** 异步探测本机 PS / Darktable / `agent-desktop` 及 macOS TCC 权限；`.jsx` 非破坏性图层脚本生成；30s 超时自动降级引擎 A | 已完成并验证 |
| **B6** | FastAPI 接口层、WS 事件总线与端到端验证 | FR-104, FR-401~404 (API), 2.1 | `backend/app/api/`, `main.py`, `tests/` | 拖拽改分类联动闭环、批量导出、直方图、搜图、WebSocket 推送；全链路自动化集成测试与 NFR 基准压测 | 已完成并验证 |

---

### 第二部分：前端桌面端（React + TypeScript + Tauri v2 联调版）

| 任务编号 | 任务名称 | 对应 PRD 需求 | 所属模块 | 依赖后端任务 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **F1** | Tauri v2 + React 基础框架与 Sidecar 宿主机 | 2.1, 3.3 | `frontend/`, `scripts/` | B6 | 已完成（Rust 二进制打包待安装 cargo 后验证） |
| **F2** | 三栏主工作台与瀑布流/网格相册 | FR-401 | `frontend/src/pages/`, `components/` | B1, B2, B6 | 已完成并接入联调 |
| **F3** | 交互修图检查器、滑动对比器与拖拽纠偏 | FR-104, FR-402, FR-403 | `frontend/src/components/` | B4, B6 | 已完成并接入联调 |
| **F4** | FR-300 自检弹窗、自定义分类配置与自然语言搜图 | FR-105, FR-300, FR-404 | `frontend/src/components/`, `pages/` | B3, B5, B6 | 已完成并接入联调 |

---

### 第三部分：远期跨端协同规划（Phase 5 Backlog）

* 保持 `.stignore`、`Inbox_Mobile/`、`.pixelflow/tasks/`、SQLite 相对路径设计等前置预留位。
* Android (Tauri v2 + Syncthing) 与 iOS (PWA + Cache API + 快捷指令) 在桌面端 V1 稳定后再立项实现。

---

## 2. 详细后端任务书

参见 [BACKEND_TASKS.md](BACKEND_TASKS.md)。
