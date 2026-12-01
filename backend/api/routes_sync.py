"""Background updates, GitHub Releases sync, and publisher package build routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend.config import PROJECT_ROOT
from backend.sync.manager import SyncManager
from backend.sync.publisher import DatasetPublisher

router = APIRouter(prefix="/api", tags=["sync_and_updates"])


class TriggerUpdatePayload(BaseModel):
    run_sync: bool = True
    run_scrape: bool = True
    committee_codes: list[str] | None = None
    max_new_docs: int | None = Field(None, ge=0, le=5000)


class ProcessPendingPayload(BaseModel):
    committee_codes: list[str] | None = None
    limit: int = Field(0, ge=0, le=10000)
    year: str | None = None
    subdivision: str | None = None
    document_ids: list[int] | None = None
    include_failed: bool = False


class PublishPayload(BaseModel):
    package_type: str = Field("snapshot", description="snapshot|incremental")
    version: str = Field("v1")
    seq: int = Field(1, ge=1)
    include_unverified: bool = Field(False)
    release_base_url: str = Field("")
    output_dir: str | None = Field(None)


@router.get("/updates/status")
def get_update_status(request: Request):
    return request.app.state.worker.get_status()


@router.post("/updates/trigger")
def trigger_update(request: Request, payload: TriggerUpdatePayload):
    started = request.app.state.worker.start_background_update(
        run_sync=payload.run_sync,
        run_scrape=payload.run_scrape,
        committee_codes=payload.committee_codes,
        max_new_docs=payload.max_new_docs,
    )
    return {
        "started": started,
        "message": "Background update started." if started else "An update is already running.",
        "status": request.app.state.worker.get_status(),
    }


@router.post("/updates/process-pending")
def process_pending_pdfs(request: Request, payload: ProcessPendingPayload):
    started = request.app.state.worker.start_process_discovered(
        committee_codes=payload.committee_codes,
        limit=payload.limit,
        year=payload.year,
        subdivision=payload.subdivision,
        document_ids=payload.document_ids,
        include_failed=payload.include_failed,
    )
    return {
        "started": started,
        "message": (
            "Started background download & extraction of pending PDFs."
            if started
            else "An update or extraction job is already running."
        ),
        "status": request.app.state.worker.get_status(),
    }


@router.post("/updates/pause")
def pause_update(request: Request):
    paused = request.app.state.worker.pause()
    return {
        "paused": paused,
        "message": "Pausing gracefully after current PDF completes." if paused else "No active download job to pause.",
        "status": request.app.state.worker.get_status(),
    }


@router.post("/updates/sync-restrictions")
def sync_restrictions(request: Request):
    started = request.app.state.worker.start_restrictions_sync()
    return {
        "started": started,
        "message": (
            "Started background sync of CDSCO Banned Drugs (Sec. 26A), Gazette Restrictions & ADR Safety Alerts."
            if started
            else "Another sync or extraction job is already running."
        ),
        "status": request.app.state.worker.get_status(),
    }


@router.post("/updates/check-if-stale")
def check_updates_if_stale(request: Request, min_interval_minutes: int = 15):
    started, msg = request.app.state.worker.start_background_update_if_stale(
        min_interval_minutes=max(1, min(1440, min_interval_minutes))
    )
    return {
        "started": started,
        "message": msg,
        "status": request.app.state.worker.get_status(),
    }


@router.post("/sync/check")
def sync_from_github(request: Request):
    mgr = SyncManager(request.app.state.db)
    return mgr.sync_from_github()


@router.get("/sync/history")
def sync_and_scrape_history(request: Request):
    db = request.app.state.db
    with db.read_connection() as conn:
        sync_hist = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM synchronization_history ORDER BY id DESC LIMIT 50"
            ).fetchall()
        ]
        versions = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM database_versions ORDER BY id DESC LIMIT 20"
            ).fetchall()
        ]
        scrapes = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM scrape_history ORDER BY id DESC LIMIT 50"
            ).fetchall()
        ]
        errors = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM extraction_errors ORDER BY id DESC LIMIT 50"
            ).fetchall()
        ]
    return {
        "synchronization_history": sync_hist,
        "database_versions": versions,
        "scrape_history": scrapes,
        "extraction_errors": errors,
    }


@router.post("/sync/publish")
def publish_dataset_package(request: Request, payload: PublishPayload):
    """Authorized publisher action: generates local data-releases/ zip + manifest.json for GitHub Releases upload."""
    publisher = DatasetPublisher(request.app.state.db)
    out_dir = Path(payload.output_dir) if payload.output_dir else (PROJECT_ROOT / "data-releases")
    try:
        if payload.package_type == "incremental":
            res = publisher.build_incremental_update(
                output_dir=out_dir,
                seq=payload.seq,
                version=payload.version,
                include_unverified=payload.include_unverified,
                release_base_url=payload.release_base_url,
            )
        else:
            res = publisher.build_snapshot_release(
                output_dir=out_dir,
                version=payload.version,
                include_unverified=payload.include_unverified,
                release_base_url=payload.release_base_url,
            )
        return {"status": "packaged", **res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
