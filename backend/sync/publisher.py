"""Dataset publisher workflow for generating verified snapshots, incremental updates, and manifest.json."""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import APP_VERSION, PARSER_VERSION
from backend.database.db import DatabaseManager
from backend.database.schema import SCHEMA_VERSION
from backend.drug_intelligence.dictionary import DICTIONARY_VERSION


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class DatasetPublisher:
    """Authorized publisher tool to package verified regulatory records for GitHub Releases.

    Ordinary users never run this or hold GitHub write tokens.
    """

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def export_payload(
        self,
        include_unverified: bool = False,
        since_timestamp: str | None = None,
    ) -> dict[str, Any]:
        with self.db.read_connection() as conn:
            doc_where = []
            doc_params: list[Any] = []
            if not include_unverified:
                doc_where.append("verification_status IN ('Verified', 'Manually Corrected')")
            if since_timestamp:
                doc_where.append("updated_at >= ?")
                doc_params.append(since_timestamp)
            where_sql = f"WHERE {' AND '.join(doc_where)}" if doc_where else ""

            docs = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT d.*, c.code AS committee_code, c.name AS committee_name,
                           s.name AS subdivision_name
                    FROM documents d
                    LEFT JOIN committees c ON c.id = d.committee_id
                    LEFT JOIN committee_subdivisions s ON s.id = d.subdivision_id
                    {where_sql}
                    ORDER BY d.id ASC
                    """,
                    doc_params,
                ).fetchall()
            ]
            doc_uid_by_id = {int(d["id"]): d["stable_uid"] for d in docs}

            dec_where = []
            dec_params: list[Any] = []
            if not include_unverified:
                dec_where.append("dec.verification_status IN ('Verified', 'Manually Corrected')")
            if since_timestamp:
                dec_where.append("dec.updated_at >= ?")
                dec_params.append(since_timestamp)
            dwhere_sql = f"WHERE {' AND '.join(dec_where)}" if dec_where else ""

            decisions = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT dec.*, c.code AS committee_code, doc.stable_uid AS document_uid
                    FROM decisions dec
                    LEFT JOIN committees c ON c.id = dec.committee_id
                    JOIN documents doc ON doc.id = dec.document_id
                    {dwhere_sql}
                    ORDER BY dec.id ASC
                    """,
                    dec_params,
                ).fetchall()
            ]

            for dec in decisions:
                did = int(dec["id"])
                ings = [
                    {
                        "canonical": ir["canonical_name"],
                        "is_salt_form": bool(ir["is_salt_form"]),
                        "base_moiety": ir["base_moiety_name"],
                        "raw": ir["raw_mention"],
                        "strength": ir["strength"],
                    }
                    for ir in conn.execute(
                        """
                        SELECT i.canonical_name, i.is_salt_form, b.canonical_name AS base_moiety_name,
                               di.raw_mention, di.strength
                        FROM decision_ingredients di
                        JOIN ingredients i ON i.id = di.ingredient_id
                        LEFT JOIN ingredients b ON b.id = i.base_moiety_id
                        WHERE di.decision_id = ?
                        """,
                        (did,),
                    ).fetchall()
                ]
                refs = [
                    {
                        "referenced_committee": rr["referenced_committee"],
                        "referenced_meeting_number": rr["referenced_meeting_number"],
                        "referenced_meeting_date": rr["referenced_meeting_date"],
                        "referenced_agenda": rr["referenced_agenda"],
                        "reference_excerpt": rr["reference_excerpt"],
                    }
                    for rr in conn.execute(
                        "SELECT * FROM decision_references WHERE decision_id = ?", (did,)
                    ).fetchall()
                ]
                dec["ingredients"] = ings
                dec["historical_references"] = refs
                dec.pop("local_pdf_path", None)

            for d in docs:
                d.pop("local_pdf_path", None)

            redirects = [
                dict(r)
                for r in conn.execute(
                    "SELECT old_stable_uid, target_drug_id, reason FROM drug_id_redirects"
                ).fetchall()
            ]

        return {
            "schema_version": SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "parser_version": PARSER_VERSION,
            "dictionary_version": DICTIONARY_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "documents": docs,
            "decisions": decisions,
            "drug_id_redirects": redirects,
            "document_count": len(docs),
            "decision_count": len(decisions),
            "known_limitations": [
                "Absence of records in this shared dataset does not establish non-approval or prohibition.",
                "Covers scraped CDSCO committee minutes, approved new drug lists, and Section 26A/restriction notices.",
            ],
        }

    def build_snapshot_release(
        self,
        output_dir: Path | str,
        version: str = "v1",
        include_unverified: bool = True,
        release_base_url: str = "",
    ) -> dict[str, Any]:
        """Build `snapshots/cdsco_snapshot_<version>.zip` and update `manifest.json`."""
        out = Path(output_dir)
        snap_dir = out / "snapshots"
        upd_dir = out / "updates"
        snap_dir.mkdir(parents=True, exist_ok=True)
        upd_dir.mkdir(parents=True, exist_ok=True)

        payload = self.export_payload(include_unverified=include_unverified)
        payload["dataset_version"] = version
        payload["package_type"] = "snapshot"

        zip_name = f"cdsco_snapshot_{version}.zip"
        zip_path = snap_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("records.json", json.dumps(payload, indent=2, ensure_ascii=False))
            zf.writestr(
                "metadata.json",
                json.dumps(
                    {
                        "package_type": "snapshot",
                        "version": version,
                        "schema_version": SCHEMA_VERSION,
                        "document_count": payload["document_count"],
                        "decision_count": payload["decision_count"],
                        "generated_at": payload["generated_at"],
                    },
                    indent=2,
                ),
            )

        sha = _sha256_file(zip_path)
        manifest_path = out / "manifest.json"
        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.exists()
            else {"updates": []}
        )
        manifest.update(
            {
                "latest_version": version,
                "schema_version": SCHEMA_VERSION,
                "app_version": APP_VERSION,
                "parser_version": PARSER_VERSION,
                "dictionary_version": DICTIONARY_VERSION,
                "updated_at": payload["generated_at"],
                "snapshot": {
                    "version": version,
                    "filename": zip_name,
                    "relative_path": f"snapshots/{zip_name}",
                    "url": f"{release_base_url.rstrip('/')}/{zip_name}" if release_base_url else f"snapshots/{zip_name}",
                    "sha256": sha,
                    "size_bytes": zip_path.stat().st_size,
                    "document_count": payload["document_count"],
                    "decision_count": payload["decision_count"],
                },
            }
        )
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {"manifest_path": str(manifest_path), "zip_path": str(zip_path), "sha256": sha, "manifest": manifest}

    def build_incremental_update(
        self,
        output_dir: Path | str,
        seq: int,
        version: str,
        since_timestamp: str | None = None,
        include_unverified: bool = True,
        release_base_url: str = "",
    ) -> dict[str, Any]:
        """Build `updates/update_000001.zip` incremental delta package and register it in `manifest.json`."""
        out = Path(output_dir)
        upd_dir = out / "updates"
        upd_dir.mkdir(parents=True, exist_ok=True)

        payload = self.export_payload(
            include_unverified=include_unverified, since_timestamp=since_timestamp
        )
        payload["dataset_version"] = version
        payload["package_type"] = "incremental"
        payload["seq"] = seq

        zip_name = f"update_{seq:06d}.zip"
        zip_path = upd_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("records.json", json.dumps(payload, indent=2, ensure_ascii=False))
            zf.writestr(
                "metadata.json",
                json.dumps(
                    {
                        "package_type": "incremental",
                        "seq": seq,
                        "version": version,
                        "schema_version": SCHEMA_VERSION,
                        "document_count": payload["document_count"],
                        "decision_count": payload["decision_count"],
                        "generated_at": payload["generated_at"],
                    },
                    indent=2,
                ),
            )

        sha = _sha256_file(zip_path)
        manifest_path = out / "manifest.json"
        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.exists()
            else {"updates": []}
        )
        updates_list = [u for u in manifest.get("updates", []) if int(u.get("seq", -1)) != seq]
        updates_list.append(
            {
                "seq": seq,
                "version": version,
                "filename": zip_name,
                "relative_path": f"updates/{zip_name}",
                "url": f"{release_base_url.rstrip('/')}/{zip_name}" if release_base_url else f"updates/{zip_name}",
                "sha256": sha,
                "size_bytes": zip_path.stat().st_size,
                "document_count": payload["document_count"],
                "decision_count": payload["decision_count"],
                "generated_at": payload["generated_at"],
            }
        )
        updates_list.sort(key=lambda x: int(x["seq"]))
        manifest["updates"] = updates_list
        manifest["latest_version"] = version
        manifest["updated_at"] = payload["generated_at"]
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {"manifest_path": str(manifest_path), "zip_path": str(zip_path), "sha256": sha, "manifest": manifest}
