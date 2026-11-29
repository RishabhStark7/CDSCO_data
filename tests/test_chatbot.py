"""Tests for grounded AI chatbot, regulatory status safeguards, strict FDC exclusion, and Ollama-offline resilience."""

from __future__ import annotations

from backend.chatbot.rag import RegulatoryChatbot
from backend.database.db import DatabaseManager


def test_chatbot_grounded_approval_and_prohibition_safeguards(sample_db: DatabaseManager):
    bot = RegulatoryChatbot(sample_db)

    # Approval check for Denecimig (SEC recommended clinical trial — NOT final verified approval!)
    r_den = bot.ask("Is Denecimig approved?")
    assert r_den["records_found"] >= 1
    assert r_den["regulatory_status"]["is_final_verified"] is False
    assert r_den["regulatory_status"]["status_category"] == "Committee approval recommended"
    assert len(r_den["citations"]) >= 1
    assert "cdsco.gov.in" in (r_den["citations"][0]["original_pdf_url"] or "")

    # Prohibition list query -> finds Lindane and clearly separates committee recommendation from legal ban
    r_proh = bot.ask("Which drugs were recommended for prohibition?")
    assert r_proh["records_found"] >= 1
    assert any((c["drug_name"] or "").lower() == "lindane" for c in r_proh["citations"])
    assert r_proh["regulatory_status"]["status_category"] == "Prohibition recommended"
    assert r_proh["regulatory_status"]["is_final_verified"] is False

    # DTAB discussions involving Nicotine
    r_nic = bot.ask("Show DTAB discussions involving nicotine.")
    assert r_nic["records_found"] >= 1
    assert any((c["drug_name"] or "").lower() == "nicotine" for c in r_nic["citations"])


def test_chatbot_strict_fdc_no_result_and_external_search_fallback(sample_db: DatabaseManager):
    bot = RegulatoryChatbot(sample_db)
    res = bot.ask("Is tadalafil + paracetamol approved?")

    assert res["records_found"] == 0
    assert res["citations"] == []
    assert res["regulatory_status"]["status_category"] == "Final status unknown"
    assert "No matching CDSCO records" in res["answer"]
    assert "Absence of records does not establish" in res["answer"]
    # External search links preserve BOTH requested ingredients
    ext = res["external_search"]
    assert "Tadalafil" in ext["cdsco_search"]["query"]
    assert "Paracetamol" in ext["cdsco_search"]["query"]
    assert ext["google_search"]["url"].startswith("https://www.google.com/search?q=")
    assert "site%3Acdsco.gov.in" in ext["cdsco_search"]["url"]


def test_chatbot_manufacturer_query(sample_db: DatabaseManager):
    bot = RegulatoryChatbot(sample_db)
    res = bot.ask("Which manufacturers submitted proposals involving Marstacimab?")
    assert res["records_found"] == 1
    assert "Pfizer" in res["answer"]
