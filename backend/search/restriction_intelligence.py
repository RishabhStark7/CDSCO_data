"""Regulatory restriction intelligence: CDSCO Banned Drugs (Sec. 26A), Restricted FDCs,
Schedule H1/H/G/K controls, ADR Safety Label Updates, and Committee-recommended prohibitions.
"""

from __future__ import annotations

import re
from typing import Any

from backend.database.db import DatabaseManager
from scraper.normalization import collapse_whitespace

RESTRICTION_CLASSIFICATIONS = (
    "Banned / Prohibited (Sec. 26A)",
    "Restricted / Regulated",
    "Safety / ADR Label Update",
    "Prohibition Recommended",
)


def evaluate_decision_restriction_signal(record: dict[str, Any]) -> dict[str, Any]:
    """Classify a CDSCO record into a normalized restriction signal category.

    Categories:
    - `banned_sale`: Legally prohibited for manufacture, sale, or distribution (Section 26A / 10A Gazette).
    - `schedule_control`: Statutory Schedule H1 / H / G / K sale/dispensing/advertisement restriction.
    - `restricted_use`: Statutory restriction (restricted FDC, pediatric/dosage cap, veterinary/import restriction, revocation with conditions, cancellation/unapproved enforcement).
    - `adr_safety`: Official CDSCO Pharmacovigilance / ADR Safety Signal & Prescribing Information Update Directive.
    - `committee_prohibition`: DTAB / SEC / DCC committee recommendation for prohibition (advisory, not yet a Gazette ban).
    """
    comm_code = (record.get("committee_code") or "").upper()
    classification = record.get("decision_classification") or ""
    subdiv = (record.get("subdivision_name") or "").lower()
    title = (record.get("meeting_title") or "").lower()
    drug = (record.get("drug_name") or "").lower()
    rec_text = collapse_whitespace(record.get("exact_recommendation") or record.get("recommendation_summary") or "")
    gazette_no = record.get("application_number") or record.get("meeting_number")

    is_fdc = (
        bool(record.get("is_fdc"))
        or (record.get("proposal_type") or "").upper() in ("FDC", "BANNED FDC", "RESTRICTED FDC")
        or (record.get("ingredient_count") or 0) >= 2
    )
    drug_type = "fdc" if is_fdc else "single_salt"
    drug_type_label = "FDC" if is_fdc else "Single Salt"

    # 1. Verified Section 26A / 10A Statutory Ban
    if classification == "Banned / Prohibited (Sec. 26A)" or (
        comm_code == "BANNED_DRUGS" and classification != "Restricted / Regulated"
    ):
        cond = record.get("conditions") or ""
        is_stayed = bool(re.search(r"\bstayed\b", cond, flags=re.I))
        basis = "Banned for Sale (Sec. 26A · Court Stay)" if is_stayed else "Banned for Manufacture & Sale (Sec. 26A)"
        return {
            "is_restricted": True,
            "is_banned_for_sale": not is_stayed,
            "severity": "critical" if not is_stayed else "warning",
            "category": "banned_sale",
            "category_label": "Banned for sale",
            "restriction_basis": basis,
            "gazette_number": gazette_no,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "evidence_excerpt": rec_text[:300],
        }

    # 2. Official CDSCO ADR Safety / Prescribing Information Update Directive
    if classification == "Safety / ADR Label Update" or "adr" in subdiv:
        adr_cond = (record.get("conditions") or "").replace("Detected ADR:", "").strip()
        return {
            "is_restricted": True,
            "is_banned_for_sale": False,
            "severity": "info",
            "category": "adr_safety",
            "category_label": "ADR safety alert",
            "restriction_basis": f"ADR Safety Alert{': ' + adr_cond if adr_cond else ''}",
            "gazette_number": gazette_no,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "evidence_excerpt": rec_text[:300],
        }

    # 3. Statutory Schedule Controls (Schedule H1 / H / G / K)
    if classification == "Restricted / Regulated" or comm_code == "REGULATORY_RESTRICTIONS":
        is_schedule = "schedule" in subdiv or bool(
            re.search(r"\bschedule\s*(?:h1|h\b|g\b|k\b)", f"{title} {drug}", flags=re.I)
        )
        if is_schedule:
            return {
                "is_restricted": True,
                "is_banned_for_sale": False,
                "severity": "warning",
                "category": "schedule_control",
                "category_label": "Schedule control",
                "restriction_basis": f"Schedule Control ({gazette_no or 'Drugs Rules, 1945'})",
                "gazette_number": gazette_no,
                "drug_type": drug_type,
                "drug_type_label": drug_type_label,
                "evidence_excerpt": rec_text[:300],
            }
        return {
            "is_restricted": True,
            "is_banned_for_sale": False,
            "severity": "warning",
            "category": "restricted_use",
            "category_label": "Restricted use",
            "restriction_basis": f"Restricted / Regulated ({gazette_no or record.get('subdivision_name') or 'CDSCO'})",
            "gazette_number": gazette_no,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "evidence_excerpt": rec_text[:300],
        }

    # 4. Committee-recommended prohibition (DTAB / SEC / DCC minutes)
    if classification == "Prohibition Recommended":
        return {
            "is_restricted": True,
            "is_banned_for_sale": False,
            "severity": "warning",
            "category": "committee_prohibition",
            "category_label": "Committee prohibition",
            "restriction_basis": f"Prohibition Recommended ({record.get('committee_name') or comm_code})",
            "gazette_number": gazette_no,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "evidence_excerpt": rec_text[:300],
        }

    return {
        "is_restricted": False,
        "is_banned_for_sale": False,
        "severity": "none",
        "category": None,
        "category_label": None,
        "restriction_basis": None,
        "gazette_number": None,
        "drug_type": drug_type,
        "drug_type_label": drug_type_label,
        "evidence_excerpt": None,
    }


def list_all_restrictions(
    db: DatabaseManager,
    category: str = "all",
    drug_type: str = "all",
    query: str = "",
    intended_use: str = "all",
    sort: str = "newest",
    limit: int = 500,
) -> dict[str, Any]:
    """Query all indexed CDSCO Banned Drugs (Sec. 26A), Restricted FDCs, Schedule Controls,
    ADR Safety Directives, and Committee-recommended prohibitions.
    """
    where = [
        "COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'",
        """(
            UPPER(COALESCE(c.code,'')) IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')
            OR d.decision_classification IN (
                'Banned / Prohibited (Sec. 26A)',
                'Restricted / Regulated',
                'Safety / ADR Label Update',
                'Prohibition Recommended'
            )
        )"""
    ]
    params: list[Any] = []
    if query.strip():
        q = query.strip().lower()
        where.append(
            "(LOWER(COALESCE(d.drug_name,'')) LIKE '%' || ? || '%' "
            "OR LOWER(COALESCE(d.active_ingredients_text,'')) LIKE '%' || ? || '%' "
            "OR LOWER(COALESCE(d.application_number,'')) LIKE '%' || ? || '%' "
            "OR LOWER(COALESCE(d.conditions,'')) LIKE '%' || ? || '%' "
            "OR LOWER(d.exact_recommendation) LIKE '%' || ? || '%')"
        )
        params.extend([q, q, q, q, q])
    iu_norm = (intended_use or "all").strip().upper()
    if iu_norm and iu_norm not in ("ALL", "ANY"):
        if iu_norm == "HUMAN":
            where.append("UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')")
        elif iu_norm == "VETERINARY":
            where.append("UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')")
        else:
            where.append("UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) = ?")
            params.append(iu_norm)

    order = "ASC" if sort == "oldest" else "DESC"
    with db.read_connection() as conn:
        candidates = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT d.*, c.code AS committee_code, doc.title AS document_title, doc.source_url AS document_source_url,
                       cd.stable_uid AS canonical_drug_uid, cd.canonical_name AS canonical_drug_name
                FROM decisions d
                LEFT JOIN committees c ON c.id = d.committee_id
                LEFT JOIN documents doc ON doc.id = d.document_id
                LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
                WHERE {' AND '.join(where)}
                ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END,
                         d.meeting_date {order}, d.id DESC
                """,
                params,
            ).fetchall()
        ]

    cat_norm = (category or "all").strip().lower()
    dt_norm = (drug_type or "all").strip().lower()

    matched: list[dict[str, Any]] = []
    counts = {
        "banned_sale": 0,
        "restricted_use": 0,
        "schedule_control": 0,
        "adr_safety": 0,
        "committee_prohibition": 0,
    }
    single_salt_count = 0
    fdc_count = 0
    unique_drugs: set[str] = set()
    unique_docs: set[int] = set()

    for row in candidates:
        ev = evaluate_decision_restriction_signal(row)
        if not ev["is_restricted"]:
            continue

        row_cat = ev["category"]
        row_dt = ev["drug_type"]

        # Track overall counts across current search/type filter before category narrowing?
        # Keep consistent with approval_intelligence: count matched items after filters.
        if cat_norm != "all" and row_cat != cat_norm:
            continue
        if dt_norm in ("single_salt", "single") and row_dt != "single_salt":
            continue
        if dt_norm == "fdc" and row_dt != "fdc":
            continue

        if row_cat in counts:
            counts[row_cat] += 1
        if row_dt == "fdc":
            fdc_count += 1
        else:
            single_salt_count += 1

        if row.get("drug_name"):
            unique_drugs.add(row["drug_name"].strip().lower())
        if row.get("document_id"):
            unique_docs.add(int(row["document_id"]))

        if not row.get("original_pdf_url") and row.get("document_source_url"):
            row["original_pdf_url"] = row["document_source_url"]
        row["restriction_signal"] = ev
        matched.append(row)

    return {
        "total": len(matched),
        "unique_drugs": len(unique_drugs),
        "unique_documents": len(unique_docs),
        "banned_sale_count": counts["banned_sale"],
        "restricted_use_count": counts["restricted_use"],
        "schedule_control_count": counts["schedule_control"],
        "adr_safety_count": counts["adr_safety"],
        "committee_prohibition_count": counts["committee_prohibition"],
        "single_salt_count": single_salt_count,
        "fdc_count": fdc_count,
        "category": cat_norm,
        "drug_type": dt_norm,
        "results": matched[:limit],
    }
