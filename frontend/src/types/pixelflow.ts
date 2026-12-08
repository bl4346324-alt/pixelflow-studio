export type EngineType = "builtin" | "agent_ps";
export type CullStatus = "unreviewed" | "pick" | "reject";

export interface FocusTarget {
  x: number;
  y: number;
  source: "eyes" | "face" | "sharpness" | "center";
  label: string;
}

export interface FaceDetectionRecord {
  bbox_norm: [number, number, number, number];
  area_ratio: number;
  confidence: number;
  landmarks_norm?: [number, number][];
}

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
  cull_status?: CullStatus;
  cull_score?: number;
  sharpness_score?: number;
  eye_status?: "open" | "closed" | "unknown" | string;
  exposure_status?: "normal" | "overexposed" | "underexposed" | string;
  reject_reasons?: string[];
  faces_json?: FaceDetectionRecord[];
  burst_group_id?: string | null;
  is_burst_best?: boolean;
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

export interface IgnoredSdDevice {
  card_fingerprint: string;
  label: string;
  device_model: string;
  ignored_at: string;
}

export type SdAutoBlockReason =
  | "ignored_device"
  | "non_camera_fs"
  | "suspected_ssd"
  | "no_dcim"
  | "permission_denied"
  | "self_overlap";

export interface SdImportConfig {
  enabled: boolean;
  scan_scope: "dcim_only" | "all_removable";
  auto_culling_after_import: boolean;
  poll_interval_seconds: number;
  include_non_removable_usb: boolean;
  ignored_devices?: IgnoredSdDevice[];
}

export interface SdVolumeInfo {
  mount_path: string;
  label: string;
  card_fingerprint: string;
  bus_type: "SD" | "USB" | "Removable" | "FixedUSB" | "Folder" | string;
  has_dcim: boolean;
  total_bytes: number | null;
  free_bytes: number | null;
  permission_denied?: boolean;
  fs_type?: string;
  is_removable_media?: boolean;
  is_solid_state?: boolean | null;
  device_model?: string;
  is_ignored?: boolean;
  auto_eligible?: boolean;
  auto_block_reason?: SdAutoBlockReason | string | null;
}

export type SdImportJobPhase =
  | "idle"
  | "scanning"
  | "importing"
  | "culling"
  | "completed"
  | "cancelled"
  | "error";

export interface SdImportJobState {
  job_id: string;
  card_fingerprint: string;
  mount_path: string;
  label: string;
  phase: SdImportJobPhase;
  total_files: number;
  processed_files: number;
  ingested_count: number;
  duplicate_count: number;
  skipped_count: number;
  failed_count: number;
  current_file: string;
  error_code: string | null;
  error_message: string | null;
  culling_summary: CullingAnalyzeResponse | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface SdImportStatusResponse {
  enabled: boolean;
  workspace_ready: boolean;
  monitor_running: boolean;
  platform: string;
  permission_settings_uri: string | null;
  config: SdImportConfig;
  volumes: SdVolumeInfo[];
  active_job: SdImportJobState | null;
  last_job: SdImportJobState | null;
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
  blur_threshold?: number;
  burst_max_seconds?: number;
  burst_min_similarity?: number;
  sd_auto_import?: SdImportConfig;
  categories: CategoryRule[];
}

export interface CullingStats {
  total_reviewable: number;
  ai_recommended: number;
  pick: number;
  reject: number;
  unreviewed: number;
  suspect_total: number;
  blur: number;
  overexposed: number;
  underexposed: number;
  eyes_closed: number;
  burst_groups: number;
}

export interface SidebarStats {
  total_visible: number;
  total_all: number;
  hidden_screenshots: number;
  categories: Record<string, number>;
  year_months: Record<string, number>;
  configured_categories: CategoryRule[];
  pending_folder: string;
  culling?: CullingStats;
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

export interface AuthUser {
  user_id: string;
  email: string;
  display_name: string;
  offline_grace: boolean;
  via_device_session?: boolean;
  grace_expires_at: string | null;
  library_root: string | null;
}

export interface OfflineAuthStatus {
  has_offline_session: boolean;
  valid: boolean;
  user_id: string | null;
  email: string | null;
  display_name: string | null;
  verified_at: string | null;
  grace_expires_at: string | null;
  days_remaining: number;
  library_root: string | null;
}

export interface AuthVerifyResponse {
  access_token?: string;
  user: AuthUser;
  needs_library_setup: boolean;
  library_root: string;
  offline_status: OfflineAuthStatus;
}

export interface LanPairingCreateResponse {
  code: string;
  qr_token: string;
  expires_at: string;
  expires_in_seconds: number;
  lan_urls: string[];
}

export interface LanPairingExchangeResponse extends AuthVerifyResponse {
  access_token: string;
  session_id: string;
  expires_at: string;
}

export interface LanDeviceSession {
  id: string;
  supabase_user_id: string;
  device_name: string;
  ip_address: string;
  expires_at: string;
  revoked_at: string | null;
  last_active_at: string;
}

export interface CullingAnalyzeResponse {
  analyzed_count: number;
  total_clustered: number;
  culling: CullingStats;
  elapsed_ms: number;
}
