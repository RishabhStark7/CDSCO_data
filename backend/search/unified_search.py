"""Unified Multi-Stage Intelligent Search & Autocomplete Engine (V3).

Single search service powering:
- Global search bar
- Search and A-Z
- Autocomplete (deduplicated canonical entities + secondary chemical forms/formulations)
- Approved Drugs / Bans & Restrictions / Drug Timeline / Manufacturer Search / Committees
- Local AI Assistant

Implements the deterministic 8-stage resolution pipeline:
  Stage 1: Input normalization (preserving original query)
  Stage 2: Exact canonical match (drugs, drug_id_redirects, drug_aliases, ingredients)
  Stage 3: Validated synonym & chemical form resolution
  Stage 4: Prefix & partial-name matching (actual indexed entities only)
  Stage 5: Deterministic RapidFuzz fuzzy matching (strict per-length thresholds + look-alike guard)
  Stage 6: Formulation-aware matching (strips strength/dosage/route/salt while keeping filter context)
  Stage 7: Smart Auto multi-entity & regulatory keyword / FTS5 full-text search
  Stage 8: External Google & CDSCO search fallback (preserving complete original query)

Strict FDC Safety:
  Fuzzy matching NEVER matches a whole FDC string; it resolves EACH ingredient token
  independently, never silently drops unresolved ingredients, and applies strict
  set-intersection composition matching (A+B+C strictly excludes A+B, A+C, B+C, A, A+B+D).
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz, process

from backend.database.db import DatabaseManager
from backend.drug_intelligence.canonicalizer import (
    APPLICATION_NUMBER_RE,
    CanonicalIngredientResolver,
    parse_pharmaceutical_entity,
)
from backend.drug_intelligence.monograph_service import build_drug_card
from backend.search.external import (
    NO_RESULT_LEGAL_DISCLAIMER,
    NO_RESULT_PRIMARY_NOTICE,
    build_external_search_links,
)
from backend.search.normalizer import norm_text

# Common pharmaceutical abbreviations normalized in Stage 1
_PHARM_ABBREV_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\btabs?\.?\b", re.I), "tablet"),
    (re.compile(r"\bcaps?\.?\b", re.I), "capsule"),
    (re.compile(r"\binj\.?\b", re.I), "injection"),
    (re.compile(r"\bsusp\.?\b", re.I), "suspension"),
    (re.compile(r"\bsoln\.?\b", re.I), "solution"),
    (re.compile(r"\boint\.?\b", re.I), "ointment"),
    (re.compile(r"\bhcl\b", re.I), "hydrochloride"),
    (re.compile(r"\bw\s+v\b", re.I), "w/v"),
    (re.compile(r"\bw\s+w\b", re.I), "w/w"),
]

# Regulatory keyword & therapeutic area queries that should route to Keyword / Full-Text records
# rather than fabricating canonical drug entities (Section 13)
_REGULATORY_KEYWORD_PHRASES = {
    "clinical trial",
    "clinical trials",
    "additional indication",
    "additional strength",
    "additional dosage form",
    "prohibition",
    "prohibited",
    "banned",
    "ban",
    "not recommended",
    "veterinary",
    "veterinary use",
    "animal use",
    "phase i",
    "phase ii",
    "phase iii",
    "phase iv",
    "phase 1",
    "phase 2",
    "phase 3",
    "phase 4",
    "pms",
    "post marketing surveillance",
    "package insert",
    "package insert update",
    "label update",
    "manufacturing permission",
    "import permission",
    "marketing permission",
    "bioequivalence",
    "be study",
    "deferred",
    "additional data",
    "schedule h",
    "schedule h1",
    "schedule k",
    "schedule g",
    "section 26a",
    "sec 26a",
    "gastroenterology",
    "cardiology",
    "oncology",
    "neurology",
    "psychiatry",
    "endocrinology",
    "ophthalmology",
    "dermatology",
    "antimicrobial",
    "hypertension",
    "diabetes",
    "diabetes mellitus",
    "cancer",
    "asthma",
    "tuberculosis",
    "epilepsy",
    "insomnia",
    "schizophrenia",
    "rheumatoid arthritis",
    "osteoarthritis",
    "urinary tract infection",
    "pneumonia",
    "migraine",
    "hepatitis",
    "hiv",
    "vaccine",
    "biosimilar",
    "monoclonal antibody",
    "orphan drug",
}

_COMMITTEE_TERMS = {
    "sec", "subject expert committee",
    "dtab", "drugs technical advisory board",
    "dcc", "drugs consultative committee",
    "ndac", "new drug advisory committee",
    "ind", "ind committee",
    "apex", "apex committee",
    "technical committee", "tc",
    "asr", "asr committee",
}

# Relevance tier labels (Section 11)
RANK_LABELS = {
    1: "Exact canonical composition",
    2: "Validated synonym",
    3: "Chemical salt / form match",
    4: "Formulation match",
    5: "Prefix match",
    6: "High-confidence spelling match",
    7: "Eligible FDC superset",
    8: "Full-text regulatory match",
}


def normalize_search_input(raw_query: str) -> str:
    """Stage 1: deterministic input normalization preserving chemical characters (+, -)."""
    text = (raw_query or "").strip()
    if not text:
        return ""
    # Normalize smart quotes, unicode dashes, non-breaking spaces
    text = (
        text.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u00a0", " ")
    )
    text = " ".join(text.split())
    return text


def _fuzzy_threshold(token_len: int) -> float:
    """Configurable stricter similarity thresholds for shorter drug names (Section 5)."""
    if token_len <= 4:
        return 92.0
    if token_len <= 5:
        return 88.0
    if token_len <= 8:
        return 82.0
    return 78.0


def _sanitize_fts(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9\-]+", query)
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"*' for t in tokens[:10])


def _highlight_snippet(text: str, terms: list[str], max_len: int = 220) -> str:
    """Extract a clean snippet centered around the first matching term."""
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    low = clean.lower()
    pos = -1
    for t in terms:
        tl = (t or "").lower()
        if len(tl) >= 2:
            idx = low.find(tl)
            if idx != -1 and (pos == -1 or idx < pos):
                pos = idx
    if pos == -1:
        return clean[:max_len]
    start = max(0, pos - 60)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


@dataclass
class TokenResolution:
    raw_token: str
    resolved_name: str | None = None
    normalized_key: str | None = None
    match_stage: str = "unresolved"  # exact | synonym | chemical_form | formulation | prefix | fuzzy | ambiguous | unresolved
    rank_tier: int = 8
    confidence: float = 0.0
    did_you_mean: list[dict[str, Any]] = field(default_factory=list)
    formulation_context: str | None = None
    chemical_form_context: str | None = None


_VOCAB_CACHE: dict[str, tuple[float, tuple[int, int], dict[str, Any], CanonicalIngredientResolver]] = {}
_VOCAB_CACHE_TTL = 20.0


class UnifiedSearchService:
    """Unified V3 Search & Autocomplete Engine backed by SQLite canonical drugs, aliases, and FTS5."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def _get_cached_vocab_and_resolver(
        self, conn: sqlite3.Connection
    ) -> tuple[dict[str, Any], CanonicalIngredientResolver]:
        key = str(self.db.db_path)
        now = time.monotonic()
        sig_row = conn.execute(
            "SELECT (SELECT COUNT(*) FROM decisions) AS dc, (SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0) AS drc"
        ).fetchone()
        sig = (int(sig_row["dc"]), int(sig_row["drc"]))
        cached = _VOCAB_CACHE.get(key)
        if cached and (now - cached[0]) < _VOCAB_CACHE_TTL and cached[1] == sig:
            return cached[2], cached[3]
        vocab = self._load_canonical_vocab(conn)
        resolver = CanonicalIngredientResolver(conn)
        _VOCAB_CACHE[key] = (now, sig, vocab, resolver)
        return vocab, resolver

    def _load_canonical_vocab(self, conn: sqlite3.Connection) -> dict[str, Any]:
        """Load active canonical drugs, single-ingredient vocabulary, and validated aliases."""
        drugs_rows = conn.execute(
            """
            SELECT id, stable_uid, canonical_name, composition_signature, is_fdc,
                   ingredient_count, total_records, salt_forms_json, synonyms_json,
                   published_names_json, intended_use_summary, status_badges_json,
                   official_approval_count, committee_rec_count, rejection_count,
                   prohibition_count, restriction_count, manufacturer_count,
                   earliest_event_date, latest_event_date, latest_committee_rec,
                   human_status, veterinary_status, regulatory_summary_note
            FROM drugs
            WHERE stable_uid IS NOT NULL AND COALESCE(total_records, 0) > 0
            """
        ).fetchall()

        drug_by_sig: dict[str, dict[str, Any]] = {}
        drug_by_id: dict[int, dict[str, Any]] = {}
        single_ing_vocab: dict[str, str] = {}  # norm_key -> Display Name (all single tokens appearing in active drugs!)

        for r in drugs_rows:
            d = dict(r)
            did = int(d["id"])
            sig = (d.get("composition_signature") or norm_text(d["canonical_name"])).strip().lower()
            drug_by_id[did] = d
            if sig:
                drug_by_sig[sig] = d
                # Every individual canonical ingredient in active drugs/FDCs is a valid searchable ingredient!
                disp_parts = [p.strip() for p in (d["canonical_name"] or "").split("+") if p.strip()]
                sig_parts = [p.strip() for p in sig.split("+") if p.strip()]
                for sp, dp in zip(sig_parts, disp_parts):
                    if len(sp) >= 2 and sp not in single_ing_vocab:
                        single_ing_vocab[sp] = dp

        # Validated aliases -> canonical base ingredient name
        alias_to_canon: dict[str, tuple[str, str]] = {}  # norm_alias -> (canon_name, alias_type)
        for r in conn.execute(
            """
            SELECT a.normalized_alias, a.alias_type, i.canonical_name, b.canonical_name AS base_name
            FROM ingredient_aliases a
            JOIN ingredients i ON i.id = a.ingredient_id
            LEFT JOIN ingredients b ON b.id = i.base_moiety_id
            WHERE a.is_validated = 1
            """
        ).fetchall():
            target = r["base_name"] or r["canonical_name"]
            ak = (r["normalized_alias"] or "").strip().lower()
            if ak and target:
                alias_to_canon[ak] = (target, r["alias_type"] or "synonym")
                tn = norm_text(target)
                if tn and tn not in single_ing_vocab:
                    single_ing_vocab[tn] = target

        # Drug aliases (salt forms / published names) -> drug_id
        drug_alias_map: dict[str, list[tuple[int, str]]] = {}
        for r in conn.execute(
            "SELECT drug_id, normalized_alias, alias_type FROM drug_aliases"
        ).fetchall():
            na = (r["normalized_alias"] or "").strip().lower()
            if na:
                drug_alias_map.setdefault(na, []).append((int(r["drug_id"]), r["alias_type"] or "published_name"))

        return {
            "drug_by_sig": drug_by_sig,
            "drug_by_id": drug_by_id,
            "single_ing_vocab": single_ing_vocab,
            "alias_to_canon": alias_to_canon,
            "drug_alias_map": drug_alias_map,
        }

    def _resolve_single_token(
        self,
        raw_token: str,
        vocab: dict[str, Any],
        resolver: CanonicalIngredientResolver,
        exact_literal: bool = False,
    ) -> TokenResolution:
        """Resolve one ingredient / drug token through Stages 2 -> 6 deterministically."""
        tok_clean = normalize_search_input(raw_token)
        tok_norm = norm_text(tok_clean)
        if not tok_norm:
            return TokenResolution(raw_token=raw_token)

        single_vocab: dict[str, str] = vocab["single_ing_vocab"]
        alias_map: dict[str, tuple[str, str]] = vocab["alias_to_canon"]

        # Stage 2: Exact canonical match
        if tok_norm in single_vocab:
            return TokenResolution(
                raw_token=raw_token,
                resolved_name=single_vocab[tok_norm],
                normalized_key=tok_norm,
                match_stage="exact",
                rank_tier=1,
                confidence=100.0,
            )

        # Stage 3: Validated synonym / spelling / brand / chemical salt form
        if tok_norm in alias_map:
            canon_name, atype = alias_map[tok_norm]
            cn = norm_text(canon_name)
            is_salt = atype == "salt_form"
            stage = "chemical_form" if is_salt else ("spelling" if atype == "spelling" else "synonym")
            return TokenResolution(
                raw_token=raw_token,
                resolved_name=single_vocab.get(cn, canon_name),
                normalized_key=cn,
                match_stage=stage,
                rank_tier=3 if is_salt else 2,
                confidence=100.0,
                chemical_form_context=tok_clean if is_salt else None,
            )

        # Stage 6 (early check): Formulation-aware parsing (e.g. "Zolpidem 5mg", "Zolpidem Sublingual Spray", "Zolpidem Hemitartrate")
        parsed_ent = parse_pharmaceutical_entity(tok_clean)
        has_form_desc = any(
            parsed_ent.get(k) for k in ("strength", "concentration", "dosage_form", "route", "release_characteristics", "hydrate_form", "ester_form")
        )
        # Apply Stage 1 abbreviation expansion before stripping
        expanded = tok_clean
        for pat, repl in _PHARM_ABBREV_MAP:
            expanded = pat.sub(repl, expanded)
        canon_from_form, _, obs_salt = resolver._resolve_base_ingredient_record(expanded)
        if canon_from_form:
            cf_norm = norm_text(canon_from_form)
            if cf_norm in single_vocab and cf_norm != tok_norm:
                is_salt_only = bool(obs_salt) and not has_form_desc
                return TokenResolution(
                    raw_token=raw_token,
                    resolved_name=single_vocab[cf_norm],
                    normalized_key=cf_norm,
                    match_stage="chemical_form" if is_salt_only else "formulation",
                    rank_tier=3 if is_salt_only else 4,
                    confidence=98.0,
                    formulation_context=tok_clean if has_form_desc else None,
                    chemical_form_context=obs_salt or (tok_clean if is_salt_only else None),
                )
            if cf_norm in alias_map:
                cname, atype = alias_map[cf_norm]
                cn = norm_text(cname)
                return TokenResolution(
                    raw_token=raw_token,
                    resolved_name=single_vocab.get(cn, cname),
                    normalized_key=cn,
                    match_stage="formulation" if has_form_desc else "chemical_form",
                    rank_tier=4 if has_form_desc else 3,
                    confidence=97.0,
                    formulation_context=tok_clean if has_form_desc else None,
                    chemical_form_context=obs_salt,
                )

        if exact_literal:
            return TokenResolution(raw_token=raw_token, match_stage="unresolved")

        # Determine search stem for prefix & fuzzy matching (use cleaned stem if formulation words were present)
        stem_norm = norm_text(canon_from_form) if (has_form_desc and canon_from_form and len(canon_from_form) >= 3) else tok_norm

        # Stage 4: Prefix & partial-name matching (only against actual indexed canonical molecules >= 3 chars)
        if len(stem_norm) >= 3:
            prefix_hits = sorted(
                [(k, v) for k, v in single_vocab.items() if k.startswith(stem_norm)],
                key=lambda kv: (len(kv[0]), kv[0]),
            )
            if len(prefix_hits) == 1:
                k, v = prefix_hits[0]
                return TokenResolution(
                    raw_token=raw_token,
                    resolved_name=v,
                    normalized_key=k,
                    match_stage="prefix",
                    rank_tier=5,
                    confidence=94.0,
                    formulation_context=tok_clean if has_form_desc else None,
                )
            if len(prefix_hits) > 1:
                # If multiple prefix matches exist (e.g. "cef" -> Cefixime, Cefepime, Ceftriaxone),
                # return top prefix match ONLY if exact strong prefix (>5 chars & clearly dominates),
                # otherwise surface all prefix candidates!
                top_k, top_v = prefix_hits[0]
                dym = [{"canonical_name": v, "normalized_key": k, "score": 95.0, "reason": "prefix"} for k, v in prefix_hits[:6]]
                if len(stem_norm) >= 5 and len(prefix_hits) <= 2:
                    return TokenResolution(
                        raw_token=raw_token,
                        resolved_name=top_v,
                        normalized_key=top_k,
                        match_stage="prefix",
                        rank_tier=5,
                        confidence=93.0,
                        did_you_mean=dym,
                        formulation_context=tok_clean if has_form_desc else None,
                    )
                return TokenResolution(
                    raw_token=raw_token,
                    resolved_name=None,
                    normalized_key=None,
                    match_stage="ambiguous",
                    rank_tier=5,
                    confidence=90.0,
                    did_you_mean=dym,
                )

        # Stage 5: Deterministic Fuzzy Matching (RapidFuzz) on single-word / molecule candidate space
        # Exclude narrative/long keys (>38 chars) from fuzzy candidate dictionary so typos only match real drug names
        if len(stem_norm) >= 4 and len(stem_norm.split()) <= 3:
            candidates = [k for k in single_vocab.keys() if 3 <= len(k) <= 38 and len(k.split()) <= 3]
            if candidates:
                min_score = _fuzzy_threshold(len(stem_norm))
                # Use WRatio + ratio blend so transpositions/missing/extra chars score accurately without substring false positives
                scored: list[tuple[str, float]] = []
                raw_matches = process.extract(stem_norm, candidates, scorer=fuzz.ratio, limit=8)
                for cand_key, ratio_score, _ in raw_matches:
                    # Require same starting letter OR transposition in first 2 chars for short/medium words
                    if len(stem_norm) <= 8 and cand_key[0] != stem_norm[0] and not (
                        len(cand_key) >= 2 and cand_key[0] == stem_norm[1] and cand_key[1] == stem_norm[0]
                    ):
                        continue
                    # Length guard: prevent matching wildly different-length drug names
                    if abs(len(cand_key) - len(stem_norm)) > max(2, len(stem_norm) // 3):
                        continue
                    if ratio_score >= min_score:
                        scored.append((cand_key, float(ratio_score)))

                scored.sort(key=lambda x: (-x[1], len(x[0])))
                if scored:
                    top_k, top_score = scored[0]
                    dym = [
                        {
                            "canonical_name": single_vocab[k],
                            "normalized_key": k,
                            "score": round(sc, 1),
                            "reason": "spelling_similarity",
                        }
                        for k, sc in scored[:5]
                    ]
                    # Safety guard: if 2nd distinct molecule is very close (within 4 points) and top < 92,
                    # treat as AMBIGUOUS ("Did you mean?") rather than auto-equating clinically distinct drugs!
                    if len(scored) >= 2 and (top_score - scored[1][1]) < 4.0 and top_score < 92.0:
                        return TokenResolution(
                            raw_token=raw_token,
                            resolved_name=None,
                            normalized_key=None,
                            match_stage="ambiguous",
                            rank_tier=6,
                            confidence=top_score,
                            did_you_mean=dym,
                        )
                    return TokenResolution(
                        raw_token=raw_token,
                        resolved_name=single_vocab[top_k],
                        normalized_key=top_k,
                        match_stage="fuzzy",
                        rank_tier=6,
                        confidence=top_score,
                        did_you_mean=dym,
                        formulation_context=tok_clean if has_form_desc else None,
                    )

        return TokenResolution(raw_token=raw_token, match_stage="unresolved")

    def _split_fdc_query(
        self,
        clean_q: str,
        vocab: dict[str, Any],
        resolver: CanonicalIngredientResolver,
    ) -> tuple[list[str], bool]:
        """Determine whether query is multi-ingredient FDC and split into individual tokens."""
        q_norm = norm_text(clean_q)
        # Explicit FDC delimiters: +, comma, ' plus ', ' with ', ' & ', ' and '
        if "+" in clean_q:
            parts = [p.strip() for p in clean_q.split("+") if p.strip()]
            return parts, len(parts) >= 2
        if "," in clean_q and not re.search(r"\d,\d", clean_q):
            parts = [p.strip() for p in clean_q.split(",") if p.strip()]
            if len(parts) >= 2:
                return parts, True
        if re.search(r"\s+(?:plus|with|&)\s+", clean_q, re.I):
            parts = [p.strip() for p in re.split(r"\s+(?:plus|with|&)\s+", clean_q, flags=re.I) if p.strip()]
            if len(parts) >= 2:
                return parts, True

        # Space-separated 2-to-3 ingredient FDC detection (e.g. "Ceftriaxone Sulbactam" or "Ceftrixone Sulbactm")
        # ONLY if the whole query is NOT an exact drug/alias/formulation/keyword!
        words = clean_q.split()
        if (
            2 <= len(words) <= 3
            and q_norm not in vocab["single_ing_vocab"]
            and q_norm not in vocab["alias_to_canon"]
            and q_norm not in _REGULATORY_KEYWORD_PHRASES
            and q_norm not in _COMMITTEE_TERMS
            and not parse_pharmaceutical_entity(clean_q).get("dosage_form")
            and not parse_pharmaceutical_entity(clean_q).get("strength")
        ):
            # Check if EVERY word individually resolves as a distinct active ingredient (exact/synonym/fuzzy),
            # OR if at least one word resolves cleanly as an ingredient while remaining tokens are alphabetic
            # chemical-name candidates (e.g. "ketoconazole climbazole") -> invoke strict FDC guard cleanly!
            word_res = [self._resolve_single_token(w, vocab, resolver) for w in words]
            if all(r.resolved_name is not None and r.match_stage in ("exact", "synonym", "spelling", "chemical_form", "fuzzy") for r in word_res):
                unique_keys = {r.normalized_key for r in word_res}
                if len(unique_keys) == len(words):
                    return words, True
            resolved_clean = [r for r in word_res if r.resolved_name is not None and r.match_stage in ("exact", "synonym", "spelling", "chemical_form")]
            alpha_words = [w for w in words if re.match(r"^[A-Za-z][A-Za-z0-9\-]{3,}$", w)]
            if resolved_clean and len(alpha_words) == len(words):
                return words, True

        return [clean_q], False

    def _detect_smart_intent(self, clean_q: str, mode: str) -> str:
        """Stage 7 Smart Auto intent detector."""
        if mode and mode != "auto":
            return mode
        q_low = norm_text(clean_q)
        if not q_low:
            return "browse"
        if APPLICATION_NUMBER_RE.match(clean_q) or re.match(r"^(?:snd|nd|ct|fdc|bio|imp|vet|ind)/", q_low):
            return "application_number"
        if q_low in _COMMITTEE_TERMS:
            return "committee"
        if q_low in _REGULATORY_KEYWORD_PHRASES or any(
            q_low == kw or (len(kw) >= 10 and kw in q_low) for kw in _REGULATORY_KEYWORD_PHRASES
        ):
            return "keyword"
        return "auto_drug_and_multi"

    def _intended_use_clause(self, intended_use: str | None, col: str = "d.intended_use_category") -> tuple[str | None, list[Any]]:
        iu = (intended_use or "").strip().upper()
        if not iu or iu in ("ALL", "ANY"):
            return None, []
        if iu == "HUMAN":
            return f"UPPER(COALESCE({col}, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')", []
        if iu == "VETERINARY":
            return f"UPPER(COALESCE({col}, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')", []
        return f"UPPER(COALESCE({col}, 'UNSPECIFIED')) = ?", [iu]

    def _search_valid_manufacturers(
        self, conn: sqlite3.Connection, clean_q: str, limit: int = 12
    ) -> list[dict[str, Any]]:
        """Search ONLY validated canonical manufacturers (`entity_status = 'valid'`), matching synonyms too."""
        q_raw = (clean_q or "").strip()
        qn = norm_text(q_raw)
        if len(qn) < 2:
            return []
        rows = conn.execute(
            """
            SELECT m.id, m.canonical_name,
                   COUNT(d.id) AS decision_count,
                   MAX(d.meeting_date) AS latest_meeting_date
            FROM manufacturers m
            LEFT JOIN decisions d
              ON d.manufacturer_id = m.id
             AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
            WHERE COALESCE(m.entity_status, 'valid') = 'valid'
              AND (
                  LOWER(m.canonical_name) LIKE '%' || LOWER(?) || '%'
                  OR LOWER(COALESCE(m.normalized_key, '')) LIKE '%' || ? || '%'
                  OR EXISTS (
                      SELECT 1 FROM manufacturer_aliases ma
                      WHERE ma.manufacturer_id = m.id
                        AND (LOWER(ma.alias_name) LIKE '%' || LOWER(?) || '%'
                             OR LOWER(COALESCE(ma.normalized_alias, '')) LIKE '%' || ? || '%')
                  )
              )
            GROUP BY m.id
            HAVING COUNT(d.id) > 0
            ORDER BY CASE WHEN LOWER(m.canonical_name) LIKE LOWER(?) || '%' THEN 0 ELSE 1 END,
                     decision_count DESC, m.canonical_name ASC
            LIMIT ?
            """,
            (q_raw, qn, q_raw, qn, q_raw, limit),
        ).fetchall()
        mfrs = [dict(r) for r in rows]
        if mfrs:
            mids = [int(m["id"]) for m in mfrs]
            ph = ",".join("?" for _ in mids)
            amap: dict[int, list[str]] = {mid: [] for mid in mids}
            for ar in conn.execute(
                f"SELECT manufacturer_id, alias_name FROM manufacturer_aliases WHERE manufacturer_id IN ({ph}) ORDER BY LENGTH(alias_name) ASC, alias_name ASC",
                mids,
            ).fetchall():
                aname = (ar["alias_name"] or "").strip()
                if aname and aname not in amap[int(ar["manufacturer_id"])]:
                    amap[int(ar["manufacturer_id"])].append(aname)
            for m in mfrs:
                canon_low = (m["canonical_name"] or "").strip().lower()
                als = [a for a in amap.get(int(m["id"]), []) if a.lower() != canon_low]
                m["aliases"] = als
                m["alias_count"] = len(als)
        return mfrs

    def _search_source_documents(
        self, conn: sqlite3.Connection, clean_q: str, intended_use: str | None = None, limit: int = 15
    ) -> list[dict[str, Any]]:
        qn = norm_text(clean_q)
        if len(qn) < 2:
            return []
        where = ["LOWER(COALESCE(doc.title, '')) LIKE '%' || ? || '%'"]
        params: list[Any] = [qn]
        iu_c, iu_p = self._intended_use_clause(intended_use, col="doc.intended_use_summary")
        if iu_c:
            where.append(iu_c)
            params.extend(iu_p)
        rows = conn.execute(
            f"""
            SELECT doc.id, doc.title, doc.meeting_date, doc.source_url, doc.decision_count,
                   doc.intended_use_summary, c.code AS committee_code, c.name AS committee_name
            FROM documents doc
            LEFT JOIN committees c ON c.id = doc.committee_id
            WHERE {' AND '.join(where)}
            ORDER BY doc.meeting_date DESC, doc.id DESC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return [dict(r) for r in rows]

    def _search_fts_records(
        self,
        conn: sqlite3.Connection,
        clean_q: str,
        intended_use: str | None = None,
        committee: str | None = None,
        subdivision: str | None = None,
        classification: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        """Stage 7: FTS5 + structured fallback returning regulatory records with highlighted snippets & drug links."""
        fts_q = _sanitize_fts(clean_q)
        ids: list[int] = []
        if fts_q:
            try:
                ids = [
                    int(r["rowid"])
                    for r in conn.execute(
                        "SELECT rowid FROM decisions_fts WHERE decisions_fts MATCH ? ORDER BY bm25(decisions_fts) LIMIT 400",
                        (fts_q,),
                    ).fetchall()
                ]
            except sqlite3.OperationalError:
                ids = []
        if not ids:
            qn = norm_text(clean_q)
            ids = [
                int(r["id"])
                for r in conn.execute(
                    """
                    SELECT id FROM decisions
                    WHERE LOWER(COALESCE(drug_name,'')) LIKE '%' || ? || '%'
                       OR LOWER(COALESCE(application_number,'')) LIKE '%' || ? || '%'
                       OR LOWER(COALESCE(proposal_description,'')) LIKE '%' || ? || '%'
                       OR LOWER(COALESCE(exact_recommendation,'')) LIKE '%' || ? || '%'
                       OR LOWER(COALESCE(decision_classification,'')) LIKE '%' || ? || '%'
                    LIMIT 400
                    """,
                    [qn] * 5,
                ).fetchall()
            ]
        if not ids:
            return []

        where = [f"d.id IN ({','.join('?' for _ in ids)})"]
        params: list[Any] = list(ids)
        iu_c, iu_p = self._intended_use_clause(intended_use)
        if iu_c:
            where.append(iu_c)
            params.extend(iu_p)
        if committee:
            where.append("(LOWER(c.code) = LOWER(?) OR LOWER(d.committee_name) LIKE '%' || LOWER(?) || '%')")
            params.extend([committee, committee])
        if subdivision:
            where.append("LOWER(COALESCE(d.subdivision_name,'')) LIKE '%' || LOWER(?) || '%'")
            params.append(subdivision)
        if classification:
            where.append("d.decision_classification = ?")
            params.append(classification)
        if date_from:
            where.append("d.meeting_date >= ?")
            params.append(date_from)
        if date_to:
            where.append("d.meeting_date <= ?")
            params.append(date_to)

        rows = conn.execute(
            f"""
            SELECT d.*, c.code AS committee_code, doc.title AS document_title,
                   doc.source_url AS document_source_url,
                   m.canonical_name AS manufacturer_canonical,
                   cd.stable_uid AS canonical_drug_uid,
                   cd.canonical_name AS canonical_drug_name
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
            LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
            WHERE {' AND '.join(where)}
            ORDER BY CASE WHEN d.meeting_date IS NULL OR d.meeting_date = '' THEN 1 ELSE 0 END,
                     d.meeting_date DESC, d.id DESC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

        terms = [t for t in re.split(r"[\s+,]+", clean_q) if len(t) >= 2]
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            if not item.get("original_pdf_url") and item.get("document_source_url"):
                item["original_pdf_url"] = item["document_source_url"]
            item["highlight_snippet"] = _highlight_snippet(
                f"{item.get('drug_name') or ''} — {item.get('proposal_description') or ''} {item.get('exact_recommendation') or ''}",
                terms,
            )
            out.append(item)
        return out

    def _fetch_decisions_for_drug_filtered(
        self,
        conn: sqlite3.Connection,
        drug_id: int,
        filters: dict[str, str | None],
    ) -> list[dict[str, Any]]:
        where = [
            "(d.canonical_drug_id = ? OR (d.canonical_drug_id IS NULL AND d.drug_id = ?))",
            "COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'",
        ]
        params: list[Any] = [drug_id, drug_id]

        iu_c, iu_p = self._intended_use_clause(filters.get("intended_use"))
        if iu_c:
            where.append(iu_c)
            params.extend(iu_p)
        if filters.get("committee"):
            where.append("(LOWER(c.code) = LOWER(?) OR LOWER(d.committee_name) LIKE '%' || LOWER(?) || '%')")
            params.extend([filters["committee"], filters["committee"]])
        if filters.get("subdivision"):
            where.append("LOWER(COALESCE(d.subdivision_name,'')) LIKE '%' || LOWER(?) || '%'")
            params.append(filters["subdivision"])
        if filters.get("manufacturer"):
            where.append(
                "(LOWER(COALESCE(d.manufacturer_name,'')) LIKE '%' || LOWER(?) || '%' "
                "OR LOWER(COALESCE(m.canonical_name,'')) LIKE '%' || LOWER(?) || '%')"
            )
            params.extend([filters["manufacturer"], filters["manufacturer"]])
        if filters.get("classification"):
            where.append("d.decision_classification = ?")
            params.append(filters["classification"])
        if filters.get("date_from"):
            where.append("d.meeting_date >= ?")
            params.append(filters["date_from"])
        if filters.get("date_to"):
            where.append("d.meeting_date <= ?")
            params.append(filters["date_to"])

        rows = conn.execute(
            f"""
            SELECT d.*, c.code AS committee_code, doc.title AS document_title,
                   doc.source_url AS document_source_url,
                   m.canonical_name AS manufacturer_canonical
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
            WHERE {' AND '.join(where)}
            ORDER BY CASE WHEN d.meeting_date IS NULL OR d.meeting_date = '' THEN 1 ELSE 0 END,
                     d.meeting_date DESC, d.id DESC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def _sort_drug_cards(self, cards: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
        s = (sort or "relevance").strip().lower()
        if s == "alpha":
            return sorted(cards, key=lambda c: (c.get("canonical_name") or "").lower())
        if s == "oldest":
            return sorted(cards, key=lambda c: (c.get("earliest_event_date") or "9999", c.get("canonical_name") or ""))
        if s == "records":
            return sorted(cards, key=lambda c: (-(c.get("total_records") or 0), (c.get("canonical_name") or "").lower()))
        if s == "newest":
            return sorted(
                cards,
                key=lambda c: (c.get("latest_event_date") or "", c.get("total_records") or 0),
                reverse=True,
            )
        # Default: Relevance tier ascending, then official approvals, then total records, then latest date
        return sorted(
            cards,
            key=lambda c: (
                int(c.get("relevance_tier") or 8),
                -(c.get("official_approval_count") or 0),
                -(c.get("total_records") or 0),
                -(1 if c.get("latest_event_date") else 0),
                c.get("canonical_name") or "",
            ),
        )

    def search_unified(
        self,
        query: str = "",
        mode: str = "auto",
        committee: str | None = None,
        subdivision: str | None = None,
        manufacturer: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        classification: str | None = None,
        intended_use: str | None = None,
        drug_type: str | None = None,
        sort: str = "relevance",
        exact_literal: bool = False,
        confirm_normalized: bool = False,
        limit: int = 60,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Execute unified multi-stage drug-centric + multi-entity search."""
        clean_q = normalize_search_input(query)
        filters = {
            "committee": committee,
            "subdivision": subdivision,
            "manufacturer": manufacturer,
            "date_from": date_from,
            "date_to": date_to,
            "classification": classification,
            "intended_use": intended_use,
            "drug_type": drug_type,
        }

        with self.db.read_connection() as conn:
            # Check incomplete indexing notice (Section 14)
            unextracted_docs = int(
                conn.execute("SELECT COUNT(*) FROM documents WHERE processing_status != 'extracted'").fetchone()[0]
            )
            incomplete_notice = (
                f"Some historical documents ({unextracted_docs}) have not yet been fully indexed. Additional records may exist."
                if unextracted_docs > 0
                else None
            )

            # Empty query -> fast browse
            if not clean_q:
                from backend.search.engine import RegulatorySearchEngine
                eng = RegulatorySearchEngine(self.db)
                res = eng._browse_canonical_drugs(
                    intended_use=intended_use,
                    drug_type=drug_type,
                    sort="newest" if sort == "relevance" else sort,
                    limit=limit,
                    offset=offset,
                )
                res["intent"] = "browse"
                res["primary_entity_type"] = "drugs_and_fdcs"
                res["fuzzy_correction"] = None
                res["did_you_mean"] = []
                res["unresolved_ingredients"] = []
                res["incomplete_indexing_notice"] = incomplete_notice
                res["sections"] = {
                    "drugs_and_fdcs": res["drugs"],
                    "manufacturers": [],
                    "regulatory_records": [],
                    "source_documents": [],
                }
                return res

            intent = self._detect_smart_intent(clean_q, mode)
            vocab, resolver = self._get_cached_vocab_and_resolver(conn)

            # 1. Explicit Application Number / Committee / Keyword / Full-text modes
            if intent in ("application_number", "committee", "keyword", "full_text"):
                records = self._search_fts_records(
                    conn,
                    clean_q,
                    intended_use=intended_use,
                    committee=clean_q if intent == "committee" else committee,
                    subdivision=subdivision,
                    classification=classification,
                    date_from=date_from,
                    date_to=date_to,
                    limit=max(limit, 80),
                )
                # For application numbers, also run exact LIKE on application_number
                if intent == "application_number":
                    app_rows = conn.execute(
                        """
                        SELECT d.*, c.code AS committee_code, doc.title AS document_title,
                               doc.source_url AS document_source_url,
                               m.canonical_name AS manufacturer_canonical,
                               cd.stable_uid AS canonical_drug_uid,
                               cd.canonical_name AS canonical_drug_name
                        FROM decisions d
                        LEFT JOIN committees c ON c.id = d.committee_id
                        LEFT JOIN documents doc ON doc.id = d.document_id
                        LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
                        LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
                        WHERE LOWER(COALESCE(d.application_number,'')) LIKE '%' || LOWER(?) || '%'
                        ORDER BY d.meeting_date DESC
                        LIMIT 100
                        """,
                        (clean_q,),
                    ).fetchall()
                    seen_ids = {r["id"] for r in records}
                    for ar in app_rows:
                        if ar["id"] not in seen_ids:
                            item = dict(ar)
                            item["highlight_snippet"] = _highlight_snippet(
                                f"{item.get('application_number') or ''} {item.get('drug_name') or ''} {item.get('exact_recommendation') or ''}",
                                [clean_q],
                            )
                            records.insert(0, item)

                docs = self._search_source_documents(conn, clean_q, intended_use=intended_use, limit=15)
                # For application_number, also surface linked canonical drug card(s)
                linked_drug_cards: list[dict[str, Any]] = []
                if intent == "application_number":
                    linked_dids = list(
                        dict.fromkeys(
                            int(r["canonical_drug_id"])
                            for r in records
                            if r.get("canonical_drug_id")
                        )
                    )
                    for did in linked_dids[:10]:
                        drow = vocab["drug_by_id"].get(did)
                        if drow:
                            decs = self._fetch_decisions_for_drug_filtered(conn, did, filters)
                            if decs:
                                card = build_drug_card(drow, decs, match_type="exact", match_label="Application Match")
                                card["relevance_tier"] = 1
                                linked_drug_cards.append(card)

                ext = build_external_search_links(clean_q)
                no_res = len(records) == 0 and len(docs) == 0 and len(linked_drug_cards) == 0
                headline = (
                    "No matching regulatory records were found in the currently indexed database."
                    if no_res
                    else f"{len(records):,} matching regulatory record{'s' if len(records) != 1 else ''}"
                    + (f" · {len(docs)} source document{'s' if len(docs) != 1 else ''}" if docs else "")
                )
                return {
                    "status": "ok",
                    "query": clean_q,
                    "original_query": query,
                    "mode": mode,
                    "effective_mode": intent,
                    "intent": intent,
                    "primary_entity_type": "regulatory_records" if records else ("source_documents" if docs else "none"),
                    "sort": sort,
                    "unique_drug_count": len(linked_drug_cards),
                    "exact_drug_count": len(linked_drug_cards),
                    "related_drug_count": 0,
                    "total_regulatory_records": len(records),
                    "exact_regulatory_records": len(records),
                    "related_regulatory_records": 0,
                    "summary_headline": headline,
                    "exact_drugs": linked_drug_cards,
                    "related_drugs": [],
                    "drugs": linked_drug_cards,
                    "sections": {
                        "drugs_and_fdcs": linked_drug_cards,
                        "manufacturers": [],
                        "regulatory_records": records[:limit],
                        "source_documents": docs,
                    },
                    "fuzzy_correction": None,
                    "did_you_mean": [],
                    "unresolved_ingredients": [],
                    "requires_confirmation": False,
                    "duplicate_warnings": [],
                    "message": NO_RESULT_PRIMARY_NOTICE if no_res else headline,
                    "no_result_notice": NO_RESULT_PRIMARY_NOTICE if no_res else None,
                    "no_result_disclaimer": NO_RESULT_LEGAL_DISCLAIMER if no_res else None,
                    "incomplete_indexing_notice": incomplete_notice,
                    "external_search": ext,
                }

            # 2. Manufacturer explicit mode
            if intent == "manufacturer":
                mfrs = self._search_valid_manufacturers(conn, clean_q, limit=30)
                records = self._search_fts_records(
                    conn, clean_q, intended_use=intended_use, committee=committee, limit=80
                )
                # Also fetch decisions linked directly to matched manufacturer IDs
                if mfrs:
                    mids = [m["id"] for m in mfrs[:10]]
                    ph = ",".join("?" for _ in mids)
                    m_decs = conn.execute(
                        f"""
                        SELECT d.*, c.code AS committee_code, cd.stable_uid AS canonical_drug_uid,
                               cd.canonical_name AS canonical_drug_name
                        FROM decisions d
                        LEFT JOIN committees c ON c.id = d.committee_id
                        LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
                        WHERE d.manufacturer_id IN ({ph})
                        ORDER BY d.meeting_date DESC
                        LIMIT 100
                        """,
                        mids,
                    ).fetchall()
                    records = [dict(r) for r in m_decs]
                ext = build_external_search_links(clean_q)
                no_res = not mfrs and not records
                headline = (
                    "No matching regulatory records were found in the currently indexed database."
                    if no_res
                    else f"{len(mfrs)} manufacturer{'s' if len(mfrs) != 1 else ''} · {len(records)} regulatory record{'s' if len(records) != 1 else ''}"
                )
                return {
                    "status": "ok",
                    "query": clean_q,
                    "original_query": query,
                    "mode": mode,
                    "effective_mode": "manufacturer",
                    "intent": "manufacturer",
                    "primary_entity_type": "manufacturers",
                    "sort": sort,
                    "unique_drug_count": 0,
                    "exact_drug_count": 0,
                    "related_drug_count": 0,
                    "total_regulatory_records": len(records),
                    "exact_regulatory_records": len(records),
                    "related_regulatory_records": 0,
                    "summary_headline": headline,
                    "exact_drugs": [],
                    "related_drugs": [],
                    "drugs": [],
                    "sections": {
                        "drugs_and_fdcs": [],
                        "manufacturers": mfrs,
                        "regulatory_records": records[:limit],
                        "source_documents": [],
                    },
                    "fuzzy_correction": None,
                    "did_you_mean": [],
                    "unresolved_ingredients": [],
                    "requires_confirmation": False,
                    "duplicate_warnings": [],
                    "message": NO_RESULT_PRIMARY_NOTICE if no_res else headline,
                    "no_result_notice": NO_RESULT_PRIMARY_NOTICE if no_res else None,
                    "no_result_disclaimer": NO_RESULT_LEGAL_DISCLAIMER if no_res else None,
                    "incomplete_indexing_notice": incomplete_notice,
                    "external_search": ext,
                }

            # 3. Drug / Strict FDC / Smart Auto multi-stage resolution
            tokens, is_fdc_query = self._split_fdc_query(clean_q, vocab, resolver)
            if mode == "exact_fdc" and len(tokens) == 1 and " " in clean_q:
                tokens = [t for t in clean_q.split() if len(t) >= 2]
                is_fdc_query = len(tokens) >= 2

            token_resolutions = [
                self._resolve_single_token(tok, vocab, resolver, exact_literal=exact_literal)
                for tok in tokens
            ]

            # Track fuzzy corrections, ambiguities, and unresolved ingredients
            fuzzy_applied = any(tr.match_stage == "fuzzy" for tr in token_resolutions)
            prefix_applied = any(tr.match_stage == "prefix" for tr in token_resolutions)
            ambiguous_tokens = [tr for tr in token_resolutions if tr.match_stage == "ambiguous"]
            unresolved_tokens = [tr for tr in token_resolutions if tr.match_stage == "unresolved"]
            resolved_tokens = [tr for tr in token_resolutions if tr.resolved_name is not None]

            did_you_mean: list[dict[str, Any]] = []
            for tr in token_resolutions:
                for cand in tr.did_you_mean:
                    if not any(d["normalized_key"] == cand["normalized_key"] for d in did_you_mean):
                        did_you_mean.append(cand)

            # STRICT FDC GUARD (Section 6): If multi-ingredient query has ANY unresolved or ambiguous ingredient,
            # NEVER silently drop it! Ask user to clarify the unresolved ingredient and offer resolved entities in Did You Mean.
            if is_fdc_query and (unresolved_tokens or ambiguous_tokens):
                unresolved_names = [t.raw_token for t in (unresolved_tokens + ambiguous_tokens)]
                for tr_ok in resolved_tokens:
                    if tr_ok.resolved_name and tr_ok.normalized_key:
                        if not any(d.get("normalized_key") == tr_ok.normalized_key for d in did_you_mean):
                            did_you_mean.insert(
                                0,
                                {
                                    "canonical_name": tr_ok.resolved_name,
                                    "normalized_key": tr_ok.normalized_key,
                                },
                            )
                ext = build_external_search_links(clean_q)
                msg = (
                    f"Could not resolve ingredient(s): {', '.join(unresolved_names)}. "
                    "Please clarify the intended ingredient(s) — partial combinations are not substituted for strict FDC queries."
                )
                return {
                    "status": "ok",
                    "query": clean_q,
                    "original_query": query,
                    "mode": mode,
                    "effective_mode": "strict_fdc",
                    "intent": "strict_fdc",
                    "primary_entity_type": "drugs_and_fdcs",
                    "sort": sort,
                    "unique_drug_count": 0,
                    "exact_drug_count": 0,
                    "related_drug_count": 0,
                    "total_regulatory_records": 0,
                    "exact_regulatory_records": 0,
                    "related_regulatory_records": 0,
                    "summary_headline": msg,
                    "exact_drugs": [],
                    "related_drugs": [],
                    "drugs": [],
                    "sections": {
                        "drugs_and_fdcs": [],
                        "manufacturers": [],
                        "regulatory_records": [],
                        "source_documents": [],
                    },
                    "fuzzy_correction": None,
                    "did_you_mean": did_you_mean[:8],
                    "unresolved_ingredients": unresolved_names,
                    "requires_confirmation": False,
                    "duplicate_warnings": [],
                    "message": msg,
                    "no_result_notice": msg,
                    "no_result_disclaimer": NO_RESULT_LEGAL_DISCLAIMER,
                    "incomplete_indexing_notice": incomplete_notice,
                    "external_search": ext,
                }

            # Single-term AMBIGUOUS match (e.g. short prefix "cef" or look-alike typo):
            # Surface "Did you mean?" candidates cleanly AND still allow viewing matching prefix drugs!
            exact_cards: list[dict[str, Any]] = []
            related_cards: list[dict[str, Any]] = []
            fuzzy_correction: dict[str, Any] | None = None

            if is_fdc_query and len(resolved_tokens) == len(tokens):
                # STRICT FDC COMPOSITION MATCHING (Section 6)
                req_keys = {tr.normalized_key for tr in resolved_tokens if tr.normalized_key}
                req_display = [tr.resolved_name for tr in resolved_tokens if tr.resolved_name]
                worst_tier = max(tr.rank_tier for tr in resolved_tokens)

                if fuzzy_applied or prefix_applied:
                    corrected_str = " + ".join(req_display)
                    fuzzy_correction = {
                        "applied": True,
                        "original_query": clean_q,
                        "corrected_query": corrected_str,
                        "banner": f"Showing results for {corrected_str}.",
                        "confidence": round(min(tr.confidence for tr in resolved_tokens), 1),
                    }

                for sig, drow in vocab["drug_by_sig"].items():
                    drug_keys = {p.strip() for p in sig.split("+") if p.strip()}
                    # STRICT INTERSECTION: EVERY requested ingredient MUST be present!
                    if not req_keys.issubset(drug_keys):
                        continue
                    dt = (drug_type or "all").strip().lower()
                    if dt in ("single", "single_salt", "single_ingredient") and drow["is_fdc"]:
                        continue
                    if dt == "fdc" and not drow["is_fdc"]:
                        continue

                    decs = self._fetch_decisions_for_drug_filtered(conn, int(drow["id"]), filters)
                    if not decs:
                        continue
                    extras = len(drug_keys) - len(req_keys)
                    if extras == 0:
                        card = build_drug_card(drow, decs, match_type="exact", match_label=RANK_LABELS.get(worst_tier, "Exact FDC Match"))
                        card["relevance_tier"] = worst_tier
                        exact_cards.append(card)
                    else:
                        card = build_drug_card(
                            drow,
                            decs,
                            match_type="related",
                            match_label=f"Superset (+{extras} ingredient{'s' if extras != 1 else ''})",
                        )
                        card["relevance_tier"] = 7
                        related_cards.append(card)

                eff_mode = "strict_fdc"

            elif not is_fdc_query and len(resolved_tokens) == 1:
                # SINGLE-INGREDIENT RESOLUTION (Section 12)
                tr = resolved_tokens[0]
                req_key = tr.normalized_key or ""
                req_name = tr.resolved_name or clean_q

                if tr.match_stage in ("fuzzy", "prefix", "spelling"):
                    fuzzy_correction = {
                        "applied": True,
                        "original_query": clean_q,
                        "corrected_query": req_name,
                        "banner": f"Showing results for {req_name}.",
                        "confidence": round(tr.confidence, 1),
                        "match_stage": tr.match_stage,
                    }

                for sig, drow in vocab["drug_by_sig"].items():
                    drug_keys = {p.strip() for p in sig.split("+") if p.strip()}
                    if req_key not in drug_keys:
                        continue
                    dt = (drug_type or "all").strip().lower()
                    if dt in ("single", "single_salt", "single_ingredient") and drow["is_fdc"]:
                        continue
                    if dt == "fdc" and not drow["is_fdc"]:
                        continue

                    decs = self._fetch_decisions_for_drug_filtered(conn, int(drow["id"]), filters)
                    if not decs:
                        continue

                    if len(drug_keys) == 1:
                        card = build_drug_card(
                            drow,
                            decs,
                            match_type="exact",
                            match_label=RANK_LABELS.get(tr.rank_tier, "Exact Canonical Match"),
                        )
                        card["relevance_tier"] = tr.rank_tier
                        if tr.formulation_context:
                            card["matched_formulation_context"] = tr.formulation_context
                        if tr.chemical_form_context:
                            card["matched_chemical_form_context"] = tr.chemical_form_context
                        exact_cards.append(card)
                    else:
                        card = build_drug_card(
                            drow,
                            decs,
                            match_type="related",
                            match_label=f"FDC containing {req_name}",
                        )
                        card["relevance_tier"] = 7
                        related_cards.append(card)

                eff_mode = "single_ingredient"
            else:
                # Ambiguous prefix or non-canonical term -> check multi-entity (manufacturers, FTS records, docs)
                # plus prefix/substring drug matches!
                if ambiguous_tokens:
                    for cand in did_you_mean[:8]:
                        ck = cand["normalized_key"]
                        drow = vocab["drug_by_sig"].get(ck)
                        if drow:
                            decs = self._fetch_decisions_for_drug_filtered(conn, int(drow["id"]), filters)
                            if decs:
                                card = build_drug_card(drow, decs, match_type="exact", match_label="Prefix / Similar Match")
                                card["relevance_tier"] = 5 if cand.get("reason") == "prefix" else 6
                                exact_cards.append(card)
                else:
                    qn = norm_text(clean_q)
                    for sig, drow in vocab["drug_by_sig"].items():
                        if qn in sig or qn in norm_text(drow["canonical_name"]):
                            decs = self._fetch_decisions_for_drug_filtered(conn, int(drow["id"]), filters)
                            if decs:
                                card = build_drug_card(drow, decs, match_type="exact", match_label="Partial Drug Match")
                                card["relevance_tier"] = 5
                                exact_cards.append(card)
                eff_mode = "smart_auto"

            exact_cards = self._sort_drug_cards(exact_cards, sort)
            related_cards = self._sort_drug_cards(related_cards, sort)
            combined_cards = exact_cards + related_cards

            # Multi-entity enrichment (Section 3): Manufacturers, FTS Regulatory Records, Source Documents
            # (Skipped for strict FDC so partial combinations NEVER leak via FTS or manufacturer noise!)
            matched_mfrs: list[dict[str, Any]] = []
            matched_docs: list[dict[str, Any]] = []
            matched_fts_recs: list[dict[str, Any]] = []
            if not is_fdc_query:
                matched_mfrs = self._search_valid_manufacturers(conn, clean_q, limit=10)
                matched_docs = self._search_source_documents(conn, clean_q, intended_use=intended_use, limit=10)
                if not combined_cards or len(clean_q.split()) >= 2:
                    matched_fts_recs = self._search_fts_records(
                        conn,
                        clean_q,
                        intended_use=intended_use,
                        committee=committee,
                        subdivision=subdivision,
                        classification=classification,
                        date_from=date_from,
                        date_to=date_to,
                        limit=40,
                    )

            exact_rec_cnt = sum(c["total_records"] for c in exact_cards)
            related_rec_cnt = sum(c["total_records"] for c in related_cards)
            total_rec_cnt = exact_rec_cnt + related_rec_cnt if combined_cards else len(matched_fts_recs)

            # Determine primary entity type for Smart Auto UI ordering
            if combined_cards:
                primary_entity = "drugs_and_fdcs"
            elif matched_mfrs:
                primary_entity = "manufacturers"
            elif matched_fts_recs:
                primary_entity = "regulatory_records"
            elif matched_docs:
                primary_entity = "source_documents"
            else:
                primary_entity = "none"

            no_results = primary_entity == "none"

            if eff_mode == "strict_fdc":
                if exact_cards and related_cards:
                    headline = (
                        f"{len(exact_cards)} unique exact combination{'s' if len(exact_cards) != 1 else ''} · "
                        f"{exact_rec_cnt} regulatory record{'s' if exact_rec_cnt != 1 else ''} "
                        f"(+ {len(related_cards)} larger superset combination{'s' if len(related_cards) != 1 else ''} · {related_rec_cnt} record{'s' if related_rec_cnt != 1 else ''})"
                    )
                elif exact_cards:
                    headline = (
                        f"{len(exact_cards)} unique combination{'s' if len(exact_cards) != 1 else ''} · "
                        f"{exact_rec_cnt} regulatory record{'s' if exact_rec_cnt != 1 else ''}"
                    )
                elif related_cards:
                    headline = (
                        f"0 exact matches · {len(related_cards)} larger combination{'s' if len(related_cards) != 1 else ''} "
                        f"containing all requested ingredients ({related_rec_cnt} records)"
                    )
                else:
                    headline = "No matching regulatory records were found in the currently indexed database."
            elif combined_cards:
                unit = "unique drug / combination" if len(combined_cards) == 1 else "unique drugs & combinations"
                headline = f"{len(combined_cards)} {unit} · {exact_rec_cnt + related_rec_cnt} regulatory record{'s' if (exact_rec_cnt + related_rec_cnt) != 1 else ''}"
            elif matched_mfrs:
                headline = f"{len(matched_mfrs)} matching manufacturer{'s' if len(matched_mfrs) != 1 else ''}"
            elif matched_fts_recs:
                headline = f"{len(matched_fts_recs)} matching regulatory record{'s' if len(matched_fts_recs) != 1 else ''} (full-text match)"
            else:
                headline = "No matching regulatory records were found in the currently indexed database."

            identified_ings = [tr.resolved_name for tr in resolved_tokens if tr.resolved_name]
            ext = build_external_search_links(clean_q, identified_ings if identified_ings else None)

            return {
                "status": "ok",
                "query": clean_q,
                "original_query": query,
                "mode": mode,
                "effective_mode": eff_mode,
                "intent": eff_mode,
                "primary_entity_type": primary_entity,
                "sort": sort,
                "unique_drug_count": len(combined_cards),
                "exact_drug_count": len(exact_cards),
                "related_drug_count": len(related_cards),
                "total_regulatory_records": total_rec_cnt,
                "exact_regulatory_records": exact_rec_cnt,
                "related_regulatory_records": related_rec_cnt,
                "summary_headline": headline,
                "exact_drugs": exact_cards[offset : offset + limit],
                "related_drugs": related_cards[:limit],
                "drugs": combined_cards[offset : offset + limit],
                "sections": {
                    "drugs_and_fdcs": combined_cards[offset : offset + limit],
                    "manufacturers": matched_mfrs,
                    "regulatory_records": matched_fts_recs[:limit],
                    "source_documents": matched_docs,
                },
                "fuzzy_correction": fuzzy_correction,
                "did_you_mean": did_you_mean[:6] if (ambiguous_tokens or no_results) else [],
                "unresolved_ingredients": [],
                "requires_confirmation": False,
                "duplicate_warnings": [],
                "message": NO_RESULT_PRIMARY_NOTICE if no_results else headline,
                "no_result_notice": NO_RESULT_PRIMARY_NOTICE if no_results else None,
                "no_result_disclaimer": NO_RESULT_LEGAL_DISCLAIMER if no_results else None,
                "incomplete_indexing_notice": incomplete_notice,
                "external_search": ext,
            }

    def autocomplete(self, prefix: str, category: str = "all", limit: int = 12) -> list[dict[str, Any]]:
        """Section 10: Clean deduplicated canonical autocomplete unified with search_unified().

        - Shows canonical parent drug FIRST (e.g. 'Zolpidem · Single ingredient · N records')
        - Optionally adds concise secondary chemical forms & formulations pointing to the SAME drug_uid
        - Shows ONLY validated manufacturers (never application numbers or formulations!)
        - Tolerates case, prefix, and minor spelling errors (e.g. 'Zolpidm' -> 'Zolpidem')
        - Zero duplicate redundant formulation strings
        """
        clean_q = normalize_search_input(prefix)
        q_norm = norm_text(clean_q)
        if not q_norm:
            return []

        suggestions: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def add(
            label: str,
            kind: str,
            detail: str = "",
            drug_uid: str | None = None,
            sub_filter: str | None = None,
            is_secondary: bool = False,
        ) -> None:
            key = (norm_text(label), kind)
            if key in seen or len(suggestions) >= limit:
                return
            seen.add(key)
            item: dict[str, Any] = {
                "label": label,
                "type": kind,
                "detail": detail,
                "is_secondary": is_secondary,
            }
            if drug_uid:
                item["drug_uid"] = drug_uid
            if sub_filter:
                item["sub_filter"] = sub_filter
            suggestions.append(item)

        with self.db.read_connection() as conn:
            vocab, resolver = self._get_cached_vocab_and_resolver(conn)

            if category in ("all", "drug", "ingredient"):
                # 1. Exact & prefix matches against canonical drugs (deduplicated 1 per canonical drug!)
                matched_drugs: list[tuple[int, dict[str, Any]]] = []
                for sig, drow in vocab["drug_by_sig"].items():
                    cname_low = norm_text(drow["canonical_name"])
                    if cname_low == q_norm or sig == q_norm:
                        matched_drugs.append((0, drow))
                    elif cname_low.startswith(q_norm) or sig.startswith(q_norm):
                        matched_drugs.append((1, drow))
                    elif q_norm in cname_low or q_norm in sig:
                        matched_drugs.append((2, drow))

                # 2. Validated synonym / salt alias resolution (e.g. "Acetaminophen" -> Paracetamol, "Zolpidem Tartrate" -> Zolpidem)
                tr = self._resolve_single_token(clean_q, vocab, resolver)
                if tr.resolved_name and tr.normalized_key:
                    target_drug = vocab["drug_by_sig"].get(tr.normalized_key)
                    if target_drug and not any(int(d["id"]) == int(target_drug["id"]) for _, d in matched_drugs):
                        prio = 0 if tr.match_stage in ("exact", "synonym", "chemical_form") else 1
                        matched_drugs.append((prio, target_drug))

                matched_drugs.sort(
                    key=lambda pair: (
                        pair[0],
                        1 if pair[1]["is_fdc"] else 0,
                        -(int(pair[1]["total_records"] or 0)),
                        len(pair[1]["canonical_name"] or ""),
                    )
                )

                for idx, (_, drow) in enumerate(matched_drugs[:6]):
                    kind_lbl = f"FDC ({drow['ingredient_count']} ingredients)" if drow["is_fdc"] else "Single ingredient"
                    recs = int(drow["total_records"] or 0)
                    uid = drow["stable_uid"]
                    add(
                        drow["canonical_name"],
                        "drug",
                        f"{kind_lbl} · {recs} regulatory record{'s' if recs != 1 else ''}",
                        drug_uid=uid,
                    )

                    # For the top canonical single-ingredient drug, add up to 2 concise chemical forms & 1 key formulation
                    # as clearly labeled secondary items that navigate to the SAME canonical drug monograph!
                    if idx == 0 and not drow["is_fdc"] and len(suggestions) < limit - 2:
                        try:
                            salts = json.loads(drow.get("salt_forms_json") or "[]")
                        except Exception:
                            salts = []
                        for sf in salts[:2]:
                            sf_clean = " ".join(str(sf).split()).strip()
                            if sf_clean and norm_text(sf_clean) != norm_text(drow["canonical_name"]):
                                add(
                                    sf_clean,
                                    "chemical_form",
                                    f"Chemical form of {drow['canonical_name']}",
                                    drug_uid=uid,
                                    sub_filter=sf_clean,
                                    is_secondary=True,
                                )
                        # Distinct clean dosage forms observed for this drug
                        forms = conn.execute(
                            """
                            SELECT DISTINCT dosage_form
                            FROM decisions
                            WHERE canonical_drug_id = ?
                              AND dosage_form IS NOT NULL AND TRIM(dosage_form) != ''
                            LIMIT 3
                            """,
                            (int(drow["id"]),),
                        ).fetchall()
                        for fr in forms[:2]:
                            df = " ".join((fr["dosage_form"] or "").split()).strip()
                            if df and len(df) <= 38:
                                add(
                                    f"{drow['canonical_name']} {df}",
                                    "formulation",
                                    f"Formulation · {drow['canonical_name']}",
                                    drug_uid=uid,
                                    sub_filter=df,
                                    is_secondary=True,
                                )

            # 3. Validated Manufacturers ONLY (`entity_status = 'valid'`)
            if category in ("all", "manufacturer") and len(suggestions) < limit:
                for m in self._search_valid_manufacturers(conn, clean_q, limit=4):
                    add(
                        m["canonical_name"],
                        "manufacturer",
                        f"Manufacturer · {m['decision_count']} record(s)",
                    )

            # 4. Committees
            if category in ("all", "committee") and len(suggestions) < limit:
                for r in conn.execute(
                    """
                    SELECT name, code FROM committees
                    WHERE LOWER(name) LIKE '%' || ? || '%' OR LOWER(code) LIKE '%' || ? || '%'
                    LIMIT 3
                    """,
                    (q_norm, q_norm),
                ):
                    add(r["name"], "committee", r["code"])

            # 5. Application Numbers
            if category in ("all", "application_number") and len(suggestions) < limit and (
                "/" in clean_q or any(ch.isdigit() for ch in clean_q)
            ):
                for r in conn.execute(
                    """
                    SELECT DISTINCT application_number FROM decisions
                    WHERE application_number IS NOT NULL AND LOWER(application_number) LIKE '%' || ? || '%'
                    LIMIT 4
                    """,
                    (q_norm,),
                ):
                    add(r["application_number"], "application_number", "Application / File No.")

        return suggestions[:limit]
