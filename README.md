# CDSCO Regulatory Intelligence Engine

A complete, **local-first Windows pharmaceutical regulatory intelligence platform** for Indian Central Drugs Standard Control Organisation (CDSCO) committee records (SEC, DTAB, DCC, Technical Committee, Apex Committee, IND, NDAC, and dynamically discovered committees).

Built with **Python + FastAPI**, **SQLite + FTS5 + RapidFuzz**, **PyMuPDF + pdfplumber + Tesseract OCR**, **local Ollama AI**, **pandas + openpyxl**, and a **locally bundled HTML5/CSS/JS dashboard** — operating with **zero paid APIs and zero cloud subscriptions**.

---

## Core Capabilities

- **Dynamic CDSCO Discovery & Historical Coverage**: Discovers all regulatory committees and SEC therapeutic subdivisions dynamically from `cdsco.gov.in`, tracking coverage by committee, subdivision, and year while transparently reporting inaccessible sources.
- **Multi-Format PDF Extraction**: Parses SEC recommendation tables (including division sub-headers), Technical Committee multi-page tables (skipping attendee lists), DTAB/DCC agenda-wise minutes, and mixed text/scanned PDFs with Tesseract OCR.
- **Historical Reference Separation**: Extracts citations to earlier SEC, DTAB, DCC, Technical Committee, or MDTAG meetings into `decision_references` so prior recommendations are never misclassified as current decisions.
- **Regulatory Status Safeguards**: Uses 17 controlled classifications and maintains separate fields for committee recommendation vs. `final_regulatory_action` and `verified_regulatory_status` (`"Final regulatory status not independently verified."`). Committee recommendations are never automatically treated as final approvals or legally effective bans.
- **Ingredient Normalization & Strict FDC Search**:
  - Single-ingredient search returns 4 ranked categories (Exact Single Ingredient, FDCs Containing Ingredient, Validated Synonyms, Related Chemical/Salt Forms).
  - Strict FDC search (`A + B + C`, `A, B, C`, or dictionary longest-match space-separated queries) **strictly excludes partial combinations**, ranks Exact > +1 Superset > +Multiple Supersets, and requires user confirmation for duplicate or ambiguous inputs.
- **External Web Search Fallback**: Standard browser links for **Search Google**, **Search CDSCO Website** (`site:cdsco.gov.in` preserving all requested ingredients), and **Search Official Regulatory Documents** — zero API keys, zero scraping.
- **Local Grounded AI Chatbot (Ollama)**: Retrieval-augmented chatbot strictly backed by the deterministic search engine with citations, original PDF links, and full graceful fallback when Ollama is not installed or running.
- **Shared Verified Dataset Sync (GitHub Releases)**: Synchronizes SHA-256 verified snapshot and incremental ZIP updates while keeping shared verified data, local unpublished discoveries, and user preferences cleanly separated.
- **Automatic Background Startup Updates & Offline Mode**: Opens the dashboard immediately using local SQLite data while checking for shared updates and new CDSCO PDFs in the background; gracefully enters offline mode when disconnected.
- **Data Quality Review Queue & Audit-Logged Corrections**: Flags low-confidence records, allows manual edits while preserving original extracted values in `decision_corrections`, and supports Excel (`.xlsx`) and CSV exports with exact recommendations and source PDF URLs.

---

## Quick Start (Windows — No Admin Privileges Required)

1. Clone the repository:
   ```bat
   git clone https://github.com/RishabhStark7/CDSCO_data.git
   cd CDSCO_data
   ```
2. Run one-time setup (creates `.venv`, installs dependencies, initializes `%LOCALAPPDATA%\CDSCORegulatoryEngine\cdsco_intelligence.db`, indexes supplied official sample PDFs, and validates local tools):
   ```bat
   setup.bat
   ```
3. Launch the local dashboard at **http://localhost:8000**:
   ```bat
   run.bat
   ```
4. Run a manual CLI update at any time:
   ```bat
   update.bat
   ```

---

## Optional Tools

- **Tesseract OCR** (for scanned CDSCO PDFs / cover letters): Install from UB-Mannheim Windows installer (`C:\Program Files\Tesseract-OCR\tesseract.exe`). Auto-detected.
- **Ollama** (for local AI chatbot synthesis): Install from https://ollama.com/download and pull any free local model (e.g. `ollama pull llama3.1:8b`). The application remains 100% functional without Ollama.

---

## Testing

```bat
set PYTHONPATH=%CD%
.venv\Scripts\pytest.exe -v
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/PUBLISHER_WORKFLOW.md](docs/PUBLISHER_WORKFLOW.md), and [docs/PACKAGING.md](docs/PACKAGING.md) for detailed guides.
