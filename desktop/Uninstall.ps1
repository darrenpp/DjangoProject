$ErrorActionPreference = 'Stop'
$installRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'PNGRegulatoryDesktop\App'))
if ([IO.Path]::GetFullPath($PSScriptRoot) -ne $installRoot) { throw 'Run the installed uninstaller from PNGRegulatoryDesktop\App.' }
$protocolRoot = 'HKCU:\Software\Classes\pngregulatory'
$commandKey = "$protocolRoot\shell\open\command"
$expectedCommand = '"{0}" "%1"' -f (Join-Path $installRoot 'PNGRegulatoryDesktop.exe')
if ((Test-Path -LiteralPath $commandKey) -and (Get-Item -LiteralPath $commandKey).GetValue('') -eq $expectedCommand) {
    Remove-Item -LiteralPath $protocolRoot -Recurse
}
Remove-Item -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PNGRegulatoryDesktop' -Recurse -ErrorAction SilentlyContinue
$allowedFolders = @([Environment]::GetFolderPath('DesktopDirectory'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'PNG Regulatory Desktop'))
$manifest = Get-Content -LiteralPath (Join-Path $installRoot 'install-manifest.json') -Raw | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
foreach ($shortcutFile in $manifest.shortcuts) {
    $resolved = [IO.Path]::GetFullPath($shortcutFile)
    if ((Split-Path -Parent $resolved) -notin $allowedFolders) { throw 'Shortcut path is outside the expected folders.' }
    if (Test-Path -LiteralPath $resolved) {
        $shortcut = $shell.CreateShortcut($resolved)
        if ($shortcut.TargetPath -eq (Join-Path $installRoot 'PNGRegulatoryDesktop.exe')) { Remove-Item -LiteralPath $resolved }
    }
}
foreach ($name in $manifest.files) {
    if ([IO.Path]::GetFileName($name) -ne $name) { throw 'Invalid installed file name.' }
    Remove-Item -LiteralPath (Join-Path $installRoot $name) -ErrorAction SilentlyContinue
}
Remove-Item -LiteralPath (Join-Path $installRoot 'install-manifest.json') -ErrorAction SilentlyContinue
Write-Host 'Desktop app removed. Browser session data was retained in LOCALAPPDATA\PNGRegulatoryDesktop\BrowserData.'
Write-Host 'Platform accounts and server records were not removed.'
