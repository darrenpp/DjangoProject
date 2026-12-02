param(
    [string]$PublicName = "Ethernet",
    [string]$PrivateName = ""
)

$ErrorActionPreference = "Stop"

$logPath = Join-Path $PSScriptRoot "repair_hotspot_internet_sharing.log"

Start-Transcript -Path $logPath -Force | Out-Null

function Get-HotspotAdapterName {
    param([string]$PreferredName)

    if ($PreferredName) {
        $preferredAdapter = Get-NetAdapter -Name $PreferredName -ErrorAction SilentlyContinue
        if ($preferredAdapter -and $preferredAdapter.Status -eq "Up") {
            return $preferredAdapter.Name
        }
    }

    $ipAdapter = Get-NetIPAddress -AddressFamily IPv4 -IPAddress "192.168.137.1" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($ipAdapter) {
        return $ipAdapter.InterfaceAlias
    }

    $wifiDirectAdapter = Get-NetAdapter -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Status -eq "Up" -and
            (
                $_.InterfaceDescription -like "*Wi-Fi Direct Virtual Adapter*" -or
                $_.Name -like "Local Area Connection*"
            )
        } |
        Sort-Object Name |
        Select-Object -First 1

    if ($wifiDirectAdapter) {
        return $wifiDirectAdapter.Name
    }

    return $null
}

function Start-MobileHotspotIfNeeded {
    $existingHotspot = Get-HotspotAdapterName -PreferredName $PrivateName
    if ($existingHotspot) {
        return $existingHotspot
    }

    Write-Host "Mobile Hotspot adapter is not active. Starting Windows tethering..."
    try {
        Add-Type -AssemblyName System.Runtime.WindowsRuntime
        $profile = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
        if ($profile) {
            $manager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($profile)
            if ($manager.TetheringOperationalState -ne "On") {
                [void]$manager.StartTetheringAsync()
            }
        }
    } catch {
        Write-Warning "Could not start Mobile Hotspot automatically: $($_.Exception.Message)"
    }

    for ($attempt = 1; $attempt -le 12; $attempt++) {
        Start-Sleep -Seconds 2
        $hotspotName = Get-HotspotAdapterName -PreferredName $PrivateName
        if ($hotspotName) {
            return $hotspotName
        }
    }

    return $null
}

function Get-SharingConnectionByName {
    param(
        [object]$NetShare,
        [array]$Connections,
        [string]$Name
    )

    foreach ($connection in $Connections) {
        $properties = $NetShare.NetConnectionProps($connection)
        if ($properties.Name -eq $Name) {
            return $connection
        }
    }

    return $null
}

$publicName = $PublicName
$privateName = Start-MobileHotspotIfNeeded
if (-not $privateName) {
    throw "Hotspot adapter was not found. Turn on Windows Mobile Hotspot, then rerun this script."
}

Write-Host "Repairing Windows Internet Connection Sharing..."
Write-Host "Internet adapter: $publicName"
Write-Host "Hotspot adapter : $privateName"

Start-Service SharedAccess -ErrorAction SilentlyContinue
Start-Service icssvc -ErrorAction SilentlyContinue

Write-Host "Prioritising Ethernet as the internet route..."
Set-NetIPInterface -InterfaceAlias $publicName -AddressFamily IPv4 -InterfaceMetric 5 -ErrorAction SilentlyContinue
Set-NetIPInterface -InterfaceAlias "Wi-Fi" -AddressFamily IPv4 -InterfaceMetric 75 -ErrorAction SilentlyContinue
Get-NetRoute -AddressFamily IPv4 -DestinationPrefix "0.0.0.0/0" -InterfaceAlias "Wi-Fi" -ErrorAction SilentlyContinue |
    Where-Object { (Get-NetAdapter -Name "Wi-Fi" -ErrorAction SilentlyContinue).Status -ne "Up" } |
    Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue

Write-Host "Restoring hotspot gateway address..."
netsh interface ip set address name="$privateName" static 192.168.137.1 255.255.255.0 | Write-Host

$netShare = New-Object -ComObject HNetCfg.HNetShare
$connections = @($netShare.EnumEveryConnection())

$publicConnection = Get-SharingConnectionByName -NetShare $netShare -Connections $connections -Name $publicName
$privateConnection = Get-SharingConnectionByName -NetShare $netShare -Connections $connections -Name $privateName

if (-not $publicConnection) {
    throw "Public internet adapter not found: $publicName"
}
if (-not $privateConnection) {
    throw "Hotspot adapter not found in Internet Connection Sharing: $privateName"
}

foreach ($connection in $connections) {
    $properties = $netShare.NetConnectionProps($connection)
    $configuration = $netShare.INetSharingConfigurationForINetConnection($connection)
    if ($configuration.SharingEnabled) {
        Write-Host "Disabling existing sharing on $($properties.Name)"
        $configuration.DisableSharing()
        Start-Sleep -Milliseconds 500
    }
}

# 0 = public/shared internet adapter, 1 = private/home hotspot adapter.
$netShare.INetSharingConfigurationForINetConnection($publicConnection).EnableSharing(0)
$netShare.INetSharingConfigurationForINetConnection($privateConnection).EnableSharing(1)

Set-DnsClientServerAddress -InterfaceAlias $publicName -ServerAddresses 10.4.4.24,8.8.8.8,8.8.4.4 -ErrorAction SilentlyContinue
Set-NetConnectionProfile -InterfaceAlias $publicName -NetworkCategory Private -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "Internet sharing repaired."
Write-Host "Ask hotspot clients to forget/reconnect to the hotspot, then test browsing."
Stop-Transcript | Out-Null
