import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CompareView } from "../components/CompareView";
import { GalleryView, type ViewMode } from "../components/GalleryView";
import { InspectorPanel } from "../components/InspectorPanel";
import { MobileAppView } from "../components/MobileAppView";
import {
  BatchExportModal,
  CategoryConfigModal,
  DeleteConfirmModal,
  EnvCheckModal,
  ProtocolModal,
  ServerConnectionModal,
  WorkspaceTreeModal,
} from "../components/Modals";
import { Sidebar, type NavScope } from "../components/Sidebar";
import { TopBar } from "../components/TopBar";
import {
  api,
  connectEventsWs,
  getStoredServerUrl,
  isBridgePending,
  isTauriRuntime,
  resolveServerBridge,
} from "../services/api";
import type {
  AgentMode,
  AgentPublicConfig,
  AgentStepTrace,
  AppConfig,
  EngineType,
  EnvCheckReport,
  GalleryCardItem,
  GradingParams,
  HealthResponse,
  HistogramResponse,
  PhotoRecord,
  PresetCard,
  SidebarStats,
} from "../types/pixelflow";

interface ToastItem {
  id: number;
  title: string;
  msg: string;
  type: "info" | "success" | "warn" | "error";
}

export const WorkspacePage: React.FC = () => {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [stats, setStats] = useState<SidebarStats | null>(null);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [presets, setPresets] = useState<PresetCard[]>([]);
  const [envReport, setEnvReport] = useState<EnvCheckReport | null>(null);
  const [agentConfig, setAgentConfig] = useState<AgentPublicConfig | null>(null);
  const [agentSteps, setAgentSteps] = useState<AgentStepTrace[]>([]);
  const [photos, setPhotos] = useState<PhotoRecord[]>([]);

  const [activeScope, setActiveScope] = useState<NavScope>("all_main");
  const [activeMonth, setActiveMonth] = useState<string | null>(null);
  const [engineFilter, setEngineFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchScores, setSearchScores] = useState<Record<string, number> | null>(null);
  const [searchLatencyMs, setSearchLatencyMs] = useState<number | null>(null);

  const [viewMode, setViewMode] = useState<ViewMode>("masonry");
  const [selectedCardKey, setSelectedCardKey] = useState<string | null>(null);
  const [batchMode, setBatchMode] = useState(false);
  const [batchSelectedKeys, setBatchSelectedKeys] = useState<Set<string>>(new Set());
  const [spacePeek, setSpacePeek] = useState(false);

  const [isScanning, setIsScanning] = useState(false);
  const [isGrading, setIsGrading] = useState(false);
  const [psRunning, setPsRunning] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteModalCard, setDeleteModalCard] = useState<GalleryCardItem | null>(null);
  const [renderElapsedMs, setRenderElapsedMs] = useState<number | null>(null);
  const [statusLastAction, setStatusLastAction] = useState("就绪：双击照片进入滑动对比视图");

  const [modalEnvOpen, setModalEnvOpen] = useState(false);
  const [modalCategoryOpen, setModalCategoryOpen] = useState(false);
  const [modalExportOpen, setModalExportOpen] = useState(false);
  const [modalProtocolOpen, setModalProtocolOpen] = useState(false);
  const [modalTreeOpen, setModalTreeOpen] = useState(false);
  const [modalServerOpen, setModalServerOpen] = useState(false);
  const [serverEpoch, setServerEpoch] = useState(0);
  const [bridgeReadyCount, setBridgeReadyCount] = useState(0);
  const [connectionError, setConnectionError] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.matchMedia("(max-width: 768px)").matches;
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mql = window.matchMedia("(max-width: 768px)");
    const onChange = (ev: MediaQueryListEvent) => setIsMobileViewport(ev.matches);
    setIsMobileViewport(mql.matches);
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, []);

  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const hasConnectedOnceRef = useRef(false);
  const isMobileViewportRef = useRef(isMobileViewport);
  isMobileViewportRef.current = isMobileViewport;

  useEffect(() => {
    if (isMobileViewport) {
      setToasts([]);
    }
  }, [isMobileViewport]);

  const pushToast = useCallback((title: string, msg: string, type: ToastItem["type"] = "info") => {
    if (isMobileViewportRef.current) return;
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, title, msg, type }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4200);
  }, []);

  const loadMetadata = useCallback(async () => {
    const [h, s, c, p, e, ac] = await Promise.all([
      api.getHealth(),
      api.getSidebarStats(),
      api.getConfig(),
      api.getPresets(),
      api.getEnvCheck(),
      api.getAgentConfig(),
    ]);
    setHealth(h);
    setStats(s);
    setConfig(c);
    setPresets(p.presets);
    setEnvReport(e);
    setAgentConfig(ac);
  }, []);

  const loadPhotos = useCallback(async () => {
    if (searchQuery.trim()) {
      const t0 = performance.now();
      try {
        const res = await api.searchPhotos(searchQuery.trim(), 50, activeScope === "截图与文档");
        setSearchLatencyMs(performance.now() - t0);
        const scores: Record<string, number> = {};
        const items: PhotoRecord[] = [];
        for (const hit of res.hits) {
          scores[hit.photo.id] = hit.score;
          items.push(hit.photo);
        }
        setSearchScores(scores);
        setPhotos(items);
        return;
      } catch (err) {
        pushToast("语义搜图失败", String(err), "warn");
      }
    }

    setSearchScores(null);
    setSearchLatencyMs(null);

    const queryParams: Parameters<typeof api.listPhotos>[0] = {
      engine: engineFilter,
      limit: 300,
    };
    if (activeMonth) {
      queryParams.year_month = activeMonth;
    } else if (activeScope === "截图与文档") {
      queryParams.only_hidden = true;
    } else if (activeScope !== "all_main") {
      queryParams.category = activeScope;
    }

    const res = await api.listPhotos(queryParams);
    setPhotos(res.items);
  }, [activeScope, activeMonth, engineFilter, searchQuery, pushToast]);

  useEffect(() => {
    let cancelled = false;
    let timerId: number | undefined;
    let attempt = 0;
    let notifiedWarmup = false;

    const connectWithRetry = async () => {
      try {
        await resolveServerBridge();
        if (cancelled) return;
        setBridgeReadyCount((v) => v + 1);
        await loadMetadata();
        if (cancelled) return;
        hasConnectedOnceRef.current = true;
        setConnectionError(false);
        if (notifiedWarmup) {
          setStatusLastAction("内置 AI 服务与图库已就绪");
        }
        await loadPhotos().catch(() => {});
      } catch (err) {
        if (cancelled) return;
        const desktopLocalBoot = isTauriRuntime() && !getStoredServerUrl();
        // 打包态 PyInstaller 单文件首次解压可能需 15~45s，自动静默轮询等待而非立刻报红
        if (desktopLocalBoot && attempt < 30) {
          attempt += 1;
          if (attempt === 2 && !notifiedWarmup) {
            notifiedWarmup = true;
            setStatusLastAction("正在启动内置 AI 引擎与本地图库服务，请稍候...");
            pushToast("正在启动内置服务", "首次解压 AI 模型约需 15~45 秒，就绪后会自动载入图库", "info");
          }
          timerId = window.setTimeout(() => {
            void connectWithRetry();
          }, 2000);
          return;
        }
        setConnectionError(true);
        pushToast("后端连接失败", `请确认 FastAPI 服务已启动或点击「📡 连接」配置桌面端地址 (${String(err)})`, "error");
        const isMobile = typeof navigator !== "undefined" && /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent);
        if (isMobile && !getStoredServerUrl()) {
          setModalServerOpen(true);
        }
      }
    };

    void connectWithRetry();
    return () => {
      cancelled = true;
      if (timerId !== undefined) window.clearTimeout(timerId);
    };
  }, [loadMetadata, loadPhotos, pushToast, serverEpoch]);

  useEffect(() => {
    if (isBridgePending()) return;
    const timer = window.setTimeout(() => {
      loadPhotos().catch((err) => {
        if (hasConnectedOnceRef.current || !isTauriRuntime() || getStoredServerUrl()) {
          pushToast("加载照片失败", String(err), "error");
        }
      });
    }, searchQuery ? 200 : 0);
    return () => window.clearTimeout(timer);
  }, [loadPhotos, searchQuery, pushToast, serverEpoch, bridgeReadyCount]);

  // WebSocket 实时事件同步
  useEffect(() => {
    if (isBridgePending()) return;
    const disconnect = connectEventsWs((evt) => {
      if (evt.type === "photo.ingested") {
        const photo = evt.payload.photo as PhotoRecord | undefined;
        loadMetadata().catch(() => {});
        loadPhotos().catch(() => {});
        if (photo) {
          pushToast(
            "自动入库完成 (FR-101/102/103)",
            `${photo.original_path} · 置信度 ${Math.round(photo.confidence * 100)}%`,
            photo.category === (config?.pending_folder || "待确认") ? "warn" : "success"
          );
          setStatusLastAction(`新入库 ${photo.original_path}`);
        }
      } else if (
        evt.type === "photo.graded" ||
        evt.type === "photo.recategorized" ||
        evt.type === "photos.batch_graded" ||
        evt.type === "photo.metadata_updated" ||
        evt.type === "photos.metadata_refreshed" ||
        evt.type === "photos.reclassified" ||
        evt.type === "photo.render_deleted" ||
        evt.type === "photo.deleted"
      ) {
        loadMetadata().catch(() => {});
        loadPhotos().catch(() => {});
      } else if (evt.type === "agent.ps.locked") {
        setPsRunning(true);
      } else if (evt.type === "agent.ps.step") {
        const step = evt.payload as unknown as AgentStepTrace;
        if (step && typeof step.step === "number") {
          setAgentSteps((prev) => [...prev, step]);
        }
      } else if (evt.type === "agent.ps.completed") {
        setPsRunning(false);
        const isSim = Boolean(evt.payload?.simulated);
        pushToast(
          isSim ? "AI 接管演练完成" : "引擎 B 执行成功",
          isSim ? "已完成 VLM + agent-desktop 模拟交互步骤演示（成品由引擎 A 同步预览）。" : "已生成 .psd 工程文件与成片预览。",
          "success"
        );
      } else if (evt.type === "agent.ps.fallback") {
        setPsRunning(false);
        pushToast("FR-303 自动降级至引擎 A", String(evt.payload.message || "已由内置引擎 A 完成渲染"), "warn");
      }
    });
    return disconnect;
  }, [loadMetadata, loadPhotos, pushToast, config?.pending_folder, serverEpoch]);

  // Tauri 原生路径拖拽接入（如在 Tauri 壳内运行）
  useEffect(() => {
    if (typeof window === "undefined" || !("__TAURI_INTERNALS__" in window)) return;
    let unlisten: (() => void) | undefined;
    import("@tauri-apps/api/event")
      .then(({ listen }) =>
        listen<string[]>("pixelflow://native-drop", async (event) => {
          if (!event.payload?.length) return;
          setIsScanning(true);
          try {
            const res = await api.importLocalPaths(event.payload, true);
            pushToast("原生拖拽导入完成", `成功入库 ${res.ingested} 张，跳过重复 ${res.duplicates} 张`, "success");
            await Promise.all([loadMetadata(), loadPhotos()]);
          } catch (err) {
            pushToast("导入失败", String(err), "error");
          } finally {
            setIsScanning(false);
          }
        })
      )
      .then((fn) => {
        unlisten = fn;
      })
      .catch(() => {});
    return () => {
      unlisten?.();
    };
  }, [loadMetadata, loadPhotos, pushToast]);

  const galleryCards = useMemo<GalleryCardItem[]>(() => {
    const list: GalleryCardItem[] = [];
    for (const photo of photos) {
      const renders = photo.renders;
      if (renders && renders.length > 0) {
        for (const r of renders) {
          if (engineFilter !== "all" && r.engine !== engineFilter) continue;
          list.push({
            key: `${photo.id}:${r.engine}`,
            photo,
            render: r,
            engine: r.engine,
            presetId: r.preset_id,
            gradingJson: r.grading_json,
            psdPath: r.psd_path,
            updatedAt: r.updated_at,
          });
        }
      } else if (photo.render_path) {
        if (engineFilter === "all" || engineFilter === photo.active_engine) {
          list.push({
            key: `${photo.id}:${photo.active_engine}`,
            photo,
            render: null,
            engine: photo.active_engine,
            presetId: photo.active_preset,
            gradingJson: photo.grading_json,
            psdPath: photo.active_engine === "agent_ps" ? photo.psd_path : null,
            updatedAt: photo.updated_at,
          });
        }
      } else if (engineFilter === "all") {
        list.push({
          key: `${photo.id}:original`,
          photo,
          render: null,
          engine: null,
          presetId: photo.active_preset,
          gradingJson: photo.grading_json,
          psdPath: null,
          updatedAt: photo.updated_at,
        });
      }
    }
    return list;
  }, [photos, engineFilter]);

  const selectedCard = useMemo(
    () => galleryCards.find((c) => c.key === selectedCardKey) || galleryCards[0] || null,
    [galleryCards, selectedCardKey]
  );

  const selectedPhoto = selectedCard?.photo || null;
  const targetGradingEngine: EngineType =
    selectedCard?.engine ?? selectedPhoto?.active_engine ?? "builtin";

  const [histogramState, setHistogramState] = useState<{
    data: HistogramResponse;
    baselineParams: GradingParams | null;
  } | null>(null);
  const [draftParams, setDraftParams] = useState<GradingParams | null>(null);
  const draftTimerRef = useRef<number | undefined>(undefined);
  const lastDispatchTimeRef = useRef(0);
  const pendingThrottleReqRef = useRef<{
    photoId: string;
    params: GradingParams;
    engine: EngineType;
  } | null>(null);
  const inFlightApplyRef = useRef(false);
  const queuedApplyRef = useRef<{ photoId: string; params: GradingParams; engine: EngineType } | null>(null);
  const activeCardKeyRef = useRef<string | null>(null);
  const selectedPhotoIdRef = useRef<string | null>(null);
  selectedPhotoIdRef.current = selectedPhoto?.id ?? null;

  useEffect(() => {
    return () => {
      if (draftTimerRef.current !== undefined) {
        window.clearTimeout(draftTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (isMobileViewport || !selectedPhoto) {
      setHistogramState(null);
      return;
    }
    let cancelled = false;
    const snapshotBaseline = selectedCard?.gradingJson ?? selectedPhoto?.grading_json ?? null;
    api
      .getHistogram(selectedPhoto.id, selectedCard?.engine ?? undefined)
      .then((res) => {
        if (!cancelled) {
          setHistogramState({
            data: res,
            baselineParams: snapshotBaseline ? { ...snapshotBaseline } : null,
          });
        }
      })
      .catch(() => {
        if (!cancelled) setHistogramState(null);
      });
    return () => {
      cancelled = true;
    };
  }, [
    isMobileViewport,
    selectedPhoto?.id,
    selectedCard?.engine,
    selectedCard?.updatedAt,
    selectedPhoto?.updated_at,
  ]);

  useEffect(() => {
    const cardKey = selectedCard?.key ?? null;
    const cardChanged = cardKey !== activeCardKeyRef.current;
    if (cardChanged) {
      activeCardKeyRef.current = cardKey;
      if (draftTimerRef.current !== undefined) {
        window.clearTimeout(draftTimerRef.current);
        draftTimerRef.current = undefined;
      }
      pendingThrottleReqRef.current = null;
      pendingThrottleReqRef.current = null;
    queuedApplyRef.current = null;
    }

    const hasLocalPending =
      draftTimerRef.current !== undefined ||
      pendingThrottleReqRef.current !== null ||
      inFlightApplyRef.current ||
      queuedApplyRef.current !== null;
    if (cardChanged || !hasLocalPending) {
      const srcParams = selectedCard?.gradingJson ?? selectedPhoto?.grading_json;
      setDraftParams(srcParams ? { ...srcParams } : null);
    }
  }, [selectedPhoto?.id, selectedCard?.key, selectedCard?.updatedAt, selectedPhoto?.updated_at]);

  // 键盘快捷键：Space 按住看原图，左右键切换照片卡片
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (document.activeElement as HTMLElement | null)?.tagName;
      if (tag && ["INPUT", "TEXTAREA", "SELECT"].includes(tag)) return;

      if (e.code === "Space" && viewMode === "compare") {
        e.preventDefault();
        setSpacePeek(true);
      } else if (e.code === "ArrowRight" || e.code === "ArrowLeft") {
        if (!galleryCards.length) return;
        const idx = galleryCards.findIndex((c) => c.key === selectedCard?.key);
        const safeIdx = idx >= 0 ? idx : 0;
        const nextIdx =
          e.code === "ArrowRight"
            ? (safeIdx + 1) % galleryCards.length
            : (safeIdx - 1 + galleryCards.length) % galleryCards.length;
        setSelectedCardKey(galleryCards[nextIdx].key);
      } else if (e.key === "Escape") {
        setModalEnvOpen(false);
        setModalCategoryOpen(false);
        setModalExportOpen(false);
        setModalProtocolOpen(false);
        setModalTreeOpen(false);
        if (!isDeleting) setDeleteModalCard(null);
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code === "Space") setSpacePeek(false);
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
  }, [viewMode, galleryCards, selectedCard?.key, isDeleting]);

  const stageTitle = useMemo(() => {
    if (searchQuery.trim()) return `语义检索：“${searchQuery.trim()}” (${galleryCards.length} 项)`;
    if (activeMonth) return `${activeMonth} 时间轴`;
    if (activeScope === "all_main") return "全部照片";
    return activeScope;
  }, [searchQuery, galleryCards.length, activeMonth, activeScope]);

  const handleUploadFiles = async (files: FileList) => {
    setIsScanning(true);
    let ingested = 0;
    let duplicates = 0;
    try {
      for (const file of Array.from(files)) {
        const res = await api.uploadPhoto(file);
        if (res.status === "ingested") ingested++;
        else if (res.status === "duplicate") duplicates++;
      }
      await Promise.all([loadMetadata(), loadPhotos()]);
      pushToast("导入完成 (FR-101)", `新增入库 ${ingested} 张，MD5 去重跳过 ${duplicates} 张`, "success");
    } catch (err) {
      pushToast("上传失败", String(err), "error");
    } finally {
      setIsScanning(false);
    }
  };

  const handleRecategorize = async (photoId: string, category: string) => {
    try {
      const updated = await api.recategorizePhoto(photoId, category);
      await Promise.all([loadMetadata(), loadPhotos()]);
      setStatusLastAction(`已将照片移动至「${category}」并重渲染`);
      pushToast(
        "FR-104 纠偏闭环完成",
        `物理原图已移动至 ${updated.original_path}，已切换默认预设「${updated.active_preset}」`,
        "success"
      );
    } catch (err) {
      pushToast("修改分类失败", String(err), "error");
    }
  };

  const handleApplyPreset = async (
    presetId: string,
    engine: EngineType,
    recomputeAi: boolean,
    agentMode: AgentMode = "jsx_hybrid",
    instruction?: string
  ) => {
    if (!selectedPhoto) return;
    if (draftTimerRef.current !== undefined) {
      window.clearTimeout(draftTimerRef.current);
      draftTimerRef.current = undefined;
    }
    pendingThrottleReqRef.current = null;
    queuedApplyRef.current = null;
    setIsGrading(true);
    if (engine === "agent_ps") {
      setPsRunning(true);
      setAgentSteps([]);
    }
    const t0 = performance.now();
    try {
      const res = await api.applyGrading(selectedPhoto.id, {
        preset_id: presetId,
        engine,
        agent_mode: agentMode,
        instruction,
        recompute_ai_params: recomputeAi,
      });
      setRenderElapsedMs(performance.now() - t0);
      setPhotos((prev) => prev.map((p) => (p.id === res.photo.id ? res.photo : p)));
      setSelectedCardKey(`${res.photo.id}:${res.engine_used}`);
      if (res.agent_steps && res.agent_steps.length > 0) {
        setAgentSteps(res.agent_steps);
      }
      if (res.fallback_triggered) {
        pushToast("FR-303 自动降级至引擎 A", `原因：${res.fallback_reason}`, "warn");
      } else {
        setStatusLastAction(
          res.simulated
            ? `已完成 AI + agent-desktop 演练 (${res.photo.active_preset})`
            : `已应用预设 ${res.photo.active_preset} (${res.engine_used})`
        );
      }
    } catch (err) {
      pushToast("调色失败", String(err), "error");
    } finally {
      setIsGrading(false);
      setPsRunning(false);
    }
  };

  const runCustomApply = useCallback(
    async (photoId: string, params: GradingParams, engine: EngineType) => {
      if (inFlightApplyRef.current) {
        queuedApplyRef.current = { photoId, params, engine };
        return;
      }
      inFlightApplyRef.current = true;
      setIsGrading(true);
      const t0 = performance.now();
      try {
        const res = await api.applyGrading(photoId, {
          preset_id: params.preset_id,
          engine: engine === "agent_ps" ? "builtin" : engine, // 滑杆与直方图微调实时走引擎 A 保证顺滑预览
          custom_params: params,
          recompute_ai_params: false,
        });
        if (selectedPhotoIdRef.current === photoId) {
          setRenderElapsedMs(performance.now() - t0);
          setSelectedCardKey(`${res.photo.id}:${res.engine_used}`);
        }
        setPhotos((prev) => prev.map((p) => (p.id === res.photo.id ? res.photo : p)));
      } catch (err) {
        pushToast("参数微调失败", String(err), "error");
      } finally {
        inFlightApplyRef.current = false;
        const nextQueued = queuedApplyRef.current;
        if (nextQueued) {
          queuedApplyRef.current = null;
          void runCustomApply(nextQueued.photoId, nextQueued.params, nextQueued.engine);
        } else {
          setIsGrading(false);
        }
      }
    },
    [pushToast]
  );

  const handleDraftParamsChange = useCallback(
    (next: GradingParams, options?: { commitImmediately?: boolean }) => {
      if (!selectedPhoto) return;
      const photoId = selectedPhoto.id;
      const engine = targetGradingEngine;
      setDraftParams(next);

      if (options?.commitImmediately) {
        if (draftTimerRef.current !== undefined) {
          window.clearTimeout(draftTimerRef.current);
          draftTimerRef.current = undefined;
        }
        pendingThrottleReqRef.current = null;
        lastDispatchTimeRef.current = performance.now();
        void runCustomApply(photoId, next, engine);
        return;
      }

      const now = performance.now();
      const elapsed = now - lastDispatchTimeRef.current;
      if (!inFlightApplyRef.current && elapsed >= 80) {
        if (draftTimerRef.current !== undefined) {
          window.clearTimeout(draftTimerRef.current);
          draftTimerRef.current = undefined;
        }
        pendingThrottleReqRef.current = null;
        lastDispatchTimeRef.current = now;
        void runCustomApply(photoId, next, engine);
        return;
      }

      pendingThrottleReqRef.current = { photoId, params: next, engine };
      if (draftTimerRef.current === undefined) {
        const waitMs = Math.max(24, 80 - elapsed);
        draftTimerRef.current = window.setTimeout(() => {
          draftTimerRef.current = undefined;
          const pending = pendingThrottleReqRef.current;
          if (!pending) return;
          pendingThrottleReqRef.current = null;
          lastDispatchTimeRef.current = performance.now();
          void runCustomApply(pending.photoId, pending.params, pending.engine);
        }, waitMs);
      }
    },
    [selectedPhoto, targetGradingEngine, runCustomApply]
  );

  const handleDeleteRenderOnly = async (photoId: string, engine: EngineType) => {
    setIsDeleting(true);
    try {
      const res = await api.deletePhotoRender(photoId, engine);
      if (res.photo) {
        setPhotos((prev) => prev.map((p) => (p.id === res.photo!.id ? res.photo! : p)));
      }
      setBatchSelectedKeys((prev) => {
        const next = new Set(prev);
        next.delete(`${photoId}:${engine}`);
        return next;
      });
      setDeleteModalCard(null);
      await loadMetadata();
      const label = engine === "agent_ps" ? "Ps 引擎 B" : "引擎 A";
      setStatusLastAction(`已删除 ${label} 成品（原图保持只读）`);
      pushToast("成品已删除", `已移除该照片的「${label}」生成结果，原始照片完好保留。`, "info");
    } catch (err) {
      pushToast("删除失败", String(err), "error");
    } finally {
      setIsDeleting(false);
    }
  };

  const handleDeletePhoto = async (photoId: string, deleteOriginal: boolean) => {
    setIsDeleting(true);
    try {
      await api.deletePhoto(photoId, deleteOriginal);
      setPhotos((prev) => prev.filter((p) => p.id !== photoId));
      setBatchSelectedKeys((prev) => {
        const next = new Set<string>();
        for (const key of prev) {
          if (!key.startsWith(`${photoId}:`)) next.add(key);
        }
        return next;
      });
      setDeleteModalCard(null);
      await loadMetadata();
      setStatusLastAction(deleteOriginal ? "已彻底删除照片与磁盘原图" : "已将照片移出图库索引");
      pushToast(
        deleteOriginal ? "照片已彻底删除" : "已移出图库索引",
        deleteOriginal ? "已从图库记录、缓存与磁盘中删除原图及所有版本。" : "已清理图库索引与衍生文件，磁盘原图保留。",
        "info"
      );
    } catch (err) {
      pushToast("删除失败", String(err), "error");
    } finally {
      setIsDeleting(false);
    }
  };

  const exportTargets = useMemo(() => {
    if (batchSelectedKeys.size > 0) {
      return galleryCards
        .filter((c) => batchSelectedKeys.has(c.key))
        .map((c) => ({ photo_id: c.photo.id, engine: c.engine }));
    }
    return galleryCards
      .filter((c) => !c.photo.is_hidden_timeline)
      .map((c) => ({ photo_id: c.photo.id, engine: c.engine }));
  }, [batchSelectedKeys, galleryCards]);

  const exportTargetIds = useMemo(() => exportTargets.map((t) => t.photo_id), [exportTargets]);

  const defaultExportDir = health?.library_root ? `${health.library_root}_Exports` : "~/Desktop/PixelFlow_Export";

  // 手机端：每张照片只展示一张首选成片卡片（不展开双引擎重复卡片，也不展示任何修图按钮）
  const mobilePhotoCards = useMemo<GalleryCardItem[]>(() => {
    return photos.map((photo) => {
      const renders = photo.renders || [];
      const psRender = renders.find((r) => r.engine === "agent_ps");
      const builtinRender = renders.find((r) => r.engine === "builtin");
      const preferred =
        (photo.active_engine === "agent_ps" ? psRender || builtinRender : builtinRender || psRender) || null;
      return {
        key: photo.id,
        photo,
        render: preferred,
        engine: preferred ? preferred.engine : photo.render_path ? photo.active_engine : null,
        presetId: preferred?.preset_id || photo.active_preset,
        gradingJson: preferred?.grading_json || photo.grading_json,
        psdPath: preferred?.psd_path ?? photo.psd_path,
        updatedAt: preferred?.updated_at || photo.updated_at,
      };
    });
  }, [photos]);

  if (isMobileViewport) {
    return (
      <>
        <MobileAppView
          health={health}
          stats={stats}
          categories={config?.categories || []}
          pendingFolderName={config?.pending_folder || "待确认"}
          cards={mobilePhotoCards}
          activeScope={activeScope}
          searchQuery={searchQuery}
          connectionError={connectionError}
          onSearchChange={setSearchQuery}
          onSelectScope={(scope) => {
            setActiveMonth(null);
            setActiveScope(scope);
          }}
          onOpenServerConfig={() => setModalServerOpen(true)}
          onRefreshLibrary={async () => {
            await Promise.all([loadMetadata(), loadPhotos()]);
          }}
        />

        <ServerConnectionModal
          open={modalServerOpen}
          onClose={() => setModalServerOpen(false)}
          onConnected={() => {
            setConnectionError(false);
            setServerEpoch((v) => v + 1);
          }}
        />
      </>
    );
  }

  return (
    <div className="app-shell">
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept="image/*,.heic,.heif,.arw,.cr2,.cr3,.nef,.raf,.dng"
        style={{ display: "none" }}
        onChange={(e) => {
          if (e.target.files?.length) {
            handleUploadFiles(e.target.files);
            e.target.value = "";
          }
        }}
      />

      <TopBar
        libraryRoot={health?.library_root || "~/Pictures/PixelFlow"}
        searchQuery={searchQuery}
        searchLatencyMs={searchLatencyMs}
        envReport={envReport}
        exportSelectedCount={batchSelectedKeys.size}
        isScanning={isScanning}
        onSearchChange={setSearchQuery}
        onClearSearch={() => setSearchQuery("")}
        onOpenWorkspaceTree={() => setModalTreeOpen(true)}
        onOpenServerConfig={() => setModalServerOpen(true)}
        onOpenEnvCheck={() => setModalEnvOpen(true)}
        onScanOrUploadClick={() => fileInputRef.current?.click()}
        onOpenCategoryConfig={() => setModalCategoryOpen(true)}
        onOpenExport={() => setModalExportOpen(true)}
      />

      <main className="workspace">
        <Sidebar
          stats={stats}
          health={health}
          activeScope={activeScope}
          activeMonth={activeMonth}
          pendingFolderName={config?.pending_folder || "待确认"}
          onSelectScope={(scope) => {
            setActiveMonth(null);
            setActiveScope(scope);
          }}
          onSelectMonth={(ym) => {
            setActiveScope("all_main");
            setActiveMonth(ym);
          }}
          onDropPhotoToCategory={handleRecategorize}
          onOpenWorkspaceTree={() => setModalTreeOpen(true)}
        />

        {viewMode === "compare" ? (
          <section className="center-stage">
            <CompareView
              cards={galleryCards}
              selectedCard={selectedCard}
              histogram={histogramState?.data ?? null}
              histogramBaseline={histogramState?.baselineParams ?? null}
              draftParams={draftParams}
              spacePeek={spacePeek}
              onSelectCard={(card) => setSelectedCardKey(card.key)}
              onChangeParams={handleDraftParamsChange}
              onBackToGrid={() => setViewMode("masonry")}
              onSetSpacePeek={setSpacePeek}
            />
          </section>
        ) : (
          <GalleryView
            cards={galleryCards}
            presets={presets}
            selectedCardKey={selectedCard?.key || null}
            draftParams={draftParams}
            viewMode={viewMode}
            engineFilter={engineFilter}
            batchMode={batchMode}
            batchSelectedKeys={batchSelectedKeys}
            stageTitle={stageTitle}
            searchScores={searchScores}
            pendingFolderName={config?.pending_folder || "待确认"}
            onSelectCard={(card) => setSelectedCardKey(card.key)}
            onDoubleClickCard={(card) => {
              setSelectedCardKey(card.key);
              setViewMode("compare");
            }}
            onRequestDeleteCard={(card) => setDeleteModalCard(card)}
            onChangeViewMode={setViewMode}
            onChangeEngineFilter={setEngineFilter}
            onToggleBatchMode={() => {
              setBatchMode((b) => {
                if (b) setBatchSelectedKeys(new Set());
                return !b;
              });
            }}
            onSelectAllBatch={() => setBatchSelectedKeys(new Set(galleryCards.map((c) => c.key)))}
            onToggleBatchCheck={(key) => {
              setBatchSelectedKeys((prev) => {
                const next = new Set(prev);
                if (next.has(key)) next.delete(key);
                else next.add(key);
                return next;
              });
            }}
            onResetFilters={() => {
              setSearchQuery("");
              setActiveScope("all_main");
              setActiveMonth(null);
              setEngineFilter("all");
            }}
            onDropFilesUpload={handleUploadFiles}
          />
        )}

        <InspectorPanel
          photo={selectedPhoto}
          activeCard={selectedCard}
          histogram={histogramState?.data ?? null}
          histogramBaseline={histogramState?.baselineParams ?? null}
          draftParams={draftParams}
          categories={config?.categories || []}
          pendingFolderName={config?.pending_folder || "待确认"}
          presets={presets}
          envReport={envReport}
          agentConfig={agentConfig}
          agentSteps={selectedPhoto ? agentSteps.filter((st) => st.photo_id === selectedPhoto.id) : []}
          psRunning={psRunning}
          isGrading={isGrading}
          renderElapsedMs={renderElapsedMs}
          onOpenProtocol={() => setModalProtocolOpen(true)}
          onOpenEnvCheck={() => setModalEnvOpen(true)}
          onChangeCategory={handleRecategorize}
          onUpdateMetadata={async (id, payload) => {
            try {
              const updated = await api.updatePhotoMetadata(id, payload);
              setPhotos((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
              await loadMetadata();
              pushToast("元数据已保存", "拍摄参数已写入本地索引库（原图保持只读）", "success");
            } catch (err) {
              pushToast("保存元数据失败", String(err), "error");
            }
          }}
          onReparseExif={async (id) => {
            try {
              const updated = await api.reparsePhotoExif(id);
              setPhotos((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
              await loadMetadata();
              pushToast("EXIF 重新识别完成", `机身: ${updated.camera_info?.model || updated.camera_info?.make || "无"} · 时间: ${updated.exif_taken_at.slice(0, 16)}`, "info");
            } catch (err) {
              pushToast("重新识别失败", String(err), "error");
            }
          }}
          onApplyPreset={handleApplyPreset}
          onChangeParams={handleDraftParamsChange}
          onRunPsAgent={() =>
            selectedPhoto &&
            handleApplyPreset(selectedCard?.presetId ?? selectedPhoto.active_preset, "agent_ps", true, "jsx_hybrid")
          }
          onRunDesktopGuiAgent={(instruction) =>
            selectedPhoto &&
            handleApplyPreset(
              selectedCard?.presetId ?? selectedPhoto.active_preset,
              "agent_ps",
              true,
              "desktop_gui_agent",
              instruction
            )
          }
          onOpenPsd={(id) =>
            api
              .openPhotoPsd(id)
              .then(() => pushToast("正在打开工程文件", "已调用系统 Photoshop 打开 .psd", "success"))
              .catch((e) => pushToast("打开失败", String(e), "error"))
          }
          onBatchApplyPreset={async (presetId) => {
            const ids = photos.filter((p) => !p.is_hidden_timeline).map((p) => p.id);
            if (!ids.length) return;
            const res = await api.batchApplyPreset({ photo_ids: ids, preset_id: presetId, recompute_ai_params: true });
            await loadPhotos();
            pushToast("批量套用完成", `已更新 ${res.updated_count} 张照片`, "success");
          }}
          onOverrideScreenshot={() => {
            if (!selectedPhoto) return;
            handleDraftParamsChange(
              { ...(draftParams ?? selectedCard?.gradingJson ?? selectedPhoto.grading_json), skip_artistic_grading: false },
              { commitImmediately: true }
            );
          }}
          onRequestDeleteCard={(card) => setDeleteModalCard(card)}
        />
      </main>

      <footer className="statusbar">
        <div className="statusbar-group">
          <span>
            SQLite WAL · 共 {stats?.total_all ?? 0} 张 (主时间轴 {stats?.total_visible ?? 0} · 待确认{" "}
            {stats?.categories?.[config?.pending_folder || "待确认"] ?? 0} · 截图隔离 {stats?.hidden_screenshots ?? 0})
          </span>
          <span>·</span>
          <span>{statusLastAction}</span>
        </div>
        <div className="statusbar-group">
          <span><span className="kbd">Space</span> 长按看原图</span>
          <span><span className="kbd">←</span><span className="kbd">→</span> 切换</span>
          <button
            className="btn btn-sm"
            style={{ height: "20px", fontSize: "10.5px", padding: "0 7px" }}
            disabled={isScanning}
            onClick={async () => {
              setIsScanning(true);
              try {
                const res = await api.reparseAllExif(false);
                await Promise.all([loadMetadata(), loadPhotos()]);
                pushToast(
                  "全库 EXIF 重扫完成",
                  `共检查 ${res.scanned_count} 张 · 更新 ${res.updated_count} 张 · 年月迁移 ${res.moved_count} 张`,
                  "success"
                );
              } catch (err) {
                pushToast("全库 EXIF 重扫失败", String(err), "error");
              } finally {
                setIsScanning(false);
              }
            }}
            title="使用增强版 EXIF / XMP / 文件名解析规则重新扫描全库照片（保留手动填写字段）"
          >
            🔍 重扫全库 EXIF
          </button>
          <button
            className="btn btn-sm"
            style={{ height: "20px", fontSize: "10.5px", padding: "0 7px" }}
            disabled={isScanning}
            onClick={async () => {
              setIsScanning(true);
              try {
                const res = await api.scanInbox();
                await Promise.all([loadMetadata(), loadPhotos()]);
                pushToast("目录扫描完成", `消费收件箱文件 ${res.processed} 个`, "info");
              } finally {
                setIsScanning(false);
              }
            }}
          >
            🔄 扫描 Inbox_Mobile
          </button>
        </div>
      </footer>

      <EnvCheckModal
        open={modalEnvOpen}
        report={envReport}
        agentConfig={agentConfig}
        onClose={() => setModalEnvOpen(false)}
        onRefresh={async () => {
          const fresh = await api.refreshEnvCheck();
          setEnvReport(fresh);
          pushToast("FR-300 自检刷新完成", `耗时 ${fresh.elapsed_ms}ms · 状态: ${fresh.badge_label}`, "info");
        }}
        onOpenSettingsUri={(uri) =>
          api.openSystemSettings(uri).catch((e) => pushToast("无法打开设置", String(e), "error"))
        }
        onSaveAgentConfig={async (payload) => {
          const res = await api.updateAgentConfig(payload);
          setAgentConfig(res.config);
          setEnvReport(res.env_report);
          pushToast("Agent 配置已保存", `提供方: ${res.config.provider} · 模型: ${res.config.model}`, "success");
        }}
        onTestAgentVlm={() => api.testAgentVlm()}
      />

      <CategoryConfigModal
        open={modalCategoryOpen}
        config={config}
        presets={presets}
        onClose={() => setModalCategoryOpen(false)}
        onUpdateThreshold={async (val) => {
          const updated = await api.updateSettings({ confidence_threshold: val });
          setConfig(updated);
          pushToast("置信度阈值已更新", `当前阈值：${val.toFixed(2)}`, "success");
        }}
        onUpsertCategory={async (rule) => {
          await api.upsertCategoryRule(rule);
          await loadMetadata();
          pushToast("分类规则已保存", `已写入 .pixelflow/config.yaml`, "success");
        }}
        onDeleteCategory={async (name) => {
          await api.deleteCategoryRule(name);
          await loadMetadata();
          pushToast("分类已删除", `已移除自定义分类「${name}」`, "info");
        }}
        onReclassifyAll={async (syncBuiltinPrompts) => {
          const res = await api.reclassifyAll(false, syncBuiltinPrompts);
          await Promise.all([loadMetadata(), loadPhotos()]);
          pushToast(
            "全库分类重算完成",
            `扫描 ${res.scanned_count} 张 · 变更 ${res.changed_count} 张 · 保留人工纠偏 ${res.skipped_manual_count} 张`,
            "success"
          );
        }}
      />

      <BatchExportModal
        open={modalExportOpen}
        targetPhotoIds={exportTargetIds}
        defaultOutputDir={defaultExportDir}
        isExporting={isExporting}
        onClose={() => setModalExportOpen(false)}
        onStartExport={async (opts) => {
          setIsExporting(true);
          try {
            const res = await api.exportPhotos({
              photo_ids: opts.photoIds,
              targets: exportTargets,
              output_dir: opts.outputDir,
              max_dimension: opts.maxDimension,
              jpeg_quality: opts.jpegQuality,
              preserve_exif: opts.preserveExif,
            });
            setModalExportOpen(false);
            pushToast("FR-403 批量导出成功", `已导出 ${res.exported_count} 张成片至 ${res.output_dir}`, "success");
          } catch (err) {
            pushToast("导出失败", String(err), "error");
          } finally {
            setIsExporting(false);
          }
        }}
      />

      <ProtocolModal
        open={modalProtocolOpen}
        photo={selectedPhoto}
        engine={selectedCard?.engine}
        onClose={() => setModalProtocolOpen(false)}
        onCopy={(msg) => pushToast("已复制到剪贴板", msg, "success")}
      />

      <DeleteConfirmModal
        card={deleteModalCard}
        isDeleting={isDeleting}
        onClose={() => {
          if (!isDeleting) setDeleteModalCard(null);
        }}
        onDeleteRenderOnly={handleDeleteRenderOnly}
        onDeletePhoto={handleDeletePhoto}
      />

      <WorkspaceTreeModal
        open={modalTreeOpen}
        libraryRoot={health?.library_root || ""}
        selectedPhoto={selectedPhoto}
        onClose={() => setModalTreeOpen(false)}
        onSwitchWorkspace={async (newRoot) => {
          try {
            const res = await api.selectWorkspace(newRoot, true);
            await Promise.all([loadMetadata(), loadPhotos()]);
            pushToast("图库工作区已切换", `当前根目录: ${res.library_root} (已扫描 ${res.scanned_count} 项)`, "success");
          } catch (err) {
            pushToast("切换图库失败", String(err), "error");
          }
        }}
      />

      <ServerConnectionModal
        open={modalServerOpen}
        health={health}
        isMobile={isMobileViewport}
        onClose={() => setModalServerOpen(false)}
        onConnected={() => {
          setServerEpoch((v) => v + 1);
          pushToast("服务端连接已切换", "正在重新加载图库与实时事件流", "success");
        }}
      />

      <div className="toast-stack">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.type}`}>
            <div className="toast-title">{t.title}</div>
            <div className="toast-msg">{t.msg}</div>
          </div>
        ))}
      </div>
    </div>
  );
};
