"""Non-Destructive Database Migration (v1 -> v2 Drug-Centric Layer), Backup, Rollback & Full Backfill.

Safety guarantees:
1. Always supports consistent SQLite online backup before mutating any live database.
2. Never deletes or overwrites original regulatory decisions, source wording, or documents.
3. Idempotent schema extension (safe to run repeatedly on fresh or existing databases).
4. Reconciles pre- and post-migration counts for complete auditability.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.database.schema import SCHEMA_VERSION
from backend.drug_intelligence.canonicalizer import (
    CanonicalIngredientResolver,
    extract_formulation_details,
)
from backend.drug_intelligence.intended_use import (
    classify_decision_intended_use,
    compute_document_intended_use_summary,
)
from backend.drug_intelligence.status_aggregator import aggregate_drug_regulatory_status
from backend.search.normalizer import norm_text


_DRUGS_V2_COLUMNS: list[tuple[str, str]] = [
    ("stable_uid", "TEXT"),
    ("composition_signature", "TEXT"),
    ("synonyms_json", "TEXT"),
    ("salt_forms_json", "TEXT"),
    ("published_names_json", "TEXT"),
    ("human_status", "TEXT"),
    ("veterinary_status", "TEXT"),
    ("status_badges_json", "TEXT"),
    ("regulatory_summary_note", "TEXT"),
    ("total_records", "INTEGER NOT NULL DEFAULT 0"),
    ("official_approval_count", "INTEGER NOT NULL DEFAULT 0"),
    ("committee_rec_count", "INTEGER NOT NULL DEFAULT 0"),
    ("rejection_count", "INTEGER NOT NULL DEFAULT 0"),
    ("prohibition_count", "INTEGER NOT NULL DEFAULT 0"),
    ("restriction_count", "INTEGER NOT NULL DEFAULT 0"),
    ("manufacturer_count", "INTEGER NOT NULL DEFAULT 0"),
    ("earliest_event_date", "TEXT"),
    ("latest_event_date", "TEXT"),
    ("latest_committee_rec", "TEXT"),
    ("intended_use_summary", "TEXT NOT NULL DEFAULT 'UNSPECIFIED'"),
    ("is_ambiguous_mapping", "INTEGER NOT NULL DEFAULT 0"),
    ("mapping_notes", "TEXT"),
    ("updated_at", "TEXT"),
]

_DECISIONS_V2_COLUMNS: list[tuple[str, str]] = [
    ("canonical_drug_id", "INTEGER REFERENCES drugs(id)"),
    ("ingredient_ratio", "TEXT"),
    ("release_characteristics", "TEXT"),
    ("indication", "TEXT"),
    ("approval_type", "TEXT"),
    ("intended_use_category", "TEXT NOT NULL DEFAULT 'UNSPECIFIED'"),
    ("target_species", "TEXT"),
    ("intended_use_evidence", "TEXT"),
    ("intended_use_source_page", "INTEGER"),
    ("intended_use_confidence", "TEXT NOT NULL DEFAULT 'Low'"),
    ("intended_use_verification_status", "TEXT NOT NULL DEFAULT 'Unverified'"),
    ("mapping_status", "TEXT NOT NULL DEFAULT 'mapped'"),
    ("mapping_notes", "TEXT"),
    ("recovery_classification", "TEXT"),
    ("parent_decision_id", "INTEGER REFERENCES decisions(id)"),
]

_MANUFACTURERS_V3_COLUMNS: list[tuple[str, str]] = [
    ("entity_status", "TEXT NOT NULL DEFAULT 'valid'"),
    ("entity_audit_reason", "TEXT"),
]

_DOCUMENTS_V2_COLUMNS: list[tuple[str, str]] = [
    ("intended_use_summary", "TEXT NOT NULL DEFAULT 'UNSPECIFIED'"),
]

_DECISIONS_V4_COLUMNS: list[tuple[str, str]] = [
    ("record_validity", "TEXT NOT NULL DEFAULT 'genuine_decision'"),
    ("active_composition_signature", "TEXT"),
    ("exact_chemical_signature", "TEXT"),
    ("published_formulation_signature", "TEXT"),
    ("manufacturer_role", "TEXT NOT NULL DEFAULT 'Unspecified'"),
    ("manufacturer_original_raw", "TEXT"),
    ("recovery_reason", "TEXT"),
    ("parser_version", "TEXT"),
    ("printed_page_number", "TEXT"),
    ("regulatory_scope_type", "TEXT"),
]

_DRUGS_V4_COLUMNS: list[tuple[str, str]] = [
    ("active_composition_signature", "TEXT"),
    ("exact_chemical_signature", "TEXT"),
    ("published_formulation_signature", "TEXT"),
    ("formulation_count", "INTEGER NOT NULL DEFAULT 0"),
    ("has_unresolved_component_roles", "INTEGER NOT NULL DEFAULT 0"),
    ("entity_verification_tier", "TEXT NOT NULL DEFAULT 'source_supported'"),
]

_MANUFACTURERS_V4_COLUMNS: list[tuple[str, str]] = [
    ("normalized_legal_name", "TEXT"),
    ("entity_role", "TEXT"),
    ("address_text", "TEXT"),
]

_REVIEW_QUEUE_V4_COLUMNS: list[tuple[str, str]] = [
    ("review_category", "TEXT NOT NULL DEFAULT 'general_review'"),
    ("existing_value", "TEXT"),
    ("proposed_value", "TEXT"),
    ("proposal_reason", "TEXT"),
    ("source_page_number", "INTEGER"),
    ("supporting_text", "TEXT"),
    ("confidence", "REAL DEFAULT 0.5"),
]


def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def ensure_v2_schema(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Idempotently add v2/v3 drug-centric, intended-use, entity-audit, and redirect columns & tables."""
    added: dict[str, list[str]] = {"drugs": [], "decisions": [], "documents": [], "manufacturers": []}

    for table, specs in (
        ("drugs", _DRUGS_V2_COLUMNS),
        ("decisions", _DECISIONS_V2_COLUMNS),
        ("documents", _DOCUMENTS_V2_COLUMNS),
        ("manufacturers", _MANUFACTURERS_V3_COLUMNS),
    ):
        existing = _existing_columns(conn, table)
        for col_name, col_def in specs:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                added[table].append(col_name)

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS drug_aliases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            drug_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
            alias_name TEXT NOT NULL,
            normalized_alias TEXT NOT NULL,
            alias_type TEXT NOT NULL DEFAULT 'published_name',
            source_evidence TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(drug_id, normalized_alias)
        );

        CREATE TABLE IF NOT EXISTS drug_documents (
            drug_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
            document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            record_count INTEGER NOT NULL DEFAULT 0,
            pages_json TEXT,
            PRIMARY KEY (drug_id, document_id)
        );

        CREATE TABLE IF NOT EXISTS drug_status_assessments (
            drug_id INTEGER PRIMARY KEY REFERENCES drugs(id) ON DELETE CASCADE,
            badges_json TEXT NOT NULL,
            dimensions_json TEXT NOT NULL,
            human_status TEXT,
            veterinary_status TEXT,
            regulatory_summary_note TEXT,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS drug_id_redirects (
            old_stable_uid TEXT PRIMARY KEY,
            target_drug_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
            reason TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_drugs_stable_uid ON drugs(stable_uid);
        CREATE INDEX IF NOT EXISTS idx_drugs_comp_sig ON drugs(composition_signature);
        CREATE INDEX IF NOT EXISTS idx_drugs_total_records ON drugs(total_records DESC);
        CREATE INDEX IF NOT EXISTS idx_drug_aliases_norm ON drug_aliases(normalized_alias);
        CREATE INDEX IF NOT EXISTS idx_decisions_canonical_drug ON decisions(canonical_drug_id);
        CREATE INDEX IF NOT EXISTS idx_decisions_intended_use ON decisions(intended_use_category);
        CREATE INDEX IF NOT EXISTS idx_decisions_parent ON decisions(parent_decision_id);
        CREATE INDEX IF NOT EXISTS idx_documents_intended_use ON documents(intended_use_summary);
        CREATE INDEX IF NOT EXISTS idx_manufacturers_status ON manufacturers(entity_status);
        """
    )
    return added


def ensure_v4_schema(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Idempotently add V4 audit, component-role, provenance, scope, and review-queue schema extensions."""
    added = ensure_v2_schema(conn)
    added["review_queue"] = []

    for table, specs in (
        ("decisions", _DECISIONS_V4_COLUMNS),
        ("drugs", _DRUGS_V4_COLUMNS),
        ("manufacturers", _MANUFACTURERS_V4_COLUMNS),
        ("review_queue", _REVIEW_QUEUE_V4_COLUMNS),
    ):
        existing = _existing_columns(conn, table)
        for col_name, col_def in specs:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                added.setdefault(table, []).append(col_name)

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS v4_document_audit_log (
            document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
            file_sha256 TEXT,
            parser_version TEXT NOT NULL,
            audit_status TEXT NOT NULL DEFAULT 'pending', -- pending, completed, failed, skipped_no_pdf
            pages_total INTEGER NOT NULL DEFAULT 0,
            pages_parsed INTEGER NOT NULL DEFAULT 0,
            proposals_reconstructed INTEGER NOT NULL DEFAULT 0,
            decisions_audited INTEGER NOT NULL DEFAULT 0,
            decisions_updated INTEGER NOT NULL DEFAULT 0,
            drug_names_recovered INTEGER NOT NULL DEFAULT 0,
            manufacturers_recovered INTEGER NOT NULL DEFAULT 0,
            recommendations_repaired INTEGER NOT NULL DEFAULT 0,
            artifacts_flagged INTEGER NOT NULL DEFAULT 0,
            continuations_linked INTEGER NOT NULL DEFAULT 0,
            duplicates_flagged INTEGER NOT NULL DEFAULT 0,
            ocr_pages_count INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            started_at TEXT,
            completed_at TEXT,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS v4_page_extraction_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            page_number INTEGER NOT NULL,
            extractor_used TEXT NOT NULL,
            tables_found INTEGER NOT NULL DEFAULT 0,
            rows_reconstructed INTEGER NOT NULL DEFAULT 0,
            used_ocr INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(document_id, page_number)
        );

        CREATE TABLE IF NOT EXISTS decision_components (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            decision_id INTEGER NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 1,
            raw_component_name TEXT NOT NULL,
            canonical_component_name TEXT NOT NULL,
            normalized_key TEXT NOT NULL,
            ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
            component_role TEXT NOT NULL DEFAULT 'ACTIVE_INGREDIENT',
            role_confidence TEXT NOT NULL DEFAULT 'High',
            role_evidence TEXT,
            role_review_required INTEGER NOT NULL DEFAULT 0,
            observed_salt TEXT,
            strength_text TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(decision_id, position, normalized_key)
        );

        CREATE TABLE IF NOT EXISTS field_provenance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            decision_id INTEGER NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
            field_name TEXT NOT NULL,
            extracted_value TEXT,
            source_excerpt TEXT,
            document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
            source_page_number INTEGER,
            printed_page_number TEXT,
            extraction_method TEXT NOT NULL DEFAULT 'v4_layout_reconstructor',
            parser_version TEXT NOT NULL DEFAULT '4.0.0',
            confidence TEXT NOT NULL DEFAULT 'High',
            verification_status TEXT NOT NULL DEFAULT 'Source Validated',
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(decision_id, field_name)
        );

        CREATE TABLE IF NOT EXISTS v4_audit_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_uid TEXT NOT NULL UNIQUE,
            started_at TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at TEXT,
            status TEXT NOT NULL DEFAULT 'running',
            backup_path TEXT,
            parser_version TEXT NOT NULL DEFAULT '4.0.0',
            dictionary_version TEXT NOT NULL DEFAULT '4.0.0',
            documents_total INTEGER NOT NULL DEFAULT 0,
            documents_audited INTEGER NOT NULL DEFAULT 0,
            summary_json TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_decisions_record_validity ON decisions(record_validity);
        CREATE INDEX IF NOT EXISTS idx_decisions_scope_type ON decisions(regulatory_scope_type);
        CREATE INDEX IF NOT EXISTS idx_decisions_active_sig ON decisions(active_composition_signature);
        CREATE INDEX IF NOT EXISTS idx_decisions_pub_sig ON decisions(published_formulation_signature);
        CREATE INDEX IF NOT EXISTS idx_dec_components_dec ON decision_components(decision_id);
        CREATE INDEX IF NOT EXISTS idx_dec_components_role ON decision_components(component_role);
        CREATE INDEX IF NOT EXISTS idx_dec_components_key ON decision_components(normalized_key);
        CREATE INDEX IF NOT EXISTS idx_field_prov_dec ON field_provenance(decision_id);
        CREATE INDEX IF NOT EXISTS idx_v4_doc_audit_status ON v4_document_audit_log(audit_status);
        CREATE INDEX IF NOT EXISTS idx_review_queue_cat ON review_queue(review_category, status);
        """
    )
    return added


def backup_database(db_path: Path | str, tag: str = "pre_v2") -> Path:
    """Create a consistent, self-contained SQLite backup using sqlite3.backup() API."""
    src_path = Path(db_path)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_path = src_path.parent / f"{src_path.name}.backup_{tag}_{ts}"
    src_conn = sqlite3.connect(str(src_path), timeout=30.0)
    dst_conn = sqlite3.connect(str(backup_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return backup_path


def rollback_database(db_path: Path | str, backup_path: Path | str) -> None:
    """Restore the SQLite database from a verified backup file."""
    dst = Path(db_path)
    src = Path(backup_path)
    if not src.exists():
        raise FileNotFoundError(f"Backup file not found: {src}")
    # Remove WAL/SHM sidecars if present before restoring snapshot
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(dst) + suffix)
        if sidecar.exists():
            sidecar.unlink()
    shutil.copy2(src, dst)


def upsert_canonical_drug_entity(
    conn: sqlite3.Connection,
    stable_uid: str,
    canonical_name: str,
    composition_signature: str,
    is_fdc: bool,
    ingredient_count: int,
    canonical_ingredients: list[dict[str, Any]],
    salt_forms: list[str] | None = None,
    published_name: str | None = None,
    is_ambiguous: bool = False,
    mapping_notes: str | None = None,
) -> int:
    """Create or retrieve the canonical drug entity row keyed by stable_uid / composition_signature."""
    row = conn.execute(
        "SELECT id, normalized_key, salt_forms_json, published_names_json FROM drugs WHERE stable_uid = ?",
        (stable_uid,),
    ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT id, normalized_key, salt_forms_json, published_names_json FROM drugs WHERE composition_signature = ?",
            (composition_signature,),
        ).fetchone()
    if row is None:
        # Reuse existing drugs row if its normalized_key matches composition_signature cleanly
        row = conn.execute(
            "SELECT id, normalized_key, salt_forms_json, published_names_json FROM drugs WHERE normalized_key = ?",
            (composition_signature,),
        ).fetchone()

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    fdc_sig = "|".join(
        str(it["ingredient_id"]) for it in canonical_ingredients if it.get("ingredient_id") is not None
    ) or None

    if row is not None:
        drug_id = int(row["id"])
        existing_salts = _parse_json_list(row["salt_forms_json"])
        for s in salt_forms or []:
            if s and s not in existing_salts:
                existing_salts.append(s)
        existing_pubs = _parse_json_list(row["published_names_json"])
        if published_name and published_name not in existing_pubs and len(existing_pubs) < 120:
            existing_pubs.append(published_name)

        conn.execute(
            """
            UPDATE drugs
            SET stable_uid = COALESCE(stable_uid, ?),
                canonical_name = ?,
                composition_signature = ?,
                is_fdc = ?,
                ingredient_count = ?,
                fdc_signature = COALESCE(?, fdc_signature),
                salt_forms_json = ?,
                published_names_json = ?,
                is_ambiguous_mapping = CASE WHEN ? = 1 THEN 1 ELSE is_ambiguous_mapping END,
                mapping_notes = COALESCE(mapping_notes, ?),
                updated_at = ?
            WHERE id = ?
            """,
            (
                stable_uid,
                canonical_name,
                composition_signature,
                1 if is_fdc else 0,
                ingredient_count,
                fdc_sig,
                json.dumps(existing_salts, ensure_ascii=False),
                json.dumps(existing_pubs, ensure_ascii=False),
                1 if is_ambiguous else 0,
                mapping_notes,
                now_iso,
                drug_id,
            ),
        )
    else:
        # Ensure normalized_key is unique even if a legacy row owns the plain string
        nkey = composition_signature
        conflict = conn.execute("SELECT id FROM drugs WHERE normalized_key = ?", (nkey,)).fetchone()
        if conflict is not None:
            nkey = f"canon::{stable_uid.lower()}"

        cur = conn.execute(
            """
            INSERT INTO drugs (
                stable_uid, canonical_name, normalized_key, composition_signature,
                is_fdc, ingredient_count, fdc_signature,
                salt_forms_json, published_names_json,
                is_ambiguous_mapping, mapping_notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stable_uid,
                canonical_name,
                nkey,
                composition_signature,
                1 if is_fdc else 0,
                ingredient_count,
                fdc_sig,
                json.dumps(list(dict.fromkeys(salt_forms or [])), ensure_ascii=False),
                json.dumps([published_name] if published_name else [], ensure_ascii=False),
                1 if is_ambiguous else 0,
                mapping_notes,
                now_iso,
            ),
        )
        drug_id = int(cur.lastrowid)

    # Link canonical ingredients in drug_ingredients
    for pos, it in enumerate(canonical_ingredients, start=1):
        ing_id = it.get("ingredient_id")
        if ing_id is None:
            ing_id = _ensure_base_ingredient(conn, it["canonical_name"])
            it["ingredient_id"] = ing_id
        conn.execute(
            "INSERT OR IGNORE INTO drug_ingredients (drug_id, ingredient_id, position) VALUES (?, ?, ?)",
            (drug_id, int(ing_id), pos),
        )

    # Record aliases
    if published_name and norm_text(published_name) != norm_text(canonical_name):
        conn.execute(
            """
            INSERT OR IGNORE INTO drug_aliases (drug_id, alias_name, normalized_alias, alias_type, source_evidence)
            VALUES (?, ?, ?, 'published_name', 'Published in CDSCO regulatory record')
            """,
            (drug_id, published_name[:260], norm_text(published_name)[:260]),
        )
    for sf in salt_forms or []:
        if sf:
            conn.execute(
                """
                INSERT OR IGNORE INTO drug_aliases (drug_id, alias_name, normalized_alias, alias_type, source_evidence)
                VALUES (?, ?, ?, 'salt_form', 'Salt form observed in CDSCO record')
                """,
                (drug_id, sf[:200], norm_text(sf)[:200]),
            )

    return drug_id


def _ensure_base_ingredient(conn: sqlite3.Connection, canonical_name: str) -> int:
    nkey = norm_text(canonical_name)
    row = conn.execute("SELECT id FROM ingredients WHERE normalized_key = ?", (nkey,)).fetchone()
    if row:
        return int(row["id"])
    row = conn.execute("SELECT id FROM ingredients WHERE canonical_name = ?", (canonical_name,)).fetchone()
    if row:
        return int(row["id"])
    conn.execute(
        "INSERT OR IGNORE INTO ingredients (canonical_name, normalized_key, is_salt_form) VALUES (?, ?, 0)",
        (canonical_name, nkey),
    )
    row = conn.execute("SELECT id FROM ingredients WHERE normalized_key = ?", (nkey,)).fetchone()
    if row:
        return int(row["id"])
    row = conn.execute("SELECT id FROM ingredients WHERE canonical_name = ?", (canonical_name,)).fetchone()
    if row:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO ingredients (canonical_name, normalized_key, is_salt_form) VALUES (?, ?, 0)",
        (f"{canonical_name} ({nkey[:8]})", f"{nkey}::{abs(hash(canonical_name)) % 100000}"),
    )
    return int(cur.lastrowid)


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        v = json.loads(raw)
        return v if isinstance(v, list) else []
    except Exception:
        return []


def refresh_document_intended_use(conn: sqlite3.Connection, document_id: int) -> str:
    """Recompute document-level intended_use_summary from its child decisions without altering record values."""
    doc = conn.execute("SELECT title FROM documents WHERE id = ?", (document_id,)).fetchone()
    cats = [
        r["intended_use_category"]
        for r in conn.execute(
            "SELECT intended_use_category FROM decisions WHERE document_id = ?",
            (document_id,),
        ).fetchall()
    ]
    summary = compute_document_intended_use_summary(cats, doc["title"] if doc else None)
    conn.execute("UPDATE documents SET intended_use_summary = ? WHERE id = ?", (summary, document_id))
    return summary


def refresh_single_drug_summary(conn: sqlite3.Connection, drug_id: int) -> dict[str, Any]:
    """Recompute aggregated multi-dimensional status, counts, and drug_documents for one canonical drug."""
    rows = conn.execute(
        """
        SELECT d.*, c.code AS committee_code, m.canonical_name AS manufacturer_canonical
        FROM decisions d
        LEFT JOIN committees c ON c.id = d.committee_id
        LEFT JOIN manufacturers m ON m.id = d.manufacturer_id
        WHERE d.canonical_drug_id = ?
          AND COALESCE(d.record_validity, 'genuine_decision') = 'genuine_decision'
        """,
        (drug_id,),
    ).fetchall()
    decisions = [dict(r) for r in rows]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    if not decisions:
        conn.execute(
            """
            UPDATE drugs
            SET total_records = 0, official_approval_count = 0, committee_rec_count = 0,
                rejection_count = 0, prohibition_count = 0, restriction_count = 0,
                manufacturer_count = 0, updated_at = ?
            WHERE id = ?
            """,
            (now_iso, drug_id),
        )
        return {}

    status = aggregate_drug_regulatory_status(decisions)
    mfrs = {
        (d.get("manufacturer_canonical") or d.get("manufacturer_name") or "").strip().lower()
        for d in decisions
        if (d.get("manufacturer_canonical") or d.get("manufacturer_name") or "").strip()
    }
    iu_cats = [(d.get("intended_use_category") or "UNSPECIFIED").upper() for d in decisions]
    iu_summary = compute_document_intended_use_summary(iu_cats)

    conn.execute(
        """
        UPDATE drugs
        SET human_status = ?,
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
            updated_at = ?
        WHERE id = ?
        """,
        (
            status["human_status"],
            status["veterinary_status"],
            json.dumps(status["badges"], ensure_ascii=False),
            status["regulatory_summary_note"],
            status["counts"]["total_records"],
            status["counts"]["official_approvals"],
            status["counts"]["committee_recommendations"],
            status["counts"]["rejections"],
            status["counts"]["prohibitions"],
            status["counts"]["restrictions"],
            len(mfrs),
            status["earliest_event_date"],
            status["latest_event_date"],
            status["latest_committee_recommendation"],
            iu_summary,
            now_iso,
            drug_id,
        ),
    )

    conn.execute(
        """
        INSERT INTO drug_status_assessments (
            drug_id, badges_json, dimensions_json, human_status, veterinary_status,
            regulatory_summary_note, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(drug_id) DO UPDATE SET
            badges_json = excluded.badges_json,
            dimensions_json = excluded.dimensions_json,
            human_status = excluded.human_status,
            veterinary_status = excluded.veterinary_status,
            regulatory_summary_note = excluded.regulatory_summary_note,
            updated_at = excluded.updated_at
        """,
        (
            drug_id,
            json.dumps(status["badges"], ensure_ascii=False),
            json.dumps(status["dimensions"], ensure_ascii=False),
            status["human_status"],
            status["veterinary_status"],
            status["regulatory_summary_note"],
            now_iso,
        ),
    )

    # Refresh drug_documents links
    doc_pages: dict[int, tuple[int, set[int]]] = {}
    for d in decisions:
        doc_id = d.get("document_id")
        if not doc_id:
            continue
        did = int(doc_id)
        cnt, pages = doc_pages.get(did, (0, set()))
        cnt += 1
        if d.get("source_page_number"):
            pages.add(int(d["source_page_number"]))
        doc_pages[did] = (cnt, pages)

    conn.execute("DELETE FROM drug_documents WHERE drug_id = ?", (drug_id,))
    for did, (cnt, pages) in doc_pages.items():
        conn.execute(
            "INSERT INTO drug_documents (drug_id, document_id, record_count, pages_json) VALUES (?, ?, ?, ?)",
            (drug_id, did, cnt, json.dumps(sorted(pages))),
        )

    return status


def backfill_drug_centric_layer(
    db: Any,
    create_backup: bool = True,
    rebuild_fts: bool = True,
) -> dict[str, Any]:
    """Execute full non-destructive v2 migration & backfill across ALL existing records."""
    backup_path: Path | None = None
    if create_backup and Path(db.db_path).exists():
        backup_path = backup_database(db.db_path, tag="pre_v2")

    with db.transaction() as conn:
        pre_counts = {
            "documents": int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]),
            "decisions": int(conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]),
            "drugs_table_rows": int(conn.execute("SELECT COUNT(*) FROM drugs").fetchone()[0]),
            "ingredients": int(conn.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0]),
            "manufacturers": int(conn.execute("SELECT COUNT(*) FROM manufacturers").fetchone()[0]),
        }

        added_cols = ensure_v2_schema(conn)

        # Temporarily drop AFTER UPDATE FTS5 triggers during bulk metadata backfill (none of the FTS-indexed
        # columns are modified) and restore them verbatim inside the same transaction so backfill runs in seconds!
        saved_triggers: list[tuple[str, str]] = [
            (r["name"], r["sql"])
            for r in conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name IN ('decisions_au', 'documents_au') AND sql IS NOT NULL"
            ).fetchall()
        ]
        for trig_name, _ in saved_triggers:
            conn.execute(f"DROP TRIGGER IF EXISTS {trig_name}")

        # Reset summary counters on legacy drug rows (non-destructively, preserving all rows)
        conn.execute("UPDATE drugs SET total_records = 0")

        # Load document titles once
        doc_titles: dict[int, str] = {
            int(r["id"]): (r["title"] or "")
            for r in conn.execute("SELECT id, title FROM documents").fetchall()
        }

        # Load linked decision_ingredients once for fallback
        dec_ings_map: dict[int, list[dict[str, Any]]] = {}
        for r in conn.execute(
            """
            SELECT di.decision_id, i.id AS ingredient_id, i.canonical_name
            FROM decision_ingredients di
            JOIN ingredients i ON i.id = di.ingredient_id
            """
        ).fetchall():
            dec_ings_map.setdefault(int(r["decision_id"]), []).append(dict(r))

        resolver = CanonicalIngredientResolver(conn)

        all_decisions = conn.execute("SELECT * FROM decisions ORDER BY id ASC").fetchall()

        mapped_count = 0
        ambiguous_count = 0
        unmapped_non_drug_count = 0
        unmapped_missing_count = 0
        active_drug_ids: set[int] = set()
        doc_iu_map: dict[int, list[str]] = {}
        iu_counts = {
            "HUMAN": 0,
            "VETERINARY": 0,
            "HUMAN_AND_VETERINARY": 0,
            "UNSPECIFIED": 0,
            "NOT_APPLICABLE": 0,
        }

        for row in all_decisions:
            d = dict(row)
            dec_id = int(d["id"])
            doc_id = int(d["document_id"]) if d.get("document_id") else None
            doc_title = doc_titles.get(doc_id, "") if doc_id else ""

            # 1. Intended-use classification (evidence-based)
            iu = classify_decision_intended_use(d, document_title=doc_title)
            iu_counts[iu.intended_use_category] = iu_counts.get(iu.intended_use_category, 0) + 1
            if doc_id:
                doc_iu_map.setdefault(doc_id, []).append(iu.intended_use_category)

            # 2. Formulation details extraction (non-destructive: only fills missing fields)
            form = extract_formulation_details(d)

            # 3. Canonical drug resolution
            res = resolver.resolve_decision(d, linked_ingredients=dec_ings_map.get(dec_id))
            canon_drug_id: int | None = None
            if res.is_drug_entity and res.stable_uid and res.canonical_name and res.composition_signature:
                canon_drug_id = upsert_canonical_drug_entity(
                    conn=conn,
                    stable_uid=res.stable_uid,
                    canonical_name=res.canonical_name,
                    composition_signature=res.composition_signature,
                    is_fdc=res.is_fdc,
                    ingredient_count=res.ingredient_count,
                    canonical_ingredients=res.canonical_ingredients,
                    salt_forms=res.salt_forms,
                    published_name=res.published_name,
                    is_ambiguous=res.is_ambiguous,
                    mapping_notes=res.mapping_notes,
                )
                active_drug_ids.add(canon_drug_id)
                if res.is_ambiguous:
                    ambiguous_count += 1
                else:
                    mapped_count += 1
            elif res.mapping_status == "unmapped_non_drug":
                unmapped_non_drug_count += 1
            else:
                unmapped_missing_count += 1

            # Update ONLY new metadata / linking columns — NEVER overwrite original drug_name or wording!
            conn.execute(
                """
                UPDATE decisions
                SET canonical_drug_id = ?,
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
                    intended_use_source_page = ?,
                    intended_use_confidence = ?,
                    intended_use_verification_status = ?,
                    mapping_status = ?,
                    mapping_notes = ?
                WHERE id = ?
                """,
                (
                    canon_drug_id,
                    form["strength"],
                    form["ingredient_ratio"],
                    form["dosage_form"],
                    form["route"],
                    form["release_characteristics"],
                    form["indication"],
                    form["approval_type"],
                    iu.intended_use_category,
                    iu.target_species,
                    iu.intended_use_evidence,
                    iu.intended_use_source_page,
                    iu.intended_use_confidence,
                    iu.intended_use_verification_status,
                    res.mapping_status,
                    res.mapping_notes,
                    dec_id,
                ),
            )

        # 4. Update document-level intended_use_summary (never overrides record-level values!)
        for doc_id, title in doc_titles.items():
            summary = compute_document_intended_use_summary(doc_iu_map.get(doc_id, []), document_title=title)
            conn.execute("UPDATE documents SET intended_use_summary = ? WHERE id = ?", (summary, doc_id))

        # 5. Aggregate multi-dimensional regulatory status for every active canonical drug
        for drug_id in active_drug_ids:
            refresh_single_drug_summary(conn, drug_id)

        # Restore FTS5 update triggers verbatim inside the same transaction
        for _, trig_sql in saved_triggers:
            conn.execute(trig_sql)

        # 6. Record schema v2 migration in database_versions
        conn.execute(
            """
            INSERT INTO database_versions (schema_version, shared_dataset_version, last_incremental_seq, notes)
            VALUES (?, NULL, 0, ?)
            """,
            (
                SCHEMA_VERSION,
                f"Non-destructive v2 drug-centric migration & backfill ({len(active_drug_ids)} unique canonical drugs)",
            ),
        )

        # 7. Reconciliation verification
        post_counts = {
            "documents": int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]),
            "decisions": int(conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]),
            "drugs_table_rows": int(conn.execute("SELECT COUNT(*) FROM drugs").fetchone()[0]),
            "unique_canonical_drugs": int(
                conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0").fetchone()[0]
            ),
            "unique_single_ingredient_drugs": int(
                conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0 AND is_fdc = 0").fetchone()[0]
            ),
            "unique_fdc_drugs": int(
                conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0 AND is_fdc = 1").fetchone()[0]
            ),
            "ingredients": int(conn.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0]),
            "manufacturers": int(conn.execute("SELECT COUNT(*) FROM manufacturers").fetchone()[0]),
        }

        if post_counts["decisions"] != pre_counts["decisions"]:
            raise RuntimeError(
                f"Reconciliation failed: decision count changed ({pre_counts['decisions']} -> {post_counts['decisions']})"
            )
        if post_counts["documents"] != pre_counts["documents"]:
            raise RuntimeError(
                f"Reconciliation failed: document count changed ({pre_counts['documents']} -> {post_counts['documents']})"
            )

    if rebuild_fts:
        db.rebuild_fts_indexes()

    return {
        "status": "ok",
        "schema_version": SCHEMA_VERSION,
        "backup_path": str(backup_path) if backup_path else None,
        "columns_added": added_cols,
        "pre_counts": pre_counts,
        "post_counts": post_counts,
        "mapping_summary": {
            "mapped_clean": mapped_count,
            "ambiguous_flagged": ambiguous_count,
            "unmapped_non_drug_policy": unmapped_non_drug_count,
            "unmapped_missing_drug_name": unmapped_missing_count,
            "total_linked_to_canonical_drugs": mapped_count + ambiguous_count,
        },
        "intended_use_counts": iu_counts,
    }


def run_v3_upgrade_migration(
    db: Any,
    create_backup: bool = True,
    rebuild_fts: bool = True,
    max_pdf_reconstructions: int = 80,
) -> dict[str, Any]:
    """Execute full non-destructive V3 upgrade:
    1. Backup SQLite DB consistently before mutating
    2. Ensure v3 schema (drug_id_redirects, manufacturers.entity_status, decisions.recovery_classification/parent_decision_id)
    3. Seed versioned V3 Validated Pharmaceutical Ingredient Dictionary
    4. Snapshot old decision -> stable_uid map so consolidated Drug IDs get permanent redirects
    5. Audit & clean manufacturers (flag non-manufacturers, clear corrupted manufacturer_id)
    6. Recover historical extraction gaps (column shifts, text recovery, structural continuations, PDF table recovery)
    7. Re-run V3 canonical drug normalization & multi-dimensional status aggregation
    8. Populate drug_id_redirects for any changed canonical Drug IDs
    9. Rebuild FTS5 indexes and verify 100% reconciliation
    """
    from backend.drug_intelligence.dictionary import seed_v3_ingredient_dictionary
    from backend.drug_intelligence.entity_cleanup import (
        audit_and_clean_manufacturers,
        recover_historical_extraction_gaps,
    )

    backup_path: Path | None = None
    if create_backup and Path(db.db_path).exists():
        backup_path = backup_database(db.db_path, tag="pre_v3")

    with db.transaction() as conn:
        ensure_v2_schema(conn)
        pre_snapshot = {
            "documents": int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]),
            "decisions": int(conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]),
            "unique_canonical_drugs": int(
                conn.execute("SELECT COUNT(*) FROM drugs WHERE stable_uid IS NOT NULL AND total_records > 0").fetchone()[0]
            ),
            "manufacturers_total": int(conn.execute("SELECT COUNT(*) FROM manufacturers").fetchone()[0]),
        }

        # Capture previous decision -> canonical stable_uid mapping before V3 consolidation
        old_uid_by_decision: dict[int, str] = {
            int(r["id"]): r["stable_uid"]
            for r in conn.execute(
                """
                SELECT d.id, dr.stable_uid
                FROM decisions d
                JOIN drugs dr ON dr.id = d.canonical_drug_id
                WHERE dr.stable_uid IS NOT NULL
                """
            ).fetchall()
        }

        # Drop FTS5 update triggers temporarily during bulk cleanup
        saved_triggers: list[tuple[str, str]] = [
            (r["name"], r["sql"])
            for r in conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name IN ('decisions_au', 'documents_au') AND sql IS NOT NULL"
            ).fetchall()
        ]
        for trig_name, _ in saved_triggers:
            conn.execute(f"DROP TRIGGER IF EXISTS {trig_name}")

        dict_report = seed_v3_ingredient_dictionary(conn)
        mfr_report = audit_and_clean_manufacturers(conn)
        recovery_report = recover_historical_extraction_gaps(
            conn, max_pdf_reconstructions=max_pdf_reconstructions
        )

        # Restore triggers before backfill (backfill manages them cleanly too)
        for _, trig_sql in saved_triggers:
            conn.execute(trig_sql)

    # Run full V3 canonical drug normalization + intended-use + status aggregation backfill
    backfill_report = backfill_drug_centric_layer(db, create_backup=False, rebuild_fts=rebuild_fts)

    # Populate drug_id_redirects for any old stable_uid that consolidated into a new canonical drug
    redirects_created = 0
    with db.transaction() as conn:
        new_drug_by_decision: dict[int, tuple[int, str]] = {
            int(r["id"]): (int(r["canonical_drug_id"]), r["stable_uid"])
            for r in conn.execute(
                """
                SELECT d.id, d.canonical_drug_id, dr.stable_uid
                FROM decisions d
                JOIN drugs dr ON dr.id = d.canonical_drug_id
                WHERE dr.stable_uid IS NOT NULL
                """
            ).fetchall()
        }
        seen_old: set[str] = set()
        for dec_id, old_uid in old_uid_by_decision.items():
            if old_uid in seen_old:
                continue
            new_pair = new_drug_by_decision.get(dec_id)
            if new_pair and new_pair[1] != old_uid:
                seen_old.add(old_uid)
                cur = conn.execute(
                    """
                    INSERT OR REPLACE INTO drug_id_redirects (old_stable_uid, target_drug_id, reason)
                    VALUES (?, ?, ?)
                    """,
                    (old_uid, new_pair[0], f"V3 canonical consolidation -> {new_pair[1]}"),
                )
                redirects_created += cur.rowcount

        valid_mfrs = int(
            conn.execute("SELECT COUNT(*) FROM manufacturers WHERE COALESCE(entity_status,'valid') = 'valid'").fetchone()[0]
        )
        invalid_mfrs = int(
            conn.execute("SELECT COUNT(*) FROM manufacturers WHERE entity_status = 'invalid_non_manufacturer'").fetchone()[0]
        )

    return {
        "status": "ok",
        "schema_version": SCHEMA_VERSION,
        "backup_path": str(backup_path) if backup_path else None,
        "pre_snapshot": pre_snapshot,
        "dictionary_report": dict_report,
        "manufacturer_audit": {
            **mfr_report,
            "valid_manufacturers_post": valid_mfrs,
            "invalid_non_manufacturers_flagged": invalid_mfrs,
        },
        "historical_recovery": recovery_report,
        "backfill_report": backfill_report,
        "drug_id_redirects_created": redirects_created,
    }
