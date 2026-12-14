import React, { useCallback, useEffect, useState } from "react";
import { AuthGatePage } from "./components/AuthGatePage";
import { ServerConnectionModal } from "./components/Modals";
import { ErrorState } from "./components/states/ErrorState";
import { isMobileDeviceOrViewport, useMobileViewport } from "./hooks/useMobileViewport";
import { WorkspacePage } from "./pages/WorkspacePage";
import {
  api,
  getStoredLanToken,
  getStoredServerUrl,
  isTauriRuntime,
  resolveServerBridge,
  setAuthToken,
  setOnUnauthorized,
  setStoredLanToken,
  setStoredServerUrl,
} from "./services/api";
import {
  signOutSupabase,
  supabaseClient,
  syncProfileActivity,
} from "./services/supabase";
import type {
  AuthUser,
  LanPairingExchangeResponse,
  OfflineAuthStatus,
} from "./types/pixelflow";
import { guessDefaultDeviceName } from "./utils/pairing";

const CLIENT_APP_VERSION = "0.3.1";

export const App: React.FC = () => {
  const isMobileViewport = useMobileViewport();
  const [backendReady, setBackendReady] = useState(false);
  const [bootStatusText, setBootStatusText] = useState("正在连接本地后端与 AI 引擎...");
  const [bootError, setBootError] = useState<string | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [needsLibrarySetup, setNeedsLibrarySetup] = useState(false);
  const [initialLibraryRoot, setInitialLibraryRoot] = useState("");
  const [serverModalOpen, setServerModalOpen] = useState(false);
  const [bootEpoch, setBootEpoch] = useState(0);

  const handleBackendVerify = useCallback(async (accessToken: string) => {
    setAuthToken(accessToken);
    const verified = await api.verifyAuth(accessToken);
    setAuthNotice(null);
    setAuthUser(verified.user);
    setNeedsLibrarySetup(verified.needs_library_setup);
    setInitialLibraryRoot(verified.library_root);
    void syncProfileActivity(
      verified.user.user_id,
      CLIENT_APP_VERSION,
      verified.user.display_name
    );
  }, []);

  const handleLanPaired = useCallback((paired: LanPairingExchangeResponse) => {
    setStoredLanToken(paired.access_token);
    setAuthToken(paired.access_token);
    setAuthNotice(null);
    setAuthUser(paired.user);
    setNeedsLibrarySetup(paired.needs_library_setup);
    setInitialLibraryRoot(paired.library_root);
    setBackendReady(true);
  }, []);

  const handleOfflineResume = useCallback(async () => {
    const resumed = await api.offlineResume();
    if (resumed.access_token) {
      setAuthToken(resumed.access_token);
    }
    setAuthNotice(null);
    setAuthUser(resumed.user);
    setNeedsLibrarySetup(resumed.needs_library_setup);
    setInitialLibraryRoot(resumed.library_root);
  }, []);

  const handleLogout = useCallback(async () => {
    const isPairedDevice = Boolean(authUser?.via_device_session);
    try {
      if (isPairedDevice) {
        await api.revokeSelfLanDevice();
      } else {
        await api.logout();
      }
    } catch {
      // ignore if backend already unreachable
    }
    if (!isPairedDevice) {
      await signOutSupabase();
    }
    setAuthToken(null);
    setStoredLanToken(null);
    setAuthUser(null);
    setAuthNotice(null);
    setNeedsLibrarySetup(false);
  }, [authUser?.via_device_session]);

  useEffect(() => {
    setOnUnauthorized(() => {
      const hadPaired = Boolean(getStoredLanToken());
      setAuthToken(null);
      setStoredLanToken(null);
      setAuthUser(null);
      if (hadPaired) {
        setAuthNotice("当前手机设备访问权限已过期或已在桌面端被移除，请重新配对。");
      }
    });
    return () => setOnUnauthorized(null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timerId: number | undefined;
    let attempt = 0;

    // 捕获扫码打开链接时附带的 pair_token / code / server 参数，并清理地址栏避免刷新重放
    let qrTokenParam = "";
    let codeParam = "";
    if (typeof window !== "undefined" && window.location.search) {
      const params = new URLSearchParams(window.location.search);
      qrTokenParam = (params.get("pair_token") || params.get("qr_token") || "").trim();
      codeParam = (params.get("code") || "").replace(/\D+/g, "");
      const serverParam = (params.get("server") || "").trim();
      if (serverParam) {
        setStoredServerUrl(serverParam);
      }
      if (qrTokenParam || codeParam || serverParam) {
        params.delete("pair_token");
        params.delete("qr_token");
        params.delete("code");
        params.delete("server");
        const nextQs = params.toString();
        const nextUrl = `${window.location.pathname}${nextQs ? `?${nextQs}` : ""}${window.location.hash}`;
        window.history.replaceState({}, "", nextUrl);
      }
    }

    const boot = async () => {
      try {
        setBootError(null);
        await resolveServerBridge();
        if (cancelled) return;

        const savedLanToken = getStoredLanToken();
        const hasPairingParam = Boolean(qrTokenParam || codeParam.length === 6);

        // 并行发起健康检查、离线态检查与 Supabase 本地会话读取，消除串行等待
        const [health, prefetchedOffline, prefetchedSession] = await Promise.all([
          api.getHealth(),
          hasPairingParam || savedLanToken
            ? Promise.resolve(null as OfflineAuthStatus | null)
            : api.getOfflineStatus().catch(() => null),
          hasPairingParam || savedLanToken || !supabaseClient
            ? Promise.resolve(null)
            : supabaseClient.auth
                .getSession()
                .then((res) => ({ ok: !res.error, session: res.data.session, error: res.error }))
                .catch(() => ({ ok: false, session: null, error: new Error("session_error") })),
        ]);
        if (cancelled) return;

        setBackendReady(true);
        setInitialLibraryRoot(health.library_root);

        // 1) 若通过手机扫码链接携带一次性 QR / 配对码进入，自动兑换 30 天局域网令牌
        if (qrTokenParam || codeParam.length === 6) {
          setBootStatusText("正在验证手机扫码配对凭据...");
          try {
            const paired = await api.exchangeLanPairing({
              ...(qrTokenParam ? { qr_token: qrTokenParam } : {}),
              ...(codeParam.length === 6 ? { code: codeParam } : {}),
              device_name: guessDefaultDeviceName(),
            });
            qrTokenParam = "";
            codeParam = "";
            if (!cancelled) {
              handleLanPaired(paired);
              setAuthChecking(false);
            }
            return;
          } catch (pairErr) {
            qrTokenParam = "";
            codeParam = "";
            setAuthToken(null);
            setStoredLanToken(null);
            if (!cancelled) {
              setAuthNotice(
                pairErr instanceof Error
                  ? `扫码配对失败：${pairErr.message}`
                  : "扫码配对链接已失效，请在桌面端重新生成"
              );
            }
          }
        }

        setBootStatusText("本地服务已就绪，正在核验登录态...");

        // 2) 若移动端已持有 30 天局域网设备令牌，向桌面后端校验是否仍有效（支持踢下线）
        if (savedLanToken) {
          setAuthToken(savedLanToken);
          try {
            const me = await api.getMe();
            if (me.user) {
              if (!cancelled) {
                setAuthUser(me.user);
                setNeedsLibrarySetup(!me.user.library_root);
                setInitialLibraryRoot(me.user.library_root || health.library_root);
                setAuthChecking(false);
              }
              return;
            }
          } catch {
            // 401 or revoked device token -> clear stale token
          }
          setAuthToken(null);
          setStoredLanToken(null);
          if (!cancelled) {
            setAuthNotice("手机配对授权已失效或已在桌面端被踢下线，请重新配对。");
          }
        }

        let localOffline: OfflineAuthStatus | null = prefetchedOffline;
        if (localOffline === null && (hasPairingParam || savedLanToken)) {
          try {
            localOffline = await api.getOfflineStatus();
          } catch {
            // remote LAN client without token: requires explicit login
          }
        }

        let cloudUnreachable = typeof navigator !== "undefined" && !navigator.onLine;
        if (supabaseClient) {
          try {
            const sessionState =
              prefetchedSession ??
              (await supabaseClient.auth
                .getSession()
                .then((res) => ({ ok: !res.error, session: res.data.session, error: res.error })));
            if (!sessionState || !sessionState.ok || sessionState.error) {
              cloudUnreachable = true;
            } else if (sessionState.session?.access_token) {
              try {
                await handleBackendVerify(sessionState.session.access_token);
                if (!cancelled) setAuthChecking(false);
                return;
              } catch (verifyErr) {
                setAuthToken(null);
                const msg = verifyErr instanceof Error ? verifyErr.message : String(verifyErr);
                if (
                  (typeof navigator !== "undefined" && !navigator.onLine) ||
                  /公钥|网络|network|fetch|timeout/i.test(msg)
                ) {
                  cloudUnreachable = true;
                }
              }
            }
          } catch {
            cloudUnreachable = true;
          }
        }

        // 无网或 Supabase 不可达时，仅允许本机桌面端在 7 天宽限期内无感放行；移动端一律走配对/登录卡片
        const isLocalLoopback =
          typeof window !== "undefined" &&
          ["127.0.0.1", "localhost", "tauri.localhost"].includes(window.location.hostname);
        if (localOffline?.valid && cloudUnreachable && !isMobileDeviceOrViewport() && isLocalLoopback) {
          try {
            await handleOfflineResume();
            if (!cancelled) setAuthChecking(false);
            return;
          } catch {
            // fallback to clean login screen
          }
        }

        if (!cancelled) {
          setBootStatusText("本地 AI 服务已就绪，请登录 PixelFlow 账号");
          setAuthChecking(false);
        }
      } catch (err) {
        if (cancelled) return;
        const desktopLocalBoot = isTauriRuntime() && !getStoredServerUrl();
        const retryDelays = [120, 180, 250, 350, 500, 750, 1000];
        if (desktopLocalBoot && attempt < 40) {
          const delayMs = retryDelays[Math.min(attempt, retryDelays.length - 1)];
          attempt += 1;
          setBootStatusText(
            attempt >= 6
              ? "正在启动本地图库与 AI 引擎，请稍候..."
              : "正在连接本地桌面后端..."
          );
          timerId = window.setTimeout(() => void boot(), delayMs);
          return;
        }
        setBackendReady(false);
        setAuthChecking(false);
        setBootError(String(err));
        setBootStatusText(`无法连接桌面后端 (${String(err)})`);
      }
    };

    void boot();
    return () => {
      cancelled = true;
      if (timerId !== undefined) window.clearTimeout(timerId);
    };
  }, [bootEpoch, handleBackendVerify, handleLanPaired, handleOfflineResume]);

  useEffect(() => {
    if (!supabaseClient) return;
    const { data } = supabaseClient.auth.onAuthStateChange((event, session) => {
      if (event === "TOKEN_REFRESHED" && session?.access_token) {
        setAuthToken(session.access_token);
        void api.verifyAuth(session.access_token).catch(() => {});
      } else if (event === "SIGNED_OUT" && !getStoredLanToken()) {
        setAuthToken(null);
        setAuthUser(null);
      }
    });
    return () => data.subscription.unsubscribe();
  }, []);

  if (authChecking) {
    return (
      <div className={`auth-gate-shell ${isMobileViewport ? "mobile-auth-shell" : ""}`}>
        <div
          className={`auth-card ${isMobileViewport ? "mobile-auth-card" : ""}`}
          style={{ textAlign: "center", padding: "36px 28px" }}
        >
          <div className={`auth-logo-wrap ${isMobileViewport ? "mobile-auth-logo" : ""}`} style={{ margin: "0 auto 14px" }}>
            <img src="/icon.png" alt="PixelFlow Studio" />
          </div>
          <h2 style={{ margin: "0 0 8px", fontSize: "16px" }}>PixelFlow Studio V3</h2>
          <p style={{ margin: 0, fontSize: "12.5px", color: isMobileViewport ? "#64748b" : "var(--text-secondary)" }}>
            {bootStatusText}
          </p>
        </div>
      </div>
    );
  }

  if (!authUser && !backendReady && bootError) {
    return (
      <>
        <div className={`auth-gate-shell ${isMobileViewport ? "mobile-auth-shell" : ""}`}>
          <div className={`auth-card ${isMobileViewport ? "mobile-auth-card" : ""}`} style={{ padding: "24px" }}>
            <ErrorState
              title="本地服务连接失败"
              description={bootStatusText}
              detail={bootError}
              onRetry={() => setBootEpoch((v) => v + 1)}
              retryLabel="重试连接后端"
            />
            <div style={{ display: "flex", justifyContent: "center", gap: "8px", marginTop: "12px" }}>
              <button type="button" className="btn btn-sm" onClick={() => setServerModalOpen(true)}>
                📡 配置服务端地址
              </button>
            </div>
          </div>
        </div>
        <ServerConnectionModal
          open={serverModalOpen}
          isMobile={isMobileViewport}
          onClose={() => setServerModalOpen(false)}
          onConnected={() => setBootEpoch((v) => v + 1)}
          onPaired={(paired) => {
            handleLanPaired(paired);
            setAuthChecking(false);
          }}
        />
      </>
    );
  }

  if (!authUser) {
    return (
      <>
        <AuthGatePage
          backendReady={backendReady}
          bootStatusText={bootStatusText}
          initialNotice={authNotice}
          onAuthenticated={handleBackendVerify}
          onPaired={handleLanPaired}
          onServerConnected={() => setBootEpoch((v) => v + 1)}
          onOpenServerConfig={() => setServerModalOpen(true)}
        />
        <ServerConnectionModal
          open={serverModalOpen}
          isMobile={isMobileViewport}
          onClose={() => setServerModalOpen(false)}
          onConnected={() => setBootEpoch((v) => v + 1)}
          onPaired={(paired) => {
            handleLanPaired(paired);
            setAuthChecking(false);
          }}
        />
      </>
    );
  }

  return (
    <WorkspacePage
      authUser={authUser}
      needsLibrarySetup={needsLibrarySetup}
      initialLibraryRoot={initialLibraryRoot}
      onCompleteLibrarySetup={async (libraryRoot) => {
        await api.selectWorkspace(libraryRoot, true);
        setNeedsLibrarySetup(false);
        setInitialLibraryRoot(libraryRoot);
      }}
      onLogout={handleLogout}
    />
  );
};

export default App;
