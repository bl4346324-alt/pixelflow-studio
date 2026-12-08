import React, { useState } from "react";
import type {
  SdImportConfig,
  SdImportJobState,
  SdImportStatusResponse,
} from "../types/pixelflow";

interface SdImportModalProps {
  open: boolean;
  status: SdImportStatusResponse | null;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onUpdateConfig: (patch: Partial<SdImportConfig>) => Promise<void>;
  onTriggerScan: (mountPath?: string, forceRehash?: boolean) => Promise<void>;
  onCancelScan: () => Promise<void>;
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

export const SdImportModal: React.FC<SdImportModalProps> = ({
  open,
  status,
  onClose,
  onRefresh,
  onUpdateConfig,
  onTriggerScan,
  onCancelScan,
  onOpenSettingsUri,
}) => {
  const [refreshing, setRefreshing] = useState(false);
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [scanningMount, setScanningMount] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  if (!open) return null;

  const cfg = status?.config;
  const activeJob = status?.active_job || null;
  const displayJob = activeJob || status?.last_job || null;
  const isJobRunning = Boolean(
    activeJob && ["scanning", "importing", "culling"].includes(activeJob.phase)
  );
  const volumes = status?.volumes || [];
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
      <div className="modal wide">
        <div className="modal-header">
          <div className="modal-title">
            <span>💾 SD 卡自动去重导入与 AI 初筛</span>
            <span className="mini-badge">{platformLabel} 宿主机监听</span>
            {status && (
              <span className={`mini-badge`}>
                {status.workspace_ready ? "工作区就绪" : "等待绑定图库"}
              </span>
            )}
          </div>
          <button className="modal-close" onClick={onClose}>×</button>
        </div>

        <div className="modal-body" style={{ maxHeight: "74vh", overflowY: "auto" }}>
          {/* 1. 自动流水线策略配置 */}
          <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "10px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "10px" }}>
              <div>
                <div style={{ fontSize: "13px", fontWeight: 600 }}>插卡自动去重导入</div>
                <div style={{ fontSize: "11.5px", color: "var(--text-secondary)" }}>
                  检测到相机卡挂载后，自动在后台只读拷贝新增照片并按 MD5 + 卡指纹两级去重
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

          {/* 3. 当前已识别的可移动设备列表 */}
          <div className="check-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "10px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
              <div style={{ fontSize: "13px", fontWeight: 600 }}>
                已识别存储设备（{volumes.length}）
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
                当前未检测到已插入的 SD 卡或可移动相机存储卷。插入后将自动按设置开始去重导入与 AI 初筛。
              </div>
            ) : (
              <div style={{ display: "grid", gap: "8px" }}>
                {volumes.map((vol) => (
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
                        <span className="mini-badge">
                          {vol.permission_denied
                            ? "需授权访问"
                            : vol.has_dcim
                              ? "含相机目录 (DCIM)"
                              : "普通可移动卷"}
                        </span>
                      </div>
                      <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "4px", fontFamily: "var(--font-mono)" }}>
                        {vol.mount_path}
                        {vol.total_bytes ? ` · 可用 ${formatBytes(vol.free_bytes)} / ${formatBytes(vol.total_bytes)}` : ""}
                      </div>
                    </div>

                    <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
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
                            disabled={isJobRunning || scanningMount === vol.mount_path || !status?.workspace_ready}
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
                            disabled={isJobRunning || scanningMount === vol.mount_path || !status?.workspace_ready}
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
                    </div>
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
