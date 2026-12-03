"""Deterministic retrieval-augmented regulatory chatbot with strict FDC and approval safeguards."""

from __future__ import annotations

import re
from typing import Any

from backend.chatbot.ollama_client import OllamaClient
from backend.config import DEFAULT_OLLAMA_BASE_URL, DEFAULT_OLLAMA_MODEL
from backend.database.db import DatabaseManager
from backend.drug_intelligence.monograph_service import get_drug_monograph
from backend.search.unified_search import UnifiedSearchService
from backend.search.approval_intelligence import (
    evaluate_decision_approval_signal,
    list_all_approval_evidence,
)
from backend.search.restriction_intelligence import (
    evaluate_decision_restriction_signal,
    list_all_restrictions,
)
from backend.search.engine import RegulatorySearchEngine
from backend.search.external import (
    NO_RESULT_LEGAL_DISCLAIMER,
    NO_RESULT_PRIMARY_NOTICE,
    build_external_search_links,
)

SYSTEM_PROMPT = """You are a pharmaceutical regulatory intelligence assistant for Indian CDSCO records.
STRICT RULES:
1. Answer ONLY using the provided verified database records below. NEVER invent drugs, dates, meetings, manufacturers, Gazette numbers, or approvals.
2. STATUTORY BAN & RESTRICTION PRIORITY RULE: If the records contain an official MoHFW / CDSCO Gazette Notification banning a drug or FDC for manufacture/sale under Section 26A or 10A (`Banned / Prohibited (Sec. 26A)`), state this prominently FIRST with the exact Gazette notification number (S.O./G.S.R.) and date, and note any court stay or scope limit (e.g., dosage >100 mg, pediatric <4 yrs, or veterinary use). Always mention any active Schedule H1/G/K restrictions, restricted FDC orders, or CDSCO ADR safety label-update directives alongside approval status.
3. APPROVAL INTELLIGENCE RULE: If the assessed status shows an official CDSCO Approved New Drug listing OR an independently verified Gazette/CDSCO approval OR a positive Phase IV / Post-Marketing Surveillance (PMS) study approval/recommendation OR a Phase III cleared / Phase III waiver granted / manufacture-or-import-and-market recommendation, explicitly state that the drug is treated as APPROVED on that basis, cite the exact date, source/committee, manufacturer, and evidence excerpt.
4. Other committee recommendations (e.g. Phase I/II trials, deferred, additional data requested, or rejected waivers) NEVER establish approval.
5. A committee recommendation for prohibition (e.g. DTAB/SEC minutes) NEVER alone establishes a legally effective government ban unless an official Section 26A Gazette notification is verified.
6. For multi-ingredient queries, NEVER discuss partial combinations as matching results.
7. Always cite the committee/source, date, Gazette/agenda number, manufacturer (if present), and source PDF reference for every claim.
8. Keep answers concise, structured, and legally precise."""


def _interpret_question(question: str) -> dict[str, Any]:
    """Parse user natural-language question into deterministic search parameters."""
    q = " ".join(question.strip().split())
    low = q.lower()

    # Detect committee filter
    committee = None
    for code, pat in [
        ("DTAB", r"\bdtab\b|drugs\s+technical\s+advisory\s+board"),
        ("DCC", r"\bdcc\b|drugs\s+consultative\s+committee"),
        ("TC", r"\btechnical\s+committee\b"),
        ("APEX", r"\bapex\s+committee\b"),
        ("SEC", r"\bsec\b|subject\s+expert\s+committee"),
        ("IND", r"\bind\s+committee\b"),
        ("NDAC", r"\bndac\b"),
    ]:
        if re.search(pat, low):
            committee = code
            break

    # Detect intent
    intent = "general"
    classification_filter = None
    fdc_only = False

    if re.search(r"\b(?:list|show|all|which)\b.*\b(?:ban(?:ned)?|prohibit(?:ed)?|section\s*26\s*a|26a)\b", low):
        intent = "banned_list"
    elif re.search(r"\b(?:list|show|all|which)\b.*\b(?:restrict(?:ed|ions?)|schedule\s*h1|adr\s+(?:safety|alert|notification)|safety\s+alerts?)\b", low):
        intent = "restrictions_list"
    elif re.search(r"\b(?:list|show|all|which)\b.*\b(?:phase\s*(?:4|iv|3|iii)|pms|post[\s\-]*market|approved\s+drugs)\b", low):
        intent = "approved_list"
    elif re.search(r"\b(?:is|are|has|was)\b.+\b(?:ban(?:ned)?|prohibit(?:ed)?|restrict(?:ed)?)\b|\b(?:ban|restriction)\s+status\b", low):
        intent = "prohibition_check"
    elif re.search(r"\b(?:is|are|has|was)\b.+\bapproved\b|approval\s+status", low):
        intent = "approval_check"
    elif re.search(r"\bprohibit|\bban(?:ned)?\b|\brestrict(?:ed|ions?)\b|\badr\s+(?:alert|safety)\b", low):
        intent = "prohibition_check"
    elif re.search(r"\brejected\b|\bnot\s+recommended\b", low):
        intent = "rejection_check"
    elif re.search(r"\bwhich\s+manufacturers?\b|\bwhich\s+(?:firms?|companies)\b|\bsubmitted\s+proposals?\b", low):
        intent = "manufacturers"
    elif re.search(r"\bfdcs?\b|\bcombinations?\b|-containing\s+fdc", low):
        intent = "fdc_list"
        fdc_only = True
    elif re.search(r"\bchanged\s+between\b|\bcompare\b|\bhistory\b|\btimeline\b", low):
        intent = "compare_meetings"
    elif re.search(r"\blatest\b|\brecent\b", low):
        intent = "latest"

    # Extract drug / ingredient target phrase cleanly
    subject = ""

    # 1. Explicit multi-ingredient with "+" anywhere in the question
    plus_match = re.search(
        r"([A-Za-z][A-Za-z0-9\-]*(?:\s+[A-Za-z0-9\-]+){0,2}(?:\s*\+\s*[A-Za-z][A-Za-z0-9\-]*(?:\s+[A-Za-z0-9\-]+){0,2})+)",
        q,
    )
    if plus_match:
        subject = plus_match.group(1).strip()
        # Strip leading question words captured before the first ingredient
        subject = re.sub(
            r"^(?:is|are|was|were|has|have|can|does|do|what\s+is|show|check|about|for|of|involving)\s+",
            "",
            subject,
            flags=re.I,
        ).strip()
        # Strip trailing question words accidentally captured after last ingredient
        subject = re.sub(
            r"\s+(?:approved|recommended|rejected|banned|prohibited|in\s+india|by\s+cdsco|status|combination|fdc)$",
            "",
            subject,
            flags=re.I,
        ).strip()

    # 2. Pattern-based subject extraction
    if not subject:
        patterns = [
            r"(?:involving|for|regarding|about|of|on)\s+([A-Za-z0-9\-\+,\s]+?)(?:-containing|\s+fdc|\s+combination|\s+approved|\s+recommended|\s+rejected|\s+prohibit|\s+in\s+india|[\.\?]|$)",
            r"(?:is|has|was)\s+([A-Za-z0-9\-\+,\s]+?)\s+(?:approved|recommended|rejected|banned|prohibited|ever\s+been)",
        ]
        for pat in patterns:
            m = re.search(pat, q, flags=re.I)
            if m:
                cand = m.group(1).strip(" ?.,'\"")
                # Remove generic filler phrases
                cand = re.sub(
                    r"^(?:the|a|an|this|that|all|any|latest|recent|new|proposals?|decisions?|discussions?|recommendations?|sec|dtab|dcc|technical\s+committee|committee|meetings?)\s+",
                    "",
                    cand,
                    flags=re.I,
                ).strip()
                cand = re.sub(
                    r"\s+(?:ever\s+been|been|proposals?|decisions?|discussions?|recommendations?)$",
                    "",
                    cand,
                    flags=re.I,
                ).strip()
                if cand and cand.lower() not in (
                    "prohibition",
                    "rejection",
                    "approval",
                    "this combination",
                    "two committee meetings",
                    "committee meetings",
                    "a particular ingredient",
                ):
                    subject = cand
                    break

    if intent == "prohibition_list" and (not subject or subject.lower() in ("prohibition", "drugs", "drug")):
        subject = ""

    # Clean fallback subject when conversational phrasing missed regex patterns
    # (e.g. "Hepatitis A?", "tell me about Hepatitis A vaccine", "vonoprazan amox status")
    if not subject and intent not in ("approved_list", "banned_list", "restrictions_list", "prohibition_list"):
        cleaned_fb = re.sub(
            r"\b(?:is|are|was|were|has|have|had|can|could|does|do|did|what|which|who|when|where|tell|me|about|"
            r"show|check|find|search|give|please|status|approval|approved|banned|ban|prohibited|prohibition|"
            r"restricted|restriction|restrictions|rejected|recommended|recommendation|recommendations|latest|"
            r"recent|history|timeline|cdsco|india|in|for|of|the|any|all|drug|drugs|medicine|medicines|"
            r"committee|sec|dtab|dcc|ndac|ever|been|this|that|there|on|with)\b",
            " ",
            q,
            flags=re.I,
        )
        cleaned_fb = " ".join(cleaned_fb.split()).strip(" ?.,'\"-:;")
        if cleaned_fb and len(cleaned_fb) >= 2:
            subject = cleaned_fb

    return {
        "original_question": q,
        "intent": intent,
        "subject_query": subject,
        "committee": committee,
        "classification_filter": classification_filter,
        "fdc_only": fdc_only,
    }


def assess_regulatory_status(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify overall regulatory status including verified Section 26A Bans, Restrictions,
    ADR Safety Directives, Official Approvals, Phase IV / PMS, and Phase III Cleared evidence.
    """
    if not records:
        return {
            "status_category": "Final status unknown",
            "summary": "No matching records exist in the currently indexed database; regulatory status cannot be established.",
            "is_final_verified": False,
        }

    # Evaluate restriction / ban signals across all matching records
    banned_recs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    restricted_recs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    adr_recs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for r in records:
        rsig = evaluate_decision_restriction_signal(r)
        if rsig["category"] == "banned_sale":
            banned_recs.append((r, rsig))
        elif rsig["category"] in ("restricted_use", "schedule_control"):
            restricted_recs.append((r, rsig))
        elif rsig["category"] == "adr_safety":
            adr_recs.append((r, rsig))

    active_restriction_notes: list[str] = []
    if banned_recs:
        br, bsig = banned_recs[0]
        gaz = bsig.get("gazette_number") or "Sec. 26A"
        active_restriction_notes.append(
            f"Statutory Ban ({gaz}, {br.get('meeting_date') or 'N/A'}): {br.get('drug_name') or 'Product'}"
        )
    if restricted_recs:
        rr, rsig = restricted_recs[0]
        active_restriction_notes.append(
            f"{rsig['restriction_basis']} ({rr.get('meeting_date') or 'N/A'})"
        )
    if adr_recs:
        ar, asig = adr_recs[0]
        active_restriction_notes.append(
            f"{asig['restriction_basis']} ({ar.get('meeting_date') or 'N/A'})"
        )

    # 0. Official Verified Section 26A / 10A Ban for Sale takes top regulatory warning priority
    if banned_recs:
        top_b, top_bsig = banned_recs[0]
        gaz = top_bsig.get("gazette_number") or "Section 26A Gazette"
        # Check if there are also approvals (e.g., partial ban like Nimesulide >100 mg or veterinary ban)
        approved_also = [r for r in records if evaluate_decision_approval_signal(r)["is_inferred_approved"]]
        extra_note = (
            f" Note: {len(approved_also)} approval record(s) also exist for other strengths/indications — verify exact ban scope."
            if approved_also
            else ""
        )
        return {
            "status_category": top_bsig["restriction_basis"],
            "summary": (
                f"Official CDSCO / MoHFW prohibition recorded under {gaz} "
                f"(date: {top_b.get('meeting_date') or 'N/A'}) covering {len(banned_recs)} matching prohibition entry/entries."
                f"{extra_note}"
            ),
            "is_final_verified": True,
            "is_banned_for_sale": top_bsig["is_banned_for_sale"],
            "active_restrictions": active_restriction_notes,
        }

    # 1. Official CDSCO Approved New Drugs / Phase IV PMS / Phase III Cleared signals
    approved_evidences: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for r in records:
        sig = evaluate_decision_approval_signal(r)
        if sig["is_inferred_approved"]:
            approved_evidences.append((r, sig))

    if approved_evidences:
        top_rec, top_sig = approved_evidences[0]
        basis = top_sig["approval_basis"] or "Approved (Phase IV / PMS / Phase III Cleared)"
        restr_suffix = (
            f" Active CDSCO restrictions/alerts also apply: {'; '.join(active_restriction_notes)}."
            if active_restriction_notes
            else ""
        )
        return {
            "status_category": (
                f"{basis} · With Regulatory Restrictions" if active_restriction_notes else basis
            ),
            "summary": (
                f"Treated as approved based on {len(approved_evidences)} CDSCO record(s) showing "
                f"{basis} (latest: {top_rec.get('committee_name')} on {top_rec.get('meeting_date') or 'N/A'}). "
                f"Evidence: {top_sig.get('evidence_excerpt') or ''}{restr_suffix}"
            ),
            "is_final_verified": bool(top_sig.get("is_official_approved")),
            "is_inferred_approved": True,
            "approval_evidence_count": len(approved_evidences),
            "active_restrictions": active_restriction_notes,
        }

    # 2. Statutory Restrictions / Schedule Controls / ADR Safety Directives (when no approval/ban row matched)
    if restricted_recs:
        top_r, top_rsig = restricted_recs[0]
        return {
            "status_category": top_rsig["restriction_basis"],
            "summary": (
                f"Official CDSCO regulatory restriction recorded ({top_rsig['restriction_basis']}, "
                f"date: {top_r.get('meeting_date') or 'N/A'}). {top_rsig.get('evidence_excerpt') or ''}"
            ),
            "is_final_verified": True,
            "active_restrictions": active_restriction_notes,
        }
    if adr_recs:
        top_a, top_asig = adr_recs[0]
        return {
            "status_category": top_asig["restriction_basis"],
            "summary": (
                f"Official CDSCO ADR safety label-update directive issued on {top_a.get('meeting_date') or 'N/A'}. "
                f"{top_asig.get('evidence_excerpt') or ''}"
            ),
            "is_final_verified": True,
            "active_restrictions": active_restriction_notes,
        }

    # 3. Otherwise examine newest committee recommendation classification
    classifications = [r.get("decision_classification") or "Unclear" for r in records]
    latest_cls = classifications[0]

    if "Prohibition Recommended" in classifications:
        return {
            "status_category": "Prohibition recommended",
            "summary": (
                "A CDSCO committee has recommended prohibition, but committee recommendations alone do not "
                "constitute a legally effective Gazette ban unless independently verified."
            ),
            "is_final_verified": False,
        }
    if latest_cls in ("Not Recommended", "Clinical Trial Not Recommended"):
        return {
            "status_category": "Not recommended",
            "summary": (
                f"Latest committee classification is '{latest_cls}'. Final regulatory status is not independently verified."
            ),
            "is_final_verified": False,
        }
    if latest_cls in ("Additional Data Requested", "Revised Protocol Requested", "Further Review Required", "Deferred"):
        return {
            "status_category": "Additional information requested",
            "summary": (
                f"Latest committee classification is '{latest_cls}'. Final regulatory status is not independently verified."
            ),
            "is_final_verified": False,
        }
    if latest_cls in (
        "Approval Recommended",
        "Permission Recommended",
        "Clinical Trial Recommended",
        "Package Insert Update Recommended",
        "Indication Expansion Recommended",
    ):
        return {
            "status_category": "Committee approval recommended",
            "summary": (
                f"Latest committee classification is '{latest_cls}'. Note: A committee recommendation alone "
                "cannot establish final CDSCO regulatory approval. Final regulatory status not independently verified."
            ),
            "is_final_verified": False,
        }

    return {
        "status_category": "Final status unknown",
        "summary": (
            f"Committee record(s) found (latest: '{latest_cls}'), but final regulatory approval status cannot be established from committee minutes alone."
        ),
        "is_final_verified": False,
    }


class RegulatoryChatbot:
    """Grounded RAG chatbot backed by deterministic RegulatorySearchEngine and optional local Ollama."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.search_engine = RegulatorySearchEngine(db)

    def _get_ollama_client(self) -> OllamaClient:
        with self.db.read_connection() as conn:
            prefs = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM user_preferences").fetchall()
            }
        return OllamaClient(
            base_url=prefs.get("ollama_base_url", DEFAULT_OLLAMA_BASE_URL),
            model=prefs.get("ollama_model", DEFAULT_OLLAMA_MODEL),
        )

    def get_status(self) -> dict[str, Any]:
        return self._get_ollama_client().health()

    def ask(
        self,
        question: str,
        confirm_normalized: bool = False,
        use_llm: bool = True,
        drug_id: str | None = None,
        intended_use: str | None = None,
    ) -> dict[str, Any]:
        """Answer a regulatory question using deterministic retrieval + optional local LLM synthesis."""
        if drug_id and str(drug_id).strip():
            return self._ask_for_drug(
                question=question,
                drug_id=str(drug_id).strip(),
                intended_use=intended_use,
                use_llm=use_llm,
            )

        interp = _interpret_question(question)
        subject = interp["subject_query"]

        # Auto-detect explicit veterinary/human intent in general questions when intended_use not explicitly forced
        eff_iu = intended_use
        if not eff_iu or eff_iu.lower() in ("all", "any", ""):
            low_q_iu = question.lower()
            if re.search(r"\b(?:veterinary|animal\s+use|livestock|poultry|for\s+dogs|for\s+cattle|for\s+animals)\b", low_q_iu) and "human" not in low_q_iu:
                eff_iu = "VETERINARY"
            elif re.search(r"\bfor\s+human\s+use\b|\bhuman\s+(?:use|drugs?|approvals?)\b", low_q_iu) and "veterinary" not in low_q_iu and "animal" not in low_q_iu:
                eff_iu = "HUMAN"

        # Special intent: list banned drugs / regulatory restrictions / ADR safety alerts
        if interp["intent"] in ("banned_list", "restrictions_list"):
            low_q = question.lower()
            cat_flt = "banned_sale" if interp["intent"] == "banned_list" else "all"
            if "schedule" in low_q:
                cat_flt = "schedule_control"
            elif "adr" in low_q or "safety" in low_q:
                cat_flt = "adr_safety"
            elif "restricted" in low_q and "ban" not in low_q:
                cat_flt = "restricted_use"
            dtype_flt = "all"
            if re.search(r"\bsingle\s+salts?\b", low_q) and not re.search(r"\bfdcs?\b", low_q):
                dtype_flt = "single_salt"
            elif re.search(r"\bfdcs?\b|fixed\s+dose", low_q) and not re.search(r"\bsingle\s+salts?\b", low_q):
                dtype_flt = "fdc"
            residual = re.sub(
                r"\b(?:list|show|all|which|banned|ban|prohibited|prohibition|restricted|restrictions?|for|sale|section|26a|26|a|drugs?|products?|fdcs?|fixed|dose|single|salts?|schedule|h1|adr|safety|alerts?|notifications?|cdsco|india|in|under|of|and|or)\b",
                " ",
                subject,
                flags=re.I,
            )
            residual = " ".join(residual.split()).strip(" ?.,'\"-")
            rdata = list_all_restrictions(
                self.db,
                category=cat_flt,
                drug_type=dtype_flt,
                query=residual,
                intended_use=eff_iu or "all",
                limit=50,
            )
            records = rdata["results"]
            status_info = {
                "status_category": f"{rdata['total']} Banned / Restricted Records ({rdata['unique_drugs']} Drugs)",
                "summary": (
                    f"Found {rdata['total']} official CDSCO ban/restriction records across {rdata['unique_documents']} source documents "
                    f"({rdata['banned_sale_count']} Banned for Sale under Sec. 26A, {rdata['restricted_use_count']} Restricted Use, "
                    f"{rdata['schedule_control_count']} Schedule Controls, {rdata['adr_safety_count']} ADR Safety Alerts)."
                ),
                "is_final_verified": True,
            }
            citations = [
                {
                    "decision_id": r["id"],
                    "stable_uid": r["stable_uid"],
                    "meeting_date": r.get("meeting_date"),
                    "committee": r.get("committee_name"),
                    "subdivision": r.get("subdivision_name"),
                    "agenda_number": r.get("application_number") or r.get("agenda_number"),
                    "drug_name": r.get("drug_name"),
                    "manufacturer": r.get("manufacturer_name"),
                    "decision_classification": r["restriction_signal"]["restriction_basis"],
                    "recommendation_summary": r["restriction_signal"]["evidence_excerpt"],
                    "verified_regulatory_status": r.get("verified_regulatory_status"),
                    "original_pdf_url": r.get("original_pdf_url"),
                    "source_page_number": r.get("source_page_number"),
                }
                for r in records[:15]
            ]
            lines = [
                f"**{status_info['summary']}**",
                "",
                "**Recent Banned / Restricted Drugs (newest first — open Bans & restrictions for the full searchable list & Excel export):**",
            ]
            for idx, r in enumerate(records[:15], start=1):
                rsig = r["restriction_signal"]
                gaz = rsig.get("gazette_number") or r.get("subdivision_name") or ""
                lines.append(
                    f"{idx}. **{r.get('drug_name') or 'Product'}** | {r.get('meeting_date') or '—'} | "
                    f"{gaz + ' | ' if gaz else ''}**{rsig['restriction_basis']}**"
                )
            return {
                "question": question,
                "answer": "\n".join(lines),
                "interpretation": interp,
                "regulatory_status": status_info,
                "citations": citations,
                "records_found": rdata["total"],
                "requires_confirmation": False,
                "external_search": build_external_search_links(question),
                "llm_used": False,
                "ollama_status": self.get_status(),
            }

        # Special intent: list all Phase IV / PMS / Phase III cleared approved drugs across all documents
        if interp["intent"] == "approved_list":
            low_q = question.lower()
            sig_flt = "all"
            if ("phase 4" in low_q or "phase iv" in low_q or "pms" in low_q or "post" in low_q) and not ("phase 3" in low_q or "phase iii" in low_q):
                sig_flt = "phase4_pms"
            elif ("phase 3" in low_q or "phase iii" in low_q) and not ("phase 4" in low_q or "phase iv" in low_q or "pms" in low_q):
                sig_flt = "phase3_cleared"
            elif "official" in low_q or "new drugs list" in low_q or "salt approval" in low_q:
                sig_flt = "official_approved"
            dtype_flt = "all"
            if re.search(r"\bsingle\s+salts?\b", low_q) and not re.search(r"\bfdcs?\b", low_q):
                dtype_flt = "single_salt"
            elif re.search(r"\bfdcs?\b|fixed\s+dose", low_q) and not re.search(r"\bsingle\s+salts?\b", low_q):
                dtype_flt = "fdc"
            # Strip generic phase/approval phrasing so only a genuine drug/keyword filter remains
            residual = re.sub(
                r"\b(?:phase|iv|iii|4|3|pms|post[\s\-]*market(?:ing)?|surveillance|cleared|clear|approved|approval|drugs?|products?|single|salts?|fdcs?|fixed|dose|official|list|show|all|or|and|for|in|with|clinical|trials?|stud(?:y|ies)|marketing|recommended|sec|dtab|dcc|docs?|documents?)\b",
                " ",
                subject,
                flags=re.I,
            )
            residual = " ".join(residual.split()).strip(" ?.,'\"-")
            ev_data = list_all_approval_evidence(
                self.db,
                signal_filter=sig_flt,
                drug_type=dtype_flt,
                query=residual,
                committee=interp["committee"],
                intended_use=eff_iu or "all",
                limit=50,
            )
            records = ev_data["results"]
            status_info = {
                "status_category": f"{ev_data['total']} Approved Records ({ev_data['unique_drugs']} Drugs)",
                "summary": (
                    f"Found {ev_data['total']} approved records across {ev_data['unique_documents']} CDSCO PDFs "
                    f"({ev_data['single_salt_count']} Single Salts, {ev_data['fdc_count']} FDCs; "
                    f"{ev_data['official_approved_count']} Official CDSCO List, "
                    f"{ev_data['phase4_pms_count']} Phase IV/PMS, {ev_data['phase3_cleared_count']} Phase III Cleared)."
                ),
                "is_final_verified": False,
                "is_inferred_approved": True,
            }
            citations = [
                {
                    "decision_id": r["id"],
                    "stable_uid": r["stable_uid"],
                    "meeting_date": r.get("meeting_date"),
                    "committee": r.get("committee_name"),
                    "subdivision": r.get("subdivision_name"),
                    "agenda_number": r.get("agenda_number"),
                    "drug_name": r.get("drug_name"),
                    "manufacturer": r.get("manufacturer_name"),
                    "decision_classification": r["approval_signal"]["approval_basis"],
                    "recommendation_summary": r["approval_signal"]["evidence_excerpt"],
                    "verified_regulatory_status": r.get("verified_regulatory_status"),
                    "original_pdf_url": r.get("original_pdf_url"),
                    "source_page_number": r.get("source_page_number"),
                }
                for r in records[:15]
            ]
            lines = [
                f"**{status_info['summary']}**",
                "",
                "**Top Matching Drugs (newest first — see Drug Search → Approved Signals for full list & Excel export):**",
            ]
            for idx, r in enumerate(records[:15], start=1):
                sig = r["approval_signal"]
                lines.append(
                    f"{idx}. **{r.get('drug_name') or 'Product'}** ({r.get('manufacturer_name') or '—'}) | "
                    f"{r.get('committee_code') or r.get('committee_name')} | {r.get('meeting_date') or '—'} | "
                    f"**{sig['approval_basis']}**"
                )
            return {
                "question": question,
                "answer": "\n".join(lines),
                "interpretation": interp,
                "regulatory_status": status_info,
                "citations": citations,
                "records_found": ev_data["total"],
                "requires_confirmation": False,
                "external_search": build_external_search_links(question),
                "llm_used": False,
                "ollama_status": self.get_status(),
            }

        # Step 1: Deterministic retrieval via UnifiedSearchService + RegulatorySearchEngine
        # Handles spelling typos ("Is Zolpidm approved in India?"), prefix matches, chemical forms,
        # and formulations while preserving exact assess_regulatory_status() semantics and strict FDC rules!
        effective_query = subject
        fuzzy_correction: dict[str, Any] | None = None
        incomplete_indexing_notice: str | None = None
        unified_svc = UnifiedSearchService(self.db)
        if effective_query and interp["intent"] not in ("banned_list", "restrictions_list", "approved_list"):
            uni_res = unified_svc.search_unified(
                query=effective_query,
                mode="auto",
                committee=interp["committee"],
                classification=interp["classification_filter"],
                intended_use=eff_iu,
                limit=20,
            )
            incomplete_indexing_notice = uni_res.get("incomplete_indexing_notice")
            if uni_res.get("fuzzy_correction") and uni_res["fuzzy_correction"].get("applied"):
                fuzzy_correction = uni_res["fuzzy_correction"]
                # Route fuzzy/prefix/spelling-corrected single canonical drug queries cleanly via _ask_for_drug
                if uni_res.get("exact_drug_count") == 1 and not uni_res.get("unresolved_ingredients"):
                    matched_uid = uni_res["exact_drugs"][0]["stable_uid"]
                    drug_ans = self._ask_for_drug(
                        question=question,
                        drug_id=matched_uid,
                        intended_use=eff_iu,
                        use_llm=use_llm,
                    )
                    drug_ans["fuzzy_correction"] = fuzzy_correction
                    drug_ans["answer"] = (
                        f"*Showing results for **{fuzzy_correction['corrected_query']}** "
                        f"(interpreted from \"{fuzzy_correction['original_query']}\").*\n\n"
                        + drug_ans["answer"]
                    )
                    if incomplete_indexing_notice:
                        drug_ans["incomplete_indexing_notice"] = incomplete_indexing_notice
                        drug_ans["answer"] += f"\n\n*Note: {incomplete_indexing_notice}*"
                    return drug_ans
                effective_query = fuzzy_correction["corrected_query"]

        search_res = self.search_engine.search(
            query=effective_query,
            mode="auto",
            committee=interp["committee"],
            classification=interp["classification_filter"],
            intended_use=eff_iu,
            sort="newest",
            confirm_normalized=confirm_normalized,
            limit=50,
        )

        # Handle confirmation required (duplicates / ambiguous query)
        if search_res.get("status") == "confirmation_required":
            return {
                "question": question,
                "answer": search_res["message"],
                "interpretation": interp,
                "search_query": effective_query,
                "regulatory_status": {
                    "status_category": "Confirmation required",
                    "summary": search_res["message"],
                    "is_final_verified": False,
                },
                "citations": [],
                "records_found": 0,
                "requires_confirmation": True,
                "normalized_interpretation": search_res.get("normalized_interpretation"),
                "duplicate_warnings": search_res.get("duplicate_warnings", []),
                "external_search": search_res.get("external_search"),
                "llm_used": False,
                "ollama_status": self.get_status(),
            }

        records: list[dict[str, Any]] = search_res.get("results") or []
        total_matched = int(search_res.get("total") or len(records))
        search_fallback_used = False

        # Step 1b: Safe search fallback when primary retrieval returned 0 records.
        # CRITICAL SAFEGUARD: NEVER bypass strict FDC exclusion when query resolved to a multi-ingredient strict FDC!
        is_strict_fdc_zero = search_res.get("effective_mode") == "strict_fdc" and total_matched == 0
        if not records and not is_strict_fdc_zero:
            # Fallback A: retry without committee/classification filter if one narrowed results to 0
            if (interp["committee"] or interp["classification_filter"]) and effective_query:
                fb_res = self.search_engine.search(
                    query=effective_query,
                    mode="auto",
                    sort="newest",
                    confirm_normalized=confirm_normalized,
                    limit=50,
                )
                if fb_res.get("results"):
                    search_res = fb_res
                    records = fb_res["results"]
                    total_matched = int(fb_res.get("total") or len(records))
                    search_fallback_used = True

            # Fallback B: strip question/status filler words from raw question and run auto + full_text search
            if not records:
                cleaned_q = re.sub(
                    r"\b(?:is|are|was|were|has|have|can|does|do|what|which|tell|me|about|show|check|find|search|"
                    r"status|approval|approved|banned|ban|prohibited|prohibition|restricted|restrictions|rejected|"
                    r"recommended|latest|recent|cdsco|india|in|for|of|the|any|all|drug|drugs|medicine|sec|dtab|dcc|ndac)\b",
                    " ",
                    question,
                    flags=re.I,
                )
                cleaned_q = " ".join(cleaned_q.split()).strip(" ?.,'\"-:;")
                if cleaned_q and cleaned_q.lower() != (effective_query or "").lower():
                    fb_auto = self.search_engine.search(
                        query=cleaned_q,
                        mode="auto",
                        sort="newest",
                        confirm_normalized=confirm_normalized,
                        limit=50,
                    )
                    if fb_auto.get("effective_mode") != "strict_fdc" or fb_auto.get("results"):
                        if fb_auto.get("results"):
                            search_res = fb_auto
                            records = fb_auto["results"]
                            total_matched = int(fb_auto.get("total") or len(records))
                            effective_query = cleaned_q
                            search_fallback_used = True

                # Fallback C: full-text fallback on cleaned query (only for non-strict-FDC queries)
                if not records and (cleaned_q or effective_query):
                    ft_q = cleaned_q or effective_query
                    ft_res = self.search_engine.search(
                        query=ft_q,
                        mode="full_text",
                        sort="newest",
                        limit=50,
                    )
                    if ft_res.get("results"):
                        search_res = ft_res
                        records = ft_res["results"]
                        total_matched = int(ft_res.get("total") or len(records))
                        effective_query = ft_q
                        search_fallback_used = True

        # Refine for specific intents
        if interp["fdc_only"] and records:
            fdc_cat = (search_res.get("categories") or {}).get("fdcs_containing_ingredient")
            if fdc_cat is not None:
                records = fdc_cat
            else:
                records = [r for r in records if r.get("is_fdc") or (r.get("ingredient_count") or 0) >= 2]

        if interp["intent"] == "rejection_check" and records:
            rej = [
                r
                for r in records
                if r.get("decision_classification")
                in ("Not Recommended", "Clinical Trial Not Recommended", "Prohibition Recommended")
            ]
            if rej:
                records = rej

        # Identify ingredients for preserving full external search query
        parsed = search_res.get("parsed_query") or {}
        identified_ings = [u["canonical_name"] for u in parsed.get("unique_resolved", [])]
        ext_links = build_external_search_links(
            original_query=subject or question,
            identified_ingredients=identified_ings if identified_ings else None,
        )

        # No-result behavior (Section 13 + V4 Section 19 coverage-gap disclosure)
        if not records:
            cov_note = ""
            try:
                with self.db.read_connection() as conn:
                    unres_cnt = conn.execute(
                        "SELECT COUNT(*) FROM decisions WHERE record_validity = 'unresolved_fragment'"
                    ).fetchone()[0]
                    docs_cnt = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
                cov_note = (
                    f"\n\n*Archive coverage disclosure: This local index covers {docs_cnt:,} downloaded CDSCO documents "
                    f"({unres_cnt:,} historical fragments remain unresolved after PDF audit) and does not encompass "
                    "non-digitized approvals, Sugam/Drugs@CDSCO entries outside scraped lists, or State Licensing Authority approvals.*"
                )
            except Exception:
                cov_note = ""
            no_res_answer = (
                f"{NO_RESULT_PRIMARY_NOTICE}\n\n"
                f"{NO_RESULT_LEGAL_DISCLAIMER}\n\n"
                "Final approval, rejection, or prohibition status cannot be established from the currently indexed local CDSCO records. "
                "Use the **Search Google** or **Search CDSCO Website** buttons below to check external official sources."
                f"{cov_note}"
            )
            return {
                "question": question,
                "answer": no_res_answer,
                "interpretation": interp,
                "search_query": effective_query or question,
                "search_fallback_used": search_fallback_used,
                "regulatory_status": {
                    "status_category": "Final status unknown",
                    "summary": "No matching records found in the currently indexed database.",
                    "is_final_verified": False,
                },
                "citations": [],
                "records_found": 0,
                "requires_confirmation": False,
                "external_search": ext_links,
                "llm_used": False,
                "ollama_status": self.get_status(),
            }

        status_info = assess_regulatory_status(records)
        citations = [
            {
                "decision_id": r["id"],
                "stable_uid": r["stable_uid"],
                "meeting_date": r.get("meeting_date"),
                "committee": r.get("committee_name"),
                "subdivision": r.get("subdivision_name"),
                "agenda_number": r.get("agenda_number"),
                "drug_name": r.get("drug_name"),
                "manufacturer": r.get("manufacturer_name"),
                "decision_classification": r.get("decision_classification"),
                "recommendation_summary": r.get("recommendation_summary"),
                "verified_regulatory_status": r.get("verified_regulatory_status"),
                "original_pdf_url": r.get("original_pdf_url"),
                "source_page_number": r.get("source_page_number"),
                "match_label": r.get("match_label"),
            }
            for r in records[:25]
        ]

        # Build deterministic grounded summary (always reliable, even when Ollama is offline)
        deterministic_answer = self._format_deterministic_answer(interp, records[:8], status_info)

        # Optionally enhance with local Ollama if requested, running, and responsive (strict fast fallback to local engine)
        ollama = self._get_ollama_client()
        health = ollama.health() if use_llm else {"available": False, "model_installed": False, "message": "Local engine mode."}
        llm_used = False
        final_answer = deterministic_answer

        if use_llm and health["available"] and health["model_installed"]:
            context_blocks = []
            for idx, r in enumerate(records[:4], start=1):
                sig = evaluate_decision_approval_signal(r)
                sig_label = sig.get("approval_basis") or "None"
                context_blocks.append(
                    f"[Record {idx}] UID={r['stable_uid']} | Date={r.get('meeting_date') or 'Unknown'} | "
                    f"Committee={r.get('committee_name')} ({r.get('subdivision_name') or 'General'}) | "
                    f"Agenda={r.get('agenda_number') or 'N/A'} | Drug={r.get('drug_name') or 'N/A'} | "
                    f"FDC={r.get('fdc_composition') or 'No'} | Manufacturer={r.get('manufacturer_name') or 'N/A'} | "
                    f"Classification={r.get('decision_classification')} | "
                    f"ApprovalSignal={sig_label} | "
                    f"VerifiedStatus={r.get('verified_regulatory_status')} | "
                    f"Page={r.get('source_page_number') or 'N/A'} | "
                    f"Recommendation: {r.get('exact_recommendation', '')[:360]}"
                )
            prompt = (
                f"User Question: {question}\n"
                f"Assessed Regulatory Status Category: {status_info['status_category']}\n"
                f"Assessment Summary: {status_info['summary']}\n\n"
                f"RETRIEVED DATABASE RECORDS:\n" + "\n\n".join(context_blocks) + "\n\n"
                "Provide a concise, strictly grounded answer citing record numbers, meeting dates, committees, "
                "and manufacturers, following the Assessed Regulatory Status Category and Approval Intelligence Rule."
            )
            ok, llm_text = ollama.generate(
                prompt=prompt,
                system_prompt=SYSTEM_PROMPT,
                model=health.get("configured_model"),
            )
            if ok and llm_text:
                final_answer = llm_text
                llm_used = True

        return {
            "question": question,
            "answer": final_answer,
            "interpretation": interp,
            "search_query": effective_query or question,
            "search_fallback_used": search_fallback_used,
            "regulatory_status": status_info,
            "citations": citations,
            "records_found": max(total_matched, len(records)),
            "requires_confirmation": False,
            "external_search": ext_links,
            "llm_used": llm_used,
            "ollama_status": health,
        }

    def _format_deterministic_answer(
        self,
        interp: dict[str, Any],
        records: list[dict[str, Any]],
        status_info: dict[str, Any],
    ) -> str:
        lines: list[str] = [
            f"**Regulatory Status Assessment:** {status_info['status_category']}",
            status_info["summary"],
            "",
        ]

        if interp["intent"] == "manufacturers":
            mfrs = sorted(
                {
                    r.get("manufacturer_canonical") or r.get("manufacturer_name")
                    for r in records
                    if r.get("manufacturer_name")
                }
            )
            if mfrs:
                lines.append(f"**Manufacturers / Applicants Identified ({len(mfrs)}):** " + ", ".join(mfrs))
                lines.append("")

        lines.append(f"**Grounded CDSCO Records ({len(records)} shown, newest first):**")
        for idx, r in enumerate(records, start=1):
            mdate = r.get("meeting_date") or "Date unclear"
            comm = r.get("committee_name") or "CDSCO"
            sub = f" ({r['subdivision_name']})" if r.get("subdivision_name") else ""
            mfr = f" — *{r['manufacturer_name']}*" if r.get("manufacturer_name") else ""
            lines.append(
                f"{idx}. **{r.get('drug_name') or 'Regulatory Item'}**{mfr} | {comm}{sub} | {mdate} "
                f"| Classification: **{r.get('decision_classification')}**\n"
                f"   - Summary: {r.get('recommendation_summary') or ''}\n"
                f"   - Regulatory Status: {r.get('verified_regulatory_status')}"
            )
            refs = r.get("historical_references") or []
            if refs:
                ref_txts = [
                    f"{rf.get('referenced_committee')} ({rf.get('referenced_meeting_date') or 'date N/A'})"
                    for rf in refs[:4]
                ]
                lines.append(f"   - Historical References Noted: {', '.join(ref_txts)}")

        return "\n".join(lines)

    def _ask_for_drug(
        self,
        question: str,
        drug_id: str,
        intended_use: str | None = None,
        use_llm: bool = True,
    ) -> dict[str, Any]:
        """Contextual drug-scoped assistant (Section 10): strictly grounds answers in the selected canonical drug."""
        low_q = (question or "").lower()

        # Infer intended-use scope from question if not explicitly filtered
        eff_iu = intended_use
        if not eff_iu or eff_iu.lower() in ("all", "any", ""):
            if re.search(r"\b(?:veterinary|animal|livestock|poultry|dogs?|cats?|cattle|cows?)\b", low_q) and "human" not in low_q:
                eff_iu = "VETERINARY"
            elif re.search(r"\bhuman\b", low_q) and not re.search(r"\b(?:veterinary|animal)\b", low_q):
                eff_iu = "HUMAN"

        with self.db.read_connection() as conn:
            monograph = get_drug_monograph(conn, drug_id, intended_use=eff_iu)
            full_monograph = get_drug_monograph(conn, drug_id) if eff_iu else monograph

        if not full_monograph:
            ext = build_external_search_links(question)
            return {
                "question": question,
                "drug_id": drug_id,
                "answer": f"No canonical drug entity found for ID `{drug_id}` in the local database.",
                "regulatory_status": {
                    "status_category": "Drug not found",
                    "summary": f"Canonical drug {drug_id} was not found.",
                    "is_final_verified": False,
                },
                "citations": [],
                "records_found": 0,
                "requires_confirmation": False,
                "external_search": ext,
                "llm_used": False,
                "ollama_status": self.get_status(),
            }

        ident = full_monograph["identity"]
        canon_name = ident["canonical_name"]
        scoped_mono = monograph or full_monograph
        records = list(scoped_mono.get("all_records") or [])

        # Optional year filter (e.g. "what changed since 2020?")
        year_m = re.search(r"\b(?:since|after|from)\s+(19\d\d|20\d\d)\b", low_q)
        since_year = year_m.group(1) if year_m else None
        if since_year:
            records = [r for r in records if (r.get("meeting_date") or "") >= f"{since_year}-01-01"]

        ov = scoped_mono["overview"]
        ext_links = build_external_search_links(
            original_query=canon_name,
            identified_ingredients=ident.get("ingredients") or [canon_name],
        )

        # Build strict scope-aware deterministic response for this canonical drug ONLY
        lines: list[str] = [
            f"**Drug Monograph Context:** {canon_name} (`{ident['stable_uid']}` · {ident['drug_type']})",
            f"**Human Status:** {full_monograph['overview']['human_status']} | **Veterinary Status:** {full_monograph['overview']['veterinary_status']}",
            f"**Scope-Aware Summary:** {full_monograph['overview']['regulatory_summary_note']}",
        ]
        # V4 Component-role & unresolved-role disclosure (e.g., EDTA in Ceftriaxone + Sulbactam + EDTA)
        comp_roles = ident.get("component_roles") or []
        non_active_or_flagged = [
            c for c in comp_roles if c.get("component_role") != "ACTIVE_INGREDIENT" or c.get("role_review_required")
        ]
        if non_active_or_flagged:
            role_notes = "; ".join(
                f"{c['component_name']} ({c['component_role']}, confidence: {c['role_confidence']}"
                + (", review flagged" if c.get("role_review_required") else "")
                + ")"
                for c in non_active_or_flagged
            )
            lines.append(f"**Formulation Component Roles:** {role_notes}")
            if ident.get("active_composition_signature") and ident.get("active_composition_signature") != ident.get("published_formulation_signature"):
                lines.append(
                    f"**Signatures:** Active: `{ident['active_composition_signature']}` | Published formulation: `{ident['published_formulation_signature']}`"
                )
        lines.append("")

        if eff_iu and eff_iu.upper() == "VETERINARY" and not records:
            lines.append(
                f"No **veterinary** CDSCO regulatory records are currently indexed for **{canon_name}**. "
                f"(Total records across all uses: {full_monograph['overview']['all_records_total']}; "
                f"Human records: {ident['intended_use_counts'].get('HUMAN', 0) + ident['intended_use_counts'].get('HUMAN_AND_VETERINARY', 0)})."
            )
        elif since_year and not records:
            lines.append(
                f"No regulatory records dated **{since_year} or later** were found for **{canon_name}**."
            )
        else:
            # Tailor section highlights to user's specific question
            if re.search(r"\b(?:strength|dosage|formulation|indication|route)\b", low_q):
                apps = scoped_mono.get("approved_formulations") or []
                if apps:
                    lines.append(f"**Approved Formulations & Indications ({len(apps)}):**")
                    for idx, a in enumerate(apps[:12], start=1):
                        form_str = " · ".join(p for p in [a.get("strength"), a.get("dosage_form"), a.get("route")] if p) or a.get("drug_name")
                        ind_str = f" | Indication: {a['indication']}" if a.get("indication") else ""
                        lines.append(
                            f"{idx}. **{form_str}** ({a.get('approval_type') or a.get('approval_basis')}) | "
                            f"{a.get('meeting_date') or '—'} | {a.get('intended_use_category')}{ind_str}"
                        )
                    lines.append("")
                else:
                    lines.append("No official approved formulations are documented for this drug in the indexed CDSCO archive.")
                    lines.append("")

            if re.search(r"\b(?:manufacturer|applicant|company|firm|reject|not\s+recommended|why)\b", low_q):
                mfrs = scoped_mono.get("manufacturers") or []
                if mfrs:
                    lines.append(f"**Manufacturers / Applicants ({len(mfrs)}):**")
                    for m in mfrs[:12]:
                        out_str = "; ".join(f"{k}: {v}" for k, v in m["outcomes"].items())
                        lines.append(
                            f"- **{m['manufacturer_name']}** ({m['submission_count']} submission(s), "
                            f"{m['earliest_date'] or '—'} to {m['latest_date'] or '—'}): {out_str}"
                        )
                    lines.append("")
                rej = [r for r in records if (r.get("decision_classification") or "").lower() in ("not recommended", "clinical trial not recommended")]
                if rej:
                    lines.append(f"**Committee Rejections / Not Recommended ({len(rej)}):**")
                    for idx, r in enumerate(rej[:8], start=1):
                        lines.append(
                            f"{idx}. **{r.get('manufacturer_canonical') or r.get('manufacturer_name') or 'Applicant unspecified'}** | "
                            f"{r.get('committee_name')} ({r.get('meeting_date') or '—'}): "
                            f"{(r.get('exact_recommendation') or r.get('recommendation_summary') or '')[:320]}"
                        )
                    lines.append("")

            if re.search(r"\b(?:ban|banned|prohibit|restrict|schedule|adr|safety)\b", low_q):
                bans = scoped_mono.get("bans_and_restrictions") or []
                if bans:
                    lines.append(f"**Bans, Prohibitions & Restrictions ({len(bans)}):**")
                    for idx, b in enumerate(bans[:10], start=1):
                        lines.append(
                            f"{idx}. **{b.get('basis')}** {b.get('gazette_number') or ''} ({b.get('meeting_date') or '—'}) "
                            f"[{b.get('intended_use_category')}] — {(b.get('exact_recommendation') or '')[:260]}"
                        )
                    lines.append("")
                else:
                    lines.append(f"No Section 26A bans or regulatory restrictions are indexed for **{canon_name}**.")
                    lines.append("")

            if records:
                hdr_scope = f" since {since_year}" if since_year else ""
                lines.append(f"**Grounded Records for {canon_name}{hdr_scope} ({len(records)} total, showing up to 10):**")
                for idx, r in enumerate(records[:10], start=1):
                    mfr = r.get("manufacturer_canonical") or r.get("manufacturer_name")
                    mfr_s = f" — *{mfr}*" if mfr else ""
                    lines.append(
                        f"{idx}. **{r.get('meeting_date') or 'Date unclear'}** | {r.get('committee_name')} "
                        f"[{r.get('intended_use_category') or 'UNSPECIFIED'}]{mfr_s} | "
                        f"**{r.get('decision_classification')}**\n"
                        f"   - {(r.get('recommendation_summary') or r.get('exact_recommendation') or '')[:260]}"
                    )

        # Note related FDCs ONLY as distinct separate compositions (NEVER as evidence for this drug!)
        rel_fdcs = full_monograph.get("related_fdcs") or []
        if rel_fdcs and re.search(r"\b(?:related|fdc|combination|other|superset)\b", low_q):
            lines.append("")
            lines.append(
                f"**Separate Related FDCs ({len(rel_fdcs)}) — Distinct Compositions (NOT evidence for {canon_name} itself):**"
            )
            for rf in rel_fdcs[:8]:
                b_str = ", ".join(b["label"] for b in (rf.get("status_badges") or [])[:3]) or "Recorded"
                lines.append(f"- **{rf['canonical_name']}** ({rf['total_records']} record(s); {b_str})")

        deterministic_answer = "\n".join(lines)

        citations = [
            {
                "decision_id": r["id"],
                "stable_uid": r["stable_uid"],
                "meeting_date": r.get("meeting_date"),
                "committee": r.get("committee_name"),
                "subdivision": r.get("subdivision_name"),
                "agenda_number": r.get("agenda_number"),
                "drug_name": r.get("drug_name"),
                "manufacturer": r.get("manufacturer_canonical") or r.get("manufacturer_name"),
                "intended_use_category": r.get("intended_use_category") or "UNSPECIFIED",
                "decision_classification": r.get("decision_classification"),
                "recommendation_summary": r.get("recommendation_summary"),
                "verified_regulatory_status": r.get("verified_regulatory_status"),
                "original_pdf_url": r.get("original_pdf_url") or r.get("document_source_url"),
                "source_page_number": r.get("source_page_number"),
            }
            for r in records[:25]
        ]

        # Optional local Ollama synthesis strictly bounded to THIS canonical drug's records
        ollama = self._get_ollama_client()
        health = ollama.health() if use_llm else {"available": False, "model_installed": False, "message": "Local engine mode."}
        llm_used = False
        final_answer = deterministic_answer

        if use_llm and records and health["available"] and health["model_installed"]:
            ctx_blocks = []
            for idx, r in enumerate(records[:6], start=1):
                ctx_blocks.append(
                    f"[Record {idx}] UID={r['stable_uid']} | Date={r.get('meeting_date') or 'Unknown'} | "
                    f"Committee={r.get('committee_name')} | IntendedUse={r.get('intended_use_category')} | "
                    f"Manufacturer={r.get('manufacturer_canonical') or r.get('manufacturer_name') or 'N/A'} | "
                    f"Classification={r.get('decision_classification')} | Verified={r.get('verified_regulatory_status')} | "
                    f"Page={r.get('source_page_number') or 'N/A'} | "
                    f"Text={(r.get('exact_recommendation') or '')[:350]}"
                )
            prompt = (
                f"Selected Canonical Drug: {canon_name} ({ident['stable_uid']}, {ident['drug_type']})\n"
                f"Human Status: {full_monograph['overview']['human_status']}\n"
                f"Veterinary Status: {full_monograph['overview']['veterinary_status']}\n"
                f"Scope-Aware Summary: {full_monograph['overview']['regulatory_summary_note']}\n"
                f"User Question: {question}\n\n"
                f"STRICTLY SCOPED RECORDS FOR {canon_name} ONLY:\n" + "\n\n".join(ctx_blocks) + "\n\n"
                "Rules: Answer strictly from these records for this exact canonical drug. Never treat a separate "
                "manufacturer SEC rejection as invalidating a prior official approval, and never confuse human vs. veterinary scope."
            )
            ok, llm_text = ollama.generate(
                prompt=prompt,
                system_prompt=SYSTEM_PROMPT,
                model=health.get("configured_model"),
            )
            if ok and llm_text:
                final_answer = llm_text
                llm_used = True

        status_badge_cat = " · ".join(ov.get("badge_labels") or ["Regulatory History"])[:90]
        return {
            "question": question,
            "drug_id": ident["stable_uid"],
            "drug_name": canon_name,
            "answer": final_answer,
            "interpretation": {"intent": "drug_monograph_qa", "drug_id": ident["stable_uid"], "intended_use": eff_iu},
            "search_query": canon_name,
            "regulatory_status": {
                "status_category": status_badge_cat,
                "summary": ov.get("regulatory_summary_note") or "",
                "is_final_verified": ov["counts"]["official_approvals"] > 0 or ov["counts"]["prohibitions"] > 0,
                "is_inferred_approved": ov["counts"]["official_approvals"] > 0 or ov["counts"]["inferred_approvals"] > 0,
                "badges": ov.get("badges") or [],
            },
            "citations": citations,
            "records_found": len(records),
            "requires_confirmation": False,
            "external_search": ext_links,
            "llm_used": llm_used,
            "ollama_status": health,
        }
