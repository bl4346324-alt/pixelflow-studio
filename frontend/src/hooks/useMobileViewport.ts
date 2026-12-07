import { useEffect, useState } from "react";

const MOBILE_MEDIA_QUERY = "(max-width: 768px)";

export function isMobileDeviceOrViewport(): boolean {
  if (typeof window === "undefined") return false;
  const isNarrow = window.matchMedia(MOBILE_MEDIA_QUERY).matches;
  const isMobileUa =
    typeof navigator !== "undefined" && /Android/i.test(navigator.userAgent);
  return isNarrow || isMobileUa;
}

export function useMobileViewport(): boolean {
  const [isMobile, setIsMobile] = useState<boolean>(() => isMobileDeviceOrViewport());

  useEffect(() => {
    const mql = window.matchMedia(MOBILE_MEDIA_QUERY);
    const update = () => {
      setIsMobile(
        mql.matches || (typeof navigator !== "undefined" && /Android/i.test(navigator.userAgent))
      );
    };
    update();
    if (typeof mql.addEventListener === "function") {
      mql.addEventListener("change", update);
      return () => mql.removeEventListener("change", update);
    }
    mql.addListener(update);
    return () => mql.removeListener(update);
  }, []);

  return isMobile;
}
