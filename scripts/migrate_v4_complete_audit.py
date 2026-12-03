"""CDSCO RegIntel V4 Complete Historical Audit, Reconciliation & Rollback CLI.

Usage:
    python scripts/migrate_v4_complete_audit.py --phase all
    python scripts/migrate_v4_complete_audit.py --phase pdf --workers 4 --batch-size 80
    python scripts/migrate_v4_complete_audit.py --phase reconcile
    python scripts/migrate_v4_complete_audit.py --rollback <backup_db_path>
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import get_db_path
from backend.database.db import DatabaseManager
from backend.drug_intelligence.v4_audit_engine import run_full_historical_pdf_audit
from backend.drug_intelligence.v4_reconciler import run_v4_reconciliation


def rollback_from_backup(backup_path: Path, target_db: Path) -> None:
    """Safely restore SQLite database from a consistent SQLite backup using online backup API."""
    if not backup_path.exists():
        raise FileNotFoundError(f"Backup database not found: {backup_path}")
    src = sqlite3.connect(str(backup_path))
    try:
        ic = src.execute("PRAGMA integrity_check").fetchone()[0]
        if ic != "ok":
            raise RuntimeError(f"Backup integrity check failed: {ic}")
        dst = sqlite3.connect(str(target_db))
        try:
            src.backup(dst)
            dst.commit()
            dic = dst.execute("PRAGMA integrity_check").fetchone()[0]
            if dic != "ok":
                raise RuntimeError(f"Restored DB integrity check failed: {dic}")
        finally:
            dst.close()
    finally:
        src.close()
    print(f"Rollback completed and verified (PRAGMA integrity_check = ok) from: {backup_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="CDSCO RegIntel V4 Complete Historical Audit & Reconciliation")
    parser.add_argument("--phase", choices=["pdf", "reconcile", "all"], default="all")
    parser.add_argument("--force", action="store_true", help="Re-audit already completed PDFs")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=80)
    parser.add_argument("--limit-docs", type=int, default=None)
    parser.add_argument("--db-path", type=str, default=None)
    parser.add_argument("--rollback", type=str, default=None, help="Restore target DB from backup path")
    parser.add_argument("--out-json", type=str, default=None)
    args = parser.parse_args()

    db_path = Path(args.db_path) if args.db_path else get_db_path()
    if args.rollback:
        rollback_from_backup(Path(args.rollback), db_path)
        return 0

    db = DatabaseManager(db_path)
    result: dict = {"db_path": str(db_path)}

    if args.phase in ("pdf", "all"):
        print(f"=== V4 Phase 1: Full Historical PDF Extraction Audit ({db_path}) ===", flush=True)
        result["pdf_audit"] = run_full_historical_pdf_audit(
            db,
            force=args.force,
            batch_size=args.batch_size,
            max_workers=args.workers,
            limit_docs=args.limit_docs,
        )

    if args.phase in ("reconcile", "all"):
        print(f"=== V4 Phase 2: Complete Entity, Component-Role & Scope Reconciliation ===", flush=True)
        result["reconciliation"] = run_v4_reconciliation(db)

    if args.out_json:
        out_p = Path(args.out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Saved V4 audit summary to {out_p}", flush=True)

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
