"""Validation tests for the three supplied official CDSCO sample PDFs (Section 21)."""

from __future__ import annotations

from backend.config import DEFAULT_UNVERIFIED_STATUS_TEXT
from backend.database.db import DatabaseManager


def test_sample_1_sec_haematology_extraction(sample_db: DatabaseManager):
    with sample_db.read_connection() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*, c.code AS committee_code
                FROM decisions d
                JOIN committees c ON c.id = d.committee_id
                WHERE c.code = 'SEC' AND d.meeting_date = '2026-11-17'
                ORDER BY CAST(d.agenda_number AS INTEGER)
                """
            ).fetchall()
        ]
        assert len(rows) == 3

        # 1. Denecimig
        r1 = rows[0]
        assert r1["drug_name"] == "Denecimig"
        assert r1["cdsco_division"] == "GCT Division"
        assert "Novo Nordisk" in r1["manufacturer_name"]
        assert "CT/84/26" in r1["application_number"]
        assert r1["decision_classification"] == "Clinical Trial Recommended"
        assert r1["verified_regulatory_status"] == DEFAULT_UNVERIFIED_STATUS_TEXT
        assert r1["final_regulatory_action"] is None
        assert "cdsco.gov.in" in (r1["original_pdf_url"] or "")
        refs1 = conn.execute("SELECT * FROM decision_references WHERE decision_id = ?", (r1["id"],)).fetchall()
        assert any(rf["referenced_meeting_date"] == "2026-07-14" for rf in refs1)

        # 2. Marstacimab
        r2 = rows[1]
        assert "Marstacimab" in r2["drug_name"]
        assert "Pfizer" in r2["manufacturer_name"]
        assert "150mg/mL" in (r2["strength"] or "")
        assert r2["decision_classification"] == "Clinical Trial Recommended"

        # 3. Rurioctocog Alfa Pegol (ADYNOVATE)
        r3 = rows[2]
        assert r3["drug_name"] == "Rurioctocog Alfa Pegol"
        assert r3["brand_name"] == "ADYNOVATE"
        assert r3["cdsco_division"] == "Biological Division"
        assert "Takeda Biopharmaceuticals" in r3["manufacturer_name"]
        assert r3["decision_classification"] == "Package Insert Update Recommended"


def test_sample_2_technical_committee_lomacart_and_historical_refs(sample_db: DatabaseManager):
    with sample_db.read_connection() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.* FROM decisions d
                JOIN committees c ON c.id = d.committee_id
                WHERE c.code = 'TC' AND d.meeting_date = '2026-06-30'
                """
            ).fetchall()
        ]
        # Must extract exactly ONE primary LOMACART proposal (attendees skipped, Page 3 merged)
        assert len(rows) == 1
        rec = rows[0]
        assert rec["drug_name"] == "LOMACART"
        assert "Micro Crispr" in (rec["manufacturer_name"] or "")
        assert rec["cdsco_division"] == "CGTP Division"
        assert rec["decision_classification"] == "Revised Protocol Requested"
        # Multi-page continuation from page 3 must be merged into exact_recommendation
        norm_rec = " ".join(rec["exact_recommendation"].split())
        assert "no active or ongoing clinical trials globally for LOMACART" in norm_rec
        assert "submit the revised clinical trial protocol to CDSCO" in norm_rec

        # Historical SEC references dated 04.02.2026 and 05.03.2026 preserved separately
        refs = [
            dict(rf)
            for rf in conn.execute(
                "SELECT * FROM decision_references WHERE decision_id = ?", (rec["id"],)
            ).fetchall()
        ]
        ref_dates = {rf["referenced_meeting_date"] for rf in refs}
        assert "2026-02-04" in ref_dates
        assert "2026-03-05" in ref_dates
        assert all(rf["referenced_committee"] == "SEC" for rf in refs)


def test_sample_3_94th_dtab_agendas_and_lindane_prohibition_safeguard(sample_db: DatabaseManager):
    with sample_db.read_connection() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.* FROM decisions d
                JOIN committees c ON c.id = d.committee_id
                WHERE c.code = 'DTAB' AND d.meeting_date = '2026-08-27'
                """
            ).fetchall()
        ]
        # Multiple agenda-based records (and attendees excluded)
        assert len(rows) >= 20
        assert not any("Dr. Loveneesh" in (r["drug_name"] or "") for r in rows)

        # Verify Lindane prohibition recommendation
        lindane = [r for r in rows if (r["drug_name"] or "").lower() == "lindane"]
        assert len(lindane) == 1
        lin = lindane[0]
        assert lin["decision_classification"] == "Prohibition Recommended"
        # Critical safeguard: NEVER automatically classified as legally effective ban
        assert lin["final_regulatory_action"] is None
        assert lin["verified_regulatory_status"] == DEFAULT_UNVERIFIED_STATUS_TEXT
        norm_lin = " ".join(lin["exact_recommendation"].split())
        assert "prohibition of the manufacture, sale and import of Lindane" in norm_lin

        # Verify Nicotine pouches not recommended
        nic = [r for r in rows if (r["drug_name"] or "").lower() == "nicotine"]
        assert len(nic) == 1
        assert nic[0]["decision_classification"] == "Not Recommended"

        # Verify Agenda 10 referred to DCC
        ag10 = [r for r in rows if r["agenda_number"] == "AGENDA NO. 10"]
        assert len(ag10) == 1
        assert ag10[0]["decision_classification"] == "Referred to Another Committee"
