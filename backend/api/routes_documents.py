"""Document library, local PDF streaming, and manual official CDSCO PDF ingestion routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/documents", tags=["documents"])


class IngestUrlPayload(BaseModel):
    url: str = Field(..., description="Official CDSCO/MoHFW PDF URL")
    committee_code: str = Field("SEC")
    title_hint: str = Field("")


@router.get("")
def list_documents(
    request: Request,
    q: str = Query(""),
    committee: str | None = Query(None),
    subdivision: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    pub_from: str | None = Query(None),
    pub_to: str | None = Query(None),
    processing_status: str | None = Query(None),
    intended_use: str | None = Query(None, description="all|HUMAN|VETERINARY|HUMAN_AND_VETERINARY|UNSPECIFIED"),
    sort: str = Query("newest"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    db = request.app.state.db
    where: list[str] = ["1=1"]
    params: list[Any] = []

    if q.strip():
        where.append("(LOWER(d.title) LIKE '%' || LOWER(?) || '%' OR LOWER(COALESCE(d.meeting_number,'')) LIKE '%' || LOWER(?) || '%')")
        params.extend([q.strip(), q.strip()])
    if committee:
        where.append("(LOWER(c.code) = LOWER(?) OR LOWER(c.name) LIKE '%' || LOWER(?) || '%')")
        params.extend([committee, committee])
    if subdivision:
        where.append("LOWER(COALESCE(s.name, '')) LIKE '%' || LOWER(?) || '%'")
        params.append(subdivision)
    if date_from:
        where.append("d.meeting_date >= ?")
        params.append(date_from)
    if date_to:
        where.append("d.meeting_date <= ?")
        params.append(date_to)
    if pub_from:
        where.append("d.publication_date >= ?")
        params.append(pub_from)
    if pub_to:
        where.append("d.publication_date <= ?")
        params.append(pub_to)
    if processing_status:
        where.append("d.processing_status = ?")
        params.append(processing_status)
    iu = (intended_use or "").strip().upper()
    if iu and iu not in ("ALL", "ANY"):
        if iu == "HUMAN":
            where.append("UPPER(COALESCE(d.intended_use_summary, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')")
        elif iu == "VETERINARY":
            where.append("UPPER(COALESCE(d.intended_use_summary, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')")
        else:
            where.append("UPPER(COALESCE(d.intended_use_summary, 'UNSPECIFIED')) = ?")
            params.append(iu)

    order = "ASC" if sort == "oldest" else "DESC"
    with db.read_connection() as conn:
        total = conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM documents d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN committee_subdivisions s ON s.id = d.subdivision_id
            WHERE {' AND '.join(where)}
            """,
            params,
        ).fetchone()["cnt"]

        rows = conn.execute(
            f"""
            SELECT d.*, c.code AS committee_code, c.name AS committee_name,
                   s.name AS subdivision_name,
                   (SELECT COUNT(*) FROM document_versions dv WHERE dv.document_id = d.id) AS version_count
            FROM documents d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN committee_subdivisions s ON s.id = d.subdivision_id
            WHERE {' AND '.join(where)}
            ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END,
                     d.meeting_date {order}, d.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

        docs = []
        for r in rows:
            item = dict(r)
            lp = item.get("local_pdf_path")
            item["local_pdf_available"] = bool(lp and Path(lp).exists())
            docs.append(item)

    return {"total": int(total), "documents": docs}


@router.get("/{document_id}/pdf")
def serve_local_pdf(request: Request, document_id: int):
    db = request.app.state.db
    with db.read_connection() as conn:
        row = conn.execute(
            "SELECT title, local_pdf_path FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Document not found")
        lp = row["local_pdf_path"]
        if not lp or not Path(lp).exists():
            raise HTTPException(status_code=404, detail="Local PDF copy is not available on disk.")
        return FileResponse(
            path=str(lp),
            media_type="application/pdf",
            filename=Path(lp).name,
        )


@router.post("/ingest-url")
def ingest_official_url(request: Request, payload: IngestUrlPayload):
    worker = request.app.state.worker
    try:
        result = worker.ingest_official_pdf_url(
            url=payload.url,
            committee_code=payload.committee_code,
            title_hint=payload.title_hint,
        )
        return {
            "status": "ingested",
            "notice": "Document imported and marked Pending Review. External/newly imported records require independent verification.",
            "result": result,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/{document_id}/extract")
def extract_single_document_now(request: Request, document_id: int):
    """Immediately download and extract a single discovered CDSCO PDF on demand."""
    worker = request.app.state.worker
    summary = worker.process_discovered_documents(document_ids=[document_id], limit=1)
    return {"status": "ok", "summary": summary}


@router.post("/ingest-samples")
def ingest_samples(request: Request):
    worker = request.app.state.worker
    results = worker.ingest_sample_pdfs()
    return {"status": "ok", "results": results}
