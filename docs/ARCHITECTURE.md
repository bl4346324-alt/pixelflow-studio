# PixelFlow Studio 系统架构设计

本文档描述 `pixelflow-studio` 的分层架构、模块职责边界、核心数据流与外部进程交互模型。

---

## 1. 总体架构视图

PixelFlow Studio 采用 **桌面容器（Tauri v2） + 本地智能 Sidecar（Python FastAPI）** 的单机混合架构：

```mermaid
flowchart TB
    subgraph Desktop["桌面端交互层 (frontend/)"]
        UI["Pages & Components\n主工作台 / 分类配置 / FR-300 自检弹窗"]
        Services["Services & Types\nREST Client + WebSocket 监听 + Grading JSON 类型"]
        Tauri["Tauri v2 Rust Shell (src-tauri/)\n原生文件拖拽 / Sidecar 生命周期管理"]
        UI --> Services
        UI <--> Tauri
    end

    subgraph Backend["本地智能处理中枢 (backend/app/)"]
        Main["main.py\nFastAPI 服务 + WebSocket 事件总线"]
        API["api/\n相册、调色、分类变更、环境自检路由"]
        Core["core/\nSQLite 迁移 / config.yaml / MD5"]
        Watcher["watcher/\nwatchdog 监听 / EXIF & RAW / 物理归档"]
        Classifier["classifier/\nYuNet 人脸检测 + MobileCLIP ONNX 分类"]
        Grading["grading/\nAI 直方图算参 / 5 套方案 / OpenCV + 3D LUT"]
        Agent["agent/\nFR-300 自检 / agent-desktop / PS .jsx 编译器"]

        Main --> API
        API --> Core
        API --> Grading
        API --> Agent
        Watcher --> Core
        Watcher --> Classifier
        Classifier --> Core
        Grading --> Core
        Main <--> Watcher
    end

    subgraph External["本地外部资源与资产"]
        Assets["backend/assets/\nluts (*.cube) + models (ONNX)"]
        Storage["本地磁盘\n源相册目录 + .pixelflow/ 缓存库 & SQLite"]
        PS["Adobe Photoshop + agent-desktop"]
    end

    Tauri -. "拉起 / 守护 Sidecar" .-> Main
    Services <-->|"HTTP REST + WS"| Main
    Classifier --> Assets
    Grading --> Assets
    Watcher <--> Storage
    Core <--> Storage
    Agent <--> PS
```

---

## 2. 核心业务数据流

### 2.1 自动入库与离线分类流 (`watcher` → `classifier` → `core` → `frontend`)

```mermaid
sequenceDiagram
    participant Disk as 监听目录
    participant Watch as watcher/
    participant Core as core/ (SQLite & MD5)
    participant Cls as classifier/ (YuNet + MobileCLIP)
    participant Bus as main.py (WebSocket)
    participant UI as frontend/

    Disk->>Watch: 新增/变更照片 (JPEG / RAW)
    Watch->>Watch: 解析 EXIF/RAW 元数据
    Watch->>Core: 计算 MD5 去重并校验归档规则
    Watch->>Disk: 物理目录自动归档
    Watch->>Cls: 提交图像进行离线推理
    Cls->>Cls: YuNet 人脸前置检测 -> MobileCLIP ONNX 场景分类
    Cls->>Core: 写入分类标签与照片元数据
    Core-->>Bus: 发布入库/分类进度事件
    Bus-->>UI: 推送刷新瀑布流相册
```

### 2.2 AI 调色与 Photoshop 联动流 (`frontend` → `grading` / `agent`)

```mermaid
sequenceDiagram
    participant UI as frontend/ (工作台 & 对比器)
    participant API as api/
    participant Grade as grading/ (OpenCV + 3D LUT)
    participant Agent as agent/ (.jsx 编译器)
    participant PS as Photoshop / agent-desktop

    UI->>API: 触发调色 (选定方案 / 照片 ID)
    API->>Grade: 读取原图与直方图分布
    Grade->>Grade: AI 动态算参生成 Grading JSON + 3D LUT 预览渲染
    Grade-->>UI: 返回成片预览供滑动对比器展示
    UI->>API: 发起精修导出 / PS 联动
    API->>Agent: 校验 FR-300 环境自检状态
    Agent->>Agent: 将 Grading JSON 编译为 PS .jsx 脚本
    Agent->>PS: 通过 agent-desktop 调度执行 .jsx
    PS-->>API: 回传执行结果并经 WebSocket 通知 UI
```

---

## 3. 模块职责边界

### 3.1 `frontend/` 桌面端交互层
- **`src/components/`**: 承担纯展示与局部交互，包括三栏工作台容器、瀑布流相册视图、原图/成片滑动对比器。
- **`src/pages/`**: 组合页面级状态，包含主工作台、分类规则配置页、FR-300 环境自检引导弹窗。
- **`src/services/`**: 统一封装与本地 FastAPI 的 HTTP 请求及 WebSocket 长连接进度订阅，避免组件直接耦合底层通信细节。
- **`src/types/`**: 维护与后端对齐的 TypeScript 类型契约（照片元数据、分类规则、Grading JSON 协议、WebSocket 事件负载）。
- **`src-tauri/`**: 提供原生系统能力封装，包括 OS 原生文件/目录拖拽事件透传、以及生产/打包态下 Python 后端 Sidecar 进程拉起与退出清理。

### 3.2 `backend/app/` 本地智能处理中枢
- **`main.py`**: FastAPI 应用工厂、生命周期钩子（初始化 SQLite、启动 `watcher`、注册路由）、以及全局 WebSocket 实时事件总线。
- **`api/`**: 仅负责请求参数校验、调用下层服务与响应序列化，涵盖相册查询、触发调色、拖拽改分类、FR-300 环境自检接口。
- **`core/`**: 基础设施层，提供 SQLite 建表与版本迁移、`config.yaml` 配置解析、文件 MD5 计算与 `.pixelflow/` 缓存目录定位。
- **`watcher/`**: 基于 `watchdog` 监听用户配置的相册目录，处理防抖、EXIF/RAW 元数据解析与物理目录自动归档。
- **`classifier/`**: 本地离线视觉推理管线，先通过 YuNet 进行人脸前置检测，再由 MobileCLIP ONNX 模型完成场景分类，结合用户规则输出目标分类。
- **`grading/`**: 调色引擎，基于图像直方图进行 AI 动态算参，管理 5 套调色方案预设，并通过 OpenCV 与 `.cube` 3D LUT 完成本地预览图渲染。
- **`agent/`**: 桌面自动化桥梁，负责 FR-300 运行环境自检、`agent-desktop` 调度，以及将标准 Grading JSON 编译为 Photoshop 可执行的 `.jsx` 脚本。

### 3.3 `scripts/` 开发与打包层
- **`scripts/dev.py`**: 本地开发单命令入口，并行拉起 Python FastAPI 后端与 Tauri 开发容器（替代 Docker 容器化方案）。
- **`scripts/build_sidecar.py`**: 将 `backend/` 打包为与目标平台三元组匹配的独立可执行文件，输出至 `frontend/src-tauri/binaries/` 供 Tauri Sidecar 嵌入。

---

## 4. 运行时存储规范与核心数据契约（对齐 PRD V2.2）

> 完整产品需求与指标约束见 [PRD.md](PRD.md)。以下为 `backend/app/core/` 与 `backend/app/watcher/` 必须严格遵守的本地存储边界。

### 4.1 用户图库根目录与 `.pixelflow/` 隔离工作区
原图严格遵循**只读与原子移动**原则，所有衍生资产均隔离写入用户根目录下的 `.pixelflow/`：

```text
<UserLibraryRoot>/
├── .stignore                 # [远期预留] Syncthing 过滤规则（默认忽略 RAW 原图与 .psd）
├── Inbox_Mobile/             # [远期预留] 移动端收件箱，桌面端在线时自动消费归档
├── YYYY-MM/                  # 按 EXIF 拍摄年月自动创建
│   ├── 人像/
│   ├── 自然风光/
│   ├── 街拍/
│   └── 美食/
├── 归档/
│   └── 截图与文档/           # 杂图隔离区，主时间轴默认隐藏
├── 待确认/                   # 分类置信度低于阈值（默认 0.45）的照片
└── .pixelflow/               # 隐藏衍生工作区
    ├── library.db            # SQLite 主索引库
    ├── config.yaml           # 分类规则、提示词与默认预设映射
    ├── thumbnails/           # 轻量 WebP 缩略图
    ├── renders/              # 当前生效的高清成片（JPG/WebP）
    ├── tasks/                # [远期预留] 跨端异步任务票据
    └── projects/             # agent-desktop 驱动 PS 生成的 .psd 工程
```

### 4.2 SQLite `photos` 主表契约边界
- **去重主键**：`id`（基于原图文件 MD5 哈希，防止重复入库）。
- **路径映射**：`original_path`、`thumb_path`、`render_path`、`psd_path` 均使用相对根目录路径，便于图库整体迁移。
- **分类与纠偏**：`category`、`confidence`，支持界面拖拽改分类后同步触发物理目录移动与默认预设重渲染（FR-104）。
- **双引擎调色状态**：`active_preset`、`active_engine`（`builtin` | `agent_ps`）、`grading_json`（唯一调色指令契约；引擎 B 超时超过 30 秒或异常时自动降级回引擎 A）。
- **拍摄元数据与离线搜图**：`exif_taken_at`、`camera_info`、`embedding`（CLIP 图像特征向量 BLOB，支撑 FR-404 离线自然语言搜图）。
