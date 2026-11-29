"""User preferences and local system diagnostics settings routes."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.chatbot.ollama_client import OllamaClient
from backend.config import APP_VERSION, get_app_data_dir, get_pdf_dir, get_tesseract_cmd

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsUpdatePayload(BaseModel):
    preferences: dict[str, str]


@router.get("")
def get_settings(request: Request):
    db = request.app.state.db
    with db.read_connection() as conn:
        prefs = {
            r["key"]: r["value"]
            for r in conn.execute("SELECT key, value FROM user_preferences ORDER BY key").fetchall()
        }
    ollama = OllamaClient(
        base_url=prefs.get("ollama_base_url", "http://127.0.0.1:11434"),
        model=prefs.get("ollama_model", "llama3.1:8b"),
    ).health()

    tess_cmd = get_tesseract_cmd()
    return {
        "preferences": prefs,
        "diagnostics": {
            "app_version": APP_VERSION,
            "app_data_dir": str(get_app_data_dir()),
            "database_path": str(db.db_path),
            "pdf_archive_dir": str(get_pdf_dir()),
            "tesseract_available": bool(tess_cmd),
            "tesseract_path": tess_cmd,
            "ollama": ollama,
        },
    }


@router.put("")
def update_settings(request: Request, payload: SettingsUpdatePayload):
    allowed = {
        "ollama_base_url",
        "ollama_model",
        "github_repo",
        "auto_update_on_startup",
        "auto_scrape_on_startup",
        "initial_backfill_completed",
        "scrape_max_new_docs_per_run",
        "download_concurrency",
        "request_delay_seconds",
        "default_sort_order",
    }
    db = request.app.state.db
    with db.transaction() as conn:
        for k, v in payload.preferences.items():
            if k in allowed:
                conn.execute(
                    """
                    INSERT INTO user_preferences (key, value, updated_at)
                    VALUES (?, ?, datetime('now'))
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now')
                    """,
                    (k, str(v).strip()),
                )
    return get_settings(request)
