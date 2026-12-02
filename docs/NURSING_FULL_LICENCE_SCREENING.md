# Nursing Council full licence screening

Open **Nursing Council → Full Licence Screening**, or
`/dashboard/nursing-council/full-licence-screening/`.

The register holds screening applications separately from issued licences and active
workforce records. Its cards, charts, search, filters, Excel export and applicant
details use live database records. The Nursing Council dashboard, sidebar, import
review queue and Review Centre link to this workflow.

## Import existing data

Use **Import workbook**, select the reporting date, then upload either:

- The original `September 2026` and `Approved list Sept 2026` screening sheets.
- The generated dashboard's `Data_Entry` and `Receipt_Capture` tables (headers in row 6).

Uploading creates a review batch and screening cases only. The original workbook is
stored outside publicly served media, using the existing private evidence storage.
Each source row is retained in `NursingImportReviewRow` and links to its screening case.
Source-file downloads and evidence downloads require Nursing Council staff access.

The importer excludes repeated headers and totals. It joins the approved list to
screening rows by normalized name and provisional number. An approved-only applicant
causes validation to fail instead of being silently dropped. Differences between
matching source rows are flagged. Source approved-list membership does not set an
application to approved or create an issued licence.

File hashes prevent repeat imports. A case is identified by reporting month,
normalized provisional number and normalized name. A changed source for an existing
case creates a review discrepancy without overwriting staff edits, linked applications,
or verified payments. Review revised source rows from the case detail page; make any
corrections explicitly in Edit and record the source-review findings. Name or
identifier corrections can produce a separate case: use the other-case links and
duplicate-exclusion action to reconcile them. Excluded cases remain in the source
audit and are omitted from headline totals.

## Enter or review applications

Use **New application** for staff transcription, or open an imported applicant and
choose **Edit / review application**. Capture identity, education, employer,
residential address, source document checklist, screening comments and a follow-up
date. Record corrections and review notes before marking **Ready to accept**.

The source checklist represents reported presence, not document verification. Attach
NC2, NC6, provisional certificate, supervisor letter, committee decision or receipt
evidence from the applicant detail page. Documents remain downloadable from the
screening source link on the eventual NC2 application page.

Acceptance requires an explicit identity confirmation and notes. Candidate existing
nurse profiles are shown using names and provisional references; DOB conflicts block
linking. Existing profiles are not overwritten. Select an existing NC2 application
explicitly when one already exists. Otherwise the workflow creates a pending NC2
application. When no profile matches, it creates an inactive applicant profile without
inventing full-registration or practitioner numbers. No applicant signature, declaration,
licence decision or issuance is inferred. The application's normal approval and
issuance controls continue to apply.

## Reconcile and verify receipts

The combined source amount is displayed separately from individual receipt amounts.
Amounts are blank when the original workbook does not supply the allocation. A
dashboard's `Verified` label is retained as source evidence but is never trusted as
platform verification.

Open **Review receipt** to enter the actual number, date, amount and notes. Attach a
receipt document to the case first, then select it as evidence. `BSP Deposit` and other
references without digits remain placeholders. Duplicate normalized references must
be reconciled before verification. When registration and ATP share a physical receipt,
merge the redundant reference into one retained row, explain the reconciliation, and
enter its true combined amount and date. Original values remain in the source audit.

**Verify and create linked receipt** requires a linked application, positive amount,
valid non-future date, unique actual number, attached receipt evidence and an explicit
officer confirmation. It creates one completed `Receipt` linked to the NC2 application
and payer, with officer and verification time recorded. That receipt participates in
the existing application and Nursing Council financial reporting. Verified or merged
rows are not editable through the screening screen. A receipt number already present
in the financial register is held for reconciliation, never duplicated automatically.

The Full Collection Register remains the existing record of collection of an already
issued certificate. A screening-list entry does not create a collection entry.

## Deployment and validation

Apply migration `workforce.0045_nursing_full_licence_screening` and restart the Django
worker. The configured database is used; the workflow has no separate database.
Private screening files are included by the existing platform backup's
`private_collections.zip` archive.

Preview without database writes:

```powershell
.venv\Scripts\python.exe manage.py import_nursing_screening --file "path\screened.xlsx" --date 2026-09-30
```

Add `--stage` to save the review batch; optionally supply `--actor username` for the
responsible account. The command never approves applications or verifies receipts.

Regression tests:

```powershell
.venv\Scripts\python.exe manage.py test apps.workforce.test_nursing_screening apps.workforce.test_nursing_import_review apps.dashboard.test_licence_collections --settings=NDOH_regulatory_bodies.test_settings --noinput
```

Tests run against the isolated test database and private temporary evidence storage.
