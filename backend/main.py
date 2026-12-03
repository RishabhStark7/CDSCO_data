"""FastAPI application entry point for CDSCO Regulatory Intelligence Engine."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api import (
    routes_analytics,
    routes_chatbot,
    routes_decisions,
    routes_documents,
    routes_drugs,
    routes_export,
    routes_search,
    routes_settings,
    routes_sync,
)
from backend.config import APP_NAME, APP_VERSION, FRONTEND_DIR
from backend.database.db import DatabaseManager, get_db
from backend.updates.worker import UpdateWorker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def create_app(db_manager: DatabaseManager | None = None, enable_startup_updates: bool | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = db_manager or get_db()
        db.initialize()
        worker = UpdateWorker(db)
        app.state.db = db
        app.state.worker = worker

        # Seed supplied official CDSCO sample PDFs on a fresh empty database so the dashboard is immediately useful
        with db.read_connection() as conn:
            doc_cnt = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
        if doc_cnt == 0 and os.environ.get("CDSCO_SKIP_SAMPLE_SEED") != "1":
            logger.info("Empty local database detected; indexing supplied official CDSCO sample PDFs...")
            worker.ingest_sample_pdfs()

        # Launch non-blocking background startup update check (sync + CDSCO check)
        should_run_startup = (
            enable_startup_updates
            if enable_startup_updates is not None
            else (os.environ.get("CDSCO_DISABLE_STARTUP_UPDATE") != "1")
        )
        if should_run_startup:
            with db.read_connection() as conn:
                prefs = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM user_preferences").fetchall()
                }
            if prefs.get("auto_update_on_startup", "true").lower() == "true":
                run_scrape = prefs.get("auto_scrape_on_startup", "true").lower() == "true"
                worker.start_background_update(run_sync=True, run_scrape=run_scrape)

        yield

        worker.stop()

    app = FastAPI(
        title=APP_NAME,
        version=APP_VERSION,
        description="Local-first pharmaceutical regulatory intelligence platform for Indian CDSCO committee decisions.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:8000", "http://127.0.0.1:8000", "*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def no_cache_frontend(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response

    # API routers
    app.include_router(routes_analytics.router)
    app.include_router(routes_drugs.router)
    app.include_router(routes_search.router)
    app.include_router(routes_decisions.router)
    app.include_router(routes_documents.router)
    app.include_router(routes_chatbot.router)
    app.include_router(routes_sync.router)
    app.include_router(routes_export.router)
    app.include_router(routes_settings.router)

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "app": APP_NAME,
            "version": APP_VERSION,
            "database": str(app.state.db.db_path),
        }

    # Serve locally bundled frontend assets (zero CDN requirement)
    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    @app.get("/drugs/{drug_id}", include_in_schema=False)
    def serve_dashboard(drug_id: str | None = None):
        index_path = FRONTEND_DIR / "index.html"
        if index_path.exists():
            return FileResponse(str(index_path))
        return {"message": f"{APP_NAME} API is running. Frontend index.html not found."}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=False)
