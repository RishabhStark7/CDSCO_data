# Publisher Workflow — Shared Verified Dataset Releases

Team members synchronize verified regulatory records from **GitHub Releases** without requiring GitHub write credentials.

## Package Layout (`data-releases/`)

```text
data-releases/
├── manifest.json
├── snapshots/
│   └── cdsco_snapshot_v1.zip
└── updates/
    ├── update_000001.zip
    └── update_000002.zip
```

## Publishing Steps (Authorized Publishers Only)

1. Review pending records in the **Update Centre -> Data Quality Review Queue** and mark verified entries as `Verified` (or apply audit-logged corrections).
2. Build a verified snapshot or incremental update locally:
   ```bat
   .venv\Scripts\python.exe -m backend.cli publish --type snapshot --version v1
   ```
   Or for incremental deltas:
   ```bat
   .venv\Scripts\python.exe -m backend.cli publish --type incremental --version v1.1 --seq 1
   ```
3. Create a GitHub Release on `RishabhStark7/CDSCO_data` and upload:
   - `data-releases/manifest.json`
   - `data-releases/snapshots/cdsco_snapshot_v1.zip` (and/or `data-releases/updates/update_000001.zip`)
4. **Never embed GitHub tokens** in the application code or repository. Ordinary users read public GitHub Release assets automatically on startup with SHA-256 verification.
