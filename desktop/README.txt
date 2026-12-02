PNG REGULATORY DESKTOP 1.0.1 - WINDOWS x64

Source builds: copy servers.json to servers.local.json and configure approved
server addresses there before building. The build uses that ignored local file
when present; the public source defaults contain example/development addresses.

1. Extract the entire ZIP into a folder.
2. Double-click Install.cmd (current Windows account; no Administrator required).
3. Use the Nursing Council or Medical Board shortcut for your connection.

LAN: connect to the Level 2 building network.
Hotspot: connect to this PC's Wi-Fi hotspot.
Docker: connect Tailscale and make sure the Docker gateway is running.
The Docker gateway currently selects UAT or private hosting at the same HTTPS
address. The desktop app does not switch or copy server databases.

You need Windows x64, .NET Framework 4.7.2 or newer, and Microsoft Edge WebView2
Evergreen Runtime. The app does not bundle a fixed browser version.
Runtime download: https://developer.microsoft.com/microsoft-edge/webview2/

Browser: select Open in desktop app from the platform. Windows/browser may ask
permission to open PNG Regulatory Desktop. The native browser address-bar install
icon is available for the HTTPS web app when supported by Edge/Chrome; plain HTTP
LAN uses the desktop installer and launch link.

Sign in using the normal platform account. Sessions live on this PC separately
from your normal browser, with separate browser data for each server profile.
Login, MFA, role permissions and idle logout remain enforced by the server.
No offline editing or database synchronization is provided. Network access is
required. Downloads and printing use WebView2's normal dialogs. Ctrl+P prints.

Edit servers.json in LOCALAPPDATA\PNGRegulatoryDesktop\App if the approved
server addresses change. Add a distinct id, name and root HTTP(S) URL per server.
Only listed origins can be opened through the desktop protocol. External HTTP(S)
links open in the normal browser; other URI schemes are blocked.

This locally built application is not code-signed. Distribute through your
approved internal channel; Windows may show an unrecognized-app notice.
Close the app before reinstalling. Installation preserves an existing servers.json.
To replace profiles intentionally: powershell -File Install.ps1 -ReplaceServerProfiles
Uninstall from Windows Installed apps or run the installed Uninstall.ps1.
Uninstall retains local browser data so administrators can handle retention.

WebView2 SDK components are distributed under the accompanying license.

Version 1.1.0: full-platform and Secure Correspondence entry points
Use the NDOH Platform shortcut for the complete server-hosted platform. The
workspace selector also opens Nursing Council, Medical Board and Secure
Correspondence. All modules available to your account remain available through
the platform navigation; the desktop app grants no extra permissions.
Secure Correspondence requires explicit membership, MFA and configured managed
server encryption. A new desktop installer does not deploy server modules.
The current-user installer creates four workspace shortcuts per server profile.

Version 1.1.1 uses the dedicated /correspondence/sign-in/ page.
