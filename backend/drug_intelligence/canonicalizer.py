"""Canonical Drug Entity Resolution Engine.

Consolidates regulatory records referring to the same canonical active ingredient or
fixed-dose combination (FDC) into a single canonical drug entity while preserving:
- All original decision wording, salt forms, strengths, ratios, dosage forms, and routes
- Strict chemical separation (never merging distinct active ingredients without validated
  pharmacopoeial/INN equivalence, and never merging A+B with A+B+C)
- Order-independent FDC identity (Ceftriaxone + Sulbactam == Sulbactam + Ceftriaxone)
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from backend.search.normalizer import norm_text

# Conservative list of pharmaceutical counter-ion / hydrate suffixes that can safely be
# stripped to derive a base active moiety ONLY when the remaining stem is a valid organic
# drug name (NOT an inorganic metal/element base like Bismuth, Calcium, Magnesium, etc.).
_INORGANIC_BASE_GUARD = {
    "aluminium",
    "aluminum",
    "ammonium",
    "barium",
    "bismuth",
    "boric",
    "calcium",
    "copper",
    "ferric",
    "ferrous",
    "gold",
    "hydrogen",
    "iodine",
    "iron",
    "lithium",
    "magnesium",
    "manganese",
    "mercury",
    "potassium",
    "selenium",
    "silver",
    "sodium",
    "strontium",
    "zinc",
}

# Longer multi-word salt/hydrate/ester suffixes first so longest match strips cleanly.
_STRIPPABLE_SALT_SUFFIXES = sorted(
    [
        "sodium dihydrate",
        "sodium monohydrate",
        "sodium trihydrate",
        "sodium sesquihydrate",
        "sodium anhydrous",
        "sodium sterile",
        "potassium clavulanate",  # guarded below: clavulanate is an active!
        "hydrochloride monohydrate",
        "hydrochloride dihydrate",
        "dihydrochloride monohydrate",
        "dihydrochloride dihydrate",
        "calcium dihydrate",
        "calcium trihydrate",
        "magnesium trihydrate",
        "magnesium dihydrate",
        "dihydrate ditartrate",
        "sodium phosphate",
        "sodium succinate",
        "sodium citrate",
        "disodium edetate",
        "potassium citrate",
        "meglumine",
        "tromethamine",
        "trometamol",
        "polacrilex",
        "hydrochloride",
        "dihydrochloride",
        "trihydrochloride",
        "hydrobromide",
        "dihydrobromide",
        "besylate",
        "besilate",
        "mesylate",
        "mesilate",
        "tosylate",
        "tosilate",
        "esylate",
        "maleate",
        "fumarate",
        "hemifumarate",
        "difumarate",
        "tartrate",
        "bitartrate",
        "ditartrate",
        "succinate",
        "citrate",
        "oxalate",
        "malate",
        "lactate",
        "gluconate",
        "acetate",
        "benzoate",
        "salicylate",
        "stearate",
        "palmitate",
        "propionate",
        "dipropionate",
        "furoate",
        "valerate",
        "butyrate",
        "decanoate",
        "enanthate",
        "cypionate",
        "undecanoate",
        "pamoate",
        "embonate",
        "xinafoate",
        "hyclate",
        "estolate",
        "ethylsuccinate",
        "axetil",
        "proxetil",
        "pivoxil",
        "medoxomil",
        "mofetil",
        "kamlofin",
        "phosphate",
        "diphosphate",
        "sulfate",
        "sulphate",
        "bisulfate",
        "bisulphate",
        "hemisulfate",
        "hemisulphate",
        "nitrate",
        "carbonate",
        "bicarbonate",
        "chloride",
        "bromide",
        "iodide",
        "sodium",
        "disodium",
        "trisodium",
        "potassium",
        "dipotassium",
        "calcium",
        "magnesium",
        "trihydrate",
        "dihydrate",
        "monohydrate",
        "hemihydrate",
        "sesquihydrate",
        "pentahydrate",
        "hydrate",
        "anhydrous",
        "hcl",
        "hbr",
        "na",
    ],
    key=len,
    reverse=True,
)
# Never strip "potassium clavulanate" wholesale; clavulanate -> clavulanic acid is handled via aliases
_STRIPPABLE_SALT_SUFFIXES = [s for s in _STRIPPABLE_SALT_SUFFIXES if "clavulanate" not in s]

# Validated high-confidence pharmacopoeial / INN equivalences supplementing SEED_INGREDIENTS
_BUILTIN_SYNONYMS: dict[str, str] = {
    "acetaminophen": "Paracetamol",
    "paracetamol": "Paracetamol",
    "lignocaine": "Lidocaine",
    "lidocaine": "Lidocaine",
    "epinephrine": "Adrenaline",
    "adrenaline": "Adrenaline",
    "albuterol": "Salbutamol",
    "salbutamol": "Salbutamol",
    "frusemide": "Furosemide",
    "furosemide": "Furosemide",
    "amoxycillin": "Amoxicillin",
    "amoxicillin": "Amoxicillin",
    "guaiphenesin": "Guaifenesin",
    "guaifenesin": "Guaifenesin",
    "chlorphenamine": "Chlorpheniramine",
    "chlorpheniramine": "Chlorpheniramine",
    "clavulanate": "Clavulanic Acid",
    "clavulanate potassium": "Clavulanic Acid",
    "potassium clavulanate": "Clavulanic Acid",
    "clavulanic acid": "Clavulanic Acid",
    "disodium edetate": "EDTA",
    "edetate disodium": "EDTA",
    "edta": "EDTA",
    "edetic acid": "EDTA",
    "ceftriaxone": "Ceftriaxone",
    "sulbactam": "Sulbactam",
    "tazobactam": "Tazobactam",
    "cefepime": "Cefepime",
    "cefipime": "Cefepime",
    "tazobactum": "Tazobactam",
    "diclofenac": "Diclofenac",
    "nimesulide": "Nimesulide",
    "colistin": "Colistin",
    "chloramphenicol": "Chloramphenicol",
    "gamma benzene hexachloride": "Lindane",
    "gamma-hch": "Lindane",
    "lindane": "Lindane",
    "eslicarbazepine": "Eslicarbazepine",
    "bismuth sub nitrate": "Bismuth Subnitrate",
    "bismuth subnitrate": "Bismuth Subnitrate",
}

# Patterns marking purely administrative / policy DTAB / DCC agenda titles (NOT drug products)
_NON_DRUG_POLICY_PATTERNS = [
    re.compile(r"^\s*\(?\s*additional\s+agenda", re.I),
    re.compile(r"^\s*consideration\s+of\s+(?:the\s+)?(?:proposal|report|matter|request|representation|draft|issue|agenda|minutes|recommendation|amendment)", re.I),
    re.compile(r"^\s*(?:draft\s+)?(?:notification|amendment|rules?)\s+(?:for|to|regarding|under)\b", re.I),
    re.compile(r"^\s*(?:minutes|action\s+taken\s+report|confirmation\s+of\s+minutes|review\s+of\s+minutes)\b", re.I),
    re.compile(r"^\s*(?:proposal|representation|matter|issue)\s+(?:for|regarding|to|on)\s+(?:amendment|notification|inclusion|deletion|revision|constitution|framing|guideline|schedule|rule)", re.I),
    re.compile(r"^\s*constitution\s+of\s+(?:sub-?committee|committee|expert)", re.I),
    re.compile(r"^\s*status\s+of\s+action\s+taken", re.I),
    re.compile(r"^\s*(?:agenda\s+item|item\s+no\.?)\s*\d*$", re.I),
    re.compile(r"^\s*\d+(?:st|nd|rd|th)\s+(?:dcc|dtab|sec|ndac|ind|cbbtdec|apex|technical)\b.*(?:held\s+on|meeting|minutes)", re.I),
    re.compile(r"^\s*(?:minutes\s+of\s+the\s+)?\d+(?:st|nd|rd|th)?\s*(?:meeting|dcc|dtab|cbbtdec)\s+(?:minutes|held\s+on)\b", re.I),
]

# File number / table header prefixes found in SEC / IND / VET extractions
_FILE_PREFIX_PATTERNS = [
    re.compile(r"^\s*file\s+name\s*&\s*drug\s+name\s*,?\s*strength\s*[:\-]?\s*", re.I),
    re.compile(r"^\s*drug\s+name\s*,?\s*strength\s*[:\-]?\s*", re.I),
    re.compile(r"^\s*notification\s+(?:regarding|for|to)\s+(?:banning|prohibiting|prohibition\s+of|restricting|restriction\s+of|the\s+ban\s+on)?\s*", re.I),
    re.compile(
        r"^\s*(?:f\.?\s*no\.?\s*[:\-]?\s*|file\s+no\.?\s*[:\-]?\s*)?"
        r"(?:vet|nd|ct|ind|bio|fdc|imp|snd|gct|m/s)[\s/:\-_]*(?:form\s*44[\s/:\-_]*)?"
        r"(?:[a-z]{1,4}[\s/:\-_]*)?[\d\(\)\-\s/]{4,35}(?:eoffice|dc|vet|ct|nd)?[\s:\-]*",
        re.I,
    ),
    re.compile(r"^\s*f\.?\s*no\.?\s*[:\-]?\s*[a-z0-9\-\(\)/\s]{4,35}?\s+(?=[A-Z][a-z]{3,})", re.I),
    re.compile(r"^\s*(?:fdc\s+of|fixed\s+dose\s+combination\s+of|combination\s+of|bulk\s+drug\s+|new\s+drug\s+)", re.I),
]

# Parenthetical annotations that describe regulatory scope / brand / salt rather than an ingredient
_PAREN_NOISE_RE = re.compile(
    r"\(\s*(?:additional\s+[^)]*|brand\s+name[^)]*|new\s+drug[^)]*|fdc[^)]*|bulk\s+drug[^)]*|"
    r"veterinary[^)]*|for\s+(?:human|animal|veterinary|dogs?|cats?|cows?|cattle|poultry|oral|iv|im|ophthalmic|topical|injection)[^)]*|"
    r"as\s+[a-z\s\-]+|eq\.?\s*to\s+[^)]*|equivalent\s+to\s+[^)]*|sterile[^)]*|ip|bp|usp|ph\.?\s*eur\.?|"
    r"removal\s+of\s+condition[^)]*|revised[^)]*|import[^)]*|manufacture[^)]*|each\s+[^)]*|"
    r"[\d.,/\s]+(?:mg|mcg|ug|g|gm|ml|iu|%|w/v|w/w|v/v)[^)]*)\s*\)",
    re.I,
)

# Dosage forms / routes / pack qualifiers stripped when extracting canonical ingredient names
_DOSAGE_FORM_WORDS = (
    r"film[\s\-]*coated\s+tablets?|sugar[\s\-]*coated\s+tablets?|enteric[\s\-]*coated\s+tablets?|"
    r"chewable\s+tablets?|dispersible\s+tablets?|effervescent\s+tablets?|orodispersible\s+tablets?|"
    r"mouth\s+dissolving\s+tablets?|sustained[\s\-]*release\s+tablets?|extended[\s\-]*release\s+tablets?|"
    r"controlled[\s\-]*release\s+tablets?|modified[\s\-]*release\s+tablets?|delayed[\s\-]*release\s+tablets?|"
    r"bilayer(?:ed)?\s+tablets?|uncoated\s+tablets?|sublingual\s+tablets?|vaginal\s+tablets?|"
    r"hard\s+gelatin\s+capsules?|soft\s+gelatin\s+capsules?|softgel\s+capsules?|sustained[\s\-]*release\s+capsules?|"
    r"extended[\s\-]*release\s+capsules?|delayed[\s\-]*release\s+capsules?|modified[\s\-]*release\s+capsules?|"
    r"intramammary\s+suspension|oral\s+suspension|ophthalmic\s+suspension|nasal\s+suspension|"
    r"dry\s+powder\s+for\s+(?:injection|infusion|inhalation|oral\s+suspension)|"
    r"lyophilized\s+powder\s+for\s+(?:injection|infusion)|powder\s+for\s+(?:injection|infusion|oral\s+solution|oral\s+suspension)|"
    r"concentrate\s+for\s+solution\s+for\s+infusion|solution\s+for\s+(?:injection|infusion)|"
    r"for\s+injection|for\s+infusion|for\s+iv\s+use|for\s+im\s+use|for\s+oral\s+use|"
    r"soluble\s+powder|oral\s+powder|dusting\s+powder|topical\s+gel|ophthalmic\s+solution|eye\s+drops|ear\s+drops|nasal\s+spray|"
    r"oral\s+solution|oral\s+drops|dry\s+syrup|oral\s+syrup|metered\s+dose\s+inhaler|dry\s+powder\s+inhaler|"
    r"pre[\-\s]*filled\s+syringe|transdermal\s+patch|"
    r"tablets?|tabs?\.?|capsules?|caps?\.?|injections?|inj\.?|infusions?|syrups?|suspensions?|"
    r"solutions?|powders?|creams?|ointments?|gels?|lotions?|drops?|sprays?|inhalers?|rotacaps?|"
    r"respules?|suppositories?|pessaries?|granules?|sachets?|emulsions?|shampoos?|lozenges?|"
    r"pastilles?|patches?|implants?|vials?|ampoules?|syringes?|cartridges?|otic|ophthalmic|topical|parenteral|"
    r"intramammary|intramuscular|intravenous|subcutaneous|intrathecal|intravitreal|chewable|dispersible|soluble|"
    r"sustained[\s\-]*release|extended[\s\-]*release|controlled[\s\-]*release|modified[\s\-]*release|delayed[\s\-]*release|"
    r"immediate[\s\-]*release|prolonged[\s\-]*release|gastro[\s\-]*resistant"
)
_DOSAGE_FORM_RE = re.compile(rf"\b(?:{_DOSAGE_FORM_WORDS})\b", re.I)

# Strength / quantity expressions
_STRENGTH_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?(?:\s*[/\-]\s*\d+(?:\.\d+)?)*\s*"
    r"(?:mg|mcg|μg|ug|gm|g|kg|ml|l|iu|kiu|miu|units?|meq|mmol|%|%w/v|%w/w|%v/v|w/v|w/w|v/v|ppm|billion|million|lakhs?|cfu|pfu)"
    r"(?:\s*/\s*(?:\d+(?:\.\d+)?\s*)?(?:ml|g|gm|vial|dose|tablet|cap(?:sule)?|puff|actuation|spray|drop|syringe|ampoule|kg|5\s*ml))?|"
    r"\bper\s+(?:vial|dose|tablet|capsule|ml|syringe|ampoule|sachet|actuation|puff|g|gm|5\s*ml)\b|"
    r"\beach\s+(?:tablet|capsule|vial|ml|5\s*ml|g|gm|sachet|syringe)\s+contains?\b|"
    r"\b\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?\b)",
    re.I,
)

# Standalone trailing numbers or pharmacopoeia tags
_PHARMACOPOEIA_RE = re.compile(r"\b(?:i\.?p\.?|b\.?p\.?|u\.?s\.?p\.?|ph\.?\s*eur\.?|jp|ih|in[\-\s]*house)\b", re.I)
_TRAILING_CLAUSE_RE = re.compile(
    r"\b(?:for\s+(?:dogs?|cats?|cows?|cattle|calves|horses?|poultry|broilers?|swine|pigs?|sheep|goats?|animals?|veterinary\s+use|human\s+use|treatment\s+of.*)|"
    r"formulations?\s+(?:for\s+)?(?:human|animal|veterinary|children|pediatric|paediatric|use\s+in\s+human|below\s+\d+).*|"
    r"(?:above|below|exceeding|more\s+than|less\s+than)\s+\d+(?:\.\d+)?\s*(?:mg|mcg|ug|g|gm|ml|%|years?).*|"
    r"in\s+(?:immediate|sustained|extended|controlled|modified|delayed)[\s\-]*release.*|"
    r"in\s+(?:children|paediatric|pediatric|infants|animals?|food[\s\-]*producing\s+animals?).*|"
    r"additional\s+(?:strength|indication|pack\s+size|dosage\s+form|route).*|"
    r"brand\s+name\s*[:\-]?.*)\s*$",
    re.I,
)

_EQ_TO_RE = re.compile(r"^(?P<salt>.+?)\s+(?:eq\.?\s*(?:to)?|equivalent\s+to)\s+(?P<base>.+)$", re.I)
_AS_SALT_RE = re.compile(r"^(?P<base>.+?)\s*\(\s*as\s+(?P<salt>[^)]+)\s*\)(?P<rest>.*)$", re.I)


def compute_drug_stable_uid(composition_signature: str) -> str:
    """Deterministic, stable canonical Drug ID from normalized sorted composition signature."""
    digest = hashlib.sha256(composition_signature.encode("utf-8")).hexdigest()[:16].upper()
    return f"CDSCO-DRUG-{digest}"


def _smart_title_case(name: str) -> str:
    """Preserve pharmacopoeial acronyms (EDTA, ORS, BCG, HCl, etc.) while formatting clean display names."""
    acronyms = {"edta", "ors", "bcg", "hiv", "hbv", "hcv", "hpv", "ig", "ivig", "pvp", "peg", "dna", "rna", "mrna", "tpa", "dpt", "dtap", "mmr", "opv", "ipv", "tt", "td", "b1", "b2", "b3", "b5", "b6", "b9", "b12", "c", "d", "d2", "d3", "e", "k", "k1", "k2"}
    words = name.split()
    out: list[str] = []
    for w in words:
        lw = w.lower()
        if lw in acronyms or (len(w) <= 4 and w.isupper() and w.isalpha()):
            out.append(w.upper())
        elif "-" in w:
            parts = w.split("-")
            out.append("-".join(p.upper() if p.lower() in acronyms else p.capitalize() for p in parts))
        else:
            out.append(w.capitalize())
    return " ".join(out)


def extract_formulation_details(decision: dict[str, Any]) -> dict[str, str | None]:
    """Extract preserved formulation metadata (strength, ratio, dosage_form, route, release, indication, approval_type)."""
    raw_name = (decision.get("drug_name") or "").strip()
    rec = (decision.get("exact_recommendation") or "").strip()
    prop = (decision.get("proposal_description") or "").strip()
    combined = f"{raw_name} {prop} {rec}"

    strength = (decision.get("strength") or "").strip() or None
    if not strength:
        found = [m.group(0).strip() for m in _STRENGTH_RE.finditer(raw_name)]
        if found:
            strength = ", ".join(dict.fromkeys(found))[:240]

    # Ratio detection (e.g., 2:1, 4:1, 1000mg/500mg)
    ratio = (decision.get("ingredient_ratio") or "").strip() or None
    if not ratio:
        rm = re.search(r"\b(\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)?)\b", combined)
        if rm:
            ratio = rm.group(1).replace(" ", "")

    dosage_form = (decision.get("dosage_form") or "").strip() or None
    if not dosage_form:
        dm = _DOSAGE_FORM_RE.search(raw_name) or _DOSAGE_FORM_RE.search(prop[:220])
        if dm:
            dosage_form = dm.group(0).strip()

    route = (decision.get("route") or "").strip() or None
    if not route:
        for pat, lbl in [
            (r"\b(?:i\.?v\.?|intravenous)\b", "Intravenous"),
            (r"\b(?:i\.?m\.?|intramuscular)\b", "Intramuscular"),
            (r"\b(?:s\.?c\.?|subcutaneous)\b", "Subcutaneous"),
            (r"\bintramammary\b", "Intramammary"),
            (r"\b(?:ophthalmic|eye\s+drops?)\b", "Ophthalmic"),
            (r"\b(?:otic|ear\s+drops?)\b", "Otic"),
            (r"\b(?:nasal|intranasal)\b", "Nasal"),
            (r"\b(?:inhalation|inhaler|nebulis|respule)\b", "Inhalation"),
            (r"\b(?:topical|cream|ointment|lotion|dermal|transdermal)\b", "Topical"),
            (r"\b(?:vaginal|pessar)\b", "Vaginal"),
            (r"\b(?:rectal|suppositor)\b", "Rectal"),
            (r"\b(?:oral|tablet|capsule|syrup|chewable|dispersible|lozenge)\b", "Oral"),
            (r"\b(?:injection|infusion|parenteral)\b", "Parenteral"),
        ]:
            if re.search(pat, f"{raw_name} {dosage_form or ''}", re.I):
                route = lbl
                break

    release = (decision.get("release_characteristics") or "").strip() or None
    if not release:
        for pat, lbl in [
            (r"\b(?:sustained[\s\-]*release|\bsr\b)\b", "Sustained Release (SR)"),
            (r"\b(?:extended[\s\-]*release|\ber\b|\bxr\b)\b", "Extended Release (ER/XR)"),
            (r"\b(?:controlled[\s\-]*release|\bcr\b)\b", "Controlled Release (CR)"),
            (r"\b(?:modified[\s\-]*release|\bmr\b)\b", "Modified Release (MR)"),
            (r"\b(?:delayed[\s\-]*release|\bdr\b|enteric[\s\-]*coated|gastro[\s\-]*resistant)\b", "Delayed / Enteric-Coated Release"),
            (r"\b(?:immediate[\s\-]*release|\bir\b)\b", "Immediate Release"),
            (r"\b(?:orodispersible|mouth\s+dissolving|dispersible)\b", "Dispersible / ODT"),
        ]:
            if re.search(pat, f"{raw_name} {prop[:220]}", re.I):
                release = lbl
                break

    indication = (decision.get("indication") or "").strip() or None
    if not indication:
        im = re.search(
            r"(?:Indication\s*[:\-]\s*|for\s+the\s+treatment\s+of\s+|indicated\s+(?:for|in)\s+)([^\n.;]{8,280})",
            f"{rec}\n{prop}",
            re.I,
        )
        if im:
            ind_val = re.sub(r"\s*Date\s+of\s+Approval.*$", "", im.group(1), flags=re.I).strip(" .:-")
            if ind_val and ind_val.lower() not in ("as approved", "not available", "n/a"):
                indication = ind_val[:280]
            elif ind_val.lower() == "as approved":
                indication = "As approved"

    # Approval type classification
    approval_type = (decision.get("approval_type") or "").strip() or None
    if not approval_type:
        low_all = f"{raw_name} {rec} {prop}".lower()
        comm_low = (decision.get("committee_name") or "").lower()
        ver_low = (decision.get("verified_regulatory_status") or "").lower()
        if "officially approved" in ver_low or "approved new drugs" in comm_low:
            if "additional strength" in low_all:
                approval_type = "Additional Strength Approval"
            elif "additional indication" in low_all or "new indication" in low_all:
                approval_type = "Additional Indication Approval"
            elif "additional dosage form" in low_all or "new dosage form" in low_all:
                approval_type = "Additional Dosage Form Approval"
            elif decision.get("is_fdc") or (decision.get("subdivision_name") or "").upper() == "FDC":
                approval_type = "Official FDC Approval"
            else:
                approval_type = "Official New Drug Approval"
        elif "indication expansion" in (decision.get("decision_classification") or "").lower():
            approval_type = "Indication Expansion Recommendation"
        elif "clinical trial" in (decision.get("decision_classification") or "").lower():
            approval_type = "Clinical Trial Permission"
        elif "package insert" in (decision.get("decision_classification") or "").lower():
            approval_type = "Label / Package Insert Update"

    return {
        "strength": strength,
        "ingredient_ratio": ratio,
        "dosage_form": dosage_form,
        "route": route,
        "release_characteristics": release,
        "indication": indication,
        "approval_type": approval_type,
    }


@dataclass
class CanonicalDrugResolution:
    """Resolved canonical drug identity for a single regulatory decision."""

    is_drug_entity: bool = False
    stable_uid: str | None = None
    canonical_name: str | None = None
    composition_signature: str | None = None
    is_fdc: bool = False
    ingredient_count: int = 0
    canonical_ingredients: list[dict[str, Any]] = field(default_factory=list)
    salt_forms: list[str] = field(default_factory=list)
    published_name: str | None = None
    mapping_status: str = "unmapped"  # mapped | ambiguous | unmapped_non_drug | unmapped_missing_name
    is_ambiguous: bool = False
    mapping_notes: str | None = None


class CanonicalIngredientResolver:
    """In-memory accelerated resolver backed by the SQLite ingredients & ingredient_aliases tables."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._ing_by_id: dict[int, dict[str, Any]] = {}
        self._ing_by_key: dict[str, int] = {}
        self._alias_to_ing: dict[str, int] = {}
        self._load_dictionary()

    def _load_dictionary(self) -> None:
        for r in self._conn.execute(
            "SELECT id, canonical_name, normalized_key, base_moiety_id, is_salt_form FROM ingredients"
        ).fetchall():
            rec = dict(r)
            iid = int(rec["id"])
            self._ing_by_id[iid] = rec
            self._ing_by_key[rec["normalized_key"]] = iid

        for r in self._conn.execute(
            "SELECT ingredient_id, normalized_alias, is_validated FROM ingredient_aliases WHERE is_validated = 1"
        ).fetchall():
            self._alias_to_ing[r["normalized_alias"]] = int(r["ingredient_id"])

    def _resolve_base_ingredient_record(self, raw_token: str) -> tuple[str, int | None, str | None]:
        """Resolve a single cleaned ingredient token to (canonical_base_name, base_ingredient_id, observed_salt_form)."""
        token = " ".join((raw_token or "").strip().split())
        if not token:
            return "", None, None

        observed_salt: str | None = None

        # Handle "Ceftriaxone Sodium IP eq. to Ceftriaxone" or "Sulbactam Sodium eq. Sulbactam"
        eq_m = _EQ_TO_RE.match(token)
        if eq_m:
            salt_part = eq_m.group("salt").strip(" ,.-;:")
            base_part = eq_m.group("base").strip(" ,.-;:")
            if salt_part:
                observed_salt = salt_part
            if base_part and len(base_part) >= 2:
                token = base_part

        # Handle "Ceftriaxone (As sodium)" -> base="Ceftriaxone", salt="Ceftriaxone (As sodium)"
        as_m = _AS_SALT_RE.match(token)
        if as_m:
            base_part = f"{as_m.group('base').strip()} {as_m.group('rest').strip()}".strip()
            salt_label = as_m.group("salt").strip()
            if base_part and salt_label:
                observed_salt = f"{as_m.group('base').strip()} {salt_label}"
                token = base_part

        # Strip remaining pharmacopoeia tags, dosage forms, strengths, and noise punctuation
        token = re.sub(r"(?<=\d)\.(?=[A-Za-z])", " ", token)  # e.g. 1000mg.injection -> 1000mg injection
        token = re.sub(r"(?<=[a-z])\.(?=[a-z]{3,})", " ", token, flags=re.I)
        token = _PAREN_NOISE_RE.sub(" ", token)
        token = _STRENGTH_RE.sub(" ", token)
        token = _DOSAGE_FORM_RE.sub(" ", token)
        token = _PHARMACOPOEIA_RE.sub(" ", token)
        token = _TRAILING_CLAUSE_RE.sub(" ", token)
        # Strip leading/trailing isolated numbers, slashes, dots, commas, dashes
        token = re.sub(r"(?:^|(?<=\s))\d+(?:\.\d+)?(?:\s*[/\-]\s*\d+(?:\.\d+)?)*(?=\s|$)", " ", token)
        token = re.sub(r"\b(?:eq\.?\s*to|eq\.?|equivalent\s+to|contains|containing|each|with|for|in|of|and|as|sterile|oral|topical|use|only|usp|bp|ip|formulations?|dosage\s+forms?|dosage)\b", " ", token, flags=re.I)
        token = re.sub(r"[\[\]\(\)\{\}:;\"'`\u2022\uf0b7]+", " ", token)
        token = " ".join(token.split()).strip(" ,.-+/&")

        # Handle duplicated phrase like "Ceftriaxone Sodium Ceftriaxone Sodium" -> "Ceftriaxone Sodium"
        words = token.split()
        if len(words) >= 2 and len(words) % 2 == 0:
            half = len(words) // 2
            if [w.lower() for w in words[:half]] == [w.lower() for w in words[half:]]:
                token = " ".join(words[:half])
        elif len(words) >= 2 and words[0].lower() == words[1].lower():
            token = " ".join(words[1:])

        if not token or len(token) < 2:
            return "", None, observed_salt

        tk_norm = norm_text(token)

        # 1. Built-in pharmacopoeial synonym check first
        if tk_norm in _BUILTIN_SYNONYMS:
            canon = _BUILTIN_SYNONYMS[tk_norm]
            c_norm = norm_text(canon)
            cid = self._ing_by_key.get(c_norm) or self._alias_to_ing.get(c_norm)
            if cid and self._ing_by_id.get(cid, {}).get("base_moiety_id"):
                cid = int(self._ing_by_id[cid]["base_moiety_id"])
                canon = self._ing_by_id[cid]["canonical_name"]
            return canon, cid, observed_salt

        # 2. Direct DB lookup (exact ingredient or validated alias -> walk to base_moiety_id!)
        iid = self._ing_by_key.get(tk_norm) or self._alias_to_ing.get(tk_norm)
        if iid is not None:
            rec = self._ing_by_id.get(iid)
            if rec:
                if rec.get("base_moiety_id"):
                    base_id = int(rec["base_moiety_id"])
                    base_rec = self._ing_by_id.get(base_id)
                    if base_rec:
                        if not observed_salt and rec["is_salt_form"]:
                            observed_salt = rec["canonical_name"]
                        return base_rec["canonical_name"], base_id, observed_salt
                # Check if the DB canonical name itself has a strippable salt suffix
                stripped_base, stripped_salt = self._strip_conservative_salt(rec["canonical_name"])
                if stripped_base and norm_text(stripped_base) != tk_norm:
                    b_norm = norm_text(stripped_base)
                    b_canon = _BUILTIN_SYNONYMS.get(b_norm, stripped_base)
                    b_id = self._ing_by_key.get(norm_text(b_canon)) or self._alias_to_ing.get(norm_text(b_canon))
                    if b_id and self._ing_by_id.get(b_id, {}).get("base_moiety_id"):
                        b_id = int(self._ing_by_id[b_id]["base_moiety_id"])
                        b_canon = self._ing_by_id[b_id]["canonical_name"]
                    if not observed_salt:
                        observed_salt = stripped_salt
                    return _smart_title_case(b_canon) if b_id is None else self._ing_by_id[b_id]["canonical_name"], b_id, observed_salt
                return rec["canonical_name"], iid, observed_salt

        # 3. Conservative salt suffix stripping on unknown/unlinked token
        stripped_base, stripped_salt = self._strip_conservative_salt(token)
        if stripped_base:
            if not observed_salt and stripped_salt:
                observed_salt = stripped_salt
            sb_norm = norm_text(stripped_base)
            if sb_norm in _BUILTIN_SYNONYMS:
                canon = _BUILTIN_SYNONYMS[sb_norm]
                cid = self._ing_by_key.get(norm_text(canon))
                return canon, cid, observed_salt
            cid = self._ing_by_key.get(sb_norm) or self._alias_to_ing.get(sb_norm)
            if cid is not None:
                rec = self._ing_by_id[cid]
                if rec.get("base_moiety_id"):
                    cid = int(rec["base_moiety_id"])
                    rec = self._ing_by_id[cid]
                return rec["canonical_name"], cid, observed_salt
            return _smart_title_case(stripped_base), None, observed_salt

        return _smart_title_case(token), None, observed_salt

    def _strip_conservative_salt(self, token: str) -> tuple[str | None, str | None]:
        """Strip trailing pharmaceutical counter-ion/hydrate suffixes without corrupting inorganic/element drugs."""
        orig = " ".join(token.strip().split())
        low = orig.lower()
        current = orig
        changed = False

        # Iterate up to 2 passes (e.g. "Lidocaine hydrochloride monohydrate" -> "Lidocaine")
        for _ in range(2):
            matched_pass = False
            low_cur = current.lower()
            for suf in _STRIPPABLE_SALT_SUFFIXES:
                if low_cur.endswith(" " + suf):
                    stem = current[: -(len(suf) + 1)].strip(" ,.-")
                    stem_low = stem.lower()
                    if len(stem_low) >= 4 and stem_low not in _INORGANIC_BASE_GUARD:
                        # Guard against stripping 'nitrate' from 'isosorbide dinitrate' / 'bismuth subnitrate'
                        if suf == "nitrate" and (stem_low.endswith("sub") or "isosorbide" in stem_low):
                            continue
                        current = stem
                        changed = True
                        matched_pass = True
                        break
            if not matched_pass:
                break

        if changed and current:
            return current, orig
        return None, None

    def _split_raw_composition(self, raw_text: str) -> list[str]:
        """Split a raw drug/FDC string into candidate ingredient tokens carefully."""
        text = " ".join((raw_text or "").strip().split())
        if not text:
            return []

        # Strip file-number / header prefixes
        for pat in _FILE_PREFIX_PATTERNS:
            text = pat.sub("", text).strip()

        # Strip trailing brand name / target species notes before splitting
        text = re.sub(r"\(\s*brand\s+name\s*[:\-]?[^)]*\)", " ", text, flags=re.I)
        text = _TRAILING_CLAUSE_RE.sub("", text).strip()

        # Primary delimiters: '+', ' plus ', ' with '
        if "+" in text:
            raw_parts = [p.strip() for p in text.split("+") if p.strip()]
        else:
            # Split on ' plus ', ' & ', ' and ', or comma lists (when not inside chemical nomenclature like 1,2-)
            parts = re.split(r"\s+(?:plus|&|and)\s+|(?<!\d),\s+(?!\d)", text, flags=re.I)
            raw_parts = [p.strip() for p in parts if p.strip()]

        # Clean up empty or purely numeric/strength fragments (e.g. "10 mg, 15 mg and 50 mg")
        cleaned: list[str] = []
        for p in raw_parts:
            p_chk = _STRENGTH_RE.sub(" ", p)
            p_chk = _DOSAGE_FORM_RE.sub(" ", p_chk)
            p_chk = re.sub(r"[\d\s.,/\-\(\)%]+", "", p_chk)
            if len(p_chk) >= 2:
                cleaned.append(p)
        return cleaned

    def resolve_decision(
        self,
        decision: dict[str, Any],
        linked_ingredients: list[dict[str, Any]] | None = None,
    ) -> CanonicalDrugResolution:
        """Resolve a regulatory decision to its canonical drug entity without destructive changes."""
        raw_drug_name = " ".join((decision.get("drug_name") or "").strip().split())
        raw_fdc = " ".join((decision.get("fdc_composition") or "").strip().split())
        raw_act = " ".join((decision.get("active_ingredients_text") or "").strip().split())
        raw_mfr = " ".join((decision.get("manufacturer_name") or "").strip().split())
        raw_rec = " ".join((decision.get("exact_recommendation") or "").strip().split())

        # Fallback: some historical rows placed drug composition in manufacturer_name when drug_name was blank
        if not raw_drug_name and raw_mfr and ("+" in raw_mfr or raw_mfr.lower().startswith("fdc/")):
            raw_drug_name = raw_mfr

        # Fallback: IND/SEC rows where drug_name is empty but exact_recommendation begins with "IND-... \n <Drug> 400 mg Tablet"
        if not raw_drug_name and not raw_fdc and not raw_act:
            if not raw_rec or raw_rec.lower() in (
                "the firm did not attend the meeting.",
                "recommendation text unavailable.",
            ):
                return CanonicalDrugResolution(
                    is_drug_entity=False,
                    mapping_status="unmapped_missing_name",
                    mapping_notes="Decision record has no extracted drug name or active ingredient.",
                )
            # Check for explicit "new drug <Name> tablet/capsule/injection" pattern in recommendation
            m_rec = re.search(
                r"(?:new\s+drug|drug|fdc\s+of|permission\s+to\s+manufacture\s+and\s+market\s+(?:of\s+)?)\s+"
                r"([A-Z][A-Za-z0-9\-\+\s/]{2,75}?)\s+(?:tablets?|capsules?|injections?|infusions?|syrups?|suspensions?|creams?|gels?|drops?|powders?|solutions?|\d+\s*(?:mg|mcg|g|ml))",
                raw_rec,
            )
            if m_rec:
                raw_drug_name = m_rec.group(1).strip(" ,.-;:")
            else:
                return CanonicalDrugResolution(
                    is_drug_entity=False,
                    mapping_status="unmapped_missing_name",
                    mapping_notes="No drug name present in structured fields.",
                )

        # Reject purely administrative / policy DTAB/DCC items (but NEVER reject Section 26A drug ban notifications)
        check_title = raw_drug_name or raw_fdc or raw_act
        comm_low = (decision.get("committee_name") or "").lower()
        is_ban_or_restriction = "banned drugs" in comm_low or "regulatory restrictions" in comm_low
        if not is_ban_or_restriction and any(pat.search(check_title) for pat in _NON_DRUG_POLICY_PATTERNS):
            return CanonicalDrugResolution(
                is_drug_entity=False,
                published_name=raw_drug_name or None,
                mapping_status="unmapped_non_drug",
                mapping_notes="Administrative/policy agenda item rather than a specific drug product.",
            )

        # Determine source text for ingredient extraction:
        # Prefer structured drug_name when it contains explicit '+' or salt eq. info; compare with fdc_composition / active_ingredients_text.
        source_text = raw_fdc or raw_act or raw_drug_name
        # If raw_drug_name has "+" and source_text doesn't, prefer raw_drug_name
        if "+" in raw_drug_name and "+" not in source_text:
            source_text = raw_drug_name
        # If source_text is messy duplicated salt text while raw_drug_name has clean "eq. to" or "(As sodium)", parse raw_drug_name too
        if "eq. to" in raw_drug_name.lower() or "(as " in raw_drug_name.lower():
            source_text = raw_drug_name

        parts = self._split_raw_composition(source_text)

        # Resolve each candidate part to its canonical base moiety
        resolved_map: dict[str, dict[str, Any]] = {}
        salt_forms: list[str] = []

        for part in parts:
            canon_name, base_id, obs_salt = self._resolve_base_ingredient_record(part)
            if not canon_name or len(canon_name) < 2:
                continue
            # Filter out stray noise tokens that are not drug names
            cn_low = norm_text(canon_name)
            if cn_low in {"tablet", "tablets", "capsule", "capsules", "injection", "syrup", "suspension", "powder", "solution", "cream", "gel", "drops", "oral", "sterile", "fdc", "new drug", "bulk drug", "per vial", "per dose", "vet", "form44", "file name", "drug name", "strength", "additional strength", "additional indication"}:
                continue
            if obs_salt and obs_salt not in salt_forms:
                salt_forms.append(obs_salt)
            if cn_low not in resolved_map:
                resolved_map[cn_low] = {
                    "canonical_name": canon_name,
                    "normalized_key": cn_low,
                    "ingredient_id": base_id,
                }

        # If string parsing yielded nothing, fall back to already-linked decision_ingredients
        if not resolved_map and linked_ingredients:
            for li in linked_ingredients:
                canon_name, base_id, obs_salt = self._resolve_base_ingredient_record(
                    li.get("canonical_name") or ""
                )
                if not canon_name:
                    continue
                cn_low = norm_text(canon_name)
                if obs_salt and obs_salt not in salt_forms:
                    salt_forms.append(obs_salt)
                if cn_low not in resolved_map:
                    resolved_map[cn_low] = {
                        "canonical_name": canon_name,
                        "normalized_key": cn_low,
                        "ingredient_id": base_id,
                    }

        if not resolved_map:
            return CanonicalDrugResolution(
                is_drug_entity=False,
                published_name=raw_drug_name or None,
                mapping_status="unmapped_missing_name",
                mapping_notes="Could not extract a valid active ingredient name from record.",
            )

        # Deterministic sorted order -> Ceftriaxone + Sulbactam == Sulbactam + Ceftriaxone
        sorted_items = sorted(resolved_map.values(), key=lambda x: x["normalized_key"])
        ing_count = len(sorted_items)

        # Flag suspicious / noisy / truncated extractions as ambiguous instead of false merging
        is_ambiguous = False
        notes: list[str] = []
        if any(len(it["canonical_name"]) > 70 for it in sorted_items):
            is_ambiguous = True
            notes.append("Long/narrative ingredient token requires reviewer verification.")
        if ing_count > 10:
            is_ambiguous = True
            notes.append(f"High ingredient count ({ing_count}) parsed from free text.")
        if re.search(r"\b(?:f\.?\s*no\.?|proposal\s+for|consideration\s+of)\b", " ".join(it["canonical_name"] for it in sorted_items), re.I):
            is_ambiguous = True
            notes.append("Residual file/agenda phrasing detected in parsed name.")

        comp_sig = " + ".join(it["normalized_key"] for it in sorted_items)
        canon_display = " + ".join(it["canonical_name"] for it in sorted_items)
        stable_uid = compute_drug_stable_uid(comp_sig)

        return CanonicalDrugResolution(
            is_drug_entity=True,
            stable_uid=stable_uid,
            canonical_name=canon_display,
            composition_signature=comp_sig,
            is_fdc=ing_count >= 2,
            ingredient_count=ing_count,
            canonical_ingredients=sorted_items,
            salt_forms=salt_forms,
            published_name=raw_drug_name or source_text or None,
            mapping_status="ambiguous" if is_ambiguous else "mapped",
            is_ambiguous=is_ambiguous,
            mapping_notes="; ".join(notes) if notes else None,
        )
