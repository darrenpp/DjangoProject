# Restart the LAN UAT server, requesting Windows elevation when needed.
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'Opening an Administrator PowerShell window. Accept the Windows permission prompt to restart the LAN UAT server.'
    try {
        # This window hosts the interactive server; keep it visible and open.
        Start-Process -FilePath powershell.exe -Verb RunAs -WindowStyle Normal `
            -WorkingDirectory $ProjectRoot `
            -ArgumentList @('-NoProfile', '-NoExit', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $PSCommandPath)) `
            -ErrorAction Stop
    }
    catch {
        throw "Administrator access was not granted. The LAN server was left unchanged. $($_.Exception.Message)"
    }
    return
}
$listener = @(Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue)
foreach ($serverProcessId in ($listener.OwningProcess | Select-Object -Unique)) {
    $serverProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$serverProcessId"
    if (-not $serverProcess.CommandLine) {
        throw "Windows did not expose the command line for port 8000 process $serverProcessId, even with Administrator access. No process was stopped."
    }
    if ($serverProcess.CommandLine -notmatch 'waitress' -or
        $serverProcess.CommandLine -notmatch 'NDOH_regulatory_bodies\.wsgi:application') {
        throw "Port 8000 process $serverProcessId is not the expected regulatory Waitress server. No process was stopped."
    }
    Stop-Process -Id $serverProcessId -ErrorAction Stop
    Wait-Process -Id $serverProcessId -Timeout 15 -ErrorAction SilentlyContinue
}
& (Join-Path $ProjectRoot 'start_platform_lan.ps1')
