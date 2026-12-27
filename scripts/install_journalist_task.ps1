#Requires -Version 5.1
<#
.SYNOPSIS
    Register (or remove) the LexBrief scheduled journalist task.

.DESCRIPTION
    Creates one task that runs scripts\run_journalist.cmd every N hours. The task
    is deliberately configured so the 8 GB laptop keeps working unattended:

      MultipleInstances             IgnoreNew
      StartWhenAvailable            True
      DisallowStartIfOnBatteries    False
      StopIfGoingOnBatteries        False
      ExecutionTimeLimit            unlimited (PT0S)
      RestartCount / Interval       2 / 15 minutes
      RunLevel                      Highest

    The default principal is the current user with S4U (no stored password, runs
    while logged off). Use -UsePassword if the S4U task cannot reach something it
    needs; the password is prompted for and handed straight to Task Scheduler.

    Run this script from an elevated PowerShell prompt. OLLAMA MUST BE RUNNING
    when the task fires: an S4U task runs in the background session, so it can
    only use a local Ollama server that is already running.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1 -EveryHours 1 -Force

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$TaskName = "LexBrief Journalist",
    # Divisors of 24 so the daily trigger and the 1-day repetition line up.
    [ValidateSet(1, 2, 3, 4, 6, 8, 12)]
    [int]$EveryHours = 2,
    [string]$User = "$env:USERDOMAIN\$env:USERNAME",
    [switch]$UsePassword,
    [switch]$Force,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

function Test-Elevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Elevated)) {
    Write-Error "Run this script from an elevated PowerShell (Run as Administrator)."
    exit 1
}

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        Write-Host "Scheduled task '$TaskName' is not registered."
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'."
    exit 0
}

$project = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $project "scripts\run_journalist.cmd"
$venv = Join-Path $project ".venv\Scripts\python.exe"

if (-not (Test-Path $runner)) {
    Write-Error "Run wrapper not found: $runner"
    exit 1
}
if (-not (Test-Path $venv)) {
    Write-Error "LexBrief venv not found: $venv`nCreate it first: python -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements.txt"
    exit 1
}

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    if (-not $Force) {
        Write-Error "Task '$TaskName' already exists. Pass -Force to replace it."
        exit 1
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

$startAt = (Get-Date).AddMinutes(2)
$taskAction = New-ScheduledTaskAction `
    -Execute "$env:SystemRoot\System32\cmd.exe" `
    -Argument ('/c ""{0}""' -f $runner) `
    -WorkingDirectory $project

# A daily trigger whose repetition covers one full day. This repeats indefinitely
# without relying on a multi-year RepetitionDuration, which some builds reject.
$taskTrigger = New-ScheduledTaskTrigger -Daily -At $startAt
$taskTrigger.Repetition = (New-ScheduledTaskTrigger `
    -Once `
    -At $startAt `
    -RepetitionInterval (New-TimeSpan -Hours $EveryHours) `
    -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
$taskTrigger.Repetition.StopAtDurationEnd = $false

$taskSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 2 `
    -RestartInterval (New-TimeSpan -Minutes 15)

$description = (
    "LexBrief: scrape selected news sources, process new articles, and generate " +
    "up to two DeepSeek-R1 briefs. One run at a time; overlap is ignored."
)

if ($UsePassword) {
    Write-Host "Task Scheduler needs the Windows password for $User."
    $credential = Get-Credential -UserName $User -Message "Windows password for the LexBrief task account"
    if ($null -eq $credential) {
        Write-Error "No credential supplied; the task was not created."
        exit 1
    }
    $secret = $credential.GetNetworkCredential().Password
    try {
        Register-ScheduledTask `
            -TaskName $TaskName `
            -Action $taskAction `
            -Trigger $taskTrigger `
            -Settings $taskSettings `
            -Description $description `
            -User $credential.UserName `
            -Password $secret `
            -RunLevel Highest | Out-Null
    }
    finally {
        Remove-Variable secret -ErrorAction SilentlyContinue
    }
}
else {
    $principal = New-ScheduledTaskPrincipal `
        -UserId $User `
        -LogonType S4U `
        -RunLevel Highest
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $taskAction `
        -Trigger $taskTrigger `
        -Settings $taskSettings `
        -Description $description `
        -Principal $principal | Out-Null
}

$task = Get-ScheduledTask -TaskName $TaskName
$registeredRunLevel = $task.Principal.RunLevel
Write-Host ""
Write-Host "Registered '$TaskName' for $User ($registeredRunLevel)."
Write-Host ("Next run: {0}" -f (Get-ScheduledTaskInfo -TaskName $TaskName).NextRunTime)
Write-Host ("Every {0} hour(s); action: {1}" -f $EveryHours, $runner)
Write-Host ""
Write-Host "Effective task settings:"
$task.Settings | Select-Object `
    MultipleInstances,
    StartWhenAvailable,
    DisallowStartIfOnBatteries,
    StopIfGoingOnBatteries,
    ExecutionTimeLimit,
    RestartCount,
    RestartInterval | Format-List
Write-Host "Useful commands:"
Write-Host "  Get-ScheduledTaskInfo -TaskName '$TaskName'"
Write-Host "  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "  scripts\run_journalist.cmd --skip-scrape --skip-process"
Write-Host ""
Write-Host "Before the first run: run scripts\apply_power.cmd as Administrator and make sure Ollama is running."
exit 0
