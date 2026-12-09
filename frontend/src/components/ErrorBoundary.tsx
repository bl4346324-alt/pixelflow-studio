import React from "react";
import { ErrorState } from "./states/ErrorState";

export interface ErrorBoundaryProps {
  children: React.ReactNode;
  /** 错误标题，用于区分整页边界与局部边界 */
  title?: string;
  description?: string;
  compact?: boolean;
  /** 恢复时额外回调（例如让父组件重新拉取数据） */
  onReset?: () => void;
}

interface ErrorBoundaryState {
  error: Error | null;
}

/**
 * 渲染错误边界：捕获子树渲染异常，展示可恢复 fallback（重试即清空错误重新渲染）。
 * 不吞掉数据请求错误（那由各视图的 ErrorState 负责），只兜住渲染期崩溃。
 */
export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    // 保留原始错误栈，便于本地排查（不改变任何业务行为）
    console.error("[PixelFlow] UI 渲染异常已由 ErrorBoundary 捕获", error, info.componentStack);
  }

  private handleRetry = (): void => {
    this.setState({ error: null });
    this.props.onReset?.();
  };

  render(): React.ReactNode {
    const { error } = this.state;
    if (error) {
      return (
        <ErrorState
          title={this.props.title ?? "界面渲染出错"}
          description={this.props.description ?? "该区域渲染失败，可重试恢复；照片与图库数据不受影响。"}
          detail={error.message}
          onRetry={this.handleRetry}
          retryLabel="重试渲染"
          compact={this.props.compact}
        />
      );
    }
    return this.props.children;
  }
}

export default ErrorBoundary;
