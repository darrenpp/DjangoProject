param([int]$Port = 8000, [int]$Threads = 8)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $PythonPath)) { throw 'Project Python is missing.' }
$env:DJANGO_SETTINGS_MODULE = 'NDOH_regulatory_bodies.production'
Push-Location $ProjectRoot
try {
    & $PythonPath manage.py check --deploy --fail-level WARNING
    if ($LASTEXITCODE -ne 0) { throw 'Production security checks failed.' }
    & $PythonPath manage.py migrate --check
    if ($LASTEXITCODE -ne 0) { throw 'Pending migrations: take a backup and apply them before launch.' }
    & $PythonPath manage.py check_production_readiness --scope medical
    if ($LASTEXITCODE -ne 0) { throw 'Production readiness is blocked. Resolve the reported issues before launch.' }
    & $PythonPath manage.py collectstatic --noinput
    if ($LASTEXITCODE -ne 0) { throw 'Static asset collection failed.' }
    # Caddy terminates TLS. Keep the raw application inaccessible from the LAN/public network.
    & $PythonPath -m waitress "--listen=127.0.0.1:$Port" "--threads=$Threads" '--channel-timeout=120' '--trusted-proxy=127.0.0.1' '--trusted-proxy-headers=x-forwarded-for x-forwarded-proto' 'NDOH_regulatory_bodies.wsgi:application'
    if ($LASTEXITCODE -ne 0) { throw 'Application server stopped with an error.' }
} finally {
    Pop-Location
}
