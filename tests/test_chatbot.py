"""Tests for grounded AI chatbot, regulatory status safeguards, strict FDC exclusion, and Ollama-offline resilience."""

from __future__ import annotations

from backend.chatbot.rag import RegulatoryChatbot
from backend.database.db import DatabaseManager


def test_chatbot_grounded_approval_and_prohibition_safeguards(sample_db: DatabaseManager):
    bot = RegulatoryChatbot(sample_db)

    # Approval check for Denecimig (SEC recommended clinical trial — NOT final verified approval!)
    r_den = bot.ask("Is Denecimig approved?")
    assert r_den["records_found"] >= 1
    assert r_den["regulatory_status"]["is_final_verified"] is False
    assert r_den["regulatory_status"]["status_category"] == "Committee approval recommended"
    assert len(r_den["citations"]) >= 1
    assert "cdsco.gov.in" in (r_den["citations"][0]["original_pdf_url"] or "")

    # Prohibition list query -> finds Lindane and clearly separates committee recommendation from legal ban
    r_proh = bot.ask("Which drugs were recommended for prohibition?")
    assert r_proh["records_found"] >= 1
    assert any((c["drug_name"] or "").lower() == "lindane" for c in r_proh["citations"])
    assert r_proh["regulatory_status"]["status_category"] == "Prohibition recommended"
    assert r_proh["regulatory_status"]["is_final_verified"] is False

    # DTAB discussions involving Nicotine
    r_nic = bot.ask("Show DTAB discussions involving nicotine.")
    assert r_nic["records_found"] >= 1
    assert any((c["drug_name"] or "").lower() == "nicotine" for c in r_nic["citations"])


def test_chatbot_strict_fdc_no_result_and_external_search_fallback(sample_db: DatabaseManager):
    bot = RegulatoryChatbot(sample_db)
    res = bot.ask("Is tadalafil + paracetamol approved?")

    assert res["records_found"] == 0
    assert res["citations"] == []
    assert res["regulatory_status"]["status_category"] == "Final status unknown"
    assert "No matching CDSCO records" in res["answer"]
    assert "Absence of records does not establish" in res["answer"]
    # External search links preserve BOTH requested ingredients
    ext = res["external_search"]
    assert "Tadalafil" in ext["cdsco_search"]["query"]
    assert "Paracetamol" in ext["cdsco_search"]["query"]
    assert ext["google_search"]["url"].startswith("https://www.google.com/search?q=")
    assert "site%3Acdsco.gov.in" in ext["cdsco_search"]["url"]


def test_chatbot_manufacturer_query(sample_db: DatabaseManager):
    bot = RegulatoryChatbot(sample_db)
    res = bot.ask("Which manufacturers submitted proposals involving Marstacimab?")
    assert res["records_found"] == 1
    assert "Pfizer" in res["answer"]


def test_phase4_pms_and_phase3_cleared_approval_intelligence(temp_db: DatabaseManager):
    """Verify Phase IV / PMS and Phase III cleared records are treated as approved, while rejected waivers are NOT."""
    from backend.database.repository import RegulatoryRepository
    from backend.search.approval_intelligence import list_all_approval_evidence

    repo = RegulatoryRepository(temp_db)
    with temp_db.transaction() as conn:
        doc_id, doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "SEC Evaluation 2026",
                "committee_code": "SEC",
                "meeting_date": "2026-10-15",
                "source_url": "https://cdsco.gov.in/test/sec_p4.pdf",
                "processing_status": "extracted",
            },
        )
        # 1. Phase IV / PMS approved -> Treated as Approved
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-10-15",
                "agenda_number": "1",
                "drug_name": "Vonoprazan",
                "ingredients": ["Vonoprazan"],
                "manufacturer_name": "M/s. Logos Pharma",
                "exact_recommendation": "After detailed deliberation, the committee recommended grant of permission to conduct Phase IV Post Marketing Surveillance (PMS) study.",
                "decision_classification": "Permission Recommended",
                "original_pdf_url": "https://cdsco.gov.in/test/sec_p4.pdf",
            },
        )
        # 2. Phase III cleared & manufacture/market recommended -> Treated as Approved
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-10-15",
                "agenda_number": "2",
                "drug_name": "Apalutamide",
                "ingredients": ["Apalutamide"],
                "manufacturer_name": "M/s. MSN Laboratories",
                "exact_recommendation": "The firm presented Phase III clinical trial report. After detailed deliberation, the committee recommended for grant of permission to manufacture and market the drug.",
                "decision_classification": "Permission Recommended",
                "original_pdf_url": "https://cdsco.gov.in/test/sec_p4.pdf",
            },
        )
        # 3. Rejected Phase III waiver -> MUST NOT be treated as approved!
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-10-15",
                "agenda_number": "3",
                "drug_name": "RejectedDrugX",
                "ingredients": ["RejectedDrugX"],
                "manufacturer_name": "M/s. Example Pharma",
                "exact_recommendation": "The firm requested Phase III clinical trial waiver. After detailed deliberation, the committee did not recommend grant of Phase III waiver.",
                "decision_classification": "Not Recommended",
                "original_pdf_url": "https://cdsco.gov.in/test/sec_p4.pdf",
            },
        )

    ev = list_all_approval_evidence(temp_db)
    names = {r["drug_name"] for r in ev["results"]}
    assert "Vonoprazan" in names
    assert "Apalutamide" in names
    assert "RejectedDrugX" not in names

    bot = RegulatoryChatbot(temp_db)
    r_vono = bot.ask("Is Vonoprazan approved?")
    assert "Phase IV" in r_vono["regulatory_status"]["status_category"]
    assert r_vono["regulatory_status"]["is_inferred_approved"] is True

    r_apa = bot.ask("Is Apalutamide approved?")
    assert "Phase III Cleared" in r_apa["regulatory_status"]["status_category"]
    assert r_apa["regulatory_status"]["is_inferred_approved"] is True

    r_rej = bot.ask("Is RejectedDrugX approved?")
    assert r_rej["regulatory_status"]["status_category"] == "Not recommended"

    r_list = bot.ask("List all drugs approved for Phase 4 PMS or Phase 3 cleared")
    assert r_list["records_found"] == 2


def test_approved_new_drugs_single_salt_vs_fdc_parsing():
    """Verify official CDSCO Approved New Drugs salt parser distinguishes Single Salts vs FDCs accurately."""
    from scraper.extraction import _parse_approved_salt_and_fdc

    # Single salt with repeated Bulk Drug & Tablets wording -> MUST be Single Salt, NOT FDC!
    s1 = _parse_approved_salt_and_fdc("Letermovir Bulk Drug & Letermovir Tablets 240mg and 480 mg")
    assert s1["is_fdc"] is False
    assert s1["proposal_type"] == "Single Salt"
    assert len(s1["ingredients"]) == 1
    assert s1["ingredients"][0]["canonical"].lower() == "letermovir"

    # Single salt with salt form + formulation -> MUST be Single Salt!
    s2 = _parse_approved_salt_and_fdc("Vonoprazan fumarate Bulk drug & Vonoprazan tablets 10mg/20mg")
    assert s2["is_fdc"] is False
    assert s2["proposal_type"] == "Single Salt"

    # True FDC with '+' -> MUST be FDC with 2 ingredients!
    f1 = _parse_approved_salt_and_fdc("Netupitant 300 mg + Palonosetron 0.5 mg Capsule")
    assert f1["is_fdc"] is True
    assert f1["proposal_type"] == "FDC"
    assert len(f1["ingredients"]) == 2
    assert "Netupitant" in f1["fdc_composition"] and "Palonosetron" in f1["fdc_composition"]

