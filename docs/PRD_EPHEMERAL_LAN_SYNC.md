# 产品需求文档（PRD）：局域网按需预览与临时协同处理

| 文档属性 | 内容说明 |
| :--- | :--- |
| **所属产品** | PixelFlow Studio（本地智能分类与双引擎 AI 修图工作台） |
| **需求模块** | 局域网手机文件按需预览、临时传输处理、成片回传与多端保存策略（`FR-500`） |
| **文档版本** | V1.0（局域网 MVP 落地版） |
| **适用网络** | 同一局域网（同 Wi-Fi / 路由器内网） |
| **覆盖端侧** | macOS / Windows 桌面端 + 局域网移动端 Web UI / Android 协同端 |
| **核心原则** | 预览不传原图、临时区物理隔离、手机签收后再清理、多端保存由用户自主决定 |

---

## 1. 背景与核心目标

### 1.1 场景痛点
当前 PixelFlow Studio 移动端上传照片至 `Inbox_Mobile/` 后，桌面端会立即将其永久归档入库。但在日常高频场景中，用户往往只想**借用电脑的算力和大屏精修手机里的某几张照片**，修完后传回手机发图，并不希望把所有临时处理的照片都长期占用电脑硬盘。

### 1.2 核心业务闭环
在同一局域网下，建立**“手机持有原图 → 电脑按需预览 → 触发传输至临时区处理 → 成片回传手机并签收 → 按策略删临时文件或双端归档”**的轻量闭环：

1. **轻量预览**：手机只推送缩略图与基础元数据，电脑端快速浏览，不提前传输大体积原图。
2. **按需传输**：用户在电脑端选中具体文件并触发处理时，才将原图传入电脑独立临时区。
3. **安全回传**：电脑处理完成后将成片传回手机；只有收到手机确认落盘的回执（`ACK`）后，电脑才执行清理。
4. **可控留存**：用户可在任务级或全局配置中选择“仅存手机”“双端保存成片”或“双端完整归档”。

---

## 2. 范围界定（MVP vs V2 演进）

| 能力项 | V1（局域网 MVP，本期落地） | V2（后续演进） |
| :--- | :--- | :--- |
| **网络环境** | 仅限同一局域网（复用现有 `0.0.0.0:8000` 与 Android LAN 桥接） | 支持跨网（Tailscale / Cloudflare Tunnel）与多地址自动探测 |
| **手机文件来源** | 手机端在协同页面选择一批照片进入“待预览池”，前端 Canvas 生成 ~320px 缩略图发给电脑 | Android 原生 `MediaStore` / `SAF` 直接读取整机相册索引 |
| **原图与成片传输** | 局域网标准 HTTP 上传/下载 + WebSocket 实时事件通知 | 大文件 4MB 分片断点续传 + Android 前台服务保活 |
| **修图引擎** | 优先接入引擎 A（OpenCV + 3D LUT 预设与精细调色） | 扩展支持引擎 B（Photoshop `.jsx` + `agent-desktop`） |
| **安全与清理** | `ACK` 签收后清理 + 桌面端启动扫描超时 24h 残余临时目录 | 扫码配对 + Bearer Token 鉴权 |

---

## 3. 目录隔离与数据模型规范

### 3.1 临时工作区物理目录规范
严守 PixelFlow Studio **原图只读与正式图库隔离**原则。所有未确认归档的临时协同文件统一存放在 `.pixelflow/ephemeral/` 下，严禁直接写入 `YYYY-MM/<分类>/` 或 `Inbox_Mobile/`：

```text
<library_root>/
└── .pixelflow/
    ├── library.db
    └── ephemeral/
        └── <job_id>/
            ├── thumb.jpg         # 手机推送的预览缩略图（~320px，30–60 KB）
            ├── source.<ext>      # 触发处理后由手机上传的完整原图
            └── result.jpg        # 电脑修图引擎生成的最终成片
```

### 3.2 任务状态机
每个临时协同任务严格按以下状态流转：

`PREVIEWING`（仅缩略图预览） → `REQUESTING_ORIGINAL`（电脑已请求原图） → `STAGED`（原图已入临时区） → `PROCESSING`（引擎渲染中） → `READY_TO_RETURN`（成片已生成，待手机拉取） → `ACKED`（手机已签收） → `CLEANED` / `ARCHIVED`（已按策略收尾）

> **异常状态**：任意步骤失败进入 `FAILED`（记录 `error_message`），不自动删除已完成的有效成片，允许重试或手动清理。

### 3.3 SQLite 数据表：`ephemeral_jobs`

| 字段名 | 类型 | 说明 |
| :--- | :--- | :--- |
| `job_id` | TEXT (PK) | 任务唯一 ID（UUID） |
| `client_asset_id` | TEXT | 手机端本地文件标识（用于匹配内存或本地相册文件） |
| `filename` | TEXT | 原始文件名（如 `IMG_4021.JPG`） |
| `file_size` | INTEGER | 原图字节数 |
| `source_sha256` | TEXT (Nullable) | 原图内容哈希（上传完成后写入，用于幂等去重与校验） |
| `result_sha256` | TEXT (Nullable) | 成片内容哈希（供手机端下载后校验完整性） |
| `status` | TEXT | 当前状态机值（`PREVIEWING` ~ `CLEANED` / `ARCHIVED` / `FAILED`） |
| `save_policy` | TEXT | 保存策略：`mobile_only` / `both_render` / `both_full` |
| `preset_id` | TEXT (Nullable) | 选用的调色预设 ID |
| `grading_json` | TEXT (Nullable) | 自定义调色参数 JSON |
| `thumb_path` | TEXT | 缩略图相对路径 |
| `source_path` | TEXT (Nullable) | 临时原图相对路径 |
| `result_path` | TEXT (Nullable) | 临时成片相对路径 |
| `archived_photo_id` | TEXT (Nullable) | 若策略为 `both_full`，记录正式入库后的 `photos.id` |
| `created_at` | DATETIME | 创建时间 |
| `updated_at` | DATETIME | 最近更新时间（用于 24h 残余任务兜底清理判断） |

---

## 4. 功能需求详述（FR-500）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-501** | **手机轻量缩略图推送** | `P0` | 1. 手机端（`MobileAppView.tsx`）新增“协同预览”标签/入口，支持多选照片加入待处理队列。<br>2. 手机端在本地通过 Canvas 生成最大边 `320px` 的 JPEG 缩略图并上报文件名与体积，**原始 `File` 保留在手机端暂不上传**。<br>3. 后端保存缩略图至 `.pixelflow/ephemeral/<job_id>/thumb.jpg` 并广播 `ephemeral.preview_added` 事件。 |
| **FR-502** | **电脑端手机预览池** | `P0` | 1. 桌面端左侧栏新增“手机临时预览”视图，实时展示手机推送的缩略图列表与任务状态徽章。<br>2. 用户可勾选单张或多张照片，在操作栏配置**调色预设**与**保存策略**（默认 `仅存手机`），点击“传原图并处理”。 |
| **FR-503** | **按需拉取原图与临时处理** | `P0` | 1. 电脑端点击处理后，后端通过现有 `/ws/events` 广播 `ephemeral.need_original` 事件（携带 `job_id` 与 `client_asset_id`）。<br>2. 手机端监听到该事件后，自动将对应原图上传至电脑临时目录。<br>3. 原图落盘后，后端自动调用引擎 A（OpenCV + 3D LUT）完成渲染并输出 `result.jpg`，更新状态为 `READY_TO_RETURN` 并广播 `ephemeral.result_ready`。 |
| **FR-504** | **成片回传与安全签收（ACK）** | `P0` | 1. 手机端收到 `ephemeral.result_ready` 后，自动或一键拉取成片并保存至手机本地（Web 端触发下载，Android 端写入本地相册目录）。<br>2. 手机端确认文件大小/哈希无误后，调用 `ACK` 接口通知电脑“已签收”。<br>3. 若处理期间手机熄屏断连，重新连上 `/ws/events` 后自动查询 `READY_TO_RETURN` 队列并补发下载，避免丢失成片。 |
| **FR-505** | **多端保存策略与临时文件清理** | `P0` | 电脑端收到手机 `ACK` 后，严格按 `save_policy` 执行收尾：<br>• **`mobile_only`（仅存手机）**：彻底删除 `.pixelflow/ephemeral/<job_id>/` 整个目录，电脑不留任何原图或成片。<br>• **`both_render`（双端保存成片）**：将 `result.jpg` 移动至电脑配置的导出目录，随后删除临时原图与临时目录。<br>• **`both_full`（双端完整归档）**：将临时原图转入现有正式归档流程（AI 分类 + 迁入 `YYYY-MM/<分类>/` + 保留成片与元数据），再清理临时目录。 |
| **FR-506** | **残余临时文件兜底清理** | `P1` | 1. 桌面端启动（`AppRuntime.startup`）时扫描 `ephemeral_jobs`，筛选超过 24 小时仍未完结的残留任务。<br>2. 在桌面端顶部或临时预览页提供“一键清理残留临时文件”入口，防止异常退出导致磁盘空间泄漏。 |

---

## 5. 核心接口与 WebSocket 事件约定

### 5.1 REST API（注册于 `backend/app/api/ephemeral.py`）

| 方法与路径 | 调用方 | 职责说明 |
| :--- | :--- | :--- |
| `POST /api/ephemeral/preview` | 手机端 | 上传缩略图、文件名、体积与 `client_asset_id`，创建 `PREVIEWING` 任务并返回 `job_id` |
| `GET /api/ephemeral/jobs` | 电脑/手机端 | 获取临时任务列表（支持按 `status` 筛选，如手机重连后拉取 `READY_TO_RETURN`） |
| `GET /api/ephemeral/jobs/{job_id}/thumb` | 电脑端 | 获取缩略图文件流 |
| `POST /api/ephemeral/jobs/{job_id}/request-original` | 电脑端 | 提交 `preset_id`、`grading_json`、`save_policy`，触发 `ephemeral.need_original` 事件 |
| `POST /api/ephemeral/jobs/{job_id}/upload-original` | 手机端 | 上传完整原图至临时目录，校验后自动触发引擎 A 渲染 |
| `GET /api/ephemeral/jobs/{job_id}/result` | 手机端 | 下载处理完成的高清成片 |
| `POST /api/ephemeral/jobs/{job_id}/ack` | 手机端 | 上报签收成功（可附带 `result_sha256` 校验），触发电脑端按策略删除临时文件或正式归档 |
| `DELETE /api/ephemeral/jobs/{job_id}` | 电脑/手机端 | 手动取消任务并立即清理对应的临时目录 |

### 5.2 WebSocket 事件（复用 `/ws/events`）

| 事件类型（`type`） | 触发时机 | 关键载荷（`payload`） |
| :--- | :--- | :--- |
| `ephemeral.preview_added` | 手机推送新缩略图后 | `{ job_id, filename, status }` |
| `ephemeral.need_original` | 电脑点击“传原图并处理”后 | `{ job_id, client_asset_id, filename }` |
| `ephemeral.status_changed` | 任务进入 `STAGED` / `PROCESSING` / `CLEANED` / `ARCHIVED` / `FAILED` | `{ job_id, status, save_policy, error? }` |
| `ephemeral.result_ready` | 电脑渲染完成可回传时 | `{ job_id, filename, result_sha256, download_url }` |

---

## 6. MVP 分步实施计划

| 阶段 | 涉及模块 | 核心交付内容 |
| :--- | :--- | :--- |
| **Step 1：后端底座** | `backend/app/api/ephemeral.py`<br>`backend/app/main.py`<br>`backend/app/core/` | 建立 `ephemeral_jobs` 表与 `.pixelflow/ephemeral/` 目录管理，实现 8 个基础 REST API 与 WebSocket 广播 |
| **Step 2：手机协同端** | `frontend/src/components/MobileAppView.tsx`<br>`frontend/src/services/api.ts` | 新增“协同预览”队列、Canvas 本地缩略图压缩上报、监听 `need_original` 自动传原图、监听 `result_ready` 拉取成片并发送 `ACK` |
| **Step 3：电脑工作台** | `frontend/src/components/Sidebar.tsx`<br>`frontend/src/pages/WorkspacePage.tsx` | 左侧栏新增“手机临时预览”视图，展示缩略图列表、保存策略选择器、预设选择与“传原图并处理”进度反馈 |
| **Step 4：引擎串联** | `backend/app/api/ephemeral.py`<br>`backend/app/grading/` | 原图入临时区后直接调用引擎 A 完成调色渲染并输出成片，广播回传通知 |
| **Step 5：策略收尾与清理** | `backend/app/api/ephemeral.py`<br>`backend/app/runtime.py` | 跑通 `mobile_only` / `both_render` / `both_full` 三种 `ACK` 收尾分支，补齐启动时 24h 残余临时目录扫描提示 |

---

## 7. 非功能性需求与验收标准

### 7.1 性能与可靠性指标
- **预览零负担**：手机推送 20 张照片缩略图至电脑展示，总传输体积应 **< 1.5 MB**，电脑端秒级出图。
- **同局域网处理耗时**：单张 15–30 MB 照片在同 Wi-Fi 下“传原图 → 引擎 A 渲染 → 回传成片”端到端耗时 **< 5 秒**。
- **零误删底线**：未收到手机 `ACK` 前，电脑严禁删除临时目录中的 `result.jpg`；收到 `mobile_only` 的 `ACK` 后，临时目录删除成功率 100%。

### 7.2 MVP 核心验收清单
1. **预览不落原图**：手机选择 10 张照片推送预览后，检查电脑 `.pixelflow/ephemeral/` 目录，仅存在缩略图文件，无任何原图文件。
2. **仅存手机清理彻底**：选择 `mobile_only` 处理并回传 1 张照片，手机成功保存成片后，电脑端对应 `<job_id>` 临时目录已彻底删除，正式图库无新增记录。
3. **双端保存准确落地**：分别验证 `both_render`（电脑导出目录出现成片且临时原图已删）与 `both_full`（原图已归档至 `YYYY-MM/<分类>/` 且临时目录已清理）。
4. **断连补传不丢片**：电脑渲染期间断开手机 Wi-Fi，确认电脑临时区成片保持 `READY_TO_RETURN` 未被删除；手机恢复连接后自动拉取成片并完成 `ACK` 清理。
