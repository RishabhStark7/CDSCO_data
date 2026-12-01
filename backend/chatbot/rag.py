"""Deterministic retrieval-augmented regulatory chatbot with strict FDC and approval safeguards."""

from __future__ import annotations

import re
from typing import Any

from backend.chatbot.ollama_client import OllamaClient
from backend.config import DEFAULT_OLLAMA_BASE_URL, DEFAULT_OLLAMA_MODEL
from backend.database.db import DatabaseManager
from backend.search.approval_intelligence import (
    evaluate_decision_approval_signal,
    list_all_approval_evidence,
)
from backend.search.engine import RegulatorySearchEngine
from backend.search.external import (
    NO_RESULT_LEGAL_DISCLAIMER,
    NO_RESULT_PRIMARY_NOTICE,
    build_external_search_links,
)

SYSTEM_PROMPT = """You are a pharmaceutical regulatory intelligence assistant for Indian CDSCO committee records.
STRICT RULES:
1. Answer ONLY using the provided verified database records below. NEVER invent drugs, dates, meetings, manufacturers, or approvals.
2. APPROVAL INTELLIGENCE RULE: If the assessed status shows an independently verified Gazette/CDSCO approval OR a positive Phase IV / Post-Marketing Surveillance (PMS) study approval/recommendation OR a Phase III cleared / Phase III waiver granted / manufacture-or-import-and-market recommendation, explicitly state that the drug is treated as APPROVED on that basis, cite the exact meeting date, committee, manufacturer, and evidence excerpt, while transparently noting if formal Gazette notification is not separately verified.
3. Other committee recommendations (e.g. Phase I/II trials, deferred, additional data requested, or rejected waivers) NEVER establish approval.
4. A committee recommendation for prohibition NEVER alone establishes a legally effective government ban unless an independent Gazette notification is verified.
5. For multi-ingredient queries, NEVER discuss partial combinations as matching results.
6. Always cite the committee, meeting date, manufacturer (if present), agenda/serial number, and source PDF reference for every claim.
7. Keep answers concise, structured, and legally precise."""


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

    if re.search(r"\b(?:list|show|all|which)\b.*\b(?:phase\s*(?:4|iv|3|iii)|pms|post[\s\-]*market|approved\s+drugs)\b", low):
        intent = "approved_list"
    elif re.search(r"\b(?:is|are|has|was)\b.+\bapproved\b|approval\s+status", low):
        intent = "approval_check"
    elif re.search(r"\bwhich\s+drugs?\b.+\bprohibit|\bprohibit(?:ed|ion)\b.+\bdrugs?\b|recommended\s+for\s+prohibition", low):
        intent = "prohibition_list"
        classification_filter = "Prohibition Recommended"
    elif re.search(r"\bprohibit|\bban(?:ned)?\b", low):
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

    return {
        "original_question": q,
        "intent": intent,
        "subject_query": subject,
        "committee": committee,
        "classification_filter": classification_filter,
        "fdc_only": fdc_only,
    }


def assess_regulatory_status(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify overall regulatory status including Phase IV / PMS and Phase III Cleared evidence."""
    if not records:
        return {
            "status_category": "Final status unknown",
            "summary": "No matching records exist in the currently indexed database; regulatory approval status cannot be established.",
            "is_final_verified": False,
        }

    # 1. Independently verified final regulatory action
    for r in records:
        if r.get("final_regulatory_action") and r.get("verification_status") == "Verified":
            return {
                "status_category": "Final approval independently verified",
                "summary": f"Independently verified regulatory action recorded: {r['final_regulatory_action']}.",
                "is_final_verified": True,
            }

    # 2. Check Phase IV / Post-Marketing Surveillance or Phase III Cleared / Marketing Recommended signals
    approved_evidences: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for r in records:
        sig = evaluate_decision_approval_signal(r)
        if sig["is_inferred_approved"]:
            approved_evidences.append((r, sig))

    if approved_evidences:
        top_rec, top_sig = approved_evidences[0]
        basis = top_sig["approval_basis"] or "Approved (Phase IV / PMS / Phase III Cleared)"
        return {
            "status_category": basis,
            "summary": (
                f"Treated as approved based on {len(approved_evidences)} CDSCO committee record(s) showing "
                f"{basis} (latest: {top_rec.get('committee_name')} on {top_rec.get('meeting_date') or 'N/A'}). "
                f"Evidence: {top_sig.get('evidence_excerpt') or ''}"
            ),
            "is_final_verified": False,
            "is_inferred_approved": True,
            "approval_evidence_count": len(approved_evidences),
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

    def ask(self, question: str, confirm_normalized: bool = False) -> dict[str, Any]:
        """Answer a regulatory question using deterministic retrieval + optional local LLM synthesis."""
        interp = _interpret_question(question)
        subject = interp["subject_query"]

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

        # Step 1: Deterministic retrieval via RegulatorySearchEngine (NEVER bypasses strict FDC!)
        search_res = self.search_engine.search(
            query=subject,
            mode="auto",
            committee=interp["committee"],
            classification=interp["classification_filter"],
            sort="newest",
            confirm_normalized=confirm_normalized,
            limit=25,
        )

        # Handle confirmation required (duplicates / ambiguous query)
        if search_res.get("status") == "confirmation_required":
            return {
                "question": question,
                "answer": search_res["message"],
                "interpretation": interp,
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

        # No-result behavior (Section 13)
        if not records:
            no_res_answer = (
                f"{NO_RESULT_PRIMARY_NOTICE}\n\n"
                f"{NO_RESULT_LEGAL_DISCLAIMER}\n\n"
                "Final approval, rejection, or prohibition status cannot be established from the currently indexed local CDSCO records. "
                "Use the **Search Google** or **Search CDSCO Website** buttons below to check external official sources."
            )
            return {
                "question": question,
                "answer": no_res_answer,
                "interpretation": interp,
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
            for r in records[:10]
        ]

        # Build deterministic grounded summary (always reliable, even when Ollama is offline)
        deterministic_answer = self._format_deterministic_answer(interp, records[:8], status_info)

        # Optionally enhance with local Ollama if running and model is installed
        ollama = self._get_ollama_client()
        health = ollama.health()
        llm_used = False
        final_answer = deterministic_answer

        if health["available"] and health["model_installed"]:
            context_blocks = []
            for idx, r in enumerate(records[:5], start=1):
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
                    f"Recommendation: {r.get('exact_recommendation', '')[:550]}"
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
            "regulatory_status": status_info,
            "citations": citations,
            "records_found": len(records),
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
