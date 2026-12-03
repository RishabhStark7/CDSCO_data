"""V4 Regulatory Scope & Action Type Classifier (Section 11).

Distinguishes strictly between committee recommendations, clinical trial permissions,
official marketing approvals, additional indications/strengths/dosage forms,
prohibition recommendations, statutory Section 26A prohibitions, restrictions,
withdrawals/suspensions, and safety/ADR label updates.

NEVER conflates a Clinical Trial Permission or SEC Recommendation with Official
Marketing Approval, and NEVER collapses independent regulatory actions into a
single global status.
"""

from __future__ import annotations

import re
from typing import Any

CONTROLLED_REGULATORY_SCOPES = (
    "Official Marketing Approval",
    "Additional Indication",
    "Additional Strength",
    "Additional Dosage Form",
    "Clinical Trial Permission",
    "Committee Recommendation",
    "Not-Recommended",
    "Request for Additional Data",
    "Prohibition Recommendation",
    "Official Prohibition",
    "Official Restriction",
    "Withdrawal/Suspension/Revocation",
    "Safety/ADR Label Update",
    "Other",
)


def classify_regulatory_scope(decision: dict[str, Any]) -> tuple[str, str]:
    """Return (regulatory_scope_type, classification_rationale) from decision metadata & text."""
    comm_code = (decision.get("committee_code") or "").upper()
    comm_name = (decision.get("committee_name") or "").lower()
    subdiv = (decision.get("subdivision_name") or "").lower()
    dc = (decision.get("decision_classification") or "").lower()
    ver = (decision.get("verified_regulatory_status") or "").lower()
    prop_type = (decision.get("proposal_type") or "").lower()
    app_type = (decision.get("approval_type") or "").lower()
    drug_name = (decision.get("drug_name") or "").lower()
    prop = (decision.get("proposal_description") or "").lower()
    rec = (decision.get("exact_recommendation") or "").lower()
    all_text = f"{drug_name} {prop[:300]} {rec[:600]}"

    # 1. Statutory / Gazette Prohibitions (Section 26A)
    if (
        comm_code == "BANNED_DRUGS"
        or "banned / prohibited" in dc
        or "section 26a" in all_text
        or "26a" in ver
        or (
            "prohibited" in ver
            and ("gazette" in all_text or "g.s.r" in all_text or "s.o." in all_text or "official" in ver)
        )
    ):
        if comm_code in ("DTAB", "DCC", "SEC", "TC") and "gazette" not in all_text and "g.s.r" not in all_text and "s.o." not in all_text:
            return "Prohibition Recommendation", "Committee recommendation regarding prohibition under Section 26A"
        return "Official Prohibition", "Statutory Section 26A prohibition / Gazette notification"

    # 2. Safety / ADR Label Updates
    if (
        "safety / adr" in dc
        or "adr safety" in subdiv
        or "adr safety" in ver
        or "package insert" in dc
        or re.search(r"\b(?:prescribing\s+information|package\s+insert|label\s+update|pharmacovigilance|adr\s+detected)\b", all_text)
    ):
        return "Safety/ADR Label Update", "Pharmacovigilance / ADR or package insert safety label update"

    # 3. Withdrawal / Suspension / Revocation
    if re.search(
        r"\b(?:withdrawn|withdrawal\s+of|suspended|suspension\s+of|revoked|revocation\s+of|cancelled|cancellation\s+of\s+(?:permission|license|licence|approval))\b",
        all_text,
    ):
        return "Withdrawal/Suspension/Revocation", "Explicit withdrawal, suspension, or revocation wording"

    # 4. Official Restriction (Schedule changes, pack-size limits, age/species restrictions)
    if (
        comm_code == "REGULATORY_RESTRICTIONS"
        or "restricted / regulated" in dc
        or "official cdsco" in ver and ("restrict" in all_text or "schedule" in all_text)
    ):
        return "Official Restriction", "Official CDSCO / Gazette restriction or statutory schedule regulation"

    # 5. Official Marketing Approvals (and scoped Additional Indication/Strength/Dosage Form approvals)
    is_official_approval = (
        comm_code == "APPROVED_DRUGS"
        or "approved new drugs" in comm_name
        or "officially approved" in ver
    )
    if is_official_approval:
        if "additional indication" in app_type or "additional indication" in all_text or "new indication" in all_text:
            return "Additional Indication", "Official CDSCO approval for additional indication"
        if "additional strength" in app_type or "additional strength" in all_text:
            return "Additional Strength", "Official CDSCO approval for additional strength"
        if "additional dosage form" in app_type or "additional dosage form" in all_text or "new dosage form" in all_text:
            return "Additional Dosage Form", "Official CDSCO approval for additional dosage form"
        return "Official Marketing Approval", "Official CDSCO Approved New Drug / FDC list entry"

    # 6. DTAB / SEC Prohibition Recommendation (before Gazette notification)
    if re.search(r"\b(?:recommended?\s+(?:for\s+)?(?:prohibition|banning|ban)|prohibit\s+(?:the\s+)?manufacture)\b", rec):
        return "Prohibition Recommendation", "Committee recommendation to prohibit/ban manufacture or sale"

    # 7. Not-Recommended / Rejected
    if (
        "not recommended" in dc
        or "rejected" in dc
        or re.search(r"\b(?:not\s+recommended|did\s+not\s+recommend|cannot\s+be\s+considered|rejected)\b", rec)
    ):
        return "Not-Recommended", "Committee did not recommend or rejected the proposal"

    # 8. Request for Additional Data / Deferred / Clarification
    if (
        "deferred" in dc
        or "additional data" in dc
        or "clarification" in dc
        or re.search(
            r"\b(?:submit\s+(?:additional|revised|complete|justification|safety|efficacy|stability|be\s+study|bioequivalence)|"
            r"deferred|come\s+back\s+with|directed\s+to\s+submit|asked\s+to\s+submit)\b",
            rec,
        )
    ):
        return "Request for Additional Data", "Committee deferred or requested additional data/justification"

    # 9. Clinical Trial / BA-BE / Protocol Permission (NEVER Official Marketing Approval!)
    if (
        "clinical trial" in dc
        or "phase i" in dc
        or "phase ii" in dc
        or "phase iii" in dc
        or "ba/be" in dc
        or "protocol" in prop_type
        or re.search(
            r"\b(?:conduct\s+(?:phase|clinical|global\s+clinical|pms|ba/?be|bioequivalence)|"
            r"protocol\s+amendment|clinical\s+trial\s+(?:permission|waiver|protocol)|ct[\-\s]*0?[456]|form\s*ct)\b",
            all_text,
        )
    ):
        return "Clinical Trial Permission", "Clinical trial, protocol amendment, or BA/BE study regulatory event"

    # 10. Scoped Additional Indication / Strength / Dosage Form Committee Proposals
    if "indication expansion" in dc or "additional indication" in all_text or "new indication" in all_text:
        return "Additional Indication", "Proposal/recommendation regarding additional indication"
    if "additional strength" in all_text:
        return "Additional Strength", "Proposal/recommendation regarding additional strength"
    if "additional dosage form" in all_text or "new dosage form" in all_text:
        return "Additional Dosage Form", "Proposal/recommendation regarding additional dosage form"

    # 11. Committee Recommendation (SEC/NDAC/IND/TC/Apex/DTAB/DCC recommendation for grant of permission)
    if (
        "recommended" in dc
        or "approved" in dc
        or "phase iv" in dc
        or re.search(r"\b(?:recommended\s+for\s+grant|committee\s+recommended|agreed\s+to|ratified)\b", rec)
    ):
        return "Committee Recommendation", "Advisory committee recommendation (not final statutory Gazette approval)"

    return "Other", "General, procedural, or unclassified regulatory deliberation"
