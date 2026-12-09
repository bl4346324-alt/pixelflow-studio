# PixelFlow Studio 界面指南（UI-GUIDE）

> 面向后续开发者与使用者：说明界面骨架、样式分层、密度与快捷键、状态态、无障碍约定，以及仍待统一的界面文案。
>
> **文档基线**：`feat/opt-ui-revamp` @ `354b931`（2026-12-09 核对）。本文出现的文件名、组件名、CSS 变量与快捷键均与该分支代码逐条对照；改版前的单文件 `frontend/src/styles/app.css` 已删除，代码中不再引用。
>
> 本文只描述现状与约定，**不修改任何组件代码**；尚未实施的优化项见 [OPTIMIZATION-AUDIT.md](OPTIMIZATION-AUDIT.md)，系统分层见 [ARCHITECTURE.md](ARCHITECTURE.md)。

**目录**

- [1. 界面结构](#1-界面结构)
- [2. 样式架构](#2-样式架构)
- [3. 键盘快捷键](#3-键盘快捷键)
- [4. 空、加载与错误态](#4-空加载与错误态)
- [5. 无障碍基线](#5-无障碍基线)
- [6. 附录：界面文案清单](#6-附录界面文案清单)

---

## 1. 界面结构

### 1.1 桌面端骨架

主工作台固定为「顶栏 + 三栏 + 状态栏」，外层是 `.app-shell`（`flex` 纵向），三栏容器是 `.workspace`（CSS Grid）：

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

三栏列宽由 token 控制：`--sidebar-w: 248px`、`--inspector-w: 330px`，中间列 `1fr`；顶栏高度 `--topbar-h: 54px`（`frontend/src/styles/tokens.css`）。

### 1.2 区域与类名对照

| 区域 | 主要 DOM 类名 | React 组件 | 样式文件 |
| :--- | :--- | :--- | :--- |
| 顶栏 | `.topbar` / `.topbar-left` / `.topbar-right` | `frontend/src/components/TopBar.tsx` | `styles/topbar.css` |
| 左侧导航 | `.sidebar` / `.nav-item` / `.nav-list` | `frontend/src/components/Sidebar.tsx` | `styles/sidebar.css` |
| 中央图库 | `.center-stage` / `.gallery-scroll` / `.masonry-grid` / `.uniform-grid` | `frontend/src/components/GalleryView.tsx` | `styles/gallery.css` |
| 对比精修 | `.compare-view` / `.compare-stage` / `.compare-multi-grid` | `frontend/src/components/CompareView.tsx` | `styles/compare.css` |
| 右侧检查器 | `.inspector` / `.insp-section` / `.exif-grid` | `frontend/src/components/InspectorPanel.tsx` | `styles/inspector.css` |
| 交互直方图 | `.hist-card` / `.hist-zone-strip` | `frontend/src/components/InteractiveHistogram.tsx` | `styles/histogram.css` |
| 状态栏 | `.statusbar` / `.statusbar-group` / `.kbd` | `frontend/src/pages/WorkspacePage.tsx` | `styles/gallery.css`（`:341`、`:489`） |
| 弹窗 / Toast | `.modal` / `.modal-backdrop` / `.toast-stack` | `frontend/src/components/Modals.tsx`、`ShortcutHelp.tsx` | `styles/modals.css`、`styles/states.css` |
| 移动端 | `.mob-light-app` / `.mob-bottom-tabs` | `frontend/src/components/MobileAppView.tsx` | `styles/mobile.css` |
| 登录 / 配对 | `.auth-gate-shell` / `.auth-card` | `frontend/src/components/AuthGatePage.tsx` | `styles/auth.css` |

### 1.3 折叠、响应式与移动端

- **折叠**：`[` 切 `.workspace.sidebar-collapsed`，`]` 切 `.workspace.inspector-collapsed`；折叠时左/右栏列宽置 0 且 `display: none`，中间列自动占满（`styles/layout.css`）。折叠只改布局类名，不看数据、不改选中项。
- **响应式收窄**：`max-width: 1280px` 时侧栏 220px、检查器 300px；`max-width: 1024px` 时 196px / 272px（`styles/layout.css`）；其它模块在 1280 / 1024 断点内做局部收窄。
- **移动端切换**：`useMobileViewport`（`frontend/src/hooks/useMobileViewport.ts`）在 `max-width: 768px` 或 Android UA 时命中，`WorkspacePage` 直接渲染移动两栏视图 `MobileAppView.tsx`，不渲染桌面三栏；移动端继续用 768 / 390 断点微调（`styles/mobile.css`、`styles/states.css`、`styles/modals.css`、`styles/gallery.css`）。
- **移动端不使用密度**：密度切换按钮在 `max-width: 768px` 隐藏（`styles/states.css`），移动视图也不消费 `--nav-item-*` / `--gallery-gap` 等密度 token。

---

## 2. 样式架构

### 2.1 加载入口与顺序

组件侧只引用一个入口：`frontend/src/main.tsx` 中 `import "./styles/index.css"`。`index.css` 按固定顺序聚合，顺序本身承担「令牌先行、基础其次、模块随后、移动覆盖最后」的级联职责：

```text
tokens.css → base.css → states.css → layout.css → topbar.css → sidebar.css
→ gallery.css → histogram.css → inspector.css → compare.css → modals.css
→ mobile.css → auth.css
```

新增样式文件时，只能通过 `index.css` 追加 `@import`，不要新建第二个全局入口，也不要恢复 `app.css`。

### 2.2 design tokens

`frontend/src/styles/tokens.css` 是唯一色彩与尺寸来源，按用途分为以下类别（源文件由两个 `:root` 块组成：基础色板 + 体系化扩展）：

| 分组 | 代表变量 | 说明 |
| :--- | :--- | :--- |
| 基础色 | `--bg-app/panel/elevated/card/hover`、`--border-subtle/strong`、`--text-primary/secondary/muted` | 深色底与三级文字；`--text-muted` 已按 WCAG AA 抬亮 |
| 语义色 | `--accent`、`--accent-text`、`--emerald`、`--amber`、`--rose`、`--rose-text`、`--*-soft` | 图标/边框用原色，正文小字用 `*-text` 变体 |
| 间距与控件 | `--space-1..8`、`--control-h-sm/md/lg`、`--icon-btn-size` | 4px 倍数节奏 |
| 骨架尺寸 | `--topbar-h`、`--sidebar-w`、`--inspector-w` | 三栏与顶栏固定尺寸 |
| 字号与行高 | `--font-size-2xs..lg`、`--line-height-tight/ui/relaxed` | 正文默认 13px / 1.45 |
| 圆角与阴影 | `--radius-xs..xl`、`--radius-pill`、`--shadow-sm/md/lg` | |
| 层级 | `--z-topbar`、`--z-dropdown`、`--z-backdrop`、`--z-modal`、`--z-toast` | 不允许模块内写裸 `z-index` |
| 状态色别名 | `--state-success/warn/error/info` + `--divider` | 语义层，模块优先引用 |
| 焦点环 | `--focus-ring-color`、`--focus-ring-width`、`--focus-ring-offset` | 全局 `:focus-visible` 使用 |
| 密度 | `--nav-item-pad`、`--nav-item-min-h`、`--insp-section-pad`、`--gallery-gap`、`--gallery-pad` | 由 `html[data-density]` 覆盖 |

### 2.3 14 个样式文件的职责边界

| 文件 | 层级 | 职责边界 |
| :--- | :--- | :--- |
| `index.css` | 聚合入口 | 只做 `@import` 排序，不写选择器 |
| `tokens.css` | 令牌 | `:root` 变量与 `html[data-density]` 覆盖，无组件选择器 |
| `base.css` | 基础 | reset、`html/body` 排版、滚动条、`input/range`、`:focus-visible`、`prefers-reduced-motion`、`.skip-link`、`.sr-only` |
| `layout.css` | 骨架 | `.app-shell`、`.workspace` 三栏网格、折叠态、1280/1024 栏宽 |
| `topbar.css` | 区域 | 顶栏、品牌、图库路径胶囊、搜索框与下拉、状态徽标；**基础按钮 `.btn/.btn-sm/.btn-primary` 也在这里（历史位置）** |
| `sidebar.css` | 区域 | 左侧导航分组、漏斗项、分类、年月时间轴、拖拽提示、侧栏底部状态卡 |
| `gallery.css` | 区域 | 中央工具栏、瀑布流/等高网格、照片卡片、空态容器、`.kbd` 与状态栏 |
| `histogram.css` | 模块 | 交互直方图卡片、通道按钮、五分区、溢出三角警示、浮层 |
| `inspector.css` | 区域 | 右侧检查器、EXIF 表格、双引擎切换、预设卡、滑杆、Agent 面板 |
| `compare.css` | 区域 | 滑动对比、多图并排、胶片缩略图条、100% 核焦视口 |
| `modals.css` | 覆盖层 | 通用弹窗壳、导出/协议/目录树/服务端连接/SD 导入、Toast；含旧 `.empty-state` 类 |
| `states.css` | 通用 | `.state-block`（空/加载/错误）、骨架屏、快捷键帮助层、密度控件、侧栏/检查器内状态间距 |
| `mobile.css` | 移动 | 768/390 移动图库、上传、查看器、移动登录与移动输入控件 |
| `auth.css` | 页面 | 登录/配对页卡片与表单，以及顶栏账号胶囊的文本样式 |

### 2.4 新样式该放哪

| 要改的东西 | 落点 |
| :--- | :--- |
| 某个区域的某块界面 | 对应区域模块（`topbar/sidebar/gallery/inspector/compare/histogram/modals/mobile/auth`） |
| 多区域共用的原子样式（输入、滚动条、焦点、工具类） | `base.css` |
| 按钮新变体 | 沿用 `topbar.css` 的 `.btn` 体系（迁移到 `base.css` 属专项清理，见 [OPTIMIZATION-AUDIT.md](OPTIMIZATION-AUDIT.md) 第 25、29 条） |
| 新颜色 / 字号 / 间距 / 圆角 / 层级 | 先在 `tokens.css` 加变量，再在模块引用；**不要在模块内写死颜色值** |
| 空 / 加载 / 错误态、骨架屏、帮助层、密度控件 | `states.css` |
| 桌面收窄规则 | 就近写在该模块的 1280 / 1024 媒体查询 |
| 移动端整体覆盖 | `mobile.css`；390 级微调就近写 |
| 新入口文件 | 只允许在 `index.css` 追加 `@import` |

样式硬约束：

1. 颜色、字号、间距、圆角、层级优先用 token；当前仍有硬编码颜色与 px 字面量，清理见 [OPTIMIZATION-AUDIT.md](OPTIMIZATION-AUDIT.md) 第 29 条。
2. 不使用已删除的 `app.css`，也不再让组件直接引用单文件 CSS。
3. 不用内联 `style` 新增主题色；现有内联样式属历史遗留（第 25 条）。

### 2.5 密度三档

密度是纯展示状态：`useDensity`（`frontend/src/hooks/useDensity.ts`）读取 `localStorage` 的 `pf.density`（默认 `comfortable`），写入 `document.documentElement.dataset.density`，CSS 通过 `html[data-density="..."]` 覆盖 token。

| 变量 | `compact` 紧凑 | `comfortable` 标准（默认） | `spacious` 宽松 |
| :--- | :--- | :--- | :--- |
| `--nav-item-pad` | `4px 8px` | `7px 9px` | `10px 10px` |
| `--nav-item-min-h` | `30px` | `34px` | `42px` |
| `--insp-section-pad` | `12px` | `13px 14px` | `16px` |
| `--gallery-gap` | `10px` | `14px` | `18px` |
| `--gallery-pad` | `12px` | `16px` | `20px` |
| `--font-size-base` | `12.5px` | `13px` | `13.5px` |
| `--line-height-ui` | `1.32` | `1.45` | `1.6` |

- 入口：顶栏右侧 `DensityToggle`（`frontend/src/components/DensityToggle.tsx`）三个按钮，或快捷键 `1 / 2 / 3`。
- 兼容：`≤768px` 隐藏控件；移动视图不读取上述 token。
- 边界：只影响间距、字号与行高，不改变任何请求、筛选或评分结果。

### 2.6 断点约定

| 断点 | 作用 |
| :--- | :--- |
| `max-width: 1280px` | 桌面三栏收窄、顶栏按钮文案精简、密度按钮隐藏文字 |
| `max-width: 1024px` | 三栏进一步收窄，直方图/对比/弹窗局部收缩 |
| `max-width: 768px` | 切换移动两栏视图；隐藏桌面密度控件；移动端样式覆盖 |
| `max-width: 390px` | 窄屏弹窗、登录卡、移动端微调 |
| `prefers-reduced-motion: reduce` | 关闭非必要动效（`base.css` 全局兜底） |

---

## 3. 键盘快捷键

快捷键统一在 `frontend/src/pages/WorkspacePage.tsx` 的 `keydown` 监听里处理（`onKeyDown` 定义在 `:722`），帮助层由 `frontend/src/components/ShortcutHelp.tsx` 展示。

### 3.1 快捷键表

| 分组 | 快捷键 | 作用 | 生效条件 |
| :--- | :--- | :--- | :--- |
| 浏览与对比 | `←` / `→` | 上一张 / 下一张照片 | 有图库卡片；对比模式下在所选对比组内循环 |
| 浏览与对比 | `↑` / `↓` | 切换连拍组 | 存在连拍组（`burstGroups.length > 0`） |
| 浏览与对比 | `Space` | 按住查看原图 | 仅在对比视图；松开恢复 |
| 浏览与对比 | `E` | 进入对比视图 / 切换 100% 核焦 | 任意视图 |
| 浏览与对比 | `Esc` | 退出对比、关闭弹窗或帮助层 | 见 3.2 |
| 选片 | `P` | 标记精选（Pick），并自动前进 | 已选中照片 |
| 选片 | `X` | 标记淘汰（Reject），并自动前进 | 已选中照片 |
| 选片 | `U` | 重置为未审（不自动前进） | 已选中照片 |
| 布局与密度 | `[` | 折叠 / 展开左侧导航 | 非输入态 |
| 布局与密度 | `]` | 折叠 / 展开右侧检查器 | 非输入态 |
| 布局与密度 | `1` / `2` / `3` | 紧凑 / 标准 / 宽松密度 | 非输入态 |
| 帮助 | `?` | 打开 / 关闭快捷键帮助层 | 无其它弹窗时打开；帮助层已开时可关闭 |

### 3.2 生效条件与冲突说明

- **输入态不触发**：焦点在 `INPUT` / `TEXTAREA` / `SELECT` 时，所有快捷键整体跳过（代码在监听开头直接 `return`）。
- **弹窗优先**：任一弹窗打开时，只处理 `Esc`（关闭当前弹层），其它快捷键不生效。
- **Esc 的关闭范围**：环境自检、分类规则、导出、协议、物理目录、SD 导入、快捷键帮助、删除确认、服务端连接均可 `Esc` 关闭；图库目录绑定是强制步骤，`Esc` 不关闭（`useDialogA11y` 传入空回调）。
- **Space 只在对比视图**：相册视图按 Space 不会切图或滚动（根容器 `overflow: hidden`）。
- **配置了修饰键不触发**：`Ctrl / Cmd / Alt` 组合键不进入字母类快捷键分支。
- **帮助层提示**：`ShortcutHelp` 底部固定提示「输入框、文本域或下拉框获得焦点时不会触发以上快捷键」。

---

## 4. 空、加载与错误态

### 4.1 三种状态的职责

| 组件 | 职责 | 关键 props | ARIA |
| :--- | :--- | :--- | :--- |
| `EmptyState`（`components/states/EmptyState.tsx`） | 数据为空但界面可行动 | `icon`、`title`、`description`、`actionLabel` + `onAction`、`compact` | `role="status"` + `aria-live="polite"` |
| `LoadingState`（`components/states/LoadingState.tsx`） | 区域加载 | `variant`（`spinner` / `skeleton`）、`rows`、`compact`、`label` | `role="status"` + `aria-live="polite"` + `aria-busy` |
| `ErrorState`（`components/states/ErrorState.tsx`） | 请求失败并给出重试 | `title`、`description`、`detail`、`onRetry`、`retryLabel`、`compact` | `role="alert"` + `aria-live="assertive"` |
| `ErrorBoundary`（`components/ErrorBoundary.tsx`） | 兜住渲染期崩溃 | `title`、`description`、`compact`、`onReset` | 内部复用 `ErrorState` |

三类状态组件的样式都落在 `styles/states.css` 的 `.state-block` 体系；`compact` 用于侧栏与检查器等窄容器。

### 4.2 实际使用位置

| 位置 | 状态 | 说明 |
| :--- | :--- | :--- |
| 图库首屏 | 骨架屏 | `GalleryView.tsx:213` 起用内联 `.gallery-skeleton-grid`（6 个占位卡），与 `LoadingState` 同源视觉；未直接使用 `LoadingState` |
| 图库加载失败 | `ErrorState` | `GalleryView.tsx:226`，标题「图库照片加载失败」，按钮「重新加载照片」 |
| 图库为空 / 筛选无结果 | `EmptyState` | `GalleryView.tsx:234`，文案「当前视图暂无照片」，动作「重置筛选条件」 |
| 侧栏统计加载 | `LoadingState`（skeleton） | `Sidebar.tsx:102`，`rows={5}` + `compact` |
| 侧栏统计失败 | `ErrorState`（compact） | `Sidebar.tsx:105`，标题「图库统计加载失败」 |
| 检查器未选照片 | `EmptyState` | `InspectorPanel.tsx:152`，标题「尚未选择照片」 |
| 后端连接失败（启动页） | `ErrorState` | `frontend/src/App.tsx:327`，按钮「重试连接后端」 |
| 应用根渲染异常 | `ErrorBoundary` | `main.tsx:9`，标题「PixelFlow Studio 界面渲染出错」 |
| 侧栏 / 图库 / 检查器局部渲染异常 | `ErrorBoundary`（compact） | `WorkspacePage.tsx:1244`、`:1302`、`:1383` |
| 操作反馈 | Toast | `WorkspacePage.tsx` 的 `.toast-stack`，`role="status"` / `role="alert"` |

### 4.3 新增状态时

1. 数据为空：用 `EmptyState`，并提供与空因匹配的动作；不要只写一句说明。
2. 区域加载：用 `LoadingState` 骨架屏；需要卡片轮廓时沿用 `.gallery-skeleton-*` 类，不要另起一套骨架。
3. 请求失败：用 `ErrorState` 并在调用方传入 `onRetry`；错误详情放 `detail`（等宽小字），不要拼进标题。
4. 渲染崩溃：交给 `ErrorBoundary`；数据请求错误不要塞给 `ErrorBoundary`，两者职责不同（见组件内注释）。
5. 不要用 Toast 代替错误态：Toast 会自动消失，不能承载需要用户处理的问题（参见 [OPTIMIZATION-AUDIT.md](OPTIMIZATION-AUDIT.md) 第 27 条）。
6. 不要新写 `.state-*` 之外的平行状态类；扩展现有组件 props 即可。

---

## 5. 无障碍基线

### 5.1 焦点与键盘

- **焦点可见**：全局 `:focus-visible` 使用 `--focus-ring-width`（2px）、`--focus-ring-color`（`#60a5fa`）、`--focus-ring-offset`（2px），见 `styles/base.css`。不要删除外轮廓；自定义焦点样式必须保持同样可见度。
- **键盘可达**：非原生可点击项（如侧栏 `div` 导航）带 `role="button"`、`tabIndex={0}`，并支持 `Enter` / `Space` 触发（`Sidebar.tsx:75` 的 `navKeyDown`）；图库多选是 `role="checkbox"` + `aria-checked`；视图切换是 `role="tablist"` / `role="tab"` + `aria-selected`。
- **跳转主内容**：`.skip-link`（「跳到主内容」）指向 `main#pf-main`，`main` 带 `tabIndex={-1}`（`WorkspacePage.tsx:1191`、`:1241`）。
- **弹窗焦点管理**：`useDialogA11y`（`frontend/src/hooks/useDialogA11y.ts`）在打开时把焦点移到首个可聚焦控件，`Tab` / `Shift+Tab` 在弹窗内循环，`Esc` 关闭，关闭后把焦点还原到打开前的元素。所有 `Modals.tsx` 弹窗、`ShortcutHelp`、`SdImportModal`、图库绑定弹窗均已接入。

### 5.2 语义与 ARIA

- 弹窗使用 `role="dialog"`（删除确认为 `role="alertdialog"`）+ `aria-modal="true"` + `aria-labelledby` 指向标题。
- 图标按钮必须有 `aria-label`；纯装饰图标加 `aria-hidden="true"`（如密度图标、加载 spinner）。
- 当前态用 `aria-current="page"`（侧栏导航）、`aria-pressed`（密度按钮）、`aria-selected`（视图/账号标签页）、`aria-checked`（图库多选）。
- 异步与提示区域用 `role="status"` / `role="alert"` + `aria-live`，加载中加 `aria-busy="true"`。
- 快捷键入口按钮带 `aria-keyshortcuts="?"`（`TopBar.tsx:289`）。

### 5.3 对比度

深色底上文字对比度实测（2026-12-09 用 WCAG 相对亮度公式复算）：

| 文字 token | `--bg-app` | `--bg-panel` | `--bg-card` | `--bg-elevated` | 结论 |
| :--- | ---: | ---: | ---: | ---: | :--- |
| `--text-primary` `#f1f5f9` | 17.63 | 16.69 | 14.57 | 15.58 | 通过 |
| `--text-secondary` `#94a3b8` | 7.53 | 7.13 | 6.22 | 6.66 | 通过 |
| `--text-muted` `#8b98ab` | 6.60 | 6.25 | 5.45 | 5.83 | 通过（AA ≥4.5） |
| `--accent-text` `#60a5fa` | 7.60 | 7.19 | 6.28 | 6.71 | 通过 |
| `--rose-text` `#f87171` | 6.98 | 6.61 | 5.77 | 6.17 | 通过 |

约定：正文与说明文字只用 `--text-*` 与 `*-text` 变体；`--accent` / `--rose` 只用于图标、边框与背景，不直接用作小号正文色。

### 5.4 动效与跳转

- `@media (prefers-reduced-motion: reduce)` 在 `base.css` 全局把动画/过渡压到 `0.001ms`，并关闭 `scroll-behavior`。
- 新增 JS 动画（如对比视口缩放）需自行检查该偏好，不要只依赖 CSS 兜底。
- 页面切换不整页刷新；弹层关闭后焦点必须回位（由 `useDialogA11y` 保证）。

### 5.5 新增组件检查清单

1. 可点击元素优先用 `<button>` / `<a>`；必须是 `div` 时补 `role` + `tabIndex` + 键盘处理。
2. 图标按钮补 `aria-label`；装饰图标补 `aria-hidden="true"`。
3. 弹窗补 `role="dialog"`（破坏性操作可用 `alertdialog`）、`aria-modal`、`aria-labelledby`，并接入 `useDialogA11y`。
4. 异步区域补 `role` / `aria-live` / `aria-busy`。
5. 颜色只用 token，并核对 4.5:1；新颜色先进 `tokens.css`。
6. 不删除 `:focus-visible`；自定义焦点要可见。
7. 触控/窄屏按钮的可点区域不小于现有 `--control-h-sm` 节奏。

---

## 6. 附录：界面文案清单

### 6.1 待统一文案（未实施）

以下问题已在代码中逐条核对（行号基于 `feat/opt-ui-revamp` @ `354b931`），**本次只登记，不改组件**，留给后续实施：

| # | 位置 | 现文案 | 建议文案 | 理由 |
| ---: | :--- | :--- | :--- | :--- |
| 1 | `components/GalleryView.tsx:234-243` | 空态统一为「当前视图暂无照片」+ 按钮「重置筛选条件」 | 图库无照片时：「图库还是空的」+「导入照片」；筛选无结果时保留现文案 | 两种空因共用一套话术；图库为空时点「重置筛选条件」没有任何作用 |
| 2 | `pages/WorkspacePage.tsx:1478`、`components/ShortcutHelp.tsx:20` | 状态栏「长按看原图」/ 帮助层「按住查看原图」 | 统一为「按住看原图」 | 桌面端是鼠标按住查看；「长按」更常用于触屏，两处措辞不一致 |
| 3 | `pages/WorkspacePage.tsx:1477`、`components/GalleryView.tsx:173`、`components/GalleryView.tsx:407` | 「盯眼 100%」「100% 盯眼核焦」 | 「100% 对焦核查」或「眼部 100% 放大」 | 「盯眼」是内部黑话，用户无法从字面理解该功能 |
| 4 | `components/GalleryView.tsx:141-142` | 「仅看 Ps 引擎 B (.psd)」「仅看 引擎 A (内置极速)」 | 「仅看引擎 B（Photoshop）」「仅看引擎 A（内置）」 | 大小写与中英混排不统一，A 项缺对外说明；删除弹窗 `Modals.tsx:986` 用的是「引擎 A/B」 |
| 5 | `components/InspectorPanel.tsx:552`、`components/TopBar.tsx:91` | 「Ps 引擎 B」「PS Agent 已就绪」 | 「引擎 B（Photoshop）」；徽标改「修图环境已就绪」 | 同一对象三种叫法；「PS Agent」未在 README/术语表中定义，且徽标实际是环境自检结果 |
| 6 | `components/states/ErrorState.tsx:19`、`components/GalleryView.tsx:228`、`components/Sidebar.tsx:108`、`frontend/src/App.tsx:278` | 「本地服务」「本地后端」「桌面后端」混用 | 统一为「本地服务」 | 同一类连接故障三种叫法，用户排障时分不清是否同一件事 |
| 7 | `components/InspectorPanel.tsx:155` | 「请点击左侧或画廊中的任意照片」 | 「请点击中间画廊中的任意照片」 | 左侧是导航栏，点它不会选中照片，指引与界面结构不符 |
| 8 | `components/Sidebar.tsx:233` | 「快捷键 X 标废 · 待隔离」 | 「快捷键 X 标记淘汰」 | 「标废」不是产品里的标准词（其它位置均用「淘汰」）；「待隔离」没有对应可操作功能 |
| 9 | `components/Sidebar.tsx:367`、`components/Sidebar.tsx:381` | 「watchdog 监听中」「待下载权重」 | 「图库监听中」「离线模型未就绪」 | 把实现细节（watchdog、权重）暴露给用户，且没有下一步行动指引 |
| 10 | `components/MobileAppView.tsx:730`、`components/MobileAppView.tsx:1010` | 页面标题「照片」/ 底部 Tab「相册」 | 统一为「相册」 | 同一入口两个名字，移动端导航与页头不一致 |
| 11 | `components/Modals.tsx:846` | 「本地物理目录直管规范 (PRD 2.2) & 工作区切换」 | 「本地目录与工作区」 | 标题里写 PRD 编号和「直管规范」，用户不知道能做什么 |
| 12 | `components/Modals.tsx:457` | 「自定义分类规则与置信度配置 (FR-105 · config.yaml)」 | 「自定义分类规则」（需求号与配置文件名移到弹窗内说明） | 内部需求号与配置文件名不应出现在用户标题 |
| 13 | `components/AuthGatePage.tsx:582` | 「尚未检测到 VITE_SUPABASE_URL 与 VITE_SUPABASE_PUBLISHABLE_KEY，请检查…」 | 面向开发者保留变量名；面向用户先说明「此构建未配置云登录」 | 纯环境变量报错，终端用户无法据此操作 |
| 14 | `pages/WorkspacePage.tsx:1468` | 状态栏「截图隔离」 | 「截图与文档已隔离」 | 侧栏与文档统一叫「截图与文档」，状态栏缩写造成同一概念两个名字 |
| 15 | `components/TopBar.tsx:241`、`components/InspectorPanel.tsx:642` | 同一 `FR-201` 同时标注「重新初筛/聚类」与「调色方案库」 | 按 PRD 只保留正确归属（FR-201 为影调直方图/调色） | 需求号指错功能，用户与开发者都会对不上号；需产品确认后统一 |

### 6.2 维护约定

1. 新增界面文案时，先在本附录登记「位置 / 现文案 / 建议 / 理由」，实施后再回填。
2. 同一概念只保留一个叫法：引擎用「引擎 A（内置）/ 引擎 B（Photoshop）」，截图隔离用「截图与文档」，连接失败用「本地服务」。
3. 需求号（`FR-xxx`）、配置文件名（`config.yaml`）、环境变量名不进入面向用户的按钮与标题。
4. 空态必须能回答「为什么空、下一步做什么」，且动作与空因匹配。
5. 修改文案时同步检查 `README.md` 第 2 节与本文件 1–5 章是否需要更新。
