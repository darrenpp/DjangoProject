# Medical Board HEO Import Cleansing

Use the HEO preview before any controlled import. It reads a workbook, classifies the scope and HEO record type, checks the recognised columns, applies the same exact duplicate key as the Medical Board legacy importer, and reports aggregate alignment/quality counts only.

```powershell
.\.venv\Scripts\python.exe manage.py preview_heo_import_cleansing `
  --file "C:\safe\incoming\HEO.xlsx" `
  --compare-existing `
  --output "C:\safe\review\heo-cleansing-preview.json"
```

The report proposes `Medical Board` / `HEO1` / `alliedhealth` classification and the controlled destination `PracticingLicenseRecord` with `target_model=other` and category `Health Extension Officer`. It does not create a live professional profile, merge records, or alter the database.

To build reliable statistics, an authorised reviewer must first resolve the aggregate duplicate, missing-identifier, and alignment counts. The report contains proposed structural mapping profiles with no personal values. A reviewer may approve a profile externally and provide it on later previews with `--approved-profile`; reuse is only recognised when the schema fingerprint matches exactly. Unreviewed source data never trains or changes the mapping.

## Controlled HEO staging import

Do not use the general legacy importer for a reviewed HEO workbook. Use the
dedicated command below. It is a dry run by default and cannot create a live
Medical Doctor or other professional profile.

```powershell
.\.venv\Scripts\python.exe manage.py import_heo_safely `
  --file "C:\safe\incoming\HEO.xlsx" `
  --output "C:\safe\review\heo-safe-import-plan.json"
```

Before an authorised import, create an approval bundle from the preview's
proposed profiles. Each profile must retain its exact `schema_fingerprint` and
contain all of the following fields:

```json
{
  "profiles": [
    {
      "approval_status": "approved",
      "approval_reference": "MB-HEO-2026-001",
      "learning_scope": "structural_schema_only",
      "office_scope": "medical",
      "record_classification": "alliedhealth",
      "schema_fingerprint": "copy-the-exact-preview-fingerprint"
    }
  ]
}
```

Every recognised worksheet must have an approved profile with the same
approval reference. Apply only after the dry-run plan has been reviewed:

```powershell
.\.venv\Scripts\python.exe manage.py import_heo_safely `
  --file "C:\safe\incoming\HEO.xlsx" `
  --approved-profile "C:\safe\review\heo-approved-profiles.json" `
  --approval-reference "MB-HEO-2026-001" `
  --apply
```

The command records the workbook SHA-256 and a durable HEO identity key. It
will reject an identical workbook on a later run, skip existing exact
identifiers without overwriting them, quarantine missing identifiers, and send
identifier/name conflicts to the duplicate-review queue. It creates only
unambiguous `PracticingLicenseRecord` staging rows; it never auto-merges or
promotes a live practitioner profile.
