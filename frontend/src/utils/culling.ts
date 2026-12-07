import type { FocusTarget } from "../types/pixelflow";
import type { GalleryCardItem, PhotoRecord } from "../types/pixelflow";

/**
 * 在人脸未知的场景下，用极轻量的 96×96 离屏画布计算 4×4 网格局部边缘能量，
 * 返回最清晰块的中心归一化坐标 [x, y] 作为 E 键主焦点锚点 (FR-303)。
 */
export function estimateSharpnessAnchor(img: HTMLImageElement): FocusTarget {
  try {
    if (!img.complete || img.naturalWidth <= 0 || img.naturalHeight <= 0) {
      return { x: 0.5, y: 0.45, source: "center", label: "🎯 画幅中心" };
    }
    const size = 96;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) {
      return { x: 0.5, y: 0.45, source: "center", label: "🎯 画幅中心" };
    }
    ctx.drawImage(img, 0, 0, size, size);
    const { data } = ctx.getImageData(0, 0, size, size);

    const grid = 4;
    const step = size / grid;
    let bestEnergy = -1;
    let bestRow = 1;
    let bestCol = 1;

    for (let r = 0; r < grid; r++) {
      for (let c = 0; c < grid; c++) {
        let energy = 0;
        const yStart = Math.max(1, r * step);
        const yEnd = Math.min(size - 1, (r + 1) * step);
        const xStart = Math.max(1, c * step);
        const xEnd = Math.min(size - 1, (c + 1) * step);
        for (let y = yStart; y < yEnd; y++) {
          for (let x = xStart; x < xEnd; x++) {
            const idx = (y * size + x) * 4;
            const leftIdx = idx - 4;
            const upIdx = idx - size * 4;
            const luma = data[idx] * 0.299 + data[idx + 1] * 0.587 + data[idx + 2] * 0.114;
            const lumaL = data[leftIdx] * 0.299 + data[leftIdx + 1] * 0.587 + data[leftIdx + 2] * 0.114;
            const lumaU = data[upIdx] * 0.299 + data[upIdx + 1] * 0.587 + data[upIdx + 2] * 0.114;
            energy += Math.abs(luma - lumaL) + Math.abs(luma - lumaU);
          }
        }
        if (energy > bestEnergy) {
          bestEnergy = energy;
          bestRow = r;
          bestCol = c;
        }
      }
    }

    return {
      x: Math.min(0.92, Math.max(0.08, (bestCol + 0.5) / grid)),
      y: Math.min(0.92, Math.max(0.08, (bestRow + 0.5) / grid)),
      source: "sharpness",
      label: "🎯 主焦点锁定",
    };
  } catch {
    return { x: 0.5, y: 0.45, source: "center", label: "🎯 画幅中心" };
  }
}

/**
 * 解析照片 100% 对焦核查中心坐标：
 * 1. 优先读取 YuNet `faces_json` 中的双眼中心；
 * 2. 若有人脸框但无关键点，取人脸框眼部黄金带 (y + 0.36*h)；
 * 3. 无人脸时基于图像局部锐度能量定位主焦点。
 */
export function resolveFocusTarget(photo: PhotoRecord, img?: HTMLImageElement | null): FocusTarget {
  const face = photo.faces_json?.[0];
  if (face) {
    const lm = face.landmarks_norm;
    if (Array.isArray(lm) && lm.length >= 2 && lm[0]?.length >= 2 && lm[1]?.length >= 2) {
      const fx = Math.min(0.96, Math.max(0.04, (lm[0][0] + lm[1][0]) * 0.5));
      const fy = Math.min(0.96, Math.max(0.04, (lm[0][1] + lm[1][1]) * 0.5));
      return { x: fx, y: fy, source: "eyes", label: "🎯 眼部锁定" };
    }
    const bbox = face.bbox_norm;
    if (Array.isArray(bbox) && bbox.length === 4) {
      const fx = Math.min(0.95, Math.max(0.05, bbox[0] + bbox[2] * 0.5));
      const fy = Math.min(0.95, Math.max(0.05, bbox[1] + bbox[3] * 0.36));
      return { x: fx, y: fy, source: "face", label: "🎯 人脸锁定" };
    }
  }
  if (img) {
    return estimateSharpnessAnchor(img);
  }
  return { x: 0.5, y: 0.45, source: "center", label: "🎯 画幅中心" };
}

export interface BurstGroupSummary {
  burstId: string;
  coverCard: GalleryCardItem;
  members: GalleryCardItem[];
}

export interface GalleryDisplayItem {
  kind: "single" | "burst-stack";
  card: GalleryCardItem;
  burstId: string | null;
  burstMembers: GalleryCardItem[];
  isExpandedBurstMember: boolean;
}

/** 根据 burst_group_id 聚合连拍组，封面固定为 is_burst_best 或组内最高分照片。 */
export function extractBurstGroups(cards: GalleryCardItem[]): BurstGroupSummary[] {
  const map = new Map<string, GalleryCardItem[]>();
  const orderedIds: string[] = [];

  for (const card of cards) {
    const gid = card.photo.burst_group_id;
    if (!gid) continue;
    let bucket = map.get(gid);
    if (!bucket) {
      bucket = [];
      map.set(gid, bucket);
      orderedIds.push(gid);
    }
    bucket.push(card);
  }

  const groups: BurstGroupSummary[] = [];
  for (const gid of orderedIds) {
    const members = map.get(gid) || [];
    if (members.length < 2) continue;
    const coverCard =
      members.find((m) => m.photo.is_burst_best) ||
      members.reduce((best, cur) =>
        (cur.photo.cull_score ?? 0) > (best.photo.cull_score ?? 0) ? cur : best
      );
    groups.push({ burstId: gid, coverCard, members });
  }
  return groups;
}

/** 按当前折叠策略生成画廊渲染条目列表。 */
export function buildGalleryDisplayItems(
  cards: GalleryCardItem[],
  collapseBursts: boolean,
  expandedBurstIds: Set<string>
): GalleryDisplayItem[] {
  if (!collapseBursts) {
    return cards.map((card) => ({
      kind: "single",
      card,
      burstId: card.photo.burst_group_id || null,
      burstMembers: [],
      isExpandedBurstMember: false,
    }));
  }

  const groupMap = new Map<string, BurstGroupSummary>();
  for (const g of extractBurstGroups(cards)) {
    groupMap.set(g.burstId, g);
  }

  const renderedBursts = new Set<string>();
  const items: GalleryDisplayItem[] = [];

  for (const card of cards) {
    const gid = card.photo.burst_group_id;
    const group = gid ? groupMap.get(gid) : undefined;
    if (!gid || !group) {
      items.push({
        kind: "single",
        card,
        burstId: null,
        burstMembers: [],
        isExpandedBurstMember: false,
      });
      continue;
    }

    if (expandedBurstIds.has(gid)) {
      items.push({
        kind: "single",
        card,
        burstId: gid,
        burstMembers: group.members,
        isExpandedBurstMember: true,
      });
      continue;
    }

    if (renderedBursts.has(gid)) continue;
    renderedBursts.add(gid);
    items.push({
      kind: "burst-stack",
      card: group.coverCard,
      burstId: gid,
      burstMembers: group.members,
      isExpandedBurstMember: false,
    });
  }

  return items;
}

/** 将连拍组成员排序（Best 优先、其后按评分高->低），最多返回 4 张供并排对比 (FR-302)。 */
export function pickCompareSubset(members: GalleryCardItem[], maxCount = 4): GalleryCardItem[] {
  const sorted = [...members].sort((a, b) => {
    if (Boolean(a.photo.is_burst_best) !== Boolean(b.photo.is_burst_best)) {
      return a.photo.is_burst_best ? -1 : 1;
    }
    return (b.photo.cull_score ?? 0) - (a.photo.cull_score ?? 0);
  });
  return sorted.slice(0, maxCount);
}
