export type EngineType = "builtin" | "agent_ps";

export interface CameraInfo {
  make?: string | null;
  model?: string | null;
  lens?: string | null;
  aperture?: string | null;
  shutter_speed?: string | null;
  iso?: string | null;
  focal_length?: string | null;
  focal_length_35mm?: string | null;
  software?: string | null;
  date_source?: "exif" | "filename" | "file_time" | string;
  manual_edited?: boolean;
  has_camera_exif?: boolean;
  is_raw?: boolean;
  format?: string;
}

export interface UpdateMetadataPayload {
  make?: string | null;
  model?: string | null;
  lens?: string | null;
  aperture?: string | null;
  shutter_speed?: string | null;
  iso?: string | null;
  focal_length?: string | null;
  focal_length_35mm?: string | null;
  exif_taken_at?: string | null;
  sync_folder_month?: boolean;
}

export interface ColorBalanceZone {
  cyan_red: number;
  magenta_green: number;
  yellow_blue: number;
}

export interface ColorBalanceParams {
  shadows: ColorBalanceZone;
  midtones: ColorBalanceZone;
  highlights: ColorBalanceZone;
}

export interface HSLChannel {
  hue: number;
  saturation: number;
  luminance: number;
}

export interface HSLParams {
  reds: HSLChannel;
  oranges: HSLChannel;
  yellows: HSLChannel;
  greens: HSLChannel;
  cyans: HSLChannel;
  blues: HSLChannel;
  purples: HSLChannel;
  magentas: HSLChannel;
}

export interface RGBCurveParams {
  master: [number, number][];
  red: [number, number][];
  green: [number, number][];
  blue: [number, number][];
}

export interface GradingParams {
  version: number;
  preset_id: string;
  preset_name: string;
  skip_artistic_grading: boolean;
  is_grayscale: boolean;
  temperature: number;
  tint: number;
  exposure: number;
  contrast: number;
  highlights: number;
  shadows: number;
  whites: number;
  blacks: number;
  vibrance: number;
  saturation: number;
  clarity: number;
  sharpening: number;
  grain: number;
  rgb_curve: RGBCurveParams;
  color_balance: ColorBalanceParams;
  hsl: HSLParams;
  lut_id: string | null;
  lut_intensity: number; // 0.0 .. 1.0
  skin_protection: number;
  ai_adjustments: Record<string, number>;
  ai_notes: string[];
}

export interface PhotoRenderRecord {
  id: string;
  photo_id: string;
  engine: EngineType;
  preset_id: string;
  grading_json: GradingParams;
  render_path: string;
  psd_path: string | null;
  jsx_path: string | null;
  created_at: string;
  updated_at: string;
}

export interface PhotoRecord {
  id: string;
  original_path: string;
  thumb_path: string;
  render_path: string;
  psd_path: string | null;
  category: string;
  confidence: number;
  active_preset: string;
  active_engine: EngineType;
  grading_json: GradingParams;
  renders?: PhotoRenderRecord[];
  exif_taken_at: string;
  camera_info: CameraInfo;
  year_month: string;
  is_hidden_timeline: boolean;
  width: number;
  height: number;
  file_size: number;
  created_at: string;
  updated_at: string;
  has_embedding: boolean;
}

export interface GalleryCardItem {
  key: string;
  photo: PhotoRecord;
  render: PhotoRenderRecord | null;
  engine: EngineType | null;
  presetId: string;
  gradingJson: GradingParams;
  psdPath: string | null;
  updatedAt: string;
}

export interface CategoryRule {
  name: string;
  folder_name: string;
  prompts: string[];
  default_preset: string;
  use_year_month: boolean;
  hide_from_timeline: boolean;
  skip_artistic_grading: boolean;
  builtin: boolean;
}

export interface AppConfig {
  version: number;
  confidence_threshold: number;
  face_area_threshold: number;
  face_score_threshold: number;
  pending_folder: string;
  default_engine: EngineType;
  ps_timeout_seconds: number;
  watch_debounce_seconds: number;
  categories: CategoryRule[];
}

export interface SidebarStats {
  total_visible: number;
  total_all: number;
  hidden_screenshots: number;
  categories: Record<string, number>;
  year_months: Record<string, number>;
  configured_categories: CategoryRule[];
  pending_folder: string;
}

export interface PresetCard {
  id: string;
  name: string;
  subtitle: string;
  description: string;
  recommended_categories: string[];
  lut_id: string | null;
  default_params: GradingParams;
}

export interface HostAppInfo {
  name: string;
  kind: "photoshop" | "darktable";
  installed: boolean;
  path: string | null;
  version: string | null;
}

export interface AgentDesktopInfo {
  installed: boolean;
  path: string | null;
  version: string | null;
  channel: string | null;
}

export interface PermissionCheck {
  key: "automation" | "accessibility" | "screen_recording";
  label: string;
  status: "granted" | "denied" | "unknown" | "not_applicable";
  settings_uri: string | null;
  detail: string;
}

export interface EnvCheckReport {
  ready: boolean;
  badge: "ready" | "agent_missing" | "host_missing" | "permission_missing";
  badge_label: string;
  platform: string;
  agent_desktop: AgentDesktopInfo;
  host_apps: HostAppInfo[];
  preferred_host: HostAppInfo | null;
  permissions: PermissionCheck[];
  guidance: string[];
  elapsed_ms: number;
  checked_at: string;
}

export interface HealthResponse {
  status: string;
  library_root: string;
  watcher_running: boolean;
  classifier: {
    yunet_available: boolean;
    clip_available: boolean;
    ready: boolean;
  };
  lan_urls?: string[];
}

export interface HistogramChannelSet {
  r: number[];
  g: number[];
  b: number[];
  luma: number[];
}

export interface HistogramResponse {
  photo_id: string;
  original: HistogramChannelSet;
  render: HistogramChannelSet;
}

export interface SearchHit {
  photo: PhotoRecord;
  score: number;
}

export interface SearchResponse {
  query: string;
  total: number;
  hits: SearchHit[];
}

export type AgentProvider = "gemini" | "openai_compat" | "ollama" | "mock_demo";
export type AgentMode = "jsx_hybrid" | "desktop_gui_agent";

export interface AgentStepTrace {
  photo_id: string;
  step: number;
  max_steps: number;
  action: string;
  thought: string;
  target: string;
  ok: boolean;
  output: string;
  snapshot_count?: number;
  has_screenshot?: boolean;
  simulated?: boolean;
}

export interface AgentPublicConfig {
  provider: AgentProvider;
  model: string;
  base_url: string;
  agent_desktop_path: string;
  photoshop_path: string;
  use_screenshots: boolean;
  headed_mode: boolean;
  max_steps: number;
  step_timeout_seconds: number;
  has_api_key: boolean;
  api_key_masked: string;
  key_source: "file" | "env" | "none" | string;
  provider_defaults: Record<string, { base_url: string; model: string }>;
  hardware_guidance: Array<{ id: string; title: string; model: string; note: string }>;
}

export interface AgentConfigUpdatePayload {
  provider?: AgentProvider;
  model?: string;
  base_url?: string;
  api_key?: string;
  clear_api_key?: boolean;
  agent_desktop_path?: string;
  photoshop_path?: string;
  use_screenshots?: boolean;
  headed_mode?: boolean;
  max_steps?: number;
  step_timeout_seconds?: number;
}

export interface ApplyGradingResponse {
  photo: PhotoRecord;
  engine_used: EngineType;
  fallback_triggered: boolean;
  fallback_reason: string | null;
  agent_mode?: AgentMode;
  simulated?: boolean;
  agent_steps?: AgentStepTrace[];
}

export interface ProtocolResponse {
  photo_id: string;
  original_path: string;
  grading_json: GradingParams;
  jsx_script: string;
}

export interface BatchExportResponse {
  output_dir: string;
  exported_count: number;
  exported: { photo_id: string; exported_path: string }[];
  errors: { photo_id: string; error: string }[];
}

export interface WsEvent {
  type: string;
  timestamp?: string;
  payload: Record<string, unknown>;
}
