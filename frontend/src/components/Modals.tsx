import React, { useEffect, useState } from "react";
import { api } from "../services/api";
import type {
  AppConfig,
  CategoryRule,
  EngineType,
  EnvCheckReport,
  GalleryCardItem,
  PhotoRecord,
  PresetCard,
  ProtocolResponse,
} from "../types/pixelflow";

/* --------------------------------------------------------------------------
 * Modal 1: FR-300 Environment Check
 * -------------------------------------------------------------------------- */
export const EnvCheckModal: React.FC<{
  open: boolean;
  report: EnvCheckReport | null;
  onClose: () => void;
  onRefresh: () => void;
  onOpenSettingsUri: (uri: string) => void;
}> = ({ open, report, onClose, onRefresh, onOpenSettingsUri }) => {
  if (!open) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="modal-header">
          <div className="modal-title">
            <span>🛡️ 本地执行环境与依赖自检 (FR-300)</span>
            {report && <span className="mini-badge">耗时 {report.elapsed_ms}ms (&lt; 300ms)</span>}
          </div>
          <button className="modal-close" onClick={onClose}>×</button>
        </div>

        <div className="modal-body">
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
                      : "未在环境变量或默认路径检测到可执行文件，切换至引擎 B 时将自动保护降级"}
                  </div>
                </div>
                <span className={`status-pill ${report.agent_desktop.installed ? "ready" : "error"}`} style={{ height: "24px" }}>
                  {report.agent_desktop.installed ? "✓ 已就绪" : "未安装"}
                </span>
              </div>

              <div className="check-card">
                <div>
                  <div style={{ fontWeight: 600 }}>2. 宿主修图软件探测 (Applications / mdfind)</div>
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
        </div>

        <div className="modal-footer">
          <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
            如缺少组件，仍可使用内置极速渲染引擎 A 正常修图与导出。
          </div>
          <div style={{ display: "flex", gap: "8px" }}>
            <button className="btn" onClick={onRefresh}>🔄 重新探测</button>
            <button className="btn btn-primary" onClick={onClose}>完成</button>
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

  if (!open || !config) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal wide">
        <div className="modal-header">
          <div className="modal-title">⚙️ 自定义分类规则与置信度配置 (FR-105 · config.yaml)</div>
          <button className="modal-close" onClick={onClose}>×</button>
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

  if (!open) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="modal-header">
          <div className="modal-title">📤 批量导出高清成片 (FR-403)</div>
          <button className="modal-close" onClick={onClose}>×</button>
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

  if (!open) return null;

  const content = !protocol
    ? "加载中..."
    : tab === "json"
      ? JSON.stringify(protocol.grading_json, null, 2)
      : protocol.jsx_script;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal wide">
        <div className="modal-header">
          <div className="modal-title">
            <span>{"{ } 统一调色契约与 PS ExtendScript 编译器"}</span>
            <span className="mini-badge">FR-203 &amp; FR-302</span>
          </div>
          <button className="modal-close" onClick={onClose}>×</button>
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

  if (!open) return null;

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal wide">
        <div className="modal-header">
          <div className="modal-title">📁 本地物理目录直管规范 (PRD 2.2) &amp; 工作区切换</div>
          <button className="modal-close" onClick={onClose}>×</button>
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
  if (!card) return null;

  const { photo, engine } = card;
  const filename = photo.original_path.split("/").pop() || photo.original_path;
  const engineLabel =
    engine === "agent_ps" ? "Ps 引擎 B (.psd + 预览)" : engine === "builtin" ? "引擎 A (内置成品)" : "无生成成品";

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && !isDeleting && onClose()}>
      <div className="modal">
        <div className="modal-header">
          <div className="modal-title">
            <span>🗑 删除确认</span>
            <span className={`mini-badge ${engine === "agent_ps" ? "ps" : engine === "builtin" ? "engine-a" : "raw-only"}`}>
              {engineLabel}
            </span>
          </div>
          <button className="modal-close" onClick={onClose} disabled={isDeleting}>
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
