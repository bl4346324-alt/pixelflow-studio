import React, { useEffect, useRef, useState } from "react";
import { DensityToggle } from "./DensityToggle";
import type { Density } from "../hooks/useDensity";
import type { AuthUser, EnvCheckReport, SdImportStatusResponse } from "../types/pixelflow";

interface TopBarProps {
  libraryRoot: string;
  authUser?: AuthUser | null;
  searchQuery: string;
  searchLatencyMs: number | null;
  envReport: EnvCheckReport | null;
  sdStatus?: SdImportStatusResponse | null;
  exportSelectedCount: number;
  isScanning: boolean;
  isAnalyzingCulling?: boolean;
  onSearchChange: (q: string) => void;
  onClearSearch: () => void;
  onOpenWorkspaceTree: () => void;
  onOpenServerConfig: () => void;
  onOpenEnvCheck: () => void;
  onOpenSdImport?: () => void;
  onScanOrUploadClick: () => void;
  onAnalyzeCulling?: () => void;
  onOpenCategoryConfig: () => void;
  onOpenExport: () => void;
  onLogout?: () => void;
  density: Density;
  onSelectDensity: (next: Density) => void;
  onOpenShortcuts: () => void;
}

const SAMPLE_QUERIES = [
  "海边日落",
  "可爱小猫小狗宠物",
  "穿白色衣服的人像",
  "暖光人像",
  "雨夜霓虹街拍",
  "咖啡木桌美食",
  "手机聊天截图",
];

export const TopBar: React.FC<TopBarProps> = ({
  libraryRoot,
  authUser = null,
  searchQuery,
  searchLatencyMs,
  envReport,
  sdStatus = null,
  exportSelectedCount,
  isScanning,
  isAnalyzingCulling = false,
  onSearchChange,
  onClearSearch,
  onOpenWorkspaceTree,
  onOpenServerConfig,
  onOpenEnvCheck,
  onOpenSdImport,
  onScanOrUploadClick,
  onAnalyzeCulling,
  onOpenCategoryConfig,
  onOpenExport,
  onLogout,
  density,
  onSelectDensity,
  onOpenShortcuts,
}) => {
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const searchWrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (searchWrapRef.current && !searchWrapRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("click", onDocClick);
    return () => document.removeEventListener("click", onDocClick);
  }, []);

  const badgeClass = !envReport
    ? "status-pill warn"
    : envReport.ready
      ? "status-pill ready"
      : envReport.badge === "permission_missing"
        ? "status-pill warn"
        : "status-pill error";

  const badgeText = !envReport
    ? "正在自检..."
    : envReport.ready
      ? "PS Agent 已就绪"
      : `${envReport.badge_label} (点击查看)`;

  const activeSdJob = sdStatus?.active_job || null;
  const sdVolumeCount = sdStatus?.volumes?.length ?? 0;
  const sdHasPermError = Boolean(
    activeSdJob?.error_code === "permission_denied" ||
      sdStatus?.last_job?.error_code === "permission_denied" ||
      sdStatus?.volumes?.some((v) => v.permission_denied)
  );
  const sdIsRunning = Boolean(
    activeSdJob && ["scanning", "importing", "culling"].includes(activeSdJob.phase)
  );
  const sdPillClass = sdHasPermError
    ? "status-pill error"
    : sdIsRunning
      ? "status-pill warn"
      : sdVolumeCount > 0 || sdStatus?.enabled
        ? "status-pill ready"
        : "status-pill warn";
  const sdPillText = sdHasPermError
    ? "SD 卡需授权"
    : sdIsRunning && activeSdJob
      ? activeSdJob.phase === "culling"
        ? "SD 初筛中..."
        : `SD ${activeSdJob.processed_files}/${activeSdJob.total_files}`
      : sdVolumeCount > 0
        ? `SD 卡 (${sdVolumeCount})`
        : sdStatus?.enabled
          ? "SD 自动导入"
          : "SD 已暂停";

  const shortRoot = libraryRoot.replace(/^\/Users\/[^/]+/, "~");
  // Native Tauri desktop windows already render OS window title & controls directly above.
  const isTauriDesktop = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="brand" title="PixelFlow Studio">
          <div className="brand-icon">
            <img src="/icon.png" alt="PixelFlow Studio" className="brand-icon-img" />
          </div>
          {!isTauriDesktop && <span>PixelFlow Studio</span>}
        </div>

        <button
          type="button"
          className="root-pill"
          onClick={onOpenWorkspaceTree}
          title="查看物理目录树 (PRD 2.2) 与切换图库目录"
        >
          <span className="readonly-dot" />
          <span>原图只读</span>
          <code>{shortRoot}</code>
        </button>
      </div>

      {/* FR-404 离线自然语言搜索 */}
      <div className="search-wrap" ref={searchWrapRef}>
        <svg
          className="search-icon"
          width="15"
          height="15"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <circle cx="11" cy="11" r="8" />
          <path d="m21 21-4.3-4.3" />
        </svg>
        <input
          type="text"
          className="search-box"
          value={searchQuery}
          onFocus={() => setDropdownOpen(true)}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder="离线自然语言搜图：试试“海边日落”、“手机聊天截图”..."
          autoComplete="off"
          aria-label="离线自然语言搜图"
          role="searchbox"
        />
        <div className="search-meta">
          <span className="clip-badge">
            {searchQuery && searchLatencyMs !== null ? `SigLIP2 · ${Math.round(searchLatencyMs)}ms` : "SigLIP2 ONNX"}
          </span>
          <button
            type="button"
            className={`search-clear ${searchQuery ? "visible" : ""}`}
            onClick={onClearSearch}
            title="清除检索"
            aria-label="清除检索"
          >
            ×
          </button>
        </div>

        <div className={`search-dropdown ${dropdownOpen ? "open" : ""}`}>
          <div className="search-dropdown-title">
            <span>FR-404 本地离线语义检索示例（余弦相似度 Top-K）</span>
            <span style={{ fontFamily: "var(--font-mono)" }}>SigLIP2 768d</span>
          </div>
          <div className="query-chips">
            {SAMPLE_QUERIES.map((q) => (
              <button
                key={q}
                className="query-chip"
                onClick={() => {
                  onSearchChange(q);
                  setDropdownOpen(false);
                }}
              >
                {q}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="topbar-right">
        {onOpenSdImport && (
          <button
            className={`${sdPillClass} topbar-sd-pill`}
            onClick={onOpenSdImport}
            title="查看 SD 卡自动去重导入状态、策略开关与手动补扫"
            aria-haspopup="dialog"
            aria-label={`SD 卡导入状态：${sdPillText}`}
          >
            <span>💾 {sdPillText}</span>
          </button>
        )}

        <button
          type="button"
          className={`${badgeClass} topbar-env-pill`}
          onClick={onOpenEnvCheck}
          title="点击查看 FR-300 本地依赖与权限自检详情"
          aria-haspopup="dialog"
          aria-label={`环境自检：${badgeText}`}
        >
          <span className="pulse-dot" />
          <span>{badgeText}</span>
        </button>

        {onAnalyzeCulling && (
          <button
            className="btn"
            onClick={onAnalyzeCulling}
            disabled={isAnalyzingCulling || isScanning}
            title="对当前图库重算清晰度、曝光诊断与连拍聚类推荐 (FR-201/203/204)"
          >
            <span>{isAnalyzingCulling ? "⏳ 初筛中..." : "✨ 重新初筛/聚类"}</span>
          </button>
        )}

        <button type="button" className="btn" onClick={onOpenServerConfig} title="配置本机或局域网桌面服务端地址（供 Android 端连入）">
          <span>📡 连接</span>
        </button>

        <button
          type="button"
          className="btn"
          onClick={onScanOrUploadClick}
          disabled={isScanning}
          title="选择本地照片上传或扫描 Inbox_Mobile/ 入库 (FR-101/102)"
        >
          <span>{isScanning ? "⏳ 入库中..." : "📥 导入 / 扫描"}</span>
        </button>

        <button type="button" className="btn" onClick={onOpenCategoryConfig} title="自定义分类规则与 config.yaml 配置 (FR-105)">
          <span>⚙️ 分类规则</span>
        </button>

        <button type="button" className="btn btn-primary" onClick={onOpenExport} title="批量导出高清成片 (FR-403)">
          <span>📤 导出成片</span>
          {exportSelectedCount > 0 && (
            <span
              style={{
                background: "rgba(255,255,255,0.22)",
                padding: "0 5px",
                borderRadius: "99px",
                fontSize: "10.5px",
              }}
            >
              {exportSelectedCount}
            </span>
          )}
        </button>

        <DensityToggle density={density} onSelect={onSelectDensity} />

        <button
          type="button"
          className="btn btn-sm topbar-help-btn"
          onClick={onOpenShortcuts}
          title="查看全部键盘快捷键 (?)"
          aria-label="打开键盘快捷键帮助"
          aria-keyshortcuts="?"
        >
          <span aria-hidden="true">⌨️</span>
          <span className="btn-optional-label">快捷键</span>
        </button>

        {authUser && onLogout && (
          <button
            type="button"
            className="btn auth-user-pill"
            onClick={onLogout}
            title={`${authUser.email || authUser.display_name}${
              authUser.offline_grace ? "（当前处于 7 天离线宽限模式）" : ""
            } · 点击退出登录`}
            aria-label={`账号 ${authUser.display_name || authUser.email || ""}，点击退出登录`}
          >
            <span className="auth-user-name">{authUser.display_name || authUser.email}</span>
            {authUser.offline_grace && <span className="auth-offline-tag">离线</span>}
            <span className="auth-logout-label">退出</span>
          </button>
        )}
      </div>
    </header>
  );
};
