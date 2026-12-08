"""图库工作区管理、目录扫描与本地拖拽批量导入路由 (FR-101)。"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.watcher import is_supported_image

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


class SelectWorkspaceRequest(BaseModel):
    library_root: str = Field(..., min_length=1)
    scan_on_switch: bool = False


class ImportPathsRequest(BaseModel):
    paths: list[str] = Field(..., min_length=1)
    copy_outside_files: bool = True


@router.get("")
def get_workspace_info(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    return {
        "library_root": str(runtime.paths.root),
        "inbox_mobile_dir": str(runtime.paths.inbox_mobile_dir),
        "pixelflow_dir": str(runtime.paths.pixelflow_dir),
        "watcher_running": runtime.watcher.is_running,
    }


@router.get("/tree")
def get_workspace_directory_tree(request: Request) -> dict[str, Any]:
    """返回真实本地物理目录树预览文本，供界面目录规范透视弹窗展示 (PRD 2.2)。"""
    runtime = request.app.state.runtime
    root = runtime.paths.root
    lines: list[str] = [f"{root.name}/"]

    def _walk(dir_path: Path, prefix: str, depth: int) -> None:
        if depth > 3:
            return
        try:
            entries = sorted(
                [p for p in dir_path.iterdir() if p.name not in {".DS_Store"}],
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except OSError:
            return
        # 每个目录最多展示前 8 个文件，避免超大相册拖慢响应
        shown = entries[:8]
        omitted = len(entries) - len(shown)
        for idx, entry in enumerate(shown):
            is_last = idx == len(shown) - 1 and omitted == 0
            branch = "└── " if is_last else "├── "
            if entry.is_dir():
                lines.append(f"{prefix}{branch}{entry.name}/")
                ext_prefix = prefix + ("    " if is_last else "│   ")
                _walk(entry, ext_prefix, depth + 1)
            else:
                lines.append(f"{prefix}{branch}{entry.name}")
        if omitted > 0:
            lines.append(f"{prefix}└── ... (+{omitted} 项)")

    _walk(root, "", 0)
    return {
        "library_root": str(root),
        "tree_text": "\n".join(lines),
    }


@router.post("/select")
def select_workspace(body: SelectWorkspaceRequest, request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    new_paths = runtime.switch_library_root(body.library_root)
    user = getattr(request.state, "user", None)
    auth_service = getattr(request.app.state, "auth_service", None)
    if user is not None and auth_service is not None:
        auth_service.store.set_user_library_root(user.user_id, str(new_paths.root))
    runtime.sd_service.set_workspace_ready(True)
    scanned = runtime.watcher.scan_inbox_and_root() if body.scan_on_switch else []
    return {
        "library_root": str(new_paths.root),
        "watcher_running": runtime.watcher.is_running,
        "scanned_count": len(scanned),
    }


@router.post("/scan")
def scan_workspace_inbox(request: Request) -> dict[str, Any]:
    runtime = request.app.state.runtime
    results = runtime.watcher.scan_inbox_and_root()
    return {
        "processed": len(results),
        "results": results,
    }


@router.post("/import-paths")
def import_local_paths(body: ImportPathsRequest, request: Request) -> dict[str, Any]:
    """FR-101 接收桌面端拖拽的文件或文件夹路径并执行只读导入归档。"""
    runtime = request.app.state.runtime
    target_files: list[Path] = []
    for raw_p in body.paths:
        p = Path(raw_p).expanduser().resolve()
        if not p.exists():
            continue
        if p.is_file():
            if is_supported_image(p):
                target_files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and not runtime.paths.is_in_pixelflow(child) and is_supported_image(child):
                    target_files.append(child)

    results: list[dict[str, Any]] = []
    for f in target_files:
        res = runtime.pipeline.ingest_file(f, copy_instead_of_move=body.copy_outside_files)
        results.append(res)

    return {
        "total_candidates": len(target_files),
        "ingested": sum(1 for r in results if r.get("status") == "ingested"),
        "duplicates": sum(1 for r in results if r.get("status") == "duplicate"),
        "results": results,
    }


@router.post("/upload")
async def upload_photo(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    """接收单张照片上传至 `Inbox_Mobile/` 并立即完成自动分类归档（亦为 Phase 5 快捷指令预留）。"""
    runtime = request.app.state.runtime
    filename = Path(file.filename or "upload.jpg").name
    if not filename:
        raise HTTPException(status_code=400, detail="Missing filename")

    from app.core.file_ops import resolve_non_conflicting_path

    dst = resolve_non_conflicting_path(runtime.paths.inbox_mobile_dir, filename)
    runtime.watcher.mark_internal_path(dst)
    tmp = dst.with_name(f".{dst.name}.upload.tmp")
    with tmp.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    tmp.replace(dst)

    if not is_supported_image(dst):
        dst.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Unsupported image format: {filename}")

    return runtime.pipeline.ingest_file(dst)
