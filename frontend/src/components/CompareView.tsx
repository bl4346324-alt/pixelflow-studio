import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { getPhotoFileUrl } from "../services/api";
import type { CullStatus, FocusTarget, GalleryCardItem, GradingParams } from "../types/pixelflow";
import { resolveFocusTarget } from "../utils/culling";
import { LiveGradedImage } from "./LiveGradedImage";

const REASON_LABELS: Record<string, string> = {
  blur: "⚠️ 模糊",
  overexposed: "⚠️ 过曝",
  underexposed: "⚠️ 欠曝",
  eyes_closed: "⚠️ 闭眼",
};

interface PanOffset {
  x: number;
  y: number;
}

interface CompareViewProps {
  cards: GalleryCardItem[];
  compareCards: GalleryCardItem[];
  selectedCard: GalleryCardItem | null;
  draftParams: GradingParams | null;
  spacePeek: boolean;
  eyeZoomEnabled: boolean;
  burstGroupCount?: number;
  onSelectCard: (card: GalleryCardItem) => void;
  onSwitchCompareCards: (cards: GalleryCardItem[]) => void;
  onExitMultiCompare: () => void;
  onToggleEyeZoom: () => void;
  onStepBurstGroup?: (delta: -1 | 1) => void;
  onUpdateCullStatus?: (photoId: string, cullStatus: CullStatus) => void;
  onBackToGrid: () => void;
  onSetSpacePeek: (val: boolean) => void;
}

function computeEyeZoomTransform(
  vpW: number,
  vpH: number,
  natW: number,
  natH: number,
  focus: FocusTarget,
  pan: PanOffset
): { fitW: number; fitH: number; scale: number; tx: number; ty: number } {
  if (vpW <= 0 || vpH <= 0 || natW <= 0 || natH <= 0) {
    return { fitW: vpW, fitH: vpH, scale: 1, tx: 0, ty: 0 };
  }
  const fitScale = Math.min(vpW / natW, vpH / natH);
  const fitW = natW * fitScale;
  const fitH = natH * fitScale;
  // 按 1:1 预览像素（不低于 2.6×）放大，确保核对睫毛与瞳孔锐度时细节清晰
  const scale = Math.max(2.6, Math.min(4.8, natW / Math.max(1, fitW)));
  const scaledW = fitW * scale;
  const scaledH = fitH * scale;

  const rawTx = vpW * 0.5 - focus.x * scaledW + pan.x;
  const rawTy = vpH * 0.5 - focus.y * scaledH + pan.y;

  const tx = scaledW > vpW ? Math.max(vpW - scaledW, Math.min(0, rawTx)) : (vpW - scaledW) * 0.5;
  const ty = scaledH > vpH ? Math.max(vpH - scaledH, Math.min(0, rawTy)) : (vpH - scaledH) * 0.5;
  return { fitW, fitH, scale, tx, ty };
}

interface CompareMultiTileProps {
  card: GalleryCardItem;
  index: number;
  isSelected: boolean;
  spacePeek: boolean;
  eyeZoomEnabled: boolean;
  panOffset: PanOffset;
  onPanDelta: (dx: number, dy: number) => void;
  onSelect: () => void;
  onSingleSplitInspect: () => void;
  onUpdateCullStatus?: (photoId: string, cullStatus: CullStatus) => void;
}

const CompareMultiTile: React.FC<CompareMultiTileProps> = ({
  card,
  index,
  isSelected,
  spacePeek,
  eyeZoomEnabled,
  panOffset,
  onPanDelta,
  onSelect,
  onSingleSplitInspect,
  onUpdateCullStatus,
}) => {
  const { photo } = card;
  const viewportRef = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const [vpSize, setVpSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [natSize, setNatSize] = useState<{ w: number; h: number }>({
    w: photo.width || 1600,
    h: photo.height || 1067,
  });
  const [focusTarget, setFocusTarget] = useState<FocusTarget>(() => resolveFocusTarget(photo));
  const dragRef = useRef<{ active: boolean; lastX: number; lastY: number }>({
    active: false,
    lastX: 0,
    lastY: 0,
  });

  useEffect(() => {
    setFocusTarget(resolveFocusTarget(photo, imgRef.current));
  }, [photo]);

  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      setVpSize({ w: rect.width, h: rect.height });
    }
    if (typeof ResizeObserver === "undefined") return;
    const obs = new ResizeObserver((entries) => {
      const r = entries[0]?.contentRect;
      if (r && r.width > 0 && r.height > 0) {
        setVpSize({ w: r.width, h: r.height });
      }
    });
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  const filename = photo.original_path.split("/").pop() || photo.original_path;
  const cullStatus = photo.cull_status || "unreviewed";
  const rejectReasons = photo.reject_reasons || [];
  const eyeLabel =
    photo.eye_status === "open"
      ? "👁️ 睁眼"
      : photo.eye_status === "closed"
        ? "😑 闭眼"
        : "👁️ 未检";

  const srcUrl =
    spacePeek || !card.render
      ? getPhotoFileUrl(photo.id, "original_preview", photo.id)
      : getPhotoFileUrl(photo.id, "render", card.updatedAt, card.engine ?? undefined);

  const zoomGeom = useMemo(() => {
    if (!eyeZoomEnabled) return null;
    return computeEyeZoomTransform(
      vpSize.w,
      vpSize.h,
      natSize.w,
      natSize.h,
      focusTarget,
      panOffset
    );
  }, [eyeZoomEnabled, vpSize.w, vpSize.h, natSize.w, natSize.h, focusTarget, panOffset]);

  return (
    <div
      className={`compare-multi-tile ${isSelected ? "selected" : ""} ${
        cullStatus === "pick" ? "cull-pick" : cullStatus === "reject" ? "cull-reject" : ""
      }`}
      onClick={onSelect}
      onDoubleClick={onSingleSplitInspect}
    >
      <div
        ref={viewportRef}
        className={`compare-tile-viewport ${eyeZoomEnabled ? "zoomed" : ""}`}
        onPointerDown={(e) => {
          onSelect();
          if (!eyeZoomEnabled) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          dragRef.current = { active: true, lastX: e.clientX, lastY: e.clientY };
        }}
        onPointerMove={(e) => {
          if (!dragRef.current.active || !eyeZoomEnabled) return;
          const dx = e.clientX - dragRef.current.lastX;
          const dy = e.clientY - dragRef.current.lastY;
          dragRef.current.lastX = e.clientX;
          dragRef.current.lastY = e.clientY;
          onPanDelta(dx, dy);
        }}
        onPointerUp={() => {
          dragRef.current.active = false;
        }}
        onPointerCancel={() => {
          dragRef.current.active = false;
        }}
      >
        <img
          ref={imgRef}
          src={srcUrl}
          alt={filename}
          draggable={false}
          className={eyeZoomEnabled ? "compare-tile-img-zoom" : "compare-tile-img-fit"}
          style={
            zoomGeom
              ? {
                  width: `${zoomGeom.fitW}px`,
                  height: `${zoomGeom.fitH}px`,
                  transform: `translate3d(${zoomGeom.tx}px, ${zoomGeom.ty}px, 0) scale(${zoomGeom.scale})`,
                }
              : undefined
          }
          onLoad={(e) => {
            const img = e.currentTarget;
            if (img.naturalWidth > 0 && img.naturalHeight > 0) {
              setNatSize({ w: img.naturalWidth, h: img.naturalHeight });
              setFocusTarget(resolveFocusTarget(photo, img));
            }
          }}
        />

        <div className="compare-tile-top">
          <span className="compare-tile-idx">#{index + 1}</span>
          <span className="compare-tile-name" title={photo.original_path}>
            {filename}
          </span>
          {photo.is_burst_best && <span className="mini-badge cull-best">★ Best</span>}
          {cullStatus === "pick" && <span className="mini-badge cull-pick">✓ 精选</span>}
          {cullStatus === "reject" && <span className="mini-badge cull-reject">✕ 淘汰</span>}
          {eyeZoomEnabled && <span className="mini-badge eye-lock">{focusTarget.label} 100%</span>}
        </div>
      </div>

      <div className="compare-tile-footer">
        <div className="compare-tile-metrics">
          <span>锐度 {Math.round(photo.sharpness_score ?? 0)}</span>
          <span className={photo.eye_status === "closed" ? "metric-danger" : ""}>{eyeLabel}</span>
          {rejectReasons.map((r) => (
            <span key={r} className="mini-badge warn">
              {REASON_LABELS[r] || `⚠️ ${r}`}
            </span>
          ))}
        </div>
        <div className="compare-tile-actions">
          {onUpdateCullStatus && (
            <>
              <button
                className={`card-action-btn ${cullStatus === "pick" ? "pick-active" : ""}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelect();
                  onUpdateCullStatus(photo.id, cullStatus === "pick" ? "unreviewed" : "pick");
                }}
                title="标记精选 (P)"
              >
                ✓ 精选
              </button>
              <button
                className={`card-action-btn ${cullStatus === "reject" ? "reject-active" : ""}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelect();
                  onUpdateCullStatus(photo.id, cullStatus === "reject" ? "unreviewed" : "reject");
                }}
                title="标记淘汰 (X)"
              >
                ✕ 淘汰
              </button>
            </>
          )}
          <button
            className="card-action-btn"
            onClick={(e) => {
              e.stopPropagation();
              onSingleSplitInspect();
            }}
            title="进入该图原片/成片滑动对比"
          >
            ◧ 精修
          </button>
        </div>
      </div>
    </div>
  );
};

export const CompareView: React.FC<CompareViewProps> = ({
  cards,
  compareCards,
  selectedCard,
  draftParams,
  spacePeek,
  eyeZoomEnabled,
  burstGroupCount = 0,
  onSelectCard,
  onSwitchCompareCards,
  onExitMultiCompare,
  onToggleEyeZoom,
  onStepBurstGroup,
  onUpdateCullStatus,
  onBackToGrid,
  onSetSpacePeek,
}) => {
  const [splitPct, setSplitPct] = useState(50);
  const [isDraggingSplit, setIsDraggingSplit] = useState(false);
  const [stageSize, setStageSize] = useState<{ w: number; h: number } | null>(null);
  const [naturalSize, setNaturalSize] = useState<{ w: number; h: number } | null>(null);
  const [panOffset, setPanOffset] = useState<PanOffset>({ x: 0, y: 0 });
  const stageRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLDivElement>(null);
  const origImgRef = useRef<HTMLImageElement>(null);
  const zoomPanRef = useRef<{ active: boolean; lastX: number; lastY: number }>({
    active: false,
    lastX: 0,
    lastY: 0,
  });
  const [singleFocusTarget, setSingleFocusTarget] = useState<FocusTarget>({
    x: 0.5,
    y: 0.45,
    source: "center",
    label: "🎯 画幅中心",
  });

  const isMultiCompare = compareCards.length >= 2;
  const selectedPhoto = selectedCard?.photo ?? null;

  const compareKeySig = compareCards.map((c) => c.key).join("|");
  useEffect(() => {
    setPanOffset({ x: 0, y: 0 });
  }, [eyeZoomEnabled, selectedPhoto?.id, compareKeySig]);

  useEffect(() => {
    setNaturalSize(null);
    if (selectedPhoto) {
      setSingleFocusTarget(resolveFocusTarget(selectedPhoto, origImgRef.current));
    }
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
    if (!isDraggingSplit || eyeZoomEnabled || isMultiCompare) return;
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
  }, [isDraggingSplit, eyeZoomEnabled, isMultiCompare]);

  const effectiveSplit = spacePeek ? 100 : splitPct;
  const skipArtistic = Boolean(draftParams?.skip_artistic_grading);

  const dbAspect =
    selectedPhoto && selectedPhoto.height > 0 ? selectedPhoto.width / selectedPhoto.height : 1.5;
  const naturalAspect =
    naturalSize && naturalSize.h > 0 ? naturalSize.w / naturalSize.h : null;
  const frameAspect = naturalAspect ?? dbAspect;

  const { frameStyle, frameW, frameH } = useMemo(() => {
    if (!stageSize) {
      return {
        frameStyle: {
          aspectRatio: String(frameAspect),
          maxWidth: "min(860px, 100%)",
          maxHeight: "100%",
          touchAction: "none",
        } as React.CSSProperties,
        frameW: 0,
        frameH: 0,
      };
    }
    const maxW = Math.min(860, Math.max(160, stageSize.w - 40));
    const maxH = Math.max(160, stageSize.h - 40);
    let boxW = maxW;
    let boxH = boxW / frameAspect;
    if (boxH > maxH) {
      boxH = maxH;
      boxW = boxH * frameAspect;
    }
    return {
      frameStyle: {
        width: `${Math.round(boxW)}px`,
        height: `${Math.round(boxH)}px`,
        touchAction: "none",
      } as React.CSSProperties,
      frameW: Math.round(boxW),
      frameH: Math.round(boxH),
    };
  }, [stageSize, frameAspect]);

  const singleZoomStyle = useMemo<React.CSSProperties | undefined>(() => {
    if (!eyeZoomEnabled || frameW <= 0 || frameH <= 0) return undefined;
    const natW = naturalSize?.w || selectedPhoto?.width || 1600;
    const natH = naturalSize?.h || selectedPhoto?.height || 1067;
    const geom = computeEyeZoomTransform(frameW, frameH, natW, natH, singleFocusTarget, panOffset);
    return {
      width: `${frameW}px`,
      height: `${frameH}px`,
      transformOrigin: "0 0",
      transform: `translate3d(${geom.tx}px, ${geom.ty}px, 0) scale(${geom.scale})`,
    };
  }, [
    eyeZoomEnabled,
    frameW,
    frameH,
    naturalSize?.w,
    naturalSize?.h,
    selectedPhoto?.width,
    selectedPhoto?.height,
    singleFocusTarget,
    panOffset,
  ]);

  const filmstripCards = isMultiCompare ? compareCards : cards;

  return (
    <div className="compare-view active">
      <div ref={stageRef} className="compare-stage">
        {isMultiCompare ? (
          <div className="compare-multi-grid" data-count={compareCards.length}>
            {compareCards.map((c, idx) => (
              <CompareMultiTile
                key={c.key}
                card={c}
                index={idx}
                isSelected={c.key === selectedCard?.key}
                spacePeek={spacePeek}
                eyeZoomEnabled={eyeZoomEnabled}
                panOffset={panOffset}
                onPanDelta={(dx, dy) => setPanOffset((p) => ({ x: p.x + dx, y: p.y + dy }))}
                onSelect={() => onSelectCard(c)}
                onSingleSplitInspect={() => {
                  onSelectCard(c);
                  onExitMultiCompare();
                }}
                onUpdateCullStatus={onUpdateCullStatus}
              />
            ))}
          </div>
        ) : selectedPhoto ? (
          <div
            ref={frameRef}
            className={`compare-canvas-frame ${eyeZoomEnabled ? "eye-zoom-active" : ""}`}
            style={frameStyle}
            onPointerDown={(e) => {
              if (eyeZoomEnabled) {
                e.currentTarget.setPointerCapture(e.pointerId);
                zoomPanRef.current = { active: true, lastX: e.clientX, lastY: e.clientY };
                return;
              }
              setIsDraggingSplit(true);
              const rect = e.currentTarget.getBoundingClientRect();
              const pct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / Math.max(1, rect.width)) * 100));
              setSplitPct(pct);
            }}
            onPointerMove={(e) => {
              if (!eyeZoomEnabled || !zoomPanRef.current.active) return;
              const dx = e.clientX - zoomPanRef.current.lastX;
              const dy = e.clientY - zoomPanRef.current.lastY;
              zoomPanRef.current.lastX = e.clientX;
              zoomPanRef.current.lastY = e.clientY;
              setPanOffset((p) => ({ x: p.x + dx, y: p.y + dy }));
            }}
            onPointerUp={() => {
              zoomPanRef.current.active = false;
            }}
            onPointerCancel={() => {
              zoomPanRef.current.active = false;
            }}
          >
            <div className="compare-zoom-surface" style={singleZoomStyle}>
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
                ref={origImgRef}
                className="compare-img compare-img-original"
                src={getPhotoFileUrl(selectedPhoto.id, "original_preview", selectedPhoto.id)}
                alt="无损原图"
                draggable={false}
                style={{ clipPath: `inset(0 ${100 - effectiveSplit}% 0 0)` }}
                onLoad={(e) => {
                  const img = e.currentTarget;
                  if (img.naturalWidth > 0 && img.naturalHeight > 0) {
                    setNaturalSize({ w: img.naturalWidth, h: img.naturalHeight });
                    setSingleFocusTarget(resolveFocusTarget(selectedPhoto, img));
                  }
                }}
              />
            </div>

            {!spacePeek && !eyeZoomEnabled && (
              <div className="split-line" style={{ left: `${effectiveSplit}%` }}>
                <div className="split-handle">⇄</div>
              </div>
            )}
            <div className="compare-tag left">
              {eyeZoomEnabled ? `${singleFocusTarget.label} · 100% 核焦` : "无损原图 (只读)"}
            </div>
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
        <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
          <button className="btn btn-sm" onClick={onBackToGrid}>
            ← 返回相册
          </button>
          {isMultiCompare && (
            <button
              className="btn btn-sm"
              onClick={onExitMultiCompare}
              title="回到单图原图/成片滑动对比"
            >
              ◧ 单图滑动对比
            </button>
          )}
          <button
            className={`btn btn-sm ${eyeZoomEnabled ? "btn-primary" : ""}`}
            onClick={onToggleEyeZoom}
            title="居中锁定人脸眼部或主焦点 100% 放大核焦 (快捷键 E)"
          >
            🎯 {eyeZoomEnabled ? "退出 100% 盯眼 [E]" : "盯眼核焦 100% [E]"}
          </button>
          {eyeZoomEnabled && (panOffset.x !== 0 || panOffset.y !== 0) && (
            <button className="btn btn-sm" onClick={() => setPanOffset({ x: 0, y: 0 })}>
              ↺ 回眼心
            </button>
          )}
          {burstGroupCount > 0 && onStepBurstGroup && (
            <>
              <button className="btn btn-sm" onClick={() => onStepBurstGroup(-1)} title="上一连拍组 (快捷键 ↑)">
                ↑ 上一组
              </button>
              <button className="btn btn-sm" onClick={() => onStepBurstGroup(1)} title="下一连拍组 (快捷键 ↓)">
                ↓ 下一组
              </button>
            </>
          )}
          <span className="compare-desktop-hint" style={{ color: "var(--text-secondary)" }}>
            {isMultiCompare
              ? `${compareCards.length}图并排 · 拖拽同步平移 · P/X打标`
              : "拖拽对比原图与成片 · Space 长按看原图"}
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
          {!isMultiCompare && !eyeZoomEnabled && (
            <button className="btn btn-sm" onClick={() => setSplitPct(50)}>
              50% 居中
            </button>
          )}
          {selectedPhoto?.burst_group_id && !isMultiCompare && (
            <button
              className="btn btn-sm"
              onClick={() => {
                const sameGroup = cards.filter(
                  (c) => c.photo.burst_group_id === selectedPhoto.burst_group_id
                );
                if (sameGroup.length >= 2) {
                  onSwitchCompareCards(sameGroup.slice(0, 4));
                }
              }}
              title="将当前所属连拍组照片展开为并排对比"
            >
              🎞️ 同组并排对比
            </button>
          )}
        </div>
      </div>

      <div className="filmstrip">
        {filmstripCards.map((card) => (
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
