# Shared Verified Dataset Releases

This folder is the local staging area for authorized dataset publishers building verified packages for **GitHub Releases**.

```text
data-releases/
|-- manifest.json
|-- snapshots/
|   |-- cdsco_snapshot_v1.zip
|-- updates/
|   |-- update_000001.zip
```

Binary `.zip` archives are ignored by `.gitignore` and distributed exclusively through GitHub Releases so the Git repository stays lightweight and fast to clone.

See `docs/PUBLISHER_WORKFLOW.md` for publishing instructions.
