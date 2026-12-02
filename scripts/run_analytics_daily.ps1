$ErrorActionPreference = 'Stop'
$analyticsProject = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $analyticsProject
$analyticsLog = Join-Path $analyticsProject 'logs\analytics-daily.log'
& (Join-Path $analyticsProject '.venv\Scripts\python.exe') manage.py refresh_analytics 2>&1 | Out-File -LiteralPath $analyticsLog -Append -Encoding utf8
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
