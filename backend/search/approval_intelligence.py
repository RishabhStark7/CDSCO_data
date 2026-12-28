"""Regulatory approval intelligence: Phase IV / Post-Marketing Surveillance & Phase III Cleared detection."""

from __future__ import annotations

import re
from typing import Any

from backend.database.db import DatabaseManager
from scraper.normalization import collapse_whitespace, extract_operative_recommendation

# Negative classifications that must NEVER be counted as approved even if the proposal mentioned Phase III/IV
NEGATIVE_CLASSIFICATIONS = {
    "Not Recommended",
    "Clinical Trial Not Recommended",
    "Prohibition Recommended",
    "Banned / Prohibited (Sec. 26A)",
    "Restricted / Regulated",
    "Safety / ADR Label Update",
    "Deferred",
    "Additional Data Requested",
    "Revised Protocol Requested",
    "Further Review Required",
    "Referred to Another Committee",
}

NEGATIVE_OPERATIVE_RE = re.compile(
    r"\bnot\s+recommend(?:ed|s)?\b|cannot\s+be\s+recommended|did\s+not\s+recommend|"
    r"\bdeferred\b|submit\s+(?:the\s+)?revised|additional\s+data|justification\s+should\s+be\s+submitted|"
    r"did\s+not\s+attend\s+the\s+meeting|withdrew\s+the\s+proposal|rejected",
    flags=re.I,
)

# Phase IV / Post-Marketing Surveillance signals (indicates already-approved / marketed drug or Phase IV trial permission)
PHASE4_PMS_PROPOSAL_OR_REC_RE = re.compile(
    r"\bphase[\s\-]*(?:iv|4)\s+(?:clinical\s+)?(?:trial|study|protocol|report|data)\b|"
    r"\bpost[\s\-]*market(?:ing)?\s+(?:surveillance|clinical\s+(?:trial|study)|study|safety\s+study)\b|"
    r"\bactive\s+pms\b|\bpms\s+(?:study|protocol|report|data)\b|"
    r"\bconduct\s+(?:a\s+)?phase[\s\-]*(?:iv|4)\b|\bconduct\s+(?:active\s+)?pms\b",
    flags=re.I,
)

# Positive operative recommendation patterns for Phase IV / PMS
PHASE4_POSITIVE_REC_RE = re.compile(
    r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?(?:permission|approval)[^.]{0,220}?"
    r"(?:phase[\s\-]*(?:iv|4)|post[\s\-]*market(?:ing)?\s+(?:surveillance|study|trial)|active\s+pms|\bpms\b)|"
    r"(?:phase[\s\-]*(?:iv|4)|post[\s\-]*market(?:ing)?\s+(?:surveillance|study)|\bpms\b)[^.]{0,180}?"
    r"(?:is\s+acceptable|was\s+accepted|noted\s+and\s+accepted|recommended\s+for\s+(?:approval|permission|conduct)|approved)|"
    r"subject\s+to\s+(?:the\s+)?condition\s+that[^.]{0,160}?(?:phase[\s\-]*(?:iv|4)|post[\s\-]*market(?:ing)?\s+surveillance|active\s+pms)",
    flags=re.I,
)

# Phase III cleared / Phase III waiver granted / Marketing permission recommended in operative text
PHASE3_CLEARED_OPERATIVE_RE = re.compile(
    r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?permission\s+to\s+(?:manufacture|import)\s+and\s+market|"
    r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?marketing\s+(?:authorization|permission)|"
    r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?(?:phase[\s\-]*(?:iii|3)\s+(?:clinical\s+trial\s+)?waiver|waiver\s+of\s+(?:local\s+)?phase[\s\-]*(?:iii|3))|"
    r"(?:phase[\s\-]*(?:iii|3)\s+(?:clinical\s+)?(?:trial|study)\s+(?:report|results|data))[^.]{0,180}?"
    r"(?:accepted|satisfactory|recommend(?:ed|s)?\s+(?:for\s+)?(?:grant|approval|permission|marketing))",
    flags=re.I,
)

# Check whether proposal mentions Phase III report/completion/waiver when operative text recommends approval/permission
PHASE3_CONTEXT_RE = re.compile(
    r"\bphase[\s\-]*(?:iii|3)\s+(?:clinical\s+)?(?:trial|study)\s+(?:report|results|data|waiver|completed)\b|"
    r"\bwaiver\s+of\s+(?:local\s+)?phase[\s\-]*(?:iii|3)\b|"
    r"\bmanufacture\s+and\s+market\b|\bimport\s+and\s+market\b|\bmarketing\s+authorization\b",
    flags=re.I,
)

POSITIVE_REC_VERB_RE = re.compile(
    r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?(?:permission|approval|marketing|waiver)",
    flags=re.I,
)


def _extract_matching_sentence(text: str, pattern: re.Pattern[str]) -> str:
    cleaned = collapse_whitespace(text)
    m = pattern.search(cleaned)
    if not m:
        return cleaned[:240]
    start = max(0, cleaned.rfind(".", 0, m.start()) + 1)
    end = cleaned.find(".", m.end())
    end = len(cleaned) if end == -1 else end + 1
    sent = cleaned[start:end].strip()
    return sent[:320] + ("..." if len(sent) > 320 else "")


def evaluate_decision_approval_signal(record: dict[str, Any]) -> dict[str, Any]:
    """Determine if a CDSCO decision provides Official Approved New Drug, Phase IV/PMS, or Phase III Cleared evidence.

    Rules:
    - Official CDSCO Approved New Drugs list entries (`committee_code == 'APPROVED_DRUGS'`) rank highest as official Single Salt / FDC approvals.
    - Independent final verification (`final_regulatory_action` + `Verified`) also ranks as verified final approval.
    - Excludes pure statutory/policy agenda items (DTAB/DCC rule amendments without a drug/firm).
    - Strictly checks operative committee recommendation so rejected/deferred Phase III/IV requests are NOT marked approved.
    """
    comm_code = (record.get("committee_code") or "").upper()
    comm_name = (record.get("committee_name") or "").upper()
    classification = record.get("decision_classification") or "Unclear"
    is_fdc = bool(record.get("is_fdc")) or (record.get("proposal_type") or "").upper() == "FDC" or (record.get("ingredient_count") or 0) >= 2
    drug_type = "fdc" if is_fdc else "single_salt"
    drug_type_label = "FDC" if is_fdc else "Single Salt"

    # Never classify Banned Drugs, Regulatory Restrictions, or ADR Safety Alerts as approved
    if comm_code in ("BANNED_DRUGS", "REGULATORY_RESTRICTIONS") or classification in (
        "Banned / Prohibited (Sec. 26A)",
        "Restricted / Regulated",
        "Safety / ADR Label Update",
        "Prohibition Recommended",
    ):
        return {
            "is_inferred_approved": False,
            "is_official_approved": False,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "approval_basis": None,
            "signal_codes": [],
            "evidence_excerpt": None,
        }

    # 0. Official CDSCO Approved New Drugs portal list (Single Salts & FDCs)
    if comm_code == "APPROVED_DRUGS" or "APPROVED NEW DRUGS" in comm_name:
        excerpt = collapse_whitespace(record.get("recommendation_summary") or record.get("exact_recommendation") or "")[:300]
        return {
            "is_inferred_approved": True,
            "is_official_approved": True,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "approval_basis": f"Official CDSCO Approved ({drug_type_label})",
            "signal_codes": ["official_approved"],
            "evidence_excerpt": excerpt or f"Officially listed in CDSCO Approved New Drugs ({drug_type_label}).",
        }

    # 1. Independently verified final approval
    if record.get("final_regulatory_action") and record.get("verification_status") == "Verified":
        return {
            "is_inferred_approved": True,
            "is_official_approved": True,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "approval_basis": "Independently Verified Final Approval",
            "signal_codes": ["verified_final_approval", "official_approved"],
            "evidence_excerpt": str(record["final_regulatory_action"]),
        }

    # Skip generic DTAB/DCC rule/medical-device policy agendas without a drug or manufacturer
    is_policy_body = comm_code in ("DTAB", "DCC") or "DTAB" in comm_name or "DCC" in comm_name
    if is_policy_body and not record.get("manufacturer_name") and (record.get("decision_classification") == "Regulatory Amendment Recommended"):
        return {
            "is_inferred_approved": False,
            "is_official_approved": False,
            "drug_type": drug_type,
            "drug_type_label": drug_type_label,
            "approval_basis": None,
            "signal_codes": [],
            "evidence_excerpt": None,
        }

    classification = record.get("decision_classification") or "Unclear"
    exact_rec = record.get("exact_recommendation") or ""
    proposal = record.get("proposal_description") or ""
    operative = collapse_whitespace(extract_operative_recommendation(exact_rec))
    full_text = collapse_whitespace(f"{proposal} {exact_rec}")

    # Reject if committee classification or operative wording is negative/deferred/revision-requested
    if classification in NEGATIVE_CLASSIFICATIONS:
        return {
            "is_inferred_approved": False,
            "approval_basis": None,
            "signal_codes": [],
            "evidence_excerpt": None,
        }
    if NEGATIVE_OPERATIVE_RE.search(operative):
        return {
            "is_inferred_approved": False,
            "approval_basis": None,
            "signal_codes": [],
            "evidence_excerpt": None,
        }

    signals: list[str] = []
    excerpts: list[str] = []

    # Check A: Phase IV clinical trial / Post-Marketing Surveillance (PMS) approved/recommended
    has_p4_positive = bool(PHASE4_POSITIVE_REC_RE.search(operative)) or (
        bool(PHASE4_PMS_PROPOSAL_OR_REC_RE.search(full_text))
        and bool(POSITIVE_REC_VERB_RE.search(operative))
    )
    if has_p4_positive:
        signals.append("phase4_pms")
        excerpts.append(_extract_matching_sentence(operative or full_text, PHASE4_PMS_PROPOSAL_OR_REC_RE))

    # Check B: Phase III cleared / Phase III waiver granted / Manufacture or Import & Market recommended
    has_p3_cleared = bool(PHASE3_CLEARED_OPERATIVE_RE.search(operative)) or (
        bool(PHASE3_CONTEXT_RE.search(full_text))
        and bool(POSITIVE_REC_VERB_RE.search(operative))
        and not re.search(r"conduct\s+(?:the\s+)?phase[\s\-]*(?:i|ii|iii|1|2|3)\s+(?:clinical\s+)?(?:trial|study)", operative, flags=re.I)
    )
    if has_p3_cleared:
        signals.append("phase3_cleared")
        excerpts.append(_extract_matching_sentence(operative or full_text, PHASE3_CLEARED_OPERATIVE_RE if PHASE3_CLEARED_OPERATIVE_RE.search(operative) else PHASE3_CONTEXT_RE))

    if not signals:
        return {
            "is_inferred_approved": False,
            "approval_basis": None,
            "signal_codes": [],
            "evidence_excerpt": None,
        }

    if "phase4_pms" in signals and "phase3_cleared" in signals:
        basis = "Approved (Phase III Cleared & Phase IV / PMS)"
    elif "phase4_pms" in signals:
        basis = "Approved (Phase IV / Post-Marketing Surveillance)"
    else:
        basis = "Approved (Phase III Cleared / Marketing Recommended)"

    return {
        "is_inferred_approved": True,
        "is_official_approved": False,
        "drug_type": drug_type,
        "drug_type_label": drug_type_label,
        "approval_basis": basis,
        "signal_codes": signals,
        "evidence_excerpt": excerpts[0] if excerpts else operative[:280],
    }


def list_all_approval_evidence(
    db: DatabaseManager,
    signal_filter: str = "all",
    drug_type: str = "all",
    query: str = "",
    committee: str | None = None,
    intended_use: str = "all",
    sort: str = "newest",
    limit: int = 500,
) -> dict[str, Any]:
    """Scan all indexed decisions and return every record with Official CDSCO Approved New Drug, Phase IV/PMS, or Phase III Cleared evidence."""
    where = [
        "COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'",
        "UPPER(COALESCE(c.code,'')) NOT IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')",
        "d.decision_classification NOT IN ('Not Recommended', 'Clinical Trial Not Recommended', 'Prohibition Recommended', 'Banned / Prohibited (Sec. 26A)', 'Restricted / Regulated', 'Safety / ADR Label Update', 'Deferred', 'Additional Data Requested', 'Revised Protocol Requested', 'Further Review Required', 'Referred to Another Committee')",
        """(
            UPPER(COALESCE(c.code,'')) = 'APPROVED_DRUGS'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%phase iv%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%phase-iv%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%phase 4%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%post marketing%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%post-marketing%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%pms%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%phase iii%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%phase-iii%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%phase 3%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%manufacture and market%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%import and market%'
            OR LOWER(d.exact_recommendation || ' ' || COALESCE(d.proposal_description,'')) LIKE '%marketing authorization%'
            OR (d.final_regulatory_action IS NOT NULL AND d.verification_status = 'Verified')
        )""",
    ]
    params: list[Any] = []
    if query.strip():
        q = query.strip().lower()
        where.append(
            "(LOWER(COALESCE(d.drug_name,'')) LIKE '%' || ? || '%' "
            "OR LOWER(COALESCE(d.active_ingredients_text,'')) LIKE '%' || ? || '%' "
            "OR LOWER(COALESCE(d.manufacturer_name,'')) LIKE '%' || ? || '%' "
            "OR LOWER(d.exact_recommendation) LIKE '%' || ? || '%')"
        )
        params.extend([q, q, q, q])
    if committee:
        where.append("(LOWER(c.code) = LOWER(?) OR LOWER(d.committee_name) LIKE '%' || LOWER(?) || '%')")
        params.extend([committee, committee])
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

    matched: list[dict[str, Any]] = []
    official_count = 0
    phase4_count = 0
    phase3_count = 0
    single_salt_count = 0
    fdc_count = 0
    unique_drugs: set[str] = set()
    unique_docs: set[int] = set()

    dt_norm = (drug_type or "all").strip().lower()

    for row in candidates:
        ev = evaluate_decision_approval_signal(row)
        if not ev["is_inferred_approved"]:
            continue
        codes = ev["signal_codes"]
        row_dt = ev.get("drug_type") or ("fdc" if row.get("is_fdc") else "single_salt")

        if signal_filter == "official_approved" and "official_approved" not in codes:
            continue
        if signal_filter == "phase4_pms" and "phase4_pms" not in codes:
            continue
        if signal_filter == "phase3_cleared" and "phase3_cleared" not in codes:
            continue
        if dt_norm in ("single_salt", "single") and row_dt != "single_salt":
            continue
        if dt_norm == "fdc" and row_dt != "fdc":
            continue

        if "official_approved" in codes:
            official_count += 1
        if "phase4_pms" in codes:
            phase4_count += 1
        if "phase3_cleared" in codes:
            phase3_count += 1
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
        row["approval_signal"] = ev
        matched.append(row)

    return {
        "total": len(matched),
        "unique_drugs": len(unique_drugs),
        "unique_documents": len(unique_docs),
        "official_approved_count": official_count,
        "phase4_pms_count": phase4_count,
        "phase3_cleared_count": phase3_count,
        "single_salt_count": single_salt_count,
        "fdc_count": fdc_count,
        "signal_filter": signal_filter,
        "drug_type": dt_norm,
        "results": matched[:limit],
    }
