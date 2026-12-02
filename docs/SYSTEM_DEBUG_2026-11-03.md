# Platform system debug ? 3 November 2026

## Scope
Local source, isolated SQLite automated tests, running LAN service at 127.0.0.1:8000, active PostgreSQL connectivity/migration state, templates, Python syntax, installed dependency advisories and release controls. No live records, credentials, runtime settings or application dependencies were changed.

## Findings

- Dependency compatibility: passed (`pip check`).
- Django system checks: passed.
- Model/migration consistency: passed; no missing migrations.
- Live database migration check: passed; no pending migrations.
- All 160 application HTML templates compiled successfully.
- Python syntax checks passed across apps, project configuration and scripts.
- Running process liveness, database readiness, mobile API health, home, login, both public register searches and sampled CSS/JavaScript assets returned HTTP 200.
- Anonymous dashboard, document search, communications and OCR import requests redirected to login. Records returned 403. `/ocr/` has no configured route; `/ocr/import/` is the configured entry.
- Active settings: 5 Django deployment warnings and 12 production-readiness blockers (see evidence). These settings are unsuitable for public production exposure.
- Dependency audit: 102 advisory entries across 15 installed packages. Entries may overlap across advisory identifiers; this is not evidence of exploitation.
- PyTorch and torchvision CPU wheels were checked using upstream versions 2.13.0 and 0.28.0: no known advisories returned.

## Dependency remediation candidates

Versions below are reported by pip-audit. Validate resolver compatibility and regression tests before upgrading, particularly major version changes.

| Package | Installed | Advisory entries | Reported fixed versions |
|---|---|---:|---|
| aiohttp | 3.14.3 | 8 | 3.14.4 |
| authlib | 1.7.2 | 9 | 1.8.0, 1.9.0, 1.9.1 |
| brotli | 1.2.0 | 2 | 1.2.1 |
| certifi | 2026.6.17 | 2 | 2026.10.18 |
| djangorestframework | 3.17.2 | 3 | 3.18.2 |
| filelock | 3.29.4 | 9 | 4.0.9, 4.2.1 |
| joserfc | 1.7.1 | 2 | 1.7.5, 1.7.6 |
| multidict | 6.7.1 | 1 | 6.9.1 |
| oauthlib | 3.3.1 | 3 | 4.0.0 |
| opentelemetry-api | 1.41.1 | 1 | 1.45.1 |
| pillow | 12.3.0 | 39 | 13.0.0 |
| pyasn1 | 0.6.4 | 4 | 0.6.5 |
| pyjwt | 2.13.0 | 15 | 2.14.0, 2.15.0 |
| setuptools | 83.0.0 | 1 | 84.1.0 |
| urllib3 | 2.7.0 | 3 | 2.8.0 |

## Production blockers

DEBUG enabled; HTTPS disabled; insecure session and CSRF cookie settings; SSL redirect disabled; HSTS duration, subdomain and preload controls missing; required staff MFA disabled; authentication rate limiting disabled; shared Redis cache missing; non-delivering email backend. The launch checker also requires operational sign-off for hosting, domain/TLS, mail, restore drill, external security testing, UAT, training and support ownership.

## Limits

This local diagnostic does not validate public DNS/TLS, external delivery, off-host recovery, browser interactions, all authenticated workflows against live records, or penetration resistance. Full tests use synthetic SQLite data; a fresh PostgreSQL suite was not run. No destructive repair, schema change, import, email or deployment was performed.

## Evidence

Raw logs and JSON are in `.codex_tmp/system-debug-*`: release, deploy, migrations, readiness, HTTP, templates, installed dependency audit and upstream CPU-wheel audit.

## Full automated suite

686 tests ran in 164.377 seconds (excluding database setup): 681 passed, 4 failed, 1 errored. This is a failed release gate.

| Test | Observed failure | Assessment |
|---|---|---|
| FacilityInstitutionDetailTests.test_nursing_portal_breakdown_links_institution_and_facility_rows | Expected recognised-school graduand URL absent from Nursing portal | Investigate canonical school matching and fixture/reference alignment; drilldown expectation remains unverified. |
| FinanceOfficerAccessTests.test_finance_user_profile_explains_read_only_and_approval_request | Expected `Request Registrar/System Admin Approval` text absent | Shared access button currently says `Request Data Entry Access`; likely stale wording assertion. |
| NursingCouncilAnalyticsSnapshotTests.test_dashboard_renders_analytics_surface_and_server_side_urls | Expected 20 institutions, actual 16 | Current view uses reviewed recognised-school reference count; assertion still expects 20. Confirm the approved reference and update regression expectations accordingly. |
| ApplicationSubmissionEditTests.test_registrar_can_open_and_correct_incomplete_nc2_submission | Expected `Part F: Payment Details` absent | Current form section numbering differs; submission correction assertions after this check did not run. |
| NC3CertificateTests.test_routes_preview_protected_file_and_public_verification | Windows file-in-use error deleting temporary issued certificate | Fixed test resource cleanup: consume streamed PDF, assert PDF signature, close response before temporary-directory removal. Focused retest recorded separately. |

No application behavior was changed to bypass these assertions. Four remaining failures need reference/UI expectation reconciliation before the software release gate can pass. The certificate change only repairs test resource ownership; deployed file responses remain unchanged.

## Verification after repair

All 7 NC3 certificate tests passed after the streaming-response cleanup fix (1.248 seconds excluding database setup). The full suite was not rerun after this test-only repair; the four previously identified failures remain unresolved.
