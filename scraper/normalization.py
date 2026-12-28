"""Regulatory field normalization, controlled classification, historical reference parsing, and confidence scoring."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from backend.config import DEFAULT_UNVERIFIED_STATUS_TEXT
from backend.search.normalizer import detect_salt_form

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2, "februaryy": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Known ingredient/drug mentions useful for narrative DTAB/DCC agendas
KNOWN_SUBSTANCE_PATTERNS = [
    ("Lindane", r"\blindane\b"),
    ("Nicotine Dihydrate Ditartrate", r"\bnicotine\s+dihydrate\s+ditartrate\b"),
    ("Nicotine Polacrilex", r"\bnicotine\s+polacrilex\b"),
    ("Nicotine", r"\bnicotine\b"),
    ("Paracetamol", r"\b(?:paracetamol|acetaminophen)\b"),
    ("Tadalafil", r"\btadalafil\b"),
    ("Denecimig", r"\bdenecimig\b"),
    ("Marstacimab", r"\b(?:marstacimab|pf-06741086)\b"),
    ("Rurioctocog Alfa Pegol", r"\brurioctocog\s+alfa\s+pegol\b"),
    ("LOMACART", r"\blomacart\b"),
    ("Metformin", r"\bmetformin\b"),
    ("Glimepiride", r"\bglimepiride\b"),
    ("Telmisartan", r"\btelmisartan\b"),
    ("Amlodipine", r"\bamlodipine\b"),
    ("Atorvastatin", r"\batorvastatin\b"),
    ("Rosuvastatin", r"\brosuvastatin\b"),
    ("Aspirin", r"\b(?:aspirin|acetylsalicylic\s+acid)\b"),
    ("Ibuprofen", r"\bibuprofen\b"),
    ("Diclofenac", r"\bdiclofenac\b"),
    ("Aceclofenac", r"\baceclofenac\b"),
    ("Tramadol", r"\btramadol\b"),
    ("Nimesulide", r"\bnimesulide\b"),
    ("Caffeine", r"\bcaffeine\b"),
    ("Pantoprazole", r"\bpantoprazole\b"),
    ("Domperidone", r"\bdomperidone\b"),
    ("Amoxicillin", r"\b(?:amoxicillin|amoxycillin)\b"),
    ("Clavulanic Acid", r"\b(?:clavulanic\s+acid|clavulanate)\b"),
    ("Azithromycin", r"\bazithromycin\b"),
    ("Montelukast", r"\bmontelukast\b"),
    ("Levocetirizine", r"\blevocetirizine\b"),
    ("Chlorpheniramine", r"\b(?:chlorpheniramine|chlorphenamine)\b"),
    ("Phenylephrine", r"\bphenylephrine\b"),
    ("Dextromethorphan", r"\bdextromethorphan\b"),
    ("Ambroxol", r"\bambroxol\b"),
    ("Salbutamol", r"\b(?:salbutamol|albuterol)\b"),
]


def clean_pdf_text(text: str | None) -> str:
    """Fix common PDF text artifacts (replacement chars, soft hyphens, broken line hyphens)."""
    if not text:
        return ""
    s = (
        text.replace("\ufffd", "-")
        .replace("\u00ad", "")
        .replace("\xa0", " ")
        .replace("\uf0b7", "• ")
        .replace("\uf0a7", "• ")
    )
    # Rejoin hyphenated line breaks like "R-\nDNA" or "Single-\nArm"
    s = re.sub(r"-\s*\n\s*", "-", s)
    # Fix broken mid-word wraps like "Biopharmaceutica\nls"
    s = re.sub(r"\bBiopharmaceutica\s+ls\b", "Biopharmaceuticals", s, flags=re.I)
    return s


def collapse_whitespace(text: str | None) -> str:
    return " ".join(clean_pdf_text(text).split())


def parse_date_to_iso(text: str | None) -> str | None:
    """Parse Indian / CDSCO date strings into ISO YYYY-MM-DD."""
    if not text:
        return None
    s = clean_pdf_text(text).strip()

    # DD.MM.YYYY or DD/MM/YYYY or DD-MM-YYYY (also tolerate space before year like "19-01 2024")
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./\-\s]+(\d{4})\b", s)
    if m:
        day, mon, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mon <= 12 and 1 <= day <= 31 and 1950 <= yr <= 2099:
            try:
                return datetime(yr, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # DD.MM.YY or DD/MM/YY or DD-MM-YY (including typo like "10.03,10")
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./,-](\d{2})\b", s)
    if m:
        day, mon, yr2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        yr = (1900 + yr2) if yr2 >= 50 else (2000 + yr2)
        if 1 <= mon <= 12 and 1 <= day <= 31 and 1950 <= yr <= 2099:
            try:
                return datetime(yr, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # YYYY-MM-DD
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    # YYYY-Mon-DD (e.g. "2026-Mar-12")
    m = re.search(r"\b(\d{4})[\s\-]+([A-Za-z]{3,9})[\s\-]+(\d{1,2})\b", s, flags=re.I)
    if m:
        yr = int(m.group(1))
        mon = MONTH_MAP.get(m.group(2).lower())
        day = int(m.group(3))
        if mon and 1 <= day <= 31 and 1950 <= yr <= 2099:
            try:
                return datetime(yr, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # 27th Aug 2026, 20-Nov-2026, 14 May 2026
    m = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z]{3,9})[\s,\-]+(\d{4})\b",
        s,
        flags=re.I,
    )
    if m:
        day = int(m.group(1))
        mon = MONTH_MAP.get(m.group(2).lower())
        yr = int(m.group(3))
        if mon and 1 <= day <= 31 and 1950 <= yr <= 2099:
            try:
                return datetime(yr, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # March 26, 2020
    m = re.search(r"\b([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})\b", s, flags=re.I)
    if m:
        mon = MONTH_MAP.get(m.group(1).lower())
        day = int(m.group(2))
        yr = int(m.group(3))
        if mon and 1 <= day <= 31 and 1950 <= yr <= 2099:
            try:
                return datetime(yr, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # Month-YYYY or Month YYYY (e.g. "January-1961", "February 1971")
    m = re.search(r"\b([A-Za-z]{3,9})[\s,\-]+(19\d{2}|20\d{2})\b", s, flags=re.I)
    if m:
        mon = MONTH_MAP.get(m.group(1).lower())
        yr = int(m.group(2))
        if mon and 1950 <= yr <= 2099:
            return f"{yr:04d}-{mon:02d}-01"

    # YYYY-Month or YYYY Month (e.g. "1970- January", "1986-January", "1973-September/ October")
    m = re.search(r"\b(19\d{2}|20\d{2})[\s,\-]+([A-Za-z]{3,9})\b", s, flags=re.I)
    if m:
        yr = int(m.group(1))
        mon = MONTH_MAP.get(m.group(2).lower())
        if mon and 1950 <= yr <= 2099:
            return f"{yr:04d}-{mon:02d}-01"

    # Mon-YY (e.g. "Jan-61", "Aug-61", "Nov-24")
    m = re.search(r"\b([A-Za-z]{3,9})[\s\-]+(\d{2})\b", s, flags=re.I)
    if m:
        mon = MONTH_MAP.get(m.group(1).lower())
        yr2 = int(m.group(2))
        if mon:
            yr = (1900 + yr2) if yr2 >= 50 else (2000 + yr2)
            return f"{yr:04d}-{mon:02d}-01"

    # Standalone 4-digit year (e.g. "1981")
    if re.fullmatch(r"(19\d{2}|20\d{2})", s):
        return f"{s}-01-01"

    return None


def normalize_manufacturer(raw: str | None) -> tuple[str | None, str | None, str | None]:
    """Normalize manufacturer / firm string -> (display_name, canonical_name, location)."""
    if not raw or not raw.strip():
        return None, None, None
    cleaned = collapse_whitespace(raw)
    cleaned = re.sub(r"\bBiopharmaceutica\s+ls\b", "Biopharmaceuticals", cleaned, flags=re.I)
    # Remove leading M/s. or M/s
    no_ms = re.sub(r"^M\s*/\s*s\.?\s*", "", cleaned, flags=re.I).strip()
    if not no_ms or no_ms.lower() in ("-", "na", "n/a", "nil"):
        return None, None, None

    # Split trailing city/state location if comma-separated after Pvt. Ltd. / Limited / Ltd.
    location = None
    canonical = no_ms
    m = re.match(
        r"^(.+?(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|LLP|Inc\.?|GmbH|Pharma|Biotech|Labs|Laboratories))\.?\s*,\s*(.+)$",
        no_ms,
        flags=re.I,
    )
    if m:
        canonical = m.group(1).strip().rstrip(",")
        location = m.group(2).strip().rstrip(".")

    # Standardize Pvt Ltd punctuation gently without altering identity
    canonical = re.sub(r"\bPvt\s+Ltd\b\.?", "Pvt. Ltd.", canonical)
    canonical = re.sub(r"\bPvt\.Ltd\.?", "Pvt. Ltd.", canonical)
    return cleaned, canonical, location


def extract_operative_recommendation(full_rec: str) -> str:
    """Isolate the current committee's final operative recommendation paragraph(s),
    excluding quoted prior committee recommendations.
    """
    text = clean_pdf_text(full_rec).strip()
    if not text:
        return ""

    # Look for the LAST operative marker ("After detailed deliberation", "DTAB ... recommended", "The Board ... recommended", "The TC experts recommended", "Accordingly, DTAB recommended")
    markers = [
        r"(?:After\s+detailed\s+deliberation[s]?\s*,?\s*(?:the\s+(?:committee|TC\s+experts|Board)|DTAB|DCC).*)",
        r"(?:The\s+TC\s+experts\s+recommended.*)",
        r"(?:DTAB\s+(?:revisited|re-deliberated|deliberated|after\s+deliberation|agreed|opined|recommended).*)",
        r"(?:Accordingly,\s*(?:DTAB|the\s+Board|the\s+committee|firm)\s+.*)",
        r"(?:In\s+view\s+of\s+the\s+above,\s*the\s+Board.*)",
        r"(?:Considering\s+the\s+importance\s+of\s+the\s+matter,\s*the\s+DTAB.*)",
        r"(?:The\s+Action\s+Taken\s+Report.*approved\s+by\s+the\s+Board.*)",
        r"(?:recommended\s+by\s+DTAB\s+by\s+way\s+of\s+circulation.*)",
    ]
    best_pos = -1
    for pat in markers:
        for m in re.finditer(pat, text, flags=re.I | re.S):
            if m.start() > best_pos:
                best_pos = m.start()

    if best_pos >= 0:
        return text[best_pos:].strip()

    # Fallback: last 2 paragraphs
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return "\n\n".join(paras[-2:]) if paras else text


def classify_recommendation(exact_recommendation: str, proposal_text: str = "") -> str:
    """Map committee recommendation text to a controlled classification (Section 6).

    CRITICAL: Never classifies a committee recommendation as a final legally effective approval or ban.
    """
    operative = collapse_whitespace(extract_operative_recommendation(exact_recommendation))
    low = operative.lower()
    full_low = collapse_whitespace(f"{proposal_text} {exact_recommendation}").lower()

    if not low:
        return "Unclear"

    # 1. Prohibition Recommended (e.g. Lindane) — strictly committee recommendation, never final ban
    if re.search(r"recommend(?:ed|s)?\s+(?:the\s+)?prohibition|prohibit(?:ion)?\s+of\s+the\s+manufacture", low):
        return "Prohibition Recommended"

    # 2. Package Insert Update Recommended (e.g. Rurioctocog Alfa Pegol / ADYNOVATE)
    if re.search(r"package\s+insert|prescribing\s+information|smPC", low) and re.search(
        r"recommend(?:ed|s)?\s+(?:for\s+)?(?:approval|update|the\s+proposed\s+update)", low
    ):
        return "Package Insert Update Recommended"

    # 3. Indication Expansion Recommended
    if re.search(r"additional\s+indication|indication\s+expansion|new\s+indication", full_low) and re.search(
        r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant|approval|permission)", low
    ):
        return "Indication Expansion Recommended"

    # 4. Revised Protocol Requested (e.g. LOMACART Technical Committee)
    if re.search(
        r"submit\s+(?:the\s+)?revised\s+(?:clinical\s+trial\s+)?protocol|revised\s+protocol\s+for\s+further\s+review|amend\s+the\s+protocol\s+and\s+submit",
        low,
    ):
        return "Revised Protocol Requested"

    # 5. Clinical Trial Not Recommended
    if re.search(r"not\s+recommend(?:ed)?\s+(?:for\s+)?(?:grant\s+of\s+permission\s+to\s+conduct|conduct(?:ing)?\s+(?:the\s+)?(?:clinical\s+)?trial)", low):
        return "Clinical Trial Not Recommended"

    # 6. Clinical Trial Recommended (e.g. Denecimig, Marstacimab)
    if re.search(
        r"recommend(?:ed|s)?\s+(?:for\s+)?grant\s+of\s+permission\s+to\s+conduct\s+(?:the\s+)?(?:clinical\s+)?trial|conduct\s+the\s+trial\s+as\s+presented",
        low,
    ):
        return "Clinical Trial Recommended"

    # 7. Not Recommended (e.g. Nicotine pouches: "no new nicotine formulation be approved henceforth")
    if re.search(
        r"\bnot\s+recommend(?:ed|s)?\b|no\s+new\s+.{0,40}\s+be\s+approved|rejected|cannot\s+be\s+recommended|did\s+not\s+recommend",
        low,
    ):
        return "Not Recommended"

    # 8. Referred to Another Committee (e.g. DTAB Agenda 10 -> DCC)
    if re.search(
        r"first\s+be\s+deliberated\s+in\s+the\s+(?:drugs\s+consultative\s+committee|dcc|sec|technical\s+committee)|refer(?:red)?\s+to\s+(?:the\s+)?(?:dcc|sec|dtab|technical\s+committee|sub-committee\s+of)",
        low,
    ):
        return "Referred to Another Committee"

    # 9. Further Review Required (e.g. sub-committee shall revisit)
    if re.search(
        r"sub-committee\s+shall\s+revisit|revisit\s+the\s+matter|further\s+review|examine\s+the\s+matter\s+in\s+detail",
        low,
    ):
        return "Further Review Required"

    # 10. Deferred (avoid false match on "deferred donors")
    if re.search(r"\bdeferred\b(?!\s+donors?)|defer\s+the\s+matter|postponed", low):
        return "Deferred"

    # 11. Additional Data Requested
    if re.search(
        r"submit\s+(?:the\s+)?(?:additional|following|justification|safety|efficacy|stability|pk/pd|clinical)\s+data|justification\s+should\s+be\s+submitted|provide\s+additional\s+information",
        low,
    ):
        return "Additional Data Requested"

    # 12. Regulatory Amendment Recommended (DTAB rule/schedule amendments)
    if re.search(
        r"amend(?:ing|ed)?\s+(?:the\s+)?(?:rule|rules|schedule|form|mdr|ndct)|(?:rule|rules)\s+(?:\d+[^.]{0,40})?may\s+be\s+amended|necessary\s+provisions\s+under\s+the\s+drugs\s+rules|incorporat(?:ing|e)\s+the\s+following\s+amendments|draft\s+notification.*may\s+be\s+finalized|exempted\s+from\s+the\s+requirements|system\s+of\s+notification\s+may\s+also\s+be\s+extended|prior\s+intimation.*shall\s+be\s+included",
        low,
    ):
        return "Regulatory Amendment Recommended"

    # 13. Permission Recommended
    if re.search(r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?permission", low):
        return "Permission Recommended"

    # 14. Approval Recommended (includes board ratification / ATR approval / approval recommended)
    if re.search(
        r"recommend(?:ed|s)?\s+(?:for\s+)?(?:grant\s+of\s+)?approval|ratified\s+the\s+said\s+notification|was\s+approved\s+by\s+the\s+board|recommended\s+by\s+dtab\s+by\s+way\s+of\s+circulation",
        low,
    ):
        return "Approval Recommended"

    # 15. Under Deliberation
    if re.search(r"under\s+deliberation|noted\s+by\s+the\s+(?:board|committee)|for\s+record", low):
        return "Under Deliberation"

    return "Other"


def summarize_recommendation(exact_recommendation: str, max_len: int = 340) -> str:
    op = collapse_whitespace(extract_operative_recommendation(exact_recommendation))
    if len(op) <= max_len:
        return op
    return op[: max_len - 3].rsplit(" ", 1)[0] + "..."


def extract_conditions(exact_recommendation: str) -> str | None:
    """Extract explicit conditions / bullet points attached to a committee recommendation."""
    op = extract_operative_recommendation(exact_recommendation)
    bullets = re.findall(r"(?:^|\n)\s*(?:[•\-\*]|\d+\.|[a-z]\))\s+(.+)", op)
    if bullets:
        cleaned = [collapse_whitespace(b) for b in bullets if len(b.strip()) > 10]
        if cleaned:
            return " | ".join(cleaned[:8])
    m = re.search(r"(subject\s+to\s+[^.]+\.|provided\s+that\s+[^.]+\.)", op, flags=re.I)
    if m:
        return collapse_whitespace(m.group(1))
    return None


def extract_historical_references(
    text: str, current_meeting_date: str | None = None
) -> list[dict[str, Any]]:
    """Detect references to previous SEC, DTAB, DCC, Technical Committee, or MDTAG meetings."""
    cleaned = clean_pdf_text(text)
    refs: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str | None]] = set()

    patterns = [
        # e.g. "earlier SEC recommendations dated 14.07.2026"
        r"((?:earlier|previous(?:ly)?)\s+SEC\s+(?:recommendations?|meetings?)\s+(?:held\s+)?dated\s+[\d./\-]{8,10})",
        # e.g. "SEC meetings dated 04.02.2026 and 05.03.2026"
        r"(SEC\s+meetings?\s+(?:held\s+)?(?:on|dated)\s+[\d./\-]{8,10}(?:\s+and\s+[\d./\-]{8,10})*)",
        # e.g. "92nd DTAB meeting ... held on 24.04.2025" or "93rd DTAB in its meeting dated 16.02.2026"
        r"(\d{1,3}(?:st|nd|rd|th)?\s+DTAB(?:\s+meeting)?[^.]{0,90}?(?:held\s+(?:on|dated)|dated|on)\s+[\d./\-]{8,10})",
        # e.g. "its 91st Meeting held on 14.08.2024"
        r"(its\s+\d{1,3}(?:st|nd|rd|th)?\s+Meeting\s+held\s+on\s+[\d./\-]{8,10})",
        # e.g. "recommendations dated 16.02.2026"
        r"(its\s+recommendations\s+dated\s+[\d./\-]{8,10})",
        # e.g. "67th DCC meeting dated 17.11.2025", "69th DCC held on 24.06.2026"
        r"(\d{1,3}(?:st|nd|rd|th)?\s+DCC(?:\s+meeting)?[^.]{0,60}?(?:held\s+on|dated)\s+[\d./\-]{8,10})",
        # e.g. "Technical Committee of CDSCO dated 01.06.2026"
        r"(Technical\s+Committee(?:\s+of\s+CDSCO)?[^.]{0,50}?(?:held\s+on|dated)\s+[\d./\-]{8,10})",
        # e.g. "Medical Device Technical Advisory Group (MDTAG) held on 14th May 2026"
        r"(Medical\s+Device\s+Technical\s+Advisory\s+Group\s*\(MDTAG\)\s+held\s+on\s+\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s+\d{4})",
    ]

    for pat in patterns:
        for m in re.finditer(pat, cleaned, flags=re.I):
            excerpt = collapse_whitespace(m.group(1))
            low = excerpt.lower()

            if "sec" in low:
                ref_comm = "SEC"
            elif "dcc" in low:
                ref_comm = "DCC"
            elif "technical committee" in low:
                ref_comm = "Technical Committee"
            elif "mdtag" in low:
                ref_comm = "MDTAG"
            elif "dtab" in low or "its " in low:
                ref_comm = "DTAB"
            else:
                ref_comm = "Previous Committee"

            mnum_match = re.search(r"\b(\d{1,3}(?:st|nd|rd|th))\b", excerpt, flags=re.I)
            ref_mnum = mnum_match.group(1) if mnum_match else None

            agenda_match = re.search(r"Agenda(?:\s+Item)?\s*(?:No\.?)?\s*(\w+)", excerpt, flags=re.I)
            ref_agenda = agenda_match.group(1) if agenda_match else None

            # Extract ALL dates mentioned inside this reference span (handles "04.02.2026 and 05.03.2026")
            date_strs = re.findall(
                r"\b\d{1,2}[./-]\d{1,2}[./-]\d{4}\b|\b\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\s+\d{4}\b",
                excerpt,
                flags=re.I,
            )
            parsed_dates = [parse_date_to_iso(ds) for ds in date_strs]
            parsed_dates = [d for d in parsed_dates if d and d != current_meeting_date]

            if not parsed_dates:
                key = (ref_comm, None)
                if key not in seen_keys:
                    seen_keys.add(key)
                    refs.append(
                        {
                            "referenced_committee": ref_comm,
                            "referenced_meeting_number": ref_mnum,
                            "referenced_meeting_date": None,
                            "referenced_agenda": ref_agenda,
                            "reference_excerpt": excerpt,
                        }
                    )
            else:
                for pd in parsed_dates:
                    key = (ref_comm, pd)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        refs.append(
                            {
                                "referenced_committee": ref_comm,
                                "referenced_meeting_number": ref_mnum,
                                "referenced_meeting_date": pd,
                                "referenced_agenda": ref_agenda,
                                "reference_excerpt": excerpt,
                            }
                        )

    return refs


def parse_drug_cell(raw_cell: str) -> dict[str, Any]:
    """Parse CDSCO 'File Name & Drug Name, Strength' table cell into structured fields."""
    text = clean_pdf_text(raw_cell).strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    application_number = None
    brand_name = None
    strength = None
    dosage_form = None
    route = None

    # Extract [Brand Name: ADYNOVATE] or (Brand Name: ...)
    bm = re.search(r"[\[\(]\s*Brand\s+Name\s*:\s*([^\]\)]+)[\]\)]", text, flags=re.I)
    if bm:
        brand_name = collapse_whitespace(bm.group(1))
        text_no_brand = text[: bm.start()] + text[bm.end() :]
    else:
        text_no_brand = text

    # Extract application/file number lines at top of cell
    remaining_lines: list[str] = []
    app_lines: list[str] = []
    app_pattern = re.compile(
        r"^(?:File\s*(?:no\.?|number)\s*[:.]?|CT/|BIO/|FDC/|ND/|IMP/|GCT/|MA/|SND/|X-|Comp\.?\s*No\.?|Online\s+Submission|Submission\s*\(\d+\)|eoffice|12-|04-|\(?\d{2,7}\)?$)",
        flags=re.I,
    )
    in_header = True
    for ln in [l.strip() for l in text_no_brand.splitlines() if l.strip()]:
        if in_header and (
            app_pattern.search(ln)
            or re.search(r"(?:(?:Online\s+)?Submission\s*\(\d+\)|Comp\.?\s*No\.?\s*:?\s*\d+|eoffice)", ln, flags=re.I)
        ):
            app_lines.append(ln)
        else:
            in_header = False
            remaining_lines.append(ln)

    if app_lines:
        application_number = collapse_whitespace(" ".join(app_lines))

    drug_block = collapse_whitespace(" ".join(remaining_lines)) if remaining_lines else collapse_whitespace(text_no_brand)

    # Extract strength patterns (including mg/mL, mcg/mL, IU/mL)
    strength_matches = re.findall(
        r"(?:\d+(?:\.\d+)?\s*(?:mg/mL|mg/ml|mcg/mL|IU/mL|mg|mcg|ug|g|gm|ml|mL|IU|%)(?:\s*/\s*\d+(?:\.\d+)?\s*(?:mg/mL|mg|mcg|g|ml|mL|IU|%))*)",
        drug_block,
        flags=re.I,
    )
    if strength_matches:
        strength = " / ".join(dict.fromkeys(collapse_whitespace(s) for s in strength_matches))

    # Extract dosage form
    form_match = re.search(
        r"\b(Lyophilized\s+Powder\s+for\s+solution\s+for\s+injection|Solution\s+for\s+Injection|Concentrate\s+for\s+solution\s+for\s+infusion|Film[\-\s]coated\s+tablets?|Sustained\s+Release\s+Tablets?|Extended\s+Release\s+Tablets?|Tablets?|Capsules?|Injection|Infusion|Syrup|Oral\s+Suspension|Suspension|Cream|Ointment|Gel|Lotion|Eye\s+Drops|Nasal\s+Spray|Inhaler|Pouches|Powder)\b",
        drug_block,
        flags=re.I,
    )
    if form_match:
        dosage_form = collapse_whitespace(form_match.group(1))

    # Infer route from dosage form
    if dosage_form:
        dfl = dosage_form.lower()
        if any(k in dfl for k in ("injection", "infusion")):
            route = "Parenteral / Injection"
        elif any(k in dfl for k in ("tablet", "capsule", "syrup", "oral", "pouch")):
            route = "Oral"
        elif any(k in dfl for k in ("cream", "ointment", "gel", "lotion")):
            route = "Topical"
        elif "eye" in dfl:
            route = "Ophthalmic"
        elif "nasal" in dfl:
            route = "Nasal"
        elif "inhaler" in dfl:
            route = "Inhalation"

    # Determine concise drug_name & active ingredients
    drug_name = drug_block
    ingredients: list[dict[str, Any]] = []
    proposal_description = None

    # Special case: Clinical trial study title in drug column (like LOMACART AURORA study)
    study_match = re.search(
        r"(?:Phase\s+[I1V/]+|Study\s+to\s+Evaluate|Safety\s+and\s+Efficacy\s+of)\s+.*?\bof\s+([A-Z][A-Za-z0-9\-]+)\b",
        drug_block,
    )
    if study_match and len(drug_block) > 90:
        proposal_description = drug_block
        candidate = study_match.group(1).strip()
        drug_name = candidate
        ingredients = [{"canonical": candidate, "raw": candidate, "is_salt_form": False}]
    else:
        # Clean code-name + INN parenthetical e.g. "PF-06741086 (Marstacimab) 150mg/mL Solution for Injection"
        # Strip strength & dosage form for ingredient extraction
        ing_base = drug_block
        if form_match:
            ing_base = ing_base[: form_match.start()].strip()
        ing_base = re.sub(
            r"\b\d+(?:\.\d+)?\s*(?:mg/mL|mg/ml|mcg/mL|IU/mL|mg|mcg|ug|g|gm|ml|mL|IU|%)(?:\s*/\s*\d+(?:\.\d+)?\s*(?:mg/mL|mg|mcg|g|ml|mL|IU|%))*\b",
            "",
            ing_base,
            flags=re.I,
        )
        ing_base = re.sub(r"\s*/\s*", " ", ing_base).strip(" ,;:-")

        # Handle code name + parenthetical INN: "PF-06741086 (Marstacimab)"
        cm = re.match(r"^([A-Z]{2,5}-\d{3,8})\s*\(([^)]+)\)$", ing_base)
        if cm:
            inn = collapse_whitespace(cm.group(2))
            drug_name = f"{inn} ({cm.group(1)})"
            ingredients = [{"canonical": inn, "raw": ing_base, "is_salt_form": False}]
        else:
            # Handle "Rurioctocog Alfa Pegol (PEGylated Recombinant Human FVIII)"
            pm = re.match(r"^([^(]+?)\s*\(([^)]+)\)$", ing_base)
            if pm and len(pm.group(1).strip()) >= 3:
                main_name = collapse_whitespace(pm.group(1))
                drug_name = main_name
                ing_str = main_name
            else:
                drug_name = collapse_whitespace(ing_base) or drug_block
                ing_str = drug_name

            # Split FDC if "+" or " + " or " and " between pharmaceutical ingredients
            if "+" in ing_str:
                parts = [p.strip() for p in ing_str.split("+") if p.strip()]
            elif re.search(r"\bFDC\s+of\b", ing_str, flags=re.I):
                cleaned_fdc = re.sub(r"^.*?\bFDC\s+of\s+", "", ing_str, flags=re.I)
                parts = [p.strip() for p in re.split(r"\+|,|(?:\s+and\s+)", cleaned_fdc, flags=re.I) if p.strip()]
            else:
                parts = [ing_str] if ing_str else []

            for part in parts:
                p_clean = collapse_whitespace(part).strip(" ,;:-")
                if not p_clean or len(p_clean) < 2:
                    continue
                is_salt, base = detect_salt_form(p_clean)
                ingredients.append(
                    {
                        "canonical": p_clean,
                        "raw": p_clean,
                        "is_salt_form": is_salt,
                        "base_moiety": base,
                    }
                )

    return {
        "application_number": application_number,
        "drug_name": drug_name,
        "brand_name": brand_name,
        "strength": strength,
        "dosage_form": dosage_form,
        "route": route,
        "ingredients": ingredients,
        "fdc_composition": " + ".join(i["canonical"] for i in ingredients) if len(ingredients) >= 2 else None,
        "is_fdc": len(ingredients) >= 2,
        "proposal_description": proposal_description,
    }


def extract_substances_from_narrative(text: str) -> list[dict[str, Any]]:
    """Detect known pharmaceutical ingredients / salt forms mentioned in DTAB/DCC agenda text."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    cleaned = clean_pdf_text(text)

    for canonical, pat in KNOWN_SUBSTANCE_PATTERNS:
        if re.search(pat, cleaned, flags=re.I):
            key = canonical.lower()
            if key not in seen:
                seen.add(key)
                is_salt, base = detect_salt_form(canonical)
                found.append(
                    {
                        "canonical": canonical,
                        "raw": canonical,
                        "is_salt_form": is_salt,
                        "base_moiety": base,
                    }
                )
    return found


def infer_proposal_type(drug_block: str, recommendation: str, committee_code: str) -> str:
    combined = f"{drug_block} {recommendation}".lower()
    if "package insert" in combined or "prescribing information" in combined:
        return "Package Insert Update"
    if "clinical trial" in combined or "phase i" in combined or "phase ii" in combined or "phase iii" in combined or "protocol" in combined:
        return "Clinical Trial"
    if "prohibit" in combined:
        return "Prohibition Review"
    if "ba-be" in combined or "bioequivalence" in combined:
        return "BA/BE Study"
    if "fixed dose combination" in combined or "fdc" in combined:
        return "Fixed Dose Combination (FDC)"
    if "medical device" in combined or "mdr" in combined or "ivd" in combined:
        return "Medical Devices Regulation"
    if "amend" in combined and ("rule" in combined or "schedule" in combined):
        return "Regulatory Rule Amendment"
    if "action taken report" in combined or "atr" in combined:
        return "Action Taken Report"
    if "ratification" in combined or "ratified" in combined:
        return "Notification Ratification"
    if "marketing" in combined or "manufacture" in combined or "import" in combined:
        return "Marketing / Manufacturing / Import Proposal"
    if committee_code in ("DTAB", "DCC"):
        return "Policy / Regulatory Deliberation"
    return "Regulatory Proposal"


def score_decision_confidence(decision: dict[str, Any], used_ocr: bool = False) -> tuple[str, float, list[str]]:
    """Compute extraction confidence (High/Medium/Low), numeric score, and quality flags."""
    flags: list[str] = []
    score = 1.0

    is_policy_agenda = decision.get("committee_code") in ("DTAB", "DCC") and not decision.get("ingredients")

    if not decision.get("drug_name"):
        flags.append("missing_drug_name")
        score -= 0.30
    if not decision.get("manufacturer_name") and not is_policy_agenda:
        flags.append("missing_manufacturer")
        score -= 0.12
    if not decision.get("meeting_date"):
        flags.append("unclear_meeting_date")
        score -= 0.20
    if decision.get("decision_classification") in ("Unclear", None, ""):
        flags.append("ambiguous_recommendation")
        score -= 0.25
    if len((decision.get("exact_recommendation") or "").strip()) < 25:
        flags.append("short_recommendation")
        score -= 0.20
    if not decision.get("original_pdf_url"):
        flags.append("missing_source_url")
        score -= 0.05
    if used_ocr:
        flags.append("ocr_extracted")
        score -= 0.10

    score = max(0.05, min(1.0, round(score, 2)))
    if score >= 0.80:
        level = "High"
    elif score >= 0.55:
        level = "Medium"
    else:
        level = "Low"
    return level, score, flags


def extract_supporting_evidence(text: str) -> str | None:
    """Capture explicit Gazette notifications (G.S.R.) mentioned as already published, if any."""
    gsrs = re.findall(
        r"(?:final\s+)?G\.?S\.?R\.?\s*\d+\s*\(E\)(?:\s+dated\s+[\d./\-]{8,10})?",
        clean_pdf_text(text),
        flags=re.I,
    )
    if gsrs:
        return "; ".join(dict.fromkeys(collapse_whitespace(g) for g in gsrs[:4]))
    return None
