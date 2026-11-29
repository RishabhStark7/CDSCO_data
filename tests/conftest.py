"""Shared pytest fixtures for fast isolated SQLite databases and FastAPI TestClient."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.database.db import DatabaseManager
from backend.main import create_app
from backend.updates.worker import UpdateWorker


@pytest.fixture(scope="session")
def _sample_db_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Ingest the three supplied official CDSCO sample PDFs once per session, then clone per test."""
    base = tmp_path_factory.mktemp("cdsco_sample_template")
    db_file = base / "template.db"
    db = DatabaseManager(db_file)
    db.initialize()
    worker = UpdateWorker(db)
    worker.ingest_sample_pdfs()
    return db_file


@pytest.fixture
def temp_db(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(tmp_path / "test_cdsco.db")
    db.initialize()
    return db


@pytest.fixture
def sample_db(tmp_path: Path, _sample_db_template: Path) -> DatabaseManager:
    target = tmp_path / "sample_cdsco.db"
    shutil.copy2(_sample_db_template, target)
    return DatabaseManager(target)


@pytest.fixture
def api_client(sample_db: DatabaseManager, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("CDSCO_DISABLE_STARTUP_UPDATE", "1")
    monkeypatch.setenv("CDSCO_SKIP_SAMPLE_SEED", "1")
    app = create_app(db_manager=sample_db, enable_startup_updates=False)
    with TestClient(app) as client:
        yield client
