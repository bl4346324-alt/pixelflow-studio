import React from "react";

export interface LoadingStateProps {
  label?: string;
  /** spinner：单行加载；skeleton：骨架屏占位（图库首屏/侧栏统计） */
  variant?: "spinner" | "skeleton";
  rows?: number;
  compact?: boolean;
  className?: string;
}

/**
 * 统一加载态：骨架屏仅做视觉占位，不改变任何数据获取契约。
 */
export const LoadingState: React.FC<LoadingStateProps> = ({
  label = "正在加载...",
  variant = "spinner",
  rows = 3,
  compact = false,
  className = "",
}) => {
  if (variant === "skeleton") {
    return (
      <div
        className={`state-block state-loading state-skeleton ${compact ? "compact" : ""} ${className}`}
        role="status"
        aria-live="polite"
        aria-busy="true"
      >
        <span className="sr-only">{label}</span>
        <div className="skeleton-rows" aria-hidden="true">
          {Array.from({ length: Math.max(1, rows) }).map((_, idx) => (
            <div key={idx} className="skeleton-row" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div
      className={`state-block state-loading ${compact ? "compact" : ""} ${className}`}
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <span className="state-spinner" aria-hidden="true" />
      <div className="state-desc">{label}</div>
    </div>
  );
};

export default LoadingState;
