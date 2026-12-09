# PixelFlow Studio 优化盘点（T-20261209-001）

**总览（5 行内）**：基线 `57805ca`（v0.3.0）上，前端 12,063 行 TS/TSX + 4,830 行 CSS，后端 12,370 行 Python；本次盘点共 **30 条可执行优化项**，其中 **22 条【快赢】**（≤1 人日、低风险）、**8 条【长线】**，按「收益 ÷ 成本」降序排列。收益集中在三处：图库全量渲染与 WS 事件全量刷新、后端重复解码/查询/串行批处理、以及可访问性与样式体系余量。所有条目均给出真实文件与行号（已用 `grep -n` / `sed -n` 逐条核对，行号基于本分支 `feat/opt-ui-revamp` 当前代码）；关键收益条目同时引用钦天监 main@57805ca 实测基线（生产构建、ego-lite Chromium 158、M5、1470×900、临时图库 505 张），测量口径见文末。

| 模块 | 文件 / 目录 | LOC |
| --- | --- | ---: |
| 前端页面 | `frontend/src/pages/WorkspacePage.tsx` | 1,812 |
| 前端组件 | `frontend/src/components/**`（15 个组件） | 7,901 |
| 前端样式 | `frontend/src/styles/**`（14 个文件，已拆分） | 4,830 |
| 前端服务/工具/Hook | `frontend/src/{services,utils,hooks}` | 1,423 |
| 后端 API | `backend/app/api/**` | 2,178 |
| 后端核心/DB | `backend/app/{core,main.py,runtime.py}` | 1,864 |
| 后端监听/导入 | `backend/app/watcher/**`（含 `sd_monitor.py` 1,465） | 2,560 |
| 后端分类/调色/选片 | `backend/app/{classifier,grading,culling}` | 2,403 |
| 后端 Agent/鉴权 | `backend/app/{agent,auth}` | 3,304 |

**统计**：发现项 30 条 ｜ 快赢 22 条 ｜ 长线 8 条 ｜ 覆盖前端 20 条、后端 10 条；其中第 01 条（对比度）已在本分支修复。排序索引见下表，详细条目在后文。

| # | 标签 | 条目 | 收益 | 成本 | 收益/成本 |
| ---: | --- | --- | ---: | ---: | ---: |
| 01 | 快赢 | 次要文字 `--text-muted` 对比度不足 4.5:1（本分支已修复） | 4 | 1 | 4.00 |
| 02 | 快赢 | `/api/sd-import/status` 单发 160.8ms，启动即调用 | 3 | 1 | 3.00 |
| 03 | 快赢 | 首屏请求编排：125 张缩略图 + 6 个预设预览并发互相挤占 | 5 | 2 | 2.50 |
| 04 | 快赢 | 缩略图缺宽高占位与异步解码，冷滚掉帧 | 4 | 2 | 2.00 |
| 05 | 快赢 | WebSocket 事件触发 7 个接口全量刷新 | 4 | 2 | 2.00 |
| 06 | 快赢 | `requestJson` 无超时/取消，请求悬挂即永久 loading | 4 | 2 | 2.00 |
| 07 | 快赢 | 直方图接口每次选中都重复解码两张图 | 4 | 2 | 2.00 |
| 08 | 快赢 | 卡片渲染内 `presets.find` 与 URL 计算未缓存 | 2 | 1 | 2.00 |
| 09 | 快赢 | 扫码 280ms 轮询 + 配对 5s 轮询无统一调度 | 2 | 1 | 2.00 |
| 10 | 快赢 | 版本号漂移与死代码/占位文件清理 | 2 | 1 | 2.00 |
| 11 | 快赢 | 上传多文件串行，单张失败即中断整批 | 3 | 2 | 1.50 |
| 12 | 快赢 | WS 重连固定 2.5s，无退避/心跳超时检测 | 3 | 2 | 1.50 |
| 13 | 快赢 | 直方图拖拽重算 + 预览引擎未预热 | 3 | 2 | 1.50 |
| 14 | 快赢 | 侧栏统计一次请求 6 条独立 SQL | 3 | 2 | 1.50 |
| 15 | 快赢 | 每个 DB 调用新建 SQLite 连接并重复 PRAGMA | 3 | 2 | 1.50 |
| 16 | 快赢 | 鉴权中间件在事件循环内同步查库 | 3 | 2 | 1.50 |
| 17 | 快赢 | `original_preview` 每请求重复解码 + JPEG 重编码 | 3 | 2 | 1.50 |
| 18 | 快赢 | watcher 每个文件事件一次 SQLite 查询 | 3 | 2 | 1.50 |
| 19 | 快赢 | 疑似废片筛选 `LIKE '%"blur"%'` 全表扫描 | 3 | 2 | 1.50 |
| 20 | 快赢 | 语义搜索每次全表读取照片 + 全量 JSON 解析 | 4 | 3 | 1.33 |
| 21 | 长线 | 图库列表无虚拟化，300 张全量挂载 | 5 | 4 | 1.25 |
| 22 | 长线 | `WorkspacePage` 1,812 行 / 29 个 useState 巨型组件 | 5 | 4 | 1.25 |
| 23 | 长线 | 批量套用预设 N 次往返 + 逐张串行渲染 | 4 | 4 | 1.00 |
| 24 | 长线 | 全库 AI 初筛串行逐张解码、无进度流 | 4 | 4 | 1.00 |
| 25 | 长线 | 257 处内联样式绕过 tokens（`Modals` 110 处等） | 3 | 3 | 1.00 |
| 26 | 长线 | 8 个弹窗重复手写 backdrop/header/body/footer | 3 | 3 | 1.00 |
| 27 | 快赢 | toast 无手动关闭，错误提示 4.2s 自动消失 | 2 | 2 | 1.00 |
| 28 | 快赢 | 对比分割线仅指针拖动，无键盘/ARIA slider | 2 | 2 | 1.00 |
| 29 | 长线 | CSS 仍含 262 处硬编码颜色、988 处 px 字面量 | 3 | 4 | 0.75 |
| 30 | 长线 | 移动端 `MobileAppView` 与桌面重复数据流 | 3 | 4 | 0.75 |

---

## 01. 【快赢】次要文字 `--text-muted` 对比度不足 4.5:1（本分支已修复）

- **模块**：前端样式 / tokens 与全站次要文字。
- **问题**：改版前 `--text-muted` 为 `#64748b`，在深色面板上实测仅 `bg-app #0c0e12` 4.06:1、`bg-panel #12151b` 3.84:1、`bg-card #1d222b` 3.35:1、`bg-elevated #181c24` 3.59:1，低于 WCAG AA 4.5:1；`--accent #3b82f6`（`bg-card` 4.34:1）与 `--rose #ef4444`（4.24:1）作纯文字同样临界。该 token 覆盖文件名说明、EXIF 标签、状态栏等大量小字号位置。
- **改法**：已在本分支实施——`--text-muted` 抬到 `#8b98ab`（`frontend/src/styles/tokens.css:17`）；新增文字专用 `--accent-text: #60a5fa`、`--rose-text: #f87171`（`frontend/src/styles/tokens.css:22-23`），并把原硬编码文字色替换为 token（`frontend/src/styles/auth.css:106`、`frontend/src/styles/sidebar.css:155`、`frontend/src/styles/topbar.css:331`、`frontend/src/styles/histogram.css:145` 与 `:223`、`frontend/src/components/InspectorPanel.tsx:694`）；图标/边框仍用原 `--accent`/`--rose`，不改变视觉层级。
- **预计收益**：已实测——浏览器 DOM 断言复核 `--text-muted` → `bg-app` 6.60:1、`bg-panel` 6.25:1、`bg-card` 5.45:1、`bg-elevated` 5.83:1、`bg-hover` 4.92:1；`--accent-text` 6.28:1、`--rose-text` 5.77:1（`bg-card` 基准）。全站小字达到 WCAG AA，读屏/低视力与强光环境可读性提升。
- **成本风险**：改 1 个 token + 6 处文字字面量，`pnpm typecheck`/`pnpm build` 均通过（`✓ built in 549ms`）；深色界面小字略亮，重拍 1440/390 截图整体观感不变（深色像素 50% vs 改版前 51%）。
- **估分**：收益 4 / 成本 1 = **4.00**（已完成）。

---


## 02. 【快赢】`/api/sd-import/status` 单发 160.8ms，启动即调用

- **模块**：后端 `backend/app/api/sd_import.py:112-115` → `watcher/sd_monitor.py:883-913` + 前端首屏元数据。
- **问题**：`/api/sd-import/status` 是同步 `def`，`get_sd_import_status`（`backend/app/api/sd_import.py:112-115`）直接调 `get_status()`（`backend/app/watcher/sd_monitor.py:883-913`），后者每次 `list_current_volumes()` 都会遍历 `/Volumes` 并对每个候选卷执行一次 `diskutil info -plist` 子进程（`watcher/sd_monitor.py:210-216`、`:230-260`）。实测单发 160.8ms、响应仅 406B，是唯一后端热点（实测：钦天监 main@57805ca）；前端 `frontend/src/pages/WorkspacePage.tsx:163-180` 的 `loadMetadata` 在启动时与 health/stats 等并发调用，阻塞首屏元数据就绪。
- **改法**：接口改为读内存快照（卷枚举/作业状态由后台线程定时刷新，2–5s 缓存），或对结果加 5s 缓存并在插拔事件（现有 `sd.volume_detected` WS）时主动失效；前端可延后到首屏图墙后再拉一次。
- **预计收益**：160.8ms → <20ms，首屏元数据提前 100ms+，同时降低 USB 轮询对请求线程的占用。
- **成本风险**：低；需保证插拔/作业进度及时反映，WS 事件已覆盖主要场景。
- **估分**：收益 3 / 成本 1 = **3.00**。

---

## 03. 【快赢】首屏请求编排：125 张缩略图 + 6 个预设预览并发互相挤占

- **模块**：前端首屏加载（图库 + 检查器）+ 后端预设预览。
- **问题**：图库每张卡片独立 `<img>`（`frontend/src/components/GalleryView.tsx:319`），检查器挂载即渲染 5 个预设预览（`frontend/src/components/InspectorPanel.tsx:670-690`）并请求直方图；后端预览每次实时解码 + 渲染 + JPEG 编码（`backend/app/api/grading.py:49-86`）。实测首屏图墙就绪中位 485ms（冷）/306ms（热），FCP 80ms、LCP 324ms、TBT 0，瓶颈不在计算而在请求编排：单发 `/api/photos` 仅 20ms，但约 125 个缩略图 + 6 个预览并发，预览被挤到 390–464ms（实测：钦天监 main@57805ca）。
- **改法**：缩略图请求池限流（并发 6–8）+ 仅渲染可视区；预设预览延后到检查器聚焦/展开或 `requestIdleCallback` 再发（并加 `loading="lazy"`）；图库首屏改为分页（见虚拟化条目），让 `/api/photos` 与缩略图批次化。
- **预计收益**：首屏图墙 485ms（冷）/306ms（热）→ 300–350ms（按实测基线推算，实测：钦天监 main@57805ca），预览不再与缩略图抢带宽（实测预览 390–464ms → 交互后再加载）；TBT 仍接近 0 时不增加主线程负担。
- **成本风险**：中低；需要一个可取消的请求池（切筛选时 abort 在途请求），不改变任何接口契约。
- **估分**：收益 5 / 成本 2 = **2.50**。

---

## 04. 【快赢】缩略图缺宽高占位与异步解码，冷滚掉帧

- **模块**：前端图库 / 缩略图加载。
- **问题**：`frontend/src/components/GalleryView.tsx:319` 的 `<img>` 只有 `loading="lazy"`，没有 `width/height`/`aspect-ratio`，也没有 `decoding="async"`；瀑布流在缩略图解码完成前高度为 0，随后整列重排。实测冷态首滚 P95 34.1ms、掉帧 9.6%；热态滚轮 P95 32.4–33.3ms、掉帧 2.8–3.7%，JS/布局几乎不占时间，卡顿主要来自图片解码与合成（实测：钦天监 main@57805ca）。选中卡片的 `LiveGradedImage` 也有同类问题（`frontend/src/components/LiveGradedImage.tsx:1-100`）。
- **改法**：卡片外层用 `aspect-ratio: photo.width / photo.height`（`PhotoRecord` 已有宽高）占位；`<img>` 补 `width`/`height`、`decoding="async"`、`fetchpriority`（首屏前几张 high，其余 low）；用 `IntersectionObserver` 提前一屏预取下一批缩略图。
- **预计收益**：冷态首滚掉帧 9.6% → ≤5%、P95 34.1ms → ≤20ms（验收口径，实测：钦天监 main@57805ca）；热态 P95 32.4–33.3ms → ≤20ms；布局无 CLS，点击目标不漂移。
- **成本风险**：低-中；需确认 RAW/HEIC 入库宽高已写入（`database.py` 的 `width/height` 列已存在），IntersectionObserver 需在瀑布流容器上正确设置 root。
- **估分**：收益 4 / 成本 2 = **2.00**。

---

## 05. 【快赢】WebSocket 事件触发 7 个接口全量刷新

- **模块**：前端实时同步 / `WorkspacePage`。
- **问题**：`frontend/src/pages/WorkspacePage.tsx:315-345` 中，`photo.ingested` 以及 `photo.graded`、`photos.batch_graded`、`culling.analyzed` 等 10 类事件都会调用 `loadMetadata()` + `loadPhotos()`；而 `loadMetadata`（同文件 `:163-180`）一次并发 7 个接口（health/stats/config/presets/env-check/agent-config/sd-import），`loadPhotos` 最多拉 300 条照片。批量调色/初筛时后端会连续广播事件，前端出现「7×N 请求风暴 + 列表整块重渲染」。
- **改法**：建立 `event → 失效范围` 映射：`photo.graded` 只用 payload 里的 photo 就地替换 `setPhotos`；`culling.status_updated` 只刷 stats；`config.*` 才刷 config/presets；并给 `loadMetadata` 加 250ms 合并窗口（沿用现有 `setTimeout` 防抖写法）。数据契约不变，仅减少重复请求。
- **预计收益**：事件密集场景网络请求下降一个数量级，列表闪烁与主线程卡顿显著缓解。
- **成本风险**：需要逐事件核对其 payload 是否携带完整 photo（后端 `event_bus.publish` 已带 photo 的部分事件可直接替换）；漏映射会导致个别数字刷新延迟。改动集中在 `WorkspacePage` 一个文件。
- **估分**：收益 4 / 成本 2 = **2.00**。

---

## 06. 【快赢】`requestJson` 无超时/取消，请求悬挂即永久 loading

- **模块**：前端服务层 `frontend/src/services/api.ts`。
- **问题**：`requestJson`（`frontend/src/services/api.ts:170-204`）直接 `fetch` 且未传 `signal`，也没有超时；后端卡住、局域网半断连或大文件上传时，调用方的 `finally` 永远不执行，界面停留在 loading（如 `isGrading`、`isExporting`）。全库 40+ 个 `api.*` 方法共用该入口。
- **改法**：在 `requestJson` 内用 `AbortController` + `setTimeout` 实现默认 20s 超时（上传/导出/全库重扫通过 `init.timeoutMs` 放宽到 5 分钟），`AbortError` 转成「请求超时，请重试」的中文错误；同时把 `getPhotoFileUrl` 之外的 `fetch` 调用统一走该入口。
- **预计收益**：消除「一直转圈」的不可恢复态，错误可被现有 `pushToast`/`ErrorState` 捕获，用户可立即重试。
- **成本风险**：超时时长需按接口分级，过短会误伤首次解压/全库扫描；纯前端改动，不影响后端契约。
- **估分**：收益 4 / 成本 2 = **2.00**。

---

## 07. 【快赢】直方图接口每次选中都重复解码两张图

- **模块**：后端 `api/photos.py` + 前端选中态。
- **问题**：`backend/app/api/photos.py:163-197` 的 `get_photo_histogram` 每次请求都 `load_image_rgb(orig_abs, max_dim=512)` 并再解码渲染图，无任何缓存；前端 `frontend/src/pages/WorkspacePage.tsx:570-599` 在选中照片、引擎、`updated_at` 变化时都会请求，切回上一张会重新算一遍。20MP 原图即便缩到 512 也要走 RAW/HEIC 解码路径。
- **改法**：后端在 `.pixelflow/cache/histogram/` 或进程内 LRU 缓存 `(photo_id, engine, updated_at) → histogram`；前端对最近 5 张做本地 `Map` 缓存。渲染出新图时 `updated_at` 会变，天然失效。
- **预计收益**：选片往返时直方图首字节从数百 ms 降到内存级，缓解「快速翻片时右侧面板卡顿」。
- **成本风险**：缓存需放在 `.pixelflow/` 下并遵守原图只读铁律；LRU 容量与内存上限要定（512px RGB ≈ 0.8MB/张）。
- **估分**：收益 4 / 成本 2 = **2.00**。

---

## 08. 【快赢】卡片渲染内 `presets.find` 与 URL 计算未缓存

- **模块**：前端图库列表渲染。
- **问题**：`frontend/src/components/GalleryView.tsx:257` 在 `displayItems.map` 内对每张卡执行 `presets.find(...)`（O(卡片数×预设数)）；`:273-275` 每次渲染都重新拼 `getPhotoFileUrl`（含 `encodeURIComponent` token）。列表 300 项、每次选中/悬浮都会重跑全量 map。
- **改法**：`const presetById = useMemo(() => new Map(presets.map(p => [p.id, p])), [presets])`；卡片组件 `React.memo`（props 已基本是稳定引用），URL 用 `useMemo` 依赖 `[card.updatedAt, card.engine, photo.updated_at]`。任务要求不新增依赖，纯 React 能力即可。
- **预计收益**：选中/取消选中时重渲染成本从「全列表」收敛到「两张卡」，300 张图库滑动更顺。
- **成本风险**：`React.memo` 需要保证回调引用稳定（`WorkspacePage` 已大量 `useCallback`）；改动局部、易回滚。
- **估分**：收益 2 / 成本 1 = **2.00**。

---

## 09. 【快赢】扫码 280ms 轮询 + 配对 5s 轮询无统一调度

- **模块**：前端登录页 / 服务端配对弹窗。
- **问题**：`frontend/src/components/AuthGatePage.tsx:199-212` 每 280ms 执行一次 `BarcodeDetector.detect(video)`，页面隐藏或相机未就绪时仍空转；`frontend/src/components/Modals.tsx:1083-1091` 同时跑 1s 倒计时与 5s `loadDesktopPairingAndDevices` 轮询，弹窗关闭依赖 `open` 变化清理，切后台不暂停。
- **改法**：统一一个 `usePolling(fn, interval, { pauseWhenHidden: true })` hook：扫码降到 500ms 并用 `requestVideoFrameCallback`/`requestAnimationFrame` 合帧；配对轮询在 `document.visibilityState !== "visible"` 时暂停，重连后立即补一次。可顺带替换 `WorkspacePage` 里零散的 `setTimeout` 轮询。
- **预计收益**：空闲时 CPU 与耗电下降，移动端扫码页不再发烫；逻辑集中后更易维护。
- **成本风险**：低；注意保持「检测到二维码立即停止」的现有行为。
- **估分**：收益 2 / 成本 1 = **2.00**。

---

## 10. 【快赢】版本号漂移与死代码/占位文件清理

- **模块**：前端常量与代码卫生。
- **问题**：`frontend/src/App.tsx:30` 硬编码 `CLIENT_APP_VERSION = "0.2.0"`，而 `frontend/package.json:3` 为 `0.3.0`（基线 v0.3.0），该值经 `frontend/src/App.tsx:54` 的 `syncProfileActivity` 上报 Supabase，版本统计失真；同文件 `frontend/src/pages/WorkspacePage.tsx:611-612` 连续两次 `pendingThrottleReqRef.current = null;`；`frontend/src/services/api.ts:321-328` 的 `getWorkspace` 全库无调用方；`components/pages/services/types` 下仍保留 `.gitkeep` 空占位。
- **改法**：版本号收敛到单一来源（不改 `vite.config.ts` 前提下，用常量对齐 package.json 并在发版清单加检查，或后续经批准再走构建注入）；删除重复赋值、未使用 API 与无意义 `.gitkeep`。
- **预计收益**：活跃版本统计与问题定位准确，减少检索噪音与误读。
- **成本风险**：极低；删 API 前用 `grep -rn "getWorkspace"` 确认仅定义处（现状如此）。
- **估分**：收益 2 / 成本 1 = **2.00**。

---

## 11. 【快赢】上传多文件串行，单张失败即中断整批

- **模块**：前端上传 / 后端入库。
- **问题**：`frontend/src/pages/WorkspacePage.tsx:896-906` 用 `for (const file of Array.from(files))` 逐张 `await api.uploadPhoto(file)`，每张都走「上传 → MD5 → EXIF → 分类 → 渲染」；循环中没有 `try/catch` 包裹单张，任一张失败会抛出并跳过剩余文件，且进度只在结束时汇总。
- **改法**：用固定并发 2~3（手写 `Promise` 队列或 `asyncPool`，不引依赖）分片上传；每张单独 `catch` 计入失败列表；复用 `statusLastAction` 显示 `已处理 x/y`。
- **预计收益**：批量导入（尤其 SD 卡上百张）吞吐提升，单张坏图不再毁掉整批。
- **成本风险**：后端上传接口本身为同步 def（线程池），并发 3 以内安全；过高会与 watcher/调色抢 CPU，建议做常量上限。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 12. 【快赢】WS 重连固定 2.5s，无退避/心跳超时检测

- **模块**：前端 `connectEventsWs`。
- **问题**：`frontend/src/services/api.ts:677-705`：`onclose` 后固定 `setTimeout(connect, 2500)`，后端长时间停机时会每 2.5s 打一次连接日志；`ping` 每 20s 发送但从不检查 `pong`，网络半断开时 `onclose` 可能长时间不触发，前端表现为「实时同步悄悄失效」。
- **改法**：指数退避 1s→2s→4s→…→30s + 随机抖动，`onopen` 重置；增加心跳看门狗（45s 未收到任何帧则 `ws.close()` 触发重连）；页面 `online` 事件立即重连。
- **预计收益**：断网/后端重启期间资源占用与日志噪音下降，恢复更快且状态可见。
- **成本风险**：低；注意首次连接失败不应无限快速重试。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 13. 【快赢】直方图拖拽重算 + 预览引擎未预热

- **模块**：前端 `InteractiveHistogram` / `LiveGradedImage`。
- **问题**：`frontend/src/components/InteractiveHistogram.tsx:176-179` 的 `activeSet` 依赖整个 `params`，拖拽时每个 pointermove 都重算 256-bin 投影；`:205` 绘制 effect 每次 render 后重画；`frontend/src/components/LiveGradedImage.tsx:271` 每帧重建 256 项 LUT；滑杆节流 80ms（`frontend/src/pages/WorkspacePage.tsx:1013-1058`）。实测首次拖拽含引擎预热 0.78s/120 次移动，稳态 0.13–0.38s（实测：钦天监 main@57805ca）。
- **改法**：绘制用 `requestAnimationFrame` 合帧；投影按影调键做 `useMemo`；打开首张照片后用 `requestIdleCallback` 预热 LUT/着色器路径（首拖前完成）；拖拽结束仍提交最终值（保留 `commitImmediately`）。
- **预计收益**：首次拖拽 0.78s/120 次移动 → 约 0.23s（-70%，实测基线推算，实测：钦天监 main@57805ca）；稳态拖拽 P95 17.4–17.6ms 不退化。
- **成本风险**：中低；预热需可取消并避免阻塞首屏；确认最终提交语义不变。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 14. 【快赢】侧栏统计一次请求 6 条独立 SQL

- **模块**：后端 `core/database.py`。
- **问题**：`backend/app/core/database.py:517-561` 的 `get_sidebar_stats` 依次执行 6 条查询（`total_visible`、`total_all`、`hidden`、按分类 GROUP BY、按年月 GROUP BY、以及一条 11 个 `SUM(CASE...)` 的大聚合）。每次 `loadMetadata` 与每个 WS 事件都会触发（前端 `frontend/src/pages/WorkspacePage.tsx:315-345`）。
- **改法**：把 3 条 COUNT 合并为一条 `SELECT SUM(CASE...)`；分类/年月聚合可合并为一次 `GROUP BY category, year_month` 后在 Python 侧拆分（数据量级数千，成本可忽略）。目标从 6 条降到 2 条。
- **预计收益**：侧栏统计耗时约降一半，配合第 05 条后收益叠加。
- **成本风险**：低；`SUM` 在空表返回 NULL 需沿用现有 `or 0` 兜底。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 15. 【快赢】每个 DB 调用新建 SQLite 连接并重复 PRAGMA

- **模块**：后端 `core/database.py` 连接管理。
- **问题**：`backend/app/core/database.py:116-132` 的 `connection()` 每次调用都 `sqlite3.connect`，并执行 4 条 PRAGMA（WAL/synchronous/foreign_keys/busy_timeout）；`upsert_photo` 写完还要再 `get_photo`（`:438`，又是新连接 + 渲染查询），`update_grading_result` 同样（`:438` 附近）。一次批量导入 100 张 ≈ 300+ 次连接建立。
- **改法**：改为线程本地长连接（`threading.local`）或 `sqlite3` 连接池，PRAGMA 仅在首次建立时设置；写操作在 `with conn:` 事务内完成并直接 `SELECT` 返回更新行，避免 `get_photo` 二次往返。
- **预计收益**：批量入库、批量调色的 DB 侧耗时与锁竞争下降，WAL 写入更稳定。
- **成本风险**：中；FastAPI 线程池多线程 + 现有 `RLock` 需一起改造，必须保留单写者/事务语义，改完跑后端测试。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 16. 【快赢】鉴权中间件在事件循环内同步查库

- **模块**：后端 `main.py` / `auth/verifier.py`。
- **问题**：`backend/app/main.py:110-135` 的 `auth_middleware` 是 `async def`，但 `authenticate_request_token`（`backend/app/auth/verifier.py:367-393`）是同步函数：LAN 设备令牌路径会做 `store.get_valid_device_session` + `store.get_snapshot` 两次 SQLite 查询，Supabase JWT 路径还会做签名校验。每个 API 请求都会在事件循环线程里被阻塞一次。
- **改法**：`await asyncio.to_thread(auth_service.authenticate_request_token, token)`（与 `env_check` 的现有做法一致，`agent/env_check.py:405-414`），或对已验证 token 做 30~60s TTL 的内存缓存（按 token 哈希存 `AuthenticatedUser`）。
- **预计收益**：并发请求下首字节延迟更稳定，WebSocket 握手与图片接口不再被鉴权阻塞。
- **成本风险**：低-中；注意 `request.state.user` 的写入与异常映射保持不变，补一条鉴权回归测试。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 17. 【快赢】`original_preview` 每请求重复解码 + JPEG 重编码

- **模块**：后端 `api/photos.py`。
- **问题**：`backend/app/api/photos.py:128-140` 的 `kind=original_preview` 每次都 `load_image_rgb(orig_abs, max_dim=1920)` 并 `Image.save(..., quality=92)` 到内存，对比视图每切一张/每次刷新都会重算；RAW/HEIC 解码尤其贵。返回的字节流也没有 ETag/`Content-Length` 复用。
- **改法**：首次生成后写 `.pixelflow/cache/preview/{photo_id}_{updated_at}.jpg`（遵守只写 `.pixelflow/` 铁律），后续直接 `FileResponse`；或在 `thumb_path` 足够（对比视图 1440 宽）时复用缩略图链路。
- **预计收益**：对比视图首像素时间显著下降，重复进入同一张几乎零成本。
- **成本风险**：低；缓存目录需纳入清理策略（`photo.render_deleted` 时同步删），避免无限增长。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 18. 【快赢】watcher 每个文件事件一次 SQLite 查询

- **模块**：后端 `watcher/service.py`。
- **问题**：`backend/app/watcher/service.py:83-100` 的 `schedule_path` 对每个 `on_created/moved/modified` 事件都先 `resolve()` 再 `get_photo_by_original_path(rel)`（每条都是新连接）；拷贝 500 张照片会触发上千次事件与查询，随后才在防抖队列里合并。
- **改法**：先在内存 `set`/`dict`（已入库的 rel_path 集合，启动时一次性加载）里查重，只有疑似新文件才落 DB；防抖到期后批量查一次 `WHERE original_path IN (...)`。
- **预计收益**：大批量导入时 DB 压力与事件线程耗时下降，避免与调色/浏览请求抢 WAL。
- **成本风险**：中低；内存集合需在删除/移动照片时同步维护（`delete_photo_record` 已有入口）。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 19. 【快赢】疑似废片筛选 `LIKE '%"blur"%'` 全表扫描

- **模块**：后端 SQLite 查询与索引。
- **问题**：`backend/app/core/database.py:486-493` 对 `reject_reason` 使用 `reject_reasons LIKE '%"blur"%'`，`get_sidebar_stats` 的 `:548-551` 也用 4 条 `LIKE '%...%'` 统计；这种前置通配符无法走索引，每次切「疑似废片/模糊/曝光/闭眼」都要扫全表，统计接口同样。
- **改法**：入库时把拒绝原因归一化为布尔列（`has_blur/has_overexposed/has_underexposed/has_eyes_closed`）或一个 bitmask 整数列，随 `upsert_photo` 一起写，并对查询列建索引（迁移脚本沿用 `SCHEMA_VERSION` 机制）。
- **预计收益**：选片漏斗切换从全表扫描降为索引命中，图库越大收益越明显。
- **成本风险**：中低；需要一次回填迁移（`_ensure_v3_columns` 的既有模式可直接复用），并保持旧数据兼容。
- **估分**：收益 3 / 成本 2 = **1.50**。

---

## 20. 【快赢】语义搜索每次全表读取照片 + 全量 JSON 解析

- **模块**：后端 `classifier/pipeline.py` + `core/database.py`。
- **问题**：`backend/app/classifier/pipeline.py:180-221` 的 `search_photos` 先 `db.list_photo_embeddings()`；后者在 `backend/app/core/database.py:865-884` 执行 `SELECT * FROM photos WHERE embedding IS NOT NULL`（含 grading_json/camera_info/faces_json 等大字段），对全部行做 `_row_to_dict`（多次 `json.loads`），再附带一次 `_attach_renders` 大查询，最后才做矩阵乘。图库上万张时每次输入关键词都要重复这套解析。
- **改法**：只 `SELECT id, embedding, updated_at` 构建 `(N, dim)` 归一化矩阵并在进程内缓存（以 `COUNT`+`MAX(updated_at)` 为失效键），命中结果再按 id 批量取详情；`_attach_renders` 只对 top-K 做。
- **预计收益**：搜索从「全库 JSON 解析 + 大查询」降为一次矩阵乘，首次后达到毫秒级。
- **成本风险**：中；缓存需在入库/删除/重分类时失效（WS 已有 `photos.reclassified` 等事件可复用），内存占用 = N×768×4B（1 万张约 30MB）。
- **估分**：收益 4 / 成本 3 = **1.33**。

---

## 21. 【长线】图库列表无虚拟化，300 张全量挂载

- **模块**：前端 `GalleryView`。
- **问题**：`frontend/src/components/GalleryView.tsx:248-460` 对 `displayItems` 全量 `.map`，每卡含缩略图、6~10 个徽标、4 个按钮与 4 行文本；`frontend/src/pages/WorkspacePage.tsx:219` 单次拉 300 条（`api.ts` 默认同为 300）。实测首屏图墙 485ms/306ms、真实滚轮 P95 32.4–33.3ms、掉帧 2.8–3.7%，PRD「万张 60FPS」当前不可验证（实测：钦天监 main@57805ca）。
- **改法**：图库列表分页 + 窗口化：只渲染可视区 ±2 屏，绝对定位占位；验收 DOM 卡片 ≤ 视口×3、滚动 P95 ≤20ms、首屏 ≤350ms。先在等高网格模式落地，再推广到瀑布流；不引三方依赖。
- **预计收益**：首屏 DOM 从数百降到几十；实测滚动 P95 32.4–33.3ms → ≤20ms、首屏图墙 485ms/306ms → ≤350ms（实测：钦天监 main@57805ca），万张图库可实测验证 60FPS。
- **成本风险**：高；瀑布流高度不确定，选中/多选/连拍展开的滚动定位需额外处理。
- **估分**：收益 5 / 成本 4 = **1.25**。

---

## 22. 【长线】`WorkspacePage` 1,812 行 / 29 个 useState 巨型组件

- **模块**：前端页面架构。
- **问题**：`frontend/src/pages/WorkspacePage.tsx` 现为 1,812 行、29 个 `useState`、10 个 `useEffect`，同时负责元数据加载、照片筛选、调色节流、WS 事件、键盘、SD 导入、7 个弹窗开关与三栏渲染；`Modals.tsx` 1,440 行、`frontend/src/components/SdImportModal.tsx` 683 行、`MobileAppView.tsx` 1,035 行同类问题。任何小改动都要在大文件里跳转，`useCallback` 依赖链极易出错（如本次新增快捷键需同步 10 余个依赖）。
- **改法**：按职责抽 hook：`useLibraryData`（metadata/photos/WS 失效）、`useGradingDraft`（滑杆节流/队列）、`useCullActions`、`useWorkspaceModals`；渲染层拆 `WorkspaceHeader/WorkspaceBody/WorkspaceOverlays`。先抽副作用再拆 JSX，每步保持行为不变。
- **预计收益**：可读性、可测试性与改动安全性提升，为第 05/23/24 条铺路。
- **成本风险**：高；大范围搬迁易引入闭包/依赖回归，需要按 hook 分批提交并用截图+手测对照。
- **估分**：收益 5 / 成本 4 = **1.25**。

---

## 23. 【长线】批量套用预设 N 次往返 + 逐张串行渲染

- **模块**：后端 `api/grading.py`。
- **问题**：`backend/app/api/grading.py:242-296` 的 `batch_apply_preset` 对 `photo_ids` 逐张：`get_photo`（1~2 次连接）→ `load_image_rgb(max_dim=1920)` → 可选人脸检测 → `grade_and_render` → `update_grading_result`（又 `get_photo`）。全程串行，100 张就是 100 次全尺寸解码 + 200+ 次 DB 往返，并在一个线程池 worker 里跑完才返回，前端只能干等。
- **改法**：改为后台任务（复用 SD 导入的 job + `event_bus` 进度模式），按 2~4 并发分批渲染，DB 侧用一次事务批量更新；前端订阅 `photos.batch_graded` 增量刷新并展示进度/取消。
- **预计收益**：批量操作从「分钟级卡死」变为可观测、可取消；吞吐随核数提升。
- **成本风险**：高；涉及任务队列、进度事件、取消语义与部分成功的一致性，需要单独迭代与回归测试。
- **估分**：收益 4 / 成本 4 = **1.00**。

---

## 24. 【长线】全库 AI 初筛串行逐张解码、无进度流

- **模块**：后端 `culling/pipeline.py`。
- **问题**：`backend/app/culling/pipeline.py:26-32` 先 `list_photos_for_culling()` 取全部照片与向量，然后 `for photo in photos` 逐张解码、计算锐度/曝光（`culling/analyzer.py` 内部还有 4×4 网格与 Sobel），单张 20MP 也在几十 ms 量级；全库 1,000 张即数十秒的单个 HTTP 请求，期间无任何进度反馈，超时/刷新只能重来。
- **改法**：迁移为后台 job：分批（如 50 张/批）处理，每批发布 `culling.progress`，结果增量落库；前端显示进度并允许取消。聚类阶段可先只在质量分变化过的照片上重算向量相似度。
- **预计收益**：大图库初筛可观测、可取消，且不会长时间占用请求线程。
- **成本风险**：高；需要新的 job 类型、进度协议与断点续跑设计。
- **估分**：收益 4 / 成本 4 = **1.00**。

---

## 25. 【长线】257 处内联样式绕过 tokens（`Modals` 110 处等）

- **模块**：前端样式一致性。
- **问题**：`frontend/src/components/Modals.tsx` 有 110 处 `style={{...}}`、`InspectorPanel.tsx` 58 处、`frontend/src/components/SdImportModal.tsx` 52 处，全库合计 257 处；其中大量 `height: "22px"`、`fontSize: "10.5px"`、`color: "#93c5fd"` 直接覆盖了本次统一的 28/32/36 控件节奏与 tokens，导致同一类按钮在不同面板高度不一。
- **改法**：按「高频内联属性 → utility class」收敛：`height/fontSize/padding` 用 `.btn-xs`/`.text-2xs` 等类，颜色改用 `var(--ps-blue)`/`var(--text-secondary)`；交互相关（`display/grid` 布局）保留内联。优先改 `InspectorPanel` 与 `Modals`，可用脚本辅助但需人工核对。
- **预计收益**：视觉一致性提升，后续换肤/密度切换能真正覆盖所有控件。
- **成本风险**：中；改动面广但机械，需在 1440/390 下逐屏回归，避免 flex 细节错位。
- **估分**：收益 3 / 成本 3 = **1.00**。

---

## 26. 【长线】8 个弹窗重复手写 backdrop/header/body/footer

- **模块**：前端弹窗组件。
- **问题**：`Modals.tsx` 内 7 个弹窗（`:97`、`:449`、`:648`、`:760`、`:838`、`:932`、`:1167`）与 `frontend/src/components/SdImportModal.tsx:146` 各自重复 `modal-backdrop / modal / modal-header / modal-title / modal-close / modal-body / modal-footer` 骨架，标题 id、`role="dialog"`、焦点管理也要逐个补（本次已用 `useDialogA11y` 逐处接入，维护成本高）。
- **改法**：抽 `ModalShell`（props：`open/title/icon/width/footer/onClose/labelledBy`），内部统一渲染骨架并内置 `useDialogA11y`、关闭按钮 `aria-label`、Esc/遮罩关闭；各业务弹窗只保留 body 内容。
- **预计收益**：新增弹窗零成本获得无障碍与统一样式，重复代码减少数百行。
- **成本风险**：中；需逐个比对现有 footer 布局差异（有的 footer 有额外提示文案），抽壳时保留 `children` 插槽。
- **估分**：收益 3 / 成本 3 = **1.00**。

---

## 27. 【快赢】toast 无手动关闭，错误提示 4.2s 自动消失

- **模块**：前端通知 `WorkspacePage`。
- **问题**：`frontend/src/pages/WorkspacePage.tsx:1747-1756` 的 `toast` 只有标题/正文，没有关闭按钮；定时器在 `:158-160` 固定 4.2s 后移除，长错误信息（如 SD 导入失败原因、后端异常栈）来不及读完，读屏用户也可能被 `role=alert` 打断后内容消失。
- **改法**：给每条 toast 增加「×」关闭按钮（`aria-label="关闭通知"`），悬停/聚焦时暂停自动消失；错误类型保留 `role="alert"` 且不自动关闭，直到用户处理。
- **预计收益**：错误信息可完整阅读与复制，减少重复触发同一操作。
- **成本风险**：低；需同步调整 `pushToast` 的定时器管理（现有实现用闭包 `setTimeout`，改为按 id 存定时器即可）。
- **估分**：收益 2 / 成本 2 = **1.00**。

---

## 28. 【快赢】对比分割线仅指针拖动，无键盘/ARIA slider

- **模块**：前端对比视图 a11y。
- **问题**：`frontend/src/components/CompareView.tsx:459-470` 通过容器 `onPointerDown` 计算分割比例，`:522-525` 的 `.split-line/.split-handle` 是纯 `div`，没有 `role="slider"`、`aria-valuenow`、`tabIndex`，也没有 ←/→ 调整；键盘与读屏用户无法使用核心的滑动对比功能（`Space` 原图预览可用，但分割位置无法调）。
- **改法**：把分割手柄改为可聚焦元素：`role="slider" aria-label="对比分割位置" aria-valuemin=0 aria-valuemax=100 aria-valuenow={splitPct} tabIndex=0`，监听 ←/→（±2，Shift ±10）与 Home/End；指针逻辑保持不变，两者共用 `setSplitPct`。
- **预计收益**：对比视图核心交互达到键盘可用，配合全局 `:focus-visible` 有明确焦点环。
- **成本风险**：低；需确认 `Space`（原图预览）与方向键（切换照片）不冲突——分割手柄聚焦时阻止冒泡即可。
- **估分**：收益 2 / 成本 2 = **1.00**。

---

## 29. 【长线】CSS 仍含 262 处硬编码颜色、988 处 px 字面量

- **模块**：前端样式体系。
- **问题**：拆分后的 `frontend/src/styles/**` 中仍有 `262` 个 hex 颜色字面量与 `988` 个 `px` 数值（`grep -o '#[0-9a-fA-F]\{3,8\}' *.css | wc -l`）；`mobile.css` 维护整套浅色配色、`frontend/src/styles/modals.css:197-...` 的 768 断点又单独覆盖一套白色主题，状态色存在 `#34d399`/`var(--emerald)` 并存。密度/主题扩展时无法一处生效。
- **改法**：第二轮 token 化：把中性色/状态色/浅色主题收敛为 `--surface-*`、`--state-*` 语义变量；`px` 逐批替换为 `--space-*`/`--control-h-*`/`--radius-*`（非节奏型数值如 54px 顶栏、248px 侧栏保留为布局 token）。可先做「新增代码禁止字面量」的 lint 约定。
- **预计收益**：主题/密度/对比度调整从「全库搜索替换」变为「改 token」，也为第 01 条提供统一落点。
- **成本风险**：中高；纯机械替换易误伤（阴影、渐变、特殊尺寸），需要可视化回归与截图对照。
- **估分**：收益 3 / 成本 4 = **0.75**。

---

## 30. 【长线】移动端 `MobileAppView` 与桌面重复数据流

- **模块**：前端移动端 / 桌面端。
- **问题**：`frontend/src/components/MobileAppView.tsx` 1,035 行独立实现图库分组、搜索、查看器、上传队列与选片；`frontend/src/pages/WorkspacePage.tsx:1147-1186` 又用 `isMobileViewport` 早返回一套移动 props。两端各自维护筛选/选中/轻提示逻辑，行为容易漂移（例如移动端没有密度、快捷键与部分错误态）。
- **改法**：抽 `usePhotoLibrary`（数据与筛选）与 `useCullActions`，移动/桌面只保留各自展示层；把移动端的 `stats/config` 失败态接到本次新增的 `ErrorState`。
- **预计收益**：双端行为一致，修一处两端生效；移动端可复用桌面已有的错误/加载态。
- **成本风险**：高；两套 UI 结构差异大，需要逐屏回归（390/768/1440）。
- **估分**：收益 3 / 成本 4 = **0.75**。

## 附：方法与范围说明

1. **行号来源**：全部基于本分支 `feat/opt-ui-revamp` 当前代码，写盘前用 `grep -n` / `sed -n` 逐条核对；基线为 `57805ca`（v0.3.0）。
2. **已在本分支完成的基线项**（不属于上述待办）：`app.css` 3,373 行拆分为 14 个文件（tokens + 12 个模块 + index 聚合入口）；补齐 1280/1024/768/390 断点（原仅 2 处 `@media`）；新增 `ErrorBoundary` 与空/加载/错误态组件；`useDensity` + `?`/`[`/`]`/`1`/`2`/`3` 快捷键；`:focus-visible`、`prefers-reduced-motion`、skip-link、`role="dialog"` + 焦点陷阱/还原等基础 a11y；对比度：`--text-muted` #64748b→#8b98ab（`bg-card` 3.35→5.45:1），新增 `--accent-text`/`--rose-text` 文字变体并替换硬编码文字色（`frontend/src/styles/tokens.css:17`、`frontend/src/styles/tokens.css:22-23`）。
3. **本盘点未做事项**：未实现上述 30 条优化（除第 3 节 UI 改版范围内的样式/无障碍基线），未改 `backend/**`、`frontend/src-tauri/**`、`scripts/**`、`.github/**`、`*.conf.json`、`package.json` scripts/deps、`vite.config.ts`，未新增依赖。
4. **复现命令**：`cd frontend && pnpm typecheck && pnpm build`；行号核对可用 `grep -n "<关键字>" <文件>`。

---

## 附：测量口径与未覆盖场景（钦天监 main@57805ca）

以下数字用于本盘点的收益估算与排序，来源为钦天监对 main（`57805ca` / v0.3.0）的实测基线；若与本文其它推算冲突，以实测为准。

- **测量条件**：生产构建、ego-lite Chromium 158、Apple M5、1470×900、临时图库 505 张。
- **首屏**：图墙就绪中位 485ms（冷）/ 306ms（热）；FCP 80ms、LCP 324ms、TBT 0。
- **请求**：单发 `/api/photos` 20ms；首屏约 125 个缩略图 + 6 个预设预览并发，预览被挤到 390–464ms；`/api/sd-import/status` 单发 160.8ms（响应仅 406B），是唯一后端热点。
- **滚动**：真实滚轮热态 P95 32.4–33.3ms、掉帧 2.8–3.7%；冷态首滚 P95 34.1ms、掉帧 9.6%；程序化热态 P95 17.6ms。JS/布局几乎不占时间，卡顿来自图片解码与合成。
- **拖拽**：稳态 P95 17.4–17.6ms；首次拖拽引擎预热 0.78s/120 次移动，稳态 0.13–0.38s。
- **未覆盖场景**：Tauri/WKWebView 打包版、Windows、低端机、RAW/HEIC、4K DPR、万张图库均未实测；本分支改版前后的截图与 DOM/像素自检仍是本次交付验证的主证据，上述实测仅用于排序与收益估算。
- **对应关系**：P0 → 第 03 条（首屏请求编排）、第 21 条（图库分页/虚拟化）；P1 → 第 04 条（缩略图异步解码）、第 02 条（`/api/sd-import/status` 缓存）；P2 → 第 13 条（预览引擎 idle 预热）。
- **改动边界**：钦天监数据只并入本文档的「预计收益」与排序，不改变本任务的功能/样式范围。
