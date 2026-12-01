"""Structured CDSCO PDF decision extraction engine.

Supports:
- SEC recommendation tables (including division subheaders & multi-page continuations)
- Technical Committee & Apex Committee multi-page tables (skipping attendee tables)
- DTAB & DCC agenda-wise minutes (including sub-items, Parts A/B, and Additional Agendas)
- Scanned and mixed text+image PDFs (via OCR cover-letter metadata & fallback blocks)
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from backend.config import DEFAULT_UNVERIFIED_STATUS_TEXT
from scraper.normalization import (
    classify_recommendation,
    clean_pdf_text,
    collapse_whitespace,
    extract_conditions,
    extract_historical_references,
    extract_substances_from_narrative,
    extract_supporting_evidence,
    infer_proposal_type,
    normalize_manufacturer,
    parse_date_to_iso,
    parse_drug_cell,
    score_decision_confidence,
    summarize_recommendation,
)
from scraper.parser import ParsedPDF, parse_pdf

logger = logging.getLogger(__name__)


def detect_document_metadata(parsed: ParsedPDF, hints: dict[str, Any] | None = None) -> dict[str, Any]:
    """Infer committee, subdivision, meeting date, publication date, and meeting number from PDF text + filename + hints."""
    hints = hints or {}
    fname = parsed.file_path.name
    first_pages_text = "\n".join(p.text for p in parsed.pages[:3])
    cleaned_head = clean_pdf_text(first_pages_text)

    committee_code = (hints.get("committee_code") or "").upper() or None
    committee_name = hints.get("committee_name")
    subdivision_name = hints.get("subdivision_name")
    meeting_date = hints.get("meeting_date")
    publication_date = hints.get("publication_date")
    meeting_number = hints.get("meeting_number")

    combined_probe = f"{fname}\n{cleaned_head[:2500]}"

    # Committee detection
    if not committee_code:
        if re.search(r"\bDRUGS\s+TECHNICAL\s+ADVISORY\s+BOARD\b|\bDTAB\b", combined_probe, flags=re.I):
            committee_code = "DTAB"
            committee_name = "Drugs Technical Advisory Board (DTAB)"
        elif re.search(r"\bDRUGS\s+CONSULTATIVE\s+COMMITTEE\b|\bDCC\b", combined_probe, flags=re.I):
            committee_code = "DCC"
            committee_name = "Drugs Consultative Committee (DCC)"
        elif re.search(r"\bTECHNICAL\s+COMMITTEE\b", combined_probe, flags=re.I):
            committee_code = "TC"
            committee_name = "Technical Committee"
        elif re.search(r"\bAPEX\s+COMMITTEE\b", combined_probe, flags=re.I):
            committee_code = "APEX"
            committee_name = "Apex Committee"
        elif re.search(r"\bSUBJECT\s+EXPERT\s+COMMITTEE\b|\bSEC\s*\(", combined_probe, flags=re.I):
            committee_code = "SEC"
            committee_name = "Subject Expert Committee (SEC)"
        elif re.search(r"\bIND\s+COMMITTEE\b", combined_probe, flags=re.I):
            committee_code = "IND"
            committee_name = "IND Committee"
        elif re.search(r"\bNDAC\b", combined_probe, flags=re.I):
            committee_code = "NDAC"
            committee_name = "New Drug Advisory Committee (NDAC)"
        elif re.search(
            r"list\s+of\s+(?:new\s+)?drugs?\s+approved|additional\s+approval\s+status\s+of\s+drugs|uploadapprovalnewdrugs",
            combined_probe,
            flags=re.I,
        ):
            committee_code = "APPROVED_DRUGS"
            committee_name = "CDSCO Approved New Drugs"
        else:
            committee_code = "SEC" if "recommendation" in fname.lower() else "OTHER"
            committee_name = committee_name or committee_code

    if not committee_name:
        name_map = {
            "SEC": "Subject Expert Committee (SEC)",
            "DTAB": "Drugs Technical Advisory Board (DTAB)",
            "DCC": "Drugs Consultative Committee (DCC)",
            "TC": "Technical Committee",
            "APEX": "Apex Committee",
            "IND": "IND Committee",
            "NDAC": "New Drug Advisory Committee (NDAC)",
            "APPROVED_DRUGS": "CDSCO Approved New Drugs",
        }
        committee_name = name_map.get(committee_code, committee_code)

    # SEC subdivision detection
    if committee_code == "SEC" and not subdivision_name:
        sm = re.search(r"SEC\s*\(([^)]+)\)", cleaned_head, flags=re.I)
        if sm:
            subdivision_name = collapse_whitespace(sm.group(1))
        else:
            sm2 = re.search(r"Subject\s+Expert\s+Committee\s*\(SEC\)\s*[-–:]\s*([A-Za-z &/]+)", cleaned_head, flags=re.I)
            if sm2:
                subdivision_name = collapse_whitespace(sm2.group(1))

    # Meeting number detection
    if not meeting_number:
        # e.g. "11th/26 meeting", "56th meeting", "94th meeting"
        mn = re.search(r"\b(\d{1,3}(?:st|nd|rd|th)(?:/\d{2,4})?)\s+meeting\b", cleaned_head, flags=re.I)
        if not mn:
            mn = re.search(r"MINUTES\s+OF\s+(\d{1,3}(?:st|nd|rd|th))\s+(?:MEETING|DTAB|DCC)", cleaned_head, flags=re.I)
        if not mn:
            mn = re.search(r"\b(\d{1,3}(?:st|nd|rd|th))\s+(?:DTAB|DCC|TC)\b", fname, flags=re.I)
        if mn:
            meeting_number = mn.group(1)

    # Meeting date detection ("held on 17.11.2026", "dated 27.08.2026")
    if not meeting_date:
        md = re.search(
            r"(?:meeting\s+(?:held\s+)?on|held\s+on|meeting\s+dated)\s+([0-9A-Za-z.\-/\s]{6,22})",
            cleaned_head,
            flags=re.I,
        )
        if md:
            meeting_date = parse_date_to_iso(md.group(1))
    if not meeting_date:
        meeting_date = parse_date_to_iso(fname)

    # Publication / cover-letter date detection (e.g. Page 1 OCR: "Dated: 16.09.2026")
    if not publication_date and parsed.pages:
        p1_text = clean_pdf_text(parsed.pages[0].text)
        pm = re.search(r"Dated\s*[:.]\s*([0-9A-Za-z.\-/\s]{6,22})", p1_text, flags=re.I)
        if pm:
            cand = parse_date_to_iso(pm.group(1))
            if cand and cand != meeting_date:
                publication_date = cand

    title = hints.get("title")
    if not title:
        # Prefer digital Page 2 heading when Page 1 is a scanned cover letter
        if len(parsed.pages) > 1 and (parsed.pages[0].used_ocr or (committee_code in ("DTAB", "DCC") and len(parsed.pages[0].text) < 900)):
            heading_src = parsed.pages[1].text
        else:
            heading_src = parsed.pages[0].text
        first_lines = [collapse_whitespace(l) for l in clean_pdf_text(heading_src).splitlines() if len(l.strip()) > 10]
        title = first_lines[0][:180] if first_lines else parsed.file_path.stem

    return {
        "title": title,
        "committee_code": committee_code,
        "committee_name": committee_name,
        "subdivision_name": subdivision_name,
        "meeting_date": meeting_date,
        "publication_date": publication_date,
        "meeting_number": meeting_number,
        "source_url": hints.get("source_url"),
        "source_page_url": hints.get("source_page_url"),
    }


def _is_decision_table(table: list[list[str]]) -> bool:
    """Distinguish CDSCO decision/recommendation tables from attendee tables."""
    if not table:
        return False
    first_row = " ".join(c.lower() for c in table[0])
    # Attendee table check
    if any(k in first_row for k in ("chairman", "chairperson", "member-secretary")) and "recommendation" not in first_row:
        return False
    if len(table[0]) < 3:
        return False
    has_rec = any(
        k in first_row for k in ("recommendation", "decision", "deliberation", "remarks")
    )
    has_drug_or_firm = any(
        k in first_row for k in ("drug", "file", "firm", "applicant", "proposal", "product", "s. no", "s.no", "sr.")
    )
    return has_rec and has_drug_or_firm


def _is_division_row(row: list[str]) -> str | None:
    """Detect full-width CDSCO division sub-header rows like 'GCT Division', 'Biological Division', 'CGTP Division'."""
    non_empty = [collapse_whitespace(c) for c in row if c and c.strip()]
    if len(non_empty) == 1:
        val = non_empty[0]
        if re.search(r"\b(?:Division|Section|Cell|Wing|Unit)\b", val, flags=re.I) and len(val) <= 65:
            return val
    return None


def _is_header_row(row: list[str]) -> bool:
    """Detect table column header rows (including 2-line split headers) without false-matching decision rows."""
    cleaned_cells = [collapse_whitespace(c).lower() for c in row]
    joined = " ".join(cleaned_cells).strip()
    if not joined or len(joined) > 160:
        return False
    # Catch 2-line wrapped column subheaders like ['', 'Name, Strength', '', '']
    if joined in ("name, strength", "file name & drug name, strength", "drug name, strength", "s. no. file name & drug name, strength firm name recommendations"):
        return True
    first_cell = cleaned_cells[0] if cleaned_cells else ""
    last_cell = cleaned_cells[-1] if cleaned_cells else ""
    has_sno_header = any(k in first_cell for k in ("s. no", "s.no", "sr.", "sl.", "sno"))
    has_rec_header = any(k in last_cell for k in ("recommendation", "decision", "deliberation", "remarks"))
    return has_sno_header and has_rec_header


def _extract_tabular_decisions(parsed: ParsedPDF, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract decisions from SEC / Technical Committee / Apex / IND / NDAC multi-page tables."""
    raw_items: list[dict[str, Any]] = []
    current_division: str | None = None
    active_item: dict[str, Any] | None = None

    for page in parsed.pages:
        for table in page.tables:
            if not _is_decision_table(table):
                # Also allow continuation table on next page if header is repeated OR if active_item exists and ncols==4
                if not (active_item and len(table[0]) >= 4 and not any("chairman" in c.lower() for c in table[0])):
                    continue

            # Identify column indices from header row if present
            col_sno, col_drug, col_firm, col_rec = 0, 1, 2, 3
            start_idx = 0
            if _is_header_row(table[0]):
                start_idx = 1
                for ci, hcell in enumerate(table[0]):
                    hl = hcell.lower()
                    if any(k in hl for k in ("s. no", "s.no", "sr.", "sl.")):
                        col_sno = ci
                    elif any(k in hl for k in ("drug", "file", "proposal", "product")):
                        col_drug = ci
                    elif any(k in hl for k in ("firm", "applicant", "company", "manufacturer", "sponsor")):
                        col_firm = ci
                    elif any(k in hl for k in ("recommendation", "decision", "deliberation")):
                        col_rec = ci

            for row in table[start_idx:]:
                if _is_header_row(row):
                    continue
                div = _is_division_row(row)
                if div:
                    current_division = div
                    continue

                def get_col(idx: int) -> str:
                    return clean_pdf_text(row[idx]).strip() if idx < len(row) else ""

                sno = collapse_whitespace(get_col(col_sno))
                drug_col = get_col(col_drug)
                firm_col = get_col(col_firm)
                rec_col = get_col(col_rec)

                # Multi-page continuation row: S.No, Drug, and Firm are empty (or S.No empty and Firm empty)
                is_continuation = (not sno) and (not firm_col) and (not drug_col or active_item is not None)
                if is_continuation and active_item is not None:
                    if drug_col:
                        active_item["drug_col"] = (active_item["drug_col"] + "\n" + drug_col).strip()
                    if rec_col:
                        active_item["rec_col"] = (active_item["rec_col"] + "\n\n" + rec_col).strip()
                    active_item["used_ocr"] = active_item["used_ocr"] or page.used_ocr
                    continue

                # Skip completely empty rows
                if not any((sno, drug_col, firm_col, rec_col)):
                    continue

                active_item = {
                    "agenda_number": sno.rstrip(".") if sno else str(len(raw_items) + 1),
                    "cdsco_division": current_division,
                    "drug_col": drug_col,
                    "firm_col": firm_col,
                    "rec_col": rec_col,
                    "source_page_number": page.page_number,
                    "used_ocr": page.used_ocr,
                }
                raw_items.append(active_item)

    decisions: list[dict[str, Any]] = []
    for item in raw_items:
        drug_info = parse_drug_cell(item["drug_col"])
        mfr_raw, mfr_canon, mfr_loc = normalize_manufacturer(item["firm_col"])
        exact_rec = clean_pdf_text(item["rec_col"]).strip()
        proposal_desc = drug_info.get("proposal_description") or collapse_whitespace(item["drug_col"])

        classification = classify_recommendation(exact_rec, proposal_desc)
        summary = summarize_recommendation(exact_rec)
        conditions = extract_conditions(exact_rec)
        hist_refs = extract_historical_references(exact_rec, meta.get("meeting_date"))
        proposal_type = infer_proposal_type(item["drug_col"], exact_rec, meta["committee_code"])
        supporting = extract_supporting_evidence(exact_rec)

        dec: dict[str, Any] = {
            "committee_code": meta["committee_code"],
            "committee_name": meta["committee_name"],
            "subdivision_name": meta.get("subdivision_name"),
            "meeting_date": meta.get("meeting_date"),
            "publication_date": meta.get("publication_date"),
            "meeting_number": meta.get("meeting_number"),
            "meeting_title": meta.get("title"),
            "agenda_number": item["agenda_number"],
            "cdsco_division": item.get("cdsco_division"),
            "application_number": drug_info.get("application_number"),
            "drug_name": drug_info.get("drug_name"),
            "ingredients": drug_info.get("ingredients") or [],
            "fdc_composition": drug_info.get("fdc_composition"),
            "is_fdc": drug_info.get("is_fdc", False),
            "brand_name": drug_info.get("brand_name"),
            "manufacturer_name": mfr_raw,
            "manufacturer_canonical": mfr_canon,
            "manufacturer_location": mfr_loc,
            "strength": drug_info.get("strength"),
            "dosage_form": drug_info.get("dosage_form"),
            "route": drug_info.get("route"),
            "proposal_type": proposal_type,
            "proposal_description": proposal_desc,
            "recommendation_summary": summary,
            "exact_recommendation": exact_rec,
            "decision_classification": classification,
            "conditions": conditions,
            "final_regulatory_action": None,
            "verified_regulatory_status": DEFAULT_UNVERIFIED_STATUS_TEXT,
            "supporting_evidence": supporting,
            "historical_references": hist_refs,
            "original_pdf_url": meta.get("source_url"),
            "source_page_number": item["source_page_number"],
            "source_raw_text": f"S.No: {item['agenda_number']}\n{item['drug_col']}\nFirm: {item['firm_col']}\nRecommendations:\n{exact_rec}",
        }
        conf_level, conf_score, flags = score_decision_confidence(dec, used_ocr=item["used_ocr"])
        dec["extraction_confidence"] = conf_level
        dec["confidence_score"] = conf_score
        dec["confidence_flags"] = flags
        decisions.append(dec)

    return decisions


def _strip_running_headers_and_footers(page_text: str) -> str:
    """Remove repetitive running headers/footers like 'Minutes of 94th meeting of DTAB...' and standalone page numbers."""
    lines = clean_pdf_text(page_text).splitlines()
    out: list[str] = []
    for ln in lines:
        s = ln.strip()
        if not s:
            out.append("")
            continue
        if re.match(r"^Minutes\s+of\s+\d+(?:st|nd|rd|th)?\s+meeting\s+of\s+(?:DTAB|DCC)\s+held\s+on", s, flags=re.I):
            continue
        if re.match(r"^\d{1,3}$", s):
            continue
        if re.match(r"^Page\s+\d+\s+of\s+\d+$", s, flags=re.I):
            continue
        out.append(ln)
    return "\n".join(out)


def _extract_agenda_decisions(parsed: ParsedPDF, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract agenda-wise records from DTAB and DCC minutes PDFs."""
    # Stitch pages with page markers so we keep exact source_page_number per agenda!
    stitched_parts: list[str] = []
    page_offsets: list[tuple[int, int]] = []  # (char_offset, page_number)
    cursor = 0

    for page in parsed.pages:
        cleaned = _strip_running_headers_and_footers(page.text)
        # Skip cover letter page 1 if it has no AGENDA marker and says "Minutes of the meeting, duly approved"
        if page.page_number == 1 and not re.search(r"\bAGENDA\s+(?:NO\.?|ITEM)\b", cleaned, flags=re.I):
            if re.search(r"\bAll\s+Members\s+of\s+(?:DTAB|DCC)\b|\bYours\s+faithfully\b", cleaned, flags=re.I) or page.used_ocr:
                continue
        page_offsets.append((cursor, page.page_number))
        stitched_parts.append(cleaned)
        cursor += len(cleaned) + 2

    full_body = "\n\n".join(stitched_parts)

    # Truncate before attendees / vote of thanks section
    end_match = re.search(
        r"(?:The\s+meeting\s+ended\s+with\s+vote\s+of\s+thanks|^\s*LIST\s+OF\s+ATTENDEES\b)",
        full_body,
        flags=re.I | re.M,
    )
    if end_match:
        full_body = full_body[: end_match.start()].strip()

    # Match AGENDA NO. 1, AGENDA NO. 1A, AGENDA ITEM NO. 2, ADDITIONAL AGENDA S-1, etc.
    agenda_re = re.compile(
        r"^\s*((?:ADDITIONAL\s+)?AGENDA(?:\s+ITEM)?\s*(?:NO\.?\s*)?[A-Z0-9\-]+)\s*$",
        flags=re.I | re.M,
    )
    matches = list(agenda_re.finditer(full_body))
    if not matches:
        return []

    def page_for_offset(offset: int) -> int:
        pnum = 1
        for off, pn in page_offsets:
            if off <= offset:
                pnum = pn
            else:
                break
        return pnum

    decisions: list[dict[str, Any]] = []

    for i, m in enumerate(matches):
        agenda_label = collapse_whitespace(m.group(1)).upper()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(full_body)
        block = full_body[start:end].strip()
        # Strip section divider heading at tail like "AGENDA RELATED TO MEDICAL DEVICES"
        block = re.sub(r"\n\s*AGENDA\s+RELATED\s+TO\s+[A-Z\s]+\s*$", "", block).strip()
        base_page = page_for_offset(m.start())

        if not block:
            continue

        # Check if agenda has Part-(A) / Part-(B) or roman sub-items (i), (ii) with distinct proposals
        sub_blocks: list[tuple[str, str, int]] = []
        part_matches = list(re.finditer(r"^\s*(Part\s*-\s*\([A-Z]\))\s*$", block, flags=re.I | re.M))
        roman_matches = list(re.finditer(r"^\s*(\((?:i|ii|iii|iv|v|vi)\))\s+", block, flags=re.I | re.M))

        if len(part_matches) >= 2:
            for pi, pm in enumerate(part_matches):
                p_start = pm.end()
                p_end = part_matches[pi + 1].start() if pi + 1 < len(part_matches) else len(block)
                sub_lbl = f"{agenda_label} {collapse_whitespace(pm.group(1))}"
                sub_blocks.append((sub_lbl, block[p_start:p_end].strip(), page_for_offset(start + pm.start())))
        elif len(roman_matches) >= 2 and re.search(r"below-mentioned\s+proposals", block[:250], flags=re.I):
            preamble = block[: roman_matches[0].start()].strip()
            for ri, rm in enumerate(roman_matches):
                r_start = rm.end()
                r_end = roman_matches[ri + 1].start() if ri + 1 < len(roman_matches) else len(block)
                sub_lbl = f"{agenda_label} {rm.group(1)}"
                sub_text = block[r_start:r_end].strip()
                if preamble and not re.search(r"recommend|ratified|approved", sub_text, flags=re.I):
                    sub_text = f"{sub_text}\n\n[Agenda context: {collapse_whitespace(preamble)}]"
                sub_blocks.append((sub_lbl, sub_text, page_for_offset(start + rm.start())))
        else:
            sub_blocks.append((agenda_label, block, base_page))

        for sub_label, sub_text, pnum in sub_blocks:
            # First paragraph / sentence is the agenda subject/title
            paras = [p.strip() for p in re.split(r"\n\s*\n", sub_text) if p.strip()]
            first_para = collapse_whitespace(paras[0]) if paras else collapse_whitespace(sub_text[:200])
            # Trim first_para to first sentence if very long
            if len(first_para) > 260:
                first_para = first_para[:257].rsplit(" ", 1)[0] + "..."

            substances = extract_substances_from_narrative(sub_text)
            if substances:
                # Choose primary substance for drug_name (e.g., "Lindane", "Nicotine Products (Nicotine)")
                primary_names = [s["canonical"] for s in substances]
                # Prefer base moiety if both base and salt mentioned (e.g. Nicotine)
                non_salts = [s["canonical"] for s in substances if not s["is_salt_form"]]
                drug_name = " + ".join(non_salts) if non_salts else " + ".join(primary_names)
            else:
                # Policy / medical device / regulatory subject title
                drug_name = first_para[:160]

            # Strength extraction if any drug strengths mentioned (e.g. "2 mg, 4 mg and 6 mg" for Nicotine pouches)
            strengths = re.findall(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|gm|ml|IU|%)\b", sub_text, flags=re.I)
            strength_str = ", ".join(dict.fromkeys(collapse_whitespace(s) for s in strengths[:6])) if strengths and substances else None

            classification = classify_recommendation(sub_text, first_para)
            summary = summarize_recommendation(sub_text)
            conditions = extract_conditions(sub_text)
            hist_refs = extract_historical_references(sub_text, meta.get("meeting_date"))
            proposal_type = infer_proposal_type(first_para, sub_text, meta["committee_code"])
            supporting = extract_supporting_evidence(sub_text)

            # Check dosage forms if substances exist
            dosage_form = None
            if substances:
                dm = re.search(r"\b(pouches|lotion|tablets?|capsules?|syrups?|injection|cream|ointment|gel|formulations?)\b", sub_text, flags=re.I)
                if dm:
                    dosage_form = dm.group(1).title()

            dec: dict[str, Any] = {
                "committee_code": meta["committee_code"],
                "committee_name": meta["committee_name"],
                "subdivision_name": meta.get("subdivision_name"),
                "meeting_date": meta.get("meeting_date"),
                "publication_date": meta.get("publication_date"),
                "meeting_number": meta.get("meeting_number"),
                "meeting_title": meta.get("title"),
                "agenda_number": sub_label,
                "cdsco_division": "Medical Devices" if "medical device" in sub_text.lower() or "mdr" in sub_text.lower() else meta["committee_code"],
                "application_number": None,
                "drug_name": drug_name,
                "ingredients": substances,
                "fdc_composition": None,
                "is_fdc": False,
                "brand_name": None,
                "manufacturer_name": None,
                "manufacturer_canonical": None,
                "manufacturer_location": None,
                "strength": strength_str,
                "dosage_form": dosage_form,
                "route": None,
                "proposal_type": proposal_type,
                "proposal_description": first_para,
                "recommendation_summary": summary,
                "exact_recommendation": sub_text,
                "decision_classification": classification,
                "conditions": conditions,
                "final_regulatory_action": None,
                "verified_regulatory_status": DEFAULT_UNVERIFIED_STATUS_TEXT,
                "supporting_evidence": supporting,
                "historical_references": hist_refs,
                "original_pdf_url": meta.get("source_url"),
                "source_page_number": pnum,
                "source_raw_text": f"{sub_label}\n{sub_text}",
            }
            conf_level, conf_score, flags = score_decision_confidence(dec, used_ocr=False)
            dec["extraction_confidence"] = conf_level
            dec["confidence_score"] = conf_score
            dec["confidence_flags"] = flags
            decisions.append(dec)

    return decisions


def _extract_fallback_narrative(parsed: ParsedPDF, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Fallback extractor for non-standard or purely scanned CDSCO PDFs."""
    text = clean_pdf_text(parsed.full_text).strip()
    if not text:
        return []
    substances = extract_substances_from_narrative(text)
    classification = classify_recommendation(text, meta.get("title") or "")
    dec: dict[str, Any] = {
        "committee_code": meta["committee_code"],
        "committee_name": meta["committee_name"],
        "subdivision_name": meta.get("subdivision_name"),
        "meeting_date": meta.get("meeting_date"),
        "publication_date": meta.get("publication_date"),
        "meeting_number": meta.get("meeting_number"),
        "meeting_title": meta.get("title"),
        "agenda_number": "1",
        "cdsco_division": meta["committee_code"],
        "application_number": None,
        "drug_name": " + ".join(s["canonical"] for s in substances) if substances else meta.get("title"),
        "ingredients": substances,
        "fdc_composition": None,
        "is_fdc": len(substances) >= 2,
        "brand_name": None,
        "manufacturer_name": None,
        "manufacturer_canonical": None,
        "manufacturer_location": None,
        "strength": None,
        "dosage_form": None,
        "route": None,
        "proposal_type": infer_proposal_type(meta.get("title") or "", text, meta["committee_code"]),
        "proposal_description": meta.get("title"),
        "recommendation_summary": summarize_recommendation(text),
        "exact_recommendation": text[:8000],
        "decision_classification": classification,
        "conditions": extract_conditions(text),
        "final_regulatory_action": None,
        "verified_regulatory_status": DEFAULT_UNVERIFIED_STATUS_TEXT,
        "supporting_evidence": extract_supporting_evidence(text),
        "historical_references": extract_historical_references(text, meta.get("meeting_date")),
        "original_pdf_url": meta.get("source_url"),
        "source_page_number": 1,
        "source_raw_text": text[:8000],
    }
    conf_level, conf_score, flags = score_decision_confidence(dec, used_ocr=bool(parsed.ocr_pages))
    flags.append("fallback_narrative_extraction")
    dec["extraction_confidence"] = "Low" if conf_level != "Low" else conf_level
    dec["confidence_score"] = min(conf_score, 0.5)
    dec["confidence_flags"] = flags
    return [dec]


_APPROVED_FORM_STRIP_RE = re.compile(
    r"\b(?:"
    r"bulk\s+drugs?|tablets?|capsules?|injections?|suspensions?|solutions?|syrups?|creams?|gels?|"
    r"ointments?|drops?|sprays?|powders?|infusions?|vials?|ampoules?|prefilled\s+syringes?|"
    r"film[\s\-]*coated|sugar[\s\-]*coated|enteric[\s\-]*coated|chewable|dispersible|"
    r"extended[\s\-]*release|sustained[\s\-]*release|modified[\s\-]*release|delayed[\s\-]*release|"
    r"controlled[\s\-]*release|immediate[\s\-]*release|oral|topical|ophthalmic|nasal|rectal|"
    r"intravenous|intramuscular|subcutaneous|sterile|lyophilized|concentrate|emulsion|lotion|"
    r"shampoo|patch|inhaler|inhalation|spot[\s\-]*on|for\s+injection|for\s+oral|vet\.?|"
    r"ip|bp|usp|ph\.?\s*eur\.?|each\s+ml\s+contains|eq\.?\s*to|equivalent\s+to|additional\s+indication"
    r")\b",
    flags=re.I,
)
_APPROVED_STRENGTH_RE = re.compile(
    r"\b\d+(?:\.\d+)?(?:\s*[/\-–]\s*\d+(?:\.\d+)?)*\s*"
    r"(?:mg|mcg|ug|µg|g|gm|kg|ml|l|iu|u|%|w/v|w/w|v/v|m/v|mmol|meq|million\s+iu)(?:\s*/\s*\d*(?:\.\d+)?\s*(?:ml|g|mg|l|vial|dose|puff|actuation))?\b",
    flags=re.I,
)


def _clean_salt_token(fragment: str) -> str:
    s = collapse_whitespace(fragment)
    s = re.sub(r"^(?:fdc\s+of|fixed\s+dose\s+combination\s+of|combination\s+of)\s+", "", s, flags=re.I)
    s = _APPROVED_STRENGTH_RE.sub(" ", s)
    s = _APPROVED_FORM_STRIP_RE.sub(" ", s)
    s = re.sub(r"\([^)]{0,40}\)", " ", s)
    s = re.sub(r"[^A-Za-z0-9\-\s]", " ", s)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", " ", s)
    s = re.sub(r"\b(?:and|with|for|in|of|to|as|by|per|each|contains|containing|new|drug|drugs)\b", " ", s, flags=re.I)
    s = " ".join(s.split()).strip(" -")
    return s


def _parse_approved_salt_and_fdc(drug_text: str, strength_col: str = "") -> dict[str, Any]:
    """Classify an official CDSCO Approved New Drug entry cleanly as Single Salt or FDC."""
    cleaned_drug = collapse_whitespace(drug_text).rstrip(".,; ")
    combined_for_strength = f"{cleaned_drug} {collapse_whitespace(strength_col)}".strip()

    # Extract dosage form & strength from drug text or dedicated strength column
    strength_matches = [m.group(0).strip() for m in _APPROVED_STRENGTH_RE.finditer(combined_for_strength)]
    strength_val = collapse_whitespace(strength_col) or (", ".join(dict.fromkeys(strength_matches[:5])) if strength_matches else None)

    form_match = re.search(
        r"\b(Bulk\s+Drug|Film[\s\-]*Coated\s+Tablets?|Tablets?|Capsules?|Injection|Suspension|Solution|Syrup|Cream|Gel|Ointment|Drops|Spray|Powder|Infusion|Lotion|Shampoo|Inhaler|Patch|Spot[\s\-]*on)\b",
        combined_for_strength,
        flags=re.I,
    )
    dosage_form = form_match.group(1) if form_match else None

    # Determine candidate salt parts
    raw_parts: list[str] = []
    explicit_fdc_hint = bool(re.search(r"\+|fixed\s+dose\s+combination|\bfdc\b|\bcombination\s+of\b", cleaned_drug, flags=re.I))

    if "+" in cleaned_drug:
        raw_parts = [p.strip() for p in cleaned_drug.split("+") if p.strip()]
    elif re.search(r"\s+(?:&|and|with)\s+", cleaned_drug, flags=re.I):
        # Split on & / and / with, then check whether parts represent genuinely distinct salts
        # (NOT "Letermovir Bulk Drug & Letermovir Tablets 240mg and 480mg")
        split_parts = [p.strip() for p in re.split(r"\s*(?:&|\band\b|\bwith\b)\s*", cleaned_drug, flags=re.I) if p.strip()]
        raw_parts = split_parts
    else:
        raw_parts = [cleaned_drug]

    salts: list[str] = []
    seen_heads: set[str] = set()
    for part in raw_parts:
        tok = _clean_salt_token(part)
        if not tok or len(tok) < 3:
            continue
        # Deduplicate same base molecule repeated as "Drug Bulk Drug & Drug Tablets"
        lead_word = tok.split()[0].lower()
        if lead_word in seen_heads:
            continue
        seen_heads.add(lead_word)
        salts.append(tok)

    # Also fallback to parse_drug_cell if cleaning yielded nothing
    if not salts:
        parsed_fallback = parse_drug_cell(cleaned_drug)
        for ing in parsed_fallback.get("ingredients") or []:
            nm = ing.get("canonical") if isinstance(ing, dict) else str(ing)
            if nm and nm.lower() not in seen_heads:
                seen_heads.add(nm.lower())
                salts.append(nm)

    is_fdc = len(salts) >= 2 and (explicit_fdc_hint or "+" in cleaned_drug or len(salts) >= 2)
    # Guard: if there was NO '+' and NO explicit FDC wording, ensure the second salt isn't just a short qualifier
    if is_fdc and not explicit_fdc_hint:
        valid_salts = [s for s in salts if len(s) >= 4 and not re.match(r"^(?:salt|acid|base|sodium|potassium|hydrochloride|fumarate|maleate|mesylate|tosylate|sulphate|sulfate|citrate|acetate|phosphate|tartrate|monohydrate|dihydrate)$", s, flags=re.I)]
        if len(valid_salts) < 2:
            is_fdc = False
            salts = valid_salts or salts[:1]

    fdc_composition = " + ".join(salts) if is_fdc else None
    ingredients = [{"canonical": s, "raw": s, "is_salt_form": False} for s in salts]

    return {
        "drug_name": cleaned_drug[:240] or (salts[0] if salts else "Approved New Drug"),
        "ingredients": ingredients,
        "active_ingredients_text": " + ".join(salts) if salts else cleaned_drug[:180],
        "is_fdc": is_fdc,
        "fdc_composition": fdc_composition,
        "strength": strength_val[:120] if strength_val else None,
        "dosage_form": dosage_form,
        "proposal_type": "FDC" if is_fdc else "Single Salt",
    }


def _is_approved_drugs_table_header(row: list[str]) -> bool:
    cells = [collapse_whitespace(c).lower() for c in row]
    joined = " ".join(cells)
    if not joined or len(joined) > 180:
        return False
    has_name = any(k in joined for k in ("name of new drug", "name of drug", "name of the drug", "drug name", "product name"))
    has_date_or_ind = any(k in joined for k in ("date of approval", "date of issue", "indication", "approval date", "strength"))
    return has_name and has_date_or_ind


def _extract_approved_new_drugs_decisions(parsed: ParsedPDF, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract official CDSCO Approved New Drugs (Single Salts & FDCs) from yearly CDSCO PDF tables."""
    raw_rows: list[dict[str, Any]] = []
    active: dict[str, Any] | None = None
    col_map: dict[str, int | None] = {"sno": 0, "drug": 1, "strength": None, "indication": 2, "date": 3}

    for page in parsed.pages:
        for table in page.tables:
            if not table or len(table[0]) < 3:
                continue

            start_idx = 0
            if _is_approved_drugs_table_header(table[0]):
                start_idx = 1
                hdrs = [collapse_whitespace(c).lower() for c in table[0]]
                ncols = len(hdrs)
                col_sno = next((i for i, h in enumerate(hdrs) if any(k in h for k in ("s.no", "s. no", "sr.", "sl.", "sno"))), 0)
                col_drug = next((i for i, h in enumerate(hdrs) if any(k in h for k in ("name of", "drug", "product"))), 1)
                col_str = next((i for i, h in enumerate(hdrs) if "strength" in h or "dosage" in h), None)
                col_ind = next((i for i, h in enumerate(hdrs) if "indication" in h or "category" in h or "use" in h), None)
                col_date = next((i for i, h in enumerate(hdrs) if "date" in h or "issue" in h or "approv" in h), ncols - 1)
                if col_ind is None and ncols >= 4:
                    for ci in range(ncols):
                        if ci not in (col_sno, col_drug, col_str, col_date):
                            col_ind = ci
                            break
                col_map = {"sno": col_sno, "drug": col_drug, "strength": col_str, "indication": col_ind, "date": col_date}

            for row in table[start_idx:]:
                if _is_approved_drugs_table_header(row):
                    continue
                def _g(idx: int | None) -> str:
                    if idx is None or idx >= len(row):
                        return ""
                    return collapse_whitespace(row[idx])

                sno = _g(col_map["sno"])
                drug_txt = _g(col_map["drug"])
                str_txt = _g(col_map["strength"])
                ind_txt = _g(col_map["indication"])
                date_txt = _g(col_map["date"])

                if not any((sno, drug_txt, str_txt, ind_txt, date_txt)):
                    continue

                # Skip page header/title rows embedded inside table
                if not sno and re.match(r"^list\s+of\s+(?:new\s+)?drugs?\s+approved", drug_txt, flags=re.I):
                    continue

                is_new_row = bool(re.match(r"^\d{1,4}\.?$", sno)) or (bool(drug_txt) and bool(date_txt))
                if not is_new_row and active is not None:
                    # Continuation row across line/page break
                    if drug_txt:
                        active["drug_txt"] = f"{active['drug_txt']} {drug_txt}".strip()
                    if str_txt:
                        active["str_txt"] = f"{active['str_txt']} {str_txt}".strip()
                    if ind_txt:
                        active["ind_txt"] = f"{active['ind_txt']} {ind_txt}".strip()
                    if date_txt and not active["date_txt"]:
                        active["date_txt"] = date_txt
                    continue

                if not drug_txt:
                    continue

                active = {
                    "sno": sno.rstrip(".") or str(len(raw_rows) + 1),
                    "drug_txt": drug_txt,
                    "str_txt": str_txt,
                    "ind_txt": ind_txt,
                    "date_txt": date_txt,
                    "page": page.page_number,
                }
                raw_rows.append(active)

    decisions: list[dict[str, Any]] = []
    # Infer fallback year from document title if a row date is missing
    year_m = re.search(r"\b(19\d{2}|20\d{2})\b", meta.get("title") or "")
    fallback_date = meta.get("meeting_date") or (f"{year_m.group(1)}-01-01" if year_m else None)

    for idx, item in enumerate(raw_rows, start=1):
        parsed_drug = _parse_approved_salt_and_fdc(item["drug_txt"], item["str_txt"])
        approval_date = parse_date_to_iso(item["date_txt"]) or fallback_date
        indication = item["ind_txt"] or "Approved by CDSCO New Drugs Division."
        drug_kind = "FDC" if parsed_drug["is_fdc"] else "Single Salt"
        exact_rec = f"Official CDSCO New Drug Approval ({drug_kind}). Indication: {indication}"
        if item["date_txt"]:
            exact_rec += f" Date of Approval: {item['date_txt']}."

        dec: dict[str, Any] = {
            "committee_code": "APPROVED_DRUGS",
            "committee_name": "CDSCO Approved New Drugs",
            "subdivision_name": drug_kind,
            "meeting_date": approval_date,
            "publication_date": meta.get("publication_date"),
            "meeting_number": None,
            "meeting_title": meta.get("title"),
            "agenda_number": item["sno"] or str(idx),
            "cdsco_division": "New Drugs Division",
            "application_number": None,
            "drug_name": parsed_drug["drug_name"],
            "ingredients": parsed_drug["ingredients"],
            "active_ingredients_text": parsed_drug["active_ingredients_text"],
            "fdc_composition": parsed_drug["fdc_composition"],
            "is_fdc": parsed_drug["is_fdc"],
            "brand_name": None,
            "manufacturer_name": None,
            "manufacturer_canonical": None,
            "manufacturer_location": None,
            "strength": parsed_drug["strength"],
            "dosage_form": parsed_drug["dosage_form"],
            "route": None,
            "proposal_type": drug_kind,
            "proposal_description": item["drug_txt"],
            "recommendation_summary": indication[:320],
            "exact_recommendation": exact_rec,
            "decision_classification": "Approval Recommended",
            "conditions": None,
            "final_regulatory_action": f"Officially Approved by CDSCO ({drug_kind})",
            "verified_regulatory_status": "Officially Approved by CDSCO (New Drugs Division)",
            "verification_status": "Verified",
            "supporting_evidence": meta.get("title"),
            "historical_references": [],
            "original_pdf_url": meta.get("source_url"),
            "source_page_number": item["page"],
            "source_raw_text": f"{item['sno']} | {item['drug_txt']} | {item['ind_txt']} | {item['date_txt']}",
            "extraction_confidence": "High",
            "confidence_score": 0.95,
            "confidence_flags": [],
        }
        decisions.append(dec)

    return decisions


def extract_decisions_from_pdf(
    pdf_path: Path | str,
    hints: dict[str, Any] | None = None,
    enable_ocr: bool = True,
) -> dict[str, Any]:
    """Run end-to-end parsing and structured decision extraction on a single CDSCO PDF."""
    parsed = parse_pdf(pdf_path, enable_ocr=enable_ocr)
    meta = detect_document_metadata(parsed, hints=hints)

    # Strategy selection:
    # 0. Official CDSCO Approved New Drugs yearly lists (Single Salts & FDCs)
    decisions: list[dict[str, Any]] = []
    if meta["committee_code"] == "APPROVED_DRUGS" or re.search(
        r"list\s+of\s+(?:new\s+)?drugs?\s+approved|additional\s+approval\s+status\s+of\s+drugs",
        f"{meta.get('title') or ''} {parsed.file_path.name}",
        flags=re.I,
    ):
        decisions = _extract_approved_new_drugs_decisions(parsed, meta)

    # 1. DTAB/DCC agenda-wise minutes if AGENDA NO. markers present
    if not decisions and (
        meta["committee_code"] in ("DTAB", "DCC")
        or re.search(
            r"^\s*(?:ADDITIONAL\s+)?AGENDA(?:\s+ITEM)?\s*(?:NO\.?\s*)?\d", parsed.full_text, flags=re.I | re.M
        )
    ):
        decisions = _extract_agenda_decisions(parsed, meta)

    # 2. Tabular SEC / Technical Committee / Apex / IND / NDAC
    if not decisions:
        decisions = _extract_tabular_decisions(parsed, meta)

    # 3. Fallback narrative extractor (ensures scanned / irregular documents still get indexed & queued for review)
    if not decisions:
        decisions = _extract_fallback_narrative(parsed, meta)

    return {
        "document": {
            "title": meta["title"],
            "committee_code": meta["committee_code"],
            "committee_name": meta["committee_name"],
            "subdivision_name": meta.get("subdivision_name"),
            "meeting_date": meta.get("meeting_date"),
            "publication_date": meta.get("publication_date"),
            "meeting_number": meta.get("meeting_number"),
            "source_url": meta.get("source_url"),
            "source_page_url": meta.get("source_page_url"),
            "local_pdf_path": str(parsed.file_path),
            "file_sha256": parsed.file_sha256,
            "file_size_bytes": parsed.file_size_bytes,
            "page_count": parsed.page_count,
            "is_scanned": parsed.is_scanned,
            "processing_status": "extracted" if decisions else "failed",
        },
        "decisions": decisions,
        "warnings": parsed.warnings,
        "ocr_pages": parsed.ocr_pages,
    }
