"""health, ready, meta, workflow, media."""

from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from app.config import CODE_DIR
from app.data.normalize import id_sort_key

from ..errors import ApiError

router = APIRouter()
VERSION = "0.5.0"


def _git_sha() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=CODE_DIR, capture_output=True, text=True, timeout=5)  # noqa: S607
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> dict[str, object]:
    st = request.app.state
    checks = {"repository": getattr(st, "repo", None) is not None, "graph": getattr(st, "graph", None) is not None,
              "llm": st.settings.llm_mode != "required" or st.llm.has_keys}
    if not all(checks.values()):
        raise ApiError(503, "not_ready", "service not ready", checks=checks)
    return {"status": "ready", "checks": checks}


@router.get("/meta")
async def meta(request: Request) -> dict[str, object]:
    st = request.app.state
    return {"version": VERSION, "git_sha": st.git_sha, "counts": st.repo.counts(),
            "load_seconds": round(st.repo.load_seconds, 3), "settings": st.settings.public_dict(), "llm_keys": st.llm.status()}


@router.get("/workflow")
async def workflow(request: Request) -> dict[str, object]:
    return request.app.state.graph.to_json()


@router.get("/media/{ad_id}/{index}")
async def media(request: Request, ad_id: str, index: int) -> FileResponse:
    repo = request.app.state.repo
    ad = repo.ads.get(ad_id)
    if ad is None:
        raise ApiError(404, "ad_not_found", f"unknown ad {ad_id}")
    if not 0 <= index < len(ad.media_paths):
        raise ApiError(404, "media_not_found", f"{ad_id} has {len(ad.media_paths)} media file(s)")
    root = (Path(repo.dataset_dir) / "media").resolve()
    path = (Path(repo.dataset_dir) / ad.media_paths[index]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ApiError(404, "media_not_found", "media file not available")
    return FileResponse(path)


def sorted_ids(ids: list[str]) -> list[str]:
    return sorted(ids, key=id_sort_key)
