"""Run non-destructive v2 Drug-Centric migration & full backfill on the local CDSCO SQLite DB.

Usage:
    python scripts/migrate_v2_drug_centric.py [--no-backup] [--db PATH]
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
from backend.database.migrations import backfill_drug_centric_layer


def main() -> None:
    parser = argparse.ArgumentParser(description="Non-destructive v2 drug-centric migration & backfill.")
    parser.add_argument("--db", type=str, default=None, help="Path to SQLite database (defaults to active app DB)")
    parser.add_argument("--no-backup", action="store_true", help="Skip pre-migration backup")
    parser.add_argument("--no-fts", action="store_true", help="Skip FTS5 rebuild")
    args = parser.parse_args()

    db = DatabaseManager(db_path=args.db)
    report = backfill_drug_centric_layer(
        db,
        create_backup=not args.no_backup,
        rebuild_fts=not args.no_fts,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
