"""Tests for ingredient normalization, synonyms, salt separation, single-salt search, and strict FDC matching."""

from __future__ import annotations

from backend.database.db import DatabaseManager
from backend.database.repository import RegulatoryRepository
from backend.search.engine import RegulatorySearchEngine


def _seed_fdc_test_records(db: DatabaseManager) -> None:
    """Seed synthetic test compositions to rigorously verify Section 9 & Section 10 truth tables."""
    repo = RegulatoryRepository(db)
    compositions = [
        ("Paracetamol", ["Paracetamol"], "2025-11-10", "Approval Recommended"),
        ("Paracetamol + Caffeine", ["Paracetamol", "Caffeine"], "2025-10-05", "Not Recommended"),
        ("Paracetamol + Phenylephrine", ["Paracetamol", "Phenylephrine"], "2025-09-01", "Deferred"),
        ("Caffeine + Phenylephrine", ["Caffeine", "Phenylephrine"], "2025-08-15", "Deferred"),
        ("Paracetamol + Caffeine + Chlorpheniramine", ["Paracetamol", "Caffeine", "Chlorpheniramine"], "2025-07-20", "Not Recommended"),
        ("Paracetamol + Caffeine + Phenylephrine", ["Paracetamol", "Caffeine", "Phenylephrine"], "2026-01-15", "Additional Data Requested"),
        ("Paracetamol + Caffeine + Phenylephrine (Older)", ["Paracetamol", "Caffeine", "Phenylephrine"], "2024-03-10", "Deferred"),
        ("Paracetamol + Caffeine + Phenylephrine + Chlorpheniramine", ["Paracetamol", "Caffeine", "Phenylephrine", "Chlorpheniramine"], "2026-02-01", "Not Recommended"),
        ("Paracetamol + Caffeine + Phenylephrine + Ambroxol", ["Paracetamol", "Caffeine", "Phenylephrine", "Ambroxol"], "2025-12-12", "Further Review Required"),
        ("Paracetamol + Caffeine + Phenylephrine + Chlorpheniramine + Dextromethorphan", ["Paracetamol", "Caffeine", "Phenylephrine", "Chlorpheniramine", "Dextromethorphan"], "2026-03-01", "Prohibition Recommended"),
        ("Metformin", ["Metformin"], "2026-01-05", "Approval Recommended"),
        ("Metformin Hydrochloride", [{"canonical": "Metformin Hydrochloride", "is_salt_form": True, "base_moiety": "Metformin"}], "2026-02-10", "Permission Recommended"),
        ("Amoxicillin + Clavulanic Acid", ["Amoxicillin", "Clavulanic Acid"], "2026-02-15", "Approval Recommended"),
    ]

    with db.transaction() as conn:
        doc_id, doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "Test FDC Evaluation Minutes",
                "committee_code": "SEC",
                "subdivision_name": "SEC Pulmonary",
                "meeting_date": "2026-03-01",
                "source_url": "https://cdsco.gov.in/test/fdc_eval.pdf",
                "processing_status": "extracted",
            },
        )
        for idx, (drug_name, ings, mdate, cls) in enumerate(compositions, start=1):
            repo.upsert_decision(
                conn,
                doc_id,
                doc_uid,
                {
                    "committee_code": "SEC",
                    "committee_name": "Subject Expert Committee (SEC)",
                    "subdivision_name": "SEC Pulmonary",
                    "meeting_date": mdate,
                    "agenda_number": str(idx),
                    "drug_name": drug_name,
                    "ingredients": ings,
                    "manufacturer_name": "M/s. Test Pharma Ltd.",
                    "exact_recommendation": f"Committee evaluated {drug_name} and classified as {cls}.",
                    "recommendation_summary": f"Evaluated {drug_name}.",
                    "decision_classification": cls,
                    "original_pdf_url": "https://cdsco.gov.in/test/fdc_eval.pdf",
                    "source_page_number": 1,
                },
            )


def test_strict_fdc_truth_table_and_ranking(temp_db: DatabaseManager):
    """Verify Section 10: A+B+C returns exact (P1), +1 supersets (P2), +multi supersets (P3) and EXCLUDES all partials."""
    _seed_fdc_test_records(temp_db)
    engine = RegulatorySearchEngine(temp_db)

    res = engine.search("Paracetamol + Caffeine + Phenylephrine")
    assert res["effective_mode"] == "strict_fdc"
    assert res["total"] == 5

    groups = res["fdc_groups"]
    # Priority 1: Exact ingredient-set matches (newest first)
    assert len(groups["exact"]) == 2
    assert groups["exact"][0]["meeting_date"] == "2026-01-15"
    assert groups["exact"][1]["meeting_date"] == "2024-03-10"

    # Priority 2: Supersets (+1 additional ingredient)
    assert len(groups["superset_plus_one"]) == 2
    assert groups["superset_plus_one"][0]["meeting_date"] == "2026-02-01"
    assert groups["superset_plus_one"][1]["meeting_date"] == "2025-12-12"

    # Priority 3: Supersets (+2 or more additional ingredients)
    assert len(groups["superset_plus_multiple"]) == 1
    assert "Dextromethorphan" in groups["superset_plus_multiple"][0]["drug_name"]

    # Partial combinations MUST NEVER appear
    returned_names = {r["drug_name"] for r in res["results"]}
    for forbidden in (
        "Paracetamol",
        "Paracetamol + Caffeine",
        "Paracetamol + Phenylephrine",
        "Caffeine + Phenylephrine",
        "Paracetamol + Caffeine + Chlorpheniramine",
    ):
        assert forbidden not in returned_names

    # Verify ordering: exact before +1 before +multiple
    cats = [r["match_category"] for r in res["results"]]
    assert cats == [
        "exact_fdc",
        "exact_fdc",
        "superset_plus_one",
        "superset_plus_one",
        "superset_plus_multiple",
    ]


def test_strict_fdc_input_formats_and_multiword_longest_match(temp_db: DatabaseManager):
    _seed_fdc_test_records(temp_db)
    engine = RegulatorySearchEngine(temp_db)

    # Order-insensitive, comma-separated, space-separated, and synonym formats all match identically!
    for q in (
        "Phenylephrine + Caffeine + Paracetamol",
        "Paracetamol, Caffeine, Phenylephrine",
        "Paracetamol Caffeine Phenylephrine",
        "Acetaminophen + Caffeine + Phenylephrine",
    ):
        r = engine.search(q)
        assert r["total"] == 5, f"Failed for format: {q}"
        assert len(r["fdc_groups"]["exact"]) == 2

    # Multi-word ingredient name "Clavulanic Acid" must NOT be split on space!
    r_mw = engine.search("Amoxicillin Clavulanic Acid")
    assert r_mw["effective_mode"] == "strict_fdc"
    assert r_mw["total"] == 1
    assert r_mw["results"][0]["drug_name"] == "Amoxicillin + Clavulanic Acid"


def test_strict_fdc_no_exact_match_and_zero_match_messages(temp_db: DatabaseManager):
    _seed_fdc_test_records(temp_db)
    engine = RegulatorySearchEngine(temp_db)

    # Superset exists (Paracetamol+Caffeine+Phenylephrine+Chlorpheniramine+Dextromethorphan) but no exact 2-drug match for Ambroxol+Phenylephrine
    res_sup = engine.search("Paracetamol + Ambroxol")
    assert res_sup["total"] == 1
    assert len(res_sup["fdc_groups"]["exact"]) == 0
    assert res_sup["message"] == "No exact-combination records found. Showing larger combinations containing all requested ingredients."

    # Neither exact nor superset exists (even though Paracetamol alone exists!)
    res_none = engine.search("Tadalafil + Paracetamol")
    assert res_none["total"] == 0
    assert res_none["message"] == "No matching combination records found."
    assert "Tadalafil" in res_none["external_search"]["cdsco_search"]["query"]
    assert "Paracetamol" in res_none["external_search"]["cdsco_search"]["query"]


def test_duplicate_ingredient_requires_confirmation_never_silently_discarded(temp_db: DatabaseManager):
    _seed_fdc_test_records(temp_db)
    engine = RegulatorySearchEngine(temp_db)

    # Exact duplicate: A+B+B+C
    res1 = engine.search("Paracetamol + Caffeine + Caffeine + Phenylephrine")
    assert res1["status"] == "confirmation_required"
    assert res1["requires_confirmation"] is True
    assert len(res1["duplicate_warnings"]) >= 1
    assert res1["results"] == []

    # Synonym duplicate: Paracetamol + Acetaminophen + Caffeine
    res_syn_dup = engine.search("Paracetamol + Acetaminophen + Caffeine")
    assert res_syn_dup["status"] == "confirmation_required"
    assert any("resolve to 'Paracetamol'" in w for w in res_syn_dup["duplicate_warnings"])

    # After explicit user confirmation -> runs normalized query while preserving warning
    res_confirmed = engine.search(
        "Paracetamol + Caffeine + Caffeine + Phenylephrine", confirm_normalized=True
    )
    assert res_confirmed["status"] == "ok"
    assert res_confirmed["total"] == 5
    assert len(res_confirmed["duplicate_warnings"]) >= 1


def test_single_ingredient_four_categories_synonyms_and_salt_separation(temp_db: DatabaseManager):
    _seed_fdc_test_records(temp_db)
    engine = RegulatorySearchEngine(temp_db)

    # Synonym query: Acetaminophen -> Paracetamol
    res = engine.search("Acetaminophen")
    assert res["effective_mode"] == "single_ingredient"
    cats = res["categories"]
    assert len(cats["exact_single_ingredient"]) == 1
    assert cats["exact_single_ingredient"][0]["drug_name"] == "Paracetamol"
    assert len(cats["fdcs_containing_ingredient"]) >= 7
    assert len(cats["synonym_matches"]) >= 1
    # Ranking: Exact single comes FIRST before FDCs
    assert res["results"][0]["match_category"] == "exact_single_ingredient"

    # Salt form separation: Metformin vs Metformin Hydrochloride
    res_met = engine.search("Metformin")
    assert len(res_met["categories"]["exact_single_ingredient"]) == 1
    assert res_met["categories"]["exact_single_ingredient"][0]["drug_name"] == "Metformin"
    assert len(res_met["categories"]["related_chemical_forms"]) == 1
    assert res_met["categories"]["related_chemical_forms"][0]["drug_name"] == "Metformin Hydrochloride"


def test_drug_search_excludes_unrelated_body_ddi_mentions(temp_db: DatabaseManager):
    """Searching for Ketoconazole must NOT return a Metformin record that only mentions ketoconazole in a CYP3A4 DDI note."""
    repo = RegulatoryRepository(temp_db)
    with temp_db.transaction() as conn:
        doc_id, doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "Test IND & SEC Minutes",
                "committee_code": "SEC",
                "meeting_date": "2026-08-10",
                "source_url": "https://cdsco.gov.in/test/keto_ddi.pdf",
                "processing_status": "extracted",
            },
        )
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-08-10",
                "agenda_number": "1",
                "drug_name": "Ketoconazole 2% Cream",
                "exact_recommendation": "Committee recommended permission to conduct BE study for Ketoconazole 2% Cream.",
                "decision_classification": "Permission Recommended",
            },
        )
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "IND",
                "committee_name": "IND Committee",
                "meeting_date": "2019-06-10",
                "agenda_number": "4",
                "drug_name": "Metformin",
                "exact_recommendation": "Exposure to Remogliflozin increased < 2-fold when dosed with ketoconazole (CYP3A4 inhibitor). Recommended FDC Remogliflozin + Metformin.",
                "decision_classification": "Permission Recommended",
            },
        )

    engine = RegulatorySearchEngine(temp_db)
    res = engine.search("ketoconazole", mode="auto")
    names = [r["drug_name"] for r in res["results"]]
    assert names == ["Ketoconazole 2% Cream"]


def test_strict_fdc_matches_combikits_salt_forms_and_british_spellings(temp_db: DatabaseManager):
    """'vonoprazan Amoxicillin' must match Combikit of Amoxycillin Trihydrate + Vonoprazan Fumarate while still rejecting partial FDCs."""
    repo = RegulatoryRepository(temp_db)
    with temp_db.transaction() as conn:
        doc_id, doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "SEC Gastroenterology 2026",
                "committee_code": "SEC",
                "meeting_date": "2026-04-09",
                "source_url": "https://cdsco.gov.in/test/sec_vono_amox.pdf",
                "processing_status": "extracted",
            },
        )
        # Ensure base Vonoprazan exists in ingredients table too
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-04-09",
                "agenda_number": "1",
                "drug_name": "Vonoprazan",
                "ingredients": ["Vonoprazan"],
                "exact_recommendation": "Recommended Phase IV study for Vonoprazan.",
                "decision_classification": "Permission Recommended",
            },
        )
        # Combikit using British spelling 'Amoxycillin' and salt form 'Vonoprazan Fumarate'
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-04-09",
                "agenda_number": "2",
                "drug_name": "Combikit of Amoxycillin Trihydrate IP Eq. to Amoxycillin + Vonoprazan Fumarate Eq. to Vonoprazan",
                "ingredients": ["Combikit of Amoxycillin Trihydrate IP Eq. to Amoxycillin", "Vonoprazan Fumarate eq. to Vonoprazan"],
                "exact_recommendation": "Recommended grant of permission to manufacture and market the proposed Combikit subject to Phase IV study.",
                "decision_classification": "Permission Recommended",
            },
        )
        # 3-drug superset Combikit (Clarithromycin + Amoxycillin + Vonoprazan)
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-04-09",
                "agenda_number": "3",
                "drug_name": "Combikit of Clarithromycin IP + Amoxycillin Trihydrate IP Eq. to Amoxycillin + Vonoprazan Fumarate Eq. to Vonoprazan",
                "ingredients": ["Combikit of Clarithromycin IP", "Amoxycillin Trihydrate IP Eq. to Amoxycillin", "Vonoprazan Fumarate eq. to Vonoprazan"],
                "exact_recommendation": "Recommended grant of permission to manufacture and market subject to Phase IV study.",
                "decision_classification": "Permission Recommended",
            },
        )

    engine = RegulatorySearchEngine(temp_db)
    res = engine.search("vonoprazan Amoxicillin", mode="auto")
    assert res["effective_mode"] == "strict_fdc"
    assert res["total"] == 2
    assert len(res["fdc_groups"]["exact"]) == 1
    assert len(res["fdc_groups"]["superset_plus_one"]) == 1

    # Single Vonoprazan alone must NOT be returned!
    assert all("amoxycillin" in r["drug_name"].lower() for r in res["results"])
    # Unrelated non-existent FDC must STILL return 0!
    assert engine.search("Tadalafil + Vonoprazan", mode="auto")["total"] == 0


def test_single_ingredient_includes_descriptive_vaccine_and_product_names(temp_db: DatabaseManager):
    """Searching 'Hepatitis A' must return descriptive vaccine records (Inactivated Hepatitis A Vaccine, etc.)
    in addition to any exact 'Hepatitis A' ingredient row, without leaking unrelated body-only mentions.
    """
    repo = RegulatoryRepository(temp_db)
    with temp_db.transaction() as conn:
        doc_id, doc_uid, _ = repo.upsert_document(
            conn,
            {
                "title": "SEC Vaccines Minutes",
                "committee_code": "SEC",
                "meeting_date": "2026-07-28",
                "source_url": "https://cdsco.gov.in/test/hepa.pdf",
                "processing_status": "extracted",
            },
        )
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "NDAC",
                "committee_name": "New Drug Advisory Committee (NDAC)",
                "meeting_date": "2012-03-30",
                "agenda_number": "1",
                "drug_name": "Hepatitis A",
                "ingredients": ["Hepatitis A"],
                "exact_recommendation": "Recommended Hepatitis A vaccine proposal.",
                "decision_classification": "Approval Recommended",
            },
        )
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "SEC",
                "committee_name": "Subject Expert Committee (SEC)",
                "meeting_date": "2026-07-28",
                "agenda_number": "2",
                "drug_name": "Inactivated Hepatitis A Vaccine (Adsorbed)",
                "ingredients": ["Inactivated Hepatitis A Vaccine (Adsorbed)"],
                "exact_recommendation": "Recommended Phase II clinical trial.",
                "decision_classification": "Clinical Trial Recommended",
            },
        )
        repo.upsert_decision(
            conn,
            doc_id,
            doc_uid,
            {
                "committee_code": "DTAB",
                "committee_name": "Drugs Technical Advisory Board (DTAB)",
                "meeting_date": "2017-01-03",
                "agenda_number": "3",
                "drug_name": "Diclofenac",
                "ingredients": ["Diclofenac"],
                "exact_recommendation": "Diclofenac injection pack size restriction; unrelated footnote mentioning Hepatitis A testing.",
                "decision_classification": "Other",
            },
        )

    engine = RegulatorySearchEngine(temp_db)
    res = engine.search("Hepatitis A", mode="auto")
    assert res["effective_mode"] == "single_ingredient"
    assert res["total"] == 2
    names = {r["drug_name"] for r in res["results"]}
    assert "Hepatitis A" in names
    assert "Inactivated Hepatitis A Vaccine (Adsorbed)" in names
    assert "Diclofenac" not in names
