"""Canonical Manufacturer Normalization & Synonym Consolidation Engine.

Consolidates formatting, punctuation, OCR-split, legal-suffix, and generic
pharma/laboratory-suffix variants of the same manufacturer into ONE canonical
manufacturer entity while preserving every observed name variant as a validated
synonym in `manufacturer_aliases`.

Example:
  - "Centaur", "Centaur Pharma", "Centaur Pharmaceuticals",
    "Centaur Pharmaceuticals Pvt. Ltd.", "Centaur Pharmaceuticals Private Limited.",
    "Centaur Pharmaceutica ls", "Centaur Pharmaceutica ls Private Limited"
    -> ONE canonical entity ("Centaur Pharmaceuticals Pvt. Ltd.") with all
       distinct observed variants stored in `manufacturer_aliases` and shown as
       synonyms on the manufacturer card.

Safety rules:
  - NEVER deletes `manufacturers` rows or overwrites `decisions.manufacturer_name`
    / `decisions.manufacturer_original_raw`.
  - Retired duplicate rows are marked `entity_status = 'merged_alias'` with an
    audit reason referencing the primary manufacturer ID.
  - Preserves distinct business-unit divisions (e.g., `Alkem Health Science` vs
    `Alkem Laboratories`, `Hetero Biopharma` vs `Hetero Labs`) and consortium
    strings ("in consortium with", "joint venture").
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from backend.drug_intelligence.entity_cleanup import classify_manufacturer_string
from backend.search.normalizer import norm_text

# Common OCR / narrow-column PDF line-break word splits
_OCR_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bpharmaceutic(?:a\s+ls?|al\s+s|als?\s+s)\b", re.I), "Pharmaceuticals"),
    (re.compile(r"\bpharmaceuti\s+cals?\b", re.I), "Pharmaceuticals"),
    (re.compile(r"\bpharma\s+ceuticals?\b", re.I), "Pharmaceuticals"),
    (re.compile(r"\blaborator(?:ie\s+s|i\s+es|y\s+s)\b", re.I), "Laboratories"),
    (re.compile(r"\blab\s+oratories\b", re.I), "Laboratories"),
    (re.compile(r"\blim\s+ited\b|\blimit\s+ed\b|\blimite\s+d\b", re.I), "Limited"),
    (re.compile(r"\bpriv\s+ate\b|\bpriva\s+te\b", re.I), "Private"),
    (re.compile(r"\bhealth\s+care\b", re.I), "Healthcare"),
    (re.compile(r"\blife\s+sciences?\b", re.I), "Lifesciences"),
    (re.compile(r"\bbio\s+pharma(?:ceuticals?)?\b", re.I), "Biopharma"),
    (re.compile(r"\bbio\s+sciences?\b", re.I), "Biosciences"),
    (re.compile(r"\bbio\s+tech(?:nology|nologies)?\b", re.I), "Biotech"),
    (re.compile(r"\bindustr\s+ies\b|\bindustrie\s+s\b", re.I), "Industries"),
    (re.compile(r"\btherapeut\s+ics\b", re.I), "Therapeutics"),
]

# Trailing legal-entity suffixes stripped iteratively when deriving the family key
_LEGAL_SUFFIX_RE = re.compile(
    r"(?:\s+|,\s*|\(\s*)(?:"
    r"private\s+limited|pvt\s+limited|pvt\s+ltd|p\s+ltd|private\s+ltd|"
    r"limited|ltd|llp|llc|inc|incorporated|corp|corporation|"
    r"gmbh|ag|sa|s\s+a|bv|nv|plc|co|company|"
    r"india|indian|uk|usa|us|europe|asia|international|intl|global"
    r")(?:\s*\))?\s*$",
    re.I,
)

# Trailing generic pharmaceutical/laboratory suffixes stripped ONLY if a distinctive core stem remains
_PHARMA_SUFFIX_RE = re.compile(
    r"\s+(?:"
    r"pharmaceuticals?|pharmaceutica|pharma|"
    r"laboratories|laboratory|labs?|industries"
    r")\s*$",
    re.I,
)

# Stems too generic to strip pharma/lab suffix down to alone
_GENERIC_STEM_GUARD = {
    "indian", "india", "national", "central", "global", "united", "universal",
    "general", "modern", "standard", "premier", "prime", "royal", "metro",
    "bio", "med", "medi", "new", "life", "health", "care", "star", "apex",
    "max", "pro", "all", "one", "first", "best", "fine", "pure", "true",
    "east", "west", "north", "south", "deccan", "bharat", "hindustan",
    "serum", "biological", "chemical", "chemicals", "drug", "drugs",
}

_CONSORTIUM_RE = re.compile(r"\b(?:in\s+consortium\s+with|joint\s+venture|on\s+behalf\s+of|in\s+collaboration\s+with)\b", re.I)


def clean_manufacturer_display(raw: str | None) -> str:
    """Clean OCR breaks, M/s prefix, curly quotes, and trailing punctuation for display."""
    s = (raw or "").strip()
    if not s:
        return ""
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"^\s*(?:m/s\.?|ms\.?|messrs\.?)\s+", "", s, flags=re.I)
    s = " ".join(s.split())
    for pat, repl in _OCR_FIXES:
        s = pat.sub(repl, s)
    # Split attached CamelCase Pharma / Labs / Limited (e.g. TroikaaPharma -> Troikaa Pharma)
    s = re.sub(r"([a-z])(Pharma(?:ceuticals?)?|Laborator(?:y|ies)|Labs?|Limited|Healthcare|Biopharma)\b", r"\1 \2", s)
    s = re.sub(r"\bPvt\.?\s*Ltd\.?", "Pvt. Ltd.", s, flags=re.I)
    s = re.sub(r"[\s,;:\-]+$", "", s)
    # Remove stray trailing dot unless part of Ltd. / Inc. / Pvt. / Corp.
    if s.endswith(".") and not re.search(r"\b(?:Ltd|Inc|Pvt|Corp|Co|Dr|St)\.$", s, re.I):
        s = s.rstrip(".").strip()
    return " ".join(s.split())


def compute_manufacturer_family_key(raw_name: str | None) -> str:
    """Compute a deterministic canonical family key for consolidating manufacturer variants.

    Examples:
      'Centaur' -> 'centaur'
      'Centaur Pharma' -> 'centaur'
      'Centaur Pharmaceuticals Pvt. Ltd.' -> 'centaur'
      'Centaur Pharmaceutica ls Private Limited' -> 'centaur'
      'Alkem Laboratories Ltd.' -> 'alkem'
      'Alkem Health Science' -> 'alkem health science'
    """
    cleaned = clean_manufacturer_display(raw_name)
    if not cleaned:
        return ""

    # Never collapse multi-company consortiums into one company
    if _CONSORTIUM_RE.search(cleaned):
        return norm_text(cleaned)

    # Lowercase, normalize punctuation to spaces (keep alphanumeric + apostrophe + &)
    s = cleaned.lower()
    s = re.sub(r"[.,;:()\[\]/\\\-]+", " ", s)
    s = " ".join(s.split())

    # Iteratively strip trailing legal suffixes (Pvt Ltd, Private Limited, India, Limited, etc.)
    for _ in range(5):
        nxt = _LEGAL_SUFFIX_RE.sub("", s).strip()
        if not nxt or nxt == s or len(nxt) < 3:
            break
        s = nxt

    # Strip trailing generic pharma/lab suffixes only when a distinctive stem remains
    for _ in range(3):
        nxt = _PHARMA_SUFFIX_RE.sub("", s).strip()
        if not nxt or nxt == s or len(nxt) < 3:
            break
        if nxt in _GENERIC_STEM_GUARD:
            break
        s = nxt

    # One more pass for any legal suffix that sat before 'Pharmaceuticals' (e.g. 'Centaur India Pharma')
    for _ in range(2):
        nxt = _LEGAL_SUFFIX_RE.sub("", s).strip()
        if not nxt or nxt == s or len(nxt) < 3 or nxt in _GENERIC_STEM_GUARD:
            break
        s = nxt

    # Normalize plural "sciences" -> "science" for family grouping (e.g. Alkem Health Science(s))
    s = re.sub(r"\bhealth\s+sciences\b", "health science", s)
    s = re.sub(r"\blife\s+sciences\b", "lifesciences", s)
    return " ".join(s.split())


def _canonical_display_score(name: str, decision_count: int) -> tuple[int, int, int, int]:
    """Score candidate canonical names so the cleanest, properly-cased full name wins."""
    raw = (name or "").strip()
    has_ocr_split = bool(re.search(r"pharmaceutica\s+l|laboratorie\s+s|limite\s+d|priva\s+te", raw, re.I))
    is_all_caps = raw.isupper() and len(raw) > 5
    has_trailing_junk = raw.endswith(",") or raw.endswith("..") or (raw.endswith(".") and not re.search(r"\b(?:Ltd|Inc|Pvt|Corp|Co)\.$", raw, re.I))
    has_full_pharma = bool(re.search(r"\b(?:Pharmaceuticals|Laboratories|Healthcare|Lifesciences|Biopharma|Biotech|Industries|Therapeutics|Remedies)\b", raw))
    has_legal = bool(re.search(r"\b(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Limited|Ltd\.?|Inc\.?|LLP)\b", raw, re.I))

    quality = 0
    if not has_ocr_split:
        quality += 40
    if not is_all_caps:
        quality += 25
    if not has_trailing_junk:
        quality += 15
    if has_full_pharma:
        quality += 20
    if has_legal:
        quality += 10
    return (quality, decision_count, len(raw), 0)


def consolidate_manufacturers(conn: sqlite3.Connection) -> dict[str, Any]:
    """Non-destructively consolidate duplicate manufacturer variants across SQLite and populate `manufacturer_aliases`."""
    rows = conn.execute(
        """
        SELECT m.id, m.canonical_name, m.normalized_key, m.location, m.entity_status,
               m.normalized_legal_name, m.entity_role, m.address_text,
               (SELECT COUNT(*) FROM decisions d
                WHERE d.manufacturer_id = m.id
                  AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision') AS dec_cnt
        FROM manufacturers m
        WHERE COALESCE(m.entity_status, 'valid') IN ('valid', 'merged_alias')
        ORDER BY m.id ASC
        """
    ).fetchall()

    # Re-evaluate all valid/merged_alias rows by family key
    groups: dict[str, list[dict[str, Any]]] = {}
    reclassified_invalid = 0
    for r in rows:
        rec = dict(r)
        cleaned = clean_manufacturer_display(rec["canonical_name"])
        status, reason = classify_manufacturer_string(cleaned or rec["canonical_name"])
        if status != "valid":
            conn.execute(
                "UPDATE manufacturers SET entity_status = 'invalid_non_manufacturer', entity_audit_reason = ? WHERE id = ?",
                (reason, int(rec["id"])),
            )
            reclassified_invalid += 1
            continue
        fkey = compute_manufacturer_family_key(rec["canonical_name"])
        if not fkey:
            continue
        rec["cleaned_display"] = cleaned
        rec["family_key"] = fkey
        groups.setdefault(fkey, []).append(rec)

    groups_merged = 0
    rows_merged = 0
    decisions_repointed = 0
    aliases_added = 0

    for fkey, members in groups.items():
        # Pick primary canonical manufacturer row
        members_sorted = sorted(
            members,
            key=lambda m: _canonical_display_score(m["canonical_name"], int(m["dec_cnt"] or 0)),
            reverse=True,
        )
        primary = members_sorted[0]
        primary_id = int(primary["id"])
        # Use cleaned display name if primary had OCR break or trailing junk (avoiding UNIQUE collision)
        preferred_name = primary["cleaned_display"] or primary["canonical_name"]
        if preferred_name != primary["canonical_name"]:
            clash = conn.execute(
                "SELECT id FROM manufacturers WHERE LOWER(canonical_name) = LOWER(?) AND id != ?",
                (preferred_name, primary_id),
            ).fetchone()
            if not clash:
                conn.execute(
                    "UPDATE manufacturers SET canonical_name = ?, normalized_legal_name = ? WHERE id = ?",
                    (preferred_name, preferred_name, primary_id),
                )
                primary["canonical_name"] = preferred_name

        # Ensure primary row is active 'valid'
        conn.execute(
            "UPDATE manufacturers SET entity_status = 'valid', entity_audit_reason = 'canonical_manufacturer' WHERE id = ?",
            (primary_id,),
        )

        if len(members_sorted) > 1:
            groups_merged += 1

        # Collect all observed aliases (including from decisions.manufacturer_name & manufacturer_original_raw)
        alias_names: set[str] = set()
        for m in members_sorted:
            mid = int(m["id"])
            if m["canonical_name"]:
                alias_names.add(m["canonical_name"].strip())
            if m["cleaned_display"]:
                alias_names.add(m["cleaned_display"].strip())

            # Also pull any existing aliases attached to secondary rows
            for ar in conn.execute(
                "SELECT alias_name FROM manufacturer_aliases WHERE manufacturer_id = ?", (mid,)
            ).fetchall():
                if ar["alias_name"]:
                    alias_names.add(ar["alias_name"].strip())

            if mid != primary_id:
                cur_up = conn.execute(
                    "UPDATE decisions SET manufacturer_id = ? WHERE manufacturer_id = ?",
                    (primary_id, mid),
                )
                decisions_repointed += cur_up.rowcount
                conn.execute(
                    """
                    UPDATE manufacturers
                    SET entity_status = 'merged_alias',
                        entity_audit_reason = ?
                    WHERE id = ?
                    """,
                    (f"Merged into manufacturer #{primary_id} ({primary['canonical_name']})", mid),
                )
                rows_merged += 1

        # Pull raw observed manufacturer_name strings on decisions linked to primary_id
        for dr in conn.execute(
            """
            SELECT DISTINCT manufacturer_name, manufacturer_original_raw
            FROM decisions
            WHERE manufacturer_id = ?
              AND COALESCE(record_validity, 'genuine_decision') = 'genuine_decision'
            """,
            (primary_id,),
        ).fetchall():
            for col in (dr["manufacturer_name"], dr["manufacturer_original_raw"]):
                if col and col.strip():
                    c_disp = clean_manufacturer_display(col)
                    if c_disp and len(c_disp) >= 2:
                        alias_names.add(c_disp)

        # Rebuild clean, deduplicated synonyms for primary_id in manufacturer_aliases
        conn.execute("DELETE FROM manufacturer_aliases WHERE manufacturer_id = ?", (primary_id,))
        canon_low = primary["canonical_name"].strip().lower()
        canon_norm = norm_text(primary["canonical_name"])
        seen_norm: set[str] = {canon_norm}
        # Prefer cleaned display forms first, then raw variants if they have a distinct normalized form
        cleaned_candidates: list[str] = []
        for raw_a in sorted(alias_names):
            c_a = clean_manufacturer_display(raw_a)
            if c_a:
                cleaned_candidates.append(c_a)
            cleaned_candidates.append(raw_a.strip())

        for aname in cleaned_candidates:
            if not aname or aname.strip().lower() == canon_low:
                continue
            na = norm_text(aname)
            if not na or na in seen_norm:
                continue
            seen_norm.add(na)
            cur_al = conn.execute(
                """
                INSERT OR IGNORE INTO manufacturer_aliases (manufacturer_id, alias_name, normalized_alias, is_validated)
                VALUES (?, ?, ?, 1)
                """,
                (primary_id, aname, na),
            )
            aliases_added += cur_al.rowcount

    # Rebuild manufacturers FTS if present
    try:
        conn.execute("INSERT INTO manufacturers_fts(manufacturers_fts) VALUES('rebuild')")
    except sqlite3.OperationalError:
        pass

    valid_after = conn.execute(
        "SELECT COUNT(*) FROM manufacturers WHERE COALESCE(entity_status, 'valid') = 'valid'"
    ).fetchone()[0]
    merged_after = conn.execute(
        "SELECT COUNT(*) FROM manufacturers WHERE entity_status = 'merged_alias'"
    ).fetchone()[0]

    return {
        "valid_canonical_manufacturers": int(valid_after),
        "merged_alias_rows": int(merged_after),
        "groups_consolidated": groups_merged,
        "duplicate_rows_merged": rows_merged,
        "decisions_repointed": decisions_repointed,
        "aliases_added": aliases_added,
        "reclassified_invalid": reclassified_invalid,
    }
