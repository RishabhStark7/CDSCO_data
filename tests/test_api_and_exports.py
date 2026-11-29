"""End-to-end FastAPI endpoint tests, timeline, autocomplete, manual corrections, and Excel/CSV exports."""

from __future__ import annotations

import io

import openpyxl
import pandas as pd
from fastapi.testclient import TestClient


def test_health_overview_charts_and_dashboard_html(api_client: TestClient):
    r_root = api_client.get("/")
    assert r_root.status_code == 200
    assert "CDSCO Regulatory Intelligence Engine" in r_root.text

    r_health = api_client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    ov = api_client.get("/api/overview").json()
    assert ov["kpis"]["total_documents"] == 3
    assert ov["kpis"]["total_decisions"] == 30
    assert ov["kpis"]["latest_meeting_date"] == "2026-11-17"

    charts = api_client.get("/api/charts").json()
    assert len(charts["committee_wise"]) == 3
    assert len(charts["decision_classifications"]) >= 4


def test_search_autocomplete_timeline_and_committees_endpoints(api_client: TestClient):
    # Autocomplete returns real DB drugs & manufacturers
    ac_drug = api_client.get("/api/autocomplete", params={"q": "Denec"}).json()
    assert any(s["label"] == "Denecimig" for s in ac_drug["suggestions"])

    ac_mfr = api_client.get("/api/autocomplete", params={"q": "Pfiz", "category": "manufacturer"}).json()
    assert any("Pfizer" in s["label"] for s in ac_mfr["suggestions"])

    # Committee & subdivision filters
    r_sec = api_client.get("/api/search", params={"committee": "SEC", "subdivision": "Hematology"}).json()
    assert r_sec["total"] == 3

    # Timeline separates current decisions from historical references
    tl = api_client.get("/api/timeline", params={"q": "LOMACART", "sort": "newest"}).json()
    assert tl["current_decision_count"] == 1
    assert tl["historical_reference_count"] == 2
    event_types = {e["event_type"] for e in tl["events"]}
    assert event_types == {"current_decision", "historical_reference"}

    # Committees explorer endpoint
    comms = api_client.get("/api/committees").json()
    codes = {c["code"] for c in comms["committees"]}
    assert {"SEC", "DTAB", "DCC", "TC", "APEX", "IND", "NDAC"}.issubset(codes)


def test_excel_and_csv_exports_preserve_exact_recommendations_and_pdf_urls(api_client: TestClient):
    r_xlsx = api_client.get("/api/export/xlsx", params={"committee": "SEC"})
    assert r_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
    assert "CDSCO Decisions" in wb.sheetnames
    assert "Export Metadata" in wb.sheetnames
    ws = wb["CDSCO Decisions"]
    headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    assert "Exact Committee Recommendation" in headers
    assert "Original CDSCO PDF URL" in headers
    assert ws.max_row == 4  # 1 header + 3 SEC decisions
    url_col = headers.index("Original CDSCO PDF URL") + 1
    assert "cdsco.gov.in" in (ws.cell(2, url_col).value or "")

    r_csv = api_client.get("/api/export/csv", params={"q": "Lindane"})
    assert r_csv.status_code == 200
    df = pd.read_csv(io.BytesIO(r_csv.content))
    assert len(df) == 1
    assert df.loc[0, "Drug / Product"] == "Lindane"
    assert df.loc[0, "Decision Classification"] == "Prohibition Recommended"
    assert "cdsco.gov.in" in str(df.loc[0, "Original CDSCO PDF URL"])


def test_settings_and_manual_correction_api(api_client: TestClient):
    s = api_client.get("/api/settings").json()
    assert "preferences" in s and "diagnostics" in s

    s_upd = api_client.put(
        "/api/settings", json={"preferences": {"ollama_model": "mistral:7b"}}
    ).json()
    assert s_upd["preferences"]["ollama_model"] == "mistral:7b"

    # Find Denecimig decision and apply manual correction via API
    search = api_client.get("/api/search", params={"q": "Denecimig"}).json()
    dec_id = search["results"][0]["id"]
    corr = api_client.patch(
        f"/api/decisions/{dec_id}/correct",
        json={"updates": {"route": "Subcutaneous"}, "reason": "Confirmed in protocol"},
    )
    assert corr.status_code == 200
    detail = api_client.get(f"/api/decisions/{dec_id}").json()
    assert detail["route"] == "Subcutaneous"
    assert len(detail["correction_history"]) == 1
