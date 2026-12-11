"""Deterministic regulatory search engine: single-ingredient, strict FDC, FTS5, and autocomplete."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from rapidfuzz import fuzz

from backend.database.db import DatabaseManager
from backend.drug_intelligence.monograph_service import build_drug_card
from backend.search.approval_intelligence import evaluate_decision_approval_signal
from backend.search.restriction_intelligence import evaluate_decision_restriction_signal
from backend.search.external import (
    NO_RESULT_LEGAL_DISCLAIMER,
    NO_RESULT_PRIMARY_NOTICE,
    build_external_search_links,
)
from backend.search.normalizer import IngredientDictionary, ParsedIngredientQuery, norm_text


def _sanitize_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9\-]+", query)
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"*' for t in tokens[:12])


def _date_sort_key(row: dict[str, Any], newest_first: bool = True) -> tuple[int, str, int]:
    d = row.get("meeting_date") or ""
    if newest_first:
        # Non-empty dates first, descending
        return (0 if d else 1, d, int(row.get("id", 0)))
    return (0 if d else 1, d, int(row.get("id", 0)))


def _sort_decisions(rows: list[dict[str, Any]], sort_order: str = "newest") -> list[dict[str, Any]]:
    newest = sort_order != "oldest"
    with_date = [r for r in rows if r.get("meeting_date")]
    without_date = [r for r in rows if not r.get("meeting_date")]
    with_date.sort(key=lambda r: (r["meeting_date"], r.get("id", 0)), reverse=newest)
    without_date.sort(key=lambda r: r.get("id", 0), reverse=newest)
    return with_date + without_date


class RegulatorySearchEngine:
    """Ingredient-aware deterministic search engine over SQLite + FTS5 + RapidFuzz."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def search(
        self,
        query: str = "",
        mode: str = "auto",
        committee: str | None = None,
        subdivision: str | None = None,
        manufacturer: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        classification: str | None = None,
        proposal_type: str | None = None,
        verification_status: str | None = None,
        data_layer: str | None = None,
        intended_use: str | None = None,
        drug_type: str | None = None,
        sort: str = "newest",
        confirm_normalized: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        clean_q = (query or "").strip()
        filters = {
            "committee": committee,
            "subdivision": subdivision,
            "manufacturer": manufacturer,
            "date_from": date_from,
            "date_to": date_to,
            "classification": classification,
            "proposal_type": proposal_type,
            "verification_status": verification_status,
            "data_layer": data_layer,
            "intended_use": intended_use,
            "drug_type": drug_type,
        }

        with self.db.read_connection() as conn:
            # No search text -> filtered browse
            if not clean_q:
                rows = self._query_filtered_decisions(conn, filters=filters)
                rows = _sort_decisions(rows, sort)
                total = len(rows)
                page_rows = rows[offset : offset + limit]
                return self._build_response(
                    query=clean_q,
                    mode=mode,
                    effective_mode="browse",
                    results=page_rows,
                    total=total,
                    parsed=None,
                    sort=sort,
                )

            if mode == "manufacturer":
                return self._search_manufacturer(conn, clean_q, filters, sort, limit, offset)
            if mode == "brand":
                return self._search_brand(conn, clean_q, filters, sort, limit, offset)
            if mode == "committee":
                return self._search_committee(conn, clean_q, filters, sort, limit, offset)
            if mode == "application_number":
                return self._search_application_number(conn, clean_q, filters, sort, limit, offset)
            if mode == "full_text":
                return self._search_full_text(conn, clean_q, filters, sort, limit, offset)

            # Drug / Ingredient / Exact FDC / Auto mode
            dictionary = IngredientDictionary(conn)
            parsed = dictionary.parse_query(clean_q)

            # Confirmation gate for duplicate ingredients or ambiguous space-separated parses
            if parsed.needs_confirmation and not confirm_normalized:
                ing_names = [r.canonical_name for r in parsed.unique_resolved]
                return {
                    "status": "confirmation_required",
                    "query": clean_q,
                    "mode": mode,
                    "effective_mode": "strict_fdc" if parsed.is_multi_ingredient else "drug",
                    "parsed_query": parsed.to_dict(),
                    "requires_confirmation": True,
                    "confirmation_reasons": parsed.confirmation_reasons,
                    "duplicate_warnings": parsed.duplicate_warnings,
                    "normalized_interpretation": parsed.normalized_interpretation,
                    "message": " ".join(parsed.confirmation_reasons),
                    "total": 0,
                    "results": [],
                    "categories": {},
                    "fdc_groups": {},
                    "external_search": build_external_search_links(clean_q, ing_names),
                }

            if mode == "exact_fdc" or parsed.is_multi_ingredient:
                return self._search_strict_fdc(
                    conn, dictionary, parsed, filters, sort, limit, offset, mode
                )

            # Single-ingredient or single-term drug search
            return self._search_single_ingredient(
                conn, dictionary, parsed, filters, sort, limit, offset, mode
            )

    def _query_filtered_decisions(
        self,
        conn: sqlite3.Connection,
        filters: dict[str, str | None],
        decision_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        where: list[str] = ["1=1"]
        params: list[Any] = []

        if decision_ids is not None:
            if not decision_ids:
                return []
            placeholders = ",".join("?" for _ in decision_ids)
            where.append(f"d.id IN ({placeholders})")
            params.extend(decision_ids)

        if filters.get("committee"):
            where.append("(LOWER(c.code) = LOWER(?) OR LOWER(d.committee_name) LIKE '%' || LOWER(?) || '%')")
            params.extend([filters["committee"], filters["committee"]])
        if filters.get("subdivision"):
            where.append("LOWER(COALESCE(d.subdivision_name, '')) LIKE '%' || LOWER(?) || '%'")
            params.append(filters["subdivision"])
        if filters.get("manufacturer"):
            mf_raw = filters["manufacturer"].strip()
            mf_norm = norm_text(mf_raw)
            where.append(
                "(LOWER(COALESCE(d.manufacturer_name, '')) LIKE '%' || LOWER(?) || '%' "
                "OR LOWER(COALESCE(m.canonical_name, '')) LIKE '%' || LOWER(?) || '%' "
                "OR LOWER(COALESCE(m.normalized_key, '')) LIKE '%' || ? || '%' "
                "OR EXISTS ("
                "  SELECT 1 FROM manufacturer_aliases ma "
                "  WHERE ma.manufacturer_id = d.manufacturer_id "
                "    AND (LOWER(ma.alias_name) LIKE '%' || LOWER(?) || '%' "
                "         OR LOWER(COALESCE(ma.normalized_alias, '')) LIKE '%' || ? || '%')"
                "))"
            )
            params.extend([mf_raw, mf_raw, mf_norm, mf_raw, mf_norm])
        if filters.get("date_from"):
            where.append("d.meeting_date >= ?")
            params.append(filters["date_from"])
        if filters.get("date_to"):
            where.append("d.meeting_date <= ?")
            params.append(filters["date_to"])
        if filters.get("classification"):
            where.append("d.decision_classification = ?")
            params.append(filters["classification"])
        if filters.get("proposal_type"):
            where.append("LOWER(COALESCE(d.proposal_type, '')) LIKE '%' || LOWER(?) || '%'")
            params.append(filters["proposal_type"])
        if filters.get("verification_status"):
            where.append("d.verification_status = ?")
            params.append(filters["verification_status"])
        if filters.get("data_layer"):
            where.append("d.data_layer = ?")
            params.append(filters["data_layer"])
        iu_flt = (filters.get("intended_use") or "").strip().upper()
        if iu_flt and iu_flt not in ("ALL", "ANY"):
            if iu_flt == "HUMAN":
                where.append("UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')")
            elif iu_flt == "VETERINARY":
                where.append("UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')")
            else:
                where.append("UPPER(COALESCE(d.intended_use_category, 'UNSPECIFIED')) = ?")
                params.append(iu_flt)
        dt_flt = (filters.get("drug_type") or "").strip().lower()
        if dt_flt in ("single", "single_salt", "single_ingredient"):
            where.append("COALESCE(cd.is_fdc, d.is_fdc, 0) = 0")
        elif dt_flt == "fdc":
            where.append("COALESCE(cd.is_fdc, d.is_fdc, 0) = 1")

        sql = f"""
            SELECT d.*,
                   c.code AS committee_code,
                   doc.title AS document_title,
                   doc.local_pdf_path,
                   doc.source_url AS document_source_url,
                   doc.intended_use_summary AS document_intended_use_summary,
                   m.canonical_name AS manufacturer_canonical,
                   cd.id AS resolved_canonical_drug_id,
                   cd.stable_uid AS canonical_drug_uid,
                   cd.canonical_name AS canonical_drug_name,
                   cd.is_fdc AS canonical_is_fdc,
                   cd.ingredient_count AS canonical_ingredient_count,
                   cd.composition_signature AS canonical_composition_signature
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN documents doc ON doc.id = d.document_id
            LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
            LEFT JOIN drugs cd ON cd.id = COALESCE(d.canonical_drug_id, d.drug_id)
            WHERE {' AND '.join(where)}
        """
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        if not rows:
            return []

        # Attach ingredients and historical references in batch
        ids = [int(r["id"]) for r in rows]
        ph = ",".join("?" for _ in ids)

        ing_map: dict[int, list[dict[str, Any]]] = {i: [] for i in ids}
        ing_rows = conn.execute(
            f"""
            SELECT di.decision_id, i.id AS ingredient_id, i.canonical_name,
                   i.is_salt_form, i.base_moiety_id, di.raw_mention, di.strength
            FROM decision_ingredients di
            JOIN ingredients i ON i.id = di.ingredient_id
            WHERE di.decision_id IN ({ph})
            ORDER BY i.canonical_name
            """,
            ids,
        ).fetchall()
        for ir in ing_rows:
            ing_map[int(ir["decision_id"])].append(dict(ir))

        ref_map: dict[int, list[dict[str, Any]]] = {i: [] for i in ids}
        ref_rows = conn.execute(
            f"""
            SELECT * FROM decision_references
            WHERE decision_id IN ({ph})
            ORDER BY referenced_meeting_date DESC, id ASC
            """,
            ids,
        ).fetchall()
        for rr in ref_rows:
            ref_map[int(rr["decision_id"])].append(dict(rr))

        for r in rows:
            did = int(r["id"])
            r["ingredients"] = ing_map.get(did, [])
            r["historical_references"] = ref_map.get(did, [])
            if not r.get("original_pdf_url") and r.get("document_source_url"):
                r["original_pdf_url"] = r["document_source_url"]
            try:
                r["confidence_flags"] = json.loads(r["confidence_flags"]) if r.get("confidence_flags") else []
            except Exception:
                r["confidence_flags"] = []
            r["approval_signal"] = evaluate_decision_approval_signal(r)
            r["restriction_signal"] = evaluate_decision_restriction_signal(r)
        return rows

    def _search_strict_fdc(
        self,
        conn: sqlite3.Connection,
        dictionary: IngredientDictionary,
        parsed: ParsedIngredientQuery,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
        mode: str,
    ) -> dict[str, Any]:
        """Mandatory strict FDC matching: EVERY requested ingredient MUST be present.
        Matches canonical IDs, salt forms, validated spelling synonyms (e.g. Amoxicillin/Amoxycillin),
        and Combikit/Co-Pack product headers, while NEVER falling back to partial combinations.
        """
        requested = parsed.unique_resolved
        ing_names = [r.canonical_name for r in requested]

        if not requested:
            return self._build_response(
                query=parsed.original_query,
                mode=mode,
                effective_mode="strict_fdc",
                results=[],
                total=0,
                parsed=parsed,
                sort=sort,
                message="No matching combination records found.",
                fdc_groups={"exact": [], "superset_plus_one": [], "superset_plus_multiple": []},
                identified_ingredients=ing_names,
            )

        req_count = len(requested)

        # Build validated term set & matching decision_id set for EACH requested ingredient,
        # then take the STRICT intersection across all requested ingredients.
        per_ing_decision_sets: list[set[int]] = []
        for req in requested:
            terms: set[str] = set()
            base_norm = norm_text(req.canonical_name)
            if base_norm:
                terms.add(base_norm)
            raw_norm = norm_text(req.raw_token)
            if raw_norm:
                terms.add(raw_norm)

            family_ing_ids: set[int] = set()
            if req.ingredient_id is not None:
                iid = int(req.ingredient_id)
                family_ing_ids.add(iid)
                # Include validated aliases/synonyms/spellings (e.g. Amoxycillin <-> Amoxicillin, Acetaminophen <-> Paracetamol)
                alias_rows = conn.execute(
                    """
                    SELECT alias_name FROM ingredient_aliases
                    WHERE ingredient_id = ? AND is_validated = 1
                    """,
                    (iid,),
                ).fetchall()
                for ar in alias_rows:
                    an = norm_text(ar["alias_name"])
                    if an and len(an) >= 3:
                        terms.add(an)
                # Include related salt-form ingredient IDs sharing this base moiety
                for sid in dictionary.get_related_salt_ids(iid):
                    family_ing_ids.add(int(sid))

            # Word-boundary regex for all validated terms of this ingredient
            term_patterns = [re.compile(r"\b" + re.escape(t) + r"\b", flags=re.I) for t in terms if len(t) >= 3]
            if not term_patterns:
                per_ing_decision_sets.append(set())
                continue

            # Expand family_ing_ids to catch compound/salt ingredient strings in `ingredients`
            # (e.g. "Vonoprazan Fumarate eq. to Vonoprazan", "Combikit of Amoxycillin Trihydrate IP Eq. to Amoxycillin")
            like_clauses = " OR ".join("LOWER(canonical_name) LIKE '%' || ? || '%'" for _ in terms)
            cand_ing_rows = conn.execute(
                f"SELECT id, canonical_name FROM ingredients WHERE {like_clauses}",
                list(terms),
            ).fetchall()
            for ir in cand_ing_rows:
                cname = norm_text(ir["canonical_name"])
                if any(pat.search(cname) for pat in term_patterns):
                    family_ing_ids.add(int(ir["id"]))

            matched_for_ing: set[int] = set()

            # A. Decisions linked via decision_ingredients
            if family_ing_ids:
                ph = ",".join("?" for _ in family_ing_ids)
                for row in conn.execute(
                    f"SELECT DISTINCT decision_id FROM decision_ingredients WHERE ingredient_id IN ({ph})",
                    list(family_ing_ids),
                ).fetchall():
                    matched_for_ing.add(int(row["decision_id"]))

            # B. Decisions listing this ingredient directly in structured product fields
            # (catches Co-Packs / Combikits whose multi-salt header wasn't split into separate ingredient rows)
            subj_like = " OR ".join(
                "(LOWER(COALESCE(drug_name,'')) LIKE '%' || ? || '%' "
                "OR LOWER(COALESCE(active_ingredients_text,'')) LIKE '%' || ? || '%' "
                "OR LOWER(COALESCE(fdc_composition,'')) LIKE '%' || ? || '%' "
                "OR LOWER(COALESCE(proposal_description,'')) LIKE '%' || ? || '%')"
                for _ in terms
            )
            subj_params: list[str] = []
            for t in terms:
                subj_params.extend([t, t, t, t])
            for row in conn.execute(
                f"""
                SELECT id, drug_name, active_ingredients_text, fdc_composition, proposal_description
                FROM decisions
                WHERE {subj_like}
                """,
                subj_params,
            ).fetchall():
                subj_text = norm_text(
                    f"{row['drug_name'] or ''} {row['active_ingredients_text'] or ''} "
                    f"{row['fdc_composition'] or ''} {row['proposal_description'] or ''}"
                )
                if any(pat.search(subj_text) for pat in term_patterns):
                    matched_for_ing.add(int(row["id"]))

            per_ing_decision_sets.append(matched_for_ing)

        # STRICT INTERSECTION: decision must match ALL requested ingredients
        strict_ids = set.intersection(*per_ing_decision_sets) if per_ing_decision_sets else set()

        if not strict_ids:
            return self._build_response(
                query=parsed.original_query,
                mode=mode,
                effective_mode="strict_fdc",
                results=[],
                total=0,
                parsed=parsed,
                sort=sort,
                message="No matching combination records found.",
                fdc_groups={"exact": [], "superset_plus_one": [], "superset_plus_multiple": []},
                identified_ingredients=ing_names,
            )

        all_rows = self._query_filtered_decisions(
            conn, filters=filters, decision_ids=list(strict_ids)
        )

        exact: list[dict[str, Any]] = []
        superset_one: list[dict[str, Any]] = []
        superset_multi: list[dict[str, Any]] = []

        for row in all_rows:
            # Prefer canonical drug ingredient count when available for accurate exact vs. superset classification
            canon_cnt = int(row.get("canonical_ingredient_count") or 0)
            if canon_cnt >= req_count:
                total_ing_cnt = canon_cnt
            else:
                linked_cnt = len(row.get("ingredients") or [])
                # For Co-Packs/Combikits where linked_cnt < req_count, inspect '+' segments in fdc_composition / drug_name
                comp_src = row.get("fdc_composition") or row.get("active_ingredients_text") or row.get("drug_name") or ""
                plus_cnt = len([p for p in comp_src.split("+") if p.strip()]) if "+" in comp_src else 0
                total_ing_cnt = max(linked_cnt, plus_cnt, req_count)
            extras = max(0, total_ing_cnt - req_count)
            row["fdc_extra_ingredient_count"] = extras
            if extras == 0:
                row["match_category"] = "exact_fdc"
                row["match_label"] = "Exact FDC Match"
                exact.append(row)
            elif extras == 1:
                row["match_category"] = "superset_plus_one"
                row["match_label"] = "Superset (+1 ingredient)"
                superset_one.append(row)
            else:
                row["match_category"] = "superset_plus_multiple"
                row["match_label"] = f"Superset (+{extras} ingredients)"
                superset_multi.append(row)

        exact = _sort_decisions(exact, sort)
        superset_one = _sort_decisions(superset_one, sort)
        superset_multi = _sort_decisions(superset_multi, sort)

        combined = exact + superset_one + superset_multi

        if not combined:
            msg = "No matching combination records found."
        elif not exact and (superset_one or superset_multi):
            msg = "No exact-combination records found. Showing larger combinations containing all requested ingredients."
        else:
            msg = f"Found {len(exact)} exact combination match(es) and {len(superset_one) + len(superset_multi)} superset match(es)."

        return self._build_response(
            query=parsed.original_query,
            mode=mode,
            effective_mode="strict_fdc",
            results=combined[offset : offset + limit],
            total=len(combined),
            parsed=parsed,
            sort=sort,
            message=msg,
            fdc_groups={
                "exact": exact,
                "superset_plus_one": superset_one,
                "superset_plus_multiple": superset_multi,
            },
            identified_ingredients=ing_names,
        )

    def _search_single_ingredient(
        self,
        conn: sqlite3.Connection,
        dictionary: IngredientDictionary,
        parsed: ParsedIngredientQuery,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
        mode: str,
    ) -> dict[str, Any]:
        """Single-ingredient 4-category search (Section 9) with FTS fallback for general drugs/subjects."""
        resolved = parsed.unique_resolved[0] if parsed.unique_resolved else None
        q_norm = norm_text(parsed.original_query)

        if resolved and resolved.ingredient_id is not None:
            ing_id = int(resolved.ingredient_id)
            canon_name = resolved.canonical_name
            is_synonym_query = resolved.match_type in ("synonym", "spelling", "brand", "code_name")

            # Fetch all decisions linked to this canonical ingredient
            direct_ids_set: set[int] = {
                int(r["decision_id"])
                for r in conn.execute(
                    "SELECT decision_id FROM decision_ingredients WHERE ingredient_id = ?",
                    (ing_id,),
                ).fetchall()
            }

            # Related chemical forms (distinct salts / base moiety)
            related_ids = dictionary.get_related_salt_ids(ing_id)
            related_dec_ids_set: set[int] = set()
            if related_ids:
                ph = ",".join("?" for _ in related_ids)
                for r in conn.execute(
                    f"SELECT DISTINCT decision_id FROM decision_ingredients WHERE ingredient_id IN ({ph})",
                    related_ids,
                ).fetchall():
                    did = int(r["decision_id"])
                    if did not in direct_ids_set:
                        related_dec_ids_set.add(did)

            # Collect synonym/alias names for detecting synonym-explicit records & descriptive product matches
            alias_names = [
                norm_text(r["alias_name"])
                for r in conn.execute(
                    """
                    SELECT alias_name FROM ingredient_aliases
                    WHERE ingredient_id = ? AND alias_type IN ('synonym', 'spelling', 'brand', 'code_name')
                      AND is_validated = 1
                    """,
                    (ing_id,),
                ).fetchall()
            ]

            # Also include decisions whose structured product/subject fields explicitly contain this
            # ingredient or its validated synonyms on word boundaries (e.g. 'Hepatitis A' matching
            # 'Inactivated Hepatitis A Vaccine (Adsorbed)' or 'Hepatitis A (Live) Vaccine'), while
            # preserving salt-form separation (related_dec_ids_set) and excluding body-only DDI mentions.
            search_terms: list[str] = []
            for t in [norm_text(canon_name), *alias_names]:
                if t and len(t) >= 3 and t not in search_terms:
                    search_terms.append(t)
            if search_terms:
                term_pats = [
                    re.compile(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", flags=re.I)
                    for t in search_terms
                ]
                subj_clauses = " OR ".join(
                    "(LOWER(COALESCE(drug_name,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(brand_name,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(active_ingredients_text,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(fdc_composition,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(application_number,'')) LIKE '%' || ? || '%' "
                    "OR (TRIM(COALESCE(drug_name,'')) = '' AND LOWER(COALESCE(proposal_description,'')) LIKE '%' || ? || '%'))"
                    for _ in search_terms
                )
                subj_params: list[str] = []
                for t in search_terms:
                    subj_params.extend([t, t, t, t, t, t])
                for r in conn.execute(
                    f"""
                    SELECT id, drug_name, brand_name, active_ingredients_text, fdc_composition,
                           application_number, proposal_description
                    FROM decisions
                    WHERE {subj_clauses}
                    """,
                    subj_params,
                ).fetchall():
                    did = int(r["id"])
                    if did in direct_ids_set or did in related_dec_ids_set:
                        continue
                    subj_text = norm_text(
                        f"{r['drug_name'] or ''} {r['brand_name'] or ''} "
                        f"{r['active_ingredients_text'] or ''} {r['fdc_composition'] or ''} "
                        f"{r['application_number'] or ''} "
                        f"{'' if (r['drug_name'] or '').strip() else (r['proposal_description'] or '')}"
                    )
                    if any(pat.search(subj_text) for pat in term_pats):
                        direct_ids_set.add(did)

            direct_ids = list(direct_ids_set)
            related_dec_ids = list(related_dec_ids_set)
            direct_rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=direct_ids)
            related_rows = self._query_filtered_decisions(
                conn, filters=filters, decision_ids=related_dec_ids
            )

            cat1_exact_single: list[dict[str, Any]] = []
            cat2_fdcs: list[dict[str, Any]] = []
            cat3_synonym_matches: list[dict[str, Any]] = []
            cat4_related_forms: list[dict[str, Any]] = []

            for row in direct_rows:
                ing_count = len(row.get("ingredients") or []) or int(row.get("ingredient_count") or 1)
                combined_text = norm_text(
                    f"{row.get('drug_name') or ''} {row.get('brand_name') or ''} {row.get('exact_recommendation') or ''}"
                )
                matched_via_alias = is_synonym_query or any(
                    a and a in combined_text and norm_text(canon_name) not in combined_text
                    for a in alias_names
                )
                if ing_count >= 2 or row.get("is_fdc"):
                    row["match_category"] = "fdc_containing_ingredient"
                    row["match_label"] = f"FDC containing {canon_name}"
                    cat2_fdcs.append(row)
                else:
                    row["match_category"] = "exact_single_ingredient"
                    row["match_label"] = f"Exact Single Ingredient ({canon_name})"
                    cat1_exact_single.append(row)

                if matched_via_alias:
                    syn_copy = dict(row)
                    syn_copy["match_category"] = "synonym_match"
                    syn_copy["match_label"] = f"Validated Synonym Match ({parsed.original_query} -> {canon_name})"
                    cat3_synonym_matches.append(syn_copy)

            for row in related_rows:
                row["match_category"] = "related_chemical_form"
                row["match_label"] = "Related Chemical / Salt Form"
                cat4_related_forms.append(row)

            cat1_exact_single = _sort_decisions(cat1_exact_single, sort)
            cat2_fdcs = _sort_decisions(cat2_fdcs, sort)
            cat3_synonym_matches = _sort_decisions(cat3_synonym_matches, sort)
            cat4_related_forms = _sort_decisions(cat4_related_forms, sort)

            # Default ranking: 1. Exact single-ingredient -> 2. FDCs -> 3. Related forms
            ranked = cat1_exact_single + cat2_fdcs + cat4_related_forms

            # Also check FTS if zero linked ingredient rows (e.g. ingredient mentioned in DTAB narrative)
            if not ranked:
                fts_ids = self._fts_decision_ids(conn, parsed.original_query)
                if canon_name.lower() != parsed.original_query.lower():
                    fts_ids = list(dict.fromkeys(fts_ids + self._fts_decision_ids(conn, canon_name)))
                if fts_ids:
                    fts_rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=fts_ids)
                    for r in fts_rows:
                        r["match_category"] = "text_mention"
                        r["match_label"] = "Mentioned in Regulatory Record"
                    ranked = _sort_decisions(fts_rows, sort)

            return self._build_response(
                query=parsed.original_query,
                mode=mode,
                effective_mode="single_ingredient",
                results=ranked[offset : offset + limit],
                total=len(ranked),
                parsed=parsed,
                sort=sort,
                categories={
                    "exact_single_ingredient": cat1_exact_single,
                    "fdcs_containing_ingredient": cat2_fdcs,
                    "synonym_matches": cat3_synonym_matches,
                    "related_chemical_forms": cat4_related_forms,
                },
                identified_ingredients=[canon_name],
            )

        # Unresolved single term -> prioritize structured subject fields first so unrelated drugs
        # mentioning the query only in a long body paragraph (e.g., CYP3A4 DDI study with ketoconazole
        # inside a Metformin IND record) NEVER pollute drug search results!
        primary_ids = [
            int(r["id"])
            for r in conn.execute(
                """
                SELECT id FROM decisions
                WHERE LOWER(COALESCE(drug_name,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(brand_name,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(active_ingredients_text,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(fdc_composition,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(manufacturer_name,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(application_number,'')) LIKE '%' || ? || '%'
                   OR (
                        TRIM(COALESCE(drug_name,'')) = ''
                        AND LOWER(COALESCE(proposal_description,'')) LIKE '%' || ? || '%'
                   )
                """,
                [q_norm] * 7,
            ).fetchall()
        ]

        # If exact phrase substring had 0 subject matches and query has multiple words,
        # try token-AND matching across structured product fields (e.g. 'hepatitis a vaccine'
        # matching 'Inactivated Hepatitis A (Live) Vaccine') before falling back to full-text.
        if not primary_ids and " " in q_norm:
            stop_words = {"the", "of", "for", "and", "with", "in", "to", "by", "on", "tablet", "tablets", "capsule", "capsules", "injection", "syrup", "drug", "drugs", "new"}
            tokens = [t for t in q_norm.split() if len(t) >= 2 or t in ("a", "b", "c", "d", "e", "k")]
            sig_tokens = [t for t in tokens if t not in stop_words] or tokens
            if len(sig_tokens) >= 2:
                and_clauses = " AND ".join(
                    "(LOWER(COALESCE(drug_name,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(brand_name,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(active_ingredients_text,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(fdc_composition,'')) LIKE '%' || ? || '%' "
                    "OR LOWER(COALESCE(manufacturer_name,'')) LIKE '%' || ? || '%')"
                    for _ in sig_tokens
                )
                and_params: list[str] = []
                for t in sig_tokens:
                    and_params.extend([t, t, t, t, t])
                token_pats = [re.compile(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", flags=re.I) for t in sig_tokens]
                for r in conn.execute(
                    f"""
                    SELECT id, drug_name, brand_name, active_ingredients_text, fdc_composition, manufacturer_name
                    FROM decisions
                    WHERE {and_clauses}
                    """,
                    and_params,
                ).fetchall():
                    subj_text = norm_text(
                        f"{r['drug_name'] or ''} {r['brand_name'] or ''} "
                        f"{r['active_ingredients_text'] or ''} {r['fdc_composition'] or ''} {r['manufacturer_name'] or ''}"
                    )
                    if all(pat.search(subj_text) for pat in token_pats):
                        primary_ids.append(int(r["id"]))

        if primary_ids:
            merged_ids = list(dict.fromkeys(primary_ids))
            rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=merged_ids)
            for r in rows:
                r["match_category"] = "subject_match"
                r["match_label"] = "Drug / Subject Match"
        else:
            # Fallback to full-text only when zero direct subject matches exist
            fts_ids = self._fts_decision_ids(conn, parsed.original_query)
            like_ids = [
                int(r["id"])
                for r in conn.execute(
                    """
                    SELECT id FROM decisions
                    WHERE LOWER(COALESCE(proposal_description,'')) LIKE '%' || ? || '%'
                       OR LOWER(COALESCE(exact_recommendation,'')) LIKE '%' || ? || '%'
                    """,
                    [q_norm, q_norm],
                ).fetchall()
            ]
            merged_ids = list(dict.fromkeys(fts_ids + like_ids))
            rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=merged_ids)
            for r in rows:
                r["match_category"] = "full_text"
                r["match_label"] = "Mentioned in Record"
        rows = _sort_decisions(rows, sort)
        return self._build_response(
            query=parsed.original_query,
            mode=mode,
            effective_mode="drug_and_text",
            results=rows[offset : offset + limit],
            total=len(rows),
            parsed=parsed,
            sort=sort,
            identified_ingredients=[parsed.original_query],
        )

    def _search_manufacturer(
        self,
        conn: sqlite3.Connection,
        query: str,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        q_raw = (query or "").strip()
        qn = norm_text(q_raw)
        # Match canonical manufacturers, normalized keys, or validated manufacturer aliases
        mfr_ids = [
            int(r["id"])
            for r in conn.execute(
                """
                SELECT DISTINCT m.id
                FROM manufacturers m
                LEFT JOIN manufacturer_aliases ma ON ma.manufacturer_id = m.id
                WHERE COALESCE(m.entity_status, 'valid') = 'valid'
                  AND (
                      LOWER(m.canonical_name) LIKE '%' || LOWER(?) || '%'
                      OR LOWER(COALESCE(m.normalized_key, '')) LIKE '%' || ? || '%'
                      OR LOWER(COALESCE(ma.alias_name, '')) LIKE '%' || LOWER(?) || '%'
                      OR LOWER(COALESCE(ma.normalized_alias, '')) LIKE '%' || ? || '%'
                  )
                """,
                (q_raw, qn, q_raw, qn),
            ).fetchall()
        ]
        # Fuzzy fallback for manufacturer spelling variations
        if not mfr_ids:
            all_mfrs = conn.execute(
                "SELECT id, canonical_name FROM manufacturers WHERE COALESCE(entity_status, 'valid') = 'valid'"
            ).fetchall()
            for m in all_mfrs:
                if fuzz.partial_ratio(qn, norm_text(m["canonical_name"])) >= 82:
                    mfr_ids.append(int(m["id"]))

        dec_ids = [
            int(r["id"])
            for r in conn.execute(
                f"""
                SELECT id FROM decisions
                WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision'
                  AND (
                      LOWER(COALESCE(manufacturer_name,'')) LIKE '%' || LOWER(?) || '%'
                      {'OR manufacturer_id IN (' + ','.join('?' for _ in mfr_ids) + ')' if mfr_ids else ''}
                  )
                """,
                [q_raw, *mfr_ids],
            ).fetchall()
        ]
        rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=dec_ids)
        for r in rows:
            r["match_category"] = "manufacturer"
            r["match_label"] = "Manufacturer Match"
        rows = _sort_decisions(rows, sort)
        return self._build_response(query, "manufacturer", "manufacturer", rows[offset : offset + limit], len(rows), None, sort)

    def _search_brand(
        self,
        conn: sqlite3.Connection,
        query: str,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        qn = norm_text(query)
        dec_ids = [
            int(r["id"])
            for r in conn.execute(
                """
                SELECT id FROM decisions
                WHERE LOWER(COALESCE(brand_name,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(drug_name,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(exact_recommendation,'')) LIKE '%' || ? || '%'
                """,
                (qn, qn, qn),
            ).fetchall()
        ]
        rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=dec_ids)
        for r in rows:
            r["match_category"] = "brand"
            r["match_label"] = "Brand Match"
        rows = _sort_decisions(rows, sort)
        return self._build_response(query, "brand", "brand", rows[offset : offset + limit], len(rows), None, sort)

    def _search_committee(
        self,
        conn: sqlite3.Connection,
        query: str,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        qn = norm_text(query)
        dec_ids = [
            int(r["id"])
            for r in conn.execute(
                """
                SELECT d.id FROM decisions d
                LEFT JOIN committees c ON c.id = d.committee_id
                WHERE LOWER(COALESCE(d.committee_name,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(c.code,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(d.subdivision_name,'')) LIKE '%' || ? || '%'
                """,
                (qn, qn, qn),
            ).fetchall()
        ]
        rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=dec_ids)
        rows = _sort_decisions(rows, sort)
        return self._build_response(query, "committee", "committee", rows[offset : offset + limit], len(rows), None, sort)

    def _search_application_number(
        self,
        conn: sqlite3.Connection,
        query: str,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        qn = query.strip().lower()
        dec_ids = [
            int(r["id"])
            for r in conn.execute(
                """
                SELECT id FROM decisions
                WHERE LOWER(COALESCE(application_number,'')) LIKE '%' || ? || '%'
                   OR LOWER(COALESCE(source_raw_text,'')) LIKE '%' || ? || '%'
                """,
                (qn, qn),
            ).fetchall()
        ]
        rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=dec_ids)
        rows = _sort_decisions(rows, sort)
        return self._build_response(query, "application_number", "application_number", rows[offset : offset + limit], len(rows), None, sort)

    def _search_full_text(
        self,
        conn: sqlite3.Connection,
        query: str,
        filters: dict[str, str | None],
        sort: str,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        fts_ids = self._fts_decision_ids(conn, query)
        rows = self._query_filtered_decisions(conn, filters=filters, decision_ids=fts_ids)
        for r in rows:
            r["match_category"] = "full_text"
            r["match_label"] = "Full-Text Match"
        rows = _sort_decisions(rows, sort)
        return self._build_response(query, "full_text", "full_text", rows[offset : offset + limit], len(rows), None, sort)

    def _fts_decision_ids(self, conn: sqlite3.Connection, query: str) -> list[int]:
        fts_q = _sanitize_fts_query(query)
        if not fts_q:
            return []
        try:
            rows = conn.execute(
                "SELECT rowid FROM decisions_fts WHERE decisions_fts MATCH ? ORDER BY bm25(decisions_fts) LIMIT 500",
                (fts_q,),
            ).fetchall()
            return [int(r["rowid"]) for r in rows]
        except sqlite3.OperationalError:
            return []

    def _find_unextracted_doc_matches(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Surface discovered-but-unextracted CDSCO PDFs whose title mentions the query so users can extract on demand."""
        q = (query or "").strip()
        if len(q) < 3 or "+" in q or "," in q:
            return []
        with self.db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT d.id, d.title, d.meeting_date, d.source_url, d.processing_status,
                       c.code AS committee_code, c.name AS committee_name, s.name AS subdivision_name
                FROM documents d
                LEFT JOIN committees c ON c.id = d.committee_id
                LEFT JOIN committee_subdivisions s ON s.id = d.subdivision_id
                WHERE d.processing_status != 'extracted'
                  AND LOWER(d.title) LIKE '%' || LOWER(?) || '%'
                ORDER BY d.meeting_date DESC
                LIMIT ?
                """,
                (q, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def _build_response(
        self,
        query: str,
        mode: str,
        effective_mode: str,
        results: list[dict[str, Any]],
        total: int,
        parsed: ParsedIngredientQuery | None,
        sort: str,
        message: str | None = None,
        categories: dict[str, Any] | None = None,
        fdc_groups: dict[str, Any] | None = None,
        identified_ingredients: list[str] | None = None,
    ) -> dict[str, Any]:
        ext = build_external_search_links(query, identified_ingredients)
        no_results = total == 0 and bool(query)
        unextracted = self._find_unextracted_doc_matches(query) if query else []
        return {
            "status": "ok",
            "query": query,
            "mode": mode,
            "effective_mode": effective_mode,
            "sort": sort,
            "total": total,
            "results": results,
            "parsed_query": parsed.to_dict() if parsed else None,
            "requires_confirmation": False,
            "duplicate_warnings": parsed.duplicate_warnings if parsed else [],
            "message": message or (NO_RESULT_PRIMARY_NOTICE if no_results else f"Found {total} matching record(s)."),
            "no_result_notice": NO_RESULT_PRIMARY_NOTICE if no_results else None,
            "no_result_disclaimer": NO_RESULT_LEGAL_DISCLAIMER if no_results else None,
            "categories": categories or {},
            "fdc_groups": fdc_groups or {},
            "unextracted_document_matches": unextracted,
            "external_search": ext,
        }

    def search_drugs(
        self,
        query: str = "",
        mode: str = "auto",
        committee: str | None = None,
        subdivision: str | None = None,
        manufacturer: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        classification: str | None = None,
        proposal_type: str | None = None,
        verification_status: str | None = None,
        data_layer: str | None = None,
        intended_use: str | None = None,
        drug_type: str | None = None,
        sort: str = "newest",
        confirm_normalized: bool = False,
        limit: int = 60,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Drug-centric search returning consolidated Unique Drug Cards (1 unique drug/FDC = 1 card).

        Strictly preserves all FDC ingredient matching rules (A+B+C NEVER returns A+B),
        order independence (Sulbactam + Ceftriaxone == Ceftriaxone + Sulbactam), and
        exact vs. related/superset separation.
        """
        clean_q = (query or "").strip()
        has_narrowing_filters = any(
            bool(v and str(v).strip() and str(v).strip().lower() not in ("all", "any"))
            for v in (
                committee,
                subdivision,
                manufacturer,
                date_from,
                date_to,
                classification,
                proposal_type,
                verification_status,
                data_layer,
                intended_use,
            )
        )

        # Fast-path browse when no query text AND no record-level filters beyond drug_type/intended_use
        if not clean_q and not any(
            bool(v)
            for v in (
                committee,
                subdivision,
                manufacturer,
                date_from,
                date_to,
                classification,
                proposal_type,
                verification_status,
                data_layer,
            )
        ):
            return self._browse_canonical_drugs(
                intended_use=intended_use,
                drug_type=drug_type,
                sort=sort,
                limit=limit,
                offset=offset,
            )

        # Run full deterministic decision-level retrieval (preserving strict FDC & synonym rules)
        dec_res = self.search(
            query=clean_q,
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
            limit=5000,
            offset=0,
        )

        if dec_res.get("status") == "confirmation_required":
            return {
                **dec_res,
                "exact_drugs": [],
                "related_drugs": [],
                "drugs": [],
                "unmapped_records": [],
                "unique_drug_count": 0,
                "exact_drug_count": 0,
                "related_drug_count": 0,
                "total_regulatory_records": 0,
                "exact_regulatory_records": 0,
                "related_regulatory_records": 0,
                "summary_headline": dec_res.get("message") or "Confirmation required",
            }

        eff_mode = dec_res.get("effective_mode") or "drug"
        matched_rows: list[dict[str, Any]] = dec_res.get("results") or []

        # Group decisions by canonical_drug_id, tracking exact vs. related match bucket
        exact_groups: dict[int, list[dict[str, Any]]] = {}
        related_groups: dict[int, list[dict[str, Any]]] = {}
        group_labels: dict[int, str] = {}
        unmapped_records: list[dict[str, Any]] = []

        for r in matched_rows:
            cid = r.get("canonical_drug_id") or r.get("resolved_canonical_drug_id") or r.get("drug_id")
            if not cid:
                unmapped_records.append(r)
                continue
            cid_int = int(cid)
            mcat = r.get("match_category") or ""

            is_related = False
            if eff_mode == "strict_fdc":
                if mcat in ("superset_plus_one", "superset_plus_multiple"):
                    is_related = True
            elif eff_mode == "single_ingredient":
                if mcat in ("fdc_containing_ingredient", "related_chemical_form") or bool(r.get("canonical_is_fdc")):
                    is_related = True

            if is_related:
                if cid_int not in exact_groups:
                    related_groups.setdefault(cid_int, []).append(r)
                    group_labels.setdefault(cid_int, r.get("match_label") or "Related Combination")
                else:
                    exact_groups[cid_int].append(r)
            else:
                if cid_int in related_groups:
                    exact_groups.setdefault(cid_int, []).extend(related_groups.pop(cid_int))
                exact_groups.setdefault(cid_int, []).append(r)
                group_labels[cid_int] = r.get("match_label") or "Exact Match"

        all_drug_ids = list(exact_groups.keys()) + list(related_groups.keys())
        drug_rows_map: dict[int, dict[str, Any]] = {}
        if all_drug_ids:
            with self.db.read_connection() as conn:
                ph = ",".join("?" for _ in all_drug_ids)
                for dr in conn.execute(f"SELECT * FROM drugs WHERE id IN ({ph})", all_drug_ids).fetchall():
                    drug_rows_map[int(dr["id"])] = dict(dr)

                # When no narrowing record filter is active, ensure every matched canonical drug card
                # includes ALL decisions linked to that canonical drug so status badges & totals are complete
                if not has_narrowing_filters:
                    for did in all_drug_ids:
                        full_decs = [
                            dict(x)
                            for x in conn.execute(
                                """
                                SELECT d.*, c.code AS committee_code,
                                       m.canonical_name AS manufacturer_canonical
                                FROM decisions d
                                LEFT JOIN committees c ON c.id = d.committee_id
                                LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
                                WHERE d.canonical_drug_id = ?
                                   OR (d.canonical_drug_id IS NULL AND d.drug_id = ?)
                                """,
                                (did, did),
                            ).fetchall()
                        ]
                        if full_decs:
                            if did in exact_groups:
                                exact_groups[did] = full_decs
                            elif did in related_groups:
                                related_groups[did] = full_decs

        def _sort_cards(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if sort == "oldest":
                return sorted(cards, key=lambda c: (c.get("earliest_event_date") or "9999", c["canonical_name"]))
            if sort == "alpha":
                return sorted(cards, key=lambda c: (c["canonical_name"] or "").lower())
            if sort == "records":
                return sorted(cards, key=lambda c: (-c["total_records"], c["canonical_name"]))
            # Default newest: official approvals & higher record counts & latest date first
            return sorted(
                cards,
                key=lambda c: (
                    c.get("latest_event_date") or "",
                    c.get("total_records") or 0,
                    c.get("canonical_name") or "",
                ),
                reverse=True,
            )

        exact_cards: list[dict[str, Any]] = []
        for did, decs in exact_groups.items():
            drow = drug_rows_map.get(did)
            if not drow:
                continue
            exact_cards.append(build_drug_card(drow, decs, match_type="exact", match_label=group_labels.get(did, "Exact Match")))

        related_cards: list[dict[str, Any]] = []
        for did, decs in related_groups.items():
            drow = drug_rows_map.get(did)
            if not drow:
                continue
            related_cards.append(build_drug_card(drow, decs, match_type="related", match_label=group_labels.get(did, "Related Combination")))

        exact_cards = _sort_cards(exact_cards)
        related_cards = _sort_cards(related_cards)
        combined_cards = exact_cards + related_cards

        exact_rec_cnt = sum(c["total_records"] for c in exact_cards)
        related_rec_cnt = sum(c["total_records"] for c in related_cards)
        total_rec_cnt = exact_rec_cnt + related_rec_cnt

        # Clean summary headline matching Section 3 (e.g. "1 unique combination · 4 regulatory records")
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
                headline = "0 matching combinations found"
        else:
            unit = "unique drug / combination" if len(combined_cards) == 1 else "unique drugs & combinations"
            headline = f"{len(combined_cards)} {unit} · {total_rec_cnt} regulatory record{'s' if total_rec_cnt != 1 else ''}"

        no_results = len(combined_cards) == 0 and len(unmapped_records) == 0 and bool(clean_q)

        return {
            "status": "ok",
            "query": clean_q,
            "mode": mode,
            "effective_mode": eff_mode,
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
            "unmapped_records_count": len(unmapped_records),
            "unmapped_records": unmapped_records[:25],
            "parsed_query": dec_res.get("parsed_query"),
            "requires_confirmation": False,
            "duplicate_warnings": dec_res.get("duplicate_warnings") or [],
            "message": NO_RESULT_PRIMARY_NOTICE if no_results else headline,
            "no_result_notice": NO_RESULT_PRIMARY_NOTICE if no_results else None,
            "no_result_disclaimer": NO_RESULT_LEGAL_DISCLAIMER if no_results else None,
            "unextracted_document_matches": dec_res.get("unextracted_document_matches") or [],
            "external_search": dec_res.get("external_search"),
        }

    def _browse_canonical_drugs(
        self,
        intended_use: str | None = None,
        drug_type: str | None = None,
        sort: str = "newest",
        limit: int = 60,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Fast canonical drug directory browse for empty-query Drugs & FDCs view."""
        where = ["stable_uid IS NOT NULL", "COALESCE(total_records, 0) > 0"]
        params: list[Any] = []

        dt = (drug_type or "").strip().lower()
        if dt in ("single", "single_salt", "single_ingredient"):
            where.append("is_fdc = 0")
        elif dt == "fdc":
            where.append("is_fdc = 1")

        iu = (intended_use or "").strip().upper()
        if iu and iu not in ("ALL", "ANY"):
            if iu == "HUMAN":
                where.append("UPPER(COALESCE(intended_use_summary, 'UNSPECIFIED')) IN ('HUMAN', 'HUMAN_AND_VETERINARY')")
            elif iu == "VETERINARY":
                where.append("UPPER(COALESCE(intended_use_summary, 'UNSPECIFIED')) IN ('VETERINARY', 'HUMAN_AND_VETERINARY')")
            else:
                where.append("UPPER(COALESCE(intended_use_summary, 'UNSPECIFIED')) = ?")
                params.append(iu)

        if sort == "alpha":
            order_sql = "LOWER(canonical_name) ASC"
        elif sort == "oldest":
            order_sql = "CASE WHEN earliest_event_date IS NULL OR earliest_event_date = '' THEN 1 ELSE 0 END, earliest_event_date ASC, total_records DESC"
        elif sort == "records":
            order_sql = "total_records DESC, LOWER(canonical_name) ASC"
        else:
            order_sql = "CASE WHEN latest_event_date IS NULL OR latest_event_date = '' THEN 1 ELSE 0 END, latest_event_date DESC, total_records DESC"

        with self.db.read_connection() as conn:
            totals_row = conn.execute(
                f"SELECT COUNT(*) AS cnt, COALESCE(SUM(total_records), 0) AS recs FROM drugs WHERE {' AND '.join(where)}",
                params,
            ).fetchone()
            total_drugs = int(totals_row["cnt"] or 0)
            total_recs = int(totals_row["recs"] or 0)

            rows = conn.execute(
                f"SELECT * FROM drugs WHERE {' AND '.join(where)} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

            cards: list[dict[str, Any]] = []
            for dr in rows:
                d = dict(dr)
                badges = []
                try:
                    badges = json.loads(d["status_badges_json"]) if d.get("status_badges_json") else []
                except Exception:
                    badges = []
                salts = []
                try:
                    salts = json.loads(d["salt_forms_json"]) if d.get("salt_forms_json") else []
                except Exception:
                    salts = []
                ing_count = int(d.get("ingredient_count") or 1)
                is_fdc = bool(d.get("is_fdc")) or ing_count >= 2
                cards.append(
                    {
                        "drug_id": int(d["id"]),
                        "stable_uid": d.get("stable_uid") or f"CDSCO-DRUG-{int(d['id']):06d}",
                        "canonical_name": d.get("canonical_name") or "Unnamed Drug",
                        "composition_signature": d.get("composition_signature") or "",
                        "is_fdc": is_fdc,
                        "drug_type": "FDC" if is_fdc else "Single Ingredient",
                        "ingredient_count": ing_count,
                        "ingredients": [p.strip() for p in (d.get("canonical_name") or "").split("+") if p.strip()],
                        "match_type": "exact",
                        "match_label": "Canonical Drug",
                        "status_badges": badges,
                        "badge_labels": [b.get("label", "") for b in badges if isinstance(b, dict)],
                        "is_mixed_history": any(isinstance(b, dict) and b.get("label") == "Mixed Regulatory History" for b in badges),
                        "human_status": d.get("human_status") or "No records",
                        "veterinary_status": d.get("veterinary_status") or "No records",
                        "intended_use_summary": d.get("intended_use_summary") or "UNSPECIFIED",
                        "regulatory_summary_note": d.get("regulatory_summary_note") or "",
                        "total_records": int(d.get("total_records") or 0),
                        "official_approval_count": int(d.get("official_approval_count") or 0),
                        "committee_recommendation_count": int(d.get("committee_rec_count") or 0),
                        "rejection_count": int(d.get("rejection_count") or 0),
                        "prohibition_count": int(d.get("prohibition_count") or 0),
                        "restriction_count": int(d.get("restriction_count") or 0),
                        "manufacturer_count": int(d.get("manufacturer_count") or 0),
                        "earliest_event_date": d.get("earliest_event_date"),
                        "latest_event_date": d.get("latest_event_date"),
                        "latest_committee_recommendation": d.get("latest_committee_rec"),
                        "salt_forms": salts,
                        "monograph_url": f"/drugs/{d.get('stable_uid') or d['id']}",
                    }
                )

        headline = f"{total_drugs:,} unique drugs & combinations · {total_recs:,} regulatory records"
        return {
            "status": "ok",
            "query": "",
            "mode": "auto",
            "effective_mode": "browse",
            "sort": sort,
            "unique_drug_count": total_drugs,
            "exact_drug_count": total_drugs,
            "related_drug_count": 0,
            "total_regulatory_records": total_recs,
            "exact_regulatory_records": total_recs,
            "related_regulatory_records": 0,
            "summary_headline": headline,
            "exact_drugs": cards,
            "related_drugs": [],
            "drugs": cards,
            "unmapped_records_count": 0,
            "unmapped_records": [],
            "parsed_query": None,
            "requires_confirmation": False,
            "duplicate_warnings": [],
            "message": headline,
            "no_result_notice": None,
            "no_result_disclaimer": None,
            "unextracted_document_matches": [],
            "external_search": build_external_search_links(""),
        }

    def autocomplete(self, prefix: str, category: str = "all", limit: int = 12) -> list[dict[str, str]]:
        """Autocomplete strictly from actual database entries — never invents suggestions."""
        q = (prefix or "").strip().lower()
        if not q:
            return []
        suggestions: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add(label: str, kind: str, sub: str = "", drug_uid: str | None = None) -> None:
            key = (label.lower(), kind)
            if key not in seen and len(suggestions) < limit:
                seen.add(key)
                item = {"label": label, "type": kind, "detail": sub}
                if drug_uid:
                    item["drug_uid"] = drug_uid
                suggestions.append(item)

        with self.db.read_connection() as conn:
            if category in ("all", "drug", "ingredient"):
                # Prioritize consolidated canonical drugs (1 unique entry per salt/FDC)
                for r in conn.execute(
                    """
                    SELECT stable_uid, canonical_name, is_fdc, total_records
                    FROM drugs
                    WHERE stable_uid IS NOT NULL
                      AND COALESCE(total_records, 0) > 0
                      AND LENGTH(TRIM(canonical_name)) BETWEEN 2 AND 110
                      AND LOWER(canonical_name) LIKE '%' || ? || '%'
                    ORDER BY CASE WHEN LOWER(canonical_name) LIKE ? || '%' THEN 0 ELSE 1 END,
                             total_records DESC, LENGTH(canonical_name) ASC
                    LIMIT ?
                    """,
                    (q, q, limit),
                ):
                    kind_lbl = "FDC" if r["is_fdc"] else "Drug"
                    add(r["canonical_name"], "drug", f"{kind_lbl} · {r['total_records']} rec(s)", drug_uid=r["stable_uid"])

                for r in conn.execute(
                    """
                    SELECT canonical_name, is_salt_form FROM ingredients
                    WHERE LENGTH(TRIM(canonical_name)) <= 110
                      AND LOWER(canonical_name) LIKE '%' || ? || '%'
                    ORDER BY CASE WHEN LOWER(canonical_name) LIKE ? || '%' THEN 0 ELSE 1 END,
                             LENGTH(canonical_name) ASC, canonical_name
                    LIMIT ?
                    """,
                    (q, q, limit),
                ):
                    add(
                        r["canonical_name"],
                        "ingredient",
                        "Salt Form" if r["is_salt_form"] else "Canonical Ingredient",
                    )

                for r in conn.execute(
                    """
                    SELECT a.alias_name, a.alias_type, i.canonical_name
                    FROM ingredient_aliases a
                    JOIN ingredients i ON i.id = a.ingredient_id
                    WHERE a.is_validated = 1 AND LOWER(a.alias_name) LIKE '%' || ? || '%'
                    LIMIT ?
                    """,
                    (q, limit),
                ):
                    add(r["alias_name"], "alias", f"{r['alias_type']} -> {r['canonical_name']}")

            if category in ("all", "manufacturer"):
                for r in conn.execute(
                    """
                    SELECT canonical_name FROM manufacturers
                    WHERE LOWER(canonical_name) LIKE '%' || ? || '%'
                    ORDER BY CASE WHEN LOWER(canonical_name) LIKE ? || '%' THEN 0 ELSE 1 END, canonical_name
                    LIMIT ?
                    """,
                    (q, q, limit),
                ):
                    add(r["canonical_name"], "manufacturer", "Manufacturer / Applicant")

            if category in ("all", "brand"):
                for r in conn.execute(
                    """
                    SELECT DISTINCT brand_name FROM decisions
                    WHERE brand_name IS NOT NULL AND LOWER(brand_name) LIKE '%' || ? || '%'
                    LIMIT ?
                    """,
                    (q, limit),
                ):
                    add(r["brand_name"], "brand", "Brand Name")

            if category in ("all", "committee"):
                for r in conn.execute(
                    """
                    SELECT name, code FROM committees
                    WHERE LOWER(name) LIKE '%' || ? || '%' OR LOWER(code) LIKE '%' || ? || '%'
                    LIMIT ?
                    """,
                    (q, q, limit),
                ):
                    add(r["name"], "committee", r["code"])

            if category in ("all", "application_number"):
                for r in conn.execute(
                    """
                    SELECT DISTINCT application_number FROM decisions
                    WHERE application_number IS NOT NULL AND LOWER(application_number) LIKE '%' || ? || '%'
                    LIMIT ?
                    """,
                    (q, limit),
                ):
                    add(r["application_number"], "application_number", "File / Application No.")

        return suggestions
