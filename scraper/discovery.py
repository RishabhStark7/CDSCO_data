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

from backend.config import (
    DEFAULT_CDSCO_ADR_URL,
    DEFAULT_CDSCO_BANNED_DRUGS_URL,
    DEFAULT_CDSCO_BASE_URL,
    DEFAULT_CDSCO_CIRCULARS_URL,
    DEFAULT_CDSCO_COMMITTEES_URL,
    DEFAULT_CDSCO_DCC_DTAB_URL,
    DEFAULT_CDSCO_FDC_MARKETING_APPROVALS_URL,
    DEFAULT_CDSCO_GAZETTE_URL,
    DEFAULT_CDSCO_PUBLIC_NOTICES_URL,
    DEFAULT_CDSCO_RDNA_APPROVALS_PDF_URL,
    DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL,
    DEFAULT_CDSCO_SUGAM_DRUGS_URL,
)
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

ADDITIONAL_COMMITTEE_URLS: dict[str, list[str]] = {
    "APPROVED_DRUGS": [DEFAULT_CDSCO_FDC_MARKETING_APPROVALS_URL],
    "DTAB": [DEFAULT_CDSCO_DCC_DTAB_URL],
}

# Official standalone CDSCO approval PDFs not listed on HTML index tables
OFFICIAL_DIRECT_APPROVAL_PDFS: list[dict[str, str]] = [
    {
        "title": "List of new drugs (r-DNA origin) approved for manufacture and marketing in India (Jan 2020 - Sept 2026)",
        "committee_code": "APPROVED_DRUGS",
        "committee_name": "CDSCO Approved New Drugs",
        "subdivision_name": "Biologics / r-DNA Approval List",
        "source_url": DEFAULT_CDSCO_RDNA_APPROVALS_PDF_URL,
        "source_page_url": "https://cdsco.gov.in/opencms/opencms/en/Approval_new/",
        "publication_date": "2026-09-30",
    },
]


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
                    if (
                        "common_download.jsp" in href
                        or "download_file_division.jsp" in href
                        or ".pdf" in href.lower()
                        or "download" in href.lower()
                    ):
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
                if not subdiv and committee.code == "APPROVED_DRUGS":
                    tlow = title.lower()
                    if "kokate" in tlow or "rational" in tlow or "category 'c'" in tlow or "category 'd'" in tlow or "18 month" in tlow:
                        subdiv = "Rational FDC Approval (Kokate / Policy)"
                    elif "snd division" in tlow or "subsequent new drug" in tlow:
                        subdiv = "SND Division Approval"
                    elif "fixed dose combination" in tlow or "fdc" in tlow:
                        subdiv = "FDC Approval List"
                    elif "marketing" in tlow or "fdc-new-drugs-marketing" in page_url.lower():
                        subdiv = "New Drugs Marketing Approval"
                    else:
                        subdiv = "Approved New Drugs List"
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

                for extra_url in ADDITIONAL_COMMITTEE_URLS.get(comm.code, []):
                    if extra_url not in queue:
                        queue.append(extra_url)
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
                        # On combined DTAB-DCC page, skip DCC rows when fetching for DTAB (and vice versa) if DCC already covers them
                        if "dcc-dtab-committee" in url.lower() and comm.code == "DTAB":
                            docs = [d for d in docs if "dcc" not in d.title.lower() or "dtab" in d.title.lower()]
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

                if comm.code == "APPROVED_DRUGS":
                    existing_urls = {d.source_url for d in result.documents}
                    for item in OFFICIAL_DIRECT_APPROVAL_PDFS:
                        if item["source_url"] in existing_urls:
                            continue
                        result.documents.append(
                            DiscoveredDocument(
                                title=item["title"],
                                committee_code=item["committee_code"],
                                committee_name=item["committee_name"],
                                subdivision_name=item["subdivision_name"],
                                meeting_date=None,
                                publication_date=item["publication_date"],
                                meeting_number=None,
                                source_url=item["source_url"],
                                source_page_url=item["source_page_url"],
                                year=int(item["publication_date"][:4]),
                            )
                        )
                        if item["subdivision_name"] not in comm_subs:
                            comm_subs.append(item["subdivision_name"])

                result.subdivisions[comm.code] = comm_subs
                result.coverage_by_committee_year[comm.code] = comm_year_counts

        return result

    def discover_banned_and_restricted_documents(self) -> dict[str, Any]:
        """Discover official CDSCO Banned Drugs (Sec. 26A), Restricted FDCs, Gazette Restrictions,
        drug-specific restriction Circulars/Notices, and structured ADR Safety Directives.
        """
        banned_docs: list[DiscoveredDocument] = []
        restriction_docs: list[DiscoveredDocument] = []
        adr_entries: list[dict[str, Any]] = []
        inaccessible: list[dict[str, str]] = []
        seen_urls: set[str] = set()

        def _extract_table_rows(html: str, page_url: str) -> list[tuple[list[str], str | None]]:
            soup = BeautifulSoup(html, "lxml")
            out: list[tuple[list[str], str | None]] = []
            for table in soup.find_all("table"):
                for tr in table.find_all("tr")[1:]:
                    cells = [collapse_whitespace(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
                    dl_url = None
                    for a in tr.find_all("a", href=True):
                        href = a["href"].strip()
                        if "download_file_division.jsp" in href or "common_download.jsp" in href or ".pdf" in href.lower():
                            dl_url = urljoin(page_url, href)
                            break
                    if cells:
                        out.append((cells, dl_url))
            return out

        def _make_doc(
            *,
            title: str,
            committee_code: str,
            committee_name: str,
            subdivision_name: str,
            date_raw: str,
            dl_url: str,
            page_url: str,
            size_text: str | None = None,
        ) -> DiscoveredDocument:
            pub_date = parse_date_to_iso(date_raw)
            meet_date = parse_date_to_iso(title) or pub_date
            year = int(meet_date[:4]) if meet_date and len(meet_date) >= 4 else None
            return DiscoveredDocument(
                title=title,
                committee_code=committee_code,
                committee_name=committee_name,
                subdivision_name=subdivision_name,
                meeting_date=meet_date,
                publication_date=pub_date,
                meeting_number=None,
                source_url=dl_url,
                source_page_url=page_url,
                pdf_size_text=size_text,
                year=year,
            )

        def _get_with_retry(client: httpx.Client, url: str) -> httpx.Response:
            last_exc: Exception | None = None
            for attempt in range(3):
                try:
                    return client.get(url)
                except Exception as exc:
                    last_exc = exc
                    time.sleep(0.8 * (attempt + 1))
            raise last_exc  # type: ignore[misc]

        with self._client() as client:
            # 1. Official CDSCO FDC & Master Banned/Restricted Lists (/en/Drugs/FDC/)
            try:
                resp = _get_with_retry(client, DEFAULT_CDSCO_BANNED_DRUGS_URL)
                if resp.status_code < 400:
                    for cells, dl_url in _extract_table_rows(resp.text, DEFAULT_CDSCO_BANNED_DRUGS_URL):
                        if not dl_url or dl_url in seen_urls or len(cells) < 2:
                            continue
                        title = cells[1]
                        low = title.lower()
                        date_raw = cells[2] if len(cells) > 2 else ""
                        size_txt = cells[4] if len(cells) > 4 else None

                        # Master Section 26A prohibited list + tabular FDC ban lists (2023, 2024, 2026)
                        is_tabular_ban = (
                            "list of drugs prohibited" in low
                            or ("list of" in low and ("prohibited" in low or "banned" in low) and "fdc" in low)
                        )
                        is_restricted_fdc = "restricted fdc" in low
                        is_unapproved_fdc_order = (
                            "unapproved" in low and ("meropenam" in low or "edta" in low or "marketing of unapproved fdc" in low)
                        )

                        if is_tabular_ban:
                            seen_urls.add(dl_url)
                            banned_docs.append(
                                _make_doc(
                                    title=title,
                                    committee_code="BANNED_DRUGS",
                                    committee_name="CDSCO Banned Drugs (Sec. 26A)",
                                    subdivision_name="Prohibited Drugs & FDCs List",
                                    date_raw=date_raw,
                                    dl_url=dl_url,
                                    page_url=DEFAULT_CDSCO_BANNED_DRUGS_URL,
                                    size_text=size_txt,
                                )
                            )
                        elif is_restricted_fdc or is_unapproved_fdc_order:
                            seen_urls.add(dl_url)
                            restriction_docs.append(
                                _make_doc(
                                    title=title,
                                    committee_code="REGULATORY_RESTRICTIONS",
                                    committee_name="CDSCO Regulatory Restrictions & Safety Alerts",
                                    subdivision_name="Restricted FDC List" if is_restricted_fdc else "Unapproved Drug Enforcement",
                                    date_raw=date_raw,
                                    dl_url=dl_url,
                                    page_url=DEFAULT_CDSCO_BANNED_DRUGS_URL,
                                    size_text=size_txt,
                                )
                            )
                else:
                    inaccessible.append({"url": DEFAULT_CDSCO_BANNED_DRUGS_URL, "error": f"HTTP {resp.status_code}"})
            except Exception as exc:
                logger.warning("Failed discovering CDSCO FDC banned lists: %s", exc)
                inaccessible.append({"url": DEFAULT_CDSCO_BANNED_DRUGS_URL, "error": str(exc)})

            time.sleep(self.request_delay)

            # 2. Official Gazette Notifications (/en/Notifications/Gazette-Notifications/)
            # Strictly capture statutory drug prohibitions, sale/pediatric/dosage/veterinary restrictions,
            # and Schedule H1 / H / G / K drug controls (skip bulk FDC Gazette PDFs already in tabular lists
            # and skip unrelated admin/analyst/bank notifications).
            bulk_fdc_dup_re = re.compile(
                r"prohibition\s+of\s+(?:16|156|14)\s+fdc|banning\s+of\s+14\s+fdc|"
                r"s\.o\.\s*4379\(e\)|s\.o\.\s*180\(e\)|s\.o\.\s*3284\(e\)|s\.o\.\s*3266\(e\)|"
                r"g\.s\.r\.?\s*82\(e\)|prohibition\s+of\s+certain\s+fdcs\s+appeared|"
                r"different\s+banks|government\s+analysts?|rule\s*43a|mdr\s*2017|"
                r"test\s+for\s+pyrogen|shelf\s+life|anganwadi|100\s*ml.*export|periodic\s+safety|"
                r"draft[_\s]+|animal\s+testing\s+ban|rapid\s+diagnostic\s+tests",
                flags=re.I,
            )
            ban_gazette_re = re.compile(
                r"\b(?:prohibit(?:ion|ing)?|ban(?:ning|ned)?)\b.*\b(?:drug|fdc|nimesulide|chlorpheniramine|phenylephrine|"
                r"chloramphenicol|nitrofuran|ketoprofen|aceclofenac|colistin|oxytocin|chenodeoxycholic|ursodeoxycholic|"
                r"antimicrobial|formulation|animal\s+use|section\s*26\s*a|sec\.?\s*26\s*a|section\s*10\s*a)\b|"
                r"\bnimesulide\s+above\s+100\s*mg\b",
                flags=re.I,
            )
            restriction_gazette_re = re.compile(
                r"restriction\s+of|restrict(?:ed|ing)\s+(?:sale|use|the\s+fixed)|"
                r"schedule\s*h1|schedule\s*g\b|schedule\s*h\b.*hydroquinone|"
                r"removal\s+of\s+syrup\s+exemption|no\s+advertisements\s+of\s+drugs|"
                r"revoke\s+of\s+fdc\s+banned|tamsulosin\s*\+\s*deflazacort|buclizine|"
                r"hydroxychloroquine.*schedule\s*h1|oxytocin.*(?:schedule\s*h1|prohibition|import)",
                flags=re.I,
            )
            try:
                resp = _get_with_retry(client, DEFAULT_CDSCO_GAZETTE_URL)
                if resp.status_code < 400:
                    for cells, dl_url in _extract_table_rows(resp.text, DEFAULT_CDSCO_GAZETTE_URL):
                        if not dl_url or dl_url in seen_urls or len(cells) < 2:
                            continue
                        title = cells[1]
                        if bulk_fdc_dup_re.search(title):
                            continue
                        date_raw = cells[2] if len(cells) > 2 else ""
                        size_txt = cells[4] if len(cells) > 4 else None

                        if restriction_gazette_re.search(title) and not re.search(
                            r"prohibition\s+of\s+(?:all\s+formulations|veterinary|colistin)|banning\s+of|banning\s+nimesulide",
                            title,
                            flags=re.I,
                        ):
                            seen_urls.add(dl_url)
                            subdiv = (
                                "Schedule Control"
                                if re.search(r"schedule\s*(?:h1|h\b|g\b|k\b)", title, flags=re.I)
                                else "Statutory Restriction (Gazette)"
                            )
                            restriction_docs.append(
                                _make_doc(
                                    title=title,
                                    committee_code="REGULATORY_RESTRICTIONS",
                                    committee_name="CDSCO Regulatory Restrictions & Safety Alerts",
                                    subdivision_name=subdiv,
                                    date_raw=date_raw,
                                    dl_url=dl_url,
                                    page_url=DEFAULT_CDSCO_GAZETTE_URL,
                                    size_text=size_txt,
                                )
                            )
                        elif ban_gazette_re.search(title):
                            seen_urls.add(dl_url)
                            banned_docs.append(
                                _make_doc(
                                    title=title,
                                    committee_code="BANNED_DRUGS",
                                    committee_name="CDSCO Banned Drugs (Sec. 26A)",
                                    subdivision_name="Gazette Prohibition Notice",
                                    date_raw=date_raw,
                                    dl_url=dl_url,
                                    page_url=DEFAULT_CDSCO_GAZETTE_URL,
                                    size_text=size_txt,
                                )
                            )
                else:
                    inaccessible.append({"url": DEFAULT_CDSCO_GAZETTE_URL, "error": f"HTTP {resp.status_code}"})
            except Exception as exc:
                logger.warning("Failed discovering CDSCO Gazette restrictions: %s", exc)
                inaccessible.append({"url": DEFAULT_CDSCO_GAZETTE_URL, "error": str(exc)})

            time.sleep(self.request_delay)

            # 3. Drug-specific Restriction & Cancellation Circulars / Public Notices
            circular_keep_re = re.compile(
                r"restriction\s+on\s+use\s+of\s+formulations|cancellation\s+of\s+permission\s+of\s+fdc|"
                r"strict\s+regulatory\s+control\s+over\s+the\s+manufacture|"
                r"indiscriminate\s+use\s+of\s+painkillers|rational\s+use\s+of\s+antibiotics|"
                r"safety\s+of\s+ranitidine|who\s+alert\s+on\s+falsified|"
                r"unapproved\s+drug\s+product|prohibits\s+to\s+import,\s*manufacture,\s*sale",
                flags=re.I,
            )
            for src_url, subdiv_label in (
                (DEFAULT_CDSCO_CIRCULARS_URL, "Regulatory Circular"),
                (DEFAULT_CDSCO_PUBLIC_NOTICES_URL, "Safety / Cancellation Notice"),
            ):
                try:
                    resp = _get_with_retry(client, src_url)
                    if resp.status_code < 400:
                        for cells, dl_url in _extract_table_rows(resp.text, src_url):
                            if not dl_url or dl_url in seen_urls or len(cells) < 2:
                                continue
                            title = cells[1]
                            if not circular_keep_re.search(title):
                                continue
                            seen_urls.add(dl_url)
                            restriction_docs.append(
                                _make_doc(
                                    title=title,
                                    committee_code="REGULATORY_RESTRICTIONS",
                                    committee_name="CDSCO Regulatory Restrictions & Safety Alerts",
                                    subdivision_name=subdiv_label,
                                    date_raw=cells[2] if len(cells) > 2 else "",
                                    dl_url=dl_url,
                                    page_url=src_url,
                                    size_text=cells[4] if len(cells) > 4 else None,
                                )
                            )
                except Exception as exc:
                    logger.warning("Failed discovering %s: %s", src_url, exc)
                    inaccessible.append({"url": src_url, "error": str(exc)})
                time.sleep(self.request_delay)

            # 4. Official CDSCO ADR Safety Signal & Prescribing Information Update Directives
            # Table columns: [S.no, Drug Name, ADR Detected, Release Date, Download Pdf, Pdf Size]
            try:
                resp = _get_with_retry(client, DEFAULT_CDSCO_ADR_URL)
                if resp.status_code < 400:
                    for cells, dl_url in _extract_table_rows(resp.text, DEFAULT_CDSCO_ADR_URL):
                        if len(cells) < 4:
                            continue
                        sno, drug_name, adr_detected, rel_date = cells[0], cells[1], cells[2], cells[3]
                        if not drug_name or drug_name.lower() in ("drug name", "s.no"):
                            continue
                        adr_entries.append(
                            {
                                "sno": sno,
                                "drug_name": drug_name,
                                "adr_detected": adr_detected,
                                "release_date": parse_date_to_iso(rel_date),
                                "release_date_raw": rel_date,
                                "source_url": dl_url or DEFAULT_CDSCO_ADR_URL,
                                "source_page_url": DEFAULT_CDSCO_ADR_URL,
                                "pdf_size_text": cells[5] if len(cells) > 5 else None,
                            }
                        )
                else:
                    inaccessible.append({"url": DEFAULT_CDSCO_ADR_URL, "error": f"HTTP {resp.status_code}"})
            except Exception as exc:
                logger.warning("Failed discovering CDSCO ADR safety directives: %s", exc)
                inaccessible.append({"url": DEFAULT_CDSCO_ADR_URL, "error": str(exc)})

        return {
            "banned_documents": banned_docs,
            "restriction_documents": restriction_docs,
            "adr_entries": adr_entries,
            "inaccessible_urls": inaccessible,
        }

    @staticmethod
    def clean_sugam_html_bytes(raw: bytes) -> str:
        """Decode SUGAM (cdscoonline.gov.in) JSP HTML and fix legacy Oracle/CP1252 mojibake sequences."""
        cleaned = raw
        replacements = (
            (b"\xde\xa1\x05", b""),
            (b"\xde\xa1", b""),
            (b"\xe2?\xa5", b">="),
            (b"\xe2?\xa4", b"<="),
            (b"\xe2?\x9d", b'"'),
            (b"\xe2?\x9c", b'"'),
            (b"\xe2?\x98", b"'"),
            (b"\xe2?\x99", b"'"),
            (b"\xe2?\xa6", b"..."),
            (b"\xe2?\x93", b"-"),
            (b"\xe2?\x94", b"-"),
            (b"\xe2?\xa2", b"-"),
            (b"\xc3\x82\xc2\xb2", b"2"),
            (b"\xc2\xb2", b"2"),
            (b"\xc3\xa2?\xc2\xa2", b"-"),
        )
        for src, dst in replacements:
            cleaned = cleaned.replace(src, dst)
        text = cleaned.decode("cp1252", errors="replace")
        # Fix common UTF-8-interpreted-as-Latin1 remnants
        text = text.replace("Ã¢?\x9d", '"').replace("Ã¢?Â¢", "-").replace("Â²", "2")
        # Strip stray C0 control characters (keep tab/newline/CR)
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    @staticmethod
    def parse_sugam_approved_drugs_html(
        html: str,
        source_url: str = DEFAULT_CDSCO_SUGAM_DRUGS_URL,
        source_page_url: str = DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL,
    ) -> dict[str, Any]:
        """Parse all approved drug rows from Drugs@CDSCO (/CDSCO/soam/drug_data.jsp)."""
        soup = BeautifulSoup(html, "lxml")
        entries: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, str]] = set()

        for tr in soup.find_all("tr"):
            tds = tr.find_all(["td", "th"])
            if len(tds) != 5:
                continue
            vals = [collapse_whitespace(td.get_text(" ", strip=True)) for td in tds]
            sno, drug_name, strength, indication, date_raw = vals
            low_sno = sno.lower()
            if not sno or low_sno in ("sr.no", "s.no", "sl.no") or drug_name.lower() == "drug name":
                continue
            if not drug_name:
                continue
            dedup_key = (sno, drug_name.lower(), date_raw.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            approval_date = parse_date_to_iso(date_raw)
            entries.append(
                {
                    "sno": sno,
                    "drug_name": drug_name,
                    "strength": strength,
                    "indication": indication,
                    "date_raw": date_raw,
                    "approval_date": approval_date,
                    "source_url": source_url,
                    "source_page_url": source_page_url,
                }
            )

        dates = [e["approval_date"] for e in entries if e.get("approval_date")]
        return {
            "entries": entries,
            "latest_date": max(dates) if dates else None,
            "oldest_date": min(dates) if dates else None,
            "source_url": source_url,
            "source_page_url": source_page_url,
        }

    def discover_sugam_approved_drugs(self, client: httpx.Client | None = None) -> dict[str, Any]:
        """Fetch and parse the official Drugs@CDSCO registry from cdscoonline.gov.in."""
        inaccessible: list[dict[str, str]] = []
        own_client = client is None
        http = client or self._client()
        try:
            last_exc: Exception | None = None
            resp: httpx.Response | None = None
            for attempt in range(3):
                try:
                    resp = http.get(DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL)
                    break
                except Exception as exc:
                    last_exc = exc
                    time.sleep(0.8 * (attempt + 1))
            if resp is None:
                raise last_exc or RuntimeError("Failed to fetch Drugs@CDSCO portal")
            if resp.status_code >= 400:
                inaccessible.append({"url": DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL, "error": f"HTTP {resp.status_code}"})
                return {"entries": [], "latest_date": None, "oldest_date": None, "inaccessible_urls": inaccessible}
            html = self.clean_sugam_html_bytes(resp.content)
            parsed = self.parse_sugam_approved_drugs_html(html)
            parsed["inaccessible_urls"] = inaccessible
            return parsed
        except Exception as exc:
            logger.warning("Failed discovering Drugs@CDSCO portal: %s", exc)
            inaccessible.append({"url": DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL, "error": str(exc)})
            return {"entries": [], "latest_date": None, "oldest_date": None, "inaccessible_urls": inaccessible}
        finally:
            if own_client:
                http.close()
