import { normalizeServerUrl } from "../services/api";

export interface ParsedPairingPayload {
  serverUrl?: string;
  qrToken?: string;
  code?: string;
}

export function buildMobilePairingUrl(params: {
  lanUrl: string;
  qrToken: string;
}): string {
  const base = normalizeServerUrl(params.lanUrl);
  const target = new URL(base || (typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8000"));
  target.searchParams.set("pair_token", params.qrToken);
  if (base) {
    target.searchParams.set("server", base);
  }
  return target.toString();
}

export function parsePairingInput(raw: string): ParsedPairingPayload {
  const trimmed = raw.trim();
  if (!trimmed) return {};

  // 1) JSON payload: {"server": "...", "qr_token": "...", "code": "..."}
  if (trimmed.startsWith("{") && trimmed.endsWith("}")) {
    try {
      const obj = JSON.parse(trimmed) as Record<string, unknown>;
      const rawServer = String(obj.server || obj.server_url || obj.url || "").trim();
      const rawQr = String(obj.qr_token || obj.pair_token || obj.token || "").trim();
      const rawCode = String(obj.code || "").replace(/\D+/g, "");
      return {
        ...(rawServer ? { serverUrl: normalizeServerUrl(rawServer) } : {}),
        ...(rawQr ? { qrToken: rawQr } : {}),
        ...(rawCode.length === 6 ? { code: rawCode } : {}),
      };
    } catch {
      // fall through
    }
  }

  // 2) Full pairing URL or query string (?pair_token=...&server=...)
  if (/^https?:\/\//i.test(trimmed) || trimmed.includes("pair_token=") || trimmed.includes("qr_token=") || trimmed.includes("code=")) {
    try {
      const url = /^https?:\/\//i.test(trimmed)
        ? new URL(trimmed)
        : new URL(`http://placeholder.local/${trimmed.replace(/^[?]+/, "?")}`);
      const pairToken = (url.searchParams.get("pair_token") || url.searchParams.get("qr_token") || "").trim();
      const codeDigits = (url.searchParams.get("code") || "").replace(/\D+/g, "");
      const explicitServer = (url.searchParams.get("server") || "").trim();
      const inferredServer = explicitServer
        ? normalizeServerUrl(explicitServer)
        : /^https?:\/\//i.test(trimmed)
          ? normalizeServerUrl(url.origin)
          : undefined;
      return {
        ...(inferredServer ? { serverUrl: inferredServer } : {}),
        ...(pairToken ? { qrToken: pairToken } : {}),
        ...(codeDigits.length === 6 ? { code: codeDigits } : {}),
      };
    } catch {
      // fall through
    }
  }

  // 3) High-entropy QR token directly
  if (trimmed.startsWith("pfqr_")) {
    return { qrToken: trimmed };
  }

  // 4) 6-digit numeric OTP (ignore spaces/dashes like "482 913")
  const digits = trimmed.replace(/\D+/g, "");
  if (digits.length === 6) {
    return { code: digits };
  }

  return {};
}

export function guessDefaultDeviceName(): string {
  if (typeof navigator === "undefined") return "手机端";
  const ua = navigator.userAgent.toLowerCase();
  if (ua.includes("iphone")) return "iPhone";
  if (ua.includes("ipad")) return "iPad";
  if (ua.includes("android")) return "Android 手机";
  return "手机浏览器";
}

export function formatCountdown(secondsRemaining: number): string {
  const safe = Math.max(0, Math.floor(secondsRemaining));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}
