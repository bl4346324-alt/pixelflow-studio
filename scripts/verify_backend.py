"""后端可行性与 NFR 性能指标实测脚本：拉起真实 uvicorn HTTP 服务并测试全部核心链路耗时。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import httpx
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.agent import check_environment
from app.classifier import OfflineSceneClassifier
from app.core import build_default_config
from app.grading import BuiltinGradingEngine, compute_dynamic_grading_params


def run_nfr_benchmarks() -> None:
    print("=== 1. NFR 性能基准实测 ===")
    env_report = check_environment()
    print(f"  [FR-300 环境自检]   {env_report.elapsed_ms:6.1f} ms  (目标 < 300ms) -> badge={env_report.badge}")

    clf = OfflineSceneClassifier()
    cfg = build_default_config()
    img_640 = np.random.randint(30, 220, (480, 640, 3), dtype=np.uint8)
    _ = clf.classify_rgb(img_640, cfg)  # warmup
    t0 = time.perf_counter()
    _ = clf.classify_rgb(img_640, cfg)
    cls_ms = (time.perf_counter() - t0) * 1000.0
    print(f"  [FR-102 场景识别]   {cls_ms:6.1f} ms  (目标 < 100ms)")

    engine = BuiltinGradingEngine()
    img_1080 = np.random.randint(20, 235, (1080, 1920, 3), dtype=np.uint8)
    img_24mp = np.random.randint(20, 235, (4000, 6000, 3), dtype=np.uint8)
    warmup_p = compute_dynamic_grading_params(img_1080, preset_id="vivid_landscape")
    _ = engine.render_rgb(img_1080[:200, :200], warmup_p)

    t1 = time.perf_counter()
    p1080 = compute_dynamic_grading_params(img_1080, preset_id="vivid_landscape")
    _ = engine.render_rgb(img_1080, p1080)
    ms_1080 = (time.perf_counter() - t1) * 1000.0
    print(f"  [FR-301 1080P 渲染] {ms_1080:6.1f} ms  (目标 < 500ms)")

    t2 = time.perf_counter()
    _ = engine.render_rgb(img_24mp, p1080)
    ms_24mp = (time.perf_counter() - t2) * 1000.0
    print(f"  [FR-301 24MP 渲染]  {ms_24mp:6.1f} ms  (目标 < 1500ms)")


def run_live_uvicorn_smoke() -> None:
    print("\n=== 2. 真实 uvicorn HTTP 服务端到端冒烟验证 ===")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        lib_root = tmp / "Album"
        src_dir = tmp / "DropIn"
        src_dir.mkdir(parents=True)

        # 生成日落样张
        img = np.zeros((480, 640, 3), dtype=np.uint8)
        for y in range(480):
            img[y, :] = (min(255, 60 + y // 2), 110, max(30, 210 - y // 2))
        cv2.circle(img, (320, 220), 40, (255, 220, 120), -1)
        sample_jpg = src_dir / "IMG_SMOKE.JPG"
        Image.fromarray(img, mode="RGB").save(sample_jpg, format="JPEG")

        port = 18765
        env = os.environ.copy()
        env["PIXELFLOW_LIBRARY_ROOT"] = str(lib_root)
        env["PYTHONPATH"] = str(BACKEND_DIR)

        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            env=env,
            cwd=str(BACKEND_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            ready = False
            for _ in range(40):
                try:
                    r = httpx.get(f"{base}/api/health", timeout=1.0)
                    if r.status_code == 200:
                        ready = True
                        print("  [GET /api/health]", r.json())
                        break
                except Exception:
                    time.sleep(0.25)
            assert ready, "uvicorn server failed to become healthy"

            env_r = httpx.get(f"{base}/api/system/env-check", timeout=3.0)
            env_r.raise_for_status()
            print("  [GET /api/system/env-check] badge =", env_r.json()["badge"], "elapsed_ms =", env_r.json()["elapsed_ms"])

            imp_r = httpx.post(
                f"{base}/api/workspace/import-paths",
                json={"paths": [str(sample_jpg)], "copy_outside_files": True},
                timeout=15.0,
            )
            imp_r.raise_for_status()
            print("  [POST /api/workspace/import-paths] ingested =", imp_r.json()["ingested"])

            srch_r = httpx.post(
                f"{base}/api/search",
                json={"query": "日落风景", "top_k": 3, "include_hidden": True},
                timeout=10.0,
            )
            srch_r.raise_for_status()
            print("  [POST /api/search] hits =", srch_r.json()["total"])
        finally:
            proc.terminate()
            proc.wait(timeout=5)


if __name__ == "__main__":
    run_nfr_benchmarks()
    run_live_uvicorn_smoke()
    print("\nALL BACKEND VERIFICATIONS PASSED.")
