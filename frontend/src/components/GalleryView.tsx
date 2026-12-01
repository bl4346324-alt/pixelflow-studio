import React, { useState } from "react";
import { getPhotoFileUrl } from "../services/api";
import type { PhotoRecord, PresetCard } from "../types/pixelflow";

export type ViewMode = "masonry" | "grid" | "compare";

interface GalleryViewProps {
  photos: PhotoRecord[];
  presets: PresetCard[];
  selectedPhotoId: string | null;
  viewMode: ViewMode;
  engineFilter: string;
  batchMode: boolean;
  batchSelectedIds: Set<string>;
  stageTitle: string;
  searchScores: Record<string, number> | null;
  pendingFolderName: string;
  onSelectPhoto: (id: string) => void;
  onDoubleClickPhoto: (id: string) => void;
  onChangeViewMode: (mode: ViewMode) => void;
  onChangeEngineFilter: (val: string) => void;
  onToggleBatchMode: () => void;
  onSelectAllBatch: () => void;
  onToggleBatchCheck: (id: string) => void;
  onResetFilters: () => void;
  onDropFilesUpload: (files: FileList) => void;
}

export const GalleryView: React.FC<GalleryViewProps> = ({
  photos,
  presets,
  selectedPhotoId,
  viewMode,
  engineFilter,
  batchMode,
  batchSelectedIds,
  stageTitle,
  searchScores,
  pendingFolderName,
  onSelectPhoto,
  onDoubleClickPhoto,
  onChangeViewMode,
  onChangeEngineFilter,
  onToggleBatchMode,
  onSelectAllBatch,
  onToggleBatchCheck,
  onResetFilters,
  onDropFilesUpload,
}) => {
  const [draggingExternalFiles, setDraggingExternalFiles] = useState(false);
  const [draggingPhotoId, setDraggingPhotoId] = useState<string | null>(null);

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
            <option value="all">全部修图状态</option>
            <option value="agent_ps">仅看已生成 .psd 工程</option>
            <option value="builtin">仅看内置引擎成片</option>
          </select>
          <button className="btn btn-sm" onClick={onToggleBatchMode} title="开启多选以批量导出">
            ☑️ {batchMode ? "退出多选" : "多选"}
          </button>
          {batchMode && (
            <button className="btn btn-sm" onClick={onSelectAllBatch}>
              全选当前
            </button>
          )}
        </div>

        <div className="segmented" role="tablist">
          <button
            className={`seg-btn ${viewMode === "masonry" ? "active" : ""}`}
            onClick={() => onChangeViewMode("masonry")}
          >
            ▤ 瀑布流
          </button>
          <button
            className={`seg-btn ${viewMode === "grid" ? "active" : ""}`}
            onClick={() => onChangeViewMode("grid")}
          >
            ⊞ 等高网格
          </button>
          <button
            className={`seg-btn ${viewMode === "compare" ? "active" : ""}`}
            onClick={() => onChangeViewMode("compare")}
          >
            ◧ 对比精修
          </button>
        </div>
      </div>

      <div className={`gallery-scroll ${viewMode === "compare" ? "hidden" : ""} ${batchMode ? "batch-mode" : ""}`}>
        {photos.length === 0 ? (
          <div className="empty-state">
            <div style={{ fontSize: "32px" }}>🔍</div>
            <div style={{ fontSize: "14px", fontWeight: 600, color: "var(--text-primary)" }}>当前视图暂无照片</div>
            <div style={{ fontSize: "12px" }}>
              可将本地照片直接拖入此窗口，或将照片拷贝到图库根目录下的 <code>Inbox_Mobile/</code> 自动触发离线识别与归档。
            </div>
            <button className="btn btn-sm" onClick={onResetFilters}>
              重置筛选条件
            </button>
          </div>
        ) : (
          <div className={viewMode === "grid" ? "uniform-grid" : "masonry-grid"}>
            {photos.map((photo) => {
              const filename = getFilename(photo.original_path);
              const fmt = photo.camera_info?.format || filename.split(".").pop()?.toUpperCase() || "IMG";
              const isRaw = Boolean(photo.camera_info?.is_raw);
              const isSelected = photo.id === selectedPhotoId;
              const isChecked = batchSelectedIds.has(photo.id);
              const presetObj = presets.find((p) => p.id === photo.active_preset);
              const presetLabel = photo.grading_json?.skip_artistic_grading
                ? "免艺术滤镜"
                : presetObj?.name || photo.active_preset;
              const matchScore = searchScores?.[photo.id];

              return (
                <div
                  key={photo.id}
                  className={`photo-card ${isSelected ? "selected" : ""} ${
                    draggingPhotoId === photo.id ? "dragging" : ""
                  }`}
                  draggable
                  onDragStart={(e) => {
                    setDraggingPhotoId(photo.id);
                    e.dataTransfer.setData("text/pixelflow-photo-id", photo.id);
                    e.dataTransfer.effectAllowed = "move";
                  }}
                  onDragEnd={() => setDraggingPhotoId(null)}
                  onClick={() => onSelectPhoto(photo.id)}
                  onDoubleClick={() => onDoubleClickPhoto(photo.id)}
                >
                  <div className="photo-thumb-wrap">
                    <img
                      className="photo-thumb-img"
                      src={getPhotoFileUrl(photo.id, "render", photo.updated_at)}
                      alt={filename}
                      loading="lazy"
                      draggable={false}
                    />
                    <div className="card-badges-top">
                      <div className="badge-group">
                        <span className={`mini-badge ${isRaw ? "raw" : ""}`}>{fmt}</span>
                        {photo.active_engine === "agent_ps" && <span className="mini-badge ps">PS .psd</span>}
                        {photo.category === pendingFolderName && (
                          <span className="mini-badge warn">{Math.round(photo.confidence * 100)}%</span>
                        )}
                        {typeof matchScore === "number" && (
                          <span className="mini-badge match">匹配 {(matchScore * 100).toFixed(0)}%</span>
                        )}
                      </div>
                      <div
                        className={`card-check ${isChecked ? "checked" : ""}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleBatchCheck(photo.id);
                        }}
                        title="勾选加入批量导出"
                      >
                        {isChecked ? "✓" : ""}
                      </div>
                    </div>

                    <div className="card-hover-actions">
                      <button
                        className="card-action-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDoubleClickPhoto(photo.id);
                        }}
                      >
                        ◧ 滑动对比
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
                      <span>{photo.category}</span>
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
