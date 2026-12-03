import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { GradingParams } from "../types/pixelflow";
import { evaluateDeltaToneTransfer } from "../utils/histogramProjection";

export interface LiveGradedImageProps {
  src: string;
  alt: string;
  className?: string;
  loading?: "eager" | "lazy";
  /** 当前 `src` 图片文件所对应的服务端已渲染参数基准 */
  serverParams: GradingParams | null;
  /** 用户拖动直方图/滑杆产生的实时草稿参数 */
  draftParams: GradingParams | null;
  /** 仅在对比视图或当前选中卡片开启实时渲染，避免列表占满 WebGL 上下文 */
  liveEnabled?: boolean;
}

interface LiveDelta {
  hasDelta: boolean;
  dExp: number;
  dShadows: number;
  dHighlights: number;
  dBlacks: number;
  dWhites: number;
  dContrast: number;
  dTemp: number;
  dVibrance: number;
}

const ZERO_DELTA: LiveDelta = {
  hasDelta: false,
  dExp: 0,
  dShadows: 0,
  dHighlights: 0,
  dBlacks: 0,
  dWhites: 0,
  dContrast: 0,
  dTemp: 0,
  dVibrance: 0,
};

const computeDelta = (
  base: GradingParams | null | undefined,
  draft: GradingParams | null | undefined
): LiveDelta => {
  if (!base || !draft) return ZERO_DELTA;
  const dExp = (draft.exposure ?? 0) - (base.exposure ?? 0);
  const dShadows = (draft.shadows ?? 0) - (base.shadows ?? 0);
  const dHighlights = (draft.highlights ?? 0) - (base.highlights ?? 0);
  const dBlacks = (draft.blacks ?? 0) - (base.blacks ?? 0);
  const dWhites = (draft.whites ?? 0) - (base.whites ?? 0);
  const dContrast = (draft.contrast ?? 0) - (base.contrast ?? 0);
  const dTemp = (draft.temperature ?? 0) - (base.temperature ?? 0);
  const dVibrance = (draft.vibrance ?? 0) - (base.vibrance ?? 0);
  const hasDelta =
    Math.abs(dExp) > 1e-4 ||
    Math.abs(dShadows) > 1e-4 ||
    Math.abs(dHighlights) > 1e-4 ||
    Math.abs(dBlacks) > 1e-4 ||
    Math.abs(dWhites) > 1e-4 ||
    Math.abs(dContrast) > 1e-4 ||
    Math.abs(dTemp) > 1e-4 ||
    Math.abs(dVibrance) > 1e-4;
  return {
    hasDelta,
    dExp,
    dShadows,
    dHighlights,
    dBlacks,
    dWhites,
    dContrast,
    dTemp,
    dVibrance,
  };
};

const VERT_SRC = `
attribute vec2 a_pos;
varying vec2 v_uv;
void main() {
  v_uv = a_pos * 0.5 + 0.5;
  gl_Position = vec4(a_pos, 0.0, 1.0);
}
`;

const FRAG_SRC = `
precision mediump float;
uniform sampler2D u_tex;
uniform float u_dExp;
uniform float u_dShadows;
uniform float u_dHighlights;
uniform float u_dBlacks;
uniform float u_dWhites;
uniform float u_dContrast;
uniform float u_dTemp;
uniform float u_dVibrance;
varying vec2 v_uv;

void main() {
  vec3 rgb = texture2D(u_tex, v_uv).rgb;

  if (abs(u_dTemp) > 0.0001) {
    float t = u_dTemp / 50.0;
    rgb.r *= (1.0 + 0.14 * t);
    rgb.b *= (1.0 - 0.14 * t);
    rgb = clamp(rgb, 0.0, 1.0);
  }

  if (abs(u_dExp) > 0.0001) {
    float gain = exp2(u_dExp);
    rgb *= gain;
    if (gain > 1.0) {
      vec3 over = max(rgb - 0.85, vec3(0.0));
      vec3 rolled = 0.85 + over / (1.0 + over * 1.4);
      rgb = mix(rgb, rolled, step(0.85, rgb));
    }
    rgb = clamp(rgb, 0.0, 1.0);
  }

  if (abs(u_dShadows) > 0.0001 || abs(u_dHighlights) > 0.0001) {
    float luma = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
    float shW = pow(clamp(1.0 - luma, 0.0, 1.0), 2.2);
    float hlW = pow(clamp(luma, 0.0, 1.0), 2.2);
    float delta = (u_dShadows / 100.0) * 0.36 * shW + (u_dHighlights / 100.0) * 0.32 * hlW;
    rgb = clamp(rgb + vec3(delta), 0.0, 1.0);
  }

  if (abs(u_dBlacks) > 0.0001 || abs(u_dWhites) > 0.0001) {
    float blackPt = -(u_dBlacks / 100.0) * 0.08;
    float whitePt = 1.0 - (u_dWhites / 100.0) * 0.08;
    float invSpan = 1.0 / max(0.2, whitePt - blackPt);
    rgb = clamp((rgb - vec3(blackPt)) * invSpan, 0.0, 1.0);
  }

  if (abs(u_dContrast) > 0.0001) {
    float c = 1.0 + (u_dContrast / 50.0) * 0.38;
    rgb = clamp((rgb - 0.5) * c + 0.5, 0.0, 1.0);
  }

  if (abs(u_dVibrance) > 0.0001) {
    float lumaNow = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
    float mx = max(rgb.r, max(rgb.g, rgb.b));
    float mn = min(rgb.r, min(rgb.g, rgb.b));
    float vib = clamp(1.0 + (u_dVibrance / 100.0) * 0.65 * (1.0 - (mx - mn)), 0.0, 2.2);
    rgb = clamp(vec3(lumaNow) + vib * (rgb - vec3(lumaNow)), 0.0, 1.0);
  }

  gl_FragColor = vec4(rgb, 1.0);
}
`;

interface GlPipeline {
  kind: "webgl";
  gl: WebGLRenderingContext;
  program: WebGLProgram;
  buffer: WebGLBuffer;
  texture: WebGLTexture;
  uniforms: Record<string, WebGLUniformLocation | null>;
}

interface Cpu2DPipeline {
  kind: "2d";
  ctx: CanvasRenderingContext2D;
  srcData: Uint8ClampedArray | null;
  w: number;
  h: number;
}

type RenderPipeline = GlPipeline | Cpu2DPipeline;

const createGlPipeline = (canvas: HTMLCanvasElement): GlPipeline | null => {
  const gl =
    (canvas.getContext("webgl", { alpha: false, antialias: false, preserveDrawingBuffer: false }) as
      | WebGLRenderingContext
      | null) ||
    (canvas.getContext("experimental-webgl", {
      alpha: false,
      antialias: false,
      preserveDrawingBuffer: false,
    }) as WebGLRenderingContext | null);
  if (!gl) return null;

  const compile = (type: number, source: string): WebGLShader | null => {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      gl.deleteShader(shader);
      return null;
    }
    return shader;
  };

  const vs = compile(gl.VERTEX_SHADER, VERT_SRC);
  const fs = compile(gl.FRAGMENT_SHADER, FRAG_SRC);
  if (!vs || !fs) return null;

  const program = gl.createProgram();
  if (!program) return null;
  gl.attachShader(program, vs);
  gl.attachShader(program, fs);
  gl.linkProgram(program);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    return null;
  }

  const buffer = gl.createBuffer();
  const texture = gl.createTexture();
  if (!buffer || !texture) {
    gl.deleteProgram(program);
    return null;
  }

  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
    gl.STATIC_DRAW
  );

  gl.useProgram(program);
  const posLoc = gl.getAttribLocation(program, "a_pos");
  gl.enableVertexAttribArray(posLoc);
  gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);

  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 1);

  const uniformNames = [
    "u_tex",
    "u_dExp",
    "u_dShadows",
    "u_dHighlights",
    "u_dBlacks",
    "u_dWhites",
    "u_dContrast",
    "u_dTemp",
    "u_dVibrance",
  ];
  const uniforms: Record<string, WebGLUniformLocation | null> = {};
  for (const name of uniformNames) {
    uniforms[name] = gl.getUniformLocation(program, name);
  }
  gl.uniform1i(uniforms.u_tex, 0);

  return { kind: "webgl", gl, program, buffer, texture, uniforms };
};

const draw2DFallbackFrame = (
  pipe: Cpu2DPipeline,
  baseline: GradingParams,
  draft: GradingParams,
  delta: LiveDelta
) => {
  if (!pipe.srcData || pipe.w <= 0 || pipe.h <= 0) return;
  const imgData = pipe.ctx.createImageData(pipe.w, pipe.h);
  const src = pipe.srcData;
  const dst = imgData.data;

  // 对大范围亮度曲线建 256 级快速查找表，再用逐像素增量叠加
  const lut = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    lut[i] = Math.round(evaluateDeltaToneTransfer(i / 255, baseline, draft) * 255);
  }
  const rMul = 1 + (delta.dTemp / 50) * 0.14;
  const bMul = 1 - (delta.dTemp / 50) * 0.14;
  const hasTemp = Math.abs(delta.dTemp) > 1e-4;

  for (let i = 0; i < src.length; i += 4) {
    let r = src[i];
    let g = src[i + 1];
    let b = src[i + 2];
    if (hasTemp) {
      r = Math.min(255, Math.max(0, Math.round(r * rMul)));
      b = Math.min(255, Math.max(0, Math.round(b * bMul)));
    }
    dst[i] = lut[r];
    dst[i + 1] = lut[g];
    dst[i + 2] = lut[b];
    dst[i + 3] = 255;
  }
  pipe.ctx.putImageData(imgData, 0, 0);
};

/**
 * 双缓冲 WebGL / 2D 实时预览图像组件：
 * 拖动直方图或微调滑块时直接在 GPU 上以 <1ms 渲染像素变化（左原右实时对照零延迟），
 * 同时后台解码最新 OpenCV 渲染图并在就绪后原子切换纹理与基准参数，全程无白屏或闪跳。
 */
export const LiveGradedImage: React.FC<LiveGradedImageProps> = ({
  src,
  alt,
  className,
  loading,
  serverParams,
  draftParams,
  liveEnabled = true,
}) => {
  const [displayedSrc, setDisplayedSrc] = useState(src);
  const [imgElementLoadedSrc, setImgElementLoadedSrc] = useState<string | null>(null);
  const [loadedState, setLoadedState] = useState<{
    src: string;
    baseline: GradingParams | null;
  } | null>(null);

  const imgRef = useRef<HTMLImageElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const pipelineRef = useRef<RenderPipeline | null>(null);
  const loadedStateRef = useRef<{
    src: string;
    baseline: GradingParams | null;
    img: HTMLImageElement;
  } | null>(null);
  const targetSrcRef = useRef(src);
  targetSrcRef.current = src;
  const serverParamsRef = useRef(serverParams);
  serverParamsRef.current = serverParams;
  const draftParamsRef = useRef(draftParams);
  draftParamsRef.current = draftParams;

  const ensurePipeline = useCallback((): RenderPipeline | null => {
    if (pipelineRef.current) return pipelineRef.current;
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const glPipe = createGlPipeline(canvas);
    if (glPipe) {
      pipelineRef.current = glPipe;
      return glPipe;
    }
    const ctx = canvas.getContext("2d");
    if (ctx) {
      const cpuPipe: Cpu2DPipeline = { kind: "2d", ctx, srcData: null, w: 0, h: 0 };
      pipelineRef.current = cpuPipe;
      return cpuPipe;
    }
    return null;
  }, []);

  const drawLiveFrame = useCallback(() => {
    if (!liveEnabled) return;
    const canvas = canvasRef.current;
    const texInfo = loadedStateRef.current;
    const draft = draftParamsRef.current;
    if (!canvas || !texInfo || !draft) return;

    const pipe = ensurePipeline();
    if (!pipe) return;
    const delta = computeDelta(texInfo.baseline, draft);

    if (pipe.kind === "webgl") {
      const { gl, program, uniforms, texture } = pipe;
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.useProgram(program);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.uniform1f(uniforms.u_dExp, delta.dExp);
      gl.uniform1f(uniforms.u_dShadows, delta.dShadows);
      gl.uniform1f(uniforms.u_dHighlights, delta.dHighlights);
      gl.uniform1f(uniforms.u_dBlacks, delta.dBlacks);
      gl.uniform1f(uniforms.u_dWhites, delta.dWhites);
      gl.uniform1f(uniforms.u_dContrast, delta.dContrast);
      gl.uniform1f(uniforms.u_dTemp, delta.dTemp);
      gl.uniform1f(uniforms.u_dVibrance, delta.dVibrance);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    } else if (texInfo.baseline) {
      draw2DFallbackFrame(pipe, texInfo.baseline, draft, delta);
    }
  }, [ensurePipeline, liveEnabled]);

  useEffect(() => {
    return () => {
      const pipe = pipelineRef.current;
      if (pipe && pipe.kind === "webgl") {
        pipe.gl.deleteTexture(pipe.texture);
        pipe.gl.deleteBuffer(pipe.buffer);
        pipe.gl.deleteProgram(pipe.program);
      }
      pipelineRef.current = null;
      loadedStateRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!liveEnabled) {
      loadedStateRef.current = null;
      setLoadedState(null);
      setDisplayedSrc(src);
      return;
    }

    const prevBasePath = loadedStateRef.current?.src.split("?")[0];
    const nextBasePath = src.split("?")[0];
    if (prevBasePath && prevBasePath !== nextBasePath) {
      loadedStateRef.current = null;
      setLoadedState(null);
      setDisplayedSrc(src);
    }

    let cancelled = false;
    let localBlobUrl: string | null = null;
    const snapshotBaseline = serverParamsRef.current ? { ...serverParamsRef.current } : null;

    const loadUntaintedImage = async () => {
      const img = new Image();
      try {
        const resp = await fetch(src);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const blob = await resp.blob();
        if (cancelled) return;
        localBlobUrl = URL.createObjectURL(blob);
        img.src = localBlobUrl;
      } catch {
        img.crossOrigin = "anonymous";
        img.src = src;
      }

      try {
        await img.decode();
      } catch {
        if (!cancelled && targetSrcRef.current === src) {
          setDisplayedSrc(src);
        }
        return;
      } finally {
        if (localBlobUrl) {
          URL.revokeObjectURL(localBlobUrl);
          localBlobUrl = null;
        }
      }

      if (cancelled || targetSrcRef.current !== src) return;

      const canvas = canvasRef.current;
      if (!canvas) {
        setDisplayedSrc(src);
        return;
      }

      const maxDim = pipelineRef.current?.kind === "2d" ? 480 : 1600;
      const nw = Math.max(1, img.naturalWidth || 800);
      const nh = Math.max(1, img.naturalHeight || 600);
      const scale = Math.min(1, maxDim / Math.max(nw, nh));
      const tw = Math.max(1, Math.round(nw * scale));
      const th = Math.max(1, Math.round(nh * scale));

      const pipe = ensurePipeline();
      if (pipe?.kind === "webgl") {
        canvas.width = tw;
        canvas.height = th;
        pipe.gl.activeTexture(pipe.gl.TEXTURE0);
        pipe.gl.bindTexture(pipe.gl.TEXTURE_2D, pipe.texture);
        pipe.gl.texImage2D(
          pipe.gl.TEXTURE_2D,
          0,
          pipe.gl.RGBA,
          pipe.gl.RGBA,
          pipe.gl.UNSIGNED_BYTE,
          img
        );
      } else if (pipe?.kind === "2d") {
        const w2d = Math.max(1, Math.round(nw * Math.min(1, 480 / Math.max(nw, nh))));
        const h2d = Math.max(1, Math.round(nh * Math.min(1, 480 / Math.max(nw, nh))));
        canvas.width = w2d;
        canvas.height = h2d;
        pipe.ctx.drawImage(img, 0, 0, w2d, h2d);
        pipe.srcData = pipe.ctx.getImageData(0, 0, w2d, h2d).data;
        pipe.w = w2d;
        pipe.h = h2d;
      }

      loadedStateRef.current = { src, baseline: snapshotBaseline, img };
      setLoadedState({ src, baseline: snapshotBaseline });
      setDisplayedSrc(src);
      drawLiveFrame();
    };

    void loadUntaintedImage();

    return () => {
      cancelled = true;
      if (localBlobUrl) {
        URL.revokeObjectURL(localBlobUrl);
      }
    };
  }, [drawLiveFrame, ensurePipeline, liveEnabled, src]);

  useEffect(() => {
    if (!liveEnabled || !loadedStateRef.current) return;
    if (loadedStateRef.current.src === src && serverParams) {
      loadedStateRef.current.baseline = { ...serverParams };
    }
    drawLiveFrame();
  }, [draftParams, drawLiveFrame, liveEnabled, serverParams, src]);

  const activeBaseline = loadedState?.baseline ?? serverParams;
  const activeDelta = useMemo(
    () => computeDelta(activeBaseline, draftParams),
    [activeBaseline, draftParams]
  );
  const sameLoadedPhoto = Boolean(loadedState && loadedState.src.split("?")[0] === src.split("?")[0]);
  const showCanvas = Boolean(
    liveEnabled &&
      sameLoadedPhoto &&
      (activeDelta.hasDelta || imgElementLoadedSrc !== displayedSrc)
  );

  // WebGL 纹理尚未首次就绪前的轻量兜底 CSS 滤镜
  const fallbackFilterStyle = useMemo<React.CSSProperties | undefined>(() => {
    if (!liveEnabled || sameLoadedPhoto || !activeDelta.hasDelta) return undefined;
    const b = Math.max(0.25, Math.min(2.6, Math.pow(2, activeDelta.dExp * 0.85)));
    const c = Math.max(0.5, Math.min(1.6, 1 + activeDelta.dContrast / 90));
    return { filter: `brightness(${b.toFixed(3)}) contrast(${c.toFixed(3)})` };
  }, [activeDelta.dContrast, activeDelta.dExp, activeDelta.hasDelta, liveEnabled, sameLoadedPhoto]);

  useLayoutEffect(() => {
    const imgEl = imgRef.current;
    if (
      imgEl &&
      imgEl.complete &&
      imgEl.naturalWidth > 0 &&
      imgEl.getAttribute("src") === displayedSrc
    ) {
      setImgElementLoadedSrc(displayedSrc);
    }
  }, [displayedSrc]);

  return (
    <>
      <img
        ref={imgRef}
        className={className}
        src={displayedSrc}
        alt={alt}
        loading={loading}
        draggable={false}
        style={fallbackFilterStyle}
        onLoad={(e) => setImgElementLoadedSrc(e.currentTarget.getAttribute("src"))}
      />
      {liveEnabled && (
        <canvas
          ref={canvasRef}
          className="live-grade-canvas"
          style={{ opacity: showCanvas ? 1 : 0 }}
          aria-hidden="true"
        />
      )}
    </>
  );
};
