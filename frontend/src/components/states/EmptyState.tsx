import React from "react";

export interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: React.ReactNode;
  actionLabel?: string;
  onAction?: () => void;
  compact?: boolean;
  className?: string;
  children?: React.ReactNode;
}

/**
 * 统一空态展示：只负责呈现与可选的重试/重置动作，不触碰任何数据获取逻辑。
 * 通过 role="status" + aria-live 让读屏用户在数据为空时得到提示。
 */
export const EmptyState: React.FC<EmptyStateProps> = ({
  icon = "🖼️",
  title,
  description,
  actionLabel,
  onAction,
  compact = false,
  className = "",
  children,
}) => (
  <div
    className={`state-block state-empty ${compact ? "compact" : ""} ${className}`}
    role="status"
    aria-live="polite"
  >
    <div className="state-icon" aria-hidden="true">
      {icon}
    </div>
    <div className="state-title">{title}</div>
    {description && <div className="state-desc">{description}</div>}
    {children}
    {actionLabel && onAction && (
      <div className="state-actions">
        <button type="button" className="btn btn-sm" onClick={onAction}>
          {actionLabel}
        </button>
      </div>
    )}
  </div>
);

export default EmptyState;
