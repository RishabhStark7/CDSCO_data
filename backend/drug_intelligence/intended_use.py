"""Evidence-Based Human & Veterinary Intended-Use Classifier.

Classifies every regulatory decision into controlled categories strictly from explicit
evidence in the source record and parent document — NEVER inferring veterinary vs. human
use solely from molecule or manufacturer names, and NEVER misclassifying human clinical
trials that merely reference preclinical animal toxicity studies as veterinary products.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

INTENDED_USE_CATEGORIES = (
    "HUMAN",
    "VETERINARY",
    "HUMAN_AND_VETERINARY",
    "UNSPECIFIED",
    "NOT_APPLICABLE",
)

# Preclinical animal-study phrases that appear inside HUMAN drug / IND / SEC dossiers and
# must NEVER trigger a VETERINARY classification.
_PRECLINICAL_ANIMAL_RE = re.compile(
    r"(?:"
    r"(?:pre[\-\s]?clinical|non[\-\s]?clinical|repeat[\-\s]?dose|acute|sub[\-\s]?acute|chronic|reproductive|developmental|genotoxicity|carcinogenicity|teratogenicity)\s+"
    r"(?:toxicity|toxicology|animal|pk|pharmacokinetic|safety|efficacy|data|stud(?:y|ies))\b|"
    r"\banimal\s+(?:toxicity|toxicology|stud(?:y|ies)|data|model(?:s)?|testing|experiment(?:s)?|pk|safety|pharmacology)\b|"
    r"\bin\s+(?:rats?|mice|mouse|rodents?|rabbits?|guinea\s+pigs?|beagle\s+dogs?|monkeys?|primates?|two\s+animal\s+species)\b|"
    r"\b(?:wistar|sprague[\-\s]*dawley|albino)\s+rats?\b|"
    r"\b(?:laboratory|experimental)\s+animals?\b|"
    r"\b(?:bovine|porcine|equine|ovine)\s+(?:pericardial|pericardium|heart\s+valve|collagen|gelatin|insulin|heparin|antiserum|immunoglobulin|rabies|antivenom|serum|surfactant|graft|patch|matrix|bone)\b"
    r")",
    re.I,
)

# Strong, explicit veterinary product / regulatory evidence
_EXPLICIT_VET_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\bfor\s+ver?terinary\s+use\b|\bver?terinary\s+(?:use|drug|drugs|medicine|medicines|formulation|product|vaccine|biologicals?|application)\b", re.I), "Veterinary (explicit wording)", "Animals (Veterinary)"),
    (re.compile(r"\bfor\s+animal\s+use\b|\banimal\s+use\s+only\b|\bnot\s+for\s+human\s+use\b", re.I), "For animal use / Not for human use", "Animals (Veterinary)"),
    (re.compile(r"\bfood[\-\s]*producing\s+animals?\b|\banimal\s+rearing\s+system\b|\banimal\s+husbandry\b|\blivestock\b", re.I), "Food-producing animals / Livestock", "Food-producing animals / Livestock"),
    (re.compile(r"\bintramammary\b", re.I), "Intramammary veterinary dosage form", "Dairy cattle / Cows"),
    (re.compile(r"\bfor\s+(?:dogs?|canines?)\b|\bin\s+dogs?\b|\bcanine\b", re.I), "Explicit target species: Dogs/Canine", "Dogs"),
    (re.compile(r"\bfor\s+(?:cats?|felines?)\b|\bin\s+cats?\b|\bfeline\b", re.I), "Explicit target species: Cats/Feline", "Cats"),
    (re.compile(r"\bfor\s+(?:cows?|cattle|calves|buffalo(?:es)?|bovines?|dairy\s+animals?)\b|\bbovine\b", re.I), "Explicit target species: Cattle/Bovine", "Cattle / Cows"),
    (re.compile(r"\bfor\s+(?:poultry|broilers?|layers?|chickens?|avian|birds?)\b|\bpoultry\b", re.I), "Explicit target species: Poultry/Avian", "Poultry"),
    (re.compile(r"\bfor\s+(?:horses?|equines?|foals?)\b|\bequine\b", re.I), "Explicit target species: Equine", "Horses / Equine"),
    (re.compile(r"\bfor\s+(?:swine|pigs?|piglets?|porcine)\b|\bporcine\b", re.I), "Explicit target species: Swine/Porcine", "Swine / Pigs"),
    (re.compile(r"\bfor\s+(?:sheep|goats?|lambs?|ovine|caprine)\b|\b(?:ovine|caprine)\b", re.I), "Explicit target species: Sheep/Goats", "Sheep / Goats"),
    (re.compile(r"\b(?:companion\s+animals?|pet\s+animals?|aquaculture|fish\s+farming)\b", re.I), "Explicit veterinary species/sector", "Companion / Aquatic animals"),
    (re.compile(r"\bf\.?\s*no\.?\s*[:\-]?\s*vet[\s/\-]", re.I), "CDSCO Veterinary file number (F.No. VET/...)", "Animals (Veterinary)"),
]

# Explicit dual-use wording
_EXPLICIT_DUAL_RE = re.compile(
    r"\b(?:human\s+and\s+veterinary|veterinary\s+and\s+human|both\s+human\s+and\s+(?:veterinary|animal)|human\s*/\s*veterinary)\b",
    re.I,
)

# Explicit human clinical / therapeutic evidence
_EXPLICIT_HUMAN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bfor\s+human\s+use\b|\bhuman\s+use\b|\bhuman\s+consumption\b", re.I), "Explicit 'human use' wording"),
    (re.compile(r"\b(?:adult\s+patients?|pediatric\s+patients?|paediatric\s+patients?|patients?\s+with|in\s+patients?|healthy\s+(?:human\s+)?(?:adult\s+)?(?:volunteers?|subjects?))\b", re.I), "Explicit human patients/volunteers"),
    (re.compile(r"\b(?:phase\s*(?:i|ii|iii|iv|1|2|3|4)\s+(?:clinical\s+)?(?:trial|study)|pms\s+study|post[\-\s]*marketing\s+surveillance|bioequivalence\s+study|clinical\s+trial\s+(?:protocol|waiver|permission))\b", re.I), "Human clinical trial / PMS / BE study"),
    (re.compile(r"\b(?:adults?|children|paediatric|pediatric|infants?|neonates?|adolescents?|elderly|pregnant\s+women|post[\-\s]*menopausal)\b", re.I), "Explicit human patient population"),
    (re.compile(r"\b(?:acute\s+bacterial\s+otitis\s+media|urinary\s+tract\s+infection|lower\s+respiratory\s+tract|skin\s*(?:&|and)\s*soft\s*(?:tissue|structure)|type\s*2\s*diabetes|hypertension|rheumatoid\s+arthritis|schizophrenia|epilepsy|alzheimer|parkinson|psoriasis|asthma|copd|hiv[\-\s]*1|hepatitis\s+[abc]|tuberculosis|leukemia|lymphoma|carcinoma|melanoma|myeloma|covid[\-\s]*19)\b", re.I), "Explicit human clinical indication"),
]

# SEC subdivisions that are explicitly human clinical therapeutic divisions
_HUMAN_SEC_SUBDIVISION_KEYWORDS = (
    "antimicrobial",
    "cardiovascular",
    "cardiology",
    "renal",
    "oncology",
    "hematology",
    "haematology",
    "neurology",
    "psychiatry",
    "gastroenterology",
    "hepatology",
    "endocrinology",
    "metabolism",
    "reproductive",
    "urology",
    "ophthalmology",
    "dermatology",
    "allergy",
    "pulmonary",
    "respiratory",
    "analgesic",
    "rheumatology",
    "bone",
    "orthopaedic",
    "orthopedic",
    "ent",
    "dental",
    "vaccine",
    "paediatric",
    "pediatric",
    "gynaecology",
    "gynecology",
    "obstetrics",
    "anaesthesia",
    "anesthesia",
    "radiodiagnosis",
    "haemat",
    "immuno",
)

_NON_DRUG_POLICY_RE = re.compile(
    r"^\s*(?:consideration\s+of\s+(?:the\s+)?(?:proposal|report|matter|draft|agenda|minutes|amendment)|"
    r"minutes\s+of|confirmation\s+of\s+minutes|constitution\s+of|action\s+taken\s+report)",
    re.I,
)


@dataclass
class IntendedUseResult:
    intended_use_category: str = "UNSPECIFIED"
    target_species: str | None = None
    intended_use_evidence: str | None = None
    intended_use_source_page: int | None = None
    intended_use_confidence: str = "Low"  # High | Medium | Low
    intended_use_verification_status: str = "Unverified"  # Verified from Source | Inferred from Category | Unverified


def _extract_snippet(text: str, match: re.Match[str], radius: int = 55) -> str:
    start = max(0, match.start() - radius)
    end = min(len(text), match.end() + radius)
    return " ".join(text[start:end].split())


def classify_decision_intended_use(
    decision: dict[str, Any],
    document_title: str | None = None,
) -> IntendedUseResult:
    """Classify a single regulatory decision into a controlled intended-use category."""
    comm = (decision.get("committee_name") or "").strip()
    comm_low = comm.lower()
    sub = (decision.get("subdivision_name") or "").strip()
    sub_low = sub.lower()
    doc_title = (document_title or decision.get("document_title") or "").strip()
    doc_low = doc_title.lower()
    drug_name = (decision.get("drug_name") or "").strip()
    prop = (decision.get("proposal_description") or "").strip()
    rec = (decision.get("exact_recommendation") or "").strip()
    app_no = (decision.get("application_number") or "").strip()
    src_page = decision.get("source_page_number")

    combined_raw = " | ".join(p for p in [drug_name, app_no, prop, rec] if p)
    # Remove preclinical animal study sentences BEFORE scanning for veterinary keywords
    sanitized_for_vet = _PRECLINICAL_ANIMAL_RE.sub(" [preclinical_study] ", combined_raw)

    # 1. Check explicit dual-use first
    dual_m = _EXPLICIT_DUAL_RE.search(f"{doc_title} {sanitized_for_vet}")
    if dual_m:
        return IntendedUseResult(
            intended_use_category="HUMAN_AND_VETERINARY",
            target_species="Human; Animals (Veterinary)",
            intended_use_evidence=_extract_snippet(f"{doc_title} {sanitized_for_vet}", dual_m),
            intended_use_source_page=src_page,
            intended_use_confidence="High",
            intended_use_verification_status="Verified from Source",
        )

    # 2. Collect explicit Veterinary signals
    vet_evidences: list[str] = []
    vet_species: list[str] = []
    vet_high = False

    if "veterinary" in sub_low:
        vet_evidences.append(f"Committee subdivision: {sub}")
        vet_high = True
    if any(k in doc_low for k in ("sec (veterinary)", "veterinary", "for animal use", "animal rearing system", "livestock", "poultry")):
        vet_evidences.append(f"Source document title: {doc_title[:140]}")
        vet_high = True

    for pat, label, sp in _EXPLICIT_VET_PATTERNS:
        m = pat.search(sanitized_for_vet)
        if m:
            vet_evidences.append(f"{label}: \"{_extract_snippet(sanitized_for_vet, m, 40)}\"")
            if sp not in vet_species:
                vet_species.append(sp)
            vet_high = True
            if len(vet_evidences) >= 3:
                break

    # 3. Collect explicit Human signals
    human_evidences: list[str] = []
    human_high = False

    for pat, label in _EXPLICIT_HUMAN_PATTERNS:
        m = pat.search(combined_raw)
        if m:
            human_evidences.append(f"{label}: \"{_extract_snippet(combined_raw, m, 40)}\"")
            human_high = True
            if len(human_evidences) >= 2:
                break

    # Category-level human regulatory divisions (never override explicit veterinary evidence!)
    human_category_evidence: str | None = None
    if not vet_high:
        if any(k in sub_low for k in _HUMAN_SEC_SUBDIVISION_KEYWORDS):
            human_category_evidence = f"Human therapeutic SEC division: {sub}"
        elif "approved new drugs" in comm_low and "veterinary" not in doc_low and "animal" not in doc_low:
            human_category_evidence = f"CDSCO New Drugs Division ({sub or 'Approved New Drugs'})"
        elif "ind committee" in comm_low or "new drug advisory committee" in comm_low:
            human_category_evidence = f"CDSCO Human Clinical Evaluation Committee: {comm}"
        elif "regulatory restrictions" in comm_low and "adr" in (decision.get("decision_classification") or "").lower():
            human_category_evidence = "CDSCO Pharmacovigilance / Human ADR Safety Alert"

    # 4. Combine evidence strictly
    # Special case: explicit animal-only notification (e.g., "Banning Nimesulide for animal use" or SEC Veterinary)
    # should NOT become HUMAN_AND_VETERINARY just because it says "not for human use" or "phase"
    if vet_high:
        explicit_not_human = bool(re.search(r"\bnot\s+for\s+human\s+use\b|\bfor\s+animal\s+use\b", f"{doc_title} {sanitized_for_vet}", re.I))
        # Also if subdivision is explicitly SEC (Veterinary), it is strictly VETERINARY unless explicit human use is stated
        is_vet_div = "veterinary" in sub_low or "sec (veterinary)" in doc_low
        if human_high and not explicit_not_human and not is_vet_div and re.search(r"\b(?:for\s+human\s+use|human\s+use|human\s+patients?)\b", combined_raw, re.I):
            return IntendedUseResult(
                intended_use_category="HUMAN_AND_VETERINARY",
                target_species="Human; " + (", ".join(vet_species) if vet_species else "Animals (Veterinary)"),
                intended_use_evidence=" ; ".join(vet_evidences[:2] + human_evidences[:1])[:400],
                intended_use_source_page=src_page,
                intended_use_confidence="High",
                intended_use_verification_status="Verified from Source",
            )
        return IntendedUseResult(
            intended_use_category="VETERINARY",
            target_species=", ".join(vet_species) if vet_species else "Animals (Veterinary)",
            intended_use_evidence=" ; ".join(vet_evidences[:2])[:400],
            intended_use_source_page=src_page,
            intended_use_confidence="High",
            intended_use_verification_status="Verified from Source",
        )

    if human_high:
        return IntendedUseResult(
            intended_use_category="HUMAN",
            target_species="Human",
            intended_use_evidence=" ; ".join(human_evidences[:2])[:400],
            intended_use_source_page=src_page,
            intended_use_confidence="High",
            intended_use_verification_status="Verified from Source",
        )

    if human_category_evidence:
        return IntendedUseResult(
            intended_use_category="HUMAN",
            target_species="Human",
            intended_use_evidence=human_category_evidence[:400],
            intended_use_source_page=src_page,
            intended_use_confidence="Medium",
            intended_use_verification_status="Inferred from Category",
        )

    # 5. Pure administrative / policy DTAB/DCC items without drug/clinical scope -> NOT_APPLICABLE
    if _NON_DRUG_POLICY_RE.search(drug_name or prop):
        return IntendedUseResult(
            intended_use_category="NOT_APPLICABLE",
            target_species=None,
            intended_use_evidence="Administrative/policy agenda record without species-specific drug scope.",
            intended_use_source_page=src_page,
            intended_use_confidence="Medium",
            intended_use_verification_status="Inferred from Category",
        )

    # 6. Otherwise remain honestly UNSPECIFIED (never invent a classification!)
    return IntendedUseResult(
        intended_use_category="UNSPECIFIED",
        target_species=None,
        intended_use_evidence="No explicit human or veterinary applicability stated in source record.",
        intended_use_source_page=src_page,
        intended_use_confidence="Low",
        intended_use_verification_status="Unverified",
    )


def compute_document_intended_use_summary(
    record_categories: list[str],
    document_title: str | None = None,
) -> str:
    """Summarize document-level intended use WITHOUT overriding record-level values."""
    cats = {c for c in record_categories if c in INTENDED_USE_CATEGORIES}
    if "HUMAN_AND_VETERINARY" in cats or ("HUMAN" in cats and "VETERINARY" in cats):
        return "HUMAN_AND_VETERINARY"
    if "VETERINARY" in cats:
        return "VETERINARY"
    if "HUMAN" in cats:
        return "HUMAN"
    if cats == {"NOT_APPLICABLE"}:
        return "NOT_APPLICABLE"

    # Title-only fallback if document has 0 extracted decisions
    title_low = (document_title or "").lower()
    if any(k in title_low for k in ("veterinary", "for animal use", "animal rearing", "livestock", "poultry")):
        return "VETERINARY"
    return "UNSPECIFIED"
