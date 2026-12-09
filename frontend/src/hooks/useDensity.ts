import { useCallback, useEffect, useState } from "react";

export type Density = "comfortable" | "compact" | "spacious";

export const DENSITY_OPTIONS: Array<{ value: Density; label: string; hint: string }> = [
  { value: "compact", label: "紧凑", hint: "紧凑密度（快捷键 1）" },
  { value: "comfortable", label: "标准", hint: "标准密度（快捷键 2）" },
  { value: "spacious", label: "宽松", hint: "宽松密度（快捷键 3）" },
];

export const DENSITY_STORAGE_KEY = "pf.density";

function readStoredDensity(): Density {
  try {
    const raw = window.localStorage.getItem(DENSITY_STORAGE_KEY);
    if (raw === "compact" || raw === "comfortable" || raw === "spacious") return raw;
  } catch {
    // localStorage 不可用时退回标准密度
  }
  return "comfortable";
}

function applyDensity(density: Density): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.density = density;
}

/**
 * 界面密度：comfortable | compact | spacious
 * - 持久化到 localStorage `pf.density`
 * - 同步写入 document.documentElement.dataset.density，供 CSS 变量覆盖行高/间距
 * 纯粹是展示层状态，不影响任何数据流。
 */
export function useDensity(): {
  density: Density;
  setDensity: (next: Density) => void;
  cycleDensity: () => void;
} {
  const [density, setDensityState] = useState<Density>(() => {
    if (typeof window === "undefined") return "comfortable";
    return readStoredDensity();
  });

  useEffect(() => {
    applyDensity(density);
    try {
      window.localStorage.setItem(DENSITY_STORAGE_KEY, density);
    } catch {
      // 忽略存储失败
    }
  }, [density]);

  const setDensity = useCallback((next: Density) => {
    setDensityState(next);
  }, []);

  const cycleDensity = useCallback(() => {
    setDensityState((prev) => {
      const idx = DENSITY_OPTIONS.findIndex((opt) => opt.value === prev);
      return DENSITY_OPTIONS[(idx + 1) % DENSITY_OPTIONS.length].value;
    });
  }, []);

  return { density, setDensity, cycleDensity };
}

export default useDensity;
