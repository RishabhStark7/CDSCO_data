"""Dynamic CDSCO committee, SEC subdivision, and historical document discovery."""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from backend.config import DEFAULT_CDSCO_BASE_URL, DEFAULT_CDSCO_COMMITTEES_URL
from scraper.normalization import collapse_whitespace, parse_date_to_iso

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 CDSCO-RegIntel/1.0"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

KNOWN_COMMITTEE_PATHS: dict[str, tuple[str, str]] = {
    "SEC": ("Subject Expert Committee (SEC)", "/opencms/opencms/en/Committees/SEC/"),
    "DTAB": ("Drugs Technical Advisory Board (DTAB)", "/opencms/opencms/en/Committees/DTAB/"),
    "DCC": ("Drugs Consultative Committee (DCC)", "/opencms/opencms/en/Committees/DCC/"),
    "TC": ("Technical Committee", "/opencms/opencms/en/Committees/Technical-Committee/"),
    "APEX": ("Apex Committee", "/opencms/opencms/en/Committees/Apex-Committee/"),
    "IND": ("IND Committee", "/opencms/opencms/en/Committees/IND/"),
    "NDAC": ("New Drug Advisory Committee (NDAC)", "/opencms/opencms/en/Committees/NDAC/"),
    "ASR": ("ASR Committee", "/opencms/opencms/en/Committees/ASR-Committee/"),
    "MISC": ("Miscellaneous Committees", "/opencms/opencms/en/Committees/Miscellaneous/"),
    "APPROVED_DRUGS": ("CDSCO Approved New Drugs", "/opencms/opencms/en/Approval_new/Approved-New-Drugs/"),
}


@dataclass
class DiscoveredCommittee:
    code: str
    name: str
    url: str
    discovered_dynamically: bool = False


@dataclass
class DiscoveredDocument:
    title: str
    committee_code: str
    committee_name: str
    subdivision_name: str | None
    meeting_date: str | None
    publication_date: str | None
    meeting_number: str | None
    source_url: str
    source_page_url: str
    pdf_size_text: str | None = None
    year: int | None = None


@dataclass
class DiscoveryResult:
    run_uid: str
    committees: list[DiscoveredCommittee] = field(default_factory=list)
    subdivisions: dict[str, list[str]] = field(default_factory=dict)
    documents: list[DiscoveredDocument] = field(default_factory=list)
    inaccessible_urls: list[dict[str, str]] = field(default_factory=list)
    coverage_by_committee_year: dict[str, dict[str, int]] = field(default_factory=dict)


def _infer_code_from_url(url: str, label: str) -> str:
    path = urlparse(url).path.rstrip("/")
    slug = path.split("/")[-1].upper()
    if "TECHNICAL" in slug:
        return "TC"
    if "APEX" in slug:
        return "APEX"
    if slug in ("SEC", "DTAB", "DCC", "IND", "NDAC"):
        return slug
    if "ASR" in slug:
        return "ASR"
    if "MISC" in slug:
        return "MISC"
    cleaned = re.sub(r"[^A-Z0-9]+", "_", slug or label.upper()).strip("_")
    return cleaned[:16] or "OTHER"


def _extract_meeting_number_from_title(title: str) -> str | None:
    m = re.search(r"\b(\d{1,3}(?:st|nd|rd|th)(?:/\d{2,4})?)\b", title, flags=re.I)
    return m.group(1) if m else None


class CDSCODiscoveryClient:
    """Polite, dynamic CDSCO website discovery client with pagination and coverage tracking."""

    def __init__(
        self,
        base_url: str = DEFAULT_CDSCO_BASE_URL,
        request_delay: float = 1.0,
        timeout: float = 25.0,
        verify_ssl: bool = False,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.request_delay = max(0.2, request_delay)
        self.timeout = timeout
        self.verify_ssl = verify_ssl

    def _client(self) -> httpx.Client:
        return httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
            verify=self.verify_ssl,
        )

    def discover_committees(self, client: httpx.Client | None = None) -> tuple[list[DiscoveredCommittee], list[dict[str, str]]]:
        """Discover all committee pages from CDSCO's Committees portal dynamically."""
        found: dict[str, DiscoveredCommittee] = {}
        inaccessible: list[dict[str, str]] = []

        # Seed known core paths
        for code, (name, rel) in KNOWN_COMMITTEE_PATHS.items():
            found[code] = DiscoveredCommittee(
                code=code,
                name=name,
                url=urljoin(self.base_url, rel),
                discovered_dynamically=False,
            )

        own_client = client is None
        c = client or self._client()
        try:
            resp = c.get(DEFAULT_CDSCO_COMMITTEES_URL)
            if resp.status_code >= 400:
                inaccessible.append({"url": DEFAULT_CDSCO_COMMITTEES_URL, "error": f"HTTP {resp.status_code}"})
                return list(found.values()), inaccessible

            soup = BeautifulSoup(resp.text, "lxml")
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if not href or href.startswith("#") or href.lower().startswith("javascript:"):
                    continue
                full_url = urljoin(DEFAULT_CDSCO_COMMITTEES_URL, href.replace("//en/", "/en/"))
                if "/Committees/" not in full_url or full_url.rstrip("/") == DEFAULT_CDSCO_COMMITTEES_URL.rstrip("/"):
                    continue
                if full_url.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx")) or "common_download.jsp" in full_url:
                    continue
                if "index.html" in full_url:
                    continue
                label = collapse_whitespace(a.get_text(" "))
                if not label or len(label) < 2:
                    continue
                code = _infer_code_from_url(full_url, label)
                if code not in found:
                    found[code] = DiscoveredCommittee(
                        code=code,
                        name=label,
                        url=full_url,
                        discovered_dynamically=True,
                    )
        except Exception as exc:
            logger.warning("Committee index discovery failed: %s", exc)
            inaccessible.append({"url": DEFAULT_CDSCO_COMMITTEES_URL, "error": str(exc)})
        finally:
            if own_client:
                c.close()

        return list(found.values()), inaccessible

    def parse_committee_html(
        self,
        html: str,
        committee: DiscoveredCommittee,
        page_url: str,
    ) -> tuple[list[DiscoveredDocument], list[str], list[str]]:
        """Parse a CDSCO committee HTML page -> (documents, subdivisions, next_page_urls)."""
        soup = BeautifulSoup(html, "lxml")
        subdivisions: list[str] = []
        documents: list[DiscoveredDocument] = []
        next_pages: list[str] = []

        # 1. Discover subdivisions from <select> dropdowns (e.g. SEC Category filter)
        for sel in soup.find_all("select"):
            for opt in sel.find_all("option"):
                val = collapse_whitespace(opt.get_text(" "))
                if not val or val.lower() in ("select", "all", "sec category", "category", "choose"):
                    continue
                if val not in subdivisions:
                    subdivisions.append(val)

        # 2. Parse all document tables on page
        seen_urls: set[str] = set()
        for table in soup.find_all("table"):
            rows = table.find_all("tr")
            if len(rows) < 2:
                continue

            # Detect header column mapping
            headers = [collapse_whitespace(th.get_text(" ")).lower() for th in rows[0].find_all(["th", "td"])]
            if not headers:
                continue
            col_title = next((i for i, h in enumerate(headers) if any(k in h for k in ("title", "subject", "particular", "meeting", "description"))), 1)
            col_date = next((i for i, h in enumerate(headers) if any(k in h for k in ("release date", "date", "published"))), 2)
            col_cat = next((i for i, h in enumerate(headers) if any(k in h for k in ("category", "subdivision", "sec", "department"))), None)
            col_size = next((i for i, h in enumerate(headers) if "size" in h), None)

            for tr in rows[1:]:
                cells = tr.find_all(["td", "th"])
                if not cells:
                    continue

                # Find download link inside row
                dl_url = None
                for a in tr.find_all("a", href=True):
                    href = a["href"].strip()
                    if "common_download.jsp" in href or ".pdf" in href.lower() or "download" in href.lower():
                        dl_url = urljoin(page_url, href)
                        break
                if not dl_url or dl_url in seen_urls:
                    continue
                seen_urls.add(dl_url)

                title = collapse_whitespace(cells[col_title].get_text(" ")) if col_title < len(cells) else ""
                if not title:
                    title = collapse_whitespace(tr.get_text(" "))[:180]
                if not title:
                    continue

                pub_date_raw = collapse_whitespace(cells[col_date].get_text(" ")) if col_date < len(cells) else ""
                pub_date = parse_date_to_iso(pub_date_raw)
                meeting_date = parse_date_to_iso(title) or pub_date

                subdiv = None
                if col_cat is not None and col_cat < len(cells):
                    cand_sub = collapse_whitespace(cells[col_cat].get_text(" "))
                    if cand_sub and cand_sub.lower() not in ("-", "na", "n/a"):
                        subdiv = cand_sub
                        if subdiv not in subdivisions:
                            subdivisions.append(subdiv)
                if not subdiv and committee.code == "SEC":
                    m_sub = re.search(r"SEC\s*\(([^)]+)\)", title, flags=re.I)
                    if m_sub:
                        subdiv = collapse_whitespace(m_sub.group(1))
                        if subdiv not in subdivisions:
                            subdivisions.append(subdiv)

                size_txt = collapse_whitespace(cells[col_size].get_text(" ")) if (col_size is not None and col_size < len(cells)) else None
                m_num = _extract_meeting_number_from_title(title)
                year = None
                if committee.code == "APPROVED_DRUGS":
                    ym = re.search(r"\b(19\d{2}|20\d{2})\b", title)
                    if ym:
                        year = int(ym.group(1))
                if year is None and meeting_date and len(meeting_date) >= 4:
                    year = int(meeting_date[:4])

                documents.append(
                    DiscoveredDocument(
                        title=title,
                        committee_code=committee.code,
                        committee_name=committee.name,
                        subdivision_name=subdiv,
                        meeting_date=meeting_date,
                        publication_date=pub_date,
                        meeting_number=m_num,
                        source_url=dl_url,
                        source_page_url=page_url,
                        pdf_size_text=size_txt,
                        year=year,
                    )
                )

        # 3. Discover explicit pagination links (if a committee page uses server-side pagination)
        for a in soup.find_all("a", href=True):
            txt = collapse_whitespace(a.get_text(" ")).lower()
            href = a["href"].strip()
            if not href or href.startswith("#") or href.lower().startswith("javascript:"):
                continue
            if txt in ("next", "next >", "»", "older") or re.search(r"[?&]page=\d+", href, flags=re.I):
                full_next = urljoin(page_url, href)
                if full_next != page_url and full_next not in next_pages:
                    next_pages.append(full_next)

        return documents, subdivisions, next_pages

    def discover_all(
        self,
        committee_codes: list[str] | None = None,
        max_pages_per_committee: int = 20,
    ) -> DiscoveryResult:
        """Discover all accessible historical CDSCO documents across committees without arbitrary year cutoffs."""
        run_uid = f"RUN-{uuid.uuid4().hex[:12].upper()}"
        result = DiscoveryResult(run_uid=run_uid)

        with self._client() as client:
            committees, inaccessible = self.discover_committees(client=client)
            result.inaccessible_urls.extend(inaccessible)

            if committee_codes:
                want = {c.upper() for c in committee_codes}
                committees = [c for c in committees if c.code.upper() in want]

            result.committees = committees

            for comm in committees:
                visited_pages: set[str] = set()
                queue: list[str] = [comm.url]
                comm_subs: list[str] = []
                comm_year_counts: dict[str, int] = {}

                while queue and len(visited_pages) < max_pages_per_committee:
                    url = queue.pop(0)
                    if url in visited_pages:
                        continue
                    visited_pages.add(url)

                    try:
                        resp = client.get(url)
                        if resp.status_code >= 400:
                            result.inaccessible_urls.append(
                                {"committee": comm.code, "url": url, "error": f"HTTP {resp.status_code}"}
                            )
                            continue
                        docs, subs, next_urls = self.parse_committee_html(resp.text, comm, url)
                        result.documents.extend(docs)
                        for s in subs:
                            if s not in comm_subs:
                                comm_subs.append(s)
                        for d in docs:
                            yk = str(d.year) if d.year else "unknown"
                            comm_year_counts[yk] = comm_year_counts.get(yk, 0) + 1
                        for nu in next_urls:
                            if nu not in visited_pages:
                                queue.append(nu)
                    except Exception as exc:
                        logger.warning("Failed fetching committee %s (%s): %s", comm.code, url, exc)
                        result.inaccessible_urls.append(
                            {"committee": comm.code, "url": url, "error": str(exc)}
                        )

                    time.sleep(self.request_delay)

                result.subdivisions[comm.code] = comm_subs
                result.coverage_by_committee_year[comm.code] = comm_year_counts

        return result
