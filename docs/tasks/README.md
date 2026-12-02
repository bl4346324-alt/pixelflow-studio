# PixelFlow Studio PRD 任务拆解总览

> 基于 [docs/PRD.md](../PRD.md) (V2.2) 与 [docs/ARCHITECTURE.md](../ARCHITECTURE.md) 拆解。  
> **当前进度**：**后端核心（B1–B6）、桌面前端工作台（F1–F4）、VLM + `agent-desktop` 视觉接管闭环及多端打包前置配置已全部就绪**。详见 [多端打包指南](../PACKAGING.md)。

---

## 1. 阶段与任务总览

### 第一部分：后端核心与可行性验证

| 任务编号 | 任务名称 | 对应 PRD 需求 | 所属模块 | 关键技术可行性验证点 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **B1** | 运行时环境与核心存储底座 | 2.2, 2.3, FR-105, NFR | `backend/app/core/`, `requirements.txt` | Python 3.11 `.venv` 依赖可安装；SQLite WAL (`photo_renders` v2)；原子只读移动防覆盖；内置 6 类配置含 `宠物` | 已完成并验证 |
| **B2** | 目录监听、EXIF/RAW 解码与物理归档 | FR-101, FR-103, NFR | `backend/app/watcher/` | `JPG/PNG/WebP/HEIC` 及 `ARW/CR2/CR3/NEF/RAF/DNG` 解析（含小米自定义 Tag）；`watchdog` 防抖与自移动锁；全库 EXIF 重扫 | 已完成并验证 |
| **B3** | 离线 AI 视觉分类与语义搜图底座 | FR-102, FR-404, NFR | `backend/app/classifier/` |真实 `YuNet` + `SigLIP2 ONNX`；人宠防误判护栏 + `宠物` 分类；CPU 单张识别 **< 100ms**；中英文搜图与阈值分流 | 已完成并验证 |
| **B4** | 调色协议、AI 动态算参、LUT 与极速渲染 | FR-201, FR-202, FR-203, FR-301, NFR | `backend/app/grading/`, `assets/luts/` | 标准 `Grading JSON`；5 套预设卡片实时实图预览；33³ 联合 3D LUT；1080P **< 500ms**、24MP **< 1.5s** | 已完成并验证 |
| **B5** | FR-300 环境自检与 Photoshop Agent 桥接 | FR-300, FR-302, FR-303, NFR | `backend/app/agent/` | **< 300ms** 异步探测；`.jsx` 非破坏性图层脚本生成 + `agent-desktop` + VLM (`Gemini`/`Ollama`/`OpenAI 兼容`) GUI 接管兜底；30s 自动降级 | 已完成（模拟器全链路通过，Windows 真机待实测） |
| **B6** | FastAPI 接口层、WS 事件总线与端到端验证 | FR-104, FR-401~404 (API), 2.1 | `backend/app/api/`, `main.py`, `tests/` | 拖拽改分类联动、双引擎成品独立删除/保留、批量导出、直方图、搜图、WebSocket 与多端 CORS 就绪 | 已完成并验证 |

---

### 第二部分：前端桌面端与多端打包准备（React + TypeScript + Tauri v2）

| 任务编号 | 任务名称 | 对应 PRD 需求 | 所属模块 | 依赖后端任务 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **F1** | Tauri v2 + React 基础框架与多端打包底座 | 2.1, 3.3 | `frontend/src-tauri/`, `scripts/` | B6 | 已完成图标、PyInstaller 参数、Mac/Windows/Android 隔离配置（待目标机装 Rust/SDK 执行最终包构建） |
| **F2** | 三栏主工作台与瀑布流/网格相册 | FR-401 | `frontend/src/pages/`, `components/` | B1, B2, B6 | 已完成（含双引擎展开卡片与移动端响应式布局） |
| **F3** | 交互修图检查器、滑动对比器与拖拽纠偏 | FR-104, FR-402, FR-403 | `frontend/src/components/` | B4, B6 | 已完成并接入联调 |
| **F4** | FR-300 自检弹窗、自定义分类、搜图与 LAN 连接 | FR-105, FR-300, FR-404 | `frontend/src/components/`, `pages/` | B3, B5, B6 | 已完成（含 VLM 配置测试与 Android 局域网主机配置弹窗） |

---

### 第三部分：跨端打包与协同规划（桌面协同阶段 + Phase 5 Backlog）

* **已就绪能力（V1 局域网协同）**：Tauri v2 Android 目标隔离配置、桌面图标 + Android 自适应图标、手机端响应式视图、顶部 `📡 连接` 主机切换弹窗，以及 `python scripts/dev.py --lan` 局域网开放（Android APK 与手机浏览器可直连 Mac/Windows 电脑端图库、搜图与调色）。
* **Phase 5 Backlog**：Syncthing 点对点缩略图/成片同步与无电脑状态下的 Android 本地离线只读浏览（继续沿用预留的 `.stignore`、`Inbox_Mobile/`、`.pixelflow/tasks/`）。

---

## 2. 详细任务书与打包指引

* [后端任务书（BACKEND_TASKS.md）](BACKEND_TASKS.md)
* [macOS / Windows / Android 打包指南（PACKAGING.md）](../PACKAGING.md)
