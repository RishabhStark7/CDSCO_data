"""Run non-destructive CDSCO RegIntel V3 migration:
backup, validated dictionary seeding, manufacturer cleanup, historical extraction recovery,
V3 canonicalization, Drug ID redirects, and FTS5 rebuild.

Usage:
    python scripts/migrate_v3_intelligent_search.py [--no-backup] [--db PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.database.db import DatabaseManager
from backend.database.migrations import run_v3_upgrade_migration


def main() -> None:
    parser = argparse.ArgumentParser(description="Non-destructive V3 migration, cleanup & data recovery.")
    parser.add_argument("--db", type=str, default=None, help="Path to SQLite database")
    parser.add_argument("--no-backup", action="store_true", help="Skip pre-migration backup")
    parser.add_argument("--no-fts", action="store_true", help="Skip FTS5 rebuild")
    parser.add_argument("--max-pdf", type=int, default=80, help="Max targeted PDF coordinate reconstructions")
    args = parser.parse_args()

    db = DatabaseManager(db_path=args.db)
    report = run_v3_upgrade_migration(
        db,
        create_backup=not args.no_backup,
        rebuild_fts=not args.no_fts,
        max_pdf_reconstructions=args.max_pdf,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
