[CmdletBinding()]
param([switch]$ReplaceServerProfiles)
$ErrorActionPreference = 'Stop'
$sourceRoot = $PSScriptRoot
$installRoot = Join-Path $env:LOCALAPPDATA 'PNGRegulatoryDesktop\App'
$payload = @('PNGRegulatoryDesktop.exe', 'PNGRegulatoryDesktop.exe.config', 'Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll', 'WebView2Loader.dll', 'platform.ico', 'servers.json', 'Uninstall.ps1', 'README.txt', 'WebView2-LICENSE.txt')
foreach ($name in $payload) {
    if (-not (Test-Path -LiteralPath (Join-Path $sourceRoot $name))) { throw "Missing installer file: $name. Extract the whole ZIP first." }
}
New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
foreach ($name in $payload) {
    $target = Join-Path $installRoot $name
    if ($name -eq 'servers.json' -and (Test-Path -LiteralPath $target) -and -not $ReplaceServerProfiles) { continue }
    $source = Join-Path $sourceRoot $name
    if (Test-Path -LiteralPath $target) {
        if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash) { continue }
        if ($name -eq 'PNGRegulatoryDesktop.exe') {
            # Windows permits renaming a running executable. Keep it available
            # to existing windows; new launches use the updated app. Never
            # terminate a desktop window that might contain an unsaved form.
            $previous = Join-Path $installRoot ('PNGRegulatoryDesktop.previous-' + [Guid]::NewGuid().ToString('N') + '.exe')
            Move-Item -LiteralPath $target -Destination $previous -ErrorAction Stop
            try { Copy-Item -LiteralPath $source -Destination $target -ErrorAction Stop }
            catch {
                Move-Item -LiteralPath $previous -Destination $target -ErrorAction Stop
                throw
            }
            continue
        }
    }
    Copy-Item -LiteralPath $source -Destination $target -Force
}
$exePath = Join-Path $installRoot 'PNGRegulatoryDesktop.exe'
$protocolRoot = 'HKCU:\Software\Classes\pngregulatory'
New-Item -Path $protocolRoot -Force | Out-Null
Set-Item -LiteralPath $protocolRoot -Value 'URL:PNG Regulatory Desktop'
New-ItemProperty -LiteralPath $protocolRoot -Name 'URL Protocol' -Value '' -PropertyType String -Force | Out-Null
New-Item -Path "$protocolRoot\DefaultIcon" -Force | Out-Null
Set-Item -LiteralPath "$protocolRoot\DefaultIcon" -Value ('"{0}",0' -f $exePath)
New-Item -Path "$protocolRoot\shell\open\command" -Force | Out-Null
Set-Item -LiteralPath "$protocolRoot\shell\open\command" -Value ('"{0}" "%1"' -f $exePath)
$startRoot = Join-Path ([Environment]::GetFolderPath('Programs')) 'PNG Regulatory Desktop'
New-Item -ItemType Directory -Path $startRoot -Force | Out-Null
$desktopRoot = [Environment]::GetFolderPath('DesktopDirectory')
$shell = New-Object -ComObject WScript.Shell
$profiles = (Get-Content -LiteralPath (Join-Path $installRoot 'servers.json') -Raw | ConvertFrom-Json).profiles
$shortcutFiles = @()
foreach ($profile in $profiles) {
    if ($profile.id -notmatch '^[a-zA-Z0-9-]{1,40}$') { throw 'Invalid server profile identifier.' }
    foreach ($office in @('platform', 'nursing', 'medical', 'correspondence')) {
        $label = switch ($office) { 'platform' { 'NDOH Platform' }; 'medical' { 'Medical Board' }; 'nursing' { 'Nursing Council' }; 'correspondence' { 'Secure Correspondence' } }
        $name = 'PNG {0} - {1}.lnk' -f $label, $profile.id
        foreach ($folder in @($startRoot, $desktopRoot)) {
            $shortcutPath = Join-Path $folder $name
            $shortcut = $shell.CreateShortcut($shortcutPath)
            $shortcut.TargetPath = $exePath
            $shortcut.Arguments = '--profile {0} --workspace {1}' -f $profile.id, $office
            $shortcut.WorkingDirectory = $installRoot
            $shortcut.IconLocation = Join-Path $installRoot 'platform.ico'
            $shortcut.Description = 'PNG regulatory platform - ' + $profile.name
            $shortcut.Save()
            $shortcutFiles += $shortcutPath
        }
    }
}
$uninstallRoot = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PNGRegulatoryDesktop'
New-Item -Path $uninstallRoot -Force | Out-Null
$uninstallScript = Join-Path $installRoot 'Uninstall.ps1'
foreach ($entry in @{
    DisplayName = 'PNG Regulatory Desktop'; DisplayVersion = '1.1.1'; Publisher = 'PNG Regulatory Platform';
    InstallLocation = $installRoot; DisplayIcon = $exePath;
    UninstallString = ('powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $uninstallScript)
}.GetEnumerator()) {
    New-ItemProperty -LiteralPath $uninstallRoot -Name $entry.Key -Value $entry.Value -PropertyType String -Force | Out-Null
}
@{files=$payload; shortcuts=$shortcutFiles} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $installRoot 'install-manifest.json') -Encoding UTF8
Write-Host 'Installed PNG Regulatory Desktop for your Windows account.'
Write-Host 'Existing desktop windows remain open. Save your work, then close and reopen them to load the updated toolbar.'
Write-Host 'Use the NDOH Platform, Nursing Council, Medical Board or Secure Correspondence shortcuts for LAN, hotspot or Docker.'
Write-Host 'Web links can now prompt to open PNG Regulatory Desktop. Existing platform login and MFA still apply.'
Write-Host 'Microsoft Edge WebView2 Runtime is required: https://developer.microsoft.com/microsoft-edge/webview2/'
