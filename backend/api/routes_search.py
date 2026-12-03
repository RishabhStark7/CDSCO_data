"""Search, autocomplete, filter metadata, and external web search routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from backend.config import CONTROLLED_CLASSIFICATIONS
from backend.search.engine import RegulatorySearchEngine
from backend.search.external import build_external_search_links
from backend.search.unified_search import UnifiedSearchService

router = APIRouter(prefix="/api", tags=["search"])


@router.get("/search")
def search_decisions(
    request: Request,
    q: str = Query("", description="Search query (drug, salt, FDC, manufacturer, etc.)"),
    mode: str = Query("auto", description="auto|drug|exact_fdc|manufacturer|brand|committee|application_number|full_text"),
    committee: str | None = Query(None),
    subdivision: str | None = Query(None),
    manufacturer: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    classification: str | None = Query(None),
    proposal_type: str | None = Query(None),
    verification_status: str | None = Query(None),
    data_layer: str | None = Query(None),
    intended_use: str | None = Query(None, description="all|HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED"),
    drug_type: str | None = Query(None, description="all|single|fdc"),
    sort: str = Query("newest", description="newest|oldest"),
    confirm_normalized: bool = Query(False),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
):
    engine = RegulatorySearchEngine(request.app.state.db)
    return engine.search(
        query=q,
        mode=mode,
        committee=committee,
        subdivision=subdivision,
        manufacturer=manufacturer,
        date_from=date_from,
        date_to=date_to,
        classification=classification,
        proposal_type=proposal_type,
        verification_status=verification_status,
        data_layer=data_layer,
        intended_use=intended_use,
        drug_type=drug_type,
        sort=sort,
        confirm_normalized=confirm_normalized,
        limit=limit,
        offset=offset,
    )


@router.get("/autocomplete")
def autocomplete(
    request: Request,
    q: str = Query("", min_length=1),
    category: str = Query("all"),
    limit: int = Query(12, ge=1, le=30),
):
    svc = UnifiedSearchService(request.app.state.db)
    return {"suggestions": svc.autocomplete(prefix=q, category=category, limit=limit)}


@router.get("/external-search")
def external_search_links(
    q: str = Query(...),
    ingredients: str | None = Query(None, description="Optional comma-separated identified ingredients"),
):
    ing_list = [i.strip() for i in ingredients.split(",") if i.strip()] if ingredients else None
    return build_external_search_links(original_query=q, identified_ingredients=ing_list)


@router.get("/filters/options")
def filter_options(request: Request):
    db = request.app.state.db
    with db.read_connection() as conn:
        committees = [
            dict(r)
            for r in conn.execute("SELECT id, code, name FROM committees ORDER BY name").fetchall()
        ]
        subdivisions = [
            dict(r)
            for r in conn.execute(
                """
                SELECT s.id, s.name, c.code AS committee_code
                FROM committee_subdivisions s
                JOIN committees c ON c.id = s.committee_id
                ORDER BY s.name
                """
            ).fetchall()
        ]
        manufacturers = [
            r["canonical_name"]
            for r in conn.execute(
                "SELECT canonical_name FROM manufacturers ORDER BY canonical_name LIMIT 300"
            ).fetchall()
        ]
        proposal_types = [
            r["proposal_type"]
            for r in conn.execute(
                "SELECT DISTINCT proposal_type FROM decisions WHERE proposal_type IS NOT NULL ORDER BY proposal_type"
            ).fetchall()
        ]
    return {
        "committees": committees,
        "subdivisions": subdivisions,
        "manufacturers": manufacturers,
        "classifications": list(CONTROLLED_CLASSIFICATIONS),
        "proposal_types": proposal_types,
        "verification_statuses": ["Verified", "Pending Review", "Manually Corrected", "Unverified"],
        "data_layers": [
            {"value": "shared_verified", "label": "Shared Verified Dataset"},
            {"value": "local_extracted", "label": "Local Extracted Records"},
            {"value": "pending_review", "label": "Pending Review Records"},
        ],
    }
