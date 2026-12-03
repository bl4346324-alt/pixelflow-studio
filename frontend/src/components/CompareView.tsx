import React, { useEffect, useRef, useState } from "react";
import { getPhotoFileUrl } from "../services/api";
import type { GalleryCardItem, GradingParams, HistogramResponse } from "../types/pixelflow";
import { InteractiveHistogram } from "./InteractiveHistogram";
import { LiveGradedImage } from "./LiveGradedImage";

interface CompareViewProps {
  cards: GalleryCardItem[];
  selectedCard: GalleryCardItem | null;
  histogram: HistogramResponse | null;
  histogramBaseline: GradingParams | null;
  draftParams: GradingParams | null;
  spacePeek: boolean;
  onSelectCard: (card: GalleryCardItem) => void;
  onChangeParams: (next: GradingParams, options?: { commitImmediately?: boolean }) => void;
  onBackToGrid: () => void;
  onSetSpacePeek: (val: boolean) => void;
}

export const CompareView: React.FC<CompareViewProps> = ({
  cards,
  selectedCard,
  histogram,
  histogramBaseline,
  draftParams,
  spacePeek,
  onSelectCard,
  onChangeParams,
  onBackToGrid,
  onSetSpacePeek,
}) => {
  const [splitPct, setSplitPct] = useState(50);
  const [isDraggingSplit, setIsDraggingSplit] = useState(false);
  const frameRef = useRef<HTMLDivElement>(null);

  const selectedPhoto = selectedCard?.photo ?? null;

  useEffect(() => {
    if (!isDraggingSplit) return;
    const onMove = (e: PointerEvent) => {
      const frame = frameRef.current;
      if (!frame) return;
      const rect = frame.getBoundingClientRect();
      const pct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / Math.max(1, rect.width)) * 100));
      setSplitPct(pct);
    };
    const onUp = () => setIsDraggingSplit(false);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [isDraggingSplit]);

  const effectiveSplit = spacePeek ? 100 : splitPct;
  const skipArtistic = Boolean(draftParams?.skip_artistic_grading);

  const frameAspect =
    selectedPhoto && selectedPhoto.height > 0 ? selectedPhoto.width / selectedPhoto.height : 1.5;

  return (
    <div className="compare-view active">
      <div className="compare-stage">
        {selectedPhoto && (
          <InteractiveHistogram
            variant="floating"
            histogram={histogram}
            baselineParams={histogramBaseline}
            params={draftParams}
            preferOriginal={spacePeek}
            disabled={spacePeek || skipArtistic}
            disabledReason={spacePeek ? "按住 Space 看原图（只读）" : skipArtistic ? "截图已锁定免调色" : undefined}
            onChangeParams={onChangeParams}
          />
        )}

        {selectedPhoto ? (
          <div
            ref={frameRef}
            className="compare-canvas-frame"
            style={{
              aspectRatio: String(frameAspect),
              maxWidth: "100%",
              maxHeight: "100%",
              width: frameAspect >= 1 ? "min(860px, 100%)" : "auto",
              height: frameAspect < 1 ? "min(620px, 100%)" : "auto",
              touchAction: "none",
            }}
            onPointerDown={(e) => {
              setIsDraggingSplit(true);
              const rect = e.currentTarget.getBoundingClientRect();
              const pct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / Math.max(1, rect.width)) * 100));
              setSplitPct(pct);
            }}
          >
            <div className="compare-render-layer">
              <LiveGradedImage
                className="compare-img"
                src={
                  selectedCard?.render
                    ? getPhotoFileUrl(
                        selectedPhoto.id,
                        "render",
                        selectedCard.updatedAt,
                        selectedCard.engine ?? undefined
                      )
                    : getPhotoFileUrl(selectedPhoto.id, "original_preview", selectedPhoto.id)
                }
                alt="调色成片"
                serverParams={selectedCard?.gradingJson ?? null}
                draftParams={draftParams}
                liveEnabled={Boolean(selectedCard?.render && !spacePeek && !skipArtistic)}
              />
            </div>
            <img
              className="compare-img compare-img-original"
              src={getPhotoFileUrl(selectedPhoto.id, "original_preview", selectedPhoto.id)}
              alt="无损原图"
              draggable={false}
              style={{ clipPath: `inset(0 ${100 - effectiveSplit}% 0 0)` }}
            />

            {!spacePeek && (
              <div className="split-line" style={{ left: `${effectiveSplit}%` }}>
                <div className="split-handle">⇄</div>
              </div>
            )}
            <div className="compare-tag left">无损原图 (只读)</div>
            <div className="compare-tag right" style={{ opacity: spacePeek ? 0.25 : 1 }}>
              {selectedCard?.engine === "agent_ps"
                ? "Ps 引擎 B · "
                : selectedCard?.engine === "builtin"
                  ? "⚡ 引擎 A · "
                  : ""}
              {selectedCard?.gradingJson?.preset_name || selectedCard?.presetId || "原图"}
            </div>
            <div className={`space-peek-banner ${spacePeek ? "active" : ""}`}>
              👁️ 正在对比无损原图 (松开 Space 返回成片)
            </div>
          </div>
        ) : (
          <div className="empty-state">请先选择一张照片进入对比视图</div>
        )}
      </div>

      <div className="compare-controls-bar">
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <button className="btn btn-sm" onClick={onBackToGrid}>
            ← 返回相册
          </button>
          <span className="compare-desktop-hint" style={{ color: "var(--text-secondary)" }}>
            拖拽中间分割线对比原图与成片 · 支持 <span className="kbd">Space</span> 键长按瞬间看原图
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
          <button
            className="btn btn-sm"
            style={{ touchAction: "none", userSelect: "none" }}
            onPointerDown={() => onSetSpacePeek(true)}
            onPointerUp={() => onSetSpacePeek(false)}
            onPointerCancel={() => onSetSpacePeek(false)}
            onPointerLeave={() => onSetSpacePeek(false)}
          >
            👁️ 按住看原图
          </button>
          <button className="btn btn-sm" onClick={() => setSplitPct(50)}>
            50% 居中
          </button>
        </div>
      </div>

      <div className="filmstrip">
        {cards.map((card) => (
          <div
            key={card.key}
            className={`filmstrip-item ${card.key === selectedCard?.key ? "active" : ""}`}
            onClick={() => onSelectCard(card)}
            title={`${card.photo.original_path} (${card.engine === "agent_ps" ? "Ps 引擎 B" : card.engine === "builtin" ? "引擎 A" : "原图"})`}
          >
            <img
              src={
                card.render
                  ? getPhotoFileUrl(card.photo.id, "render", card.updatedAt, card.engine ?? undefined)
                  : getPhotoFileUrl(card.photo.id, "thumb", card.photo.updated_at)
              }
              alt={card.photo.original_path}
              loading="lazy"
            />
          </div>
        ))}
      </div>
    </div>
  );
};
