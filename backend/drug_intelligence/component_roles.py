"""Formulation-Scoped Component-Role Classification & 3-Signature Composition Model (V4).

Implements Section 9 & Section 10:
- Classifies every component in a pharmaceutical composition into controlled roles:
    ACTIVE_INGREDIENT, EXCIPIENT, ADJUVANT, STABILIZER, PRESERVATIVE, SOLVENT,
    BUFFER, CHELATING_AGENT, DELIVERY_COMPONENT, OTHER, UNKNOWN.
- NEVER assigns one permanent component role to a substance across all formulations.
  Example:
    * EDTA in `Sodium-Iron Edetate 55mg Syrup` -> ACTIVE_INGREDIENT (active iron chelate salt).
    * EDTA in `Ceftriaxone + Sulbactam + EDTA` -> CHELATING_AGENT with `role_review_required=True`
      when CDSCO source text does not explicitly declare whether EDTA is an active ingredient,
      adjuvant, or chelating excipient.
    * Aluminium Hydroxide in a vaccine -> ADJUVANT; in an antacid tablet/suspension -> ACTIVE_INGREDIENT.
- Maintains three independent composition signatures:
    1. `active_composition_signature`: canonical active ingredients only
    2. `exact_chemical_signature`: exact chemical salt/hydrate/ester forms
    3. `published_formulation_signature`: complete published formulation (active + non-active/uncertain)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.search.normalizer import norm_text

CONTROLLED_COMPONENT_ROLES: tuple[str, ...] = (
    "ACTIVE_INGREDIENT",
    "EXCIPIENT",
    "ADJUVANT",
    "STABILIZER",
    "PRESERVATIVE",
    "SOLVENT",
    "BUFFER",
    "CHELATING_AGENT",
    "DELIVERY_COMPONENT",
    "OTHER",
    "UNKNOWN",
)

NON_ACTIVE_ROLES = {
    "EXCIPIENT",
    "ADJUVANT",
    "STABILIZER",
    "PRESERVATIVE",
    "SOLVENT",
    "BUFFER",
    "CHELATING_AGENT",
    "DELIVERY_COMPONENT",
}

# Context-dependent substances whose regulatory role depends on formulation/context
_CHELATING_TERMS = {
    "edta",
    "disodium edta",
    "edetate disodium",
    "disodium edetate",
    "edetic acid",
    "sodium edetate",
    "calcium disodium edetate",
    "tetrasodium edta",
}

_PRESERVATIVE_TERMS = {
    "benzalkonium chloride",
    "bak",
    "benzyl alcohol",
    "methylparaben",
    "propylparaben",
    "methyl paraben",
    "propyl paraben",
    "chlorobutanol",
    "thimerosal",
    "thiomersal",
    "phenoxyethanol",
    "cetrimide",
    "chlorocresol",
    "phenylmercuric nitrate",
    "sodium benzoate",
    "sorbic acid",
    "potassium sorbate",
    "metacresol",
    "m-cresol",
    "phenol",
    "stabilized oxychloro complex",
    "purite",
    "polyquaternium-1",
}

_SOLVENT_TERMS = {
    "water for injection",
    "sterile water for injection",
    "purified water",
    "distilled water",
    "bacteriostatic water",
    "normal saline",
    "isotonic saline",
    "propylene glycol",
    "polyethylene glycol",
    "ethanol",
    "sesame oil",
    "olive oil",
    "soybean oil",
    "soyabean oil",
    "medium chain triglycerides",
    "benzyl benzoate",
}

_BUFFER_TERMS = {
    "sodium citrate",
    "citric acid",
    "sodium phosphate",
    "disodium hydrogen phosphate",
    "sodium dihydrogen phosphate",
    "potassium phosphate",
    "sodium acetate",
    "acetic acid",
    "tromethamine",
    "trometamol",
    "histidine",
    "l-histidine",
    "boric acid",
    "borax",
    "sodium borate",
    "hepes",
    "tris buffer",
    "phosphate buffer",
}

_STABILIZER_TERMS = {
    "polysorbate 80",
    "polysorbate 20",
    "tween 80",
    "tween 20",
    "trehalose",
    "sucrose",
    "mannitol",
    "sorbitol",
    "arginine",
    "glycine",
    "human serum albumin",
    "sodium metabisulfite",
    "sodium metabisulphite",
    "sodium sulfite",
    "butylated hydroxyanisole",
    "butylated hydroxytoluene",
    "ascorbyl palmitate",
    "alpha tocopherol",
    "povidone",
    "polyvinylpyrrolidone",
    "poloxamer 188",
}

_VACCINE_ADJUVANT_TERMS = {
    "aluminium hydroxide",
    "aluminum hydroxide",
    "aluminium phosphate",
    "aluminum phosphate",
    "alum",
    "as01",
    "as03",
    "as04",
    "mf59",
    "cpg 1018",
    "squalene",
    "matrix-m",
    "montanide",
}

_DELIVERY_COMPONENT_TERMS = {
    "lipid nanoparticle",
    "lnp",
    "liposomal",
    "liposome",
    "pegylated liposome",
    "cyclodextrin",
    "hydroxypropyl beta cyclodextrin",
    "sulfobutylether beta cyclodextrin",
    "sbecd",
    "plga",
    "microspheres",
    "nanoparticle carrier",
    "hpmc",
    "hydroxypropyl methylcellulose",
    "carboxymethylcellulose",
    "carbomer",
}

_EXCIPIENT_TERMS = {
    "lactose",
    "lactose monohydrate",
    "microcrystalline cellulose",
    "magnesium stearate",
    "talc",
    "titanium dioxide",
    "starch",
    "maize starch",
    "corn starch",
    "croscarmellose sodium",
    "crospovidone",
    "sodium starch glycolate",
    "colloidal silicon dioxide",
    "aerosil",
    "gelatin",
    "glycerin",
    "glycerine",
    "glycerol",
    "inert ingredients",
    "excipients",
    "base",
    "vehicle",
    "diluent",
    "q.s.",
}

_VACCINE_CTX_RE = re.compile(r"\b(?:vaccine|toxoid|immunization|antigen|adsorbed|suspension\s+for\s+injection)\b", re.I)
_ANTACID_CTX_RE = re.compile(r"\b(?:antacid|simethicone|magaldrate|oxetacaine|magnesium\s+hydroxide|alginate|gastr|acidity|ulcer)\b", re.I)
_OPHTHALMIC_OR_TOPICAL_CTX_RE = re.compile(r"\b(?:eye\s+drops?|ophthalmic|nasal|ear\s+drops?|otic|cream|ointment|gel|lotion|solution|spray)\b", re.I)
_INJECTABLE_CTX_RE = re.compile(r"\b(?:injection|infusion|vial|ampoule|parenteral|i\.?v\.?|i\.?m\.?|s\.?c\.?|lyophilized|freeze[\-\s]*dried)\b", re.I)
_ORAL_REHYDRATION_CTX_RE = re.compile(r"\b(?:ors|oral\s+rehydration|electrolyte|infusion\s+solution|dialysis|ringer|parenteral\s+nutrition)\b", re.I)


@dataclass
class ClassifiedComponent:
    position: int
    raw_component_name: str
    canonical_component_name: str
    normalized_key: str
    ingredient_id: int | None
    component_role: str
    role_confidence: str  # High | Medium | Low
    role_evidence: str
    role_review_required: bool = False
    observed_salt: str | None = None
    strength_text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "raw_component_name": self.raw_component_name,
            "canonical_component_name": self.canonical_component_name,
            "normalized_key": self.normalized_key,
            "ingredient_id": self.ingredient_id,
            "component_role": self.component_role,
            "role_confidence": self.role_confidence,
            "role_evidence": self.role_evidence,
            "role_review_required": self.role_review_required,
            "observed_salt": self.observed_salt,
            "strength_text": self.strength_text,
        }


@dataclass
class CompositionAnalysis:
    components: list[ClassifiedComponent] = field(default_factory=list)
    active_components: list[ClassifiedComponent] = field(default_factory=list)
    non_active_components: list[ClassifiedComponent] = field(default_factory=list)
    uncertain_components: list[ClassifiedComponent] = field(default_factory=list)
    active_composition_signature: str | None = None
    exact_chemical_signature: str | None = None
    published_formulation_signature: str | None = None
    has_unresolved_roles: bool = False


def classify_single_component_role(
    raw_name: str,
    canonical_name: str,
    total_components: int,
    full_context_text: str,
) -> tuple[str, str, str, bool]:
    """Return (component_role, confidence, evidence, review_required) strictly for THIS formulation context."""
    rn = norm_text(raw_name)
    cn = norm_text(canonical_name)
    ctx = full_context_text or ""
    ctx_low = ctx.lower()

    # 1. Explicit source declarations in the CDSCO text itself take highest priority
    if cn and re.search(rf"\b{re.escape(cn)}\b[^.\n]{{0,60}}\b(?:as\s+(?:an?\s+)?)?adjuvant\b", ctx_low):
        return "ADJUVANT", "High", f"Source text explicitly designates '{canonical_name}' as an adjuvant.", False
    if cn and re.search(rf"\b{re.escape(cn)}\b[^.\n]{{0,60}}\b(?:as\s+(?:an?\s+)?)?excipient\b", ctx_low):
        return "EXCIPIENT", "High", f"Source text explicitly designates '{canonical_name}' as an excipient.", False
    if cn and re.search(rf"\b{re.escape(cn)}\b[^.\n]{{0,60}}\b(?:as\s+(?:an?\s+)?)?preservative\b", ctx_low):
        return "PRESERVATIVE", "High", f"Source text explicitly designates '{canonical_name}' as a preservative.", False
    if cn and re.search(rf"\b{re.escape(cn)}\b[^.\n]{{0,60}}\b(?:as\s+(?:an?\s+)?)?stabilizer\b", ctx_low):
        return "STABILIZER", "High", f"Source text explicitly designates '{canonical_name}' as a stabilizer.", False
    if cn and re.search(rf"\b{re.escape(cn)}\b[^.\n]{{0,60}}\b(?:as\s+(?:an?\s+)?)?(?:diluent|solvent|vehicle)\b", ctx_low):
        return "SOLVENT", "High", f"Source text explicitly designates '{canonical_name}' as a solvent/diluent.", False
    if cn and re.search(rf"\b{re.escape(cn)}\b[^.\n]{{0,60}}\b(?:as\s+(?:an?\s+)?)?chelating\s+agent\b", ctx_low):
        return "CHELATING_AGENT", "High", f"Source text explicitly designates '{canonical_name}' as a chelating agent.", False

    # 2. EDTA / Disodium Edetate — mandatory context-dependent regulatory rule (Section 9)
    if cn in _CHELATING_TERMS or rn in _CHELATING_TERMS:
        # Standalone EDTA / Iron Edetate / Calcium Disodium Edetate chelation therapy -> ACTIVE_INGREDIENT
        if total_components == 1 or "iron edetate" in rn or "sodium-iron edetate" in rn or "iron chelate" in ctx_low:
            return (
                "ACTIVE_INGREDIENT",
                "High",
                f"'{raw_name}' is the primary iron-chelate / standalone chelating drug substance in this formulation.",
                False,
            )
        # Antibiotic + EDTA combinations (e.g. Ceftriaxone + Sulbactam + EDTA, Meropenem + EDTA):
        # CDSCO lists EDTA in the published composition without uniformly designating it as active vs adjuvant/chelator.
        if re.search(r"\b(?:ceftriaxone|sulbactam|meropenem|cefepime|tazobactam|colistin|antibiotic|beta[\-\s]*lactamase|β-lactamase)\b", ctx_low):
            return (
                "CHELATING_AGENT",
                "Low",
                (
                    f"'{raw_name}' appears in the published CDSCO antibiotic combination composition without "
                    "explicit regulatory designation as active ingredient vs. adjuvant/chelating agent; "
                    "full published composition preserved and flagged for human review."
                ),
                True,
            )
        # Ophthalmic / topical / multi-component solution with EDTA -> chelating stabilizer (flag if listed with '+')
        return (
            "CHELATING_AGENT",
            "Medium",
            f"'{raw_name}' functions as a chelating agent in multi-component formulation context; flagged for confirmation.",
            True,
        )

    # 3. Single-component products: almost always ACTIVE_INGREDIENT unless literally a diluent/inert label
    if total_components == 1:
        if cn in _SOLVENT_TERMS and "water for injection" in cn:
            return "SOLVENT", "High", "Standalone pharmaceutical solvent/diluent (Water for Injection).", False
        if cn in {"inert ingredients", "excipients", "diluent"}:
            return "EXCIPIENT", "High", "Explicitly labeled as inert/excipient.", False
        return "ACTIVE_INGREDIENT", "High", "Sole documented pharmaceutical substance in record.", False

    # 4. Multi-component products: check context-sensitive non-active roles carefully
    if cn in _VACCINE_ADJUVANT_TERMS or rn in _VACCINE_ADJUVANT_TERMS:
        if _VACCINE_CTX_RE.search(ctx_low):
            return "ADJUVANT", "High", f"'{canonical_name}' in vaccine context acts as an immunological adjuvant.", False
        if _ANTACID_CTX_RE.search(ctx_low):
            return "ACTIVE_INGREDIENT", "High", f"'{canonical_name}' in antacid formulation acts as a therapeutic active ingredient.", False
        return "UNKNOWN", "Low", f"'{canonical_name}' can be an antacid active or vaccine adjuvant; context unclear.", True

    if cn in _SOLVENT_TERMS or rn in _SOLVENT_TERMS:
        if _ORAL_REHYDRATION_CTX_RE.search(ctx_low) and cn in ("normal saline", "soybean oil", "soyabean oil", "olive oil", "medium chain triglycerides"):
            return "ACTIVE_INGREDIENT", "Medium", f"Nutritional / parenteral emulsion or electrolyte component ('{canonical_name}').", False
        return "SOLVENT", "High", f"'{canonical_name}' identified as formulation solvent/diluent/vehicle.", False

    if cn in _PRESERVATIVE_TERMS or rn in _PRESERVATIVE_TERMS:
        if _OPHTHALMIC_OR_TOPICAL_CTX_RE.search(ctx_low) or _INJECTABLE_CTX_RE.search(ctx_low):
            return "PRESERVATIVE", "High", f"'{canonical_name}' identified as antimicrobial preservative in liquid/topical/injectable product.", False
        return "PRESERVATIVE", "Medium", f"'{canonical_name}' typically functions as a preservative; flagged for review.", True

    if cn in _BUFFER_TERMS or rn in _BUFFER_TERMS:
        if _ORAL_REHYDRATION_CTX_RE.search(ctx_low) or "alkalizer" in ctx_low or "urinary" in ctx_low:
            return "ACTIVE_INGREDIENT", "Medium", f"'{canonical_name}' acts as active electrolyte/alkalizer in this indication.", False
        if _INJECTABLE_CTX_RE.search(ctx_low) or _OPHTHALMIC_OR_TOPICAL_CTX_RE.search(ctx_low):
            return "BUFFER", "Medium", f"'{canonical_name}' functions as buffering agent in injectable/liquid formulation.", True
        return "ACTIVE_INGREDIENT", "Medium", f"'{canonical_name}' listed in multi-ingredient oral composition.", False

    if cn in _STABILIZER_TERMS or rn in _STABILIZER_TERMS:
        if cn in ("mannitol", "sorbitol", "arginine", "glycine") and not _INJECTABLE_CTX_RE.search(ctx_low):
            return "ACTIVE_INGREDIENT", "Medium", f"'{canonical_name}' appears as osmotic/nutritional ingredient.", False
        return "STABILIZER", "Medium", f"'{canonical_name}' functions as formulation stabilizer.", True

    if cn in _DELIVERY_COMPONENT_TERMS or rn in _DELIVERY_COMPONENT_TERMS:
        return "DELIVERY_COMPONENT", "High", f"'{canonical_name}' identified as drug delivery matrix/carrier component.", False

    if cn in _EXCIPIENT_TERMS or rn in _EXCIPIENT_TERMS:
        if cn in ("glycerin", "glycerine", "glycerol") and _OPHTHALMIC_OR_TOPICAL_CTX_RE.search(ctx_low):
            return "ACTIVE_INGREDIENT", "Medium", f"'{canonical_name}' acts as demulcent/humectant in topical/ophthalmic preparation.", False
        return "EXCIPIENT", "High", f"'{canonical_name}' identified as inactive pharmaceutical excipient.", False

    # Default for genuine pharmaceutical molecules in CDSCO composition strings
    return "ACTIVE_INGREDIENT", "High", "Documented active pharmaceutical ingredient in CDSCO composition.", False


def analyze_composition_components(
    canonical_ingredients: list[dict[str, Any]],
    full_context_text: str,
) -> CompositionAnalysis:
    """Classify every component in a resolved composition and build all 3 V4 composition signatures."""
    total = len(canonical_ingredients)
    analysis = CompositionAnalysis()

    for idx, item in enumerate(canonical_ingredients, start=1):
        raw_name = (item.get("raw_part") or item.get("observed_salt") or item.get("canonical_name") or "").strip()
        canon_name = (item.get("canonical_name") or "").strip()
        nkey = item.get("normalized_key") or norm_text(canon_name)
        role, conf, ev, review_req = classify_single_component_role(
            raw_name=raw_name,
            canonical_name=canon_name,
            total_components=total,
            full_context_text=full_context_text,
        )
        comp = ClassifiedComponent(
            position=idx,
            raw_component_name=raw_name or canon_name,
            canonical_component_name=canon_name,
            normalized_key=nkey,
            ingredient_id=item.get("ingredient_id"),
            component_role=role,
            role_confidence=conf,
            role_evidence=ev,
            role_review_required=review_req,
            observed_salt=item.get("observed_salt"),
            strength_text=item.get("strength_text"),
        )
        analysis.components.append(comp)
        if role == "ACTIVE_INGREDIENT":
            analysis.active_components.append(comp)
        elif role in ("UNKNOWN", "OTHER") or review_req:
            analysis.uncertain_components.append(comp)
            if role in NON_ACTIVE_ROLES:
                analysis.non_active_components.append(comp)
        else:
            analysis.non_active_components.append(comp)
        if review_req:
            analysis.has_unresolved_roles = True

    # Signature 1: Canonical active-ingredient composition (order-independent)
    # If all components were classified non-active (e.g. Water for Injection), retain full set for signature safety
    active_keys = sorted({c.normalized_key for c in analysis.active_components if c.normalized_key})
    all_keys = sorted({c.normalized_key for c in analysis.components if c.normalized_key})
    analysis.active_composition_signature = " + ".join(active_keys or all_keys) or None

    # Signature 2: Exact chemical-form composition (preserves observed salts/hydrates/esters)
    exact_keys = sorted(
        {
            norm_text(c.observed_salt or c.canonical_component_name)
            for c in analysis.components
            if (c.observed_salt or c.canonical_component_name)
        }
    )
    analysis.exact_chemical_signature = " + ".join(exact_keys) or None

    # Signature 3: Complete published formulation composition (includes active + chelating/adjuvant/non-active)
    analysis.published_formulation_signature = " + ".join(all_keys) or None
    return analysis
