# Free temporary remote UAT

The existing Docker browser UAT can use a free Cloudflare Quick Tunnel address
without buying or registering a domain. This publishes the separate synthetic
UAT database, not the live registry. The configured named tunnel and its setup
gate are unchanged.

From `C:\projects\regulatoryNCMB\PNG_NC_MB`, run:

```powershell
.\.venv\Scripts\python.exe scripts\quick_uat.py start --allowed-email YOUR_EMAIL_ADDRESS
```

Use an actual email address you control. Repeat `--allowed-email` for additional
approved testers. The launcher always supplies Cloudflare's `--allowed-mail`
protection; there is no anonymous-launch option. A visitor verifies their email
with Cloudflare before reaching the normal Django sign-in. Existing UAT logins
are stored in `.codex_tmp/browser-uat/test-accounts.json`.

The helper prints the generated `https://...trycloudflare.com` URL and writes it
to `.codex_tmp/browser-uat/quick-public-url.txt`. It adds only that exact hostname
and HTTPS origin to Django's allowed hosts and CSRF configuration, then reloads
the UAT services. It refuses to disable an already-enabled named-tunnel Access
gate and refuses configurations that do not point to the isolated browser UAT
database. Allowed email addresses are kept in an ignored local Compose override.
No tunnel token, owned domain or Cloudflare Access team/AUD is needed for this
protected Quick Tunnel mode.

The URL is temporary and may change when the tunnel process restarts. Rerun the
launcher to update Django if that happens. Docker Desktop, the host computer and
its internet connection must remain running for remote access. Quick Tunnels
are intended for testing and have no uptime guarantee; keep real restricted
records out of this test instance.

```powershell
.\.venv\Scripts\python.exe scripts\quick_uat.py status
.\.venv\Scripts\python.exe scripts\quick_uat.py stop
```

Configuration validation completed: Python compilation, Docker Compose schema,
and Nginx syntax. The agent's attempted remote launch was rejected by automatic
approval review with the message `blocked by policy`, so no Quick Tunnel URL was
created by that attempt and end-to-end remote verification remains outstanding.

Reference: https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/
