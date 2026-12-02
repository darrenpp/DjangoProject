# Browser-based Docker UAT

This is a new isolated stack named `regulatory-browser-uat`, separate from the
existing LAN, private Docker and Tailscale UAT deployments. It does not clone
production health records, passwords, uploads or sessions. The initial database
contains only new synthetic test accounts and schema/reference migrations.

## Running now on this PC

Open **https://localhost:8443/**. The local listener is bound to 127.0.0.1 only.
Its generated certificate is self-signed for local testing, so browsers do not
trust it automatically. Do not distribute this localhost URL as a remote link.
The administrator and graduand test credentials are in the ignored file
`.codex_tmp/browser-uat/test-accounts.json`; the administrator account belongs to
the UAT owner, not the whole tester group.

Services: Django/Gunicorn, PostgreSQL, Redis, a Celery worker and an Nginx HTTPS
proxy. PostgreSQL, Redis and Gunicorn have no host port mappings. Database,
media, private evidence and backups use this stack's independent named volumes.
App processes run as the non-root image user. The connector token and local TLS
key are mounted secrets, never image contents. Existing services keep running.

```powershell
.\.venv\Scripts\python.exe scripts/browser_uat.py start --build
.\.venv\Scripts\python.exe scripts/browser_uat.py seed
.\.venv\Scripts\python.exe scripts/browser_uat.py status
```

Configuration is generated once into `.env.browser-uat` and `.env.browser-uat-db`.
Do not commit or print these files. Use `docker compose -f compose.browser-uat.yaml
config --quiet` to validate without displaying resolved secrets. The helper
refuses to replace credentials if an existing database volume lacks its original
app configuration. Seed refuses to reset or elevate existing tester names.

Startup checks deployment settings, requires all migrations to be applied, and
collects local static assets. The helper explicitly runs migrations against the
isolated database before starting web/worker. It does not migrate live databases.
Redis processes queued application-notification tasks through the dedicated
worker. No periodic email polling/reminder schedule is enabled automatically.
UAT mail is written to its private test mail directory; it is not delivered to
real inboxes. Correspondence still requires MFA and managed encryption; real
remote testing of that module needs an approved mail/verification and key-service
configuration. Do not treat the UAT settings as production hardening.

The fresh package download build encountered registry DNS failure on this PC.
The deployment uses `docker/Dockerfile.browser-uat`, which layers current source
onto the existing local `regulatory-platform:browser-uat-runtime` image after
checking every pinned project requirement. The full source build remains
`docker/Dockerfile`. If the runtime is missing, the helper builds it from that
Dockerfile; if its packages no longer match requirements, rebuild it explicitly.
Keep the runtime image or rebuild it before moving this setup to another machine.

## Browser-only remote access through Cloudflare

No public connector is running until you supply your own domain and tunnel.
In Cloudflare, create a remotely-managed tunnel and publish the chosen hostname
to **http://proxy:8080**. Create a self-hosted Access application for exactly that
hostname and an allow policy for approved tester emails. Enable Protect with
Access on the tunnel route. Keep the tunnel token in a local file; do not paste
it into chat or put it in a command-line argument.

Then run:

```powershell
.\.venv\Scripts\python.exe scripts/browser_uat.py publish `
  --hostname uat.YOUR-DOMAIN.example `
  --token-file C:\private\cloudflare-tunnel-token.txt `
  --team YOUR-ACCESS-TEAM `
  --audience YOUR-ACCESS-APPLICATION-AUD
```

Use actual values, not the example hostname. Publishing adds the exact host and
HTTPS CSRF origin, enables origin-side Access JWT verification, restarts the new
UAT services and starts its optional cloudflared connector. The origin rejects
missing, expired, wrong-audience or invalid Access JWTs; health endpoints contain
no records and remain available for container checks. When the Access gate is
enabled, direct localhost pages also require the Access token. Visit the public
hostname through Cloudflare for normal testing. No insecure localhost bypass is
introduced into the public origin.

Test from a separate connection: unapproved email denied, approved tester passes
Access, Django sign-in succeeds, roles restrict access, and private file URLs
remain protected. A valid token file alone does not configure Cloudflare DNS,
Access policies or prove remote reachability. The public link is not ready until
these account-specific steps and remote-device checks pass. No VPN/client app
is needed for a correctly configured Cloudflare browser route.

## Operations and persistence

```powershell
docker compose -f compose.browser-uat.yaml ps
docker compose -f compose.browser-uat.yaml logs --tail 50 web worker proxy
# Stop remote exposure only:
docker compose -f compose.browser-uat.yaml --profile public stop cloudflared
# Stop this isolated stack without deleting its volumes:
docker compose -f compose.browser-uat.yaml stop
```

Do not run `down -v` on a stack whose test records you intend to retain. Maintain
encrypted backups outside Docker Desktop storage and retain the original env/key
files. These new named volumes are separate, but volume encryption and off-host
backup storage still need infrastructure configuration. Container restart policy
requires Docker Desktop and the host PC to remain running and awake. Remote
Cloudflare access requires internet; local HTTPS does not.

Cloudflare references:
- https://developers.cloudflare.com/tunnel/get-started/
- https://developers.cloudflare.com/tunnel/reference/run-parameters/
- https://developers.cloudflare.com/tunnel/reference/origin-parameters/

## Remote configuration repair ? 18 November 2026

The existing ad-hoc connector contained a token matching tunnel
`4728d2b7-472d-474f-bc27-ddfb9486aef8`. Its token was recovered locally into the
ignored mounted-secret file without displaying it. The old connector used only
the default Docker bridge, which could not resolve the route's `proxy` service.
The Compose connector now joins the UAT tunnel network. HTTP/2 is selected because
QUIC repeatedly timed out; the new connector successfully registered with the
Cloudflare edge. The old duplicate connector was stopped after this was verified.

The route fetched from Cloudflare already targets `www.regulatory-ndoh.com` at
`http://proxy:8080`. Local allowed hosts and CSRF origins include that hostname.
However, DNS lookups returned NXDOMAIN for both the apex domain and www. Confirm
the domain is registered, its registrar nameservers point to the assigned active
Cloudflare zone, and the zone has a proxied CNAME record named `www` targeting
`4728d2b7-472d-474f-bc27-ddfb9486aef8.cfargotunnel.com`. The tunnel connector token
does not grant permission to edit domain registration or DNS records.

Cloudflare Access team and AUD are still missing. The port-8080 origin therefore
returns a setup-only 503 response, while local port-8443 UAT remains available.
The generated `public-access.conf` is mounted read-only and blocks all public
origin paths until `publish` successfully starts the JWT-enforcing application.
The helper then removes the setup gate and reloads Nginx. Do not remove that gate
manually while Access verification is disabled.

Run `python scripts/browser_uat.py doctor` for a redacted status report. It never
prints the tunnel token. Once DNS/Access are configured, use the existing
`publish` command with the mounted token file path; no new token is needed.
