"""Hybrid PDF parser using PyMuPDF, pdfplumber, and Tesseract OCR fallback."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
import pdfplumber

from backend.config import get_tesseract_cmd

logger = logging.getLogger(__name__)


@dataclass
class ParsedPage:
    page_number: int  # 1-based
    text: str
    tables: list[list[list[str]]] = field(default_factory=list)
    used_ocr: bool = False


@dataclass
class ParsedPDF:
    file_path: Path
    file_sha256: str
    file_size_bytes: int
    page_count: int
    pages: list[ParsedPage]
    is_scanned: bool
    ocr_pages: list[int] = field(default_factory=list)
    ocr_available: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _ocr_page_image(fitz_page: Any, tesseract_cmd: str) -> str:
    """Render a PyMuPDF page to PNG in memory and run Tesseract OCR."""
    import io
    import pytesseract
    from PIL import Image

    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    pix = fitz_page.get_pixmap(dpi=250)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    text = pytesseract.image_to_string(img, lang="eng")
    return text or ""


def parse_pdf(pdf_path: Path | str, enable_ocr: bool = True) -> ParsedPDF:
    """Parse a CDSCO PDF extracting digital text, structured tables, and OCR for scanned pages."""
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    file_sha256 = compute_file_sha256(path)
    file_size = path.stat().st_size
    tesseract_cmd = get_tesseract_cmd() if enable_ocr else None
    ocr_available = bool(tesseract_cmd)

    pages: list[ParsedPage] = []
    ocr_pages: list[int] = []
    warnings: list[str] = []

    fitz_doc = pymupdf.open(str(path))
    try:
        plumber_tables_by_page: dict[int, list[list[list[str]]]] = {}
        try:
            with pdfplumber.open(str(path)) as plumber_doc:
                for idx, p_page in enumerate(plumber_doc.pages, start=1):
                    raw_tables = p_page.extract_tables() or []
                    cleaned_tables: list[list[list[str]]] = []
                    for tbl in raw_tables:
                        cleaned_rows = [
                            [(cell or "").strip() for cell in row]
                            for row in tbl
                            if row and any((c or "").strip() for c in row)
                        ]
                        if cleaned_rows:
                            cleaned_tables.append(cleaned_rows)
                    plumber_tables_by_page[idx] = cleaned_tables
        except Exception as exc:
            warnings.append(f"pdfplumber table extraction warning: {exc}")

        for idx in range(len(fitz_doc)):
            pnum = idx + 1
            fpage = fitz_doc[idx]
            text = (fpage.get_text("text") or "").strip()
            used_ocr = False

            # Detect scanned / image-only page (like cover letters or scanned minutes)
            if len(text) < 40:
                if tesseract_cmd:
                    try:
                        ocr_text = _ocr_page_image(fpage, tesseract_cmd).strip()
                        if len(ocr_text) > len(text):
                            text = ocr_text
                            used_ocr = True
                            ocr_pages.append(pnum)
                    except Exception as exc:
                        warnings.append(f"OCR failed on page {pnum}: {exc}")
                else:
                    warnings.append(
                        f"Page {pnum} appears scanned/image-based, but Tesseract OCR is not available."
                    )

            pages.append(
                ParsedPage(
                    page_number=pnum,
                    text=text,
                    tables=plumber_tables_by_page.get(pnum, []),
                    used_ocr=used_ocr,
                )
            )
    finally:
        fitz_doc.close()

    is_scanned = len(ocr_pages) > 0 and (len(ocr_pages) >= max(1, len(pages) // 2))
    return ParsedPDF(
        file_path=path,
        file_sha256=file_sha256,
        file_size_bytes=file_size,
        page_count=len(pages),
        pages=pages,
        is_scanned=is_scanned,
        ocr_pages=ocr_pages,
        ocr_available=ocr_available,
        warnings=warnings,
    )
