import React from "react";
import { DENSITY_OPTIONS, type Density } from "../hooks/useDensity";

export interface DensityToggleProps {
  density: Density;
  onSelect: (next: Density) => void;
}

/**
 * 界面密度切换（三态）：图标 + 文案，aria-pressed 标注当前档位。
 * 仅切换展示密度，不触发任何数据请求。
 */
export const DensityToggle: React.FC<DensityToggleProps> = ({ density, onSelect }) => (
  <div className="density-toggle" role="group" aria-label="界面密度">
    {DENSITY_OPTIONS.map((opt) => (
      <button
        key={opt.value}
        type="button"
        className={`density-btn ${density === opt.value ? "active" : ""}`}
        aria-pressed={density === opt.value}
        aria-label={opt.hint}
        title={opt.hint}
        onClick={() => onSelect(opt.value)}
      >
        <span aria-hidden="true">
          {opt.value === "compact" ? "▤" : opt.value === "comfortable" ? "▥" : "▦"}
        </span>
        <span className="density-btn-label">{opt.label}</span>
      </button>
    ))}
  </div>
);

export default DensityToggle;
