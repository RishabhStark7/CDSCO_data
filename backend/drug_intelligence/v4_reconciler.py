"""V4 Post-PDF Reconciliation Engine: Manufacturers, Canonical Drugs, Component Roles,
Intended Use, Regulatory Scope, Status Assessments, Structured Review Queue, and FTS5.

Preserves all original decision IDs, document IDs, source URLs, source_raw_text,
existing drug_id_redirects, user_preferences, sync_history, and manual corrections.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import defaultdict
from typing import Any

from backend.config import APP_VERSION, PARSER_VERSION
from backend.database.db import DatabaseManager
from backend.database.migrations import (
    ensure_v2_schema,
    ensure_v4_schema,
    refresh_single_drug_summary,
)
from backend.drug_intelligence.canonicalizer import (
    CanonicalIngredientResolver,
    extract_formulation_details,
)
from backend.drug_intelligence.dictionary import DICTIONARY_VERSION, seed_v3_ingredient_dictionary
from backend.drug_intelligence.entity_cleanup import (
    audit_and_clean_manufacturers,
    classify_manufacturer_string,
)
from backend.drug_intelligence.manufacturer_normalizer import (
    clean_manufacturer_display,
    compute_manufacturer_family_key,
    consolidate_manufacturers,
)
from backend.drug_intelligence.intended_use import (
    classify_decision_intended_use,
    compute_document_intended_use_summary,
)
from backend.drug_intelligence.regulatory_scope import classify_regulatory_scope
from backend.drug_intelligence.status_aggregator import aggregate_drug_regulatory_status
from backend.search.normalizer import norm_text
from scraper.normalization import normalize_manufacturer


def _upsert_valid_manufacturer(
    conn: sqlite3.Connection,
    raw_name: str,
    role: str | None = None,
) -> int | None:
    """Insert or return a validated manufacturer entity, matching consolidated family aliases."""
    status, reason = classify_manufacturer_string(raw_name)
    if status != "valid":
        return None
    mfr_raw, mfr_canon, mfr_loc = normalize_manufacturer(raw_name)
    display_name = clean_manufacturer_display(mfr_canon or mfr_raw or raw_name)
    nkey = norm_text(display_name)
    if not nkey:
        return None

    # First check exact canonical_name / normalized_key or validated manufacturer_aliases
    row = conn.execute(
        """
        SELECT id FROM manufacturers
        WHERE COALESCE(entity_status, 'valid') = 'valid'
          AND (normalized_key = ? OR LOWER(canonical_name) = LOWER(?))
        LIMIT 1
        """,
        (nkey, display_name),
    ).fetchone()
    if not row:
        row = conn.execute(
            """
            SELECT m.id
            FROM manufacturer_aliases ma
            JOIN manufacturers m ON m.id = ma.manufacturer_id
            WHERE COALESCE(m.entity_status, 'valid') = 'valid'
              AND (ma.normalized_alias = ? OR LOWER(ma.alias_name) = LOWER(?))
            LIMIT 1
            """,
            (nkey, display_name),
        ).fetchone()

    if row:
        mid = int(row["id"])
        conn.execute(
            """
            UPDATE manufacturers
            SET entity_status = 'valid',
                entity_audit_reason = ?,
                normalized_legal_name = COALESCE(NULLIF(normalized_legal_name, ''), ?),
                entity_role = COALESCE(NULLIF(entity_role, ''), ?),
                address_text = COALESCE(NULLIF(address_text, ''), ?)
            WHERE id = ?
            """,
            (reason, display_name, role or "Applicant", mfr_loc, mid),
        )
        return mid

    # Fallback: check if a merged_alias row already holds this normalized_key
    existing_any = conn.execute(
        "SELECT id FROM manufacturers WHERE normalized_key = ? OR LOWER(canonical_name) = LOWER(?) LIMIT 1",
        (nkey, display_name),
    ).fetchone()
    if existing_any:
        mid = int(existing_any["id"])
        conn.execute(
            """
            UPDATE manufacturers
            SET entity_status = 'valid',
                entity_audit_reason = ?,
                normalized_legal_name = COALESCE(NULLIF(normalized_legal_name, ''), ?),
                entity_role = COALESCE(NULLIF(entity_role, ''), ?),
                address_text = COALESCE(NULLIF(address_text, ''), ?)
            WHERE id = ?
            """,
            (reason, display_name, role or "Applicant", mfr_loc, mid),
        )
        return mid

    cur = conn.execute(
        """
        INSERT INTO manufacturers (
            canonical_name, normalized_key, location, entity_status, entity_audit_reason,
            normalized_legal_name, entity_role, address_text
        )
        VALUES (?, ?, ?, 'valid', ?, ?, ?, ?)
        """,
        (display_name, nkey, mfr_loc, reason, display_name, role or "Applicant", mfr_loc),
    )
    return int(cur.lastrowid)


_DEDUP_FORM_CANON: dict[str, str] = {
    "tablet": "tablet", "tablets": "tablet", "tab": "tablet", "tabs": "tablet",
    "film coated tablet": "tablet", "film-coated tablet": "tablet",
    "sugar coated tablet": "tablet", "uncoated tablet": "tablet",
    "chewable tablet": "tablet", "dispersible tablet": "tablet",
    "capsule": "capsule", "capsules": "capsule", "cap": "capsule", "caps": "capsule",
    "softgel capsule": "capsule", "hard gelatin capsule": "capsule",
    "injection": "injection", "injections": "injection", "inj": "injection",
    "solution": "solution", "solutions": "solution", "sol": "solution",
    "ophthalmic solution": "solution", "respirator solution": "solution",
    "suspension": "suspension", "suspensions": "suspension", "susp": "suspension",
    "oral suspension": "suspension", "ophthalmic suspension": "suspension",
    "syrup": "syrup", "syrups": "syrup", "elixir": "syrup",
    "cream": "cream", "creams": "cream",
    "gel": "gel", "gels": "gel",
    "ointment": "ointment", "ointments": "ointment",
    "drops": "drops", "drop": "drops", "eye drops": "drops", "ear drops": "drops",
    "spray": "spray", "sprays": "spray", "nasal spray": "spray",
    "powder": "powder", "powders": "powder",
    "infusion": "infusion", "infusions": "infusion",
    "lotion": "lotion", "lotions": "lotion",
    "patch": "patch", "patches": "patch", "transdermal patch": "patch",
    "inhaler": "inhaler", "inhalation": "inhaler",
    "bulk drug": "bulk", "bulk": "bulk",
}
_DEDUP_DOSE_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|ug|µg|g|gm|kg|ml|l|iu|kiu|miu|%|mmol|meq)\b",
    re.I,
)
_EACH_CONTAINER_RE = re.compile(
    r"\beach\s+(?:\d+(?:\.\d+)?\s*)?(?:ml|l|g|gm|tablet|capsule|ampoule|vial|5\s*ml)\s+contains?\b",
    re.I,
)


def _canon_dedup_form(raw: str | None) -> str:
    n = norm_text(raw or "")
    if not n:
        return ""
    if n in _DEDUP_FORM_CANON:
        return _DEDUP_FORM_CANON[n]
    for tok in n.split():
        if tok in _DEDUP_FORM_CANON:
            return _DEDUP_FORM_CANON[tok]
    return n


def _dedup_dose_signature(strength: str | None, drug_name: str | None) -> tuple[str, ...]:
    cleaned_strength = _EACH_CONTAINER_RE.sub(" ", strength or "")
    src = f"{cleaned_strength} {drug_name or ''}"
    vals: list[str] = []
    for m in _DEDUP_DOSE_RE.finditer(src):
        tok = re.sub(r"\s+", "", m.group(0).lower())
        tok = tok.replace("µg", "mcg").replace("ug", "mcg").replace("gm", "g")
        if tok not in vals:
            vals.append(tok)
    return tuple(sorted(vals))


def _primary_richness_score(r: dict[str, Any]) -> tuple[int, int, int, int, int, int, int]:
    is_manual = 1 if r.get("verification_status") == "Manually Corrected" else 0
    has_pdf = 1 if r.get("local_pdf_path") else 0
    has_ind = 1 if (r.get("indication") or "").strip() else 0
    has_str = 1 if (r.get("strength") or "").strip() else 0
    has_form = 1 if (r.get("dosage_form") or "").strip() else 0
    has_mfr = 1 if r.get("manufacturer_id") else 0
    return (is_manual, has_pdf, has_ind, has_mfr, has_str, has_form, -int(r["id"]))


def deduplicate_decisions(conn: sqlite3.Connection, refresh_drugs: bool = True) -> dict[str, int]:
    """Non-destructively deduplicate overlapping CDSCO regulatory decisions.

    Marks redundant cross-list / cross-document copies with `record_validity = 'duplicate_extraction'`
    and `parent_decision_id = <primary_id>` while preserving original rows and provenance, and
    backfilling missing non-empty metadata (e.g. indication, strength, dosage_form) onto primary.
    Never deduplicates records with differing canonical drugs, approval dates, manufacturers,
    application numbers, dosage forms, or numeric strengths.
    """
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT d.id, d.document_id, c.code AS committee_code, d.canonical_drug_id,
                   d.drug_name, d.meeting_date, d.strength, d.dosage_form, d.route,
                   d.release_characteristics, d.indication, d.manufacturer_id,
                   d.application_number, d.exact_recommendation, d.verification_status,
                   doc.local_pdf_path
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN documents doc ON doc.id = d.document_id
            WHERE COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
            """
        ).fetchall()
    ]

    # Group 1: Official APPROVED_DRUGS duplicates across yearly PDFs, compilations & Drugs@CDSCO
    app_groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    other_groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)

    for r in rows:
        comm = r.get("committee_code") or ""
        cid = r.get("canonical_drug_id")
        dt = (r.get("meeting_date") or "").strip()
        mid = r.get("manufacturer_id") or 0
        app_no = norm_text(r.get("application_number") or "")
        if comm == "APPROVED_DRUGS" and cid and dt:
            fk = _canon_dedup_form(r.get("dosage_form"))
            ds = _dedup_dose_signature(r.get("strength"), r.get("drug_name"))
            app_groups[(int(cid), dt, int(mid), app_no, fk, ds)].append(r)
        else:
            rec_head = norm_text(r.get("exact_recommendation") or "")[:180]
            if not rec_head or rec_head == "recommendation text unavailable.":
                continue
            key = (
                comm,
                int(cid) if cid else 0,
                dt,
                int(mid),
                app_no,
                norm_text(r.get("strength") or "") if comm == "BANNED_DRUGS" else "",
                norm_text(r.get("drug_name") or "") if (not cid or comm == "BANNED_DRUGS") else "",
                rec_head,
            )
            other_groups[key].append(r)

    marked_app = 0
    marked_other = 0
    affected_drug_ids: set[int] = set()

    def _apply_group_dedup(grp: list[dict[str, Any]], reason_label: str) -> int:
        ranked = sorted(grp, key=_primary_richness_score, reverse=True)
        primary = ranked[0]
        pid = int(primary["id"])
        prim_ind = (primary.get("indication") or "").strip()
        prim_str = (primary.get("strength") or "").strip()
        prim_form = (primary.get("dosage_form") or "").strip()
        prim_route = (primary.get("route") or "").strip()
        prim_rel = (primary.get("release_characteristics") or "").strip()

        dups_cnt = 0
        for dup in ranked[1:]:
            if dup.get("verification_status") == "Manually Corrected":
                continue
            did_num = int(dup["id"])
            if primary.get("verification_status") != "Manually Corrected":
                if not prim_ind and (dup.get("indication") or "").strip():
                    prim_ind = str(dup["indication"]).strip()
                if not prim_str and (dup.get("strength") or "").strip():
                    prim_str = str(dup["strength"]).strip()
                if not prim_form and (dup.get("dosage_form") or "").strip():
                    prim_form = str(dup["dosage_form"]).strip()
                if not prim_route and (dup.get("route") or "").strip():
                    prim_route = str(dup["route"]).strip()
                if not prim_rel and (dup.get("release_characteristics") or "").strip():
                    prim_rel = str(dup["release_characteristics"]).strip()

            conn.execute(
                """
                UPDATE decisions
                SET record_validity = 'duplicate_extraction',
                    parent_decision_id = ?,
                    recovery_classification = 'duplicate_extraction',
                    recovery_reason = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (pid, f"{reason_label} (primary decision {pid}).", did_num),
            )
            dups_cnt += 1
            if dup.get("canonical_drug_id"):
                affected_drug_ids.add(int(dup["canonical_drug_id"]))

        if dups_cnt > 0 and primary.get("verification_status") != "Manually Corrected":
            conn.execute(
                """
                UPDATE decisions
                SET indication = COALESCE(NULLIF(indication, ''), ?),
                    strength = COALESCE(NULLIF(strength, ''), ?),
                    dosage_form = COALESCE(NULLIF(dosage_form, ''), ?),
                    route = COALESCE(NULLIF(route, ''), ?),
                    release_characteristics = COALESCE(NULLIF(release_characteristics, ''), ?),
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    prim_ind or None,
                    prim_str or None,
                    prim_form or None,
                    prim_route or None,
                    prim_rel or None,
                    pid,
                ),
            )
            if primary.get("canonical_drug_id"):
                affected_drug_ids.add(int(primary["canonical_drug_id"]))
        return dups_cnt

    for grp in app_groups.values():
        if len(grp) > 1:
            marked_app += _apply_group_dedup(
                grp, "Duplicate approval record across overlapping CDSCO Approved New Drugs lists"
            )

    for grp in other_groups.values():
        if len(grp) > 1:
            marked_other += _apply_group_dedup(
                grp, "Duplicate regulatory record across overlapping CDSCO source documents"
            )

    if refresh_drugs and affected_drug_ids:
        for drug_id in affected_drug_ids:
            refresh_single_drug_summary(conn, drug_id)

    return {
        "approved_drugs_deduped": marked_app,
        "other_committee_deduped": marked_other,
        "total_deduped": marked_app + marked_other,
        "affected_canonical_drugs": len(affected_drug_ids),
    }


def run_v4_reconciliation(db: DatabaseManager) -> dict[str, Any]:
    """Execute full post-PDF V4 reconciliation across manufacturers, drugs, components,
    intended use, regulatory scope, status assessments, review queue, and FTS5 indexes."""
    t0 = time.time()
    summary: dict[str, Any] = {}

    with db.transaction() as conn:
        ensure_v2_schema(conn)
        ensure_v4_schema(conn)
        dict_res = seed_v3_ingredient_dictionary(conn)
        summary["dictionary"] = dict_res

        # ------------------------------------------------------------------
        # 1. Reconcile & Re-link Manufacturers (preserving distinct legal entities)
        # ------------------------------------------------------------------
        print("[V4 Reconcile] Step 1/6: Reconciling manufacturers...", flush=True)
        audit_and_clean_manufacturers(conn)
        mfr_rows = conn.execute(
            """
            SELECT id, manufacturer_id, manufacturer_name, manufacturer_original_raw,
                   manufacturer_role, record_validity
            FROM decisions
            """
        ).fetchall()

        mfr_linked = 0
        mfr_cleared = 0
        for r in mfr_rows:
            dec_id = int(r["id"])
            raw_m = (r["manufacturer_name"] or "").strip()
            validity = r["record_validity"] or "genuine_decision"
            if validity != "genuine_decision":
                if r["manufacturer_id"] is not None:
                    conn.execute("UPDATE decisions SET manufacturer_id = NULL WHERE id = ?", (dec_id,))
                continue
            if not raw_m:
                if r["manufacturer_id"] is not None:
                    conn.execute("UPDATE decisions SET manufacturer_id = NULL WHERE id = ?", (dec_id,))
                continue
            mid = _upsert_valid_manufacturer(conn, raw_m, r["manufacturer_role"])
            if mid is not None:
                if r["manufacturer_id"] != mid:
                    conn.execute(
                        "UPDATE decisions SET manufacturer_id = ?, manufacturer_original_raw = COALESCE(manufacturer_original_raw, ?) WHERE id = ?",
                        (mid, raw_m, dec_id),
                    )
                mfr_linked += 1
            else:
                conn.execute(
                    "UPDATE decisions SET manufacturer_id = NULL, manufacturer_name = NULL, manufacturer_role = 'Unspecified' WHERE id = ?",
                    (dec_id,),
                )
                mfr_cleared += 1

        mfr_audit_post = audit_and_clean_manufacturers(conn)
        mfr_consol = consolidate_manufacturers(conn)
        summary["manufacturers"] = {
            **mfr_audit_post,
            **mfr_consol,
            "decisions_linked_valid_manufacturer": mfr_linked,
            "invalid_manufacturers_cleared": mfr_cleared,
        }

        # ------------------------------------------------------------------
        # 2. Canonical Drug Identity, Component Roles & 3-Signature Resolution
        # ------------------------------------------------------------------
        print("[V4 Reconcile] Step 2/6: Canonicalizing drugs, component roles & signatures...", flush=True)
        resolver = CanonicalIngredientResolver(conn)

        existing_drugs_by_sig: dict[str, int] = {}
        existing_drugs_by_uid: dict[str, int] = {}
        uid_by_drug_id: dict[int, str] = {}
        for dr in conn.execute("SELECT id, stable_uid, composition_signature FROM drugs").fetchall():
            did_i = int(dr["id"])
            if dr["composition_signature"]:
                existing_drugs_by_sig[dr["composition_signature"]] = did_i
            if dr["stable_uid"]:
                existing_drugs_by_uid[dr["stable_uid"]] = did_i
                uid_by_drug_id[did_i] = dr["stable_uid"]

        di_map: dict[int, list[dict[str, Any]]] = {}
        for r in conn.execute(
            """
            SELECT di.decision_id, i.canonical_name
            FROM decision_ingredients di
            JOIN ingredients i ON i.id = di.ingredient_id
            """
        ).fetchall():
            di_map.setdefault(int(r["decision_id"]), []).append({"canonical_name": r["canonical_name"]})

        # Document metadata lookup for intended-use classification
        docs_by_id: dict[int, dict[str, Any]] = {
            int(r["id"]): dict(r)
            for r in conn.execute(
                """
                SELECT d.id, d.title, s.name AS subdivision_name, d.source_url, d.local_pdf_path,
                       c.code AS committee_code, c.name AS committee_name
                FROM documents d
                LEFT JOIN committees c ON c.id = d.committee_id
                LEFT JOIN committee_subdivisions s ON s.id = d.subdivision_id
                """
            ).fetchall()
        }

        # Rebuild decision_components cleanly
        conn.execute("DELETE FROM decision_components")

        all_decs = conn.execute(
            """
            SELECT d.id, d.document_id, d.source_page_number, d.printed_page_number,
                   d.drug_id, d.canonical_drug_id, d.drug_name, d.fdc_composition,
                   d.active_ingredients_text, d.is_fdc, d.manufacturer_name,
                   d.proposal_description, d.exact_recommendation, d.decision_classification,
                   d.proposal_type, d.verified_regulatory_status, d.committee_name,
                   d.subdivision_name, d.meeting_date, d.strength, d.ingredient_ratio,
                   d.dosage_form, d.route, d.release_characteristics, d.indication,
                   d.approval_type, d.record_validity, d.recovery_classification,
                   c.code AS committee_code
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            ORDER BY d.id ASC
            """
        ).fetchall()

        drug_meta_agg: dict[int, dict[str, Any]] = {}
        doc_iu_cats: dict[int, list[str]] = {}
        mapping_counts: dict[str, int] = {}
        validity_counts: dict[str, int] = {}
        scope_counts: dict[str, int] = {}
        intended_counts: dict[str, int] = {}
        comp_role_counts: dict[str, int] = {}
        redirects_added = 0
        unresolved_role_decisions: list[dict[str, Any]] = []

        for r in all_decs:
            d = dict(r)
            dec_id = int(d["id"])
            doc_id = int(d["document_id"]) if d["document_id"] else None
            validity = d.get("record_validity") or "genuine_decision"
            validity_counts[validity] = validity_counts.get(validity, 0) + 1

            scope_type, _ = classify_regulatory_scope(d)
            scope_counts[scope_type] = scope_counts.get(scope_type, 0) + 1

            if validity != "genuine_decision":
                m_status = (
                    "unmapped_missing_name"
                    if validity in ("unresolved_fragment", "empty_placeholder")
                    else "unmapped_non_drug"
                )
                mapping_counts[m_status] = mapping_counts.get(m_status, 0) + 1
                intended_counts["NOT_APPLICABLE"] = intended_counts.get("NOT_APPLICABLE", 0) + 1
                if doc_id:
                    doc_iu_cats.setdefault(doc_id, []).append("NOT_APPLICABLE")
                conn.execute(
                    """
                    UPDATE decisions
                    SET canonical_drug_id = NULL,
                        drug_id = NULL,
                        mapping_status = ?,
                        regulatory_scope_type = ?,
                        intended_use_category = 'NOT_APPLICABLE'
                    WHERE id = ?
                    """,
                    (m_status, scope_type, dec_id),
                )
                continue

            res = resolver.resolve_decision(d, linked_ingredients=di_map.get(dec_id))
            form = extract_formulation_details(d)
            doc_ctx = docs_by_id.get(doc_id) if doc_id else None
            iu_res = classify_decision_intended_use(d, doc_ctx.get("title") if doc_ctx else None)
            iu_cat = iu_res.intended_use_category
            intended_counts[iu_cat] = intended_counts.get(iu_cat, 0) + 1
            if doc_id:
                doc_iu_cats.setdefault(doc_id, []).append(iu_cat)
            mapping_counts[res.mapping_status] = mapping_counts.get(res.mapping_status, 0) + 1

            new_drug_id: int | None = None
            if res.is_drug_entity and res.composition_signature and res.stable_uid and res.canonical_name:
                new_drug_id = (
                    existing_drugs_by_uid.get(res.stable_uid)
                    or existing_drugs_by_sig.get(res.composition_signature)
                )
                if new_drug_id is None:
                    nk = norm_text(res.canonical_name)
                    existing_nk = conn.execute(
                        "SELECT id FROM drugs WHERE normalized_key = ? OR LOWER(canonical_name) = LOWER(?)",
                        (nk, res.canonical_name),
                    ).fetchone()
                    if existing_nk:
                        new_drug_id = int(existing_nk["id"])
                    else:
                        cur = conn.execute(
                            """
                            INSERT INTO drugs (
                                canonical_name, normalized_key, is_fdc, fdc_signature,
                                stable_uid, composition_signature, ingredient_count,
                                active_composition_signature, exact_chemical_signature,
                                published_formulation_signature, has_unresolved_component_roles,
                                entity_verification_tier
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'source_supported')
                            """,
                            (
                                res.canonical_name,
                                nk,
                                1 if res.is_fdc else 0,
                                res.composition_signature if res.is_fdc else None,
                                res.stable_uid,
                                res.composition_signature,
                                res.ingredient_count,
                                res.active_composition_signature,
                                res.exact_chemical_signature,
                                res.published_formulation_signature,
                                1 if res.has_unresolved_component_roles else 0,
                            ),
                        )
                        new_drug_id = int(cur.lastrowid)
                    existing_drugs_by_uid[res.stable_uid] = new_drug_id
                    existing_drugs_by_sig[res.composition_signature] = new_drug_id
                    uid_by_drug_id[new_drug_id] = res.stable_uid

                # Record canonical redirect if previous canonical_drug_id changed
                old_cid = d.get("canonical_drug_id") or d.get("drug_id")
                if old_cid and int(old_cid) != new_drug_id:
                    old_uid = uid_by_drug_id.get(int(old_cid))
                    if old_uid and old_uid != res.stable_uid:
                        cur_redir = conn.execute(
                            """
                            INSERT OR IGNORE INTO drug_id_redirects (old_stable_uid, target_drug_id, reason)
                            VALUES (?, ?, 'V4 canonical drug identity consolidation')
                            """,
                            (old_uid, new_drug_id),
                        )
                        redirects_added += cur_redir.rowcount

                agg = drug_meta_agg.setdefault(
                    new_drug_id,
                    {
                        "canonical_name": res.canonical_name,
                        "stable_uid": res.stable_uid,
                        "composition_signature": res.composition_signature,
                        "active_composition_signature": res.active_composition_signature,
                        "exact_chemical_signature": res.exact_chemical_signature,
                        "published_formulation_signature": res.published_formulation_signature,
                        "is_fdc": 1 if res.is_fdc else 0,
                        "ingredient_count": res.ingredient_count,
                        "has_unresolved_roles": False,
                        "is_ambiguous": False,
                        "mapping_notes": [],
                        "salt_forms": set(),
                        "published_names": set(),
                        "aliases": set(),
                        "doc_pages": {},
                        "formulations": set(),
                        "intended_uses": set(),
                    },
                )
                if res.has_unresolved_component_roles:
                    agg["has_unresolved_roles"] = True
                if res.is_ambiguous:
                    agg["is_ambiguous"] = True
                    if res.mapping_notes and res.mapping_notes not in agg["mapping_notes"]:
                        agg["mapping_notes"].append(res.mapping_notes)
                if iu_cat not in ("NOT_APPLICABLE", "UNSPECIFIED"):
                    agg["intended_uses"].add(iu_cat)
                if d.get("drug_name"):
                    dn = d["drug_name"].strip()[:200]
                    agg["published_names"].add(dn)
                    agg["aliases"].add((dn, "published_name"))
                for sf in res.salt_forms:
                    agg["salt_forms"].add(sf[:180])
                    agg["aliases"].add((sf[:180], "salt_form"))
                form_sig = "|".join(
                    str(form.get(k) or "") for k in ("strength", "dosage_form", "route", "release_characteristics")
                )
                if form_sig.strip("|"):
                    agg["formulations"].add(form_sig)
                if doc_id:
                    pg_set = agg["doc_pages"].setdefault(doc_id, set())
                    if d.get("source_page_number"):
                        pg_set.add(int(d["source_page_number"]))

                # Populate formulation-scoped decision_components
                for comp in res.components:
                    crole = comp["component_role"]
                    comp_role_counts[crole] = comp_role_counts.get(crole, 0) + 1
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO decision_components (
                            decision_id, position, raw_component_name, canonical_component_name,
                            normalized_key, ingredient_id, component_role, role_confidence,
                            role_evidence, role_review_required, observed_salt, strength_text
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            dec_id,
                            int(comp.get("position") or 1),
                            comp["raw_component_name"],
                            comp["canonical_component_name"],
                            comp["normalized_key"],
                            comp.get("ingredient_id"),
                            crole,
                            comp["role_confidence"],
                            comp["role_evidence"],
                            1 if comp["role_review_required"] else 0,
                            comp.get("observed_salt"),
                            comp.get("strength_text"),
                        ),
                    )
                    if comp["role_review_required"]:
                        unresolved_role_decisions.append(
                            {
                                "decision_id": dec_id,
                                "source_page_number": d.get("source_page_number"),
                                "drug_name": d.get("drug_name") or res.canonical_name,
                                "substance_name": comp["canonical_component_name"],
                                "proposed_role": crole,
                                "reason": comp["role_evidence"],
                                "confidence": 0.45 if comp["role_confidence"] == "Low" else 0.65,
                            }
                        )

            conn.execute(
                """
                UPDATE decisions
                SET canonical_drug_id = ?,
                    drug_id = ?,
                    mapping_status = ?,
                    mapping_notes = ?,
                    is_fdc = ?,
                    ingredient_count = ?,
                    active_composition_signature = ?,
                    exact_chemical_signature = ?,
                    published_formulation_signature = ?,
                    strength = COALESCE(NULLIF(strength, ''), ?),
                    ingredient_ratio = COALESCE(NULLIF(ingredient_ratio, ''), ?),
                    dosage_form = COALESCE(NULLIF(dosage_form, ''), ?),
                    route = COALESCE(NULLIF(route, ''), ?),
                    release_characteristics = COALESCE(NULLIF(release_characteristics, ''), ?),
                    indication = COALESCE(NULLIF(indication, ''), ?),
                    approval_type = COALESCE(NULLIF(approval_type, ''), ?),
                    intended_use_category = ?,
                    target_species = ?,
                    intended_use_evidence = ?,
                    intended_use_confidence = ?,
                    regulatory_scope_type = ?
                WHERE id = ?
                """,
                (
                    new_drug_id,
                    new_drug_id,
                    res.mapping_status,
                    res.mapping_notes,
                    1 if res.is_fdc else 0,
                    res.ingredient_count,
                    res.active_composition_signature,
                    res.exact_chemical_signature,
                    res.published_formulation_signature,
                    form.get("strength"),
                    form.get("ingredient_ratio"),
                    form.get("dosage_form"),
                    form.get("route"),
                    form.get("release_characteristics"),
                    form.get("indication"),
                    form.get("approval_type"),
                    iu_cat,
                    iu_res.target_species,
                    iu_res.intended_use_evidence,
                    iu_res.intended_use_confidence,
                    scope_type,
                    dec_id,
                ),
            )

        # Update document intended_use_summary
        for doc_id, cats in doc_iu_cats.items():
            conn.execute(
                "UPDATE documents SET intended_use_summary = ? WHERE id = ?",
                (compute_document_intended_use_summary(cats), doc_id),
            )

        summary["deduplication"] = deduplicate_decisions(conn, refresh_drugs=False)

        # ------------------------------------------------------------------
        # 3 & 4. Update Canonical Drugs, Status Assessments, Aliases & Doc Links
        # ------------------------------------------------------------------
        print(f"[V4 Reconcile] Step 3-4/6: Updating {len(drug_meta_agg)} active canonical drugs & assessments...", flush=True)
        conn.execute("UPDATE drugs SET total_records = 0, has_unresolved_component_roles = 0, updated_at = datetime('now')")
        conn.execute("DELETE FROM drug_aliases")
        conn.execute("DELETE FROM drug_documents")
        conn.execute("DELETE FROM drug_status_assessments")

        decs_by_drug: dict[int, list[dict[str, Any]]] = {}
        for r in conn.execute(
            """
            SELECT d.*, c.code AS committee_code, m.canonical_name AS manufacturer_canonical
            FROM decisions d
            LEFT JOIN committees c ON c.id = d.committee_id
            LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
            WHERE d.canonical_drug_id IS NOT NULL
              AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
            """
        ).fetchall():
            decs_by_drug.setdefault(int(r["canonical_drug_id"]), []).append(dict(r))

        for did, agg in drug_meta_agg.items():
            dlist = decs_by_drug.get(did, [])
            status = aggregate_drug_regulatory_status(dlist)
            iu_set = agg["intended_uses"]
            if "HUMAN_AND_VETERINARY" in iu_set or ("HUMAN" in iu_set and "VETERINARY" in iu_set):
                iu_sum = "HUMAN_AND_VETERINARY"
            elif "VETERINARY" in iu_set:
                iu_sum = "VETERINARY"
            elif "HUMAN" in iu_set:
                iu_sum = "HUMAN"
            else:
                iu_sum = "UNSPECIFIED"

            mfr_set = {
                (x.get("manufacturer_canonical") or x.get("manufacturer_name") or "").strip()
                for x in dlist
                if (x.get("manufacturer_canonical") or x.get("manufacturer_name") or "").strip()
            }

            conn.execute(
                """
                UPDATE drugs
                SET canonical_name = ?,
                    stable_uid = ?,
                    composition_signature = ?,
                    active_composition_signature = ?,
                    exact_chemical_signature = ?,
                    published_formulation_signature = ?,
                    is_fdc = ?,
                    fdc_signature = ?,
                    ingredient_count = ?,
                    salt_forms_json = ?,
                    published_names_json = ?,
                    human_status = ?,
                    veterinary_status = ?,
                    status_badges_json = ?,
                    regulatory_summary_note = ?,
                    total_records = ?,
                    official_approval_count = ?,
                    committee_rec_count = ?,
                    rejection_count = ?,
                    prohibition_count = ?,
                    restriction_count = ?,
                    manufacturer_count = ?,
                    earliest_event_date = ?,
                    latest_event_date = ?,
                    latest_committee_rec = ?,
                    intended_use_summary = ?,
                    is_ambiguous_mapping = ?,
                    mapping_notes = ?,
                    formulation_count = ?,
                    has_unresolved_component_roles = ?,
                    entity_verification_tier = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    agg["canonical_name"],
                    agg["stable_uid"],
                    agg["composition_signature"],
                    agg["active_composition_signature"],
                    agg["exact_chemical_signature"],
                    agg["published_formulation_signature"],
                    agg["is_fdc"],
                    agg["composition_signature"] if agg["is_fdc"] else None,
                    agg["ingredient_count"],
                    json.dumps(sorted(agg["salt_forms"])),
                    json.dumps(sorted(agg["published_names"])[:40]),
                    status["human_status"],
                    status["veterinary_status"],
                    json.dumps(status["badges"]),
                    status["regulatory_summary_note"],
                    status["counts"]["total_records"],
                    status["counts"]["official_approvals"],
                    status["counts"]["committee_recommendations"],
                    status["counts"]["rejections"],
                    status["counts"]["prohibitions"],
                    status["counts"]["restrictions"],
                    len(mfr_set),
                    status["earliest_event_date"],
                    status["latest_event_date"],
                    status["latest_committee_recommendation"],
                    iu_sum,
                    1 if agg["is_ambiguous"] else 0,
                    "; ".join(agg["mapping_notes"]) if agg["mapping_notes"] else None,
                    len(agg["formulations"]),
                    1 if agg["has_unresolved_roles"] else 0,
                    "ambiguous" if (agg["has_unresolved_roles"] or agg["is_ambiguous"]) else "source_supported",
                    did,
                ),
            )

            conn.execute(
                """
                INSERT INTO drug_status_assessments (
                    drug_id, badges_json, dimensions_json, human_status,
                    veterinary_status, regulatory_summary_note, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    did,
                    json.dumps(status["badges"]),
                    json.dumps(status["counts"]),
                    status["human_status"],
                    status["veterinary_status"],
                    status["regulatory_summary_note"],
                ),
            )

            for al_name, al_type in agg["aliases"]:
                ank = norm_text(al_name)
                if ank and ank != norm_text(agg["canonical_name"]):
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO drug_aliases (drug_id, alias_name, normalized_alias, alias_type)
                        VALUES (?, ?, ?, ?)
                        """,
                        (did, al_name, ank, al_type),
                    )
            for doc_id, pg_set in agg["doc_pages"].items():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO drug_documents (drug_id, document_id, record_count, pages_json)
                    VALUES (?, ?, ?, ?)
                    """,
                    (did, doc_id, max(1, len(pg_set)), json.dumps(sorted(pg_set))),
                )

        # ------------------------------------------------------------------
        # 5. Populate Structured Categorized Review Queue (preserving resolved items!)
        # ------------------------------------------------------------------
        print("[V4 Reconcile] Step 5/6: Refreshing structured V4 review queue...", flush=True)
        conn.execute("DELETE FROM review_queue WHERE status = 'pending'")
        rq_counts: dict[str, int] = {}

        def _add_rq(
            dec_id: int,
            category: str,
            reason: str,
            existing_val: str | None,
            proposed_val: str | None,
            proposal_reason: str | None,
            page_no: int | None,
            support_txt: str | None,
            conf: float,
            priority: int = 2,
        ) -> None:
            cur_rq = conn.execute(
                """
                INSERT OR IGNORE INTO review_queue (
                    decision_id, reason, flags_json, priority, status,
                    review_category, existing_value, proposed_value,
                    proposal_reason, source_page_number, supporting_text,
                    confidence, created_at
                )
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    dec_id,
                    reason[:300],
                    json.dumps([category]),
                    priority,
                    category,
                    (existing_val or "")[:400] if existing_val else None,
                    (proposed_val or "")[:400] if proposed_val else None,
                    (proposal_reason or "")[:400] if proposal_reason else None,
                    page_no,
                    (support_txt or "")[:360] if support_txt else None,
                    round(float(conf), 3),
                ),
            )
            if cur_rq.rowcount:
                rq_counts[category] = rq_counts.get(category, 0) + 1

        for ur in unresolved_role_decisions:
            _add_rq(
                ur["decision_id"],
                "unresolved_component_role",
                f"Component '{ur['substance_name']}' in '{ur['drug_name']}' requires regulatory role confirmation.",
                ur["drug_name"],
                f"{ur['substance_name']} -> {ur['proposed_role']}",
                ur["reason"],
                ur["source_page_number"],
                ur["reason"],
                ur["confidence"],
                priority=1,
            )

        for r in conn.execute(
            """
            SELECT d.id, d.drug_name, dr.canonical_name AS canon_name, d.mapping_notes,
                   d.source_page_number, d.proposal_description, d.is_fdc
            FROM decisions d
            LEFT JOIN drugs dr ON dr.id = d.canonical_drug_id
            WHERE COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
              AND d.mapping_status = 'ambiguous'
            """
        ).fetchall():
            cat = "ambiguous_fdc_composition" if r["is_fdc"] else "ambiguous_drug_identity"
            _add_rq(
                int(r["id"]),
                cat,
                r["mapping_notes"] or "Ambiguous canonical drug resolution requires reviewer verification.",
                r["drug_name"],
                r["canon_name"],
                r["mapping_notes"],
                r["source_page_number"],
                r["proposal_description"],
                0.55,
                priority=1,
            )

        for r in conn.execute(
            """
            SELECT id, recovery_reason, source_page_number, exact_recommendation
            FROM decisions
            WHERE record_validity = 'unresolved_fragment'
            """
        ).fetchall():
            _add_rq(
                int(r["id"]),
                "incomplete_pdf_extraction",
                r["recovery_reason"] or "Record remains unresolved after full V4 PDF layout audit.",
                None,
                None,
                r["recovery_reason"],
                r["source_page_number"],
                r["exact_recommendation"],
                0.25,
                priority=2,
            )

        for r in conn.execute(
            """
            SELECT id, drug_name, intended_use_category, source_page_number, proposal_description
            FROM decisions
            WHERE COALESCE(record_validity, 'genuine_decision') = 'genuine_decision'
              AND canonical_drug_id IS NOT NULL
              AND intended_use_category = 'UNSPECIFIED'
            LIMIT 1500
            """
        ).fetchall():
            _add_rq(
                int(r["id"]),
                "uncertain_intended_use",
                "Human vs Veterinary intended use not explicitly stated in source document.",
                "UNSPECIFIED",
                "HUMAN (verify against source PDF)",
                "No explicit human or veterinary species keyword detected in document title or recommendation.",
                r["source_page_number"],
                r["proposal_description"],
                0.50,
                priority=3,
            )

        # ------------------------------------------------------------------
        # 6. Rebuild FTS5 Indexes & Record V4 Schema Version
        # ------------------------------------------------------------------
        print("[V4 Reconcile] Step 6/6: Rebuilding FTS5 indexes...", flush=True)
        for fts_tbl in ("decisions_fts", "documents_fts", "drugs_fts", "manufacturers_fts"):
            try:
                conn.execute(f"INSERT INTO {fts_tbl}({fts_tbl}) VALUES('rebuild')")
            except sqlite3.OperationalError:
                pass

        conn.execute(
            """
            INSERT INTO database_versions (schema_version, shared_dataset_version, last_incremental_seq, notes)
            VALUES ('4.0.0', ?, 0, 'CDSCO RegIntel V4 Complete Historical Audit & Reconciliation')
            """,
            (f"v{APP_VERSION}",),
        )

        active_drugs = conn.execute(
            "SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0"
        ).fetchone()[0]
        active_single = conn.execute(
            "SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0 AND is_fdc = 0"
        ).fetchone()[0]
        active_fdc = conn.execute(
            "SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0 AND is_fdc = 1"
        ).fetchone()[0]
        total_redirects = conn.execute("SELECT COUNT(*) FROM drug_id_redirects").fetchone()[0]

    summary.update(
        {
            "app_version": APP_VERSION,
            "parser_version": PARSER_VERSION,
            "dictionary_version": DICTIONARY_VERSION,
            "active_canonical_drugs": active_drugs,
            "active_single_ingredient": active_single,
            "active_fdc": active_fdc,
            "redirects_added": redirects_added,
            "total_redirects": total_redirects,
            "record_validity_counts": validity_counts,
            "mapping_status_counts": mapping_counts,
            "regulatory_scope_counts": scope_counts,
            "intended_use_counts": intended_counts,
            "component_role_counts": comp_role_counts,
            "review_queue_pending_by_category": rq_counts,
            "elapsed_seconds": round(time.time() - t0, 2),
        }
    )
    return summary
