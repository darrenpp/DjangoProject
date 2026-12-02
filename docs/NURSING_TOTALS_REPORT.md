# Nurses and Midwives Totals report

Open **Nursing Council → Nursing Council Operations → Nurses and Midwives Totals**.
Choose **Download Word**, **Download PDF** or **Download Excel**. The generated file
is also retained in **My Reports**, scoped to Nursing Council, with a report audit event.

Approved Nursing Council operations users and system administrators can generate
the report. Medical Board accounts, public users, finance reviewers and staff
without operational approval cannot use its export endpoint.

The report uses the active Nursing Council analytics snapshot at generation time.
It includes full-licence totals; historical Midwife ATP records grouped by year
and source sheet; the current calendar year's ATP subset; cadre, year, province
and quality tables; and source dates and identity limitations. Figures are not
hard-coded. Only lifecycle rows marked `include_in_official_totals` are counted;
the reconciliation section discloses exclusions. No snapshot produces a clear
unavailable response rather than a misleading zero report.

The report preserves the supplied report's Nursing Council/Office of the Registrar
identity and main subject sections. A deployed static Council logo is included
where available. Runtime generation does not depend on a personal OneDrive file.

The historical ATP total is not a unique-person headcount. Renewals can repeat
people across years, the current-year ATP figure is a subset of historical ATP,
and full licences must not be added to ATP records as people. The source workbook
date is shown separately from the generation date.

Implementation: `apps/dashboard/nursing_totals_report.py`.
Route: `/dashboard/reports/nursing-totals/{docx,pdf,xlsx}/`.
Archive family: `registered_nurses`, title: `Nurses and Midwives Totals`.

Focused validation:

```powershell
$env:DATABASE_ENGINE = 'sqlite'
.\.venv\Scripts\python.exe manage.py test apps.dashboard.test_nursing_totals_report --noinput
```
