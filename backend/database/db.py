"""SQLite connection management, schema initialization, and default reference seeding."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from backend.config import (
    CORE_COMMITTEES,
    DEFAULT_GITHUB_REPO,
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    get_db_path,
)
from backend.database.schema import SCHEMA_SQL, SCHEMA_VERSION

# Validated pharmaceutical ingredient knowledge base:
# True synonyms & alternative spellings map to the SAME canonical ingredient.
# Chemically distinct salt forms remain separate ingredient rows linked via base_moiety.
SEED_INGREDIENTS: list[dict] = [
    {
        "canonical": "Paracetamol",
        "class": "Analgesic / Antipyretic",
        "synonyms": ["Acetaminophen", "APAP", "N-acetyl-p-aminophenol"],
        "spellings": ["Paracetemol", "Paracetmol"],
        "brands": ["Crocin", "Dolo", "Calpol"],
        "salts": [],
    },
    {
        "canonical": "Tadalafil",
        "class": "PDE5 Inhibitor",
        "synonyms": ["IC351"],
        "spellings": [],
        "brands": ["Cialis"],
        "salts": [],
    },
    {
        "canonical": "Sildenafil",
        "class": "PDE5 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Viagra"],
        "salts": ["Sildenafil Citrate"],
    },
    {
        "canonical": "Metformin",
        "class": "Biguanide Antidiabetic",
        "synonyms": [],
        "spellings": [],
        "brands": ["Glucophage", "Glycomet"],
        "salts": ["Metformin Hydrochloride"],
    },
    {
        "canonical": "Glimepiride",
        "class": "Sulfonylurea Antidiabetic",
        "synonyms": [],
        "spellings": ["Glimepride"],
        "brands": ["Amaryl"],
        "salts": [],
    },
    {
        "canonical": "Voglibose",
        "class": "Alpha-glucosidase Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Sitagliptin",
        "class": "DPP-4 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Januvia"],
        "salts": ["Sitagliptin Phosphate", "Sitagliptin Phosphate Monohydrate"],
    },
    {
        "canonical": "Dapagliflozin",
        "class": "SGLT2 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Forxiga"],
        "salts": ["Dapagliflozin Propanediol Monohydrate"],
    },
    {
        "canonical": "Empagliflozin",
        "class": "SGLT2 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Jardiance"],
        "salts": [],
    },
    {
        "canonical": "Telmisartan",
        "class": "ARB Antihypertensive",
        "synonyms": [],
        "spellings": [],
        "brands": ["Telma"],
        "salts": [],
    },
    {
        "canonical": "Amlodipine",
        "class": "Calcium Channel Blocker",
        "synonyms": [],
        "spellings": [],
        "brands": ["Amlong"],
        "salts": ["Amlodipine Besylate", "Amlodipine Besilate", "S-Amlodipine Besylate"],
    },
    {
        "canonical": "Hydrochlorothiazide",
        "class": "Thiazide Diuretic",
        "synonyms": ["HCTZ"],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Chlorthalidone",
        "class": "Thiazide-like Diuretic",
        "synonyms": ["Chlortalidone"],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Atorvastatin",
        "class": "Statin",
        "synonyms": [],
        "spellings": [],
        "brands": ["Lipitor"],
        "salts": ["Atorvastatin Calcium"],
    },
    {
        "canonical": "Rosuvastatin",
        "class": "Statin",
        "synonyms": [],
        "spellings": [],
        "brands": ["Crestor"],
        "salts": ["Rosuvastatin Calcium"],
    },
    {
        "canonical": "Aspirin",
        "class": "NSAID / Antiplatelet",
        "synonyms": ["Acetylsalicylic Acid", "ASA"],
        "spellings": [],
        "brands": ["Ecosprin"],
        "salts": [],
    },
    {
        "canonical": "Clopidogrel",
        "class": "Antiplatelet",
        "synonyms": [],
        "spellings": [],
        "brands": ["Plavix"],
        "salts": ["Clopidogrel Bisulfate", "Clopidogrel Bisulphate"],
    },
    {
        "canonical": "Ibuprofen",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": ["Brufen"],
        "salts": ["Ibuprofen Lysine", "Ibuprofen Sodium"],
    },
    {
        "canonical": "Diclofenac",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": ["Voveran"],
        "salts": ["Diclofenac Sodium", "Diclofenac Potassium", "Diclofenac Diethylamine"],
    },
    {
        "canonical": "Aceclofenac",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": ["Zerodol"],
        "salts": [],
    },
    {
        "canonical": "Serratiopeptidase",
        "class": "Proteolytic Enzyme",
        "synonyms": ["Serrapeptase"],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Thiocolchicoside",
        "class": "Muscle Relaxant",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Chlorzoxazone",
        "class": "Muscle Relaxant",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Caffeine",
        "class": "CNS Stimulant",
        "synonyms": ["Caffeine Anhydrous"],
        "spellings": [],
        "brands": [],
        "salts": ["Caffeine Citrate"],
    },
    {
        "canonical": "Tramadol",
        "class": "Opioid Analgesic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Tramadol Hydrochloride"],
    },
    {
        "canonical": "Nimesulide",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Mefenamic Acid",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": ["Meftal"],
        "salts": [],
    },
    {
        "canonical": "Pantoprazole",
        "class": "Proton Pump Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Pan"],
        "salts": ["Pantoprazole Sodium"],
    },
    {
        "canonical": "Rabeprazole",
        "class": "Proton Pump Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Rabeprazole Sodium"],
    },
    {
        "canonical": "Omeprazole",
        "class": "Proton Pump Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Omeprazole Magnesium"],
    },
    {
        "canonical": "Domperidone",
        "class": "Prokinetic / Antiemetic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Domperidone Maleate"],
    },
    {
        "canonical": "Levosulpiride",
        "class": "Prokinetic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Amoxicillin",
        "class": "Beta-lactam Antibiotic",
        "synonyms": ["Amoxycillin"],
        "spellings": [],
        "brands": [],
        "salts": ["Amoxicillin Trihydrate", "Amoxicillin Sodium"],
    },
    {
        "canonical": "Clavulanic Acid",
        "class": "Beta-lactamase Inhibitor",
        "synonyms": ["Clavulanate"],
        "spellings": [],
        "brands": [],
        "salts": ["Potassium Clavulanate"],
    },
    {
        "canonical": "Azithromycin",
        "class": "Macrolide Antibiotic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Azithromycin Dihydrate"],
    },
    {
        "canonical": "Cefixime",
        "class": "Cephalosporin Antibiotic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Cefixime Trihydrate"],
    },
    {
        "canonical": "Ofloxacin",
        "class": "Fluoroquinolone Antibiotic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Ornidazole",
        "class": "Nitroimidazole",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Montelukast",
        "class": "Leukotriene Receptor Antagonist",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Montelukast Sodium"],
    },
    {
        "canonical": "Levocetirizine",
        "class": "Antihistamine",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Levocetirizine Dihydrochloride", "Levocetirizine Hydrochloride"],
    },
    {
        "canonical": "Cetirizine",
        "class": "Antihistamine",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Cetirizine Dihydrochloride", "Cetirizine Hydrochloride"],
    },
    {
        "canonical": "Fexofenadine",
        "class": "Antihistamine",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Fexofenadine Hydrochloride"],
    },
    {
        "canonical": "Chlorpheniramine",
        "class": "Antihistamine",
        "synonyms": ["Chlorphenamine"],
        "spellings": [],
        "brands": [],
        "salts": ["Chlorpheniramine Maleate"],
    },
    {
        "canonical": "Phenylephrine",
        "class": "Decongestant",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Phenylephrine Hydrochloride"],
    },
    {
        "canonical": "Dextromethorphan",
        "class": "Antitussive",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Dextromethorphan Hydrobromide"],
    },
    {
        "canonical": "Ambroxol",
        "class": "Mucolytic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Ambroxol Hydrochloride"],
    },
    {
        "canonical": "Guaifenesin",
        "class": "Expectorant",
        "synonyms": ["Guaiphenesin"],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Salbutamol",
        "class": "Beta-2 Agonist",
        "synonyms": ["Albuterol"],
        "spellings": [],
        "brands": [],
        "salts": ["Salbutamol Sulfate", "Salbutamol Sulphate"],
    },
    {
        "canonical": "Adrenaline",
        "class": "Sympathomimetic",
        "synonyms": ["Epinephrine"],
        "spellings": [],
        "brands": [],
        "salts": ["Adrenaline Bitartrate"],
    },
    {
        "canonical": "Lidocaine",
        "class": "Local Anesthetic",
        "synonyms": ["Lignocaine"],
        "spellings": [],
        "brands": [],
        "salts": ["Lidocaine Hydrochloride"],
    },
    {
        "canonical": "Furosemide",
        "class": "Loop Diuretic",
        "synonyms": ["Frusemide"],
        "spellings": [],
        "brands": ["Lasix"],
        "salts": [],
    },
    {
        "canonical": "Denecimig",
        "class": "Bispecific Antibody (Haematology)",
        "synonyms": ["NN7769", "Mim8"],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Marstacimab",
        "class": "Anti-TFPI Monoclonal Antibody (Haematology)",
        "synonyms": ["PF-06741086"],
        "spellings": [],
        "brands": ["Hympavzi"],
        "salts": [],
    },
    {
        "canonical": "Rurioctocog Alfa Pegol",
        "class": "PEGylated Recombinant Human FVIII",
        "synonyms": ["PEGylated Recombinant Human FVIII", "BAX 855"],
        "spellings": [],
        "brands": ["ADYNOVATE"],
        "salts": [],
    },
    {
        "canonical": "LOMACART",
        "class": "Third-Generation CAR-T Cell Therapy",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Lindane",
        "class": "Organochlorine Antiparasitic (Scabicide / Pediculicide)",
        "synonyms": ["Gamma Benzene Hexachloride", "Gamma-HCH"],
        "spellings": [],
        "brands": [],
        "salts": [],
    },
    {
        "canonical": "Nicotine",
        "class": "Nicotinic Agonist / Smoking Cessation",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "salts": ["Nicotine Polacrilex", "Nicotine Dihydrate Ditartrate", "Nicotine Bitartrate"],
    },
]


def _norm_key(text: str) -> str:
    return " ".join(text.strip().lower().split())


class DatabaseManager:
    """Thread-safe SQLite database manager with WAL mode and transactional helpers."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA busy_timeout = 15000;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self.connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create schema tables, indexes, FTS5 tables, run idempotent v2/v3/v4 schema extension, and seed core reference data."""
        from backend.database.migrations import ensure_v2_schema, ensure_v4_schema
        from backend.drug_intelligence.dictionary import seed_v3_ingredient_dictionary

        with self.transaction() as conn:
            conn.executescript(SCHEMA_SQL)
            ensure_v2_schema(conn)
            ensure_v4_schema(conn)
            self._seed_committees(conn)
            self._seed_ingredients(conn)
            seed_v3_ingredient_dictionary(conn)
            self._seed_version_and_prefs(conn)

    def _seed_committees(self, conn: sqlite3.Connection) -> None:
        for c in CORE_COMMITTEES:
            url = f"https://cdsco.gov.in{c['url_path']}"
            conn.execute(
                """
                INSERT INTO committees (code, name, url, description, discovered_dynamically)
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(code) DO UPDATE SET
                    name = COALESCE(NULLIF(excluded.name, ''), committees.name),
                    url = COALESCE(NULLIF(excluded.url, ''), committees.url)
                """,
                (c["code"], c["name"], url, c["description"]),
            )

    def _seed_ingredients(self, conn: sqlite3.Connection) -> None:
        for item in SEED_INGREDIENTS:
            canon = item["canonical"]
            nkey = _norm_key(canon)
            conn.execute(
                """
                INSERT INTO ingredients (canonical_name, normalized_key, is_salt_form, chemical_class)
                VALUES (?, ?, 0, ?)
                ON CONFLICT(normalized_key) DO NOTHING
                """,
                (canon, nkey, item.get("class")),
            )
            row = conn.execute(
                "SELECT id FROM ingredients WHERE normalized_key = ?", (nkey,)
            ).fetchone()
            if not row:
                continue
            base_id = row["id"]

            for syn in item.get("synonyms", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO ingredient_aliases
                        (ingredient_id, alias_name, normalized_alias, alias_type, is_validated, source_evidence)
                    VALUES (?, ?, ?, 'synonym', 1, 'Validated pharmacopoeial/INN synonym')
                    """,
                    (base_id, syn, _norm_key(syn)),
                )
            for sp in item.get("spellings", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO ingredient_aliases
                        (ingredient_id, alias_name, normalized_alias, alias_type, is_validated, source_evidence)
                    VALUES (?, ?, ?, 'spelling', 1, 'Alternative spelling')
                    """,
                    (base_id, sp, _norm_key(sp)),
                )
            for br in item.get("brands", []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO ingredient_aliases
                        (ingredient_id, alias_name, normalized_alias, alias_type, is_validated, source_evidence)
                    VALUES (?, ?, ?, 'brand', 1, 'Known reference brand')
                    """,
                    (base_id, br, _norm_key(br)),
                )
            # Chemically distinct salt forms stay distinct ingredient rows linked via base_moiety_id
            for salt in item.get("salts", []):
                skey = _norm_key(salt)
                conn.execute(
                    """
                    INSERT INTO ingredients (canonical_name, normalized_key, base_moiety_id, is_salt_form, chemical_class)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT(normalized_key) DO UPDATE SET base_moiety_id = COALESCE(ingredients.base_moiety_id, excluded.base_moiety_id)
                    """,
                    (salt, skey, base_id, item.get("class")),
                )
                srow = conn.execute(
                    "SELECT id FROM ingredients WHERE normalized_key = ?", (skey,)
                ).fetchone()
                if srow:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO ingredient_aliases
                            (ingredient_id, alias_name, normalized_alias, alias_type, is_validated, source_evidence)
                        VALUES (?, ?, ?, 'salt_form', 1, 'Chemically distinct salt form linked to base moiety')
                        """,
                        (base_id, salt, skey),
                    )

    def _seed_version_and_prefs(self, conn: sqlite3.Connection) -> None:
        vrow = conn.execute("SELECT COUNT(*) AS cnt FROM database_versions").fetchone()
        if vrow["cnt"] == 0:
            conn.execute(
                """
                INSERT INTO database_versions (schema_version, shared_dataset_version, last_incremental_seq, notes)
                VALUES (?, NULL, 0, 'Initial local SQLite initialization')
                """,
                (SCHEMA_VERSION,),
            )

        defaults = {
            "ollama_base_url": DEFAULT_OLLAMA_BASE_URL,
            "ollama_model": DEFAULT_OLLAMA_MODEL,
            "github_repo": DEFAULT_GITHUB_REPO,
            "auto_update_on_startup": "true",
            "auto_scrape_on_startup": "true",
            "initial_backfill_completed": "false",
            "scrape_max_new_docs_per_run": "0",
            "download_concurrency": "4",
            "request_delay_seconds": "0.6",
            "default_sort_order": "newest",
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO user_preferences (key, value) VALUES (?, ?)",
                (k, v),
            )

    def rebuild_fts_indexes(self) -> None:
        """Rebuild SQLite FTS5 indexes cleanly."""
        with self.transaction() as conn:
            conn.execute("INSERT INTO decisions_fts(decisions_fts) VALUES('rebuild');")
            conn.execute("INSERT INTO documents_fts(documents_fts) VALUES('rebuild');")


_default_db: DatabaseManager | None = None


def get_db() -> DatabaseManager:
    global _default_db
    if _default_db is None:
        _default_db = DatabaseManager()
        _default_db.initialize()
    return _default_db


def reset_default_db(db_path: Path | str | None = None) -> DatabaseManager:
    """Reset the singleton DB manager (used in tests and custom path startups)."""
    global _default_db
    _default_db = DatabaseManager(db_path=db_path)
    _default_db.initialize()
    return _default_db
