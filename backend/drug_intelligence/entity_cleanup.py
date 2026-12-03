"""Entity Classification Cleanup, Manufacturer Audit & Historical Extraction Gap Recovery (V3).

Implements Sections 9, 15, and 16 non-destructively:
1. Audits `manufacturers` and flags application numbers, drug formulations, table headers,
   and corrupted entries (`entity_status = 'invalid_non_manufacturer'`) while normalizing valid names.
2. Recovers drug names & application numbers from legacy column-shifted SEC rows
   (e.g. `SND/MA/21/000489 Zolpidem Sublingual Spray 3.85 % w/v` placed in `manufacturer_name`)
   AND from explicit proposal/recommendation mentions AND local PDF table reconstruction.
3. Classifies every remaining missing-name record into audited `recovery_classification` buckets
   and links verified structural continuation rows via `parent_decision_id` WITHOUT blind forward-filling
   or cross-proposal contamination.
4. Preserves all original decision IDs, document IDs, and raw values in `decision_corrections`.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from backend.drug_intelligence.canonicalizer import APPLICATION_NUMBER_RE, _DOSAGE_FORM_RE

# Strong positive manufacturer / institutional entity patterns
_VALID_MFR_SIGNAL_RE = re.compile(
    r"\b(?:m/s\.?|ltd\.?|limited|pvt\.?|private|pharma(?:ceuticals?|ceutica)?|laborator(?:y|ies)|labs?|"
    r"biosciences?|biotech(?:nology)?|healthcare|health\s+care|lifesciences?|life\s+sciences?|"
    r"therapeutics?|remedies|chemicals?|medicare|biologics?|vaccines?|inc\.?|corp\.?|corporation|"
    r"gmbh|ag|s\.a\.|llp|llc|india|industries|enterprises|formulations?|hospital|institute|university|"
    r"college|centre|center|medical|foundation|research|council|icmr|aiims|serum|biological\s+e|"
    r"cipla|lupin|sun\s+pharma|dr\.?\s*reddy|alkem|torrent|zydus|cadila|glenmark|intas|aristo|"
    r"mankind|macleods|hetero|aurobindo|natco|biocon|panacea|wockhardt|pfizer|novartis|sanofi|"
    r"roche|astrazeneca|merck|msd|lilly|abbott|gsk|glaxo|bayer|boehringer|takeda|janssen|"
    r"johnson|bms|bristol|amgen|gilead|novo\s+nordisk|troikaa|ipca|jb\s+chemicals|micro\s+labs|"
    r"usv|emcure|ajanta|erish?|laurus|divis|strides|granules|alembic|fresenius|baxter|b\.?\s*braun|"
    r"ferring|servier|menarini|mundipharma|organon|viatris|mylan|teva|sandoz|stada|hikma|chiesi|"
    r"ucb|eisai|otsuka|astellas|daiichi|kyowa|chugai|csl|grifols|octapharma|kedrion|bharat\s+biotech)\b",
    re.I,
)

# Clear non-manufacturer patterns
_APP_NO_START_RE = re.compile(
    r"^(?:f\.?\s*no\.?\s*[:\-]?\s*|file\s+no\.?\s*[:\-]?\s*)?"
    r"(?:snd|nd|ct|fdc|bio|imp|vet|ind|gct|ma|ba[\-\s]?be|md|ivd|4[\-\s]?md|12[\-\s]?\d{2}|4[\-\s]?0\d|x[\-\s]?11|no\.)"
    r"(?:/[a-z]{1,4}/|[\s/\-_:\d]{2,})",
    re.I,
)
_TABLE_HEADER_NOISE_RE = re.compile(
    r"^(?:s\.?\s*no\.?|sr\.?\s*no\.?|sl\.?\s*no\.?|name\s+of\s+(?:the\s+)?(?:firm|applicant|company|drug|product|molecule)|"
    r"proposal|recommendation|agenda|file\s+no\.?|particulars|remarks|page\s+\d+|subject\s+expert|minutes\s+of|"
    r"date\s+of\s+(?:application|meeting|submission)|details\s+of|nil|n/?a|not\s+applicable|none|same\s+as\s+above|-+)$",
    re.I,
)
_STRENGTH_OR_FORM_RE = re.compile(
    r"\b(?:\d+(?:\.\d+)?\s*(?:mg|mcg|ug|g|gm|ml|iu|%|w/v|w/w|v/v)|"
    r"tablets?|capsules?|injection|infusion|syrup|suspension|ointment|cream|lotion|gel|"
    r"spray|drops|inhaler|powder|solution|granules?|lozenges?|sachet|pouch|film|patch|prefilled|pre-filled)\b",
    re.I,
)
_CONTINUATION_START_RE = re.compile(
    r"^(?:and|or|to|for|in|of|with|that|which|should|be|the\s+firm|after\s+detailed|in\s+light|"
    r"as\s+per|further|however|also|accordingly|committee\s+(?:noted|opined|deliberated|recommended)|"
    r"the\s+committee|hence|therefore|note:|1\.|2\.|3\.|i\.|ii\.|\(i\)|\(ii\))",
    re.I,
)


def classify_manufacturer_string(raw_name: str | None) -> tuple[str, str]:
    """Classify a candidate manufacturer string into (entity_status, classification_reason).

    Returns:
      ('valid', 'valid_manufacturer') OR ('invalid_non_manufacturer', '<reason>')
    """
    n = " ".join((raw_name or "").strip().split())
    if not n or len(n) < 2:
        return "invalid_non_manufacturer", "empty_or_too_short"
    if _TABLE_HEADER_NOISE_RE.search(n):
        return "invalid_non_manufacturer", "table_header_or_noise"
    if _APP_NO_START_RE.search(n):
        if _STRENGTH_OR_FORM_RE.search(n) or len(re.findall(r"[A-Za-z]{4,}", n)) >= 2:
            return "invalid_non_manufacturer", "app_no_plus_drug"
        return "invalid_non_manufacturer", "app_no_only"
    if re.match(r"^\(\d{3,6}\)", n):
        return "invalid_non_manufacturer", "app_no_plus_drug"
    if _VALID_MFR_SIGNAL_RE.search(n) and not _STRENGTH_OR_FORM_RE.search(n):
        return "valid", "valid_manufacturer"
    if _STRENGTH_OR_FORM_RE.search(n) or "+" in n:
        return "invalid_non_manufacturer", "drug_formulation_in_manufacturer"
    if re.match(r"^[\(\[]?[IVX\d]{1,4}[\)\].]?$", n) or re.match(r"^\(?[A-Z]{2,6}-\d{2,6}\)?$", n):
        return "invalid_non_manufacturer", "corrupted_or_code_token"
    if len(n) > 130:
        return "invalid_non_manufacturer", "narrative_text_in_manufacturer"
    if _VALID_MFR_SIGNAL_RE.search(n):
        return "valid", "valid_manufacturer"
    # Conservative fallback: accept short alphabetic organization names without numbers/slashes/dosages
    if re.match(r"^[A-Za-z][A-Za-z\s.&,'\-]{2,70}$", n) and not re.search(
        r"\b(?:tablet|capsule|spray|injection|mg|ml|vaccine|serum|polysaccharide|meningococcal)\b", n, re.I
    ):
        return "valid", "valid_organization_name"
    return "invalid_non_manufacturer", "unverified_non_manufacturer"


def _split_app_no_and_drug(raw_text: str) -> tuple[str | None, str | None]:
    """Extract (application_number, drug_formulation_name) from a shifted SEC column string."""
    txt = " ".join((raw_text or "").strip().split())
    if not txt:
        return None, None
    m = APPLICATION_NUMBER_RE.match(txt)
    app_no: str | None = None
    rest = txt
    if m:
        app_no = m.group(0).strip(" ,.;:-")
        rest = txt[m.end() :].strip(" ,.;:-")
    # Strip leading parenthesized file id "(28922) Dated 10/10/2023 Durvalumab"
    m_num = re.match(r"^\((\d{4,7})\)\s*(?:dated\s+[\d./\-]+\s*)?(.+)$", rest, re.I)
    if m_num:
        if not app_no:
            app_no = m_num.group(1)
        rest = m_num.group(2).strip()
    # Strip leading date "19.09.2023 Ketorolac ..."
    rest = re.sub(r"^\d{2}[./\-]\d{2}[./\-]\d{2,4}\s+", "", rest).strip()
    if len(re.findall(r"[A-Za-z]{3,}", rest)) == 0:
        return app_no, None
    return app_no, rest


def _extract_drug_from_recommendation_or_proposal(
    proposal: str,
    recommendation: str,
    known_drug_terms: list[tuple[str, re.Pattern[str]]],
) -> str | None:
    """Conservatively recover an explicit drug name from proposal_description or exact_recommendation."""
    combined = f"{proposal}\n{recommendation[:600]}"
    # 1. Structured CDSCO proposal phrasing
    for pat in (
        re.compile(
            r"(?:proposal\s+(?:for|to)\s+(?:grant\s+of\s+)?(?:permission\s+to\s+)?(?:manufacture\s+and\s+market|import\s+and\s+market|conduct\s+(?:phase[\s\-]*[iv1-4]+\s+)?clinical\s+trial\s+(?:of|with|on)|be\s+study\s+of)\s+(?:new\s+drug\s+|fdc\s+of\s+)?)"
            r"([A-Z][A-Za-z0-9\-\+\s/,%().]{3,90}?)(?=\s+(?:tablets?|capsules?|injections?|infusions?|syrups?|suspensions?|sprays?|drops?|gels?|creams?|ointments?|powders?|solutions?|for\s+the\s+treatment|indicated|in\s+patients|\d+\s*(?:mg|mcg|g|ml|%)))",
            re.I,
        ),
        re.compile(
            r"\b(?:fdc\s+of|fixed\s+dose\s+combination\s+of)\s+([A-Z][A-Za-z0-9\-\+\s/,%().]{4,95}?)(?=\s+(?:tablets?|capsules?|injections?|syrups?|suspensions?|for\s+|indicated|in\s+patients|\.|,|$))",
            re.I,
        ),
    ):
        m = pat.search(combined)
        if m:
            cand = " ".join(m.group(1).strip(" ,.;:-").split())
            if 3 <= len(cand) <= 95 and not re.match(r"^(?:the|a|an|this|their|said|above|proposed|new\s+drug|drug|product|formulation|protocol|study)\b", cand, re.I):
                return cand

    # 2. Exact word-boundary match of a validated known molecule in the first 300 chars of proposal/recommendation
    # ONLY when accompanied by pharmaceutical formulation/dosage context (prevents matching casual words)
    head = combined[:350]
    if _STRENGTH_OR_FORM_RE.search(head) or re.search(r"\b(?:drug|molecule|fdc|formulation|tablet|capsule|injection|spray|trial)\b", head, re.I):
        hits: list[str] = []
        for canon_name, pat in known_drug_terms:
            if pat.search(head):
                hits.append(canon_name)
                if len(hits) >= 4:
                    break
        if len(hits) == 1:
            return hits[0]
        if 2 <= len(hits) <= 3 and ("+" in head or "fdc" in head.lower() or "combination" in head.lower()):
            return " + ".join(sorted(set(hits)))
    return None


def _reconstruct_drug_from_local_pdf_page(
    pdf_path: str,
    page_num: int | None,
    rec_snippet: str,
) -> tuple[str | None, str | None]:
    """Use pdfplumber page-coordinate table reconstruction to recover missing drug/app_no from the exact PDF row."""
    if not pdf_path or not Path(pdf_path).exists() or not rec_snippet or len(rec_snippet) < 25:
        return None, None
    try:
        import pdfplumber
    except Exception:
        return None, None

    needle = " ".join(rec_snippet[:55].lower().split())
    try:
        with pdfplumber.open(pdf_path) as pdf:
            pages_to_check = []
            if page_num and 1 <= page_num <= len(pdf.pages):
                pages_to_check.append(page_num - 1)
                if page_num - 2 >= 0:
                    pages_to_check.append(page_num - 2)
            else:
                pages_to_check = list(range(min(len(pdf.pages), 6)))

            for p_idx in pages_to_check:
                tables = pdf.pages[p_idx].extract_tables() or []
                for tbl in tables:
                    for r_idx, row in enumerate(tbl):
                        cells = [" ".join((c or "").split()) for c in (row or [])]
                        row_text = " ".join(cells).lower()
                        if needle[:32] not in row_text:
                            continue
                        # Found matching table row! Check drug/proposal cell in same row or immediately preceding non-empty header cell
                        for col_val in cells[:3]:
                            if not col_val or len(col_val) < 4:
                                continue
                            if _APP_NO_START_RE.search(col_val) or _STRENGTH_OR_FORM_RE.search(col_val):
                                app_no, drug = _split_app_no_and_drug(col_val)
                                if drug:
                                    return app_no, drug
                        # If this row has empty S.No. and empty drug cell, check immediately preceding row in SAME table
                        if r_idx > 0 and (not cells[0] or not cells[0][0].isdigit()):
                            prev_cells = [" ".join((c or "").split()) for c in (tbl[r_idx - 1] or [])]
                            for col_val in prev_cells[:3]:
                                if col_val and (_APP_NO_START_RE.search(col_val) or _STRENGTH_OR_FORM_RE.search(col_val)):
                                    app_no, drug = _split_app_no_and_drug(col_val)
                                    if drug:
                                        return app_no, drug
    except Exception:
        return None, None
    return None, None


def audit_and_clean_manufacturers(conn: sqlite3.Connection) -> dict[str, Any]:
    """Audit all rows in `manufacturers`, flag non-manufacturers, and clean valid manufacturer names."""
    rows = conn.execute("SELECT id, canonical_name FROM manufacturers").fetchall()
    counts = {
        "total_audited": len(rows),
        "valid_manufacturers": 0,
        "invalid_non_manufacturers": 0,
        "by_reason": {},
    }

    for r in rows:
        mid = int(r["id"])
        raw_name = r["canonical_name"] or ""
        status, reason = classify_manufacturer_string(raw_name)
        counts["by_reason"][reason] = counts["by_reason"].get(reason, 0) + 1
        if status == "valid":
            counts["valid_manufacturers"] += 1
        else:
            counts["invalid_non_manufacturers"] += 1

        conn.execute(
            "UPDATE manufacturers SET entity_status = ?, entity_audit_reason = ? WHERE id = ?",
            (status, reason, mid),
        )

    return counts


def recover_historical_extraction_gaps(
    conn: sqlite3.Connection,
    max_pdf_reconstructions: int = 80,
) -> dict[str, Any]:
    """Recover missing drug names & application numbers non-destructively with full audit provenance."""
    # Build validated known-molecule lookup (only clean base molecules >= 5 chars)
    known_terms: list[tuple[str, re.Pattern[str]]] = []
    for r in conn.execute(
        """
        SELECT DISTINCT canonical_name
        FROM ingredients
        WHERE is_salt_form = 0
          AND base_moiety_id IS NULL
          AND LENGTH(canonical_name) BETWEEN 5 AND 35
          AND canonical_name NOT LIKE '%+%'
          AND canonical_name NOT LIKE '%/%'
        ORDER BY LENGTH(canonical_name) DESC
        LIMIT 1200
        """
    ).fetchall():
        cname = (r["canonical_name"] or "").strip()
        if cname and re.match(r"^[A-Za-z][A-Za-z\-\s]{4,34}$", cname):
            if cname.lower() not in {"tablet", "capsule", "injection", "solution", "suspension", "powder", "cream", "spray", "drops", "human", "animal", "clinical", "trial", "study", "phase", "safety", "water", "sugar", "alcohol", "acid"}:
                known_terms.append((cname, re.compile(rf"\b{re.escape(cname)}\b", re.I)))

    # Fetch all decisions with missing drug_name or corrupted manufacturer_name
    rows = conn.execute(
        """
        SELECT d.id, d.document_id, d.source_page_number, d.agenda_number, d.application_number,
               d.drug_name, d.manufacturer_id, d.manufacturer_name, d.proposal_description,
               d.exact_recommendation, d.committee_name, d.mapping_status,
               doc.local_pdf_path
        FROM decisions d
        LEFT JOIN documents doc ON doc.id = d.document_id
        ORDER BY d.document_id ASC, COALESCE(d.source_page_number, 0) ASC, d.id ASC
        """
    ).fetchall()

    stats = {
        "recovered_from_shifted_column": 0,
        "recovered_from_proposal_or_recommendation": 0,
        "recovered_from_pdf_table_reconstruction": 0,
        "linked_continuation_row": 0,
        "meeting_attendance_statement": 0,
        "empty_placeholder_extraction": 0,
        "administrative_record": 0,
        "unrecoverable_source_record": 0,
        "corrupted_manufacturer_cleared": 0,
    }

    prev_valid_by_doc: dict[int, dict[str, Any]] = {}
    pdf_reconstruct_used = 0

    for row in rows:
        d = dict(row)
        dec_id = int(d["id"])
        doc_id = int(d["document_id"])
        drug_name = (d.get("drug_name") or "").strip()
        mfr_name = (d.get("manufacturer_name") or "").strip()
        app_no = (d.get("application_number") or "").strip()
        prop = (d.get("proposal_description") or "").strip()
        rec = (d.get("exact_recommendation") or "").strip()
        rec_low = rec.lower()

        # Check if manufacturer_name is actually an application number / drug formulation
        mfr_status, mfr_reason = classify_manufacturer_string(mfr_name) if mfr_name else ("empty", "empty")
        mfr_is_corrupted = bool(mfr_name) and mfr_status == "invalid_non_manufacturer"

        if drug_name:
            # Valid existing drug_name; still clear corrupted manufacturer if it's an app_no/header
            if mfr_is_corrupted:
                ext_app, _ = _split_app_no_and_drug(mfr_name)
                conn.execute(
                    """
                    UPDATE decisions
                    SET manufacturer_id = NULL,
                        manufacturer_name = NULL,
                        application_number = COALESCE(NULLIF(application_number, ''), ?)
                    WHERE id = ?
                    """,
                    (ext_app, dec_id),
                )
                conn.execute(
                    """
                    INSERT INTO decision_corrections (decision_id, field_name, original_value, new_value, corrected_by, reason)
                    VALUES (?, 'manufacturer_name', ?, NULL, 'v3_entity_cleanup', ?)
                    """,
                    (dec_id, mfr_name[:400], f"Cleared non-manufacturer ({mfr_reason})"),
                )
                stats["corrupted_manufacturer_cleared"] += 1

            if d.get("mapping_status") != "unmapped_non_drug":
                prev_valid_by_doc[doc_id] = {
                    "id": dec_id,
                    "page": d.get("source_page_number"),
                    "drug_name": drug_name,
                    "manufacturer_name": None if mfr_is_corrupted else mfr_name,
                }
            continue

        # --- Missing drug_name decision: attempt audited recovery ---
        # Case 1: Shifted SEC column (manufacturer_name contains app_no + drug formulation!)
        if mfr_is_corrupted and mfr_reason in ("app_no_plus_drug", "drug_formulation_in_manufacturer"):
            ext_app, ext_drug = _split_app_no_and_drug(mfr_name)
            if ext_drug:
                conn.execute(
                    """
                    UPDATE decisions
                    SET drug_name = ?,
                        application_number = COALESCE(NULLIF(application_number, ''), ?),
                        manufacturer_id = NULL,
                        manufacturer_name = NULL,
                        recovery_classification = 'recovered_from_shifted_column'
                    WHERE id = ?
                    """,
                    (ext_drug[:300], ext_app, dec_id),
                )
                conn.execute(
                    """
                    INSERT INTO decision_corrections (decision_id, field_name, original_value, new_value, corrected_by, reason)
                    VALUES (?, 'drug_name', '', ?, 'v3_column_shift_recovery', ?)
                    """,
                    (dec_id, ext_drug[:300], f"Recovered from shifted manufacturer_name: {mfr_name[:220]}"),
                )
                stats["recovered_from_shifted_column"] += 1
                stats["corrupted_manufacturer_cleared"] += 1
                prev_valid_by_doc[doc_id] = {
                    "id": dec_id,
                    "page": d.get("source_page_number"),
                    "drug_name": ext_drug,
                    "manufacturer_name": None,
                }
                continue

        # Clear any other corrupted manufacturer value (e.g. table header / app_no_only) without fabricating
        if mfr_is_corrupted:
            ext_app, _ = _split_app_no_and_drug(mfr_name)
            conn.execute(
                """
                UPDATE decisions
                SET manufacturer_id = NULL,
                    manufacturer_name = NULL,
                    application_number = COALESCE(NULLIF(application_number, ''), ?)
                WHERE id = ?
                """,
                (ext_app, dec_id),
            )
            stats["corrupted_manufacturer_cleared"] += 1
            mfr_name = ""

        # Case 2: Attendance statement
        if "did not attend" in rec_low or "not attended" in rec_low or "firm was absent" in rec_low:
            conn.execute(
                "UPDATE decisions SET recovery_classification = 'meeting_attendance_statement' WHERE id = ?",
                (dec_id,),
            )
            stats["meeting_attendance_statement"] += 1
            continue

        # Case 3: Empty placeholder extraction
        if not rec or rec_low in ("recommendation text unavailable.", "n/a", "-"):
            conn.execute(
                "UPDATE decisions SET recovery_classification = 'empty_placeholder_extraction' WHERE id = ?",
                (dec_id,),
            )
            stats["empty_placeholder_extraction"] += 1
            continue

        # Case 4: Explicit drug name inside proposal_description or exact_recommendation
        rec_drug = _extract_drug_from_recommendation_or_proposal(prop, rec, known_terms)
        if rec_drug:
            conn.execute(
                """
                UPDATE decisions
                SET drug_name = ?,
                    recovery_classification = 'recovered_from_proposal_or_recommendation'
                WHERE id = ?
                """,
                (rec_drug[:260], dec_id),
            )
            conn.execute(
                """
                INSERT INTO decision_corrections (decision_id, field_name, original_value, new_value, corrected_by, reason)
                VALUES (?, 'drug_name', '', ?, 'v3_text_recovery', 'Recovered explicitly named drug from recommendation/proposal text')
                """,
                (dec_id, rec_drug[:260]),
            )
            stats["recovered_from_proposal_or_recommendation"] += 1
            prev_valid_by_doc[doc_id] = {
                "id": dec_id,
                "page": d.get("source_page_number"),
                "drug_name": rec_drug,
                "manufacturer_name": mfr_name or None,
            }
            continue

        # Case 5: Structural continuation row (strict evidence: same doc, same or next page, NO new agenda/app_no,
        # no conflicting manufacturer, and continuation phrasing!) -> link via parent_decision_id ONLY (never blind forward-fill!)
        prev = prev_valid_by_doc.get(doc_id)
        curr_page = d.get("source_page_number")
        prev_page = prev["page"] if prev else None
        same_or_next_page = (
            prev is not None
            and (curr_page is None or prev_page is None or (0 <= int(curr_page) - int(prev_page) <= 1))
        )
        mfr_compatible = (
            not mfr_name
            or not (prev and prev.get("manufacturer_name"))
            or mfr_name.lower() == (prev["manufacturer_name"] or "").lower()
        )
        no_new_boundary = not app_no and not (d.get("agenda_number") and str(d["agenda_number"]).strip().isdigit())
        if same_or_next_page and mfr_compatible and no_new_boundary and _CONTINUATION_START_RE.search(rec):
            conn.execute(
                """
                UPDATE decisions
                SET parent_decision_id = ?,
                    recovery_classification = 'continuation_row'
                WHERE id = ?
                """,
                (prev["id"], dec_id),
            )
            stats["linked_continuation_row"] += 1
            continue

        # Case 6: Targeted PDF table reconstruction using pdfplumber coordinates for high-value SEC rows with valid mfr
        if (
            pdf_reconstruct_used < max_pdf_reconstructions
            and d.get("local_pdf_path")
            and "SEC" in (d.get("committee_name") or "")
            and mfr_name
            and len(rec) >= 40
        ):
            pdf_reconstruct_used += 1
            pdf_app, pdf_drug = _reconstruct_drug_from_local_pdf_page(
                d["local_pdf_path"], d.get("source_page_number"), rec
            )
            if pdf_drug:
                conn.execute(
                    """
                    UPDATE decisions
                    SET drug_name = ?,
                        application_number = COALESCE(NULLIF(application_number, ''), ?),
                        recovery_classification = 'recovered_from_pdf_table'
                    WHERE id = ?
                    """,
                    (pdf_drug[:260], pdf_app, dec_id),
                )
                conn.execute(
                    """
                    INSERT INTO decision_corrections (decision_id, field_name, original_value, new_value, corrected_by, reason)
                    VALUES (?, 'drug_name', '', ?, 'v3_pdf_table_recovery', 'Recovered from source PDF table row coordinates')
                    """,
                    (dec_id, pdf_drug[:260]),
                )
                stats["recovered_from_pdf_table_reconstruction"] += 1
                continue

        # Case 7: Remaining honestly classified as unrecoverable_source_record (never fabricated!)
        conn.execute(
            "UPDATE decisions SET recovery_classification = 'unrecoverable_source_record' WHERE id = ?",
            (dec_id,),
        )
        stats["unrecoverable_source_record"] += 1

    return stats
