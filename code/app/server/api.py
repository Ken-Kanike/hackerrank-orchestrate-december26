"""FastAPI app factory and lifespan (plan.md Phase 5.1)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.ai.llm import LLMClient
from app.config import Settings, get_settings
from app.data.repository import Repository
from app.logging_setup import request_id_var, setup_logging
from app.runs.manager import RunManager
from app.workflows.default import build_default_graph

from . import errors
from .routes import advice, cases, live, meta, runs
from .security import RateLimiter

log = logging.getLogger(__name__)

# The 3D scene on the landing page: its runtime is served here and needs WebAssembly and a worker;
# only the scene file itself comes from Spline.
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
       "img-src 'self' data: blob:; media-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
       "connect-src 'self' data: blob: https://prod.spline.design; frame-src https://my.spline.design; "
       "frame-ancestors 'none'")


def create_app(settings: Settings | None = None, local_writes: bool = False) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging()
        repo = Repository.load(settings.dataset_dir)  # fails startup on a missing or malformed dataset
        problems = repo.integrity_problems()
        if problems:
            raise RuntimeError(f"dataset integrity problems: {problems[:5]}")
        graph = build_default_graph()
        app.state.repo, app.state.graph = repo, graph
        app.state.llm = LLMClient(settings)
        app.state.manager = RunManager(repo, graph, settings, app.state.llm)
        app.state.git_sha = meta._git_sha()
        log.info("ready: %d requests loaded in %.2fs", len(repo.requests), repo.load_seconds)
        if settings.admin_token is None and not local_writes:
            log.warning("ADMIN_TOKEN not set: write endpoints are disabled")
        try:
            yield
        finally:
            await app.state.manager.shutdown()

    app = FastAPI(title="Campaign allocation agent", version=meta.VERSION, lifespan=lifespan)
    app.state.settings = settings
    app.state.local_writes = local_writes
    app.state.plans = {}
    app.state.plan_limiter = RateLimiter(settings.plan_rate_limit_per_min)
    app.state.report_limiter = RateLimiter(settings.plan_rate_limit_per_min * 5)
    errors.install(app)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST"],
                           allow_headers=["Authorization", "Content-Type"])

    @app.middleware("http")
    async def request_id(request: Request, call_next):  # type: ignore[no-untyped-def]
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        rid = "".join(ch for ch in rid if ch.isalnum() or ch in "-_")[:64] or uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        try:
            response: Response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "no-referrer"
        response.headers["permissions-policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.scheme == "https":
            response.headers["strict-transport-security"] = "max-age=31536000"
        if request.url.path.startswith("/api") and not request.url.path.startswith("/api/media"):
            response.headers["cache-control"] = "no-store"
        if not request.url.path.startswith(("/api", "/docs", "/redoc", "/openapi")):
            response.headers["content-security-policy"] = CSP
            response.headers["cache-control"] = "no-cache"
        return response

    for r in (meta.router, cases.router, runs.router, advice.router):
        app.include_router(r, prefix="/api")
    app.include_router(live.router, prefix="/api")
    web = Path(__file__).resolve().parents[1] / "web"
    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app
