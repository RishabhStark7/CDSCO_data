"""Overview KPIs, charts, committee explorer, historical coverage, and manufacturer analytics routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from backend.search.approval_intelligence import list_all_approval_evidence
from backend.search.restriction_intelligence import list_all_restrictions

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
    limit: int = Query(100, ge=1, le=500),
):
    db = request.app.state.db
    with db.read_connection() as conn:
        where = "WHERE LOWER(m.canonical_name) LIKE '%' || LOWER(?) || '%'" if q.strip() else ""
        params = [q.strip()] if q.strip() else []
        rows = conn.execute(
            f"""
            SELECT m.id, m.canonical_name, m.location,
                   COUNT(d.id) AS decision_count,
                   MAX(d.meeting_date) AS latest_meeting_date,
                   GROUP_CONCAT(DISTINCT d.committee_name) AS committees
            FROM manufacturers m
            LEFT JOIN decisions d ON d.manufacturer_id = m.id
            {where}
            GROUP BY m.id
            ORDER BY decision_count DESC, m.canonical_name ASC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
    return {"total": len(rows), "manufacturers": [dict(r) for r in rows]}


@router.get("/drugs")
def list_all_drugs(
    request: Request,
    q: str = Query(""),
    letter: str = Query("", description="Optional A-Z initial letter filter"),
    limit: int = Query(500, ge=1, le=2000),
):
    """Return all indexed drugs/products in the database for featured browsing & search."""
    db = request.app.state.db
    where = ["d.drug_name IS NOT NULL", "TRIM(d.drug_name) != ''"]
    params: list = []

    if q.strip():
        where.append("(LOWER(d.drug_name) LIKE '%' || LOWER(?) || '%' OR LOWER(COALESCE(d.active_ingredients_text,'')) LIKE '%' || LOWER(?) || '%')")
        params.extend([q.strip(), q.strip()])
    if letter.strip() and len(letter.strip()) == 1:
        lt = letter.strip().upper()
        if lt == "#":
            where.append("SUBSTR(UPPER(TRIM(d.drug_name)), 1, 1) NOT BETWEEN 'A' AND 'Z'")
        else:
            where.append("UPPER(TRIM(d.drug_name)) LIKE ? || '%'")
            params.append(lt)

    with db.read_connection() as conn:
        total_all = conn.execute(
            "SELECT COUNT(DISTINCT LOWER(TRIM(drug_name))) AS c FROM decisions WHERE drug_name IS NOT NULL AND TRIM(drug_name) != ''"
        ).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT TRIM(d.drug_name) AS drug_name,
                   MAX(d.is_fdc) AS is_fdc,
                   MAX(d.brand_name) AS brand_name,
                   COUNT(d.id) AS decision_count,
                   COUNT(DISTINCT d.manufacturer_id) AS manufacturer_count,
                   MAX(d.meeting_date) AS latest_meeting_date,
                   GROUP_CONCAT(DISTINCT c.code) AS committees
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            WHERE {' AND '.join(where)}
            GROUP BY LOWER(TRIM(d.drug_name))
            ORDER BY decision_count DESC, LOWER(TRIM(d.drug_name)) ASC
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
        sort=sort,
        limit=limit,
    )


@router.get("/restrictions")
def list_regulatory_restrictions(
    request: Request,
    category: str = Query("all", description="all|banned_sale|restricted_use|schedule_control|adr_safety|committee_prohibition"),
    drug_type: str = Query("all", description="all|single_salt|fdc"),
    q: str = Query(""),
    sort: str = Query("newest"),
    limit: int = Query(500, ge=1, le=2000),
):
    """List all official CDSCO Banned Drugs (Sec. 26A), Restricted FDCs, Schedule Controls, ADR Safety Directives, and Committee Prohibitions."""
    return list_all_restrictions(
        request.app.state.db,
        category=category,
        drug_type=drug_type,
        query=q,
        sort=sort,
        limit=limit,
    )
