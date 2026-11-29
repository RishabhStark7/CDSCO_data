"""Polite, resumable CDSCO PDF downloader with SHA-256 verification and URL safety validation."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from backend.config import get_pdf_dir
from scraper.discovery import DEFAULT_HEADERS

logger = logging.getLogger(__name__)

ALLOWED_OFFICIAL_DOMAINS = (
    "cdsco.gov.in",
    "www.cdsco.gov.in",
    "mohfw.gov.in",
    "www.mohfw.gov.in",
    "egazette.gov.in",
    "www.egazette.gov.in",
    "ipc.gov.in",
    "www.ipc.gov.in",
)


@dataclass
class DownloadResult:
    success: bool
    local_path: Path | None = None
    file_sha256: str | None = None
    file_size_bytes: int = 0
    error: str | None = None
    skipped_existing: bool = False


def validate_official_cdsco_url(url: str) -> tuple[bool, str]:
    """Validate that a user-submitted PDF URL belongs to an official CDSCO / Indian regulatory domain."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "Malformed URL."
    if parsed.scheme not in ("https", "http"):
        return False, "Only http/https URLs are permitted."
    host = (parsed.hostname or "").lower()
    if not any(host == d or host.endswith("." + d) for d in ALLOWED_OFFICIAL_DOMAINS):
        return False, (
            f"Domain '{host}' is not an official CDSCO/MoHFW regulatory domain. "
            "Only official government regulatory URLs (e.g. cdsco.gov.in) may be submitted for direct ingestion."
        )
    return True, "Valid official regulatory URL."


def _safe_filename(prefix: str, url: str) -> str:
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    clean_prefix = re.sub(r"[^A-Za-z0-9_\-]+", "_", prefix).strip("_")[:60] or "cdsco_doc"
    return f"{clean_prefix}_{url_hash}.pdf"


class PDFDownloader:
    """Downloads CDSCO PDFs politely with retries, atomic writes, and PDF header verification."""

    def __init__(
        self,
        dest_dir: Path | None = None,
        timeout: float = 45.0,
        request_delay: float = 1.0,
        max_retries: int = 3,
        verify_ssl: bool = False,
    ) -> None:
        self.dest_dir = dest_dir or get_pdf_dir()
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.request_delay = max(0.2, request_delay)
        self.max_retries = max_retries
        self.verify_ssl = verify_ssl

    def download(
        self,
        url: str,
        committee_code: str = "CDSCO",
        title_hint: str = "",
        force: bool = False,
    ) -> DownloadResult:
        subdir = self.dest_dir / re.sub(r"[^A-Za-z0-9_\-]+", "_", committee_code.upper())
        subdir.mkdir(parents=True, exist_ok=True)
        target = subdir / _safe_filename(title_hint or committee_code, url)
        tmp_target = target.with_suffix(".pdf.part")

        if target.exists() and not force and target.stat().st_size > 256:
            sha = self._sha256(target)
            return DownloadResult(
                success=True,
                local_path=target,
                file_sha256=sha,
                file_size_bytes=target.stat().st_size,
                skipped_existing=True,
            )

        last_err = None
        for attempt in range(1, self.max_retries + 1):
            try:
                with httpx.Client(
                    headers=DEFAULT_HEADERS,
                    timeout=self.timeout,
                    follow_redirects=True,
                    verify=self.verify_ssl,
                ) as client:
                    with client.stream("GET", url) as resp:
                        if resp.status_code >= 400:
                            return DownloadResult(
                                success=False,
                                error=f"HTTP {resp.status_code} downloading {url}",
                            )
                        hasher = hashlib.sha256()
                        total_bytes = 0
                        first_chunk = b""
                        with tmp_target.open("wb") as f:
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                if not first_chunk:
                                    first_chunk = chunk[:16]
                                f.write(chunk)
                                hasher.update(chunk)
                                total_bytes += len(chunk)

                if not first_chunk.startswith(b"%PDF"):
                    tmp_target.unlink(missing_ok=True)
                    return DownloadResult(
                        success=False,
                        error=f"Downloaded content from {url} is not a valid PDF document.",
                    )

                tmp_target.replace(target)
                time.sleep(self.request_delay)
                return DownloadResult(
                    success=True,
                    local_path=target,
                    file_sha256=hasher.hexdigest(),
                    file_size_bytes=total_bytes,
                )
            except Exception as exc:
                last_err = str(exc)
                tmp_target.unlink(missing_ok=True)
                logger.warning("Download attempt %d failed for %s: %s", attempt, url, exc)
                if attempt < self.max_retries:
                    time.sleep(self.request_delay * attempt)

        return DownloadResult(success=False, error=last_err or "Download failed")

    @staticmethod
    def _sha256(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
