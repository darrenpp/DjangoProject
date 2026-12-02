# PNG Regulatory Desktop

Windows x64 desktop client for the complete shared NDOH Platform, including Nursing Council, Medical Board and Secure Correspondence.
The same package supports the Level 2 LAN, the host PC's hotspot, and the private
Docker HTTPS gateway. This is a WebView2 desktop client of the existing platform,
with its own window, taskbar identity, navigation toolbar and browser profile.
It does not run a second database or copy workforce data to a local database.

## Package and installation

Build from the project root on Windows:

```powershell
.\.venv\Scripts\python.exe desktop/build.py
```

The builder uses the installed .NET Framework C# compiler and a pinned,
SHA256-verified Microsoft WebView2 SDK package from NuGet. Build artifacts are
ignored by Git. The distributable is `desktop/dist/PNG-Regulatory-Desktop.zip`,
with a `.zip.sha256` checksum file. Its contents include the native executable,
WebView2 managed DLLs and x64 loader, icons, server profiles, installer,
uninstaller, operating notes and the SDK license. The Evergreen browser runtime
is supplied by Microsoft separately, not frozen into the app.

Extract the whole ZIP, then run `Install.cmd`. No Administrator account is needed.
The installer writes only the current Windows user's app folder, shortcuts,
protocol association and Installed apps registration. Twelve shortcuts are provided (four workspaces for each of three server profiles):

| Workspace | Connection |
|---|---|
| NDOH Platform | Level 2 LAN, PC hotspot, Docker gateway |
| Secure Correspondence | Level 2 LAN, PC hotspot, Docker gateway |
| Nursing Council | Level 2 LAN, PC hotspot, Docker gateway |
| Medical Board | Level 2 LAN, PC hotspot, Docker gateway |

Installation on this PC was completed during implementation. Other PCs need to
install the same package individually. Supported clients are Windows x64 with
.NET Framework 4.7.2 or later and Microsoft Edge WebView2 Evergreen Runtime.
macOS, Linux and Windows ARM64 installers are not included.

The package is an unsigned internal build. Use the organisation's approved
distribution channel. Close desktop windows before updating. An existing local
`servers.json` is preserved unless the installer is explicitly invoked with
`-ReplaceServerProfiles`.

## Server profiles

Source defaults are in `desktop/servers.json`; installed defaults are in
`%LOCALAPPDATA%\PNGRegulatoryDesktop\App\servers.json`.
Copy the source file to ignored `desktop/servers.local.json` and set approved
network addresses there for an internal build. The builder prefers that local
file when present and packages it as `servers.json`. Public source defaults use
development/example addresses and do not expose the operational gateway.

| Profile | Server |
|---|---|
| lan | `http://127.0.0.1:8000/` (development; configure the approved LAN host) |
| hotspot | `http://192.168.137.1:8000/` |
| docker | `https://regulatory.example.org/` (example; configure before use) |

The LAN and hotspot addresses reach the same host application. The Docker
gateway has one HTTPS address that can serve either private hosting or isolated
UAT, according to the gateway configuration. Two simultaneous independent
desktop environments require distinct server URLs and profile ids; naming two
shortcuts does not create or select two different server databases.

The desktop app never activates or switches Docker gateway routing. Tailscale
and the relevant Docker services must be running. See UAT_DOCKER_HOSTING.md and
PRIVATE_DOCKER_HOSTING.md before changing those services.

## Open from the web and browser installation

Home, sign-in and dashboard pages include desktop entry points. `/desktop/`
explains installation and offers the Windows package. The package must be built
before deploying a Docker image; `.dockerignore` deliberately includes this
one distributable ZIP in the image. The download endpoint returns 404 rather
than a misleading package when the build artifact is absent.

The registered Windows protocol is:

```text
pngregulatory://open/?url=ENCODED_HTTP_OR_HTTPS_PLATFORM_URL
```

Web launch links forward only the current origin and path, excluding query
strings and fragments. The client rejects unconfigured origins, credentials
embedded in URLs, non-web destinations and malformed launch links. Browser and
Windows confirmation prompts remain under their normal controls. The protocol
does not bypass sign-in, MFA, permissions or idle logout.

The HTTPS site also serves a web app manifest, 192/512 icons and a network-only
service worker so supported browsers can offer an address-bar installation icon.
Nursing and Medical sign-in pages advertise their respective workspace manifest.
Browser UI and install prompts are controlled by Edge/Chrome; a website cannot
force an address-bar prompt. Plain HTTP LAN/hotspot access uses the Windows
installer and desktop protocol rather than weakening browser security settings.
The service worker stores no authenticated pages, uploads or API responses.

## Data and permissions

Browser data is stored per server profile under
`%LOCALAPPDATA%\PNGRegulatoryDesktop\BrowserData`. Normal-browser sessions and
desktop sessions are separate. The app keeps the server's existing authentication,
office separation and access controls. Password autofill, host objects, native
web-message bridging and browser developer tools are disabled. Browser device
permission requests are denied. External user-initiated HTTP(S) links open in the
default browser. Invalid certificates are not bypassed.

A connection is required; no offline editing, background data synchronization
or cached workforce database is provided. Printing uses Ctrl+P and downloads use
the browser's normal dialogs. A connection failure shows recovery instructions
and a Reload control. On uninstall, app and shortcuts are removed; browser data
is retained for the administrator to handle under the approved retention policy.

## Deploy web integration

LAN source and collected assets are prepared. Reload the existing LAN service:

```powershell
.\scripts\restart_lan_server.ps1
```

The helper requests elevation if the existing server is elevated. Leave its
server window open. No database migration is required for this feature.

For a desktop-only update to an existing Docker image, first build the Windows
distributable, then use the overlay builder. It retains a timestamped previous
image and inserts only the desktop routes, resources and links into the existing
image, so unrelated working-tree changes are not promoted:

```powershell
.\.venv\Scripts\python.exe scripts/build_desktop_docker.py uat
docker compose -f compose.uat.yaml up -d --no-deps --no-build --wait web
.\.venv\Scripts\python.exe scripts/build_desktop_docker.py private
docker compose -f compose.private.yaml up -d --no-deps --no-build --wait web
```

These overlay updates were completed on both existing web services on 10 November
2026. Both containers passed their health checks. The gateway's existing UAT
routing was preserved; no database migrations, cloning or routing activation ran.
For normal full-source rebuilds use the hosting guides and existing release gates.

## Validation completed on 10 November 2026

- Native client compiled; SDK hash verified; native protocol validation self-test passed.
- Native Medical Board desktop login loaded successfully over the Level 2 LAN.
- Installed client resolved a desktop-protocol argument to Nursing Council login
  over the PC hotspot and loaded that page successfully.
- Per-user installation, six desktop/Start menu shortcuts and protocol registry
  command were verified on this PC.
- Three backend tests passed for manifests, network-only worker and streamed downloads.
- Headless Edge checks passed for the installer page, service-worker registration,
  both workspace manifests, safe launch links and exclusion of query tokens.
- Package ZIP integrity, Django system checks and static collection passed.
- LAN reload completed; `/desktop/`, manifest and installer endpoints returned 200.
- Both Docker images received the desktop-only overlay, and both web services
  were recreated and reported healthy. Previous image tags were retained:
  `regulatory-platform:uat-before-desktop-20261110041218` and
  `regulatory-platform:private-before-desktop-20261110041224`.
- HTTPS gateway readiness, desktop setup and package download all returned 200.
- The installed native client loaded both Medical Board and Nursing Council
  sign-in pages over the Docker HTTPS gateway with normal certificate validation.

Docker Desktop's engine was initially stopped; it was started and its existing
services resumed. Authenticated editing, every download/print workflow and
installation on a second staff PC still require
UAT. Existing unrelated full-suite failures remain documented in
SYSTEM_DEBUG_2026-11-03.md; the full suite was not rerun for this addition.

References: Microsoft WebView2 WinForms getting-started documentation at
https://learn.microsoft.com/en-us/microsoft-edge/webview2/get-started/winforms
and Microsoft Edge PWA installation documentation at
https://learn.microsoft.com/en-us/microsoft-edge/progressive-web-apps-chromium/ux.

## Version 1.1.0 ? 14 November 2026

Built and installed a new current-user Windows client with a full-platform landing
entry and a four-workspace selector. The existing Nursing Council and Medical
Board entry points remain available. The new Secure Correspondence shortcut
opens the existing account login with a next destination of `/correspondence/`;
server authentication, explicit correspondence membership and MFA still apply.
The installer creates twelve shortcuts and preserves existing server profiles.
Native workspace routing and approved-origin protocol self-tests passed.

This release is a shared-server client: it does not bundle or copy the server,
database or uploaded documents. Its capabilities follow the server version and
signed-in user's permissions. Updating the desktop package does not update or
restart LAN/Docker server processes. Deploy the correspondence backend, apply
its migration and configure managed encryption on each intended server before
using that module. The newly created pilot accounts are in the local
`ndoh_registry` database; they are not automatically copied to isolated Docker
UAT or other server databases. The client remains an unsigned internal build.

## Version 1.1.1 ? dedicated correspondence sign-in

Secure Correspondence opens `/correspondence/sign-in/` directly. The dedicated
page accepts explicitly assigned correspondence members, including the pilot's
base viewer accounts, without granting regulatory staff roles. The LAN server
and current-user desktop client were updated. All four pilot accounts completed
live browser sign-in, controlled-LAN test verification and workspace loading.
