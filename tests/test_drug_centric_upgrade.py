"""Comprehensive validation suite for the Drug-Centric Regulatory Intelligence Upgrade.

Covers all 7 mandatory test cases plus non-destructive migration/rollback, intended-use
negative controls, contextual drug-scoped assistant, and 9-sheet monograph exports.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.chatbot.rag import RegulatoryChatbot
from backend.database.db import DatabaseManager
from backend.database.migrations import (
    backfill_drug_centric_layer,
    backup_database,
    rollback_database,
)
from backend.database.repository import RegulatoryRepository
from backend.drug_intelligence.intended_use import classify_decision_intended_use
from backend.main import create_app
from backend.search.engine import RegulatorySearchEngine


def _build_fixture_db(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(db_path=tmp_path / "test_drug_centric.db")
    db.initialize()
    repo = RegulatoryRepository(db)

    with db.transaction() as conn:
        # 1. Official CDSCO Approved New Drugs document
        doc_app_id, doc_app_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "CDSCO Approved New Drugs FDC List",
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "meeting_date": "2017-02-22",
                "source_url": "https://cdsco.gov.in/approved_fdc.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        # 2. SEC Antimicrobial document (2026)
        doc_sec_id, doc_sec_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "SEC Antimicrobial 2026-06-11 Recommendations",
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "subdivision_name": "SEC Antimicrobial, Antiparasitic, Antifungal and Antiviral",
                "meeting_date": "2026-06-11",
                "source_url": "https://cdsco.gov.in/sec_antimicrobial.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        # 3. NDAC 2012 document (3-ingredient FDC Ceftriaxone + Sulbactam + EDTA)
        doc_ndac_id, doc_ndac_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "NDAC Antimicrobial 2012-02-11",
                "committee_code": "NDAC",
                "committee_name": "New Drug Advisory Committee (NDAC)",
                "meeting_date": "2012-02-11",
                "source_url": "https://cdsco.gov.in/ndac_2012.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        # 4. Veterinary Ban & SEC Veterinary documents
        doc_vet_ban_id, doc_vet_ban_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "2024.12.30_S.O. 5633(E)_Notification regarding Banning Nimesulide for animal use",
                "committee_code": "BANNED_DRUGS",
                "committee_name": "CDSCO Banned Drugs (Sec. 26A)",
                "meeting_date": "2024-12-30",
                "source_url": "https://cdsco.gov.in/so_5633_nimesulide_vet.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        doc_vet_sec_id, doc_vet_sec_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "Recommendations of the SEC (Veterinary) made in its 2nd/26 meeting",
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "subdivision_name": "Veterinary",
                "meeting_date": "2026-08-21",
                "source_url": "https://cdsco.gov.in/sec_vet_2026.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )

        # ---- Ceftriaxone + Sulbactam (4 distinct records across salt/dosage variants + 1 SEC rejection) ----
        repo.upsert_decision(
            conn, doc_app_id, doc_app_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "subdivision_name": "FDC",
                "meeting_date": "2017-02-22",
                "drug_name": "Ceftriaxone (As sodium) 125mg/250mg + Sulbactam (As sodium) 62.5mg/125mg For injection (additional strength)",
                "is_fdc": 1,
                "ingredients": ["Ceftriaxone", "Sulbactam"],
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval (FDC). Indication: Acute bacterial otitis media in human patients.",
                "source_page_number": 4,
            },
        )
        repo.upsert_decision(
            conn, doc_app_id, doc_app_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "subdivision_name": "FDC",
                "meeting_date": "2017-02-23",
                "drug_name": "Ceftriaxone + Sulbactam injection (Additional Indication)",
                "is_fdc": 1,
                "ingredients": ["Ceftriaxone", "Sulbactam"],
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval (FDC). Indication: Urinary tract infections and skin & soft structure infections.",
                "source_page_number": 5,
            },
        )
        repo.upsert_decision(
            conn, doc_app_id, doc_app_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "subdivision_name": "FDC",
                "meeting_date": "2017-02-24",
                "drug_name": "Ceftriaxone Sodium eq. to Ceftriaxone Sodium 1000mg/2000mg + Sulbactam Sodium eq. Sulbactam 500mg/1000mg.injection",
                "is_fdc": 1,
                "ingredients": ["Ceftriaxone Sodium", "Sulbactam Sodium"],
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval (FDC). Indication: Lower respiratory tract infections.",
                "source_page_number": 6,
            },
        )
        repo.upsert_decision(
            conn, doc_sec_id, doc_sec_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "subdivision_name": "SEC Antimicrobial, Antiparasitic, Antifungal and Antiviral",
                "meeting_date": "2026-06-11",
                "drug_name": "Ceftriaxone Sodium IP eq. to Ceftriaxone + Sulbactam Sodium IP eq. to Sulbactam per vial",
                "is_fdc": 1,
                "manufacturer_name": "M/s. Aristo Pharmaceuticals Private Limited.",
                "ingredients": ["Ceftriaxone", "Sulbactam"],
                "decision_classification": "Not Recommended",
                "exact_recommendation": "Firm did not present adequate clinical justification for additional strength; hence not recommended.",
                "source_page_number": 2,
            },
        )

        # ---- Ceftriaxone + Sulbactam + EDTA (3-ingredient superset — MUST stay separate) ----
        repo.upsert_decision(
            conn, doc_ndac_id, doc_ndac_uid,
            {
                "committee_code": "NDAC",
                "committee_name": "New Drug Advisory Committee (NDAC)",
                "meeting_date": "2012-02-11",
                "drug_name": "Ceftriaxone + Sulbactam + EDTA",
                "is_fdc": 1,
                "manufacturer_name": "Venus Remedies Ltd.",
                "ingredients": ["Ceftriaxone", "Sulbactam", "EDTA"],
                "decision_classification": "Clinical Trial Recommended",
                "exact_recommendation": "Committee recommended clinical trial in adult patients for Ceftriaxone + Sulbactam + EDTA injection.",
                "source_page_number": 9,
            },
        )

        # ---- Single Ingredient Ceftriaxone ----
        repo.upsert_decision(
            conn, doc_app_id, doc_app_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "subdivision_name": "Single Salt",
                "meeting_date": "2010-05-10",
                "drug_name": "Ceftriaxone Sodium Injection 1g",
                "is_fdc": 0,
                "ingredients": ["Ceftriaxone"],
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval for human bacterial infections.",
                "source_page_number": 1,
            },
        )

        # ---- Human + Veterinary Coexistence: Nimesulide ----
        repo.upsert_decision(
            conn, doc_app_id, doc_app_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "subdivision_name": "Single Salt",
                "meeting_date": "1995-01-15",
                "drug_name": "Nimesulide 100 mg Tablet",
                "is_fdc": 0,
                "ingredients": ["Nimesulide"],
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval for adult human patients.",
                "source_page_number": 10,
            },
        )
        repo.upsert_decision(
            conn, doc_vet_ban_id, doc_vet_ban_uid,
            {
                "committee_code": "BANNED_DRUGS",
                "committee_name": "CDSCO Banned Drugs (Sec. 26A)",
                "meeting_date": "2024-12-30",
                "drug_name": "Notification regarding Banning Nimesulide for animal use",
                "is_fdc": 0,
                "ingredients": ["Nimesulide"],
                "application_number": "S.O. 5633(E)",
                "decision_classification": "Banned / Prohibited (Sec. 26A)",
                "verified_regulatory_status": "Official CDSCO / MoHFW Gazette Notification",
                "exact_recommendation": "Central Government prohibits manufacture, sale and distribution of all formulations of Nimesulide for animal use under Section 26A.",
                "source_page_number": 1,
            },
        )

        # ---- Pure Veterinary SEC Record ----
        repo.upsert_decision(
            conn, doc_vet_sec_id, doc_vet_sec_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "subdivision_name": "Veterinary",
                "meeting_date": "2026-08-21",
                "drug_name": "F.No: VET Form44 FF 2025 51500 Toceranib Phosphate",
                "is_fdc": 0,
                "ingredients": ["Toceranib Phosphate"],
                "proposal_description": "Toceranib Phosphate Film coated Tablets 10 mg, 15 mg and 50 mg for dogs",
                "decision_classification": "Approval Recommended",
                "exact_recommendation": "SEC (Veterinary) recommended grant of import and marketing permission for dogs.",
                "source_page_number": 3,
            },
        )

        for did in (doc_app_id, doc_sec_id, doc_ndac_id, doc_vet_ban_id, doc_vet_sec_id):
            repo.refresh_document_decision_count(conn, did)

    return db


def test_case_1_and_2_ceftriaxone_sulbactam_consolidation_and_order_independence(tmp_path: Path):
    """Test Cases 1 & 2: Ceftriaxone + Sulbactam consolidates into 1 exact drug card; reversed order returns identical entity."""
    db = _build_fixture_db(tmp_path)
    eng = RegulatorySearchEngine(db)

    res_fwd = eng.search_drugs("Ceftriaxone + Sulbactam")
    res_rev = eng.search_drugs("Sulbactam + Ceftriaxone")

    assert res_fwd["exact_drug_count"] == 1
    assert res_fwd["exact_regulatory_records"] == 4
    assert res_fwd["related_drug_count"] == 1  # Ceftriaxone + EDTA + Sulbactam
    assert res_rev["exact_drug_count"] == 1
    assert res_rev["exact_drugs"][0]["stable_uid"] == res_fwd["exact_drugs"][0]["stable_uid"]
    assert res_fwd["exact_drugs"][0]["canonical_name"] == "Ceftriaxone + Sulbactam"


def test_case_3_single_ingredient_shows_single_and_related_fdcs(tmp_path: Path):
    """Test Case 3: Single ingredient search shows 1 exact single drug + related FDCs separately."""
    db = _build_fixture_db(tmp_path)
    eng = RegulatorySearchEngine(db)

    res = eng.search_drugs("Ceftriaxone")
    assert res["exact_drug_count"] == 1
    assert res["exact_drugs"][0]["canonical_name"] == "Ceftriaxone"
    rel_names = {d["canonical_name"] for d in res["related_drugs"]}
    assert "Ceftriaxone + Sulbactam" in rel_names
    assert "Ceftriaxone + EDTA + Sulbactam" in rel_names


def test_case_4_strict_fdc_excludes_smaller_subsets(tmp_path: Path):
    """Test Case 4: Strict 3-ingredient search A+B+C NEVER returns 2-ingredient A+B or single A."""
    db = _build_fixture_db(tmp_path)
    eng = RegulatorySearchEngine(db)

    res = eng.search_drugs("Ceftriaxone + Sulbactam + EDTA")
    assert res["exact_drug_count"] == 1
    assert res["exact_drugs"][0]["canonical_name"] == "Ceftriaxone + EDTA + Sulbactam"
    assert res["related_drug_count"] == 0
    all_returned_names = {d["canonical_name"] for d in res["drugs"]}
    assert "Ceftriaxone + Sulbactam" not in all_returned_names
    assert "Ceftriaxone" not in all_returned_names


def test_case_5_human_and_veterinary_coexistence_and_negative_control(tmp_path: Path):
    """Test Case 5: Human & Veterinary records coexist cleanly; preclinical animal toxicity in human trials is NOT Veterinary."""
    db = _build_fixture_db(tmp_path)
    eng = RegulatorySearchEngine(db)

    # Nimesulide has BOTH human official approval AND veterinary Sec. 26A ban
    res = eng.search_drugs("Nimesulide")
    assert res["exact_drug_count"] == 1
    nim = res["exact_drugs"][0]
    assert nim["intended_use_summary"] == "HUMAN_AND_VETERINARY"
    assert "Approval Documented" in nim["badge_labels"]
    assert "Prohibition Documented" in nim["badge_labels"]
    assert "Approval Documented" in nim["human_status"]
    assert "Prohibition Documented" in nim["veterinary_status"]

    # Filtering by VETERINARY returns Toceranib and Nimesulide vet ban, NOT human-only Ceftriaxone+Sulbactam
    vet_res = eng.search_drugs("", intended_use="VETERINARY")
    vet_names = {d["canonical_name"] for d in vet_res["drugs"]}
    assert "Toceranib" in vet_names or "Toceranib Phosphate" in vet_names
    assert "Nimesulide" in vet_names
    assert "Ceftriaxone + Sulbactam" not in vet_names

    # Critical negative control: human clinical trial citing animal toxicity studies MUST be HUMAN, not VETERINARY!
    neg_ctrl = classify_decision_intended_use(
        {
            "committee_name": "IND Committee",
            "drug_name": "Novel Oncology Molecule X",
            "proposal_description": "Phase I clinical trial in adult cancer patients; repeat-dose animal toxicity studies in Wistar rats and beagle dogs submitted.",
            "exact_recommendation": "Committee reviewed preclinical animal studies and recommended Phase I clinical trial in patients.",
            "source_page_number": 7,
        }
    )
    assert neg_ctrl.intended_use_category == "HUMAN"


def test_case_6_scope_separation_later_sec_rejection_does_not_invalidate_official_approval(tmp_path: Path):
    """Test Case 6: Later manufacturer SEC Not Recommended MUST NOT invalidate earlier official CDSCO approvals."""
    db = _build_fixture_db(tmp_path)
    eng = RegulatorySearchEngine(db)
    cs = eng.search_drugs("Ceftriaxone + Sulbactam")["exact_drugs"][0]

    assert cs["official_approval_count"] == 3
    assert cs["rejection_count"] == 1
    assert "Approval Documented" in cs["badge_labels"]
    assert "Not Recommended" in cs["badge_labels"]
    assert "Mixed Regulatory History" in cs["badge_labels"]
    assert "do not invalidate" in cs["regulatory_summary_note"].lower()


def test_case_7_migration_reconciliation_backup_and_rollback(tmp_path: Path):
    """Test Case 7: Non-destructive backfill preserves 100% of decisions & documents, supports backup & rollback."""
    db = _build_fixture_db(tmp_path)
    bkp = backup_database(db.db_path, tag="test")
    assert bkp.exists()

    report = backfill_drug_centric_layer(db, create_backup=False, rebuild_fts=True)
    assert report["status"] == "ok"
    assert report["post_counts"]["decisions"] == report["pre_counts"]["decisions"] == 9
    assert report["post_counts"]["documents"] == report["pre_counts"]["documents"] == 5
    assert report["post_counts"]["unique_canonical_drugs"] >= 4

    # Verify rollback cleanly restores snapshot
    rollback_database(db.db_path, bkp)
    with db.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 9


def test_monograph_api_routes_exports_and_contextual_assistant(tmp_path: Path):
    """Verify /drugs/{id} HTML route, /api/drugs/{id}, 9-sheet Excel/CSV/HTML exports, and drug-scoped Assistant."""
    db = _build_fixture_db(tmp_path)
    app = create_app(db_manager=db, enable_startup_updates=False)

    with TestClient(app) as client:
        # 1. Drug search API
        sr = client.get("/api/search/drugs", params={"q": "Ceftriaxone + Sulbactam"})
        assert sr.status_code == 200
        sdata = sr.json()
        assert sdata["exact_drug_count"] == 1
        uid = sdata["exact_drugs"][0]["stable_uid"]

        # 2. Dedicated monograph permanent URL serves frontend HTML
        page_resp = client.get(f"/drugs/{uid}")
        assert page_resp.status_code == 200
        assert "text/html" in page_resp.headers["content-type"]

        # 3. Monograph JSON API has all 9 sections
        m_resp = client.get(f"/api/drugs/{uid}")
        assert m_resp.status_code == 200
        mono = m_resp.json()
        assert mono["identity"]["canonical_name"] == "Ceftriaxone + Sulbactam"
        assert len(mono["approved_formulations"]) == 3
        assert len(mono["committee_decisions"]) == 1
        assert len(mono["source_documents"]) == 2  # Deduplicated!
        assert [r["canonical_name"] for r in mono["related_fdcs"]] == ["Ceftriaxone + EDTA + Sulbactam"]

        # 4. 9-sheet Excel monograph export
        x_resp = client.get(f"/api/drugs/{uid}/export/xlsx")
        assert x_resp.status_code == 200
        wb = load_workbook(io.BytesIO(x_resp.content))
        assert wb.sheetnames == [
            "Regulatory Overview",
            "Approved Formulations",
            "Human Regulatory Records",
            "Veterinary Regulatory Records",
            "Committee Recommendations",
            "Bans and Restrictions",
            "Manufacturers",
            "Regulatory Timeline",
            "Source Documents",
        ]

        # 5. CSV & Printable HTML monograph exports
        c_resp = client.get(f"/api/drugs/{uid}/export/csv")
        assert c_resp.status_code == 200
        assert "Ceftriaxone + Sulbactam" in c_resp.text

        h_resp = client.get(f"/api/drugs/{uid}/export/html")
        assert h_resp.status_code == 200
        assert "Ceftriaxone + Sulbactam" in h_resp.text

        # 6. Contextual Drug-Scoped Assistant strictly uses this canonical drug (NOT EDTA superset!)
        chat_resp = client.post(
            "/api/chat",
            json={
                "question": "Why was a manufacturer proposal not recommended, and is this approved for human use?",
                "drug_id": uid,
                "use_llm": False,
            },
        )
        assert chat_resp.status_code == 200
        cdata = chat_resp.json()
        assert cdata["drug_id"] == uid
        assert cdata["records_found"] == 4
        assert "Aristo" in cdata["answer"]
        assert "do not invalidate" in cdata["answer"].lower()
        # Ensure EDTA superset record was NOT mixed into the selected drug's citations!
        assert all("EDTA" not in (c.get("drug_name") or "") for c in cdata["citations"])
