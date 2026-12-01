"""Tests for CDSCO Banned Drugs (Sec. 26A), Regulatory Restrictions, ADR Safety Directives, and Chatbot priority rules."""

from __future__ import annotations

from pathlib import Path

from backend.chatbot.rag import RegulatoryChatbot, assess_regulatory_status
from backend.database.db import DatabaseManager
from backend.database.repository import RegulatoryRepository
from backend.search.approval_intelligence import evaluate_decision_approval_signal
from backend.search.restriction_intelligence import evaluate_decision_restriction_signal, list_all_restrictions
from scraper.extraction import build_adr_safety_decision


def _seed_sample_restrictions(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(tmp_path / "test_restrictions.db")
    db.initialize()
    repo = RegulatoryRepository(db)

    with db.transaction() as conn:
        doc_id, doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "List of 16 FDCs banned dated 11.06.2026",
                "committee_code": "BANNED_DRUGS",
                "committee_name": "CDSCO Banned Drugs (Sec. 26A)",
                "meeting_date": "2026-06-11",
                "source_url": "https://cdsco.gov.in/test/banned_16.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "BANNED_DRUGS",
                "committee_name": "CDSCO Banned Drugs (Sec. 26A)",
                "subdivision_name": "Banned FDC (Sec. 26A)",
                "meeting_date": "2026-06-11",
                "application_number": "S.O. 3072(E)",
                "drug_name": "Amoxicillin + Serratiopeptidase",
                "ingredients": [
                    {"raw": "Amoxicillin", "canonical": "Amoxicillin", "is_salt_form": False, "base_name": "Amoxicillin"},
                    {"raw": "Serratiopeptidase", "canonical": "Serratiopeptidase", "is_salt_form": False, "base_name": "Serratiopeptidase"},
                ],
                "active_ingredients_text": "Amoxicillin + Serratiopeptidase",
                "fdc_composition": "Amoxicillin + Serratiopeptidase",
                "is_fdc": True,
                "exact_recommendation": "Prohibited for manufacture, sale, and distribution under Section 26A. Gazette Notification: S.O. 3072(E) dated 11.06.2026.",
                "decision_classification": "Banned / Prohibited (Sec. 26A)",
                "final_regulatory_action": "Banned for Manufacture & Sale — Sec. 26A (S.O. 3072(E))",
                "verified_regulatory_status": "Official CDSCO / MoHFW Gazette Notification",
                "verification_status": "Verified",
                "original_pdf_url": "https://cdsco.gov.in/test/banned_16.pdf",
            },
        )

        # Schedule H1 restriction for Pregabalin + Official Approval for Pregabalin
        r_doc_id, r_doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "G.S.R. 377(E) Inclusion of Pregabalin in Schedule H1",
                "committee_code": "REGULATORY_RESTRICTIONS",
                "committee_name": "CDSCO Regulatory Restrictions & Safety Alerts",
                "meeting_date": "2026-05-13",
                "source_url": "https://cdsco.gov.in/test/pregabalin_h1.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        repo.upsert_decision(
            conn,
            r_doc_id,
            r_doc_uid,
            {
                "committee_code": "REGULATORY_RESTRICTIONS",
                "committee_name": "CDSCO Regulatory Restrictions & Safety Alerts",
                "subdivision_name": "Schedule Control",
                "meeting_date": "2026-05-13",
                "application_number": "G.S.R. 377(E)",
                "drug_name": "Pregabalin and its drug formulations (Schedule H1)",
                "ingredients": [
                    {"raw": "Pregabalin", "canonical": "Pregabalin", "is_salt_form": False, "base_name": "Pregabalin"}
                ],
                "active_ingredients_text": "Pregabalin",
                "is_fdc": False,
                "exact_recommendation": "Included in Schedule H1 under Drugs Rules, 1945 via G.S.R. 377(E).",
                "decision_classification": "Restricted / Regulated",
                "final_regulatory_action": "Regulatory Restriction (G.S.R. 377(E))",
                "verified_regulatory_status": "Official CDSCO / MoHFW Regulatory Order",
                "verification_status": "Verified",
                "original_pdf_url": "https://cdsco.gov.in/test/pregabalin_h1.pdf",
            },
        )

        # Official ADR Safety Directive for Lithium Carbonate
        adr_dec = build_adr_safety_decision(
            {
                "sno": "1",
                "drug_name": "Lithium Carbonate",
                "adr_detected": "Drug Reaction with Eosinophilia and Systemic symptoms Syndrome (DRESS)",
                "release_date": "2026-11-10",
                "release_date_raw": "2026-Nov-10",
                "source_url": "https://cdsco.gov.in/test/lithium_adr.pdf",
            }
        )
        repo.upsert_decision(conn, r_doc_id, r_doc_uid, adr_dec)

    return db


def test_banned_and_restricted_never_classified_as_approved(tmp_path: Path):
    db = _seed_sample_restrictions(tmp_path)
    data = list_all_restrictions(db)
    assert data["total"] == 3
    assert data["banned_sale_count"] == 1
    assert data["schedule_control_count"] == 1
    assert data["adr_safety_count"] == 1

    for row in data["results"]:
        ap = evaluate_decision_approval_signal(row)
        assert ap["is_inferred_approved"] is False
        rs = evaluate_decision_restriction_signal(row)
        assert rs["is_restricted"] is True


def test_chatbot_surfaces_sec26a_ban_and_list_intent(tmp_path: Path):
    db = _seed_sample_restrictions(tmp_path)
    bot = RegulatoryChatbot(db)

    # 1. List banned drugs intent
    res_list = bot.ask("List drugs banned for sale under Section 26A")
    assert res_list["records_found"] == 1
    assert "Amoxicillin + Serratiopeptidase" in res_list["answer"]
    assert "S.O. 3072(E)" in res_list["answer"]

    # 2. Specific FDC ban check prioritizes Sec. 26A ban over everything
    status = assess_regulatory_status(list_all_restrictions(db, category="banned_sale")["results"])
    assert "Banned" in status["status_category"]
    assert status["is_banned_for_sale"] is True
    assert "S.O. 3072(E)" in status["summary"]
