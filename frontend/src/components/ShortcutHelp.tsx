import React from "react";
import { useDialogA11y } from "../hooks/useDialogA11y";

export interface ShortcutHelpProps {
  open: boolean;
  onClose: () => void;
}

interface ShortcutSection {
  title: string;
  items: Array<{ keys: string[]; desc: string }>;
}

const SHORTCUT_SECTIONS: ShortcutSection[] = [
  {
    title: "浏览与对比",
    items: [
      { keys: ["←", "→"], desc: "上一张 / 下一张照片" },
      { keys: ["↑", "↓"], desc: "切换连拍组" },
      { keys: ["Space"], desc: "按住查看原图（对比视图）" },
      { keys: ["E"], desc: "进入对比视图 / 切换 100% 盯眼核焦" },
      { keys: ["Esc"], desc: "退出对比、关闭弹窗或帮助层" },
    ],
  },
  {
    title: "选片",
    items: [
      { keys: ["P"], desc: "标记为精选 (Pick)" },
      { keys: ["X"], desc: "标记为淘汰 (Reject)" },
      { keys: ["U"], desc: "重置为未审" },
    ],
  },
  {
    title: "布局与密度",
    items: [
      { keys: ["["], desc: "折叠 / 展开左侧导航" },
      { keys: ["]"], desc: "折叠 / 展开右侧检查器" },
      { keys: ["1"], desc: "紧凑密度" },
      { keys: ["2"], desc: "标准密度" },
      { keys: ["3"], desc: "宽松密度" },
    ],
  },
  {
    title: "帮助",
    items: [{ keys: ["?"], desc: "打开 / 关闭本快捷键帮助" }],
  },
];

/**
 * 快捷键帮助层：复用通用弹窗样式，具备 role=dialog / aria-modal / Esc 关闭 /
 * 焦点陷阱与关闭后焦点还原（由 useDialogA11y 提供）。
 */
export const ShortcutHelp: React.FC<ShortcutHelpProps> = ({ open, onClose }) => {
  const dialogRef = useDialogA11y<HTMLDivElement>(open, onClose);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop open"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="modal shortcut-help"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pf-shortcut-title"
        tabIndex={-1}
        ref={dialogRef}
      >
        <div className="modal-header">
          <div className="modal-title" id="pf-shortcut-title">
            ⌨️ 键盘快捷键
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭快捷键帮助">
            ×
          </button>
        </div>
        <div className="modal-body shortcut-help-body">
          {SHORTCUT_SECTIONS.map((section) => (
            <section key={section.title} className="shortcut-section" aria-label={section.title}>
              <h3 className="shortcut-section-title">{section.title}</h3>
              <dl className="shortcut-list">
                {section.items.map((item) => (
                  <div key={`${section.title}-${item.desc}`} className="shortcut-row">
                    <dt>
                      {item.keys.map((key) => (
                        <span key={key} className="kbd">
                          {key}
                        </span>
                      ))}
                    </dt>
                    <dd>{item.desc}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
          <p className="shortcut-hint">
            提示：输入框、文本域或下拉框获得焦点时不会触发以上快捷键。
          </p>
        </div>
        <div className="modal-footer">
          <button type="button" className="btn btn-sm" onClick={onClose}>
            知道了
          </button>
        </div>
      </div>
    </div>
  );
};

export default ShortcutHelp;
