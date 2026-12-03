"""Excel (openpyxl) and CSV (pandas) export endpoints preserving exact recommendations and PDF URLs."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

import pandas as pd
from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from backend.search.approval_intelligence import list_all_approval_evidence
from backend.search.engine import RegulatorySearchEngine
from backend.search.restriction_intelligence import list_all_restrictions

router = APIRouter(prefix="/api/export", tags=["export"])

EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("canonical_drug_uid", "Canonical Drug ID"),
    ("canonical_drug_name", "Canonical Drug / FDC"),
    ("stable_uid", "Decision ID"),
    ("intended_use_category", "Intended Use"),
    ("target_species", "Target Species"),
    ("intended_use_evidence", "Intended Use Evidence"),
    ("meeting_date", "Meeting Date"),
    ("publication_date", "Publication Date"),
    ("committee_name", "Committee"),
    ("subdivision_name", "SEC Subdivision"),
    ("meeting_number", "Meeting No."),
    ("agenda_number", "Agenda / S.No."),
    ("cdsco_division", "CDSCO Division"),
    ("application_number", "Application / File No."),
    ("drug_name", "Drug / Product"),
    ("active_ingredients_text", "Active Ingredients"),
    ("fdc_composition", "FDC Composition"),
    ("brand_name", "Brand Name"),
    ("manufacturer_name", "Manufacturer / Applicant"),
    ("strength", "Strength"),
    ("dosage_form", "Dosage Form"),
    ("route", "Route"),
    ("proposal_type", "Proposal Type"),
    ("proposal_description", "Proposal Description"),
    ("decision_classification", "Decision Classification"),
    ("recommendation_summary", "Recommendation Summary"),
    ("exact_recommendation", "Exact Committee Recommendation"),
    ("conditions", "Conditions"),
    ("final_regulatory_action", "Final Regulatory Action"),
    ("verified_regulatory_status", "Verified Regulatory Status"),
    ("supporting_evidence", "Supporting Evidence"),
    ("original_pdf_url", "Original CDSCO PDF URL"),
    ("source_page_number", "Source Page No."),
    ("extraction_confidence", "Extraction Confidence"),
    ("verification_status", "Verification Status"),
    ("data_layer", "Data Layer"),
]


def _fetch_export_rows(
    request: Request,
    q: str,
    mode: str,
    committee: str | None,
    subdivision: str | None,
    manufacturer: str | None,
    date_from: str | None,
    date_to: str | None,
    classification: str | None,
    intended_use: str | None,
    sort: str,
    confirm_normalized: bool,
) -> list[dict[str, Any]]:
    engine = RegulatorySearchEngine(request.app.state.db)
    res = engine.search(
        query=q,
        mode=mode,
        committee=committee,
        subdivision=subdivision,
        manufacturer=manufacturer,
        date_from=date_from,
        date_to=date_to,
        classification=classification,
        intended_use=intended_use,
        sort=sort,
        confirm_normalized=confirm_normalized,
        limit=10000,
        offset=0,
    )
    rows: list[dict[str, Any]] = []
    for item in res.get("results", []):
        rows.append({label: item.get(key) for key, label in EXPORT_COLUMNS})
    return rows


@router.get("/csv")
def export_csv(
    request: Request,
    q: str = Query(""),
    mode: str = Query("auto"),
    committee: str | None = Query(None),
    subdivision: str | None = Query(None),
    manufacturer: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    classification: str | None = Query(None),
    intended_use: str | None = Query(None),
    sort: str = Query("newest"),
    confirm_normalized: bool = Query(False),
):
    rows = _fetch_export_rows(
        request, q, mode, committee, subdivision, manufacturer, date_from, date_to, classification, intended_use, sort, confirm_normalized
    )
    df = pd.DataFrame(rows, columns=[label for _, label in EXPORT_COLUMNS])
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    # UTF-8 with BOM ensures clean rendering in Windows Excel
    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cdsco_regulatory_export_{stamp}.csv"'},
    )


@router.get("/xlsx")
def export_xlsx(
    request: Request,
    q: str = Query(""),
    mode: str = Query("auto"),
    committee: str | None = Query(None),
    subdivision: str | None = Query(None),
    manufacturer: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    classification: str | None = Query(None),
    intended_use: str | None = Query(None),
    sort: str = Query("newest"),
    confirm_normalized: bool = Query(False),
):
    rows = _fetch_export_rows(
        request, q, mode, committee, subdivision, manufacturer, date_from, date_to, classification, intended_use, sort, confirm_normalized
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "CDSCO Decisions"

    headers = [label for _, label in EXPORT_COLUMNS]
    ws.append(headers)

    header_fill = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)

    for r in rows:
        ws.append([r.get(h) if r.get(h) is not None else "" for h in headers])

    # Format widths and wrap text for readability
    wide_cols = {"Exact Committee Recommendation", "Recommendation Summary", "Proposal Description", "Conditions", "Original CDSCO PDF URL"}
    for col_idx, h in enumerate(headers, start=1):
        col_letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[col_letter].width = 48 if h in wide_cols else 20
        for row_idx in range(2, ws.max_row + 1):
            ws.cell(row=row_idx, column=col_idx).alignment = Alignment(vertical="top", wrap_text=True)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    # Metadata sheet
    meta_ws = wb.create_sheet("Export Metadata")
    meta_ws.append(["Field", "Value"])
    meta_ws.append(["Generated At", datetime.now().isoformat()])
    meta_ws.append(["Query", q or "(All / Filtered Master Dataset)"])
    meta_ws.append(["Mode", mode])
    meta_ws.append(["Committee Filter", committee or "All"])
    meta_ws.append(["Subdivision Filter", subdivision or "All"])
    meta_ws.append(["Manufacturer Filter", manufacturer or "All"])
    meta_ws.append(["Records Exported", len(rows)])
    meta_ws.append([
        "Regulatory Notice",
        "Committee recommendations do not automatically establish final CDSCO approvals or legally effective bans unless independently verified.",
    ])

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="cdsco_regulatory_export_{stamp}.xlsx"'},
    )


@router.get("/approved/xlsx")
def export_approved_signals_xlsx(
    request: Request,
    signal: str = Query("all"),
    drug_type: str = Query("all"),
    q: str = Query(""),
    committee: str | None = Query(None),
    intended_use: str = Query("all"),
):
    data = list_all_approval_evidence(
        request.app.state.db, signal_filter=signal, drug_type=drug_type, query=q, committee=committee, intended_use=intended_use, limit=10000
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Approved Drugs"
    headers = [
        "Approval / Meeting Date",
        "Source / Committee",
        "Type (Single Salt / FDC)",
        "Intended Use",
        "Target Species",
        "Drug / Salt",
        "Active Ingredients",
        "Strength / Dosage",
        "Manufacturer",
        "Approval Basis",
        "Evidence / Indication",
        "Exact Record Text",
        "Original CDSCO PDF URL",
        "Page No.",
    ]
    ws.append(headers)
    header_fill = PatternFill(start_color="171717", end_color="171717", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    for r in data["results"]:
        sig = r.get("approval_signal") or {}
        ws.append([
            r.get("meeting_date") or "",
            r.get("committee_name") or "",
            sig.get("drug_type_label") or ("FDC" if r.get("is_fdc") else "Single Salt"),
            r.get("intended_use_category") or "UNSPECIFIED",
            r.get("target_species") or "",
            r.get("drug_name") or "",
            r.get("active_ingredients_text") or "",
            " ".join(x for x in (r.get("strength"), r.get("dosage_form")) if x),
            r.get("manufacturer_name") or "",
            sig.get("approval_basis") or "",
            sig.get("evidence_excerpt") or "",
            r.get("exact_recommendation") or "",
            r.get("original_pdf_url") or "",
            r.get("source_page_number") or "",
        ])

    for col_idx, h in enumerate(headers, start=1):
        col_letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[col_letter].width = 44 if h in ("Evidence / Indication", "Exact Record Text", "Original CDSCO PDF URL") else 22
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="cdsco_approved_drugs_{stamp}.xlsx"'},
    )


@router.get("/restrictions/xlsx")
def export_restrictions_xlsx(
    request: Request,
    category: str = Query("all"),
    drug_type: str = Query("all"),
    q: str = Query(""),
    intended_use: str = Query("all"),
):
    data = list_all_restrictions(
        request.app.state.db, category=category, drug_type=drug_type, query=q, intended_use=intended_use, limit=10000
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Bans & Restrictions"
    headers = [
        "Notification / Order Date",
        "Category",
        "Gazette / Ref No.",
        "Type (Single Salt / FDC)",
        "Intended Use",
        "Target Species",
        "Drug / Formulation",
        "Active Ingredients",
        "Restriction / Ban Basis",
        "Conditions / Legal Status Note",
        "Full Order / Summary",
        "Source",
        "Original CDSCO PDF URL",
        "Page No.",
    ]
    ws.append(headers)
    header_fill = PatternFill(start_color="171717", end_color="171717", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    for r in data["results"]:
        sig = r.get("restriction_signal") or {}
        ws.append([
            r.get("meeting_date") or "",
            sig.get("category_label") or "",
            sig.get("gazette_number") or r.get("application_number") or "",
            sig.get("drug_type_label") or ("FDC" if r.get("is_fdc") else "Single Salt"),
            r.get("intended_use_category") or "UNSPECIFIED",
            r.get("target_species") or "",
            r.get("drug_name") or "",
            r.get("active_ingredients_text") or "",
            sig.get("restriction_basis") or "",
            r.get("conditions") or "",
            r.get("exact_recommendation") or "",
            r.get("committee_name") or "",
            r.get("original_pdf_url") or "",
            r.get("source_page_number") or "",
        ])

    for col_idx, h in enumerate(headers, start=1):
        col_letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[col_letter].width = (
            44 if h in ("Full Order / Summary", "Conditions / Legal Status Note", "Original CDSCO PDF URL") else 22
        )
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="cdsco_banned_restricted_drugs_{stamp}.xlsx"'},
    )
