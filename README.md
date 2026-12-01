# PixelFlow Studio

本地智能摄影工作流桌面应用：集成目录监听与归档、离线人脸与场景识别、AI 直方图动态调色（OpenCV + 3D LUT）以及 Photoshop / `agent-desktop` 自动化联动。

> 当前仓库处于**架构骨架阶段**，各模块仅包含结构定义与职责说明，尚未编写具体业务实现代码。

---

## 1. 技术栈与分层架构

| 层次 | 目录 | 核心技术 | 职责边界 |
| :--- | :--- | :--- | :--- |
| **桌面交互层** | `frontend/` | Tauri v2 + React + TypeScript + Rust | 三栏工作台 UI、瀑布流相册、原图/成片滑动对比、原生拖拽、Sidecar 进程管理 |
| **本地处理中枢** | `backend/` | Python 3.11 + FastAPI + WebSocket | REST API、事件推送总线、SQLite 元数据与状态管理、本地 AI 推理与图像渲染 |
| **自动化执行层** | `backend/app/agent/` | `agent-desktop` + Photoshop `.jsx` | FR-300 环境自检、桌面进程调度、Grading JSON 到 ExtendScript (`.jsx`) 编译与执行 |
| **开发与打包** | `scripts/` | Python 编排脚本 | 一键启动前后端联调、将 Python 后端打包为 Tauri Sidecar 可执行文件 |

详细系统架构图、数据流转与接口契约见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)；产品需求与协议文档见 [docs/PRD.md](docs/PRD.md)。

---

## 2. 目录结构

```text
pixelflow-studio/
├── frontend/                   # 桌面端交互层 (Tauri v2 + React + TypeScript)
│   ├── src/
│   │   ├── components/         # 核心 UI 组件 (三栏布局、瀑布流相册、原图/成片滑动对比器)
│   │   ├── pages/              # 页面视图 (主工作台、分类规则配置、环境自检引导弹窗)
│   │   ├── services/           # 本地 FastAPI 接口封装与 WebSocket 进度监听
│   │   └── types/              # Grading JSON 协议与照片元数据 TS 类型定义
│   ├── src-tauri/              # Tauri v2 Rust 桌面容器壳 (原生拖拽、Sidecar 进程拉起)
│   └── package.json
├── backend/                    # 本地智能处理中枢 (Python 3.11 + FastAPI)
│   ├── app/
│   │   ├── api/                # API 路由入口 (相册列表、触发调色、拖拽改分类、环境自检)
│   │   ├── core/               # SQLite 建表与版本迁移、config.yaml 解析、MD5 工具
│   │   ├── watcher/            # watchdog 目录监听、EXIF/RAW 解析、物理目录自动归档
│   │   ├── classifier/         # YuNet 人脸前置检测 + MobileCLIP ONNX 离线场景分类
│   │   ├── grading/            # AI 直方图动态算参、5 套调色方案、OpenCV + 3D LUT 渲染
│   │   ├── agent/              # FR-300 环境自检、agent-desktop 调度、PS .jsx 脚本编译器
│   │   └── main.py             # FastAPI 服务与 WebSocket 实时事件总线入口
│   ├── assets/
│   │   ├── luts/               # 预设 .cube 3D LUT 调色查找表文件
│   │   └── models/             # 本地离线 ONNX 模型权重 (如 mobileclip.onnx，不入 Git)
│   └── requirements.txt
├── scripts/
│   ├── dev.py                  # 一键同时启动 Python 后端与 Tauri 桌面端
│   └── build_sidecar.py        # 将 Python 后端打包为独立可执行文件供 Tauri 嵌入
├── docs/
│   ├── ARCHITECTURE.md         # 系统架构设计、模块边界与数据流说明
│   └── PRD.md                  # PRD 需求文档与协议说明 (待填充)
├── .gitignore
└── README.md
```

---

## 3. PS / Agent 环境配置说明（规划）

在后续接入 `FR-300` 环境自检与 Photoshop 联动模块时，需准备以下本地运行环境：

1. **基础运行时**
   - Python `3.11`（建议使用独立虚拟环境 `.venv`）
   - Node.js + pnpm/npm 与 Rust 工具链（用于 Tauri v2 桌面端开发与构建）
2. **离线模型与 LUT 资产准备**
   - 将离线 ONNX 模型权重（如 YuNet 人脸检测模型、`mobileclip.onnx`）放置于 `backend/assets/models/`（已被 `.gitignore` 忽略，避免大文件入库）。
   - 将预设 `.cube` 3D LUT 查找表文件放置于 `backend/assets/luts/`。
3. **Adobe Photoshop 与 `agent-desktop` 权限配置**
   - 本地安装 Adobe Photoshop（支持 ExtendScript `.jsx` 脚本调用）。
   - macOS 需为宿主桌面应用及 `agent-desktop` 授予**辅助功能 (Accessibility)** 与**自动化控制 (Automation)** 权限，确保可通过 FR-300 环境自检引导。
   - Windows 需确保 Photoshop COM/脚本执行路径可在命令行或自动化代理中正常拉起。

---

## 4. 启动指南（规划流程）

> 注：当前处于架构搭建阶段，以下脚本为后续实现后的标准入口：

- **本地开发联调**（同时拉起 FastAPI 后端与 Tauri 窗口）：
  ```bash
  python scripts/dev.py
  ```
- **打包 Sidecar 与桌面发行包**：
  ```bash
  python scripts/build_sidecar.py
  ```
