"""Drug Monograph & Consolidated Drug Card Service + Multi-Format Monograph Exports.

Provides:
1. Consolidated Unique Drug Cards for Search & A-Z views (1 unique drug/FDC = 1 card).
2. Complete Dedicated Regulatory Drug Monograph assembly (/api/drugs/{drug_id}) covering
   all 9 sections (Identity, Regulatory Overview, Approved Formulations & Indications,
   Committee Recommendations, Bans & Restrictions, Manufacturers, Timeline, Deduplicated
   Source Documents, Related FDCs).
3. Dedicated Drug Monograph Exports:
   - 9-sheet Excel workbook (.xlsx)
   - UTF-8 CSV (.csv)
   - Clean Printable HTML (.html)
"""

from __future__ import annotations

import csv
import html
import io
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from backend.drug_intelligence.canonicalizer import extract_formulation_details, parse_pharmaceutical_entity
from backend.drug_intelligence.status_aggregator import aggregate_drug_regulatory_status
from backend.search.approval_intelligence import evaluate_decision_approval_signal
from backend.search.restriction_intelligence import evaluate_decision_restriction_signal


def _safe_json_list(val: str | None) -> list[Any]:
    if not val:
        return []
    try:
        parsed = json.loads(val)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _enrich_decision_row(row_dict: dict[str, Any]) -> dict[str, Any]:
    """Attach approval_signal, restriction_signal, and formulation details to a decision dict."""
    r = dict(row_dict)
    r["approval_signal"] = evaluate_decision_approval_signal(r)
    r["restriction_signal"] = evaluate_decision_restriction_signal(r)
    form = extract_formulation_details(r)
    for k, v in form.items():
        if not r.get(k) and v:
            r[k] = v
    r["intended_use_category"] = (r.get("intended_use_category") or "UNSPECIFIED").upper()
    return r


def _intended_use_matches(cat: str | None, filter_val: str | None) -> bool:
    """Filter helper supporting All | HUMAN | VETERINARY | HUMAN_AND_VETERINARY | UNSPECIFIED."""
    if not filter_val or filter_val.lower() in ("all", "any", ""):
        return True
    fv = filter_val.strip().upper()
    c = (cat or "UNSPECIFIED").strip().upper()
    if fv == "HUMAN":
        return c in ("HUMAN", "HUMAN_AND_VETERINARY")
    if fv == "VETERINARY":
        return c in ("VETERINARY", "HUMAN_AND_VETERINARY")
    return c == fv


def resolve_drug_row(conn: sqlite3.Connection, drug_identifier: str | int) -> dict[str, Any] | None:
    """Look up a canonical drug row by integer id, stable_uid (CDSCO-DRUG-...), or v3 drug_id_redirects."""
    sval = str(drug_identifier).strip()
    if not sval:
        return None
    row = None
    if sval.isdigit():
        row = conn.execute("SELECT * FROM drugs WHERE id = ?", (int(sval),)).fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM drugs WHERE UPPER(stable_uid) = UPPER(?)", (sval,)).fetchone()
        # If matched a legacy/retired stable_uid with 0 active records, follow redirect if present
        if row is not None and int(row["total_records"] or 0) == 0:
            redir = conn.execute(
                "SELECT target_drug_id FROM drug_id_redirects WHERE UPPER(old_stable_uid) = UPPER(?)",
                (sval,),
            ).fetchone()
            if redir:
                target = conn.execute("SELECT * FROM drugs WHERE id = ?", (int(redir["target_drug_id"]),)).fetchone()
                if target:
                    row = target
    if row is None:
        redir = conn.execute(
            "SELECT target_drug_id FROM drug_id_redirects WHERE UPPER(old_stable_uid) = UPPER(?)",
            (sval,),
        ).fetchone()
        if redir:
            row = conn.execute("SELECT * FROM drugs WHERE id = ?", (int(redir["target_drug_id"]),)).fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM drugs WHERE LOWER(normalized_key) = LOWER(?)", (sval,)).fetchone()
    return dict(row) if row else None


def _fetch_decisions_for_drug(conn: sqlite3.Connection, drug_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT d.*,
               doc.title AS document_title,
               doc.source_url AS document_source_url,
               doc.local_pdf_path AS document_local_pdf_path,
               doc.meeting_date AS document_meeting_date,
               doc.intended_use_summary AS document_intended_use_summary,
               c.code AS committee_code,
               m.canonical_name AS manufacturer_canonical
        FROM decisions d
        LEFT JOIN documents doc ON doc.id = d.document_id
        LEFT JOIN committees c ON c.id = d.committee_id
        LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
        WHERE (d.canonical_drug_id = ?
           OR (d.canonical_drug_id IS NULL AND d.drug_id = ?))
          AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
        ORDER BY CASE WHEN d.meeting_date IS NULL OR d.meeting_date = '' THEN 1 ELSE 0 END,
                 d.meeting_date DESC, d.id DESC
        """,
        (drug_id, drug_id),
    ).fetchall()
    out: list[dict[str, Any]] = []
    dec_ids = [int(r["id"]) for r in rows]
    refs_map: dict[int, list[dict[str, Any]]] = {}
    if dec_ids:
        ph = ",".join("?" for _ in dec_ids)
        for rf in conn.execute(
            f"""
            SELECT decision_id, referenced_committee, referenced_meeting_number,
                   referenced_meeting_date, referenced_agenda, reference_excerpt
            FROM decision_references
            WHERE decision_id IN ({ph})
            """,
            dec_ids,
        ).fetchall():
            refs_map.setdefault(int(rf["decision_id"]), []).append(dict(rf))
    for r in rows:
        d = _enrich_decision_row(dict(r))
        d["historical_references"] = refs_map.get(int(d["id"]), [])
        out.append(d)
    return out


def _compute_intended_use_breakdown(decisions: list[dict[str, Any]]) -> tuple[dict[str, int], str]:
    counts = {
        "HUMAN": 0,
        "VETERINARY": 0,
        "HUMAN_AND_VETERINARY": 0,
        "UNSPECIFIED": 0,
        "NOT_APPLICABLE": 0,
    }
    for d in decisions:
        cat = (d.get("intended_use_category") or "UNSPECIFIED").upper()
        counts[cat] = counts.get(cat, 0) + 1

    has_h = counts["HUMAN"] > 0 or counts["HUMAN_AND_VETERINARY"] > 0
    has_v = counts["VETERINARY"] > 0 or counts["HUMAN_AND_VETERINARY"] > 0
    if has_h and has_v:
        summary = "HUMAN_AND_VETERINARY"
    elif has_v:
        summary = "VETERINARY"
    elif has_h:
        summary = "HUMAN"
    elif counts["NOT_APPLICABLE"] > 0 and counts["UNSPECIFIED"] == 0:
        summary = "NOT_APPLICABLE"
    else:
        summary = "UNSPECIFIED"
    return counts, summary


def build_drug_card(
    drug_row: dict[str, Any],
    decisions: list[dict[str, Any]],
    match_type: str = "exact",
    match_label: str = "Exact Match",
) -> dict[str, Any]:
    """Assemble a compact, scannable Unique Drug Card (Section 4)."""
    status = aggregate_drug_regulatory_status(decisions)
    iu_counts, iu_summary = _compute_intended_use_breakdown(decisions)
    mfrs = sorted(
        {
            (d.get("manufacturer_canonical") or d.get("manufacturer_name") or "").strip()
            for d in decisions
            if (d.get("manufacturer_canonical") or d.get("manufacturer_name") or "").strip()
        }
    )
    ing_count = int(drug_row.get("ingredient_count") or 1)
    is_fdc = bool(drug_row.get("is_fdc")) or ing_count >= 2
    comp_sig = (drug_row.get("composition_signature") or "").strip()
    ingredients = [p.strip() for p in (drug_row.get("canonical_name") or "").split("+") if p.strip()]

    return {
        "drug_id": int(drug_row["id"]),
        "stable_uid": drug_row.get("stable_uid") or f"CDSCO-DRUG-{int(drug_row['id']):06d}",
        "canonical_name": drug_row.get("canonical_name") or "Unnamed Drug",
        "composition_signature": comp_sig,
        "is_fdc": is_fdc,
        "drug_type": "FDC" if is_fdc else "Single Ingredient",
        "ingredient_count": ing_count,
        "ingredients": ingredients,
        "match_type": match_type,
        "match_label": match_label,
        "status_badges": status["badges"],
        "badge_labels": status["badge_labels"],
        "is_mixed_history": status["is_mixed_history"],
        "human_status": status["human_status"],
        "veterinary_status": status["veterinary_status"],
        "intended_use_summary": iu_summary,
        "intended_use_counts": iu_counts,
        "regulatory_summary_note": status["regulatory_summary_note"],
        "total_records": status["counts"]["total_records"],
        "official_approval_count": status["counts"]["official_approvals"],
        "inferred_approval_count": status["counts"]["inferred_approvals"],
        "committee_recommendation_count": status["counts"]["committee_recommendations"],
        "rejection_count": status["counts"]["rejections"],
        "prohibition_count": status["counts"]["prohibitions"],
        "restriction_count": status["counts"]["restrictions"],
        "manufacturer_count": len(mfrs),
        "manufacturers_preview": mfrs[:5],
        "earliest_event_date": status["earliest_event_date"],
        "latest_event_date": status["latest_event_date"],
        "latest_committee_recommendation": status["latest_committee_recommendation"],
        "salt_forms": _safe_json_list(drug_row.get("salt_forms_json")),
        "monograph_url": f"/drugs/{drug_row.get('stable_uid') or drug_row['id']}",
    }


def _find_related_fdcs(conn: sqlite3.Connection, drug_row: dict[str, Any]) -> list[dict[str, Any]]:
    """Section 5I:
    - Single Ingredient -> ALL canonical FDCs containing this ingredient.
    - FDC -> ONLY canonical LARGER supersets containing ALL ingredients of this FDC.
    """
    comp_sig = (drug_row.get("composition_signature") or "").strip().lower()
    if not comp_sig:
        return []
    curr_tokens = {t.strip() for t in comp_sig.split("+") if t.strip()}
    if not curr_tokens:
        return []
    curr_id = int(drug_row["id"])
    curr_count = len(curr_tokens)

    # Pre-filter candidates using LIKE on the first token for speed
    first_tok = sorted(curr_tokens)[0]
    candidates = conn.execute(
        """
        SELECT id, stable_uid, canonical_name, composition_signature, is_fdc, ingredient_count,
               status_badges_json, total_records, official_approval_count, prohibition_count,
               restriction_count, intended_use_summary, human_status, veterinary_status,
               earliest_event_date, latest_event_date
        FROM drugs
        WHERE id != ?
          AND COALESCE(ingredient_count, 1) > ?
          AND COALESCE(total_records, 0) > 0
          AND LOWER(COALESCE(composition_signature, '')) LIKE '%' || ? || '%'
        ORDER BY ingredient_count ASC, total_records DESC, canonical_name ASC
        LIMIT 250
        """,
        (curr_id, curr_count, first_tok),
    ).fetchall()

    related: list[dict[str, Any]] = []
    for c in candidates:
        c_sig = (c["composition_signature"] or "").strip().lower()
        c_tokens = {t.strip() for t in c_sig.split("+") if t.strip()}
        if curr_tokens.issubset(c_tokens) and len(c_tokens) > len(curr_tokens):
            extra_tokens = sorted(c_tokens - curr_tokens)
            related.append(
                {
                    "drug_id": int(c["id"]),
                    "stable_uid": c["stable_uid"] or f"CDSCO-DRUG-{int(c['id']):06d}",
                    "canonical_name": c["canonical_name"],
                    "ingredient_count": int(c["ingredient_count"] or len(c_tokens)),
                    "additional_ingredient_count": len(extra_tokens),
                    "total_records": int(c["total_records"] or 0),
                    "official_approval_count": int(c["official_approval_count"] or 0),
                    "prohibition_count": int(c["prohibition_count"] or 0),
                    "restriction_count": int(c["restriction_count"] or 0),
                    "status_badges": _safe_json_list(c["status_badges_json"]),
                    "intended_use_summary": c["intended_use_summary"] or "UNSPECIFIED",
                    "human_status": c["human_status"] or "No records",
                    "veterinary_status": c["veterinary_status"] or "No records",
                    "earliest_event_date": c["earliest_event_date"],
                    "latest_event_date": c["latest_event_date"],
                    "monograph_url": f"/drugs/{c['stable_uid'] or c['id']}",
                }
            )
    return related


def get_drug_monograph(
    conn: sqlite3.Connection,
    drug_identifier: str | int,
    intended_use: str | None = None,
    manufacturer: str | None = None,
    timeline_sort: str = "newest",
) -> dict[str, Any] | None:
    """Assemble the full 9-section Regulatory Drug Monograph for /api/drugs/{drug_id}."""
    drug_row = resolve_drug_row(conn, drug_identifier)
    if not drug_row:
        return None

    drug_id = int(drug_row["id"])
    all_decisions = _fetch_decisions_for_drug(conn, drug_id)

    # Full-drug intended-use counts (unfiltered, so filter pills always show accurate totals)
    all_iu_counts, all_iu_summary = _compute_intended_use_breakdown(all_decisions)

    # Apply optional monograph filters (intended_use & manufacturer)
    filtered = all_decisions
    if intended_use and intended_use.lower() not in ("all", "any", ""):
        filtered = [d for d in filtered if _intended_use_matches(d.get("intended_use_category"), intended_use)]
    if manufacturer and manufacturer.strip():
        m_low = manufacturer.strip().lower()
        filtered = [
            d for d in filtered
            if m_low in (d.get("manufacturer_canonical") or "").lower()
            or m_low in (d.get("manufacturer_name") or "").lower()
        ]

    status = aggregate_drug_regulatory_status(filtered)
    all_status = aggregate_drug_regulatory_status(all_decisions)

    # Collect aliases, salt forms, published names
    aliases = [
        dict(r)
        for r in conn.execute(
            "SELECT alias_name, alias_type, source_evidence FROM drug_aliases WHERE drug_id = ? ORDER BY alias_name",
            (drug_id,),
        ).fetchall()
    ]
    published_names = sorted(
        {
            (d.get("drug_name") or "").strip()
            for d in all_decisions
            if (d.get("drug_name") or "").strip()
        }
    )
    salt_forms = _safe_json_list(drug_row.get("salt_forms_json"))
    synonyms = _safe_json_list(drug_row.get("synonyms_json"))
    for a in aliases:
        if a["alias_type"] == "salt_form" and a["alias_name"] not in salt_forms:
            salt_forms.append(a["alias_name"])
        elif a["alias_type"] in ("synonym", "brand", "spelling") and a["alias_name"] not in synonyms:
            synonyms.append(a["alias_name"])
    # Also harvest salt forms observed directly in published source name variants (e.g. Tartrate, Hemitartrate)
    seen_salts = {s.lower() for s in salt_forms}
    for pname in published_names:
        parsed_ent = parse_pharmaceutical_entity(pname)
        for sf in parsed_ent.get("salt_forms") or []:
            if sf.lower() not in seen_salts:
                salt_forms.append(sf)
                seen_salts.add(sf.lower())

    # Section C: Approved Formulations & Indications
    approved_formulations: list[dict[str, Any]] = []
    # Section D: Committee Recommendations
    committee_decisions: list[dict[str, Any]] = []
    # Section E: Bans, Prohibitions & Restrictions
    bans_restrictions: list[dict[str, Any]] = []

    for d in filtered:
        app_sig = d.get("approval_signal") or {}
        res_sig = d.get("restriction_signal") or {}
        comm_low = (d.get("committee_name") or "").lower()
        ver_low = (d.get("verified_regulatory_status") or "").lower()

        is_off_app = bool(app_sig.get("is_official_approved")) or "officially approved" in ver_low or "approved new drugs" in comm_low
        if is_off_app or app_sig.get("is_inferred_approved"):
            approved_formulations.append(
                {
                    "decision_id": d["id"],
                    "stable_uid": d["stable_uid"],
                    "drug_name": d.get("drug_name"),
                    "approval_basis": app_sig.get("approval_basis") or ("Official CDSCO Approved List" if is_off_app else "Clinical Signal"),
                    "is_official_approved": is_off_app,
                    "approval_type": d.get("approval_type") or ("Official CDSCO Approval" if is_off_app else "Post-Approval / Clinical Signal"),
                    "strength": d.get("strength"),
                    "ingredient_ratio": d.get("ingredient_ratio"),
                    "dosage_form": d.get("dosage_form"),
                    "route": d.get("route"),
                    "release_characteristics": d.get("release_characteristics"),
                    "indication": d.get("indication"),
                    "intended_use_category": d.get("intended_use_category"),
                    "target_species": d.get("target_species"),
                    "intended_use_evidence": d.get("intended_use_evidence"),
                    "meeting_date": d.get("meeting_date"),
                    "manufacturer_name": d.get("manufacturer_canonical") or d.get("manufacturer_name"),
                    "committee_name": d.get("committee_name"),
                    "committee_code": d.get("committee_code"),
                    "subdivision_name": d.get("subdivision_name"),
                    "exact_recommendation": d.get("exact_recommendation"),
                    "verified_regulatory_status": d.get("verified_regulatory_status"),
                    "document_id": d.get("document_id"),
                    "document_title": d.get("document_title"),
                    "original_pdf_url": d.get("original_pdf_url") or d.get("document_source_url"),
                    "source_page_number": d.get("source_page_number"),
                }
            )

        if res_sig.get("is_restricted") or "prohibition" in (d.get("decision_classification") or "").lower():
            bans_restrictions.append(
                {
                    "decision_id": d["id"],
                    "stable_uid": d["stable_uid"],
                    "drug_name": d.get("drug_name"),
                    "category": res_sig.get("category") or "prohibition",
                    "basis": res_sig.get("basis") or d.get("decision_classification"),
                    "gazette_number": res_sig.get("gazette_number"),
                    "is_banned_for_sale": bool(res_sig.get("is_banned_for_sale")),
                    "is_stayed_or_quashed": bool(res_sig.get("is_stayed_or_quashed")),
                    "intended_use_category": d.get("intended_use_category"),
                    "target_species": d.get("target_species"),
                    "intended_use_evidence": d.get("intended_use_evidence"),
                    "meeting_date": d.get("meeting_date"),
                    "committee_name": d.get("committee_name"),
                    "committee_code": d.get("committee_code"),
                    "decision_classification": d.get("decision_classification"),
                    "verified_regulatory_status": d.get("verified_regulatory_status"),
                    "exact_recommendation": d.get("exact_recommendation"),
                    "recommendation_summary": d.get("recommendation_summary"),
                    "document_id": d.get("document_id"),
                    "document_title": d.get("document_title"),
                    "original_pdf_url": d.get("original_pdf_url") or d.get("document_source_url"),
                    "source_page_number": d.get("source_page_number"),
                }
            )

        is_committee_row = not (
            "approved new drugs" in comm_low
            or "banned drugs" in comm_low
            or "regulatory restrictions" in comm_low
        )
        if is_committee_row:
            committee_decisions.append(
                {
                    "decision_id": d["id"],
                    "stable_uid": d["stable_uid"],
                    "drug_name": d.get("drug_name"),
                    "committee_name": d.get("committee_name"),
                    "committee_code": d.get("committee_code"),
                    "subdivision_name": d.get("subdivision_name"),
                    "meeting_date": d.get("meeting_date"),
                    "meeting_number": d.get("meeting_number"),
                    "agenda_number": d.get("agenda_number"),
                    "manufacturer_name": d.get("manufacturer_canonical") or d.get("manufacturer_name"),
                    "strength": d.get("strength"),
                    "dosage_form": d.get("dosage_form"),
                    "route": d.get("route"),
                    "indication": d.get("indication"),
                    "intended_use_category": d.get("intended_use_category"),
                    "target_species": d.get("target_species"),
                    "intended_use_evidence": d.get("intended_use_evidence"),
                    "intended_use_confidence": d.get("intended_use_confidence"),
                    "decision_classification": d.get("decision_classification"),
                    "verified_regulatory_status": d.get("verified_regulatory_status"),
                    "proposal_description": d.get("proposal_description"),
                    "recommendation_summary": d.get("recommendation_summary"),
                    "exact_recommendation": d.get("exact_recommendation"),
                    "historical_references": d.get("historical_references") or [],
                    "document_id": d.get("document_id"),
                    "document_title": d.get("document_title"),
                    "original_pdf_url": d.get("original_pdf_url") or d.get("document_source_url"),
                    "source_page_number": d.get("source_page_number"),
                }
            )

    # Section F: Manufacturers & Applicants (computed from all_decisions matching intended_use, so click-to-filter stays populated)
    mfr_source = (
        [d for d in all_decisions if _intended_use_matches(d.get("intended_use_category"), intended_use)]
        if (intended_use and intended_use.lower() not in ("all", "any", ""))
        else all_decisions
    )
    mfr_map: dict[str, dict[str, Any]] = {}
    for d in mfr_source:
        mname = (d.get("manufacturer_canonical") or d.get("manufacturer_name") or "").strip()
        if not mname:
            continue
        mkey = mname.lower()
        if mkey not in mfr_map:
            mfr_map[mkey] = {
                "manufacturer_name": mname,
                "manufacturer_id": d.get("manufacturer_id"),
                "submission_count": 0,
                "earliest_date": None,
                "latest_date": None,
                "outcomes": {},
                "formulations": set(),
                "intended_uses": set(),
                "committees": set(),
            }
        entry = mfr_map[mkey]
        entry["submission_count"] += 1
        md = d.get("meeting_date")
        if md:
            if not entry["earliest_date"] or md < entry["earliest_date"]:
                entry["earliest_date"] = md
            if not entry["latest_date"] or md > entry["latest_date"]:
                entry["latest_date"] = md
        cls = d.get("decision_classification") or "Recorded"
        entry["outcomes"][cls] = entry["outcomes"].get(cls, 0) + 1
        form_txt = " · ".join(p for p in [d.get("strength"), d.get("dosage_form"), d.get("route")] if p)
        if form_txt:
            entry["formulations"].add(form_txt)
        entry["intended_uses"].add(d.get("intended_use_category") or "UNSPECIFIED")
        if d.get("committee_code") or d.get("committee_name"):
            entry["committees"].add(d.get("committee_code") or d.get("committee_name"))

    manufacturers = sorted(
        [
            {
                "manufacturer_name": v["manufacturer_name"],
                "manufacturer_id": v["manufacturer_id"],
                "submission_count": v["submission_count"],
                "earliest_date": v["earliest_date"],
                "latest_date": v["latest_date"],
                "outcomes": v["outcomes"],
                "formulations": sorted(v["formulations"])[:8],
                "intended_uses": sorted(v["intended_uses"]),
                "committees": sorted(v["committees"]),
            }
            for v in mfr_map.values()
        ],
        key=lambda x: (-x["submission_count"], x["manufacturer_name"]),
    )

    # Section G: Chronological Regulatory Timeline (with historical meeting references)
    timeline_events: list[dict[str, Any]] = []
    for d in filtered:
        timeline_events.append(
            {
                "event_type": "decision",
                "decision_id": d["id"],
                "stable_uid": d["stable_uid"],
                "meeting_date": d.get("meeting_date") or "",
                "committee_name": d.get("committee_name"),
                "committee_code": d.get("committee_code"),
                "subdivision_name": d.get("subdivision_name"),
                "meeting_number": d.get("meeting_number"),
                "agenda_number": d.get("agenda_number"),
                "drug_name": d.get("drug_name"),
                "manufacturer_name": d.get("manufacturer_canonical") or d.get("manufacturer_name"),
                "strength": d.get("strength"),
                "dosage_form": d.get("dosage_form"),
                "intended_use_category": d.get("intended_use_category"),
                "target_species": d.get("target_species"),
                "decision_classification": d.get("decision_classification"),
                "verified_regulatory_status": d.get("verified_regulatory_status"),
                "approval_signal": d.get("approval_signal"),
                "restriction_signal": d.get("restriction_signal"),
                "recommendation_summary": d.get("recommendation_summary"),
                "exact_recommendation": d.get("exact_recommendation"),
                "document_id": d.get("document_id"),
                "document_title": d.get("document_title"),
                "original_pdf_url": d.get("original_pdf_url") or d.get("document_source_url"),
                "source_page_number": d.get("source_page_number"),
            }
        )
        for rf in d.get("historical_references") or []:
            timeline_events.append(
                {
                    "event_type": "historical_reference",
                    "decision_id": d["id"],
                    "stable_uid": d["stable_uid"],
                    "meeting_date": rf.get("referenced_meeting_date") or "",
                    "committee_name": rf.get("referenced_committee") or "Referenced Committee",
                    "committee_code": rf.get("referenced_committee") or "REF",
                    "subdivision_name": None,
                    "meeting_number": None,
                    "agenda_number": rf.get("referenced_agenda"),
                    "drug_name": d.get("drug_name"),
                    "manufacturer_name": d.get("manufacturer_canonical") or d.get("manufacturer_name"),
                    "intended_use_category": d.get("intended_use_category"),
                    "target_species": d.get("target_species"),
                    "decision_classification": "Referenced Historical Meeting",
                    "verified_regulatory_status": f"Referenced inside record {d['stable_uid']}",
                    "recommendation_summary": rf.get("reference_excerpt") or "",
                    "exact_recommendation": rf.get("reference_excerpt") or "",
                    "document_id": d.get("document_id"),
                    "document_title": d.get("document_title"),
                    "original_pdf_url": d.get("original_pdf_url") or d.get("document_source_url"),
                    "source_page_number": d.get("source_page_number"),
                }
            )

    reverse_sort = (timeline_sort or "newest").lower() != "oldest"
    timeline_events.sort(
        key=lambda e: (
            1 if (not e.get("meeting_date") and reverse_sort) else 0,
            e.get("meeting_date") or "",
            e.get("decision_id") or 0,
        ),
        reverse=reverse_sort,
    )
    if reverse_sort:
        # Put dated events newest-first, undated at bottom
        dated = [e for e in timeline_events if e.get("meeting_date")]
        undated = [e for e in timeline_events if not e.get("meeting_date")]
        dated.sort(key=lambda e: (e.get("meeting_date") or "", e.get("decision_id") or 0), reverse=True)
        timeline_events = dated + undated
    else:
        dated = [e for e in timeline_events if e.get("meeting_date")]
        undated = [e for e in timeline_events if not e.get("meeting_date")]
        dated.sort(key=lambda e: (e.get("meeting_date") or "", e.get("decision_id") or 0))
        timeline_events = dated + undated

    # Section H: Source Documents (Deduplicated unique PDFs with page numbers)
    docs_map: dict[int, dict[str, Any]] = {}
    for d in filtered:
        doc_id = d.get("document_id")
        if not doc_id:
            continue
        did = int(doc_id)
        if did not in docs_map:
            docs_map[did] = {
                "document_id": did,
                "title": d.get("document_title") or "CDSCO Source Document",
                "committee_name": d.get("committee_name"),
                "committee_code": d.get("committee_code"),
                "meeting_date": d.get("document_meeting_date") or d.get("meeting_date"),
                "source_url": d.get("document_source_url") or d.get("original_pdf_url"),
                "local_pdf_available": bool(d.get("document_local_pdf_path")),
                "local_pdf_url": f"/api/documents/{did}/pdf" if d.get("document_local_pdf_path") else None,
                "document_intended_use_summary": d.get("document_intended_use_summary") or "UNSPECIFIED",
                "record_count": 0,
                "pages": set(),
                "decision_ids": [],
            }
        entry = docs_map[did]
        entry["record_count"] += 1
        entry["decision_ids"].append(d["id"])
        if d.get("source_page_number"):
            entry["pages"].add(int(d["source_page_number"]))

    source_documents = sorted(
        [
            {
                **{k: v for k, v in doc.items() if k != "pages"},
                "pages": sorted(doc["pages"]),
            }
            for doc in docs_map.values()
        ],
        key=lambda x: (x.get("meeting_date") or "", x["document_id"]),
        reverse=True,
    )

    # Section I: Related FDCs
    related_fdcs = _find_related_fdcs(conn, drug_row)

    # V4 Formulation-scoped component roles aggregated across genuine decisions
    component_roles: list[dict[str, Any]] = []
    if all_decisions:
        dec_ids_all = [int(d["id"]) for d in all_decisions]
        ph = ",".join("?" for _ in dec_ids_all)
        try:
            comp_rows = conn.execute(
                f"""
                SELECT canonical_component_name, normalized_key, component_role,
                       role_confidence, MAX(role_review_required) AS review_required,
                       MAX(role_evidence) AS role_evidence, COUNT(DISTINCT decision_id) AS record_count
                FROM decision_components
                WHERE decision_id IN ({ph})
                GROUP BY normalized_key, component_role
                ORDER BY CASE WHEN component_role = 'ACTIVE_INGREDIENT' THEN 0 ELSE 1 END,
                         canonical_component_name ASC
                """,
                dec_ids_all,
            ).fetchall()
            component_roles = [
                {
                    "component_name": r["canonical_component_name"],
                    "normalized_key": r["normalized_key"],
                    "component_role": r["component_role"],
                    "role_confidence": r["role_confidence"],
                    "role_review_required": bool(r["review_required"]),
                    "role_evidence": r["role_evidence"],
                    "record_count": int(r["record_count"] or 0),
                }
                for r in comp_rows
            ]
        except Exception:
            component_roles = []

    ing_count = int(drug_row.get("ingredient_count") or 1)
    is_fdc = bool(drug_row.get("is_fdc")) or ing_count >= 2
    ingredients = [p.strip() for p in (drug_row.get("canonical_name") or "").split("+") if p.strip()]

    return {
        "identity": {
            "drug_id": drug_id,
            "stable_uid": drug_row.get("stable_uid") or f"CDSCO-DRUG-{drug_id:06d}",
            "canonical_name": drug_row.get("canonical_name") or "Unnamed Drug",
            "composition_signature": drug_row.get("composition_signature") or "",
            "active_composition_signature": drug_row.get("active_composition_signature") or drug_row.get("composition_signature") or "",
            "exact_chemical_signature": drug_row.get("exact_chemical_signature") or drug_row.get("composition_signature") or "",
            "published_formulation_signature": drug_row.get("published_formulation_signature") or drug_row.get("composition_signature") or "",
            "is_fdc": is_fdc,
            "drug_type": "FDC" if is_fdc else "Single Ingredient",
            "ingredient_count": ing_count,
            "ingredients": ingredients,
            "component_roles": component_roles,
            "has_unresolved_component_roles": any(c["role_review_required"] for c in component_roles) or bool(drug_row.get("has_unresolved_component_roles")),
            "synonyms": synonyms,
            "salt_forms": salt_forms,
            "published_names": published_names,
            "intended_use_summary": all_iu_summary,
            "intended_use_counts": all_iu_counts,
            "is_ambiguous_mapping": bool(drug_row.get("is_ambiguous_mapping")),
            "mapping_notes": drug_row.get("mapping_notes"),
            "monograph_url": f"/drugs/{drug_row.get('stable_uid') or drug_id}",
        },
        "filters_applied": {
            "intended_use": intended_use or "all",
            "manufacturer": manufacturer or "",
            "timeline_sort": "oldest" if not reverse_sort else "newest",
        },
        "overview": {
            **status,
            "all_records_total": len(all_decisions),
            "filtered_records_total": len(filtered),
            "unique_manufacturers_count": len(manufacturers),
            "unique_documents_count": len(source_documents),
            "related_fdcs_count": len(related_fdcs),
            "unfiltered_badges": all_status["badges"],
        },
        "approved_formulations": approved_formulations,
        "committee_decisions": committee_decisions,
        "bans_and_restrictions": bans_restrictions,
        "manufacturers": manufacturers,
        "timeline": timeline_events,
        "source_documents": source_documents,
        "related_fdcs": related_fdcs,
        "all_records": filtered,
    }


def _style_sheet(ws, headers: list[str], rows: list[list[Any]]) -> None:
    hdr_fill = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        ws.append([("" if v is None else v) for v in row])
    ws.freeze_panes = "A2"
    for col in ws.columns:
        col_letter = col[0].column_letter
        max_len = max((len(str(c.value or "")) for c in col[:200]), default=10)
        ws.column_dimensions[col_letter].width = min(56, max(14, max_len + 3))


def export_drug_monograph_xlsx(monograph: dict[str, Any]) -> bytes:
    """Build the 9-sheet Dedicated Regulatory Drug Monograph Excel Workbook (Section 11)."""
    wb = Workbook()
    ident = monograph["identity"]
    ov = monograph["overview"]
    all_recs = monograph.get("all_records") or []

    # 1. Regulatory Overview
    ws1 = wb.active
    ws1.title = "Regulatory Overview"
    overview_rows = [
        ["Drug ID", ident["stable_uid"]],
        ["Canonical Drug / FDC Name", ident["canonical_name"]],
        ["Type", ident["drug_type"]],
        ["Active Ingredients", ", ".join(ident["ingredients"])],
        ["Ingredient Count", ident["ingredient_count"]],
        ["Salt Forms Observed", ", ".join(ident["salt_forms"]) or "None documented"],
        ["Synonyms / Aliases", ", ".join(ident["synonyms"]) or "None documented"],
        ["Intended Use Summary", ident["intended_use_summary"]],
        ["Human Regulatory Status", ov["human_status"]],
        ["Veterinary Regulatory Status", ov["veterinary_status"]],
        ["Active Status Badges", " | ".join(ov["badge_labels"])],
        ["Scope-Aware Regulatory Summary", ov["regulatory_summary_note"]],
        ["Total Regulatory Records (Filtered / All)", f"{ov['filtered_records_total']} / {ov['all_records_total']}"],
        ["Official CDSCO Approvals", ov["counts"]["official_approvals"]],
        ["Committee Recommendations", ov["counts"]["committee_recommendations"]],
        ["Applicant-Specific Rejections (Not Recommended)", ov["counts"]["rejections"]],
        ["Official Prohibitions / Bans (Sec. 26A)", ov["counts"]["prohibitions"]],
        ["Regulatory Restrictions / Schedule / ADR", ov["counts"]["restrictions"]],
        ["Unique Manufacturers / Applicants", ov["unique_manufacturers_count"]],
        ["Deduplicated Source PDF Documents", ov["unique_documents_count"]],
        ["Earliest Regulatory Event", ov["earliest_event_date"] or "—"],
        ["Latest Regulatory Event", ov["latest_event_date"] or "—"],
        ["Latest Committee Recommendation", ov["latest_committee_recommendation"] or "—"],
        ["Generated At (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")],
    ]
    _style_sheet(ws1, ["Field", "Value"], overview_rows)

    # 2. Approved Formulations
    ws2 = wb.create_sheet("Approved Formulations")
    _style_sheet(
        ws2,
        [
            "Decision UID", "Published Name", "Approval Basis", "Approval Type",
            "Strength", "Ratio", "Dosage Form", "Route", "Release", "Indication",
            "Intended Use", "Target Species", "Approval / Meeting Date", "Manufacturer",
            "Source Document", "Page", "Source PDF URL",
        ],
        [
            [
                r["stable_uid"], r["drug_name"], r["approval_basis"], r["approval_type"],
                r["strength"], r["ingredient_ratio"], r["dosage_form"], r["route"],
                r["release_characteristics"], r["indication"], r["intended_use_category"],
                r["target_species"], r["meeting_date"], r["manufacturer_name"],
                r["document_title"], r["source_page_number"], r["original_pdf_url"],
            ]
            for r in monograph.get("approved_formulations") or []
        ],
    )

    # 3. Human Regulatory Records
    ws3 = wb.create_sheet("Human Regulatory Records")
    human_recs = [r for r in all_recs if (r.get("intended_use_category") or "") in ("HUMAN", "HUMAN_AND_VETERINARY")]
    _style_sheet(
        ws3,
        [
            "Decision UID", "Meeting Date", "Committee", "Subdivision", "Published Name",
            "Manufacturer", "Classification", "Intended Use", "Evidence", "Strength / Form",
            "Indication", "Exact Recommendation", "Verified Status", "Page", "Source PDF URL",
        ],
        [
            [
                r["stable_uid"], r.get("meeting_date"), r.get("committee_name"), r.get("subdivision_name"),
                r.get("drug_name"), r.get("manufacturer_canonical") or r.get("manufacturer_name"),
                r.get("decision_classification"), r.get("intended_use_category"), r.get("intended_use_evidence"),
                " · ".join(p for p in [r.get("strength"), r.get("dosage_form"), r.get("route")] if p),
                r.get("indication"), (r.get("exact_recommendation") or "")[:1500],
                r.get("verified_regulatory_status"), r.get("source_page_number"),
                r.get("original_pdf_url") or r.get("document_source_url"),
            ]
            for r in human_recs
        ],
    )

    # 4. Veterinary Regulatory Records
    ws4 = wb.create_sheet("Veterinary Regulatory Records")
    vet_recs = [r for r in all_recs if (r.get("intended_use_category") or "") in ("VETERINARY", "HUMAN_AND_VETERINARY")]
    _style_sheet(
        ws4,
        [
            "Decision UID", "Meeting Date", "Committee", "Subdivision", "Published Name",
            "Manufacturer", "Classification", "Intended Use", "Target Species", "Evidence",
            "Strength / Form", "Exact Recommendation", "Verified Status", "Page", "Source PDF URL",
        ],
        [
            [
                r["stable_uid"], r.get("meeting_date"), r.get("committee_name"), r.get("subdivision_name"),
                r.get("drug_name"), r.get("manufacturer_canonical") or r.get("manufacturer_name"),
                r.get("decision_classification"), r.get("intended_use_category"), r.get("target_species"),
                r.get("intended_use_evidence"),
                " · ".join(p for p in [r.get("strength"), r.get("dosage_form"), r.get("route")] if p),
                (r.get("exact_recommendation") or "")[:1500],
                r.get("verified_regulatory_status"), r.get("source_page_number"),
                r.get("original_pdf_url") or r.get("document_source_url"),
            ]
            for r in vet_recs
        ],
    )

    # 5. Committee Recommendations
    ws5 = wb.create_sheet("Committee Recommendations")
    _style_sheet(
        ws5,
        [
            "Decision UID", "Meeting Date", "Committee", "Subdivision", "Meeting No.", "Agenda No.",
            "Applicant / Manufacturer", "Published Name", "Intended Use", "Classification",
            "Summary", "Exact Recommendation", "Verified Status", "Page", "Source PDF URL",
        ],
        [
            [
                r["stable_uid"], r["meeting_date"], r["committee_name"], r["subdivision_name"],
                r["meeting_number"], r["agenda_number"], r["manufacturer_name"], r["drug_name"],
                r["intended_use_category"], r["decision_classification"], r["recommendation_summary"],
                (r["exact_recommendation"] or "")[:1500], r["verified_regulatory_status"],
                r["source_page_number"], r["original_pdf_url"],
            ]
            for r in monograph.get("committee_decisions") or []
        ],
    )

    # 6. Bans and Restrictions
    ws6 = wb.create_sheet("Bans and Restrictions")
    _style_sheet(
        ws6,
        [
            "Decision UID", "Date", "Category", "Basis", "Gazette / Order No.",
            "Intended Use", "Target Species", "Banned for Sale", "Stayed / Quashed",
            "Published Name", "Exact Wording", "Source Document", "Page", "Source PDF URL",
        ],
        [
            [
                r["stable_uid"], r["meeting_date"], r["category"], r["basis"], r["gazette_number"],
                r["intended_use_category"], r["target_species"],
                "Yes" if r["is_banned_for_sale"] else "No",
                "Yes" if r["is_stayed_or_quashed"] else "No",
                r["drug_name"], (r["exact_recommendation"] or "")[:1500],
                r["document_title"], r["source_page_number"], r["original_pdf_url"],
            ]
            for r in monograph.get("bans_and_restrictions") or []
        ],
    )

    # 7. Manufacturers
    ws7 = wb.create_sheet("Manufacturers")
    _style_sheet(
        ws7,
        ["Manufacturer / Applicant", "Submissions", "Earliest Date", "Latest Date", "Outcomes", "Formulations", "Intended Uses", "Committees"],
        [
            [
                m["manufacturer_name"], m["submission_count"], m["earliest_date"], m["latest_date"],
                "; ".join(f"{k}: {v}" for k, v in m["outcomes"].items()),
                "; ".join(m["formulations"]),
                ", ".join(m["intended_uses"]),
                ", ".join(m["committees"]),
            ]
            for m in monograph.get("manufacturers") or []
        ],
    )

    # 8. Regulatory Timeline
    ws8 = wb.create_sheet("Regulatory Timeline")
    _style_sheet(
        ws8,
        [
            "Date", "Event Type", "Committee", "Subdivision", "Manufacturer",
            "Intended Use", "Classification", "Published Name", "Summary", "Page", "Source PDF URL",
        ],
        [
            [
                e["meeting_date"], e["event_type"], e["committee_name"], e["subdivision_name"],
                e["manufacturer_name"], e["intended_use_category"], e["decision_classification"],
                e["drug_name"], (e["recommendation_summary"] or e["exact_recommendation"] or "")[:1000],
                e["source_page_number"], e["original_pdf_url"],
            ]
            for e in monograph.get("timeline") or []
        ],
    )

    # 9. Source Documents
    ws9 = wb.create_sheet("Source Documents")
    _style_sheet(
        ws9,
        ["Document ID", "Title", "Committee", "Meeting Date", "Doc Intended Use Summary", "Linked Records", "Pages", "CDSCO URL"],
        [
            [
                doc["document_id"], doc["title"], doc["committee_name"], doc["meeting_date"],
                doc["document_intended_use_summary"], doc["record_count"],
                ", ".join(str(p) for p in doc["pages"]), doc["source_url"],
            ]
            for doc in monograph.get("source_documents") or []
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_drug_monograph_csv(monograph: dict[str, Any]) -> bytes:
    """Export all consolidated regulatory records of a canonical drug as UTF-8 CSV."""
    ident = monograph["identity"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Drug ID", "Canonical Drug Name", "Drug Type", "Decision UID", "Meeting Date",
        "Committee", "Subdivision", "Manufacturer", "Published Name", "Strength",
        "Dosage Form", "Route", "Indication", "Intended Use", "Target Species",
        "Intended Use Evidence", "Classification", "Verified Status",
        "Exact Recommendation", "Source Document", "Page", "Source PDF URL",
    ])
    for r in monograph.get("all_records") or []:
        writer.writerow([
            ident["stable_uid"],
            ident["canonical_name"],
            ident["drug_type"],
            r.get("stable_uid") or "",
            r.get("meeting_date") or "",
            r.get("committee_name") or "",
            r.get("subdivision_name") or "",
            r.get("manufacturer_canonical") or r.get("manufacturer_name") or "",
            r.get("drug_name") or "",
            r.get("strength") or "",
            r.get("dosage_form") or "",
            r.get("route") or "",
            r.get("indication") or "",
            r.get("intended_use_category") or "UNSPECIFIED",
            r.get("target_species") or "",
            r.get("intended_use_evidence") or "",
            r.get("decision_classification") or "",
            r.get("verified_regulatory_status") or "",
            r.get("exact_recommendation") or "",
            r.get("document_title") or "",
            r.get("source_page_number") or "",
            r.get("original_pdf_url") or r.get("document_source_url") or "",
        ])
    return buf.getvalue().encode("utf-8-sig")


def export_drug_monograph_html(monograph: dict[str, Any]) -> str:
    """Generate a clean, self-contained printable HTML Regulatory Drug Monograph."""
    e = html.escape
    ident = monograph["identity"]
    ov = monograph["overview"]
    badges_html = "".join(
        f'<span class="badge badge-{e(b["tone"])}">{e(b["label"])}</span>'
        for b in ov.get("badges") or []
    )

    def render_table(headers: list[str], rows: list[list[str]]) -> str:
        if not rows:
            return '<p class="muted">No records in this section.</p>'
        ths = "".join(f"<th>{e(h)}</th>" for h in headers)
        trs = "".join(
            "<tr>" + "".join(f"<td>{e(str(cell or '—'))}</td>" for cell in row) + "</tr>"
            for row in rows
        )
        return f"<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>"

    app_table = render_table(
        ["Date", "Basis / Type", "Formulation & Strength", "Indication", "Intended Use", "Source Page"],
        [
            [
                r["meeting_date"] or "—",
                f"{r['approval_basis']} ({r['approval_type']})",
                " · ".join(p for p in [r["drug_name"], r["strength"], r["dosage_form"], r["route"]] if p),
                r["indication"] or "—",
                r["intended_use_category"] or "UNSPECIFIED",
                str(r["source_page_number"] or "—"),
            ]
            for r in monograph.get("approved_formulations") or []
        ],
    )

    comm_table = render_table(
        ["Date", "Committee", "Manufacturer", "Intended Use", "Classification", "Recommendation"],
        [
            [
                r["meeting_date"] or "—",
                f"{r['committee_name'] or ''} {('(' + r['subdivision_name'] + ')') if r.get('subdivision_name') else ''}".strip(),
                r["manufacturer_name"] or "—",
                r["intended_use_category"] or "UNSPECIFIED",
                r["decision_classification"] or "—",
                (r["exact_recommendation"] or r["recommendation_summary"] or "")[:450],
            ]
            for r in monograph.get("committee_decisions") or []
        ],
    )

    ban_table = render_table(
        ["Date", "Category / Gazette", "Intended Use", "Scope", "Exact Wording"],
        [
            [
                r["meeting_date"] or "—",
                f"{r['basis']} {r['gazette_number'] or ''}".strip(),
                r["intended_use_category"] or "UNSPECIFIED",
                r["target_species"] or "—",
                (r["exact_recommendation"] or "")[:450],
            ]
            for r in monograph.get("bans_and_restrictions") or []
        ],
    )

    mfr_table = render_table(
        ["Manufacturer", "Submissions", "Date Range", "Outcomes", "Intended Uses"],
        [
            [
                m["manufacturer_name"],
                str(m["submission_count"]),
                f"{m['earliest_date'] or '—'} to {m['latest_date'] or '—'}",
                "; ".join(f"{k}: {v}" for k, v in m["outcomes"].items()),
                ", ".join(m["intended_uses"]),
            ]
            for m in monograph.get("manufacturers") or []
        ],
    )

    doc_table = render_table(
        ["Date", "Committee", "Document Title", "Records", "Pages"],
        [
            [
                d["meeting_date"] or "—",
                d["committee_code"] or d["committee_name"] or "—",
                d["title"],
                str(d["record_count"]),
                ", ".join(str(p) for p in d["pages"]) or "—",
            ]
            for d in monograph.get("source_documents") or []
        ],
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>{e(ident['canonical_name'])} — CDSCO Regulatory Drug Monograph</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #171717; margin: 32px; line-height: 1.5; font-size: 13px; }}
  h1 {{ font-size: 22px; margin: 0 0 6px; }}
  h2 {{ font-size: 15px; margin: 24px 0 8px; border-bottom: 1px solid #e5e7eb; padding-bottom: 4px; }}
  .meta {{ color: #525252; font-size: 12px; margin-bottom: 12px; }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0 14px; }}
  .badge {{ display: inline-block; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 600; border: 1px solid #d4d4d8; }}
  .badge-positive {{ background: #dcfce7; color: #166534; border-color: #bbf7d0; }}
  .badge-negative {{ background: #fee2e2; color: #991b1b; border-color: #fecaca; }}
  .badge-warn {{ background: #fef3c7; color: #92400e; border-color: #fde68a; }}
  .badge-neutral {{ background: #f4f4f5; color: #3f3f46; }}
  .summary-box {{ background: #fafafa; border: 1px solid #e4e4e7; border-radius: 8px; padding: 12px 14px; margin: 12px 0; }}
  .kv-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 12px 0; }}
  .kv {{ border: 1px solid #e4e4e7; border-radius: 8px; padding: 8px 10px; }}
  .kv .k {{ font-size: 11px; color: #737373; }}
  .kv .v {{ font-size: 14px; font-weight: 600; margin-top: 2px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12px; }}
  th, td {{ border: 1px solid #e4e4e7; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f4f4f5; font-weight: 600; }}
  .muted {{ color: #737373; }}
  @media print {{ body {{ margin: 12mm; }} .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:14px;">
    <button onclick="window.print()" style="padding:6px 12px;cursor:pointer;">Print / Save as PDF</button>
  </div>
  <h1>{e(ident['canonical_name'])}</h1>
  <div class="meta">
    <strong>{e(ident['stable_uid'])}</strong> &middot; {e(ident['drug_type'])} ({ident['ingredient_count']} ingredient(s))
    &middot; Intended Use: <strong>{e(ident['intended_use_summary'])}</strong>
    &middot; Human Status: {e(ov['human_status'])} &middot; Veterinary Status: {e(ov['veterinary_status'])}
  </div>
  <div class="badges">{badges_html}</div>
  <div class="summary-box">
    <strong>Regulatory Scope Summary:</strong> {e(ov['regulatory_summary_note'])}
    {f"<br/><span class='muted'>Observed Salt Forms: {e(', '.join(ident['salt_forms']))}</span>" if ident['salt_forms'] else ""}
  </div>
  <div class="kv-grid">
    <div class="kv"><div class="k">Total Records</div><div class="v">{ov['filtered_records_total']}</div></div>
    <div class="kv"><div class="k">Official Approvals</div><div class="v">{ov['counts']['official_approvals']}</div></div>
    <div class="kv"><div class="k">Committee Decisions</div><div class="v">{ov['counts']['committee_recommendations']}</div></div>
    <div class="kv"><div class="k">Bans / Restrictions</div><div class="v">{ov['counts']['prohibitions'] + ov['counts']['restrictions']}</div></div>
  </div>
  <h2>1. Approved Formulations &amp; Indications ({len(monograph.get('approved_formulations') or [])})</h2>
  {app_table}
  <h2>2. Committee Recommendations ({len(monograph.get('committee_decisions') or [])})</h2>
  {comm_table}
  <h2>3. Bans, Prohibitions &amp; Restrictions ({len(monograph.get('bans_and_restrictions') or [])})</h2>
  {ban_table}
  <h2>4. Manufacturers &amp; Applicants ({len(monograph.get('manufacturers') or [])})</h2>
  {mfr_table}
  <h2>5. Source Documents ({len(monograph.get('source_documents') or [])})</h2>
  {doc_table}
  <p class="muted" style="margin-top:24px;">Generated by CDSCO Regulatory Intelligence Platform (Drug-Centric Monograph Export) &middot; Committee recommendations are advisory unless accompanied by an official CDSCO/MoHFW approval or Gazette notification.</p>
</body>
</html>"""
