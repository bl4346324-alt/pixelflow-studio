"""PixelFlow Studio PyInstaller Sidecar 正式入口（兼容 Windows/macOS 多进程冻结与局域网监听）。"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import sys
from pathlib import Path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PixelFlow Studio Sidecar Backend")
    parser.add_argument(
        "--host",
        default=os.environ.get("PIXELFLOW_HOST", "0.0.0.0"),
        help="Bind host (defaults to 0.0.0.0 for LAN mobile access; pass 127.0.0.1 for local-only)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PIXELFLOW_PORT", "8000")),
        help="Bind port (default 8000)",
    )
    parser.add_argument(
        "--library-root",
        default=os.environ.get("PIXELFLOW_LIBRARY_ROOT", ""),
        help="Optional library root directory override",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # Windows PyInstaller --onefile 必须在启动任何服务/子进程前调用 freeze_support()
    multiprocessing.freeze_support()

    args = parse_args(argv)
    if args.library_root:
        os.environ["PIXELFLOW_LIBRARY_ROOT"] = str(Path(args.library_root).expanduser().resolve())

    # 保证 frozen 或源码运行均能解析 `app` 包
    backend_dir = Path(__file__).resolve().parents[1]
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    import uvicorn
    from app.main import app

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        workers=1,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
