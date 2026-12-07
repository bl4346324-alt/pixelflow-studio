import React, { useCallback, useEffect, useRef, useState } from "react";
import { useMobileViewport } from "../hooks/useMobileViewport";
import {
  api,
  getApiBase,
  getConfiguredServerUrl,
  setStoredServerUrl,
  testServerConnection,
} from "../services/api";
import { isSupabaseConfigured, signInWithEmail, signUpWithEmail } from "../services/supabase";
import type { LanPairingExchangeResponse } from "../types/pixelflow";
import { guessDefaultDeviceName, parsePairingInput } from "../utils/pairing";

interface AuthGatePageProps {
  backendReady: boolean;
  bootStatusText: string;
  initialNotice?: string | null;
  onAuthenticated: (accessToken: string) => Promise<void>;
  onPaired?: (paired: LanPairingExchangeResponse) => void;
  onServerConnected?: () => void;
  onOpenServerConfig: () => void;
}

type DesktopTab = "login" | "register";
type MobileAuthMode = "pair" | "account";

export const AuthGatePage: React.FC<AuthGatePageProps> = ({
  backendReady,
  bootStatusText,
  initialNotice = null,
  onAuthenticated,
  onPaired,
  onServerConnected,
  onOpenServerConfig,
}) => {
  const isMobile = useMobileViewport();
  const supabaseReady = isSupabaseConfigured();

  // Shared Supabase account state
  const [accountTab, setAccountTab] = useState<DesktopTab>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(initialNotice);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  // Mobile-dedicated pairing state
  const [mobileMode, setMobileMode] = useState<MobileAuthMode>("pair");
  const [serverInput, setServerInput] = useState(
    () => getConfiguredServerUrl() || getApiBase() || ""
  );
  const [localBackendReady, setLocalBackendReady] = useState(backendReady);
  const [showServerEditor, setShowServerEditor] = useState(!backendReady);
  const [testingServer, setTestingServer] = useState(false);

  const [pairCodeInput, setPairCodeInput] = useState("");
  const [pairLinkInput, setPairLinkInput] = useState("");
  const [showQrExtras, setShowQrExtras] = useState(false);

  // Optional live camera QR scanning via native BarcodeDetector (Android Chrome / WebView)
  const [cameraActive, setCameraActive] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const scanTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setLocalBackendReady(backendReady);
    if (!backendReady) {
      setShowServerEditor(true);
    }
  }, [backendReady]);

  useEffect(() => {
    if (initialNotice) {
      setErrorMsg(initialNotice);
    }
  }, [initialNotice]);

  const stopCameraScanner = useCallback(() => {
    if (scanTimerRef.current !== null) {
      window.clearInterval(scanTimerRef.current);
      scanTimerRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    setCameraActive(false);
  }, []);

  useEffect(() => () => stopCameraScanner(), [stopCameraScanner]);

  const handleTestServer = async (targetUrl?: string): Promise<boolean> => {
    const candidate = (targetUrl ?? serverInput).trim();
    if (!candidate) {
      setErrorMsg("请先填写电脑局域网地址，例如 http://192.168.1.100:8000");
      return false;
    }
    setTestingServer(true);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const healthResp = await testServerConnection(candidate);
      setStoredServerUrl(candidate);
      setServerInput(getConfiguredServerUrl() || candidate);
      setLocalBackendReady(true);
      setShowServerEditor(false);
      setInfoMsg(`已连通电脑图库：${healthResp.library_root}`);
      onServerConnected?.();
      return true;
    } catch (err) {
      setLocalBackendReady(false);
      setErrorMsg(`无法连接电脑端：${err instanceof Error ? err.message : String(err)}`);
      return false;
    } finally {
      setTestingServer(false);
    }
  };

  const executePairing = useCallback(
    async (rawInput: string) => {
      const parsed = parsePairingInput(rawInput);
      if (!parsed.code && !parsed.qrToken) {
        setErrorMsg("请输入电脑端显示的 6 位数字配对码，或粘贴扫码链接");
        return;
      }

      setSubmitting(true);
      setErrorMsg(null);
      setInfoMsg(null);
      try {
        if (parsed.serverUrl) {
          await testServerConnection(parsed.serverUrl);
          setStoredServerUrl(parsed.serverUrl);
          setServerInput(parsed.serverUrl);
          setLocalBackendReady(true);
        } else if (!localBackendReady) {
          if (serverInput.trim()) {
            await testServerConnection(serverInput);
            setStoredServerUrl(serverInput);
            setLocalBackendReady(true);
          } else {
            throw new Error("请先填写并连接电脑端服务地址，再验证配对码");
          }
        }

        const res = await api.exchangeLanPairing({
          ...(parsed.qrToken ? { qr_token: parsed.qrToken } : {}),
          ...(parsed.code ? { code: parsed.code } : {}),
          device_name: guessDefaultDeviceName(),
        });
        stopCameraScanner();
        if (onPaired) {
          onPaired(res);
        } else {
          await onAuthenticated(res.access_token);
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      } finally {
        setSubmitting(false);
      }
    },
    [localBackendReady, onAuthenticated, onPaired, stopCameraScanner]
  );

  const handleStartCameraScan = async () => {
    setErrorMsg(null);
    const DetectorCtor = (window as unknown as {
      BarcodeDetector?: new (opts?: { formats?: string[] }) => {
        detect: (src: ImageBitmapSource) => Promise<Array<{ rawValue?: string }>>;
      };
    }).BarcodeDetector;

    if (!DetectorCtor || !navigator.mediaDevices?.getUserMedia) {
      setShowQrExtras(true);
      setInfoMsg("当前浏览器不支持网页直扫，请用手机相机扫电脑二维码打开，或直接粘贴扫码链接。");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
      });
      streamRef.current = stream;
      setCameraActive(true);
      const detector = new DetectorCtor({ formats: ["qr_code"] });

      window.setTimeout(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play().catch(() => {});
        }
      }, 40);

      scanTimerRef.current = window.setInterval(async () => {
        const video = videoRef.current;
        if (!video || video.readyState < 2) return;
        try {
          const hits = await detector.detect(video);
          const rawValue = hits?.[0]?.rawValue?.trim();
          if (rawValue) {
            stopCameraScanner();
            await executePairing(rawValue);
          }
        } catch {
          // ignore transient frame decode error
        }
      }, 280);
    } catch {
      stopCameraScanner();
      setShowQrExtras(true);
      setInfoMsg("未开启相机权限，请用手机相机扫码打开，或直接粘贴扫码链接。");
    }
  };

  const handleAccountSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);

    if (!email.trim() || !password) {
      setErrorMsg("请输入邮箱与密码");
      return;
    }
    if (!localBackendReady) {
      setErrorMsg("请先连接本地电脑后端服务");
      return;
    }
    if (!supabaseReady) {
      setErrorMsg("请先配置 frontend/.env.local 中的 Supabase URL 与 Publishable Key");
      return;
    }

    setSubmitting(true);
    try {
      if (accountTab === "login") {
        const session = await signInWithEmail(email, password);
        await onAuthenticated(session.access_token);
      } else {
        const { session, confirmationRequired } = await signUpWithEmail(email, password, displayName);
        if (session) {
          await onAuthenticated(session.access_token);
        } else if (confirmationRequired) {
          setInfoMsg("注册成功！请前往邮箱查收验证邮件并点击确认链接，然后返回登录。");
          setAccountTab("login");
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  // Dedicated simplified mobile light-themed login / LAN pairing card
  if (isMobile) {
    const activeServerLabel = getConfiguredServerUrl() || getApiBase() || "同源主机";
    return (
      <div className="auth-gate-shell mobile-auth-shell">
        <div className="auth-card mobile-auth-card">
          <div className="auth-brand-row">
            <div className="auth-logo-wrap mobile-auth-logo">
              <img src="/icon.png" alt="PixelFlow Studio" />
            </div>
            <div style={{ minWidth: 0 }}>
              <h1 className="auth-title mobile-auth-title">PixelFlow 手机端</h1>
              <p className="auth-subtitle mobile-auth-subtitle">连接电脑桌面图库</p>
            </div>
          </div>

          {/* Minimal LAN status strip */}
          <div className={`mob-auth-server-box ${localBackendReady ? "compact" : "wait"}`}>
            <div className="mob-auth-server-head">
              <span className={`auth-dot ${localBackendReady ? "ok" : "wait"}`} />
              <span className="mob-auth-server-text">
                {localBackendReady ? `已连入 (${activeServerLabel})` : "未连接电脑图库"}
              </span>
              <button
                type="button"
                className="mob-auth-server-toggle"
                onClick={() => setShowServerEditor((v) => !v)}
              >
                {showServerEditor ? "收起" : localBackendReady ? "切换" : "配置地址"}
              </button>
            </div>

            {showServerEditor && (
              <div className="mob-auth-server-editor">
                <input
                  type="url"
                  inputMode="url"
                  className="mob-auth-input"
                  value={serverInput}
                  onChange={(e) => setServerInput(e.target.value)}
                  placeholder="例如 http://192.168.1.100:8000"
                />
                <button
                  type="button"
                  className="mob-auth-btn-secondary"
                  disabled={testingServer}
                  onClick={() => void handleTestServer()}
                >
                  {testingServer ? "连接中..." : "测试并保存"}
                </button>
              </div>
            )}
          </div>

          <div className="auth-tabs mobile-auth-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mobileMode === "pair"}
              className={`auth-tab mobile-auth-tab ${mobileMode === "pair" ? "active" : ""}`}
              onClick={() => {
                setMobileMode("pair");
                setErrorMsg(null);
              }}
            >
              配对码登录
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mobileMode === "account"}
              className={`auth-tab mobile-auth-tab ${mobileMode === "account" ? "active" : ""}`}
              onClick={() => {
                setMobileMode("account");
                setErrorMsg(null);
              }}
            >
              邮箱登录
            </button>
          </div>

          {mobileMode === "pair" ? (
            <form
              className="auth-form"
              onSubmit={(e) => {
                e.preventDefault();
                void executePairing(pairLinkInput.trim() || pairCodeInput);
              }}
            >
              <div className="auth-field mobile-auth-field">
                <div className="mob-field-label-row">
                  <span>6 位配对码</span>
                  <button
                    type="button"
                    className="mob-inline-text-action"
                    onClick={() => {
                      if (cameraActive) {
                        stopCameraScanner();
                      } else if (!showQrExtras) {
                        void handleStartCameraScan();
                      } else {
                        setShowQrExtras(false);
                      }
                    }}
                  >
                    {cameraActive ? "关闭相机" : showQrExtras ? "收起扫码/链接" : "扫码或粘贴链接"}
                  </button>
                </div>
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  className="mob-otp-input"
                  value={pairCodeInput}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val.includes("pair_token=") || val.startsWith("http") || val.startsWith("{")) {
                      setPairLinkInput(val);
                      setPairCodeInput("");
                      setShowQrExtras(true);
                      return;
                    }
                    setPairCodeInput(val.replace(/[^\d\s-]/g, "").slice(0, 9));
                  }}
                  placeholder="输入电脑端 6 位数字"
                />
              </div>

              {cameraActive && (
                <div className="mob-qr-camera-wrap">
                  <video ref={videoRef} playsInline muted className="mob-qr-video" />
                  <span className="mob-qr-hint">将桌面端二维码置于画面中央</span>
                </div>
              )}

              {showQrExtras && (
                <label className="auth-field mobile-auth-field">
                  <input
                    type="text"
                    value={pairLinkInput}
                    onChange={(e) => setPairLinkInput(e.target.value)}
                    placeholder="粘贴扫码链接 http://192.168.x.x:8000/?pair_token=..."
                  />
                </label>
              )}

              {errorMsg && <div className="auth-alert error mobile-auth-alert">{errorMsg}</div>}
              {infoMsg && <div className="auth-alert info mobile-auth-alert">{infoMsg}</div>}

              <button
                type="submit"
                className="btn btn-primary auth-submit-btn mob-auth-submit"
                disabled={submitting}
              >
                {submitting ? "验证中..." : "进入相册"}
              </button>
            </form>
          ) : (
            <form className="auth-form" onSubmit={handleAccountSubmit}>
              <div className="mob-auth-subtabs">
                <button
                  type="button"
                  className={`mob-subtab ${accountTab === "login" ? "active" : ""}`}
                  onClick={() => setAccountTab("login")}
                >
                  登录
                </button>
                <button
                  type="button"
                  className={`mob-subtab ${accountTab === "register" ? "active" : ""}`}
                  onClick={() => setAccountTab("register")}
                >
                  注册
                </button>
              </div>

              {accountTab === "register" && (
                <label className="auth-field mobile-auth-field">
                  <span>昵称（可选）</span>
                  <input
                    type="text"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    placeholder="例如：Alex"
                    autoComplete="name"
                  />
                </label>
              )}

              <label className="auth-field mobile-auth-field">
                <span>邮箱</span>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@example.com"
                  autoComplete="email"
                  required
                />
              </label>

              <label className="auth-field mobile-auth-field">
                <span>密码</span>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="至少 6 位密码"
                  autoComplete={accountTab === "login" ? "current-password" : "new-password"}
                  minLength={6}
                  required
                />
              </label>

              {errorMsg && <div className="auth-alert error mobile-auth-alert">{errorMsg}</div>}
              {infoMsg && <div className="auth-alert info mobile-auth-alert">{infoMsg}</div>}

              <button
                type="submit"
                className="btn btn-primary auth-submit-btn mob-auth-submit"
                disabled={submitting || !localBackendReady}
              >
                {submitting ? "验证中..." : accountTab === "login" ? "登录" : "注册"}
              </button>
            </form>
          )}
        </div>
      </div>
    );
  }

  // Desktop auth gate
  return (
    <div className="auth-gate-shell">
      <div className="auth-card">
        <div className="auth-brand-row">
          <div className="auth-logo-wrap">
            <img src="/icon.png" alt="PixelFlow Studio" />
          </div>
          <div>
            <h1 className="auth-title">PixelFlow Studio</h1>
            <p className="auth-subtitle">登录账号后即可访问本机图库、AI 选片与双引擎修图</p>
          </div>
        </div>

        <div className="auth-status-strip">
          <span className={`auth-dot ${localBackendReady ? "ok" : "wait"}`} />
          <span>{bootStatusText}</span>
          {(!localBackendReady || /连接|后端/.test(bootStatusText)) && (
            <button type="button" className="auth-link-btn" onClick={onOpenServerConfig}>
              设置服务地址
            </button>
          )}
        </div>

        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={accountTab === "login"}
            className={`auth-tab ${accountTab === "login" ? "active" : ""}`}
            onClick={() => {
              setAccountTab("login");
              setErrorMsg(null);
            }}
          >
            登录账号
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={accountTab === "register"}
            className={`auth-tab ${accountTab === "register" ? "active" : ""}`}
            onClick={() => {
              setAccountTab("register");
              setErrorMsg(null);
            }}
          >
            注册新账号
          </button>
        </div>

        <form className="auth-form" onSubmit={handleAccountSubmit}>
          {accountTab === "register" && (
            <label className="auth-field">
              <span>昵称 / 工作室名称（可选）</span>
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="例如：Alex Studio"
                autoComplete="name"
              />
            </label>
          )}

          <label className="auth-field">
            <span>邮箱地址</span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
              autoComplete="email"
              required
            />
          </label>

          <label className="auth-field">
            <span>密码</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="至少 6 位密码"
              autoComplete={accountTab === "login" ? "current-password" : "new-password"}
              minLength={6}
              required
            />
          </label>

          {!supabaseReady && (
            <div className="auth-alert warn">
              尚未检测到 <code>VITE_SUPABASE_URL</code> 与 <code>VITE_SUPABASE_PUBLISHABLE_KEY</code>，请检查{" "}
              <code>frontend/.env.local</code>。
            </div>
          )}

          {errorMsg && <div className="auth-alert error">{errorMsg}</div>}
          {infoMsg && <div className="auth-alert info">{infoMsg}</div>}

          <button
            type="submit"
            className="btn btn-primary auth-submit-btn"
            disabled={submitting || !localBackendReady}
          >
            {submitting
              ? "正在验证..."
              : accountTab === "login"
                ? "登录并进入工作台"
                : "注册并验证邮箱"}
          </button>
        </form>

        <div className="auth-privacy-note">
          照片与 AI 选片全量保留在本地磁盘，绝不上传任何用户原图到云端。
        </div>
      </div>
    </div>
  );
};
