"""Tests for Drugs@CDSCO (cdscoonline.gov.in/CDSCO/Drugs) portal ingestion & canonical resolution."""

from __future__ import annotations

from backend.drug_intelligence.canonicalizer import CanonicalIngredientResolver
from backend.updates.worker import UpdateWorker
from scraper.discovery import CDSCODiscoveryClient
from scraper.downloader import validate_official_cdsco_url
from scraper.extraction import build_sugam_approved_drug_decision
from scraper.normalization import parse_date_to_iso


def test_sugam_domain_allowed():
    ok, _ = validate_official_cdsco_url("https://cdscoonline.gov.in/CDSCO/Drugs")
    assert ok is True


def test_sugam_historical_date_formats():
    assert parse_date_to_iso("1970- January") == "1970-01-01"
    assert parse_date_to_iso("1969- Februaryy") == "1969-02-01"
    assert parse_date_to_iso("1973-September/ October") == "1973-09-01"
    assert parse_date_to_iso("1961 January") == "1961-01-01"
    assert parse_date_to_iso("10.03,10") == "2010-03-10"
    assert parse_date_to_iso("1981") == "1981-01-01"
    assert parse_date_to_iso("06-05-1997 to 05-05-1999") == "1997-05-06"


def test_sugam_html_cleanup_and_parsing():
    raw_bytes = (
        b"<table>"
        b"<tr><td>Sr.No</td><td>Drug Name</td><td>Strength</td><td>Indication</td><td>Date of Approval</td></tr>"
        b"<tr><td>1</td><td>Gadobutrol 1.0mmol/ml solution for Injection</td><td>Each ml contains 604.72mg</td><td>For \xe2?\x9dtreatment\xe2?\x9d in Patients \xe2?\xa5 18 years\xde\xa1\x05</td><td>07.05.15</td></tr>"
        b"<tr><td>1</td><td>Gadobutrol 1.0mmol/ml solution for Injection</td><td>Each ml contains 604.72mg</td><td>Dup</td><td>07.05.15</td></tr>"
        b"<tr><td>2</td><td>Selamectin Tropical solution (for verterinary use) 60mg/120mg per ml</td><td>60mg, 120mg</td><td>Prevention of sarcopt\xde\xa1\x05 in dogs and cats</td><td>14.01.09</td></tr>"
        b"</table>"
    )
    html = CDSCODiscoveryClient.clean_sugam_html_bytes(raw_bytes)
    assert "\x05" not in html
    assert ">=" in html
    parsed = CDSCODiscoveryClient.parse_sugam_approved_drugs_html(html)
    entries = parsed["entries"]
    assert len(entries) == 2
    assert entries[0]["approval_date"] == "2015-05-07"
    assert entries[1]["approval_date"] == "2009-01-14"


def test_sugam_canonical_resolution_edge_cases(temp_db):
    samples = [
        {
            "sno": "1",
            "drug_name": "Fosinopril sod.tab & bulk",
            "strength": "",
            "indication": "Hypertension",
            "date_raw": "10.01.02",
        },
        {
            "sno": "2",
            "drug_name": "Acotiamide Hydrochloride Bulk & Tablet 100mg",
            "strength": "100mg",
            "indication": "Functional dyspepsia",
            "date_raw": "06.07.16",
        },
        {
            "sno": "3",
            "drug_name": "Levocetrizine 2Hcl + Pseudoephedrine hcl SR tablets",
            "strength": "5mg + 120mg",
            "indication": "Allergic rhinitis",
            "date_raw": "12.12.02",
        },
        {
            "sno": "4",
            "drug_name": "Oral (rehydration salts) tabs",
            "strength": "",
            "indication": "Electrolyte replacement",
            "date_raw": "22/04/1996",
        },
        {
            "sno": "5",
            "drug_name": "Selamectin Tropical solution (for verterinary use) 60mg/120mg per ml",
            "strength": "60mg, 120mg",
            "indication": "In dogs and cats",
            "date_raw": "14.01.09",
        },
    ]

    with temp_db.read_connection() as conn:
        resolver = CanonicalIngredientResolver(conn)
        resolved = {}
        for s in samples:
            dec = build_sugam_approved_drug_decision(s)
            linked = [{"canonical_name": ing.get("canonical") or ""} for ing in (dec.get("ingredients") or [])]
            resolved[s["sno"]] = (dec, resolver.resolve_decision(dec, linked_ingredients=linked))

    assert resolved["1"][1].canonical_name == "Fosinopril"
    assert resolved["1"][1].is_fdc is False
    assert resolved["2"][1].canonical_name == "Acotiamide"
    assert resolved["2"][1].is_fdc is False
    assert resolved["3"][1].canonical_name == "Levocetirizine + Pseudoephedrine"
    assert resolved["3"][1].is_fdc is True
    assert resolved["4"][1].canonical_name == "Oral Rehydration Salts"
    assert resolved["5"][1].canonical_name == "Selamectin"
    assert resolved["5"][1].is_fdc is False


def test_sync_sugam_approved_drugs_idempotent(temp_db, monkeypatch):
    mock_entries = [
        {
            "sno": "10",
            "drug_name": "Gadobutrol 1.0mmol/ml solution for Injection",
            "strength": "604.72mg/ml",
            "indication": "Contrast enhancement in MRI in adult patients",
            "date_raw": "07.05.15",
            "approval_date": "2015-05-07",
            "source_url": "https://cdscoonline.gov.in/CDSCO/Drugs",
            "source_page_url": "https://cdscoonline.gov.in/CDSCO/soam/drug_data.jsp",
        },
        {
            "sno": "37",
            "drug_name": "Selamectin Tropical solution (for verterinary use) 60mg/120mg per ml",
            "strength": "60mg, 120mg",
            "indication": "Prevention of heartworm disease in dogs and cats",
            "date_raw": "14.01.09",
            "approval_date": "2009-01-14",
            "source_url": "https://cdscoonline.gov.in/CDSCO/Drugs",
            "source_page_url": "https://cdscoonline.gov.in/CDSCO/soam/drug_data.jsp",
        },
    ]

    monkeypatch.setattr(
        CDSCODiscoveryClient,
        "discover_sugam_approved_drugs",
        lambda self, client=None: {
            "entries": mock_entries,
            "latest_date": "2015-05-07",
            "oldest_date": "2009-01-14",
            "inaccessible_urls": [],
        },
    )

    worker = UpdateWorker(temp_db)
    res1 = worker.sync_sugam_approved_drugs()
    assert res1["entries_discovered"] == 2
    assert res1["decisions_added"] == 2

    res2 = worker.sync_sugam_approved_drugs()
    assert res2["decisions_added"] == 0
    assert res2["decisions_updated"] == 2

    with temp_db.read_connection() as conn:
        gad = conn.execute(
            "SELECT intended_use_category, regulatory_scope_type FROM decisions WHERE drug_name LIKE 'Gadobutrol%'"
        ).fetchone()
        sel = conn.execute(
            "SELECT intended_use_category, regulatory_scope_type FROM decisions WHERE drug_name LIKE 'Selamectin%'"
        ).fetchone()
        assert gad["intended_use_category"] == "HUMAN"
        assert gad["regulatory_scope_type"] == "Official Marketing Approval"
        assert sel["intended_use_category"] == "VETERINARY"
        assert sel["regulatory_scope_type"] == "Official Marketing Approval"
