import React, { useEffect, useState } from "react";
import { getPresetPreviewUrl } from "../services/api";
import type {
  AgentPublicConfig,
  AgentStepTrace,
  CategoryRule,
  EngineType,
  EnvCheckReport,
  GalleryCardItem,
  GradingParams,
  HistogramResponse,
  PhotoRecord,
  PresetCard,
  UpdateMetadataPayload,
} from "../types/pixelflow";
import { InteractiveHistogram } from "./InteractiveHistogram";
import { EmptyState } from "./states/EmptyState";

interface InspectorPanelProps {
  photo: PhotoRecord | null;
  activeCard: GalleryCardItem | null;
  histogram: HistogramResponse | null;
  histogramBaseline: GradingParams | null;
  draftParams: GradingParams | null;
  spacePeek?: boolean;
  categories: CategoryRule[];
  pendingFolderName: string;
  presets: PresetCard[];
  envReport: EnvCheckReport | null;
  agentConfig: AgentPublicConfig | null;
  agentSteps: AgentStepTrace[];
  psRunning: boolean;
  isGrading: boolean;
  renderElapsedMs: number | null;
  onOpenProtocol: () => void;
  onOpenEnvCheck: () => void;
  onChangeCategory: (photoId: string, category: string) => void;
  onUpdateMetadata: (photoId: string, payload: UpdateMetadataPayload) => Promise<void>;
  onReparseExif: (photoId: string) => Promise<void>;
  onApplyPreset: (presetId: string, engine: EngineType, recomputeAi: boolean) => void;
  onChangeParams: (next: GradingParams, options?: { commitImmediately?: boolean }) => void;
  onRunPsAgent: () => void;
  onRunDesktopGuiAgent: (instruction: string) => void;
  onOpenPsd: (photoId: string) => void;
  onBatchApplyPreset: (presetId: string) => void;
  onOverrideScreenshot: () => void;
  onRequestDeleteCard: (card: GalleryCardItem) => void;
}

interface SliderSpec {
  key: keyof Pick<
    GradingParams,
    | "exposure"
    | "contrast"
    | "highlights"
    | "shadows"
    | "whites"
    | "blacks"
    | "temperature"
    | "vibrance"
    | "clarity"
    | "grain"
  >;
  label: string;
  min: number;
  max: number;
  step: number;
  fmt: (v: number) => string;
}

const SLIDERS: SliderSpec[] = [
  { key: "exposure", label: "曝光度 (Exposure)", min: -2, max: 2, step: 0.05, fmt: (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)} EV` },
  { key: "contrast", label: "对比度 (Contrast)", min: -50, max: 50, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "highlights", label: "高光 (Highlights)", min: -100, max: 100, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "shadows", label: "阴影 (Shadows)", min: -100, max: 100, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "whites", label: "白色 (Whites)", min: -100, max: 100, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "blacks", label: "黑色 (Blacks)", min: -100, max: 100, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "temperature", label: "色温 (Temp)", min: -50, max: 50, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "vibrance", label: "自然饱和度 (Vibrance)", min: -50, max: 50, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "clarity", label: "清晰度 (Clarity)", min: -30, max: 50, step: 1, fmt: (v) => `${v > 0 ? "+" : ""}${Math.round(v)}` },
  { key: "grain", label: "胶片颗粒 (Grain)", min: 0, max: 60, step: 1, fmt: (v) => `${Math.round(v)}` },
];

export const InspectorPanel: React.FC<InspectorPanelProps> = ({
  photo,
  activeCard,
  histogram,
  histogramBaseline,
  draftParams: externalDraftParams,
  spacePeek = false,
  categories,
  pendingFolderName,
  presets,
  envReport,
  agentConfig,
  agentSteps,
  psRunning,
  isGrading,
  renderElapsedMs,
  onOpenProtocol,
  onOpenEnvCheck,
  onChangeCategory,
  onUpdateMetadata,
  onReparseExif,
  onApplyPreset,
  onChangeParams,
  onRunPsAgent,
  onRunDesktopGuiAgent,
  onOpenPsd,
  onBatchApplyPreset,
  onOverrideScreenshot,
  onRequestDeleteCard,
}) => {
  const [aiAdaptEnabled, setAiAdaptEnabled] = useState(true);
  const [editingExif, setEditingExif] = useState(false);
  const [savingExif, setSavingExif] = useState(false);
  const [agentInstruction, setAgentInstruction] = useState("");
  const [metaDraft, setMetaDraft] = useState({
    make: "",
    model: "",
    lens: "",
    aperture: "",
    shutter_speed: "",
    iso: "",
    focal_length: "",
    focal_length_35mm: "",
    exif_taken_at: "",
  });

  useEffect(() => {
    if (!photo) return;
    const c = photo.camera_info || {};
    setMetaDraft({
      make: c.make || "",
      model: c.model || "",
      lens: c.lens || "",
      aperture: c.aperture || "",
      shutter_speed: c.shutter_speed || "",
      iso: c.iso || "",
      focal_length: c.focal_length || "",
      focal_length_35mm: c.focal_length_35mm || "",
      exif_taken_at: photo.exif_taken_at.replace("T", " ").slice(0, 19),
    });
    setEditingExif(false);
  }, [photo?.id]);

  const draftParams = externalDraftParams ?? activeCard?.gradingJson ?? photo?.grading_json ?? null;

  if (!photo || !draftParams) {
    return (
      <aside className="inspector" aria-label="照片检查器">
        <EmptyState
          icon="🎛️"
          title="尚未选择照片"
          description="请点击左侧或画廊中的任意照片，查看 EXIF、直方图与 AI 调色面板。"
        />
      </aside>
    );
  }

  const filename = photo.original_path.split("/").pop() || photo.original_path;
  const cam = photo.camera_info || {};
  const skipArtistic = Boolean(draftParams.skip_artistic_grading);
  const envReady = Boolean(envReport?.ready);
  const activeEngine: EngineType | null = activeCard ? activeCard.engine : photo.active_engine;
  const targetEngine: EngineType = activeEngine ?? photo.active_engine ?? "builtin";
  const activePreset = activeCard?.presetId ?? photo.active_preset;
  const activePsdPath =
    activeCard?.engine === "builtin"
      ? photo.renders?.find((r) => r.engine === "agent_ps")?.psd_path ?? photo.psd_path
      : activeCard?.psdPath ?? photo.psd_path;

  const scheduleSliderCommit = (next: GradingParams) => {
    onChangeParams(next);
  };

  const lutPct = Math.round((draftParams.lut_intensity ?? 0.65) * 100);

  return (
    <aside className="inspector" aria-label="照片检查器">
      {/* 0. PS 风格交互式直方图（与下方微调滑块与对比精修浮窗实时同步） */}
      <div className="insp-section" style={{ paddingTop: "10px", paddingBottom: "10px" }}>
        <InteractiveHistogram
          histogram={histogram}
          baselineParams={histogramBaseline}
          params={draftParams}
          preferOriginal={spacePeek}
          disabled={skipArtistic || spacePeek}
          disabledReason={
            spacePeek
              ? "按住 Space 看原图（只读）"
              : skipArtistic
                ? "截图/文档已启用免调色隔离"
                : undefined
          }
          onChangeParams={onChangeParams}
        />
      </div>

      {/* 1. Photo Info & Category Correction */}
      <div className="insp-section">
        <div className="photo-meta-head">
          <div style={{ minWidth: 0, flex: 1 }}>
            <div className="photo-name" title={filename}>{filename}</div>
            <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "2px" }}>
              {photo.category} · 置信度 {photo.confidence.toFixed(2)} · {photo.width}×{photo.height}
            </div>
          </div>
          <div style={{ display: "flex", gap: "5px", flexShrink: 0 }}>
            <button className="btn btn-sm" onClick={onOpenProtocol} title="查看真实 Grading JSON 与编译后的 .jsx 脚本">
              <span>{"{ } 协议/JSX"}</span>
            </button>
            {activeCard && (
              <button
                className="btn btn-sm"
                style={{ borderColor: "rgba(239,68,68,0.45)", color: "#fca5a5" }}
                onClick={() => onRequestDeleteCard(activeCard)}
                title="删除当前成品或原图"
              >
                <span>🗑 删除</span>
              </button>
            )}
          </div>
        </div>

        <div className="path-chip" title="物理磁盘相对路径（原图绝对只读）">
          <span>{photo.original_path}</span>
          <span style={{ color: "var(--emerald)", flexShrink: 0 }}>🔒 只读</span>
        </div>

        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", fontSize: "11.5px" }}>
          <span style={{ color: "var(--text-secondary)", whiteSpace: "nowrap" }}>所属物理分类</span>
          <select
            className="form-select"
            style={{ height: "27px", fontSize: "11.5px", flex: 1 }}
            value={photo.category}
            onChange={(e) => onChangeCategory(photo.id, e.target.value)}
            title="修改分类将触发物理目录移动与默认调色重修 (FR-104)"
          >
            <option value={pendingFolderName}>{pendingFolderName}</option>
            {categories.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
        </div>

        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: "11px" }}>
          <span style={{ color: "var(--text-secondary)", fontWeight: 600 }}>拍摄参数与 EXIF 信息</span>
          <div style={{ display: "flex", gap: "6px" }}>
            <button
              className="btn btn-sm"
              style={{ height: "22px", fontSize: "10.5px", padding: "0 7px" }}
              disabled={savingExif}
              onClick={async () => {
                setSavingExif(true);
                try {
                  await onReparseExif(photo.id);
                } finally {
                  setSavingExif(false);
                }
              }}
              title="重新读取原图 EXIF/XMP/文件名时间"
            >
              🔍 重新识别
            </button>
            <button
              className="btn btn-sm"
              style={{ height: "22px", fontSize: "10.5px", padding: "0 7px" }}
              onClick={() => {
                const c = photo.camera_info || {};
                setMetaDraft({
                  make: c.make || "",
                  model: c.model || "",
                  lens: c.lens || "",
                  aperture: c.aperture || "",
                  shutter_speed: c.shutter_speed || "",
                  iso: c.iso || "",
                  focal_length: c.focal_length || "",
                  focal_length_35mm: c.focal_length_35mm || "",
                  exif_taken_at: photo.exif_taken_at.replace("T", " ").slice(0, 19),
                });
                setEditingExif((v) => !v);
              }}
            >
              {editingExif ? "收起编辑" : "✏️ 手动填写"}
            </button>
          </div>
        </div>

        {editingExif ? (
          <div
            style={{
              background: "var(--bg-elevated)",
              border: "1px solid var(--border-strong)",
              borderRadius: "8px",
              padding: "9px",
              display: "flex",
              flexDirection: "column",
              gap: "7px",
            }}
          >
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "6px" }}>
              <div>
                <div className="exif-k">品牌 (Make)</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.make}
                  onChange={(e) => setMetaDraft({ ...metaDraft, make: e.target.value })}
                  placeholder="如 Sony / Xiaomi"
                />
              </div>
              <div>
                <div className="exif-k">型号 (Model)</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.model}
                  onChange={(e) => setMetaDraft({ ...metaDraft, model: e.target.value })}
                  placeholder="如 A7M4 / Xiaomi 17 Pro"
                />
              </div>
              <div>
                <div className="exif-k">镜头 (Lens)</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.lens}
                  onChange={(e) => setMetaDraft({ ...metaDraft, lens: e.target.value })}
                  placeholder="如 FE 35mm F1.4"
                />
              </div>
              <div>
                <div className="exif-k">物理焦距</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.focal_length}
                  onChange={(e) => setMetaDraft({ ...metaDraft, focal_length: e.target.value })}
                  placeholder="如 17mm"
                />
              </div>
              <div>
                <div className="exif-k">35mm 等效焦距</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.focal_length_35mm}
                  onChange={(e) => setMetaDraft({ ...metaDraft, focal_length_35mm: e.target.value })}
                  placeholder="如 115mm"
                />
              </div>
              <div>
                <div className="exif-k">光圈</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.aperture}
                  onChange={(e) => setMetaDraft({ ...metaDraft, aperture: e.target.value })}
                  placeholder="如 f/1.8"
                />
              </div>
              <div>
                <div className="exif-k">快门</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.shutter_speed}
                  onChange={(e) => setMetaDraft({ ...metaDraft, shutter_speed: e.target.value })}
                  placeholder="如 1/250s"
                />
              </div>
              <div>
                <div className="exif-k">ISO</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.iso}
                  onChange={(e) => setMetaDraft({ ...metaDraft, iso: e.target.value })}
                  placeholder="如 100"
                />
              </div>
              <div style={{ gridColumn: "1 / -1" }}>
                <div className="exif-k">拍摄时间</div>
                <input
                  className="form-input"
                  style={{ height: "27px", fontSize: "11.5px" }}
                  value={metaDraft.exif_taken_at}
                  onChange={(e) => setMetaDraft({ ...metaDraft, exif_taken_at: e.target.value })}
                  placeholder="2026-10-17 15:43:41"
                />
              </div>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "2px" }}>
              <span style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>仅写入索引库，原图保持只读</span>
              <div style={{ display: "flex", gap: "6px" }}>
                <button className="btn btn-sm" onClick={() => setEditingExif(false)}>取消</button>
                <button
                  className="btn btn-sm btn-primary"
                  disabled={savingExif}
                  onClick={async () => {
                    setSavingExif(true);
                    try {
                      await onUpdateMetadata(photo.id, metaDraft);
                      setEditingExif(false);
                    } finally {
                      setSavingExif(false);
                    }
                  }}
                >
                  {savingExif ? "保存中..." : "💾 保存"}
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="exif-grid">
            <div
              className="exif-cell"
              title={
                cam.software
                  ? `后期/导出软件: ${cam.software}`
                  : !cam.make && !cam.model
                    ? "文件未包含相机品牌/型号 EXIF（例如微信压缩转存已剥离）"
                    : undefined
              }
            >
              <div className="exif-k">机身 / 型号</div>
              <div className="exif-v">
                {(() => {
                  const mk = (cam.make || "").trim();
                  const md = (cam.model || "").trim();
                  if (mk && md) {
                    return md.toLowerCase().startsWith(mk.toLowerCase()) ? md : `${mk} ${md}`;
                  }
                  if (md || mk) return md || mk;
                  if (cam.software) {
                    const shortSw = cam.software.split(" ")[0];
                    return `无机身 (${shortSw})`;
                  }
                  return "无相机 EXIF";
                })()}
              </div>
            </div>
            <div className="exif-cell" title={cam.lens || undefined}>
              <div className="exif-k">镜头 / 焦距</div>
              <div className="exif-v">
                {(() => {
                  const fl = cam.focal_length?.trim();
                  const fl35 = cam.focal_length_35mm?.trim();
                  const focalStr = fl
                    ? fl35 && fl35 !== fl
                      ? `${fl} (等效 ${fl35})`
                      : fl
                    : fl35
                      ? `等效 ${fl35}`
                      : null;
                  return [cam.lens?.trim(), focalStr].filter(Boolean).join(" · ") || "—";
                })()}
              </div>
            </div>
            <div className="exif-cell">
              <div className="exif-k">参数</div>
              <div className="exif-v">
                {[cam.aperture, cam.shutter_speed, cam.iso ? `ISO ${cam.iso}` : null].filter(Boolean).join(" · ") || "—"}
              </div>
            </div>
            <div
              className="exif-cell"
              title={
                cam.date_source === "filename"
                  ? "已从文件名自动恢复拍摄时间"
                  : cam.date_source === "file_time"
                    ? "无 EXIF 时间，暂用文件时间兜底"
                    : "来自原图 EXIF 拍摄时间"
              }
            >
              <div className="exif-k">拍摄时间</div>
              <div className="exif-v">{photo.exif_taken_at.replace("T", " ").slice(0, 16)}</div>
            </div>
          </div>
        )}

        {photo.category === pendingFolderName && (
          <div className="triage-box">
            <div style={{ fontSize: "11.5px", fontWeight: 600, color: "#fbbf24" }}>
              ⚠️ 置信度低于阈值，等待人工纠偏
            </div>
            <div style={{ fontSize: "11px", color: "#cbd5e1" }}>
              可直接拖拽卡片至左侧分类，或点击下方快速归档（物理移动原图并联动重修）：
            </div>
            <div className="triage-actions">
              {categories
                .filter((c) => !c.hide_from_timeline)
                .map((c) => (
                  <button key={c.name} className="btn btn-sm" onClick={() => onChangeCategory(photo.id, c.name)}>
                    归档至「{c.name}」
                  </button>
                ))}
            </div>
          </div>
        )}
      </div>

      {/* 2. Dual Execution Engine */}
      <div className="insp-section">
        <div className="insp-title-row">
          <span className="insp-title">双模修图引擎</span>
          <button
            type="button"
            className={`status-pill ${envReady ? "ready" : "error"}`}
            style={{ height: "22px", fontSize: "10.5px", padding: "0 8px" }}
            onClick={onOpenEnvCheck}
            aria-haspopup="dialog"
            aria-label={`环境自检：${envReport?.badge_label || "探测中"}`}
          >
            {envReport?.badge_label || "探测中"}
          </button>
        </div>

        <div className="engine-switch">
          <button
            type="button"
            className={`engine-opt ${activeEngine === "builtin" ? "active-a" : ""}`}
            aria-pressed={activeEngine === "builtin"}
            onClick={() => onApplyPreset(activePreset, "builtin", aiAdaptEnabled)}
          >
            <div className="engine-opt-title">
              <span>⚡ 引擎 A</span>
              <span style={{ fontSize: "10px", fontFamily: "var(--font-mono)", color: "#93c5fd" }}>&lt;0.5s</span>
            </div>
            <div className="engine-opt-sub">OpenCV + 3D LUT 极速</div>
          </button>

          <button
            type="button"
            aria-pressed={activeEngine === "agent_ps"}
            className={`engine-opt ${activeEngine === "agent_ps" ? "active-b" : ""} ${
              !envReady ? "disabled" : ""
            }`}
            onClick={() => {
              if (!envReady) {
                onOpenEnvCheck();
              } else {
                onRunPsAgent();
              }
            }}
          >
            <div className="engine-opt-title">
              <span>Ps 引擎 B</span>
              <span style={{ fontSize: "10px", fontFamily: "var(--font-mono)", color: "var(--ps-blue)" }}>.jsx</span>
            </div>
            <div className="engine-opt-sub">{envReady ? "Agent 驱动 PS 精修" : "未就绪（点击自检或点下方触发降级演练）"}</div>
          </button>
        </div>

        {psRunning && (
          <div className="ps-lock-bar active">
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 600, color: "#7cc8ff" }}>
              <span>⏳ Desktop Agent 正在操作 Photoshop</span>
              <span style={{ fontFamily: "var(--font-mono)" }}>FR-303</span>
            </div>
            <div style={{ color: "#cbd5e1" }}>正在执行 .jsx 或校验降级护栏...</div>
            <div className="progress-track">
              <div className="progress-fill" style={{ width: "68%" }} />
            </div>
          </div>
        )}

        <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
          <button className="btn btn-ps" style={{ width: "100%" }} onClick={onRunPsAgent} disabled={psRunning}>
            <span>{envReady ? "🪄 调用 PS 创建非破坏图层 (.jsx 主通道)" : "🪄 试运行引擎 B（自动触发 FR-303 降级引擎 A）"}</span>
          </button>

          <div className="agent-gui-box">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: "11px" }}>
              <span style={{ fontWeight: 600, color: "#bae6fd" }}>🤖 AI + agent-desktop 视觉接管</span>
              <button
                className="btn btn-sm"
                style={{ height: "20px", fontSize: "10px", padding: "0 6px" }}
                onClick={onOpenEnvCheck}
                title="配置 Gemini / Ollama 模型与 agent-desktop 路径"
              >
                {agentConfig?.provider === "mock_demo"
                  ? "演练模式"
                  : agentConfig?.model || "配置模型"} ⚙️
              </button>
            </div>
            <input
              className="form-input"
              style={{ height: "27px", fontSize: "11px" }}
              value={agentInstruction}
              onChange={(e) => setAgentInstruction(e.target.value)}
              placeholder="如「Camera Raw 去雾并提亮阴影」(可选)"
            />
            <button
              className="btn btn-sm"
              style={{ width: "100%", borderColor: "rgba(56, 189, 248, 0.45)", color: "#7dd3fc" }}
              disabled={psRunning}
              onClick={() => onRunDesktopGuiAgent(agentInstruction)}
            >
              {psRunning ? "⏳ AI 正在观察屏幕并操作 PS..." : "🧭 启动 AI 全接管操作 PS (snapshot / click / press)"}
            </button>

            {agentSteps.length > 0 && (
              <div className="agent-trace-list">
                {agentSteps.map((st, idx) => (
                  <div key={`${st.step}-${idx}`} className={`agent-trace-item ${st.ok ? "" : "err"}`}>
                    <div style={{ display: "flex", justifyContent: "space-between", color: st.ok ? "#7dd3fc" : "#fca5a5", fontWeight: 600 }}>
                      <span>
                        #{st.step} [{st.action}] {st.simulated ? "· 演练" : ""}
                      </span>
                      <span>{st.ok ? "✓" : "✕"}</span>
                    </div>
                    {st.thought && <div style={{ color: "#e2e8f0" }}>{st.thought}</div>}
                    <div style={{ color: "var(--text-muted)", fontFamily: "var(--font-mono)", fontSize: "10px" }}>
                      {st.target}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {activePsdPath && (
            <button
              className="btn"
              style={{ width: "100%", borderColor: "rgba(49,168,255,0.45)", color: "#7cc8ff" }}
              onClick={() => onOpenPsd(photo.id)}
            >
              <span>📂 在 Photoshop 中继续精修 ({activePsdPath.split("/").pop()})</span>
            </button>
          )}
        </div>
      </div>

      {/* 3. Presets FR-201 */}
      <div className="insp-section">
        <div className="insp-title-row">
          <span className="insp-title">调色方案库 (FR-201)</span>
          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            {!skipArtistic && (
              <button
                className="btn btn-sm"
                style={{ height: "21px", fontSize: "10px", padding: "0 6px" }}
                onClick={() => onBatchApplyPreset(activePreset)}
                title="将当前调色方案应用到当前视图所有照片"
              >
                批量套用
              </button>
            )}
            <span style={{ fontSize: "10.5px", color: "var(--text-muted)" }}>
              {isGrading ? "渲染中..." : renderElapsedMs !== null ? `OpenCV · ${Math.round(renderElapsedMs)}ms` : "Engine A"}
            </span>
          </div>
        </div>

        {skipArtistic ? (
          <div className="screenshot-guard-card">
            <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>🛡️ 截图与文档保护模式已激活</div>
            <div>依据 FR-103，系统已自动跳过艺术滤镜调色，仅保留轻度锐化与原色还原。</div>
            <button className="btn btn-sm" onClick={onOverrideScreenshot}>
              仍要手动调色
            </button>
          </div>
        ) : (
          <div className="preset-grid">
            {presets.map((preset) => (
              <div
                key={preset.id}
                role="button"
                tabIndex={0}
                aria-pressed={activePreset === preset.id}
                aria-label={`调色方案 ${preset.name}`}
                className={`preset-card ${activePreset === preset.id ? "active" : ""}`}
                onClick={() => onApplyPreset(preset.id, targetEngine, aiAdaptEnabled)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onApplyPreset(preset.id, targetEngine, aiAdaptEnabled);
                  }
                }}
              >
                <img
                  className="preset-preview"
                  src={getPresetPreviewUrl(preset.id, photo.id)}
                  alt={preset.name}
                />
                <div className="preset-info">
                  <div className="preset-name">
                    <span>{preset.name}</span>
                    {activePreset === preset.id && <span style={{ color: "var(--accent-text)" }}>●</span>}
                  </div>
                  <div className="preset-desc" title={preset.description}>
                    {preset.description}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 4. AI Dynamic Params FR-202 */}
      {!skipArtistic && (
        <div className="insp-section">
          <div className="insp-title-row">
            <span className="insp-title">✨ AI 动态算参 (FR-202)</span>
            <label className="switch" title="开启后基于直方图、色温及 YuNet 人脸掩码自动补偿参数">
              <input
                type="checkbox"
                aria-label="AI 动态算参"
                checked={aiAdaptEnabled}
                onChange={(e) => {
                  const val = e.target.checked;
                  setAiAdaptEnabled(val);
                  onApplyPreset(activePreset, targetEngine, val);
                }}
              />
              <span className="switch-slider" />
            </label>
          </div>

          <div className="ai-card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontWeight: 600, color: "#c7d2fe" }}>
                {aiAdaptEnabled ? "智能直方图与肤色保护已启用" : "已切换为固定预设基准参数"}
              </span>
              <button
                className="btn btn-sm"
                style={{ height: "22px", fontSize: "10.5px" }}
                onClick={() => {
                  setAiAdaptEnabled(true);
                  onApplyPreset(activePreset, targetEngine, true);
                }}
              >
                重新算参
              </button>
            </div>
            <div className="ai-notes">
              {draftParams.ai_notes && draftParams.ai_notes.length > 0
                ? draftParams.ai_notes.map((n, i) => <div key={i}>• {n}</div>)
                : "• 当前曝光与直方图分布均衡，沿用预设基准曲线与肤色保护。"}
            </div>
          </div>
        </div>
      )}

      {/* 5. Fine-Tuning Sliders */}
      {!skipArtistic && (
        <div className="insp-section">
          <div className="insp-title-row">
            <span className="insp-title">基础微调参数</span>
            <button
              className="btn btn-sm"
              style={{ height: "22px", fontSize: "10.5px" }}
              onClick={() => onApplyPreset(activePreset, targetEngine, aiAdaptEnabled)}
            >
              重置默认
            </button>
          </div>
          <div className="slider-list">
            {SLIDERS.map((s) => {
              const val = Number(draftParams[s.key] ?? 0);
              return (
                <div key={s.key} className="slider-row">
                  <div className="slider-head">
                    <span className="slider-label">{s.label}</span>
                    <span className="slider-val">{s.fmt(val)}</span>
                  </div>
                  <input
                    type="range"
                    aria-label={s.label}
                    min={s.min}
                    max={s.max}
                    step={s.step}
                    value={val}
                    onChange={(e) => {
                      const next = { ...draftParams, [s.key]: parseFloat(e.target.value) };
                      scheduleSliderCommit(next);
                    }}
                  />
                </div>
              );
            })}
            <div className="slider-row">
              <div className="slider-head">
                <span className="slider-label">3D LUT 混合强度</span>
                <span className="slider-val">{lutPct}%</span>
              </div>
              <input
                type="range"
                aria-label="3D LUT 混合强度"
                min={0}
                max={100}
                step={1}
                value={lutPct}
                onChange={(e) => {
                  const next = { ...draftParams, lut_intensity: parseFloat(e.target.value) / 100 };
                  scheduleSliderCommit(next);
                }}
              />
            </div>
          </div>
        </div>
      )}
    </aside>
  );
};
