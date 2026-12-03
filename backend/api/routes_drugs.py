"""Drug-Centric API Routes: Unique Drug Search, A-Z Directory, Dedicated Monograph & Multi-Format Exports."""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

from backend.drug_intelligence.monograph_service import (
    export_drug_monograph_csv,
    export_drug_monograph_html,
    export_drug_monograph_xlsx,
    get_drug_monograph,
)
from backend.search.unified_search import UnifiedSearchService

router = APIRouter(prefix="/api", tags=["drugs"])


def _safe_filename(name: str, fallback: str = "drug_monograph") -> str:
    clean = re.sub(r"[^A-Za-z0-9._\-]+", "_", (name or "").strip()).strip("_")
    return (clean[:70] or fallback)


@router.get("/search/drugs")
@router.get("/drugs/search")
def search_unique_drugs(
    request: Request,
    q: str = Query("", description="Drug, ingredient, FDC (A + B), manufacturer, or keyword"),
    mode: str = Query("auto"),
    committee: str | None = Query(None),
    subdivision: str | None = Query(None),
    manufacturer: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    classification: str | None = Query(None),
    proposal_type: str | None = Query(None),
    verification_status: str | None = Query(None),
    data_layer: str | None = Query(None),
    intended_use: str | None = Query(None, description="All | HUMAN | VETERINARY | HUMAN_AND_VETERINARY | UNSPECIFIED"),
    drug_type: str | None = Query(None, description="all | single | fdc"),
    sort: str = Query("relevance", description="relevance | newest | oldest | alpha | records"),
    exact_literal: bool = Query(False, description="Skip fuzzy/prefix correction and search literal wording"),
    confirm_normalized: bool = Query(False),
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Unified V3 Drug-Centric & Multi-Entity Search preserving strict FDC matching and fuzzy typo tolerance."""
    svc = UnifiedSearchService(request.app.state.db)
    return svc.search_unified(
        query=q,
        mode=mode,
        committee=committee,
        subdivision=subdivision,
        manufacturer=manufacturer,
        date_from=date_from,
        date_to=date_to,
        classification=classification,
        intended_use=intended_use,
        drug_type=drug_type,
        sort=sort,
        exact_literal=exact_literal,
        confirm_normalized=confirm_normalized,
        limit=limit,
        offset=offset,
    )


@router.get("/drugs/az")
def list_drugs_az(
    request: Request,
    letter: str = Query("", description="Starting letter A-Z, '0-9', or empty for all"),
    q: str = Query("", description="Filter canonical drug name or alias"),
    drug_type: str = Query("all", description="all | single | fdc"),
    intended_use: str = Query("all", description="all | HUMAN | VETERINARY | HUMAN_AND_VETERINARY | UNSPECIFIED"),
    status: str = Query("all", description="Optional badge label substring e.g. Approval Documented, Prohibition"),
    sort: str = Query("alpha", description="alpha | records | newest"),
    limit: int = Query(120, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Canonical Drug A-Z Directory returning unique consolidated drug cards."""
    db = request.app.state.db
    where = ["d.stable_uid IS NOT NULL", "COALESCE(d.total_records, 0) > 0"]
    params: list[Any] = []

    lt = (letter or "").strip().upper()
    if lt == "0-9":
        where.append("SUBSTR(TRIM(d.canonical_name), 1, 1) BETWEEN '0' AND '9'")
    elif len(lt) == 1 and lt.isalpha():
        where.append("UPPER(SUBSTR(TRIM(d.canonical_name), 1, 1)) = ?")
        params.append(lt)

    qn = (q or "").strip().lower()
    if qn:
        where.append(
            "(LOWER(d.canonical_name) LIKE '%' || ? || '%' "
            "OR LOWER(COALESCE(d.composition_signature,'')) LIKE '%' || ? || '%' "
            "OR EXISTS (SELECT 1 FROM drug_aliases da WHERE da.drug_id = d.id AND LOWER(da.alias_name) LIKE '%' || ? || '%'))"
        )
        params.extend([qn, qn, qn])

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

    st = (status or "all").strip().lower()
    if st and st != "all":
        where.append("LOWER(COALESCE(d.status_badges_json, '')) LIKE '%' || ? || '%'")
        params.append(st)

    if sort == "records":
        order_sql = "d.total_records DESC, LOWER(d.canonical_name) ASC"
    elif sort == "newest":
        order_sql = "CASE WHEN d.latest_event_date IS NULL OR d.latest_event_date = '' THEN 1 ELSE 0 END, d.latest_event_date DESC, d.total_records DESC"
    else:
        order_sql = "LOWER(d.canonical_name) ASC"

    with db.read_connection() as conn:
        tot_row = conn.execute(
            f"SELECT COUNT(*) AS cnt, COALESCE(SUM(d.total_records), 0) AS recs FROM drugs d WHERE {' AND '.join(where)}",
            params,
        ).fetchone()
        total_drugs = int(tot_row["cnt"] or 0)
        total_records = int(tot_row["recs"] or 0)

        rows = conn.execute(
            f"SELECT d.* FROM drugs d WHERE {' AND '.join(where)} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()

        # Letter index counts (respecting drug_type and intended_use)
        letter_where = [w for w in where if "SUBSTR" not in w]
        # Re-build letter params cleanly
        l_params: list[Any] = []
        if qn:
            l_params.extend([qn, qn, qn])
        if iu and iu not in ("ALL", "ANY", "HUMAN", "VETERINARY"):
            l_params.append(iu)
        if st and st != "all":
            l_params.append(st)

        letter_counts_rows = conn.execute(
            f"""
            SELECT UPPER(SUBSTR(TRIM(d.canonical_name), 1, 1)) AS ch, COUNT(*) AS cnt
            FROM drugs d
            WHERE {' AND '.join(letter_where)}
            GROUP BY ch
            """,
            l_params,
        ).fetchall()
        letter_counts: dict[str, int] = {}
        for lr in letter_counts_rows:
            ch = (lr["ch"] or "").upper()
            if ch.isalpha():
                letter_counts[ch] = letter_counts.get(ch, 0) + int(lr["cnt"])
            elif ch.isdigit():
                letter_counts["0-9"] = letter_counts.get("0-9", 0) + int(lr["cnt"])

    drugs: list[dict[str, Any]] = []
    for dr in rows:
        d = dict(dr)
        badges = []
        try:
            badges = json.loads(d["status_badges_json"]) if d.get("status_badges_json") else []
        except Exception:
            badges = []
        ing_count = int(d.get("ingredient_count") or 1)
        is_fdc = bool(d.get("is_fdc")) or ing_count >= 2
        drugs.append(
            {
                "drug_id": int(d["id"]),
                "stable_uid": d.get("stable_uid") or f"CDSCO-DRUG-{int(d['id']):06d}",
                "canonical_name": d.get("canonical_name"),
                "is_fdc": is_fdc,
                "drug_type": "FDC" if is_fdc else "Single Ingredient",
                "ingredient_count": ing_count,
                "status_badges": badges,
                "badge_labels": [b.get("label", "") for b in badges if isinstance(b, dict)],
                "human_status": d.get("human_status") or "No records",
                "veterinary_status": d.get("veterinary_status") or "No records",
                "intended_use_summary": d.get("intended_use_summary") or "UNSPECIFIED",
                "total_records": int(d.get("total_records") or 0),
                "official_approval_count": int(d.get("official_approval_count") or 0),
                "committee_recommendation_count": int(d.get("committee_rec_count") or 0),
                "rejection_count": int(d.get("rejection_count") or 0),
                "prohibition_count": int(d.get("prohibition_count") or 0),
                "restriction_count": int(d.get("restriction_count") or 0),
                "manufacturer_count": int(d.get("manufacturer_count") or 0),
                "earliest_event_date": d.get("earliest_event_date"),
                "latest_event_date": d.get("latest_event_date"),
                "latest_committee_recommendation": d.get("latest_committee_rec"),
                "monograph_url": f"/drugs/{d.get('stable_uid') or d['id']}",
            }
        )

    return {
        "total": total_drugs,
        "total_regulatory_records": total_records,
        "drugs": drugs,
        "letter_counts": letter_counts,
    }


@router.get("/drugs/{drug_id}")
def get_drug_monograph_endpoint(
    request: Request,
    drug_id: str,
    intended_use: str | None = Query(None, description="all | HUMAN | VETERINARY | HUMAN_AND_VETERINARY | UNSPECIFIED"),
    manufacturer: str | None = Query(None, description="Optional manufacturer filter"),
    timeline_sort: str = Query("newest", description="newest | oldest"),
) -> dict[str, Any]:
    """Return the complete 9-section Dedicated Regulatory Drug Monograph."""
    with request.app.state.db.read_connection() as conn:
        monograph = get_drug_monograph(
            conn,
            drug_id,
            intended_use=intended_use,
            manufacturer=manufacturer,
            timeline_sort=timeline_sort,
        )
    if not monograph:
        raise HTTPException(status_code=404, detail=f"Canonical drug not found: {drug_id}")
    return monograph


@router.get("/drugs/{drug_id}/export/xlsx")
def export_drug_xlsx(
    request: Request,
    drug_id: str,
    intended_use: str | None = Query(None),
    manufacturer: str | None = Query(None),
    timeline_sort: str = Query("newest"),
) -> Response:
    """Download the 9-sheet Dedicated Regulatory Drug Monograph Excel Workbook."""
    with request.app.state.db.read_connection() as conn:
        monograph = get_drug_monograph(
            conn,
            drug_id,
            intended_use=intended_use,
            manufacturer=manufacturer,
            timeline_sort=timeline_sort,
        )
    if not monograph:
        raise HTTPException(status_code=404, detail=f"Canonical drug not found: {drug_id}")
    data = export_drug_monograph_xlsx(monograph)
    fname = _safe_filename(monograph["identity"]["canonical_name"]) + "_CDSCO_Monograph.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/drugs/{drug_id}/export/csv")
def export_drug_csv(
    request: Request,
    drug_id: str,
    intended_use: str | None = Query(None),
    manufacturer: str | None = Query(None),
) -> Response:
    """Download all consolidated regulatory records of a canonical drug as CSV."""
    with request.app.state.db.read_connection() as conn:
        monograph = get_drug_monograph(
            conn,
            drug_id,
            intended_use=intended_use,
            manufacturer=manufacturer,
        )
    if not monograph:
        raise HTTPException(status_code=404, detail=f"Canonical drug not found: {drug_id}")
    data = export_drug_monograph_csv(monograph)
    fname = _safe_filename(monograph["identity"]["canonical_name"]) + "_CDSCO_Monograph.csv"
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/drugs/{drug_id}/export/html")
def export_drug_html(
    request: Request,
    drug_id: str,
    intended_use: str | None = Query(None),
    manufacturer: str | None = Query(None),
) -> HTMLResponse:
    """Open or print a clean, self-contained HTML Regulatory Drug Monograph."""
    with request.app.state.db.read_connection() as conn:
        monograph = get_drug_monograph(
            conn,
            drug_id,
            intended_use=intended_use,
            manufacturer=manufacturer,
        )
    if not monograph:
        raise HTTPException(status_code=404, detail=f"Canonical drug not found: {drug_id}")
    return HTMLResponse(content=export_drug_monograph_html(monograph))
