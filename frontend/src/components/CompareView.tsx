import React, { useEffect, useRef, useState } from "react";
import { api, getPhotoFileUrl } from "../services/api";
import type { GalleryCardItem, HistogramResponse } from "../types/pixelflow";

interface CompareViewProps {
  cards: GalleryCardItem[];
  selectedCard: GalleryCardItem | null;
  spacePeek: boolean;
  onSelectCard: (card: GalleryCardItem) => void;
  onBackToGrid: () => void;
  onSetSpacePeek: (val: boolean) => void;
}

export const CompareView: React.FC<CompareViewProps> = ({
  cards,
  selectedCard,
  spacePeek,
  onSelectCard,
  onBackToGrid,
  onSetSpacePeek,
}) => {
  const [splitPct, setSplitPct] = useState(50);
  const [isDraggingSplit, setIsDraggingSplit] = useState(false);
  const [histogram, setHistogram] = useState<HistogramResponse | null>(null);
  const frameRef = useRef<HTMLDivElement>(null);
  const histCanvasRef = useRef<HTMLCanvasElement>(null);

  const selectedPhoto = selectedCard?.photo ?? null;

  useEffect(() => {
    if (!selectedPhoto) {
      setHistogram(null);
      return;
    }
    let cancelled = false;
    api
      .getHistogram(selectedPhoto.id, selectedCard?.engine ?? undefined)
      .then((res) => {
        if (!cancelled) setHistogram(res);
      })
      .catch(() => {
        if (!cancelled) setHistogram(null);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPhoto?.id, selectedCard?.engine, selectedCard?.updatedAt]);

  useEffect(() => {
    const canvas = histCanvasRef.current;
    if (!canvas || !histogram) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "rgba(8, 10, 14, 0.7)";
    ctx.fillRect(0, 0, w, h);

    const set = spacePeek ? histogram.original : histogram.render;
    const maxVal = Math.max(
      1,
      ...set.r.slice(4, 252),
      ...set.g.slice(4, 252),
      ...set.b.slice(4, 252)
    );

    const drawChannel = (arr: number[], stroke: string, fill: string) => {
      ctx.beginPath();
      ctx.moveTo(0, h);
      for (let i = 0; i < 256; i++) {
        const x = (i / 255) * w;
        const norm = Math.min(1, arr[i] / maxVal);
        const y = h - norm * (h - 6);
        ctx.lineTo(x, y);
      }
      ctx.lineTo(w, h);
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 1;
      ctx.stroke();
    };

    ctx.globalCompositeOperation = "screen";
    drawChannel(set.r, "rgba(239, 68, 68, 0.85)", "rgba(239, 68, 68, 0.22)");
    drawChannel(set.g, "rgba(34, 197, 94, 0.85)", "rgba(34, 197, 94, 0.22)");
    drawChannel(set.b, "rgba(59, 130, 246, 0.85)", "rgba(59, 130, 246, 0.22)");
    ctx.globalCompositeOperation = "source-over";
  }, [histogram, spacePeek]);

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

  const activeSet = histogram ? (spacePeek ? histogram.original : histogram.render) : null;
  const totalPx = activeSet ? Math.max(1, activeSet.luma.reduce((a, b) => a + b, 0)) : 1;
  const shadowClipPct = activeSet
    ? ((activeSet.luma.slice(0, 8).reduce((a, b) => a + b, 0) / totalPx) * 100).toFixed(1)
    : "0.0";
  const hiClipPct = activeSet
    ? ((activeSet.luma.slice(248).reduce((a, b) => a + b, 0) / totalPx) * 100).toFixed(1)
    : "0.0";

  const frameAspect =
    selectedPhoto && selectedPhoto.height > 0 ? selectedPhoto.width / selectedPhoto.height : 1.5;

  return (
    <div className="compare-view active">
      <div className="compare-stage">
        <div className="histogram-widget">
          <div className="hist-header">
            <span>{spacePeek ? "原图 RGB 直方图" : "成片 RGB 直方图"}</span>
            <span style={{ fontFamily: "var(--font-mono)", color: "var(--text-muted)" }}>FR-402</span>
          </div>
          <canvas ref={histCanvasRef} width={194} height={68} />
          <div className="hist-clip-stats">
            <span>阴影溢出: {shadowClipPct}%</span>
            <span>高光溢出: {hiClipPct}%</span>
          </div>
        </div>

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
            <img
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
              draggable={false}
            />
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
