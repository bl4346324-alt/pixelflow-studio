# PixelFlow Studio

本地优先、原图只读的 AI 智能摄影工作流应用，支持 **macOS / Windows 桌面端**、**局域网移动端 Web UI** 与 **Android 随身协同 App**。

---

## 界面预览

### 桌面端工作台（瀑布流相册 & PS 交互式直方图对比精修）

![桌面端瀑布流相册与置顶交互直方图](docs/images/desktop-gallery.png)

![桌面端原图与引擎 A 滑动对比精修](docs/images/desktop-compare.png)

### 移动端随身协同（局域网 Web / Android 随身端）

| 移动端相册（按年月分类浏览） | 移动端大图预览（原图 / 成片切换与下载） |
| :---: | :---: |
| <img src="docs/images/mobile-gallery.png" alt="移动端相册" width="280" /> | <img src="docs/images/mobile-viewer.png" alt="移动端大图预览" width="280" /> |

---

## 1. 核心特性

### 零破坏物理归档与目录监听 (`FR-101` ~ `FR-105`)
- **自动监听与多格式解码**：持续监听图库内的 `Inbox_Mobile/` 收件箱，支持桌面端原生拖拽导入（`pixelflow://native-drop`）与增量扫描；原生解析 JPEG/PNG、主流相机 RAW（`rawpy`）与 HEIC/HEIF（`pillow-heif`）EXIF 元数据。
- **物理分级与分流隔离**：
  - 默认内置 6 类智能规则：**人像**、**自然风光**、**街拍**、**美食**、**宠物** 与自动隐藏并跳过艺术滤镜的 **截图与文档**（支持在「分类规则」弹窗自定义提示词与归档目录）。
  - 照片按 `YYYY-MM/<分类>/` 物理归档；低于置信度阈值（默认 `0.45`）自动分流至 `待确认/`。
  - 严守**原图物理只读**：SQLite 元数据（`library.db`）、缩略图、渲染成片、任务日志与工程文件全部隔离在图库 `.pixelflow/` 隐藏目录，永不覆盖原始底片。
- **EXIF 手动补录与再识别**：对缺失机内 EXIF 的图片支持手动补录参数，并可随时触发重新分类与归档。

### 完全离线本地 AI 视觉推理 (`FR-102` & `FR-404`)
- **两级离线分类流水线**：前置 **YuNet ONNX** 人脸面积占比检测 + **SigLIP2 (`siglip2-base` INT8 ONNX)** 中英文零样本提示词匹配，全程无需联网。
- **离线自然语言搜图**：入库时提取并持久化 768 维 L2 归一化图像特征向量，支持直接输入中文/英文自然语言检索图库（如“海边日落”、“手机聊天截图”）。

### PS 交互式影调直方图 + GPU 实时预览调色 (`FR-201`)
- **固定式交互直方图**（`InteractiveHistogram.tsx`）：
  - 置顶固定在右侧检查面板中，支持 **`RGB` / `亮度` / `R` / `G` / `B`** 五通道切换与阴影/高光溢出三角警示（支持 `<1%` 局部与 `>=1%` 明显溢出提示）。
  - 参照 Photoshop / Camera Raw 划分五大直觉拖拽区：**黑 (`blacks`) / 阴影 (`shadows`) / 曝光 (`exposure`) / 高光 (`highlights`) / 白 (`whites`)**，支持鼠标左右拖拽调色、双击单个区归零与顶部一键「归零」。
- **120fps 零延迟实时成片预览**：
  - 拖拽直方图或滑杆期间，前端通过 `histogramProjection.ts` 进行客户端增量影调推演，同时驱动 `LiveGradedImage.tsx`（**双缓冲 WebGL Fragment Shader** 为主，自动兼容 2D Canvas 与 CSS 降级）在对比视图和相册选中卡片上毫秒级实时渲染成片效果；
  - 拖拽过程与松手后通过节流合并队列同步 FastAPI 后端，以 OpenCV + 3D LUT + 人脸肤色保护完成高精度渲染。
- **5 套内置胶片与风光 3D LUT 预设**：
  - `日系空气感` (`airy_japanese`)
  - `柯达胶片感 (Portra)` (`kodak_portra`)
  - `通透风光 (Vivid)` (`vivid_landscape`)
  - `黑金电影感` (`black_gold`)
  - `高反差人文黑白` (`bw_contrast`)
  - 配合 10 项精细参数滑杆、LUT 强度混合、批量套用预设与一键导出成片。
- **原图 / 成片滑动对比视图**（`CompareView.tsx`）：
  - 根据图片真实宽高比自动对齐原图层与成片层，配合底部胶片缩略图带快速切换；
  - 支持按住 **`Space` 键** 或界面对比按钮瞬时查看无损只读原图，右侧直方图同步切换为只读原图直方图。

### 双模修图引擎与 Photoshop / `agent-desktop` 联动 (`FR-300` ~ `FR-303`)
- **引擎 A（内置极速引擎）**：OpenCV + `.cube` 3D LUT + 人脸掩码肤色保护，纯本地零外部依赖渲染。
- **引擎 B（Photoshop `.jsx` + `agent-desktop`）**：内置 `FR-300` 运行环境自检（探测 Adobe Photoshop / Darktable、macOS 辅助功能与自动化权限、`agent-desktop` CLI），可将调色协议编译为 ExtendScript (`.jsx`) 脚本并结合 VLM 视觉接管联动；宿主环境未就绪时自动平滑降级至引擎 A。

### 移动随身协同端（Android APK & 局域网 Web UI）
- **轻量化移动端视图**（`MobileAppView.tsx`）：窄屏/手机端自动切换为「相册 / 传电脑」两栏界面，支持手势左右滑动切换的大图轮播器、原图/成片切换、EXIF 详情查看、保存成片到手机，以及多选照片直传桌面端 `Inbox_Mobile/`。
- **Android 局域网本地桥接**：打包态桌面 Sidecar 默认监听 `0.0.0.0:8000` 并开启私有网络跨域放行；Android Tauri 外壳在 Rust 层内建本地回环 TCP 桥接器（`prepare_lan_bridge`）与明文网络配置，保障系统 WebView 在同 Wi-Fi / Tailscale 环境下稳定连接桌面端服务。

---

## 2. 界面（三栏工作台与交互约定）

主工作台是「顶栏 + 三栏 + 状态栏」的固定骨架（`frontend/src/styles/layout.css`），桌面端布局如下：

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│  品牌 / 图库路径（原图只读）   SigLIP2 离线搜图   操作 · 密度 · 快捷键      │
├──────────────┼────────────────────────────────────────┼─────────────────────┤
│ 左侧导航     │ 中央图库 / 对比精修                    │ 右侧检查器          │
│ Sidebar      │ GalleryView / CompareView              │ InspectorPanel      │
│ 选片漏斗     │ 瀑布流 / 等高网格 / 滑动对比           │ 直方图 / EXIF / 引擎│
├──────────────┴────────────────────────────────────────┴─────────────────────┤
│  状态栏 statusbar：库统计 · 当前动作 · 快捷键提示                           │
└─────────────────────────────────────────────────────────────────────────────┘
```

- **三栏折叠**：`[` 折叠左侧导航、`]` 折叠右侧检查器；折叠只切换布局类名，选片、筛选与调色数据流不变。窄屏按 `1280 / 1024` 依次收窄栏宽，`≤768px` 或 Android UA 自动切换为移动两栏视图（`MobileAppView.tsx`）。
- **界面密度（三档）**：`compact 紧凑 / comfortable 标准 / spacious 宽松`，由顶栏密度控件或快捷键 `1 / 2 / 3` 切换，持久化在 `localStorage` 的 `pf.density`，并通过 `html[data-density]` 覆盖导航行高、图库间距、检查器内距与正文字号/行高（`frontend/src/styles/tokens.css`）。仅展示层，不影响任何数据或评分。
- **键盘快捷键**：`?` 打开帮助层；`←`/`→` 切图、`↑`/`↓` 切换连拍组、`P` 精选、`X` 淘汰、`U` 重置、`E` 进入对比 / 切换 100% 核焦、`Space` 按住看原图、`Esc` 退出对比或关闭弹层。输入框、文本域、下拉框获得焦点时不触发。分组表与生效条件见 [docs/UI-GUIDE.md](docs/UI-GUIDE.md#3-键盘快捷键)。
- **空 / 加载 / 错误态**：统一由 `frontend/src/components/states/` 下的 `EmptyState` / `LoadingState` / `ErrorState` 承载；图库首屏用骨架屏、侧栏统计用紧凑骨架、检查器未选照片用空态，图库/侧栏/后端连接失败用错误态并提供重试。渲染期异常由 `ErrorBoundary` 兜底，可局部重试而不影响照片数据。
- **无障碍基线**：全局 `:focus-visible` 焦点环（2px `--focus-ring-color`、偏移 2px）、`prefers-reduced-motion` 降级、"跳到主内容" skip-link、弹窗 `role="dialog"` + `aria-modal` + 焦点陷阱与关闭后焦点还原；次要文字 `--text-muted` 已按 WCAG AA 校验（`bg-card` 5.45:1）。完整约定与待改文案见 [docs/UI-GUIDE.md](docs/UI-GUIDE.md)。

界面结构、样式分层与新增样式落点，统一以 [docs/UI-GUIDE.md](docs/UI-GUIDE.md) 为准；本次改版的优化项收益/成本排序见 [docs/OPTIMIZATION-AUDIT.md](docs/OPTIMIZATION-AUDIT.md)。

---

## 3. 技术栈与目录结构

| 层次 | 目录 | 核心技术 | 职责边界 |
| :--- | :--- | :--- | :--- |
| **桌面 & 移动容器** | `frontend/` | Tauri v2 + React + TypeScript + Rust + WebGL | 桌面三栏工作台、PS 交互直方图、GPU 实时对比视图、移动两栏协同、Rust 桥接与 Sidecar 生命周期管理 |
| **本地智能中枢** | `backend/` | Python 3.11+ + FastAPI + Uvicorn + SQLite + OpenCV | 目录监听、RAW/HEIF/EXIF 解析、YuNet + SigLIP2 推理、直方图动态算参、3D LUT 渲染、REST API 与 WebSocket |
| **自动化联动层** | `backend/app/agent/` | `agent-desktop` + Photoshop `.jsx` + VLM | 环境自检（`FR-300`）、Grading JSON 到 `.jsx` 编译、桌面 GUI/VLM 调度 |
| **开发与打包脚本** | `scripts/` & `.github/` | Python CLI + PyInstaller + GitHub Actions | 前后端联合开发、模型下载、Sidecar 打包、macOS/Windows/Android 三端构建与自动化发版 |

```text
pixelflow-studio/
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── TopBar.tsx                # 顶栏：SigLIP2 搜索、状态徽标、密度切换与快捷键入口
│   │   │   ├── Sidebar.tsx               # 图库视图筛选、分类统计、EXIF 年月时间轴、拖拽纠偏
│   │   │   ├── GalleryView.tsx           # 瀑布流/等高网格相册（支持选中卡片实时调色预览）
│   │   │   ├── CompareView.tsx           # 自适应比例原图/成片滑动对比视图 + Space 瞬时对照 + 胶片带
│   │   │   ├── InspectorPanel.tsx        # 置顶交互直方图、EXIF 编辑、双引擎切换与精细滑杆
│   │   │   ├── InteractiveHistogram.tsx  # 5 音调区 PS 交互式直方图 + 通道切换 + 溢出警示
│   │   │   ├── LiveGradedImage.tsx       # 双缓冲 WebGL / 2D Canvas 零延迟实时渲染器
│   │   │   ├── MobileAppView.tsx         # 移动端两栏视图 + 手势滑动大图轮播器 + 上传至 Inbox_Mobile
│   │   │   ├── Modals.tsx                # 连接引导、分类规则、环境自检、物理目录树等弹窗
│   │   │   ├── SdImportModal.tsx         # SD 卡自动去重导入状态、策略开关与手动补扫
│   │   │   ├── DensityToggle.tsx         # 三档界面密度切换（紧凑 / 标准 / 宽松）
│   │   │   ├── ShortcutHelp.tsx          # 键盘快捷键帮助层
│   │   │   ├── ErrorBoundary.tsx         # 渲染异常边界（保留错误详情并可局部重试）
│   │   │   └── states/                   # 空态 / 加载态（含骨架屏）/ 错误态统一组件
│   │   ├── pages/WorkspacePage.tsx       # 主状态中枢（80ms 节流合并队列、WebSocket 事件、键盘快捷键）
│   │   ├── hooks/                        # useDensity / useDialogA11y / useMobileViewport
│   │   ├── services/api.ts               # FastAPI / WebSocket 客户端与本地服务地址管理
│   │   ├── utils/histogramProjection.ts  # 拖拽期间客户端增量影调映射与直方图实时推演
│   │   ├── styles/                       # index.css 聚合入口 + tokens.css + 12 个分模块 CSS（见 UI-GUIDE）
│   │   └── types/pixelflow.ts            # 前后端共享元数据与调色参数类型定义
│   └── src-tauri/
│       ├── src/lib.rs                    # 桌面 Sidecar 拉起、原生文件拖拽事件、Android LAN 本地桥接
│       ├── tauri.conf.json               # Tauri 多端主配置
│       ├── tauri.macos.conf.json         # macOS 应用与签名配置
│       └── capabilities/                 # Tauri 权限配置
├── backend/
│   ├── app/
│   │   ├── api/                          # photos / grading / search / workspace / config / system 路由
│   │   ├── core/                         # SQLite 状态库、.pixelflow/config.yaml 规则、WorkspacePaths 只读校验
│   │   ├── watcher/                      # watchdog 监听、EXIF/RAW/HEIC 解析、物理目录归档
│   │   ├── classifier/                   # YuNet 人脸检测 + SigLIP2 ONNX 场景分类与搜图
│   │   ├── grading/                      # 动态算参、5 套 LUT 预设、OpenCV 渲染与协议定义
│   │   ├── agent/                        # FR-300 自检、.jsx 编译器、VLM 与桌面自动化执行器
│   │   ├── main.py                       # FastAPI 应用入口、SPA 静态兜底与 CORS 配置
│   │   ├── runtime.py                    # 图库生命周期与后台任务编排
│   │   └── sidecar_entry.py              # PyInstaller Sidecar 启动入口
│   ├── assets/
│   │   ├── luts/                         # 5 套内置 .cube 3D LUT 查找表
│   │   └── models/                       # 离线 ONNX 模型权重（不入 Git）
│   ├── tests/                            # pytest 自动化测试套件
│   ├── requirements.txt
│   └── requirements-dev.txt
├── scripts/
│   ├── dev.py                            # 一键拉起 FastAPI 后端 + Vite / Tauri 联调
│   ├── download_models.py                # 下载 YuNet 与 SigLIP2 INT8 ONNX 模型权重
│   ├── build_sidecar.py                  # PyInstaller 打包 Python 后端 Sidecar
│   ├── package_app.py                    # macOS / Windows / Android 跨端构建编排
│   ├── generate_icons.py                 # 生成桌面与 Android 自适应图标
│   └── verify_backend.py                 # 端到端链路与 NFR 耗时基准验证
├── docs/
│   ├── images/                           # README 桌面端与移动端界面预览截图
│   ├── ARCHITECTURE.md                   # 系统架构设计、模块边界与数据流说明
│   ├── UI-GUIDE.md                       # 界面结构、样式分层、密度/快捷键/状态态/a11y 与文案清单
│   ├── OPTIMIZATION-AUDIT.md             # 优化盘点：30 条收益/成本排序与实测基线
│   ├── PRD.md                            # 产品需求与协议说明
│   ├── PRD_V3.md                         # V3 迭代需求
│   ├── PRD_EPHEMERAL_LAN_SYNC.md         # 局域网协同同步需求
│   ├── PACKAGING.md                      # macOS / Windows / Android 详细打包与接入说明
│   └── tasks/                            # PRD 任务拆解与后端任务清单
└── .github/workflows/release.yml         # v* 标签触发的三端云端自动构建与 Release 发布
```

---

## 4. 快速开始（本地开发与联调）

### 4.1 基础依赖
- **Python 3.11+**：创建虚拟环境并安装开发测试依赖
  ```bash
  cd backend
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements-dev.txt
  cd ..
  ```
- **Node.js 20+ & pnpm**：安装前端依赖
  ```bash
  cd frontend && pnpm install && cd ..
  ```
- **Rust 工具链**（可选，仅运行 `--tauri` 桌面外壳或原生打包时需要）：参考 <https://rustup.rs/>。

### 4.2 下载离线 AI 模型权重
首次运行分类与以文搜图前，拉取 YuNet 与 SigLIP2 模型文件至 `backend/assets/models/`：
```bash
backend/.venv/bin/python scripts/download_models.py
```

### 4.3 启动本地联调
```bash
# 1. 标准模式：启动 FastAPI (127.0.0.1:8000) + Vite Web UI (http://127.0.0.1:1420)
python3 scripts/dev.py

# 2. 启动完整 Tauri 桌面外壳 + 后端热重载
python3 scripts/dev.py --tauri

# 3. 局域网联调模式：后端绑定 0.0.0.0:8000，终端将打印手机可访问的局域网 IP
python3 scripts/dev.py --lan

# 4. 指定自定义图库路径或更换端口
python3 scripts/dev.py --library-root ~/Pictures/MyAlbum --port 8001
```

> **提示**：若电脑上已打开安装版 `PixelFlow Studio` 桌面端，其内嵌 Sidecar 会占用默认的 `8000` 端口；运行源码联调前请先彻底退出桌面端，或追加 `--port 8001`。

---

## 5. 自动化测试与验证

```bash
# 1. 后端单元测试与接口测试
backend/.venv/bin/python -m pytest backend/tests -v

# 2. 前端 TypeScript 类型检查与生产构建
cd frontend && pnpm build && cd ..

# 3. Rust 宿主单元测试
cd frontend/src-tauri && cargo test && cd ../..

# 4. 真实 uvicorn 端到端冒烟与 NFR 性能基准
backend/.venv/bin/python scripts/verify_backend.py
```

---

## 6. 跨端构建与发布（macOS / Windows / Android）

仓库内置完整多端打包流水线，本地与 CI 均支持一键出包：

```bash
# 预检当前机器桌面与 Android 构建环境是否就绪
backend/.venv/bin/python scripts/package_app.py --target check

# 构建桌面安装包（macOS 输出自签名 .app 与 .dmg；Windows 输出 .exe 与 .msi）
backend/.venv/bin/python scripts/package_app.py --target desktop

# 构建 Android 协同端 APK（自动注入明文局域网连接配置）
backend/.venv/bin/python scripts/package_app.py --target android
```

- **GitHub Actions 自动发布**：推送 `v*` 标签或手动运行 `.github/workflows/release.yml` 即可并行编译 macOS、Windows 与 Android 安装包并挂载到 GitHub Releases。
- 完整环境配置、代码签名、Android Keystore 与手机连接排障说明见 [docs/PACKAGING.md](docs/PACKAGING.md)；系统架构与接口设计见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
