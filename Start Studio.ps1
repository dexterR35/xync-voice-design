[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$StartMenuShortcut,
    [switch]$Team
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($Team) {
    if (!$env:STUDIO_HOST) {
        $interfaces = Get-NetIPConfiguration | Where-Object { $_.NetAdapter.Status -eq 'Up' } |
            Sort-Object @{Expression={ if ($_.IPv4DefaultGateway) { 0 } else { 1 } }}, InterfaceIndex
        $env:STUDIO_HOST = $interfaces.IPv4Address.IPAddress | Where-Object {
            $_ -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)'
        } | Select-Object -First 1
        if (!$env:STUDIO_HOST) { throw 'Connect to a private network or set STUDIO_HOST to your private LAN IPv4 address.' }
    }
    if (!$env:STUDIO_PORT) { $env:STUDIO_PORT = '7866' }
}
$studioAddress = if ($env:STUDIO_HOST) { $env:STUDIO_HOST } else { '127.0.0.1' }
$studioPort = if ($env:STUDIO_PORT) { [int]$env:STUDIO_PORT } else { 7865 }
if ($studioPort -lt 1 -or $studioPort -gt 65535) { throw 'STUDIO_PORT must be between 1 and 65535.' }
$privateHost = $studioAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)'
if ($privateHost) {
    $parsed = $null
    $privateHost = [Net.IPAddress]::TryParse($studioAddress, [ref]$parsed) -and $parsed.ToString() -eq $studioAddress
}
if ((!$privateHost -and $studioAddress -notin @('127.0.0.1', 'localhost')) -or ($Team -and !$privateHost)) {
    throw 'Choose a private LAN IPv4 address for team access, or use the local launcher on 127.0.0.1.'
}
if ([bool]$env:STUDIO_TLS_CERT -ne [bool]$env:STUDIO_TLS_KEY) {
    throw 'Set both STUDIO_TLS_CERT and STUDIO_TLS_KEY to enable HTTPS.'
}
$scheme = if ($env:STUDIO_TLS_CERT) { 'https' } else { 'http' }
$url = "${scheme}://${studioAddress}:$studioPort"

function Test-Studio {
    try { return (Invoke-RestMethod "$url/api/health" -TimeoutSec 2).studio -eq 'formant' }
    catch { return $false }
}

function Initialize-NativeRuntime {
    $system = [Environment]::GetFolderPath('System')
    if ((Test-Path -LiteralPath "$system/msvcp140.dll") -and (Test-Path -LiteralPath "$system/vcruntime140_1.dll")) { return }
    Write-Host 'Installing the Microsoft Visual C++ x64 runtime for the local audio engines.'
    $toolsDir = Join-Path $PSScriptRoot '.studio-tools'
    [void](New-Item -ItemType Directory -Path $toolsDir -Force)
    $setup = Join-Path $toolsDir 'vc_redist.x64.exe'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -UseBasicParsing 'https://aka.ms/vc14/vc_redist.x64.exe' -OutFile $setup
    $signature = Get-AuthenticodeSignature -LiteralPath $setup
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(^|,\s*)O=Microsoft Corporation(,|$)') {
        throw 'The Windows runtime installer did not pass Microsoft signature verification.'
    }
    $result = Start-Process -FilePath $setup -ArgumentList '/install /passive /norestart' -Verb RunAs -WindowStyle Hidden -PassThru -Wait
    if ($result.ExitCode -eq 3010) { throw 'Windows installed the native audio runtime. Restart Windows and open the studio again.' }
    if ($result.ExitCode -ne 0) { throw "The Microsoft runtime installer returned $($result.ExitCode). Run the launcher again after installation." }
}

function Get-StudioUv {
    $local = Join-Path $PSScriptRoot '.studio-tools/uv.exe'
    if (Test-Path -LiteralPath $local) { return $local }
    $command = Get-Command uv.exe -ErrorAction SilentlyContinue
    if ($command) {
        $foundVersion = & $command.Source --version 2>$null
        if ($foundVersion -match '^uv (\d+\.\d+\.\d+)' -and [version]$Matches[1] -ge [version]'0.13.8') {
            return $command.Source
        }
    }

    Write-Host 'Downloading the local Python installer...'
    $toolsDir = Split-Path -Parent $local
    [void](New-Item -ItemType Directory -Path $toolsDir -Force)
    $archive = Join-Path $toolsDir 'uv.zip'
    $expected = '529e78a9cec6cd7e3e014f7ecd8bda0c113969d4ed0f2efeedb85c30943325b8'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/download/0.13.8/uv-x86_64-pc-windows-msvc.zip' -OutFile $archive
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expected) {
        throw 'The downloaded installer did not match its checksum. Open the launcher again to retry.'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $toolsDir -Force
    Remove-Item -LiteralPath $archive
    return $local
}

function Start-StudioServer {
    Initialize-NativeRuntime
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    $ready = $false
    if (Test-Path -LiteralPath $python) {
        try {
            & $python -I -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' 2>$null
            $ready = $LASTEXITCODE -eq 0
        } catch {}
    }
    if (!$ready) {
        Write-Progress -Activity 'Starting Xync Voice Design' -Status 'Preparing Python 3.12' -PercentComplete 10
        $uv = Get-StudioUv
        $previous = Join-Path $PSScriptRoot '.venv'
        if (Test-Path -LiteralPath $previous) {
            Rename-Item -LiteralPath $previous -NewName ('.venv.previous-' + [guid]::NewGuid().ToString('N'))
        }
        & $uv venv --python 3.12 $previous
        if ($LASTEXITCODE) { throw 'Could not prepare Python 3.12. Check the installer output and retry.' }
    }
    # Discover the installer now, so first use of an optional engine also works.
    $null = Get-StudioUv
    Write-Progress -Activity 'Starting Xync Voice Design' -Status 'Checking studio dependencies' -PercentComplete 35
    & $python studio_setup.py core
    if ($LASTEXITCODE) { throw 'Studio dependency setup failed. Review the output above and launch again.' }

    Write-Progress -Activity 'Starting Xync Voice Design' -Status 'Opening the audio workspace' -PercentComplete 80
    $logSuffix = if ($studioPort -eq 7865) { '' } else { "-$studioPort" }
    $errorLog = Join-Path $PSScriptRoot "engine$logSuffix.log"
    $serverPid = & $python studio_setup.py serve
    if ($LASTEXITCODE) { throw "Studio failed to launch. Check $errorLog." }
    $process = Get-Process -Id ([int]$serverPid) -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 90; $i++) {
        if (Test-Studio) { return }
        if (!$process -or $process.HasExited) {
            throw "Studio failed to start at $url. Check $errorLog for a port conflict or configuration error."
        }
        Start-Sleep -Milliseconds 500
    }
    throw "Could not reach $url. Check the address, TLS certificate and $errorLog."
}

# Serialize double clicks, including initial installation, without a stale lock file.
$mutex = New-Object Threading.Mutex($false, "Local\XyncVoiceDesignLauncher-$studioPort")
$owned = $false
try {
    try { $owned = $mutex.WaitOne() } catch [Threading.AbandonedMutexException] { $owned = $true }
    $running = Test-Studio
    if (!$running) {
        if ($Team -and !$env:STUDIO_PASSWORD) {
            $bytes = New-Object byte[] 18
            $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
            $env:STUDIO_PASSWORD = [Convert]::ToBase64String($bytes)
        }
        Start-StudioServer
    }
    if ($StartMenuShortcut) {
        $menu = [Environment]::GetFolderPath('Programs')
        $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $menu 'Xync Voice Design.lnk'))
        $shortcut.TargetPath = Join-Path $PSScriptRoot 'Start Studio.cmd'
        $shortcut.WorkingDirectory = $PSScriptRoot
        $shortcut.Save()
    }
    Write-Progress -Activity 'Starting Xync Voice Design' -Completed
    Write-Host "Xync Voice Design is ready at $url"
    if ($Team) {
        if ($scheme -eq 'http') { Write-Host 'HTTP sends the password and audio unencrypted. Use a trusted private network or configure studio TLS.' }
        if ($running) { Write-Host 'The team studio is already running. Use the password from its original launch.' }
        else {
            Write-Host 'Share the address and credentials with your team on this private network.'
            Write-Host 'Username: studio'
            Write-Host "Password: $env:STUDIO_PASSWORD"
        }
    }
    if (!$NoBrowser) { Start-Process $url }
} finally {
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
