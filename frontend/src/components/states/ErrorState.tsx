import React from "react";

export interface ErrorStateProps {
  title?: string;
  description?: React.ReactNode;
  detail?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
  compact?: boolean;
  className?: string;
}

/**
 * 统一错误态：展示原因与重试入口。只触发调用方传入的重试回调，
 * 不自行请求数据，因此不会改变数据获取契约。
 */
export const ErrorState: React.FC<ErrorStateProps> = ({
  title = "加载失败",
  description = "请检查本地服务是否运行，然后重试。",
  detail = null,
  onRetry,
  retryLabel = "重试",
  compact = false,
  className = "",
}) => (
  <div
    className={`state-block state-error ${compact ? "compact" : ""} ${className}`}
    role="alert"
    aria-live="assertive"
  >
    <div className="state-icon state-error-icon" aria-hidden="true">
      ⚠️
    </div>
    <div className="state-title">{title}</div>
    {description && <div className="state-desc">{description}</div>}
    {detail && <div className="state-detail">{detail}</div>}
    {onRetry && (
      <div className="state-actions">
        <button type="button" className="btn btn-sm btn-primary" onClick={onRetry}>
          {retryLabel}
        </button>
      </div>
    )}
  </div>
);

export default ErrorState;
