import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { GradingParams, HistogramResponse } from "../types/pixelflow";
import { projectHistogramBins } from "../utils/histogramProjection";

export type HistogramChannelMode = "rgb" | "luma" | "red" | "green" | "blue";

export type HistogramToneKey = "blacks" | "shadows" | "exposure" | "highlights" | "whites";

export interface ToneZoneSpec {
  key: HistogramToneKey;
  label: string;
  shortLabel: string;
  startRatio: number;
  endRatio: number;
  min: number;
  max: number;
  step: number;
  deltaPerPx: number;
  hint: string;
  unit?: string;
  format: (v: number) => string;
}

export const TONE_ZONES: ToneZoneSpec[] = [
  {
    key: "blacks",
    label: "黑色",
    shortLabel: "黑",
    startRatio: 0.0,
    endRatio: 0.14,
    min: -100,
    max: 100,
    step: 1,
    deltaPerPx: 0.9,
    hint: "← 更黑沉 · 提灰还原 →",
    format: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}`,
  },
  {
    key: "shadows",
    label: "阴影",
    shortLabel: "阴影",
    startRatio: 0.14,
    endRatio: 0.36,
    min: -100,
    max: 100,
    step: 1,
    deltaPerPx: 0.9,
    hint: "← 压暗暗部 · 提亮暗部细节 →",
    format: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}`,
  },
  {
    key: "exposure",
    label: "曝光",
    shortLabel: "曝光",
    startRatio: 0.36,
    endRatio: 0.64,
    min: -2.0,
    max: 2.0,
    step: 0.05,
    deltaPerPx: 0.015,
    hint: "← 整体变暗 · 整体提亮 →",
    unit: "EV",
    format: (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)} EV`,
  },
  {
    key: "highlights",
    label: "高光",
    shortLabel: "高光",
    startRatio: 0.64,
    endRatio: 0.86,
    min: -100,
    max: 100,
    step: 1,
    deltaPerPx: 0.9,
    hint: "← 压回过曝亮部 · 更通透 →",
    format: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}`,
  },
  {
    key: "whites",
    label: "白色",
    shortLabel: "白",
    startRatio: 0.86,
    endRatio: 1.0,
    min: -100,
    max: 100,
    step: 1,
    deltaPerPx: 0.9,
    hint: "← 柔和白点 · 更洁白提亮 →",
    format: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}`,
  },
];

const ZONE_MAP = new Map<HistogramToneKey, ToneZoneSpec>(TONE_ZONES.map((z) => [z.key, z]));

const CHANNEL_OPTIONS: Array<{ key: HistogramChannelMode; label: string }> = [
  { key: "rgb", label: "RGB" },
  { key: "luma", label: "亮度" },
  { key: "red", label: "R" },
  { key: "green", label: "G" },
  { key: "blue", label: "B" },
];

const SINGLE_CHANNEL_STYLES: Record<
  Exclude<HistogramChannelMode, "rgb">,
  { field: "luma" | "r" | "g" | "b"; stroke: string; fill: string }
> = {
  luma: { field: "luma", stroke: "rgba(226, 232, 240, 0.92)", fill: "rgba(226, 232, 240, 0.28)" },
  red: { field: "r", stroke: "rgba(239, 68, 68, 0.92)", fill: "rgba(239, 68, 68, 0.28)" },
  green: { field: "g", stroke: "rgba(34, 197, 94, 0.92)", fill: "rgba(34, 197, 94, 0.28)" },
  blue: { field: "b", stroke: "rgba(59, 130, 246, 0.92)", fill: "rgba(59, 130, 246, 0.28)" },
};

const quantizeZoneValue = (zone: ToneZoneSpec, raw: number): number => {
  const clamped = Math.max(zone.min, Math.min(zone.max, raw));
  const snapped = Math.round(clamped / zone.step) * zone.step;
  return zone.step < 1 ? Number(snapped.toFixed(2)) : Math.round(snapped);
};

const findZoneByRatio = (ratio: number): ToneZoneSpec => {
  const clamped = Math.max(0, Math.min(0.9999, ratio));
  return (
    TONE_ZONES.find((z) => clamped >= z.startRatio && clamped < z.endRatio) ??
    TONE_ZONES[TONE_ZONES.length - 1]
  );
};

export interface InteractiveHistogramProps {
  histogram: HistogramResponse | null;
  baselineParams?: GradingParams | null;
  params: GradingParams | null;
  preferOriginal?: boolean;
  disabled?: boolean;
  disabledReason?: string;
  variant?: "floating" | "inspector";
  onChangeParams: (next: GradingParams, options?: { commitImmediately?: boolean }) => void;
}

/**
 * Photoshop / Camera Raw 风格可交互直方图：
 * 将直方图横向映射为「黑色 / 阴影 / 曝光 / 高光 / 白色」五个影调区间，
 * 支持直接在波形上或底部分区条左右拖拽调明暗、双击单区归零、切换 RGB/亮度通道，并提示死黑与过曝溢出。
 */
export const InteractiveHistogram: React.FC<InteractiveHistogramProps> = ({
  histogram,
  baselineParams = null,
  params,
  preferOriginal = false,
  disabled = false,
  disabledReason,
  variant = "inspector",
  onChangeParams,
}) => {
  const [channelMode, setChannelMode] = useState<HistogramChannelMode>("rgb");
  const [collapsed, setCollapsed] = useState(false);
  const [hoveredZone, setHoveredZone] = useState<HistogramToneKey | null>(null);
  const [draggingZone, setDraggingZone] = useState<HistogramToneKey | null>(null);
  const [canvasSize, setCanvasSize] = useState<{ w: number; h: number }>({
    w: variant === "floating" ? 248 : 292,
    h: variant === "floating" ? 76 : 74,
  });

  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{
    active: boolean;
    pointerId: number;
    zone: ToneZoneSpec;
    startX: number;
    startVal: number;
    latestParams: GradingParams;
    moved: boolean;
  } | null>(null);

  const canEdit = Boolean(params && !disabled);
  const activeZoneKey = draggingZone ?? hoveredZone;
  const activeZone = activeZoneKey ? ZONE_MAP.get(activeZoneKey) ?? null : null;

  const rawSet = histogram ? (preferOriginal ? histogram.original : histogram.render) : null;
  const activeSet = useMemo(() => {
    if (!rawSet || preferOriginal) return rawSet;
    return projectHistogramBins(rawSet, baselineParams, params);
  }, [rawSet, preferOriginal, baselineParams, params]);
  const totalPx = activeSet ? Math.max(1, activeSet.luma.reduce((a, b) => a + b, 0)) : 1;
  const shadowClipNum = activeSet
    ? (activeSet.luma.slice(0, 8).reduce((a, b) => a + b, 0) / totalPx) * 100
    : 0;
  const hiClipNum = activeSet
    ? (activeSet.luma.slice(248).reduce((a, b) => a + b, 0) / totalPx) * 100
    : 0;
  const shadowClipWarn = shadowClipNum >= 1.0;
  const hiClipWarn = hiClipNum >= 1.0;

  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const obs = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect || rect.width < 80) return;
      setCanvasSize({
        w: Math.round(rect.width),
        h: Math.round(rect.height),
      });
    });
    obs.observe(el);
    return () => obs.disconnect();
  }, [collapsed]);

  useEffect(() => {
    if (collapsed) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = typeof window !== "undefined" ? Math.min(2, window.devicePixelRatio || 1) : 1;
    const w = canvasSize.w;
    const h = canvasSize.h;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.save();
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, w, h);

    // 1. 深色摄影面板底色与 5 分区网格线
    ctx.fillStyle = "rgba(8, 11, 17, 0.92)";
    ctx.fillRect(0, 0, w, h);

    // 高亮当前悬停或正在拖动的分区背景
    if (activeZone && !preferOriginal) {
      const zx = activeZone.startRatio * w;
      const zw = (activeZone.endRatio - activeZone.startRatio) * w;
      ctx.fillStyle = draggingZone
        ? "rgba(59, 130, 246, 0.24)"
        : "rgba(59, 130, 246, 0.13)";
      ctx.fillRect(zx, 0, zw, h);
      ctx.fillStyle = draggingZone
        ? "rgba(96, 165, 250, 0.95)"
        : "rgba(96, 165, 250, 0.65)";
      ctx.fillRect(zx, 0, zw, 2);
    }

    // 微妙的分界虚线
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 3]);
    for (const z of TONE_ZONES.slice(1)) {
      const divX = Math.round(z.startRatio * w) + 0.5;
      ctx.beginPath();
      ctx.moveTo(divX, 2);
      ctx.lineTo(divX, h);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    if (!activeSet) {
      ctx.fillStyle = "rgba(148, 163, 184, 0.45)";
      ctx.font = "11px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("等待直方图数据...", w / 2, h / 2 + 4);
      ctx.restore();
      return;
    }

    const maxVal = Math.max(
      1,
      ...(channelMode === "rgb"
        ? [
            ...activeSet.r.slice(4, 252),
            ...activeSet.g.slice(4, 252),
            ...activeSet.b.slice(4, 252),
          ]
        : activeSet[SINGLE_CHANNEL_STYLES[channelMode].field].slice(4, 252))
    );

    const drawChannel = (arr: number[], stroke: string, fill: string, lineWidth = 1) => {
      ctx.beginPath();
      ctx.moveTo(0, h);
      for (let i = 0; i < 256; i++) {
        const x = (i / 255) * w;
        const norm = Math.min(1, arr[i] / maxVal);
        const y = h - norm * (h - 8);
        ctx.lineTo(x, y);
      }
      ctx.lineTo(w, h);
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
      if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = lineWidth;
        ctx.stroke();
      }
    };

    if (channelMode === "rgb") {
      drawChannel(activeSet.luma, "", "rgba(226, 232, 240, 0.08)", 0);
      ctx.globalCompositeOperation = "screen";
      drawChannel(activeSet.r, "rgba(239, 68, 68, 0.85)", "rgba(239, 68, 68, 0.24)");
      drawChannel(activeSet.g, "rgba(34, 197, 94, 0.85)", "rgba(34, 197, 94, 0.24)");
      drawChannel(activeSet.b, "rgba(59, 130, 246, 0.85)", "rgba(59, 130, 246, 0.24)");
      ctx.globalCompositeOperation = "source-over";
    } else {
      const style = SINGLE_CHANNEL_STYLES[channelMode];
      drawChannel(activeSet[style.field], style.stroke, style.fill, 1.15);
    }

    ctx.restore();
  }, [activeSet, activeZone, canvasSize, channelMode, collapsed, draggingZone, preferOriginal]);

  const startZoneDrag = useCallback(
    (e: React.PointerEvent<HTMLElement>, zone: ToneZoneSpec) => {
      if (e.button !== 0 || !canEdit || !params) return;
      const startVal = Number(params[zone.key] ?? 0);
      dragRef.current = {
        active: true,
        pointerId: e.pointerId,
        zone,
        startX: e.clientX,
        startVal,
        latestParams: params,
        moved: false,
      };
      setDraggingZone(zone.key);
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        // Ignore if pointer capture is unavailable
      }
    },
    [canEdit, params]
  );

  const handleZonePointerMove = useCallback(
    (e: React.PointerEvent<HTMLElement>) => {
      const d = dragRef.current;
      if (d && d.active && d.pointerId === e.pointerId) {
        const dx = e.clientX - d.startX;
        if (!d.moved && Math.abs(dx) < 3) return;
        d.moved = true;

        const nextVal = quantizeZoneValue(d.zone, d.startVal + dx * d.zone.deltaPerPx);
        if (nextVal !== d.latestParams[d.zone.key]) {
          const nextParams: GradingParams = {
            ...d.latestParams,
            [d.zone.key]: nextVal,
          };
          d.latestParams = nextParams;
          onChangeParams(nextParams, { commitImmediately: false });
        }
        return;
      }

      if (e.currentTarget === canvasRef.current) {
        const rect = e.currentTarget.getBoundingClientRect();
        if (rect.width > 0) {
          const z = findZoneByRatio((e.clientX - rect.left) / rect.width);
          setHoveredZone(z.key);
        }
      }
    },
    [onChangeParams]
  );

  const handleZonePointerEnd = useCallback(
    (e: React.PointerEvent<HTMLElement>) => {
      const d = dragRef.current;
      if (!d || !d.active || d.pointerId !== e.pointerId) return;
      dragRef.current = null;
      setDraggingZone(null);
      try {
        if (e.currentTarget.hasPointerCapture(e.pointerId)) {
          e.currentTarget.releasePointerCapture(e.pointerId);
        }
      } catch {
        // Ignore
      }
      if (d.moved) {
        onChangeParams(d.latestParams, { commitImmediately: true });
      }
    },
    [onChangeParams]
  );

  const resetSingleZone = useCallback(
    (zone: ToneZoneSpec) => {
      if (!canEdit || !params) return;
      if (Math.abs(Number(params[zone.key] ?? 0)) < 1e-4) return;
      onChangeParams({ ...params, [zone.key]: 0 }, { commitImmediately: true });
    },
    [canEdit, onChangeParams, params]
  );

  const hasAnyToneOffset = Boolean(
    params && TONE_ZONES.some((z) => Math.abs(Number(params[z.key] ?? 0)) > 1e-4)
  );

  const resetAllToneZones = useCallback(() => {
    if (!canEdit || !params || !hasAnyToneOffset) return;
    onChangeParams(
      {
        ...params,
        blacks: 0,
        shadows: 0,
        exposure: 0,
        highlights: 0,
        whites: 0,
      },
      { commitImmediately: true }
    );
  }, [canEdit, hasAnyToneOffset, onChangeParams, params]);

  const titleText = preferOriginal ? "原图直方图 (只读)" : "影调直方图 (PS 交互)";
  const activeValueText =
    activeZone && params ? activeZone.format(Number(params[activeZone.key] ?? 0)) : null;

  return (
    <div className={`hist-card ${variant === "floating" ? "histogram-widget" : "hist-inspector"}`}>
      <div className="hist-header">
        <div className="hist-title-wrap">
          <span>{titleText}</span>
          {activeZone && activeValueText && (
            <span className="hist-live-pill">
              {activeZone.label} {activeValueText}
            </span>
          )}
        </div>
        <div className="hist-header-actions">
          {!collapsed && !preferOriginal && canEdit && (
            <button
              type="button"
              className="hist-mini-btn"
              disabled={!hasAnyToneOffset}
              onClick={resetAllToneZones}
              title="将黑/阴影/曝光/高光/白五个直方图分区统一归零"
            >
              归零
            </button>
          )}
          {variant === "floating" && (
            <button
              type="button"
              className="hist-mini-btn"
              onClick={() => setCollapsed((v) => !v)}
              title={collapsed ? "展开直方图调色" : "收起直方图"}
            >
              {collapsed ? "展开" : "收起"}
            </button>
          )}
        </div>
      </div>

      {!collapsed && (
        <>
          <div className="hist-channel-row" role="tablist" aria-label="直方图色彩通道">
            {CHANNEL_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                className={`hist-ch-btn ${channelMode === opt.key ? "active" : ""}`}
                onClick={() => setChannelMode(opt.key)}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div
            ref={wrapRef}
            className="hist-canvas-wrap"
            style={{ height: variant === "floating" ? "76px" : "74px" }}
          >
            <canvas
              ref={canvasRef}
              className={`hist-canvas ${canEdit ? "editable" : ""}`}
              onPointerDown={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                if (rect.width <= 0) return;
                const z = findZoneByRatio((e.clientX - rect.left) / rect.width);
                setHoveredZone(z.key);
                startZoneDrag(e, z);
              }}
              onPointerMove={handleZonePointerMove}
              onPointerUp={handleZonePointerEnd}
              onPointerCancel={handleZonePointerEnd}
              onPointerLeave={() => {
                if (!dragRef.current?.active) setHoveredZone(null);
              }}
              onDoubleClick={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                if (rect.width <= 0) return;
                const z = findZoneByRatio((e.clientX - rect.left) / rect.width);
                resetSingleZone(z);
              }}
            />

            <span
              className={`hist-clip-tri left ${shadowClipWarn ? "warn" : ""}`}
              title={
                shadowClipWarn
                  ? `阴影暗部溢出 ${shadowClipNum.toFixed(1)}%，向右拖黑色/阴影区可提亮`
                  : `阴影溢出 ${shadowClipNum.toFixed(1)}%`
              }
            >
              ▲
            </span>
            <span
              className={`hist-clip-tri right ${hiClipWarn ? "warn" : ""}`}
              title={
                hiClipWarn
                  ? `高光亮部溢出 ${hiClipNum.toFixed(1)}%，向左拖高光/白色区可找回细节`
                  : `高光溢出 ${hiClipNum.toFixed(1)}%`
              }
            >
              ▲
            </span>
          </div>

          {/* PS / ACR 五区直方图快捷拖拽带（鼠标指针小白也能直接按名称拖） */}
          <div className="hist-zone-strip">
            {TONE_ZONES.map((z) => {
              const val = Number(params?.[z.key] ?? 0);
              const changed = Math.abs(val) > 1e-4;
              const isActive = activeZoneKey === z.key;
              return (
                <button
                  key={z.key}
                  type="button"
                  className={`hist-zone-chip ${isActive ? "active" : ""} ${changed ? "changed" : ""} ${canEdit ? "editable" : ""}`}
                  style={{ flex: `${Math.round((z.endRatio - z.startRatio) * 100)} 0 0%` }}
                  disabled={!canEdit}
                  title={
                    canEdit
                      ? `${z.label} (${z.format(val)})：按住左右拖动即可调整，双击归零`
                      : disabledReason || "当前只读预览中"
                  }
                  onPointerEnter={() => setHoveredZone(z.key)}
                  onPointerLeave={() => {
                    if (!dragRef.current?.active) setHoveredZone(null);
                  }}
                  onPointerDown={(e) => startZoneDrag(e, z)}
                  onPointerMove={handleZonePointerMove}
                  onPointerUp={handleZonePointerEnd}
                  onPointerCancel={handleZonePointerEnd}
                  onDoubleClick={() => resetSingleZone(z)}
                >
                  <span>{z.shortLabel}</span>
                </button>
              );
            })}
          </div>

          <div className="hist-footer">
            {activeZone && canEdit ? (
              <span className="hist-tip-active">
                <strong>{activeZone.label}</strong> {activeZone.hint}（双击归零）
              </span>
            ) : disabled && disabledReason ? (
              <span className="hist-tip-muted">{disabledReason}</span>
            ) : (
              <div className="hist-clip-stats">
                <span className={shadowClipWarn ? "warn-blue" : ""}>
                  阴影 {shadowClipNum.toFixed(1)}%
                </span>
                <span className="hist-tip-muted">拖山峰调明暗 · 双击归零</span>
                <span className={hiClipWarn ? "warn-red" : ""}>
                  高光 {hiClipNum.toFixed(1)}%
                </span>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};
