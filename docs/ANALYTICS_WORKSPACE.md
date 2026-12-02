# Regulatory analytics workspace

Implemented 29 November 2026 for the local platform. The workspace uses Django,
PostgreSQL, local React, Chart.js and Leaflet. No cloud BI account, external AI
service or additional chart server is required.

## Open the workspace

Use the Data Visualization button in either office scope, or the NC/MB Data
Visualization sidebar links:

- Nursing: `/dashboard/data-processing/?scope=nursing`
- Medical: `/dashboard/data-processing/?scope=medical`

Office permissions apply to the page, APIs, evidence, supporting records,
snapshots and exports. Nursing staff cannot switch into Medical Board records
by changing a URL parameter. Administrators can select either office. Saved
views and snapshots are additionally restricted to their owner.

## Sections

### All recorded data (default view, analytics 1.1)

The default view now shows the complete office dataset inventory separately from
the live registry and smaller import-review queue. Select **Visualize dataset**
to chart operational/historical imports, lifecycle workbook observations,
archives, source-review rows or Nursing Council full-licence screening records.
Select **Recorded stage / type** to restrict those charts to ATP, provisional,
full licence or another stage in that dataset. Charts cover gender, age, full
year timeline, cadre, province, institution, facility and country where captured.
Missing demographics remain visible rather than being inferred.

Nursing Council lifecycle workbooks have a version selector. The default is the
latest active version. Earlier versions can be inspected; **All versions** counts
reimported observations again and displays a warning. A saved analytics snapshot
pins the actual lifecycle version, so a later activation cannot change its
supporting source selection. Exports include the dataset inventory and each
recorded layer's chart figures. Year line charts display the full timeline rather
than only the earliest 30 years.

At the 29 November 2026 validation, Nursing Council held 33,680 operational rows,
34,851 observations in the latest lifecycle workbook (19,998 ATP, 8,158
provisional and 6,695 full-licence), 12,599 archive records and 105 screening
records. These datasets overlap and must not be added as a unique-person total.
The review queue of 498 rows and live registry of 3 entries describe different,
smaller subsets; they are not the total imported database.

| Section | Available functions |
| --- | --- |
| Overview | Separate source, registry, authority, practising-evidence and application metrics; matched-period application comparisons; gender/age coverage; recorded insights |
| Registration & licensing | Recorded authority types, current/restricted/suspended/revoked observations, expiry bands; separate imported record classifications |
| Renewals | Explicit previous-authority links, matured eligible due cohorts, on-time approvals and due cycles without a replacement |
| Applications & workflow | Current queue ageing, application forms/months, completed approval median/P90, actual transition counts, Medical Board event intervals |
| Workforce & geography | Province-centre evidence map, population-adjusted evidence rates, population year/boundary references, FTE coverage and existing facility-map link |
| Education & pathways | Captured graduation cohorts and linked current-authority evidence |
| Payments | Existing office-scoped receipts, completion status, linkage evidence and recorded completed receipt amount |
| Data quality & imports | Review statuses, source issues, missing fields, source categories and batches with correction-queue links |
| Reports & saved views | Owner-private saved filters, configurable opening section, chart layouts, immutable SHA256 snapshots, exports, schedules and internal alerts |
| Planning | Explicit additions/departure scenarios, optional local headcount target, recorded benchmarks and a six-completed-month workload baseline when sufficient observations exist |
| Explore | Approved aggregate datasets, chart/table selection, up to 12 dashboard widgets, saved layouts; no arbitrary SQL |

The original Follow the data journey animation remains available in an expandable
section below the workspace. It explains processing; it is not a live funnel.

## Filters and drill-through

Filters include source/reporting year, province, cadre/source category, facility,
training institution, recorded authority type and authority/employment reference
date. Select a chart category or its keyboard-accessible data-table button to
filter a compatible panel or inspect authorized supporting records. All charts
have equivalent tables. More than 30 chart categories are shown in the table
rather than silently discarded.

Filters do not have identical meanings across unlike datasets. The page explains
the applied definitions:

- Source cycles and activity rows use their recorded year; applications use
  submission year; receipts use receipt date with transaction-date fallback.
- Registry counts are current model stock, not reconstructed historical stock.
- Authority/posting panels use recorded effective dates and confirmation dates.
- Reviews and application statuses show current status of the selected cohort.
- Source-review observations lack independently established province/facility/
  institution/authority-type dimensions. Incompatible filters therefore show
  unavailable source metrics, not an unfiltered count or an apparent zero.
- Facility/institution person filters require explicit evidence links. Source
  activity uses exact source labels and can be incomplete.
- Unknown province values can be selected from the province chart.

## Evidence capture and corrections

Approved operational office users can open **Capture checked evidence** at
`/dashboard/analytics/evidence/`. Every observation requires source, evidence
reference, check method, confirmation date and the acting officer.

Capture these observation kinds:

1. Authority: office registry model/ID, effective/expiry dates, authority type,
   restrictions/status and optional renewal due date. A replacement requires an
   approved application for the same registry person and an explicit previous
   authority link.
2. Employment: person, facility, start/end dates, confirmation date, province,
   cadre and FTE/hours where known.
3. Education: person, structured training institution, graduation cohort and
   supporting evidence.
4. Population: exact province label, positive population, reference date,
   geographic boundary version and official source reference.
5. Benchmark: province, optional cadre, approved rate per 10,000 and documented
   geographic/approval evidence.

These observations do not approve, issue or renew a legal licence. They do not
automatically copy unverified imported classifications into the authority layer.
Withdraw incorrect observations with a reason and record replacements. Audit
entries preserve the acting account and reference; older snapshots stay intact.

**Confirm identities**, at `/dashboard/analytics/identities/`, lets authorized
officers map office registry entries to a shared canonical UUID after independent
checks. Analytics uses those explicit links for person metrics. Unlinked model/ID
pairs remain separate and may still overlap. Identity links do not destructively
merge master records, and can be withdrawn with an audit reason.

## Metric interpretation

Definitions are versioned in `analytics_service.DEFINITIONS` and included on the
page and in exports. Registry entries, historical events and source observations
overlap; never add them to obtain workforce headcount.

Current authority evidence requires an effective record, a known unexpired end
date and current/restricted status. Recorded practising people additionally need
employment evidence confirmed within 365 days and effective at the reference
date. That freshness interval is an implementation default, not an adopted
national staffing policy. Multiple provincial postings are excluded from province
rates pending allocation, but remain in office person totals.

Renewal rates use eligible matured authority cycles in the selected due year.
An on-time renewal requires an explicitly linked approved replacement dated no
later than the prior cycle's due date. Payments and name similarity never imply
renewal. Null denominators produce an unavailable rate.

Workforce rates use documented population observations and display the population
reference year/boundaries. They are coverage of recorded evidence, not a claim of
complete national staffing. Older population references can differ from the
workforce reference date. Province map markers are approximate province centres.

Receipt amounts are operational completed receipts, not audited net revenue.
Reversals/refunds and missing receipts are not inferred. Workflow event intervals
include returns/pauses and are not business-hour SLA measurements. Demographic
registry categories may overlap and missing information stays visible.

Workload baselines require six consecutive completed months with recorded
submissions. Missing periods are not silently assumed to be zero. The observed
range is not a confidence interval. Staffing scenarios are explicit arithmetic
with user assumptions, not validated forecasts or regulatory decision tools.
Recorded insights are deterministic summaries of aggregates; no private data is
sent to an AI provider.

## Saved dashboards, snapshots and daily work

Use Explore to choose approved series and add widgets. Under Reports & saved
views, name the view and select its opening section (choose Explore to reopen a
custom layout). Filters and approved chart configuration are saved privately.

Capture a snapshot before distributing a fixed report. It stores aggregate data,
filters, definitions, generation time, metric version and SHA256. Loading a
snapshot makes exports reproduce that payload. Refresh returns to live results.
PDF/Excel/CSV exports include values and interpretation metadata. Print charts
for a visual PDF through the browser's Save as PDF option. CSV/Excel cells are
protected against formula injection.

The **NDOH Analytics Daily** Windows task is registered for 09:00 local machine
time. It runs `scripts/run_analytics_daily.ps1`, which invokes:

```powershell
.venv/Scripts/python.exe manage.py refresh_analytics
```

Only views marked Daily snapshot are processed. Snapshots are daily-idempotent.
The task runs as the current Windows user while that user is logged in, with
StartWhenAvailable enabled. It is not a service that runs on a powered-off PC.
For an always-on server, schedule the same management command with its service
account. Logs are in `logs/analytics-daily.log`.

Scheduled views can use today's reference date or retain a fixed date. The
selected reporting year remains the saved reporting year. Alerts currently
support source-review backlog, pending applications, overdue renewal cycles and
pending receipts. They appear privately in Reports & saved views; no email or
other external messages are sent. Inactive or no-longer-authorized view owners
are skipped by the refresh job.

## Offline and publication boundaries

During an internet outage the full workspace remains available if the local
server/database and LAN are available. Local chart libraries and offline map
tiles are used.

Officers may explicitly retain the aggregate overview in the current browser
tab for up to eight hours. If the server becomes unreachable, that overview is
labelled offline with its timestamp. Record lists, documents, evidence references
and full dashboard payloads are not retained by this feature. Logout clears the
current user's retained overview in the tab; an online access-denied response
also clears it. This is not a disconnected copy of Django or its database, and
does not promise offline access after reopening an uncached authenticated page.

A system administrator can prepare a fixed aggregate release from an owned,
office-wide snapshot, with a disclosure approval reference and threshold of at
least five. The entire overview is withheld when an assessed count falls below
that threshold; permitted counts are rounded. Detailed dimensions, rates,
identifiers, source names and query interfaces are not released. No public
endpoint is enabled. Publication still requires the agency's disclosure process;
this conservative tool is not statistical certification across every previously
published release.

## Validation and operational notes

- PostgreSQL checkpoint before schema changes:
  `backups/analytics-prechange-20261129.dump` (archive listing verified).
- Migrations: dashboard 0021 through 0024; these add analytics tables only.
- Existing doctor, imported-record and application counts were unchanged by
  deployment checks.
- Targeted backend tests cover permissions, aggregation, renewal denominators,
  source/authority separation, identity links, population rates, snapshots,
  schedules, evidence correction, export safety and supporting-record access.
- Synthetic browser checks cover the sections, charts, filters, saved views,
  mobile layout, builder, offline retention and access-denied clearing.
- Initial local live aggregate generation was approximately one second per
  office. Background snapshots provide stored reporting summaries; a separate
  Superset/Metabase deployment is not required or installed.

New authority, employment, population, identity and cohort panels depend on
verified observations. Empty panels mean no matching evidence has been captured,
not that PNG has no staff. Agree official eligibility, freshness, benchmark,
geography and disclosure policies before using these outputs as national
statistics. WHO NHWA/registry guidance informed the design; the local metric
catalogue is not an automatically certified NHWA submission.
