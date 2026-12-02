@echo off
cd /d C:\projects\regulatoryNCMB\PNG_NC_MB
set PLATFORM_DEPLOYMENT_MODE=offline_lan
set PLATFORM_OFFLINE_LAN_ENABLED=true
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\run_lan_server.ps1" -Port 8000 -EnableLocalMfaCodeDisplay
