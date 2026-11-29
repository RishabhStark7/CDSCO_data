"""Database schema, FTS5, deduplication, document versioning, and audit correction tests."""

from __future__ import annotations

from backend.database.db import DatabaseManager
from backend.database.repository import RegulatoryRepository
from backend.updates.worker import UpdateWorker

REQUIRED_TABLES = {
    "documents",
    "document_versions",
    "meetings",
    "decisions",
    "ingredients",
    "ingredient_aliases",
    "drugs",
    "drug_ingredients",
    "manufacturers",
    "manufacturer_aliases",
    "committees",
    "committee_subdivisions",
    "decision_references",
    "scrape_history",
    "extraction_errors",
    "review_queue",
    "synchronization_history",
    "database_versions",
    "user_preferences",
    "decision_corrections",
    "decisions_fts",
    "documents_fts",
}


def test_schema_creates_all_required_tables_and_fts5(temp_db: DatabaseManager):
    with temp_db.read_connection() as conn:
        tables = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert REQUIRED_TABLES.issubset(tables)
    assert fk == 1


def test_duplicate_prevention_on_repeated_sample_ingestion(temp_db: DatabaseManager):
    worker = UpdateWorker(temp_db)
    first = worker.ingest_sample_pdfs()
    first_total = sum(r["decisions_extracted"] for r in first)
    assert first_total == 30  # 3 SEC + 1 TC + 26 DTAB

    second = worker.ingest_sample_pdfs()
    second_added = sum(r["decisions_added"] for r in second)
    assert second_added == 0

    with temp_db.read_connection() as conn:
        dec_cnt = conn.execute("SELECT COUNT(*) AS c FROM decisions").fetchone()["c"]
        doc_cnt = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
    assert doc_cnt == 3
    assert dec_cnt == 30


def test_revised_pdf_version_tracking(temp_db: DatabaseManager):
    repo = RegulatoryRepository(temp_db)
    with temp_db.transaction() as conn:
        doc_id1, uid1, is_new1 = repo.upsert_document(
            conn,
            {
                "title": "SEC Test Meeting",
                "committee_code": "SEC",
                "source_url": "https://cdsco.gov.in/test/sec1.pdf",
                "file_sha256": "aaa111",
            },
        )
        doc_id2, uid2, is_rev = repo.upsert_document(
            conn,
            {
                "title": "SEC Test Meeting (Revised)",
                "committee_code": "SEC",
                "source_url": "https://cdsco.gov.in/test/sec1.pdf",
                "file_sha256": "bbb222",
            },
        )
        versions = conn.execute(
            "SELECT version_number, file_sha256 FROM document_versions WHERE document_id = ? ORDER BY version_number",
            (doc_id1,),
        ).fetchall()

    assert doc_id1 == doc_id2
    assert uid1 == uid2
    assert is_new1 is True
    assert is_rev is True
    assert len(versions) == 2
    assert versions[0]["file_sha256"] == "aaa111"
    assert versions[1]["file_sha256"] == "bbb222"


def test_manual_correction_preserves_audit_history(sample_db: DatabaseManager):
    repo = RegulatoryRepository(sample_db)
    with sample_db.read_connection() as conn:
        dec = conn.execute("SELECT id, drug_name FROM decisions WHERE drug_name = 'Denecimig'").fetchone()
    assert dec is not None
    dec_id = int(dec["id"])

    updated = repo.apply_manual_correction(
        decision_id=dec_id,
        updates={"brand_name": "Mim8-Test", "verification_status": "Manually Corrected"},
        reason="Verified against sponsor dossier",
    )
    assert updated["brand_name"] == "Mim8-Test"
    assert updated["verification_status"] == "Manually Corrected"

    with sample_db.read_connection() as conn:
        audit = conn.execute(
            "SELECT field_name, original_value, new_value, reason FROM decision_corrections WHERE decision_id = ?",
            (dec_id,),
        ).fetchall()
    assert any(a["field_name"] == "brand_name" and a["original_value"] is None and a["new_value"] == "Mim8-Test" for a in audit)
