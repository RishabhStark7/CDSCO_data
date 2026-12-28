"""Background update coordinator: one-time full local backfill (resumable, zero re-downloads)
followed by fast incremental-only refreshes on subsequent launches.
"""

from __future__ import annotations

import hashlib
import json
import logging
import socket
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import (
    DEFAULT_CDSCO_ADR_URL,
    DEFAULT_CDSCO_APPROVED_DRUGS_URL,
    DEFAULT_CDSCO_BANNED_DRUGS_URL,
    DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL,
    DEFAULT_CDSCO_SUGAM_DRUGS_URL,
    SAMPLE_PDFS_DIR,
    get_pdf_dir,
)
from backend.database.db import DatabaseManager
from backend.database.repository import RegulatoryRepository
from backend.drug_intelligence.canonicalizer import CanonicalIngredientResolver
from backend.drug_intelligence.v4_reconciler import deduplicate_decisions
from backend.sync.manager import SyncManager
from scraper.discovery import CDSCODiscoveryClient
from scraper.downloader import PDFDownloader, validate_official_cdsco_url
from scraper.extraction import (
    build_adr_safety_decision,
    build_sugam_approved_drug_decision,
    extract_decisions_from_pdf,
)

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
    """Manages two-phase local-first updates:
    Phase 1 (One-Time Historical Backfill): Downloads & extracts all accessible CDSCO PDFs locally
    in the background with checkpointing & resume (never re-downloads already-extracted PDFs).
    Phase 2 (Incremental Refresh): After backfill completes, startup checks download ONLY newly
    published documents added after what is already present in the local database.
    """

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.repo = RegulatoryRepository(db)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "status": "idle",  # idle, running, completed, paused, offline, error
            "phase": "idle",   # idle, initial_backfill, incremental_refresh
            "stage": "ready",
            "message": "Ready.",
            "is_online": None,
            "initial_backfill_completed": False,
            "total_discovered": 0,
            "total_extracted": 0,
            "total_failed": 0,
            "remaining_to_download": 0,
            "progress_percent": 0.0,
            "pdf_archive_dir": str(get_pdf_dir()),
            "started_at": None,
            "completed_at": None,
            "last_successful_update": None,
            "sync_result": None,
            "scrape_result": None,
            "errors": [],
        }
        self._refresh_archive_counters()

    def _get_pref(self, key: str, default: str) -> str:
        with self.db.read_connection() as conn:
            row = conn.execute("SELECT value FROM user_preferences WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def _set_pref(self, key: str, value: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences (key, value, updated_at)
                VALUES (?, ?, datetime('now'))
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now')
                """,
                (key, str(value)),
            )

    def _refresh_archive_counters(self) -> dict[str, Any]:
        with self.db.read_connection() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
            extracted = conn.execute(
                "SELECT COUNT(*) AS c FROM documents WHERE processing_status = 'extracted'"
            ).fetchone()["c"]
            failed = conn.execute(
                "SELECT COUNT(*) AS c FROM documents WHERE processing_status = 'failed'"
            ).fetchone()["c"]
            discovered_pending = conn.execute(
                "SELECT COUNT(*) AS c FROM documents WHERE processing_status = 'discovered'"
            ).fetchone()["c"]
            bf_row = conn.execute(
                "SELECT value FROM user_preferences WHERE key = 'initial_backfill_completed'"
            ).fetchone()
            bf_done = (bf_row["value"].lower() == "true") if bf_row else False

            # Separate counters for official CDSCO Approved New Drugs (Single Salts & FDCs)
            ad_row = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN d.processing_status = 'extracted' THEN 1 ELSE 0 END) AS extracted,
                       SUM(CASE WHEN d.processing_status = 'discovered' THEN 1 ELSE 0 END) AS pending,
                       SUM(CASE WHEN d.processing_status = 'failed' THEN 1 ELSE 0 END) AS failed
                FROM documents d
                JOIN committees c ON c.id = d.committee_id
                WHERE c.code = 'APPROVED_DRUGS'
                """
            ).fetchone()
            ad_dec = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN dec.is_fdc = 0 THEN 1 ELSE 0 END) AS single_salts,
                       SUM(CASE WHEN dec.is_fdc = 1 THEN 1 ELSE 0 END) AS fdcs
                FROM decisions dec
                JOIN committees c ON c.id = dec.committee_id
                WHERE c.code = 'APPROVED_DRUGS'
                """
            ).fetchone()

            # Separate counters for CDSCO Banned Drugs & Regulatory Restrictions / ADR Alerts
            rs_row = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN d.processing_status = 'extracted' THEN 1 ELSE 0 END) AS extracted,
                       SUM(CASE WHEN d.processing_status = 'discovered' THEN 1 ELSE 0 END) AS pending,
                       SUM(CASE WHEN d.processing_status = 'failed' THEN 1 ELSE 0 END) AS failed
                FROM documents d
                JOIN committees c ON c.id = d.committee_id
                WHERE c.code IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')
                """
            ).fetchone()
            rs_dec = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN dec.decision_classification = 'Banned / Prohibited (Sec. 26A)' THEN 1 ELSE 0 END) AS banned_sale,
                       SUM(CASE WHEN dec.decision_classification = 'Restricted / Regulated' THEN 1 ELSE 0 END) AS restricted_use,
                       SUM(CASE WHEN dec.decision_classification = 'Safety / ADR Label Update' THEN 1 ELSE 0 END) AS adr_safety
                FROM decisions dec
                JOIN committees c ON c.id = dec.committee_id
                WHERE c.code IN ('BANNED_DRUGS', 'REGULATORY_RESTRICTIONS')
                """
            ).fetchone()

        ad_total = int(ad_row["total"] or 0) if ad_row else 0
        ad_extracted = int(ad_row["extracted"] or 0) if ad_row else 0
        ad_pending = int(ad_row["pending"] or 0) if ad_row else 0
        ad_failed = int(ad_row["failed"] or 0) if ad_row else 0
        ad_pct = round((ad_extracted / ad_total) * 100.0, 1) if ad_total > 0 else 0.0

        rs_total = int(rs_row["total"] or 0) if rs_row else 0
        rs_extracted = int(rs_row["extracted"] or 0) if rs_row else 0
        rs_pending = int(rs_row["pending"] or 0) if rs_row else 0
        rs_failed = int(rs_row["failed"] or 0) if rs_row else 0
        rs_pct = round((rs_extracted / rs_total) * 100.0, 1) if rs_total > 0 else 0.0

        cm_total = max(0, int(total) - ad_total - rs_total)
        cm_extracted = max(0, int(extracted) - ad_extracted - rs_extracted)
        cm_pct = round((cm_extracted / cm_total) * 100.0, 1) if cm_total > 0 else 0.0

        pct = round((extracted / total) * 100.0, 1) if total > 0 else 0.0
        counts = {
            "initial_backfill_completed": bf_done,
            "total_discovered": int(total),
            "total_extracted": int(extracted),
            "total_failed": int(failed),
            "remaining_to_download": int(discovered_pending),
            "progress_percent": pct,
            "committee_minutes_archive": {
                "total_discovered": cm_total,
                "total_extracted": cm_extracted,
                "remaining": max(0, int(discovered_pending) - ad_pending - rs_pending),
                "progress_percent": cm_pct,
            },
            "approved_drugs_archive": {
                "total_discovered": ad_total,
                "total_extracted": ad_extracted,
                "remaining": ad_pending,
                "total_failed": ad_failed,
                "progress_percent": ad_pct,
                "total_records": int(ad_dec["total"] or 0) if ad_dec else 0,
                "single_salts": int(ad_dec["single_salts"] or 0) if ad_dec else 0,
                "fdcs": int(ad_dec["fdcs"] or 0) if ad_dec else 0,
                "source_url": DEFAULT_CDSCO_APPROVED_DRUGS_URL,
            },
            "restrictions_archive": {
                "total_discovered": rs_total,
                "total_extracted": rs_extracted,
                "remaining": rs_pending,
                "total_failed": rs_failed,
                "progress_percent": rs_pct,
                "total_records": int(rs_dec["total"] or 0) if rs_dec else 0,
                "banned_sale": int(rs_dec["banned_sale"] or 0) if rs_dec else 0,
                "restricted_use": int(rs_dec["restricted_use"] or 0) if rs_dec else 0,
                "adr_safety": int(rs_dec["adr_safety"] or 0) if rs_dec else 0,
                "source_url": DEFAULT_CDSCO_BANNED_DRUGS_URL,
            },
        }
        self._set_state(**counts)
        return counts

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            is_running = self._state.get("status") == "running"
            snap = dict(self._state)
        # Avoid hammering SQLite with 6 COUNT(*) queries on every 5s poll while background sync/write runs
        if not is_running or snap.get("total_discovered", 0) == 0:
            self._refresh_archive_counters()
            with self._lock:
                snap = dict(self._state)
        return snap

    def _set_state(self, **kwargs: Any) -> None:
        with self._lock:
            self._state.update(kwargs)

    def stop(self) -> None:
        self._stop_event.set()

    def pause(self) -> bool:
        """Gracefully pause an active download/backfill job after the current PDF completes."""
        with self._lock:
            if self._state["status"] != "running":
                return False
        self._stop_event.set()
        self._set_state(message="Pausing gracefully after current PDF completes (all progress is saved)...")
        return True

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
        # Mark document extracted cleanly (even if a minutes PDF had 0 extractable proposals, avoid endless re-downloading)
        doc_meta["processing_status"] = "extracted"

        added = 0
        updated = 0
        with self.db.transaction() as conn:
            doc_id, doc_uid, _ = self.repo.upsert_document(conn, doc_meta)
            for dec in extracted["decisions"]:
                dec["data_layer"] = data_layer
                if not dec.get("verification_status"):
                    dec["verification_status"] = verification_status
                _, _, is_new = self.repo.upsert_decision(conn, doc_id, doc_uid, dec)
                if is_new:
                    added += 1
                else:
                    updated += 1
            self.repo.refresh_document_decision_count(conn, doc_id)

        return {
            "document_id": doc_id,
            "document_uid": doc_uid,
            "title": doc_meta["title"],
            "decisions_extracted": len(extracted["decisions"]),
            "decisions_added": added,
            "decisions_updated": updated,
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
        with self.db.transaction() as conn:
            self.repo.link_historical_references(conn)
        self._refresh_archive_counters()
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
        res = self.ingest_local_pdf(
            dl.local_path,
            hints={"source_url": url, "committee_code": committee_code, "title": title_hint or None},
            data_layer="pending_review",
            verification_status="Pending Review",
            enable_ocr=True,
        )
        self._refresh_archive_counters()
        return res

    def _download_and_extract_single(
        self,
        cand: dict[str, Any],
        downloader: PDFDownloader,
    ) -> tuple[bool, int, str | None]:
        """Worker task: download a single PDF locally (reusing existing disk copy if already present) and extract decisions."""
        if self._stop_event.is_set():
            return False, 0, "paused"

        dl = downloader.download(
            cand["source_url"],
            committee_code=cand["committee_code"] or "CDSCO",
            title_hint=cand["title"] or "cdsco_doc",
        )
        if not dl.success or not dl.local_path:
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
            return False, 0, dl.error or "Download failed"

        try:
            res = self.ingest_local_pdf(
                dl.local_path,
                hints=cand,
                data_layer="local_extracted",
                verification_status="Pending Review",
                enable_ocr=True,
            )
            return True, int(res["decisions_extracted"]), None
        except Exception as exc:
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
            return False, 0, str(exc)

    def process_discovered_documents(
        self,
        committee_codes: list[str] | None = None,
        limit: int = 0,
        request_delay: float | None = None,
        year: str | None = None,
        subdivision: str | None = None,
        document_ids: list[int] | None = None,
        include_failed: bool = False,
        concurrency: int | None = None,
        phase_label: str = "One-time historical download",
    ) -> dict[str, Any]:
        """Download and extract unextracted CDSCO documents from SQLite cleanly in parallel with checkpoints.

        - Never re-downloads documents already marked `processing_status = 'extracted'`.
        - `limit <= 0` processes ALL matching remaining documents.
        - Rebuilds FTS5 periodically so newly extracted records are searchable live while running.
        """
        with self.db.read_connection() as conn:
            prefs = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM user_preferences").fetchall()
            }
            delay = request_delay if request_delay is not None else float(prefs.get("request_delay_seconds", "0.5"))
            workers = concurrency if concurrency is not None else max(1, min(8, int(prefs.get("download_concurrency", "4"))))

            statuses = "('discovered', 'failed')" if include_failed else "('discovered')"
            where = [f"d.processing_status IN {statuses}", "d.source_url IS NOT NULL"]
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
                    where.append(
                        "(LOWER(COALESCE(s.name,'')) LIKE '%' || LOWER(?) || '%' OR LOWER(d.title) LIKE '%' || LOWER(?) || '%')"
                    )
                    params.extend([subdivision.strip(), subdivision.strip()])

            limit_sql = "LIMIT ?" if limit and limit > 0 else ""
            if limit and limit > 0:
                params.append(limit)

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
                    {limit_sql}
                    """,
                    params,
                ).fetchall()
            ]

        if not candidates:
            counts = self._refresh_archive_counters()
            return {
                "documents_attempted": 0,
                "documents_processed": 0,
                "decisions_extracted": 0,
                "failed_documents": 0,
                "remaining_unextracted": counts["remaining_to_download"],
                "paused": False,
            }

        downloader = PDFDownloader(request_delay=delay)
        processed = 0
        extracted_decisions = 0
        failed = 0
        completed_so_far = 0
        total_batch = len(candidates)

        # Polite bounded parallel pool so full 2,265-PDF one-time backfill finishes ~4x faster
        pool_size = 1 if total_batch <= 2 else workers
        with ThreadPoolExecutor(max_workers=pool_size) as pool:
            pending_futures = {}
            cand_iter = iter(candidates)

            def submit_next() -> bool:
                if self._stop_event.is_set():
                    return False
                try:
                    c = next(cand_iter)
                except StopIteration:
                    return False
                fut = pool.submit(self._download_and_extract_single, c, downloader)
                pending_futures[fut] = c
                return True

            for _ in range(pool_size):
                if not submit_next():
                    break

            while pending_futures:
                done_batch = []
                for fut in as_completed(list(pending_futures.keys())):
                    done_batch.append(fut)
                    break  # Process one completion at a time to keep queue fed smoothly & check stop_event

                for fut in done_batch:
                    cand = pending_futures.pop(fut)
                    try:
                        ok, dec_cnt, err = fut.result()
                    except Exception as exc:
                        ok, dec_cnt, err = False, 0, str(exc)

                    completed_so_far += 1
                    if ok:
                        processed += 1
                        extracted_decisions += dec_cnt
                    elif err != "paused":
                        failed += 1

                    counts = self._refresh_archive_counters()
                    self._set_state(
                        stage="processing",
                        message=(
                            f"{phase_label}: {counts['total_extracted']}/{counts['total_discovered']} PDFs "
                            f"({counts['progress_percent']}%) — latest: {cand['committee_code']} {cand['title'][:52]}..."
                        ),
                    )

                    # Periodically link references every 30 docs so live search stays fresh during long backfill
                    if processed > 0 and processed % 30 == 0:
                        with self.db.transaction() as conn:
                            self.repo.link_historical_references(conn)

                    if not self._stop_event.is_set():
                        submit_next()

        with self.db.transaction() as conn:
            self.repo.link_historical_references(conn)
            deduplicate_decisions(conn, refresh_drugs=True)
        self.db.rebuild_fts_indexes()
        counts = self._refresh_archive_counters()

        # Mark one-time backfill completed automatically once ALL discovered PDFs across all committees are processed!
        if (
            not self._stop_event.is_set()
            and not committee_codes
            and not year
            and not subdivision
            and not document_ids
            and counts["total_discovered"] > 0
            and counts["remaining_to_download"] == 0
        ):
            self._set_pref("initial_backfill_completed", "true")
            self._refresh_archive_counters()

        return {
            "documents_attempted": completed_so_far,
            "documents_processed": processed,
            "decisions_extracted": extracted_decisions,
            "failed_documents": failed,
            "remaining_unextracted": counts["remaining_to_download"],
            "paused": self._stop_event.is_set(),
        }

    def start_process_discovered(
        self,
        committee_codes: list[str] | None = None,
        limit: int = 0,
        year: str | None = None,
        subdivision: str | None = None,
        document_ids: list[int] | None = None,
        include_failed: bool = False,
    ) -> bool:
        """Start background download & extraction of already-discovered unextracted PDFs."""
        with self._lock:
            if self._state["status"] == "running":
                return False
            self._state.update(
                {
                    "status": "running",
                    "phase": "initial_backfill",
                    "stage": "processing",
                    "message": "Starting background local download & extraction of pending CDSCO PDFs...",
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
                "include_failed": include_failed,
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
        include_failed: bool = False,
    ) -> None:
        errors: list[str] = []
        try:
            if not check_internet_connectivity():
                self._set_state(
                    status="offline",
                    phase="offline",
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
                include_failed=include_failed,
                phase_label="One-time historical download",
            )
            now_iso = datetime.now(timezone.utc).isoformat()
            paused = summary.get("paused", False)
            self._set_state(
                status="paused" if paused else "completed",
                stage="paused" if paused else "completed",
                message=(
                    f"Download paused cleanly ({summary['documents_processed']} PDFs saved locally; {summary['remaining_unextracted']} remaining — resume anytime)."
                    if paused
                    else (
                        f"Extraction complete: {summary['documents_processed']} PDF(s) saved locally, "
                        f"{summary['decisions_extracted']} decision(s) indexed, "
                        f"{summary['remaining_unextracted']} remaining."
                    )
                ),
                completed_at=now_iso,
                last_successful_update=now_iso if not paused else self._state.get("last_successful_update"),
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

    def start_background_update_if_stale(self, min_interval_minutes: int = 15) -> tuple[bool, str]:
        """Trigger a non-blocking incremental CDSCO update on page load/refresh if stale (>= min_interval_minutes)."""
        if self._get_pref("auto_update_on_startup", "true").lower() != "true":
            return False, "Auto-check is disabled in settings."
        with self._lock:
            if self._state["status"] == "running":
                return False, "Update already running."
            last_str = self._state.get("last_successful_update") or self._state.get("completed_at")
        if not last_str:
            with self.db.read_connection() as conn:
                row = conn.execute(
                    "SELECT MAX(completed_at) AS ts FROM scrape_history WHERE status = 'completed'"
                ).fetchone()
                last_str = row["ts"] if row else None
        if last_str:
            try:
                norm = last_str.replace("Z", "+00:00")
                last_dt = datetime.fromisoformat(norm)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                age_sec = (datetime.now(timezone.utc) - last_dt).total_seconds()
                if age_sec < min_interval_minutes * 60:
                    return False, f"Archive checked {int(age_sec // 60)}m ago; next auto-check in {max(1, int((min_interval_minutes * 60 - age_sec) // 60))}m."
            except Exception:
                pass
        run_scrape = self._get_pref("auto_scrape_on_startup", "true").lower() == "true"
        started = self.start_background_update(run_sync=True, run_scrape=run_scrape)
        return started, ("Started incremental check for new CDSCO PDFs and URLs." if started else "Update already running.")

    def start_background_update(
        self,
        run_sync: bool = True,
        run_scrape: bool = True,
        committee_codes: list[str] | None = None,
        max_new_docs: int | None = None,
    ) -> bool:
        """Launch non-blocking startup update cycle:
        - First install / incomplete backfill: discovers & downloads all historical PDFs locally (resumable).
        - After backfill completes: fast incremental check that downloads ONLY newly published CDSCO PDFs.
        """
        with self._lock:
            if self._state["status"] == "running":
                return False
            bf_done = self._get_pref("initial_backfill_completed", "false").lower() == "true"
            self._state.update(
                {
                    "status": "running",
                    "phase": "incremental_refresh" if bf_done else "initial_backfill",
                    "stage": "initializing",
                    "message": (
                        "Checking for newly published CDSCO updates (incremental mode)..."
                        if bf_done
                        else "Starting one-time full historical CDSCO download in background (resumes automatically)..."
                    ),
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
        bf_done = self._get_pref("initial_backfill_completed", "false").lower() == "true"
        self._set_state(
            status="running",
            phase="incremental_refresh" if bf_done else "initial_backfill",
            stage="initializing",
            message="Starting regulatory update...",
            started_at=datetime.now(timezone.utc).isoformat(),
            completed_at=None,
            errors=[],
        )
        self._stop_event.clear()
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
                    phase="offline",
                    stage="offline",
                    message="Offline mode active. Operating with local SQLite records; updates will retry when connectivity returns.",
                    completed_at=datetime.now(timezone.utc).isoformat(),
                )
                return

            with self.db.read_connection() as conn:
                prefs = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM user_preferences").fetchall()
                }
            delay = float(prefs.get("request_delay_seconds", "0.6"))
            # 0 = unlimited (process all pending during one-time backfill and all new docs during incremental refresh)
            pref_limit = int(prefs.get("scrape_max_new_docs_per_run", "0"))
            effective_limit = max_new_docs if max_new_docs is not None else pref_limit

            # Step 2: Synchronize shared verified dataset from GitHub Releases first (avoids re-scraping shared docs!)
            if run_sync and not self._stop_event.is_set():
                self._set_state(stage="sync", message="Checking GitHub Releases for verified shared dataset updates...")
                try:
                    sync_mgr = SyncManager(self.db)
                    sync_result = sync_mgr.sync_from_github()
                except Exception as exc:
                    logger.warning("Shared dataset sync error: %s", exc)
                    errors.append(f"Sync warning: {exc}")

            # Step 3: Two-phase CDSCO discovery + zero-redownload extraction
            if run_scrape and not self._stop_event.is_set():
                try:
                    scrape_result = self._run_cdsco_discovery_and_ingest(
                        committee_codes=committee_codes,
                        max_new_docs=effective_limit,
                        request_delay=delay,
                    )
                except Exception as exc:
                    logger.warning("CDSCO scrape error: %s", exc)
                    errors.append(f"CDSCO scrape warning: {exc}")

            # Step 3b: Also refresh official CDSCO Banned Drugs, Gazette Restrictions & ADR Safety Alerts
            if (
                run_scrape
                and not self._stop_event.is_set()
                and (
                    not committee_codes
                    or any(c.upper() in ("BANNED_DRUGS", "REGULATORY_RESTRICTIONS") for c in committee_codes)
                )
            ):
                try:
                    restr_res = self.sync_banned_and_restricted_drugs(request_delay=delay)
                    if isinstance(scrape_result, dict):
                        scrape_result["restrictions_sync"] = restr_res
                except Exception as exc:
                    logger.warning("CDSCO restrictions sync error: %s", exc)
                    errors.append(f"Restrictions sync warning: {exc}")

            # Step 3c: Also keep Drugs@CDSCO (cdscoonline.gov.in/CDSCO/Drugs) portal approvals synced
            if (
                run_scrape
                and not self._stop_event.is_set()
                and (not committee_codes or any(c.upper() == "APPROVED_DRUGS" for c in committee_codes))
            ):
                try:
                    sugam_res = self.sync_sugam_approved_drugs(request_delay=delay)
                    if isinstance(scrape_result, dict):
                        scrape_result["sugam_drugs_sync"] = sugam_res
                except Exception as exc:
                    logger.warning("Drugs@CDSCO portal sync error: %s", exc)
                    errors.append(f"Drugs@CDSCO sync warning: {exc}")

            now_iso = datetime.now(timezone.utc).isoformat()
            counts = self._refresh_archive_counters()
            paused = bool(scrape_result and scrape_result.get("paused"))
            if paused:
                self._set_state(
                    status="paused",
                    stage="paused",
                    message=(
                        f"One-time download paused cleanly ({counts['total_extracted']}/{counts['total_discovered']} PDFs saved locally). "
                        "It will resume automatically on next launch."
                    ),
                    completed_at=now_iso,
                    sync_result=sync_result,
                    scrape_result=scrape_result,
                    errors=errors,
                )
            else:
                mode_msg = (
                    f"Incremental refresh complete — {scrape_result.get('documents_processed_this_run', 0) if scrape_result else 0} new PDF(s) downloaded; all {counts['total_extracted']} historical documents preserved locally."
                    if counts["initial_backfill_completed"]
                    else f"Background update finished — {counts['total_extracted']}/{counts['total_discovered']} PDFs extracted locally."
                )
                self._set_state(
                    status="completed",
                    stage="completed",
                    message=mode_msg,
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
        bf_done = self._get_pref("initial_backfill_completed", "false").lower() == "true"
        phase = "incremental_refresh" if bf_done else "initial_backfill"
        self._set_state(
            phase=phase,
            stage="discovery",
            message=(
                "Incremental refresh: checking CDSCO for newly published documents..."
                if bf_done
                else "One-time backfill: discovering all historical CDSCO committee documents..."
            ),
        )

        client = CDSCODiscoveryClient(request_delay=request_delay)
        discovery = client.discover_all(committee_codes=committee_codes)

        newly_discovered_ids: list[int] = []
        skipped_already_extracted = 0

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
                    "SELECT id, processing_status, local_pdf_path, publication_date FROM documents WHERE source_url = ?",
                    (doc.source_url,),
                ).fetchone()

                # ZERO REPEATED DOWNLOADS: skip if already extracted (unless an Approved New Drugs yearly PDF has a newer CDSCO release date)
                pub_updated = bool(
                    existing
                    and doc.committee_code == "APPROVED_DRUGS"
                    and doc.publication_date
                    and existing["publication_date"]
                    and doc.publication_date > existing["publication_date"]
                )
                if existing and existing["processing_status"] == "extracted" and not pub_updated:
                    skipped_already_extracted += 1
                    continue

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
                doc_id, _, _ = self.repo.upsert_document(conn, doc_dict)
                if not existing:
                    newly_discovered_ids.append(doc_id)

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

        self._refresh_archive_counters()

        # Phase 2 (Incremental Refresh): Download brand-new documents + auto-retry transient failed downloads (not 404s)
        if bf_done:
            with self.db.read_connection() as conn:
                retryable_failed_ids = [
                    int(r["id"])
                    for r in conn.execute(
                        """
                        SELECT id FROM documents
                        WHERE processing_status = 'failed'
                          AND LOWER(COALESCE(error_message, '')) NOT LIKE '%http 404%'
                          AND LOWER(COALESCE(error_message, '')) NOT LIKE '%not a valid pdf%'
                          AND LOWER(COALESCE(error_message, '')) NOT LIKE '%downloaded content%'
                        LIMIT 25
                        """
                    ).fetchall()
                ]
            work_ids = list(dict.fromkeys(newly_discovered_ids + retryable_failed_ids))
            if not work_ids:
                return {
                    "run_uid": discovery.run_uid,
                    "mode": "incremental_refresh",
                    "committees_checked": len(discovery.committees),
                    "documents_discovered_total": len(discovery.documents),
                    "skipped_already_extracted": skipped_already_extracted,
                    "newly_published_found": 0,
                    "documents_processed_this_run": 0,
                    "decisions_extracted_this_run": 0,
                    "failed_documents": 0,
                    "paused": False,
                    "inaccessible_urls": discovery.inaccessible_urls,
                }
            batch_summary = self.process_discovered_documents(
                document_ids=work_ids,
                include_failed=bool(retryable_failed_ids),
                limit=max_new_docs if max_new_docs > 0 else 0,
                request_delay=request_delay,
                phase_label="Incremental refresh (new CDSCO releases)",
            )
        else:
            # Phase 1 (One-Time Historical Backfill): Download ALL remaining unextracted documents once & store locally!
            batch_summary = self.process_discovered_documents(
                committee_codes=committee_codes,
                limit=max_new_docs if max_new_docs > 0 else 0,
                request_delay=request_delay,
                include_failed=False,
                phase_label="One-time full historical download",
            )

        return {
            "run_uid": discovery.run_uid,
            "mode": phase,
            "committees_checked": len(discovery.committees),
            "documents_discovered_total": len(discovery.documents),
            "skipped_already_extracted": skipped_already_extracted,
            "newly_published_found": len(newly_discovered_ids),
            "documents_processed_this_run": batch_summary["documents_processed"],
            "decisions_extracted_this_run": batch_summary["decisions_extracted"],
            "failed_documents": batch_summary["failed_documents"],
            "remaining_unextracted": batch_summary["remaining_unextracted"],
            "paused": batch_summary.get("paused", False),
            "inaccessible_urls": discovery.inaccessible_urls,
        }

    def sync_banned_and_restricted_drugs(self, request_delay: float = 0.6) -> dict[str, Any]:
        """Discover, download, and ingest official CDSCO Banned Drugs (Sec. 26A), Restricted FDCs,
        Gazette Restriction Notifications, Restriction Circulars, and ADR Safety Directives.
        """
        self._set_state(
            stage="restrictions_discovery",
            message="Discovering official CDSCO Banned Drugs, Gazette Restrictions, and ADR Safety Alerts...",
        )
        client = CDSCODiscoveryClient(request_delay=request_delay)
        discovered = client.discover_banned_and_restricted_documents()
        all_docs = list(discovered["banned_documents"]) + list(discovered["restriction_documents"])
        adr_entries = list(discovered["adr_entries"])

        pending_ids: list[int] = []
        skipped_existing = 0

        with self.db.transaction() as conn:
            self.repo.get_or_create_committee(
                conn,
                code="BANNED_DRUGS",
                name="CDSCO Banned Drugs (Sec. 26A)",
                url=DEFAULT_CDSCO_BANNED_DRUGS_URL,
                discovered_dynamically=False,
            )
            self.repo.get_or_create_committee(
                conn,
                code="REGULATORY_RESTRICTIONS",
                name="CDSCO Regulatory Restrictions & Safety Alerts",
                url=DEFAULT_CDSCO_ADR_URL,
                discovered_dynamically=False,
            )

            for doc in all_docs:
                existing = conn.execute(
                    "SELECT id, processing_status, publication_date FROM documents WHERE source_url = ?",
                    (doc.source_url,),
                ).fetchone()
                pub_updated = bool(
                    existing
                    and doc.publication_date
                    and existing["publication_date"]
                    and doc.publication_date > existing["publication_date"]
                )
                if existing and existing["processing_status"] == "extracted" and not pub_updated:
                    skipped_existing += 1
                    continue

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
                    "processing_status": "discovered",
                }
                doc_id, _, _ = self.repo.upsert_document(conn, doc_dict)
                pending_ids.append(doc_id)

            # Ingest structured ADR Safety Signal Directives directly from the official CDSCO ADR table
            adr_added = 0
            adr_updated = 0
            if adr_entries:
                adr_hash = hashlib.sha256(
                    json.dumps(
                        [(e.get("sno"), e.get("drug_name"), e.get("adr_detected"), e.get("release_date")) for e in adr_entries],
                        ensure_ascii=False,
                    ).encode("utf-8")
                ).hexdigest()
                existing_adr_doc = conn.execute(
                    "SELECT id, decision_count FROM documents WHERE source_url = ?",
                    (DEFAULT_CDSCO_ADR_URL,),
                ).fetchone()
                prev_adr_hash = self._get_pref("adr_entries_last_sha256", "")
                if (
                    existing_adr_doc
                    and int(existing_adr_doc["decision_count"] or 0) >= len(adr_entries)
                    and prev_adr_hash == adr_hash
                ):
                    logger.info("ADR safety alerts unchanged (%d entries); skipping redundant DB writes.", len(adr_entries))
                else:
                    latest_adr_date = max((e["release_date"] for e in adr_entries if e.get("release_date")), default=None)
                    adr_doc_meta = {
                        "title": "CDSCO Adverse Drug Reaction (ADR) Safety Notifications Portal",
                        "committee_code": "REGULATORY_RESTRICTIONS",
                        "committee_name": "CDSCO Regulatory Restrictions & Safety Alerts",
                        "subdivision_name": "ADR Safety Label Update",
                        "meeting_date": latest_adr_date,
                        "publication_date": latest_adr_date,
                        "source_url": DEFAULT_CDSCO_ADR_URL,
                        "source_page_url": DEFAULT_CDSCO_ADR_URL,
                        "data_layer": "local_extracted",
                        "verification_status": "Verified",
                        "processing_status": "extracted",
                        "extracted_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    adr_doc_id, adr_doc_uid, _ = self.repo.upsert_document(conn, adr_doc_meta)
                    for entry in adr_entries:
                        dec = build_adr_safety_decision(entry)
                        dec["data_layer"] = "local_extracted"
                        _, _, is_new = self.repo.upsert_decision(conn, adr_doc_id, adr_doc_uid, dec)
                        if is_new:
                            adr_added += 1
                        else:
                            adr_updated += 1
                    self.repo.refresh_document_decision_count(conn, adr_doc_id)
                    conn.execute(
                        """
                        INSERT INTO user_preferences (key, value, updated_at)
                        VALUES ('adr_entries_last_sha256', ?, datetime('now'))
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now')
                        """,
                        (adr_hash,),
                    )

        self._refresh_archive_counters()

        batch_summary = {
            "documents_processed": 0,
            "decisions_extracted": 0,
            "failed_documents": 0,
            "remaining_unextracted": 0,
            "paused": False,
        }
        if pending_ids:
            batch_summary = self.process_discovered_documents(
                document_ids=pending_ids,
                limit=0,
                request_delay=request_delay,
                phase_label="CDSCO Banned & Restricted Drugs Sync",
            )

        self._refresh_archive_counters()
        return {
            "pdf_documents_discovered": len(all_docs),
            "skipped_already_extracted": skipped_existing,
            "pdf_documents_processed": batch_summary["documents_processed"],
            "pdf_decisions_extracted": batch_summary["decisions_extracted"],
            "pdf_failed": batch_summary["failed_documents"],
            "adr_entries_total": len(adr_entries),
            "adr_added": adr_added,
            "adr_updated": adr_updated,
            "inaccessible_urls": discovered["inaccessible_urls"],
        }

    def start_restrictions_sync(self) -> bool:
        """Start background sync of CDSCO Banned Drugs, Gazette Restrictions & ADR Safety Alerts."""
        with self._lock:
            if self._state["status"] == "running":
                return False
            self._state.update(
                {
                    "status": "running",
                    "phase": "restrictions_sync",
                    "stage": "restrictions_discovery",
                    "message": "Syncing CDSCO Banned Drugs (Sec. 26A), Gazette Restrictions & ADR Safety Alerts...",
                    "started_at": datetime.now(timezone.utc).isoformat(),
                    "completed_at": None,
                    "errors": [],
                }
            )
        self._stop_event.clear()

        def _worker() -> None:
            errors: list[str] = []
            try:
                if not check_internet_connectivity():
                    self._set_state(
                        status="offline",
                        phase="offline",
                        stage="offline",
                        message="Offline mode active. Cannot reach cdsco.gov.in.",
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                    return
                res = self.sync_banned_and_restricted_drugs()
                now_iso = datetime.now(timezone.utc).isoformat()
                counts = self._refresh_archive_counters()
                rs = counts.get("restrictions_archive", {})
                self._set_state(
                    status="completed",
                    stage="completed",
                    message=(
                        f"Bans & restrictions sync complete — {rs.get('total_records', 0)} records "
                        f"({rs.get('banned_sale', 0)} banned for sale, {rs.get('restricted_use', 0)} restricted, "
                        f"{rs.get('adr_safety', 0)} ADR safety alerts)."
                    ),
                    completed_at=now_iso,
                    last_successful_update=now_iso,
                    scrape_result=res,
                    errors=errors,
                )
            except Exception as exc:
                logger.exception("Restrictions sync failed")
                errors.append(str(exc))
                self._set_state(
                    status="error",
                    stage="error",
                    message=f"Bans & restrictions sync failed: {exc}",
                    completed_at=datetime.now(timezone.utc).isoformat(),
                    errors=errors,
                )

        self._thread = threading.Thread(target=_worker, daemon=True, name="cdsco-restrictions-sync")
        self._thread.start()
        return True

    def sync_sugam_approved_drugs(self, request_delay: float = 0.6) -> dict[str, Any]:
        """Discover and idempotently ingest all approved drugs from Drugs@CDSCO (cdscoonline.gov.in/CDSCO/Drugs)."""
        self._set_state(
            stage="sugam_drugs_discovery",
            message="Discovering approved drug entries from Drugs@CDSCO (cdscoonline.gov.in/CDSCO/Drugs)...",
        )
        client = CDSCODiscoveryClient(request_delay=request_delay)
        discovered = client.discover_sugam_approved_drugs()
        entries = list(discovered.get("entries") or [])
        if not entries:
            return {
                "entries_discovered": 0,
                "decisions_added": 0,
                "decisions_updated": 0,
                "inaccessible_urls": discovered.get("inaccessible_urls") or [],
            }

        sugam_hash = hashlib.sha256(
            json.dumps(
                [(e.get("sno"), e.get("drug_name"), e.get("strength"), e.get("indication"), e.get("date_raw")) for e in entries],
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        prev_hash = self._get_pref("sugam_drugs_last_sha256", "")
        with self.db.read_connection() as conn:
            existing_doc = conn.execute(
                "SELECT id, decision_count FROM documents WHERE source_url = ?",
                (DEFAULT_CDSCO_SUGAM_DRUGS_URL,),
            ).fetchone()
            existing_uids = {
                r[0]
                for r in conn.execute(
                    "SELECT stable_uid FROM decisions WHERE document_id = ?",
                    (existing_doc["id"],),
                ).fetchall()
            } if existing_doc else set()

        if (
            existing_doc
            and int(existing_doc["decision_count"] or 0) >= len(entries)
            and len(existing_uids) >= len(entries)
            and prev_hash == sugam_hash
        ):
            logger.info("Drugs@CDSCO portal unchanged (%d entries); skipping redundant DB writes.", len(entries))
            return {
                "entries_discovered": len(entries),
                "decisions_added": 0,
                "decisions_updated": 0,
                "skipped_unchanged": True,
                "latest_date": discovered.get("latest_date"),
                "inaccessible_urls": discovered.get("inaccessible_urls") or [],
            }

        latest_date = discovered.get("latest_date")
        doc_meta = {
            "title": "Drugs@CDSCO — New Drugs Approved by CDSCO (SUGAM Portal)",
            "committee_code": "APPROVED_DRUGS",
            "committee_name": "CDSCO Approved New Drugs",
            "subdivision_name": "Drugs@CDSCO Portal (SUGAM)",
            "meeting_date": latest_date,
            "publication_date": latest_date,
            "source_url": DEFAULT_CDSCO_SUGAM_DRUGS_URL,
            "source_page_url": DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL,
            "data_layer": "local_extracted",
            "verification_status": "Verified",
            "processing_status": "extracted",
            "extracted_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        }

        added = 0
        updated = 0
        dedup_stats: dict[str, int] = {"total_deduped": 0}
        with self.db.transaction() as conn:
            self.repo.get_or_create_committee(
                conn,
                code="APPROVED_DRUGS",
                name="CDSCO Approved New Drugs",
                url=DEFAULT_CDSCO_APPROVED_DRUGS_URL,
                discovered_dynamically=False,
            )
            doc_id, doc_uid, _ = self.repo.upsert_document(conn, doc_meta)
            resolver = CanonicalIngredientResolver(conn)
            for entry in entries:
                dec = build_sugam_approved_drug_decision(entry)
                dec["data_layer"] = "local_extracted"
                # Fast path during incremental runs: skip entries whose deterministic UID is already indexed
                if existing_uids and dec.get("stable_uid") in existing_uids:
                    continue
                _, _, is_new = self.repo.upsert_decision(conn, doc_id, doc_uid, dec, resolver=resolver)
                if is_new:
                    added += 1
                else:
                    updated += 1
            if added or updated:
                self.repo.refresh_document_decision_count(conn, doc_id)
                dedup_stats = deduplicate_decisions(conn, refresh_drugs=True)
            conn.execute(
                """
                INSERT INTO user_preferences (key, value, updated_at)
                VALUES ('sugam_drugs_last_sha256', ?, datetime('now'))
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now')
                """,
                (sugam_hash,),
            )

        if added or updated:
            self.db.rebuild_fts_indexes()
        self._refresh_archive_counters()
        return {
            "entries_discovered": len(entries),
            "decisions_added": added,
            "decisions_updated": updated,
            "deduplicated": dedup_stats,
            "latest_date": latest_date,
            "inaccessible_urls": discovered.get("inaccessible_urls") or [],
        }
