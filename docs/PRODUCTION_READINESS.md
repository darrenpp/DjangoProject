# Production readiness and release evidence

## Status

The platform is not approved for public production use yet. Passing software
tests is necessary but does not certify imported data, approved fees, hosting,
email delivery, access ownership, or end-user acceptance.

Validated locally on 24 September 2026:

- Full suite: 612 tests passed on SQLite and PostgreSQL after dependency upgrades.
- Follow-up mobile/production controls: 27 tests passed, including non-destructive
  schema bootstrap and cache failure handling.
- Django deployment checks: no warnings under the hardened configuration.
- Dependency audit: no known vulnerabilities reported in 168 directly audited
  packages plus separate checks of the two official CPU wheels' upstream versions.
- Dependency compatibility, migration consistency and pending-migration checks passed.
- PostgreSQL backup restored into a disposable database; all 1,977 media archive
  entries decompressed successfully. The disposable database was removed.
- Production-mode smoke checks passed for login, map, static assets, secure
  cookies, HTTP redirect, blocked raw media access and missing-cache readiness.
- OCR/PyTorch and knowledge embedding imports passed; the running LAN login,
  map and monitoring endpoints were checked after restart.

These checks were local. Public DNS/TLS, real mail delivery, external scanning,
off-host scheduled backups and full recovery UAT are still outstanding.

The target is both LAN and public internet. Prefer one approved HTTPS domain
with split DNS: LAN devices resolve the domain to the internal reverse proxy;
external devices resolve it to the public proxy. Both use the same database.
An independently writable offline replica requires a separately tested sync and
conflict-resolution design; the existing coordinate tiles do not provide that.

## Software release checks

Run `python scripts/release_check.py` from the project root. This checks dependency
compatibility, Django configuration, model/migration consistency, and the entire
automated test suite. It uses isolated test settings, a test database, local-memory
mail, disabled external AI, and a fast test-only password hasher. Never deploy
`NDOH_regulatory_bodies.test_settings`.

The GitHub workflow runs these checks against PostgreSQL 17 and Python 3.13.
It also runs `scripts/audit_dependencies.py` with pip-audit 2.10.1. Official
PyTorch CPU wheels carry local version labels; their corresponding upstream
release versions are checked separately. Other unaudited packages fail the gate.
Local tests default to SQLite. Set `TEST_DATABASE_ENGINE=postgresql`, the normal
`DB_*` environment variables, and an isolated `TEST_DATABASE_NAME` to test PostgreSQL.
Only synthetic test data belongs in the test database.

## Production configuration

Use `DJANGO_SETTINGS_MODULE=NDOH_regulatory_bodies.production` with:

- `DJANGO_DEBUG=False`, a strong persistent `SECRET_KEY`, exact `ALLOWED_HOSTS`
  and HTTPS `CSRF_TRUSTED_ORIGINS` for the approved names.
- PostgreSQL connection settings, a restricted application database account,
  and appropriate separate backup/test database permissions.
- `USE_HTTPS=True`, secure cookies and redirect enabled, HSTS configured after
  HTTPS works on the approved domain and any included subdomains.
- `REQUIRE_STAFF_MFA=True`, `STAFF_MFA_ROLES=admin,registrar,reviewer`, and
  `STAFF_MFA_LOCAL_LAN_CODE_DISPLAY=False`.
- A working email delivery backend. Configure `EMAIL_HOST`, `EMAIL_PORT`,
  `EMAIL_USE_TLS`/`EMAIL_USE_SSL`, credentials and approved sender. Test delivery
  to approved staff accounts before enabling MFA. Do not display MFA codes in
  the browser for production LAN operation.
- Protected `MEDIA_ROOT`, `STATIC_ROOT` and `BACKUP_ROOT`; Redis connection
  settings for any enabled background workers. Keep optional external AI off
  unless its data handling and credentials have been approved.
- Exact `TRUSTED_PROXY_IPS` (for a local Caddy proxy: `127.0.0.1,::1`). Only the
  trusted proxy may connect to the application backend.
- A protected Redis `CACHE_URL` and `AUTH_RATE_LIMIT_ENABLED=True`. Authentication,
  registration, password-reset and token requests share an IP-based fixed-window
  limit (default 120 requests per five minutes, configurable for LAN gateways).
  Cache failure blocks authentication with 503 instead of silently disabling
  protection. The proxy/firewall should also enforce abuse and traffic limits.

The production settings reject unsafe startup combinations. They do not edit
your existing `.env`, issue certificates, or provision external services.

## HTTPS and process supervision

Use `deploy/Caddyfile` with the approved `PUBLIC_HOST`. Configure DNS, firewall
and certificate issuance, then run Caddy and the application as supervised
services under dedicated operating-system accounts. Do not expose port 8000 to
the public internet. `scripts/start_production.ps1` binds to loopback and checks
security, pending migrations, regulatory release controls and static collection
before starting Waitress. It deliberately refuses launch while blockers remain.

There is no public media-directory route in production. Documents must use
authenticated download endpoints; never add a proxy rule that exposes all media.
Test every supported upload/download flow with authorised and unauthorised roles.
Container builds exclude secrets, uploads, backups and local runtime files.

## Backup and recovery

`python manage.py backup_platform --output-dir PROTECTED_DIRECTORY` creates a
PostgreSQL custom-format dump (or SQLite snapshot for development), media ZIP,
and checksum manifest. It verifies the dump listing, ZIP and file hashes.
`python manage.py backup_platform --verify BACKUP_DIRECTORY` repeats integrity checks.
Set `PG_BIN` to the PostgreSQL client tools directory when it is not on PATH.

Pause writes during an official coordinated database/media backup. Schedule
daily backups with the service account, protect the files using OS permissions
and encryption, copy them off-host, and monitor job failures. A local backup on
the same disk is only a recovery checkpoint, not disaster recovery. The command
does not encrypt backups or apply an unapproved retention/deletion policy.
Store secrets separately in the approved secret manager; they are not archived.

`python scripts/restore_drill.py BACKUP_DIRECTORY` verifies the backup and restores
PostgreSQL into a uniquely named new disposable database, checks critical table
counts, and decompresses every media entry for verification. It never overwrites
the live database and removes only the disposable database it created.
Follow this with a staging application recovery test covering login, document
download, registrations, payment evidence, licences and reports.

## Monitoring

Use `/health/live/` for process liveness and `/health/ready/` for database and enabled
authentication-cache reachability.
Both are read-only and reveal no connection details. Readiness returns 503 when
the database is unavailable; it is not a substitute for the regulatory release gate.
Monitor service restarts, 5xx rates, disk space, backup age, database capacity,
failed imports, queue age and delivery failures. Restrict access to logs and set
retention to the approved policy. Alert routing and on-call ownership need an owner.

## Outstanding release decisions

The September dependency audit identified fixable advisories in the installed
framework/crypto/image/network/OCR dependencies. Patched versions are now pinned
in `requirements.txt`. ChromaDB is excluded because the audit reported unresolved
advisories (PYSEC-2026-311, PYSEC-2026-3813, PYSEC-2026-3814, PYSEC-2026-3815).
The active `local_json` knowledge backend is retained. Production settings reject
selecting ChromaDB until a verified fix is available. Re-run `pip-audit` with each
release; no scan is a guarantee that all vulnerabilities have been discovered.

The initial audit on 24 September 2026 found:

- Live LAN configuration: debug/plain HTTP, staff MFA disabled, console email.
- Unapproved or missing Medical Board fee schedules; the missing HEO1 mobile
  schema was subsequently added with `bootstrap_mobile_intake --missing-only`,
  preserving all 22 existing schemas.
- 7,774 unresolved high-severity Medical Board data reviews.
- 12,269 open records lacking a source-evidence label.
- 25,032 imported licence issued dates before 2000 needing source verification.

These numbers are point-in-time audit findings, not automatically corrected facts.
Do not make up replacement dates, merge practitioners by similar names, invent
fee amounts, or close review queues just to pass the check.

Before launch, obtain the approved domain/LAN DNS plan, successful HTTPS and mail
tests, fee/data sign-off, role/access UAT, external security assessment, off-host
backup evidence, application restore UAT, staff training and support ownership.
Run `python manage.py check_production_readiness --scope medical` under the
production settings and file the result with the release evidence.
