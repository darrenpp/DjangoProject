param(
    [int]$Port = 8000,
    [int]$Threads = 8,
    [switch]$SkipCollectStatic,
    [switch]$EnableLocalMfaCodeDisplay
)

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $PythonPath)) {
    throw "Project virtual environment was not found at $PythonPath"
}

if (-not $env:PLATFORM_DEPLOYMENT_MODE) {
    $env:PLATFORM_DEPLOYMENT_MODE = "offline_lan"
}
if (-not $env:PLATFORM_OFFLINE_LAN_ENABLED) {
    $env:PLATFORM_OFFLINE_LAN_ENABLED = "true"
}
if ($EnableLocalMfaCodeDisplay) {
    # This affects only this local launcher process. It keeps MFA enabled but
    # presents the one-time code to the already authenticated browser session
    # instead of requiring an SMTP server during controlled LAN UAT.
    $env:REQUIRE_STAFF_MFA = "true"
    $env:STAFF_MFA_LOCAL_LAN_CODE_DISPLAY = "true"
    Write-Warning "Local MFA code display is enabled for this offline-LAN test process only. Do not use this option for production or public access."
}

$lanAddresses = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "169.254.*" -and $_.IPAddress -ne "127.0.0.1" } |
    Sort-Object InterfaceAlias, IPAddress

Write-Host "Starting PNG Regulatory Platform in $env:PLATFORM_DEPLOYMENT_MODE mode."
foreach ($address in $lanAddresses) {
    Write-Host ("LAN URL ({0}): http://{1}:{2}/" -f $address.InterfaceAlias, $address.IPAddress, $Port)
}
if (-not ($lanAddresses | Where-Object { $_.IPAddress -eq "192.168.137.1" })) {
    Write-Warning "Hotspot gateway 192.168.137.1 is not active. Run scripts\repair_hotspot_internet_sharing.ps1 as Administrator, then reconnect client devices."
}

if (-not $SkipCollectStatic) {
    & $PythonPath (Join-Path $ProjectRoot "manage.py") collectstatic --noinput
    if ($LASTEXITCODE -ne 0) {
        throw "Static asset collection failed."
    }
}

& $PythonPath -m waitress `
    "--listen=0.0.0.0:$Port" `
    "--threads=$Threads" `
    "--channel-timeout=120" `
    "NDOH_regulatory_bodies.wsgi:application"
