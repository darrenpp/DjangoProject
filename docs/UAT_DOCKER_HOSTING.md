# Private UAT on Tailscale

The Tailscale HTTPS address serves the separate `regulatory-uat` Compose project.
The LAN platform and `compose.private.yaml` production web container retain
their existing database, uploads and MFA policy. Only the Tailscale gateway is
shared; its HTTPS target is UAT on port 8001 instead of production on port 8000.

UAT uses a snapshot of current accounts and data, its own PostgreSQL database,
upload/evidence/notebook volumes, Redis, Django secret, and cookie names.
Existing approved users sign in at `/accounts/staff/login/` with their existing
platform username and password. Email verification is disabled only by the
explicit `NDOH_regulatory_bodies.uat` settings module. New staff still need
Registrar and System Admin approval. Public applicants use their usual login.
Account/password/record changes in either environment do not sync to the other.

A visible UAT notice identifies the test copy. Outbound mail is captured under
`/app/media/.uat-mail` in the UAT media volume; it is not sent through Gmail.
Inbound mailbox polling and automatic synchronization are disabled. SMTP and
other live API secrets are not copied. Cloned sessions and old verification/reset
codes are invalidated, while passwords and role approvals are retained.

## First setup (only once)

The private Tailscale gateway must already be signed in. From the project root:

```powershell
.\.venv\Scripts\python.exe scripts/uat_docker.py configure
docker compose -f compose.uat.yaml build web
.\.venv\Scripts\python.exe scripts/uat_docker.py clone
.\.venv\Scripts\python.exe scripts/uat_docker.py activate
```

The clone action takes a PostgreSQL snapshot and copies uploads into separate
volumes. It refuses to overwrite a nonempty UAT database. Upload copying is not
a coordinated snapshot with live uploads; arrange a quiet period if that matters
to the test. Environment files `.env.uat` and `.env.uat-db` are ignored by Git and
excluded from Docker images. Keep these files and the UAT volumes for restarts.

## Restart, update and inspect

```powershell
docker compose -f compose.private.yaml up -d tailscale
docker compose -f compose.uat.yaml up -d --build --wait
.\.venv\Scripts\python.exe scripts/uat_docker.py activate
.\.venv\Scripts\python.exe scripts/uat_docker.py status
```

If the gateway container is recreated, recreate UAT web too so it joins the new
gateway namespace: `docker compose -f compose.uat.yaml up -d --force-recreate web`.
Do not run the production `private_docker.py activate` helper for UAT: that helper
requires working SMTP and switches the HTTPS destination back to production.
The database and cache have no published host ports. UAT does not enable Funnel.

UAT role permission changes and account approvals affect only the test copy.
Promoting changes to live data requires a separate reviewed process; do not
restore the UAT database over the live database.
