import jsQR from "jsqr";

interface NativeBarcodeDetector {
  detect: (src: ImageBitmapSource) => Promise<Array<{ rawValue?: string }>>;
}

type BarcodeDetectorCtor = new (opts?: { formats?: string[] }) => NativeBarcodeDetector;

let cachedNativeDetector: NativeBarcodeDetector | null | undefined;

function getNativeQrDetector(): NativeBarcodeDetector | null {
  if (cachedNativeDetector !== undefined) {
    return cachedNativeDetector;
  }
  if (typeof window === "undefined") {
    cachedNativeDetector = null;
    return null;
  }
  const Ctor = (window as unknown as { BarcodeDetector?: BarcodeDetectorCtor }).BarcodeDetector;
  if (!Ctor) {
    cachedNativeDetector = null;
    return null;
  }
  try {
    cachedNativeDetector = new Ctor({ formats: ["qr_code"] });
  } catch {
    cachedNativeDetector = null;
  }
  return cachedNativeDetector;
}

function decodeCanvasWithJsQr(canvas: HTMLCanvasElement, ctx: CanvasRenderingContext2D): string | null {
  const { width, height } = canvas;
  if (width <= 0 || height <= 0) return null;
  const imageData = ctx.getImageData(0, 0, width, height);
  const hit = jsQR(imageData.data, width, height, {
    inversionAttempts: "attemptBoth",
  });
  const text = hit?.data?.trim();
  return text || null;
}

/**
 * Decode a QR code from a live `<video>` element frame.
 * Prefers hardware-accelerated `BarcodeDetector` when available, and falls back to `jsQR`
 * so scanning works across iOS Safari, Firefox, and Android WebView without `BarcodeDetector`.
 */
export async function decodeQrFromVideo(
  video: HTMLVideoElement,
  scratchCanvas: HTMLCanvasElement
): Promise<string | null> {
  if (video.readyState < 2 || video.videoWidth <= 0 || video.videoHeight <= 0) {
    return null;
  }

  const native = getNativeQrDetector();
  if (native) {
    try {
      const hits = await native.detect(video);
      const raw = hits?.[0]?.rawValue?.trim();
      if (raw) return raw;
    } catch {
      // Fall through to pure-JS decoder
    }
  }

  const maxDim = 720;
  const scale = Math.min(1, maxDim / Math.max(video.videoWidth, video.videoHeight));
  const w = Math.max(1, Math.round(video.videoWidth * scale));
  const h = Math.max(1, Math.round(video.videoHeight * scale));
  if (scratchCanvas.width !== w) scratchCanvas.width = w;
  if (scratchCanvas.height !== h) scratchCanvas.height = h;
  const ctx = scratchCanvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(video, 0, 0, w, h);
  return decodeCanvasWithJsQr(scratchCanvas, ctx);
}

function loadImageElement(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("无法读取所选图片"));
    };
    img.src = url;
  });
}

/**
 * Decode a QR code from a captured photo or gallery image file.
 * Works even in non-HTTPS LAN browsers where `navigator.mediaDevices.getUserMedia` is restricted.
 */
export async function decodeQrFromImageFile(file: File): Promise<string | null> {
  let sourceWidth = 0;
  let sourceHeight = 0;
  let drawSource: CanvasImageSource;
  let bitmap: ImageBitmap | null = null;

  if (typeof createImageBitmap === "function") {
    try {
      bitmap = await createImageBitmap(file);
      sourceWidth = bitmap.width;
      sourceHeight = bitmap.height;
      drawSource = bitmap;
    } catch {
      const img = await loadImageElement(file);
      sourceWidth = img.naturalWidth || img.width;
      sourceHeight = img.naturalHeight || img.height;
      drawSource = img;
    }
  } else {
    const img = await loadImageElement(file);
    sourceWidth = img.naturalWidth || img.width;
    sourceHeight = img.naturalHeight || img.height;
    drawSource = img;
  }

  try {
    if (sourceWidth <= 0 || sourceHeight <= 0) {
      return null;
    }

    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return null;

    // Try 1280px downscale first (fast & handles high-res phone photos cleanly), then 720px for dense/noisy photos
    for (const maxDim of [1280, 720]) {
      const scale = Math.min(1, maxDim / Math.max(sourceWidth, sourceHeight));
      const w = Math.max(1, Math.round(sourceWidth * scale));
      const h = Math.max(1, Math.round(sourceHeight * scale));
      canvas.width = w;
      canvas.height = h;
      ctx.drawImage(drawSource, 0, 0, w, h);

      const native = getNativeQrDetector();
      if (native) {
        try {
          const hits = await native.detect(canvas);
          const raw = hits?.[0]?.rawValue?.trim();
          if (raw) return raw;
        } catch {
          // Fall through to jsQR
        }
      }

      const decoded = decodeCanvasWithJsQr(canvas, ctx);
      if (decoded) return decoded;
    }

    return null;
  } finally {
    bitmap?.close();
  }
}
