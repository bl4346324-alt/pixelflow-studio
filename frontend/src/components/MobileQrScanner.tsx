import React, { useCallback, useEffect, useRef, useState } from "react";
import { decodeQrFromImageFile, decodeQrFromVideo } from "../utils/qrDecode";

interface MobileQrScannerProps {
  open: boolean;
  busy?: boolean;
  onDetected: (rawText: string) => Promise<void> | void;
  onError?: (msg: string) => void;
  onClose: () => void;
}

export const MobileQrScanner: React.FC<MobileQrScannerProps> = ({
  open,
  busy = false,
  onDetected,
  onError,
  onClose,
}) => {
  const [cameraActive, setCameraActive] = useState(false);
  const [startingCamera, setStartingCamera] = useState(false);
  const [decodingFile, setDecodingFile] = useState(false);
  const [fallbackReason, setFallbackReason] = useState<string | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const busyDecodeRef = useRef(false);
  const cameraCaptureInputRef = useRef<HTMLInputElement | null>(null);
  const albumPickerInputRef = useRef<HTMLInputElement | null>(null);

  const stopCamera = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
    setStartingCamera(false);
  }, []);

  const handleClose = useCallback(() => {
    stopCamera();
    onClose();
  }, [onClose, stopCamera]);

  const startLiveCamera = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setFallbackReason(
        "当前网页处于局域网 HTTP 环境或浏览器限制实时相机取景，请点击下方「拍照识码」或「相册选图」。"
      );
      return;
    }

    setStartingCamera(true);
    setFallbackReason(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: "environment" },
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });
      streamRef.current = stream;
      setCameraActive(true);
      setStartingCamera(false);

      if (!canvasRef.current) {
        canvasRef.current = document.createElement("canvas");
      }

      window.setTimeout(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play().catch(() => {});
        }
      }, 30);

      timerRef.current = window.setInterval(async () => {
        if (document.visibilityState !== "visible" || busyDecodeRef.current) return;
        const video = videoRef.current;
        const canvas = canvasRef.current;
        if (!video || !canvas || video.readyState < 2) return;
        busyDecodeRef.current = true;
        try {
          const raw = await decodeQrFromVideo(video, canvas);
          if (raw) {
            stopCamera();
            await onDetected(raw);
          }
        } catch {
          // ignore transient frame error
        } finally {
          busyDecodeRef.current = false;
        }
      }, 280);
    } catch {
      stopCamera();
      setFallbackReason(
        "未能开启实时相机权限，你仍可通过下方「拍照识码」调用系统相机或从相册选择二维码截图。"
      );
    }
  }, [onDetected, stopCamera]);

  useEffect(() => {
    if (!open) {
      stopCamera();
      setFallbackReason(null);
      return;
    }
    void startLiveCamera();
    return () => {
      stopCamera();
    };
  }, [open, startLiveCamera, stopCamera]);

  const handleImageFileSelected = async (file: File | null | undefined) => {
    if (!file) return;
    setDecodingFile(true);
    try {
      const decoded = await decodeQrFromImageFile(file);
      if (!decoded) {
        onError?.("未在照片中识别到二维码，请将电脑端二维码拍清楚后重试。");
        return;
      }
      stopCamera();
      await onDetected(decoded);
    } catch (err) {
      onError?.(err instanceof Error ? err.message : "二维码图片解析失败");
    } finally {
      setDecodingFile(false);
    }
  };

  if (!open) return null;

  return (
    <div className="mob-qr-scanner-panel">
      <input
        ref={cameraCaptureInputRef}
        type="file"
        accept="image/*"
        capture="environment"
        style={{ display: "none" }}
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          void handleImageFileSelected(file);
        }}
      />
      <input
        ref={albumPickerInputRef}
        type="file"
        accept="image/*"
        style={{ display: "none" }}
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          void handleImageFileSelected(file);
        }}
      />

      {cameraActive ? (
        <div className="mob-qr-camera-wrap">
          <video ref={videoRef} playsInline muted className="mob-qr-video" />
          <div className="mob-qr-reticle" aria-hidden="true">
            <span className="mob-qr-corner tl" />
            <span className="mob-qr-corner tr" />
            <span className="mob-qr-corner bl" />
            <span className="mob-qr-corner br" />
          </div>
          <span className="mob-qr-hint">将桌面端配对二维码置于框内</span>
          <button
            type="button"
            className="mob-qr-close-pill"
            onClick={handleClose}
            aria-label="关闭扫码相机"
          >
            关闭
          </button>
        </div>
      ) : (
        <div className="mob-qr-fallback-box">
          <div className="mob-qr-fallback-title">
            {startingCamera ? "正在请求相机取景..." : "扫码连接桌面端"}
          </div>
          {fallbackReason && <div className="mob-qr-fallback-desc">{fallbackReason}</div>}
        </div>
      )}

      <div className="mob-qr-action-row">
        <button
          type="button"
          className="mob-auth-btn-secondary"
          disabled={decodingFile || busy}
          onClick={() => cameraCaptureInputRef.current?.click()}
        >
          {decodingFile ? "识别中..." : "📷 拍照识码"}
        </button>
        <button
          type="button"
          className="mob-auth-btn-secondary"
          disabled={decodingFile || busy}
          onClick={() => albumPickerInputRef.current?.click()}
        >
          🖼️ 相册选码
        </button>
        {!cameraActive && (
          <button
            type="button"
            className="mob-auth-btn-secondary"
            disabled={startingCamera || decodingFile || busy}
            onClick={handleClose}
          >
            收起
          </button>
        )}
      </div>
    </div>
  );
};
