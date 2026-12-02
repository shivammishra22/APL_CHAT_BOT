"""
FastAPI application.

  uvicorn app.main:app --host 0.0.0.0 --port 8000          (dev:  add --reload)
  http://localhost:8000/        -> web chat
  http://localhost:8000/docs    -> interactive API docs
"""
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import routes_chat, routes_docs, routes_health
from app.config import get_settings
from app.logging_config import setup_logging
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse


logger = logging.getLogger("app.api")

WEB_DIR = Path(__file__).parent / "web"
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"  # React build

@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    s = get_settings()
    for d in s.departments:
        (s.data_dir / d).mkdir(parents=True, exist_ok=True)
    s.processed_dir.mkdir(parents=True, exist_ok=True)
    try:
        from app.api.deps import get_registry
        get_registry().ensure_schema()
        logger.info("Database schema ready")
    except Exception as e:      # start anyway; /ready reports the problem
        logger.error("Database not reachable at startup: %s", e)
    watcher = None
    if s.watch_enabled:
        from app.api.deps import get_pipeline
        from app.ingestion.watcher import FolderWatcher
        watcher = FolderWatcher(get_pipeline())
        watcher.start()
    if not s.api_key:
        logger.warning("API_KEY is not set — API is open to anyone who can reach it")
    logger.info("API started (env=%s, llm=%s, embeddings=%s)", s.app_env, s.llm_model, s.embedding_model)
    yield
    if watcher:
        watcher.stop()
    logger.info("API stopped")


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Company RAG Assistant", version="1.0.0", lifespan=lifespan,
                  docs_url="/docs", redoc_url=None)

    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:8]
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        if request.url.path not in ("/health", "/favicon.ico"):
            logger.info("%s %s %s %d %.0fms", rid, request.method, request.url.path,
                        response.status_code, (time.perf_counter() - t0) * 1000)
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    app.include_router(routes_health.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_docs.router)

    @app.get("/", include_in_schema=False)
    def web_ui():
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/api/config", include_in_schema=False)
    def public_config():
        return {"departments": s.departments, "auth_required": bool(s.api_key)}

    if FRONTEND_DIST.is_dir():
        # React app (npm run build). Hashed JS/CSS under /assets, everything else -> index.html
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            f = (FRONTEND_DIST / full_path).resolve()
            if full_path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
                return FileResponse(f)                       # apl-banner.jpg, favicon.svg, ...
            return FileResponse(FRONTEND_DIST / "index.html")
    else:
        logger.warning("frontend/dist not found — serving the basic page. Run: cd frontend && npm run build")

        @app.get("/", include_in_schema=False)
        def web_ui():
            return FileResponse(WEB_DIR / "index.html")

    return app


app = create_app()