"""Normalized SQLite database schema with FTS5 full-text search indexes."""

from __future__ import annotations

SCHEMA_VERSION = "3.0.0"

SCHEMA_SQL = r"""
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

-- 1. Committees
CREATE TABLE IF NOT EXISTS committees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    url TEXT,
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    discovered_dynamically INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 2. Committee Subdivisions (e.g. SEC therapeutic areas)
CREATE TABLE IF NOT EXISTS committee_subdivisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    committee_id INTEGER NOT NULL REFERENCES committees(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    url TEXT,
    discovered_dynamically INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(committee_id, normalized_name)
);

-- 3. Documents (CDSCO PDFs / minutes / recommendations)
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stable_uid TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    committee_id INTEGER REFERENCES committees(id) ON DELETE SET NULL,
    subdivision_id INTEGER REFERENCES committee_subdivisions(id) ON DELETE SET NULL,
    meeting_date TEXT,                -- ISO YYYY-MM-DD
    publication_date TEXT,            -- ISO YYYY-MM-DD
    meeting_number TEXT,
    source_url TEXT,
    source_page_url TEXT,
    local_pdf_path TEXT,
    file_sha256 TEXT,
    file_size_bytes INTEGER,
    page_count INTEGER DEFAULT 0,
    is_scanned INTEGER NOT NULL DEFAULT 0,
    processing_status TEXT NOT NULL DEFAULT 'discovered', -- discovered, downloaded, extracted, failed, inaccessible
    intended_use_summary TEXT NOT NULL DEFAULT 'UNSPECIFIED',
    verification_status TEXT NOT NULL DEFAULT 'Pending Review',
    data_layer TEXT NOT NULL DEFAULT 'local_extracted', -- shared_verified, local_extracted, pending_review
    dataset_version TEXT,
    decision_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    discovered_at TEXT NOT NULL DEFAULT (datetime('now')),
    downloaded_at TEXT,
    extracted_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_documents_committee ON documents(committee_id);
CREATE INDEX IF NOT EXISTS idx_documents_subdivision ON documents(subdivision_id);
CREATE INDEX IF NOT EXISTS idx_documents_meeting_date ON documents(meeting_date DESC);
CREATE INDEX IF NOT EXISTS idx_documents_source_url ON documents(source_url);
CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(file_sha256);

-- 4. Document Versions (tracks revised PDFs published under same or updated URLs)
CREATE TABLE IF NOT EXISTS document_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL DEFAULT 1,
    file_sha256 TEXT NOT NULL,
    file_size_bytes INTEGER,
    local_pdf_path TEXT,
    source_url TEXT,
    detected_at TEXT NOT NULL DEFAULT (datetime('now')),
    notes TEXT,
    UNIQUE(document_id, file_sha256)
);

-- 5. Meetings
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    committee_id INTEGER NOT NULL REFERENCES committees(id) ON DELETE CASCADE,
    subdivision_id INTEGER REFERENCES committee_subdivisions(id) ON DELETE SET NULL,
    meeting_date TEXT,                -- ISO YYYY-MM-DD
    meeting_number TEXT,
    venue TEXT,
    chairperson TEXT,
    title TEXT,
    document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(committee_id, subdivision_id, meeting_date, meeting_number)
);

CREATE INDEX IF NOT EXISTS idx_meetings_date ON meetings(meeting_date DESC);

-- 6. Manufacturers
CREATE TABLE IF NOT EXISTS manufacturers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT NOT NULL UNIQUE,
    normalized_key TEXT NOT NULL UNIQUE,
    location TEXT,
    country TEXT,
    entity_status TEXT NOT NULL DEFAULT 'valid', -- valid | invalid_non_manufacturer
    entity_audit_reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 7. Manufacturer Aliases
CREATE TABLE IF NOT EXISTS manufacturer_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manufacturer_id INTEGER NOT NULL REFERENCES manufacturers(id) ON DELETE CASCADE,
    alias_name TEXT NOT NULL,
    normalized_alias TEXT NOT NULL UNIQUE,
    is_validated INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_mfr_alias_norm ON manufacturer_aliases(normalized_alias);

-- 8. Ingredients (Canonical API / active pharmaceutical ingredients)
CREATE TABLE IF NOT EXISTS ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT NOT NULL UNIQUE,
    normalized_key TEXT NOT NULL UNIQUE,
    base_moiety_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
    is_salt_form INTEGER NOT NULL DEFAULT 0,
    chemical_class TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ingredients_norm ON ingredients(normalized_key);
CREATE INDEX IF NOT EXISTS idx_ingredients_base ON ingredients(base_moiety_id);

-- 9. Ingredient Aliases (Validated synonyms, alternative spellings, brand names, salt forms, related entities)
CREATE TABLE IF NOT EXISTS ingredient_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
    alias_name TEXT NOT NULL,
    normalized_alias TEXT NOT NULL,
    alias_type TEXT NOT NULL DEFAULT 'synonym', -- synonym, spelling, brand, salt_form, code_name, related_entity
    is_validated INTEGER NOT NULL DEFAULT 1,
    source_evidence TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(normalized_alias, ingredient_id, alias_type)
);

CREATE INDEX IF NOT EXISTS idx_ing_alias_norm ON ingredient_aliases(normalized_alias);
CREATE INDEX IF NOT EXISTS idx_ing_alias_type ON ingredient_aliases(alias_type);

-- 10. Drugs / Products (Single-ingredient products, FDCs, biologics, CAR-T, regulatory subjects)
CREATE TABLE IF NOT EXISTS drugs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stable_uid TEXT UNIQUE,
    canonical_name TEXT NOT NULL,
    normalized_key TEXT NOT NULL UNIQUE,
    composition_signature TEXT,
    brand_name TEXT,
    is_fdc INTEGER NOT NULL DEFAULT 0,
    ingredient_count INTEGER NOT NULL DEFAULT 0,
    fdc_signature TEXT,               -- sorted pipe-separated canonical ingredient IDs e.g. "12|45|89"
    strength TEXT,
    dosage_form TEXT,
    route TEXT,
    synonyms_json TEXT,
    salt_forms_json TEXT,
    published_names_json TEXT,
    human_status TEXT,
    veterinary_status TEXT,
    status_badges_json TEXT,
    regulatory_summary_note TEXT,
    total_records INTEGER NOT NULL DEFAULT 0,
    official_approval_count INTEGER NOT NULL DEFAULT 0,
    committee_rec_count INTEGER NOT NULL DEFAULT 0,
    rejection_count INTEGER NOT NULL DEFAULT 0,
    prohibition_count INTEGER NOT NULL DEFAULT 0,
    restriction_count INTEGER NOT NULL DEFAULT 0,
    manufacturer_count INTEGER NOT NULL DEFAULT 0,
    earliest_event_date TEXT,
    latest_event_date TEXT,
    latest_committee_rec TEXT,
    intended_use_summary TEXT NOT NULL DEFAULT 'UNSPECIFIED',
    is_ambiguous_mapping INTEGER NOT NULL DEFAULT 0,
    mapping_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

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

CREATE INDEX IF NOT EXISTS idx_drugs_fdc_sig ON drugs(fdc_signature);
CREATE INDEX IF NOT EXISTS idx_drugs_is_fdc ON drugs(is_fdc);

-- 11. Drug <-> Ingredients junction table
CREATE TABLE IF NOT EXISTS drug_ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    drug_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
    ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
    strength TEXT,
    position INTEGER NOT NULL DEFAULT 1,
    UNIQUE(drug_id, ingredient_id)
);

CREATE INDEX IF NOT EXISTS idx_drug_ing_drug ON drug_ingredients(drug_id);
CREATE INDEX IF NOT EXISTS idx_drug_ing_ing ON drug_ingredients(ingredient_id);

-- 12. Decisions (Each individual proposal/agenda item/decision is an independently searchable record)
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stable_uid TEXT NOT NULL UNIQUE,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    meeting_id INTEGER REFERENCES meetings(id) ON DELETE SET NULL,
    committee_id INTEGER REFERENCES committees(id) ON DELETE SET NULL,
    subdivision_id INTEGER REFERENCES committee_subdivisions(id) ON DELETE SET NULL,
    drug_id INTEGER REFERENCES drugs(id) ON DELETE SET NULL,
    canonical_drug_id INTEGER REFERENCES drugs(id) ON DELETE SET NULL,
    manufacturer_id INTEGER REFERENCES manufacturers(id) ON DELETE SET NULL,

    -- Meeting & Agenda identifiers
    committee_name TEXT NOT NULL,
    subdivision_name TEXT,
    meeting_date TEXT,                -- ISO YYYY-MM-DD
    publication_date TEXT,            -- ISO YYYY-MM-DD
    meeting_number TEXT,
    agenda_number TEXT,
    cdsco_division TEXT,
    application_number TEXT,

    -- Drug / Product fields (preserving source wording)
    drug_name TEXT,
    active_ingredients_text TEXT,     -- comma/plus-separated canonical names for display & FTS
    fdc_composition TEXT,             -- complete FDC composition if applicable
    is_fdc INTEGER NOT NULL DEFAULT 0,
    ingredient_count INTEGER NOT NULL DEFAULT 0,
    brand_name TEXT,
    manufacturer_name TEXT,
    strength TEXT,
    ingredient_ratio TEXT,
    dosage_form TEXT,
    route TEXT,
    release_characteristics TEXT,
    indication TEXT,
    approval_type TEXT,
    intended_use_category TEXT NOT NULL DEFAULT 'UNSPECIFIED',
    target_species TEXT,
    intended_use_evidence TEXT,
    intended_use_source_page INTEGER,
    intended_use_confidence TEXT NOT NULL DEFAULT 'Low',
    intended_use_verification_status TEXT NOT NULL DEFAULT 'Unverified',
    mapping_status TEXT NOT NULL DEFAULT 'mapped',
    mapping_notes TEXT,
    recovery_classification TEXT,
    parent_decision_id INTEGER REFERENCES decisions(id) ON DELETE SET NULL,

    -- Proposal & Recommendation fields
    proposal_type TEXT,
    proposal_description TEXT,
    recommendation_summary TEXT,
    exact_recommendation TEXT NOT NULL,
    decision_classification TEXT NOT NULL DEFAULT 'Unclear',
    conditions TEXT,

    -- Critical regulatory status separation (Section 6)
    final_regulatory_action TEXT,
    verified_regulatory_status TEXT NOT NULL DEFAULT 'Final regulatory status not independently verified.',
    supporting_evidence TEXT,

    -- Source traceability
    original_pdf_url TEXT,
    source_page_number INTEGER,
    source_raw_text TEXT,

    -- Data quality & provenance
    extraction_confidence TEXT NOT NULL DEFAULT 'Medium', -- High, Medium, Low
    confidence_score REAL NOT NULL DEFAULT 0.7,
    confidence_flags TEXT,            -- JSON array of quality flags
    verification_status TEXT NOT NULL DEFAULT 'Pending Review', -- Verified, Pending Review, Manually Corrected, Unverified
    data_layer TEXT NOT NULL DEFAULT 'local_extracted', -- shared_verified, local_extracted, pending_review
    dataset_version TEXT,

    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_decisions_meeting_date ON decisions(meeting_date DESC);
CREATE INDEX IF NOT EXISTS idx_decisions_committee ON decisions(committee_id);
CREATE INDEX IF NOT EXISTS idx_decisions_subdivision ON decisions(subdivision_id);
CREATE INDEX IF NOT EXISTS idx_decisions_drug ON decisions(drug_id);
CREATE INDEX IF NOT EXISTS idx_decisions_mfr ON decisions(manufacturer_id);
CREATE INDEX IF NOT EXISTS idx_decisions_class ON decisions(decision_classification);
CREATE INDEX IF NOT EXISTS idx_decisions_doc ON decisions(document_id);
CREATE INDEX IF NOT EXISTS idx_decisions_app_no ON decisions(application_number);
CREATE INDEX IF NOT EXISTS idx_decisions_data_layer ON decisions(data_layer);
CREATE INDEX IF NOT EXISTS idx_decisions_canonical_drug ON decisions(canonical_drug_id);
CREATE INDEX IF NOT EXISTS idx_decisions_intended_use ON decisions(intended_use_category);
CREATE INDEX IF NOT EXISTS idx_drugs_stable_uid ON drugs(stable_uid);
CREATE INDEX IF NOT EXISTS idx_drugs_comp_sig ON drugs(composition_signature);
CREATE INDEX IF NOT EXISTS idx_drugs_total_records ON drugs(total_records DESC);
CREATE INDEX IF NOT EXISTS idx_drug_aliases_norm ON drug_aliases(normalized_alias);
CREATE INDEX IF NOT EXISTS idx_documents_intended_use ON documents(intended_use_summary);

-- Direct decision <-> ingredients table for ultra-fast deterministic strict FDC matching
CREATE TABLE IF NOT EXISTS decision_ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
    raw_mention TEXT,
    strength TEXT,
    UNIQUE(decision_id, ingredient_id)
);

CREATE INDEX IF NOT EXISTS idx_dec_ing_dec ON decision_ingredients(decision_id);
CREATE INDEX IF NOT EXISTS idx_dec_ing_ing ON decision_ingredients(ingredient_id);

-- 13. Decision References (Historical meeting references extracted separately)
CREATE TABLE IF NOT EXISTS decision_references (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    referenced_committee TEXT,
    referenced_meeting_number TEXT,
    referenced_meeting_date TEXT,
    referenced_agenda TEXT,
    reference_excerpt TEXT NOT NULL,
    linked_decision_id INTEGER REFERENCES decisions(id) ON DELETE SET NULL,
    is_verified_link INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_dec_ref_dec ON decision_references(decision_id);
CREATE INDEX IF NOT EXISTS idx_dec_ref_linked ON decision_references(linked_decision_id);

-- 14. Scrape History (tracks discovery, historical coverage by committee/subdivision/year)
CREATE TABLE IF NOT EXISTS scrape_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_uid TEXT NOT NULL,
    committee_code TEXT,
    subdivision_name TEXT,
    target_url TEXT,
    year_covered INTEGER,
    status TEXT NOT NULL DEFAULT 'started', -- started, completed, partial, failed, inaccessible
    documents_discovered INTEGER NOT NULL DEFAULT 0,
    documents_downloaded INTEGER NOT NULL DEFAULT 0,
    decisions_extracted INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_scrape_run ON scrape_history(run_uid);
CREATE INDEX IF NOT EXISTS idx_scrape_committee ON scrape_history(committee_code, year_covered);

-- 15. Extraction Errors
CREATE TABLE IF NOT EXISTS extraction_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    source_url TEXT,
    page_number INTEGER,
    error_stage TEXT NOT NULL, -- download, pdf_open, ocr, table_parse, decision_extract, db_insert
    error_type TEXT,
    error_message TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 16. Review Queue (Low-confidence or flagged records)
CREATE TABLE IF NOT EXISTS review_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    flags_json TEXT,
    priority TEXT NOT NULL DEFAULT 'medium', -- high, medium, low
    status TEXT NOT NULL DEFAULT 'pending',  -- pending, approved, corrected, dismissed
    reviewer_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at TEXT,
    UNIQUE(decision_id)
);

-- Manual Correction Audit History (preserves original extracted values)
CREATE TABLE IF NOT EXISTS decision_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL REFERENCES decisions(id) ON DELETE CASCADE,
    field_name TEXT NOT NULL,
    original_value TEXT,
    new_value TEXT,
    corrected_by TEXT NOT NULL DEFAULT 'local_user',
    reason TEXT,
    corrected_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_corrections_dec ON decision_corrections(decision_id);

-- 17. Synchronization History
CREATE TABLE IF NOT EXISTS synchronization_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_type TEXT NOT NULL,          -- snapshot, incremental, check
    target_version TEXT,
    package_name TEXT,
    package_sha256 TEXT,
    status TEXT NOT NULL,             -- started, completed, up_to_date, offline, failed
    records_added INTEGER NOT NULL DEFAULT 0,
    records_updated INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT
);

-- 18. Database Versions
CREATE TABLE IF NOT EXISTS database_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schema_version TEXT NOT NULL,
    shared_dataset_version TEXT,
    last_incremental_seq INTEGER NOT NULL DEFAULT 0,
    manifest_url TEXT,
    applied_at TEXT NOT NULL DEFAULT (datetime('now')),
    notes TEXT
);

-- 19. User Preferences
CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Full-Text Search (FTS5) for decisions
CREATE VIRTUAL TABLE IF NOT EXISTS decisions_fts USING fts5(
    drug_name,
    active_ingredients_text,
    fdc_composition,
    brand_name,
    manufacturer_name,
    committee_name,
    subdivision_name,
    application_number,
    proposal_type,
    proposal_description,
    recommendation_summary,
    exact_recommendation,
    decision_classification,
    conditions,
    content='decisions',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

-- Keep decisions_fts synchronized via triggers
CREATE TRIGGER IF NOT EXISTS decisions_ai AFTER INSERT ON decisions BEGIN
    INSERT INTO decisions_fts(
        rowid, drug_name, active_ingredients_text, fdc_composition, brand_name,
        manufacturer_name, committee_name, subdivision_name, application_number,
        proposal_type, proposal_description, recommendation_summary,
        exact_recommendation, decision_classification, conditions
    ) VALUES (
        new.id, COALESCE(new.drug_name,''), COALESCE(new.active_ingredients_text,''),
        COALESCE(new.fdc_composition,''), COALESCE(new.brand_name,''),
        COALESCE(new.manufacturer_name,''), COALESCE(new.committee_name,''),
        COALESCE(new.subdivision_name,''), COALESCE(new.application_number,''),
        COALESCE(new.proposal_type,''), COALESCE(new.proposal_description,''),
        COALESCE(new.recommendation_summary,''), COALESCE(new.exact_recommendation,''),
        COALESCE(new.decision_classification,''), COALESCE(new.conditions,'')
    );
END;

CREATE TRIGGER IF NOT EXISTS decisions_ad AFTER DELETE ON decisions BEGIN
    INSERT INTO decisions_fts(
        decisions_fts, rowid, drug_name, active_ingredients_text, fdc_composition, brand_name,
        manufacturer_name, committee_name, subdivision_name, application_number,
        proposal_type, proposal_description, recommendation_summary,
        exact_recommendation, decision_classification, conditions
    ) VALUES (
        'delete', old.id, COALESCE(old.drug_name,''), COALESCE(old.active_ingredients_text,''),
        COALESCE(old.fdc_composition,''), COALESCE(old.brand_name,''),
        COALESCE(old.manufacturer_name,''), COALESCE(old.committee_name,''),
        COALESCE(old.subdivision_name,''), COALESCE(old.application_number,''),
        COALESCE(old.proposal_type,''), COALESCE(old.proposal_description,''),
        COALESCE(old.recommendation_summary,''), COALESCE(old.exact_recommendation,''),
        COALESCE(old.decision_classification,''), COALESCE(old.conditions,'')
    );
END;

CREATE TRIGGER IF NOT EXISTS decisions_au AFTER UPDATE ON decisions BEGIN
    INSERT INTO decisions_fts(
        decisions_fts, rowid, drug_name, active_ingredients_text, fdc_composition, brand_name,
        manufacturer_name, committee_name, subdivision_name, application_number,
        proposal_type, proposal_description, recommendation_summary,
        exact_recommendation, decision_classification, conditions
    ) VALUES (
        'delete', old.id, COALESCE(old.drug_name,''), COALESCE(old.active_ingredients_text,''),
        COALESCE(old.fdc_composition,''), COALESCE(old.brand_name,''),
        COALESCE(old.manufacturer_name,''), COALESCE(old.committee_name,''),
        COALESCE(old.subdivision_name,''), COALESCE(old.application_number,''),
        COALESCE(old.proposal_type,''), COALESCE(old.proposal_description,''),
        COALESCE(old.recommendation_summary,''), COALESCE(old.exact_recommendation,''),
        COALESCE(old.decision_classification,''), COALESCE(old.conditions,'')
    );
    INSERT INTO decisions_fts(
        rowid, drug_name, active_ingredients_text, fdc_composition, brand_name,
        manufacturer_name, committee_name, subdivision_name, application_number,
        proposal_type, proposal_description, recommendation_summary,
        exact_recommendation, decision_classification, conditions
    ) VALUES (
        new.id, COALESCE(new.drug_name,''), COALESCE(new.active_ingredients_text,''),
        COALESCE(new.fdc_composition,''), COALESCE(new.brand_name,''),
        COALESCE(new.manufacturer_name,''), COALESCE(new.committee_name,''),
        COALESCE(new.subdivision_name,''), COALESCE(new.application_number,''),
        COALESCE(new.proposal_type,''), COALESCE(new.proposal_description,''),
        COALESCE(new.recommendation_summary,''), COALESCE(new.exact_recommendation,''),
        COALESCE(new.decision_classification,''), COALESCE(new.conditions,'')
    );
END;

-- Full-Text Search (FTS5) for documents
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    title,
    meeting_number,
    source_url,
    content='documents',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, title, meeting_number, source_url)
    VALUES (new.id, COALESCE(new.title,''), COALESCE(new.meeting_number,''), COALESCE(new.source_url,''));
END;

CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, title, meeting_number, source_url)
    VALUES ('delete', old.id, COALESCE(old.title,''), COALESCE(old.meeting_number,''), COALESCE(old.source_url,''));
END;

CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, title, meeting_number, source_url)
    VALUES ('delete', old.id, COALESCE(old.title,''), COALESCE(old.meeting_number,''), COALESCE(old.source_url,''));
    INSERT INTO documents_fts(rowid, title, meeting_number, source_url)
    VALUES (new.id, COALESCE(new.title,''), COALESCE(new.meeting_number,''), COALESCE(new.source_url,''));
END;
"""
