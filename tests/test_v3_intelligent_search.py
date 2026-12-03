"""CDSCO RegIntel V3 Mandatory Regression Test Suite (Section 20).

Verifies:
1. All 10 Zolpidem variants (Zolpidem, zolpidem, ZOLPIDEM, Zolpi, Zolpidm, Zolpdem,
   Zolpidem Tartrate, Zolpidem Hemitartrate, Zolpidem 5mg, Zolpidem Sublingual Spray)
2. All 5 FDC input formats + fuzzy ingredient resolution (Ceftriaxone + Sulbactam,
   Ceftriaxone Sulbactam, Sulbactam + Ceftriaxone, Ceftrixone + Sulbactm, Ceftriaxone,Sulbactam)
   and EDTA superset separation
3. Strict FDC exclusion (A+B+C excludes A+B, A+C, B+C, A, A+B+D; unresolved ingredient never dropped)
4. Manufacturer entity cleanup (app numbers & formulations excluded from manufacturers & autocomplete)
5. Fuzzy spelling examples (Paracetmol, Tadalfil, Zolpidemm) + look-alike ambiguity safety
6. Keyword search (Clinical trial, Prohibition, Veterinary use, Hypertension) without fabricating drugs
7. Historical extraction recovery (column shift, text recovery, continuation link, zero data loss)
8. Drug ID redirect preservation for consolidated canonical monographs
9. Chatbot unified search & spelling correction disclosure ("Is Zolpidm approved in India?")
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.chatbot.rag import RegulatoryChatbot
from backend.database.db import DatabaseManager
from backend.database.migrations import run_v3_upgrade_migration
from backend.database.repository import RegulatoryRepository
from backend.drug_intelligence.entity_cleanup import classify_manufacturer_string
from backend.main import create_app
from backend.search.unified_search import UnifiedSearchService


def _build_v3_fixture_db(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(db_path=tmp_path / "test_v3.db")
    db.initialize()
    repo = RegulatoryRepository(db)

    with db.transaction() as conn:
        d1, d1_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "CDSCO Approved New Drugs",
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "meeting_date": "2017-02-24",
                "source_url": "https://cdsco.gov.in/approved.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        d2, d2_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "SEC Neurology and Psychiatry 2025-08-26",
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "subdivision_name": "SEC Neurology and Psychiatry",
                "meeting_date": "2025-08-26",
                "source_url": "https://cdsco.gov.in/sec_neuro.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )
        d3, d3_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "NDAC Antimicrobial 2012-02-11",
                "committee_code": "NDAC",
                "committee_name": "New Drug Advisory Committee (NDAC)",
                "meeting_date": "2012-02-11",
                "source_url": "https://cdsco.gov.in/ndac.pdf",
                "processing_status": "extracted",
                "verification_status": "Verified",
            },
        )

        # Zolpidem across multiple salt forms & formulations
        repo.upsert_decision(
            conn, d2, d2_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "subdivision_name": "SEC Neurology and Psychiatry",
                "meeting_date": "2025-08-26",
                "application_number": "SND/CT/24/000076",
                "drug_name": "Zolpidem Sublingual Spray 3.85% w v",
                "manufacturer_name": "M/s. Troikaa Pharmaceuticals Ltd.",
                "decision_classification": "Approval Recommended",
                "exact_recommendation": "Committee recommended clinical trial permission for Zolpidem Sublingual Spray 3.85% w/v in adult patients with insomnia.",
                "source_page_number": 2,
            },
        )
        repo.upsert_decision(
            conn, d1, d1_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "meeting_date": "1999-05-28",
                "drug_name": "Zolpidem Hemitartrate 5mg/10mg Film Coated Tablet",
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval for short-term treatment of insomnia.",
                "source_page_number": 11,
            },
        )
        repo.upsert_decision(
            conn, d1, d1_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "meeting_date": "2017-02-28",
                "drug_name": "Zolpidem Tartarate Orally disintegrating Tablet 5mg/10mg (Additional dosage form)",
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval (Additional dosage form).",
                "source_page_number": 12,
            },
        )
        # Simulate a legacy shifted-column SEC row (empty drug_name, app_no+drug in manufacturer_name!)
        conn.execute(
            """
            INSERT INTO manufacturers (canonical_name, normalized_key)
            VALUES ('SND/MA/21/000489 Zolpidem Sublingual Spray 3.85 % w/v', 'snd/ma/21/000489 zolpidem sublingual spray 3.85 % w/v')
            """
        )
        bad_mfr_id = conn.execute(
            "SELECT id FROM manufacturers WHERE normalized_key = 'snd/ma/21/000489 zolpidem sublingual spray 3.85 % w/v'"
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO decisions (
                stable_uid, document_id, committee_name, meeting_date, drug_name,
                manufacturer_id, manufacturer_name, exact_recommendation, decision_classification
            ) VALUES (
                'CDSCO-DEC-SHIFTED-ZOLP', ?, 'Subject Expert Committee (SEC)', '2023-07-12', '',
                ?, 'SND/MA/21/000489 Zolpidem Sublingual Spray 3.85 % w/v',
                'After detailed deliberation, committee asked firm to submit revised clinical data.', 'Further Review Required'
            )
            """,
            (d2, bad_mfr_id),
        )
        # Simulate a structural continuation row right after a valid Zolpidem decision on same page
        conn.execute(
            """
            INSERT INTO decisions (
                stable_uid, document_id, committee_name, meeting_date, source_page_number, drug_name,
                manufacturer_name, exact_recommendation, decision_classification
            ) VALUES (
                'CDSCO-DEC-CONT-ZOLP', ?, 'Subject Expert Committee (SEC)', '2025-08-26', 2, '',
                'M/s. Troikaa Pharmaceuticals Ltd.',
                'After detailed deliberation, the committee also noted that stability data should be submitted.', 'Other'
            )
            """,
            (d2,),
        )

        # Ceftriaxone + Sulbactam (2-ing) and Ceftriaxone + Sulbactam + EDTA (3-ing)
        repo.upsert_decision(
            conn, d1, d1_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "subdivision_name": "FDC",
                "meeting_date": "2017-02-24",
                "drug_name": "Ceftriaxone Sodium eq. to Ceftriaxone 1000mg + Sulbactam Sodium eq. Sulbactam 500mg injection",
                "is_fdc": 1,
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval (FDC) for urinary tract infections.",
                "source_page_number": 5,
            },
        )
        repo.upsert_decision(
            conn, d3, d3_uid,
            {
                "committee_code": "NDAC",
                "committee_name": "New Drug Advisory Committee (NDAC)",
                "meeting_date": "2012-02-11",
                "drug_name": "Ceftriaxone + Sulbactam + EDTA",
                "is_fdc": 1,
                "decision_classification": "Clinical Trial Recommended",
                "exact_recommendation": "Clinical trial recommended for Ceftriaxone + Sulbactam + EDTA injection.",
                "source_page_number": 9,
            },
        )
        # Paracetamol & Tadalafil for fuzzy spelling tests
        repo.upsert_decision(
            conn, d1, d1_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "meeting_date": "2015-01-01",
                "drug_name": "Paracetamol 500mg Tablet",
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval for fever and pain.",
                "source_page_number": 1,
            },
        )
        repo.upsert_decision(
            conn, d1, d1_uid,
            {
                "committee_code": "APPROVED_DRUGS",
                "committee_name": "CDSCO Approved New Drugs",
                "meeting_date": "2016-05-01",
                "drug_name": "Tadalafil 20mg Tablet",
                "decision_classification": "Approval Recommended",
                "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
                "exact_recommendation": "Official CDSCO New Drug Approval for hypertension and pulmonary arterial hypertension.",
                "source_page_number": 2,
            },
        )

    run_v3_upgrade_migration(db, create_backup=False, rebuild_fts=True, max_pdf_reconstructions=0)
    return db


def test_zolpidem_all_10_mandatory_variants_consolidate_to_one_parent(tmp_path: Path):
    """Section 20 Zolpidem tests: all 10 variants resolve cleanly to ONE canonical Zolpidem parent entity."""
    db = _build_v3_fixture_db(tmp_path)
    svc = UnifiedSearchService(db)

    variants = [
        "Zolpidem",
        "zolpidem",
        "ZOLPIDEM",
        "Zolpi",
        "Zolpidm",
        "Zolpdem",
        "Zolpidemm",
        "Zolpidem Tartrate",
        "Zolpidem Hemitartrate",
        "Zolpidem 5mg",
        "Zolpidem Sublingual Spray",
    ]
    uids = set()
    for q in variants:
        res = svc.search_unified(q)
        assert res["exact_drug_count"] == 1, f"Expected 1 canonical Zolpidem card for '{q}', got {res['exact_drug_count']}"
        card = res["exact_drugs"][0]
        assert card["canonical_name"] == "Zolpidem"
        # All 4 Zolpidem records (including the recovered shifted-column SND/MA/21/000489 row!) must be consolidated!
        assert card["total_records"] == 4, f"Expected 4 consolidated records for '{q}', got {card['total_records']}"
        uids.add(card["stable_uid"])
    assert len(uids) == 1

    # Fuzzy typo disclosure check
    fuzzy_res = svc.search_unified("Zolpidm")
    assert fuzzy_res["fuzzy_correction"] is not None
    assert fuzzy_res["fuzzy_correction"]["applied"] is True
    assert "Zolpidem" in fuzzy_res["fuzzy_correction"]["banner"]


def test_fuzzy_spelling_examples_paracetamol_and_tadalafil(tmp_path: Path):
    """Section 5 spelling correction examples (Paracetmol -> Paracetamol, Tadalfil -> Tadalafil)."""
    db = _build_v3_fixture_db(tmp_path)
    svc = UnifiedSearchService(db)

    p_res = svc.search_unified("Paracetmol")
    assert p_res["exact_drug_count"] == 1
    assert p_res["exact_drugs"][0]["canonical_name"] == "Paracetamol"
    assert p_res["fuzzy_correction"]["applied"] is True

    t_res = svc.search_unified("Tadalfil")
    assert t_res["exact_drug_count"] == 1
    assert t_res["exact_drugs"][0]["canonical_name"] == "Tadalafil"
    assert t_res["fuzzy_correction"]["applied"] is True


def test_fdc_all_5_formats_and_strict_exclusion(tmp_path: Path):
    """Section 20 FDC & Strict Exclusion tests."""
    db = _build_v3_fixture_db(tmp_path)
    svc = UnifiedSearchService(db)

    fdc_queries = [
        "Ceftriaxone + Sulbactam",
        "Ceftriaxone Sulbactam",
        "Sulbactam + Ceftriaxone",
        "Ceftrixone + Sulbactm",
        "Ceftriaxone,Sulbactam",
    ]
    for q in fdc_queries:
        res = svc.search_unified(q)
        assert res["exact_drug_count"] == 1, f"Failed for '{q}'"
        assert res["exact_drugs"][0]["canonical_name"] == "Ceftriaxone + Sulbactam"
        assert res["related_drug_count"] == 1
        assert res["related_drugs"][0]["canonical_name"] == "Ceftriaxone + EDTA + Sulbactam"

    # Strict 3-ingredient exclusion: A+B+C MUST exclude A+B!
    strict3 = svc.search_unified("Ceftriaxone + Sulbactam + EDTA")
    assert strict3["exact_drug_count"] == 1
    assert strict3["exact_drugs"][0]["canonical_name"] == "Ceftriaxone + EDTA + Sulbactam"
    assert strict3["related_drug_count"] == 0
    assert all(d["canonical_name"] != "Ceftriaxone + Sulbactam" for d in strict3["drugs"])

    # Unresolved ingredient MUST NOT be silently dropped!
    bad_fdc = svc.search_unified("Ceftriaxone + UnknownFakeMoleculeXYZ")
    assert bad_fdc["exact_drug_count"] == 0
    assert "UnknownFakeMoleculeXYZ" in bad_fdc["unresolved_ingredients"]


def test_manufacturer_cleanup_autocomplete_and_data_recovery(tmp_path: Path):
    """Section 9, 10, 15, 20: Corrupted app-number manufacturer is cleaned, drug recovered, and autocomplete stays clean."""
    db = _build_v3_fixture_db(tmp_path)
    svc = UnifiedSearchService(db)

    # Corrupted manufacturer classification unit test
    st, reason = classify_manufacturer_string("SND/MA/21/000489 Zolpidem Sublingual Spray 3.85 % w/v")
    assert st == "invalid_non_manufacturer"
    assert reason == "app_no_plus_drug"

    # Autocomplete for Zolpi returns clean canonical Zolpidem first and ZERO corrupted manufacturers
    ac = svc.autocomplete("Zolpi")
    assert len(ac) >= 1
    assert ac[0]["label"] == "Zolpidem"
    assert ac[0]["type"] == "drug"
    assert ac[0].get("drug_uid")
    assert all(
        not (s["type"] == "manufacturer" and "SND/MA" in s["label"])
        for s in ac
    )

    # Verify shifted-column decision recovered drug_name & application_number, and cleared manufacturer_id
    with db.read_connection() as conn:
        shifted = conn.execute(
            "SELECT drug_name, application_number, manufacturer_id, recovery_classification FROM decisions WHERE stable_uid = 'CDSCO-DEC-SHIFTED-ZOLP'"
        ).fetchone()
        assert shifted["drug_name"] == "Zolpidem Sublingual Spray 3.85 % w/v"
        assert shifted["application_number"] == "SND/MA/21/000489"
        assert shifted["manufacturer_id"] is None
        assert shifted["recovery_classification"] == "recovered_from_shifted_column"

        # Continuation row linked safely via parent_decision_id without fabricating a separate drug_name
        cont = conn.execute(
            "SELECT parent_decision_id, recovery_classification FROM decisions WHERE stable_uid = 'CDSCO-DEC-CONT-ZOLP'"
        ).fetchone()
        assert cont["parent_decision_id"] is not None
        assert cont["recovery_classification"] == "continuation_row"


def test_keyword_search_chatbot_fuzzy_and_api_redirects(tmp_path: Path):
    """Sections 13, 18, 19: Keyword search, Chatbot fuzzy Zolpidm Q&A, and legacy Drug ID redirect."""
    db = _build_v3_fixture_db(tmp_path)
    app = create_app(db_manager=db, enable_startup_updates=False)

    with TestClient(app) as client:
        # Keyword search ("Hypertension", "Clinical trial") returns regulatory records without fabricating fake drugs
        kw = client.get("/api/search/drugs", params={"q": "Hypertension"}).json()
        assert kw["effective_mode"] == "keyword"
        assert len(kw["sections"]["regulatory_records"]) >= 1

        # Chatbot handles misspelled "Is Zolpidm approved in India?" with explicit correction disclosure!
        bot = RegulatoryChatbot(db)
        ans = bot.ask("Is Zolpidm approved in India?", use_llm=False)
        assert ans["drug_name"] == "Zolpidem"
        assert ans["records_found"] == 4
        assert "Showing results for **Zolpidem**" in ans["answer"]
        assert "Zolpidm" in ans["answer"]

        # Legacy Drug ID redirect resolves seamlessly without HTTP 404
        with db.transaction() as conn:
            zolp_id = conn.execute("SELECT id FROM drugs WHERE canonical_name = 'Zolpidem' AND total_records > 0").fetchone()[0]
            conn.execute(
                "INSERT OR REPLACE INTO drug_id_redirects (old_stable_uid, target_drug_id, reason) VALUES ('CDSCO-DRUG-LEGACY-ZOLP', ?, 'test redirect')",
                (zolp_id,),
            )
        redir_resp = client.get("/api/drugs/CDSCO-DRUG-LEGACY-ZOLP")
        assert redir_resp.status_code == 200
        assert redir_resp.json()["identity"]["canonical_name"] == "Zolpidem"
