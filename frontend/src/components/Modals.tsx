import React, { useCallback, useEffect, useMemo, useState } from "react";
import QRCode from "qrcode";
import {
  api,
  getApiBase,
  getConfiguredServerUrl,
  setAuthToken,
  setStoredLanToken,
  setStoredServerUrl,
  testServerConnection,
} from "../services/api";
import {
  buildMobilePairingUrl,
  formatCountdown,
  guessDefaultDeviceName,
  parsePairingInput,
} from "../utils/pairing";
import { useDialogA11y } from "../hooks/useDialogA11y";
import { MobileQrScanner } from "./MobileQrScanner";
import type {
  AgentConfigUpdatePayload,
  AgentProvider,
  AgentPublicConfig,
  AppConfig,
  CategoryRule,
  EngineType,
  EnvCheckReport,
  GalleryCardItem,
  HealthResponse,
  LanDeviceSession,
  LanPairingCreateResponse,
  LanPairingExchangeResponse,
  PhotoRecord,
  PresetCard,
  ProtocolResponse,
} from "../types/pixelflow";

/* --------------------------------------------------------------------------
 * Modal 1: FR-300 Environment Check & AI Agent Config
 * -------------------------------------------------------------------------- */
export const EnvCheckModal: React.FC<{
  open: boolean;
  report: EnvCheckReport | null;
  agentConfig: AgentPublicConfig | null;
  onClose: () => void;
  onRefresh: () => void;
  onOpenSettingsUri: (uri: string) => void;
  onSaveAgentConfig: (payload: AgentConfigUpdatePayload) => Promise<void>;
  onTestAgentVlm: () => Promise<{ ok: boolean; provider: string; model: string; detail: string }>;
}> = ({
  open,
  report,
  agentConfig,
  onClose,
  onRefresh,
  onOpenSettingsUri,
  onSaveAgentConfig,
  onTestAgentVlm,
}) => {
  const [provider, setProvider] = useState<AgentProvider>("gemini");
  const [model, setModel] = useState("gemini-2.5-flash");
  const [baseUrl, setBaseUrl] = useState("https://generativelanguage.googleapis.com/v1beta");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [agentPath, setAgentPath] = useState("");
  const [psPath, setPsPath] = useState("");
  const [useScreenshots, setUseScreenshots] = useState(true);
  const [headedMode, setHeadedMode] = useState(true);
  const [maxSteps, setMaxSteps] = useState(16);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(null);

  useEffect(() => {
    if (!open || !agentConfig) return;
    setProvider(agentConfig.provider);
    setModel(agentConfig.model);
    setBaseUrl(agentConfig.base_url);
    setApiKeyInput("");
    setAgentPath(agentConfig.agent_desktop_path);
    setPsPath(agentConfig.photoshop_path);
    setUseScreenshots(agentConfig.use_screenshots);
    setHeadedMode(agentConfig.headed_mode);
    setMaxSteps(agentConfig.max_steps);
    setTestResult(null);
  }, [open, agentConfig]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  const activeGuidance = agentConfig?.hardware_guidance?.find((g) => g.id === provider);

  const handleProviderChange = (next: AgentProvider) => {
    setProvider(next);
    const defaults = agentConfig?.provider_defaults?.[next];
    if (defaults) {
      setModel(defaults.model);
      setBaseUrl(defaults.base_url);
    }
    setTestResult(null);
  };

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-env-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-env-title">
            <span>🛡️ FR-300 环境自检与 AI + agent-desktop 接管配置</span>
            {report && <span className="mini-badge">耗时 {report.elapsed_ms}ms (&lt; 300ms)</span>}
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body" style={{ maxHeight: "72vh", overflowY: "auto" }}>
          {!report ? (
            <div>正在探测本地环境...</div>
          ) : (
            <>
              <div className="check-card">
                <div>
                  <div style={{ fontWeight: 600 }}>1. agent-desktop 桌面自动化代理组件</div>
                  <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                    {report.agent_desktop.installed
                      ? `已检测到 ${report.agent_desktop.version || ""} (${report.agent_desktop.path || report.agent_desktop.channel})`
                      : "未检测到可执行文件，可在下方手动指定路径，或使用「无 Key 演练模式」演示轨迹"}
                  </div>
                </div>
                <span className={`status-pill ${report.agent_desktop.installed ? "ready" : "error"}`} style={{ height: "24px" }}>
                  {report.agent_desktop.installed ? "✓ 已就绪" : "未安装"}
                </span>
              </div>

              <div className="check-card">
                <div>
                  <div style={{ fontWeight: 600 }}>2. 宿主修图软件探测 (Photoshop / Darktable)</div>
                  <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                    {report.host_apps.map((h) => (
                      <div key={h.name}>
                        {h.name}: {h.installed ? `已安装 (${h.version || h.path})` : "未安装"}
                      </div>
                    ))}
                  </div>
                </div>
                <span className={`status-pill ${report.preferred_host ? "ready" : "warn"}`} style={{ height: "24px" }}>
                  {report.preferred_host ? `✓ ${report.preferred_host.name}` : "未检测到宿主"}
                </span>
              </div>

              <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch" }}>
                <div style={{ fontWeight: 600 }}>3. 系统权限自检 ({report.platform})</div>
                {report.permissions.map((perm) => (
                  <div
                    key={perm.key}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "10px",
                      paddingTop: "6px",
                      borderTop: "1px solid var(--border-subtle)",
                    }}
                  >
                    <div>
                      <div style={{ fontSize: "12px", fontWeight: 500 }}>{perm.label}</div>
                      <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{perm.detail}</div>
                    </div>
                    {perm.status === "denied" && perm.settings_uri ? (
                      <button
                        className="btn btn-sm"
                        style={{ borderColor: "var(--amber)", color: "#fbbf24" }}
                        onClick={() => onOpenSettingsUri(perm.settings_uri!)}
                      >
                        打开系统设置授权
                      </button>
                    ) : (
                      <span
                        className={`status-pill ${perm.status === "granted" ? "ready" : "warn"}`}
                        style={{ height: "22px", fontSize: "10.5px" }}
                      >
                        {perm.status}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </>
          )}

          {/* VLM & Custom Binary Configuration */}
          <div
            style={{
              background: "var(--bg-elevated)",
              border: "1px solid var(--border-strong)",
              borderRadius: "10px",
              padding: "12px",
              display: "flex",
              flexDirection: "column",
              gap: "10px",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontWeight: 600, fontSize: "12.5px" }}>
                4. VLM 大模型大脑与自定义路径（存本地 `.pixelflow/agent_config.json`，不提交 Git）
              </span>
              {agentConfig?.has_api_key && (
                <span className="mini-badge">
                  Key: {agentConfig.api_key_masked} ({agentConfig.key_source})
                </span>
              )}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
              <div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>AI 模型大脑提供方</div>
                <select
                  className="form-select"
                  value={provider}
                  onChange={(e) => handleProviderChange(e.target.value as AgentProvider)}
                >
                  <option value="gemini">Google Gemini 原生 API（推荐 · 零本地显存）</option>
                  <option value="ollama">本地 Ollama（16GB + RTX 3050 Ti 4GB 推荐 qwen3-vl:2b）</option>
                  <option value="openai_compat">OpenAI 兼容接口（千问 VL / OpenAI / OneAPI）</option>
                  <option value="mock_demo">无 Key 演练模式（完整模拟 Agent 步进轨迹）</option>
                </select>
              </div>
              <div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>模型名称 (Model)</div>
                <input
                  className="form-input"
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  disabled={provider === "mock_demo"}
                  placeholder="gemini-2.5-flash / qwen3-vl:2b"
                />
              </div>
            </div>

            {activeGuidance && (
              <div
                style={{
                  fontSize: "11px",
                  color: "#cbd5e1",
                  background: "rgba(59, 130, 246, 0.08)",
                  border: "1px solid rgba(59, 130, 246, 0.24)",
                  borderRadius: "7px",
                  padding: "7px 9px",
                }}
              >
                <strong>💡 硬件与选型建议：</strong>
                {activeGuidance.note}
              </div>
            )}

            {provider !== "mock_demo" && (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px" }}>
                <div>
                  <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>接口 Base URL</div>
                  <input
                    className="form-input"
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder="https://generativelanguage.googleapis.com/v1beta"
                  />
                </div>
                <div>
                  <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>
                    API Key {agentConfig?.has_api_key ? "（留空保持已保存的 Key）" : "（Ollama 可留空）"}
                  </div>
                  <input
                    type="password"
                    className="form-input"
                    value={apiKeyInput}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                    placeholder={agentConfig?.has_api_key ? `已配置 ${agentConfig.api_key_masked}` : "粘贴 Gemini 或 OpenAI Key"}
                  />
                </div>
              </div>
            )}

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 110px", gap: "10px" }}>
              <div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>自定义 agent-desktop 路径</div>
                <input
                  className="form-input"
                  value={agentPath}
                  onChange={(e) => setAgentPath(e.target.value)}
                  placeholder="留空自动从 PATH / npm 探测"
                />
              </div>
              <div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>自定义 Photoshop 路径</div>
                <input
                  className="form-input"
                  value={psPath}
                  onChange={(e) => setPsPath(e.target.value)}
                  placeholder="留空自动从系统目录/注册表探测"
                />
              </div>
              <div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)", marginBottom: "4px" }}>最大交互步数</div>
                <input
                  type="number"
                  min={3}
                  max={50}
                  className="form-input"
                  value={maxSteps}
                  onChange={(e) => setMaxSteps(Math.max(3, Math.min(50, Number(e.target.value) || 16)))}
                />
              </div>
            </div>

            <div style={{ display: "flex", gap: "18px", flexWrap: "wrap", fontSize: "11.5px" }}>
              <label style={{ display: "flex", alignItems: "center", gap: "6px", cursor: "pointer" }}>
                <input type="checkbox" checked={useScreenshots} onChange={(e) => setUseScreenshots(e.target.checked)} />
                附带屏幕截图给多模态 VLM 定位界面
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: "6px", cursor: "pointer" }}>
                <input type="checkbox" checked={headedMode} onChange={(e) => setHeadedMode(e.target.checked)} />
                使用可视前台点击 (`--headed`，推荐 Photoshop)
              </label>
            </div>

            {testResult && (
              <div
                style={{
                  fontSize: "11.5px",
                  padding: "6px 9px",
                  borderRadius: "6px",
                  background: testResult.ok ? "rgba(16, 185, 129, 0.14)" : "rgba(239, 68, 68, 0.14)",
                  border: `1px solid ${testResult.ok ? "rgba(16, 185, 129, 0.4)" : "rgba(239, 68, 68, 0.4)"}`,
                  color: testResult.ok ? "#6ee7b7" : "#fca5a5",
                }}
              >
                {testResult.ok ? "✓ " : "✕ "}
                {testResult.detail}
              </div>
            )}
          </div>
        </div>

        <div className="modal-footer">
          <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
            主通道优先走 `.jsx`；触发全接管或弹窗阻塞时调用 VLM + `agent-desktop`。
          </div>
          <div style={{ display: "flex", gap: "8px" }}>
            <button
              className="btn"
              disabled={saving || testing}
              onClick={async () => {
                setSaving(true);
                try {
                  await onSaveAgentConfig({
                    provider,
                    model,
                    base_url: baseUrl,
                    api_key: apiKeyInput.trim() || undefined,
                    agent_desktop_path: agentPath,
                    photoshop_path: psPath,
                    use_screenshots: useScreenshots,
                    headed_mode: headedMode,
                    max_steps: maxSteps,
                  });
                  setApiKeyInput("");
                  setTesting(true);
                  const res = await onTestAgentVlm();
                  setTestResult(res);
                } finally {
                  setSaving(false);
                  setTesting(false);
                }
              }}
            >
              {testing ? "⏳ 检测模型..." : "🧪 保存并测试模型"}
            </button>
            <button className="btn" onClick={onRefresh} disabled={saving}>
              🔄 重新探测组件
            </button>
            <button
              className="btn btn-primary"
              disabled={saving}
              onClick={async () => {
                setSaving(true);
                try {
                  await onSaveAgentConfig({
                    provider,
                    model,
                    base_url: baseUrl,
                    api_key: apiKeyInput.trim() || undefined,
                    agent_desktop_path: agentPath,
                    photoshop_path: psPath,
                    use_screenshots: useScreenshots,
                    headed_mode: headedMode,
                    max_steps: maxSteps,
                  });
                  setApiKeyInput("");
                  onClose();
                } finally {
                  setSaving(false);
                }
              }}
            >
              {saving ? "保存中..." : "💾 保存配置"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

/* --------------------------------------------------------------------------
 * Modal 2: FR-105 Category & Threshold Config
 * -------------------------------------------------------------------------- */
export const CategoryConfigModal: React.FC<{
  open: boolean;
  config: AppConfig | null;
  presets: PresetCard[];
  onClose: () => void;
  onUpdateThreshold: (val: number) => void;
  onUpsertCategory: (rule: CategoryRule) => void;
  onDeleteCategory: (name: string) => void;
  onReclassifyAll?: (syncBuiltinPrompts: boolean) => Promise<void>;
}> = ({
  open,
  config,
  presets,
  onClose,
  onUpdateThreshold,
  onUpsertCategory,
  onDeleteCategory,
  onReclassifyAll,
}) => {
  const [threshold, setThreshold] = useState(0.45);
  const [newName, setNewName] = useState("");
  const [newFolder, setNewFolder] = useState("");
  const [newPrompts, setNewPrompts] = useState("");
  const [newPreset, setNewPreset] = useState("airy_japanese");
  const [reclassifying, setReclassifying] = useState(false);

  useEffect(() => {
    if (config) setThreshold(config.confidence_threshold);
  }, [config]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open || !config) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-category-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-category-title">⚙️ 自定义分类规则与置信度配置 (FR-105 · config.yaml)</div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body">
          <div className="check-card">
            <div>
              <div style={{ fontWeight: 600, fontSize: "13px" }}>待确认分流置信度阈值 (FR-102)</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                SigLIP2 置信度低于此阈值的照片将自动隔离至 <code>{config.pending_folder}/</code> 等待纠偏
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: "10px", minWidth: "210px" }}>
              <input
                type="range"
                min="0.25"
                max="0.75"
                step="0.01"
                value={threshold}
                onChange={(e) => setThreshold(parseFloat(e.target.value))}
                onMouseUp={() => onUpdateThreshold(threshold)}
              />
              <span style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>{threshold.toFixed(2)}</span>
              <button className="btn btn-sm" onClick={() => onUpdateThreshold(threshold)}>应用</button>
            </div>
          </div>

          <table className="table">
            <thead>
              <tr>
                <th>分类名称</th>
                <th>物理目录</th>
                <th>匹配提示词 (中/英)</th>
                <th>默认预设</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {config.categories.map((cat) => (
                <tr key={cat.name}>
                  <td><strong>{cat.name}</strong></td>
                  <td><code>{cat.use_year_month ? `YYYY-MM/${cat.folder_name}/` : `${cat.folder_name}/`}</code></td>
                  <td style={{ maxWidth: "220px", overflow: "hidden", textOverflow: "ellipsis" }}>
                    <code style={{ color: "#94a3b8" }}>{cat.prompts.join("; ")}</code>
                  </td>
                  <td>
                    <select
                      className="form-select"
                      style={{ height: "27px", fontSize: "11.5px" }}
                      value={cat.default_preset}
                      onChange={(e) => onUpsertCategory({ ...cat, default_preset: e.target.value })}
                    >
                      {presets.map((p) => (
                        <option key={p.id} value={p.id}>{p.name}</option>
                      ))}
                      <option value="screenshot_clean">免艺术滤镜锐化</option>
                    </select>
                  </td>
                  <td>
                    {!cat.builtin ? (
                      <button className="btn btn-sm" onClick={() => onDeleteCategory(cat.name)}>删除</button>
                    ) : (
                      <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>内置</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-subtle)", borderRadius: "9px", padding: "12px" }}>
            <div style={{ fontWeight: 600, marginBottom: "8px", fontSize: "12.5px" }}>
              + 新增自定义分类（写入 config.yaml 后立即生效）
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1.5fr 1fr auto", gap: "8px", alignItems: "end" }}>
              <div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)", marginBottom: "3px" }}>分类名称</div>
                <input className="form-input" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="如：萌宠" />
              </div>
              <div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)", marginBottom: "3px" }}>物理目录</div>
                <input className="form-input" value={newFolder} onChange={(e) => setNewFolder(e.target.value)} placeholder="如：萌宠" />
              </div>
              <div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)", marginBottom: "3px" }}>提示词（逗号分隔）</div>
                <input
                  className="form-input"
                  value={newPrompts}
                  onChange={(e) => setNewPrompts(e.target.value)}
                  placeholder="cute pet cat dog, 可爱宠物"
                />
              </div>
              <div>
                <div style={{ fontSize: "10.5px", color: "var(--text-muted)", marginBottom: "3px" }}>默认预设</div>
                <select className="form-select" value={newPreset} onChange={(e) => setNewPreset(e.target.value)}>
                  {presets.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
              </div>
              <button
                className="btn btn-primary"
                onClick={() => {
                  const cleanName = newName.trim();
                  if (!cleanName) return;
                  const prompts = newPrompts
                    .split(/[,，]/)
                    .map((s) => s.trim())
                    .filter(Boolean);
                  onUpsertCategory({
                    name: cleanName,
                    folder_name: newFolder.trim() || cleanName,
                    prompts: prompts.length ? prompts : [cleanName],
                    default_preset: newPreset,
                    use_year_month: true,
                    hide_from_timeline: false,
                    skip_artistic_grading: false,
                    builtin: false,
                  });
                  setNewName("");
                  setNewFolder("");
                  setNewPrompts("");
                }}
              >
                添加
              </button>
            </div>
          </div>
        </div>

        <div className="modal-footer">
          <span style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>实时同步至 <code>.pixelflow/config.yaml</code></span>
          <div style={{ display: "flex", gap: "8px" }}>
            {onReclassifyAll && (
              <button
                className="btn"
                disabled={reclassifying}
                onClick={async () => {
                  setReclassifying(true);
                  try {
                    await onReclassifyAll(true);
                  } finally {
                    setReclassifying(false);
                  }
                }}
                title="同步内置推荐提示词并重算全库未锁定照片分类（跳过已手动纠偏照片）"
              >
                {reclassifying ? "⏳ 重算中..." : "🧠 同步提示词并重算分类"}
              </button>
            )}
            <button className="btn btn-primary" onClick={onClose}>关闭</button>
          </div>
        </div>
      </div>
    </div>
  );
};

/* --------------------------------------------------------------------------
 * Modal 3: FR-403 Batch Export
 * -------------------------------------------------------------------------- */
export const BatchExportModal: React.FC<{
  open: boolean;
  targetPhotoIds: string[];
  defaultOutputDir: string;
  isExporting: boolean;
  onClose: () => void;
  onStartExport: (opts: {
    photoIds: string[];
    outputDir: string;
    maxDimension: number | null;
    jpegQuality: number;
    preserveExif: boolean;
  }) => void;
}> = ({ open, targetPhotoIds, defaultOutputDir, isExporting, onClose, onStartExport }) => {
  const [outputDir, setOutputDir] = useState(defaultOutputDir);
  const [maxDimStr, setMaxDimStr] = useState("full");
  const [quality, setQuality] = useState(94);
  const [preserveExif, setPreserveExif] = useState(true);

  useEffect(() => {
    setOutputDir(defaultOutputDir);
  }, [defaultOutputDir]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-export-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-export-title">📤 批量导出高清成片 (FR-403)</div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body">
          <div className="check-card">
            <div>
              <div style={{ fontWeight: 600 }}>待导出照片：{targetPhotoIds.length} 张</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                按当前 `Grading JSON` 全尺寸/指定分辨率重新渲染导出，原图始终只读
              </div>
            </div>
            <span className="mini-badge">Engine A 极速导出</span>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "12px" }}>
            <div>
              <div style={{ fontSize: "11.5px", color: "var(--text-secondary)", marginBottom: "4px" }}>目标导出目录</div>
              <input className="form-input" value={outputDir} onChange={(e) => setOutputDir(e.target.value)} />
            </div>
            <div>
              <div style={{ fontSize: "11.5px", color: "var(--text-secondary)", marginBottom: "4px" }}>输出分辨率</div>
              <select className="form-select" value={maxDimStr} onChange={(e) => setMaxDimStr(e.target.value)}>
                <option value="full">原图全尺寸 (24MP &lt; 0.5s/张)</option>
                <option value="2048">长边 2048px (社交分享)</option>
                <option value="1920">1080P 高清 (长边 1920px)</option>
              </select>
            </div>
          </div>

          <div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "11.5px", marginBottom: "4px" }}>
              <span style={{ color: "var(--text-secondary)" }}>JPG 压缩质量</span>
              <span style={{ fontFamily: "var(--font-mono)" }}>{quality}%</span>
            </div>
            <input type="range" min={60} max={100} value={quality} onChange={(e) => setQuality(Number(e.target.value))} />
          </div>

          <label style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "12px", cursor: "pointer" }}>
            <input type="checkbox" checked={preserveExif} onChange={(e) => setPreserveExif(e.target.checked)} />
            保留 EXIF 拍摄元数据（自动重置 Orientation 防旋转错位）
          </label>
        </div>

        <div className="modal-footer">
          <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>将输出至独立文件夹，严禁写入图库隐藏区</span>
          <div style={{ display: "flex", gap: "8px" }}>
            <button className="btn" onClick={onClose}>取消</button>
            <button
              className="btn btn-primary"
              disabled={isExporting || targetPhotoIds.length === 0}
              onClick={() =>
                onStartExport({
                  photoIds: targetPhotoIds,
                  outputDir,
                  maxDimension: maxDimStr === "full" ? null : Number(maxDimStr),
                  jpegQuality: quality,
                  preserveExif,
                })
              }
            >
              {isExporting ? "⏳ 正在导出..." : "开始批量导出"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

/* --------------------------------------------------------------------------
 * Modal 4: FR-203 & FR-302 Protocol & JSX Inspector
 * -------------------------------------------------------------------------- */
export const ProtocolModal: React.FC<{
  open: boolean;
  photo: PhotoRecord | null;
  engine?: EngineType | null;
  onClose: () => void;
  onCopy: (msg: string) => void;
}> = ({ open, photo, engine, onClose, onCopy }) => {
  const [tab, setTab] = useState<"json" | "jsx">("json");
  const [protocol, setProtocol] = useState<ProtocolResponse | null>(null);

  useEffect(() => {
    if (!open || !photo) return;
    api
      .getPhotoProtocol(photo.id, engine ?? undefined)
      .then(setProtocol)
      .catch(() => setProtocol(null));
  }, [open, photo?.id, engine, photo?.updated_at]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  const content = !protocol
    ? "加载中..."
    : tab === "json"
      ? JSON.stringify(protocol.grading_json, null, 2)
      : protocol.jsx_script;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-protocol-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-protocol-title">
            <span>{"{ } 统一调色契约与 PS ExtendScript 编译器"}</span>
            <span className="mini-badge">FR-203 &amp; FR-302</span>
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <div className="segmented">
              <button className={`seg-btn ${tab === "json" ? "active" : ""}`} onClick={() => setTab("json")}>
                Grading JSON (双引擎唯一输入)
              </button>
              <button className={`seg-btn ${tab === "jsx" ? "active" : ""}`} onClick={() => setTab("jsx")}>
                编译产物 .jsx (后端真实编译)
              </button>
            </div>
            <button
              className="btn btn-sm"
              onClick={() => {
                navigator.clipboard?.writeText(content);
                onCopy(tab === "json" ? "Grading JSON 已复制" : "ExtendScript .jsx 已复制");
              }}
            >
              📋 复制内容
            </button>
          </div>
          <pre className="code-block">{content}</pre>
        </div>

        <div className="modal-footer">
          <span style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
            由后端 `compile_grading_to_jsx()` 实时编译生成，内含原图只读防覆盖护栏
          </span>
          <button className="btn btn-primary" onClick={onClose}>关闭</button>
        </div>
      </div>
    </div>
  );
};

/* --------------------------------------------------------------------------
 * Modal 5: Workspace Tree & Root Switcher
 * -------------------------------------------------------------------------- */
export const WorkspaceTreeModal: React.FC<{
  open: boolean;
  libraryRoot: string;
  selectedPhoto: PhotoRecord | null;
  onClose: () => void;
  onSwitchWorkspace: (newRoot: string) => void;
}> = ({ open, libraryRoot, selectedPhoto, onClose, onSwitchWorkspace }) => {
  const [treeText, setTreeText] = useState("加载目录树中...");
  const [rootInput, setRootInput] = useState(libraryRoot);

  useEffect(() => {
    setRootInput(libraryRoot);
    if (!open) return;
    api
      .getWorkspaceTree()
      .then((res) => setTreeText(res.tree_text))
      .catch(() => setTreeText("无法读取目录树"));
  }, [open, libraryRoot, selectedPhoto?.updated_at]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-tree-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-tree-title">📁 本地物理目录直管规范 (PRD 2.2) &amp; 工作区切换</div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body">
          <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            <input
              className="form-input"
              value={rootInput}
              onChange={(e) => setRootInput(e.target.value)}
              placeholder="输入或粘贴本地图库根目录路径..."
            />
            <button
              className="btn btn-primary"
              onClick={() => {
                if (rootInput.trim()) onSwitchWorkspace(rootInput.trim());
              }}
            >
              切换并扫描图库
            </button>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1.1fr 1fr", gap: "12px" }}>
            <div>
              <div style={{ fontSize: "12px", fontWeight: 600, marginBottom: "6px" }}>真实物理目录树</div>
              <pre className="code-block" style={{ maxHeight: "320px" }}>{treeText}</pre>
            </div>
            <div>
              <div style={{ fontSize: "12px", fontWeight: 600, marginBottom: "6px" }}>当前照片 SQLite 记录</div>
              <pre className="code-block" style={{ maxHeight: "320px" }}>
                {selectedPhoto
                  ? JSON.stringify(
                      {
                        id: selectedPhoto.id,
                        original_path: selectedPhoto.original_path,
                        thumb_path: selectedPhoto.thumb_path,
                        render_path: selectedPhoto.render_path,
                        psd_path: selectedPhoto.psd_path,
                        category: selectedPhoto.category,
                        confidence: selectedPhoto.confidence,
                        active_preset: selectedPhoto.active_preset,
                        active_engine: selectedPhoto.active_engine,
                        exif_taken_at: selectedPhoto.exif_taken_at,
                      },
                      null,
                      2
                    )
                  : "暂无选中照片"}
              </pre>
            </div>
          </div>
        </div>

        <div className="modal-footer">
          <span style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
            原图保持只读，缩略图、成片、SQLite 均隔离存放于 `.pixelflow/`
          </span>
          <button className="btn btn-primary" onClick={onClose}>关闭</button>
        </div>
      </div>
    </div>
  );
};

/* --------------------------------------------------------------------------
 * Modal 6: Delete Render Variant or Full Photo (with Original Disk Option)
 * -------------------------------------------------------------------------- */
export const DeleteConfirmModal: React.FC<{
  card: GalleryCardItem | null;
  isDeleting: boolean;
  onClose: () => void;
  onDeleteRenderOnly: (photoId: string, engine: EngineType) => void;
  onDeletePhoto: (photoId: string, deleteOriginal: boolean) => void;
}> = ({ card, isDeleting, onClose, onDeleteRenderOnly, onDeletePhoto }) => {
  const dialogRef = useDialogA11y<HTMLDivElement>(Boolean(card), onClose);

  if (!card) return null;

  const { photo, engine } = card;
  const filename = photo.original_path.split("/").pop() || photo.original_path;
  const engineLabel =
    engine === "agent_ps" ? "Ps 引擎 B (.psd + 预览)" : engine === "builtin" ? "引擎 A (内置成品)" : "无生成成品";

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !isDeleting && onClose()}>
      <div
        className="modal"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="pf-delete-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-delete-title">
            <span>🗑 删除确认</span>
            <span className={`mini-badge ${engine === "agent_ps" ? "ps" : engine === "builtin" ? "engine-a" : "raw-only"}`}>
              {engineLabel}
            </span>
          </div>
          <button type="button" className="modal-close" onClick={onClose} disabled={isDeleting} aria-label="关闭弹窗">
            ×
          </button>
        </div>

        <div className="modal-body">
          <div className="check-card">
            <div>
              <div style={{ fontWeight: 600 }}>{filename}</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-secondary)", marginTop: "2px" }}>
                原图路径：<code>{photo.original_path}</code>
              </div>
            </div>
            <span className="mini-badge">{photo.category}</span>
          </div>

          <div style={{ fontSize: "12px", color: "var(--text-secondary)", lineHeight: 1.6 }}>
            {engine !== null ? (
              <>
                你可以选择<strong>仅删除当前引擎的生成成品</strong>（仅移除 `.pixelflow/` 内的渲染图
                {engine === "agent_ps" ? "与 .psd/.jsx 工程文件" : ""}，磁盘原图及其他引擎成品均保留），
                或者<strong>连同本地原图一起彻底删除</strong>。
              </>
            ) : (
              <>该照片当前没有任何已生成的调色成品。你可以仅将其移出图库索引，或连同本地磁盘上的原始文件一起彻底删除。</>
            )}
          </div>
        </div>

        <div className="modal-footer" style={{ flexWrap: "wrap", gap: "8px" }}>
          <button className="btn" onClick={onClose} disabled={isDeleting}>
            取消
          </button>
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            {engine !== null ? (
              <button
                className="btn btn-primary"
                disabled={isDeleting}
                onClick={() => onDeleteRenderOnly(photo.id, engine)}
              >
                {isDeleting ? "处理中..." : `仅删除「${engine === "agent_ps" ? "引擎 B" : "引擎 A"}」成品（保留原图）`}
              </button>
            ) : (
              <button
                className="btn btn-primary"
                disabled={isDeleting}
                onClick={() => onDeletePhoto(photo.id, false)}
              >
                {isDeleting ? "处理中..." : "移出图库索引（保留原图）"}
              </button>
            )}
            <button
              className="btn"
              style={{
                background: "rgba(220, 38, 38, 0.22)",
                borderColor: "rgba(239, 68, 68, 0.65)",
                color: "#fca5a5",
              }}
              disabled={isDeleting}
              onClick={() => onDeletePhoto(photo.id, true)}
              title="将从 SQLite 图库、.pixelflow 衍生目录以及磁盘原图目录中永久删除该照片"
            >
              {isDeleting ? "删除中..." : "⚠️ 彻底删除原图与全部记录"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

/* --------------------------------------------------------------------------
 * Modal 7: LAN / Mobile Server Connection (Android APK & Browser Sync)
 * -------------------------------------------------------------------------- */
export const ServerConnectionModal: React.FC<{
  open: boolean;
  health?: HealthResponse | null;
  isMobile?: boolean;
  onClose: () => void;
  onConnected: () => void;
  onPaired?: (paired: LanPairingExchangeResponse) => void;
}> = ({ open, health = null, isMobile = false, onClose, onConnected, onPaired }) => {
  const [urlInput, setUrlInput] = useState("");
  const [testing, setTesting] = useState(false);
  const [copiedText, setCopiedText] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ ok: boolean; msg: string } | null>(null);
  const [mobileScannerOpen, setMobileScannerOpen] = useState(false);

  // Desktop Phase 4 LAN QR pairing & device management state
  const [pairing, setPairing] = useState<LanPairingCreateResponse | null>(null);
  const [pairingLoading, setPairingLoading] = useState(false);
  const [pairingError, setPairingError] = useState<string | null>(null);
  const [selectedLanUrl, setSelectedLanUrl] = useState("");
  const [qrDataUrl, setQrDataUrl] = useState<string>("");
  const [countdownSec, setCountdownSec] = useState<number>(0);
  const [devices, setDevices] = useState<LanDeviceSession[]>([]);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const loadDesktopPairingAndDevices = useCallback(async (createNewCode: boolean) => {
    if (isMobile) return;
    if (createNewCode) {
      setPairingLoading(true);
      setPairingError(null);
      try {
        const res = await api.createLanPairing();
        setPairing(res);
        setCountdownSec(res.expires_in_seconds);
        setSelectedLanUrl((prev) => {
          const urls = res.lan_urls || [];
          if (prev && urls.includes(prev)) return prev;
          return urls[0] || getApiBase() || "";
        });
      } catch (err) {
        setPairingError(String(err));
      } finally {
        setPairingLoading(false);
      }
    }
    try {
      const devRes = await api.listLanDevices();
      setDevices(devRes.devices || []);
    } catch {
      // ignore if user is on pre-login desktop gate
    }
  }, [isMobile]);

  useEffect(() => {
    if (!open) {
      setMobileScannerOpen(false);
      return;
    }
    setUrlInput(getConfiguredServerUrl() || getApiBase() || "");
    setTestResult(null);
    setCopiedText(null);
    setMobileScannerOpen(false);
    if (!isMobile) {
      void loadDesktopPairingAndDevices(true);
    }
  }, [open, isMobile, loadDesktopPairingAndDevices]);

  // Live 1s countdown & periodic authorized device refresh while modal is open
  useEffect(() => {
    if (!open || isMobile) return;
    const tick = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      if (pairing?.expires_at) {
        const rem = Math.max(0, Math.floor((new Date(pairing.expires_at).getTime() - Date.now()) / 1000));
        setCountdownSec(rem);
      }
    }, 1000);
    const poll = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      void loadDesktopPairingAndDevices(false);
    }, 5000);
    return () => {
      window.clearInterval(tick);
      window.clearInterval(poll);
    };
  }, [open, isMobile, pairing?.expires_at, loadDesktopPairingAndDevices]);

  const handleMobileQrScanned = useCallback(
    async (rawText: string) => {
      const parsed = parsePairingInput(rawText);
      if (!parsed.serverUrl && !parsed.qrToken && !parsed.code) {
        setTestResult({ ok: false, msg: "未识别到有效的桌面端连接地址或配对二维码" });
        return;
      }

      setTesting(true);
      setTestResult(null);
      try {
        const targetServer = parsed.serverUrl || urlInput.trim();
        let libraryRoot = "";
        if (targetServer) {
          const healthResp = await testServerConnection(targetServer);
          setStoredServerUrl(targetServer);
          setUrlInput(getConfiguredServerUrl() || targetServer);
          libraryRoot = healthResp.library_root;
        }

        if (parsed.qrToken || parsed.code) {
          const paired = await api.exchangeLanPairing({
            ...(parsed.qrToken ? { qr_token: parsed.qrToken } : {}),
            ...(parsed.code ? { code: parsed.code } : {}),
            device_name: guessDefaultDeviceName(),
          });
          setMobileScannerOpen(false);
          if (onPaired) {
            onPaired(paired);
            onClose();
            return;
          }
          setStoredLanToken(paired.access_token);
          setAuthToken(paired.access_token);
          setTestResult({
            ok: true,
            msg: `已扫码配对并连通图库（${paired.library_root || libraryRoot}）`,
          });
          onConnected();
          return;
        }

        setMobileScannerOpen(false);
        setTestResult({
          ok: true,
          msg: `已扫码连通桌面端（${libraryRoot || targetServer}）`,
        });
        onConnected();
      } catch (err) {
        setTestResult({
          ok: false,
          msg: `扫码连接失败：${err instanceof Error ? err.message : String(err)}`,
        });
      } finally {
        setTesting(false);
      }
    },
    [onClose, onConnected, onPaired, urlInput]
  );

  const lanUrls = useMemo(() => {
    const merged = [...(pairing?.lan_urls || []), ...(health?.lan_urls || [])];
    return Array.from(new Set(merged.filter(Boolean)));
  }, [pairing?.lan_urls, health?.lan_urls]);

  const effectiveQrUrl = useMemo(() => {
    if (!pairing?.qr_token) return "";
    const hostUrl = selectedLanUrl || lanUrls[0] || getApiBase() || window.location.origin;
    return buildMobilePairingUrl({
      lanUrl: hostUrl,
      qrToken: pairing.qr_token,
    });
  }, [pairing?.qr_token, selectedLanUrl, lanUrls]);

  useEffect(() => {
    let active = true;
    if (!effectiveQrUrl || !open || isMobile) {
      setQrDataUrl("");
      return;
    }
    void QRCode.toDataURL(effectiveQrUrl, {
      width: 176,
      margin: 1,
      errorCorrectionLevel: "M",
      color: { dark: "#0f172a", light: "#ffffff" },
    })
      .then((url) => {
        if (active) setQrDataUrl(url);
      })
      .catch(() => {
        if (active) setQrDataUrl("");
      });
    return () => {
      active = false;
    };
  }, [effectiveQrUrl, open, isMobile]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  const activeBase = getConfiguredServerUrl() || getApiBase() || "同源服务（桌面/Vite 代理）";
  const activeDevices = devices.filter((d) => !d.revoked_at);
  const spacedOtp = pairing?.code ? `${pairing.code.slice(0, 3)} ${pairing.code.slice(3)}` : "------";

  const copyString = async (text: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const el = document.createElement("textarea");
        el.value = text;
        el.style.position = "fixed";
        el.style.opacity = "0";
        document.body.appendChild(el);
        el.select();
        document.execCommand("copy");
        document.body.removeChild(el);
      }
      setCopiedText(text);
    } catch {
      setCopiedText(text);
    }
    window.setTimeout(() => setCopiedText((cur) => (cur === text ? null : cur)), 2000);
  };

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-server-title"
        tabIndex={-1}
        ref={dialogRef}
        style={{ maxWidth: isMobile ? "520px" : "660px" }}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-server-title">📡 桌面端服务与手机配对（局域网协同）</div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body" style={{ display: "grid", gap: "12px" }}>
          {isMobile && (
            <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "10px" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                <div>
                  <div style={{ fontSize: "13px", fontWeight: 700, color: "var(--text-primary)" }}>
                    📷 扫码连接桌面端
                  </div>
                  <div style={{ fontSize: "11.5px", color: "var(--text-muted)", marginTop: "2px" }}>
                    扫描电脑弹窗里的二维码，自动填入地址并完成配对
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={testing}
                  onClick={() => {
                    setTestResult(null);
                    setMobileScannerOpen((v) => !v);
                  }}
                >
                  {mobileScannerOpen ? "收起扫码" : "开始扫码"}
                </button>
              </div>
              {mobileScannerOpen && (
                <MobileQrScanner
                  open={mobileScannerOpen}
                  busy={testing}
                  onDetected={handleMobileQrScanned}
                  onError={(msg) => setTestResult({ ok: false, msg })}
                  onClose={() => setMobileScannerOpen(false)}
                />
              )}
            </div>
          )}

          {!isMobile && (
            <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "12px" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                <div>
                  <div style={{ fontSize: "13px", fontWeight: 700, color: "var(--text-primary)" }}>
                    📱 手机扫码 / 6 位配对码免密登录
                  </div>
                  <div style={{ fontSize: "11.5px", color: "var(--text-muted)", marginTop: "2px" }}>
                    单次消费 · 3 分钟有效 · 配对后 30 天内同 Wi-Fi / Tailscale 免密直连
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={pairingLoading}
                  onClick={() => void loadDesktopPairingAndDevices(true)}
                >
                  {pairingLoading ? "生成中..." : "🔄 重新生成"}
                </button>
              </div>

              {pairingError ? (
                <div style={{ fontSize: "12px", color: "#fbbf24", background: "rgba(245, 158, 11, 0.12)", padding: "8px 10px", borderRadius: "8px" }}>
                  请先在桌面端完成账号登录后再生成手机配对码（{pairingError}）
                </div>
              ) : (
                <div className="desktop-pair-panel">
                  <div className="desktop-pair-qr-box">
                    {qrDataUrl ? (
                      <img src={qrDataUrl} alt="手机扫码配对二维码" width={164} height={164} />
                    ) : (
                      <div className="desktop-pair-qr-placeholder">
                        {pairingLoading ? "生成二维码..." : "待生成"}
                      </div>
                    )}
                  </div>

                  <div className="desktop-pair-meta">
                    <div className="desktop-pair-otp-row">
                      <span className="desktop-pair-label">6 位临时配对码</span>
                      <span className={`desktop-pair-timer ${countdownSec <= 30 ? "warn" : ""}`}>
                        {countdownSec > 0 ? `剩余 ${formatCountdown(countdownSec)}` : "已过期，请刷新"}
                      </span>
                    </div>
                    <div className="desktop-pair-otp-code">{spacedOtp}</div>

                    <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                      {pairing?.code && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => void copyString(pairing.code)}
                        >
                          {copiedText === pairing.code ? "✓ 已复制配对码" : "复制配对码"}
                        </button>
                      )}
                      {effectiveQrUrl && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => void copyString(effectiveQrUrl)}
                        >
                          {copiedText === effectiveQrUrl ? "✓ 已复制链接" : "复制扫码链接"}
                        </button>
                      )}
                    </div>

                    {lanUrls.length > 0 && (
                      <div style={{ display: "grid", gap: "4px", marginTop: "2px" }}>
                        <span style={{ fontSize: "11px", color: "var(--text-muted)" }}>选择扫码/访问网卡地址：</span>
                        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                          {lanUrls.map((url) => {
                            const selected = (selectedLanUrl || lanUrls[0]) === url;
                            return (
                              <button
                                key={url}
                                type="button"
                                className={`btn btn-sm ${selected ? "btn-toggle-active" : ""}`}
                                onClick={() => setSelectedLanUrl(url)}
                              >
                                {url}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {!isMobile && (
            <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "8px" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                <span style={{ fontSize: "12.5px", fontWeight: 600, color: "var(--text-primary)" }}>
                  🔒 已授权移动设备（{activeDevices.length}）
                </span>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void loadDesktopPairingAndDevices(false)}
                >
                  刷新列表
                </button>
              </div>
              {activeDevices.length === 0 ? (
                <div style={{ fontSize: "12px", color: "var(--text-muted)", padding: "6px 0" }}>
                  暂无已配对的手机设备。用手机扫码或在手机端输入 6 位配对码即可自动授权接入。
                </div>
              ) : (
                <div style={{ display: "grid", gap: "6px" }}>
                  {activeDevices.map((dev) => (
                    <div key={dev.id} className="lan-device-row">
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: "12.5px", fontWeight: 600, color: "var(--text-primary)" }}>
                          {dev.device_name}
                          <span style={{ marginLeft: "8px", fontSize: "11px", fontWeight: 400, color: "var(--text-muted)" }}>
                            IP: {dev.ip_address}
                          </span>
                        </div>
                        <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "2px" }}>
                          最近活跃: {dev.last_active_at.slice(0, 19).replace("T", " ")} · 有效期至 {dev.expires_at.slice(0, 10)}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn btn-sm"
                        style={{ color: "#fda4af", borderColor: "rgba(244, 63, 94, 0.4)" }}
                        disabled={revokingId === dev.id}
                        onClick={async () => {
                          setRevokingId(dev.id);
                          try {
                            await api.revokeLanDevice(dev.id);
                            await loadDesktopPairingAndDevices(false);
                          } finally {
                            setRevokingId(null);
                          }
                        }}
                      >
                        {revokingId === dev.id ? "吊销中..." : "踢下线"}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {!isMobile && lanUrls.length > 0 && (
            <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "6px" }}>
              <div style={{ fontSize: "12px", fontWeight: 600, color: "var(--text-primary)" }}>
                本台电脑局域网服务地址（手机浏览器可直接打开或复制填入）
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                {lanUrls.map((url) => (
                  <div
                    key={url}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: "8px",
                      padding: "6px 10px",
                      borderRadius: "6px",
                      background: "var(--bg-elevated)",
                      border: "1px solid var(--border-subtle)",
                    }}
                  >
                    <code style={{ fontSize: "12px", wordBreak: "break-all" }}>{url}</code>
                    <button
                      type="button"
                      className="btn"
                      style={{ flexShrink: 0, padding: "4px 10px", fontSize: "11.5px" }}
                      onClick={() => void copyString(url)}
                    >
                      {copiedText === url ? "✓ 已复制" : "复制地址"}
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "8px" }}>
            <div style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
              当前生效服务端：<code>{activeBase}</code>
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <input
                className="form-input"
                style={{ flex: 1, minWidth: "200px" }}
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="例如：http://192.168.1.100:8000"
              />
              <button
                className="btn btn-primary"
                disabled={testing}
                onClick={async () => {
                  setTesting(true);
                  setTestResult(null);
                  try {
                    const healthResp = await testServerConnection(urlInput);
                    setStoredServerUrl(urlInput);
                    setTestResult({
                      ok: true,
                      msg: `已连通（状态: ${healthResp.status} · 图库 ${healthResp.library_root}）`,
                    });
                    onConnected();
                  } catch (err) {
                    setTestResult({ ok: false, msg: `连接失败：${String(err)}` });
                  } finally {
                    setTesting(false);
                  }
                }}
              >
                {testing ? "测试中..." : "测试并保存"}
              </button>
              <button
                className="btn"
                disabled={testing}
                onClick={() => {
                  setStoredServerUrl("");
                  setUrlInput(getApiBase());
                  setTestResult({ ok: true, msg: "已恢复默认服务地址" });
                  onConnected();
                }}
              >
                恢复默认
              </button>
            </div>

            {testResult && (
              <div
                style={{
                  fontSize: "11.5px",
                  padding: "7px 9px",
                  borderRadius: "6px",
                  background: testResult.ok ? "rgba(16, 185, 129, 0.14)" : "rgba(239, 68, 68, 0.14)",
                  color: testResult.ok ? "#10b981" : "#ef4444",
                }}
              >
                {testResult.msg}
              </div>
            )}
          </div>
        </div>

        <div className="modal-footer">
          <span style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
            源码调试局域网访问请用 <code>python scripts/dev.py --lan</code> 启动
          </span>
          <button className="btn btn-primary" onClick={onClose}>完成</button>
        </div>
      </div>
    </div>
  );
};
