import React, { useState } from "react";
import type { HealthResponse, SidebarStats } from "../types/pixelflow";
import { ErrorState } from "./states/ErrorState";
import { LoadingState } from "./states/LoadingState";

export type NavScope = "all_main" | "待确认" | "截图与文档" | string;
export type CullScope =
  | "all"
  | "ai_recommended"
  | "pick"
  | "suspect"
  | "blur"
  | "exposure"
  | "eyes_closed"
  | "reject";

interface SidebarProps {
  stats: SidebarStats | null;
  health: HealthResponse | null;
  activeScope: NavScope;
  cullScope: CullScope;
  activeMonth: string | null;
  pendingFolderName: string;
  onSelectScope: (scope: NavScope) => void;
  onSelectCullScope: (scope: CullScope) => void;
  onSelectMonth: (month: string) => void;
  onDropPhotoToCategory: (photoId: string, category: string) => void;
  onOpenWorkspaceTree: () => void;
  loading?: boolean;
  error?: boolean;
  onRetry?: () => void;
}

export const CATEGORY_ICONS: Record<string, string> = {
  人像: "👤",
  自然风光: "🏔️",
  街拍: "🌃",
  美食: "🍽️",
  宠物: "🐾",
  截图与文档: "📄",
};

export const Sidebar: React.FC<SidebarProps> = ({
  stats,
  health,
  activeScope,
  cullScope,
  activeMonth,
  pendingFolderName,
  onSelectScope,
  onSelectCullScope,
  onSelectMonth,
  onDropPhotoToCategory,
  onOpenWorkspaceTree,
  loading = false,
  error = false,
  onRetry,
}) => {
  const [dragTarget, setDragTarget] = useState<string | null>(null);

  const categories = (stats?.configured_categories || []).filter((c) => !c.hide_from_timeline);
  const yearMonths = Object.entries(stats?.year_months || {});
  const pendingCount = stats?.categories?.[pendingFolderName] || 0;
  const screenshotCount = stats?.hidden_screenshots || 0;
  const cull = stats?.culling;
  const exposureCount = (cull?.overexposed ?? 0) + (cull?.underexposed ?? 0);
  // 统计到达期间侧栏结构保持稳定：分类/年月等动态数据块在 stats 到位后一次性挂载，
  // 骨架屏不参与流式布局，避免「先占位、后移除」造成整块 -136px 上移。
  const statsReady = stats !== null;

  // 让 div 型导航项具备键盘可达性：Enter / Space 等价于点击
  const navKeyDown = (activate: () => void) => (e: React.KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      activate();
    }
  };

  const handleDragOver = (e: React.DragEvent, targetCat: string) => {
    if (e.dataTransfer.types.includes("text/pixelflow-photo-id")) {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      setDragTarget(targetCat);
    }
  };

  const handleDrop = (e: React.DragEvent, targetCat: string) => {
    e.preventDefault();
    setDragTarget(null);
    const photoId = e.dataTransfer.getData("text/pixelflow-photo-id");
    if (photoId) {
      onDropPhotoToCategory(photoId, targetCat);
    }
  };

  return (
    <aside className="sidebar" aria-busy={!statsReady && loading}>
      {!statsReady && (loading || error) && (
        <div className="sidebar-status-overlay">
          {loading ? (
            <LoadingState variant="skeleton" rows={5} compact label="正在加载图库统计…" />
          ) : (
            <ErrorState
              compact
              title="图库统计加载失败"
              description="请确认本地服务已启动后重试。"
              onRetry={onRetry}
            />
          )}
        </div>
      )}
      <nav
        className={`sidebar-nav ${!statsReady && (loading || error) ? "is-pending" : ""}`}
        aria-label="图库导航"
      >
      <div>
        <div className="nav-group-header">
          <span>选片漏斗</span>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "10px" }}>FR-301</span>
        </div>
        <div className="nav-list">
          <div
            className={`nav-item ${
              activeScope === "all_main" && cullScope === "all" && !activeMonth ? "active" : ""
            }`}
            role="button"
            tabIndex={0}
            aria-current={activeScope === "all_main" && cullScope === "all" && !activeMonth ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectCullScope("all"))}
            onClick={() => onSelectCullScope("all")}
          >
            <div className="nav-item-left">
              <span className="nav-icon">🖼️</span>
              <div className="nav-label-wrap">
                <span className="nav-label">全部照片</span>
                <span className="nav-sub">主时间轴（自动隐藏截图）</span>
              </div>
            </div>
            <span className="nav-count">{cull?.total_reviewable ?? stats?.total_visible ?? 0}</span>
          </div>

          <div
            className={`nav-item ${cullScope === "ai_recommended" ? "active" : ""}`}
            role="button"
            tabIndex={0}
            aria-current={cullScope === "ai_recommended" ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectCullScope("ai_recommended"))}
            onClick={() => onSelectCullScope("ai_recommended")}
          >
            <div className="nav-item-left">
              <span className="nav-icon">★</span>
              <div className="nav-label-wrap">
                <span className="nav-label">AI 推荐精选</span>
                <span className="nav-sub">连拍优选 Best &amp; 高分样片</span>
              </div>
            </div>
            <span className="nav-count">{cull?.ai_recommended ?? 0}</span>
          </div>

          <div
            className={`nav-item ${cullScope === "pick" ? "active" : ""}`}
            role="button"
            tabIndex={0}
            aria-current={cullScope === "pick" ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectCullScope("pick"))}
            onClick={() => onSelectCullScope("pick")}
          >
            <div className="nav-item-left">
              <span className="nav-icon" style={{ color: "var(--emerald)" }}>✓</span>
              <div className="nav-label-wrap">
                <span className="nav-label">已精选 (Pick)</span>
                <span className="nav-sub">快捷键 P 标选</span>
              </div>
            </div>
            <span className="nav-count emerald">{cull?.pick ?? 0}</span>
          </div>

          <div
            className={`nav-item ${cullScope === "suspect" ? "active" : ""}`}
            role="button"
            tabIndex={0}
            aria-current={cullScope === "suspect" ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectCullScope("suspect"))}
            onClick={() => onSelectCullScope("suspect")}
          >
            <div className="nav-item-left">
              <span className="nav-icon">⚠️</span>
              <div className="nav-label-wrap">
                <span className="nav-label">疑似废片</span>
                <span className="nav-sub">模糊 / 曝光异常初筛</span>
              </div>
            </div>
            <span className={`nav-count ${(cull?.suspect_total ?? 0) > 0 ? "amber" : ""}`}>
              {cull?.suspect_total ?? 0}
            </span>
          </div>

          {/* 子筛选行常驻：避免统计到达时才插入导致下方区块整体下移 */}
          <div className="cull-subchips">
            <button
              type="button"
              className={`cull-subchip ${cullScope === "blur" ? "active" : ""}`}
              onClick={() => onSelectCullScope("blur")}
            >
              模糊 {cull?.blur ?? 0}
            </button>
            <button
              type="button"
              className={`cull-subchip ${cullScope === "exposure" ? "active" : ""}`}
              onClick={() => onSelectCullScope("exposure")}
            >
              曝光 {exposureCount}
            </button>
            <button
              type="button"
              className={`cull-subchip ${cullScope === "eyes_closed" ? "active" : ""}`}
              onClick={() => onSelectCullScope("eyes_closed")}
            >
              闭眼 {cull?.eyes_closed ?? 0}
            </button>
          </div>

          <div
            className={`nav-item ${cullScope === "reject" ? "active" : ""}`}
            role="button"
            tabIndex={0}
            aria-current={cullScope === "reject" ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectCullScope("reject"))}
            onClick={() => onSelectCullScope("reject")}
          >
            <div className="nav-item-left">
              <span className="nav-icon" style={{ color: "var(--rose)" }}>✕</span>
              <div className="nav-label-wrap">
                <span className="nav-label">已淘汰 (Reject)</span>
                <span className="nav-sub">快捷键 X 标废 · 待隔离</span>
              </div>
            </div>
            <span className="nav-count">{cull?.reject ?? 0}</span>
          </div>
        </div>
      </div>

      <div>
        <div className="nav-group-header">
          <span>图库分区</span>
        </div>
        <div className="nav-list">
          <div
            className={`nav-item drop-ready ${activeScope === pendingFolderName ? "active" : ""} ${
              dragTarget === pendingFolderName ? "drag-over" : ""
            }`}
            role="button"
            tabIndex={0}
            aria-current={activeScope === pendingFolderName ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectScope(pendingFolderName))}
            onClick={() => onSelectScope(pendingFolderName)}
            onDragOver={(e) => handleDragOver(e, pendingFolderName)}
            onDragLeave={() => setDragTarget(null)}
            onDrop={(e) => handleDrop(e, pendingFolderName)}
          >
            <div className="nav-item-left">
              <span className="nav-icon">📥</span>
              <div className="nav-label-wrap">
                <span className="nav-label">{pendingFolderName}</span>
                <span className="nav-sub">低置信度分流收件箱</span>
              </div>
            </div>
            <span className={`nav-count ${pendingCount > 0 ? "amber" : ""}`}>{pendingCount}</span>
          </div>

          <div
            className={`nav-item drop-ready ${activeScope === "截图与文档" ? "active" : ""} ${
              dragTarget === "截图与文档" ? "drag-over" : ""
            }`}
            role="button"
            tabIndex={0}
            aria-current={activeScope === "截图与文档" ? "page" : undefined}
            onKeyDown={navKeyDown(() => onSelectScope("截图与文档"))}
            onClick={() => onSelectScope("截图与文档")}
            onDragOver={(e) => handleDragOver(e, "截图与文档")}
            onDragLeave={() => setDragTarget(null)}
            onDrop={(e) => handleDrop(e, "截图与文档")}
          >
            <div className="nav-item-left">
              <span className="nav-icon">📄</span>
              <div className="nav-label-wrap">
                <span className="nav-label">截图与文档</span>
                <span className="nav-sub">归档隔离 · 免艺术滤镜</span>
              </div>
            </div>
            <span className="nav-count">{screenshotCount}</span>
          </div>
        </div>
      </div>

      {statsReady && (
        <>
          <div>
            <div className="nav-group-header">
              <span>智能场景分类</span>
              <span className="drag-hint-badge">拖拽照片纠偏</span>
            </div>
            <div className="nav-list">
              {categories.map((cat) => {
                const count = stats?.categories?.[cat.name] || 0;
                const icon = CATEGORY_ICONS[cat.name] || "🏷️";
                const isActive = activeScope === cat.name;
                const isDragOver = dragTarget === cat.name;
                return (
                  <div
                    key={cat.name}
                    className={`nav-item drop-ready ${isActive ? "active" : ""} ${isDragOver ? "drag-over" : ""}`}
                    role="button"
                    tabIndex={0}
                    aria-current={isActive ? "page" : undefined}
                    onKeyDown={navKeyDown(() => onSelectScope(cat.name))}
                    onClick={() => onSelectScope(cat.name)}
                    onDragOver={(e) => handleDragOver(e, cat.name)}
                    onDragLeave={() => setDragTarget(null)}
                    onDrop={(e) => handleDrop(e, cat.name)}
                  >
                    <div className="nav-item-left">
                      <span className="nav-icon">{icon}</span>
                      <div className="nav-label-wrap">
                        <span className="nav-label">{cat.name}</span>
                        <span className="nav-sub">默认预设: {cat.default_preset}</span>
                      </div>
                    </div>
                    <span className="nav-count">{count}</span>
                  </div>
                );
              })}
            </div>
          </div>

          <div>
            <div className="nav-group-header">
              <span>EXIF 年月时间轴</span>
            </div>
            <div className="nav-list">
              {yearMonths.length === 0 ? (
                <div style={{ padding: "4px 8px", fontSize: "11px", color: "var(--text-muted)" }}>暂无归档年月</div>
              ) : (
                yearMonths.map(([ym, cnt]) => (
                  <div
                    key={ym}
                    className={`nav-item ${activeMonth === ym ? "active" : ""}`}
                    role="button"
                    tabIndex={0}
                    aria-current={activeMonth === ym ? "page" : undefined}
                    onKeyDown={navKeyDown(() => onSelectMonth(ym))}
                    onClick={() => onSelectMonth(ym)}
                  >
                    <div className="nav-item-left">
                      <span className="nav-icon">📅</span>
                      <div className="nav-label-wrap">
                        <span className="nav-label">{ym}</span>
                      </div>
                    </div>
                    <span className="nav-count">{cnt}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      )}

      </nav>

      <div className="sidebar-footer-card" role="status" aria-live="polite" aria-label="本地服务与模型状态">
        <div className="sidebar-footer-row">
          <span>📁 watchdog {health?.watcher_running ? "监听中" : "已暂停"}</span>
          <span style={{ color: health?.watcher_running ? "var(--emerald)" : "var(--amber)", fontFamily: "var(--font-mono)", fontSize: "10.5px" }}>
            Inbox_Mobile/
          </span>
        </div>
        <div className="sidebar-footer-row">
          <span>🧠 离线模型状态</span>
          <span
            style={{
              color: health?.classifier?.ready ? "var(--emerald)" : "var(--amber)",
              fontFamily: "var(--font-mono)",
              fontSize: "10.5px",
            }}
          >
            {health?.classifier?.ready ? "YuNet + SigLIP2" : "待下载权重"}
          </span>
        </div>
        <div
          className="sidebar-footer-link"
          role="button"
          tabIndex={0}
          aria-label="查看物理目录并切换图库"
          onClick={onOpenWorkspaceTree}
          onKeyDown={navKeyDown(onOpenWorkspaceTree)}
        >
          <span>查看物理目录 &amp; 切换图库</span>
          <span aria-hidden="true">→</span>
        </div>
      </div>
    </aside>
  );
};
