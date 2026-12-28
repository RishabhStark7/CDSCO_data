"""Application configuration, directory paths, and regulatory constants."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "CDSCO Regulatory Intelligence Engine"
APP_VERSION = "4.0.0"
PARSER_VERSION = "4.0.0"

# Project root (code repository, read-only friendly when packaged)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
SAMPLE_PDFS_DIR = PROJECT_ROOT / "sample_pdfs"

# Default GitHub repository for shared verified dataset releases
DEFAULT_GITHUB_REPO = os.environ.get("CDSCO_GITHUB_REPO", "RishabhStark7/CDSCO_data")
DEFAULT_CDSCO_BASE_URL = "https://cdsco.gov.in"
DEFAULT_CDSCO_COMMITTEES_URL = "https://cdsco.gov.in/opencms/opencms/en/Committees/"
DEFAULT_CDSCO_APPROVED_DRUGS_URL = "https://cdsco.gov.in/opencms/opencms/en/Approval_new/Approved-New-Drugs/"
DEFAULT_CDSCO_SUGAM_DRUGS_URL = "https://cdscoonline.gov.in/CDSCO/Drugs"
DEFAULT_CDSCO_SUGAM_DRUGS_DATA_URL = "https://cdscoonline.gov.in/CDSCO/soam/drug_data.jsp"
DEFAULT_CDSCO_FDC_MARKETING_APPROVALS_URL = "https://cdsco.gov.in/opencms/opencms/en/Approval_new/FDC-New-Drugs-Marketing/"
DEFAULT_CDSCO_RDNA_APPROVALS_PDF_URL = "https://cdsco.gov.in/opencms/opencms/system/modules/CDSCO.WEB/elements/download_file_division.jsp?num_id=MTQ5NTg="
DEFAULT_CDSCO_DCC_DTAB_URL = "https://cdsco.gov.in/opencms/opencms/en/dcc-dtab-committee"
DEFAULT_CDSCO_BANNED_DRUGS_URL = "https://cdsco.gov.in/opencms/opencms/en/Drugs/FDC/"
DEFAULT_CDSCO_GAZETTE_URL = "https://cdsco.gov.in/opencms/opencms/en/Notifications/Gazette-Notifications/"
DEFAULT_CDSCO_ADR_URL = "https://cdsco.gov.in/opencms/opencms/en/Notifications/Adverse-Drug-Reaction-related-Notifications/"
DEFAULT_CDSCO_CIRCULARS_URL = "https://cdsco.gov.in/opencms/opencms/en/Notifications/Circulars/"
DEFAULT_CDSCO_PUBLIC_NOTICES_URL = "https://cdsco.gov.in/opencms/opencms/en/Notifications/Public-Notices/"

# Default local Ollama settings
DEFAULT_OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
DEFAULT_OLLAMA_MODEL = os.environ.get("CDSCO_OLLAMA_MODEL", "qwen2.5:1.5b")

# Default regulatory status message when final status is not independently verified
DEFAULT_UNVERIFIED_STATUS_TEXT = "Final regulatory status not independently verified."

# Controlled regulatory classifications (Section 6)
CONTROLLED_CLASSIFICATIONS: tuple[str, ...] = (
    "Approval Recommended",
    "Permission Recommended",
    "Not Recommended",
    "Deferred",
    "Additional Data Requested",
    "Revised Protocol Requested",
    "Clinical Trial Recommended",
    "Clinical Trial Not Recommended",
    "Package Insert Update Recommended",
    "Indication Expansion Recommended",
    "Prohibition Recommended",
    "Banned / Prohibited (Sec. 26A)",
    "Restricted / Regulated",
    "Safety / ADR Label Update",
    "Regulatory Amendment Recommended",
    "Further Review Required",
    "Referred to Another Committee",
    "Under Deliberation",
    "Other",
    "Unclear",
)

# Standard CDSCO committee definitions (additional committees discovered dynamically)
CORE_COMMITTEES: list[dict[str, str]] = [
    {
        "code": "SEC",
        "name": "Subject Expert Committee (SEC)",
        "url_path": "/opencms/opencms/en/Committees/SEC/",
        "description": "Therapeutic-area Subject Expert Committees evaluating clinical trials, new drugs, FDCs, and post-approval changes.",
    },
    {
        "code": "DTAB",
        "name": "Drugs Technical Advisory Board (DTAB)",
        "url_path": "/opencms/opencms/en/Committees/DTAB/",
        "description": "Statutory technical advisory board advising Central and State Governments on technical matters under the Drugs and Cosmetics Act.",
    },
    {
        "code": "DCC",
        "name": "Drugs Consultative Committee (DCC)",
        "url_path": "/opencms/opencms/en/Committees/DCC/",
        "description": "Statutory advisory committee for securing uniformity throughout India in the administration of the Drugs and Cosmetics Act.",
    },
    {
        "code": "TC",
        "name": "Technical Committee",
        "url_path": "/opencms/opencms/en/Committees/Technical-Committee/",
        "description": "Technical Committee chaired by DGHS supervising clinical trials on New Chemical Entities and escalated SEC proposals.",
    },
    {
        "code": "APEX",
        "name": "Apex Committee",
        "url_path": "/opencms/opencms/en/Committees/Apex-Committee/",
        "description": "Apex Committee chaired by Secretary, MoHFW overseeing clinical trials and Technical Committee recommendations.",
    },
    {
        "code": "IND",
        "name": "IND Committee",
        "url_path": "/opencms/opencms/en/Committees/IND/",
        "description": "Investigational New Drug (IND) Committee evaluating novel chemical and biological entities developed in India.",
    },
    {
        "code": "NDAC",
        "name": "New Drug Advisory Committee (NDAC)",
        "url_path": "/opencms/opencms/en/Committees/NDAC/",
        "description": "Historical New Drug Advisory Committee (predecessor to SEC).",
    },
    {
        "code": "APPROVED_DRUGS",
        "name": "CDSCO Approved New Drugs",
        "url_path": "/opencms/opencms/en/Approval_new/Approved-New-Drugs/",
        "description": "Official CDSCO New Drugs Division yearly lists of approved single salts and fixed-dose combinations (FDCs).",
    },
    {
        "code": "BANNED_DRUGS",
        "name": "CDSCO Banned Drugs (Sec. 26A)",
        "url_path": "/opencms/opencms/en/Drugs/FDC/",
        "description": "Official CDSCO / MoHFW Gazette Notifications prohibiting manufacture, sale, and distribution of single drugs and FDCs under Section 26A / 10A.",
    },
    {
        "code": "REGULATORY_RESTRICTIONS",
        "name": "CDSCO Regulatory Restrictions & Safety Alerts",
        "url_path": "/opencms/opencms/en/Notifications/Gazette-Notifications/",
        "description": "Official CDSCO restricted FDCs, Schedule H1/H/G/K sale controls, pediatric/dosage restrictions, cancellations, and ADR safety label-update directives.",
    },
]


def get_app_data_dir() -> Path:
    """Return user-writable application-data directory.

    On Windows, prefers %LOCALAPPDATA%\\CDSCORegulatoryEngine\\.
    Overrideable via CDSCO_DATA_DIR environment variable (useful for testing).
    """
    override = os.environ.get("CDSCO_DATA_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            base = Path(local_app_data) / "CDSCORegulatoryEngine"
        else:
            base = Path.home() / "AppData" / "Local" / "CDSCORegulatoryEngine"
    else:
        base = Path.home() / ".local" / "share" / "CDSCORegulatoryEngine"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_db_path() -> Path:
    """Return path to the primary SQLite database."""
    override = os.environ.get("CDSCO_DB_PATH")
    if override:
        p = Path(override)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return get_app_data_dir() / "cdsco_intelligence.db"


def get_pdf_dir() -> Path:
    """Return directory for downloaded CDSCO PDFs."""
    d = get_app_data_dir() / "pdfs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_sync_dir() -> Path:
    """Return directory for downloaded shared dataset packages."""
    d = get_app_data_dir() / "sync_packages"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_logs_dir() -> Path:
    """Return directory for application logs."""
    d = get_app_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_tesseract_cmd() -> str | None:
    """Locate Tesseract OCR executable if available on the machine."""
    env_cmd = os.environ.get("TESSERACT_CMD")
    if env_cmd and Path(env_cmd).exists():
        return env_cmd
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        str(Path.home() / "AppData" / "Local" / "Programs" / "Tesseract-OCR" / "tesseract.exe"),
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return None
