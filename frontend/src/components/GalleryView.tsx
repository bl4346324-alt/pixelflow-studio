import React, { useMemo, useState } from "react";
import { getPhotoFileUrl } from "../services/api";
import type { CullStatus, GalleryCardItem, GradingParams, PresetCard } from "../types/pixelflow";
import { buildGalleryDisplayItems, extractBurstGroups, pickCompareSubset } from "../utils/culling";
import { LiveGradedImage } from "./LiveGradedImage";
import { EmptyState } from "./states/EmptyState";
import { ErrorState } from "./states/ErrorState";

export type ViewMode = "masonry" | "grid" | "compare";

const REJECT_REASON_LABELS: Record<string, string> = {
  blur: "⚠️ 模糊",
  overexposed: "⚠️ 过曝",
  underexposed: "⚠️ 欠曝",
  eyes_closed: "⚠️ 闭眼",
};

interface GalleryViewProps {
  cards: GalleryCardItem[];
  presets: PresetCard[];
  selectedCardKey: string | null;
  draftParams?: GradingParams | null;
  viewMode: ViewMode;
  engineFilter: string;
  batchMode: boolean;
  batchSelectedKeys: Set<string>;
  collapseBursts: boolean;
  expandedBurstIds: Set<string>;
  stageTitle: string;
  searchScores: Record<string, number> | null;
  pendingFolderName: string;
  onSelectCard: (card: GalleryCardItem) => void;
  onDoubleClickCard: (card: GalleryCardItem) => void;
  onCompareCards: (cards: GalleryCardItem[]) => void;
  onUpdateCullStatus?: (photoId: string, cullStatus: CullStatus) => void;
  onRequestDeleteCard: (card: GalleryCardItem) => void;
  onChangeViewMode: (mode: ViewMode) => void;
  onChangeEngineFilter: (val: string) => void;
  onToggleCollapseBursts: () => void;
  onToggleExpandBurst: (burstId: string) => void;
  onToggleBatchMode: () => void;
  onSelectAllBatch: () => void;
  onToggleBatchCheck: (cardKey: string) => void;
  onResetFilters: () => void;
  onDropFilesUpload: (files: FileList) => void;
  loading?: boolean;
  error?: boolean;
  errorDetail?: string | null;
  onRetry?: () => void;
}

export const GalleryView: React.FC<GalleryViewProps> = ({
  cards,
  presets,
  selectedCardKey,
  draftParams = null,
  viewMode,
  engineFilter,
  batchMode,
  batchSelectedKeys,
  collapseBursts,
  expandedBurstIds,
  stageTitle,
  searchScores,
  pendingFolderName,
  onSelectCard,
  onDoubleClickCard,
  onCompareCards,
  onUpdateCullStatus,
  onRequestDeleteCard,
  onChangeViewMode,
  onChangeEngineFilter,
  onToggleCollapseBursts,
  onToggleExpandBurst,
  onToggleBatchMode,
  onSelectAllBatch,
  onToggleBatchCheck,
  onResetFilters,
  onDropFilesUpload,
  loading = false,
  error = false,
  errorDetail = null,
  onRetry,
}) => {
  const [draggingExternalFiles, setDraggingExternalFiles] = useState(false);
  const [draggingPhotoId, setDraggingPhotoId] = useState<string | null>(null);

  const burstGroups = useMemo(() => extractBurstGroups(cards), [cards]);
  const displayItems = useMemo(
    () => buildGalleryDisplayItems(cards, collapseBursts, expandedBurstIds),
    [cards, collapseBursts, expandedBurstIds]
  );
  const checkedCompareCards = useMemo(() => {
    if (batchSelectedKeys.size < 2) return [];
    return cards.filter((c) => batchSelectedKeys.has(c.key));
  }, [cards, batchSelectedKeys]);

  const handleStageDragOver = (e: React.DragEvent) => {
    if (Array.from(e.dataTransfer.types || []).includes("Files")) {
      e.preventDefault();
      setDraggingExternalFiles(true);
    }
  };

  const handleStageDragLeave = (e: React.DragEvent<HTMLElement>) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node)) {
      setDraggingExternalFiles(false);
    }
  };

  const handleStageDrop = (e: React.DragEvent) => {
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      e.preventDefault();
      setDraggingExternalFiles(false);
      onDropFilesUpload(e.dataTransfer.files);
    }
  };

  const getFilename = (relPath: string) => {
    const idx = relPath.lastIndexOf("/");
    return idx >= 0 ? relPath.slice(idx + 1) : relPath;
  };

  return (
    <section
      className="center-stage"
      onDragOver={handleStageDragOver}
      onDragLeave={handleStageDragLeave}
      onDrop={handleStageDrop}
    >
      <div className="stage-toolbar">
        <div className="stage-title-wrap">
          <span className="stage-title">{stageTitle}</span>
          <select
            className="filter-select"
            value={engineFilter}
            onChange={(e) => onChangeEngineFilter(e.target.value)}
            title="按执行引擎/工程状态筛选"
          >
            <option value="all">全部修图状态 (A+B)</option>
            <option value="agent_ps">仅看 Ps 引擎 B (.psd)</option>
            <option value="builtin">仅看 引擎 A (内置极速)</option>
          </select>
          <button
            type="button"
            className={`btn btn-sm ${collapseBursts ? "btn-toggle-active" : ""}`}
            onClick={onToggleCollapseBursts}
            aria-pressed={collapseBursts}
            title="同组连拍折叠为最佳封面卡，支持展开并排对比 (FR-302)"
          >
            🎞️ 连拍折叠{burstGroups.length > 0 ? ` (${burstGroups.length}组)` : ""}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={onToggleBatchMode}
            aria-pressed={batchMode}
            title="勾选 2~4 张并排对比或批量导出"
          >
            ☑️ {batchMode ? "退出多选" : "多选"}
          </button>
          {batchMode && (
            <button type="button" className="btn btn-sm" onClick={onSelectAllBatch}>
              全选当前
            </button>
          )}
          {checkedCompareCards.length >= 2 && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={checkedCompareCards.length > 4}
              onClick={() => onCompareCards(checkedCompareCards.slice(0, 4))}
              title={checkedCompareCards.length > 4 ? "最多支持勾选 4 张照片并排对比" : "并排对比所选照片 (支持 E 键 100% 盯眼核焦)"}
            >
              ◧ 并排对比 ({checkedCompareCards.length}/4)
            </button>
          )}
        </div>

        <div className="segmented" role="tablist" aria-label="图库视图切换">
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === "masonry"}
            className={`seg-btn ${viewMode === "masonry" ? "active" : ""}`}
            onClick={() => onChangeViewMode("masonry")}
          >
            ▤ 瀑布流
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === "grid"}
            className={`seg-btn ${viewMode === "grid" ? "active" : ""}`}
            onClick={() => onChangeViewMode("grid")}
          >
            ⊞ 等高网格
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === "compare"}
            className={`seg-btn ${viewMode === "compare" ? "active" : ""}`}
            onClick={() => onChangeViewMode("compare")}
          >
            ◧ 对比精修
          </button>
        </div>
      </div>

      <div className={`gallery-scroll ${viewMode === "compare" ? "hidden" : ""} ${batchMode ? "batch-mode" : ""}`}>
        {cards.length === 0 && loading ? (
          <div className="gallery-skeleton-grid" role="status" aria-live="polite" aria-busy="true">
            <span className="sr-only">正在加载图库照片…</span>
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="gallery-skeleton-card" aria-hidden="true">
                <div className="gallery-skeleton-thumb" />
                <div className="gallery-skeleton-meta">
                  <div className="gallery-skeleton-line" />
                  <div className="gallery-skeleton-line short" />
                </div>
              </div>
            ))}
          </div>
        ) : cards.length === 0 && error ? (
          <ErrorState
            title="图库照片加载失败"
            description="本地后端可能尚未就绪，或网络/服务端地址不可达。"
            detail={errorDetail}
            onRetry={onRetry}
            retryLabel="重新加载照片"
          />
        ) : cards.length === 0 ? (
          <EmptyState
            icon="🔍"
            title="当前视图暂无照片"
            description={
              <>
                可将本地照片直接拖入此窗口，或将照片拷贝到图库根目录下的 <code>Inbox_Mobile/</code>{" "}
                自动触发离线识别与归档。
              </>
            }
            actionLabel="重置筛选条件"
            onAction={onResetFilters}
          />
        ) : (
          <div className={viewMode === "grid" ? "uniform-grid" : "masonry-grid"}>
            {displayItems.map((item) => {
              const { card, burstId, burstMembers, isExpandedBurstMember } = item;
              const isBurstStack = item.kind === "burst-stack";
              const { photo } = card;
              const filename = getFilename(photo.original_path);
              const fmt = photo.camera_info?.format || filename.split(".").pop()?.toUpperCase() || "IMG";
              const isRaw = Boolean(photo.camera_info?.is_raw);
              const isSelected = card.key === selectedCardKey;
              const isChecked = batchSelectedKeys.has(card.key);
              const presetObj = presets.find((p) => p.id === card.presetId);
              const presetLabel =
                card.engine === null
                  ? "未生成成品"
                  : card.gradingJson?.skip_artistic_grading
                    ? "免艺术滤镜"
                    : presetObj?.name || card.presetId;
              const matchScore = searchScores?.[photo.id];
              const cullStatus = photo.cull_status || "unreviewed";
              const rejectReasons = photo.reject_reasons || [];
              const eyeText =
                photo.eye_status === "open"
                  ? "👁️ 睁眼"
                  : photo.eye_status === "closed"
                    ? "😑 闭眼"
                    : "";
              const imgUrl = card.render
                ? getPhotoFileUrl(photo.id, "render", card.updatedAt, card.engine ?? undefined)
                : getPhotoFileUrl(photo.id, "thumb", photo.updated_at);

              return (
                <div
                  key={card.key}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  aria-label={`照片 ${filename}${cullStatus === "pick" ? "，已精选" : ""}${
                    cullStatus === "reject" ? "，已淘汰" : ""
                  }`}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      onSelectCard(card);
                    }
                  }}
                  className={`photo-card ${isSelected ? "selected" : ""} ${
                    cullStatus === "pick" ? "cull-pick" : cullStatus === "reject" ? "cull-reject" : ""
                  } ${isBurstStack ? "burst-stack" : ""} ${
                    isExpandedBurstMember ? "burst-member" : ""
                  } ${draggingPhotoId === photo.id ? "dragging" : ""}`}
                  draggable
                  onDragStart={(e) => {
                    setDraggingPhotoId(photo.id);
                    e.dataTransfer.setData("text/pixelflow-photo-id", photo.id);
                    e.dataTransfer.effectAllowed = "move";
                  }}
                  onDragEnd={() => setDraggingPhotoId(null)}
                  onClick={() => onSelectCard(card)}
                  onDoubleClick={() => onDoubleClickCard(card)}
                >
                  <div className="photo-thumb-wrap">
                    {isSelected && card.render && !card.gradingJson?.skip_artistic_grading ? (
                      <LiveGradedImage
                        className="photo-thumb-img"
                        src={imgUrl}
                        alt={filename}
                        loading="lazy"
                        serverParams={card.gradingJson}
                        draftParams={draftParams}
                        liveEnabled
                      />
                    ) : (
                      <img
                        className="photo-thumb-img"
                        src={imgUrl}
                        alt={filename}
                        loading="lazy"
                        draggable={false}
                      />
                    )}
                    <div className="card-badges-top">
                      <div className="badge-group">
                        <span className={`mini-badge ${isRaw ? "raw" : ""}`}>{fmt}</span>
                        {isBurstStack && burstId && (
                          <button
                            type="button"
                            className="mini-badge burst-stack-pill"
                            onClick={(e) => {
                              e.stopPropagation();
                              onToggleExpandBurst(burstId);
                            }}
                            title="点击展开查看同组全部相似连拍"
                          >
                            🎞️ 连拍 ×{burstMembers.length}
                          </button>
                        )}
                        {isExpandedBurstMember && burstId && (
                          <button
                            type="button"
                            className="mini-badge burst-member-pill"
                            onClick={(e) => {
                              e.stopPropagation();
                              onToggleExpandBurst(burstId);
                            }}
                            title="点击收起该连拍组"
                          >
                            🎞️ 收起连拍
                          </button>
                        )}
                        {cullStatus === "pick" && <span className="mini-badge cull-pick">✓ 精选</span>}
                        {cullStatus === "reject" && <span className="mini-badge cull-reject">✕ 淘汰</span>}
                        {photo.is_burst_best && <span className="mini-badge cull-best">★ Best</span>}
                        {rejectReasons.length > 0 && (
                          <span className="mini-badge warn">
                            {REJECT_REASON_LABELS[rejectReasons[0]] || `⚠️ ${rejectReasons[0]}`}
                          </span>
                        )}
                        {card.engine === "agent_ps" && (
                          <span className="mini-badge ps">Ps 引擎 B{card.psdPath ? " · .psd" : ""}</span>
                        )}
                        {card.engine === "builtin" && <span className="mini-badge engine-a">⚡ 引擎 A</span>}
                        {card.engine === null && <span className="mini-badge raw-only">原图 · 无成品</span>}
                        {photo.category === pendingFolderName && (
                          <span className="mini-badge warn">{Math.round(photo.confidence * 100)}%</span>
                        )}
                        {typeof matchScore === "number" && (
                          <span className="mini-badge match">匹配 {(matchScore * 100).toFixed(0)}%</span>
                        )}
                      </div>
                      <div
                        className={`card-check ${isChecked ? "checked" : ""}`}
                        role="checkbox"
                        aria-checked={isChecked}
                        aria-label="勾选加入对比或批量导出"
                        tabIndex={0}
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleBatchCheck(card.key);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            e.stopPropagation();
                            onToggleBatchCheck(card.key);
                          }
                        }}
                        title="勾选加入对比或批量导出"
                      >
                        {isChecked ? "✓" : ""}
                      </div>
                    </div>

                    <div className="card-hover-actions">
                      {isBurstStack && burstMembers.length >= 2 && (
                        <button
                          className="card-action-btn burst-compare-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            onCompareCards(pickCompareSubset(burstMembers, 4));
                          }}
                          title="同屏并排对比该组最佳连拍 (支持 E 键 100% 盯眼)"
                        >
                          ◧ 对比本组
                        </button>
                      )}
                      {onUpdateCullStatus && (
                        <>
                          <button
                            className={`card-action-btn ${cullStatus === "pick" ? "pick-active" : ""}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              onUpdateCullStatus(photo.id, cullStatus === "pick" ? "unreviewed" : "pick");
                            }}
                            title="标记为精选 (快捷键 P)"
                          >
                            ✓ 精选
                          </button>
                          <button
                            className={`card-action-btn ${cullStatus === "reject" ? "reject-active" : ""}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              onUpdateCullStatus(photo.id, cullStatus === "reject" ? "unreviewed" : "reject");
                            }}
                            title="标记为淘汰 (快捷键 X)"
                          >
                            ✕ 淘汰
                          </button>
                        </>
                      )}
                      <button
                        className="card-action-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDoubleClickCard(card);
                        }}
                      >
                        ◧ 对比
                      </button>
                      <button
                        className="card-action-btn danger"
                        onClick={(e) => {
                          e.stopPropagation();
                          onRequestDeleteCard(card);
                        }}
                        title="删除该生成成品或照片"
                      >
                        🗑 删除
                      </button>
                    </div>
                  </div>

                  <div className="photo-card-footer">
                    <div className="card-row-1">
                      <span className="card-filename" title={photo.original_path}>
                        {filename}
                      </span>
                      <span className="card-preset-pill">{presetLabel}</span>
                    </div>
                    <div className="card-row-2">
                      <span>
                        {photo.category}
                        {typeof photo.sharpness_score === "number" && photo.sharpness_score > 0
                          ? ` · 锐度 ${Math.round(photo.sharpness_score)}`
                          : ""}
                        {eyeText ? ` · ${eyeText}` : ""}
                      </span>
                      <span>
                        {photo.exif_taken_at.slice(0, 10)} · {photo.width}×{photo.height}
                      </span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className={`dropzone-overlay ${draggingExternalFiles ? "active" : ""}`}>
        <div style={{ fontSize: "38px" }}>📂</div>
        <div style={{ fontSize: "16px", fontWeight: 600 }}>松开鼠标立即上传并归档至 PixelFlow 工作区</div>
        <div style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
          自动执行：MD5 去重 → EXIF/RAW 解析 → YuNet/SigLIP2 离线分类 → 物理归档 → AI 动态算参渲染
        </div>
      </div>
    </section>
  );
};
