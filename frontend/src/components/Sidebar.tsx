import React, { useState } from "react";
import type { HealthResponse, SidebarStats } from "../types/pixelflow";

export type NavScope = "all_main" | "待确认" | "截图与文档" | string;

interface SidebarProps {
  stats: SidebarStats | null;
  health: HealthResponse | null;
  activeScope: NavScope;
  activeMonth: string | null;
  pendingFolderName: string;
  onSelectScope: (scope: NavScope) => void;
  onSelectMonth: (month: string) => void;
  onDropPhotoToCategory: (photoId: string, category: string) => void;
  onOpenWorkspaceTree: () => void;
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
  activeMonth,
  pendingFolderName,
  onSelectScope,
  onSelectMonth,
  onDropPhotoToCategory,
  onOpenWorkspaceTree,
}) => {
  const [dragTarget, setDragTarget] = useState<string | null>(null);

  const categories = (stats?.configured_categories || []).filter((c) => !c.hide_from_timeline);
  const yearMonths = Object.entries(stats?.year_months || {});
  const pendingCount = stats?.categories?.[pendingFolderName] || 0;
  const screenshotCount = stats?.hidden_screenshots || 0;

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
    <aside className="sidebar">
      <div>
        <div className="nav-group-header">
          <span>图库视图</span>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "10px" }}>FR-401</span>
        </div>
        <div className="nav-list">
          <div
            className={`nav-item ${activeScope === "all_main" && !activeMonth ? "active" : ""}`}
            onClick={() => onSelectScope("all_main")}
          >
            <div className="nav-item-left">
              <span className="nav-icon">🖼️</span>
              <div className="nav-label-wrap">
                <span className="nav-label">全部照片</span>
                <span className="nav-sub">主时间轴（自动隐藏截图）</span>
              </div>
            </div>
            <span className="nav-count">{stats?.total_visible ?? 0}</span>
          </div>

          <div
            className={`nav-item drop-ready ${activeScope === pendingFolderName ? "active" : ""} ${
              dragTarget === pendingFolderName ? "drag-over" : ""
            }`}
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

      <div className="sidebar-footer-card">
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
        <div className="sidebar-footer-link" onClick={onOpenWorkspaceTree}>
          <span>查看物理目录 &amp; 切换图库</span>
          <span>→</span>
        </div>
      </div>
    </aside>
  );
};
