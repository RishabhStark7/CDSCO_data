"""Versioned, Validated Pharmaceutical Ingredient Dictionary (V3).

Distinguishes strictly between:
- true_synonym: pharmacopoeial / INN equivalences (e.g. Acetaminophen <-> Paracetamol)
- alternative_spelling: validated spelling variants (e.g. Amoxycillin -> Amoxicillin)
- chemical_salt_form: distinct salt/hydrate/ester forms linked to a parent molecule
  (preserved verbatim at record level; NEVER assumed therapeutically identical)
- brand_alias: known reference brand names
- investigational_code: developmental/code identifiers

Fuzzy matches are NEVER automatically promoted into this validated dictionary.
"""

from __future__ import annotations

import sqlite3
from typing import Any

DICTIONARY_VERSION = "3.0.0"

# Structured validated pharmaceutical dictionary supplementing db.py SEED_INGREDIENTS
VALIDATED_DICTIONARY_ENTRIES: list[dict[str, Any]] = [
    {
        "canonical": "Zolpidem",
        "inn": "Zolpidem",
        "class": "Imidazopyridine Hypnotic (Sedative)",
        "synonyms": [],
        "spellings": ["Zolpidemum"],
        "brands": ["Ambien", "Stilnox"],
        "codes": [],
        "salts": ["Zolpidem Tartrate", "Zolpidem Hemitartrate", "Zolpidem Tartarate"],
        "evidence": "INN / IP / USP / Ph.Eur validated hypnotic molecule and tartrate/hemitartrate salt forms",
    },
    {
        "canonical": "Ceftriaxone",
        "inn": "Ceftriaxone",
        "class": "Third-Generation Cephalosporin Antibiotic",
        "synonyms": [],
        "spellings": [],
        "brands": ["Rocephin"],
        "codes": [],
        "salts": ["Ceftriaxone Sodium", "Ceftriaxone Disodium"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Sulbactam",
        "inn": "Sulbactam",
        "class": "Beta-Lactamase Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Sulbactam Sodium"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Tazobactam",
        "inn": "Tazobactam",
        "class": "Beta-Lactamase Inhibitor",
        "synonyms": [],
        "spellings": ["Tazobactum"],
        "brands": [],
        "codes": [],
        "salts": ["Tazobactam Sodium"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Cefepime",
        "inn": "Cefepime",
        "class": "Fourth-Generation Cephalosporin Antibiotic",
        "synonyms": [],
        "spellings": ["Cefipime"],
        "brands": ["Maxipime"],
        "codes": [],
        "salts": ["Cefepime Hydrochloride"],
        "evidence": "INN / USP monograph",
    },
    {
        "canonical": "Tadalafil",
        "inn": "Tadalafil",
        "class": "PDE5 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Cialis"],
        "codes": [],
        "salts": [],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Sildenafil",
        "inn": "Sildenafil",
        "class": "PDE5 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Viagra"],
        "codes": [],
        "salts": ["Sildenafil Citrate"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Paracetamol",
        "inn": "Paracetamol",
        "class": "Analgesic / Antipyretic",
        "synonyms": ["Acetaminophen"],
        "spellings": ["Paracetemol"],
        "brands": ["Calpol", "Dolo", "Crocin", "Tylenol"],
        "codes": [],
        "salts": [],
        "evidence": "WHO INN / IP / USP pharmacopoeial equivalence",
    },
    {
        "canonical": "Tofacitinib",
        "inn": "Tofacitinib",
        "class": "JAK Inhibitor",
        "synonyms": [],
        "spellings": ["Tofacitnib"],
        "brands": ["Xeljanz"],
        "codes": [],
        "salts": ["Tofacitinib Citrate"],
        "evidence": "INN / CDSCO SEC validated spelling",
    },
    {
        "canonical": "Dydrogesterone",
        "inn": "Dydrogesterone",
        "class": "Progestogen",
        "synonyms": [],
        "spellings": ["Dydrogestrone", "Dyhydogestrone"],
        "brands": ["Duphaston"],
        "codes": [],
        "salts": [],
        "evidence": "INN / CDSCO SEC validated spelling",
    },
    {
        "canonical": "Methotrexate",
        "inn": "Methotrexate",
        "class": "Antimetabolite / DMARD",
        "synonyms": [],
        "spellings": ["Methotraxate"],
        "brands": [],
        "codes": [],
        "salts": ["Methotrexate Sodium"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Cholecalciferol",
        "inn": "Colecalciferol",
        "class": "Vitamin D Analogue",
        "synonyms": ["Vitamin D3", "Colecalciferol"],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": [],
        "evidence": "WHO INN / IP / USP pharmacopoeial equivalence",
    },
    {
        "canonical": "Semaglutide",
        "inn": "Semaglutide",
        "class": "GLP-1 Receptor Agonist",
        "synonyms": [],
        "spellings": [],
        "brands": ["Ozempic", "Wegovy", "Rybelsus"],
        "codes": [],
        "salts": [],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Brivaracetam",
        "inn": "Brivaracetam",
        "class": "Antiepileptic",
        "synonyms": [],
        "spellings": [],
        "brands": ["Briviact"],
        "codes": [],
        "salts": [],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Lacosamide",
        "inn": "Lacosamide",
        "class": "Antiepileptic",
        "synonyms": [],
        "spellings": [],
        "brands": ["Vimpat"],
        "codes": [],
        "salts": [],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Quetiapine",
        "inn": "Quetiapine",
        "class": "Atypical Antipsychotic",
        "synonyms": [],
        "spellings": [],
        "brands": ["Seroquel"],
        "codes": [],
        "salts": ["Quetiapine Fumarate"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Atropine",
        "inn": "Atropine",
        "class": "Antimuscarinic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Atropine Sulfate", "Atropine Sulphate"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Ursodeoxycholic Acid",
        "inn": "Ursodeoxycholic Acid",
        "class": "Bile Acid",
        "synonyms": ["Ursodiol"],
        "spellings": [],
        "brands": ["Udca"],
        "codes": [],
        "salts": [],
        "evidence": "INN / USP equivalence",
    },
    {
        "canonical": "Clavulanic Acid",
        "inn": "Clavulanic Acid",
        "class": "Beta-Lactamase Inhibitor",
        "synonyms": ["Clavulanate"],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Potassium Clavulanate", "Clavulanate Potassium"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "EDTA",
        "inn": "Edetic Acid",
        "class": "Chelating Agent / Adjuvant",
        "synonyms": ["Edetic Acid", "Disodium Edetate", "Edetate Disodium"],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Disodium Edetate"],
        "evidence": "IP / USP pharmacopoeial monograph",
    },
    {
        "canonical": "Nimesulide",
        "inn": "Nimesulide",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": [],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Metoprolol",
        "inn": "Metoprolol",
        "class": "Beta-1 Blocker",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Metoprolol Succinate", "Metoprolol Tartrate", "Metoprolol Tartarate"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Trimetazidine",
        "inn": "Trimetazidine",
        "class": "Antianginal",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Trimetazidine Hydrochloride", "Trimetazidine Dihydrochloride"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Imeglimin",
        "inn": "Imeglimin",
        "class": "Oral Antidiabetic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Imeglimin Hydrochloride"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Empagliflozin",
        "inn": "Empagliflozin",
        "class": "SGLT2 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Jardiance"],
        "codes": [],
        "salts": [],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Dapagliflozin",
        "inn": "Dapagliflozin",
        "class": "SGLT2 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Forxiga"],
        "codes": [],
        "salts": ["Dapagliflozin Propanediol Monohydrate"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Sitagliptin",
        "inn": "Sitagliptin",
        "class": "DPP-4 Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Januvia"],
        "codes": [],
        "salts": ["Sitagliptin Phosphate", "Sitagliptin Phosphate Monohydrate"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Eliglustat",
        "inn": "Eliglustat",
        "class": "Glucosylceramide Synthase Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Cerdelga"],
        "codes": [],
        "salts": ["Eliglustat Tartrate"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Flavoxate",
        "inn": "Flavoxate",
        "class": "Urinary Antispasmodic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Flavoxate Hydrochloride", "Flavoxate HCl"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Eribulin",
        "inn": "Eribulin",
        "class": "Antineoplastic Microtubule Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Halaven"],
        "codes": [],
        "salts": ["Eribulin Mesylate", "Eribulin Mesilate"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Ketorolac",
        "inn": "Ketorolac",
        "class": "NSAID",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Ketorolac Tromethamine", "Ketorolac Trometamol"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Drotaverine",
        "inn": "Drotaverine",
        "class": "Antispasmodic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Drotaverine Hydrochloride"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Pilocarpine",
        "inn": "Pilocarpine",
        "class": "Cholinergic Agonist",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Pilocarpine Hydrochloride", "Pilocarpine Nitrate"],
        "evidence": "INN / IP / USP monograph",
    },
    {
        "canonical": "Solifenacin",
        "inn": "Solifenacin",
        "class": "Antimuscarinic",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Solifenacin Succinate"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Bisoprolol",
        "inn": "Bisoprolol",
        "class": "Beta-1 Blocker",
        "synonyms": [],
        "spellings": [],
        "brands": [],
        "codes": [],
        "salts": ["Bisoprolol Fumarate"],
        "evidence": "INN / IP monograph",
    },
    {
        "canonical": "Abiraterone",
        "inn": "Abiraterone",
        "class": "Androgen Biosynthesis Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Zytiga"],
        "codes": [],
        "salts": ["Abiraterone Acetate"],
        "evidence": "INN monograph",
    },
    {
        "canonical": "Toceranib",
        "inn": "Toceranib",
        "class": "Veterinary Tyrosine Kinase Inhibitor",
        "synonyms": [],
        "spellings": [],
        "brands": ["Palladia"],
        "codes": [],
        "salts": ["Toceranib Phosphate"],
        "evidence": "INN / Veterinary monograph",
    },
]


def _norm_key(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def seed_v3_ingredient_dictionary(conn: sqlite3.Connection) -> dict[str, int]:
    """Idempotently seed versioned validated ingredient dictionary entries into SQLite."""
    base_added = 0
    aliases_added = 0

    for item in VALIDATED_DICTIONARY_ENTRIES:
        canon = item["canonical"]
        nkey = _norm_key(canon)
        ev = item.get("evidence") or f"Validated V3 Dictionary ({DICTIONARY_VERSION})"

        row = conn.execute(
            "SELECT id FROM ingredients WHERE normalized_key = ? OR LOWER(canonical_name) = LOWER(?)",
            (nkey, canon),
        ).fetchone()
        if not row:
            conn.execute(
                """
                INSERT OR IGNORE INTO ingredients (canonical_name, normalized_key, is_salt_form, chemical_class, notes)
                VALUES (?, ?, 0, ?, ?)
                """,
                (canon, nkey, item.get("class"), ev),
            )
            row = conn.execute(
                "SELECT id FROM ingredients WHERE normalized_key = ? OR LOWER(canonical_name) = LOWER(?)",
                (nkey, canon),
            ).fetchone()
            if row:
                base_added += 1
        if not row:
            continue
        base_id = int(row["id"])

        for alias_type, field_key in (
            ("synonym", "synonyms"),
            ("spelling", "spellings"),
            ("brand", "brands"),
            ("code_name", "codes"),
        ):
            for val in item.get(field_key, []):
                ak = _norm_key(val)
                if not ak:
                    continue
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO ingredient_aliases
                        (ingredient_id, alias_name, normalized_alias, alias_type, is_validated, source_evidence)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (base_id, val, ak, alias_type, ev),
                )
                aliases_added += cur.rowcount

        for salt in item.get("salts", []):
            sk = _norm_key(salt)
            if not sk:
                continue
            srow = conn.execute(
                "SELECT id, base_moiety_id FROM ingredients WHERE normalized_key = ? OR LOWER(canonical_name) = LOWER(?)",
                (sk, salt),
            ).fetchone()
            if not srow:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO ingredients (canonical_name, normalized_key, base_moiety_id, is_salt_form, chemical_class, notes)
                    VALUES (?, ?, ?, 1, ?, ?)
                    """,
                    (salt, sk, base_id, item.get("class"), ev),
                )
            elif not srow["base_moiety_id"] and int(srow["id"]) != base_id:
                conn.execute(
                    "UPDATE ingredients SET base_moiety_id = ?, is_salt_form = 1 WHERE id = ?",
                    (base_id, int(srow["id"])),
                )
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO ingredient_aliases
                    (ingredient_id, alias_name, normalized_alias, alias_type, is_validated, source_evidence)
                VALUES (?, ?, ?, 'salt_form', 1, ?)
                """,
                (base_id, salt, sk, f"Chemical salt form linked to parent molecule ({ev})"),
            )
            aliases_added += cur.rowcount

    return {
        "dictionary_version": DICTIONARY_VERSION,
        "base_ingredients_added": base_added,
        "validated_aliases_added": aliases_added,
    }
