import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, getApiBase, getConfiguredServerUrl, getPhotoFileUrl } from "../services/api";
import type {
  AuthUser,
  CategoryRule,
  CullStatus,
  GalleryCardItem,
  HealthResponse,
  SidebarStats,
} from "../types/pixelflow";
import type { NavScope } from "./Sidebar";

type MobileTab = "photos" | "upload";
type QueueItemStatus = "queued" | "uploading" | "ingested" | "duplicate" | "error";

interface UploadQueueItem {
  id: string;
  file: File;
  previewUrl: string;
  sizeLabel: string;
  status: QueueItemStatus;
  category?: string;
  error?: string;
}

interface MobileAppViewProps {
  authUser?: AuthUser | null;
  health: HealthResponse | null;
  stats: SidebarStats | null;
  categories: CategoryRule[];
  pendingFolderName: string;
  cards: GalleryCardItem[];
  activeScope: NavScope;
  searchQuery: string;
  connectionError: boolean;
  onSearchChange: (q: string) => void;
  onSelectScope: (scope: NavScope) => void;
  onUpdateCullStatus?: (photoId: string, status: CullStatus) => void;
  onOpenServerConfig: () => void;
  onRefreshLibrary: () => Promise<void>;
  onLogout?: () => void;
}

const SLIDE_GAP_PX = 20;
const SWIPE_TRANSITION = "transform 280ms cubic-bezier(0.22, 1, 0.36, 1)";

const getFilename = (relPath: string): string => {
  const pos = relPath.lastIndexOf("/");
  return pos >= 0 ? relPath.slice(pos + 1) : relPath;
};

const getCardImageUrl = (card: GalleryCardItem, preferOriginal: boolean): string =>
  preferOriginal || !card.render
    ? getPhotoFileUrl(card.photo.id, "original_preview", card.photo.id)
    : getPhotoFileUrl(
        card.photo.id,
        "render",
        card.updatedAt,
        card.engine ?? undefined
      );

const QUICK_SEARCH_CHIPS = ["日落", "宠物", "街拍", "美食"];

const formatBytes = (bytes: number): string => {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const formatMonthLabel = (ym: string): string => {
  const m = /^(\d{4})-(\d{2})$/.exec(ym);
  return m ? `${m[1]}年${parseInt(m[2], 10)}月` : ym;
};

/* Crisp 1.75px stroke vector icons (no emojis) */
const IconPhotos: React.FC = () => (
  <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="4" width="18" height="16" rx="3" />
    <circle cx="8.5" cy="9.5" r="1.5" />
    <path d="m21 15-4.5-4.5a1.5 1.5 0 0 0-2.1 0L7 18" />
  </svg>
);

const IconUploadCloud: React.FC<{ size?: number }> = ({ size = 21 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 16V7" />
    <path d="m8.5 10.5 3.5-3.5 3.5 3.5" />
    <path d="M20 16.5A4.2 4.2 0 0 0 17.5 9a6 6 0 0 0-11.6 1.5A3.8 3.8 0 0 0 6.5 18H9" />
  </svg>
);

const IconSearch: React.FC<{ size?: number }> = ({ size = 18 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-3.5-3.5" />
  </svg>
);

const IconLinkHost: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="4" width="18" height="12" rx="2" />
    <path d="M8 20h8M12 16v4" />
  </svg>
);

const IconBack: React.FC = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="m15 18-6-6 6-6" />
  </svg>
);

const IconDownload: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 3v12" />
    <path d="m7 11 5 5 5-5" />
    <path d="M5 20h14" />
  </svg>
);

const IconInfo: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 16v-4" />
    <circle cx="12" cy="8" r="0.6" fill="currentColor" />
  </svg>
);

const IconChevronRight: React.FC = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="m9 18 6-6-6-6" />
  </svg>
);

const IconChevronLeft: React.FC = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="m15 18-6-6 6-6" />
  </svg>
);

const IconLogout: React.FC = () => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
    <polyline points="16 17 21 12 16 7" />
    <line x1="21" y1="12" x2="9" y2="12" />
  </svg>
);

interface MobilePhotoViewerProps {
  cards: GalleryCardItem[];
  activeIndex: number;
  onIndexChange: (nextIdx: number) => void;
  onClose: () => void;
}

const MobilePhotoViewer: React.FC<MobilePhotoViewerProps> = ({
  cards,
  activeIndex,
  onIndexChange,
  onClose,
}) => {
  const [showOriginalInBox, setShowOriginalInBox] = useState(false);
  const [showExifSheet, setShowExifSheet] = useState(false);
  const [pendingIdx, setPendingIdx] = useState<number | null>(null);

  const stageRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const activeIndexRef = useRef(activeIndex);
  activeIndexRef.current = activeIndex;
  const dragOffsetRef = useRef(0);
  const animStateRef = useRef<{
    animating: boolean;
    targetIdx: number | null;
    timerId: number | null;
  }>({ animating: false, targetIdx: null, timerId: null });
  const gestureRef = useRef<{
    active: boolean;
    pointerId: number | null;
    startX: number;
    startY: number;
    lastX: number;
    axisLocked: "x" | "y" | null;
    captured: boolean;
    samples: Array<{ x: number; t: number }>;
  }>({
    active: false,
    pointerId: null,
    startX: 0,
    startY: 0,
    lastX: 0,
    axisLocked: null,
    captured: false,
    samples: [],
  });

  const getStageWidth = useCallback(
    () =>
      stageRef.current?.clientWidth ||
      (typeof window !== "undefined" ? window.innerWidth : 390),
    []
  );

  const resetTrackPosition = useCallback(() => {
    dragOffsetRef.current = 0;
    if (trackRef.current) {
      trackRef.current.style.transition = "none";
      trackRef.current.style.transform = "translate3d(0px, 0, 0)";
    }
  }, []);

  // Synchronously snap the virtual track back to 0 right as React shifts slide offsets
  useLayoutEffect(() => {
    setPendingIdx(null);
    resetTrackPosition();
  }, [activeIndex, resetTrackPosition]);

  useEffect(() => {
    return () => {
      if (animStateRef.current.timerId !== null) {
        window.clearTimeout(animStateRef.current.timerId);
      }
    };
  }, []);

  const commitAnimation = useCallback(() => {
    const anim = animStateRef.current;
    if (!anim.animating && anim.timerId === null) return;
    if (anim.timerId !== null) {
      window.clearTimeout(anim.timerId);
      anim.timerId = null;
    }
    const targetIdx = anim.targetIdx;
    anim.animating = false;
    anim.targetIdx = null;
    setPendingIdx(null);

    if (targetIdx !== null && targetIdx !== activeIndexRef.current) {
      dragOffsetRef.current = 0;
      setShowOriginalInBox(false);
      onIndexChange(targetIdx);
      return;
    }

    resetTrackPosition();
  }, [onIndexChange, resetTrackPosition]);

  const animateToStep = useCallback(
    (step: -1 | 0 | 1) => {
      const track = trackRef.current;
      const curIdx = activeIndexRef.current;
      const nextIdx = Math.max(0, Math.min(cards.length - 1, curIdx + step));
      const didMoveSlide = nextIdx !== curIdx;
      const travel = getStageWidth() + SLIDE_GAP_PX;
      const targetPx = didMoveSlide ? (step > 0 ? -travel : travel) : 0;

      if (!track || Math.abs(targetPx - dragOffsetRef.current) < 0.5) {
        if (animStateRef.current.timerId !== null) {
          window.clearTimeout(animStateRef.current.timerId);
        }
        animStateRef.current = { animating: false, targetIdx: null, timerId: null };
        setPendingIdx(null);
        resetTrackPosition();
        if (didMoveSlide) {
          setShowOriginalInBox(false);
          onIndexChange(nextIdx);
        }
        return;
      }

      if (animStateRef.current.timerId !== null) {
        window.clearTimeout(animStateRef.current.timerId);
      }
      animStateRef.current.animating = true;
      animStateRef.current.targetIdx = nextIdx;
      setPendingIdx(didMoveSlide ? nextIdx : null);

      // Commit the start frame before applying transition so programmatic steps always animate
      void track.offsetWidth;
      dragOffsetRef.current = targetPx;
      track.style.transition = SWIPE_TRANSITION;
      track.style.transform = `translate3d(${targetPx}px, 0, 0)`;

      animStateRef.current.timerId = window.setTimeout(() => {
        commitAnimation();
      }, 320);
    },
    [cards.length, commitAnimation, getStageWidth, onIndexChange, resetTrackPosition]
  );

  const handleStepButton = useCallback(
    (delta: -1 | 1) => {
      if (animStateRef.current.animating) {
        commitAnimation();
        window.requestAnimationFrame(() => animateToStep(delta));
        return;
      }
      animateToStep(delta);
    },
    [animateToStep, commitAnimation]
  );

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if ((e.target as HTMLElement).closest("button")) return;
    if (gestureRef.current.active) return;

    if (animStateRef.current.animating) {
      commitAnimation();
    }

    const now = performance.now();
    gestureRef.current = {
      active: true,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      lastX: e.clientX,
      axisLocked: null,
      captured: false,
      samples: [{ x: e.clientX, t: now }],
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const g = gestureRef.current;
    if (!g.active || g.pointerId !== e.pointerId) return;

    const rawDx = e.clientX - g.startX;
    const rawDy = e.clientY - g.startY;
    g.lastX = e.clientX;

    if (g.axisLocked === null) {
      if (Math.abs(rawDx) < 6 && Math.abs(rawDy) < 6) return;
      if (Math.abs(rawDy) > Math.abs(rawDx) * 1.15) {
        g.axisLocked = "y";
        return;
      }
      g.axisLocked = "x";
      if (!g.captured) {
        g.captured = true;
        try {
          e.currentTarget.setPointerCapture(e.pointerId);
        } catch {
          // Ignore browsers without pointer capture
        }
      }
    }

    if (g.axisLocked !== "x") return;

    const now = performance.now();
    g.samples.push({ x: e.clientX, t: now });
    while (g.samples.length > 6 || (g.samples.length > 2 && now - g.samples[0].t > 120)) {
      g.samples.shift();
    }

    const curIdx = activeIndexRef.current;
    const atStartEdge = curIdx <= 0 && rawDx > 0;
    const atEndEdge = curIdx >= cards.length - 1 && rawDx < 0;
    const dampedDx = atStartEdge || atEndEdge ? rawDx * 0.28 : rawDx;

    dragOffsetRef.current = dampedDx;
    if (trackRef.current) {
      trackRef.current.style.transition = "none";
      trackRef.current.style.transform = `translate3d(${dampedDx}px, 0, 0)`;
    }
  };

  const handlePointerEnd = (e: React.PointerEvent<HTMLDivElement>, cancelled = false) => {
    const g = gestureRef.current;
    if (!g.active || g.pointerId !== e.pointerId) return;
    g.active = false;
    if (g.captured) {
      try {
        if (e.currentTarget.hasPointerCapture(e.pointerId)) {
          e.currentTarget.releasePointerCapture(e.pointerId);
        }
      } catch {
        // Ignore
      }
    }

    if (g.axisLocked !== "x") return;

    const endX = cancelled ? g.lastX : e.clientX;
    const rawDx = endX - g.startX;
    const now = performance.now();
    const refSample = g.samples.find((s) => now - s.t <= 120) || g.samples[0];
    const dt = refSample ? Math.max(8, now - refSample.t) : 1000;
    const vx = refSample ? (endX - refSample.x) / dt : 0;

    const distThreshold = getStageWidth() * 0.2;
    const curIdx = activeIndexRef.current;

    let step: -1 | 0 | 1 = 0;
    if (!cancelled) {
      if ((rawDx > distThreshold || (vx > 0.32 && rawDx > 22)) && curIdx > 0) {
        step = -1;
      } else if ((rawDx < -distThreshold || (vx < -0.32 && rawDx < -22)) && curIdx < cards.length - 1) {
        step = 1;
      }
    }

    animateToStep(step);
  };

  const slides = useMemo(() => {
    const out: Array<{ offset: -1 | 0 | 1; card: GalleryCardItem }> = [];
    ([-1, 0, 1] as const).forEach((offset) => {
      const idx = activeIndex + offset;
      if (idx >= 0 && idx < cards.length) {
        out.push({ offset, card: cards[idx] });
      }
    });
    return out;
  }, [activeIndex, cards]);

  const displayIdx = pendingIdx ?? activeIndex;
  const displayCard = cards[displayIdx] ?? cards[activeIndex];
  if (!displayCard) return null;

  return (
    <div className="mob-viewer">
      <div className="mob-viewer-top">
        <button className="mob-viewer-icon-btn" onClick={onClose} aria-label="返回">
          <IconBack />
        </button>
        <div className="mob-viewer-title">
          <div>{displayCard.photo.exif_taken_at.slice(0, 10)}</div>
          <div className="mob-viewer-sub">{displayCard.photo.category}</div>
        </div>
        <div className="mob-viewer-right">
          {displayCard.render && (
            <button
              className={`mob-viewer-pill ${showOriginalInBox ? "active" : ""}`}
              onClick={() => setShowOriginalInBox((v) => !v)}
            >
              {showOriginalInBox ? "原图" : "成片"}
            </button>
          )}
          <a
            className="mob-viewer-icon-btn"
            href={getPhotoFileUrl(
              displayCard.photo.id,
              displayCard.render && !showOriginalInBox ? "render" : "original",
              displayCard.updatedAt,
              displayCard.engine ?? undefined
            )}
            download={getFilename(displayCard.photo.original_path)}
            aria-label="保存到手机"
            title="保存到手机"
          >
            <IconDownload />
          </a>
          <button
            className={`mob-viewer-icon-btn ${showExifSheet ? "active" : ""}`}
            onClick={() => setShowExifSheet((v) => !v)}
            aria-label="照片信息"
          >
            <IconInfo />
          </button>
        </div>
      </div>

      <div
        ref={stageRef}
        className="mob-viewer-stage"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={(e) => handlePointerEnd(e, false)}
        onPointerCancel={(e) => handlePointerEnd(e, true)}
      >
        <button
          className="mob-viewer-arrow left"
          disabled={displayIdx <= 0}
          onClick={() => handleStepButton(-1)}
          aria-label="上一张"
        >
          <IconChevronLeft />
        </button>

        <div
          ref={trackRef}
          className="mob-viewer-track"
          onTransitionEnd={(e) => {
            if (e.target === trackRef.current && e.propertyName === "transform") {
              commitAnimation();
            }
          }}
        >
          {slides.map(({ offset, card }) => (
            <div
              key={card.photo.id}
              className="mob-viewer-slide"
              style={{
                transform: `translate3d(calc(${offset * 100}% + ${offset * SLIDE_GAP_PX}px), 0, 0)`,
              }}
            >
              <img
                className="mob-viewer-img"
                src={getCardImageUrl(card, offset === 0 && showOriginalInBox)}
                alt={card.photo.original_path}
                draggable={false}
              />
            </div>
          ))}
        </div>

        <button
          className="mob-viewer-arrow right"
          disabled={displayIdx >= cards.length - 1}
          onClick={() => handleStepButton(1)}
          aria-label="下一张"
        >
          <IconChevronRight />
        </button>
      </div>

      {showExifSheet && (
        <div className="mob-viewer-info">
          <div className="mob-viewer-info-name">{getFilename(displayCard.photo.original_path)}</div>
          <div className="mob-viewer-info-grid">
            <div>
              <span>设备</span>
              <strong>
                {[displayCard.photo.camera_info?.make, displayCard.photo.camera_info?.model]
                  .filter(Boolean)
                  .join(" ") || "未知"}
              </strong>
            </div>
            <div>
              <span>参数</span>
              <strong>
                {[
                  displayCard.photo.camera_info?.focal_length_35mm || displayCard.photo.camera_info?.focal_length,
                  displayCard.photo.camera_info?.aperture,
                  displayCard.photo.camera_info?.shutter_speed,
                  displayCard.photo.camera_info?.iso ? `ISO ${displayCard.photo.camera_info.iso}` : null,
                ]
                  .filter(Boolean)
                  .join(" · ") || `${displayCard.photo.width}×${displayCard.photo.height}`}
              </strong>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export const MobileAppView: React.FC<MobileAppViewProps> = ({
  authUser = null,
  health,
  stats,
  categories,
  pendingFolderName,
  cards,
  activeScope,
  searchQuery,
  connectionError,
  onSearchChange,
  onSelectScope,
  onUpdateCullStatus,
  onOpenServerConfig,
  onRefreshLibrary,
  onLogout,
}) => {
  const [tab, setTab] = useState<MobileTab>("photos");
  const [searchOpen, setSearchOpen] = useState(Boolean(searchQuery));
  const [lightboxIdx, setLightboxIdx] = useState<number | null>(null);

  const [queue, setQueue] = useState<UploadQueueItem[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const queueRef = useRef<UploadQueueItem[]>([]);
  queueRef.current = queue;

  useEffect(() => {
    return () => {
      for (const item of queueRef.current) {
        URL.revokeObjectURL(item.previewUrl);
      }
    };
  }, []);

  useEffect(() => {
    if (lightboxIdx === null) return;
    if (cards.length === 0) {
      setLightboxIdx(null);
    } else if (lightboxIdx >= cards.length) {
      setLightboxIdx(cards.length - 1);
    }
  }, [lightboxIdx, cards.length]);

  const isConnected = Boolean(health && !connectionError);
  const serverLabel = getConfiguredServerUrl() || getApiBase() || "本机直连";

  // 按拍摄年月自然分组（保持原生相册浏览节奏）
  const monthGroups = useMemo(() => {
    const groups: Array<{ ym: string; label: string; items: Array<{ card: GalleryCardItem; globalIdx: number }> }> = [];
    const byYm = new Map<string, number>();

    cards.forEach((card, idx) => {
      const ym = card.photo.year_month || card.photo.exif_taken_at.slice(0, 7) || "其他";
      let gIdx = byYm.get(ym);
      if (gIdx === undefined) {
        gIdx = groups.length;
        byYm.set(ym, gIdx);
        groups.push({ ym, label: formatMonthLabel(ym), items: [] });
      }
      groups[gIdx].items.push({ card, globalIdx: idx });
    });

    return groups;
  }, [cards]);

  const processUploadQueue = async (itemsToRun: UploadQueueItem[]) => {
    if (!itemsToRun.length) return;
    setIsUploading(true);

    for (const target of itemsToRun) {
      setQueue((prev) =>
        prev.map((q) => (q.id === target.id ? { ...q, status: "uploading", error: undefined } : q))
      );
      try {
        const res = await api.uploadPhoto(target.file);
        const st: QueueItemStatus = res.status === "duplicate" ? "duplicate" : "ingested";
        setQueue((prev) =>
          prev.map((q) =>
            q.id === target.id ? { ...q, status: st, category: res.photo?.category } : q
          )
        );
      } catch (err) {
        setQueue((prev) =>
          prev.map((q) =>
            q.id === target.id ? { ...q, status: "error", error: String(err) } : q
          )
        );
      }
    }

    setIsUploading(false);
    await onRefreshLibrary().catch(() => {});
  };

  const handlePickFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const newItems: UploadQueueItem[] = Array.from(files).map((file, i) => ({
      id: `${Date.now()}-${i}-${file.name}`,
      file,
      previewUrl: URL.createObjectURL(file),
      sizeLabel: formatBytes(file.size),
      status: "queued",
    }));
    setQueue((prev) => [...newItems, ...prev]);
    void processUploadQueue(newItems);
  };

  const retryFailedItems = () => {
    const failedItems = queue.filter((q) => q.status === "error" || q.status === "queued");
    if (failedItems.length) {
      void processUploadQueue(failedItems);
    }
  };

  const clearCompletedOrAll = () => {
    setQueue((prev) => {
      const keep = isUploading ? prev.filter((q) => q.status === "uploading" || q.status === "queued") : [];
      const keepIds = new Set(keep.map((k) => k.id));
      for (const item of prev) {
        if (!keepIds.has(item.id)) URL.revokeObjectURL(item.previewUrl);
      }
      return keep;
    });
  };

  const openLightbox = (idx: number) => {
    setLightboxIdx(idx);
  };

  const visibleCats = categories.filter((c) => !c.hide_from_timeline);
  const doneCount = queue.filter((q) => q.status === "ingested" || q.status === "duplicate").length;
  const failedCount = queue.filter((q) => q.status === "error").length;
  const activeLightboxCard = lightboxIdx !== null ? cards[lightboxIdx] || null : null;

  return (
    <div className="mob-light-app">
      {activeLightboxCard && onUpdateCullStatus && (
        <div className="mob-viewer-cull-bar" role="group" aria-label="手机快速选片">
          <button
            type="button"
            className={`mob-cull-btn pick ${activeLightboxCard.photo.cull_status === "pick" ? "active" : ""}`}
            onClick={() =>
              onUpdateCullStatus(
                activeLightboxCard.photo.id,
                activeLightboxCard.photo.cull_status === "pick" ? "unreviewed" : "pick"
              )
            }
          >
            {activeLightboxCard.photo.cull_status === "pick" ? "✓ 已精选" : "✓ 精选"}
          </button>
          <button
            type="button"
            className={`mob-cull-btn reject ${activeLightboxCard.photo.cull_status === "reject" ? "active" : ""}`}
            onClick={() =>
              onUpdateCullStatus(
                activeLightboxCard.photo.id,
                activeLightboxCard.photo.cull_status === "reject" ? "unreviewed" : "reject"
              )
            }
          >
            {activeLightboxCard.photo.cull_status === "reject" ? "✕ 已淘汰" : "✕ 淘汰"}
          </button>
        </div>
      )}

      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept="image/*,.heic,.heif,.arw,.cr2,.cr3,.nef,.raf,.dng"
        style={{ display: "none" }}
        onChange={(e) => {
          handlePickFiles(e.target.files);
          e.target.value = "";
        }}
      />

      {/* Minimal Top Bar */}
      <header className="mob-nav-header">
        <div className="mob-nav-title-group">
          <h1 className="mob-nav-title">{tab === "photos" ? "照片" : "传电脑"}</h1>
          {tab === "photos" && (
            <span className="mob-nav-count">{cards.length} 张</span>
          )}
        </div>

        <div className="mob-nav-actions">
          {tab === "photos" && (
            <button
              className={`mob-icon-circle ${searchOpen || searchQuery ? "active" : ""}`}
              onClick={() => {
                if (searchOpen && searchQuery) onSearchChange("");
                setSearchOpen((v) => !v);
              }}
              aria-label="搜索照片"
              title="搜索照片"
            >
              <IconSearch />
            </button>
          )}
          <button
            className="mob-icon-circle"
            onClick={onOpenServerConfig}
            aria-label="连接电脑设置"
            title={isConnected ? "已连接电脑" : "点击连接电脑"}
          >
            <IconLinkHost />
            <span className={`mob-status-dot ${isConnected ? "ok" : "off"}`} />
          </button>
          {onLogout && (
            <button
              type="button"
              className="mob-icon-circle mob-nav-logout-btn"
              onClick={onLogout}
              aria-label="退出登录"
              title={
                authUser?.via_device_session
                  ? `断开当前配对 (${authUser.display_name})`
                  : "退出当前账号"
              }
            >
              <IconLogout />
            </button>
          )}
        </div>
      </header>

      {/* Scrollable Body */}
      <main className={`mob-light-main ${tab === "upload" ? "grouped" : ""}`}>
        {tab === "photos" ? (
          <>
            {(searchOpen || searchQuery) && (
              <div className="mob-search-drawer">
                <div className="mob-capsule-input">
                  <IconSearch size={15} />
                  <input
                    type="text"
                    value={searchQuery}
                    placeholder="搜索画面内容（如：日落、宠物）"
                    onChange={(e) => onSearchChange(e.target.value)}
                    autoFocus
                  />
                  {searchQuery && (
                    <button className="mob-clear-btn" onClick={() => onSearchChange("")}>
                      清除
                    </button>
                  )}
                </div>
                {!searchQuery && (
                  <div className="mob-suggest-row">
                    {QUICK_SEARCH_CHIPS.map((q) => (
                      <button key={q} className="mob-suggest-chip" onClick={() => onSearchChange(q)}>
                        {q}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Clean Text Filter Pills */}
            <div className="mob-pill-bar" role="tablist" aria-label="相册分类筛选">
              <button
                className={`mob-pill ${activeScope === "all_main" ? "active" : ""}`}
                onClick={() => onSelectScope("all_main")}
              >
                全部
              </button>
              {visibleCats.map((cat) => (
                <button
                  key={cat.name}
                  className={`mob-pill ${activeScope === cat.name ? "active" : ""}`}
                  onClick={() => onSelectScope(cat.name)}
                >
                  {cat.name}
                </button>
              ))}
              {(stats?.categories?.[pendingFolderName] ?? 0) > 0 && (
                <button
                  className={`mob-pill ${activeScope === pendingFolderName ? "active" : ""}`}
                  onClick={() => onSelectScope(pendingFolderName)}
                >
                  {pendingFolderName}
                </button>
              )}
              {(stats?.hidden_screenshots ?? 0) > 0 && (
                <button
                  className={`mob-pill ${activeScope === "截图与文档" ? "active" : ""}`}
                  onClick={() => onSelectScope("截图与文档")}
                >
                  截图
                </button>
              )}
            </div>

            {cards.length === 0 ? (
              <div className="mob-light-empty">
                <div className="mob-empty-icon">
                  <IconPhotos />
                </div>
                <div className="mob-empty-title">
                  {isConnected ? "暂无可预览照片" : "未连接到电脑图库"}
                </div>
                <div className="mob-empty-sub">
                  {isConnected
                    ? "你可以切换上方分类，或到「传电脑」上传手机里的照片。"
                    : "电脑与手机连同一 Wi-Fi 后，点击右上角图标填写电脑地址。"}
                </div>
                {!isConnected ? (
                  <button className="mob-primary-btn" onClick={onOpenServerConfig}>
                    设置电脑连接
                  </button>
                ) : (
                  <button className="mob-secondary-btn" onClick={() => setTab("upload")}>
                    去传照片给电脑
                  </button>
                )}
              </div>
            ) : (
              <div className="mob-timeline-feed">
                {monthGroups.map((group) => (
                  <section key={group.ym} className="mob-month-block">
                    <div className="mob-month-header">
                      <span>{group.label}</span>
                      <span className="mob-month-meta">{group.items.length} 张</span>
                    </div>
                    <div className="mob-clean-grid">
                      {group.items.map(({ card, globalIdx }) => {
                        const url = card.render
                          ? getPhotoFileUrl(card.photo.id, "render", card.updatedAt, card.engine ?? undefined)
                          : getPhotoFileUrl(card.photo.id, "thumb", card.photo.updated_at);
                        return (
                          <button
                            key={card.key}
                            className="mob-clean-tile"
                            onClick={() => openLightbox(globalIdx)}
                            aria-label={getFilename(card.photo.original_path)}
                          >
                            <img src={url} alt={card.photo.original_path} loading="lazy" />
                          </button>
                        );
                      })}
                    </div>
                  </section>
                ))}
              </div>
            )}
          </>
        ) : (
          /* Tab 2: Upload Queue to PC */
          <div className="mob-upload-page">
            <section className="mob-card mob-upload-card">
              <div className="mob-upload-badge">
                <IconUploadCloud size={26} />
              </div>
              <h2 className="mob-upload-heading">选择手机照片回传</h2>
              <p className="mob-upload-sub">
                直传电脑图库自动分类备份，不压缩、不覆写原图
              </p>
              <button
                className="mob-primary-btn full"
                disabled={!isConnected}
                onClick={() => fileInputRef.current?.click()}
              >
                {isUploading
                  ? `正在上传 (${doneCount}/${queue.length})...`
                  : queue.length > 0
                    ? "继续添加照片"
                    : "从手机相册选图"}
              </button>
              {!isConnected && (
                <button className="mob-link-btn" onClick={onOpenServerConfig}>
                  当前未连接电脑，点击填写局域网地址
                </button>
              )}
            </section>

            {queue.length > 0 && (
              <section className="mob-card mob-queue-card">
                <div className="mob-queue-head">
                  <span>
                    传输队列 · {doneCount}/{queue.length}
                  </span>
                  <div className="mob-queue-actions">
                    {failedCount > 0 && !isUploading && (
                      <button className="mob-text-action blue" onClick={retryFailedItems}>
                        重试失败
                      </button>
                    )}
                    {!isUploading && (
                      <button className="mob-text-action" onClick={clearCompletedOrAll}>
                        清空
                      </button>
                    )}
                  </div>
                </div>

                <div className="mob-queue-progress">
                  <div
                    className="mob-queue-progress-bar"
                    style={{ width: `${Math.round((doneCount / Math.max(1, queue.length)) * 100)}%` }}
                  />
                </div>

                <div className="mob-queue-list">
                  {queue.map((item) => (
                    <div key={item.id} className="mob-queue-row">
                      <img className="mob-queue-thumb" src={item.previewUrl} alt={item.file.name} />
                      <div className="mob-queue-info">
                        <div className="mob-queue-name">{item.file.name}</div>
                        <div className="mob-queue-meta">{item.sizeLabel}</div>
                      </div>
                      <span className={`mob-queue-state ${item.status}`}>
                        {item.status === "queued"
                          ? "等待"
                          : item.status === "uploading"
                            ? "传输中"
                            : item.status === "ingested"
                              ? item.category || "已完成"
                              : item.status === "duplicate"
                                ? "已存在"
                                : "失败"}
                      </span>
                    </div>
                  ))}
                </div>
              </section>
            )}

            <section className="mob-card mob-settings-card">
              <div className="mob-setting-row">
                <span className="mob-setting-label">电脑端状态</span>
                <span className={`mob-setting-val ${isConnected ? "ok" : "off"}`}>
                  {isConnected ? "已连接" : "未连接"}
                </span>
              </div>
              <div className="mob-setting-row">
                <span className="mob-setting-label">连接地址</span>
                <span className="mob-setting-val mono">{serverLabel}</span>
              </div>
              <div className="mob-setting-row">
                <span className="mob-setting-label">目标收件箱</span>
                <span className="mob-setting-val mono">Inbox_Mobile/</span>
              </div>
              <button className="mob-setting-row action" onClick={onOpenServerConfig}>
                <span>修改电脑连接地址</span>
                <IconChevronRight />
              </button>
            </section>
          </div>
        )}
      </main>

      {/* Clean Pure 2-Tab Frosted Bottom Bar */}
      <nav className="mob-bottom-tabs" aria-label="手机端主导航">
        <button
          className={`mob-bottom-tab ${tab === "photos" ? "active" : ""}`}
          onClick={() => setTab("photos")}
        >
          <IconPhotos />
          <span>相册</span>
        </button>
        <button
          className={`mob-bottom-tab ${tab === "upload" ? "active" : ""}`}
          onClick={() => setTab("upload")}
        >
          <span className="mob-tab-icon-wrap">
            <IconUploadCloud />
            {isUploading && <span className="mob-tab-dot" />}
          </span>
          <span>传电脑</span>
        </button>
      </nav>

      {/* Full-Screen Clean Photo Lightbox */}
      {lightboxIdx !== null && cards[lightboxIdx] && (
        <MobilePhotoViewer
          cards={cards}
          activeIndex={lightboxIdx}
          onIndexChange={setLightboxIdx}
          onClose={() => setLightboxIdx(null)}
        />
      )}
    </div>
  );
};
