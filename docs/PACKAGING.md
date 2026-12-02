# PixelFlow Studio 多端打包指南（macOS / Windows / Android）

本项目已按 Tauri v2 多平台规范完成图标、配置隔离与 Sidecar 参数准备：

| 目标平台 | 安装包产物 | 架构形态 | 当前仓库就绪状态 |
| :--- | :--- | :--- | :--- |
| **macOS** | `.app` / `.dmg` | Tauri 桌面壳 + PyInstaller 内嵌 Python AI/EXIF/PS 后端 Sidecar | 图标、配置、`build_sidecar.py` 与权限已就绪（需在本机安装 Rust 与 PyInstaller 后构建） |
| **Windows** | `.exe` (NSIS) / `.msi` | Tauri 桌面壳 + PyInstaller `.exe` Sidecar（含 `rawpy`/`onnxruntime`/`pillow_heif`/`freeze_support`） | 图标、Windows 覆盖配置与打包脚本已就绪 |
| **Android 手机** | `.apk` / `.aab` | Tauri v2 Android Shell（连接局域网内的 Mac/Windows 后端运行） | 已剥离桌面 Sidecar 依赖、生成 Android 自适应图标、配好手机响应式布局与「📡 连接」配置入口（需本机配置 Rust Android Target + Android SDK/NDK 后出包） |

> **说明**：PyInstaller、`onnxruntime`、`rawpy` 与 `Photoshop` 仅运行在桌面 CPU/操作系统上，因此 Android 客户端定位为**随身轻量化相册协同端**（连接同一 Wi-Fi 或 Tailscale 下运行中的 Mac/Windows 桌面服务端预览成片/原图、搜图、保存到手机并回传照片到 `Inbox_Mobile/`）。离家断网后的手机本地纯离线缓存属于 Phase 5 Syncthing 规划范围。

---

## 推荐方式：GitHub Actions 全自动云端打包并上传 GitHub Releases

仓库已内置 [release.yml](../../.github/workflows/release.yml)，无需在单台电脑凑齐 Windows/macOS/Android 全部交叉编译器，推一个版本标签即可在 GitHub 云端同步编译三端包并自动生成 GitHub Release 下载页：

1. 将代码推到 GitHub 并打上版本标签（如 `v0.1.0`）：
   ```bash
   git push origin main
   git tag v0.1.0
   git push origin v0.1.0
   ```
   或者直接在 GitHub 仓库的 **Actions -> Cross-Platform Release -> Run workflow** 手动填入版本号 `v0.1.0` 触发。
2. Workflow 会自动并行完成 3 项构建并自动挂载到 GitHub Releases：
   - **macOS**：`PixelFlow-Studio-<version>-macos-arm64.dmg`（内嵌 Python Sidecar 与 ONNX 模型）
   - **Windows**：`PixelFlow-Studio-<version>-windows-x64-setup.exe` 与 `.msi`（内嵌 `.exe` Sidecar 与 ONNX 模型）
   - **Android**：`PixelFlow-Studio-<version>-android-universal.apk`（支持 arm64/armv7，已开启局域网 HTTP 接入并自动完成 APK 签名可直接安装）

> 若希望 Android 后续升级覆盖安装保留同一签名，可在 GitHub 仓库 `Settings -> Secrets and variables -> Actions` 中配置 `ANDROID_KEYSTORE_BASE64`、`ANDROID_KEYSTORE_PASS`、`ANDROID_KEY_ALIAS`；未配置时流水线会自动生成可用签名证书完成签名。

---

## 0. 一键环境自检（本地手动构建前使用）

在任意平台上先运行预检脚本，确认缺少哪些编译器/SDK：

```bash
backend/.venv/bin/python scripts/package_app.py --target check
# Windows PowerShell:
# backend\.venv\Scripts\python.exe scripts\package_app.py --target check
```

也可先做无产物干跑校验 PyInstaller 完整参数与输出目标名：

```bash
backend/.venv/bin/python scripts/package_app.py --target desktop --dry-run
```

---

## 1. macOS 打包（`.app` / `.dmg`）

### 前置依赖（一次安装）
1. 安装 **Rust 工具链**：
   ```bash
   curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
   ```
2. 完整 **Xcode**（App Store 安装，构建 `.dmg`/公证所需，若已有 Command Line Tools 也建议补全 Xcode）。
3. 在后端虚拟环境安装 **PyInstaller**：
   ```bash
   cd backend && uv pip install pyinstaller
   ```

### 执行打包
```bash
backend/.venv/bin/python scripts/package_app.py --target desktop
```
等价于依次执行：
1. `cd frontend && pnpm build`
2. `backend/.venv/bin/python scripts/build_sidecar.py --bundle-frontend`（产物写入 `frontend/src-tauri/binaries/pixelflow-backend-aarch64-apple-darwin` 并完成单文件签名）
3. `cd frontend && pnpm exec tauri build --bundles app`（读取 `tauri.macos.conf.json` 与 `Entitlements.plist`）
4. 对生成的 `.app` 执行统一自签名校验（`codesign --verify --deep --strict`）并用 `hdiutil` 封装为拖拽 `.dmg`

---

## 2. Windows 打包（`.exe` / `.msi`）

### 前置依赖（一次安装）
1. 安装 **Visual Studio Build Tools 2022**（勾选“使用 C++ 的桌面开发”）与 **WebView2 Runtime**（Win11 通常自带）。
2. 安装 **Rust (`rustup-init.exe`)**：https://rustup.rs/
3. 安装 **PyInstaller**：
   ```powershell
   cd backend
   .venv\Scripts\python.exe -m pip install pyinstaller
   ```

### 执行打包
```powershell
backend\.venv\Scripts\python.exe scripts\package_app.py --target desktop
```
产物路径位于 `frontend\src-tauri\target\release\bundle\nsis\`（`.exe`）与 `msi\`。

---

## 3. Android 手机打包（`.apk`）

### 前置依赖（一次安装，可在 macOS 或 Windows 上构建）
1. 安装 **JDK 17**（例如 macOS `brew install openjdk@17`）。
2. 安装 **Android Studio / Android SDK** 与 **NDK (Side-by-side)**，并设置环境变量：
   - `ANDROID_HOME`（macOS 常为 `~/Library/Android/sdk`，Windows 常为 `%LOCALAPPDATA%\Android\Sdk`）
   - `NDK_HOME`（例如 `$ANDROID_HOME/ndk/<版本号>`）
3. 为 Rust 添加 Android 交叉编译目标：
   ```bash
   rustup target add aarch64-linux-android armv7-linux-androideabi
   ```

### 执行打包
```bash
backend/.venv/bin/python scripts/package_app.py --target android
```
脚本会自动执行：
1. `cd frontend && pnpm build`
2. 首次执行时自动初始化 `frontend/src-tauri/gen/android/`（`tauri android init`）
3. 为 `AndroidManifest.xml` 自动开启 `android:usesCleartextTraffic="true"`，允许手机直连家庭 Wi-Fi 内的 `http://192.168.x.x:8000`
4. 调用 `pnpm exec tauri android build --apk` 生成可安装 `.apk`（位于 `frontend/src-tauri/gen/android/app/build/outputs/apk/universal/release/`）

### 安卓端首次使用连电脑方式
1. 打开已打包安装的 Mac / Windows 桌面客户端（已默认绑定 `0.0.0.0:8000` 开放局域网接入；首次若系统弹出防火墙拦截提示请点击「允许」）。点顶部 **「📡 连接」** 即可直接复制显示的 `http://<电脑局域网IP>:8000` 地址。
   - 若通过源码运行，请使用局域网模式启动后端：`python scripts/dev.py --lan`。
2. 确保手机和电脑在同一 Wi-Fi（或已接入同一 Tailscale 虚拟局域网）下，打开手机上的 **PixelFlow Studio** App：
   - 点右上角连接图标（首次若检测到移动端无法连本机 `127.0.0.1` 会自动弹出），填入 `http://<电脑局域网IP>:8000` 点 **「测试并保存」** 即可。
   - **免装 APK 临时体验方案**：因为后端开启了 SPA 静态兜底，同一 Wi-Fi 下用手机自带浏览器直接打开 `http://<电脑局域网IP>:8000` 也可立即访问。
