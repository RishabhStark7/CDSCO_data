"""Background update coordinator: connectivity check, GitHub sync, CDSCO discovery, PDF extraction, and recovery."""

from __future__ import annotations

import logging
import socket
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import SAMPLE_PDFS_DIR
from backend.database.db import DatabaseManager
from backend.database.repository import RegulatoryRepository
from backend.sync.manager import SyncManager
from scraper.discovery import CDSCODiscoveryClient
from scraper.downloader import PDFDownloader, validate_official_cdsco_url
from scraper.extraction import extract_decisions_from_pdf

logger = logging.getLogger(__name__)

# Official verified source URLs & metadata for the three supplied CDSCO sample PDFs
SAMPLE_PDF_HINTS: dict[str, dict[str, Any]] = {
    "Recommendations Haematology 17.11.2026.pdf": {
        "committee_code": "SEC",
        "committee_name": "Subject Expert Committee (SEC)",
        "subdivision_name": "SEC Oncology and Hematology",
        "meeting_date": "2026-11-17",
        "publication_date": "2026-11-20",
        "meeting_number": "11th/26",
        "source_url": "https://cdsco.gov.in/opencms/opencms/system/modules/CDSCO.WEB/elements/common_download.jsp?num_id_pk=MzE3Ng==",
        "source_page_url": "https://cdsco.gov.in/opencms/opencms/en/Committees/SEC/",
    },
    "Recommendation of Technical Committee meeting 30.06.2026 (1) (1).pdf": {
        "committee_code": "TC",
        "committee_name": "Technical Committee",
        "subdivision_name": None,
        "meeting_date": "2026-06-30",
        "publication_date": "2026-08-13",
        "meeting_number": "56th",
        "source_url": "https://cdsco.gov.in/opencms/opencms/system/modules/CDSCO.WEB/elements/common_download.jsp?num_id_pk=MzA3MA==",
        "source_page_url": "https://cdsco.gov.in/opencms/opencms/en/Committees/Technical-Committee/",
    },
    "Minutes of 94TH DTAB dated 27.08.2026.pdf": {
        "committee_code": "DTAB",
        "committee_name": "Drugs Technical Advisory Board (DTAB)",
        "subdivision_name": None,
        "meeting_date": "2026-08-27",
        "publication_date": "2026-09-16",
        "meeting_number": "94th",
        "source_url": "https://cdsco.gov.in/opencms/opencms/system/modules/CDSCO.WEB/elements/common_download.jsp?num_id_pk=MzEwMg==",
        "source_page_url": "https://cdsco.gov.in/opencms/opencms/en/Committees/DTAB/",
    },
}


def check_internet_connectivity(timeout: float = 3.0) -> bool:
    """Quick, low-overhead connectivity check without blocking startup."""
    for host, port in (("cdsco.gov.in", 443), ("api.github.com", 443), ("1.1.1.1", 443)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


class UpdateWorker:
    """Manages non-blocking startup updates, on-demand sync/scrape runs, and manual PDF ingestion."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.repo = RegulatoryRepository(db)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "status": "idle",  # idle, running, completed, offline, error
            "stage": "ready",
            "message": "Ready.",
            "is_online": None,
            "started_at": None,
            "completed_at": None,
            "last_successful_update": None,
            "sync_result": None,
            "scrape_result": None,
            "errors": [],
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _set_state(self, **kwargs: Any) -> None:
        with self._lock:
            self._state.update(kwargs)

    def stop(self) -> None:
        self._stop_event.set()

    def ingest_local_pdf(
        self,
        pdf_path: Path | str,
        hints: dict[str, Any] | None = None,
        data_layer: str = "local_extracted",
        verification_status: str = "Pending Review",
        enable_ocr: bool = True,
    ) -> dict[str, Any]:
        """Extract decisions from a local PDF and store them transactionally in SQLite."""
        path = Path(pdf_path)
        extracted = extract_decisions_from_pdf(path, hints=hints, enable_ocr=enable_ocr)
        doc_meta = extracted["document"]
        doc_meta["data_layer"] = data_layer
        doc_meta["verification_status"] = verification_status
        doc_meta["extracted_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        added = 0
        updated = 0
        with self.db.transaction() as conn:
            doc_id, doc_uid, _ = self.repo.upsert_document(conn, doc_meta)
            for dec in extracted["decisions"]:
                dec["data_layer"] = data_layer
                dec["verification_status"] = verification_status
                _, _, is_new = self.repo.upsert_decision(conn, doc_id, doc_uid, dec)
                if is_new:
                    added += 1
                else:
                    updated += 1
            self.repo.refresh_document_decision_count(conn, doc_id)
            linked = self.repo.link_historical_references(conn)

        return {
            "document_id": doc_id,
            "document_uid": doc_uid,
            "title": doc_meta["title"],
            "decisions_extracted": len(extracted["decisions"]),
            "decisions_added": added,
            "decisions_updated": updated,
            "historical_links_created": linked,
            "ocr_pages": extracted["ocr_pages"],
            "warnings": extracted["warnings"],
        }

    def ingest_sample_pdfs(self, samples_dir: Path | None = None) -> list[dict[str, Any]]:
        """Ingest the three official supplied CDSCO sample PDFs idempotently."""
        folder = samples_dir or SAMPLE_PDFS_DIR
        results: list[dict[str, Any]] = []
        if not folder.exists():
            return results
        for pdf_file in sorted(folder.glob("*.pdf")):
            hints = SAMPLE_PDF_HINTS.get(pdf_file.name, {})
            try:
                res = self.ingest_local_pdf(
                    pdf_file,
                    hints=hints,
                    data_layer="local_extracted",
                    verification_status="Pending Review",
                    enable_ocr=True,
                )
                results.append(res)
            except Exception as exc:
                logger.exception("Sample PDF ingestion failed for %s", pdf_file.name)
                self.repo.log_extraction_error(
                    error_stage="decision_extract",
                    error_message=str(exc),
                    source_url=hints.get("source_url"),
                    error_type=type(exc).__name__,
                )
                results.append({"title": pdf_file.name, "error": str(exc)})
        return results

    def ingest_official_pdf_url(self, url: str, committee_code: str = "SEC", title_hint: str = "") -> dict[str, Any]:
        """Validate, download, and ingest a user-submitted official CDSCO PDF URL (marked Pending Review)."""
        ok, msg = validate_official_cdsco_url(url)
        if not ok:
            raise ValueError(msg)
        downloader = PDFDownloader()
        dl = downloader.download(url, committee_code=committee_code, title_hint=title_hint or "user_submitted")
        if not dl.success or not dl.local_path:
            raise RuntimeError(dl.error or "Failed to download PDF from official URL.")
        return self.ingest_local_pdf(
            dl.local_path,
            hints={"source_url": url, "committee_code": committee_code, "title": title_hint or None},
            data_layer="pending_review",
            verification_status="Pending Review",
            enable_ocr=True,
        )

    def start_process_discovered(
        self,
        committee_codes: list[str] | None = None,
        limit: int = 50,
        year: str | None = None,
        subdivision: str | None = None,
        document_ids: list[int] | None = None,
    ) -> bool:
        """Start background download & extraction of already-discovered unextracted PDFs (fast, skips HTML re-crawl)."""
        with self._lock:
            if self._state["status"] == "running":
                return False
            self._state.update(
                {
                    "status": "running",
                    "stage": "processing",
                    "message": f"Starting batch extraction of up to {limit} discovered CDSCO PDFs...",
                    "started_at": datetime.now(timezone.utc).isoformat(),
                    "completed_at": None,
                    "errors": [],
                }
            )
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_process_discovered_worker,
            kwargs={
                "committee_codes": committee_codes,
                "limit": limit,
                "year": year,
                "subdivision": subdivision,
                "document_ids": document_ids,
            },
            daemon=True,
            name="cdsco-batch-extract-worker",
        )
        self._thread.start()
        return True

    def _run_process_discovered_worker(
        self,
        committee_codes: list[str] | None,
        limit: int,
        year: str | None = None,
        subdivision: str | None = None,
        document_ids: list[int] | None = None,
    ) -> None:
        errors: list[str] = []
        try:
            if not check_internet_connectivity():
                self._set_state(
                    status="offline",
                    stage="offline",
                    message="Offline mode active. Cannot download pending PDFs without internet connectivity.",
                    completed_at=datetime.now(timezone.utc).isoformat(),
                )
                return
            summary = self.process_discovered_documents(
                committee_codes=committee_codes,
                limit=limit,
                year=year,
                subdivision=subdivision,
                document_ids=document_ids,
            )
            now_iso = datetime.now(timezone.utc).isoformat()
            self._set_state(
                status="completed",
                stage="completed",
                message=(
                    f"Batch extraction finished: processed {summary['documents_processed']} PDF(s), "
                    f"extracted {summary['decisions_extracted']} decision(s), "
                    f"{summary['remaining_unextracted']} document(s) remaining."
                ),
                completed_at=now_iso,
                last_successful_update=now_iso,
                scrape_result=summary,
                errors=errors,
            )
        except Exception as exc:
            logger.exception("Batch extraction error")
            errors.append(str(exc))
            self._set_state(
                status="error",
                stage="error",
                message=f"Batch extraction failed: {exc}",
                completed_at=datetime.now(timezone.utc).isoformat(),
                errors=errors,
            )

    def process_discovered_documents(
        self,
        committee_codes: list[str] | None = None,
        limit: int = 50,
        request_delay: float | None = None,
        year: str | None = None,
        subdivision: str | None = None,
        document_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Download and extract already-discovered unextracted CDSCO documents from SQLite, newest first."""
        with self.db.read_connection() as conn:
            prefs = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM user_preferences").fetchall()
            }
            delay = request_delay if request_delay is not None else min(0.6, float(prefs.get("request_delay_seconds", "0.6")))

            where = ["d.processing_status IN ('discovered', 'failed')", "d.source_url IS NOT NULL"]
            params: list[Any] = []
            if document_ids:
                ph = ",".join("?" for _ in document_ids)
                where = [f"d.id IN ({ph})", "d.source_url IS NOT NULL"]
                params.extend(document_ids)
            else:
                if committee_codes:
                    upper_codes = [c.upper() for c in committee_codes]
                    ph = ",".join("?" for _ in upper_codes)
                    where.append(f"UPPER(c.code) IN ({ph})")
                    params.extend(upper_codes)
                if year:
                    where.append("d.meeting_date LIKE ?")
                    params.append(f"{year.strip()}%")
                if subdivision:
                    where.append("(LOWER(COALESCE(s.name,'')) LIKE '%' || LOWER(?) || '%' OR LOWER(d.title) LIKE '%' || LOWER(?) || '%')")
                    params.extend([subdivision.strip(), subdivision.strip()])

            candidates = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT d.id AS document_id, d.stable_uid AS document_uid, d.title,
                           c.code AS committee_code, c.name AS committee_name,
                           s.name AS subdivision_name, d.meeting_date, d.publication_date,
                           d.meeting_number, d.source_url, d.source_page_url
                    FROM documents d
                    LEFT JOIN committees c ON c.id = d.committee_id
                    LEFT JOIN committee_subdivisions s ON s.id = d.subdivision_id
                    WHERE {' AND '.join(where)}
                    ORDER BY CASE WHEN d.meeting_date IS NULL THEN 1 ELSE 0 END,
                             d.meeting_date DESC, d.id ASC
                    LIMIT ?
                    """,
                    [*params, max(1, limit)],
                ).fetchall()
            ]

        downloader = PDFDownloader(request_delay=delay)
        processed = 0
        extracted_decisions = 0
        failed = 0

        for idx, cand in enumerate(candidates, start=1):
            if self._stop_event.is_set():
                break
            self._set_state(
                stage="processing",
                message=f"Downloading & extracting {cand['committee_code']} PDF {idx}/{len(candidates)}: {cand['title'][:58]}...",
            )
            dl = downloader.download(
                cand["source_url"],
                committee_code=cand["committee_code"] or "CDSCO",
                title_hint=cand["title"] or "cdsco_doc",
            )
            if not dl.success or not dl.local_path:
                failed += 1
                with self.db.transaction() as conn:
                    conn.execute(
                        "UPDATE documents SET processing_status = 'failed', error_message = ?, updated_at = datetime('now') WHERE id = ?",
                        (dl.error or "Download failed", cand["document_id"]),
                    )
                self.repo.log_extraction_error(
                    error_stage="download",
                    error_message=dl.error or "Download failed",
                    document_id=cand["document_id"],
                    source_url=cand["source_url"],
                )
                continue

            processed += 1
            try:
                res = self.ingest_local_pdf(
                    dl.local_path,
                    hints=cand,
                    data_layer="local_extracted",
                    verification_status="Pending Review",
                    enable_ocr=True,
                )
                extracted_decisions += res["decisions_extracted"]
            except Exception as exc:
                failed += 1
                with self.db.transaction() as conn:
                    conn.execute(
                        "UPDATE documents SET processing_status = 'failed', error_message = ?, updated_at = datetime('now') WHERE id = ?",
                        (str(exc), cand["document_id"]),
                    )
                self.repo.log_extraction_error(
                    error_stage="decision_extract",
                    error_message=str(exc),
                    document_id=cand["document_id"],
                    source_url=cand["source_url"],
                    error_type=type(exc).__name__,
                )

        with self.db.transaction() as conn:
            self.repo.link_historical_references(conn)
            rem_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM documents WHERE processing_status IN ('discovered', 'failed')"
            ).fetchone()["c"]
        self.db.rebuild_fts_indexes()

        return {
            "documents_attempted": len(candidates),
            "documents_processed": processed,
            "decisions_extracted": extracted_decisions,
            "failed_documents": failed,
            "remaining_unextracted": int(rem_cnt),
        }

    def start_background_update(
        self,
        run_sync: bool = True,
        run_scrape: bool = True,
        committee_codes: list[str] | None = None,
        max_new_docs: int | None = None,
    ) -> bool:
        """Launch a non-blocking update cycle if one is not already running."""
        with self._lock:
            if self._state["status"] == "running":
                return False
            self._state.update(
                {
                    "status": "running",
                    "stage": "initializing",
                    "message": "Starting background regulatory update check...",
                    "started_at": datetime.now(timezone.utc).isoformat(),
                    "completed_at": None,
                    "errors": [],
                }
            )
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_update_cycle,
            kwargs={
                "run_sync": run_sync,
                "run_scrape": run_scrape,
                "committee_codes": committee_codes,
                "max_new_docs": max_new_docs,
            },
            daemon=True,
            name="cdsco-update-worker",
        )
        self._thread.start()
        return True

    def run_sync_and_scrape_blocking(
        self,
        run_sync: bool = True,
        run_scrape: bool = True,
        committee_codes: list[str] | None = None,
        max_new_docs: int | None = None,
    ) -> dict[str, Any]:
        """Synchronous update execution (used by update.bat CLI)."""
        self._set_state(
            status="running",
            stage="initializing",
            message="Starting regulatory update...",
            started_at=datetime.now(timezone.utc).isoformat(),
            completed_at=None,
            errors=[],
        )
        self._run_update_cycle(
            run_sync=run_sync,
            run_scrape=run_scrape,
            committee_codes=committee_codes,
            max_new_docs=max_new_docs,
        )
        return self.get_status()

    def _run_update_cycle(
        self,
        run_sync: bool,
        run_scrape: bool,
        committee_codes: list[str] | None,
        max_new_docs: int | None,
    ) -> None:
        errors: list[str] = []
        sync_result: dict[str, Any] | None = None
        scrape_result: dict[str, Any] | None = None

        try:
            # Step 1: Check internet connectivity
            self._set_state(stage="connectivity", message="Checking internet connectivity...")
            online = check_internet_connectivity()
            self._set_state(is_online=online)
            if not online:
                self._set_state(
                    status="offline",
                    stage="offline",
                    message="Offline mode active. Operating with local SQLite records; updates will retry when connectivity returns.",
                    completed_at=datetime.now(timezone.utc).isoformat(),
                )
                return

            # Read preferences
            with self.db.read_connection() as conn:
                prefs = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM user_preferences").fetchall()
                }
            delay = float(prefs.get("request_delay_seconds", "1.0"))
            max_docs = max_new_docs if max_new_docs is not None else int(prefs.get("scrape_max_new_docs_per_run", "15"))

            # Step 2: Synchronize shared verified dataset from GitHub Releases
            if run_sync and not self._stop_event.is_set():
                self._set_state(stage="sync", message="Checking GitHub Releases for verified shared dataset updates...")
                try:
                    sync_mgr = SyncManager(self.db)
                    sync_result = sync_mgr.sync_from_github()
                except Exception as exc:
                    logger.warning("Shared dataset sync error: %s", exc)
                    errors.append(f"Sync warning: {exc}")

            # Step 3: Check CDSCO website for new/revised documents
            if run_scrape and not self._stop_event.is_set():
                self._set_state(stage="discovery", message="Checking CDSCO committees for newly published documents...")
                try:
                    scrape_result = self._run_cdsco_discovery_and_ingest(
                        committee_codes=committee_codes,
                        max_new_docs=max_docs,
                        request_delay=delay,
                    )
                except Exception as exc:
                    logger.warning("CDSCO scrape error: %s", exc)
                    errors.append(f"CDSCO scrape warning: {exc}")

            # Step 4: Refresh FTS indexes & link historical references
            if not self._stop_event.is_set():
                self._set_state(stage="indexing", message="Refreshing search indexes and historical reference links...")
                with self.db.transaction() as conn:
                    self.repo.link_historical_references(conn)
                self.db.rebuild_fts_indexes()

            now_iso = datetime.now(timezone.utc).isoformat()
            self._set_state(
                status="completed",
                stage="completed",
                message="Background update check finished successfully.",
                completed_at=now_iso,
                last_successful_update=now_iso,
                sync_result=sync_result,
                scrape_result=scrape_result,
                errors=errors,
            )
        except Exception as exc:
            logger.exception("Update worker fatal error")
            errors.append(str(exc))
            self._set_state(
                status="error",
                stage="error",
                message=f"Update encountered an error: {exc}",
                completed_at=datetime.now(timezone.utc).isoformat(),
                errors=errors,
            )

    def _run_cdsco_discovery_and_ingest(
        self,
        committee_codes: list[str] | None,
        max_new_docs: int,
        request_delay: float,
    ) -> dict[str, Any]:
        client = CDSCODiscoveryClient(request_delay=request_delay)
        discovery = client.discover_all(committee_codes=committee_codes)

        # Register committees, subdivisions, and discovered document metadata in SQLite
        new_candidates: list[dict[str, Any]] = []
        with self.db.transaction() as conn:
            for comm in discovery.committees:
                cid = self.repo.get_or_create_committee(
                    conn,
                    code=comm.code,
                    name=comm.name,
                    url=comm.url,
                    discovered_dynamically=comm.discovered_dynamically,
                )
                for sub in discovery.subdivisions.get(comm.code, []):
                    self.repo.get_or_create_subdivision(
                        conn, cid, sub, discovered_dynamically=True
                    )

            for doc in discovery.documents:
                existing = conn.execute(
                    "SELECT id, processing_status FROM documents WHERE source_url = ?",
                    (doc.source_url,),
                ).fetchone()
                doc_dict = {
                    "title": doc.title,
                    "committee_code": doc.committee_code,
                    "committee_name": doc.committee_name,
                    "subdivision_name": doc.subdivision_name,
                    "meeting_date": doc.meeting_date,
                    "publication_date": doc.publication_date,
                    "meeting_number": doc.meeting_number,
                    "source_url": doc.source_url,
                    "source_page_url": doc.source_page_url,
                    "processing_status": existing["processing_status"] if existing else "discovered",
                }
                doc_id, doc_uid, _ = self.repo.upsert_document(conn, doc_dict)
                if not existing or existing["processing_status"] in ("discovered", "failed"):
                    new_candidates.append({**doc_dict, "document_id": doc_id, "document_uid": doc_uid})

            # Track historical coverage by committee & year
            for comm_code, year_map in discovery.coverage_by_committee_year.items():
                for ystr, cnt in year_map.items():
                    yr = int(ystr) if ystr.isdigit() else None
                    conn.execute(
                        """
                        INSERT INTO scrape_history (
                            run_uid, committee_code, year_covered, status,
                            documents_discovered, completed_at
                        ) VALUES (?, ?, ?, 'completed', ?, datetime('now'))
                        """,
                        (discovery.run_uid, comm_code, yr, cnt),
                    )
            for inacc in discovery.inaccessible_urls:
                conn.execute(
                    """
                    INSERT INTO scrape_history (
                        run_uid, committee_code, target_url, status, error_message, completed_at
                    ) VALUES (?, ?, ?, 'inaccessible', ?, datetime('now'))
                    """,
                    (discovery.run_uid, inacc.get("committee"), inacc.get("url"), inacc.get("error")),
                )

        # Download & extract up to max_new_docs newest unextracted documents cleanly with checkpoints
        new_candidates.sort(key=lambda d: d.get("meeting_date") or "", reverse=True)
        to_process = new_candidates[: max(0, max_new_docs)]
        downloader = PDFDownloader(request_delay=request_delay)

        downloaded_cnt = 0
        extracted_decisions_cnt = 0
        failed_cnt = 0

        for idx, cand in enumerate(to_process, start=1):
            if self._stop_event.is_set():
                break
            self._set_state(
                stage="processing",
                message=f"Downloading & extracting CDSCO PDF {idx}/{len(to_process)}: {cand['title'][:60]}...",
            )
            dl = downloader.download(
                cand["source_url"],
                committee_code=cand["committee_code"],
                title_hint=cand["title"],
            )
            if not dl.success or not dl.local_path:
                failed_cnt += 1
                self.repo.log_extraction_error(
                    error_stage="download",
                    error_message=dl.error or "Download failed",
                    document_id=cand["document_id"],
                    source_url=cand["source_url"],
                )
                continue

            downloaded_cnt += 1
            try:
                res = self.ingest_local_pdf(
                    dl.local_path,
                    hints=cand,
                    data_layer="local_extracted",
                    verification_status="Pending Review",
                    enable_ocr=True,
                )
                extracted_decisions_cnt += res["decisions_extracted"]
            except Exception as exc:
                failed_cnt += 1
                self.repo.log_extraction_error(
                    error_stage="decision_extract",
                    error_message=str(exc),
                    document_id=cand["document_id"],
                    source_url=cand["source_url"],
                    error_type=type(exc).__name__,
                )

        return {
            "run_uid": discovery.run_uid,
            "committees_checked": len(discovery.committees),
            "documents_discovered_total": len(discovery.documents),
            "new_documents_queued": len(new_candidates),
            "documents_processed_this_run": downloaded_cnt,
            "decisions_extracted_this_run": extracted_decisions_cnt,
            "failed_documents": failed_cnt,
            "inaccessible_urls": discovery.inaccessible_urls,
        }
