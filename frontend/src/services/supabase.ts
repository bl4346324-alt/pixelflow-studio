import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";

function normalizeSupabaseRoot(raw: string): string {
  return raw.trim().replace(/\/+(rest|auth)\/v1\/?$/i, "").replace(/\/+$/, "");
}

const SUPABASE_URL = normalizeSupabaseRoot(String(import.meta.env.VITE_SUPABASE_URL || ""));
const SUPABASE_KEY = String(import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || "").trim();

export function isSupabaseConfigured(): boolean {
  return (
    Boolean(SUPABASE_URL) &&
    Boolean(SUPABASE_KEY) &&
    !SUPABASE_URL.includes("your-project-ref") &&
    !SUPABASE_KEY.includes("your_key_here") &&
    !SUPABASE_KEY.includes("贴在这里")
  );
}

export const supabaseClient: SupabaseClient | null = isSupabaseConfigured()
  ? createClient(SUPABASE_URL, SUPABASE_KEY, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: false,
      },
    })
  : null;

export function getClientPlatform(): "macos" | "windows" | "android" | "web" {
  if (typeof navigator === "undefined") return "web";
  const ua = navigator.userAgent;
  if (/Android/i.test(ua)) return "android";
  if (/Mac/i.test(ua)) return "macos";
  if (/Win/i.test(ua)) return "windows";
  return "web";
}

export async function signInWithEmail(email: string, password: string): Promise<Session> {
  if (!supabaseClient) {
    throw new Error("未配置 Supabase 连接信息（frontend/.env.local）");
  }
  const { data, error } = await supabaseClient.auth.signInWithPassword({
    email: email.trim(),
    password,
  });
  if (error) throw new Error(error.message);
  if (!data.session) throw new Error("未获取到登录会话，请检查账号状态");
  return data.session;
}

export async function signUpWithEmail(
  email: string,
  password: string,
  displayName?: string
): Promise<{ session: Session | null; confirmationRequired: boolean }> {
  if (!supabaseClient) {
    throw new Error("未配置 Supabase 连接信息（frontend/.env.local）");
  }
  const cleanName = (displayName || "").trim();
  const { data, error } = await supabaseClient.auth.signUp({
    email: email.trim(),
    password,
    options: cleanName
      ? {
          data: { display_name: cleanName },
        }
      : undefined,
  });
  if (error) throw new Error(error.message);
  return {
    session: data.session,
    confirmationRequired: !data.session,
  };
}

export async function signOutSupabase(): Promise<void> {
  if (!supabaseClient) return;
  try {
    await supabaseClient.auth.signOut({ scope: "local" });
  } catch {
    // 断网时仍允许清理本地会话
  }
}

export async function syncProfileActivity(
  userId: string,
  appVersion: string,
  displayName?: string
): Promise<void> {
  if (!supabaseClient || !userId) return;
  try {
    const patch: Record<string, unknown> = {
      app_version: appVersion,
      platform: getClientPlatform(),
      last_seen_at: new Date().toISOString(),
    };
    if (displayName && displayName.trim()) {
      patch.display_name = displayName.trim();
    }
    await supabaseClient.from("profiles").update(patch).eq("id", userId);
  } catch {
    // 非阻断式活跃上报：外拍断网时静默跳过
  }
}
