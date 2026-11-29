"""Structured ingredient dictionary, normalization, longest-match parsing, and duplicate detection."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz, process

SALT_SUFFIXES = (
    "hydrochloride",
    "dihydrochloride",
    "sodium",
    "potassium",
    "calcium",
    "magnesium",
    "besylate",
    "besilate",
    "citrate",
    "maleate",
    "tartrate",
    "bitartrate",
    "dihydrate ditartrate",
    "polacrilex",
    "phosphate",
    "phosphate monohydrate",
    "sulfate",
    "sulphate",
    "bisulfate",
    "bisulphate",
    "fumarate",
    "succinate",
    "mesylate",
    "tosylate",
    "acetate",
    "nitrate",
    "bromide",
    "hydrobromide",
    "diethylamine",
    "trihydrate",
    "dihydrate",
    "monohydrate",
    "anhydrous",
    "lysine",
    "propanediol monohydrate",
    "clavulanate",
)

STOP_NOISE_WORDS = {
    "tablet",
    "tablets",
    "capsule",
    "capsules",
    "injection",
    "solution",
    "syrup",
    "suspension",
    "cream",
    "ointment",
    "gel",
    "lotion",
    "drops",
    "powder",
    "lyophilized",
    "ip",
    "bp",
    "usp",
    "mg",
    "mcg",
    "gm",
    "g",
    "ml",
    "iu",
    "w/v",
    "w/w",
    "fdc",
    "fixed",
    "dose",
    "combination",
    "of",
    "for",
    "with",
    "and",
    "plus",
    "approval",
    "approved",
    "india",
    "cdsco",
    "sec",
    "dtab",
    "dcc",
    "oral",
    "sr",
    "er",
    "xr",
    "cr",
    "dt",
    "md",
    "mr",
}


def norm_text(text: str) -> str:
    cleaned = re.sub(r"[^\w\s\-]", " ", text.lower())
    return " ".join(cleaned.split())


@dataclass
class ResolvedIngredient:
    raw_token: str
    ingredient_id: int | None
    canonical_name: str
    match_type: str  # exact, synonym, spelling, brand, salt_form, fuzzy, unresolved
    base_moiety_id: int | None = None
    base_moiety_name: str | None = None
    is_salt_form: bool = False
    confidence: float = 1.0


@dataclass
class ParsedIngredientQuery:
    original_query: str
    is_multi_ingredient: bool
    delimiter_used: str | None
    raw_tokens: list[str]
    resolved: list[ResolvedIngredient]
    unique_resolved: list[ResolvedIngredient]
    has_duplicates: bool = False
    duplicate_warnings: list[str] = field(default_factory=list)
    needs_confirmation: bool = False
    confirmation_reasons: list[str] = field(default_factory=list)
    ambiguous_tokens: list[str] = field(default_factory=list)
    normalized_interpretation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_query": self.original_query,
            "is_multi_ingredient": self.is_multi_ingredient,
            "delimiter_used": self.delimiter_used,
            "raw_tokens": self.raw_tokens,
            "resolved": [
                {
                    "raw_token": r.raw_token,
                    "ingredient_id": r.ingredient_id,
                    "canonical_name": r.canonical_name,
                    "match_type": r.match_type,
                    "base_moiety_id": r.base_moiety_id,
                    "base_moiety_name": r.base_moiety_name,
                    "is_salt_form": r.is_salt_form,
                    "confidence": r.confidence,
                }
                for r in self.resolved
            ],
            "unique_resolved": [
                {
                    "raw_token": r.raw_token,
                    "ingredient_id": r.ingredient_id,
                    "canonical_name": r.canonical_name,
                    "match_type": r.match_type,
                    "base_moiety_id": r.base_moiety_id,
                    "base_moiety_name": r.base_moiety_name,
                    "is_salt_form": r.is_salt_form,
                    "confidence": r.confidence,
                }
                for r in self.unique_resolved
            ],
            "has_duplicates": self.has_duplicates,
            "duplicate_warnings": self.duplicate_warnings,
            "needs_confirmation": self.needs_confirmation,
            "confirmation_reasons": self.confirmation_reasons,
            "ambiguous_tokens": self.ambiguous_tokens,
            "normalized_interpretation": self.normalized_interpretation,
        }


class IngredientDictionary:
    """In-memory index backed by SQLite `ingredients` and `ingredient_aliases`."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.by_id: dict[int, dict[str, Any]] = {}
        self.canonical_map: dict[str, int] = {}
        self.alias_map: dict[str, list[dict[str, Any]]] = {}
        self.all_phrases: dict[str, dict[str, Any]] = {}
        self._load(conn)

    def _load(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            """
            SELECT i.id, i.canonical_name, i.normalized_key, i.base_moiety_id, i.is_salt_form,
                   b.canonical_name AS base_moiety_name
            FROM ingredients i
            LEFT JOIN ingredients b ON b.id = i.base_moiety_id
            """
        ).fetchall()
        for r in rows:
            d = dict(r)
            iid = int(d["id"])
            self.by_id[iid] = d
            nk = norm_text(d["canonical_name"])
            self.canonical_map[nk] = iid
            self.all_phrases[nk] = {
                "ingredient_id": iid,
                "canonical_name": d["canonical_name"],
                "match_type": "exact",
                "is_salt_form": bool(d["is_salt_form"]),
                "base_moiety_id": d["base_moiety_id"],
                "base_moiety_name": d["base_moiety_name"],
            }

        arows = conn.execute(
            """
            SELECT a.ingredient_id, a.alias_name, a.normalized_alias, a.alias_type, a.is_validated,
                   i.canonical_name, i.base_moiety_id, i.is_salt_form,
                   b.canonical_name AS base_moiety_name
            FROM ingredient_aliases a
            JOIN ingredients i ON i.id = a.ingredient_id
            LEFT JOIN ingredients b ON b.id = i.base_moiety_id
            WHERE a.is_validated = 1
            """
        ).fetchall()
        for r in arows:
            d = dict(r)
            ak = norm_text(d["alias_name"])
            self.alias_map.setdefault(ak, []).append(d)
            # Do NOT overwrite an exact canonical salt entity with a base-moiety salt_form alias
            if ak not in self.all_phrases and d["alias_type"] != "salt_form":
                self.all_phrases[ak] = {
                    "ingredient_id": int(d["ingredient_id"]),
                    "canonical_name": d["canonical_name"],
                    "match_type": d["alias_type"],
                    "is_salt_form": bool(d["is_salt_form"]),
                    "base_moiety_id": d["base_moiety_id"],
                    "base_moiety_name": d["base_moiety_name"],
                }

    def resolve_token(self, token: str, allow_fuzzy: bool = True) -> ResolvedIngredient:
        cleaned = re.sub(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|ug|g|gm|ml|iu|%)\b", "", token, flags=re.I)
        cleaned = re.sub(r"[\(\)\[\]]", " ", cleaned)
        nk = norm_text(cleaned)
        if not nk:
            return ResolvedIngredient(token, None, token.strip(), "unresolved", confidence=0.0)

        # 1. Exact canonical match (preserves salt forms as distinct entities!)
        if nk in self.canonical_map:
            iid = self.canonical_map[nk]
            info = self.by_id[iid]
            return ResolvedIngredient(
                raw_token=token.strip(),
                ingredient_id=iid,
                canonical_name=info["canonical_name"],
                match_type="exact",
                base_moiety_id=info["base_moiety_id"],
                base_moiety_name=info["base_moiety_name"],
                is_salt_form=bool(info["is_salt_form"]),
                confidence=1.0,
            )

        # 2. Validated synonym / spelling / brand / code_name
        if nk in self.alias_map:
            preferred = sorted(
                self.alias_map[nk],
                key=lambda x: {"synonym": 0, "spelling": 1, "code_name": 2, "brand": 3, "salt_form": 4}.get(
                    x["alias_type"], 5
                ),
            )[0]
            if preferred["alias_type"] != "salt_form":
                return ResolvedIngredient(
                    raw_token=token.strip(),
                    ingredient_id=int(preferred["ingredient_id"]),
                    canonical_name=preferred["canonical_name"],
                    match_type=preferred["alias_type"],
                    base_moiety_id=preferred["base_moiety_id"],
                    base_moiety_name=preferred["base_moiety_name"],
                    is_salt_form=bool(preferred["is_salt_form"]),
                    confidence=0.98,
                )

        # 3. Careful high-threshold fuzzy match for typos only (>= 88%)
        if allow_fuzzy and len(nk) >= 4 and self.all_phrases:
            match = process.extractOne(nk, list(self.all_phrases.keys()), scorer=fuzz.ratio)
            if match and match[1] >= 88.0:
                pinfo = self.all_phrases[match[0]]
                return ResolvedIngredient(
                    raw_token=token.strip(),
                    ingredient_id=pinfo["ingredient_id"],
                    canonical_name=pinfo["canonical_name"],
                    match_type="fuzzy",
                    base_moiety_id=pinfo["base_moiety_id"],
                    base_moiety_name=pinfo["base_moiety_name"],
                    is_salt_form=pinfo["is_salt_form"],
                    confidence=round(match[1] / 100.0, 3),
                )

        # 4. Unresolved — preserve cleaned token as-is without inventing false merges
        return ResolvedIngredient(
            raw_token=token.strip(),
            ingredient_id=None,
            canonical_name=token.strip(),
            match_type="unresolved",
            confidence=0.0,
        )

    def get_related_salt_ids(self, ingredient_id: int) -> list[int]:
        """Return chemically distinct salt forms or base moiety related to ingredient_id."""
        if ingredient_id not in self.by_id:
            return []
        info = self.by_id[ingredient_id]
        related: set[int] = set()
        # If this is a base moiety, find all salts whose base_moiety_id == ingredient_id
        for iid, row in self.by_id.items():
            if row["base_moiety_id"] == ingredient_id and iid != ingredient_id:
                related.add(iid)
        # If this is a salt form, include its base moiety and sibling salt forms
        if info["base_moiety_id"]:
            base_id = int(info["base_moiety_id"])
            related.add(base_id)
            for iid, row in self.by_id.items():
                if row["base_moiety_id"] == base_id and iid != ingredient_id:
                    related.add(iid)
        return sorted(related)

    def parse_query(self, raw_query: str) -> ParsedIngredientQuery:
        """Parse single or multi-ingredient queries including space-separated longest-name matching."""
        q = " ".join(raw_query.strip().split())
        if not q:
            return ParsedIngredientQuery(
                original_query=raw_query,
                is_multi_ingredient=False,
                delimiter_used=None,
                raw_tokens=[],
                resolved=[],
                unique_resolved=[],
            )

        # Strip explicit FDC prefix if present
        q_clean = re.sub(r"^(?:fdc\s+of|fixed\s+dose\s+combination\s+of)\s+", "", q, flags=re.I).strip()

        delimiter_used: str | None = None
        raw_tokens: list[str] = []
        ambiguous_tokens: list[str] = []
        confirmation_reasons: list[str] = []

        # Explicit multi-ingredient delimiters: +, comma, &, " and ", " with ", " / "
        if "+" in q_clean:
            delimiter_used = "+"
            raw_tokens = [t.strip() for t in q_clean.split("+") if t.strip()]
        elif "," in q_clean:
            delimiter_used = ","
            raw_tokens = [t.strip() for t in q_clean.split(",") if t.strip()]
        elif re.search(r"\s+(?:and|with|&|\+|/)\s+", q_clean, flags=re.I):
            delimiter_used = "conjunction"
            raw_tokens = [
                t.strip()
                for t in re.split(r"\s+(?:and|with|&|/)\s+", q_clean, flags=re.I)
                if t.strip()
            ]
        else:
            # First check if the ENTIRE query is a single known multi-word ingredient (e.g. "Rurioctocog Alfa Pegol")
            whole_norm = norm_text(q_clean)
            if whole_norm in self.all_phrases:
                raw_tokens = [q_clean]
            else:
                # Space-separated dictionary-based longest-valid-name matching
                words = q_clean.split()
                if len(words) == 1:
                    raw_tokens = [q_clean]
                else:
                    matched_spans, leftover = self._longest_match_tokenize(words)
                    if len(matched_spans) >= 2:
                        delimiter_used = "space_longest_match"
                        raw_tokens = matched_spans
                        if leftover:
                            # Filter harmless query words like "approval", "india"
                            meaningful_leftover = [
                                w for w in leftover if norm_text(w) not in STOP_NOISE_WORDS
                            ]
                            if meaningful_leftover:
                                ambiguous_tokens.extend(meaningful_leftover)
                                raw_tokens.extend(meaningful_leftover)
                                confirmation_reasons.append(
                                    f"Space-separated query had unrecognized terms ({', '.join(meaningful_leftover)}). Please confirm intended ingredients."
                                )
                    elif len(matched_spans) == 1 and leftover:
                        meaningful_leftover = [
                            w for w in leftover if norm_text(w) not in STOP_NOISE_WORDS
                        ]
                        if meaningful_leftover:
                            # Could be a single multi-word drug or two ingredients where one isn't in dictionary
                            raw_tokens = [q_clean]
                        else:
                            raw_tokens = matched_spans
                    else:
                        raw_tokens = [q_clean]

        resolved: list[ResolvedIngredient] = [
            self.resolve_token(tok, allow_fuzzy=True) for tok in raw_tokens
        ]

        # Duplicate detection (Section 10: never silently discard duplicates!)
        seen_keys: dict[str, ResolvedIngredient] = {}
        unique_resolved: list[ResolvedIngredient] = []
        duplicate_warnings: list[str] = []
        has_duplicates = False

        for r in resolved:
            key = f"id:{r.ingredient_id}" if r.ingredient_id is not None else f"raw:{norm_text(r.canonical_name)}"
            if key in seen_keys:
                has_duplicates = True
                prev = seen_keys[key]
                if norm_text(prev.raw_token) == norm_text(r.raw_token):
                    duplicate_warnings.append(
                        f"Duplicate ingredient detected: '{r.raw_token}' appears multiple times."
                    )
                else:
                    duplicate_warnings.append(
                        f"Duplicate canonical ingredient detected: '{prev.raw_token}' and '{r.raw_token}' both resolve to '{r.canonical_name}'."
                    )
            else:
                seen_keys[key] = r
                unique_resolved.append(r)

        if has_duplicates:
            confirmation_reasons.append(
                "Duplicate ingredient detected in query. Confirm whether to use the normalized unique ingredient set or adjust your query."
            )

        is_multi = len(unique_resolved) >= 2 or (delimiter_used is not None and len(raw_tokens) >= 2)
        normalized_interp = " + ".join(r.canonical_name for r in unique_resolved)

        return ParsedIngredientQuery(
            original_query=raw_query,
            is_multi_ingredient=is_multi,
            delimiter_used=delimiter_used,
            raw_tokens=raw_tokens,
            resolved=resolved,
            unique_resolved=unique_resolved,
            has_duplicates=has_duplicates,
            duplicate_warnings=duplicate_warnings,
            needs_confirmation=bool(confirmation_reasons),
            confirmation_reasons=confirmation_reasons,
            ambiguous_tokens=ambiguous_tokens,
            normalized_interpretation=normalized_interp,
        )

    def _longest_match_tokenize(self, words: list[str]) -> tuple[list[str], list[str]]:
        """Greedy longest-valid-name matching over space-separated words."""
        n = len(words)
        i = 0
        matched: list[str] = []
        leftover: list[str] = []
        max_phrase_len = min(5, n)

        while i < n:
            found = None
            for length in range(min(max_phrase_len, n - i), 0, -1):
                candidate = " ".join(words[i : i + length])
                cn = norm_text(candidate)
                if cn in self.all_phrases:
                    found = (candidate, length)
                    break
            if found:
                matched.append(found[0])
                i += found[1]
            else:
                leftover.append(words[i])
                i += 1
        return matched, leftover


def detect_salt_form(name: str) -> tuple[bool, str | None]:
    """Detect whether an ingredient string represents a specific salt form and return its base moiety."""
    cleaned = " ".join(name.strip().split())
    low = cleaned.lower()
    for suffix in sorted(SALT_SUFFIXES, key=len, reverse=True):
        if low.endswith(" " + suffix) and len(low) > len(suffix) + 2:
            base = cleaned[: len(cleaned) - len(suffix)].strip()
            return True, base
    return False, None
