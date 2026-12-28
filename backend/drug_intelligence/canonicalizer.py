"""Canonical Drug Entity Resolution & Structured Pharmaceutical Entity Parser (V4).

Hierarchy implemented:
    Canonical parent molecule or composition (CDSCO-DRUG-...)
        -> Formulation-scoped component role (ACTIVE_INGREDIENT, EXCIPIENT, ADJUVANT, CHELATING_AGENT, etc.)
        -> Chemical salt / hydrate / ester form (preserved verbatim)
        -> Formulation / Strength / Concentration / Ratio / Dosage form / Route / Release
        -> Individual regulatory decision record (original wording never overwritten)

Rules:
- Never merge chemically distinct active ingredients without validated dictionary equivalence.
- Never merge A+B with A+B+C.
- Order-independent FDC identity (Ceftriaxone + Sulbactam == Sulbactam + Ceftriaxone).
- Never include dosage forms, routes, strengths, concentrations (w/v, w v), or regulatory
  descriptors inside canonical active ingredient names unless genuinely part of chemical identity.
- Preserve three distinct signatures: active_composition_signature, exact_chemical_signature,
  and published_formulation_signature.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from backend.drug_intelligence.component_roles import analyze_composition_components
from backend.search.normalizer import norm_text

# Guard inorganic / element bases so salt stripping never corrupts Sodium Chloride,
# Bismuth Subnitrate, Ferric Carboxymaltose, Iron Polymaltose, Calcium Carbonate, etc.
_INORGANIC_BASE_GUARD = {
    "aluminium",
    "aluminum",
    "ammonium",
    "arsenic",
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

# Pharmaceutical salt / hydrate / ester suffixes (longest-first).
# Includes validated CDSCO spelling variants (tartarate, ditartarate, sulphate, mesilate, besilate).
_HYDRATE_SUFFIXES = [
    "sesquihydrate",
    "pentahydrate",
    "trihydrate",
    "dihydrate",
    "monohydrate",
    "hemihydrate",
    "anhydrous",
    "hydrate",
]

_ESTER_SUFFIXES = [
    "ethylsuccinate",
    "dipropionate",
    "propionate",
    "undecanoate",
    "decanoate",
    "enanthate",
    "cypionate",
    "palmitate",
    "stearate",
    "valerate",
    "butyrate",
    "furoate",
    "acetate",
    "benzoate",
    "axetil",
    "proxetil",
    "pivoxil",
    "medoxomil",
    "mofetil",
    "estolate",
    "acetonide",
]

_STRIPPABLE_SALT_SUFFIXES = sorted(
    [
        "propanediol monohydrate",
        "phosphate monohydrate",
        "sodium dihydrate",
        "sodium monohydrate",
        "sodium trihydrate",
        "sodium sesquihydrate",
        "sodium anhydrous",
        "sodium sterile",
        "hydrochloride monohydrate",
        "hydrochloride dihydrate",
        "dihydrochloride monohydrate",
        "dihydrochloride dihydrate",
        "calcium dihydrate",
        "calcium trihydrate",
        "magnesium trihydrate",
        "magnesium dihydrate",
        "dihydrate ditartrate",
        "ditartarate dihydrate",
        "ditartrate dihydrate",
        "1, 4-butane disulfonate",
        "1,4-butane disulfonate",
        "butanedisulfonate",
        "sodium phosphate",
        "sodium succinate",
        "sodium citrate",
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
        "hemitartrate",
        "hemitartarate",
        "bitartrate",
        "bitartarate",
        "ditartrate",
        "ditartarate",
        "tartrate",
        "tartarate",
        "besylate",
        "besilate",
        "mesylate",
        "mesilate",
        "tosylate",
        "tosilate",
        "esylate",
        "esylate",
        "maleate",
        "fumarate",
        "hemifumarate",
        "difumarate",
        "succinate",
        "citrate",
        "oxalate",
        "malate",
        "lactate",
        "gluconate",
        "salicylate",
        "pamoate",
        "embonate",
        "xinafoate",
        "hyclate",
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
        "hcl",
        "hbr",
        *_HYDRATE_SUFFIXES,
        *_ESTER_SUFFIXES,
    ],
    key=len,
    reverse=True,
)
# Preserve exact deduped order
_STRIPPABLE_SALT_SUFFIXES = list(dict.fromkeys(_STRIPPABLE_SALT_SUFFIXES))

# Validated high-confidence INN / pharmacopoeial synonyms & CDSCO spelling normalizations
_BUILTIN_SYNONYMS: dict[str, str] = {
    "acetaminophen": "Paracetamol",
    "paracetamol": "Paracetamol",
    "paracetemol": "Paracetamol",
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
    "tazobactum": "Tazobactam",
    "cefepime": "Cefepime",
    "cefipime": "Cefepime",
    "zolpidem": "Zolpidem",
    "zolpidemum": "Zolpidem",
    "tofacitnib": "Tofacitinib",
    "tofacitinib": "Tofacitinib",
    "dydrogestrone": "Dydrogesterone",
    "dyhydogestrone": "Dydrogesterone",
    "dydrogesterone": "Dydrogesterone",
    "methotraxate": "Methotrexate",
    "methotrexate": "Methotrexate",
    "vitamin d3": "Cholecalciferol",
    "colecalciferol": "Cholecalciferol",
    "cholecalciferol": "Cholecalciferol",
    "ursodiol": "Ursodeoxycholic Acid",
    "ursodeoxycholic acid": "Ursodeoxycholic Acid",
    "diclofenac": "Diclofenac",
    "nimesulide": "Nimesulide",
    "colistin": "Colistin",
    "chloramphenicol": "Chloramphenicol",
    "gamma benzene hexachloride": "Lindane",
    "gamma-hch": "Lindane",
    "lindane": "Lindane",
    "bismuth sub nitrate": "Bismuth Subnitrate",
    "bismuth subnitrate": "Bismuth Subnitrate",
    "tadalafil": "Tadalafil",
    "sildenafil": "Sildenafil",
    "toceranib": "Toceranib",
    "glycopyrrolate": "Glycopyrronium",
    "glycopyrronium": "Glycopyrronium",
    "glimipiride": "Glimepiride",
    "glimepiride": "Glimepiride",
    "sodium feredetate": "Sodium-Iron Edetate",
    "sodium iron edetate": "Sodium-Iron Edetate",
    "sodium-iron edetate": "Sodium-Iron Edetate",
    "levocetrizine": "Levocetirizine",
    "levocetirizine": "Levocetirizine",
    "oral rehydration salts": "Oral Rehydration Salts",
    "rehydration salts": "Oral Rehydration Salts",
    "ors": "Oral Rehydration Salts",
    "nacl": "Sodium Chloride",
    "na cl": "Sodium Chloride",
    "sodium chloride": "Sodium Chloride",
    "sod chloride": "Sodium Chloride",
    "kcl": "Potassium Chloride",
    "potassium chloride": "Potassium Chloride",
    "nahco3": "Sodium Bicarbonate",
    "sodium bicarbonate": "Sodium Bicarbonate",
    "sod bicarbonate": "Sodium Bicarbonate",
    "sodium citrate": "Sodium Citrate",
    "sod citrate": "Sodium Citrate",
    "potassium acetate": "Potassium Acetate",
    "ferrous fumarate": "Ferrous Fumarate",
    "zinc sulphate": "Zinc Sulfate",
    "zinc sulfate": "Zinc Sulfate",
    "znso4": "Zinc Sulfate",
    "zn so4": "Zinc Sulfate",
    "magnesium sulphate": "Magnesium Sulfate",
    "magnesium sulfate": "Magnesium Sulfate",
    "mgso4": "Magnesium Sulfate",
    "pcm": "Paracetamol",
    "cpm": "Chlorpheniramine",
    "phenylephrine": "Phenylephrine",
    "phenylepherine": "Phenylephrine",
    "phenylephine": "Phenylephrine",
    "montelukast": "Montelukast",
    "montelucast": "Montelukast",
    "m ontelucast": "Montelukast",
    "etoricoxib": "Etoricoxib",
    "et oricoxib": "Etoricoxib",
    "zinc pyrithione": "Zinc Pyrithione",
    "zinc pyrithone": "Zinc Pyrithione",
    "zpto": "Zinc Pyrithione",
    "nafithromycin": "Nafithromycin",
    "vonoprazan": "Vonoprazan",
    "durvalumab": "Durvalumab",
    "medi4736": "Durvalumab",
}

# Purely administrative / policy / meeting-title / header-artifact records (NOT drug products)
_NON_DRUG_POLICY_PATTERNS = [
    re.compile(r"^\s*\(?\s*additional\s+agenda", re.I),
    re.compile(r"^\s*(?:re-?)?(?:consideration|deliberation|redeliberation)\s+(?:of|on)\s+(?:the\s+)?(?:proposal|report|matter|request|representation|draft|issue|agenda|minutes|recommendation|amendment|rule|schedule)", re.I),
    re.compile(r"^\s*(?:draft\s+)?(?:notification|amendment|rules?)\s+(?:for|to|regarding|under)\b", re.I),
    re.compile(r"^\s*(?:minutes|action\s+taken\s+report|confirmation\s+of\s+minutes|review\s+of\s+minutes)\b", re.I),
    re.compile(r"^\s*(?:proposal|representation|matter|issue)\s+(?:for|regarding|to|on)\s+(?:amendment|notification|inclusion|deletion|revision|constitution|framing|guideline|schedule|rule)", re.I),
    re.compile(r"^\s*constitution\s+of\s+(?:sub-?committee|committee|expert)", re.I),
    re.compile(r"^\s*status\s+of\s+action\s+taken", re.I),
    re.compile(r"^\s*(?:agenda\s+item|item\s+no\.?)\s*\d*$", re.I),
    re.compile(r"^\s*\d+(?:st|nd|rd|th)\s+(?:dcc|dtab|sec|ndac|ind|cbbtdec|apex|technical)\b.*(?:held\s+on|meeting|minutes)", re.I),
    re.compile(r"^\s*(?:minutes\s+of\s+the\s+|recommendations?\s+of\s+(?:the\s+)?)(?:sec|dtab|dcc|ndac|ind|cbbtdec|apex|technical)\b", re.I),
    re.compile(r"^\s*a\s+the\s+drugs\s+(?:&|and|\+)\s+cosmetics\s+rules", re.I),
    # V4 audited extraction/header/division artifacts
    re.compile(r"^\s*details\s+(?:of\s+)?(?:the\s+)?proposal\b", re.I),
    re.compile(r"^\s*annexure\b.*(?:committee|report|list|minutes|table)", re.I),
    re.compile(r"^\s*(?:global\s+clinical\s+trials?|gct|ind|fdc|snd|biological|new\s+drugs?|veterinary|medical\s+device)\s+(?:division|section|cell|proposal)\s*$", re.I),
    re.compile(r"^\s*(?:s\.?\s*no\.?\s*)?(?:file\s+name\s*&\s*drug\s+name|drug\s+name\s*,?\s*strength|firm\s+name|recommendations?)\s*$", re.I),
    re.compile(r"^\s*biometric\s+authentication\b", re.I),
    re.compile(r"^\s*(?:general\s+agenda|miscellaneous\s+agenda|any\s+other\s+item|vote\s+of\s+thanks|list\s+of\s+attendees|attendance)\b", re.I),
    re.compile(r"^\s*(?:the\s+firm\s+did\s+not\s+attend|firm\s+did\s+not\s+attend|no\s+representative\s+attended)\b", re.I),
    re.compile(r"^\s*(?:nil|n/?a|none|not\s+applicable|\-+)\s*$", re.I),
]

# Quoted drug inside a DTAB schedule-change agenda title (e.g. CHANGE IN SCHEDULE OF THE DRUG "ZOLPIDEM TARTRATE")
_QUOTED_SCHEDULE_DRUG_RE = re.compile(
    r"(?:schedule\s+of\s+(?:the\s+)?drug|drug\s+formulations?\s+containing|ban(?:ning)?\s+(?:of\s+)?(?:the\s+)?drug)\s*[\"'\u201c\u201d]([^\"'\u201c\u201d]{3,90})[\"'\u201c\u201d]",
    re.I,
)

# CDSCO application / file number extraction regex
APPLICATION_NUMBER_RE = re.compile(
    r"(?:(?:f\.?\s*no\.?\s*[:\-]?\s*|file\s+no\.?\s*[:\-]?\s*)?"
    r"(?:(?:snd|nd|ct|fdc|bio|imp|vet|ind|gct|ma|ba[\-\s]?be|md|ivd|4[\-\s]?md|12[\-\s]?\d{2}|4[\-\s]?0\d|x[\-\s]?11)"
    r"(?:[\s/\-_:\(]*(?:form\s*44|ct\d*|ma|ff|dc|pt[\-\s]*\d+|misc[\-\s]*\d+|eoffice|\d{2,6})[\)\s/\-_]*){1,6}))",
    re.I,
)

# File number / table header prefixes found in SEC / IND / VET extractions
_FILE_PREFIX_PATTERNS = [
    re.compile(r"^\s*file\s+name\s*&\s*drug\s+name\s*,?\s*strength\s*[:\-]?\s*", re.I),
    re.compile(r"^\s*drug\s+name\s*,?\s*strength\s*[:\-]?\s*", re.I),
    re.compile(r"^\s*notification\s+(?:regarding|for|to)\s+(?:banning|prohibiting|prohibition\s+of|restricting|restriction\s+of|the\s+ban\s+on)?\s*", re.I),
    re.compile(
        r"^\s*(?:f\.?\s*no\.?\s*[:\-]?\s*|file\s+no\.?\s*[:\-]?\s*)?"
        r"(?:snd|nd|ct|fdc|bio|imp|vet|ind|gct|babe|ba-be|4-md|12-\d{2})[\s/:\-_]+"
        r"(?:(?:ma|ct|ct05|ff|form\s*44|misc|dc|pt|imp|nd|vet|ba-be)[\s/:\-_]*)*"
        r"[\d\(\)\-\s/]{4,35}(?:eoffice|dc|vet|ct|nd)?[\s:\-]*",
        re.I,
    ),
    re.compile(r"^\s*f\.?\s*no\.?\s*[:\-]?\s*[a-z0-9\-\(\)/\s]{4,35}?\s+(?=[A-Z][a-z]{3,})", re.I),
    re.compile(r"^\s*\(\s*\d{4,6}\s*\)\s*(?:dated\s+[\d./\-]+\s*)?", re.I),
    re.compile(r"^\s*\d{2}\.\d{2}\.\d{4}\s+", re.I),
    re.compile(r"^\s*(?:fdcs?\s+of|fixed\s+dose\s+combinations?\s+(?:of\s+)?|combinations?\s+of|bulk\s+drug\s+|new\s+drug\s+|nano\s+carrier\s+entrapped\s+|liposomal\s+|sterile\s+|freeze[\s\-]*dried\s+)", re.I),
    re.compile(r"^\s*(?:protocol\s+amendment\s*(?:no\.?\s*[\d\.]+)?\s*(?:for|of)?\s*|clinical\s+trial\s+protocol\s*(?:no\.?\s*[a-z0-9\-/]+)?\s*(?:for|of)?\s*)", re.I),
    re.compile(r"^\s*online\s+submission\s*\([^)]*\)\s*", re.I),
    re.compile(r"^\s*\[\s*pac\s*\]\s*", re.I),
    re.compile(r"^\s*type\s*:\s*(?:ma|ct|fdc|snd|nd|imp|bio)\b[\s,\-:]*", re.I),
]

# Parenthetical annotations describing regulatory scope / brand / salt / dosage rather than ingredient
_PAREN_NOISE_RE = re.compile(
    r"\(\s*(?:additional\s+[^)]*|new\s+indication[^)]*|brand\s+name[^)]*|new\s+drug[^)]*|fdc[^)]*|bulk\s+drug[^)]*|"
    r"veterinary[^)]*|orphan\s+drug[^)]*|synthetic\s+origin[^)]*|lyophilized[^)]*|mouth\s+dissolving[^)]*|"
    r"controlled\s+release[^)]*|extended\s+release[^)]*|sustained\s+release[^)]*|intravenous\s+infusion[^)]*|"
    r"pouch[^)]*|for\s+(?:human|animal|veterinary|dogs?|cats?|cows?|cattle|poultry|oral|iv|im|ophthalmic|topical|injection)[^)]*|"
    r"as\s+[a-z\s\-]+|eq\.?\s*to\s+[^)]*|equivalent\s+to\s+[^)]*|sterile[^)]*|ip|bp|usp|ep|ph\.?\s*eur\.?|"
    r"removal\s+of\s+condition[^)]*|revised[^)]*|import[^)]*|manufacture[^)]*|each\s+[^)]*|"
    r"[\d.,/\s*x]+(?:mg|mcg|ug|g|gm|ml|iu|u|%|w/v|w/w|v/v|cm2?)[^)]*)\s*\)",
    re.I,
)

# Comprehensive dosage form / route / release / pack descriptors stripped when deriving canonical base moiety
_DOSAGE_FORM_WORDS = (
    r"film[\s\-]*coated\s+(?:bilayer(?:ed)?|trilayer(?:ed)?|sustained[\s\-]*release|extended[\s\-]*release|modified[\s\-]*release|delayed[\s\-]*release|prolonged[\s\-]*release|controlled[\s\-]*release)?\s*tablets?|"
    r"film[\s\-]*coated\s+(?:bilayer(?:ed)?|trilayer(?:ed)?)|"
    r"sugar[\s\-]*coated\s+tablets?|enteric[\s\-]*coated\s+tablets?|"
    r"orally\s+disintegrating\s+(?:tablets?|strips?|films?|granules?)|"
    r"orally\s+disintegrating|orodispersible\s+(?:tablets?|films?|strips?)|"
    r"mouth\s+dissolving\s+(?:tablets?|granules?|films?|strips?)|mouth\s+dissolving|"
    r"chewable\s+tablets?|dispersible\s+tablets?|effervescent\s+tablets?|"
    r"sublingual\s+(?:spray|tablets?|films?|drops?|strips?)|sublingual|"
    r"sustained[\s\-]*release\s+(?:tablets?|capsules?)?|extended[\s\-]*release\s+(?:tablets?|capsules?)?|"
    r"controlled[\s\-]*release\s+(?:tablets?|capsules?)?|modified[\s\-]*release\s+(?:tablets?|capsules?)?|"
    r"delayed[\s\-]*release\s+(?:tablets?|capsules?)?|prolonged[\s\-]*release\s+(?:tablets?|capsules?)?|"
    r"immediate[\s\-]*release\s+(?:tablets?|capsules?)?|gastro[\s\-]*resistant\s*(?:tablets?|capsules?)?|"
    r"bilayer(?:ed)?\s*(?:tablets?)?|trilayer(?:ed)?\s*(?:tablets?)?|uncoated\s+tablets?|"
    r"hard\s+gelatin\s+capsules?|soft\s+gelatin\s+capsules?|softgel\s+capsules?|"
    r"intramammary\s+suspension|oral\s+suspension|ophthalmic\s+suspension|nasal\s+suspension|"
    r"dry\s+powder\s+for\s+(?:injection|infusion|inhalation|oral\s+suspension|oral\s+solution)|"
    r"lyophilized\s+powder\s+for\s+(?:injection|infusion)|powder\s+for\s+(?:injection|infusion|inhalation|oral\s+solution|oral\s+suspension)|"
    r"concentrate\s+for\s+solution\s+for\s+infusion|solution\s+for\s+(?:injection|infusion|inhalation)|"
    r"for\s+injection|for\s+infusion|for\s+iv\s+infusion|for\s+iv\s+use|for\s+im\s+use|for\s+oral\s+use|"
    r"soluble\s+powder|oral\s+powder|dusting\s+powder|topical\s+gel|ophthalmic\s+solution|eye\s+drops|ear\s+drops|nasal\s+spray|"
    r"oral\s+solution|oral\s+drops|oral\s+dispersion|dry\s+syrup|oral\s+syrup|metered\s+dose\s+inhaler|dry\s+powder\s+inhaler|"
    r"pre[\-\s]*filled\s+(?:syringes?|pens?)|prefilled\s+(?:syringes?|pens?)|transdermal\s+patch|"
    r"vaginal\s+(?:film|films|inserts?|tablets?|suppositories?|gel|cream)|"
    r"film[\s\-]*forming\s+lotion|alcoholic\s+preparation|aqueous\s+injection|snus\s+pouch|"
    r"hair\s+(?:cream|lotion|gel|oil|shampoo|solution|serum)|finished\s+formulations?|"
    r"tablets?|tabs?\.?|capsules?|caps?\.?|injections?|inj\.?|infusions?|syrups?|suspensions?|elixirs?|dragees?|sprinkle|"
    r"solutions?|powders?|creams?|ointments?|gels?|lotions?|drops?|sprays?|inhalers?|rotacaps?|"
    r"respules?|suppositories?|suppository|pessaries?|granules?|sachets?|emulsions?|shampoos?|lozenges?|"
    r"pastilles?|patches?|implants?|vials?|ampoules?|syringes?|cartridges?|bottles?|pens?|strips?|films?|pouches?|gargles?|dispersion|"
    r"otic|ophthalmic|topical|tropical|cutaneous|parenteral|intramammary|intramuscular|intravenous|subcutaneous|intrathecal|intravitreal|"
    r"chewable|dispersible|soluble|disintegrating|lyophilized|film[\s\-]*coated|sugar[\s\-]*coated|enteric[\s\-]*coated|uncoated|"
    r"aqueous|orphan\s+drug|synthetic\s+origin|kit|combikit|co[\-\s]*pack|bulk"
)
_DOSAGE_FORM_RE = re.compile(rf"\b(?:{_DOSAGE_FORM_WORDS})\b", re.I)

# Release / pack abbreviations stripped when standalone tokens
_RELEASE_ABBREV_RE = re.compile(r"\b(?:er|sr|xr|cr|mr|dr|ir|odt|pfs|pr|xl|la|od|dt|md|iv|im|sc)\b", re.I)

# Strength / concentration expressions (including space-separated 'w v', 'w w', 'v v'!)
_STRENGTH_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?(?:\s*[/\-]\s*\d+(?:\.\d+)?)*\s*"
    r"(?:mg|mcg|μg|ug|gm|g|kg|ml|l|iu|kiu|miu|u|units?|meq|mmol|%|%w/v|%w/w|%v/v|w/v|w/w|v/v|w\s+v|w\s+w|v\s+v|ppm|billion|million|lakhs?|cfu|pfu)"
    r"(?:\s*/\s*(?:\d+(?:\.\d+)?\s*)?(?:ml|l|g|gm|vial|dose|tablet|cap(?:sule)?|puff|actuation|spray|drop|syringe|ampoule|kg|sachet|5\s*ml|0\.1\s*ml))?|"
    r"\b(?:w/v|w/w|v/v|w\s+v|w\s+w|v\s+v|%w/v|%w/w|%v/v)\b|"
    r"\bper\s+(?:vial|dose|tablet|capsule|ml|syringe|ampoule|sachet|actuation|puff|g|gm|5\s*ml)\b|"
    r"\beach\s+(?:tablet|capsule|vial|ml|5\s*ml|g|gm|sachet|syringe|kit)\s+contains?\b|"
    r"\bin\s+\d+(?:\.\d+)?\s*ml\s*(?:vial|bottle|infusion|pfs|syringe)?\b|"
    r"\b\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?\b)",
    re.I,
)

# Standalone pharmacopoeia tags
_PHARMACOPOEIA_RE = re.compile(r"\b(?:i\.?p\.?|b\.?p\.?|u\.?s\.?p\.?|e\.?p\.?|ph\.?\s*eur\.?|jp|ih|in[\-\s]*house)\b", re.I)

_TRAILING_CLAUSE_RE = re.compile(
    r"\b(?:for\s+(?:dogs?|cats?|cows?|cattle|calves|horses?|poultry|broilers?|swine|pigs?|sheep|goats?|animals?|veterinary\s+use|human\s+use|treatment\s+of.*)|"
    r"formulations?\s+(?:for\s+)?(?:human|animal|veterinary|children|pediatric|paediatric|use\s+in\s+human|below\s+\d+).*|"
    r"(?:above|below|exceeding|more\s+than|less\s+than)\s+\d+(?:\.\d+)?\s*(?:mg|mcg|ug|g|gm|ml|%|years?).*|"
    r"in\s+(?:immediate|sustained|extended|controlled|modified|delayed)[\s\-]*release.*|"
    r"in\s+(?:children|paediatric|pediatric|infants|animals?|food[\s\-]*producing\s+animals?).*|"
    r"additional\s+(?:strength|indication|pack\s+size|dosage\s+form|route).*|"
    r"new\s+(?:indication|dosage\s+form|strength).*|"
    r"brand\s+name\s*[:\-]?.*)\s*$",
    re.I,
)

_EQ_TO_RE = re.compile(r"^(?P<salt>.+?)\s+(?:eq\.?\s*(?:to)?|equivalent\s+to)\s+(?P<base>.+)$", re.I)
_AS_SALT_RE = re.compile(r"^(?P<base>.+?)\s*\(\s*as\s+(?P<salt>[^)]+)\s*\)(?P<rest>.*)$", re.I)

# Concatenated CamelCase salt words e.g. FlavoxateHCl, EribulinMesylate
_CONCAT_SALT_RE = re.compile(
    r"([a-z]{4,})(HCl|HBr|Hydrochloride|Mesylate|Besylate|Tartrate|Fumarate|Maleate|Citrate|Succinate|Sodium|Potassium|Phosphate|Sulfate|Sulphate|Acetate)\b"
)

# Standalone noise words that must NEVER become canonical drugs or ingredients
_NOISE_TOKENS = {
    "tablet", "tablets", "capsule", "capsules", "injection", "infusion", "syrup", "suspension",
    "powder", "solution", "cream", "ointment", "gel", "lotion", "drops", "spray", "inhaler",
    "oral", "orally", "sublingual", "topical", "sterile", "fdc", "new drug", "bulk drug",
    "per vial", "per dose", "vet", "form44", "file name", "drug name", "strength",
    "additional strength", "additional indication", "additional dosage form", "disintegrating",
    "film coated", "film coated bilayer", "film coated bilayered", "bilayer", "bilayered",
    "extended release", "sustained release", "modified release", "controlled release",
    "delayed release", "immediate release", "mouth dissolving", "w v", "w w", "v v",
    "part", "kit", "pouch", "sachet", "vial", "bottle", "pen", "syringe", "strip", "strips",
    "freeze dried", "cultured", "pooled", "human", "adult", "pediatric",
    "mg ml", "mcg ml", "g ml", "gm ml", "iu ml", "mg", "mcg", "ml", "gm",
    "details the proposal", "annexure", "annexure the committee report",
    "global clinical trials division", "global clinical trial proposal",
    "protocol amendment", "clinical trial protocol", "clinical trial",
    "bio ct", "form 44", "form 45", "form ct 04", "form ct 05",
    "firm name", "recommendations", "recommendation", "proposal", "file name",
    "nil", "none", "n a", "not applicable", "na", "test",
}


def compute_drug_stable_uid(composition_signature: str) -> str:
    """Deterministic, stable canonical Drug ID from normalized sorted composition signature."""
    digest = hashlib.sha256(composition_signature.encode("utf-8")).hexdigest()[:16].upper()
    return f"CDSCO-DRUG-{digest}"


_STEREO_PREFIX_RE = re.compile(r"\b([SRDL])\s*[\-]?\s*\(\s*([+\-])\s*\)\s*(?=[A-Za-z])", re.I)


def _protect_stereo_prefixes(text: str) -> str:
    """Protect stereochemical optical-rotation prefixes like S(+), S (-), R(-), D(+) from '+' FDC splitting."""
    def _rep(m: re.Match[str]) -> str:
        letter = m.group(1).upper()
        sign = "PLUS" if m.group(2) == "+" else "MINUS"
        return f"STEREO{letter}{sign} "
    return _STEREO_PREFIX_RE.sub(_rep, text)


def _restore_stereo_display(text: str) -> str:
    """Restore protected stereochemical tokens to standard chemical notation: S(+), S(-), R(+), R(-)."""
    text = re.sub(r"\bstereo([srdl])plus\b", lambda m: f"{m.group(1).upper()}(+)", text, flags=re.I)
    text = re.sub(r"\bstereo([srdl])minus\b", lambda m: f"{m.group(1).upper()}(-)", text, flags=re.I)
    return text


def _smart_title_case(name: str) -> str:
    """Preserve pharmacopoeial acronyms (EDTA, ORS, BCG, HCl, etc.) and stereochemical prefixes (S(+), R(-))."""
    name = _restore_stereo_display(name)
    acronyms = {
        "edta", "ors", "bcg", "hiv", "hbv", "hcv", "hpv", "ig", "ivig", "pvp", "peg",
        "dna", "rna", "mrna", "tpa", "dpt", "dtap", "mmr", "opv", "ipv", "tt", "td",
        "hpmc", "b1", "b2", "b3", "b5", "b6", "b9", "b12", "c", "d", "d2", "d3", "e", "k", "k1", "k2",
    }
    words = name.split()
    out: list[str] = []
    for w in words:
        lw = w.lower()
        if re.match(r"^[srdl]\([+\-]\)$", lw):
            out.append(w.upper())
        elif lw in acronyms or (len(w) <= 4 and w.isupper() and w.isalpha()):
            out.append(w.upper())
        elif "-" in w:
            parts = w.split("-")
            out.append("-".join(p.upper() if p.lower() in acronyms else p.capitalize() for p in parts))
        else:
            out.append(w.capitalize())
    return " ".join(out)


def parse_pharmaceutical_entity(raw_text: str) -> dict[str, str | None]:
    """Structured V3 pharmaceutical entity parser (Section 8).

    Separates application number, strength, concentration, ratio, dosage form,
    administration route, release characteristics, salt/hydrate/ester forms, and
    brand name from a raw formulation/query string without destroying chemical names.
    """
    text = " ".join((raw_text or "").strip().split())
    if not text:
        return {}

    app_m = APPLICATION_NUMBER_RE.search(text)
    app_no = app_m.group(0).strip(" ,.;:-") if app_m else None

    # Brand name inside "(Brand Name: ...)"
    brand_m = re.search(r"\(\s*brand\s+name\s*[:\-]\s*([^)]{2,80})\s*\)", text, re.I)
    brand = brand_m.group(1).strip() if brand_m and "not submitted" not in brand_m.group(1).lower() else None

    # Strength & concentration
    strengths = [m.group(0).strip() for m in _STRENGTH_RE.finditer(text)]
    strength = ", ".join(dict.fromkeys(strengths))[:240] if strengths else None
    conc_m = re.search(r"\b\d+(?:\.\d+)?\s*(?:%\s*(?:w/v|w/w|v/v|w\s+v|w\s+w)?|(?:mg|mcg|ug|iu|u)\s*/\s*(?:\d+(?:\.\d+)?\s*)?ml)\b", text, re.I)
    concentration = conc_m.group(0).strip() if conc_m else None

    ratio_m = re.search(r"\b(\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)?)\b", text)
    ratio = ratio_m.group(1).replace(" ", "") if ratio_m else None

    df_m = _DOSAGE_FORM_RE.search(text)
    dosage_form = df_m.group(0).strip() if df_m else None

    route = None
    for pat, lbl in [
        (r"\bsublingual\b", "Sublingual"),
        (r"\b(?:i\.?v\.?|intravenous)\b", "Intravenous"),
        (r"\b(?:i\.?m\.?|intramuscular)\b", "Intramuscular"),
        (r"\b(?:s\.?c\.?|subcutaneous)\b", "Subcutaneous"),
        (r"\bintramammary\b", "Intramammary"),
        (r"\b(?:ophthalmic|eye\s+drops?)\b", "Ophthalmic"),
        (r"\b(?:otic|ear\s+drops?)\b", "Otic"),
        (r"\b(?:nasal|intranasal)\b", "Nasal"),
        (r"\b(?:inhalation|inhaler|nebulis|respule)\b", "Inhalation"),
        (r"\b(?:transdermal)\b", "Transdermal"),
        (r"\b(?:topical|cream|ointment|lotion|dermal|gel)\b", "Topical"),
        (r"\b(?:vaginal|pessar)\b", "Vaginal"),
        (r"\b(?:rectal|suppositor)\b", "Rectal"),
        (r"\b(?:oral|orally|tablet|capsule|syrup|chewable|dispersible|lozenge|mouth\s+dissolving|gargle)\b", "Oral"),
        (r"\b(?:injection|infusion|parenteral)\b", "Parenteral"),
    ]:
        if re.search(pat, text, re.I):
            route = lbl
            break

    release = None
    for pat, lbl in [
        (r"\b(?:orally\s+disintegrating|orodispersible|\bodt\b|mouth\s+dissolving)\b", "Orally Disintegrating (ODT)"),
        (r"\b(?:sustained[\s\-]*release|\bsr\b)\b", "Sustained Release (SR)"),
        (r"\b(?:extended[\s\-]*release|\ber\b|\bxr\b)\b", "Extended Release (ER/XR)"),
        (r"\b(?:prolonged[\s\-]*release|\bpr\b)\b", "Prolonged Release (PR)"),
        (r"\b(?:controlled[\s\-]*release|\bcr\b)\b", "Controlled Release (CR)"),
        (r"\b(?:modified[\s\-]*release|\bmr\b)\b", "Modified Release (MR)"),
        (r"\b(?:delayed[\s\-]*release|\bdr\b|enteric[\s\-]*coated|gastro[\s\-]*resistant)\b", "Delayed / Enteric-Coated Release"),
        (r"\b(?:immediate[\s\-]*release|\bir\b)\b", "Immediate Release"),
        (r"\b(?:bilayer(?:ed)?|trilayer(?:ed)?)\b", "Bilayer / Multilayer Release"),
        (r"\bdispersible\b", "Dispersible"),
    ]:
        if re.search(pat, text, re.I):
            release = lbl
            break

    low = text.lower()
    hydrate = next((h for h in _HYDRATE_SUFFIXES if re.search(rf"\b{re.escape(h)}\b", low)), None)
    ester = next((e for e in _ESTER_SUFFIXES if re.search(rf"\b{re.escape(e)}\b", low)), None)
    salt_forms: list[str] = []
    _salt_norm_map = {
        "tartarate": "Tartrate",
        "hemitartarate": "Hemitartrate",
        "bitartarate": "Bitartrate",
        "hcl": "Hydrochloride",
        "hbr": "Hydrobromide",
        "sulphate": "Sulfate",
        "bisulphate": "Bisulfate",
        "hemisulphate": "Hemisulfate",
    }
    words_low = re.findall(r"[a-z]+", low)
    if len(words_low) >= 2:
        for suf in _STRIPPABLE_SALT_SUFFIXES:
            if suf in _HYDRATE_SUFFIXES or suf in _ESTER_SUFFIXES:
                continue
            if re.search(rf"\b{re.escape(suf)}\b", low):
                lbl = _salt_norm_map.get(suf, suf.title())
                if lbl not in salt_forms:
                    salt_forms.append(lbl)

    return {
        "application_number": app_no,
        "brand_name": brand,
        "strength": strength,
        "concentration": concentration,
        "ingredient_ratio": ratio,
        "dosage_form": dosage_form,
        "route": route,
        "release_characteristics": release,
        "hydrate_form": hydrate,
        "ester_form": ester,
        "salt_forms": salt_forms,
    }


def extract_formulation_details(decision: dict[str, Any]) -> dict[str, str | None]:
    """Extract preserved formulation metadata (strength, ratio, dosage_form, route, release, indication, approval_type)."""
    raw_name = (decision.get("drug_name") or "").strip()
    rec = (decision.get("exact_recommendation") or "").strip()
    prop = (decision.get("proposal_description") or "").strip()
    parsed = parse_pharmaceutical_entity(f"{raw_name} {prop[:260]}")

    strength = (decision.get("strength") or "").strip() or parsed.get("strength")
    ratio = (decision.get("ingredient_ratio") or "").strip() or parsed.get("ingredient_ratio")
    dosage_form = (decision.get("dosage_form") or "").strip() or parsed.get("dosage_form")
    route = (decision.get("route") or "").strip() or parsed.get("route")
    release = (decision.get("release_characteristics") or "").strip() or parsed.get("release_characteristics")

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
    """Resolved canonical drug identity for a single regulatory decision (V4)."""

    is_drug_entity: bool = False
    stable_uid: str | None = None
    canonical_name: str | None = None
    composition_signature: str | None = None
    active_composition_signature: str | None = None
    exact_chemical_signature: str | None = None
    published_formulation_signature: str | None = None
    is_fdc: bool = False
    ingredient_count: int = 0
    canonical_ingredients: list[dict[str, Any]] = field(default_factory=list)
    components: list[dict[str, Any]] = field(default_factory=list)
    has_unresolved_component_roles: bool = False
    salt_forms: list[str] = field(default_factory=list)
    published_name: str | None = None
    mapping_status: str = "unmapped"  # mapped | ambiguous | unmapped_non_drug | unmapped_missing_name
    is_ambiguous: bool = False
    mapping_notes: str | None = None


class CanonicalIngredientResolver:
    """In-memory accelerated V3 resolver backed by SQLite ingredients & validated aliases."""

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

    def _clean_pharmaceutical_token(self, raw_token: str) -> tuple[str, str | None]:
        """Strip pharmaceutical descriptors (dosage forms, routes, strengths, w/v) while recording exact salt form."""
        token = " ".join((raw_token or "").strip().split())
        if not token:
            return "", None

        # Normalize Oral (rehydration salts) before parenthetical stripping
        token = re.sub(r"\boral\s*\(\s*(rehydration\s+salts?)\s*\)", "Oral Rehydration Salts", token, flags=re.I)

        # Separate concatenated CamelCase salts & digits e.g. FlavoxateHCl, Tablets180mg, Tablets120, I.P.15mg
        token = _CONCAT_SALT_RE.sub(r"\1 \2", token)
        token = re.sub(r"(?<=[A-Za-z])(?=\d+(?:\.\d+)?\s*(?:mg|mcg|ug|g|gm|ml|iu|%))", " ", token, flags=re.I)
        token = re.sub(r"\b2\s*h\.?c\.?l\.?\b", " Dihydrochloride", token, flags=re.I)
        token = re.sub(r"(?<=[a-z]{4})\s+sod\.?(?=\s|$|\.)", " Sodium", token, flags=re.I)
        token = re.sub(
            r"\b(tablets?|capsules?|injections?|infusions?|syrups?|suspensions?|solutions?|gels?|creams?|ointments?|drops?|sprays?)(\d+)\b",
            r"\1 \2",
            token,
            flags=re.I,
        )
        # Strip trailing clinical trial / protocol / regulatory workflow noise
        token = re.sub(
            r"\b(?:phase[\s\-]*(?:i{1,3}|iv|[1-4])(?:\s*/\s*(?:i{1,3}|iv|[1-4]))?\s+clinical\s+trial(?:\s+protocol)?(?:\s+bio\s+ct)?|"
            r"clinical\s+trial\s+protocol(?:\s+no\.?\s*[a-z0-9\-/]+)?|"
            r"protocol\s+amendment(?:\s+no\.?\s*[\d\.]+)?|"
            r"be\s+study\s+protocol|ba/?be\s+study|pms\s+study|interchangeable\s+study|"
            r"bio\s+ct\s*[\d\-/]*|ct[\-\s]*0?[456]\b|form\s*(?:44|45|ct[\-\s]*\d+))\b.*$",
            " ",
            token,
            flags=re.I,
        )
        token = re.sub(r"(?<=\d)\.(?=[A-Za-z])", " ", token)
        token = re.sub(r"(?<=[a-z])\.(?=[a-z]{3,})", " ", token, flags=re.I)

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

        # Handle "Ceftriaxone (As sodium)"
        as_m = _AS_SALT_RE.match(token)
        if as_m:
            base_part = f"{as_m.group('base').strip()} {as_m.group('rest').strip()}".strip()
            salt_label = as_m.group("salt").strip()
            if base_part and salt_label:
                observed_salt = f"{as_m.group('base').strip()} {salt_label}"
                token = base_part

        # Strip descriptors iteratively so adjacent descriptors like "Orally Disintegrating Tablet 5mg/10mg" clear cleanly
        token = _PAREN_NOISE_RE.sub(" ", token)
        token = _STRENGTH_RE.sub(" ", token)
        token = _DOSAGE_FORM_RE.sub(" ", token)
        token = _DOSAGE_FORM_RE.sub(" ", token)  # second pass catches nested descriptors
        token = _PHARMACOPOEIA_RE.sub(" ", token)
        token = _TRAILING_CLAUSE_RE.sub(" ", token)
        token = _RELEASE_ABBREV_RE.sub(" ", token)

        # Strip trailing strength-unit fragments (e.g. "per ml", standalone "ml", "mg")
        token = re.sub(r"\bper\s+(?:ml|l|g|gm|vial|dose|tablet|capsule)\b", " ", token, flags=re.I)
        token = re.sub(r"(?:^|(?<=\s))\d+(?:\.\d+)?(?:\s*[/\-]\s*\d+(?:\.\d+)?)*(?=\s|$)", " ", token)
        token = re.sub(
            r"\b(?:eq\.?\s*to|eq\.?|equivalent\s+to|contains|containing|each|with|for|in|of|and|as|"
            r"sterile|oral|orally|topical|use|only|usp|bp|ip|ep|formulations?|dosage\s+forms?|dosage|"
            r"ml|mg|mcg|gm|iu|part\s*\(?[ab]\)?|additional|new|strength|indication)\b",
            " ",
            token,
            flags=re.I,
        )
        token = re.sub(r"[\[\]\(\)\{\}:;\"'`\u201c\u201d\u2022\uf0b7]+", " ", token)
        token = " ".join(token.split()).strip(" ,.-+/&")

        # Deduplicate repeated consecutive words ("Ceftriaxone Sodium Ceftriaxone Sodium")
        words = token.split()
        if len(words) >= 2 and len(words) % 2 == 0:
            half = len(words) // 2
            if [w.lower() for w in words[:half]] == [w.lower() for w in words[half:]]:
                token = " ".join(words[:half])
        elif len(words) >= 2 and words[0].lower() == words[1].lower():
            token = " ".join(words[1:])

        return token, observed_salt

    def _safe_base_moiety_id(self, rec: dict[str, Any] | None) -> int | None:
        if not rec or not rec.get("base_moiety_id"):
            return None
        base_id = int(rec["base_moiety_id"])
        base_rec = self._ing_by_id.get(base_id)
        if not base_rec:
            return None
        if norm_text(base_rec["canonical_name"]) in _INORGANIC_BASE_GUARD:
            return None
        return base_id

    def _resolve_base_ingredient_record(self, raw_token: str) -> tuple[str, int | None, str | None]:
        """Resolve a single raw ingredient token to (canonical_base_name, base_ingredient_id, observed_salt_form)."""
        token, observed_salt = self._clean_pharmaceutical_token(raw_token)
        if not token or len(token) < 2:
            return "", None, observed_salt

        tk_norm = norm_text(token)
        if tk_norm in _NOISE_TOKENS:
            return "", None, observed_salt

        # 1. Validated built-in INN/pharmacopoeial synonyms
        if tk_norm in _BUILTIN_SYNONYMS:
            canon = _BUILTIN_SYNONYMS[tk_norm]
            c_norm = norm_text(canon)
            cid = self._ing_by_key.get(c_norm) or self._alias_to_ing.get(c_norm)
            safe_base = self._safe_base_moiety_id(self._ing_by_id.get(cid) if cid else None)
            if safe_base is not None:
                cid = safe_base
                canon = self._ing_by_id[cid]["canonical_name"]
                canon = _BUILTIN_SYNONYMS.get(norm_text(canon), canon)
            return canon, cid, observed_salt

        # 2. Direct DB validated alias or ingredient lookup -> walk to base_moiety_id
        iid = self._alias_to_ing.get(tk_norm) or self._ing_by_key.get(tk_norm)
        if iid is not None:
            rec = self._ing_by_id.get(iid)
            if rec:
                safe_base = self._safe_base_moiety_id(rec)
                if safe_base is not None:
                    base_rec = self._ing_by_id.get(safe_base)
                    if base_rec:
                        if not observed_salt and rec["is_salt_form"]:
                            observed_salt = rec["canonical_name"]
                        b_name = _BUILTIN_SYNONYMS.get(norm_text(base_rec["canonical_name"]), base_rec["canonical_name"])
                        return b_name, safe_base, observed_salt

                # If this ingredient row is an uncleaned legacy formulation/salt string, clean & strip salt!
                rec_clean, rec_salt = self._clean_pharmaceutical_token(rec["canonical_name"])
                stripped_base, stripped_salt = self._strip_conservative_salt(rec_clean or rec["canonical_name"])
                if stripped_base and norm_text(stripped_base) != tk_norm:
                    b_norm = norm_text(stripped_base)
                    b_canon = _BUILTIN_SYNONYMS.get(b_norm, stripped_base)
                    b_id = self._alias_to_ing.get(norm_text(b_canon)) or self._ing_by_key.get(norm_text(b_canon))
                    safe_b2 = self._safe_base_moiety_id(self._ing_by_id.get(b_id) if b_id else None)
                    if safe_b2 is not None:
                        b_id = safe_b2
                        b_canon = self._ing_by_id[b_id]["canonical_name"]
                    if not observed_salt:
                        observed_salt = stripped_salt or rec_salt
                    resolved_disp = _smart_title_case(b_canon) if b_id is None else self._ing_by_id[b_id]["canonical_name"]
                    resolved_disp = _BUILTIN_SYNONYMS.get(norm_text(resolved_disp), resolved_disp)
                    return resolved_disp, b_id, observed_salt

                # If cleaning stripped formulation noise from a legacy ingredient row (e.g. "Zolpidem Sublingual W V" -> "Zolpidem")
                if rec_clean and norm_text(rec_clean) != norm_text(rec["canonical_name"]):
                    rc_norm = norm_text(rec_clean)
                    rc_canon = _BUILTIN_SYNONYMS.get(rc_norm, _smart_title_case(rec_clean))
                    rc_id = self._alias_to_ing.get(norm_text(rc_canon)) or self._ing_by_key.get(norm_text(rc_canon))
                    return rc_canon, rc_id, observed_salt or rec_salt

                canon_out = _BUILTIN_SYNONYMS.get(norm_text(rec["canonical_name"]), rec["canonical_name"])
                return canon_out, iid, observed_salt

        # 3. Conservative salt / hydrate / ester suffix stripping on unknown token
        stripped_base, stripped_salt = self._strip_conservative_salt(token)
        if stripped_base:
            if not observed_salt and stripped_salt:
                observed_salt = stripped_salt
            sb_norm = norm_text(stripped_base)
            if sb_norm in _NOISE_TOKENS:
                return "", None, observed_salt
            if sb_norm in _BUILTIN_SYNONYMS:
                canon = _BUILTIN_SYNONYMS[sb_norm]
                cid = self._ing_by_key.get(norm_text(canon))
                return canon, cid, observed_salt
            cid = self._alias_to_ing.get(sb_norm) or self._ing_by_key.get(sb_norm)
            if cid is not None:
                rec = self._ing_by_id[cid]
                safe_b3 = self._safe_base_moiety_id(rec)
                if safe_b3 is not None:
                    cid = safe_b3
                    rec = self._ing_by_id[cid]
                canon_out = _BUILTIN_SYNONYMS.get(norm_text(rec["canonical_name"]), rec["canonical_name"])
                return canon_out, cid, observed_salt
            return _smart_title_case(stripped_base), None, observed_salt

        return _smart_title_case(token), None, observed_salt

    def _strip_conservative_salt(self, token: str) -> tuple[str | None, str | None]:
        """Strip trailing counter-ion/hydrate/ester suffixes while preserving inorganic/element drugs."""
        orig = " ".join((token or "").strip().split())
        current = orig
        changed = False

        for _ in range(3):
            matched_pass = False
            low_cur = current.lower()
            for suf in _STRIPPABLE_SALT_SUFFIXES:
                if low_cur.endswith(" " + suf):
                    stem = current[: -(len(suf) + 1)].strip(" ,.-")
                    stem_low = stem.lower()
                    if len(stem_low) >= 4 and stem_low not in _INORGANIC_BASE_GUARD:
                        # Guard inorganic/ester identities where stripping would alter core chemistry
                        if suf == "nitrate" and (stem_low.endswith("sub") or "isosorbide" in stem_low):
                            continue
                        if suf == "acetonide" and stem_low not in ("triamcinolone", "fluocinolone"):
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

        for pat in _FILE_PREFIX_PATTERNS:
            text = pat.sub("", text).strip()

        text = re.sub(r"\(\s*brand\s+name\s*[:\-]?[^)]*\)", " ", text, flags=re.I)
        text = _TRAILING_CLAUSE_RE.sub("", text).strip()
        # Protect stereochemical prefixes (S(+), S(-), R(+), R(-)) BEFORE splitting on '+'
        text = _protect_stereo_prefixes(text)

        if "+" in text:
            raw_parts = [p.strip() for p in text.split("+") if p.strip()]
        else:
            parts = re.split(r"\s+(?:plus|&|and)\s+|(?<!\d),\s+(?!\d)", text, flags=re.I)
            raw_parts = [p.strip() for p in parts if p.strip()]

        cleaned: list[str] = []
        for p in raw_parts:
            p_chk = _STRENGTH_RE.sub(" ", p)
            p_chk = _DOSAGE_FORM_RE.sub(" ", p_chk)
            p_chk = re.sub(r"[\d\s.,/\-\(\)%]+", "", p_chk)
            if len(p_chk) >= 2:
                cleaned.append(p)
        return cleaned

    def resolve_query_to_canonical_ingredients(self, raw_query: str) -> list[dict[str, Any]]:
        """Helper used by UnifiedSearchService to resolve a user query (including formulations/salts) to canonical ingredients."""
        parts = self._split_raw_composition(raw_query)
        resolved: list[dict[str, Any]] = []
        seen: set[str] = set()
        for part in parts:
            canon_name, base_id, obs_salt = self._resolve_base_ingredient_record(part)
            if not canon_name:
                continue
            nk = norm_text(canon_name)
            if nk in _NOISE_TOKENS or nk in seen:
                continue
            seen.add(nk)
            resolved.append(
                {
                    "canonical_name": canon_name,
                    "normalized_key": nk,
                    "ingredient_id": base_id,
                    "observed_salt": obs_salt,
                    "raw_part": part,
                }
            )
        return resolved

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

        # Special recovery: DTAB schedule-change titles naming a specific drug in quotes
        # e.g. CONSIDERATION OF PROPOSAL FOR CHANGE IN SCHEDULE OF THE DRUG "ZOLPIDEM TARTRATE" FROM SCHEDULE H1 TO SCHEDULE H
        quoted_drug_override: str | None = None
        qm = _QUOTED_SCHEDULE_DRUG_RE.search(raw_drug_name)
        if qm:
            quoted_drug_override = qm.group(1).strip()

        # Fallback: shifted SEC rows that placed application number + drug formulation into manufacturer_name
        if not raw_drug_name and raw_mfr:
            if APPLICATION_NUMBER_RE.match(raw_mfr) or "+" in raw_mfr or "%" in raw_mfr or _DOSAGE_FORM_RE.search(raw_mfr):
                # Ensure it's not a real company name like "M/s Sun Pharmaceutical Industries Ltd."
                if not re.search(r"\b(?:m/s\.?|pvt\.?|private|ltd\.?|limited|pharma(?:ceuticals?)?|laborator(?:y|ies)|healthcare|lifesciences?)\b", raw_mfr, re.I):
                    raw_drug_name = raw_mfr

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
            m_rec = re.search(
                r"(?:new\s+drug|drug|fdc\s+of|permission\s+to\s+manufacture\s+and\s+market\s+(?:of\s+)?|import\s+and\s+market\s+(?:of\s+)?)\s+"
                r"([A-Z][A-Za-z0-9\-\+\s/]{2,75}?)\s+(?:tablets?|capsules?|injections?|infusions?|syrups?|suspensions?|creams?|gels?|drops?|powders?|solutions?|sprays?|\d+\s*(?:mg|mcg|g|ml|%))",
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

        check_title = raw_drug_name or raw_fdc or raw_act
        comm_low = (decision.get("committee_name") or "").lower()
        is_ban_or_restriction = "banned drugs" in comm_low or "regulatory restrictions" in comm_low
        if not quoted_drug_override and not is_ban_or_restriction and any(pat.search(check_title) for pat in _NON_DRUG_POLICY_PATTERNS):
            return CanonicalDrugResolution(
                is_drug_entity=False,
                published_name=raw_drug_name or None,
                mapping_status="unmapped_non_drug",
                mapping_notes="Administrative/policy agenda item or meeting title rather than a specific drug product.",
            )

        # Pick cleanest source text
        if quoted_drug_override:
            source_text = quoted_drug_override
        else:
            source_text = raw_fdc or raw_act or raw_drug_name
            if "+" in raw_drug_name and "+" not in source_text:
                source_text = raw_drug_name
            # Always preserve stereochemical optical-rotation prefixes (e.g. S(+) Etodolac) from raw_drug_name!
            if _STEREO_PREFIX_RE.search(raw_drug_name) and not _STEREO_PREFIX_RE.search(source_text):
                source_text = raw_drug_name
            if "eq. to" in raw_drug_name.lower() or "eq." in raw_drug_name.lower() or "(as " in raw_drug_name.lower():
                source_text = raw_drug_name

        parts = self._split_raw_composition(source_text)

        resolved_map: dict[str, dict[str, Any]] = {}
        salt_forms: list[str] = []

        for part in parts:
            canon_name, base_id, obs_salt = self._resolve_base_ingredient_record(part)
            if not canon_name or len(canon_name) < 2:
                continue
            cn_low = norm_text(canon_name)
            if cn_low in _NOISE_TOKENS:
                continue
            if obs_salt and obs_salt not in salt_forms:
                salt_forms.append(obs_salt)
            if cn_low not in resolved_map:
                resolved_map[cn_low] = {
                    "canonical_name": canon_name,
                    "normalized_key": cn_low,
                    "ingredient_id": base_id,
                }

        if not resolved_map and linked_ingredients:
            for li in linked_ingredients:
                canon_name, base_id, obs_salt = self._resolve_base_ingredient_record(
                    li.get("canonical_name") or ""
                )
                if not canon_name:
                    continue
                cn_low = norm_text(canon_name)
                if cn_low in _NOISE_TOKENS:
                    continue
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

        sorted_items = sorted(resolved_map.values(), key=lambda x: x["normalized_key"])
        ing_count = len(sorted_items)

        is_ambiguous = False
        notes: list[str] = []
        if any(len(it["canonical_name"]) > 68 for it in sorted_items):
            is_ambiguous = True
            notes.append("Long/narrative ingredient token requires reviewer verification.")
        if ing_count > 8:
            is_ambiguous = True
            notes.append(f"High ingredient count ({ing_count}) parsed from free text.")
        if re.search(r"\b(?:f\.?\s*no\.?|proposal\s+for|consideration\s+of|drugs\s+and\s+cosmetics\s+rules)\b", " ".join(it["canonical_name"] for it in sorted_items), re.I):
            is_ambiguous = True
            notes.append("Residual file/agenda phrasing detected in parsed name.")

        comp_sig = " + ".join(it["normalized_key"] for it in sorted_items)
        canon_display = " + ".join(it["canonical_name"] for it in sorted_items)
        stable_uid = compute_drug_stable_uid(comp_sig)

        # V4 Formulation-scoped component-role analysis & 3-signature computation
        ctx_text = f"{raw_drug_name or source_text} {decision.get('proposal_description') or ''} {raw_rec[:500]}"
        comp_analysis = analyze_composition_components(
            sorted_items,
            full_context_text=ctx_text,
        )
        comp_dicts = [c.to_dict() for c in comp_analysis.components]

        return CanonicalDrugResolution(
            is_drug_entity=True,
            stable_uid=stable_uid,
            canonical_name=canon_display,
            composition_signature=comp_sig,
            active_composition_signature=comp_analysis.active_composition_signature or comp_sig,
            exact_chemical_signature=comp_analysis.exact_chemical_signature or comp_sig,
            published_formulation_signature=comp_analysis.published_formulation_signature or comp_sig,
            is_fdc=ing_count >= 2,
            ingredient_count=ing_count,
            canonical_ingredients=sorted_items,
            components=comp_dicts,
            has_unresolved_component_roles=comp_analysis.has_unresolved_roles,
            salt_forms=salt_forms,
            published_name=raw_drug_name or source_text or None,
            mapping_status="ambiguous" if is_ambiguous else "mapped",
            is_ambiguous=is_ambiguous,
            mapping_notes="; ".join(notes) if notes else None,
        )
