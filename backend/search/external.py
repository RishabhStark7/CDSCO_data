"""External Google and CDSCO website search URL builder (no scraping, no API keys)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus

NO_RESULT_PRIMARY_NOTICE = "No matching CDSCO records were found in the currently indexed database."
NO_RESULT_LEGAL_DISCLAIMER = (
    "Absence of records does not establish that a drug or combination is approved, rejected, or prohibited."
)
EXTERNAL_EVIDENCE_DISCLAIMER = (
    "External search results are provided for discovery only and do not constitute verified regulatory evidence."
)


def build_external_search_links(
    original_query: str,
    identified_ingredients: list[str] | None = None,
) -> dict[str, Any]:
    """Generate browser-safe external search URLs preserving the full user query and all ingredients."""
    q = " ".join((original_query or "").strip().split())
    ingredients = [i.strip() for i in (identified_ingredients or []) if i and i.strip()]

    # Button 1: Search Google with exact original query
    google_query = q if q else "CDSCO regulatory recommendations"
    google_url = f"https://www.google.com/search?q={quote_plus(google_query)}"

    # Button 2: Search CDSCO Website preserving EVERY requested ingredient
    if len(ingredients) >= 2:
        quoted_terms = " ".join(f'"{ing}"' for ing in ingredients)
        cdsco_query = f"site:cdsco.gov.in {quoted_terms}"
        official_query = (
            f"(site:cdsco.gov.in OR site:mohfw.gov.in OR site:egazette.gov.in) {quoted_terms}"
        )
        normalized_google_query = f"{' + '.join(ingredients)} CDSCO India"
    elif len(ingredients) == 1:
        quoted_terms = f'"{ingredients[0]}"'
        cdsco_query = f"site:cdsco.gov.in {quoted_terms}"
        official_query = (
            f"(site:cdsco.gov.in OR site:mohfw.gov.in OR site:egazette.gov.in) {quoted_terms}"
        )
        normalized_google_query = f"{ingredients[0]} CDSCO India"
    else:
        cdsco_query = f"site:cdsco.gov.in {q}" if q else "site:cdsco.gov.in"
        official_query = (
            f"(site:cdsco.gov.in OR site:mohfw.gov.in OR site:egazette.gov.in) {q}"
            if q
            else "site:cdsco.gov.in"
        )
        normalized_google_query = google_query

    cdsco_url = f"https://www.google.com/search?q={quote_plus(cdsco_query)}"
    official_url = f"https://www.google.com/search?q={quote_plus(official_query)}"
    normalized_google_url = f"https://www.google.com/search?q={quote_plus(normalized_google_query)}"

    return {
        "original_query": q,
        "preserved_ingredients": ingredients,
        "google_search": {
            "label": "Search Google",
            "query": google_query,
            "url": google_url,
        },
        "cdsco_search": {
            "label": "Search CDSCO Website",
            "query": cdsco_query,
            "url": cdsco_url,
        },
        "official_documents_search": {
            "label": "Search Official Regulatory Documents",
            "query": official_query,
            "url": official_url,
        },
        "normalized_google_search": {
            "label": "Search Normalized Ingredients on Google",
            "query": normalized_google_query,
            "url": normalized_google_url,
        },
        "notices": {
            "no_result": NO_RESULT_PRIMARY_NOTICE,
            "disclaimer": NO_RESULT_LEGAL_DISCLAIMER,
            "external_warning": EXTERNAL_EVIDENCE_DISCLAIMER,
        },
    }
