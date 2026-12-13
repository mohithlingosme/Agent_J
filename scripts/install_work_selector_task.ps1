#Requires -Version 5.1
<#
.SYNOPSIS
    Register, audit or remove the hourly desktop-migration work selector.

.DESCRIPTION
    One task: every hour, run scripts\work_tick.cmd, which selects at most one
    task from docs\DESKTOP_MIGRATION_BACKLOG.md and records the claim in the
    durable jobs table. The task loads no model, touches no network and takes
    about a second; it is safe to run beside a journalist pass.

    Deliberately registered as the current user with the default (interactive)
    logon and no elevated run level, so it does not need an administrator
    prompt. The consequence is a console window for about a second each hour,
    and no run while nobody is signed in. If that becomes annoying, the same
    script can register with -Background, which uses S4U and therefore needs an
    elevated prompt once.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_work_selector_task.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_work_selector_task.ps1 -Status

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_work_selector_task.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$TaskName = "LexBrief Work Selector",
    [switch]$Status,
    [switch]$Uninstall,
    [switch]$Background,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $project "scripts\work_tick.cmd"

function Test-Elevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Show-Status {
    param([string]$Name)
    $task = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "Scheduled task '$Name' is not registered."
        return 2
    }
    $info = Get-ScheduledTaskInfo -TaskName $Name
    $action = @($task.Actions)[0]
    Write-Host "Task:        $($task.TaskName)"
    Write-Host "State:       $($task.State)"
    Write-Host "Action:      $($action.Execute) $($action.Arguments)"
    Write-Host "Repeat:      $((@($task.Triggers)[0]).Repetition.Interval)"
    Write-Host "Next run:    $($info.NextRunTime)"
    Write-Host "Last run:    $($info.LastRunTime) (result $($info.LastTaskResult))"
    return 0
}

if ($Status) {
    exit (Show-Status -Name $TaskName)
}

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        Write-Host "Scheduled task '$TaskName' is not registered."
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'. The selector itself still runs on demand:"
    Write-Host "  scripts\work.cmd tick"
    exit 0
}

if (-not (Test-Path $runner)) {
    Write-Error "Selector wrapper not found: $runner"
    exit 1
}

if ((Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) -and -not $Force) {
    Write-Error "Task '$TaskName' already exists. Pass -Force to replace it, or -Status to read it."
    exit 1
}

$startAt = (Get-Date).AddMinutes(1)
$action = New-ScheduledTaskAction `
    -Execute "$env:SystemRoot\System32\cmd.exe" `
    -Argument ('/c ""{0}""' -f $runner) `
    -WorkingDirectory $project

$trigger = New-ScheduledTaskTrigger -Daily -At $startAt
$trigger.Repetition = (New-ScheduledTaskTrigger `
    -Once `
    -At $startAt `
    -RepetitionInterval (New-TimeSpan -Hours 1) `
    -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
$trigger.Repetition.StopAtDurationEnd = $false

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

$description = (
    "LexBrief desktop migration: select one task per hour from " +
    "docs\DESKTOP_MIGRATION_BACKLOG.md through scripts\work.cmd tick. " +
    "No model, no network, one jobs row."
)

if ($Background) {
    if (-not (Test-Elevated)) {
        Write-Error "-Background (S4U) needs an elevated prompt. Run without it for an interactive task."
        exit 1
    }
    $principal = New-ScheduledTaskPrincipal `
        -UserId "$env:USERDOMAIN\$env:USERNAME" `
        -LogonType S4U `
        -RunLevel Highest
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Settings $settings -Description $description -Principal $principal -Force | Out-Null
}
else {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Settings $settings -Description $description -Force | Out-Null
}

Write-Host "Registered '$TaskName' (every hour, interactive, no elevation)."
Show-Status -Name $TaskName | Out-Null
Write-Host ""
Write-Host "Read it back:   powershell -File scripts\install_work_selector_task.ps1 -Status"
Write-Host "Remove it:      powershell -File scripts\install_work_selector_task.ps1 -Uninstall"
Write-Host "Run it now:     Start-ScheduledTask -TaskName '$TaskName'"
exit 0
