"""Decision detail, regulatory timeline, manual correction audit, and review queue routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.database.repository import RegulatoryRepository
from backend.search.approval_intelligence import evaluate_decision_approval_signal
from backend.search.engine import RegulatorySearchEngine

router = APIRouter(prefix="/api", tags=["decisions"])


class CorrectionPayload(BaseModel):
    updates: dict[str, Any] = Field(..., description="Field names and corrected values")
    reason: str = Field("", description="Reason for manual correction")
    corrected_by: str = Field("local_user")


class VerifyPayload(BaseModel):
    status: str = Field("Verified", description="Verified | Pending Review | Unverified")
    notes: str = Field("")


@router.get("/decisions/{decision_id}")
def get_decision_detail(request: Request, decision_id: int):
    db = request.app.state.db
    with db.read_connection() as conn:
        row = conn.execute(
            """
            SELECT d.*, c.code AS committee_code, doc.title AS document_title,
                   doc.local_pdf_path, doc.source_url AS document_source_url,
                   cd.stable_uid AS canonical_drug_uid, cd.canonical_name AS canonical_drug_name
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
            WHERE d.id = ?
            """,
            (decision_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Decision not found")
        dec = dict(row)
        try:
            dec["confidence_flags"] = json.loads(dec["confidence_flags"]) if dec.get("confidence_flags") else []
        except Exception:
            dec["confidence_flags"] = []
        if not dec.get("original_pdf_url") and dec.get("document_source_url"):
            dec["original_pdf_url"] = dec["document_source_url"]

        dec["ingredients"] = [
            dict(r)
            for r in conn.execute(
                """
                SELECT i.id AS ingredient_id, i.canonical_name, i.is_salt_form, di.raw_mention, di.strength
                FROM decision_ingredients di
                JOIN ingredients i ON i.id = di.ingredient_id
                WHERE di.decision_id = ?
                """,
                (decision_id,),
            ).fetchall()
        ]
        dec["historical_references"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM decision_references WHERE decision_id = ? ORDER BY referenced_meeting_date DESC",
                (decision_id,),
            ).fetchall()
        ]
        dec["correction_history"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM decision_corrections WHERE decision_id = ? ORDER BY corrected_at DESC",
                (decision_id,),
            ).fetchall()
        ]
        try:
            dec["components"] = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT position, raw_component_name, canonical_component_name, normalized_key,
                           component_role, role_confidence, role_evidence, role_review_required,
                           observed_salt, strength_text
                    FROM decision_components
                    WHERE decision_id = ?
                    ORDER BY position ASC
                    """,
                    (decision_id,),
                ).fetchall()
            ]
        except Exception:
            dec["components"] = []
        try:
            dec["provenance"] = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT field_name, extracted_value, source_excerpt, source_page_number,
                           printed_page_number, extraction_method, parser_version, confidence,
                           verification_status, updated_at
                    FROM field_provenance
                    WHERE decision_id = ?
                    ORDER BY field_name ASC
                    """,
                    (decision_id,),
                ).fetchall()
            ]
        except Exception:
            dec["provenance"] = []
        dec["approval_signal"] = evaluate_decision_approval_signal(dec)
        return dec


@router.patch("/decisions/{decision_id}/correct")
def correct_decision(request: Request, decision_id: int, payload: CorrectionPayload):
    repo = RegulatoryRepository(request.app.state.db)
    try:
        updated = repo.apply_manual_correction(
            decision_id=decision_id,
            updates=payload.updates,
            reason=payload.reason,
            corrected_by=payload.corrected_by,
        )
        return {"status": "corrected", "decision": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/decisions/{decision_id}/verify")
def verify_decision(request: Request, decision_id: int, payload: VerifyPayload):
    db = request.app.state.db
    with db.transaction() as conn:
        exists = conn.execute("SELECT id FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Decision not found")
        conn.execute(
            "UPDATE decisions SET verification_status = ?, updated_at = datetime('now') WHERE id = ?",
            (payload.status, decision_id),
        )
        rq_status = "approved" if payload.status == "Verified" else "dismissed"
        conn.execute(
            """
            UPDATE review_queue
            SET status = ?, reviewer_notes = ?, resolved_at = datetime('now')
            WHERE decision_id = ?
            """,
            (rq_status, payload.notes, decision_id),
        )
    return {"status": "ok", "decision_id": decision_id, "verification_status": payload.status}


@router.get("/timeline")
def regulatory_timeline(
    request: Request,
    q: str = Query("", description="Drug, ingredient, FDC, or product name"),
    sort: str = Query("newest", description="newest|oldest"),
    committee: str | None = Query(None),
    intended_use: str | None = Query(None, description="all|HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED"),
    limit: int = Query(200, ge=1, le=500),
):
    """Date-wise regulatory history separating current committee decisions from historical references."""
    engine = RegulatorySearchEngine(request.app.state.db)
    res = engine.search(query=q, mode="auto", committee=committee, intended_use=intended_use, sort=sort, limit=limit)

    events: list[dict[str, Any]] = []
    for dec in res.get("results", []):
        events.append(
            {
                "event_type": "current_decision",
                "decision_id": dec["id"],
                "stable_uid": dec["stable_uid"],
                "meeting_date": dec.get("meeting_date"),
                "committee": dec.get("committee_name"),
                "subdivision": dec.get("subdivision_name"),
                "meeting_number": dec.get("meeting_number"),
                "agenda_number": dec.get("agenda_number"),
                "drug_name": dec.get("drug_name"),
                "canonical_drug_uid": dec.get("canonical_drug_uid"),
                "canonical_drug_name": dec.get("canonical_drug_name"),
                "intended_use_category": dec.get("intended_use_category") or "UNSPECIFIED",
                "target_species": dec.get("target_species"),
                "manufacturer": dec.get("manufacturer_name"),
                "proposal": dec.get("proposal_description"),
                "recommendation": dec.get("recommendation_summary"),
                "exact_recommendation": dec.get("exact_recommendation"),
                "decision_classification": dec.get("decision_classification"),
                "verified_regulatory_status": dec.get("verified_regulatory_status"),
                "original_pdf_url": dec.get("original_pdf_url"),
                "source_page_number": dec.get("source_page_number"),
                "data_layer": dec.get("data_layer"),
            }
        )
        for ref in dec.get("historical_references") or []:
            events.append(
                {
                    "event_type": "historical_reference",
                    "parent_decision_id": dec["id"],
                    "linked_decision_id": ref.get("linked_decision_id"),
                    "is_verified_link": bool(ref.get("is_verified_link")),
                    "meeting_date": ref.get("referenced_meeting_date"),
                    "committee": ref.get("referenced_committee"),
                    "subdivision": None,
                    "meeting_number": ref.get("referenced_meeting_number"),
                    "agenda_number": ref.get("referenced_agenda"),
                    "drug_name": dec.get("drug_name"),
                    "manufacturer": dec.get("manufacturer_name"),
                    "proposal": f"Historical reference cited during {dec.get('committee_name')} ({dec.get('meeting_date') or 'N/A'})",
                    "recommendation": ref.get("reference_excerpt"),
                    "decision_classification": "Historical Reference (Unverified Link)" if not ref.get("is_verified_link") else "Linked Historical Reference",
                    "verified_regulatory_status": "Historical citation preserved separately from current meeting decision.",
                    "original_pdf_url": dec.get("original_pdf_url"),
                    "source_page_number": dec.get("source_page_number"),
                }
            )

    # Sort combined timeline chronologically (newest first by default) while clearly labeling event_type
    newest = sort != "oldest"
    with_d = [e for e in events if e.get("meeting_date")]
    no_d = [e for e in events if not e.get("meeting_date")]
    with_d.sort(key=lambda e: (e["meeting_date"], 1 if e["event_type"] == "current_decision" else 0), reverse=newest)
    ordered = with_d + no_d

    return {
        "query": q,
        "sort": sort,
        "disclaimer": (
            "Chronological entries are ordered by meeting date. Current meeting decisions and cited historical "
            "references are labeled separately; chronological proximity does not imply causal linkage unless explicitly supported by the source PDF."
        ),
        "total_events": len(ordered),
        "current_decision_count": sum(1 for e in ordered if e["event_type"] == "current_decision"),
        "historical_reference_count": sum(1 for e in ordered if e["event_type"] == "historical_reference"),
        "events": ordered,
        "external_search": res.get("external_search"),
    }


class ReviewResolutionPayload(BaseModel):
    action: str = Field(..., description="confirm|correct|reject|unresolved")
    reviewer_notes: str = Field("")
    corrected_field: str | None = Field(None)
    corrected_value: str | None = Field(None)
    reviewer: str = Field("local_reviewer")


@router.get("/review-queue")
def list_review_queue(
    request: Request,
    status: str = Query("pending", description="pending|approved|corrected|dismissed|unresolved|all"),
    category: str = Query("all", description="Optional V4 review_category filter"),
    limit: int = Query(100, ge=1, le=300),
):
    db = request.app.state.db
    with db.read_connection() as conn:
        clauses: list[str] = []
        params: list[Any] = []
        if status != "all":
            clauses.append("rq.status = ?")
            params.append(status)
        if category and category != "all":
            clauses.append("COALESCE(rq.review_category, 'general_review') = ?")
            params.append(category)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT rq.*, d.drug_name, d.manufacturer_name, d.committee_name,
                   d.meeting_date, d.decision_classification, d.extraction_confidence,
                   d.confidence_score, d.original_pdf_url, d.source_page_number AS dec_page_number,
                   d.recommendation_summary, d.document_id,
                   cd.stable_uid AS canonical_drug_uid
            FROM review_queue rq
            JOIN decisions d ON d.id = rq.decision_id
            LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
            {where}
            ORDER BY CASE WHEN CAST(rq.priority AS TEXT) IN ('1', 'high') THEN 0
                          WHEN CAST(rq.priority AS TEXT) IN ('2', 'medium') THEN 1
                          ELSE 2 END,
                     rq.created_at DESC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        cat_counts = {
            (r[0] or "general_review"): int(r[1])
            for r in conn.execute(
                "SELECT COALESCE(review_category, 'general_review'), COUNT(*) FROM review_queue WHERE status = 'pending' GROUP BY COALESCE(review_category, 'general_review')"
            ).fetchall()
        }
        items = []
        for r in rows:
            item = dict(r)
            if not item.get("source_page_number") and item.get("dec_page_number"):
                item["source_page_number"] = item["dec_page_number"]
            try:
                item["flags"] = json.loads(item["flags_json"]) if item.get("flags_json") else []
            except Exception:
                item["flags"] = []
            items.append(item)
    return {"total": len(items), "category_counts": cat_counts, "items": items}


@router.post("/review-queue/{item_id}/resolve")
def resolve_review_queue_item(request: Request, item_id: int, payload: ReviewResolutionPayload):
    """Structured V4 human reviewer resolution with full audit trail (Section 14)."""
    action = payload.action.strip().lower()
    if action not in ("confirm", "correct", "reject", "unresolved"):
        raise HTTPException(status_code=400, detail="Action must be one of: confirm, correct, reject, unresolved")

    status_map = {
        "confirm": "approved",
        "correct": "corrected",
        "reject": "dismissed",
        "unresolved": "unresolved",
    }
    new_status = status_map[action]
    allowed_fields = {
        "drug_name",
        "manufacturer_name",
        "intended_use_category",
        "regulatory_scope_type",
        "decision_classification",
        "verified_regulatory_status",
    }

    db = request.app.state.db
    with db.transaction() as conn:
        rq = conn.execute("SELECT * FROM review_queue WHERE id = ?", (item_id,)).fetchone()
        if not rq:
            raise HTTPException(status_code=404, detail="Review queue item not found")
        dec_id = int(rq["decision_id"])

        if action == "correct" and payload.corrected_field in allowed_fields and payload.corrected_value is not None:
            old_row = conn.execute(f"SELECT {payload.corrected_field} FROM decisions WHERE id = ?", (dec_id,)).fetchone()
            old_val = old_row[0] if old_row else None
            conn.execute(
                f"UPDATE decisions SET {payload.corrected_field} = ?, verification_status = 'Manually Corrected', updated_at = datetime('now') WHERE id = ?",
                (payload.corrected_value, dec_id),
            )
            conn.execute(
                """
                INSERT INTO decision_corrections (decision_id, field_name, original_value, new_value, corrected_by, reason)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (dec_id, payload.corrected_field, str(old_val) if old_val is not None else None, payload.corrected_value, payload.reviewer, payload.reviewer_notes or f"Resolved review queue item #{item_id}"),
            )
        elif action == "confirm":
            conn.execute(
                "UPDATE decisions SET verification_status = 'Verified', updated_at = datetime('now') WHERE id = ?",
                (dec_id,),
            )

        conn.execute(
            """
            UPDATE review_queue
            SET status = ?, reviewer_notes = ?, resolved_at = datetime('now')
            WHERE id = ?
            """,
            (new_status, payload.reviewer_notes, item_id),
        )
    return {"status": "ok", "item_id": item_id, "decision_id": dec_id, "new_status": new_status}
