"""Polite, resumable CDSCO PDF downloader with iframe redirect resolution, SHA-256 verification, and URL validation."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse, urlunparse

import httpx

from backend.config import get_pdf_dir
from scraper.discovery import DEFAULT_HEADERS

logger = logging.getLogger(__name__)

ALLOWED_OFFICIAL_DOMAINS = (
    "cdsco.gov.in",
    "www.cdsco.gov.in",
    "cdscoonline.gov.in",
    "www.cdscoonline.gov.in",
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
    resolved_url: str | None = None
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


def _encode_url_path(url: str) -> str:
    """Percent-encode spaces and unsafe characters in PDF paths while preserving valid URL syntax."""
    parts = urlparse(url)
    encoded_path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    return urlunparse((parts.scheme, parts.netloc, encoded_path, parts.params, parts.query, parts.fragment))


def extract_embedded_pdf_url(html_text: str, base_url: str) -> str | None:
    """Resolve CDSCO common_download.jsp wrapper HTML (<iframe src='...pdf'>) to the direct PDF URL."""
    if not html_text:
        return None
    patterns = [
        r"""<iframe[^>]+src\s*=\s*['"]([^'"]+\.pdf[^'"]*)['"]""",
        r"""<embed[^>]+src\s*=\s*['"]([^'"]+\.pdf[^'"]*)['"]""",
        r"""<object[^>]+data\s*=\s*['"]([^'"]+\.pdf[^'"]*)['"]""",
        r"""url\s*=\s*['"]?([^'">\s]+\.pdf[^'">\s]*)['"]?""",
        r"""<!--\s*(/[^>\r\n]+?\.pdf)\s*-->""",
        r"""href\s*=\s*['"]([^'"]+\.pdf[^'"]*)['"]""",
    ]
    for pat in patterns:
        m = re.search(pat, html_text, flags=re.I)
        if m:
            raw_target = m.group(1).strip()
            if raw_target:
                return _encode_url_path(urljoin(base_url, raw_target))
    return None


def _safe_filename(prefix: str, url: str) -> str:
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    clean_prefix = re.sub(r"[^A-Za-z0-9_\-]+", "_", prefix).strip("_")[:60] or "cdsco_doc"
    return f"{clean_prefix}_{url_hash}.pdf"


class PDFDownloader:
    """Downloads CDSCO PDFs politely with iframe-wrapper resolution, retries, atomic writes, and PDF verification."""

    def __init__(
        self,
        dest_dir: Path | None = None,
        timeout: float = 45.0,
        request_delay: float = 0.6,
        max_retries: int = 3,
        verify_ssl: bool = False,
    ) -> None:
        self.dest_dir = dest_dir or get_pdf_dir()
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.request_delay = max(0.2, request_delay)
        self.max_retries = max_retries
        self.verify_ssl = verify_ssl

    def _stream_to_file(
        self, client: httpx.Client, url: str, tmp_target: Path
    ) -> tuple[bool, bytes, str | None, int, str | None]:
        """Stream URL to tmp_target. Returns (is_pdf, preview_bytes, sha256, total_bytes, error)."""
        with client.stream("GET", url) as resp:
            if resp.status_code >= 400:
                return False, b"", None, 0, f"HTTP {resp.status_code} downloading {url}"

            hasher = hashlib.sha256()
            total_bytes = 0
            preview = bytearray()

            with tmp_target.open("wb") as f:
                for chunk in resp.iter_bytes(chunk_size=65536):
                    if len(preview) < 8192:
                        preview.extend(chunk[: 8192 - len(preview)])
                    f.write(chunk)
                    hasher.update(chunk)
                    total_bytes += len(chunk)

            # Check %PDF signature (allow minor leading whitespace/BOM)
            is_pdf = b"%PDF" in bytes(preview[:32])
            return is_pdf, bytes(preview), hasher.hexdigest(), total_bytes, None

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
                resolved_url=url,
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
                    is_pdf, preview, sha, total_bytes, err = self._stream_to_file(client, url, tmp_target)
                    if err:
                        tmp_target.unlink(missing_ok=True)
                        return DownloadResult(success=False, error=err)

                    resolved_url = url
                    # Handle CDSCO common_download.jsp HTML iframe wrapper!
                    if not is_pdf:
                        html_preview = preview.decode("utf-8", errors="replace")
                        embedded_url = extract_embedded_pdf_url(html_preview, url)
                        if embedded_url:
                            tmp_target.unlink(missing_ok=True)
                            is_pdf, preview, sha, total_bytes, err = self._stream_to_file(
                                client, embedded_url, tmp_target
                            )
                            resolved_url = embedded_url
                            if err:
                                tmp_target.unlink(missing_ok=True)
                                return DownloadResult(success=False, error=err)

                    if not is_pdf:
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
                        file_sha256=sha,
                        file_size_bytes=total_bytes,
                        resolved_url=resolved_url,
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
