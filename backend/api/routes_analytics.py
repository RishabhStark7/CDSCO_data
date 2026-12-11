"""Overview KPIs, charts, committee explorer, historical coverage, and manufacturer analytics routes."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Query, Request

from backend.search.approval_intelligence import (
    evaluate_decision_approval_signal,
    list_all_approval_evidence,
)
from backend.search.restriction_intelligence import (
    evaluate_decision_restriction_signal,
    list_all_restrictions,
)

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/overview")
def get_overview(request: Request):
    db = request.app.state.db
    worker_status = request.app.state.worker.get_status()

    with db.read_connection() as conn:
        total_documents = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
        extracted_documents = conn.execute(
            "SELECT COUNT(*) AS c FROM documents WHERE processing_status = 'extracted'"
        ).fetchone()["c"]
        total_decisions = conn.execute("SELECT COUNT(*) AS c FROM decisions").fetchone()["c"]
        unique_drugs = conn.execute("SELECT COUNT(*) AS c FROM drugs").fetchone()["c"]
        unique_ingredients = conn.execute(
            "SELECT COUNT(DISTINCT ingredient_id) AS c FROM decision_ingredients"
        ).fetchone()["c"]
        total_dictionary_ingredients = conn.execute(
            "SELECT COUNT(*) AS c FROM ingredients"
        ).fetchone()["c"]
        unique_manufacturers = conn.execute("SELECT COUNT(*) AS c FROM manufacturers").fetchone()["c"]
        latest_meeting_date = conn.execute(
            "SELECT MAX(meeting_date) AS d FROM decisions WHERE meeting_date IS NOT NULL"
        ).fetchone()["d"]
        latest_publication_date = conn.execute(
            "SELECT MAX(publication_date) AS d FROM documents WHERE publication_date IS NOT NULL"
        ).fetchone()["d"]
        pending_reviews = conn.execute(
            "SELECT COUNT(*) AS c FROM review_queue WHERE status = 'pending'"
        ).fetchone()["c"]

        ver_row = conn.execute(
            "SELECT shared_dataset_version, last_incremental_seq, schema_version, applied_at FROM database_versions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        shared_version = ver_row["shared_dataset_version"] if ver_row else None

        last_sync = conn.execute(
            "SELECT completed_at, status FROM synchronization_history ORDER BY id DESC LIMIT 1"
        ).fetchone()
        last_scrape = conn.execute(
            "SELECT completed_at, status FROM scrape_history WHERE status = 'completed' ORDER BY id DESC LIMIT 1"
        ).fetchone()

        layer_rows = conn.execute(
            "SELECT data_layer, COUNT(*) AS cnt FROM decisions GROUP BY data_layer"
        ).fetchall()
        data_layers = {r["data_layer"]: int(r["cnt"]) for r in layer_rows}

    last_success = (
        worker_status.get("last_successful_update")
        or (last_scrape["completed_at"] if last_scrape else None)
        or (last_sync["completed_at"] if last_sync else None)
    )

    return {
        "kpis": {
            "total_documents": int(total_documents),
            "extracted_documents": int(extracted_documents),
            "total_decisions": int(total_decisions),
            "unique_drugs": int(unique_drugs),
            "unique_ingredients": int(unique_ingredients),
            "dictionary_ingredients": int(total_dictionary_ingredients),
            "unique_manufacturers": int(unique_manufacturers),
            "latest_meeting_date": latest_meeting_date,
            "latest_publication_date": latest_publication_date,
            "last_successful_update": last_success,
            "shared_database_version": shared_version or "Local Only (Not Yet Synced)",
            "pending_reviews": int(pending_reviews),
        },
        "data_layers": {
            "shared_verified": data_layers.get("shared_verified", 0),
            "local_extracted": data_layers.get("local_extracted", 0),
            "pending_review": data_layers.get("pending_review", 0),
        },
        "worker_status": worker_status,
    }


_WINDOW_DAYS: dict[str, tuple[int, str]] = {
    "7d": (7, "Past 7 days"),
    "30d": (30, "Past 30 days"),
    "90d": (90, "Past 90 days"),
    "1y": (365, "Past 12 months"),
}


def _summarize_window_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    approved_rows: list[dict[str, Any]] = []
    restriction_rows: list[dict[str, Any]] = []
    approved_single = 0
    approved_fdc = 0
    approved_phase4 = 0
    approved_phase3 = 0
    approved_official = 0

    bans_count = 0
    restricted_use_count = 0
    schedule_controls_count = 0
    adr_alerts_count = 0
    committee_prohib_count = 0

    ct_rec_count = 0
    label_updates_count = 0
    rejected_count = 0
    deferred_or_data_count = 0

    subdiv_counts: dict[str, int] = {}
    mfr_counts: dict[str, int] = {}

    for r in rows:
        ap = evaluate_decision_approval_signal(r)
        rs = evaluate_decision_restriction_signal(r)
        cls = r.get("decision_classification") or ""

        if ap["is_inferred_approved"]:
            rc = dict(r)
            rc["approval_signal"] = ap
            approved_rows.append(rc)
            if ap.get("drug_type") == "fdc":
                approved_fdc += 1
            else:
                approved_single += 1
            codes = ap.get("signal_codes") or []
            if "official_approved" in codes:
                approved_official += 1
            if "phase4_pms" in codes:
                approved_phase4 += 1
            if "phase3_cleared" in codes:
                approved_phase3 += 1

        if rs["is_restricted"]:
            rc = dict(r)
            rc["restriction_signal"] = rs
            restriction_rows.append(rc)
            cat = rs.get("category")
            if cat == "banned_sale":
                bans_count += 1
            elif cat == "restricted_use":
                restricted_use_count += 1
            elif cat == "schedule_control":
                schedule_controls_count += 1
            elif cat == "adr_safety":
                adr_alerts_count += 1
            elif cat == "committee_prohibition":
                committee_prohib_count += 1

        if cls == "Clinical Trial Recommended":
            ct_rec_count += 1
        if cls in ("Package Insert Update Recommended", "Safety / ADR Label Update"):
            label_updates_count += 1
        if cls in ("Not Recommended", "Clinical Trial Not Recommended"):
            rejected_count += 1
        if cls in ("Deferred", "Additional Data Requested", "Revised Protocol Requested"):
            deferred_or_data_count += 1

        sub = (r.get("subdivision_name") or "").strip()
        if sub and (r.get("committee_code") or "").upper() == "SEC":
            clean_sub = sub.replace("SEC ", "").strip()
            subdiv_counts[clean_sub] = subdiv_counts.get(clean_sub, 0) + 1

        mfr = (r.get("manufacturer_canonical") or r.get("manufacturer_name") or "").strip()
        if mfr and len(mfr) >= 3:
            mfr_counts[mfr] = mfr_counts.get(mfr, 0) + 1

    total_restrictions_actions = bans_count + restricted_use_count + schedule_controls_count + adr_alerts_count

    return {
        "total_decisions": len(rows),
        "approved": {
            "total": len(approved_rows),
            "single_salts": approved_single,
            "fdcs": approved_fdc,
            "phase4_pms": approved_phase4,
            "phase3_cleared": approved_phase3,
            "official_list": approved_official,
        },
        "restrictions": {
            "total": total_restrictions_actions,
            "bans_sec26a": bans_count,
            "restricted_use": restricted_use_count,
            "schedule_controls": schedule_controls_count,
            "adr_alerts": adr_alerts_count,
            "committee_prohibitions": committee_prohib_count,
        },
        "pipeline": {
            "clinical_trials_recommended": ct_rec_count,
            "label_updates": label_updates_count,
        },
        "scrutiny": {
            "total": rejected_count + deferred_or_data_count,
            "rejected": rejected_count,
            "deferred_or_data_requested": deferred_or_data_count,
        },
        "top_therapeutic_areas": [
            {"label": k, "value": v}
            for k, v in sorted(subdiv_counts.items(), key=lambda x: (-x[1], x[0]))[:6]
        ],
        "top_applicants": [
            {"label": k, "value": v}
            for k, v in sorted(mfr_counts.items(), key=lambda x: (-x[1], x[0]))[:6]
        ],
        "_approved_rows": approved_rows,
        "_restriction_rows": restriction_rows,
    }


@router.get("/overview/insights")
def get_overview_insights(
    request: Request,
    window: str = Query("30d", description="7d|30d|90d|1y"),
):
    """Actionable regulatory intelligence summary for the Overview dashboard across selectable time windows."""
    db = request.app.state.db
    win_key = window.strip().lower()
    if win_key not in _WINDOW_DAYS:
        win_key = "30d"
    days, label = _WINDOW_DAYS[win_key]

    with db.read_connection() as conn:
        max_dt_row = conn.execute(
            "SELECT MAX(meeting_date) AS d FROM decisions WHERE meeting_date IS NOT NULL AND meeting_date <= date('now', '+7 days')"
        ).fetchone()
        max_dt = max_dt_row["d"] if max_dt_row and max_dt_row["d"] else date.today().isoformat()
        try:
            anchor = date.fromisoformat(max_dt[:10])
        except ValueError:
            anchor = date.today()

        curr_start = (anchor - timedelta(days=days)).isoformat()
        prev_start = (anchor - timedelta(days=days * 2)).isoformat()
        anchor_iso = anchor.isoformat()

        # Fetch current + prior window decisions in one clean indexed query
        window_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*, c.code AS committee_code, doc.source_url AS document_source_url
                FROM decisions d
                LEFT JOIN committees c ON c.id = d.committee_id
                LEFT JOIN documents doc ON doc.id = d.document_id
                WHERE d.meeting_date IS NOT NULL
                  AND d.meeting_date >= ?
                  AND d.meeting_date <= ?
                ORDER BY d.meeting_date DESC, d.id DESC
                """,
                (prev_start, anchor_iso),
            ).fetchall()
        ]

        # Also fetch latest official compliance milestones across the archive for the Compliance Pulse strip
        latest_ban_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*, c.code AS committee_code
                FROM decisions d
                JOIN committees c ON c.id = d.committee_id
                WHERE d.decision_classification = 'Banned / Prohibited (Sec. 26A)'
                ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END, d.meeting_date DESC, d.id DESC
                LIMIT 20
                """
            ).fetchall()
        ]
        latest_sched_row = conn.execute(
            """
            SELECT d.*, c.code AS committee_code
            FROM decisions d
            JOIN committees c ON c.id = d.committee_id
            WHERE d.decision_classification = 'Restricted / Regulated'
              AND (LOWER(COALESCE(d.subdivision_name,'')) LIKE '%schedule%' OR LOWER(COALESCE(d.drug_name,'')) LIKE '%schedule%')
            ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END, d.meeting_date DESC, d.id DESC
            LIMIT 1
            """
        ).fetchone()
        latest_adr_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*, c.code AS committee_code
                FROM decisions d
                JOIN committees c ON c.id = d.committee_id
                WHERE d.decision_classification = 'Safety / ADR Label Update'
                ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END, d.meeting_date DESC, d.id DESC
                LIMIT 6
                """
            ).fetchall()
        ]
        latest_restr_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*, c.code AS committee_code
                FROM decisions d
                JOIN committees c ON c.id = d.committee_id
                WHERE c.code IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')
                   OR d.decision_classification IN ('Banned / Prohibited (Sec. 26A)', 'Restricted / Regulated', 'Safety / ADR Label Update')
                ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END, d.meeting_date DESC, d.id DESC
                LIMIT 8
                """
            ).fetchall()
        ]

        total_decisions = conn.execute("SELECT COUNT(*) AS c FROM decisions").fetchone()["c"]
        total_docs = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
        extracted_docs = conn.execute("SELECT COUNT(*) AS c FROM documents WHERE processing_status = 'extracted'").fetchone()["c"]
        total_bans_restr = conn.execute(
            """
            SELECT COUNT(*) AS c FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            WHERE c.code IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')
               OR d.decision_classification IN ('Banned / Prohibited (Sec. 26A)', 'Restricted / Regulated', 'Safety / ADR Label Update', 'Prohibition Recommended')
            """
        ).fetchone()["c"]

    curr_rows = [r for r in window_rows if (r.get("meeting_date") or "") >= curr_start]
    prev_rows = [r for r in window_rows if (r.get("meeting_date") or "") < curr_start]

    curr_summary = _summarize_window_rows(curr_rows)
    prev_summary = _summarize_window_rows(prev_rows)

    latest_approvals = curr_summary.pop("_approved_rows")[:6]
    window_restrictions = curr_summary.pop("_restriction_rows")
    prev_summary.pop("_approved_rows", None)
    prev_summary.pop("_restriction_rows", None)

    # Enrich latest_restrictions with restriction_signal (use window restrictions if >= 4, else latest overall)
    feed_restrictions = window_restrictions[:6] if len(window_restrictions) >= 4 else latest_restr_rows[:6]
    for r in feed_restrictions:
        if "restriction_signal" not in r:
            r["restriction_signal"] = evaluate_decision_restriction_signal(r)

    # Build concise, clickable Compliance Pulse items (real latest regulatory actions)
    pulse_items: list[dict[str, Any]] = []
    if latest_adr_rows:
        top_adr_dt = latest_adr_rows[0].get("meeting_date")
        same_day_adrs = [r for r in latest_adr_rows if r.get("meeting_date") == top_adr_dt]
        drug_names = ", ".join(r.get("drug_name") or "" for r in same_day_adrs[:3])
        pulse_items.append(
            {
                "kind": "adr_safety",
                "tag": "ADR alert",
                "tag_cls": "warn",
                "date": top_adr_dt,
                "title": f"{len(same_day_adrs)} ADR label-update directive{'s' if len(same_day_adrs) != 1 else ''}: {drug_names}",
                "action_view": "restrictions",
                "action_opts": {"category": "adr_safety"},
                "decision_id": same_day_adrs[0]["id"],
            }
        )
    if latest_ban_rows:
        top_ban_dt = latest_ban_rows[0].get("meeting_date")
        same_day_bans = [r for r in latest_ban_rows if r.get("meeting_date") == top_ban_dt]
        gaz = latest_ban_rows[0].get("application_number") or "Sec. 26A"
        ban_title = (
            f"{len(same_day_bans)} FDCs banned under Sec. 26A ({gaz})"
            if len(same_day_bans) > 1
            else f"Sec. 26A ban: {(same_day_bans[0].get('drug_name') or '')[:68]} ({gaz})"
        )
        pulse_items.append(
            {
                "kind": "banned_sale",
                "tag": "Sec. 26A ban",
                "tag_cls": "negative",
                "date": top_ban_dt,
                "title": ban_title,
                "action_view": "restrictions",
                "action_opts": {"category": "banned_sale"},
                "decision_id": same_day_bans[0]["id"],
            }
        )
    if latest_sched_row:
        sr = dict(latest_sched_row)
        gaz = sr.get("application_number") or "Drugs Rules"
        pulse_items.append(
            {
                "kind": "schedule_control",
                "tag": "Schedule control",
                "tag_cls": "warn",
                "date": sr.get("meeting_date"),
                "title": f"{(sr.get('drug_name') or '')[:74]} ({gaz})",
                "action_view": "restrictions",
                "action_opts": {"category": "schedule_control"},
                "decision_id": sr["id"],
            }
        )
    if latest_approvals:
        top_ap = latest_approvals[0]
        pulse_items.append(
            {
                "kind": "approved",
                "tag": "Approval",
                "tag_cls": "positive",
                "date": top_ap.get("meeting_date"),
                "title": f"{curr_summary['approved']['total']} approved in {label.lower()} · Latest: {(top_ap.get('drug_name') or '')[:55]}",
                "action_view": "approved",
                "action_opts": {"signal": "all"},
                "decision_id": top_ap["id"],
            }
        )

    return {
        "window": {
            "key": win_key,
            "label": label,
            "days": days,
            "date_from": curr_start,
            "date_to": anchor_iso,
        },
        "current": curr_summary,
        "previous": {
            "total_decisions": prev_summary["total_decisions"],
            "approved_total": prev_summary["approved"]["total"],
            "restrictions_total": prev_summary["restrictions"]["total"],
            "clinical_trials_recommended": prev_summary["pipeline"]["clinical_trials_recommended"],
            "scrutiny_total": prev_summary["scrutiny"]["total"],
        },
        "compliance_pulse": pulse_items,
        "latest_approvals": latest_approvals,
        "latest_restrictions": feed_restrictions,
        "archive_totals": {
            "total_decisions": int(total_decisions),
            "total_documents": int(total_docs),
            "extracted_documents": int(extracted_docs),
            "total_bans_and_restrictions": int(total_bans_restr),
            "latest_activity_date": anchor_iso,
        },
    }


@router.get("/charts")
def get_charts(request: Request):
    db = request.app.state.db
    with db.read_connection() as conn:
        by_committee = [
            {"label": r["committee_name"], "value": int(r["cnt"])}
            for r in conn.execute(
                """
                SELECT committee_name, COUNT(*) AS cnt
                FROM decisions
                GROUP BY committee_name
                ORDER BY cnt DESC
                """
            ).fetchall()
        ]
        by_month = [
            {"label": r["ym"], "value": int(r["cnt"])}
            for r in conn.execute(
                """
                SELECT SUBSTR(meeting_date, 1, 7) AS ym, COUNT(*) AS cnt
                FROM decisions
                WHERE meeting_date IS NOT NULL AND LENGTH(meeting_date) >= 7
                GROUP BY ym
                ORDER BY ym ASC
                """
            ).fetchall()
        ]
        by_subdivision = [
            {"label": r["subdivision_name"], "value": int(r["cnt"])}
            for r in conn.execute(
                """
                SELECT subdivision_name, COUNT(*) AS cnt
                FROM decisions
                WHERE subdivision_name IS NOT NULL AND subdivision_name != ''
                GROUP BY subdivision_name
                ORDER BY cnt DESC
                LIMIT 15
                """
            ).fetchall()
        ]
        by_classification = [
            {"label": r["decision_classification"], "value": int(r["cnt"])}
            for r in conn.execute(
                """
                SELECT decision_classification, COUNT(*) AS cnt
                FROM decisions
                GROUP BY decision_classification
                ORDER BY cnt DESC
                """
            ).fetchall()
        ]

    return {
        "committee_wise": by_committee,
        "monthly_activity": by_month,
        "sec_subdivisions": by_subdivision,
        "decision_classifications": by_classification,
    }


@router.get("/committees")
def list_committees_with_coverage(request: Request):
    db = request.app.state.db
    with db.read_connection() as conn:
        committees = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*,
                       (SELECT COUNT(*) FROM documents doc WHERE doc.committee_id = c.id) AS document_count,
                       (SELECT COUNT(*) FROM decisions dec WHERE dec.committee_id = c.id) AS decision_count,
                       (SELECT MIN(meeting_date) FROM documents doc WHERE doc.committee_id = c.id AND doc.meeting_date IS NOT NULL) AS earliest_date,
                       (SELECT MAX(meeting_date) FROM documents doc WHERE doc.committee_id = c.id AND doc.meeting_date IS NOT NULL) AS latest_date
                FROM committees c
                ORDER BY decision_count DESC, document_count DESC, c.name ASC
                """
            ).fetchall()
        ]

        for c in committees:
            c["subdivisions"] = [
                dict(s)
                for s in conn.execute(
                    """
                    SELECT s.id, s.name, s.discovered_dynamically,
                           (SELECT COUNT(*) FROM documents doc WHERE doc.subdivision_id = s.id) AS document_count,
                           (SELECT COUNT(*) FROM decisions dec WHERE dec.subdivision_id = s.id) AS decision_count
                    FROM committee_subdivisions s
                    WHERE s.committee_id = ?
                    ORDER BY decision_count DESC, document_count DESC, s.name ASC
                    """,
                    (c["id"],),
                ).fetchall()
            ]
            c["yearly_coverage"] = [
                {"year": r["yr"], "documents": int(r["doc_cnt"]), "decisions": int(r["dec_cnt"])}
                for r in conn.execute(
                    """
                    SELECT SUBSTR(doc.meeting_date, 1, 4) AS yr,
                           COUNT(DISTINCT doc.id) AS doc_cnt,
                           COUNT(DISTINCT dec.id) AS dec_cnt
                    FROM documents doc
                    LEFT JOIN decisions dec ON dec.document_id = doc.id
                    WHERE doc.committee_id = ? AND doc.meeting_date IS NOT NULL
                    GROUP BY yr
                    ORDER BY yr DESC
                    """,
                    (c["id"],),
                ).fetchall()
            ]

        inaccessible = [
            dict(r)
            for r in conn.execute(
                """
                SELECT committee_code, target_url, error_message, completed_at
                FROM scrape_history
                WHERE status = 'inaccessible'
                ORDER BY id DESC LIMIT 50
                """
            ).fetchall()
        ]

    return {
        "committees": committees,
        "inaccessible_sources": inaccessible,
        "coverage_notice": (
            "Coverage reflects only documents successfully discovered and indexed from accessible CDSCO committee pages. "
            "Unindexed or inaccessible documents are explicitly tracked and complete historical coverage is never assumed unless verified."
        ),
    }


@router.get("/manufacturers")
def list_manufacturers(
    request: Request,
    q: str = Query(""),
    intended_use: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
):
    from backend.search.normalizer import norm_text

    db = request.app.state.db
    with db.read_connection() as conn:
        clauses: list[str] = ["COALESCE(m.entity_status, 'valid') = 'valid'"]
        join_params: list[Any] = []
        where_params: list[Any] = []

        q_clean = q.strip()
        if q_clean:
            q_norm = norm_text(q_clean)
            clauses.append(
                "("
                "LOWER(m.canonical_name) LIKE '%' || LOWER(?) || '%' "
                "OR LOWER(COALESCE(m.normalized_key, '')) LIKE '%' || ? || '%' "
                "OR EXISTS ("
                "  SELECT 1 FROM manufacturer_aliases ma "
                "  WHERE ma.manufacturer_id = m.id "
                "    AND (LOWER(ma.alias_name) LIKE '%' || LOWER(?) || '%' "
                "         OR LOWER(COALESCE(ma.normalized_alias, '')) LIKE '%' || ? || '%')"
                ")"
                ")"
            )
            where_params.extend([q_clean, q_norm, q_clean, q_norm])

        iu = (intended_use or "").strip().upper()
        join_extra = " AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'"
        if iu and iu not in ("ALL", "ANY"):
            if iu == "HUMAN":
                join_extra += " AND UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')"
            elif iu == "VETERINARY":
                join_extra += " AND UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')"
            else:
                join_extra += " AND UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) = ?"
                join_params.append(iu)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        having = "HAVING COUNT(d.id) > 0"
        rows = conn.execute(
            f"""
            SELECT m.id, m.canonical_name, m.location,
                   COUNT(d.id) AS decision_count,
                   MAX(d.meeting_date) AS latest_meeting_date,
                   GROUP_CONCAT(DISTINCT d.committee_name) AS committees
            FROM manufacturers m
            LEFT JOIN decisions d ON d.manufacturer_id = m.id{join_extra}
            {where}
            GROUP BY m.id
            {having}
            ORDER BY decision_count DESC, m.canonical_name ASC
            LIMIT ?
            """,
            [*join_params, *where_params, limit],
        ).fetchall()

        mfr_list = [dict(r) for r in rows]
        if mfr_list:
            mids = [int(m["id"]) for m in mfr_list]
            ph = ",".join("?" for _ in mids)
            alias_map: dict[int, list[str]] = {mid: [] for mid in mids}
            for ar in conn.execute(
                f"""
                SELECT manufacturer_id, alias_name
                FROM manufacturer_aliases
                WHERE manufacturer_id IN ({ph})
                ORDER BY LENGTH(alias_name) ASC, alias_name ASC
                """,
                mids,
            ).fetchall():
                mid = int(ar["manufacturer_id"])
                aname = (ar["alias_name"] or "").strip()
                if aname and aname not in alias_map[mid]:
                    alias_map[mid].append(aname)
            for m in mfr_list:
                canon_low = (m["canonical_name"] or "").strip().lower()
                # Filter out redundant "M/s ..." duplicates if clean name is already shown
                clean_aliases: list[str] = []
                seen_low: set[str] = {canon_low}
                for a in alias_map.get(int(m["id"]), []):
                    al = a.lower()
                    if al in seen_low:
                        continue
                    if al.startswith(("m/s ", "m/s. ", "ms ")) and al.split(" ", 1)[1].strip() in seen_low:
                        continue
                    seen_low.add(al)
                    clean_aliases.append(a)
                m["aliases"] = clean_aliases
                m["alias_count"] = len(clean_aliases)

    return {"total": len(mfr_list), "manufacturers": mfr_list}


@router.get("/drugs")
def list_all_drugs(
    request: Request,
    q: str = Query(""),
    letter: str = Query("", description="Optional A-Z initial letter filter"),
    drug_type: str = Query("all", description="all|single|fdc"),
    intended_use: str = Query("all", description="all|HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED"),
    limit: int = Query(500, ge=1, le=2000),
):
    """Return canonical deduplicated drugs/FDCs in the database for A-Z browsing & search."""
    db = request.app.state.db
    where = ["d.stable_uid IS NOT NULL", "COALESCE(d.total_records, 0) > 0"]
    params: list = []

    if q.strip():
        where.append(
            "(LOWER(d.canonical_name) LIKE '%' || LOWER(?) || '%' "
            "OR LOWER(COALESCE(d.composition_signature,'')) LIKE '%' || LOWER(?) || '%')"
        )
        params.extend([q.strip(), q.strip()])
    if letter.strip() and len(letter.strip()) == 1:
        lt = letter.strip().upper()
        if lt == "#":
            where.append("SUBSTR(UPPER(TRIM(d.canonical_name)), 1, 1) NOT BETWEEN 'A' AND 'Z'")
        else:
            where.append("UPPER(TRIM(d.canonical_name)) LIKE ? || '%'")
            params.append(lt)
    dt = (drug_type or "all").strip().lower()
    if dt in ("single", "single_salt", "single_ingredient"):
        where.append("d.is_fdc = 0")
    elif dt == "fdc":
        where.append("d.is_fdc = 1")
    iu = (intended_use or "all").strip().upper()
    if iu and iu not in ("ALL", "ANY"):
        if iu == "HUMAN":
            where.append("UPPER(COALESCE(d.intended_use_summary, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')")
        elif iu == "VETERINARY":
            where.append("UPPER(COALESCE(d.intended_use_summary, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')")
        else:
            where.append("UPPER(COALESCE(d.intended_use_summary, 'UNSPECIFIED')) = ?")
            params.append(iu)

    with db.read_connection() as conn:
        total_all = conn.execute(
            "SELECT COUNT(*) AS c FROM drugs WHERE stable_uid IS NOT NULL AND COALESCE(total_records, 0) > 0"
        ).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT d.id AS drug_id,
                   d.stable_uid,
                   d.canonical_name AS drug_name,
                   d.canonical_name,
                   d.is_fdc,
                   d.ingredient_count,
                   d.brand_name,
                   d.total_records AS decision_count,
                   d.official_approval_count,
                   d.committee_rec_count,
                   d.prohibition_count,
                   d.restriction_count,
                   d.manufacturer_count,
                   d.earliest_event_date,
                   d.latest_event_date AS latest_meeting_date,
                   d.human_status,
                   d.veterinary_status,
                   d.intended_use_summary,
                   d.status_badges_json
            FROM drugs d
            WHERE {' AND '.join(where)}
            ORDER BY d.total_records DESC, LOWER(d.canonical_name) ASC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

    return {
        "total_unique_drugs": int(total_all),
        "returned": len(rows),
        "drugs": [dict(r) for r in rows],
    }


@router.get("/approvals/inferred")
def list_inferred_approvals(
    request: Request,
    signal: str = Query("all", description="all|official_approved|phase4_pms|phase3_cleared"),
    drug_type: str = Query("all", description="all|single_salt|fdc"),
    q: str = Query(""),
    committee: str | None = Query(None),
    intended_use: str = Query("all", description="all|HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED"),
    sort: str = Query("newest"),
    limit: int = Query(500, ge=1, le=2000),
):
    """List all indexed CDSCO records with Official Approved New Drug, Phase IV/PMS, or Phase III Cleared evidence."""
    return list_all_approval_evidence(
        request.app.state.db,
        signal_filter=signal,
        drug_type=drug_type,
        query=q,
        committee=committee,
        intended_use=intended_use,
        sort=sort,
        limit=limit,
    )


@router.get("/restrictions")
def list_regulatory_restrictions(
    request: Request,
    category: str = Query("all", description="all|banned_sale|restricted_use|schedule_control|adr_safety|committee_prohibition"),
    drug_type: str = Query("all", description="all|single_salt|fdc"),
    q: str = Query(""),
    intended_use: str | None = Query("all", description="all|HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED"),
    sort: str = Query("newest"),
    limit: int = Query(500, ge=1, le=2000),
):
    """List all official CDSCO Banned Drugs (Sec. 26A), Restricted FDCs, Schedule Controls, ADR Safety Directives, and Committee Prohibitions."""
    return list_all_restrictions(
        request.app.state.db,
        category=category,
        drug_type=drug_type,
        query=q,
        intended_use=intended_use,
        sort=sort,
        limit=limit,
    )


@router.get("/data-quality")
def get_data_quality_dashboard(request: Request):
    """Live database-derived V4 Data Quality, Extraction Audit, Identity & Source Coverage dashboard (Section 18).

    All metrics are queried directly from SQLite — zero hardcoded or placeholder counts.
    """
    from pathlib import Path
    from backend.config import APP_VERSION, PARSER_VERSION
    from backend.drug_intelligence.dictionary import DICTIONARY_VERSION

    db = request.app.state.db
    with db.read_connection() as conn:
        # 1. Archive & PDF Audit Coverage
        total_docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        extracted_docs = conn.execute("SELECT COUNT(*) FROM documents WHERE processing_status = 'extracted'").fetchone()[0]
        failed_docs = conn.execute("SELECT COUNT(*) FROM documents WHERE processing_status = 'failed'").fetchone()[0]
        scanned_docs = conn.execute("SELECT COUNT(*) FROM documents WHERE is_scanned = 1").fetchone()[0]
        local_pdf_paths = [
            r[0] for r in conn.execute("SELECT local_pdf_path FROM documents WHERE local_pdf_path IS NOT NULL AND local_pdf_path != ''").fetchall()
        ]
        local_pdfs_present = sum(1 for p in local_pdf_paths if Path(p).exists())

        audit_row = conn.execute(
            """
            SELECT COUNT(*) AS total_logged,
                   SUM(CASE WHEN audit_status = 'completed' THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN audit_status = 'failed' THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN audit_status = 'skipped_no_pdf' THEN 1 ELSE 0 END) AS skipped_no_pdf,
                   COALESCE(SUM(proposals_reconstructed), 0) AS proposals_reconstructed,
                   COALESCE(SUM(drug_names_recovered), 0) AS drug_names_recovered,
                   COALESCE(SUM(manufacturers_recovered), 0) AS manufacturers_recovered,
                   COALESCE(SUM(recommendations_repaired), 0) AS recommendations_repaired,
                   COALESCE(SUM(ocr_pages_count), 0) AS ocr_pages_count
            FROM v4_document_audit_log
            """
        ).fetchone()
        latest_run = conn.execute(
            "SELECT run_uid, status, started_at, completed_at, documents_total, documents_audited FROM v4_audit_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()

        # Source coverage by committee/source category
        source_rows = conn.execute(
            """
            SELECT COALESCE(c.code, 'OTHER') AS code,
                   COALESCE(c.name, 'Other') AS name,
                   COUNT(DISTINCT doc.id) AS documents,
                   SUM(CASE WHEN doc.processing_status = 'extracted' THEN 1 ELSE 0 END) AS extracted_documents,
                   (SELECT COUNT(*) FROM decisions d2
                    WHERE d2.committee_id = c.id
                      AND COALESCE(d2.record_validity, 'genuine_decision') = 'genuine_decision') AS genuine_decisions,
                   MIN(doc.meeting_date) AS earliest_date,
                   MAX(doc.meeting_date) AS latest_date
            FROM committees c
            LEFT JOIN documents doc ON doc.committee_id = c.id
            GROUP BY c.id
            HAVING documents > 0
            ORDER BY documents DESC
            """
        ).fetchall()

        # 2. Extraction Quality & Record Validity
        total_decisions = conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
        validity_map = {
            (r[0] or "genuine_decision"): int(r[1])
            for r in conn.execute("SELECT COALESCE(record_validity, 'genuine_decision'), COUNT(*) FROM decisions GROUP BY COALESCE(record_validity, 'genuine_decision')").fetchall()
        }
        mapping_map = {
            (r[0] or "unmapped"): int(r[1])
            for r in conn.execute("SELECT COALESCE(mapping_status, 'unmapped'), COUNT(*) FROM decisions GROUP BY COALESCE(mapping_status, 'unmapped')").fetchall()
        }
        recovery_map = {
            (r[0] or "none"): int(r[1])
            for r in conn.execute("SELECT COALESCE(recovery_classification, 'none'), COUNT(*) FROM decisions GROUP BY COALESCE(recovery_classification, 'none')").fetchall()
        }
        missing_drug_genuine = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision' AND (drug_name IS NULL OR TRIM(drug_name) = '')"
        ).fetchone()[0]
        missing_drug_all = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE drug_name IS NULL OR TRIM(drug_name) = ''"
        ).fetchone()[0]
        missing_mfr_genuine = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision' AND (manufacturer_name IS NULL OR TRIM(manufacturer_name) = '')"
        ).fetchone()[0]
        with_valid_mfr_genuine = conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision' AND manufacturer_id IS NOT NULL"
        ).fetchone()[0]

        # 3. Canonical Drug Identity & Manufacturer Quality
        active_drugs = conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND COALESCE(total_records, 0) > 0").fetchone()[0]
        active_single = conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND COALESCE(total_records, 0) > 0 AND is_fdc = 0").fetchone()[0]
        active_fdc = conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND COALESCE(total_records, 0) > 0 AND is_fdc = 1").fetchone()[0]
        ambiguous_drugs = conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND COALESCE(total_records, 0) > 0 AND is_ambiguous_mapping = 1").fetchone()[0]
        total_redirects = conn.execute("SELECT COUNT(*) FROM drug_id_redirects").fetchone()[0]

        mfr_total = conn.execute("SELECT COUNT(*) FROM manufacturers").fetchone()[0]
        mfr_valid = conn.execute("SELECT COUNT(*) FROM manufacturers WHERE COALESCE(entity_status, 'valid') = 'valid'").fetchone()[0]
        mfr_invalid = conn.execute("SELECT COUNT(*) FROM manufacturers WHERE COALESCE(entity_status, 'valid') != 'valid'").fetchone()[0]

        # 4. Component Roles
        comp_roles = {
            r[0]: int(r[1])
            for r in conn.execute("SELECT component_role, COUNT(*) FROM decision_components GROUP BY component_role ORDER BY COUNT(*) DESC").fetchall()
        }
        unresolved_comp_roles = conn.execute("SELECT COUNT(*) FROM decision_components WHERE role_review_required = 1").fetchone()[0]

        # 5. Intended Use & Regulatory Scope
        intended_use_map = {
            (r[0] or "UNSPECIFIED"): int(r[1])
            for r in conn.execute(
                "SELECT COALESCE(intended_use_category, 'UNSPECIFIED'), COUNT(*) FROM decisions WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision' GROUP BY COALESCE(intended_use_category, 'UNSPECIFIED')"
            ).fetchall()
        }
        scope_map = {
            (r[0] or "Other"): int(r[1])
            for r in conn.execute(
                "SELECT COALESCE(regulatory_scope_type, 'Other'), COUNT(*) FROM decisions WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision' GROUP BY COALESCE(regulatory_scope_type, 'Other') ORDER BY COUNT(*) DESC"
            ).fetchall()
        }

        # 6. Review Queue & Audit Trail
        rq_pending_cats = {
            (r[0] or "general_review"): int(r[1])
            for r in conn.execute("SELECT COALESCE(review_category, 'general_review'), COUNT(*) FROM review_queue WHERE status = 'pending' GROUP BY COALESCE(review_category, 'general_review') ORDER BY COUNT(*) DESC").fetchall()
        }
        rq_pending_total = sum(rq_pending_cats.values())
        rq_resolved_total = conn.execute("SELECT COUNT(*) FROM review_queue WHERE status != 'pending'").fetchone()[0]
        corrections_total = conn.execute("SELECT COUNT(*) FROM decision_corrections").fetchone()[0]
        provenance_total = conn.execute("SELECT COUNT(*) FROM field_provenance").fetchone()[0]

    genuine_total = validity_map.get("genuine_decision", 0)
    mapped_genuine = mapping_map.get("mapped", 0)
    mapped_pct = round((mapped_genuine / genuine_total) * 100.0, 1) if genuine_total else 0.0
    audit_completed = int(audit_row["completed"] or 0) if audit_row else 0
    audit_pct = round((audit_completed / total_docs) * 100.0, 1) if total_docs else 0.0

    return {
        "versions": {
            "app_version": APP_VERSION,
            "schema_version": "4.0.0",
            "parser_version": PARSER_VERSION,
            "dictionary_version": DICTIONARY_VERSION,
        },
        "archive_coverage": {
            "total_documents": int(total_docs),
            "extracted_documents": int(extracted_docs),
            "failed_documents": int(failed_docs),
            "local_pdfs_present": int(local_pdfs_present),
            "scanned_documents": int(scanned_docs),
            "documents_v4_audited": audit_completed,
            "audit_coverage_percent": audit_pct,
            "proposals_reconstructed": int(audit_row["proposals_reconstructed"] or 0) if audit_row else 0,
            "ocr_pages_processed": int(audit_row["ocr_pages_count"] or 0) if audit_row else 0,
            "latest_audit_run": dict(latest_run) if latest_run else None,
            "sources": [dict(r) for r in source_rows],
        },
        "extraction_quality": {
            "total_decision_rows": int(total_decisions),
            "genuine_decisions": int(genuine_total),
            "record_validity_breakdown": validity_map,
            "recovery_classification_breakdown": recovery_map,
            "missing_drug_name_genuine": int(missing_drug_genuine),
            "missing_drug_name_all_rows": int(missing_drug_all),
            "v4_drug_names_recovered": int(audit_row["drug_names_recovered"] or 0) if audit_row else 0,
            "v4_manufacturers_recovered": int(audit_row["manufacturers_recovered"] or 0) if audit_row else 0,
            "v4_recommendations_repaired": int(audit_row["recommendations_repaired"] or 0) if audit_row else 0,
            "genuine_with_valid_manufacturer": int(with_valid_mfr_genuine),
            "genuine_missing_manufacturer": int(missing_mfr_genuine),
            "corrections_logged": int(corrections_total),
            "provenance_entries": int(provenance_total),
        },
        "canonical_identity": {
            "active_canonical_drugs": int(active_drugs),
            "single_ingredient_drugs": int(active_single),
            "fdc_drugs": int(active_fdc),
            "ambiguous_drugs": int(ambiguous_drugs),
            "canonical_redirects": int(total_redirects),
            "mapping_status_breakdown": mapping_map,
            "cleanly_mapped_percent_of_genuine": mapped_pct,
            "manufacturers_total": int(mfr_total),
            "manufacturers_valid": int(mfr_valid),
            "manufacturers_invalid_flagged": int(mfr_invalid),
        },
        "component_roles": {
            "counts_by_role": comp_roles,
            "unresolved_role_flags": int(unresolved_comp_roles),
        },
        "intended_use": intended_use_map,
        "regulatory_scope": scope_map,
        "review_queue": {
            "pending_total": int(rq_pending_total),
            "resolved_total": int(rq_resolved_total),
            "pending_by_category": rq_pending_cats,
        },
        "known_limitations": [
            "Absence of a drug in this local archive does not prove non-approval or prohibition in India.",
            "Historical state licensing authority approvals, pre-digitization approvals, and Sugam/Drugs@CDSCO entries not published in scraped PDF lists are outside archive scope.",
            "Scanned or image-only legacy PDFs without clean digital text require OCR or manual source PDF inspection.",
            "Substances with context-dependent roles (such as EDTA in Ceftriaxone + Sulbactam + EDTA) remain flagged for human review where the CDSCO source PDF omits explicit role designation.",
        ],
    }


@router.get("/data-quality/drilldown")
def get_data_quality_drilldown(
    request: Request,
    metric: str = Query("unresolved", description="unresolved|ambiguous|unresolved_component_role|recovered_v4|header_artifact|duplicate_extraction|continuation_row|veterinary|missing_manufacturer"),
    limit: int = Query(100, ge=1, le=300),
):
    """Clickable drilldown records for any V4 Data Quality & Coverage metric."""
    db = request.app.state.db
    with db.read_connection() as conn:
        if metric == "unresolved_component_role":
            rows = conn.execute(
                """
                SELECT d.id AS decision_id, d.document_id, d.drug_name, d.manufacturer_name,
                       d.committee_name, d.meeting_date, d.source_page_number,
                       d.original_pdf_url, d.record_validity, d.mapping_status,
                       cd.stable_uid AS canonical_drug_uid,
                       dc.canonical_component_name || ' (' || dc.component_role || ' · ' || dc.role_confidence || '): ' || COALESCE(dc.role_evidence, '') AS detail_note
                FROM decision_components dc
                JOIN decisions d ON d.id = dc.decision_id
                LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
                WHERE dc.role_review_required = 1
                ORDER BY d.meeting_date DESC, d.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return {"metric": metric, "total": len(rows), "records": [dict(r) for r in rows]}

        where_map = {
            "unresolved": "d.record_validity = 'unresolved_fragment'",
            "ambiguous": "COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision' AND d.mapping_status = 'ambiguous'",
            "recovered_v4": "d.recovery_classification = 'recovered_from_v4_layout_pdf'",
            "header_artifact": "d.record_validity IN ('header_artifact', 'empty_placeholder', 'attendance_statement')",
            "duplicate_extraction": "d.record_validity = 'duplicate_extraction'",
            "continuation_row": "d.record_validity = 'continuation_row'",
            "veterinary": "COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision' AND d.intended_use_category IN ('VETERINARY', 'HUMAN_AND_VETERINARY')",
            "missing_manufacturer": "COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision' AND d.manufacturer_id IS NULL",
        }
        where_sql = where_map.get(metric, where_map["unresolved"])
        rows = conn.execute(
            f"""
            SELECT d.id AS decision_id, d.document_id, d.drug_name, d.manufacturer_name,
                   d.committee_name, d.meeting_date, d.source_page_number,
                   d.original_pdf_url, d.record_validity, d.mapping_status,
                   d.recovery_classification, d.recovery_reason AS detail_note,
                   cd.stable_uid AS canonical_drug_uid
            FROM decisions d
            LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
            WHERE {where_sql}
            ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END, d.meeting_date DESC, d.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return {"metric": metric, "total": len(rows), "records": [dict(r) for r in rows]}
