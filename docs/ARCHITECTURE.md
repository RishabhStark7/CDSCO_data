# CDSCO Regulatory Intelligence Engine — Architecture

## Core Pipeline

```text
CDSCO Website (cdsco.gov.in/opencms/opencms/en/Committees/)
       │
       ▼
Dynamic Committee & SEC Subdivision Discovery (scraper/discovery.py)
       │
       ▼
Polite Resumable PDF Downloader + SHA-256 Revision Tracker (scraper/downloader.py)
       │
       ▼
Hybrid PDF Parser: PyMuPDF + pdfplumber + Tesseract OCR (scraper/parser.py)
       │
       ▼
Structured Decision Extractor + Historical Reference Separator (scraper/extraction.py)
       │
       ▼
Normalized SQLite Database (%LOCALAPPDATA%\CDSCORegulatoryEngine\cdsco_intelligence.db)
  ├── 19+ Normalized Tables + Audit Trail (backend/database/)
  ├── SQLite FTS5 Virtual Tables with Sync Triggers
  └── 3 Data Provenance Layers (shared_verified / local_extracted / pending_review)
       │
       ├── Deterministic Single-Ingredient & Strict FDC Engine (backend/search/)
       ├── Local Ollama Grounded RAG Chatbot with Status Safeguards (backend/chatbot/)
       ├── GitHub Releases Verified Dataset Sync (backend/sync/)
       ├── Non-Blocking Startup Update Worker (backend/updates/)
       └── FastAPI REST API + Locally Bundled Dashboard (backend/main.py + frontend/)
```

## Key Regulatory Integrity Principles

1. **Strict FDC Exclusion**: Multi-ingredient queries (`A + B + C`) require every requested ingredient to be present in the composition. Partial combinations (`A + B`, `A alone`, `A + B + D`) are strictly excluded. Exact sets rank above +1 supersets and +multiple supersets.
2. **Duplicate & Ambiguity Protection**: Repeated ingredients (`A + B + B + C` or synonym duplicates) are never silently discarded — the engine flags them and asks for confirmation before normalizing.
3. **Committee Recommendation vs. Final Approval/Ban**: Committee classifications (`Approval Recommended`, `Prohibition Recommended`, etc.) are kept strictly separate from `final_regulatory_action` and `verified_regulatory_status` (default: `"Final regulatory status not independently verified."`).
4. **Historical Reference Separation**: Earlier SEC, DTAB, DCC, TC, or MDTAG citations inside a meeting's minutes are stored in `decision_references`, never misclassified as decisions taken in the current meeting.
5. **Local-First Privacy & Zero Paid APIs**: All search, extraction, exports, and optional local Ollama inference execute locally on Windows without paid cloud services or embedded tokens.
