Set-Location -LiteralPath 'C:\projects\regulatoryNCMB\PNG_NC_MB'
$env:PLATFORM_DEPLOYMENT_MODE = 'offline_lan'
$env:PLATFORM_OFFLINE_LAN_ENABLED = 'true'
& '.\scripts\run_lan_server.ps1' -Port 8000 -EnableLocalMfaCodeDisplay
