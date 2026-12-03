import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { getPhotoFileUrl } from "../services/api";
import type { GalleryCardItem, GradingParams } from "../types/pixelflow";
import { LiveGradedImage } from "./LiveGradedImage";

interface CompareViewProps {
  cards: GalleryCardItem[];
  selectedCard: GalleryCardItem | null;
  draftParams: GradingParams | null;
  spacePeek: boolean;
  onSelectCard: (card: GalleryCardItem) => void;
  onBackToGrid: () => void;
  onSetSpacePeek: (val: boolean) => void;
}

export const CompareView: React.FC<CompareViewProps> = ({
  cards,
  selectedCard,
  draftParams,
  spacePeek,
  onSelectCard,
  onBackToGrid,
  onSetSpacePeek,
}) => {
  const [splitPct, setSplitPct] = useState(50);
  const [isDraggingSplit, setIsDraggingSplit] = useState(false);
  const [stageSize, setStageSize] = useState<{ w: number; h: number } | null>(null);
  const [naturalAspect, setNaturalAspect] = useState<number | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLDivElement>(null);

  const selectedPhoto = selectedCard?.photo ?? null;

  useEffect(() => {
    setNaturalAspect(null);
  }, [selectedPhoto?.id]);

  useLayoutEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      setStageSize({ w: rect.width, h: rect.height });
    }
    if (typeof ResizeObserver === "undefined") return;
    const obs = new ResizeObserver((entries) => {
      const r = entries[0]?.contentRect;
      if (r && r.width > 0 && r.height > 0) {
        setStageSize({ w: r.width, h: r.height });
      }
    });
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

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

  const dbAspect =
    selectedPhoto && selectedPhoto.height > 0 ? selectedPhoto.width / selectedPhoto.height : 1.5;
  const frameAspect = naturalAspect ?? dbAspect;

  // 在舞台可用区域内按真实像素比例精确适配，确保原图 / 成片 / WebGL 画布零留白严格对齐
  const frameStyle: React.CSSProperties = stageSize
    ? (() => {
        const maxW = Math.min(860, Math.max(160, stageSize.w - 40));
        const maxH = Math.max(160, stageSize.h - 40);
        let boxW = maxW;
        let boxH = boxW / frameAspect;
        if (boxH > maxH) {
          boxH = maxH;
          boxW = boxH * frameAspect;
        }
        return {
          width: `${Math.round(boxW)}px`,
          height: `${Math.round(boxH)}px`,
          touchAction: "none",
        };
      })()
    : {
        aspectRatio: String(frameAspect),
        maxWidth: "min(860px, 100%)",
        maxHeight: "100%",
        touchAction: "none",
      };

  return (
    <div className="compare-view active">
      <div ref={stageRef} className="compare-stage">
        {selectedPhoto ? (
          <div
            ref={frameRef}
            className="compare-canvas-frame"
            style={frameStyle}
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
              onLoad={(e) => {
                const { naturalWidth, naturalHeight } = e.currentTarget;
                if (naturalWidth > 0 && naturalHeight > 0) {
                  setNaturalAspect(naturalWidth / naturalHeight);
                }
              }}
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
