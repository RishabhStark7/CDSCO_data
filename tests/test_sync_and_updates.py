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


def test_one_time_backfill_then_incremental_only_no_redownload(
    temp_db: DatabaseManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify Phase 1 downloads all docs once, flips to incremental mode, and Phase 2 downloads ONLY new releases."""
    from backend.config import SAMPLE_PDFS_DIR
    from scraper.discovery import DiscoveredDocument, DiscoveryResult
    from scraper.downloader import DownloadResult

    sample1 = SAMPLE_PDFS_DIR / "Recommendations Haematology 17.11.2026.pdf"
    sample2 = SAMPLE_PDFS_DIR / "Recommendation of Technical Committee meeting 30.06.2026 (1) (1).pdf"

    url1 = "https://cdsco.gov.in/mock/doc1.pdf"
    url2 = "https://cdsco.gov.in/mock/doc2.pdf"
    downloaded_urls: list[str] = []

    def fake_download(self, url, committee_code="CDSCO", title_hint="", force=False):
        downloaded_urls.append(url)
        src = sample1 if url == url1 else sample2
        return DownloadResult(success=True, local_path=src, file_sha256="sha_" + url[-8:], file_size_bytes=src.stat().st_size)

    # First run: CDSCO has 1 document (url1)
    call_num = {"n": 0}

    def fake_discover_all(self, committee_codes=None, max_pages_per_committee=20):
        call_num["n"] += 1
        comm = DiscoveredCommittee(code="SEC", name="Subject Expert Committee (SEC)", url="https://cdsco.gov.in/sec")
        docs = [
            DiscoveredDocument(
                title="SEC Haematology 17.11.2026",
                committee_code="SEC",
                committee_name="Subject Expert Committee (SEC)",
                subdivision_name="SEC Oncology and Hematology",
                meeting_date="2026-11-17",
                publication_date="2026-11-20",
                meeting_number="11th/26",
                source_url=url1,
                source_page_url="https://cdsco.gov.in/sec",
                year=2026,
            )
        ]
        if call_num["n"] >= 2:
            # Second run: a brand-new document (url2) was published on CDSCO!
            docs.append(
                DiscoveredDocument(
                    title="56th Technical Committee 30.06.2026",
                    committee_code="TC",
                    committee_name="Technical Committee",
                    subdivision_name=None,
                    meeting_date="2026-06-30",
                    publication_date="2026-08-13",
                    meeting_number="56th",
                    source_url=url2,
                    source_page_url="https://cdsco.gov.in/tc",
                    year=2026,
                )
            )
        return DiscoveryResult(run_uid=f"TEST-{call_num['n']}", committees=[comm], documents=docs)

    monkeypatch.setattr("backend.updates.worker.check_internet_connectivity", lambda timeout=3.0: True)
    monkeypatch.setattr("backend.updates.worker.CDSCODiscoveryClient.discover_all", fake_discover_all)
    monkeypatch.setattr(
        "backend.updates.worker.CDSCODiscoveryClient.discover_banned_and_restricted_documents",
        lambda self: {"banned_documents": [], "restriction_documents": [], "adr_entries": [], "inaccessible_urls": []},
    )
    monkeypatch.setattr("backend.updates.worker.PDFDownloader.download", fake_download)

    worker = UpdateWorker(temp_db)
    # Phase 1: One-time full historical download
    st1 = worker.run_sync_and_scrape_blocking(run_sync=False, run_scrape=True)
    assert st1["status"] == "completed"
    assert st1["initial_backfill_completed"] is True
    assert downloaded_urls == [url1]

    # Phase 2: Subsequent launch -> incremental mode downloads ONLY url2, NEVER re-downloads url1!
    st2 = worker.run_sync_and_scrape_blocking(run_sync=False, run_scrape=True)
    assert st2["status"] == "completed"
    assert st2["phase"] == "incremental_refresh"
    assert st2["scrape_result"]["skipped_already_extracted"] == 1
    assert st2["scrape_result"]["newly_published_found"] == 1
    assert downloaded_urls == [url1, url2]  # url1 was NOT re-downloaded!

    # Phase 3: Third launch with no new docs -> ZERO downloads!
    st3 = worker.run_sync_and_scrape_blocking(run_sync=False, run_scrape=True)
    assert st3["scrape_result"]["documents_processed_this_run"] == 0
    assert downloaded_urls == [url1, url2]

