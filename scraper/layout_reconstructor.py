"""V4 Layout-Aware PDF Table & Multi-Page Proposal Reconstructor.

Solves historical column-shifting, phantom empty columns, multi-row split headers,
borderless tables, and multi-page split proposals across CDSCO PDFs (SEC, TC, Apex,
IND, NDAC, Approved Drugs, and Banned/Restricted lists).

Core rules:
- Uses PyMuPDF cell bounding boxes (x0..x1) to map cells to semantic columns
  (`sno`, `drug`, `firm`, `rec`), completely immune to phantom empty columns.
- Persists semantic column x-intervals across page boundaries when continuation
  tables omit repeated headers.
- Falls back to pdfplumber table extraction (with empty-column compaction),
  word-coordinate clustering (for borderless tables), and Tesseract OCR.
- Reconstructs complete multi-row / multi-page proposals BEFORE emitting records.
- Stitches continuation rows ONLY when supported by structural evidence
  (no new serial number, no new application number, no new firm+drug), preventing
  cross-proposal contamination.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

from backend.config import get_tesseract_cmd
from backend.drug_intelligence.canonicalizer import APPLICATION_NUMBER_RE
from scraper.normalization import (
    clean_pdf_text,
    collapse_whitespace,
    normalize_manufacturer,
    parse_drug_cell,
)

logger = logging.getLogger(__name__)

# Semantic column header matchers
_HDR_SNO_RE = re.compile(r"\b(?:s\.?\s*no\.?|sr\.?\s*no\.?|sl\.?\s*no\.?|sno|item\s*no\.?|agenda\s*no\.?)\b", re.I)
_HDR_DRUG_RE = re.compile(
    r"\b(?:file\s*(?:name|no\.?)|drug\s*name|name\s+of\s+(?:the\s+)?(?:drug|product|molecule|fdc)|"
    r"product\s*name|proposal|particulars|composition|strength|molecule|generic\s*name|formulation)\b",
    re.I,
)
_HDR_FIRM_RE = re.compile(
    r"\b(?:firm\s*name|name\s+of\s+(?:the\s+)?(?:firm|applicant|company|sponsor|manufacturer)|"
    r"applicant|company|manufacturer|sponsor|m/s)\b",
    re.I,
)
_HDR_REC_RE = re.compile(
    r"\b(?:recommendations?|decisions?|deliberations?|remarks|committee\s+remarks|outcome|action\s+taken|status)\b",
    re.I,
)
_ATTENDEE_HDR_RE = re.compile(
    r"\b(?:chairman|chairperson|member[\-\s]*secretary|name\s+of\s+(?:the\s+)?(?:expert|member|attendee)|designation|affiliation|institute)\b",
    re.I,
)
_DIVISION_BANNER_RE = re.compile(
    r"^\s*(?:(?:global\s+clinical\s+trials?|gct|ind|fdc|snd|nd|new\s+drugs?|biologicals?|bio|cgtp|ba[\-\s/]*be|"
    r"veterinary|vet|medical\s+devices?|md|ivd|cosmetics?|imp|import|vaccine|pulmonary|oncology|cardiology|"
    r"antimicrobial|neurology|gastroenterology|endocrinology|ophthalmology|dermatology|orthopaedics|"
    r"reproductive|urology|renal|analgesic|rheumatology|psychiatry|haematology|hematology)\s+"
    r"(?:division|section|cell|wing|unit|proposals?)|"
    r"(?:division|section)\s*[:\-]\s*[a-z\s&/]+)\s*$",
    re.I,
)
_SERIAL_TOKEN_RE = re.compile(r"^(?:\d{1,3}|[A-Z]\-?\d{1,3}|\d{1,3}[a-z]?)(?:\.\d{1,2})?\.?$", re.I)
_PRINTED_PAGE_RE = re.compile(r"(?:^|\n)\s*(?:page\s*)?(\d{1,4})\s*(?:of\s*\d{1,4})?\s*$", re.I)
_FIRM_SIGNAL_RE = re.compile(
    r"\b(?:m/s\.?|ltd\.?|limited|pvt\.?|private|pharma(?:ceuticals?)?|laborator(?:y|ies)|labs?|"
    r"biosciences?|biotech(?:nology)?|healthcare|lifesciences?|therapeutics?|remedies|chemicals?|"
    r"biologics?|vaccines?|inc\.?|corp\.?|gmbh|llp|llc|india|industries|enterprises|hospital|institute|university|aiims|icmr)\b",
    re.I,
)


@dataclass
class PageExtractionLog:
    page_number: int
    printed_page_number: str | None = None
    extraction_method: str = "pymupdf_table"
    tables_found: int = 0
    rows_extracted: int = 0
    proposals_started: int = 0
    continuations_merged: int = 0
    used_ocr: bool = False
    status: str = "ok"
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "printed_page_number": self.printed_page_number,
            "extraction_method": self.extraction_method,
            "tables_found": self.tables_found,
            "rows_extracted": self.rows_extracted,
            "proposals_started": self.proposals_started,
            "continuations_merged": self.continuations_merged,
            "used_ocr": self.used_ocr,
            "status": self.status,
            "notes": self.notes,
        }


@dataclass
class ReconstructedProposal:
    proposal_index: int
    agenda_number: str | None
    cdsco_division: str | None
    raw_drug_cell: str
    raw_firm_cell: str
    raw_rec_cell: str
    start_page: int
    end_page: int
    printed_page_number: str | None
    extraction_method: str
    used_ocr: bool = False
    row_count: int = 1
    # Parsed structured fields
    application_number: str | None = None
    drug_name: str | None = None
    ingredients: list[dict[str, Any]] = field(default_factory=list)
    fdc_composition: str | None = None
    is_fdc: bool = False
    brand_name: str | None = None
    strength: str | None = None
    dosage_form: str | None = None
    route: str | None = None
    proposal_description: str | None = None
    manufacturer_original_raw: str | None = None
    manufacturer_name: str | None = None
    manufacturer_canonical: str | None = None
    manufacturer_location: str | None = None
    manufacturer_role: str = "Applicant"

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_index": self.proposal_index,
            "agenda_number": self.agenda_number,
            "cdsco_division": self.cdsco_division,
            "raw_drug_cell": self.raw_drug_cell,
            "raw_firm_cell": self.raw_firm_cell,
            "raw_rec_cell": self.raw_rec_cell,
            "start_page": self.start_page,
            "end_page": self.end_page,
            "printed_page_number": self.printed_page_number,
            "extraction_method": self.extraction_method,
            "used_ocr": self.used_ocr,
            "row_count": self.row_count,
            "application_number": self.application_number,
            "drug_name": self.drug_name,
            "ingredients": self.ingredients,
            "fdc_composition": self.fdc_composition,
            "is_fdc": self.is_fdc,
            "brand_name": self.brand_name,
            "strength": self.strength,
            "dosage_form": self.dosage_form,
            "route": self.route,
            "proposal_description": self.proposal_description,
            "manufacturer_original_raw": self.manufacturer_original_raw,
            "manufacturer_name": self.manufacturer_name,
            "manufacturer_canonical": self.manufacturer_canonical,
            "manufacturer_location": self.manufacturer_location,
            "manufacturer_role": self.manufacturer_role,
        }


@dataclass
class ReconstructedPDF:
    pdf_path: Path
    page_count: int
    proposals: list[ReconstructedProposal] = field(default_factory=list)
    page_logs: list[PageExtractionLog] = field(default_factory=list)
    extraction_method: str = "pymupdf_layout"
    warnings: list[str] = field(default_factory=list)


def _detect_printed_page_number(page_text: str) -> str | None:
    tail = (page_text or "").strip()[-160:]
    m = _PRINTED_PAGE_RE.search(tail)
    if m:
        return m.group(1)
    head = (page_text or "").strip()[:100]
    m2 = re.match(r"^\s*Page\s*(\d{1,4})\b", head, re.I)
    return m2.group(1) if m2 else None


def _infer_manufacturer_role(raw_firm: str, raw_rec: str, raw_drug: str) -> str:
    """Infer entity role conservatively without assuming applicant == manufacturer."""
    combined = f"{raw_firm} {raw_drug[:200]} {raw_rec[:350]}".lower()
    if not raw_firm or not raw_firm.strip():
        return "Unspecified"
    if re.search(r"\b(?:marketing\s+authorization\s+holder|\bmah\b)\b", combined):
        return "Marketing Authorization Holder"
    if re.search(r"\b(?:import\s+and\s+market|importer|imported\s+by|import\s+permission)\b", combined):
        return "Importer / Applicant"
    if re.search(r"\b(?:manufacture\s+and\s+market|manufactured\s+by|manufacturer)\b", combined):
        return "Applicant / Proposed Manufacturer"
    if re.search(r"\b(?:sponsor|cro|clinical\s+trial|ct\s+permission|global\s+clinical\s+trial)\b", combined):
        return "Sponsor / Applicant"
    return "Applicant"


def _classify_header_text(cell_text: str) -> str | None:
    t = collapse_whitespace(cell_text or "")
    if not t:
        return None
    if _HDR_REC_RE.search(t):
        return "rec"
    if _HDR_FIRM_RE.search(t) and not _HDR_DRUG_RE.search(t):
        return "firm"
    if _HDR_DRUG_RE.search(t):
        return "drug"
    if _HDR_SNO_RE.search(t) or t.lower() in ("s.", "no.", "sr.", "sl."):
        return "sno"
    if _HDR_FIRM_RE.search(t):
        return "firm"
    return None


def _is_attendee_table_rows(rows: list[list[str]]) -> bool:
    if not rows:
        return False
    probe = " ".join(collapse_whitespace(c) for r in rows[:2] for c in r if c)
    if _ATTENDEE_HDR_RE.search(probe) and not _HDR_REC_RE.search(probe):
        return True
    return False


def _is_header_row_values(vals: list[str]) -> bool:
    non_empty = [collapse_whitespace(v) for v in vals if v and v.strip()]
    if not non_empty:
        return False
    joined = " ".join(non_empty)
    if len(joined) > 220:
        return False
    jl = joined.lower()
    if jl in (
        "name, strength",
        "name, strength no",
        "file name & drug name, strength",
        "drug name, strength",
        "s. no. file name & drug name, strength firm name recommendations",
        "no. name, strength",
        "s. no.",
        "agenda no",
    ):
        return True
    hits = set()
    for v in non_empty:
        c = _classify_header_text(v)
        if c:
            hits.add(c)
    if len(hits) >= 2 and ("rec" in hits or "drug" in hits or "firm" in hits):
        # Ensure it's not an actual recommendation mentioning "drug" and "recommendation"
        if not re.search(r"\b(?:committee|deliberation|firm\s+presented|recommended\s+for|approved|deferred)\b", jl):
            return True
    return False


def _detect_division_banner(vals: list[str]) -> str | None:
    non_empty = [collapse_whitespace(v) for v in vals if v and v.strip()]
    if len(non_empty) == 1:
        val = non_empty[0]
        if len(val) <= 75 and (
            _DIVISION_BANNER_RE.match(val)
            or (re.search(r"\b(?:Division|Section|Wing)\b", val, re.I) and not _HDR_REC_RE.search(val))
        ):
            return val
    return None


def _compact_table_columns(
    raw_rows: list[list[str | None]],
    col_x_centers: list[float] | None = None,
) -> tuple[list[list[str]], list[float] | None]:
    """Drop columns that are completely empty across all rows, keeping x-centers aligned."""
    if not raw_rows:
        return [], col_x_centers
    max_cols = max(len(r) for r in raw_rows)
    keep_indices: list[int] = []
    for ci in range(max_cols):
        if any(ci < len(r) and (r[ci] or "").strip() for r in raw_rows):
            keep_indices.append(ci)
    if not keep_indices:
        return [], None
    compacted = [
        [clean_pdf_text(r[ci] or "").strip() if ci < len(r) else "" for ci in keep_indices]
        for r in raw_rows
    ]
    kept_x = None
    if col_x_centers and len(col_x_centers) >= max_cols:
        kept_x = [col_x_centers[ci] for ci in keep_indices]
    return compacted, kept_x


def _detect_column_schema(
    rows: list[list[str]],
    col_x_centers: list[float] | None,
    page_width: float,
    prev_schema: dict[str, tuple[float, float]] | None = None,
) -> tuple[dict[str, list[int]], dict[str, tuple[float, float]] | None, int]:
    """Map compacted column indices to semantic roles ('sno','drug','firm','rec').

    Handles 1-row and 2-row split headers (e.g. 'S.' / 'No.' + 'File Name & Drug' / 'Name, Strength').
    Returns: (role_to_col_indices, x_interval_schema, data_start_row_idx)
    """
    ncols = max((len(r) for r in rows), default=0)
    if ncols == 0:
        return {}, prev_schema, 0

    # Check if row 0 (and up to 3 subsequent split header rows, e.g. Ag / en / da / No) form a header
    header_rows = 0
    combined_header: list[str] = [""] * ncols
    if rows and _is_header_row_values(rows[0]):
        header_rows = 1
        for ci in range(min(ncols, len(rows[0]))):
            combined_header[ci] = rows[0][ci]
        for hr_idx in range(1, min(4, len(rows))):
            rn = rows[hr_idx]
            rn_non_empty = [c for c in rn if c.strip()]
            rn_joined = " ".join(rn_non_empty).lower()
            if (
                rn_non_empty
                and len(rn_joined) <= 80
                and (
                    _is_header_row_values(rn)
                    or re.match(r"^(?:no\.?|en|da|ag|name,?\s*strength|strength|details|remarks|date|s\.?)$", rn_joined)
                    or all(len(c.strip()) <= 4 and c.strip().isalpha() for c in rn_non_empty)
                )
                and not re.match(r"^\d{1,3}\.?\s", rn_joined)
            ):
                header_rows = hr_idx + 1
                for ci in range(min(ncols, len(rn))):
                    if rn[ci]:
                        combined_header[ci] = (combined_header[ci] + " " + rn[ci]).strip()
            else:
                break

    role_cols: dict[str, list[int]] = {"sno": [], "drug": [], "firm": [], "rec": []}

    if header_rows > 0:
        for ci, htxt in enumerate(combined_header):
            role = _classify_header_text(htxt)
            if role:
                role_cols[role].append(ci)

        # Fill any missing roles in a clean 4-column table by order
        assigned = {c for cols in role_cols.values() for c in cols}
        unassigned = [ci for ci in range(ncols) if ci not in assigned]
        if ncols == 4 and len(assigned) >= 2:
            for role in ("sno", "drug", "firm", "rec"):
                if not role_cols[role] and unassigned:
                    role_cols[role].append(unassigned.pop(0))
        elif ncols == 3 and not role_cols["firm"]:
            for role in ("sno", "drug", "rec"):
                if not role_cols[role] and unassigned:
                    role_cols[role].append(unassigned.pop(0))
        elif unassigned:
            # Strict horizontal geometry invariant:
            # - Any column LEFT of Firm Name (and right of S.No) belongs to Drug/Proposal (NEVER Rec)
            # - Any column RIGHT of Firm Name belongs to Rec (unless clearly short Firm text)
            firm_first = role_cols["firm"][0] if role_cols["firm"] else None
            rec_first = role_cols["rec"][0] if role_cols["rec"] else None
            drug_first = role_cols["drug"][0] if role_cols["drug"] else None
            data_sample = rows[header_rows : header_rows + 12]

            for ci in unassigned:
                col_vals = [r[ci].strip() for r in data_sample if ci < len(r) and r[ci].strip()]
                if not col_vals:
                    continue
                if ci == 0 and not role_cols["sno"]:
                    role_cols["sno"].append(ci)
                    continue
                if ci == ncols - 1 and not role_cols["rec"]:
                    role_cols["rec"].append(ci)
                    continue
                # Strictly between S.No and Firm -> always drug!
                if firm_first is not None and ci < firm_first:
                    if not role_cols["sno"] and all(_SERIAL_TOKEN_RE.match(v) for v in col_vals[:5]):
                        role_cols["sno"].append(ci)
                    else:
                        role_cols["drug"].append(ci)
                    continue
                # Strictly to the right of Rec -> always rec!
                if rec_first is not None and ci > rec_first:
                    role_cols["rec"].append(ci)
                    continue
                # Between Firm and Rec -> use content (recommendation phrasing vs firm name)
                rec_hits = sum(
                    1
                    for v in col_vals
                    if re.search(
                        r"\b(?:the\s+firm\s+presented|after\s+detailed|committee\s+recommended|recommended\s+for|in\s+light\s+of|deliberat|under\s+discussion|did\s+not\s+(?:attend|turn\s+up))\b",
                        v,
                        re.I,
                    )
                )
                firm_hits = sum(1 for v in col_vals if _FIRM_SIGNAL_RE.search(v) and len(v) <= 110)
                if rec_hits > 0 and rec_hits >= firm_hits:
                    role_cols["rec"].append(ci)
                elif firm_hits > 0 and (firm_first is None or ci <= firm_first + 1):
                    role_cols["firm"].append(ci)
                elif drug_first is not None and firm_first is None and rec_first is not None and ci < rec_first:
                    role_cols["drug"].append(ci)
                else:
                    role_cols["rec"].append(ci)

        # Build reusable x-coordinate intervals for continuation pages without headers
        x_schema: dict[str, tuple[float, float]] | None = prev_schema
        if col_x_centers and len(col_x_centers) == ncols and page_width > 0:
            role_xs: list[tuple[float, str]] = []
            for role, idxs in role_cols.items():
                if idxs:
                    avg_x = sum(col_x_centers[i] for i in idxs) / len(idxs)
                    role_xs.append((avg_x / page_width, role))
            role_xs.sort()
            if len(role_xs) >= 3:
                x_schema = {}
                for idx, (rx, role) in enumerate(role_xs):
                    lo = 0.0 if idx == 0 else (role_xs[idx - 1][0] + rx) / 2.0
                    hi = 1.0 if idx == len(role_xs) - 1 else (rx + role_xs[idx + 1][0]) / 2.0
                    x_schema[role] = (lo, hi)

        return role_cols, x_schema, header_rows

    # No header on this table: use previous page's x-coordinate schema if available!
    if prev_schema and col_x_centers and len(col_x_centers) == ncols and page_width > 0:
        for ci, xc in enumerate(col_x_centers):
            rel_x = xc / page_width
            best_role = "rec"
            best_dist = 999.0
            for role, (lo, hi) in prev_schema.items():
                if lo <= rel_x <= hi:
                    best_role = role
                    best_dist = 0.0
                    break
                mid = (lo + hi) / 2.0
                if abs(rel_x - mid) < best_dist:
                    best_dist = abs(rel_x - mid)
                    best_role = role
            role_cols[best_role].append(ci)
        return role_cols, prev_schema, 0

    # Heuristic fallback by column count and content
    if ncols == 4:
        return {"sno": [0], "drug": [1], "firm": [2], "rec": [3]}, prev_schema, 0
    if ncols == 3:
        # Distinguish (S.No | Drug | Rec) vs (Drug | Firm | Rec)
        first_col_serials = sum(1 for r in rows[:6] if r and _SERIAL_TOKEN_RE.match(r[0].strip()))
        if first_col_serials >= max(1, min(len(rows), 3) // 2):
            return {"sno": [0], "drug": [1], "firm": [], "rec": [2]}, prev_schema, 0
        return {"sno": [], "drug": [0], "firm": [1], "rec": [2]}, prev_schema, 0
    if ncols >= 5:
        # Score each column by content type across sample rows
        sno_scores = [0] * ncols
        firm_scores = [0] * ncols
        rec_scores = [0] * ncols
        drug_scores = [0] * ncols
        for r in rows[:12]:
            for ci, val in enumerate(r):
                v = val.strip()
                if not v:
                    continue
                if _SERIAL_TOKEN_RE.match(v):
                    sno_scores[ci] += 3
                if _FIRM_SIGNAL_RE.search(v) and len(v) < 120:
                    firm_scores[ci] += 3
                if len(v) > 90 and re.search(r"\b(?:committee|recommended|deliberat|approved|deferred|firm\s+presented)\b", v, re.I):
                    rec_scores[ci] += 4
                if APPLICATION_NUMBER_RE.search(v) or re.search(r"\b(?:mg|mcg|tablet|capsule|injection|syrup|fdc)\b", v, re.I):
                    drug_scores[ci] += 3

        rec_ci = max(range(ncols), key=lambda i: (rec_scores[i], i))
        sno_ci = max(range(ncols), key=lambda i: (sno_scores[i], -i)) if max(sno_scores) > 0 else 0
        rem = [i for i in range(ncols) if i not in (sno_ci, rec_ci)]
        firm_ci = max(rem, key=lambda i: firm_scores[i]) if rem and max(firm_scores[i] for i in rem) > 0 else (rem[-1] if len(rem) >= 2 else None)
        drug_cis = [i for i in rem if i != firm_ci]
        role_cols["sno"] = [sno_ci]
        role_cols["drug"] = drug_cis if drug_cis else ([rem[0]] if rem else [])
        role_cols["firm"] = [firm_ci] if firm_ci is not None else []
        role_cols["rec"] = [rec_ci]
        return role_cols, prev_schema, 0

    return {}, prev_schema, 0


def _extract_pymupdf_tables_with_x(fpage: Any) -> list[tuple[list[list[str]], list[float] | None]]:
    """Extract tables from a PyMuPDF page along with per-column horizontal centers."""
    out: list[tuple[list[list[str]], list[float] | None]] = []
    try:
        finder = fpage.find_tables()
        tables = getattr(finder, "tables", None) or []
    except Exception:
        return out

    for tbl in tables:
        try:
            raw_rows = tbl.extract() or []
        except Exception:
            continue
        if not raw_rows:
            continue
        ncols = max((len(r) for r in raw_rows), default=0)
        if ncols < 2:
            continue

        # Compute per-column median x-center from tbl.rows[r].cells bounding boxes
        col_xs: list[list[float]] = [[] for _ in range(ncols)]
        try:
            for trow in tbl.rows:
                for ci, cell_bbox in enumerate(trow.cells):
                    if ci < ncols and cell_bbox is not None:
                        col_xs[ci].append((float(cell_bbox[0]) + float(cell_bbox[2])) / 2.0)
        except Exception:
            pass

        centers: list[float] | None = None
        if any(col_xs):
            page_w = float(fpage.rect.width or 600.0)
            centers = [
                (sum(xs) / len(xs)) if xs else ((ci + 0.5) * page_w / max(ncols, 1))
                for ci, xs in enumerate(col_xs)
            ]

        compacted, kept_x = _compact_table_columns(raw_rows, centers)
        if compacted and max(len(r) for r in compacted) >= 2:
            out.append((compacted, kept_x))
    return out


def _extract_pdfplumber_tables_for_page(pdf_path: Path, page_idx_0: int) -> list[tuple[list[list[str]], list[float] | None]]:
    """Fallback pdfplumber table extractor with empty-column compaction."""
    out: list[tuple[list[list[str]], list[float] | None]] = []
    try:
        import pdfplumber
        with pdfplumber.open(str(pdf_path)) as pdoc:
            if page_idx_0 >= len(pdoc.pages):
                return out
            ppage = pdoc.pages[page_idx_0]
            raw_tables = ppage.extract_tables() or []
            for tbl in raw_tables:
                compacted, _ = _compact_table_columns(tbl, None)
                if compacted and max(len(r) for r in compacted) >= 2:
                    out.append((compacted, None))
    except Exception:
        return out
    return out


def _extract_borderless_rows_from_words(
    fpage: Any,
    prev_schema: dict[str, tuple[float, float]] | None,
) -> tuple[list[list[str]], list[float] | None]:
    """Word x/y clustering fallback for borderless CDSCO tables (older 2012-2016 SEC/NDAC PDFs)."""
    words = fpage.get_text("words") or []
    if not words:
        return [], None
    page_w = float(fpage.rect.width or 600.0)
    # Use previous x-schema if available, else default CDSCO 4-column proportions
    schema = prev_schema or {
        "sno": (0.0, 0.10),
        "drug": (0.10, 0.42),
        "firm": (0.42, 0.62),
        "rec": (0.62, 1.0),
    }

    # Group words into horizontal visual lines (tolerance 4pt)
    words_sorted = sorted(words, key=lambda w: (round(float(w[1]) / 4.0), float(w[0])))
    lines: list[list[Any]] = []
    cur_line: list[Any] = []
    cur_y: float | None = None
    for w in words_sorted:
        y0 = float(w[1])
        if cur_y is None or abs(y0 - cur_y) <= 4.5:
            cur_line.append(w)
            if cur_y is None:
                cur_y = y0
        else:
            lines.append(cur_line)
            cur_line = [w]
            cur_y = y0
    if cur_line:
        lines.append(cur_line)

    role_order = ["sno", "drug", "firm", "rec"]
    rows: list[list[str]] = []
    for ln in lines:
        buckets: dict[str, list[str]] = {r: [] for r in role_order}
        for w in sorted(ln, key=lambda x: float(x[0])):
            xc = ((float(w[0]) + float(w[2])) / 2.0) / page_w
            placed = False
            for r in role_order:
                if r in schema and schema[r][0] <= xc <= schema[r][1]:
                    buckets[r].append(str(w[4]))
                    placed = True
                    break
            if not placed:
                buckets["rec"].append(str(w[4]))
        row = [" ".join(buckets[r]).strip() for r in role_order]
        if any(row):
            rows.append(row)

    centers = [((schema[r][0] + schema[r][1]) / 2.0) * page_w for r in role_order if r in schema]
    return rows, centers


def _is_structural_continuation(
    sno: str,
    drug_col: str,
    firm_col: str,
    rec_col: str,
    active_item: dict[str, Any] | None,
) -> bool:
    """Determine with structural rigor whether a row continues the active proposal.

    NEVER merges across distinct serial numbers, new application numbers, or distinct firm+drug rows.
    """
    if active_item is None:
        return False

    # A valid serial number (e.g., '2', '3.', '14') always begins a NEW proposal
    if sno and _SERIAL_TOKEN_RE.match(sno.strip()):
        return False

    # A new application/file number in drug_col begins a NEW proposal (even if serial number was omitted!)
    if drug_col and APPLICATION_NUMBER_RE.match(drug_col.strip()):
        return False

    # A distinct new firm + drug cell begins a NEW proposal
    if firm_col and drug_col:
        prev_firm = (active_item.get("firm_col") or "").strip().lower()
        if prev_firm and firm_col.strip().lower() != prev_firm:
            return False
        if not prev_firm and _FIRM_SIGNAL_RE.search(firm_col):
            return False

    # Case 1: Empty S.No, empty drug, empty firm, non-empty recommendation -> textbook page-break continuation
    if not sno and not drug_col and not firm_col and rec_col:
        return True

    # Case 2: Empty S.No, empty firm, wrapped drug/proposal line + continuation recommendation
    if not sno and not firm_col:
        return True

    # Case 3: Empty S.No, wrapped firm address line (e.g., "Hyderabad - 500081" or "Pvt. Ltd.")
    if not sno and firm_col and not drug_col:
        if not _FIRM_SIGNAL_RE.match(firm_col) or re.match(r"^(?:pvt\.?|private|ltd\.?|limited|india|hyderabad|mumbai|ahmedabad|pune|bengaluru|bangalore|chennai|delhi|noida|gurgaon|baddi|gujarat|maharashtra|telangana)\b", firm_col, re.I):
            return True

    return False


def _finalize_proposal(idx: int, item: dict[str, Any]) -> ReconstructedProposal:
    """Parse reconstructed proposal cells into clean pharmaceutical & applicant fields."""
    raw_drug = clean_pdf_text(item["drug_col"]).strip()
    raw_firm = clean_pdf_text(item["firm_col"]).strip()
    raw_rec = clean_pdf_text(item["rec_col"]).strip()
    agenda_no = (item.get("agenda_number") or "").rstrip(".") or None

    # Guard against subtle residual shift: if drug_col is empty & firm_col has an application number + drug
    if not raw_drug and raw_firm and APPLICATION_NUMBER_RE.match(raw_firm) and not _FIRM_SIGNAL_RE.search(raw_firm):
        raw_drug = raw_firm
        raw_firm = ""

    # Guard against merged Firm + Recommendations cell (e.g. "M/s Novartis The firm presented the...")
    if raw_firm and not raw_rec:
        m_split = re.search(
            r"\b(The\s+firm\s+presented|After\s+detailed\s+deliberation|In\s+light\s+of|Committee\s+(?:recommended|noted|deliberated|opined)|The\s+committee\s+recommended)\b",
            raw_firm,
            re.I,
        )
        if m_split and m_split.start() >= 4:
            raw_rec = raw_firm[m_split.start() :].strip()
            raw_firm = raw_firm[: m_split.start()].strip(" ,.-;:")

    # Strip leading serial number merged into drug cell (e.g. "1. IND-11012(17)/2/2025-eoffice Nafithromycin")
    m_lead_sno = re.match(r"^\s*(\d{1,3})\.\s+(.+)$", raw_drug, re.S)
    if m_lead_sno:
        if not agenda_no:
            agenda_no = m_lead_sno.group(1)
        raw_drug = m_lead_sno.group(2).strip()

    # Extract space/line-broken file numbers (e.g. "IND CT04 FF 2025 4967 7 Nafithromycin", "BIO CT 22 000018 SARS-CoV-2")
    extracted_app_no: str | None = None
    m_spaced_app = re.match(
        r"^\s*((?:IND|BIO|FDC|SND|ND|CT|IMP|VET|GCT|MD)[\-/\s]+(?:CT\d*|MA|FF|DC|PT[\-\s]*\d+|\d+)[\-/\s\(\)\d]*(?:eoffice)?)\s+(?=[A-Z][A-Za-z0-9\-]{2,})",
        raw_drug,
        re.I,
    )
    if m_spaced_app:
        cand_app = collapse_whitespace(m_spaced_app.group(1))
        if re.search(r"\d{2,}", cand_app):
            extracted_app_no = cand_app
            raw_drug_for_parse = raw_drug[m_spaced_app.end() :].strip()
        else:
            raw_drug_for_parse = raw_drug
    else:
        raw_drug_for_parse = raw_drug

    drug_info = parse_drug_cell(raw_drug_for_parse)
    app_no = drug_info.get("application_number") or extracted_app_no
    drug_name = drug_info.get("drug_name")
    if drug_name:
        # Clean leading Online Submission (NNNNN), empty parentheses, and trailing serial artifacts
        drug_name = re.sub(r"^\s*Online\s+Submission\s*\(\s*\d+\s*\)\s*", "", drug_name, flags=re.I)
        drug_name = re.sub(r"\(\s*\)", "", drug_name)
        drug_name = re.sub(r"^\s*\d{1,3}\.\s+", "", drug_name)
        drug_name = collapse_whitespace(drug_name).strip(" ,.-;:")
        if not drug_name:
            drug_name = None

    mfr_raw, mfr_canon, mfr_loc = normalize_manufacturer(raw_firm) if raw_firm else (None, None, None)
    mfr_role = _infer_manufacturer_role(raw_firm, raw_rec, raw_drug)
    prop_desc = drug_info.get("proposal_description") or collapse_whitespace(raw_drug)

    return ReconstructedProposal(
        proposal_index=idx,
        agenda_number=agenda_no,
        cdsco_division=item.get("cdsco_division"),
        raw_drug_cell=raw_drug,
        raw_firm_cell=raw_firm,
        raw_rec_cell=raw_rec,
        start_page=int(item["start_page"]),
        end_page=int(item["end_page"]),
        printed_page_number=item.get("printed_page_number"),
        extraction_method=item.get("extraction_method") or "pymupdf_table",
        used_ocr=bool(item.get("used_ocr")),
        row_count=int(item.get("row_count") or 1),
        application_number=app_no,
        drug_name=drug_name,
        ingredients=drug_info.get("ingredients") or [],
        fdc_composition=drug_info.get("fdc_composition"),
        is_fdc=bool(drug_info.get("is_fdc")),
        brand_name=drug_info.get("brand_name"),
        strength=drug_info.get("strength"),
        dosage_form=drug_info.get("dosage_form"),
        route=drug_info.get("route"),
        proposal_description=prop_desc or None,
        manufacturer_original_raw=raw_firm or None,
        manufacturer_name=mfr_raw,
        manufacturer_canonical=mfr_canon,
        manufacturer_location=mfr_loc,
        manufacturer_role=mfr_role,
    )


def reconstruct_pdf_proposals(
    pdf_path: Path | str,
    enable_ocr: bool = False,
    allow_pdfplumber_fallback: bool = True,
) -> ReconstructedPDF:
    """Reconstruct complete multi-page tabular proposals from a CDSCO PDF using layout geometry."""
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    tesseract_cmd = get_tesseract_cmd() if enable_ocr else None
    raw_items: list[dict[str, Any]] = []
    page_logs: list[PageExtractionLog] = []
    warnings: list[str] = []

    current_division: str | None = None
    active_item: dict[str, Any] | None = None
    active_x_schema: dict[str, tuple[float, float]] | None = None

    fitz_doc = pymupdf.open(str(path))
    plumber_doc = None
    try:
        page_count = len(fitz_doc)
        # Only open pdfplumber lazily (at most once per PDF) for reasonably sized PDFs (<= 30 pages)
        # to prevent pathological slowdowns on huge 80-page borderless PDFs where word-coords are faster.
        can_use_plumber = allow_pdfplumber_fallback and page_count <= 30

        def _get_plumber_tables(p_idx_0: int) -> list[tuple[list[list[str]], list[float] | None]]:
            nonlocal plumber_doc
            if not can_use_plumber:
                return []
            try:
                if plumber_doc is None:
                    import pdfplumber
                    plumber_doc = pdfplumber.open(str(path))
                if p_idx_0 >= len(plumber_doc.pages):
                    return []
                raw_tables = plumber_doc.pages[p_idx_0].extract_tables() or []
                out_p: list[tuple[list[list[str]], list[float] | None]] = []
                for tbl in raw_tables:
                    compacted, _ = _compact_table_columns(tbl, None)
                    if compacted and max(len(r) for r in compacted) >= 2:
                        out_p.append((compacted, None))
                return out_p
            except Exception:
                return []

        for p_idx in range(page_count):
            pnum = p_idx + 1
            fpage = fitz_doc[p_idx]
            page_w = float(fpage.rect.width or 600.0)
            page_text = (fpage.get_text("text") or "").strip()
            used_ocr = False

            if len(page_text) < 40 and tesseract_cmd:
                try:
                    import io
                    import pytesseract
                    from PIL import Image

                    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
                    pix = fpage.get_pixmap(dpi=220)
                    img = Image.open(io.BytesIO(pix.tobytes("png")))
                    ocr_txt = (pytesseract.image_to_string(img, lang="eng") or "").strip()
                    if len(ocr_txt) > len(page_text):
                        page_text = ocr_txt
                        used_ocr = True
                except Exception as exc:
                    warnings.append(f"OCR error on page {pnum}: {exc}")

            printed_pno = _detect_printed_page_number(page_text)
            plog = PageExtractionLog(
                page_number=pnum,
                printed_page_number=printed_pno,
                used_ocr=used_ocr,
            )

            # 1. Primary: PyMuPDF bounding-box table finder
            tables = _extract_pymupdf_tables_with_x(fpage)
            method = "pymupdf_table"

            # 2. Fallback: pdfplumber (single shared handle) if PyMuPDF found no usable tables
            has_tabular_cue = bool(
                _HDR_REC_RE.search(page_text)
                or _HDR_FIRM_RE.search(page_text)
                or active_x_schema is not None
            )
            if not tables and can_use_plumber and has_tabular_cue and len(page_text) >= 40:
                tables = _get_plumber_tables(p_idx)
                if tables:
                    method = "pdfplumber_table"

            # 3. Fallback: Word x-coordinate clustering for borderless tables
            if not tables and has_tabular_cue and len(page_text) >= 80 and not used_ocr:
                b_rows, b_xs = _extract_borderless_rows_from_words(fpage, active_x_schema)
                if b_rows and any(_is_header_row_values(r) for r in b_rows[:6]):
                    tables = [(b_rows, b_xs)]
                    method = "pymupdf_word_coords"

            plog.extraction_method = method
            plog.tables_found = len(tables)

            if not tables:
                plog.status = "no_tables" if len(page_text) >= 40 else "scanned_no_text"
                page_logs.append(plog)
                continue

            for rows, col_xs in tables:
                if _is_attendee_table_rows(rows):
                    continue

                # Determine if this is a decision table (or valid continuation of one)
                is_first_header = _is_header_row_values(rows[0])
                if not is_first_header and active_item is None and active_x_schema is None:
                    # Check if row 1 is the header (e.g. row 0 was a division banner like 'GCT Division')
                    div0 = _detect_division_banner(rows[0])
                    if div0 and len(rows) > 1 and _is_header_row_values(rows[1]):
                        current_division = div0
                        rows = rows[1:]
                        is_first_header = True
                    else:
                        # Check if table has at least 3 columns and looks like a decision table
                        first_probe = " ".join(rows[0]).lower()
                        if max(len(r) for r in rows) < 3 or _ATTENDEE_HDR_RE.search(first_probe):
                            continue
                        if not any(
                            APPLICATION_NUMBER_RE.search(" ".join(r))
                            or re.search(r"\b(?:committee|recommended|deliberat|approved|deferred)\b", " ".join(r), re.I)
                            for r in rows[:5]
                        ):
                            continue

                role_cols, new_x_schema, start_idx = _detect_column_schema(
                    rows, col_xs, page_w, active_x_schema
                )
                if new_x_schema:
                    active_x_schema = new_x_schema
                if not role_cols or (not role_cols.get("drug") and not role_cols.get("rec")):
                    continue

                for row in rows[start_idx:]:
                    plog.rows_extracted += 1
                    if _is_header_row_values(row):
                        continue
                    div = _detect_division_banner(row)
                    if div:
                        current_division = div
                        continue

                    def _join_role(role_name: str) -> str:
                        parts = [
                            row[ci].strip()
                            for ci in role_cols.get(role_name, [])
                            if ci < len(row) and row[ci].strip()
                        ]
                        return "\n".join(parts).strip()

                    sno = collapse_whitespace(_join_role("sno"))
                    drug_col = _join_role("drug")
                    firm_col = _join_role("firm")
                    rec_col = _join_role("rec")

                    if not any((sno, drug_col, firm_col, rec_col)):
                        continue

                    # Skip standalone sub-header remnants like "Name, Strength"
                    if not sno and not firm_col and not rec_col and drug_col.lower().strip(" ,.:-") in (
                        "name, strength", "drug name, strength", "file name & drug name, strength", "strength"
                    ):
                        continue

                    if _is_structural_continuation(sno, drug_col, firm_col, rec_col, active_item):
                        assert active_item is not None
                        if drug_col:
                            active_item["drug_col"] = (active_item["drug_col"] + "\n" + drug_col).strip()
                        if firm_col:
                            if firm_col.lower() not in (active_item["firm_col"] or "").lower():
                                active_item["firm_col"] = (active_item["firm_col"] + " " + firm_col).strip()
                        if rec_col:
                            active_item["rec_col"] = (active_item["rec_col"] + "\n\n" + rec_col).strip()
                        active_item["end_page"] = pnum
                        active_item["row_count"] += 1
                        active_item["used_ocr"] = active_item["used_ocr"] or used_ocr
                        plog.continuations_merged += 1
                        continue

                    active_item = {
                        "agenda_number": sno if sno else None,
                        "cdsco_division": current_division,
                        "drug_col": drug_col,
                        "firm_col": firm_col,
                        "rec_col": rec_col,
                        "start_page": pnum,
                        "end_page": pnum,
                        "printed_page_number": printed_pno,
                        "extraction_method": method,
                        "used_ocr": used_ocr,
                        "row_count": 1,
                    }
                    raw_items.append(active_item)
                    plog.proposals_started += 1

            page_logs.append(plog)
    finally:
        if plumber_doc is not None:
            try:
                plumber_doc.close()
            except Exception:
                pass
        fitz_doc.close()

    proposals = [_finalize_proposal(i + 1, item) for i, item in enumerate(raw_items)]
    return ReconstructedPDF(
        pdf_path=path,
        page_count=page_count,
        proposals=proposals,
        page_logs=page_logs,
        extraction_method="pymupdf_layout_v4",
        warnings=warnings,
    )
