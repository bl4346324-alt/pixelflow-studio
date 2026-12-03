import type { GradingParams, HistogramChannelSet } from "../types/pixelflow";

const clamp01 = (v: number): number => (v < 0 ? 0 : v > 1 ? 1 : v);

const TONE_DIFF_KEYS = [
  "exposure",
  "contrast",
  "highlights",
  "shadows",
  "whites",
  "blacks",
] as const;

export const hasToneParamDelta = (a: GradingParams, b: GradingParams): boolean =>
  TONE_DIFF_KEYS.some((k) => Math.abs((a[k] ?? 0) - (b[k] ?? 0)) > 1e-4);

/**
 * 基于当前渲染直方图 `base` 到实时草稿 `draft` 的参数差值 (Δ)，
 * 在 [0, 1] 显示域内计算增量影调映射（避免绝对基准上限提前截断导致右侧虚假尖峰）。
 */
export const evaluateDeltaToneTransfer = (
  uIn: number,
  baseline: GradingParams,
  draft: GradingParams
): number => {
  let u = clamp01(uIn);

  const dExp = (draft.exposure ?? 0) - (baseline.exposure ?? 0);
  if (Math.abs(dExp) > 1e-4) {
    const gain = Math.pow(2, dExp);
    u *= gain;
    if (gain > 1 && u > 0.85) {
      const over = u - 0.85;
      u = 0.85 + over / (1 + over * 1.4);
    }
    u = clamp01(u);
  }

  const dShadows = (draft.shadows ?? 0) - (baseline.shadows ?? 0);
  const dHighlights = (draft.highlights ?? 0) - (baseline.highlights ?? 0);
  if (Math.abs(dShadows) > 1e-4 || Math.abs(dHighlights) > 1e-4) {
    const shW = Math.pow(1 - u, 2.2);
    const hlW = Math.pow(u, 2.2);
    u = clamp01(u + (dShadows / 100) * 0.36 * shW + (dHighlights / 100) * 0.32 * hlW);
  }

  const dBlacks = (draft.blacks ?? 0) - (baseline.blacks ?? 0);
  const dWhites = (draft.whites ?? 0) - (baseline.whites ?? 0);
  if (Math.abs(dBlacks) > 1e-4 || Math.abs(dWhites) > 1e-4) {
    const blackPt = -(dBlacks / 100) * 0.08;
    const whitePt = 1 - (dWhites / 100) * 0.08;
    const invSpan = 1 / Math.max(0.2, whitePt - blackPt);
    u = clamp01((u - blackPt) * invSpan);
  }

  const dContrast = (draft.contrast ?? 0) - (baseline.contrast ?? 0);
  if (Math.abs(dContrast) > 1e-4) {
    const c = 1 + (dContrast / 50) * 0.38;
    u = clamp01((u - 0.5) * c + 0.5);
  }

  return u;
};

/** 预计算 257 个连续 bin 边界从当前成片直方图映射到 draftParams 的目标位置 [0..256]。 */
const buildDeltaEdgeMap = (baseline: GradingParams, draft: GradingParams): Float64Array => {
  const edges = new Float64Array(257);
  for (let e = 0; e <= 256; e++) {
    edges[e] = evaluateDeltaToneTransfer(e / 256, baseline, draft) * 256;
  }
  return edges;
};

const remapChannel = (src: number[], edges: Float64Array): number[] => {
  const out = new Array<number>(256).fill(0);
  for (let i = 0; i < 256; i++) {
    const count = src[i] ?? 0;
    if (count <= 0) continue;
    const a = edges[i];
    const b = edges[i + 1];
    const span = b - a;
    if (span <= 1e-4) {
      const idx = Math.min(255, Math.max(0, Math.floor(a >= 256 ? 255 : a)));
      out[idx] += count;
      continue;
    }
    const startBin = Math.min(255, Math.max(0, Math.floor(a)));
    const endBin = Math.min(255, Math.max(startBin, Math.floor(b - 1e-6)));
    for (let j = startBin; j <= endBin; j++) {
      const overlap = Math.min(b, j + 1) - Math.max(a, j);
      if (overlap > 0) {
        out[j] += count * (overlap / span);
      }
    }
  }
  return out;
};

/**
 * 将已渲染图像的直方图平滑重投影到最新的 `draftParams`，实现拖动期间零延迟实时响应。
 */
export const projectHistogramBins = (
  baseBins: HistogramChannelSet,
  baseline: GradingParams | null | undefined,
  draft: GradingParams | null | undefined
): HistogramChannelSet => {
  if (!baseline || !draft || !hasToneParamDelta(baseline, draft)) {
    return baseBins;
  }
  const edges = buildDeltaEdgeMap(baseline, draft);
  return {
    r: remapChannel(baseBins.r, edges),
    g: remapChannel(baseBins.g, edges),
    b: remapChannel(baseBins.b, edges),
    luma: remapChannel(baseBins.luma, edges),
  };
};
