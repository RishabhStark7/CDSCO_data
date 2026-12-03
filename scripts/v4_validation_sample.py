"""V4 Stratified Source-PDF Validation Sample Audit (Section 22).

Draws a 50-record stratified sample across committees, single-salts, FDCs,
bans/restrictions, veterinary records, V4 PDF-recovered drug names, V4 recovered
manufacturers, and component-role flagged formulations, then verifies each DB
field directly against the original source PDF page text.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import get_db_path


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _extract_pdf_window_text(pdf_path: str | None, page_num: int | None) -> tuple[bool, str]:
    if not pdf_path or not Path(pdf_path).exists():
        return False, ""
    try:
        doc = pymupdf.open(pdf_path)
        try:
            n = len(doc)
            if page_num and 1 <= page_num <= n:
                pages = [p for p in (page_num - 2, page_num - 1, page_num) if 0 <= p < n]
            else:
                pages = list(range(min(n, 8)))
            txt = "\n".join((doc[p].get_text("text") or "") for p in pages)
            if len(txt.strip()) < 40 and n <= 40:
                txt = "\n".join((doc[p].get_text("text") or "") for p in range(n))
            return True, txt
        finally:
            doc.close()
    except Exception:
        return False, ""


def _token_in_pdf(val: str | None, pdf_norm: str) -> bool:
    if not val or not pdf_norm:
        return False
    nv = _norm(val)
    if not nv:
        return False
    if nv[:22] in pdf_norm:
        return True
    # Check longest distinctive word (>=4 chars)
    words = [w for w in nv.split() if len(w) >= 4 and w not in ("tablet", "tablets", "capsule", "capsules", "injection", "limited", "private", "pharma", "pharmaceuticals", "india")]
    if not words:
        words = [w for w in nv.split() if len(w) >= 3]
    if not words:
        return False
    hits = sum(1 for w in words[:4] if w in pdf_norm)
    return hits >= max(1, min(2, len(words[:4])))


def run_validation_sample(db_path: Path | None = None) -> dict[str, Any]:
    path = db_path or get_db_path()
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row

    strata_queries: list[tuple[str, str, int]] = [
        (
            "v4_recovered_drug_names",
            """
            SELECT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decisions d
            JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN committees c ON c.id = d.committee_id
            WHERE d.recovery_classification = 'recovered_from_v4_layout_pdf'
              AND d.drug_name IS NOT NULL AND TRIM(d.drug_name) != ''
              AND doc.local_pdf_path IS NOT NULL
            ORDER BY d.id % 17, d.id ASC LIMIT 12
            """,
            12,
        ),
        (
            "v4_recovered_manufacturers",
            """
            SELECT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decisions d
            JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN committees c ON c.id = d.committee_id
            WHERE d.id IN (
                SELECT decision_id FROM decision_corrections
                WHERE field_name = 'manufacturer_name' AND corrected_by = 'v4_layout_pdf_recovery'
            )
              AND d.manufacturer_name IS NOT NULL
              AND doc.local_pdf_path IS NOT NULL
            ORDER BY d.id % 13, d.id ASC LIMIT 8
            """,
            8,
        ),
        (
            "component_role_flagged",
            """
            SELECT DISTINCT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decision_components dc
            JOIN decisions d ON d.id = dc.decision_id
            JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN committees c ON c.id = d.committee_id
            WHERE dc.role_review_required = 1 AND doc.local_pdf_path IS NOT NULL
            ORDER BY CASE WHEN LOWER(COALESCE(d.drug_name,'')) LIKE '%edta%' THEN 0 ELSE 1 END, d.id ASC
            LIMIT 5
            """,
            5,
        ),
        (
            "approved_new_drugs_single_and_fdc",
            """
            SELECT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decisions d
            JOIN documents doc ON doc.id = d.document_id
            JOIN committees c ON c.id = d.committee_id
            WHERE c.code = 'APPROVED_DRUGS'
              AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
              AND d.drug_name IS NOT NULL AND doc.local_pdf_path IS NOT NULL
            ORDER BY d.is_fdc DESC, d.id % 19 LIMIT 6
            """,
            6,
        ),
        (
            "bans_and_restrictions",
            """
            SELECT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decisions d
            JOIN documents doc ON doc.id = d.document_id
            JOIN committees c ON c.id = d.committee_id
            WHERE c.code IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')
              AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
              AND d.drug_name IS NOT NULL AND doc.local_pdf_path IS NOT NULL
            ORDER BY d.id % 11 LIMIT 5
            """,
            5,
        ),
        (
            "veterinary_records",
            """
            SELECT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decisions d
            JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN committees c ON c.id = d.committee_id
            WHERE COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
              AND d.intended_use_category IN ('VETERINARY', 'HUMAN_AND_VETERINARY')
              AND d.drug_name IS NOT NULL AND doc.local_pdf_path IS NOT NULL
            ORDER BY d.id % 7 LIMIT 5
            """,
            5,
        ),
        (
            "multi_committee_sec_ind_ndac_tc_dtab",
            """
            SELECT d.*, doc.local_pdf_path, doc.title AS doc_title, c.code AS committee_code
            FROM decisions d
            JOIN documents doc ON doc.id = d.document_id
            JOIN committees c ON c.id = d.committee_id
            WHERE c.code IN ('SEC', 'IND', 'NDAC', 'TC', 'DTAB', 'DCC')
              AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
              AND d.mapping_status = 'mapped'
              AND d.drug_name IS NOT NULL AND doc.local_pdf_path IS NOT NULL
            ORDER BY d.id % 23 LIMIT 9
            """,
            9,
        ),
    ]

    seen_ids: set[int] = set()
    samples: list[dict[str, Any]] = []
    totals = {
        "sampled": 0,
        "pdf_readable": 0,
        "drug_verified": 0,
        "mfr_evaluated": 0,
        "mfr_verified": 0,
        "rec_evaluated": 0,
        "rec_verified": 0,
    }

    for stratum, sql, _ in strata_queries:
        for r in conn.execute(sql).fetchall():
            d = dict(r)
            did = int(d["id"])
            if did in seen_ids:
                continue
            seen_ids.add(did)

            ok_pdf, pdf_txt = _extract_pdf_window_text(d.get("local_pdf_path"), d.get("source_page_number"))
            pdf_norm = _norm(pdf_txt)
            pdf_has_text = ok_pdf and len(pdf_norm) >= 30

            drug_ok = _token_in_pdf(d.get("drug_name"), pdf_norm) if pdf_has_text else False
            mfr_val = (d.get("manufacturer_name") or "").strip()
            mfr_ok = _token_in_pdf(mfr_val, pdf_norm) if (pdf_has_text and mfr_val) else None
            rec_val = (d.get("exact_recommendation") or "").strip()
            rec_ok = (
                (_norm(rec_val)[:26] in pdf_norm or _token_in_pdf(rec_val[:60], pdf_norm))
                if (pdf_has_text and len(rec_val) >= 20)
                else None
            )

            totals["sampled"] += 1
            if pdf_has_text:
                totals["pdf_readable"] += 1
                if drug_ok:
                    totals["drug_verified"] += 1
                if mfr_ok is not None:
                    totals["mfr_evaluated"] += 1
                    if mfr_ok:
                        totals["mfr_verified"] += 1
                if rec_ok is not None:
                    totals["rec_evaluated"] += 1
                    if rec_ok:
                        totals["rec_verified"] += 1

            samples.append(
                {
                    "stratum": stratum,
                    "decision_id": did,
                    "document_id": int(d["document_id"]),
                    "committee": d.get("committee_code") or d.get("committee_name"),
                    "meeting_date": d.get("meeting_date"),
                    "page": d.get("source_page_number"),
                    "drug_name": d.get("drug_name"),
                    "manufacturer_name": mfr_val or None,
                    "intended_use": d.get("intended_use_category"),
                    "regulatory_scope": d.get("regulatory_scope_type"),
                    "pdf_has_text": pdf_has_text,
                    "drug_verified_in_pdf": drug_ok,
                    "manufacturer_verified_in_pdf": mfr_ok,
                    "recommendation_verified_in_pdf": rec_ok,
                }
            )

    conn.close()
    readable = max(1, totals["pdf_readable"])
    mfr_eval = max(1, totals["mfr_evaluated"])
    rec_eval = max(1, totals["rec_evaluated"])

    return {
        "totals": totals,
        "accuracy_metrics": {
            "drug_name_source_match_pct": round(100.0 * totals["drug_verified"] / readable, 1),
            "manufacturer_source_match_pct": round(100.0 * totals["mfr_verified"] / mfr_eval, 1),
            "recommendation_source_match_pct": round(100.0 * totals["rec_verified"] / rec_eval, 1),
        },
        "samples": samples,
    }


if __name__ == "__main__":
    res = run_validation_sample()
    out_p = Path(r"C:\Users\Admin\AppData\Local\CDSCORegulatoryEngine\backups\v4_validation_sample.json")
    out_p.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps({"totals": res["totals"], "accuracy_metrics": res["accuracy_metrics"]}, indent=2))
