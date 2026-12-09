import { useEffect, useRef } from "react";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");

/**
 * 弹窗无障碍行为：
 * - 打开时把焦点移到首控件（或 dialog 本身）
 * - Esc 关闭（捕获阶段处理，避免与页面其它 Esc 逻辑重复触发）
 * - Tab 焦点循环限制在弹窗内
 * - 关闭后把焦点还原到打开前的元素
 * 仅做焦点与键盘管理，不改变弹窗的数据与业务逻辑。
 */
export function useDialogA11y<T extends HTMLElement = HTMLDivElement>(
  active: boolean,
  onClose: () => void
) {
  const dialogRef = useRef<T | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!active) return;
    const dialog = dialogRef.current;
    const previous = (typeof document !== "undefined" ? document.activeElement : null) as HTMLElement | null;

    const focusFirst = (): void => {
      const target = dialog?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      if (target) target.focus();
      else dialog?.focus();
    };
    const timer = window.setTimeout(focusFirst, 20);

    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Escape") {
        event.stopPropagation();
        closeRef.current();
        return;
      }
      if (event.key !== "Tab" || !dialog) return;
      const nodes = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (node) => node.offsetParent !== null || node === document.activeElement
      );
      if (nodes.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown, true);
      if (previous && typeof previous.focus === "function" && document.contains(previous)) {
        previous.focus();
      }
    };
  }, [active]);

  return dialogRef;
}

export default useDialogA11y;
