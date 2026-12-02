<#
Starts a local-only plain-HTTP presentation instance. The process-scoped
overrides leave the production HTTPS configuration and .env unchanged.
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8000,
    [ValidateRange(1, 128)][int]$Threads = 8,
    [switch]$SkipCollectStatic
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $PythonPath)) { throw "Project virtual environment was not found at $PythonPath" }
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "Port $Port is already in use. Choose a different -Port value." }

$env:USE_HTTPS = '0'
$env:SECURE_SSL_REDIRECT = '0'
$env:SESSION_COOKIE_SECURE = '0'
$env:CSRF_COOKIE_SECURE = '0'
$env:SECURE_HSTS_SECONDS = '0'
$env:SECURE_HSTS_INCLUDE_SUBDOMAINS = '0'
$env:SECURE_HSTS_PRELOAD = '0'
$env:SECURE_PROXY_SSL_HEADER = '0'
$env:ALLOWED_HOSTS = '127.0.0.1,localhost'

Push-Location $ProjectRoot
try {
    if (-not $SkipCollectStatic) {
        & $PythonPath manage.py collectstatic --noinput
        if ($LASTEXITCODE -ne 0) { throw 'Static asset collection failed.' }
    }
    Write-Host "Local-only presentation server: http://127.0.0.1:$Port/"
    Write-Host 'Do not use this plain-HTTP launcher for production or public access.'
    & $PythonPath -m waitress "--listen=127.0.0.1:$Port" "--threads=$Threads" '--channel-timeout=120' 'NDOH_regulatory_bodies.wsgi:application'
}
finally { Pop-Location }
