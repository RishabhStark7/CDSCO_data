"""Drug-centric regulatory intelligence: canonical entity resolution, intended-use classification,
scope-aware multi-dimensional status aggregation, and drug monograph assembly."""

from backend.drug_intelligence.canonicalizer import (
    CanonicalDrugResolution,
    CanonicalIngredientResolver,
    compute_drug_stable_uid,
    extract_formulation_details,
)
from backend.drug_intelligence.intended_use import (
    INTENDED_USE_CATEGORIES,
    IntendedUseResult,
    classify_decision_intended_use,
    compute_document_intended_use_summary,
)
from backend.drug_intelligence.status_aggregator import (
    aggregate_drug_regulatory_status,
)

__all__ = [
    "CanonicalDrugResolution",
    "CanonicalIngredientResolver",
    "compute_drug_stable_uid",
    "extract_formulation_details",
    "INTENDED_USE_CATEGORIES",
    "IntendedUseResult",
    "classify_decision_intended_use",
    "compute_document_intended_use_summary",
    "aggregate_drug_regulatory_status",
]
