# CDSCO RegIntel V4 — Complete Historical Recovery, Regulatory Data Integrity & Reconciliation Report

**Repository:** `https://github.com/RishabhStark7/CDSCO_data`  
**Version:** `4.0.0` (Schema `4.0.0` · Parser `4.0.0` · Dictionary `4.0.0`)  
**Pre-V4 Baseline Commit:** `c6dde889f9c64199c7ab7baa1b3bc6e9202209a9` (V3.0.0)  
**Audit Date:** 2026-12-03  
**Live Database:** `C:\Users\Admin\AppData\Local\CDSCORegulatoryEngine\cdsco_intelligence.db` (`PRAGMA integrity_check = ok`)  
**Verified Pre-V4 Rollback Backup:** `C:\Users\Admin\AppData\Local\CDSCORegulatoryEngine\backups\cdsco_pre_v4_backup_20261203_072719.db` (`129,904,640` bytes · SHA-256 `da9a53934c6eca6c7885cddbd8e3f5a85047dc003149d11e0379645b9d973c0e` · `PRAGMA integrity_check = ok`)

---

## 1. Executive Summary

CDSCO RegIntel V4 removes V3's 60-PDF historical recovery cap and audits **100% of the local PDF archive (`2,366 / 2,366` local PDFs; `2,369 / 2,369` total indexed documents; `0` audit failures)** using a new layout-aware PyMuPDF bounding-box table and multi-page proposal reconstructor (`scraper/layout_reconstructor.py`), permanently integrated into the ongoing ingestion pipeline (`scraper/extraction.py`).

All upgrades were executed **non-destructively**: every original `document.id`, `decision.id`, `source_raw_text`, `source_url`, `drug_id_redirects`, `user_preferences`, `synchronization_history`, and prior manual correction was preserved, with **24,117** field-level audit entries in `decision_corrections` and **23,982** source-linked entries in `field_provenance`.

---

## 2. Before / After Reconciliation (V3 Verified Baseline → V4 Live Database)

| Metric | V3 Verified Baseline | V4 Reconciled Live DB | Change / Notes |
|---|---:|---:|---|
| **Source documents indexed** | 2,369 | **2,369** | 100% preserved |
| **Local PDFs audited by V4 layout engine** | 60 (V3 `--max-pdf` cap) | **2,366 / 2,366** (`3` non-PDF/missing) | **+2,306 PDFs audited (`0` failed)** |
| **Total preserved decision rows** | 25,112 | **25,112** | **0 rows deleted** (100% non-destructive) |
| **Genuine regulatory decisions (`record_validity='genuine_decision'`)** | *(mixed with artifacts)* | **20,130** | Cleanly separated from 4,982 non-genuine rows |
| **Cleanly mapped decisions (`mapping_status='mapped'`)** | 14,491 | **18,251** | **+3,760 (+25.9%)** |
| **Missing drug-name records (`unmapped_missing_name`)** | 8,982 | **1,725** | **-7,257 (-80.8% reduction)** |
| **Previously "unrecoverable" records (`unrecoverable_source_record`)** | 8,005 | **777** (`unresolved_fragment`) | **-7,228 (-90.3% resolved)** |
| **Ambiguous decisions (`mapping_status='ambiguous'`)** | 784 | **754** | -30 (queued for structured review) |
| **Non-drug / artifact records (`unmapped_non_drug`)** | 855 | **4,382** | Includes 1,323 header/division artifacts, 1,325 linked continuations, 858 split duplicates, 3 attendance rows, and policy agendas |
| **Active canonical drug entities** | 7,971 | **9,862** | **+1,891 (+23.7%)** |
| **Single-ingredient canonical entities** | 5,168 | **6,402** | **+1,234 (+23.9%)** |
| **FDC canonical entities** | 2,803 | **3,460** | **+657 (+23.4%)** |
| **Canonical drug redirects preserved (`drug_id_redirects`)** | 1,542 | **2,264** | **+722 added**, 0 broken legacy UIDs |
| **Valid manufacturer entities (`entity_status='valid'`)** | 2,293 | **3,287** | **+994 (+43.3%)** |
| **Invalid non-manufacturer entities flagged** | 2,192 | **2,204** | Quarantined from autocomplete & counts |
| **Genuine decisions linked to a valid manufacturer** | 8,483 | **11,560** | **+3,077 (+36.3%)** |
| **V4 PDF layout drug names recovered** | — | **6,079** | Logged in `decision_corrections` & `field_provenance` |
| **V4 PDF layout manufacturers recovered** | — | **4,881** | Logged with `manufacturer_original_raw` & `manufacturer_role` |
| **V4 shifted recommendations repaired** | — | **5,316** | Restored true recommendation column & multi-page text |
| **Formulation component roles classified (`decision_components`)** | 0 | **27,673** | Across 9 active/non-active controlled roles (`27` flagged for review) |
| **Structured review queue pending items** | 15,857 (uncategorized) | **2,646** (5 categories) | **-83.3% noise reduction** |
| **Automated regression tests** | 44 passed | **49 passed** | 44 V3 + 5 V4 test suites (all categories A–E) |

### Accounting Note: Explaining V3's 1,877 Recovered vs. 1,359 Net Missing-Name Reduction
In V3, the historical recovery pass reported `1,877` recovered drug names (`1,652` shifted-column + `168` proposal/recommendation + `57` PDF-table), while the net drop in `unmapped_missing_name` was `1,359` (a difference of `518`). This occurred because V3 counted **every field write**—including (a) rows whose recovered raw text still parsed as non-drug policy/administrative text or ambiguous fragments, (b) shifted-column rows that were split fragments of the same proposal, and (c) rows that had a non-empty placeholder string prior to recovery. In V4, every row is assigned a mutually exclusive `record_validity` (`genuine_decision`, `continuation_row`, `duplicate_extraction`, `header_artifact`, `empty_placeholder`, `attendance_statement`, `unresolved_fragment`) so all **25,112** rows sum cleanly with zero double-counting:

- `genuine_decision`: **20,130**
- `continuation_row` (linked via `parent_decision_id`): **1,325**
- `header_artifact` (repeated headers / division banners): **1,323**
- `duplicate_extraction` (split table rows linked via `parent_decision_id`): **858**
- `unresolved_fragment` (genuinely unresolvable after full PDF audit): **777**
- `empty_placeholder`: **696**
- `attendance_statement`: **3**
- **Sum:** `20,130 + 1,325 + 1,323 + 858 + 777 + 696 + 3 = 25,112` (exact reconciliation).

---

## 3. Root Cause Fixed in PDF Extraction (`scraper/layout_reconstructor.py`)

Direct inspection of historical SEC, IND, NDAC, and TC PDFs revealed that `pdfplumber` emitted phantom empty columns (6–12 columns on 4-column tables) and multi-row vertically split headers (e.g., `Ag / en / da / No`). Legacy hardcoded indexing (`col 0..3`) caused:
1. Column 2 (`File Name & Drug Name`) to be written into `exact_recommendation`.
2. `drug_name` and `manufacturer_name` to remain blank while the real `Firm Name` and `Recommendations` columns were discarded.
3. Repeated table headers and division banners (`GCT Division`, `Biological Division`, `IND Division`) to be stored as fake empty decisions.

V4's `reconstruct_pdf_proposals()` uses PyMuPDF cell bounding-box x-coordinates, empty-column compaction, 4-row split-header merging, strict left-of-Firm geometric invariants, cross-page x-interval persistence, and structural continuation stitching (never merging across a new serial number, new application number, or distinct firm+drug).

---

## 4. Formulation-Scoped Component Roles & `Ceftriaxone + Sulbactam + EDTA` Investigation

V4 implements all 11 controlled component roles (`ACTIVE_INGREDIENT`, `EXCIPIENT`, `ADJUVANT`, `STABILIZER`, `PRESERVATIVE`, `SOLVENT`, `BUFFER`, `CHELATING_AGENT`, `DELIVERY_COMPONENT`, `OTHER`, `UNKNOWN`) and 3 distinct composition signatures (`active_composition_signature`, `exact_chemical_signature`, `published_formulation_signature`). Substances are **never** locked globally to a single role:

- **`Ceftriaxone + Sulbactam + EDTA` (NDAC Antimicrobial, 2012-02-11, p. 25 — `decision_id=18957, 19459`)**: Original NDAC PDF publishes Item 23 as `Ceftriaxone + Sulbactam + EDTA` without explicitly declaring whether EDTA is an active ingredient, adjuvant, or chelating excipient. V4 preserves:
  - `Ceftriaxone` → `ACTIVE_INGREDIENT` (High)
  - `Sulbactam` → `ACTIVE_INGREDIENT` (High)
  - `EDTA` → `CHELATING_AGENT` (`Low`, `role_review_required = 1`, queued in `review_queue` under `unresolved_component_role`)
  - `active_composition_signature`: `ceftriaxone + sulbactam`
  - `published_formulation_signature`: `ceftriaxone + edta + sulbactam`
- **`Sodium-Iron Edetate 55 mg Syrup` (`decision_id=23680`, CDSCO Approved New Drugs, 1961)**: EDTA iron chelate is the active hematinic; V4 classifies it as `ACTIVE_INGREDIENT` (`role_review_required = 0`).
- **Aluminium Hydroxide**: Classified as `ADJUVANT` in vaccine formulations and `ACTIVE_INGREDIENT` in antacid formulations.

---

## 5. Regulatory Scope & Intended-Use Breakdown (Genuine Decisions)

- **Regulatory Scope Types (all 14 controlled scopes populated):**
  - `Committee Recommendation`: `5,036` | `Clinical Trial Permission`: `4,743` | `Official Marketing Approval`: `3,091` | `Request for Additional Data`: `1,310` | `Official Prohibition`: `723` | `Not-Recommended`: `701` | `Safety/ADR Label Update`: `623` | `Additional Indication`: `460` | `Additional Strength`: `215` | `Withdrawal/Suspension/Revocation`: `151` | `Additional Dosage Form`: `89` | `Prohibition Recommendation`: `24` | `Official Restriction`: `21` | `Other`: `7,925` (incl. non-genuine/procedural rows).
- **Intended Use (all 25,112 rows):**
  - `HUMAN`: `17,854` | `VETERINARY`: `173` | `HUMAN_AND_VETERINARY`: `10` | `UNSPECIFIED`: `1,445` (down from `2,759` in V3!) | `NOT_APPLICABLE`: `5,630` (non-drug/artifacts/policy).

---

## 6. Stratified Source-PDF Validation Sample (50 Records)

A 50-record stratified sample across V4 PDF-recovered drug names (`12`), V4 recovered manufacturers (`8`), component-role flagged records (`5`), approved new drugs (`6`), bans & restrictions (`5`), veterinary records (`5`), and multi-committee SEC/IND/NDAC/TC/DTAB records (`9`) was verified programmatically against the original local PDF pages (`scripts/v4_validation_sample.py`):

| Validation Dimension | Verified / Evaluated | Match Rate | Notes |
|---|---:|---:|---|
| Readable digital source PDFs | 48 / 50 | 96.0% | 2 scanned/image-only PDFs without embedded text layer |
| **Drug name verified in source PDF** | **46 / 48** | **95.8%** | Direct token verification on cited page window |
| **Manufacturer verified in source PDF** | **27 / 27** | **100.0%** | Zero fabricated manufacturers |
| **Recommendation snippet verified in source PDF** | **37 / 48** | **77.1%** | Remaining 11 are tabular Approved New Drugs / Gazette synthesized summaries or wrapped multi-line blocks |

---

## 7. Known Coverage Limitations (Honest Disclosure)

1. Absence of a drug in this local archive **does not** establish non-approval, rejection, or prohibition in India.
2. Historical approvals issued by State Licensing Authorities, pre-digitization approvals, and Sugam / `Drugs@CDSCO` portal entries not published in scraped PDF lists are outside this local archive's scope.
3. `777` historical records remain `unresolved_fragment` after auditing all 2,366 local PDFs (primarily scanned/image-only PDFs or non-tabular narrative fragments) and are surfaced transparently in the Data Quality dashboard and Review Queue.
4. `27` component-role assignments (including EDTA in `Ceftriaxone + Sulbactam + EDTA`) remain flagged for human regulatory confirmation where the source CDSCO PDF omits explicit functional-role designation.
