import type {
  AgentConfigUpdatePayload,
  AgentMode,
  AgentPublicConfig,
  AppConfig,
  ApplyGradingResponse,
  BatchExportResponse,
  CategoryRule,
  EngineType,
  EnvCheckReport,
  GradingParams,
  HealthResponse,
  HistogramResponse,
  PhotoRecord,
  PresetCard,
  ProtocolResponse,
  SearchResponse,
  SidebarStats,
  UpdateMetadataPayload,
} from "../types/pixelflow";

const SERVER_URL_STORAGE_KEY = "pixelflow.server_url";

export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

let activeBridgeSource = "";
let activeBridgeTarget = "";

export function normalizeServerUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  return `http://${trimmed}`;
}

export function getStoredServerUrl(): string {
  if (typeof window === "undefined") return "";
  try {
    return normalizeServerUrl(window.localStorage.getItem(SERVER_URL_STORAGE_KEY) || "");
  } catch {
    return "";
  }
}

export function setStoredServerUrl(url: string): void {
  if (typeof window === "undefined") return;
  try {
    const clean = normalizeServerUrl(url);
    if (clean) {
      window.localStorage.setItem(SERVER_URL_STORAGE_KEY, clean);
    } else {
      window.localStorage.removeItem(SERVER_URL_STORAGE_KEY);
      activeBridgeSource = "";
      activeBridgeTarget = "";
    }
  } catch {
    // ignore storage errors
  }
}

export function getConfiguredServerUrl(): string {
  const envBase = normalizeServerUrl(String(import.meta.env.VITE_API_BASE || ""));
  return envBase || getStoredServerUrl();
}

export function shouldUseLanBridge(rawUrl: string): boolean {
  if (!isTauriRuntime() || !rawUrl) return false;
  const clean = normalizeServerUrl(rawUrl);
  if (!clean.toLowerCase().startsWith("http://")) return false;
  const authority = clean.slice("http://".length).split("/")[0].toLowerCase();
  const host = authority.startsWith("[")
    ? authority.slice(1, Math.max(1, authority.indexOf("]")))
    : authority.split(":")[0];
  return Boolean(host) && host !== "127.0.0.1" && host !== "localhost" && host !== "::1";
}

export function isBridgePending(): boolean {
  const raw = getConfiguredServerUrl();
  return Boolean(raw && shouldUseLanBridge(raw) && activeBridgeSource !== raw);
}

export async function resolveServerBridge(explicitUrl?: string): Promise<string> {
  const raw = normalizeServerUrl(explicitUrl ?? getConfiguredServerUrl());
  if (!raw) return isTauriRuntime() ? "http://127.0.0.1:8000" : "";
  if (!shouldUseLanBridge(raw)) return raw;
  if (activeBridgeSource === raw && activeBridgeTarget) {
    return activeBridgeTarget;
  }
  const { invoke } = await import("@tauri-apps/api/core");
  const bridged = await invoke<string>("prepare_lan_bridge", { targetUrl: raw });
  activeBridgeSource = raw;
  activeBridgeTarget = bridged;
  return bridged;
}

// 优先级：Android/Tauri 原生 127.0.0.1 桥接 > VITE_API_BASE > 用户手动配置的局域网主机 > 桌面本地 Sidecar > 同源代理
export function getApiBase(): string {
  const raw = getConfiguredServerUrl();
  if (raw) {
    if (shouldUseLanBridge(raw) && activeBridgeSource === raw && activeBridgeTarget) {
      return activeBridgeTarget;
    }
    return raw;
  }
  return isTauriRuntime() ? "http://127.0.0.1:8000" : "";
}

export async function testServerConnection(serverUrl: string): Promise<HealthResponse> {
  const clean = normalizeServerUrl(serverUrl);
  const base = clean ? await resolveServerBridge(clean) : "";
  const url = base ? `${base}/api/health` : "/api/health";
  const resp = await fetch(url, { headers: { "Content-Type": "application/json" } });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  return (await resp.json()) as HealthResponse;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${getApiBase()}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  if (!resp) {
    throw new Error("未收到服务响应，请确认前后端服务 (python scripts/dev.py) 正在运行");
  }
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export function getPhotoFileUrl(
  photoId: string,
  kind: "thumb" | "render" | "original" | "original_preview",
  cacheKey?: string,
  engine?: EngineType
): string {
  const v = cacheKey ? `&v=${encodeURIComponent(cacheKey)}` : "";
  const eng = engine ? `&engine=${encodeURIComponent(engine)}` : "";
  return `${getApiBase()}/api/photos/${encodeURIComponent(photoId)}/file?kind=${kind}${eng}${v}`;
}

export function getPresetPreviewUrl(presetId: string, photoId?: string): string {
  const qs = photoId ? `?photo_id=${encodeURIComponent(photoId)}` : "";
  return `${getApiBase()}/api/grading/presets/${encodeURIComponent(presetId)}/preview${qs}`;
}

export const api = {
  getHealth(): Promise<HealthResponse> {
    return requestJson("/api/health");
  },

  getEnvCheck(refresh = false): Promise<EnvCheckReport> {
    return requestJson(`/api/system/env-check?refresh=${refresh ? "true" : "false"}`);
  },

  refreshEnvCheck(): Promise<EnvCheckReport> {
    return requestJson("/api/system/env-check/refresh", { method: "POST" });
  },

  openSystemSettings(uri: string): Promise<{ opened: boolean; uri: string }> {
    return requestJson("/api/system/open-settings", {
      method: "POST",
      body: JSON.stringify({ uri }),
    });
  },

  getAgentConfig(): Promise<AgentPublicConfig> {
    return requestJson("/api/system/agent-config");
  },

  updateAgentConfig(payload: AgentConfigUpdatePayload): Promise<{
    config: AgentPublicConfig;
    env_report: EnvCheckReport;
  }> {
    return requestJson("/api/system/agent-config", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  testAgentVlm(): Promise<{ ok: boolean; provider: string; model: string; detail: string }> {
    return requestJson("/api/system/agent-config/test-vlm", {
      method: "POST",
    });
  },

  getWorkspace(): Promise<{
    library_root: string;
    inbox_mobile_dir: string;
    pixelflow_dir: string;
    watcher_running: boolean;
  }> {
    return requestJson("/api/workspace");
  },

  selectWorkspace(libraryRoot: string, scanOnSwitch = true): Promise<{
    library_root: string;
    watcher_running: boolean;
    scanned_count: number;
  }> {
    return requestJson("/api/workspace/select", {
      method: "POST",
      body: JSON.stringify({ library_root: libraryRoot, scan_on_switch: scanOnSwitch }),
    });
  },

  scanInbox(): Promise<{ processed: number }> {
    return requestJson("/api/workspace/scan", { method: "POST" });
  },

  getWorkspaceTree(): Promise<{ library_root: string; tree_text: string }> {
    return requestJson("/api/workspace/tree");
  },

  importLocalPaths(paths: string[], copyOutsideFiles = true): Promise<{
    total_candidates: number;
    ingested: number;
    duplicates: number;
    results: Array<{ status: string; photo?: PhotoRecord }>;
  }> {
    return requestJson("/api/workspace/import-paths", {
      method: "POST",
      body: JSON.stringify({ paths, copy_outside_files: copyOutsideFiles }),
    });
  },

  uploadPhoto(file: File): Promise<{ status: string; photo?: PhotoRecord }> {
    const form = new FormData();
    form.append("file", file);
    return requestJson("/api/workspace/upload", {
      method: "POST",
      body: form,
    });
  },

  listPhotos(params?: {
    category?: string;
    year_month?: string;
    engine?: string;
    include_hidden?: boolean;
    only_hidden?: boolean;
    limit?: number;
    offset?: number;
  }): Promise<{ items: PhotoRecord[]; total: number }> {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.year_month) qs.set("year_month", params.year_month);
    if (params?.engine && params.engine !== "all") qs.set("engine", params.engine);
    if (params?.include_hidden) qs.set("include_hidden", "true");
    if (params?.only_hidden) qs.set("only_hidden", "true");
    qs.set("limit", String(params?.limit ?? 300));
    qs.set("offset", String(params?.offset ?? 0));
    return requestJson(`/api/photos?${qs.toString()}`);
  },

  getSidebarStats(): Promise<SidebarStats> {
    return requestJson("/api/photos/stats");
  },

  getHistogram(photoId: string, engine?: EngineType): Promise<HistogramResponse> {
    const qs = engine ? `?engine=${encodeURIComponent(engine)}` : "";
    return requestJson(`/api/photos/${encodeURIComponent(photoId)}/histogram${qs}`);
  },

  recategorizePhoto(photoId: string, category: string): Promise<PhotoRecord> {
    return requestJson(`/api/photos/${encodeURIComponent(photoId)}/category`, {
      method: "PATCH",
      body: JSON.stringify({ category }),
    });
  },

  updatePhotoMetadata(photoId: string, payload: UpdateMetadataPayload): Promise<PhotoRecord> {
    return requestJson(`/api/photos/${encodeURIComponent(photoId)}/metadata`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  reparsePhotoExif(photoId: string): Promise<PhotoRecord> {
    return requestJson(`/api/photos/${encodeURIComponent(photoId)}/reparse-exif`, {
      method: "POST",
    });
  },

  reparseAllExif(overwriteManual = false): Promise<{
    scanned_count: number;
    updated_count: number;
    moved_count: number;
    errors: Array<{ photo_id: string; error: string }>;
  }> {
    return requestJson("/api/photos/reparse-exif-all", {
      method: "POST",
      body: JSON.stringify({ overwrite_manual: overwriteManual }),
    });
  },

  reclassifyAll(includeManualLocked = false, syncBuiltinPrompts = false): Promise<{
    scanned_count: number;
    changed_count: number;
    skipped_manual_count: number;
    errors: Array<{ photo_id: string; error: string }>;
  }> {
    return requestJson("/api/photos/reclassify-all", {
      method: "POST",
      body: JSON.stringify({
        include_manual_locked: includeManualLocked,
        sync_builtin_prompts: syncBuiltinPrompts,
      }),
    });
  },

  openPhotoPsd(photoId: string): Promise<{ opened: boolean; psd_path: string }> {
    return requestJson(`/api/photos/${encodeURIComponent(photoId)}/open-psd`, {
      method: "POST",
    });
  },

  deletePhotoRender(
    photoId: string,
    engine: EngineType
  ): Promise<{ deleted_engine: EngineType; photo: PhotoRecord | null }> {
    return requestJson(`/api/photos/${encodeURIComponent(photoId)}/renders/${encodeURIComponent(engine)}`, {
      method: "DELETE",
    });
  },

  deletePhoto(
    photoId: string,
    deleteOriginal = false
  ): Promise<{ deleted_photo_id: string; deleted_original: boolean }> {
    return requestJson(
      `/api/photos/${encodeURIComponent(photoId)}?delete_original=${deleteOriginal ? "true" : "false"}`,
      { method: "DELETE" }
    );
  },

  exportPhotos(payload: {
    photo_ids: string[];
    targets?: Array<{ photo_id: string; engine?: EngineType | null }>;
    output_dir: string;
    max_dimension: number | null;
    jpeg_quality: number;
    preserve_exif: boolean;
  }): Promise<BatchExportResponse> {
    return requestJson("/api/photos/export", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getPresets(): Promise<{ presets: PresetCard[] }> {
    return requestJson("/api/grading/presets");
  },

  applyGrading(
    photoId: string,
    payload: {
      preset_id?: string;
      engine?: EngineType;
      agent_mode?: AgentMode;
      instruction?: string;
      custom_params?: GradingParams;
      recompute_ai_params?: boolean;
      timeout_seconds?: number;
    }
  ): Promise<ApplyGradingResponse> {
    return requestJson(`/api/grading/photos/${encodeURIComponent(photoId)}/apply`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  batchApplyPreset(payload: {
    photo_ids: string[];
    preset_id: string;
    recompute_ai_params?: boolean;
  }): Promise<{ updated_count: number; skipped_ids: string[]; photos: PhotoRecord[] }> {
    return requestJson("/api/grading/batch-apply", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getPhotoProtocol(photoId: string, engine?: EngineType): Promise<ProtocolResponse> {
    const qs = engine ? `?engine=${encodeURIComponent(engine)}` : "";
    return requestJson(`/api/grading/photos/${encodeURIComponent(photoId)}/protocol${qs}`);
  },

  searchPhotos(query: string, topK = 24, includeHidden = false): Promise<SearchResponse> {
    return requestJson("/api/search", {
      method: "POST",
      body: JSON.stringify({
        query,
        top_k: topK,
        include_hidden: includeHidden,
        min_similarity: 0.0,
      }),
    });
  },

  getConfig(): Promise<AppConfig> {
    return requestJson("/api/config");
  },

  updateSettings(payload: Partial<Pick<AppConfig, "confidence_threshold" | "default_engine" | "ps_timeout_seconds">>): Promise<AppConfig> {
    return requestJson("/api/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  upsertCategoryRule(rule: CategoryRule): Promise<{ categories: CategoryRule[] }> {
    return requestJson("/api/config/categories", {
      method: "POST",
      body: JSON.stringify(rule),
    });
  },

  deleteCategoryRule(name: string): Promise<{ categories: CategoryRule[] }> {
    return requestJson(`/api/config/categories/${encodeURIComponent(name)}`, {
      method: "DELETE",
    });
  },
};

export function connectEventsWs(onEvent: (evt: { type: string; payload: Record<string, unknown> }) => void): () => void {
  const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const apiBase = getApiBase();
  const wsUrl = apiBase
    ? `${apiBase.replace(/^http/, "ws")}/ws/events`
    : `${wsProto}//${window.location.host}/ws/events`;

  let closedByCaller = false;
  let ws: WebSocket | null = null;
  let pingTimer: number | undefined;
  let reconnectTimer: number | undefined;

  const connect = () => {
    if (closedByCaller) return;
    ws = new WebSocket(wsUrl);
    ws.onopen = () => {
      pingTimer = window.setInterval(() => {
        if (ws?.readyState === WebSocket.OPEN) ws.send("ping");
      }, 20000);
    };
    ws.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(ev.data);
        if (parsed?.type && parsed.type !== "pong") {
          onEvent(parsed);
        }
      } catch {
        // ignore malformed frames
      }
    };
    ws.onclose = () => {
      if (pingTimer) window.clearInterval(pingTimer);
      if (!closedByCaller) {
        reconnectTimer = window.setTimeout(connect, 2500);
      }
    };
  };

  connect();

  return () => {
    closedByCaller = true;
    if (pingTimer) window.clearInterval(pingTimer);
    if (reconnectTimer) window.clearTimeout(reconnectTimer);
    ws?.close();
  };
}
