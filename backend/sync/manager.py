"""Shared verified dataset synchronization consumer via GitHub Releases or local manifest."""

from __future__ import annotations

import hashlib
import json
import logging
import ssl
import zipfile
from pathlib import Path
from typing import Any

import httpx

from backend.config import DEFAULT_GITHUB_REPO, get_sync_dir
from backend.database.db import DatabaseManager
from backend.database.repository import RegulatoryRepository
from backend.database.schema import SCHEMA_VERSION

logger = logging.getLogger(__name__)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SyncManager:
    """Downloads, verifies SHA-256 checksums, and applies shared verified dataset packages transactionally."""

    def __init__(self, db: DatabaseManager, github_repo: str | None = None) -> None:
        self.db = db
        self.repo = RegulatoryRepository(db)
        self.github_repo = github_repo or self._load_repo_pref()
        self.sync_dir = get_sync_dir()

    def _load_repo_pref(self) -> str:
        with self.db.read_connection() as conn:
            row = conn.execute(
                "SELECT value FROM user_preferences WHERE key = 'github_repo'"
            ).fetchone()
            return row["value"] if row else DEFAULT_GITHUB_REPO

    def get_local_version_state(self) -> dict[str, Any]:
        with self.db.read_connection() as conn:
            row = conn.execute(
                "SELECT * FROM database_versions ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row:
                return dict(row)
        return {
            "schema_version": SCHEMA_VERSION,
            "shared_dataset_version": None,
            "last_incremental_seq": 0,
        }

    def fetch_github_manifest(self) -> tuple[dict[str, Any] | None, str]:
        """Fetch latest published manifest.json from GitHub Releases (public read, zero tokens)."""
        api_url = f"https://api.github.com/repos/{self.github_repo}/releases/latest"
        try:
            with httpx.Client(
                timeout=15.0,
                follow_redirects=True,
                verify=ssl.create_default_context(),
                headers={"Accept": "application/vnd.github+json", "User-Agent": "CDSCO-RegIntel/1.0"},
            ) as client:
                resp = client.get(api_url)
                if resp.status_code == 404:
                    return None, "No published shared dataset release found on GitHub yet."
                if resp.status_code >= 400:
                    return None, f"GitHub Releases API returned HTTP {resp.status_code}."
                release = resp.json()
                assets = release.get("assets") or []
                asset_urls = {a["name"]: a["browser_download_url"] for a in assets if "name" in a and "browser_download_url" in a}
                manifest_url = asset_urls.get("manifest.json")
                if not manifest_url:
                    return None, "Latest GitHub release does not contain a manifest.json asset."
                mresp = client.get(manifest_url)
                if mresp.status_code != 200:
                    return None, f"Failed downloading manifest.json (HTTP {mresp.status_code})."
                manifest = mresp.json()
                # Hydrate asset download URLs if relative
                if manifest.get("snapshot") and manifest["snapshot"].get("filename") in asset_urls:
                    manifest["snapshot"]["url"] = asset_urls[manifest["snapshot"]["filename"]]
                for upd in manifest.get("updates", []):
                    if upd.get("filename") in asset_urls:
                        upd["url"] = asset_urls[upd["filename"]]
                return manifest, "ok"
        except Exception as exc:
            return None, f"Unable to reach GitHub Releases: {exc}"

    def _load_package_bytes(self, pkg_info: dict[str, Any], manifest_dir: Path | None = None) -> bytes:
        """Load package bytes either from local filesystem (testing/offline mirror) or HTTPS URL."""
        if manifest_dir:
            rel = pkg_info.get("relative_path") or pkg_info.get("filename")
            local_cand = manifest_dir / rel
            if local_cand.exists():
                return local_cand.read_bytes()
        url = pkg_info.get("url")
        if not url:
            raise ValueError("Package entry has neither local file nor download URL.")
        with httpx.Client(timeout=60.0, follow_redirects=True, verify=ssl.create_default_context()) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.content

    def apply_package_zip(
        self,
        zip_bytes: bytes,
        expected_sha256: str | None,
        package_name: str,
        sync_type: str,
        target_version: str,
        seq: int | None = None,
    ) -> dict[str, Any]:
        """Validate SHA-256 checksum and apply a verified snapshot or incremental package transactionally."""
        actual_sha = _sha256_bytes(zip_bytes)
        if expected_sha256 and actual_sha.lower() != expected_sha256.lower():
            self._log_sync(
                sync_type=sync_type,
                target_version=target_version,
                package_name=package_name,
                package_sha256=actual_sha,
                status="failed",
                error_message=f"SHA-256 mismatch: expected {expected_sha256}, got {actual_sha}",
            )
            raise ValueError(f"Checksum validation failed for {package_name}!")

        # Persist verified package copy locally
        pkg_file = self.sync_dir / package_name
        pkg_file.write_bytes(zip_bytes)

        with zipfile.ZipFile(pkg_file, "r") as zf:
            payload = json.loads(zf.read("records.json").decode("utf-8"))

        added = 0
        updated = 0
        with self.db.transaction() as conn:
            doc_id_by_uid: dict[str, int] = {}
            for doc in payload.get("documents", []):
                doc_copy = dict(doc)
                doc_copy["data_layer"] = "shared_verified"
                doc_copy["verification_status"] = "Verified"
                doc_copy["dataset_version"] = target_version
                doc_id, stable_uid, _ = self.repo.upsert_document(conn, doc_copy)
                doc_id_by_uid[stable_uid] = doc_id

            for dec in payload.get("decisions", []):
                doc_uid = dec.get("document_uid")
                if not doc_uid or doc_uid not in doc_id_by_uid:
                    row = conn.execute(
                        "SELECT id FROM documents WHERE stable_uid = ?", (doc_uid,)
                    ).fetchone()
                    if not row:
                        continue
                    doc_id = int(row["id"])
                else:
                    doc_id = doc_id_by_uid[doc_uid]

                dec_copy = dict(dec)
                dec_copy["data_layer"] = "shared_verified"
                dec_copy["verification_status"] = "Verified"
                dec_copy["dataset_version"] = target_version
                _, _, is_new = self.repo.upsert_decision(conn, doc_id, doc_uid, dec_copy)
                if is_new:
                    added += 1
                else:
                    updated += 1

            for did in set(doc_id_by_uid.values()):
                self.repo.refresh_document_decision_count(conn, did)

            self.repo.link_historical_references(conn)

            cur_state = self.get_local_version_state()
            new_seq = max(int(cur_state.get("last_incremental_seq") or 0), int(seq or 0))
            conn.execute(
                """
                INSERT INTO database_versions (schema_version, shared_dataset_version, last_incremental_seq, notes)
                VALUES (?, ?, ?, ?)
                """,
                (SCHEMA_VERSION, target_version, new_seq, f"Applied {sync_type} package {package_name}"),
            )

        self._log_sync(
            sync_type=sync_type,
            target_version=target_version,
            package_name=package_name,
            package_sha256=actual_sha,
            status="completed",
            records_added=added,
            records_updated=updated,
        )
        return {
            "status": "completed",
            "package_name": package_name,
            "version": target_version,
            "records_added": added,
            "records_updated": updated,
            "sha256": actual_sha,
        }

    def sync_from_manifest(
        self,
        manifest: dict[str, Any],
        manifest_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Apply missing snapshot and incremental updates described by a manifest."""
        state = self.get_local_version_state()
        local_ver = state.get("shared_dataset_version")
        local_seq = int(state.get("last_incremental_seq") or 0)
        applied: list[dict[str, Any]] = []

        # 1. Apply snapshot if never synced to any shared dataset version yet
        snap = manifest.get("snapshot")
        if snap and not local_ver:
            zbytes = self._load_package_bytes(snap, manifest_dir=manifest_dir)
            res = self.apply_package_zip(
                zip_bytes=zbytes,
                expected_sha256=snap.get("sha256"),
                package_name=snap["filename"],
                sync_type="snapshot",
                target_version=snap.get("version") or manifest.get("latest_version", "v1"),
                seq=0,
            )
            applied.append(res)
            local_ver = snap.get("version")

        # 2. Apply any incremental updates with seq > local_seq
        for upd in sorted(manifest.get("updates", []), key=lambda x: int(x.get("seq", 0))):
            seq = int(upd.get("seq", 0))
            if seq > local_seq:
                zbytes = self._load_package_bytes(upd, manifest_dir=manifest_dir)
                res = self.apply_package_zip(
                    zip_bytes=zbytes,
                    expected_sha256=upd.get("sha256"),
                    package_name=upd["filename"],
                    sync_type="incremental",
                    target_version=upd.get("version") or manifest.get("latest_version", "v1"),
                    seq=seq,
                )
                applied.append(res)
                local_seq = seq

        if not applied:
            self._log_sync(
                sync_type="check",
                target_version=manifest.get("latest_version"),
                package_name=None,
                package_sha256=None,
                status="up_to_date",
            )
            return {
                "status": "up_to_date",
                "shared_dataset_version": local_ver,
                "last_incremental_seq": local_seq,
                "applied_packages": [],
            }

        self.db.rebuild_fts_indexes()
        return {
            "status": "updated",
            "shared_dataset_version": manifest.get("latest_version"),
            "last_incremental_seq": local_seq,
            "applied_packages": applied,
        }

    def sync_from_github(self) -> dict[str, Any]:
        """Check GitHub Releases and synchronize missing verified updates."""
        manifest, msg = self.fetch_github_manifest()
        if not manifest:
            self._log_sync(
                sync_type="check",
                target_version=None,
                package_name=None,
                package_sha256=None,
                status="up_to_date" if "No published" in msg else "offline",
                error_message=msg,
            )
            return {
                "status": "no_release" if "No published" in msg else "unavailable",
                "message": msg,
                "local_state": self.get_local_version_state(),
            }
        return self.sync_from_manifest(manifest)

    def _log_sync(
        self,
        sync_type: str,
        target_version: str | None,
        package_name: str | None,
        package_sha256: str | None,
        status: str,
        records_added: int = 0,
        records_updated: int = 0,
        error_message: str | None = None,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO synchronization_history (
                    sync_type, target_version, package_name, package_sha256,
                    status, records_added, records_updated, error_message, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    sync_type,
                    target_version,
                    package_name,
                    package_sha256,
                    status,
                    records_added,
                    records_updated,
                    error_message,
                ),
            )
