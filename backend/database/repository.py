"""Transactional repository operations, duplicate prevention, review queue, and audit trail."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend.config import CONTROLLED_CLASSIFICATIONS, DEFAULT_UNVERIFIED_STATUS_TEXT, PARSER_VERSION
from backend.database.db import DatabaseManager
from backend.database.migrations import (
    refresh_document_intended_use,
    refresh_single_drug_summary,
    upsert_canonical_drug_entity,
)
from backend.drug_intelligence.canonicalizer import (
    CanonicalIngredientResolver,
    extract_formulation_details,
)
from backend.drug_intelligence.entity_cleanup import classify_manufacturer_string
from backend.drug_intelligence.intended_use import classify_decision_intended_use
from backend.drug_intelligence.regulatory_scope import classify_regulatory_scope


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def norm_key(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(text.strip().lower().split())


def make_document_uid(
    source_url: str | None,
    title: str,
    committee_code: str,
    meeting_date: str | None,
    file_sha256: str | None = None,
) -> str:
    """Generate a stable, deterministic UID for a CDSCO document."""
    basis = (
        f"url:{norm_key(source_url)}"
        if source_url
        else f"local:{norm_key(committee_code)}|{norm_key(meeting_date)}|{norm_key(title)}|{(file_sha256 or '')[:16]}"
    )
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16].upper()
    return f"CDSCO-DOC-{digest}"


def make_decision_uid(
    document_uid: str,
    agenda_number: str | None,
    drug_name: str | None,
    manufacturer_name: str | None,
    exact_recommendation: str,
) -> str:
    """Generate a stable, deterministic UID for an individual regulatory decision."""
    rec_head = norm_key(exact_recommendation)[:220]
    basis = "|".join(
        [
            document_uid,
            norm_key(agenda_number),
            norm_key(drug_name),
            norm_key(manufacturer_name),
            rec_head,
        ]
    )
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16].upper()
    return f"CDSCO-DEC-{digest}"


class RegulatoryRepository:
    """High-level database operations with duplicate prevention and provenance tracking."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_or_create_committee(
        self,
        conn: sqlite3.Connection,
        code: str,
        name: str | None = None,
        url: str | None = None,
        discovered_dynamically: bool = False,
    ) -> int:
        clean_code = code.strip().upper()
        row = conn.execute("SELECT id FROM committees WHERE code = ?", (clean_code,)).fetchone()
        if row:
            if url:
                conn.execute(
                    "UPDATE committees SET url = COALESCE(NULLIF(url,''), ?), updated_at = datetime('now') WHERE id = ?",
                    (url, row["id"]),
                )
            return int(row["id"])
        cur = conn.execute(
            """
            INSERT INTO committees (code, name, url, discovered_dynamically)
            VALUES (?, ?, ?, ?)
            """,
            (clean_code, name or clean_code, url, 1 if discovered_dynamically else 0),
        )
        return int(cur.lastrowid)

    def get_or_create_subdivision(
        self,
        conn: sqlite3.Connection,
        committee_id: int,
        subdivision_name: str | None,
        url: str | None = None,
        discovered_dynamically: bool = False,
    ) -> int | None:
        if not subdivision_name or not subdivision_name.strip():
            return None
        clean = " ".join(subdivision_name.strip().split())
        nname = norm_key(clean)
        row = conn.execute(
            "SELECT id FROM committee_subdivisions WHERE committee_id = ? AND normalized_name = ?",
            (committee_id, nname),
        ).fetchone()
        if row:
            return int(row["id"])
        cur = conn.execute(
            """
            INSERT INTO committee_subdivisions (committee_id, name, normalized_name, url, discovered_dynamically)
            VALUES (?, ?, ?, ?, ?)
            """,
            (committee_id, clean, nname, url, 1 if discovered_dynamically else 0),
        )
        return int(cur.lastrowid)

    def get_or_create_manufacturer(
        self,
        conn: sqlite3.Connection,
        raw_name: str | None,
        canonical_name: str | None = None,
        location: str | None = None,
    ) -> int | None:
        if not raw_name or not raw_name.strip():
            return None
        canon = (canonical_name or raw_name).strip()
        ent_status, ent_reason = classify_manufacturer_string(canon)
        if ent_status != "valid":
            return None
        ckey = norm_key(canon)
        rkey = norm_key(raw_name)

        # Check alias first
        arow = conn.execute(
            "SELECT manufacturer_id FROM manufacturer_aliases WHERE normalized_alias = ?",
            (rkey,),
        ).fetchone()
        if arow:
            return int(arow["manufacturer_id"])

        row = conn.execute(
            "SELECT id FROM manufacturers WHERE normalized_key = ?", (ckey,)
        ).fetchone()
        if row:
            mfr_id = int(row["id"])
        else:
            cur = conn.execute(
                "INSERT INTO manufacturers (canonical_name, normalized_key, location) VALUES (?, ?, ?)",
                (canon, ckey, location),
            )
            mfr_id = int(cur.lastrowid)

        if rkey and rkey != ckey:
            conn.execute(
                """
                INSERT OR IGNORE INTO manufacturer_aliases (manufacturer_id, alias_name, normalized_alias)
                VALUES (?, ?, ?)
                """,
                (mfr_id, raw_name.strip(), rkey),
            )
        return mfr_id

    def get_or_create_ingredient(
        self,
        conn: sqlite3.Connection,
        name: str,
        is_salt_form: bool = False,
        base_moiety_name: str | None = None,
    ) -> int:
        clean = " ".join(name.strip().split())
        nkey = norm_key(clean)

        # Exact canonical check
        row = conn.execute(
            "SELECT id FROM ingredients WHERE normalized_key = ?", (nkey,)
        ).fetchone()
        if row:
            return int(row["id"])

        # True synonym / spelling alias check (NOT salt_form, to keep salt forms chemically distinct)
        arow = conn.execute(
            """
            SELECT ingredient_id FROM ingredient_aliases
            WHERE normalized_alias = ? AND alias_type IN ('synonym', 'spelling') AND is_validated = 1
            LIMIT 1
            """,
            (nkey,),
        ).fetchone()
        if arow:
            return int(arow["ingredient_id"])

        base_id = None
        if base_moiety_name and norm_key(base_moiety_name) != nkey:
            base_id = self.get_or_create_ingredient(conn, base_moiety_name, is_salt_form=False)

        cur = conn.execute(
            """
            INSERT INTO ingredients (canonical_name, normalized_key, base_moiety_id, is_salt_form)
            VALUES (?, ?, ?, ?)
            """,
            (clean, nkey, base_id, 1 if is_salt_form else 0),
        )
        return int(cur.lastrowid)

    def get_or_create_drug(
        self,
        conn: sqlite3.Connection,
        drug_name: str | None,
        ingredient_ids: list[int],
        brand_name: str | None = None,
        strength: str | None = None,
        dosage_form: str | None = None,
        route: str | None = None,
    ) -> int | None:
        if not drug_name and not ingredient_ids:
            return None
        canon = " ".join((drug_name or "").strip().split()) or "Unnamed Product"
        nkey = norm_key(canon)
        unique_ids = sorted(set(ingredient_ids))
        is_fdc = 1 if len(unique_ids) >= 2 else 0
        fdc_sig = "|".join(str(i) for i in unique_ids) if unique_ids else None

        row = conn.execute("SELECT id FROM drugs WHERE normalized_key = ?", (nkey,)).fetchone()
        if row:
            drug_id = int(row["id"])
            if unique_ids:
                conn.execute(
                    """
                    UPDATE drugs SET
                        is_fdc = CASE WHEN ? > ingredient_count THEN ? ELSE is_fdc END,
                        ingredient_count = MAX(ingredient_count, ?),
                        fdc_signature = COALESCE(fdc_signature, ?),
                        brand_name = COALESCE(brand_name, ?)
                    WHERE id = ?
                    """,
                    (len(unique_ids), is_fdc, len(unique_ids), fdc_sig, brand_name, drug_id),
                )
        else:
            cur = conn.execute(
                """
                INSERT INTO drugs (canonical_name, normalized_key, brand_name, is_fdc, ingredient_count, fdc_signature, strength, dosage_form, route)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (canon, nkey, brand_name, is_fdc, len(unique_ids), fdc_sig, strength, dosage_form, route),
            )
            drug_id = int(cur.lastrowid)

        for pos, ing_id in enumerate(unique_ids, start=1):
            conn.execute(
                "INSERT OR IGNORE INTO drug_ingredients (drug_id, ingredient_id, position) VALUES (?, ?, ?)",
                (drug_id, ing_id, pos),
            )
        return drug_id

    def upsert_document(self, conn: sqlite3.Connection, doc: dict[str, Any]) -> tuple[int, str, bool]:
        """Upsert a document, track revised versions in document_versions, prevent duplicates.

        Returns (document_id, stable_uid, is_new_or_revised).
        """
        committee_code = doc.get("committee_code") or "OTHER"
        committee_id = self.get_or_create_committee(
            conn,
            code=committee_code,
            name=doc.get("committee_name"),
            url=doc.get("committee_url"),
            discovered_dynamically=bool(doc.get("committee_discovered_dynamically", False)),
        )
        subdivision_id = self.get_or_create_subdivision(
            conn,
            committee_id=committee_id,
            subdivision_name=doc.get("subdivision_name"),
            url=doc.get("subdivision_url"),
            discovered_dynamically=bool(doc.get("subdivision_discovered_dynamically", False)),
        )

        stable_uid = doc.get("stable_uid") or make_document_uid(
            source_url=doc.get("source_url"),
            title=doc.get("title") or "Untitled CDSCO Document",
            committee_code=committee_code,
            meeting_date=doc.get("meeting_date"),
            file_sha256=doc.get("file_sha256"),
        )

        existing = conn.execute(
            "SELECT id, stable_uid, file_sha256 FROM documents WHERE stable_uid = ?",
            (stable_uid,),
        ).fetchone()
        if not existing and doc.get("source_url"):
            existing = conn.execute(
                "SELECT id, stable_uid, file_sha256 FROM documents WHERE source_url = ?",
                (doc["source_url"],),
            ).fetchone()
        if not existing and doc.get("file_sha256"):
            existing = conn.execute(
                "SELECT id, stable_uid, file_sha256 FROM documents WHERE file_sha256 = ?",
                (doc["file_sha256"],),
            ).fetchone()

        file_sha = doc.get("file_sha256")
        if existing:
            doc_id = int(existing["id"])
            stable_uid = str(existing["stable_uid"])
            revised = bool(file_sha and existing["file_sha256"] and existing["file_sha256"] != file_sha)
            conn.execute(
                """
                UPDATE documents SET
                    title = COALESCE(NULLIF(?, ''), title),
                    committee_id = COALESCE(?, committee_id),
                    subdivision_id = COALESCE(?, subdivision_id),
                    meeting_date = COALESCE(?, meeting_date),
                    publication_date = COALESCE(?, publication_date),
                    meeting_number = COALESCE(?, meeting_number),
                    source_url = COALESCE(?, source_url),
                    source_page_url = COALESCE(?, source_page_url),
                    local_pdf_path = COALESCE(?, local_pdf_path),
                    file_sha256 = COALESCE(?, file_sha256),
                    file_size_bytes = COALESCE(?, file_size_bytes),
                    page_count = COALESCE(?, page_count),
                    is_scanned = COALESCE(?, is_scanned),
                    processing_status = COALESCE(?, processing_status),
                    verification_status = COALESCE(?, verification_status),
                    data_layer = COALESCE(?, data_layer),
                    dataset_version = COALESCE(?, dataset_version),
                    error_message = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    doc.get("title"),
                    committee_id,
                    subdivision_id,
                    doc.get("meeting_date"),
                    doc.get("publication_date"),
                    doc.get("meeting_number"),
                    doc.get("source_url"),
                    doc.get("source_page_url"),
                    doc.get("local_pdf_path"),
                    file_sha,
                    doc.get("file_size_bytes"),
                    doc.get("page_count"),
                    doc.get("is_scanned"),
                    doc.get("processing_status"),
                    doc.get("verification_status"),
                    doc.get("data_layer"),
                    doc.get("dataset_version"),
                    doc.get("error_message"),
                    doc_id,
                ),
            )
            if file_sha:
                self._record_document_version(conn, doc_id, file_sha, doc)
            return doc_id, stable_uid, revised

        cur = conn.execute(
            """
            INSERT INTO documents (
                stable_uid, title, committee_id, subdivision_id, meeting_date, publication_date,
                meeting_number, source_url, source_page_url, local_pdf_path, file_sha256,
                file_size_bytes, page_count, is_scanned, processing_status, verification_status,
                data_layer, dataset_version, error_message, downloaded_at, extracted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stable_uid,
                doc.get("title") or "Untitled CDSCO Document",
                committee_id,
                subdivision_id,
                doc.get("meeting_date"),
                doc.get("publication_date"),
                doc.get("meeting_number"),
                doc.get("source_url"),
                doc.get("source_page_url"),
                doc.get("local_pdf_path"),
                file_sha,
                doc.get("file_size_bytes"),
                doc.get("page_count", 0),
                1 if doc.get("is_scanned") else 0,
                doc.get("processing_status", "discovered"),
                doc.get("verification_status", "Pending Review"),
                doc.get("data_layer", "local_extracted"),
                doc.get("dataset_version"),
                doc.get("error_message"),
                doc.get("downloaded_at"),
                doc.get("extracted_at"),
            ),
        )
        doc_id = int(cur.lastrowid)
        if file_sha:
            self._record_document_version(conn, doc_id, file_sha, doc)
        return doc_id, stable_uid, True

    def _record_document_version(
        self, conn: sqlite3.Connection, doc_id: int, file_sha256: str, doc: dict[str, Any]
    ) -> None:
        exists = conn.execute(
            "SELECT id FROM document_versions WHERE document_id = ? AND file_sha256 = ?",
            (doc_id, file_sha256),
        ).fetchone()
        if exists:
            return
        max_ver = conn.execute(
            "SELECT COALESCE(MAX(version_number), 0) AS mv FROM document_versions WHERE document_id = ?",
            (doc_id,),
        ).fetchone()["mv"]
        conn.execute(
            """
            INSERT INTO document_versions
                (document_id, version_number, file_sha256, file_size_bytes, local_pdf_path, source_url, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                int(max_ver) + 1,
                file_sha256,
                doc.get("file_size_bytes"),
                doc.get("local_pdf_path"),
                doc.get("source_url"),
                "Revised PDF detected" if int(max_ver) > 0 else "Initial version",
            ),
        )

    def upsert_meeting(
        self,
        conn: sqlite3.Connection,
        committee_id: int,
        subdivision_id: int | None,
        meeting_date: str | None,
        meeting_number: str | None,
        title: str | None,
        document_id: int,
        venue: str | None = None,
        chairperson: str | None = None,
    ) -> int:
        row = conn.execute(
            """
            SELECT id FROM meetings
            WHERE committee_id = ?
              AND COALESCE(subdivision_id, -1) = COALESCE(?, -1)
              AND COALESCE(meeting_date, '') = COALESCE(?, '')
              AND COALESCE(meeting_number, '') = COALESCE(?, '')
            """,
            (committee_id, subdivision_id, meeting_date, meeting_number),
        ).fetchone()
        if row:
            return int(row["id"])
        cur = conn.execute(
            """
            INSERT INTO meetings (committee_id, subdivision_id, meeting_date, meeting_number, venue, chairperson, title, document_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (committee_id, subdivision_id, meeting_date, meeting_number, venue, chairperson, title, document_id),
        )
        return int(cur.lastrowid)

    def upsert_decision(
        self,
        conn: sqlite3.Connection,
        document_id: int,
        document_uid: str,
        decision: dict[str, Any],
        resolver: CanonicalIngredientResolver | None = None,
    ) -> tuple[int, str, bool]:
        """Insert or update a structured regulatory decision transactionally."""
        committee_code = decision.get("committee_code") or "OTHER"
        committee_name = decision.get("committee_name") or committee_code
        committee_id = self.get_or_create_committee(conn, committee_code, name=committee_name)
        subdivision_id = self.get_or_create_subdivision(
            conn, committee_id, decision.get("subdivision_name")
        )
        meeting_id = self.upsert_meeting(
            conn,
            committee_id=committee_id,
            subdivision_id=subdivision_id,
            meeting_date=decision.get("meeting_date"),
            meeting_number=decision.get("meeting_number"),
            title=decision.get("meeting_title"),
            document_id=document_id,
        )

        mfr_id = self.get_or_create_manufacturer(
            conn,
            raw_name=decision.get("manufacturer_name"),
            canonical_name=decision.get("manufacturer_canonical"),
            location=decision.get("manufacturer_location"),
        )

        # Resolve ingredients
        ingredient_entries: list[dict[str, Any]] = decision.get("ingredients") or []
        ingredient_ids: list[int] = []
        canonical_ing_names: list[str] = []
        for entry in ingredient_entries:
            if isinstance(entry, str):
                ing_name = entry
                is_salt = False
                base_name = None
                raw_mention = entry
                ing_strength = None
            else:
                ing_name = entry.get("canonical") or entry.get("name") or ""
                is_salt = bool(entry.get("is_salt_form", False))
                base_name = entry.get("base_moiety")
                raw_mention = entry.get("raw") or ing_name
                ing_strength = entry.get("strength")
            if not ing_name.strip():
                continue
            ing_id = self.get_or_create_ingredient(
                conn, ing_name, is_salt_form=is_salt, base_moiety_name=base_name
            )
            if ing_id not in ingredient_ids:
                ingredient_ids.append(ing_id)
                row = conn.execute(
                    "SELECT canonical_name FROM ingredients WHERE id = ?", (ing_id,)
                ).fetchone()
                canonical_ing_names.append(row["canonical_name"] if row else ing_name)

        is_fdc = 1 if len(ingredient_ids) >= 2 else (1 if decision.get("is_fdc") else 0)
        fdc_comp = decision.get("fdc_composition")
        if is_fdc and not fdc_comp and canonical_ing_names:
            fdc_comp = " + ".join(canonical_ing_names)
        active_ing_text = decision.get("active_ingredients_text") or (
            " + ".join(canonical_ing_names) if canonical_ing_names else None
        )

        drug_id = self.get_or_create_drug(
            conn,
            drug_name=decision.get("drug_name"),
            ingredient_ids=ingredient_ids,
            brand_name=decision.get("brand_name"),
            strength=decision.get("strength"),
            dosage_form=decision.get("dosage_form"),
            route=decision.get("route"),
        )

        classification = decision.get("decision_classification") or "Unclear"
        if classification not in CONTROLLED_CLASSIFICATIONS:
            classification = "Other"

        exact_rec = (decision.get("exact_recommendation") or "").strip()
        if not exact_rec:
            exact_rec = (decision.get("recommendation_summary") or "Recommendation text unavailable.").strip()

        stable_uid = decision.get("stable_uid") or make_decision_uid(
            document_uid=document_uid,
            agenda_number=decision.get("agenda_number"),
            drug_name=decision.get("drug_name"),
            manufacturer_name=decision.get("manufacturer_name"),
            exact_recommendation=exact_rec,
        )

        flags = decision.get("confidence_flags") or []
        flags_json = json.dumps(flags) if isinstance(flags, list) else str(flags)
        confidence = decision.get("extraction_confidence") or "Medium"
        confidence_score = float(decision.get("confidence_score", 0.75))

        verified_status = (
            decision.get("verified_regulatory_status") or DEFAULT_UNVERIFIED_STATUS_TEXT
        )

        existing = conn.execute(
            "SELECT id, verification_status FROM decisions WHERE stable_uid = ?",
            (stable_uid,),
        ).fetchone()

        if existing:
            dec_id = int(existing["id"])
            # Preserve manually corrected records unless explicitly syncing verified release
            if existing["verification_status"] == "Manually Corrected" and decision.get("data_layer") != "shared_verified":
                return dec_id, stable_uid, False
            conn.execute(
                """
                UPDATE decisions SET
                    document_id = ?, meeting_id = ?, committee_id = ?, subdivision_id = ?,
                    drug_id = ?, manufacturer_id = ?, committee_name = ?, subdivision_name = ?,
                    meeting_date = COALESCE(?, meeting_date),
                    publication_date = COALESCE(?, publication_date),
                    meeting_number = COALESCE(?, meeting_number),
                    agenda_number = COALESCE(?, agenda_number),
                    cdsco_division = COALESCE(?, cdsco_division),
                    application_number = COALESCE(?, application_number),
                    drug_name = COALESCE(?, drug_name),
                    active_ingredients_text = COALESCE(?, active_ingredients_text),
                    fdc_composition = COALESCE(?, fdc_composition),
                    is_fdc = ?, ingredient_count = ?,
                    brand_name = COALESCE(?, brand_name),
                    manufacturer_name = COALESCE(?, manufacturer_name),
                    strength = COALESCE(?, strength),
                    dosage_form = COALESCE(?, dosage_form),
                    route = COALESCE(?, route),
                    proposal_type = COALESCE(?, proposal_type),
                    proposal_description = COALESCE(?, proposal_description),
                    recommendation_summary = COALESCE(?, recommendation_summary),
                    exact_recommendation = ?,
                    decision_classification = ?,
                    conditions = COALESCE(?, conditions),
                    final_regulatory_action = COALESCE(?, final_regulatory_action),
                    verified_regulatory_status = COALESCE(?, verified_regulatory_status),
                    supporting_evidence = COALESCE(?, supporting_evidence),
                    original_pdf_url = COALESCE(?, original_pdf_url),
                    source_page_number = COALESCE(?, source_page_number),
                    source_raw_text = COALESCE(?, source_raw_text),
                    extraction_confidence = ?,
                    confidence_score = ?,
                    confidence_flags = ?,
                    verification_status = COALESCE(?, verification_status),
                    data_layer = COALESCE(?, data_layer),
                    dataset_version = COALESCE(?, dataset_version),
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    document_id, meeting_id, committee_id, subdivision_id,
                    drug_id, mfr_id, committee_name, decision.get("subdivision_name"),
                    decision.get("meeting_date"), decision.get("publication_date"),
                    decision.get("meeting_number"), decision.get("agenda_number"),
                    decision.get("cdsco_division"), decision.get("application_number"),
                    decision.get("drug_name"), active_ing_text, fdc_comp,
                    is_fdc, len(ingredient_ids),
                    decision.get("brand_name"), decision.get("manufacturer_name"),
                    decision.get("strength"), decision.get("dosage_form"), decision.get("route"),
                    decision.get("proposal_type"), decision.get("proposal_description"),
                    decision.get("recommendation_summary"), exact_rec, classification,
                    decision.get("conditions"), decision.get("final_regulatory_action"),
                    verified_status, decision.get("supporting_evidence"),
                    decision.get("original_pdf_url"), decision.get("source_page_number"),
                    decision.get("source_raw_text"), confidence, confidence_score, flags_json,
                    decision.get("verification_status"), decision.get("data_layer"),
                    decision.get("dataset_version"), dec_id,
                ),
            )
            is_new = False
        else:
            cur = conn.execute(
                """
                INSERT INTO decisions (
                    stable_uid, document_id, meeting_id, committee_id, subdivision_id,
                    drug_id, manufacturer_id, committee_name, subdivision_name,
                    meeting_date, publication_date, meeting_number, agenda_number,
                    cdsco_division, application_number, drug_name, active_ingredients_text,
                    fdc_composition, is_fdc, ingredient_count, brand_name, manufacturer_name,
                    strength, dosage_form, route, proposal_type, proposal_description,
                    recommendation_summary, exact_recommendation, decision_classification,
                    conditions, final_regulatory_action, verified_regulatory_status,
                    supporting_evidence, original_pdf_url, source_page_number, source_raw_text,
                    extraction_confidence, confidence_score, confidence_flags,
                    verification_status, data_layer, dataset_version
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    stable_uid, document_id, meeting_id, committee_id, subdivision_id,
                    drug_id, mfr_id, committee_name, decision.get("subdivision_name"),
                    decision.get("meeting_date"), decision.get("publication_date"),
                    decision.get("meeting_number"), decision.get("agenda_number"),
                    decision.get("cdsco_division"), decision.get("application_number"),
                    decision.get("drug_name"), active_ing_text, fdc_comp, is_fdc,
                    len(ingredient_ids), decision.get("brand_name"), decision.get("manufacturer_name"),
                    decision.get("strength"), decision.get("dosage_form"), decision.get("route"),
                    decision.get("proposal_type"), decision.get("proposal_description"),
                    decision.get("recommendation_summary"), exact_rec, classification,
                    decision.get("conditions"), decision.get("final_regulatory_action"),
                    verified_status, decision.get("supporting_evidence"),
                    decision.get("original_pdf_url"), decision.get("source_page_number"),
                    decision.get("source_raw_text"), confidence, confidence_score, flags_json,
                    decision.get("verification_status", "Pending Review"),
                    decision.get("data_layer", "local_extracted"),
                    decision.get("dataset_version"),
                ),
            )
            dec_id = int(cur.lastrowid)
            is_new = True

        # Sync decision_ingredients
        conn.execute("DELETE FROM decision_ingredients WHERE decision_id = ?", (dec_id,))
        for idx, ing_id in enumerate(ingredient_ids):
            raw_m = None
            ing_s = None
            if idx < len(ingredient_entries):
                ent = ingredient_entries[idx]
                if isinstance(ent, dict):
                    raw_m = ent.get("raw") or ent.get("name")
                    ing_s = ent.get("strength")
                else:
                    raw_m = str(ent)
            conn.execute(
                """
                INSERT OR IGNORE INTO decision_ingredients (decision_id, ingredient_id, raw_mention, strength)
                VALUES (?, ?, ?, ?)
                """,
                (dec_id, ing_id, raw_m, ing_s),
            )

        # Sync historical references separately (never misclassified as current decisions)
        refs = decision.get("historical_references") or []
        if refs:
            conn.execute("DELETE FROM decision_references WHERE decision_id = ?", (dec_id,))
            for ref in refs:
                conn.execute(
                    """
                    INSERT INTO decision_references (
                        decision_id, referenced_committee, referenced_meeting_number,
                        referenced_meeting_date, referenced_agenda, reference_excerpt,
                        linked_decision_id, is_verified_link
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        dec_id,
                        ref.get("referenced_committee"),
                        ref.get("referenced_meeting_number"),
                        ref.get("referenced_meeting_date"),
                        ref.get("referenced_agenda"),
                        ref.get("reference_excerpt") or "",
                        ref.get("linked_decision_id"),
                        1 if ref.get("linked_decision_id") else 0,
                    ),
                )

        # Enqueue low-confidence or flagged records into review_queue
        if confidence == "Low" or (isinstance(flags, list) and len(flags) > 0 and decision.get("verification_status") != "Verified"):
            priority = "high" if confidence == "Low" else "medium"
            reason = (
                "; ".join(flags)
                if isinstance(flags, list) and flags
                else f"Extraction confidence: {confidence}"
            )
            conn.execute(
                """
                INSERT INTO review_queue (decision_id, reason, flags_json, priority, status)
                VALUES (?, ?, ?, ?, 'pending')
                ON CONFLICT(decision_id) DO UPDATE SET
                    reason = excluded.reason,
                    flags_json = excluded.flags_json,
                    priority = excluded.priority
                WHERE review_queue.status = 'pending'
                """,
                (dec_id, reason, flags_json, priority),
            )

        # v2/v4 Drug-Centric Layer: resolve canonical drug entity, intended use, regulatory scope, and status summary
        self._apply_drug_centric_enrichment(
            conn,
            dec_id,
            document_id,
            decision,
            canonical_ing_names,
            resolver=resolver,
        )

        return dec_id, stable_uid, is_new

    def _apply_drug_centric_enrichment(
        self,
        conn: sqlite3.Connection,
        decision_id: int,
        document_id: int,
        decision_input: dict[str, Any],
        canonical_ing_names: list[str],
        resolver: CanonicalIngredientResolver | None = None,
    ) -> None:
        """Resolve canonical drug entity, evidence-based intended use, and aggregated status for a decision."""
        row = conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
        if not row:
            return
        d = dict(row)
        doc_row = conn.execute("SELECT title FROM documents WHERE id = ?", (document_id,)).fetchone()
        doc_title = doc_row["title"] if doc_row else ""

        if decision_input.get("intended_use_category") and decision_input.get("intended_use_verification_status") == "Verified from Source":
            iu_cat = decision_input["intended_use_category"]
            iu_species = decision_input.get("target_species")
            iu_ev = decision_input.get("intended_use_evidence")
            iu_page = decision_input.get("intended_use_source_page") or d.get("source_page_number")
            iu_conf = decision_input.get("intended_use_confidence") or "High"
            iu_ver = decision_input.get("intended_use_verification_status") or "Verified from Source"
        else:
            iu = classify_decision_intended_use(d, document_title=doc_title)
            iu_cat = iu.intended_use_category
            iu_species = iu.target_species
            iu_ev = iu.intended_use_evidence
            iu_page = iu.intended_use_source_page
            iu_conf = iu.intended_use_confidence
            iu_ver = iu.intended_use_verification_status

        form = extract_formulation_details(d)
        active_resolver = resolver or CanonicalIngredientResolver(conn)
        linked_ings = [{"canonical_name": n} for n in canonical_ing_names]
        res = active_resolver.resolve_decision(d, linked_ingredients=linked_ings)
        scope_type, _ = classify_regulatory_scope(d)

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
                mapping_notes = ?,
                active_composition_signature = COALESCE(?, active_composition_signature),
                exact_chemical_signature = COALESCE(?, exact_chemical_signature),
                published_formulation_signature = COALESCE(?, published_formulation_signature),
                regulatory_scope_type = COALESCE(?, regulatory_scope_type),
                record_validity = COALESCE(NULLIF(record_validity, ''), 'genuine_decision'),
                parser_version = COALESCE(NULLIF(parser_version, ''), ?)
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
                iu_cat,
                iu_species,
                iu_ev,
                iu_page,
                iu_conf,
                iu_ver,
                res.mapping_status,
                res.mapping_notes,
                res.active_composition_signature,
                res.exact_chemical_signature,
                res.published_formulation_signature,
                scope_type,
                PARSER_VERSION,
                decision_id,
            ),
        )

        if canon_drug_id is not None:
            refresh_single_drug_summary(conn, canon_drug_id)

    def refresh_document_decision_count(self, conn: sqlite3.Connection, document_id: int) -> None:
        cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM decisions WHERE document_id = ?", (document_id,)
        ).fetchone()["c"]
        conn.execute(
            "UPDATE documents SET decision_count = ?, updated_at = datetime('now') WHERE id = ?",
            (int(cnt), document_id),
        )
        refresh_document_intended_use(conn, document_id)

    def link_historical_references(self, conn: sqlite3.Connection) -> int:
        """Link unverified historical references to original decision records when available."""
        refs = conn.execute(
            """
            SELECT dr.id, dr.decision_id, dr.referenced_committee, dr.referenced_meeting_date,
                   d.drug_name, d.manufacturer_name
            FROM decision_references dr
            JOIN decisions d ON d.id = dr.decision_id
            WHERE dr.linked_decision_id IS NULL
              AND dr.referenced_meeting_date IS NOT NULL
            """
        ).fetchall()
        linked = 0
        for ref in refs:
            candidate = conn.execute(
                """
                SELECT id FROM decisions
                WHERE id != ?
                  AND meeting_date = ?
                  AND (
                      LOWER(committee_name) LIKE '%' || LOWER(?) || '%'
                      OR ? IS NULL
                  )
                  AND (
                      (drug_name IS NOT NULL AND ? IS NOT NULL AND LOWER(drug_name) = LOWER(?))
                      OR (manufacturer_name IS NOT NULL AND ? IS NOT NULL AND LOWER(manufacturer_name) = LOWER(?))
                  )
                LIMIT 1
                """,
                (
                    ref["decision_id"],
                    ref["referenced_meeting_date"],
                    ref["referenced_committee"] or "",
                    ref["referenced_committee"],
                    ref["drug_name"],
                    ref["drug_name"],
                    ref["manufacturer_name"],
                    ref["manufacturer_name"],
                ),
            ).fetchone()
            if candidate:
                conn.execute(
                    "UPDATE decision_references SET linked_decision_id = ?, is_verified_link = 1 WHERE id = ?",
                    (candidate["id"], ref["id"]),
                )
                linked += 1
        return linked

    def apply_manual_correction(
        self,
        decision_id: int,
        updates: dict[str, Any],
        reason: str = "",
        corrected_by: str = "local_user",
    ) -> dict[str, Any]:
        """Apply manual edits while preserving original extracted values in decision_corrections."""
        allowed_fields = {
            "drug_name",
            "active_ingredients_text",
            "fdc_composition",
            "brand_name",
            "manufacturer_name",
            "strength",
            "dosage_form",
            "route",
            "meeting_date",
            "committee_name",
            "subdivision_name",
            "cdsco_division",
            "application_number",
            "proposal_type",
            "proposal_description",
            "recommendation_summary",
            "exact_recommendation",
            "decision_classification",
            "conditions",
            "final_regulatory_action",
            "verified_regulatory_status",
            "supporting_evidence",
            "verification_status",
        }
        with self.db.transaction() as conn:
            current = conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
            if not current:
                raise ValueError(f"Decision {decision_id} not found")
            current_dict = dict(current)

            changed_fields: list[str] = []
            for field, new_val in updates.items():
                if field not in allowed_fields:
                    continue
                if field == "decision_classification" and new_val not in CONTROLLED_CLASSIFICATIONS:
                    raise ValueError(f"Invalid decision_classification: {new_val}")
                old_val = current_dict.get(field)
                if old_val != new_val:
                    conn.execute(
                        """
                        INSERT INTO decision_corrections
                            (decision_id, field_name, original_value, new_value, corrected_by, reason)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            decision_id,
                            field,
                            None if old_val is None else str(old_val),
                            None if new_val is None else str(new_val),
                            corrected_by,
                            reason,
                        ),
                    )
                    conn.execute(
                        f"UPDATE decisions SET {field} = ?, updated_at = datetime('now') WHERE id = ?",
                        (new_val, decision_id),
                    )
                    changed_fields.append(field)

            if changed_fields:
                new_ver_status = updates.get("verification_status") or "Manually Corrected"
                conn.execute(
                    "UPDATE decisions SET verification_status = ?, updated_at = datetime('now') WHERE id = ?",
                    (new_ver_status, decision_id),
                )
                conn.execute(
                    """
                    UPDATE review_queue
                    SET status = 'corrected', reviewer_notes = ?, resolved_at = datetime('now')
                    WHERE decision_id = ?
                    """,
                    (reason or f"Corrected fields: {', '.join(changed_fields)}", decision_id),
                )

            updated = conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone()
            return dict(updated)

    def log_extraction_error(
        self,
        error_stage: str,
        error_message: str,
        document_id: int | None = None,
        source_url: str | None = None,
        page_number: int | None = None,
        error_type: str | None = None,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO extraction_errors
                    (document_id, source_url, page_number, error_stage, error_type, error_message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (document_id, source_url, page_number, error_stage, error_type, error_message),
            )
