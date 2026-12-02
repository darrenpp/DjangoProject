# Private Docker hosting on this Windows PC

For the separate password-login UAT instance now served at the Tailscale address,
use [UAT_DOCKER_HOSTING.md](UAT_DOCKER_HOSTING.md). The instructions below describe
the production configuration. Its `activate` command switches HTTPS back to the
production web container and requires working SMTP.

`compose.private.yaml` runs the Django app with Gunicorn, Redis authentication
rate limiting, and a persistent Tailscale node named `regulatory-platform`.
Tailscale Serve provides HTTPS to authorized Tailscale users. There is no public
port forwarding or Funnel configuration. A separate platform account is still
required, with email MFA for administrators, registrars and reviewers.

The app uses the existing Windows PostgreSQL database at
`host.docker.internal:5432`. Database records are not copied to a second database.
Uploads, private evidence, notebooks and backups are bind-mounted from this
project. Notebooks are mounted read-only. The original LAN process on port 8000
can continue using the same records. The Docker backend is published only on
`127.0.0.1:8080` for local diagnostics; it requires HTTPS proxy headers.

## Start and connect

Run these commands from the project root in PowerShell:

```powershell
docker compose -f compose.private.yaml up -d --build
.\.venv\Scripts\python.exe scripts/private_docker.py status
```

The ignored `.env.docker` contains the database credentials, persistent Django
secret and deployment settings. For a new installation, copy
`docker/private.env.example` to `.env.docker` and supply these values locally.
Do not commit the file or paste its contents into chat. `docker compose config`
without `--quiet` prints resolved secrets, so use `config --quiet` for validation.

Open the Tailscale sign-in URL shown by the status command and sign in with the
account that will own private access. This registers the container, not the PC
as a subnet router. The application is not served until the activation step.

Configure the chosen Gmail / Workspace sender through a local hidden prompt:

```powershell
.\.venv\Scripts\python.exe scripts/private_docker.py configure-gmail
```

Use a Google app password with 2-Step Verification enabled, if the Workspace
administrator permits app passwords. Credentials are saved only in `.env.docker`.
Settings use `smtp.gmail.com:587` with STARTTLS. Setup verifies authentication
before saving credentials and sends no test message. A rejected password leaves
the previous configuration unchanged. Authentication is checked again inside
Docker at activation; actual delivery must be confirmed when signing in to a
staff account.

After activation, send one real delivery test only to the intended recipient:

```powershell
.\.venv\Scripts\python.exe scripts/private_docker.py test-email --recipient YOUR_EMAIL_ADDRESS
```

This uses the running Docker application's mail settings. SMTP acceptance does
not prove inbox delivery; check the recipient's inbox and spam folder. The test
message contains no login code. A staff sign-in sends the actual verification
code to the email stored on that staff account, which can differ from the Gmail
sender account.

```powershell
.\.venv\Scripts\python.exe scripts/private_docker.py activate
```

Activation reads the exact Tailscale hostname, updates allowed hosts and CSRF
origins, waits for the app, checks SMTP authentication and the platform readiness
command, then enables private HTTPS. If Tailscale requests HTTPS enablement,
follow its account-specific link and rerun activation. The resulting URL has
the form `https://regulatory-platform.<your-tailnet>.ts.net/`.

In the Tailscale admin console, share only this machine with the intended people
or restrict access to it through your organization's tailnet policy. Existing
tailnet members may already have access under its default policy; review those
members before activation. Recipients need Tailscale installed and connected,
and their own authorized platform accounts. Do not enable Tailscale Funnel.

## Checks and operations

```powershell
docker compose -f compose.private.yaml ps
docker compose -f compose.private.yaml logs --tail 50 web
.\.venv\Scripts\python.exe scripts/private_docker.py status
```

Startup runs Django deployment checks, verifies that migrations are already
applied, and collects static assets. It never applies migrations automatically.
The container health check tests database and authentication-cache reachability.
It does not test staff email delivery or remote-device access.

Test the final HTTPS URL from an authorized device on a different internet
connection. Confirm login/MFA, a dashboard, an authorized document download,
and denial of records to an unauthorized account. Raw `/media/` paths must not
serve uploads. Keep backups off this PC as well as the local recovery checkpoint.

Disable remote sharing without touching records:

```powershell
.\.venv\Scripts\python.exe scripts/private_docker.py disable
```

Stop containers with `docker compose -f compose.private.yaml stop`; restart with
`up -d`. Do not use `down -v`: that deletes the Tailscale identity volume.
Container restart policies take effect when Docker Desktop is running. Enable
Docker Desktop at Windows sign-in and keep this PC awake, online, and its
PostgreSQL service running for remote availability.

The container mounts share current records with the LAN application. Back up
before schema changes and coordinate upgrades between both processes. Source
changes require an image rebuild. Some historical database fields containing
absolute Windows file paths may need explicit conversion before the related
workflow can run inside Linux; do not rewrite those records without checking
the corresponding workflow.

References: [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve),
[machine sharing](https://tailscale.com/docs/features/sharing),
[Google app passwords](https://support.google.com/mail/answer/185833), and
[Compose networking](https://docs.docker.com/compose/how-tos/networking/).
