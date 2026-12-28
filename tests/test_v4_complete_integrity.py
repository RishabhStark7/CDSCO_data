"""Comprehensive CDSCO RegIntel V4 Test Suite (Section 21 Categories A–E).

Covers:
A. Search, fuzzy spelling, synonyms, chemical salt forms, strict FDC matching, external fallback
B. Layout-aware PDF table reconstruction (phantom columns, split headers, continuations, division banners)
C. Pharmaceutical identity, artifact rejection, formulation-scoped component roles (incl. EDTA), 3 signatures
D. Regulatory scope separation (14 scopes) and Human vs Veterinary intended-use rules
E. Non-destructive schema migration, redirects, rollback, Data Quality API, review queue, and 2-DB sync
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import APP_VERSION, PARSER_VERSION
from backend.database.db import DatabaseManager
from backend.database.migrations import backup_database, ensure_v2_schema, ensure_v4_schema
from backend.drug_intelligence.canonicalizer import CanonicalIngredientResolver
from backend.drug_intelligence.component_roles import analyze_composition_components
from backend.drug_intelligence.dictionary import DICTIONARY_VERSION, seed_v3_ingredient_dictionary
from backend.drug_intelligence.intended_use import classify_decision_intended_use
from backend.drug_intelligence.regulatory_scope import classify_regulatory_scope
from backend.drug_intelligence.v4_reconciler import run_v4_reconciliation
from backend.main import create_app
from backend.sync.manager import SyncManager
from backend.sync.publisher import DatasetPublisher
from scraper.layout_reconstructor import (
    _compact_table_columns,
    _detect_column_schema,
    _finalize_proposal,
    _is_structural_continuation,
)
from scripts.migrate_v4_complete_audit import rollback_from_backup


def _seed_v4_test_db(tmp_path: Path) -> DatabaseManager:
    """Create a rich temporary SQLite DB seeded with realistic V4 regulatory scenarios."""
    db_path = tmp_path / "test_v4.db"
    db = DatabaseManager(db_path)
    db.initialize()
    with db.transaction() as conn:
        sec_id = conn.execute("SELECT id FROM committees WHERE code = 'SEC'").fetchone()["id"]
        ndac_id = conn.execute("SELECT id FROM committees WHERE code = 'NDAC'").fetchone()["id"]
        app_id = conn.execute("SELECT id FROM committees WHERE code = 'APPROVED_DRUGS'").fetchone()["id"]
        ban_id = conn.execute("SELECT id FROM committees WHERE code = 'BANNED_DRUGS'").fetchone()["id"]

        docs = [
            ("DOC-V4-1", sec_id, "SEC Neurology 2025", "2025-05-10", "https://cdsco.gov.in/test/sec1.pdf"),
            ("DOC-V4-2", ndac_id, "NDAC Antimicrobial 2012", "2012-02-11", "https://cdsco.gov.in/test/ndac1.pdf"),
            ("DOC-V4-3", app_id, "CDSCO Approved New Drugs 2024", "2024-06-15", "https://cdsco.gov.in/test/app1.pdf"),
            ("DOC-V4-4", ban_id, "Section 26A Gazette Prohibition", "2024-08-21", "https://cdsco.gov.in/test/ban1.pdf"),
        ]
        doc_ids: dict[str, int] = {}
        for uid, cid, title, mdate, url in docs:
            cur = conn.execute(
                """
                INSERT INTO documents (stable_uid, committee_id, title, meeting_date, source_url, processing_status, data_layer, verification_status)
                VALUES (?, ?, ?, ?, ?, 'extracted', 'shared_verified', 'Verified')
                """,
                (uid, cid, title, mdate, url),
            )
            doc_ids[uid] = int(cur.lastrowid)

        decisions_seed = [
            # 1. Zolpidem Tartrate official approval (Human)
            (
                "DEC-ZOLP-1", doc_ids["DOC-V4-3"], app_id, "CDSCO Approved New Drugs", "2024-06-15",
                "Zolpidem Tartrate 10 mg Tablets", None, 0, "M/s. Troikaa Pharmaceuticals Ltd.",
                "Approved for treatment of insomnia in adult patients.",
                "Recommended", "Officially Approved by CDSCO", "genuine_decision",
            ),
            # 2. Zolpidem Hemitartrate SEC rejection (distinct applicant)
            (
                "DEC-ZOLP-2", doc_ids["DOC-V4-1"], sec_id, "Subject Expert Committee (SEC)", "2025-05-10",
                "Zolpidem Hemitartrate Sublingual Spray 3.85% w/v", None, 0, "M/s. Sun Pharmaceutical Industries Ltd.",
                "Committee did not recommend due to insufficient pharmacokinetic justification in human volunteers.",
                "Not Recommended", "Committee Recommendation Only", "genuine_decision",
            ),
            # 3. Paracetamol / Acetaminophen
            (
                "DEC-PARA-1", doc_ids["DOC-V4-3"], app_id, "CDSCO Approved New Drugs", "2024-06-15",
                "Acetaminophen 500 mg Oral Tablets", None, 0, "M/s. Cipla Ltd.",
                "Approved antipyretic and analgesic for human use.",
                "Recommended", "Officially Approved by CDSCO", "genuine_decision",
            ),
            # 4. Tadalafil clinical trial (NOT marketing approval)
            (
                "DEC-TADA-1", doc_ids["DOC-V4-1"], sec_id, "Subject Expert Committee (SEC)", "2025-05-10",
                "Tadalafil 20 mg Tablets", None, 0, "M/s. Dr. Reddy's Laboratories Ltd.",
                "Committee recommended grant of permission to conduct Phase III clinical trial in adult patients after preclinical animal toxicity studies in rats.",
                "Clinical Trial Recommended", "Committee Recommendation Only", "genuine_decision",
            ),
            # 5. Ceftriaxone + Sulbactam FDC (2 active ingredients)
            (
                "DEC-CS-1", doc_ids["DOC-V4-3"], app_id, "CDSCO Approved New Drugs", "2024-06-15",
                "Ceftriaxone Sodium 1g + Sulbactam Sodium 500mg Injection",
                "Ceftriaxone Sodium + Sulbactam Sodium", 1, "M/s. Alkem Laboratories Ltd.",
                "Approved FDC for bacterial infections in human patients.",
                "Recommended", "Officially Approved by CDSCO", "genuine_decision",
            ),
            # 6. Ceftriaxone + Sulbactam + EDTA (NDAC p.25 real scenario — EDTA flagged!)
            (
                "DEC-CSE-1", doc_ids["DOC-V4-2"], ndac_id, "New Drug Advisory Committee (NDAC)", "2012-02-11",
                "Ceftriaxone + Sulbactam + EDTA",
                "Ceftriaxone + Sulbactam + EDTA", 1, "M/s. Venus Remedies Ltd.",
                "Item 23: Clinical trial vs Meropenem in beta-lactamase producing Gram-negative infections.",
                "Clinical Trial Recommended", "Committee Recommendation Only", "genuine_decision",
            ),
            # 7. Sodium-Iron Edetate (EDTA is ACTIVE_INGREDIENT here!)
            (
                "DEC-SIEDTA-1", doc_ids["DOC-V4-3"], app_id, "CDSCO Approved New Drugs", "2024-06-15",
                "Sodium-Iron Edetate 55 mg Syrup", None, 0, "M/s. GlaxoSmithKline Pharmaceuticals Ltd.",
                "Approved iron chelate hematinic for iron deficiency anemia in human patients.",
                "Recommended", "Officially Approved by CDSCO", "genuine_decision",
            ),
            # 8. Toceranib Phosphate (Veterinary ONLY)
            (
                "DEC-VET-1", doc_ids["DOC-V4-3"], app_id, "CDSCO Approved New Drugs", "2024-06-15",
                "Toceranib Phosphate 10 mg Tablets for Dogs", None, 0, "M/s. Zoetis India Ltd.",
                "Approved for veterinary use in dogs with mast cell tumors.",
                "Recommended", "Officially Approved by CDSCO", "genuine_decision",
            ),
            # 9. Section 26A Prohibition
            (
                "DEC-BAN-1", doc_ids["DOC-V4-4"], ban_id, "CDSCO Banned Drugs (Sec. 26A)", "2024-08-21",
                "Nimesulide + Paracetamol Dispersible Tablets", "Nimesulide + Paracetamol", 1, None,
                "Prohibited for manufacture, sale and distribution under Section 26A via Gazette S.O. 3456(E).",
                "Banned / Prohibited (Sec. 26A)", "Official CDSCO / MoHFW Regulatory Order", "genuine_decision",
            ),
            # 10. Non-drug header artifact (preserved non-destructively, excluded from drugs!)
            (
                "DEC-HDR-1", doc_ids["DOC-V4-1"], sec_id, "Subject Expert Committee (SEC)", "2025-05-10",
                "Details The Proposal", None, 0, None,
                "File Name & Drug Name, Strength",
                "Other", "Pending Review", "header_artifact",
            ),
            # 11. Glued dosage string (Ticagrelor Tablets120)
            (
                "DEC-TICA-1", doc_ids["DOC-V4-1"], sec_id, "Subject Expert Committee (SEC)", "2025-05-10",
                "Ticagrelor Tablets120 mg", None, 0, "M/s. AstraZeneca Pharma India Ltd.",
                "Committee recommended package insert update for human use.",
                "Package Insert Update Recommended", "Committee Recommendation Only", "genuine_decision",
            ),
        ]

        for row in decisions_seed:
            conn.execute(
                """
                INSERT INTO decisions (
                    stable_uid, document_id, committee_id, committee_name, meeting_date,
                    drug_name, fdc_composition, is_fdc, manufacturer_name,
                    exact_recommendation, decision_classification, verified_regulatory_status,
                    record_validity, source_page_number, source_raw_text, data_layer, verification_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'shared_verified', 'Verified')
                """,
                (*row, f"RAW:{row[5]}|{row[9]}"),
            )

    run_v4_reconciliation(db)
    return db


# ==============================================================================
# CATEGORY A: SEARCH, SYNONYMS, FUZZY SPELLING, STRICT FDC & EXTERNAL FALLBACK
# ==============================================================================
def test_v4_search_synonyms_salts_fuzzy_and_strict_fdc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CDSCO_DISABLE_STARTUP_UPDATE", "1")
    monkeypatch.setenv("CDSCO_SKIP_SAMPLE_SEED", "1")
    db = _seed_v4_test_db(tmp_path)
    app = create_app(db_manager=db, enable_startup_updates=False)
    with TestClient(app) as client:
        def _search_drugs(q: str) -> dict:
            r = client.get("/api/search/drugs", params={"q": q})
            assert r.status_code == 200
            return r.json()

        # Zolpidem exact, salt forms, and fuzzy typo 'Zolpidm'
        for q in ("Zolpidem", "Zolpidem Tartrate", "Zolpidem Hemitartrate", "Zolpidm"):
            res = _search_drugs(q)
            cards = res.get("exact_drugs") or res.get("drugs") or []
            names = [c["canonical_name"] for c in cards]
            assert "Zolpidem" in names, f"Expected Zolpidem for query {q!r}, got {names}"

        # Paracetamol <-> Acetaminophen equivalence
        res_para = _search_drugs("Paracetamol")
        assert any(c["canonical_name"] == "Paracetamol" for c in (res_para.get("exact_drugs") or []))
        res_acet = _search_drugs("Acetaminophen")
        assert any(c["canonical_name"] == "Paracetamol" for c in (res_acet.get("exact_drugs") or []))

        # Strict FDC: Ceftriaxone + Sulbactam, reversed order, and misspelled ingredient
        for q in ("Ceftriaxone + Sulbactam", "Sulbactam + Ceftriaxone", "Ceftriaxone + Sulbactum"):
            res_fdc = _search_drugs(q)
            exact_names = [c["canonical_name"] for c in (res_fdc.get("exact_drugs") or [])]
            assert "Ceftriaxone + Sulbactam" in exact_names, f"Missing FDC for {q!r}: {exact_names}"
            assert "Ceftriaxone + EDTA + Sulbactam" not in exact_names

        # Strict FDC: A+B+C must NEVER return A+B
        res_3 = _search_drugs("Ceftriaxone + Sulbactam + EDTA")
        cards_3 = res_3.get("exact_drugs") or []
        names_3 = [c["canonical_name"] for c in cards_3]
        assert "Ceftriaxone + EDTA + Sulbactam" in names_3
        assert "Ceftriaxone + Sulbactam" not in names_3

        # Monograph for Ceftriaxone + EDTA + Sulbactam must expose V4 component_roles + 3 signatures
        cse_card = next(c for c in cards_3 if c["canonical_name"] == "Ceftriaxone + EDTA + Sulbactam")
        r_mono = client.get(f"/api/drugs/{cse_card['stable_uid']}")
        assert r_mono.status_code == 200
        mono = r_mono.json()
        assert mono["identity"]["has_unresolved_component_roles"] is True
        assert mono["identity"]["active_composition_signature"] == "ceftriaxone + sulbactam"
        assert mono["identity"]["published_formulation_signature"] == "ceftriaxone + edta + sulbactam"
        assert any(c["component_role"] == "CHELATING_AGENT" and c["role_review_required"] for c in mono["identity"]["component_roles"])

        # Non-existent drug preserves full query in external Google & CDSCO fallback links
        res_none = _search_drugs("NonexistentDrugXYZ123 + UnheardSalt999")
        assert len(res_none.get("drugs") or []) == 0
        ext = res_none["external_search"]
        assert "NonexistentDrugXYZ123" in ext["google_search"]["url"]
        assert "NonexistentDrugXYZ123" in ext["cdsco_search"]["url"]


# ==============================================================================
# CATEGORY B: LAYOUT-AWARE PDF TABLE RECONSTRUCTION
# ==============================================================================
def test_v4_layout_reconstructor_phantom_columns_split_headers_and_continuations():
    # Simulate real CDSCO 12-column table with phantom empty columns + 4-row split header (DOC 1570 pattern!)
    raw_table = [
        ["", "", "Ag", "", "File Name & Drug Name,\nStrength", "", "Firm Name", "", "", "", "Recommendations", ""],
        ["", "", "en", "", "", "", "", "", "", "", "", ""],
        ["", "", "da", "", "", "", "", "", "", "", "", ""],
        ["", "", "No", "", "", "", "", "", "", "", "", ""],
        ["", "", "1.", "", "12-01/18-DC(Pt-07)/001\nRuxolitinib 5 mg Tablet", "", "M/s Novartis India Ltd.", "", "The firm presented proposal for label update.", "", "Committee recommended.", ""],
    ]
    compacted, _ = _compact_table_columns(raw_table, None)
    assert len(compacted[0]) == 5  # phantom empty columns eliminated
    role_cols, _, start_idx = _detect_column_schema(compacted, None, 600.0, None)
    assert start_idx == 4  # all 4 split header rows consumed
    assert 0 in role_cols["sno"]
    assert 1 in role_cols["drug"]
    assert 2 in role_cols["firm"]
    # Both intermediate rec column (3) and final rec column (4) routed to rec, NOT drug or firm!
    assert 3 in role_cols["rec"] and 4 in role_cols["rec"]

    # Continuation logic: merges empty-sno/empty-firm continuation, NEVER merges new serial or new app_no!
    active = {
        "agenda_number": "1",
        "cdsco_division": "IND Division",
        "drug_col": "IND-11012(17)/2/2025-eoffice Nafithromycin 400 mg Tablet",
        "firm_col": "M/s. Wockhardt Ltd.",
        "rec_col": "In light of earlier SEC recommendation,",
        "start_page": 1,
        "end_page": 1,
        "row_count": 1,
    }
    assert _is_structural_continuation("", "", "", "committee recommended Phase III.", active) is True
    assert _is_structural_continuation("2.", "Usnoflast 100 mg", "M/s Zydus Lifesciences", "Deferred.", active) is False
    assert _is_structural_continuation("", "SND/MA/25/000123 Vonoprazan 20 mg", "", "Recommended.", active) is False

    # Finalize handles merged Firm + Recommendation fallback & leading serial cleanup
    prop = _finalize_proposal(
        1,
        {
            "agenda_number": None,
            "cdsco_division": "IND Division",
            "drug_col": "1. IND-11012(17)/2/2025-eoffice Nafithromycin 400 mg Tablet ()",
            "firm_col": "M/s. Wockhardt Ltd. The firm presented Phase III clinical study data.",
            "rec_col": "",
            "start_page": 1,
            "end_page": 1,
            "printed_page_number": "1",
            "extraction_method": "pymupdf_table",
            "used_ocr": False,
            "row_count": 1,
        },
    )
    assert prop.agenda_number == "1"
    assert prop.drug_name == "Nafithromycin"
    assert "Wockhardt" in (prop.manufacturer_name or "")
    assert "The firm presented Phase III" in prop.raw_rec_cell


# ==============================================================================
# CATEGORY C: PHARMACEUTICAL IDENTITY, ARTIFACT REJECTION & COMPONENT ROLES
# ==============================================================================
def test_v4_component_roles_formulation_scoped_and_artifact_rejection(tmp_path: Path):
    # 1. EDTA in Ceftriaxone + Sulbactam + EDTA -> CHELATING_AGENT + review required + 3 signatures
    cse = analyze_composition_components(
        [
            {"canonical_name": "Ceftriaxone", "normalized_key": "ceftriaxone", "ingredient_id": None},
            {"canonical_name": "Sulbactam", "normalized_key": "sulbactam", "ingredient_id": None},
            {"canonical_name": "EDTA", "normalized_key": "edta", "ingredient_id": None},
        ],
        full_context_text="Ceftriaxone + Sulbactam + EDTA Clinical trial vs Meropenem in Gram-negative infections.",
    )
    roles_cse = {c.normalized_key: c for c in cse.components}
    assert roles_cse["ceftriaxone"].component_role == "ACTIVE_INGREDIENT"
    assert roles_cse["sulbactam"].component_role == "ACTIVE_INGREDIENT"
    assert roles_cse["edta"].component_role == "CHELATING_AGENT"
    assert roles_cse["edta"].role_review_required is True
    assert cse.active_composition_signature == "ceftriaxone + sulbactam"
    assert cse.published_formulation_signature == "ceftriaxone + edta + sulbactam"

    # 2. EDTA in Sodium-Iron Edetate -> ACTIVE_INGREDIENT (NOT locked to chelating excipient globally!)
    siedta = analyze_composition_components(
        [{"canonical_name": "Sodium-Iron Edetate", "normalized_key": "sodium-iron edetate", "ingredient_id": None}],
        full_context_text="Sodium-Iron Edetate 55 mg Syrup Iron chelate hematinic syrup.",
    )
    assert siedta.components[0].component_role == "ACTIVE_INGREDIENT"
    assert siedta.components[0].role_review_required is False

    # 3. Aluminium Hydroxide: ADJUVANT in vaccine vs ACTIVE_INGREDIENT in antacid!
    vac = analyze_composition_components(
        [
            {"canonical_name": "Hepatitis B Antigen", "normalized_key": "hepatitis b antigen", "ingredient_id": None},
            {"canonical_name": "Aluminium Hydroxide", "normalized_key": "aluminium hydroxide", "ingredient_id": None},
        ],
        full_context_text="Hepatitis B Vaccine adsorbed on Aluminium Hydroxide",
    )
    assert {c.normalized_key: c.component_role for c in vac.components}["aluminium hydroxide"] == "ADJUVANT"

    antacid = analyze_composition_components(
        [
            {"canonical_name": "Aluminium Hydroxide", "normalized_key": "aluminium hydroxide", "ingredient_id": None},
            {"canonical_name": "Magnesium Hydroxide", "normalized_key": "magnesium hydroxide", "ingredient_id": None},
        ],
        full_context_text="Aluminium Hydroxide + Magnesium Hydroxide Antacid Suspension",
    )
    assert {c.normalized_key: c.component_role for c in antacid.components}["aluminium hydroxide"] == "ACTIVE_INGREDIENT"

    # 4. Artifact rejection & glued dosage stripping in CanonicalIngredientResolver
    db = _seed_v4_test_db(tmp_path)
    with db.read_connection() as conn:
        resolver = CanonicalIngredientResolver(conn)
        for bad in ("Details The Proposal", "Annexure The Committee Report", "Global Clinical Trials Division", "Mg Ml"):
            r_bad = resolver.resolve_decision({"drug_name": bad})
            assert r_bad.is_drug_entity is False, f"Artifact {bad!r} should NOT become a drug entity!"
        r_glued = resolver.resolve_decision({"drug_name": "Ticagrelor Tablets120 mg"})
        assert r_glued.is_drug_entity is True
        assert r_glued.canonical_name == "Ticagrelor"


# ==============================================================================
# CATEGORY D: REGULATORY SCOPE (14 TYPES) & HUMAN VS VETERINARY SEPARATION
# ==============================================================================
def test_v4_regulatory_scope_and_intended_use_separation():
    # Clinical trial permission with preclinical animal toxicity mention -> HUMAN + Clinical Trial Permission!
    dec_ct = {
        "committee_code": "SEC",
        "committee_name": "Subject Expert Committee (SEC)",
        "drug_name": "Tadalafil 20 mg Tablets",
        "exact_recommendation": "Recommended grant of permission to conduct Phase III clinical trial in adult patients after preclinical animal toxicity studies in rats.",
        "decision_classification": "Clinical Trial Recommended",
        "verified_regulatory_status": "Committee Recommendation Only",
    }
    scope, _ = classify_regulatory_scope(dec_ct)
    assert scope == "Clinical Trial Permission"
    iu = classify_decision_intended_use(dec_ct, None)
    assert iu.intended_use_category == "HUMAN"

    # Official Marketing Approval
    scope_app, _ = classify_regulatory_scope({
        "committee_code": "APPROVED_DRUGS",
        "committee_name": "CDSCO Approved New Drugs",
        "drug_name": "Zolpidem Tartrate 10 mg",
        "verified_regulatory_status": "Officially Approved by CDSCO",
    })
    assert scope_app == "Official Marketing Approval"

    # Official Prohibition (Sec 26A) vs DTAB Prohibition Recommendation
    scope_ban, _ = classify_regulatory_scope({
        "committee_code": "BANNED_DRUGS",
        "decision_classification": "Banned / Prohibited (Sec. 26A)",
        "exact_recommendation": "Prohibited under Section 26A via Gazette S.O. 3456(E).",
    })
    assert scope_ban == "Official Prohibition"

    scope_dtab, _ = classify_regulatory_scope({
        "committee_code": "DTAB",
        "decision_classification": "Prohibition Recommended",
        "exact_recommendation": "DTAB recommended for prohibition of manufacture and sale.",
    })
    assert scope_dtab == "Prohibition Recommendation"

    # Veterinary classification
    iu_vet = classify_decision_intended_use({
        "drug_name": "Toceranib Phosphate 10 mg Tablets for Dogs",
        "exact_recommendation": "Approved for veterinary use in dogs with mast cell tumors.",
    }, None)
    assert iu_vet.intended_use_category == "VETERINARY"


# ==============================================================================
# CATEGORY E: NON-DESTRUCTIVE MIGRATION, ROLLBACK, DATA QUALITY API & 2-DB SYNC
# ==============================================================================
def test_v4_api_data_quality_review_queue_rollback_and_two_db_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CDSCO_DISABLE_STARTUP_UPDATE", "1")
    monkeypatch.setenv("CDSCO_SKIP_SAMPLE_SEED", "1")
    db = _seed_v4_test_db(tmp_path)

    # 1. Verify non-destructive preservation: header_artifact preserved in decisions, NOT in active drugs!
    with db.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 11
        assert conn.execute("SELECT COUNT(*) FROM decisions WHERE record_validity = 'header_artifact'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM drugs WHERE canonical_name LIKE '%Details The Proposal%' AND total_records > 0").fetchone()[0] == 0
        edta_row = conn.execute(
            "SELECT component_role, role_review_required FROM decision_components WHERE normalized_key = 'edta'"
        ).fetchone()
        assert edta_row is not None
        assert edta_row["component_role"] == "CHELATING_AGENT"
        assert int(edta_row["role_review_required"]) == 1

    # 2. Verify live FastAPI endpoints: /api/data-quality, /api/data-quality/drilldown, /api/review-queue + resolve
    app = create_app(db_manager=db, enable_startup_updates=False)
    with TestClient(app) as client:
        r_dq = client.get("/api/data-quality")
        assert r_dq.status_code == 200
        dq = r_dq.json()
        assert dq["versions"]["app_version"] == APP_VERSION
        assert dq["versions"]["parser_version"] == PARSER_VERSION
        assert dq["versions"]["dictionary_version"] == DICTIONARY_VERSION
        assert dq["extraction_quality"]["total_decision_rows"] == 11
        assert dq["extraction_quality"]["genuine_decisions"] == 10
        assert dq["component_roles"]["unresolved_role_flags"] >= 1

        r_drill = client.get("/api/data-quality/drilldown?metric=unresolved_component_role")
        assert r_drill.status_code == 200
        assert any("EDTA" in (rec.get("detail_note") or "") for rec in r_drill.json()["records"])

        r_rq = client.get("/api/review-queue?status=pending&category=unresolved_component_role")
        assert r_rq.status_code == 200
        rq_items = r_rq.json()["items"]
        assert len(rq_items) >= 1
        item_id = rq_items[0]["id"]

        r_res = client.post(
            f"/api/review-queue/{item_id}/resolve",
            json={"action": "confirm", "reviewer_notes": "Verified against NDAC p.25"},
        )
        assert r_res.status_code == 200
        assert r_res.json()["new_status"] == "approved"

    # 3. Verify consistent SQLite backup & rollback mechanism
    bkp_path = backup_database(db.db_path, tag="test_v4")
    with db.transaction() as conn:
        conn.execute("UPDATE decisions SET drug_name = 'MUTATED_TEST' WHERE id = 1")
    rollback_from_backup(bkp_path, db.db_path)
    with db.read_connection() as conn:
        restored_name = conn.execute("SELECT drug_name FROM decisions WHERE id = 1").fetchone()[0]
        assert restored_name != "MUTATED_TEST"

    # 4. Verify V4 shared dataset snapshot packaging & synchronization across TWO independent local DBs!
    rel_dir = tmp_path / "releases"
    pub = DatasetPublisher(db)
    pkg = pub.build_snapshot_release(rel_dir, version="v4.0.0", include_unverified=True)
    manifest = json.loads(Path(pkg["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "4.0.0"
    assert manifest["parser_version"] == PARSER_VERSION
    assert manifest["dictionary_version"] == DICTIONARY_VERSION

    for idx in (1, 2):
        peer_db = DatabaseManager(tmp_path / f"peer_{idx}.db")
        peer_db.initialize()
        sm = SyncManager(peer_db)
        sync_out = sm.sync_from_manifest(manifest, manifest_dir=rel_dir)
        assert sync_out["status"] in ("updated", "up_to_date")
        with peer_db.read_connection() as pconn:
            assert pconn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 4
            assert pconn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 11


def test_v4_stereochemical_separation_etodolac_vs_s_plus_etodolac(tmp_path: Path):
    """Verify racemic Etodolac + Paracetamol and enantiopure S(+) Etodolac + Paracetamol remain distinct."""
    db = DatabaseManager(tmp_path / "stereo_v4.db")
    db.initialize()
    with db.read_connection() as conn:
        resolver = CanonicalIngredientResolver(conn)
        racemic = resolver.resolve_decision(
            {"drug_name": "Etodolac 400mg + Paracetamol IP 500mg tablet", "fdc_composition": "Etodolac + Paracetamol"}
        )
        enantiomer = resolver.resolve_decision(
            {"drug_name": "S (+) Etodolac 150/200/300mg + Paracetamol 500/500/500mg Tablets", "fdc_composition": "Etodolac + Paracetamol"}
        )
        ban_racemic = resolver.resolve_decision(
            {"drug_name": "Fixed Dose Combinations Of Etodolac + Paracetamol", "fdc_composition": "Fixed Dose Combinations Etodolac + Paracetamol"}
        )
        ban_s_plus = resolver.resolve_decision(
            {"drug_name": "S(+) Etodolac + Paracetamol", "fdc_composition": "Etodolac + Paracetamol"}
        )
        assert racemic.is_drug_entity and enantiomer.is_drug_entity
        assert racemic.stable_uid != enantiomer.stable_uid, "Racemic and S(+) Etodolac must NOT merge!"
        assert racemic.stable_uid == ban_racemic.stable_uid, "Plural FDC prefix should match racemic Etodolac + Paracetamol"
        assert enantiomer.stable_uid == ban_s_plus.stable_uid, "S(+) Etodolac approval and S(+) Etodolac ban must share identity"
        assert "S(+)" in (enantiomer.canonical_name or "")


def test_v4_manufacturer_consolidation_and_synonyms_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify Centaur / Centaur Pharma / Centaur Pharmaceuticals Pvt. Ltd. consolidate into one entity
    with synonyms exposed in /api/manufacturers and searchable via /api/search, while preserving distinct divisions."""
    from backend.drug_intelligence.manufacturer_normalizer import (
        compute_manufacturer_family_key,
        consolidate_manufacturers,
    )

    monkeypatch.setenv("CDSCO_DISABLE_STARTUP_UPDATE", "1")
    monkeypatch.setenv("CDSCO_SKIP_SAMPLE_SEED", "1")

    # 1. Family key unit checks
    assert compute_manufacturer_family_key("Centaur") == "centaur"
    assert compute_manufacturer_family_key("Centaur Pharma") == "centaur"
    assert compute_manufacturer_family_key("Centaur Pharmaceuticals") == "centaur"
    assert compute_manufacturer_family_key("Centaur Pharmaceuticals Pvt. Ltd.") == "centaur"
    assert compute_manufacturer_family_key("Centaur Pharmaceuticals Private Limited.") == "centaur"
    assert compute_manufacturer_family_key("M/s. Centaur Pharmaceutica ls Private Limited") == "centaur"
    assert compute_manufacturer_family_key("Alkem Laboratories Ltd.") == "alkem"
    assert compute_manufacturer_family_key("Alkem Health Science") == "alkem health science"
    assert compute_manufacturer_family_key("Alkem Health Sciences") == "alkem health science"

    # 2. Full DB consolidation + API verification
    db = DatabaseManager(tmp_path / "mfr_consol.db")
    db.initialize()
    with db.transaction() as conn:
        sec_id = int(conn.execute("SELECT id FROM committees WHERE code = 'SEC'").fetchone()["id"])
        doc_id = int(
            conn.execute(
                "INSERT INTO documents (stable_uid, title, committee_id, source_url, processing_status) VALUES ('doc-mfr-test-1', 'SEC Mfr Test', ?, 'https://cdsco.gov.in/mfr-test.pdf', 'extracted')",
                (sec_id,),
            ).lastrowid
        )
        variants = [
            "Centaur",
            "Centaur Pharma",
            "Centaur Pharmaceuticals",
            "Centaur Pharmaceuticals Pvt. Ltd.",
            "Centaur Pharmaceutica ls Private Limited",
            "Alkem Laboratories Ltd.",
            "Alkem Health Science",
        ]
        for idx, mname in enumerate(variants, start=1):
            mid = int(
                conn.execute(
                    "INSERT INTO manufacturers (canonical_name, normalized_key, entity_status) VALUES (?, ?, 'valid')",
                    (mname, mname.lower()),
                ).lastrowid
            )
            conn.execute(
                """
                INSERT INTO decisions (
                    stable_uid, document_id, committee_id, committee_name, meeting_date,
                    drug_name, manufacturer_id, manufacturer_name,
                    exact_recommendation, decision_classification, record_validity
                ) VALUES (?, ?, ?, 'Subject Expert Committee (SEC)', '2026-01-10', ?, ?, ?, 'Recommended', 'Approval Recommended', 'genuine_decision')
                """,
                (f"dec-mfr-test-{idx}", doc_id, sec_id, f"TestDrug{idx}", mid, mname),
            )
        consol = consolidate_manufacturers(conn)
        assert consol["valid_canonical_manufacturers"] == 3  # Centaur, Alkem Labs, Alkem Health Science
        assert consol["duplicate_rows_merged"] == 4

    app = create_app(db_manager=db, enable_startup_updates=False)
    with TestClient(app) as client:
        # Searching by synonym "Centaur Pharma" returns the consolidated Centaur entity with all 5 decisions & aliases
        r_mfr = client.get("/api/manufacturers", params={"q": "Centaur Pharma"})
        assert r_mfr.status_code == 200
        mfrs = r_mfr.json()["manufacturers"]
        assert len(mfrs) == 1
        assert mfrs[0]["decision_count"] == 5
        assert "Centaur" in mfrs[0]["aliases"]
        assert "Centaur Pharma" in mfrs[0]["aliases"]
        assert "Centaur Pharmaceuticals" in mfrs[0]["aliases"]

        # Searching decisions by synonym returns all 5 consolidated Centaur decisions
        r_srch = client.get("/api/search", params={"q": "Centaur Pharma", "mode": "manufacturer"})
        assert r_srch.status_code == 200
        assert r_srch.json()["total"] == 5


def test_v4_fdc_marketing_approvals_discovery_and_parsing(tmp_path: Path):
    """Verify FDC-New-Drugs-Marketing HTML discovery, date formats (Jan-61, 25-11-24),
    non-false-FDC parenthetical qualifiers, spacer-shifted Rational FDC tables, and collapsed borderless rows."""
    from scraper.discovery import CDSCODiscoveryClient, DiscoveredCommittee
    from scraper.extraction import _extract_approved_new_drugs_decisions, _parse_approved_salt_and_fdc
    from scraper.normalization import parse_date_to_iso
    from scraper.parser import ParsedPDF, ParsedPage

    # 1. Historical & 2-digit approval date formats
    assert parse_date_to_iso("Jan-61") == "1961-01-01"
    assert parse_date_to_iso("25-11-24") == "2024-11-25"
    assert parse_date_to_iso("16.07.15") == "2015-07-16"
    assert parse_date_to_iso("January-1961") == "1961-01-01"

    # 2. Discovery tagging for FDC-New-Drugs-Marketing URLs
    html = """
    <table>
      <tr><th>S.no</th><th>Title</th><th>Release Date</th><th>Download Pdf</th><th>Pdf Size</th></tr>
      <tr>
        <td>1</td>
        <td>FIXED DOSE COMBINATIONS APPROVED BY DCG (I) Nov 2024 to Mar 2025</td>
        <td>2025-Apr-07</td>
        <td><a href="/opencms/opencms/system/modules/CDSCO.WEB/elements/download_file_division.jsp?num_id=MTI2MzU=">PDF</a></td>
        <td>191 KB</td>
      </tr>
      <tr>
        <td>2</td>
        <td>NEW DRUGS APPROVAL LIST FROM SND DIVISION FROM 01/01/2024 TO 31/12/2024</td>
        <td>2025-Jan-13</td>
        <td><a href="/opencms/opencms/system/modules/CDSCO.WEB/elements/download_file_division.jsp?num_id=MTIzNDU=">PDF</a></td>
        <td>334 KB</td>
      </tr>
    </table>
    """
    client = CDSCODiscoveryClient()
    comm = DiscoveredCommittee(
        code="APPROVED_DRUGS",
        name="CDSCO Approved New Drugs",
        url="https://cdsco.gov.in/opencms/opencms/en/Approval_new/Approved-New-Drugs/",
    )
    docs, _, _ = client.parse_committee_html(
        html,
        comm,
        "https://cdsco.gov.in/opencms/opencms/en/Approval_new/FDC-New-Drugs-Marketing/",
    )
    assert len(docs) == 2
    assert docs[0].subdivision_name == "FDC Approval List"
    assert docs[1].subdivision_name == "SND Division Approval"

    # 3. Single Salt with "(additional strength & indication)" must NOT become a fake FDC
    single_res = _parse_approved_salt_and_fdc("Eltrombopag olamine tablets 12.5mg (additional strength & indication)")
    assert single_res["is_fdc"] is False

    # 4. Multi-layout approval table extraction (bare 'FDC' header, spacer-shifted 2-col, collapsed borderless)
    parsed = ParsedPDF(
        file_path=tmp_path / "fdc_test.pdf",
        file_sha256="abc123",
        file_size_bytes=1024,
        page_count=2,
        is_scanned=False,
        pages=[
            ParsedPage(
                page_number=1,
                text="",
                tables=[
                    [
                        ["FIXED DOSE COMBINATIONS APPROVED BY DCG(I)", "", "", ""],
                        ["S. No", "FDC", "Indication", "Approval Date"],
                        ["1", "Linagliptin 2.5mg + Dapagliflozin 5mg Tablet", "Type 2 Diabetes", "25-11-24"],
                    ],
                    [
                        ["", "Sr.", "", "Name of FDC", "", ""],
                        ["", "no.", "", "", "", ""],
                        ["4", "4", "", "", "Acetylcysteine+Selenomethionine+Pyridoxine", ""],
                    ],
                ],
            ),
            ParsedPage(
                page_number=2,
                text="",
                tables=[
                    [
                        ["LIST OF DRUGS APPROVED DURING 2001", "", ""],
                        ["Sl.No. Name of Drug Pharmacological Classification Date of Approval\n52 Sildenafil Citrate Male Erectile Dysfunction 08.01.2001", "", ""],
                    ]
                ],
            ),
        ],
    )
    decs = _extract_approved_new_drugs_decisions(
        parsed,
        {"title": "FIXED DOSE COMBINATIONS APPROVED BY DCG(I)", "source_url": "https://cdsco.gov.in/test.pdf"},
    )
    names = [d["drug_name"] for d in decs]
    assert "FDC" not in names
    assert any("Linagliptin" in n and "Dapagliflozin" in n for n in names)
    assert any(n.startswith("Acetylcysteine+") for n in names)
    assert any("Sildenafil Citrate" in n for n in names)

    # 5. Biologics / r-DNA 7-column format must not confuse "Name of the firm" with "Name of the Drug"
    rdna_parsed = ParsedPDF(
        file_path=tmp_path / "rdna.pdf",
        file_sha256="rdna123",
        file_size_bytes=512,
        page_count=1,
        is_scanned=False,
        pages=[
            ParsedPage(
                page_number=1,
                text="",
                tables=[
                    [
                        ["S. No.", "Name of the firm", "Date of Permission", "Permission No. /CDSCO Reference No.", "Name of the Drug", "Indication", "Dosage Form & Strength"],
                        ["1", "M/s Reliance Life Sciences Pvt. Ltd.", "21-02-2020", "MF/BIO/20/000009", "Omalizumab powder for solution for Injection", "Asthma", "150 mg"],
                    ]
                ],
            )
        ],
    )
    rdna_decs = _extract_approved_new_drugs_decisions(
        rdna_parsed,
        {"title": "List of new drugs (r-DNA origin) approved for manufacture and marketing in India (Jan 2020 - Sept 2026)"},
    )
    assert len(rdna_decs) == 1
    assert "Omalizumab" in rdna_decs[0]["drug_name"]
    assert rdna_decs[0]["manufacturer_name"] == "M/s Reliance Life Sciences Pvt. Ltd."
    assert rdna_decs[0]["application_number"] == "MF/BIO/20/000009"
    assert rdna_decs[0]["meeting_date"] == "2020-02-21"




