# Staff active status

The top navigation includes Who’s online for authenticated staff. It lists staff display names, roles, departments and Online/Away status, with separate Medical Board, Nursing Council and shared/other staff counts. Multiple sessions for one account count once. The roster covers this application database across Ethernet LAN and the PC hotspot; it does not label the connection used.

Online means authenticated browser activity within 120 seconds. Away means a valid session with older activity, up to the existing 15-minute idle timeout. Logged-out, expired, inactive or password-revoked sessions are excluded. Applicant accounts cannot read the staff roster. No email, IP, session keys or authentication hashes are returned.

The browser polls every 30 seconds while visible. Pointer, keyboard, touch and scroll interactions enable a CSRF-protected activity heartbeat. Read-only presence polling does not refresh idle activity. On a connection or authentication error, the roster clears and polling stops; refresh the page after restoring the connection or signing in. Presence is approximate, rather than proof someone is looking at their screen. Hidden tabs stop polling and heartbeat updates.

No migration or new service is required. Assets have been collected. The running elevated LAN service must reload the Python code. From Administrator PowerShell:

```powershell
Set-Location C:\projects\regulatoryNCMB\PNG_NC_MB
.\scripts\restart_lan_server.ps1
```

The restart helper checks that port 8000 belongs to the regulatory Waitress application before stopping it, then runs the existing offline-LAN launcher with its established UAT MFA settings. Expect a brief interruption; signed-in sessions remain in the database. The script runs the server in that window; leave it open.

Validation: six isolated backend tests passed, Django configuration and template compilation passed, and a headless Edge browser check passed for roster rendering, Online/Away labels, safe text rendering, interaction heartbeat and error handling. No full-suite rerun was made; the four existing failures documented in SYSTEM_DEBUG_2026-11-03.md are outside this change.

Activation status: automatic restart was attempted but Windows denied access to the elevated process (PID 1768). The existing service remains running. The feature is implemented and tested but its endpoint is not live until restart.
