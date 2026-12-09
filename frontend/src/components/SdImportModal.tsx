import React, { useEffect, useState } from "react";
import type {
  SdImportConfig,
  SdImportJobState,
  SdImportStatusResponse,
  SdVolumeInfo,
} from "../types/pixelflow";
import { useDialogA11y } from "../hooks/useDialogA11y";

interface SdImportModalProps {
  open: boolean;
  status: SdImportStatusResponse | null;
  externalDroppedDir?: string | null;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onUpdateConfig: (patch: Partial<SdImportConfig>) => Promise<void>;
  onTriggerScan: (mountPath?: string, forceRehash?: boolean) => Promise<void>;
  onCancelScan: () => Promise<void>;
  onIgnoreDevice: (vol: SdVolumeInfo) => Promise<void>;
  onUnignoreDevice: (cardFingerprint: string) => Promise<void>;
  onTriggerDirectoryScan: (directoryPath: string, forceRehash?: boolean) => Promise<void>;
  onPickDirectory: () => Promise<{ path: string | null; cancelled: boolean }>;
  onOpenSettingsUri: (uri: string) => void;
}

function formatBytes(bytes: number | null): string {
  if (bytes === null || !Number.isFinite(bytes) || bytes <= 0) return "--";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return `${value >= 10 ? value.toFixed(1) : value.toFixed(2)} ${units[idx]}`;
}

function getPhaseLabel(job: SdImportJobState): { text: string; pillClass: string } {
  switch (job.phase) {
    case "scanning":
      return { text: "扫描媒体文件中...", pillClass: "warn" };
    case "importing":
      return { text: "只读去重导入中...", pillClass: "warn" };
    case "culling":
      return { text: "AI 初筛与连拍聚类中...", pillClass: "warn" };
    case "completed":
      return { text: "导入与 AI 初筛已完成", pillClass: "ready" };
    case "cancelled":
      return { text: "已手动中止（已入库照片保留）", pillClass: "warn" };
    case "error":
      return { text: "任务异常", pillClass: "error" };
    default:
      return { text: "空闲", pillClass: "ready" };
  }
}

function getBlockReasonBadge(reason: string | null | undefined): string | null {
  switch (reason) {
    case "ignored_device":
      return "已忽略（不自动导入）";
    case "non_camera_fs":
      return "非相机文件系统（已跳过自动）";
    case "suspected_ssd":
      return "疑似固态硬盘（已跳过自动）";
    case "no_dcim":
      return "无 DCIM（已跳过自动）";
    case "self_overlap":
      return "与图库目录重叠";
    case "permission_denied":
      return "需授权访问";
    default:
      return null;
  }
}

export const SdImportModal: React.FC<SdImportModalProps> = ({
  open,
  status,
  externalDroppedDir = null,
  onClose,
  onRefresh,
  onUpdateConfig,
  onTriggerScan,
  onCancelScan,
  onIgnoreDevice,
  onUnignoreDevice,
  onTriggerDirectoryScan,
  onPickDirectory,
  onOpenSettingsUri,
}) => {
  const [refreshing, setRefreshing] = useState(false);
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [scanningMount, setScanningMount] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [togglingIgnoreFp, setTogglingIgnoreFp] = useState<string | null>(null);

  const [directoryInput, setDirectoryInput] = useState("");
  const [pickingDir, setPickingDir] = useState(false);
  const [scanningDir, setScanningDir] = useState(false);

  useEffect(() => {
    if (externalDroppedDir) {
      setDirectoryInput(externalDroppedDir);
    }
  }, [externalDroppedDir]);

  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  const cfg = status?.config;
  const activeJob = status?.active_job || null;
  const displayJob = activeJob || status?.last_job || null;
  const isJobRunning = Boolean(
    activeJob && ["scanning", "importing", "culling"].includes(activeJob.phase)
  );
  const volumes = status?.volumes || [];
  const ignoredDevices = cfg?.ignored_devices || [];
  const platformLabel =
    status?.platform === "Darwin"
      ? "macOS"
      : status?.platform === "Windows"
        ? "Windows"
        : status?.platform || "Desktop";

  const progressPct =
    displayJob && displayJob.total_files > 0
      ? Math.min(100, Math.round((displayJob.processed_files / displayJob.total_files) * 100))
      : displayJob?.phase === "completed" || displayJob?.phase === "culling"
        ? 100
        : 0;

  const handleToggle = async (key: keyof SdImportConfig, value: boolean | string) => {
    setSavingKey(String(key));
    try {
      await onUpdateConfig({ [key]: value } as Partial<SdImportConfig>);
    } finally {
      setSavingKey(null);
    }
  };

  return (
    <div className="modal-backdrop open" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        className="modal wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-sd-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-sd-title">
            <span>💾 SD 卡自动去重导入与 AI 初筛</span>
            <span className="mini-badge">{platformLabel} 宿主机监听</span>
            {status && (
              <span className="mini-badge">
                {status.workspace_ready ? "工作区就绪" : "等待绑定图库"}
              </span>
            )}
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭弹窗">×</button>
        </div>

        <div className="modal-body" style={{ maxHeight: "76vh", overflowY: "auto" }}>
          {/* 1. 自动流水线策略配置 */}
          <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "10px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "10px" }}>
              <div>
                <div style={{ fontSize: "13px", fontWeight: 600 }}>插卡自动去重导入（内置防 SSD 误扫）</div>
                <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                  自动跳过 APFS/NTFS 磁盘、明确标识的非可移除固态硬盘与已忽略设备，仅对相机存储卡自动入库
                </div>
              </div>
              <label className="switch">
                <input
                  type="checkbox"
                  checked={Boolean(cfg?.enabled ?? true)}
                  disabled={!cfg || savingKey === "enabled"}
                  onChange={(e) => void handleToggle("enabled", e.target.checked)}
                />
                <span className="switch-slider" />
              </label>
            </div>

            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "10px" }}>
              <div>
                <div style={{ fontSize: "13px", fontWeight: 600 }}>导入后自动完成 AI 初筛与连拍聚类</div>
                <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                  批次入库结束后自动执行清晰度/曝光/闭眼评估与连拍组选 Best，直接刷新选片漏斗
                </div>
              </div>
              <label className="switch">
                <input
                  type="checkbox"
                  checked={Boolean(cfg?.auto_culling_after_import ?? true)}
                  disabled={!cfg || savingKey === "auto_culling_after_import"}
                  onChange={(e) => void handleToggle("auto_culling_after_import", e.target.checked)}
                />
                <span className="switch-slider" />
              </label>
            </div>

            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "10px",
                flexWrap: "wrap",
                paddingTop: "4px",
                borderTop: "1px solid var(--border-subtle)",
              }}
            >
              <div>
                <div style={{ fontSize: "12.5px", fontWeight: 600 }}>存储设备过滤范围</div>
                <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                  默认仅识别含 DCIM / 相机专用目录的 SD 卡，防止普通 U 盘误触发
                </div>
              </div>
              <div style={{ display: "flex", gap: "6px" }}>
                <button
                  type="button"
                  className={`btn btn-sm ${(cfg?.scan_scope ?? "dcim_only") === "dcim_only" ? "btn-primary" : ""}`}
                  disabled={!cfg || savingKey === "scan_scope"}
                  onClick={() => void handleToggle("scan_scope", "dcim_only")}
                >
                  仅相机目录 (DCIM)
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${cfg?.scan_scope === "all_removable" ? "btn-primary" : ""}`}
                  disabled={!cfg || savingKey === "scan_scope"}
                  onClick={() => void handleToggle("scan_scope", "all_removable")}
                >
                  全部可移动磁盘
                </button>
              </div>
            </div>

            {status?.platform === "Windows" && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "10px",
                  paddingTop: "4px",
                  borderTop: "1px solid var(--border-subtle)",
                }}
              >
                <div>
                  <div style={{ fontSize: "12.5px", fontWeight: 600 }}>兼容上报为固定盘符的高速 USB 读卡器</div>
                  <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                    部分 UHS-II / CFexpress 读卡器在 Windows 下表现为固定卷时开启此项
                  </div>
                </div>
                <label className="switch">
                  <input
                    type="checkbox"
                    checked={Boolean(cfg?.include_non_removable_usb)}
                    disabled={!cfg || savingKey === "include_non_removable_usb"}
                    onChange={(e) => void handleToggle("include_non_removable_usb", e.target.checked)}
                  />
                  <span className="switch-slider" />
                </label>
              </div>
            )}
          </div>

          {/* 2. 实时或最近一次任务进度 */}
          {displayJob && (
            <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "10px" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <span style={{ fontWeight: 600, fontSize: "13px" }}>
                    {displayJob.label}
                  </span>
                  <span style={{ fontSize: "11px", color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
                    {displayJob.mount_path}
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <span className={`status-pill ${getPhaseLabel(displayJob).pillClass}`} style={{ height: "24px" }}>
                    {getPhaseLabel(displayJob).text}
                  </span>
                  {isJobRunning && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={cancelling}
                      onClick={async () => {
                        setCancelling(true);
                        try {
                          await onCancelScan();
                        } finally {
                          setCancelling(false);
                        }
                      }}
                    >
                      {cancelling ? "中止中..." : "中止导入"}
                    </button>
                  )}
                </div>
              </div>

              <div
                style={{
                  width: "100%",
                  height: "7px",
                  borderRadius: "99px",
                  background: "var(--bg-app)",
                  overflow: "hidden",
                  border: "1px solid var(--border-subtle)",
                }}
              >
                <div
                  style={{
                    width: `${progressPct}%`,
                    height: "100%",
                    background:
                      displayJob.phase === "error"
                        ? "#ef4444"
                        : displayJob.phase === "completed"
                          ? "#10b981"
                          : "var(--accent)",
                    transition: "width 0.2s ease",
                  }}
                />
              </div>

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "10px",
                  flexWrap: "wrap",
                  fontSize: "11.5px",
                  color: "var(--text-secondary)",
                }}
              >
                <span>
                  进度 {displayJob.processed_files}/{displayJob.total_files}
                  {displayJob.current_file ? ` · ${displayJob.current_file}` : ""}
                </span>
                <span style={{ fontFamily: "var(--font-mono)" }}>
                  新增 {displayJob.ingested_count} · 重复跳过 {displayJob.duplicate_count}
                  {displayJob.failed_count > 0 ? ` · 失败 ${displayJob.failed_count}` : ""}
                </span>
              </div>

              {displayJob.error_message && (
                <div
                  style={{
                    fontSize: "12px",
                    padding: "8px 10px",
                    borderRadius: "7px",
                    background: "rgba(239, 68, 68, 0.14)",
                    color: "#fca5a5",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "10px",
                    flexWrap: "wrap",
                  }}
                >
                  <span>{displayJob.error_message}</span>
                  {displayJob.error_code === "permission_denied" && status?.permission_settings_uri && (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() => onOpenSettingsUri(status.permission_settings_uri!)}
                    >
                      前往系统设置授权
                    </button>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 3. 手动选定目录导入并初筛 */}
          <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "8px" }}>
            <div>
              <div style={{ fontSize: "13px", fontWeight: 600 }}>📁 手动选定目录导入并初筛</div>
              <div style={{ fontSize: "11.5px", color: "var(--text-muted)", marginTop: "2px" }}>
                原目录只读拷贝 · 与 SD 卡共享两级去重（MD5 + 路径索引）与 AI 连拍聚类初筛，可作为读卡器/SSD 指定文件夹兜底入口
              </div>
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
              <input
                className="form-input"
                style={{ flex: "1 1 260px" }}
                value={directoryInput}
                onChange={(e) => setDirectoryInput(e.target.value)}
                placeholder="输入或选择目录路径，例如：/Volumes/SSD/2026-12-08"
              />
              <button
                type="button"
                className="btn btn-sm"
                disabled={pickingDir || scanningDir}
                onClick={async () => {
                  setPickingDir(true);
                  try {
                    const picked = await onPickDirectory();
                    if (!picked.cancelled && picked.path) {
                      setDirectoryInput(picked.path);
                    }
                  } finally {
                    setPickingDir(false);
                  }
                }}
              >
                {pickingDir ? "选择中..." : "📂 浏览…"}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={
                  !directoryInput.trim() ||
                  isJobRunning ||
                  scanningDir ||
                  !status?.workspace_ready
                }
                onClick={async () => {
                  const target = directoryInput.trim();
                  if (!target) return;
                  setScanningDir(true);
                  try {
                    await onTriggerDirectoryScan(target, false);
                  } finally {
                    setScanningDir(false);
                  }
                }}
              >
                {scanningDir ? "启动中..." : "导入并初筛"}
              </button>
            </div>
          </div>

          {/* 4. 当前已识别的可移动设备列表 */}
          <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "10px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
              <div style={{ fontSize: "13px", fontWeight: 600 }}>
                已识别外部存储设备（{volumes.length}）
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={refreshing}
                onClick={async () => {
                  setRefreshing(true);
                  try {
                    await onRefresh();
                  } finally {
                    setRefreshing(false);
                  }
                }}
              >
                {refreshing ? "刷新中..." : "🔄 刷新设备"}
              </button>
            </div>

            {volumes.length === 0 ? (
              <div style={{ fontSize: "12px", color: "var(--text-muted)", padding: "8px 0" }}>
                当前未检测到已插入的 SD 卡或外部可移动存储卷。插入后将按策略自动识别，也可使用上方「手动选定目录导入并初筛」。
              </div>
            ) : (
              <div style={{ display: "grid", gap: "8px" }}>
                {volumes.map((vol) => {
                  const blockLabel = getBlockReasonBadge(vol.auto_block_reason);
                  const isIgnored = Boolean(vol.is_ignored || vol.auto_block_reason === "ignored_device");
                  const isOverlap = vol.auto_block_reason === "self_overlap";
                  return (
                    <div
                      key={vol.card_fingerprint + vol.mount_path}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "12px",
                        padding: "10px 12px",
                        borderRadius: "8px",
                        background: "var(--bg-app)",
                        border: "1px solid var(--border-subtle)",
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ minWidth: 0, flex: "1 1 240px" }}>
                        <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
                          <span style={{ fontWeight: 600, fontSize: "13px" }}>{vol.label}</span>
                          <span className="mini-badge">{vol.bus_type}</span>
                          {vol.fs_type && (
                            <span className="mini-badge">{vol.fs_type.toUpperCase()}</span>
                          )}
                          <span className="mini-badge">
                            {vol.permission_denied
                              ? "需授权访问"
                              : vol.has_dcim
                                ? "含相机目录 (DCIM)"
                                : "普通卷"}
                          </span>
                          {blockLabel && (
                            <span
                              className="mini-badge"
                              style={{
                                background: isIgnored
                                  ? "rgba(148, 163, 184, 0.16)"
                                  : "rgba(245, 158, 11, 0.16)",
                                color: isIgnored ? "#cbd5e1" : "#fbbf24",
                              }}
                            >
                              {blockLabel}
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "4px", fontFamily: "var(--font-mono)" }}>
                          {vol.mount_path}
                          {vol.device_model ? ` · ${vol.device_model}` : ""}
                          {vol.total_bytes ? ` · 可用 ${formatBytes(vol.free_bytes)} / ${formatBytes(vol.total_bytes)}` : ""}
                        </div>
                      </div>

                      <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
                        {vol.permission_denied && status?.permission_settings_uri ? (
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            onClick={() => onOpenSettingsUri(status.permission_settings_uri!)}
                          >
                            授权可移动宗卷
                          </button>
                        ) : (
                          <>
                            <button
                              type="button"
                              className="btn btn-sm btn-primary"
                              disabled={
                                isOverlap ||
                                isJobRunning ||
                                scanningMount === vol.mount_path ||
                                !status?.workspace_ready
                              }
                              onClick={async () => {
                                setScanningMount(vol.mount_path);
                                try {
                                  await onTriggerScan(vol.mount_path, false);
                                } finally {
                                  setScanningMount(null);
                                }
                              }}
                            >
                              {scanningMount === vol.mount_path ? "启动中..." : "立即导入并初筛"}
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={
                                isOverlap ||
                                isJobRunning ||
                                scanningMount === vol.mount_path ||
                                !status?.workspace_ready
                              }
                              title="忽略快速索引缓存，全量重新计算 MD5 校验导入"
                              onClick={async () => {
                                setScanningMount(vol.mount_path);
                                try {
                                  await onTriggerScan(vol.mount_path, true);
                                } finally {
                                  setScanningMount(null);
                                }
                              }}
                            >
                              全量校验
                            </button>
                          </>
                        )}

                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={togglingIgnoreFp === vol.card_fingerprint}
                          onClick={async () => {
                            setTogglingIgnoreFp(vol.card_fingerprint);
                            try {
                              if (isIgnored) {
                                await onUnignoreDevice(vol.card_fingerprint);
                              } else {
                                await onIgnoreDevice(vol);
                              }
                            } finally {
                              setTogglingIgnoreFp(null);
                            }
                          }}
                        >
                          {togglingIgnoreFp === vol.card_fingerprint
                            ? "处理中..."
                            : isIgnored
                              ? "取消忽略"
                              : "忽略此设备"}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* 5. 已忽略设备名单（离线亦可管理恢复） */}
            {ignoredDevices.length > 0 && (
              <div
                style={{
                  marginTop: "6px",
                  paddingTop: "10px",
                  borderTop: "1px solid var(--border-subtle)",
                  display: "grid",
                  gap: "6px",
                }}
              >
                <div style={{ fontSize: "12px", fontWeight: 600, color: "var(--text-secondary)" }}>
                  已忽略自动导入的设备名单（{ignoredDevices.length}）
                </div>
                {ignoredDevices.map((dev) => (
                  <div
                    key={dev.card_fingerprint}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: "10px",
                      padding: "7px 10px",
                      borderRadius: "6px",
                      background: "var(--bg-app)",
                      border: "1px solid var(--border-subtle)",
                      fontSize: "11.5px",
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <span style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                        {dev.label || dev.card_fingerprint}
                      </span>
                      {dev.device_model && (
                        <span style={{ marginLeft: "8px", color: "var(--text-muted)" }}>
                          {dev.device_model}
                        </span>
                      )}
                      <div style={{ fontSize: "10.5px", color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
                        {dev.card_fingerprint}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={togglingIgnoreFp === dev.card_fingerprint}
                      onClick={async () => {
                        setTogglingIgnoreFp(dev.card_fingerprint);
                        try {
                          await onUnignoreDevice(dev.card_fingerprint);
                        } finally {
                          setTogglingIgnoreFp(null);
                        }
                      }}
                    >
                      恢复自动识别
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="modal-footer">
          <span style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
            原卡只读 · 两级去重（卡指纹索引 + MD5）· 导入完成后自动不卸载原卡
          </span>
          <button className="btn btn-primary" onClick={onClose}>完成</button>
        </div>
      </div>
    </div>
  );
};
