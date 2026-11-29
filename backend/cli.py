"""CLI helper for setup.bat, update.bat, and dataset publisher operations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.chatbot.ollama_client import OllamaClient
from backend.config import (
    PROJECT_ROOT,
    get_app_data_dir,
    get_db_path,
    get_logs_dir,
    get_pdf_dir,
    get_sync_dir,
    get_tesseract_cmd,
)
from backend.database.db import DatabaseManager
from backend.sync.publisher import DatasetPublisher
from backend.updates.worker import UpdateWorker


def cmd_init(args: argparse.Namespace) -> int:
    app_dir = get_app_data_dir()
    pdf_dir = get_pdf_dir()
    sync_dir = get_sync_dir()
    logs_dir = get_logs_dir()
    db_path = get_db_path()

    db = DatabaseManager(db_path)
    db.initialize()

    sample_results = []
    if not args.skip_samples:
        worker = UpdateWorker(db)
        sample_results = worker.ingest_sample_pdfs()

    tess = get_tesseract_cmd()
    ollama = OllamaClient().health()

    print("=== CDSCO Regulatory Intelligence Engine — Setup Validation ===")
    print(f"Application Data Dir : {app_dir}")
    print(f"SQLite Database      : {db_path}")
    print(f"PDF Archive Dir      : {pdf_dir}")
    print(f"Sync Packages Dir    : {sync_dir}")
    print(f"Logs Dir             : {logs_dir}")
    print(f"Tesseract OCR        : {'FOUND (' + tess + ')' if tess else 'NOT FOUND (optional; needed only for scanned PDFs)'}")
    print(f"Local Ollama AI      : {'RUNNING (' + ollama['configured_model'] + ')' if ollama['available'] else 'NOT RUNNING (optional; deterministic search fully operational)'}")
    if sample_results:
        total_dec = sum(r.get("decisions_extracted", 0) for r in sample_results)
        print(f"Sample PDFs Indexed  : {len(sample_results)} documents, {total_dec} decisions")
    print("Setup completed successfully.")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    db = DatabaseManager(get_db_path())
    db.initialize()
    worker = UpdateWorker(db)

    committees = [c.strip().upper() for c in args.committees.split(",")] if args.committees else None
    result = worker.run_sync_and_scrape_blocking(
        run_sync=not args.no_sync,
        run_scrape=not args.no_scrape,
        committee_codes=committees,
        max_new_docs=args.max_docs,
    )
    print("=== CDSCO Update Summary ===")
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("status") in ("completed", "offline") else 1


def cmd_extract_pending(args: argparse.Namespace) -> int:
    db = DatabaseManager(get_db_path())
    db.initialize()
    worker = UpdateWorker(db)
    committees = [c.strip().upper() for c in args.committees.split(",")] if args.committees else None
    summary = worker.process_discovered_documents(
        committee_codes=committees,
        limit=args.limit,
        year=args.year,
        subdivision=args.subdivision,
    )
    print("=== CDSCO Batch Extraction Summary ===")
    print(json.dumps(summary, indent=2))
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    db = DatabaseManager(get_db_path())
    db.initialize()
    pub = DatasetPublisher(db)
    out_dir = Path(args.output_dir) if args.output_dir else (PROJECT_ROOT / "data-releases")
    if args.type == "incremental":
        res = pub.build_incremental_update(
            output_dir=out_dir,
            seq=args.seq,
            version=args.version,
            include_unverified=args.include_local,
            release_base_url=args.base_url,
        )
    else:
        res = pub.build_snapshot_release(
            output_dir=out_dir,
            version=args.version,
            include_unverified=args.include_local,
            release_base_url=args.base_url,
        )
    print(json.dumps(res, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="CDSCO Regulatory Intelligence Engine CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize directories, SQLite schema, and validate tools")
    p_init.add_argument("--skip-samples", action="store_true", help="Skip indexing bundled sample PDFs")
    p_init.set_defaults(func=cmd_init)

    p_upd = sub.add_parser("update", help="Synchronize shared dataset and check CDSCO for new PDFs")
    p_upd.add_argument("--no-sync", action="store_true", help="Skip GitHub Releases sync")
    p_upd.add_argument("--no-scrape", action="store_true", help="Skip live CDSCO discovery/download")
    p_upd.add_argument("--committees", type=str, default=None, help="Comma-separated committee codes e.g. SEC,DTAB,TC")
    p_upd.add_argument("--max-docs", type=int, default=0, help="Max new PDFs to download (0 = all pending/new)")
    p_upd.set_defaults(func=cmd_update)

    p_ext = sub.add_parser("extract-pending", help="Download and extract already-discovered CDSCO PDFs from SQLite")
    p_ext.add_argument("--committees", type=str, default=None, help="Comma-separated committee codes e.g. SEC,DTAB,TC")
    p_ext.add_argument("--year", type=str, default=None, help="Filter by meeting year e.g. 2024")
    p_ext.add_argument("--subdivision", type=str, default=None, help="Filter by subdivision/title keyword e.g. Neurology")
    p_ext.add_argument("--limit", type=int, default=50, help="Number of discovered PDFs to download and extract")
    p_ext.set_defaults(func=cmd_extract_pending)

    p_pub = sub.add_parser("publish", help="Build verified snapshot or incremental release package for GitHub Releases")
    p_pub.add_argument("--type", choices=["snapshot", "incremental"], default="snapshot")
    p_pub.add_argument("--version", default="v1")
    p_pub.add_argument("--seq", type=int, default=1)
    p_pub.add_argument("--include-local", action="store_true")
    p_pub.add_argument("--base-url", default="")
    p_pub.add_argument("--output-dir", default=None)
    p_pub.set_defaults(func=cmd_publish)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
