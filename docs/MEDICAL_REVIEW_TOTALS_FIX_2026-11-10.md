# Medical Board review totals repair — 10 November 2026

## Findings

Ovia George's active LAN account is `Ogeorge`. Its audit history confirms that
Community Health Worker records and linked ATP receipts were being saved. The
record updates succeeded, but the stored MissingDataReview findings were not
revalidated. Examples included five stored missing fields where only one or two
were still missing after the edit. No failure of the record-save operation was
found in those examples.

The Medical Board summary, shared KPI tiles, review centre and staff assistant
also used different query definitions. In particular:

- The Medical Board dashboard obtained import review ids from the already
  quality-approved reporting records, hiding high-risk records that needed review.
  It also truncated those ids at 50,000.
- KPI tiles selected reviews by a free-text professional-type label and omitted
  imported Medical Board review tasks and receipt tasks.
- Some queues classified every unassigned `other` import as medical, including
  rows that actually belonged to other imports.
- The receipt KPI included failed receipts as pending, while the review centre
  omitted Medical Board receipts without an application link.
- The staff assistant cached review counts independently of saved review changes.

Saving a registry record is separate from approving an application, deciding a
duplicate case, or verifying a payment. Those decisions still require their
authorised workflow actions. A partial correction legitimately leaves one open
data-quality task; the number of remaining fields decreases inside that task.

## Change

`medical_review_sync.py` now rechecks existing Medical Board data-quality tasks
when a practitioner or imported licence record is saved. Records Hub and admin
entry explicitly create tasks when newly entered or edited data needs review.
The sync updates the remaining findings, severity and task status; clears a task
when no checks remain; and reopens it if a new problem appears. Unchanged notified
tasks retain notification state. Existing manual resolutions are retained unless
new findings appear. Each changed task has an audit entry. No email is sent by
the sync, and no application or licence is approved by it.

Review synchronization re-reads the saved record under a row lock so concurrent
edits cannot write findings from an old in-memory record snapshot. Raw import
creation still uses the existing import audit process rather than creating a
task automatically for every imported row.

`review_queries.py` supplies one query for Medical Board review cards, dashboard
summaries, the queue and the staff assistant. Explicit practitioner links and
Medical Board import batches establish scope. Unclassified nursing rows are
excluded. Receipt application/payer links take precedence over user metadata.
Pending receipt totals include only pending receipts. The assistant's Medical
Board cache key includes the database review count/update timestamp, making
updates visible across workers.

Record detail pages explain exactly which fields remain missing and distinguish
data-quality completion from application and payment decisions.

## Existing-data repair

The `reconcile_medical_reviews` command defaults to read-only preview. `--apply`
retains a JSONL before-change ledger and changes review metadata only, with audit
records. It does not edit practitioner profiles, imported source records,
applications, fees or licence decisions.

| Environment | Reviews checked | Stale entries refreshed | Tasks cleared | Open after repair |
|---|---:|---:|---:|---:|
| LAN / shared private database | 66,206 | 1,251 | 267 | 65,939 |
| Isolated Docker UAT database | 66,206 | 461 | 103 | 66,103 |

The private Docker service shares the LAN database; its figures are not a third
independent repair. A second preview on that database reported zero stale entries.
The card and queue counts matched at 65,939 after reconciliation. These are
data-quality task totals, not pending application totals; the corrected scope
includes backlog that the old cards omitted.

The LAN ledger is
`generated_reports/medical-review-reconciliation-20261110T043935487115.jsonl`.
The isolated UAT ledger is retained in its backup volume at
`/app/backups/medical-review-reconciliation-20261110-uat.jsonl`.

## Validation and deployment

- Sixteen initial focused tests passed on SQLite locally.
- Twenty-four targeted tests passed in the Docker image, including review
  resolution, partial corrections, reopening, notified/manual statuses, office
  separation, new record entry, reconciliation preview/apply, staff assistant
  refresh, scoped KPIs and review-centre operations.
- The broader local run executed 704 tests: 700 passed and the same four
  previously documented unrelated tests failed. They concern Nursing school
  drilldown/count expectations, finance approval wording and NC2 payment-section
  wording. No new failure was found in that run. Final small sync/cache changes
  were covered by the targeted Docker tests rather than another full run.
- Django checks and model/migration consistency passed. No migration is needed.
- Live LAN and Docker HTTPS readiness endpoints returned 200.
- Both Docker web services were recreated using a repair-only image overlay;
  existing UAT gateway routing was preserved and both containers became healthy.
  Unrelated working-tree changes were not promoted. Previous images are retained
  as timestamped `*-before-medical-review-*` tags.

The LAN restart helper was invoked and requested Windows elevation. Windows
reported that the Administrator prompt was canceled; the old LAN process was
left running. The LAN data repair has completed, but its running Python process must
restart to activate automatic synchronization on subsequent saves:

```powershell
C:\projects\regulatoryNCMB\PNG_NC_MB\scripts\restart_lan_server.ps1
```

Accept the Windows Administrator prompt, leave the resulting server window open,
and refresh the staff browser page. The desktop apps use the same updated servers;
no desktop package reinstall is required.

For a future targeted Docker rebuild, `scripts/build_medical_review_docker.py`
accepts `uat` or `private`, retains the old image and inserts only this repair's
files/changes. It builds an image; recreate the relevant Compose web service
separately after checks.
