"""Tests for GitHub Releases dataset sync, publisher workflow, checksum validation, scraper HTML parser, and offline mode."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.database.db import DatabaseManager
from backend.sync.manager import SyncManager
from backend.sync.publisher import DatasetPublisher
from backend.updates.worker import UpdateWorker
from scraper.discovery import CDSCODiscoveryClient, DiscoveredCommittee
from scraper.downloader import extract_embedded_pdf_url, validate_official_cdsco_url


def test_publisher_and_sync_snapshot_and_incremental_updates(sample_db: DatabaseManager, tmp_path: Path):
    release_dir = tmp_path / "data-releases"
    pub = DatasetPublisher(sample_db)

    # 1. Build snapshot v1 from sample_db
    snap = pub.build_snapshot_release(output_dir=release_dir, version="v1", include_unverified=True)
    manifest_path = Path(snap["manifest_path"])
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["latest_version"] == "v1"
    assert manifest["snapshot"]["decision_count"] == 30

    # 2. Sync snapshot into a brand-new machine's local DB (with custom user preference preserved)
    client_db = DatabaseManager(tmp_path / "client_machine.db")
    client_db.initialize()
    with client_db.transaction() as conn:
        conn.execute("UPDATE user_preferences SET value = 'qwen2.5:7b' WHERE key = 'ollama_model'")

    sync_mgr = SyncManager(client_db)
    res = sync_mgr.sync_from_manifest(manifest, manifest_dir=release_dir)
    assert res["status"] == "updated"
    assert res["shared_dataset_version"] == "v1"

    with client_db.read_connection() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM decisions WHERE data_layer = 'shared_verified'").fetchone()["c"]
        pref = conn.execute("SELECT value FROM user_preferences WHERE key = 'ollama_model'").fetchone()["value"]
    assert cnt == 30
    assert pref == "qwen2.5:7b"  # User preferences untouched!

    # 3. Re-running sync reports up_to_date
    res2 = sync_mgr.sync_from_manifest(manifest, manifest_dir=release_dir)
    assert res2["status"] == "up_to_date"

    # 4. Build incremental update #1 and verify checksum mismatch is strictly rejected
    inc = pub.build_incremental_update(output_dir=release_dir, seq=1, version="v1.1", include_unverified=True)
    tampered_manifest = json.loads(Path(inc["manifest_path"]).read_text(encoding="utf-8"))
    tampered_manifest["updates"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="Checksum validation failed"):
        sync_mgr.sync_from_manifest(tampered_manifest, manifest_dir=release_dir)

    # Valid manifest succeeds
    valid_manifest = json.loads(Path(inc["manifest_path"]).read_text(encoding="utf-8"))
    res_inc = sync_mgr.sync_from_manifest(valid_manifest, manifest_dir=release_dir)
    assert res_inc["status"] == "updated"
    assert res_inc["last_incremental_seq"] == 1


def test_cdsco_html_discovery_parser_extracts_subdivisions_and_rows():
    sample_html = """
    <html><body>
      <select id="secCat">
        <option>SEC Category</option>
        <option>SEC Oncology and Hematology</option>
        <option>SEC Cardiology and Renal</option>
      </select>
      <table>
        <tr><th>S.no</th><th>Title</th><th>Release Date</th><th>SEC Category</th><th>Download Pdf</th><th>Pdf Size</th></tr>
        <tr>
          <td>1</td>
          <td>Recommendations of the SEC (Haematology) made in its 11th/26 meeting held on 17.11.2026</td>
          <td>20-Nov-2026</td>
          <td>SEC Oncology and Hematology</td>
          <td><a href="/opencms/opencms/system/modules/CDSCO.WEB/elements/common_download.jsp?num_id_pk=MzE3Ng==">PDF</a></td>
          <td>109 KB</td>
        </tr>
      </table>
      <a href="/opencms/opencms/en/Committees/SEC/?page=2">Next</a>
    </body></html>
    """
    client = CDSCODiscoveryClient()
    comm = DiscoveredCommittee(code="SEC", name="Subject Expert Committee (SEC)", url="https://cdsco.gov.in/opencms/opencms/en/Committees/SEC/")
    docs, subs, next_pages = client.parse_committee_html(sample_html, comm, comm.url)

    assert len(docs) == 1
    assert docs[0].meeting_date == "2026-11-17"
    assert docs[0].publication_date == "2026-11-20"
    assert docs[0].subdivision_name == "SEC Oncology and Hematology"
    assert "num_id_pk=MzE3Ng==" in docs[0].source_url
    assert "SEC Cardiology and Renal" in subs
    assert len(next_pages) == 1


def test_official_url_validation():
    ok1, _ = validate_official_cdsco_url("https://cdsco.gov.in/opencms/export/sites/CDSCO_WEB/Pdf-documents/test.pdf")
    ok2, _ = validate_official_cdsco_url("https://evil.example.com/fake_cdsco.pdf")
    assert ok1 is True
    assert ok2 is False


def test_cdsco_iframe_wrapper_pdf_url_resolution():
    wrapper_html = """
    <!-- /opencms/resources/UploadCDSCOWeb/2018/UploadCommitteeFiles/Recommendations Gastroenterology and Hepatology 12.11.2026.pdf-->
    <iframe src='/opencms/resources/UploadCDSCOWeb/2018/UploadCommitteeFiles/Recommendations Gastroenterology and Hepatology 12.11.2026.pdf' width='100%' height='100%' target='_blank'>
    """
    base = "https://cdsco.gov.in/opencms/opencms/system/modules/CDSCO.WEB/elements/common_download.jsp?num_id_pk=MzE3NQ=="
    resolved = extract_embedded_pdf_url(wrapper_html, base)
    assert resolved == (
        "https://cdsco.gov.in/opencms/resources/UploadCDSCOWeb/2018/UploadCommitteeFiles/"
        "Recommendations%20Gastroenterology%20and%20Hepatology%2012.11.2026.pdf"
    )


def test_offline_mode_graceful_handling(temp_db: DatabaseManager, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("backend.updates.worker.check_internet_connectivity", lambda timeout=3.0: False)
    worker = UpdateWorker(temp_db)
    status = worker.run_sync_and_scrape_blocking(run_sync=True, run_scrape=True)
    assert status["status"] == "offline"
    assert status["is_online"] is False
