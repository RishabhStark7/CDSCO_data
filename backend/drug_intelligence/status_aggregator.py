"""Scope-Aware Multi-Dimensional Regulatory Status Engine.

CRITICAL REGULATORY SAFETY RULES:
1. NEVER assign a single regulatory status solely from the latest chronological record.
2. NEVER allow a later manufacturer-specific SEC/NDAC "Not Recommended" to invalidate
   an unrelated earlier official CDSCO approval (or vice versa).
3. ALWAYS distinguish legally effective official CDSCO/MoHFW approvals & Section 26A
   prohibitions from advisory committee recommendations.
4. Maintain all 9 independent status dimensions and allow multi-badge coexistence.
"""

from __future__ import annotations

import re
from typing import Any

from backend.search.approval_intelligence import evaluate_decision_approval_signal
from backend.search.restriction_intelligence import evaluate_decision_restriction_signal

_WITHDRAWAL_RE = re.compile(
    r"\b(?:withdrawn|withdrawal\s+of\s+(?:permission|approval|license|licence|application|marketing)|"
    r"suspended|suspension\s+of\s+(?:permission|approval|license|licence|manufacture|sale)|"
    r"cancelled|cancellation\s+of\s+(?:permission|approval|license|licence))\b",
    re.I,
)


def _is_official_approval(rec: dict[str, Any], app_sig: dict[str, Any]) -> bool:
    ver = (rec.get("verified_regulatory_status") or "").lower()
    comm = (rec.get("committee_name") or "").lower()
    return (
        bool(app_sig.get("is_official_approved"))
        or "officially approved" in ver
        or "approved new drugs" in comm
    )


def _summarize_intended_use_scope(records: list[dict[str, Any]], scope: str) -> str:
    """Produce a concise regulatory status string scoped strictly to HUMAN or VETERINARY records."""
    scoped = [
        r for r in records
        if (r.get("intended_use_category") or "UNSPECIFIED") in (scope, "HUMAN_AND_VETERINARY")
    ]
    if not scoped:
        return "No records"

    has_official_app = False
    has_inferred_app = False
    has_ban = False
    has_restricted = False
    has_rec_pos = False
    has_rec_neg = False
    has_deferred = False

    for r in scoped:
        app_sig = r.get("approval_signal") or evaluate_decision_approval_signal(r)
        res_sig = r.get("restriction_signal") or evaluate_decision_restriction_signal(r)
        cls = (r.get("decision_classification") or "").lower()
        if _is_official_approval(r, app_sig):
            has_official_app = True
        elif app_sig.get("is_inferred_approved"):
            has_inferred_app = True
        if res_sig.get("is_restricted"):
            if res_sig.get("category") == "banned_sale":
                has_ban = True
            elif res_sig.get("category") in ("restricted_use", "schedule_control", "adr_safety"):
                has_restricted = True
        if "not recommended" in cls:
            has_rec_neg = True
        elif any(k in cls for k in ("approval recommended", "permission recommended", "clinical trial recommended", "indication expansion")):
            has_rec_pos = True
        elif any(k in cls for k in ("deferred", "additional data", "revised protocol", "further review")):
            has_deferred = True

    parts: list[str] = []
    if has_ban:
        parts.append("Prohibition Documented")
    if has_official_app:
        parts.append("Approval Documented")
    elif has_inferred_app:
        parts.append("Post-Approval / Clinical Signal")
    if has_restricted:
        parts.append("Restricted")
    if has_rec_pos and not has_official_app:
        parts.append("Approval Recommended")
    if has_rec_neg:
        parts.append("Not Recommended (Proposal)")
    if has_deferred and not parts:
        parts.append("Deferred / Data Requested")
    if not parts:
        parts.append("Committee Record Only (Unverified)")
    return " · ".join(parts)


def aggregate_drug_regulatory_status(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute scope-aware multi-dimensional regulatory status across all records of a canonical drug."""
    official_human_approvals: list[dict[str, Any]] = []
    official_vet_approvals: list[dict[str, Any]] = []
    official_unspec_approvals: list[dict[str, Any]] = []
    inferred_approvals: list[dict[str, Any]] = []

    committee_pos_recs: list[dict[str, Any]] = []
    manufacturer_rejections: list[dict[str, Any]] = []
    official_prohibitions: list[dict[str, Any]] = []
    prohibition_recs: list[dict[str, Any]] = []
    regulatory_restrictions: list[dict[str, Any]] = []
    withdrawals: list[dict[str, Any]] = []
    deferred_records: list[dict[str, Any]] = []
    data_requested_records: list[dict[str, Any]] = []
    committee_all: list[dict[str, Any]] = []

    earliest_date: str | None = None
    latest_date: str | None = None
    latest_committee_rec: dict[str, Any] | None = None

    for r in records:
        mdate = (r.get("meeting_date") or "").strip() or None
        if mdate and len(mdate) >= 4:
            if earliest_date is None or mdate < earliest_date:
                earliest_date = mdate
            if latest_date is None or mdate > latest_date:
                latest_date = mdate

        app_sig = r.get("approval_signal") or evaluate_decision_approval_signal(r)
        res_sig = r.get("restriction_signal") or evaluate_decision_restriction_signal(r)
        cls = (r.get("decision_classification") or "").strip()
        cls_low = cls.lower()
        comm_low = (r.get("committee_name") or "").lower()
        iu = (r.get("intended_use_category") or "UNSPECIFIED").upper()
        full_txt = f"{r.get('exact_recommendation') or ''} {r.get('proposal_description') or ''}"

        is_off_app = _is_official_approval(r, app_sig)
        is_off_ban = bool(res_sig.get("is_restricted") and res_sig.get("category") == "banned_sale")
        is_off_res = bool(
            res_sig.get("is_restricted")
            and res_sig.get("category") in ("restricted_use", "schedule_control", "adr_safety")
        )
        is_committee_row = not (
            "approved new drugs" in comm_low
            or "banned drugs" in comm_low
            or "regulatory restrictions" in comm_low
        )

        if is_committee_row:
            committee_all.append(r)
            if latest_committee_rec is None or (mdate or "") > (latest_committee_rec.get("meeting_date") or ""):
                latest_committee_rec = r

        if is_off_app:
            if iu == "VETERINARY":
                official_vet_approvals.append(r)
            elif iu in ("HUMAN", "HUMAN_AND_VETERINARY"):
                official_human_approvals.append(r)
                if iu == "HUMAN_AND_VETERINARY":
                    official_vet_approvals.append(r)
            else:
                official_unspec_approvals.append(r)
        elif app_sig.get("is_inferred_approved"):
            inferred_approvals.append(r)

        if is_off_ban:
            official_prohibitions.append(r)
        elif cls_low == "prohibition recommended" or res_sig.get("category") == "committee_prohibition":
            prohibition_recs.append(r)

        if is_off_res:
            regulatory_restrictions.append(r)

        if cls_low in ("not recommended", "clinical trial not recommended"):
            manufacturer_rejections.append(r)
        elif is_committee_row and cls_low in (
            "approval recommended",
            "permission recommended",
            "clinical trial recommended",
            "indication expansion recommended",
        ):
            committee_pos_recs.append(r)

        if cls_low == "deferred":
            deferred_records.append(r)
        if cls_low in ("additional data requested", "revised protocol requested", "further review required", "under deliberation"):
            data_requested_records.append(r)

        if _WITHDRAWAL_RE.search(full_txt):
            withdrawals.append(r)

    total_official_approvals = len(
        {
            r.get("id") or r.get("stable_uid")
            for r in (official_human_approvals + official_vet_approvals + official_unspec_approvals)
        }
    )
    has_official_approval = total_official_approvals > 0
    has_official_prohibition = len(official_prohibitions) > 0
    has_restriction = len(regulatory_restrictions) > 0
    has_committee_approval_rec = len(committee_pos_recs) > 0 or len(inferred_approvals) > 0
    has_rejection = len(manufacturer_rejections) > 0
    has_prohibition_rec = len(prohibition_recs) > 0
    has_withdrawal = len(withdrawals) > 0
    has_deferred = len(deferred_records) > 0
    has_data_req = len(data_requested_records) > 0
    unverified_final = not (has_official_approval or has_official_prohibition or has_restriction)

    # Multi-badge coexistence (exact Section 6 controlled badge labels)
    badges: list[dict[str, str]] = []

    def add_badge(label: str, tone: str, scope_note: str = "") -> None:
        if not any(b["label"] == label for b in badges):
            badges.append({"label": label, "tone": tone, "scope_note": scope_note})

    if has_official_approval:
        add_badge("Approval Documented", "positive", f"{total_official_approvals} official CDSCO approval record(s)")
    if has_committee_approval_rec:
        add_badge("Approval Recommended", "positive", f"{len(committee_pos_recs) + len(inferred_approvals)} committee/clinical signal(s)")
    if has_official_prohibition:
        ban_scopes = sorted({(r.get("intended_use_category") or "UNSPECIFIED") for r in official_prohibitions})
        scope_str = "Veterinary/Animal use only" if ban_scopes == ["VETERINARY"] else "Section 26A Gazette Prohibition"
        add_badge("Prohibition Documented", "negative", scope_str)
    if has_prohibition_rec:
        add_badge("Prohibition Recommended", "negative", f"{len(prohibition_recs)} committee prohibition rec(s)")
    if has_restriction:
        add_badge("Restricted", "warn", f"{len(regulatory_restrictions)} restriction/schedule/safety order(s)")
    if has_rejection:
        add_badge("Not Recommended", "negative", f"{len(manufacturer_rejections)} specific proposal rejection(s)")
    if has_withdrawal:
        add_badge("Withdrawn", "negative", f"{len(withdrawals)} withdrawal/suspension mention(s)")
    if has_deferred:
        add_badge("Deferred", "warn", f"{len(deferred_records)} deferred record(s)")
    if has_data_req:
        add_badge("Additional Data Requested", "warn", f"{len(data_requested_records)} data/protocol/review request(s)")
    if unverified_final and records:
        add_badge("Final Status Unverified", "neutral", "Committee recommendations only; no final CDSCO order indexed")

    # Mixed Regulatory History when positive & negative dimensions coexist
    has_positive = has_official_approval or has_committee_approval_rec
    has_negative = has_official_prohibition or has_prohibition_rec or has_rejection or has_restriction or has_withdrawal
    is_mixed = has_positive and has_negative
    if is_mixed:
        add_badge("Mixed Regulatory History", "warn", "Contains both positive and negative/restricted scope-specific records")

    # Build legally accurate, scope-aware regulatory narrative
    note_parts: list[str] = []
    if has_official_approval:
        note_parts.append(f"Official CDSCO approval is documented ({total_official_approvals} record(s)).")
    if has_official_prohibition:
        ban_scopes = sorted({(r.get("intended_use_category") or "UNSPECIFIED") for r in official_prohibitions})
        if ban_scopes == ["VETERINARY"]:
            note_parts.append(
                f"Official Section 26A prohibition is documented specifically for VETERINARY/ANIMAL use ({len(official_prohibitions)} record(s)); this does not automatically apply to human formulations."
            )
        else:
            note_parts.append(
                f"Official Section 26A prohibition is documented ({len(official_prohibitions)} record(s))."
            )
    if has_restriction:
        note_parts.append(f"Regulatory restriction / schedule control / ADR safety alert is documented ({len(regulatory_restrictions)} record(s)).")
    if has_rejection:
        rej_mfrs = sorted({r.get("manufacturer_name") for r in manufacturer_rejections if r.get("manufacturer_name")})
        mfr_str = f" ({', '.join(rej_mfrs[:3])})" if rej_mfrs else ""
        if has_official_approval:
            note_parts.append(
                f"Separate committee rejection(s) recorded for specific applicant proposal(s){mfr_str} ({len(manufacturer_rejections)} record(s)); applicant-specific committee rejections do not invalidate unrelated prior official CDSCO approvals."
            )
        else:
            note_parts.append(
                f"Committee issued Not Recommended for {len(manufacturer_rejections)} specific proposal(s){mfr_str}."
            )
    if unverified_final and records:
        note_parts.append("Only advisory committee records are indexed; final CDSCO licensing status is not independently verified.")

    latest_comm_summary = None
    if latest_committee_rec:
        lc_comm = latest_committee_rec.get("committee_code") or latest_committee_rec.get("committee_name") or "Committee"
        lc_date = latest_committee_rec.get("meeting_date") or "Date unclear"
        lc_cls = latest_committee_rec.get("decision_classification") or "Recorded"
        lc_mfr = latest_committee_rec.get("manufacturer_name")
        latest_comm_summary = f"{lc_comm} ({lc_date}): {lc_cls}" + (f" — {lc_mfr}" if lc_mfr else "")

    human_status = _summarize_intended_use_scope(records, "HUMAN")
    veterinary_status = _summarize_intended_use_scope(records, "VETERINARY")

    return {
        "badges": badges,
        "badge_labels": [b["label"] for b in badges],
        "is_mixed_history": is_mixed,
        "human_status": human_status,
        "veterinary_status": veterinary_status,
        "regulatory_summary_note": " ".join(note_parts) or "Regulatory records indexed.",
        "latest_committee_recommendation": latest_comm_summary,
        "earliest_event_date": earliest_date,
        "latest_event_date": latest_date,
        "dimensions": {
            "official_human_approval": {
                "present": len(official_human_approvals) > 0,
                "count": len(official_human_approvals),
            },
            "official_veterinary_approval": {
                "present": len(official_vet_approvals) > 0,
                "count": len(official_vet_approvals),
            },
            "official_unspecified_approval": {
                "present": len(official_unspec_approvals) > 0,
                "count": len(official_unspec_approvals),
            },
            "inferred_approval_signals": {
                "present": len(inferred_approvals) > 0,
                "count": len(inferred_approvals),
            },
            "committee_recommendations": {
                "present": len(committee_all) > 0,
                "total": len(committee_all),
                "positive_count": len(committee_pos_recs),
            },
            "manufacturer_specific_rejections": {
                "present": has_rejection,
                "count": len(manufacturer_rejections),
                "manufacturers": sorted(
                    {r.get("manufacturer_name") for r in manufacturer_rejections if r.get("manufacturer_name")}
                ),
            },
            "official_prohibitions_bans": {
                "present": has_official_prohibition,
                "count": len(official_prohibitions),
            },
            "prohibition_recommendations": {
                "present": has_prohibition_rec,
                "count": len(prohibition_recs),
            },
            "regulatory_restrictions": {
                "present": has_restriction,
                "count": len(regulatory_restrictions),
            },
            "withdrawals_suspensions": {
                "present": has_withdrawal,
                "count": len(withdrawals),
            },
            "pending_deferred_data_requested": {
                "present": has_deferred or has_data_req,
                "deferred_count": len(deferred_records),
                "data_requested_count": len(data_requested_records),
            },
            "unverified_final_status": unverified_final,
        },
        "counts": {
            "total_records": len(records),
            "official_approvals": total_official_approvals,
            "inferred_approvals": len(inferred_approvals),
            "committee_recommendations": len(committee_all),
            "rejections": len(manufacturer_rejections),
            "prohibitions": len(official_prohibitions),
            "restrictions": len(regulatory_restrictions),
            "withdrawals": len(withdrawals),
            "deferred_or_data_requested": len(deferred_records) + len(data_requested_records),
        },
    }
