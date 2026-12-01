# 后端任务详细拆解与可行性验收标准 (B1–B6)

本文档定义 `backend/` 各步任务的输入输出、模块契约、风险点与自动化验证标准。每一步均须通过本地真实运行与测试验证后再推进下一步。

---

## Task B1：运行时环境与核心存储底座 (`core/`)

### 1. 目标与范围
- 搭建 Python 3.11 独立虚拟环境 `backend/.venv`，固定并验证核心依赖安装可行性（重点验证 `rawpy`、`pillow-heif`、`onnxruntime`、`opencv-python-headless` / `opencv-python` 在当前平台的 wheel 兼容性）。
- 实现 `backend/app/core/`：
  - `paths.py`：图库根目录及 `.pixelflow/` 隐藏工作区定位、路径安全校验（防目录穿越）、原图路径严格禁止写入保护。
  - `config.py`：`config.yaml` 模型定义、首次初始化默认配置生成、运行时动态增删改查分类规则（FR-105）。
  - `database.py`：SQLite 建表与迁移（`WAL` 模式 + `busy_timeout` + 线程安全连接工厂），完整覆盖 PRD 2.3 `photos` 表字段及必要索引，同时兼容 `is_hidden_timeline`、`file_size`、`width`、`height`、`created_at`、`updated_at` 等查询字段。
  - `file_ops.py`：分块流式 MD5 哈希计算、跨卷安全原子移动、同名冲突安全重命名（不覆盖原图/已有图）。
  - `workspace.py`：初始化标准目录树（`Inbox_Mobile/`、`.stignore`、`待确认/`、`归档/截图与文档/`、`.pixelflow/{thumbnails,renders,tasks,projects}/`）。

### 2. 验收标准
- `backend/.venv` 中所有依赖可正常 `import`。
- 单测覆盖：目录初始化、SQLite 并发写入无锁死、`config.yaml` 读写与分类增改、MD5 去重与原子移动防同名覆盖。

---

## Task B2：目录监听、EXIF/RAW 解码与物理归档 (`watcher/`)

### 1. 目标与范围
- 实现 `metadata.py`：
  - 支持 `JPG/JPEG/PNG/WebP/HEIC` 及相机 RAW（`ARW/CR2/CR3/NEF/RAF/DNG`）格式识别。
  - 只读读取 EXIF 拍摄时间 `exif_taken_at`（无 EXIF 降级文件创建/修改时间）与 `camera_info`（相机型号、镜头、光圈、快门、ISO、分辨率、方向）。
  - 实现高质量图像解码器（用于 AI 推理缩略图、渲染输入与 WebP 缩略图生成）：JPG/PNG/WebP/HEIC 走 Pillow + EXIF Orientation 自动旋转；RAW 优先提取高速内嵌预览或 `rawpy` 解码（支持半尺寸快速解码用于缩略图/推理，全尺寸解码用于高清导出）。
- 实现 `archiver.py`：
  - 根据 EXIF 年月 + 分类标签计算目标物理路径（普通类别 -> `YYYY-MM/<分类>/`，待确认 -> `待确认/`，截图与文档 -> `归档/截图与文档/`）。
  - 生成轻量 WebP 缩略图至 `.pixelflow/thumbnails/<id>.webp`。
  - 完整入库流水线：扫描/导入单张或多张文件 -> MD5 去重 -> 解码与分类 -> 原子移动归档 -> 默认调色渲染 -> 写入 SQLite -> 发出事件回调。
- 实现 `service.py`：
  - 基于 `watchdog` 监听用户根目录（重点消费根目录直接放入的文件与 `Inbox_Mobile/`），忽略 `.pixelflow/` 与自身内部移动事件，带文件写入完成防抖（File-size stability debounce）。

### 2. 可行性验证点
- 真实验证 `HEIC`（macOS 原生或 `pillow-heif`）与 `RAW`（`rawpy`）读取路径；若无真实 RAW 样本文件，需验证 `rawpy` 库加载及异常降级保护，并用真实合成/含 EXIF JPG/PNG/WebP 跑通全流程。
- 实测 `watchdog` 实时监听文件拷贝入 `Inbox_Mobile/` 后自动触发防抖归档入库。

---

## Task B3：离线 AI 视觉分类与自然语言搜图底座 (`classifier/`)

### 1. 目标与范围
- 解决离线模型可行性：
  - 验证并下载/加载轻量级真实 ONNX 模型至 `backend/assets/models/`：
    1. **人脸检测**：OpenCV `YuNet` (`face_detection_yunet_2023mar.onnx`，~230KB)。
    2. **零样本图文匹配 & 自然语言搜图**：验证开源可离线运行的轻量 CLIP/多语言 CLIP ONNX 模型（支持图像向量编码 + 文本向量编码，**重点确保支持中文及英文语义检索**）。
- 实现 `detector.py`：
  - `YuNet` 人脸检测，输出人脸框列表、置信度、最大人脸面积占比与人脸掩码区域（同时供 Task B4 动态算参复用）。
  - 若存在清晰人脸且面积占比超过配置阈值（默认如 `0.025`），直接判定为 `人像`。
- 实现 `clip_engine.py` & `pipeline.py`：
  - 图像预处理与 ONNX 推理，提取 512 维（或模型对应维度）L2 归一化特征向量 `embedding`（存入 SQLite `BLOB`）。
  - 计算图像向量与 `config.yaml` 中所有分类文本提示词向量的余弦相似度，输出最高分类别与置信度分数（0.0–1.0）。
  - 额外结合截图特征辅助判断（如无相机 EXIF + 屏幕比例/UI 特征辅助融合，提升 `截图与文档` 识别准确率）。
  - 低于置信度阈值（默认 `0.45`）自动归入 `待确认/`。
  - 实现 FR-404 文本编码与 SQLite 向量余弦Top-K检索。
  - 若模型文件暂缺时提供明确的模型状态接口与一键拉取脚本（`scripts/download_models.py`），并确保在模型就绪后真实通过精度与耗时测试。

### 2. 验收标准
- 在当前机器 CPU 上实测单张图片分类推理耗时 **< 100ms**（满足 NFR）。
- 实测人脸图稳定识别为 `人像`，风景/街拍/美食/截图准确匹配对应分类，低相关性或模糊图低于阈值进 `待确认/`。
- 实测输入中文自然语言（如“日落大海”、“人物肖像”）可在 SQLite 向量库中正确召回对应图片。

---

## Task B4：调色协议、AI 动态算参、LUT 与极速渲染 (`grading/`)

### 1. 目标与范围
- 实现 `schema.py`：定义标准 `GradingParams` (`Grading JSON`) 数据模型，作为双执行引擎唯一输入契约：
  - 基础影调：`exposure`, `contrast`, `highlights`, `shadows`, `whites`, `blacks`
  - 色彩与白平衡：`temperature`, `tint`, `vibrance`, `saturation`
  - 局部增强：`clarity`, `sharpening`, `grain`
  - 曲线与分色：`rgb_curve`, `color_balance` (shadows/midtones/highlights), `hsl` (8 色相通道 H/S/L 偏移)
  - LUT：`lut_id`, `lut_intensity`
  - AI 保护与元数据：`skin_protection`, `is_grayscale`, `skip_artistic_grading`, `preset_id`, `ai_notes`
- 实现 `luts.py` & 生成 5 套科学 `.cube` 3D LUT（33x33x33）保存在 `backend/assets/luts/`：
  1. `airy_japanese`（日系空气感）
  2. `kodak_portra`（柯达胶片感）
  3. `vivid_landscape`（通透风光）
  4. `black_gold`（黑金电影感）
  5. `bw_contrast`（高反差人文黑白）
- 实现 `presets.py` & `auto_params.py`（FR-202）：
  - 分析原图亮度直方图（过曝高光比例、死黑阴影比例、平均亮度/动态范围）、灰世界平均色温偏移以及 `YuNet` 人脸掩码亮度，动态微调曝光补偿、阴影提亮、高光压低与 `skin_protection` 权重。
  - 若类别为 `截图与文档`：自动跳过艺术调色，仅做轻度锐化。
- 实现 `engine_builtin.py`（FR-301 引擎 A）：
  - 向量化 NumPy + OpenCV 实现：白平衡 -> 曝光/高光阴影/黑白阶映射 -> RGB 样条曲线 LUT -> HSL 8通道偏移 -> 色彩平衡 -> 3D LUT 三线性插值混合（带肤色保护遮罩）-> 微反差/锐化/胶片颗粒。
  - 同时提供快速预览模式（1080P 长边 <= 1920px）与全尺寸导出模式（支持 24MP）。

### 2. 验收标准
- 5 套预设均能渲染出视觉逻辑明显符合预期的成片，且支持预览缩略图生成。
- 实测性能达标（NFR）：
  - 1080P 预览图渲染耗时 **< 500ms**；
  - 2400 万像素（6000×4000）全尺寸渲染导出 **< 1.5s**。

---

## Task B5：FR-300 环境自检与 Photoshop Agent 桥接 (`agent/`)

### 1. 目标与范围
- 实现 `env_check.py`（FR-300）：
  - 并发/异步探测（实测总耗时 **< 300ms**）：
    1. `agent-desktop` 可执行文件/Python 包探测及版本读取；
    2. 宿主修图软件探测：macOS 通过 `/Applications` + `mdfind`、Windows 通过默认路径/注册表检测 Adobe Photoshop 与 Darktable 安装路径与版本；
    3. macOS 系统权限状态探测（Automation AppleEvents、Accessibility 辅助功能、Screen Recording 屏幕录制）并提供一键系统设置 Deep Link。
  - 返回前端自检徽章所需的标准结构（`ready` / `agent_missing` / `host_missing` / `permission_missing` 及可操作修复指引）。
- 实现 `jsx_compiler.py`（FR-302）：
  - 将标准 `Grading JSON` 编译为 Photoshop ExtendScript (`.jsx`) 脚本：
    - 强制原图只读打开后立即副本另存/隔离操作，**脚本内严格校验禁止写入原图路径**；
    - 锁定背景图层，按顺序创建非破坏性调整图层：**曝光度 (Exposure)**、**曲线 (Curves)**、**色彩平衡 (Color Balance)**、**色相/饱和度 (Hue/Saturation)**、**颜色查找 (Color Lookup 引用对应 `.cube`)**；
    - 自动另存 `.psd` 到 `.pixelflow/projects/` 并导出高清预览 JPG 到 `.pixelflow/renders/`。
- 实现 `executor.py`（FR-302 & FR-303）：
  - 抽象执行通道：主通道（macOS `osascript` / Windows COM）+ `agent-desktop` CLI / GUI 视觉兜底接口；
  - 30 秒超时保护 + 执行中状态事件回调 + 失败/超时自动无缝降级回引擎 A 完成渲染与落盘。

### 2. 验收标准
- 环境自检接口在本机实测耗时 **< 300ms**，能真实反映当前 macOS 未安装 Photoshop / `agent-desktop` 及权限状态。
- `.jsx` 编译器可为全部 5 套预设生成语法合法、路径转义安全的 ExtendScript 脚本，严禁写入原图路径。
- 通过 Mock 进程超时（>30s 或自定义短超时测试参数）与异常进程返回测试，验证引擎 B 失败后能 100% 自动回退至引擎 A 输出有效成片并通知 WebSocket 客户端。

---

## Task B6：FastAPI 路由、WebSocket 事件总线与端到端验证 (`api/`, `main.py`, `tests/`)

### 1. 目标与范围
- 实现 `main.py`：
  - FastAPI 应用生命周期（初始化根目录、SQLite 迁移、加载配置、后台异步运行 FR-300 自检、启动/停止 `watchdog` 监听）。
  - WebSocket `/ws/events` 事件总线（推送入库进度、分类完成、调色进度、PS Agent 锁定状态与降级提示）。
  - CORS、静态/受控文件安全访问接口（只读返回缩略图、成片与原图，禁止越权路径读取）。
- 实现 `api/` 路由：
  - `workspace.py`：设置/切换监听根目录、手工触发全量扫描、拖拽文件/文件夹路径批量导入（FR-101）。
  - `photos.py`：相册列表（按分类、年月、是否隐藏截图、引擎状态筛选与分页）、侧边栏聚合统计（全部、年月树、各分类计数、`待确认`、`截图与文档`）、单图详情、RGB 直方图数据（FR-402）、原图/缩略图/成片流式读取、拖拽改分类联动重渲染闭环（FR-104）、在 PS 中打开 `.psd`（FR-403）、批量导出（自定义分辨率/JPG 质量/EXIF 保留 - FR-403）。
  - `grading.py`：获取 5 套调色方案列表及预览图、AI 动态算参触发、微调 `Grading JSON` 实时渲染（支持引擎 A / 引擎 B 切换与降级）。
  - `search.py`：离线自然语言搜图（FR-404）。
  - `config.py`：自定义分类配置 CRUD（FR-105）。
  - `system.py`：FR-300 环境自检结果查询与刷新、权限设置跳转 URI 触发、健康检查。
- 编写完整自动化测试与压测脚本：
  - `backend/tests/`：覆盖全部单元测试、API 集成测试、拖拽改分类闭环测试、引擎 B 降级测试与 NFR 耗时基准测试。

### 2. 验收标准
- FastAPI 服务可稳定启动并通过 `TestClient` / 真实 HTTP + WebSocket 联调验证。
- 所有核心测试 100% 通过，输出实测性能指标报告（场景识别耗时、1080P 渲染耗时、24MP 渲染耗时、FR-300 自检耗时）。
