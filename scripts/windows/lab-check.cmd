<# :
@echo off
rem ---------------------------------------------------------------------------
rem Lab check for Windows: double-click this file.
rem It checks the connection to the home lab and saves a report on the Desktop.
rem Nothing is changed on this computer. Send the report file to the lab owner.
rem (This file is a batch launcher + PowerShell script in one file.)
rem ---------------------------------------------------------------------------
setlocal
set "LABCHECK_SELF=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Invoke-Expression ([System.IO.File]::ReadAllText($env:LABCHECK_SELF))"
echo.
pause
exit /b
#>

# ---- Settings (the lab owner may change these) -----------------------------
$SshUser  = ''       # lab user name if this person has an SSH account (e.g. 'anna'); '' = no account
$LabNodes = @('raspberrypi', 'nvidia-jetson-orin-nx')
$Gateway  = 'raspberrypi'
# ----------------------------------------------------------------------------

$ErrorActionPreference = 'Continue'
$results = New-Object System.Collections.Generic.List[object]
$details = New-Object System.Text.StringBuilder

function Add-Result($Status, $Check, $Info) {
    $results.Add([pscustomobject]@{ Status = $Status; Check = $Check; Info = $Info }) | Out-Null
    $color = 'Gray'
    if ($Status -eq 'OK')    { $color = 'Green' }
    if ($Status -eq 'CHECK') { $color = 'Yellow' }
    if ($Status -eq 'FAIL')  { $color = 'Red' }
    Write-Host ("[{0,-5}] {1}: {2}" -f $Status, $Check, $Info) -ForegroundColor $color
}

function Add-Detail($Title, $Text) {
    [void]$details.AppendLine("===== $Title =====")
    [void]$details.AppendLine((($Text | Out-String).TrimEnd()))
    [void]$details.AppendLine('')
}

function Test-Tcp($HostName, $Port, $ReadBanner) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync($HostName, $Port)
        if (-not $task.Wait(5000)) { return @{ Open = $false; Banner = ''; Error = 'timed out' } }
        $banner = ''
        if ($ReadBanner) {
            try {
                $stream = $client.GetStream()
                $stream.ReadTimeout = 5000
                $buf = New-Object byte[] 256
                $n = $stream.Read($buf, 0, 256)
                $banner = [System.Text.Encoding]::ASCII.GetString($buf, 0, $n).Trim()
            } catch { }
        }
        return @{ Open = $true; Banner = $banner; Error = '' }
    } catch {
        $msg = $_.Exception.Message
        if ($_.Exception.InnerException) { $msg = $_.Exception.InnerException.Message }
        if ($_.Exception.InnerException -and $_.Exception.InnerException.InnerException) {
            $msg = $_.Exception.InnerException.InnerException.Message
        }
        return @{ Open = $false; Banner = ''; Error = $msg }
    } finally {
        $client.Close()
    }
}

Write-Host ''
Write-Host 'Lab check: this takes about one minute. Please wait...' -ForegroundColor Cyan
Write-Host ''

# ---- 1. Tailscale installed and connected ----------------------------------
$ts = $null
$cmd = Get-Command tailscale.exe -ErrorAction SilentlyContinue
if ($cmd) { $ts = $cmd.Source }
elseif (Test-Path "$env:ProgramFiles\Tailscale\tailscale.exe") { $ts = "$env:ProgramFiles\Tailscale\tailscale.exe" }

$st = $null
if (-not $ts) {
    Add-Result 'FAIL' 'Tailscale installed' 'not found: install it from https://tailscale.com/download/windows'
} else {
    Add-Result 'OK' 'Tailscale installed' ((& $ts version 2>&1 | Select-Object -First 1) -join '')
    try {
        $json = (& $ts status --json 2>$null | Out-String)
        $st = $json | ConvertFrom-Json
    } catch { $st = $null }
    Add-Detail 'tailscale status' (& $ts status 2>&1)

    if (-not $st -or $st.BackendState -ne 'Running') {
        $state = 'unknown'
        if ($st) { $state = $st.BackendState }
        Add-Result 'FAIL' 'Tailscale connected' "state: $state (open Tailscale from the taskbar and log in)"
        $st = $null
    } else {
        $login = ''
        $u = $st.User.PSObject.Properties[[string]$st.Self.UserID]
        if ($u) { $login = $u.Value.LoginName }
        Add-Result 'OK' 'Tailscale connected' "logged in as $login"
    }
}

# ---- 2. Which devices are visible -------------------------------------------
if ($st) {
    $peers = @()
    if ($st.Peer) { $peers = @($st.Peer.PSObject.Properties | ForEach-Object { $_.Value }) }
    $myId = $st.Self.UserID

    foreach ($node in $LabNodes) {
        $p = $peers | Where-Object { (($_.DNSName -split '\.')[0]).ToLower() -eq $node } | Select-Object -First 1
        if (-not $p)        { Add-Result 'FAIL' "Lab computer $node" 'not visible (not invited yet, or wrong account?)' }
        elseif (-not $p.Online) { Add-Result 'FAIL' "Lab computer $node" 'visible but offline' }
        else                { Add-Result 'OK'   "Lab computer $node" 'visible and online' }
    }

    $others = @($peers | Where-Object { -not $_.Tags -and $_.UserID -ne $myId })
    if ($others.Count -eq 0) {
        Add-Result 'OK' 'Other people''s devices' 'none visible (as expected)'
    } else {
        $names = ($others | ForEach-Object { ($_.DNSName -split '\.')[0] }) -join ', '
        Add-Result 'CHECK' 'Other people''s devices' "$($others.Count) visible: $names"
    }
}

# ---- 3. Names and connection -------------------------------------------------
foreach ($node in $LabNodes) {
    try {
        [void][System.Net.Dns]::GetHostAddresses($node)
        Add-Result 'OK' "Name lookup $node" 'found'
    } catch {
        Add-Result 'FAIL' "Name lookup $node" 'not found (is Tailscale on?)'
    }
    if ($ts -and $st) {
        $out = (& $ts ping -c 3 --timeout=5s $node 2>&1 | Out-String)
        Add-Detail "tailscale ping $node" $out
        if ($out -match 'pong from') {
            $via = 'unknown path'
            if ($out -match 'via (DERP\([^)]*\))') { $via = "relayed via $($Matches[1]) (works, a bit slower)" }
            elseif ($out -match 'via \S+')    { $via = 'direct connection' }
            $ms = ''
            if ($out -match 'in (\d+(\.\d+)?m?s)') { $ms = ", $($Matches[1])" }
            Add-Result 'OK' "Tailscale ping $node" "$via$ms"
        } else {
            Add-Result 'FAIL' "Tailscale ping $node" 'no reply'
        }
    }
}

# ---- 4. Ports -----------------------------------------------------------------
foreach ($node in $LabNodes) {
    $r = Test-Tcp $node 22 $true
    if ($r.Open -and $r.Banner -like 'SSH-*') { Add-Result 'OK'   "SSH port $node" 'reachable' }
    elseif ($r.Open)                          { Add-Result 'CHECK' "SSH port $node" "open, unexpected answer: $($r.Banner)" }
    else                                      { Add-Result 'FAIL' "SSH port $node" $r.Error }
}
$r = Test-Tcp $Gateway 443 $false
if ($r.Open) { Add-Result 'OK'   "Web port $Gateway (443)" 'reachable' }
else         { Add-Result 'INFO' "Web port $Gateway (443)" "not answering ($($r.Error)); expected until the lab's web pages are online" }

# ---- 5. SSH login -------------------------------------------------------------
$ssh = Get-Command ssh.exe -ErrorAction SilentlyContinue
if (-not $ssh) {
    Add-Result 'INFO' 'SSH login' 'OpenSSH client not installed (only needed for an SSH account)'
} else {
    $user = $SshUser
    if (-not $user) { $user = 'visitor-test' }
    foreach ($node in $LabNodes) {
        $out = (& ssh.exe -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL "$user@$node" 'echo LAB-LOGIN-OK' 2>&1 | ForEach-Object { "$_" } | Out-String)
        Add-Detail "ssh $user@$node" $out
        if ($out -match 'LAB-LOGIN-OK') {
            Add-Result 'OK' "SSH login $node" "logged in as $user"
        } elseif ($out -match 'Permission denied') {
            if ($SshUser) { Add-Result 'FAIL' "SSH login $node" "refused for $user (key not added, or wrong user name)" }
            else          { Add-Result 'OK'   "SSH login $node" 'refused without an account (as expected)' }
        } else {
            $first = ($out -split "`r?`n" | Where-Object { $_ -and $_ -notmatch '^Warning: Permanently added' } | Select-Object -First 1)
            Add-Result 'FAIL' "SSH login $node" $first
        }
    }
}

# ---- 6. Network details (for the lab owner) -----------------------------------
if ($ts) { Add-Detail 'tailscale netcheck' (& $ts netcheck 2>&1) }

# ---- Report ---------------------------------------------------------------------
$os = ''
try { $os = (Get-CimInstance Win32_OperatingSystem).Caption } catch { $os = [Environment]::OSVersion.VersionString }
$nOk    = @($results | Where-Object { $_.Status -eq 'OK' }).Count
$nCheck = @($results | Where-Object { $_.Status -eq 'CHECK' }).Count
$nFail  = @($results | Where-Object { $_.Status -eq 'FAIL' }).Count

$report = New-Object System.Text.StringBuilder
[void]$report.AppendLine('LAB CHECK REPORT')
[void]$report.AppendLine("Date:     $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
[void]$report.AppendLine("Computer: $env:COMPUTERNAME ($os)")
[void]$report.AppendLine("Result:   $nOk OK, $nCheck to check, $nFail failed")
[void]$report.AppendLine('')
[void]$report.AppendLine(($results | Format-Table -AutoSize -Wrap | Out-String -Width 200).TrimEnd())
[void]$report.AppendLine('')
[void]$report.AppendLine('DETAILS')
[void]$report.AppendLine('')
[void]$report.Append($details.ToString())

$desktop = [Environment]::GetFolderPath('Desktop')
$log = Join-Path $desktop ("lab-check-{0}-{1}.txt" -f $env:COMPUTERNAME, (Get-Date -Format 'yyyy-MM-dd_HHmm'))
Set-Content -Path $log -Value $report.ToString() -Encoding UTF8

Write-Host ''
Write-Host "Result: $nOk OK, $nCheck to check, $nFail failed" -ForegroundColor Cyan
Write-Host ''
Write-Host 'Report saved on your Desktop:' -ForegroundColor Cyan
Write-Host "  $log"
Write-Host 'Please send this file to the lab owner (email or chat).' -ForegroundColor Cyan
Start-Process explorer.exe -ArgumentList "/select,`"$log`""
