param(
    [int]$Port = 8000,
    [int]$Threads = 8,
    [switch]$SkipCollectStatic
)

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $PythonPath)) {
    throw "Project virtual environment was not found at $PythonPath"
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
