# NDOH operation during internet outages

The shared-server desktop and browser clients can continue using local NDOH services when the WAN is unavailable, provided the host PC, LAN, database and application server remain powered and reachable. Use the LAN profile (`http://10.4.2.203:8000/`) or hotspot profile; a remote HTTPS/Tailscale gateway still needs its own network connection. This is not disconnected-PC editing or automatic disaster recovery.

## Implemented

- Portal selection now contains Secure Correspondence instead of the Graduand card; existing graduate application routes and records remain intact.
- Core home, account and dashboard layouts load Bootstrap, AdminLTE, icons, tables, charts and React from bundled server assets. CDN fallback addresses have been replaced with local assets. The correspondence UI and sign-in have no third-party asset requests.
- The existing LAN launcher selects offline-LAN operation. Offline status overrides stale online cache/state and prevents remote outbox dispatch; queued integration items remain in the server's existing outbox. It does not create an offline browser write queue.
- Optional external AI features are disabled in offline-LAN/forced-offline modes. Local tools remain available according to their configuration; internet-dependent integrations cannot function while their services are unreachable.
- Core screens show a local-server loss notice. Correspondence clears displayed records on expired authentication and offers the dedicated sign-in; network failures retain unsent form values in the open page. No success is shown until the server confirms a write. Do not close the page expecting unsent edits to persist.

## Run and verify

The existing `start_platform_lan.ps1` starts the application at port 8000 with bundled assets. It enables the existing same-browser verification-code display for the controlled LAN pilot; that is test verification, not an independent production authentication factor. Do not deploy that option for real restricted records.

Run `python manage.py check_outage_readiness --strict`. With an approved managed key service configured, also run `python manage.py check_outage_readiness --probe-keys`. These commands check local dependencies and report limitations without changing records or network configuration. A successful dependency check is not certification of every workflow.

For real operations, keep database, cache, private document storage and the managed encryption service on the protected LAN (or another route unaffected by WAN loss). Back up encrypted data and key recovery material separately; verify restore procedures. Configure an approved independent MFA factor that works during outages before relying on fresh production logins. Never automatically bypass MFA when SMTP fails. Correspondence remains blocked if its managed-key service is missing or unreachable.

Use `scripts/run_lan_server.ps1` without `-EnableLocalMfaCodeDisplay` for a deployment with an approved independent verification channel. Configure TLS and secure cookies for real restricted traffic; the pilot's HTTP/DEBUG mode is not production hardening. The software cannot provide power, UPS, redundant network equipment or a second server. Loss of the host/DB/LAN needs recovery or failover infrastructure, not a browser cache.

## Outage testing

Test with a browser that blocks external hosts while allowing the NDOH origin; verify home, login, local assets, a permitted registry and correspondence verification. Validate core entry/edit/review/report operations against synthetic data before production rollout. Do not disable the host's network adapters as an outage simulation: this would also remove the LAN required by other staff. Phone/laptop copies of sensitive documents, independent databases and cross-device conflict resolution are not implemented by this release.
