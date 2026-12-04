# 产品需求文档（PRD）：PixelFlow Studio V3.0

| 文档属性 | 内容说明 |
| :--- | :--- |
| **产品名称** | PixelFlow Studio（本地 AI 选片、归档与前置工作台） |
| **文档版本** | V3.1（战略重构版：Supabase 云端中心账号 + 本地离线宽限期 + AI 废片初筛与连拍选最佳闭环） |
| **覆盖平台** | macOS / Windows 桌面端（本地算力中心）+ Android / 局域网移动端 Web UI（随身协同端）+ Supabase（云端账号中心） |
| **核心技术栈** | Tauri v2 (React + TypeScript + Rust + WebGL) + Supabase (Auth + PostgreSQL + RLS) + Python FastAPI + SQLite (WAL) + OpenCV + ONNX Runtime (YuNet / SigLIP2 / Eye-State) |
| **核心理念** | 账号云端轻托管、照片与 AI 100% 本地只读、极速选片无缝交接 LR/PS、带鉴权保护的局域网跨端协同 |

---

## 1. 产品背景与战略定位

### 1.1 为什么从 V2 升级到 V3？
V2 版本主打“本地分类 + 内置调色”，但在真实摄影场景下存在定位夹缝：精修上限打不过 Photoshop / Lightroom（16-bit RAW 宽容度、AI 蒙版、去杂物），手机快修路径又不如 Snapseed 顺手。

V3 将产品重心彻底收束为 **“进 Lightroom / Photoshop 之前的前置自动化选片与归档工作台”**，解决摄影爱好者和创作者外拍后最耗神、且商业修图软件自动化程度不足的真实痛点：
1. **选片极度耗时**：一次外拍 500–1000 张照片（含大量高速连拍），逐张放大检查是否跑焦、闭眼、过曝，往往耗掉 1–2 小时。
2. **硬盘归档杂乱**：相机 RAW/JPG 与手机照片、聊天截图混杂，按时间和题材手动建目录痛苦；Lightroom 仅管虚拟目录库，不整理物理文件。
3. **局域网跨端缺乏安全边界**：V2 局域网服务直接开放端口，在公司/咖啡厅/合租 Wi-Fi 下存在隐私暴露风险，且不支持多用户图库隔离。

### 1.2 核心产品闭环
```text
账号登录 / 设备授权
  → 拖拽导入 / 监听 Inbox_Mobile / EXIF & RAW 解码
  → 离线 AI 体检（场景分类 + 主体锐度 + 闭眼检测 + 曝光诊断 + 连拍聚类选 Best）
  → 键盘流极速审片（连拍折叠 + 盯眼 100% 核焦 + P/X 标记 + 可选风格预览）
  → 废片安全隔离 (_Rejects/) + 精选物理归档 + 生成标准 .xmp Sidecar 一键交接 LR/PS
```

### 1.3 目标用户画像
- **摄影爱好者 / 兼职摄影师**：使用微单/单反拍 RAW+JPG，需要快速从数百张连拍中筛出 10% 精选图，再送入 Lightroom / Photoshop 精修。
- **注重隐私与本地存储的个人/家庭用户**：拒绝高昂商业云盘订阅，希望手机与电脑通过局域网安全同步并自动整理照片，支持多人各自独立登录管理图库。

---

## 2. 系统架构与物理目录规范

### 2.1 总体架构（云端轻账号 + 本地重算力）
- **云端账号中心（Supabase）**：仅托管用户注册/登录（`auth.users`）与基础档案表（`public.profiles`，含昵称、客户端版本、最后活跃时间等），**绝不上传任何照片、缩略图或 EXIF 隐私数据**。开发者可在 Supabase 后台实时查看所有已注册与活跃用户。
- **桌面端（macOS / Windows）**：Tauri v2 容器内置 Python FastAPI Sidecar。前端通过 `@supabase/supabase-js` 完成登录并获取 JWT；本地 FastAPI 缓存 Supabase JWKS 公钥实现**本地离线验签**，同时负责文件监听、RAW/HEIF 解码、离线 ONNX 推理（YuNet + SigLIP2 + 眼部开闭）、连拍聚类、`.xmp` 生成与可选 PS 桥接。
- **移动端（Android APK / 局域网 Web UI）**：通过桌面端生成的 3 分钟一次性二维码/配对码（或同账号登录）完成局域网授权，直连用户自己的桌面端 Sidecar 看精选成片、轻量选片与上传照片至 `Inbox_Mobile/`。

### 2.2 本地物理目录结构（多用户图库隔离）
每个账号可绑定独立的本地图库根目录（如 `~/Pictures/PixelFlow`），严格保证**原图只读无损**与**废片可恢复隔离**：

```text
<LibraryRoot>/
├── Inbox_Mobile/                   # 手机端上传 / 待自动消费收件箱
├── 2026-12/                        # 按 EXIF 拍摄年月自动归档
│   ├── 人像/
│   │   ├── IMG_4021.ARW            # 原始底片（全程只读，永不覆盖像素）
│   │   └── IMG_4021.xmp            # [V3 新增] 标准 Adobe Sidecar（星级/色标/标签）
│   ├── 自然风光/
│   ├── 街拍/
│   └── 美食/
├── 归档/
│   └── 截图与文档/                  # 自动隔离的杂图，主时间轴默认隐藏
├── 待确认/                         # 分类置信度低于阈值，待人工纠偏
├── _Rejects/                       # [V3 新增] 已淘汰废片安全隔离区（可一键还原或手动清空）
├── Export_Selected/                # [V3 新增] 一键打包的本次精选原图出口（支持硬链接/复制）
└── .pixelflow/                     # 隐藏工作区（衍生数据与状态库）
    ├── library.db                  # SQLite WAL 核心数据库
    ├── config.yaml                 # 分类规则、选片阈值、预设映射
    ├── thumbnails/                 # WebP 缩略图
    ├── renders/                    # 风格预览成片
    └── projects/                   # 引擎 B 生成的 .psd 工程文件
```

本地仅在 `~/.pixelflow-studio/local_auth.db` 缓存局域网配对码、已授权手机设备会话及加密的离线宽限凭证；云端账号数据统一托管在开发者的 **Supabase PostgreSQL** 实例中。

---

## 3. 核心数据模型（云端 Supabase PostgreSQL + 本地 SQLite）

### 3.1 云端账号与档案表（Supabase PostgreSQL）

Supabase 内置 `auth.users` 表自动管理邮箱、密码哈希（bcrypt）、注册时间与最近登录时间；同时在 `public` Schema 下创建 `profiles` 表记录业务字段，供开发者在后台查看用户使用情况：

#### 表 1：`public.profiles`（云端用户扩展档案）
| 字段名 | 类型 | 说明 |
| :--- | :--- | :--- |
| `id` | `uuid` (PK, FK → `auth.users.id`) | 与 Supabase Auth 用户 ID 一一对应 |
| `email` | `text` | 注册邮箱（便于后台直观检索） |
| `display_name` | `text` | 用户昵称 |
| `plan` | `text` | 账号等级，默认 `'free'`（预留 `'beta'` / `'pro'`） |
| `app_version` | `text` | 最近登录使用的客户端版本号（如 `3.0.0`） |
| `platform` | `text` | 客户端系统（`macos` / `windows` / `android`） |
| `last_seen_at` | `timestamptz` | 最近活跃时间（每次打开软件静默上报） |
| `created_at` | `timestamptz` | 注册时间 |

#### 建表、自动同步触发器与 RLS 安全策略（可直接粘贴至 Supabase SQL Editor 执行）
```sql
-- 1. 创建用户扩展档案表
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text,
  display_name text,
  plan text not null default 'free',
  app_version text,
  platform text,
  last_seen_at timestamptz not null default now(),
  created_at timestamptz not null default now()
);

-- 2. 开启行级安全策略（RLS）：确保前端暴露 anon key 时，用户只能读写自己那一行
alter table public.profiles enable row level security;

create policy "Users can view own profile"
  on public.profiles for select
  using (auth.uid() = id);

create policy "Users can update own profile"
  on public.profiles for update
  using (auth.uid() = id)
  with check (auth.uid() = id);

-- 3. 新用户注册时自动写入 public.profiles
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
  insert into public.profiles (id, email, display_name)
  values (
    new.id,
    new.email,
    coalesce(new.raw_user_meta_data ->> 'display_name', split_part(new.email, '@', 1))
  );
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute procedure public.handle_new_user();
```

### 3.2 本地局域网配对与设备表（`~/.pixelflow-studio/local_auth.db`）

#### 表 2：`lan_pairing_codes`（局域网移动端快捷配对表）
| 字段名 | 类型 | 说明 |
| :--- | :--- | :--- |
| `code` | TEXT (PK) | 6 位数字配对码或一次性扫码 Token |
| `supabase_user_id` | TEXT | 当前桌面端登录的 Supabase `user.id` |
| `expires_at` | TEXT | 极短有效期（默认 3 分钟） |
| `used_at` | TEXT (Nullable) | 已消费时间（一次性有效） |

#### 表 3：`lan_device_sessions`（本机已授权的手机/浏览器设备）
| 字段名 | 类型 | 说明 |
| :--- | :--- | :--- |
| `id` | TEXT (PK) | 本地设备会话 ID |
| `supabase_user_id` | TEXT | 所属用户 ID |
| `token_hash` | TEXT | 局域网访问 Token 的 SHA-256 哈希 |
| `device_name` | TEXT | 设备标识（如 `Xiaomi 15 Android`） |
| `ip_address` | TEXT | 局域网 IP |
| `expires_at` | TEXT | 有效期（默认 30 天） |
| `revoked_at` | TEXT (Nullable) | 桌面端一键踢下线时间 |
| `last_active_at` | TEXT | 最后活跃时间 |

### 3.3 照片索引表扩展（`library.db` 升级至 `SCHEMA_VERSION = 3`）
在现有 `photos` 表与 `photo_renders` 表基础上，为 `photos` 表新增以下选片核心字段：

| 字段名 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `cull_status` | TEXT | `'unreviewed'` | 选片状态：`unreviewed`（未审）/ `pick`（精选）/ `reject`（淘汰） |
| `cull_score` | REAL | `0.0` | AI 综合质量分（0–100），用于连拍组内排序 |
| `sharpness_score` | REAL | `0.0` | 主体清晰度分（0–100，优先考核人脸/眼部） |
| `eye_status` | TEXT | `'unknown'` | 眼部状态：`open` / `closed` / `unknown`（无人脸或大侧脸） |
| `exposure_status` | TEXT | `'normal'` | 曝光诊断：`normal` / `overexposed` / `underexposed` |
| `reject_reasons` | TEXT | `'[]'` | JSON 数组，记录 AI 标废原因，如 `["blur", "eyes_closed"]` |
| `faces_json` | TEXT | `'[]'` | 持久化 YuNet 人脸框与 5 关键点归一化坐标（支撑前端一键盯眼放大） |
| `burst_group_id` | TEXT | `NULL` | 所属连拍组 ID；`NULL` 表示非连拍单张 |
| `is_burst_best` | INTEGER | `0` | 是否为该连拍组 AI 推荐最佳（`1` 是 / `0` 否） |

---

## 4. 功能需求详述

### 4.1 模块一：Supabase 云端账号与本地鉴权模块（FR-000）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-001** | **云端注册与登录页** | `P0` | 1. 前端集成 `@supabase/supabase-js`，使用邮箱 + 密码（可选昵称）调用 Supabase Auth 注册与登录；注册信息自动落入开发者的 Supabase `auth.users` 与 `public.profiles`。<br>2. **隐私透明告知**：登录页底部明确标注「仅同步账号登录状态，照片与 AI 识别全程在本地完成，绝不上传云端」。<br>3. 首次登录后引导选择本机图库目录（每个 `supabase_user_id` 在本机独立记录对应的 `library_root`）。 |
| **FR-002** | **静默续期、活跃上报与 7 天离线宽限** | `P0` | 1. 登录成功后由 Supabase SDK 自动维护 `access_token` / `refresh_token`，每次启动联网时静默更新 `public.profiles` 的 `app_version`、`platform` 与 `last_seen_at`。<br>2. **离线宽限机制**：本地 FastAPI 缓存 Supabase JWKS 公钥与最近一次校验通过的签名快照，外拍无网环境下支持 **7 天内离线正常打开软件并完成全部本地选片与归档**，恢复联网后自动静默刷新 Token。 |
| **FR-003** | **移动端局域网扫码 / 配对码登录** | `P0` | 1. 桌面端已登录状态下，「连接手机」弹窗生成 **3 分钟有效的一次性二维码与 6 位数字配对码**（写入本机 `lan_pairing_codes`）。<br>2. 手机端（Android App 或局域网浏览器）扫码或输入配对码换取本机局域网访问 Token，无需手机端再连海外节点即可安全访问电脑图库，杜绝同 Wi-Fi 下陌生人偷看。 |
| **FR-004** | **局域网设备管理与退出登录** | `P1` | 桌面端「账号与安全」面板展示当前 Supabase 账号信息、支持修改昵称/退出登录，并列出当前已授权的局域网手机设备（设备名、IP、最后活跃时间），支持一键踢下线。 |
| **FR-005** | **本地 FastAPI 全链路鉴权** | `P0` | 除 `/api/health` 与 `/api/auth/pair/exchange` 外，所有本地 REST API（含缩略图/原图流）与 WebSocket 握手均必须校验有效的 **Supabase JWT**（桌面端）或 **局域网设备 Token**（移动端），未授权返回 `401 Unauthorized`。 |
| **FR-006** | **Supabase 免费版运维防坑配置** | `P1` | 1. 区域优先选择 **Singapore** 或 **Tokyo** 降低国内直连延迟。<br>2. 面向朋友内测阶段在后台关闭「Confirm email」（或配置自有 SMTP），规避免费版内置发信每小时限额。<br>3. 配置 GitHub Actions 定时任务每 5 天轻量 ping 一次 Supabase，防止免费版 7 天无请求自动休眠。 |

### 4.2 模块二：零破坏导入、监听与智能分类归档（FR-100）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-101** | **多入口导入与静默监听** | `P0` | 支持桌面端原生拖拽导入、文件夹批量导入与 `Inbox_Mobile/` 后台 `watchdog` 监听；MD5 去重；完整支持 JPG/PNG/WebP/HEIC 及主流相机 RAW（ARW/CR2/CR3/NEF/RAF/DNG），自动解析 EXIF/XMP 与厂商私有信息，支持手动补录 EXIF。 |
| **FR-102** | **离线视觉识别与关键点提取** | `P0` | 1. **YuNet 人脸 + 5 关键点**：升级现有 `detector.py`，保留双眼、鼻尖、嘴角归一化坐标存入 `faces_json`。<br>2. **SigLIP2 INT8 ONNX**：零样本中英文场景匹配，同时持久化 768 维 L2 归一化特征向量（同时服务以文搜图与连拍聚类）。 |
| **FR-103** | **物理分级归档与杂图隔离** | `P0` | 按 `YYYY-MM/<分类>/` 物理移动归档原图（只读不改像素）；低于置信度阈值（默认 `0.45`）入 `待确认/`；截图与文档自动归档并隐藏于主时间轴、跳过选片打标与滤镜预览。 |
| **FR-104** | **分类纠偏与自定义规则** | `P1` | 支持画廊拖拽改分类、自定义提示词与归档目录映射。 |

### 4.3 模块三：AI 废片初筛与连拍选最佳引擎（FR-200，V3 核心）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-201** | **主体失焦 / 模糊检测** | `P0` | 1. **防大光圈浅景深误杀**：存在人脸时，仅在 YuNet 人脸框（眼部加权）的高清解码图上计算 Tenengrad 梯度与 Laplacian 方差；无人脸时将画面切分 4×4 网格，取清晰度最高的前 25% 区域均值作为主体锐度。<br>2. 映射为 `sharpness_score`（0–100），低于配置阈值（默认 `25`）在 `reject_reasons` 中记入 `"blur"`。 |
| **FR-202** | **人像闭眼检测** | `P0` | 1. 基于 `faces_json` 中的双眼坐标，按眼距自适应裁出左右眼 Patch，送入轻量眼部开闭二分类 ONNX 模型（模型体积 < 2MB）。<br>2. **防误杀门控**：仅对面积占比 ≥ 1.5% 且非大角度侧脸（通过鼻尖与双眼相对位置判断）的主人物触发判别；判定闭眼则标记 `eye_status = "closed"` 并记入 `"eyes_closed"`。 |
| **FR-203** | **严重过曝 / 欠曝检测** | `P0` | 复用直方图与人脸亮度诊断：主人物人脸均值 `> 0.90` 或 `< 0.15`，或全局高光死白 `> 25%` / 暗部死黑 `> 35%` 时标记 `exposure_status` 并在 `reject_reasons` 中记入 `"overexposed"` / `"underexposed"`。 |
| **FR-204** | **相似连拍聚类与组内选 Best** | `P0` | 1. **时间 + 视觉双维聚类**：按 `exif_taken_at` 排序，满足「相邻时间差 ≤ 8 秒」且「SigLIP2 余弦相似度 ≥ 0.88」的连续照片合并为同一 `burst_group_id`（阈值可在设置中微调）。<br>2. **组内自动打分**：按公式 `0.45*主体锐度 + 0.30*睁眼状态 + 0.15*曝光健康度 + 0.10*构图人脸占比` 计算 `cull_score`，每组最高分且无硬伤的照片自动标记 `is_burst_best = 1`。 |
| **FR-205** | **安全废片隔离机制** | `P0` | 执行「清理已淘汰废片」时，**严禁直接物理删除**，而是原子移动至 `<LibraryRoot>/_Rejects/` 隔离目录，数据库保留可还原记录；用户可在「废片隔离区」一键还原误杀照片，或二次确认后彻底释放磁盘空间。 |

### 4.4 模块四：键盘流选片工作台与盯眼对比视图（FR-300）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-301** | **选片导向的三栏工作台** | `P0` | 左侧边栏置顶「选片漏斗」筛选：`全部`、`★ AI 推荐精选`、`✓ 已精选 (Pick)`、`⚠️ 疑似废片（按模糊/闭眼/过曝子项筛选）`、`✕ 已淘汰 (Reject)`；顶部工具栏新增「重新初筛/聚类」与「一键处理已标记」入口。 |
| **FR-302** | **连拍堆叠与 2–4 图并排对比** | `P0` | 画廊支持开启「连拍折叠」模式：同组连拍默认仅显示 `is_burst_best` 封面卡，角标显示 `连拍 ×N`；点击展开组内全部照片，支持勾选 2–4 张进入横排同屏对比模式，卡片底部直观展示锐度分、眼部图标与废片警示标签。 |
| **FR-303** | **盯眼 / 主焦点 100% 联动放大** | `P0` | 在单图大图或 2–4 图连拍对比模式下，按下 **`E` 键**（或点击「盯眼核焦」），前端读取 `faces_json` 的眼部坐标（无人脸则取高清晰度主焦点），**自动将对比中的所有照片同步放大至 100% 并居中锁定到眼睛位置**，支持同步拖拽平移核验对焦。 |
| **FR-304** | **全键盘流审片快捷键** | `P0` | - `P`：标记精选（Pick）并自动跳下一张/下一组<br>- `X`：标记淘汰（Reject）并自动跳下一张<br>- `U`：重置为未审（Unreviewed）<br>- `E`：开关 100% 盯眼核焦<br>- `Space`：瞬时切换原始底片 / 风格预览<br>- `← / →`：组内切图；`↑ / ↓`：切换连拍组 |
| **FR-305** | **离线自然语言搜图** | `P1` | 保留并增强现有 SigLIP2 搜图，支持组合选片状态筛选（例如：只在「已精选」中搜索“海边日落”）。 |

### 4.5 模块五：选片期风格预览与 LR/PS 无缝交接（FR-400）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-401** | **选片期风格预览开关** | `P1` | 保留现有引擎 A（OpenCV + 5 套 3D LUT + WebGL 实时渲染）与 PS 交互式直方图，作为右侧检查器的可折叠「风格预览」面板，帮助用户在选片阶段快速评估 RAW 潜力，不抢占选片主流程视觉焦点。 |
| **FR-402** | **标准 `.xmp` Sidecar 导出** | `P0` | 针对标记为 `Pick`（及可选 `Reject`）的照片，在原图同目录生成标准 Adobe XMP Sidecar 文件（如 `IMG_4021.xmp`），写入 `xmp:Rating`（如 Pick=5 星）、`xmp:Label`（如绿色）、`dc:subject`（场景分类关键词），确保 Lightroom / Bridge / Camera Raw 导入时 100% 自动继承选片结果。 |
| **FR-403** | **一键交接与精选打包** | `P0` | 提供三个一键出口：<br>1. **仅写 XMP 并在系统打开**：写入 `.xmp` 并定位目录/唤起 Lightroom 导入。<br>2. **打包至 `Export_Selected/`**：将本次 `Pick` 的原图（优先硬链接零额外空间占用，跨盘自动复制）及 `.xmp` 汇总至独立目录。<br>3. **导出成片**：将带风格预览的 JPG 批量导出供发图/交付初稿。 |
| **FR-404** | **单张精选直推 Photoshop** | `P1` | 保留现有引擎 B（`FR-300` 环境自检 + `.jsx` 创建非破坏调整图层生成 `.psd`），定位于“从精选里挑出最满意的 3–5 张直推 PS 精修”。 |

### 4.6 模块六：局域网移动端随身协同（FR-500）

| 需求编号 | 需求名称 | 优先级 | 详细功能描述 |
| :--- | :--- | :--- | :--- |
| **FR-501** | **移动端安全登录与连接** | `P0` | Android App（复用现有 Rust LAN 桥接）与局域网 Web UI 接入 `FR-002` / `FR-003`，支持扫码/配对码一键连接桌面端并自动维护登录态。 |
| **FR-502** | **移动端轻量选片与传图** | `P1` | 保留现有「相册 / 传电脑」两栏体验，在移动端大图预览中新增轻量 `✓ 精选` / `✕ 淘汰` 快捷按钮（实时同步桌面端数据库），支持多选照片上传至 `Inbox_Mobile/`。 |

---

## 5. 核心 API 接口规划

### 5.1 鉴权与局域网设备路由
- **云端账号操作（前端直连 Supabase Auth SDK）**：`signUp`（注册）、`signInWithPassword`（登录）、`signOut`（登出）、`refreshSession`（续期）、`profiles` 上报活跃状态。
- **本地 Sidecar 鉴权与配对路由 (`/api/auth`)**：
  - `POST /api/auth/verify` — 桌面端提交 Supabase JWT，本地 FastAPI 用缓存的 JWKS 公钥验签并刷新 7 天离线宽限快照
  - `GET  /api/auth/offline-status` — 查询当前是否处于离线宽限有效期内
  - `POST /api/auth/pair/create` — 桌面端生成 3 分钟有效的扫码 Token 与 6 位局域网配对码
  - `POST /api/auth/pair/exchange` — 移动端凭配对码换取本机局域网访问 Token
  - `GET  /api/auth/lan-devices` — 查看当前本机已授权的局域网手机/浏览器设备列表
  - `DELETE /api/auth/lan-devices/{session_id}` — 一键撤销指定手机设备的局域网访问权限

### 5.2 选片与交接路由 (`/api/culling`)
- `POST  /api/culling/analyze` — 对全库或指定时间范围/目录重新执行废片检测与连拍聚类
- `GET   /api/culling/groups` — 获取折叠后的连拍组与单张混合列表（支持按选片状态/废片原因筛选）
- `PATCH /api/culling/status` — 单张或批量更新 `cull_status`（`pick` / `reject` / `unreviewed`）
- `POST  /api/culling/commit` — 提交选片结果（支持勾选：废片移入 `_Rejects/`、精选写入 `.xmp`、硬链接打包至 `Export_Selected/`）
- `POST  /api/culling/rejects/restore` — 从 `_Rejects/` 还原指定照片至原归档目录
- `DELETE /api/culling/rejects/empty` — 二次确认后清空 `_Rejects/` 释放空间

---

## 6. 非功能性需求（NFR）与安全底线

| 维度 | 具体指标与约束 |
| :--- | :--- |
| **选片分析性能** | 1. 单张照片锐度 + 曝光 + 闭眼综合分析耗时 **< 120ms**（CPU）。<br>2. 1,000 张照片的 SigLIP2 向量连拍聚类耗时 **< 500ms**。<br>3. 键盘流切图（`P` / `X` / `←` / `→`）本地响应延迟 **< 30ms**，预加载前后 3 张预览图。 |
| **原图数据安全** | 1. 严禁修改原始图片像素；`.xmp` 仅作为独立旁车文件写入。<br>2. 淘汰操作默认只打标签，提交后仅移入 `_Rejects/` 隔离目录，必须由用户主动二次确认才物理删除。 |
| **账号与局域网安全** | 1. 前端仅内置 Supabase `SUPABASE_URL` 与公开 `ANON_KEY`，严禁在客户端出现 `service_role` 密钥；`public.profiles` 强制开启 RLS。<br>2. 除健康检查与配对换 Token 接口外，本地所有 API、图片静态流与 WebSocket 必须强制校验 Supabase JWT 或局域网设备 Token。<br>3. 局域网配对码 3 分钟过期且单次消费即失效；云端严禁上传任何照片与 EXIF 数据。 |

---

## 7. 分阶段迭代路线图

| 迭代阶段 | 预计周期 | 核心交付与验收标准 |
| :--- | :--- | :--- |
| **Phase 1：Supabase 登录底座 + 选片核心骨架** | 第 1 周 | 1. 创建 Supabase 项目并执行 `profiles` 建表与 RLS SQL；前端接入 `@supabase/supabase-js` 登录注册页；后端实现 JWKS 本地验签与 7 天离线宽限。<br>2. 完成 `library.db` v3 迁移、`culling/` 模块（锐度 + 曝光 + SigLIP2 连拍聚类，零新模型依赖）。<br>3. 左侧边栏选片筛选器 + 键盘流 `P/X/U` 审片闭环。 |
| **Phase 2：盯眼核焦 + 闭眼检测** | 第 2 周 | 1. `detector.py` 保留 YuNet 5 关键点并持久化 `faces_json`。<br>2. `download_models.py` 接入轻量眼部开闭 ONNX 模型，补齐闭眼初筛。<br>3. 前端上线连拍堆叠卡片、2–4 图并排对比及 **`E` 键 100% 盯眼联动放大**。 |
| **Phase 3：LR/PS 交接闭环 + 废片隔离** | 第 3 周 | 1. 完成 `xmp_writer.py` 生成标准 Adobe `.xmp`（验证 Lightroom / Camera Raw 自动识别星级与标签）。<br>2. 完成 `_Rejects/` 安全隔离与一键还原、`Export_Selected/` 硬链接打包出口。 |
| **Phase 4：移动端扫码登录与协同升级** | 第 4 周 | 1. 桌面端「连接手机」接入动态二维码/6 位配对码与设备会话管理面板。<br>2. Android App / 局域网 Web 端接入鉴权登录与移动端轻量选片同步。 |
