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
    while logged off). Use -LogonType Password, or the legacy -UsePassword switch,
    if the S4U task cannot reach something it needs; the password is prompted for
    and handed straight to Task Scheduler.

    Run this script from an elevated PowerShell prompt. OLLAMA MUST BE RUNNING
    when the task fires: an S4U task runs in the background session, so it can
    only use a local Ollama server that is already running.

    WHAT IT DOES AFTER REGISTERING
    ------------------------------
    It reads the task back out of Task Scheduler and compares every setting above
    against what this script asked for, then prints one row per fact. A row that
    says DIFFER means Windows kept a different value than the script requested --
    which is how a task that reads "Run only when user is logged on" ends up
    sitting beside a script that requests S4U, for months, unnoticed. Read that
    comparison without touching anything using -Audit, and expect a non-zero exit
    code whenever the live task and this script disagree.

    Registering or removing the task terminates whatever instance is running,
    which on this machine means killing a journalist pass mid-stage and leaving a
    0xC000013A Last Result. The script therefore refuses to do either while the
    journalist lock is held by a live process. Pass -AllowWhileRunning to insist.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1 -EveryHours 1 -Force

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1 -Audit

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
    [ValidateSet('S4U', 'Interactive', 'Password')]
    [string]$LogonType = 'S4U',
    [switch]$UsePassword,
    [switch]$Audit,
    [switch]$AllowWhileRunning,
    [switch]$Force,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

# Exit codes. 3 is the one that matters: the task exists but is not the task this
# script describes, so the production path is running on settings nobody chose.
$EXIT_OK = 0
$EXIT_ERROR = 1
$EXIT_MISMATCH = 3

function Test-Elevated {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# -UsePassword predates -LogonType; keep it working and let it decide.
if ($UsePassword -and -not $PSBoundParameters.ContainsKey('LogonType')) {
    $LogonType = 'Password'
}

$project = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $project "scripts\run_journalist.cmd"
$venv = Join-Path $project ".venv\Scripts\python.exe"
$journalistLock = Join-Path $project "data\logs\journalist\journalist.lock"

$description = (
    "LexBrief: scrape selected news sources, process new articles, and generate " +
    "up to two DeepSeek-R1 briefs. One run at a time; overlap is ignored."
)

function ConvertFrom-Duration {
    # Task Scheduler hands durations back as ISO-8601 strings in some builds and as
    # TimeSpan in others; compare the parsed value, never the spelling.
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [TimeSpan]) { return $Value }
    try { return [Xml.XmlConvert]::ToTimeSpan([string]$Value) } catch { return $null }
}

function Format-Duration {
    param($Value)
    if ($null -eq $Value) { return "(not set)" }
    if ($Value.TotalSeconds -eq 0) { return "PT0S (unlimited)" }
    if (($Value.TotalHours -ge 1) -and (([int]$Value.TotalMinutes % 60) -eq 0)) {
        return "PT{0}H" -f [int]$Value.TotalHours
    }
    return "PT{0}M" -f [int]$Value.TotalMinutes
}

function Get-AccountName {
    # Task Scheduler stores the principal as a SID and this build hands back a bare
    # "mohit" for it, while the script was given "LATITUDE\mohit". Both sides go
    # through a SID and back so the three spellings arrive as the same string; an
    # audit that compared them verbatim would report a difference that is not there.
    param([string]$Id)
    if ([string]::IsNullOrWhiteSpace($Id)) { return $null }
    try {
        if ($Id -match '^S-1-\d') {
            return (New-Object Security.Principal.SecurityIdentifier($Id)).Translate(
                [Security.Principal.NTAccount]).Value
        }
        $sid = (New-Object Security.Principal.NTAccount($Id)).Translate(
            [Security.Principal.SecurityIdentifier])
        return $sid.Translate([Security.Principal.NTAccount]).Value
    }
    catch { return $Id }
}

function Format-Fact {
    param([string]$Text, [int]$Width)
    if ([string]::IsNullOrEmpty($Text)) { return "(empty)" }
    if ($Text.Length -le $Width) { return $Text.PadRight($Width) }
    return $Text.Substring(0, $Width - 3) + "..."
}

function New-FactRow {
    param(
        [string]$Name,
        [string]$Requested,
        [string]$Registered,
        # $null means "compare the two strings"; a value means the caller already
        # decided, which is needed wherever the display strings differ from the
        # comparison basis (an account shown as DOMAIN\user, a SID stored, etc).
        # Typed [object] on purpose: a [Nullable[bool]] parameter loses .HasValue
        # once PowerShell binds it, so the explicit test silently never fired.
        [object]$Equal = $null,
        [switch]$Info
    )
    if ($Info) {
        $verdict = "info"
    }
    elseif ($null -ne $Equal) {
        $verdict = $(if ($Equal) { "match" } else { "DIFFER" })
    }
    else {
        $verdict = $(if ($Requested -eq $Registered) { "match" } else { "DIFFER" })
    }
    return [pscustomobject]@{
        Setting    = $Name
        Requested  = $Requested
        Registered = $Registered
        Verdict    = $verdict
    }
}

function Get-JournalistLockOwner {
    # The pass writes its pid into the lock. A live pid there means a pass is mid
    # stage right now, and re-registering the task would end it by force.
    if (-not (Test-Path $journalistLock)) { return $null }
    try {
        $payload = Get-Content -Raw -Path $journalistLock | ConvertFrom-Json
    }
    catch { return $null }
    if ($null -eq $payload -or $null -eq $payload.pid) { return $null }
    $ownerPid = [int]$payload.pid
    if ($ownerPid -le 4) { return $null }
    $proc = Get-Process -Id $ownerPid -ErrorAction SilentlyContinue
    if ($null -eq $proc) { return $null }
    return [pscustomobject]@{ Pid = $ownerPid; Name = $proc.ProcessName; Started = [string]$payload.started_at }
}

function Show-TaskFacts {
    param($Task)

    $principal = $Task.Principal
    $settings = $Task.Settings
    $trigger = @($Task.Triggers)[0]

    $liveLogon = [string]$principal.LogonType
    if ($liveLogon -eq "InteractiveToken") { $liveLogon = "Interactive" }

    $rows = New-Object System.Collections.ArrayList
    $add = { param($row) [void] $rows.Add($row) }

    & $add (New-FactRow "Logon type" $LogonType $liveLogon)
    & $add (New-FactRow "Run level" "Highest" ([string]$principal.RunLevel))
    $liveUserRaw = [string]$principal.UserId
    $wantName = Get-AccountName $User
    $liveName = Get-AccountName $liveUserRaw
    $liveUser = if ($liveName -and ($liveName -ne $liveUserRaw)) { "$liveName (from $liveUserRaw)" } else { $liveUserRaw }
    & $add (New-FactRow "Run as" $wantName $liveUser ([bool]($liveName -eq $wantName)))
    & $add (New-FactRow "Description" $description ([string]$Task.Description))

    $action = @($Task.Actions)[0]
    $expectedCmd = Join-Path $env:SystemRoot "System32\cmd.exe"
    & $add (New-FactRow "Action" $expectedCmd ([string]$action.Execute))
    & $add (New-FactRow "Arguments" ('/c ""{0}""' -f $runner) ([string]$action.Arguments))
    & $add (New-FactRow "Working directory" $project ([string]$action.WorkingDirectory))

    & $add (New-FactRow "Multiple instances" "IgnoreNew" ([string]$settings.MultipleInstances))
    & $add (New-FactRow "Start when available" "True" ([string]$settings.StartWhenAvailable))
    & $add (New-FactRow "Disallow on battery" "False" ([string]$settings.DisallowStartIfOnBatteries))
    & $add (New-FactRow "Stop on battery" "False" ([string]$settings.StopIfGoingOnBatteries))
    & $add (New-FactRow "Execution time limit" "PT0S (unlimited)" (Format-Duration (ConvertFrom-Duration $settings.ExecutionTimeLimit)))
    & $add (New-FactRow "Restart count" "2" ([string]$settings.RestartCount))
    & $add (New-FactRow "Restart interval" "PT15M" (Format-Duration (ConvertFrom-Duration $settings.RestartInterval)))

    if ($null -ne $trigger) {
        $repetition = $trigger.Repetition
        & $add (New-FactRow "Repeat every" ("PT{0}H" -f $EveryHours) ([string]$repetition.Interval))
        & $add (New-FactRow "Repeat for" "PT24H" (Format-Duration (ConvertFrom-Duration $repetition.Duration)))
        & $add (New-FactRow "Stop at duration end" "False" ([string]$repetition.StopAtDurationEnd))
    }

    $info = Get-ScheduledTaskInfo -TaskName $Task.TaskName -ErrorAction SilentlyContinue
    if ($null -ne $info) {
        # LastTaskResult arrives as UInt32 on some builds; the interesting codes are
        # the NTSTATUS values above Int32.MaxValue, so read them as signed.
        $unsigned = [long]$info.LastTaskResult
        if ($unsigned -gt 2147483647L) { $result = $unsigned - 4294967296L } else { $result = $unsigned }
        $note = switch ($result) {
            0 { "ok" }
            267009 { "task is still running (0x41301)" }
            -1073741510 { "console or session event ended the process (0xC000013A)" }
            1 { "the wrapper returned an error" }
            default { "0x{0:X8}" -f [long]($unsigned -band 4294967295L) }
        }
        & $add (New-FactRow "Last run" "(this pass)" ("{0} -> {1}" -f $info.LastRunTime, $note) -Info)
        & $add (New-FactRow "Next run" "(scheduled)" ([string]$info.NextRunTime) -Info)
        if ([int]$info.NumberOfMissedRuns -gt 0) {
            & $add (New-FactRow "Missed runs" "0" ([string]$info.NumberOfMissedRuns) $false)
        }
    }
    & $add (New-FactRow "Task state" "(Ready)" ([string]$Task.State) -Info)

    # Rendered by hand, not Format-Table: Format-Table lays columns out against the
    # host buffer width, which is 120 in a console and something narrower when the
    # output is captured, and it silently truncates the values that matter most.
    $line = "{0,-21}  {1,-34}  {2,-34}  {3}"
    $line -f "Setting", "Requested", "Registered", "" | Write-Host
    $line -f "-------", "---------", "----------", "-------" | Write-Host
    foreach ($row in $rows) {
        $line -f (Format-Fact $row.Setting 21),
                 (Format-Fact $row.Requested 34),
                 (Format-Fact $row.Registered 34),
                 $row.Verdict | Write-Host
    }
    foreach ($row in @($rows | Where-Object { $_.Verdict -eq "DIFFER" })) {
        Write-Host ""
        Write-Host ("  {0}:" -f $row.Setting)
        Write-Host ("    this script requests:  {0}" -f $row.Requested)
        Write-Host ("    Task Scheduler holds:  {0}" -f $row.Registered)
    }

    $differ = @($rows | Where-Object { $_.Verdict -eq "DIFFER" }).Count
    $checked = @($rows | Where-Object { $_.Verdict -ne "info" }).Count
    if ($differ -eq 0) {
        Write-Host "All $checked checked facts match what this script requests."
    }
    else {
        Write-Host ""
        Write-Host "$differ of $checked checked facts DIFFER from what this script requests."
        Write-Host "Task Scheduler is running a configuration nobody chose here. Re-register with -Force"
        Write-Host "once no journalist pass is holding $journalistLock."
    }
    return [pscustomobject]@{ Differ = $differ; Checked = $checked }
}

# -Audit reads Task Scheduler and changes nothing, so it runs unelevated.
if ($Audit) {
    $audited = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $audited) {
        Write-Host "Scheduled task '$TaskName' is not registered."
        exit $EXIT_MISMATCH
    }
    $verdict = Show-TaskFacts -Task $audited
    exit $(if ($verdict.Differ -eq 0) { $EXIT_OK } else { $EXIT_MISMATCH })
}

if (-not (Test-Elevated)) {
    Write-Error "Run this script from an elevated PowerShell (Run as Administrator), or use -Audit to only read."
    exit $EXIT_ERROR
}

$lockOwner = Get-JournalistLockOwner
if ($null -ne $lockOwner -and -not $AllowWhileRunning) {
    Write-Error ("A journalist pass is running (pid {0}, {1}, started {2}). Registering or removing the " -f `
        $lockOwner.Pid, $lockOwner.Name, $lockOwner.Started)
    Write-Host "task kills it mid-stage and leaves a 0xC000013A Last Result. Wait for the pass to finish,"
    Write-Host "or pass -AllowWhileRunning if you mean it."
    exit $EXIT_ERROR
}

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        Write-Host "Scheduled task '$TaskName' is not registered."
        exit $EXIT_OK
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'."
    exit $EXIT_OK
}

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
        exit $EXIT_ERROR
    }
    # Unregister and register are two operations with no atomic replace between them, so a
    # registration that fails -- S4U needs "Log on as a batch job", a Password logon needs a
    # machine that is not offline from a domain controller -- would leave the machine with no
    # task at all. Export the definition first and put it back if the new one is refused.
    $backupRoot = Join-Path $project "data\task-scheduler-backup"
    if (-not (Test-Path $backupRoot)) {
        New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
    }
    $backupPath = Join-Path $backupRoot (
        "{0}_{1}.xml" -f (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ"), ($TaskName -replace '[^\w]', '-'))
    schtasks /Query /TN $TaskName /XML | Set-Content -LiteralPath $backupPath -Encoding Unicode
    Write-Host "Saved the current task definition to $backupPath"
    @((Get-ChildItem -Path $backupRoot -Filter *.xml | Sort-Object LastWriteTime -Descending) |
        Select-Object -Skip 10) | Remove-Item -Force -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
else {
    $backupPath = $null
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

try {
    if ($LogonType -eq 'Password') {
        Write-Host "Task Scheduler needs the Windows password for $User."
        $credential = Get-Credential -UserName $User -Message "Windows password for the LexBrief task account"
        if ($null -eq $credential) {
            Write-Host "No credential supplied, so nothing was changed."
            if ($backupPath) {
                schtasks /Create /TN $TaskName /XML $backupPath /F | Out-Null
                Write-Host "Restored the task from $backupPath"
            }
            exit $EXIT_ERROR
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
        # -LogonType Interactive is what the live task has always had. It is a legitimate
        # choice -- the Ollama tray app starts from this user's Startup folder, so an
        # interactive session has to exist for a brief to be possible anyway -- but it
        # means a logoff or a console close takes the pass down with it, which is the
        # 0xC000013A residue described in docs\RUNBOOK.md. S4U is the default because it
        # lets the pass survive that, and console_guard catches the case anyway.
        $principal = New-ScheduledTaskPrincipal `
            -UserId $User `
            -LogonType $LogonType `
            -RunLevel Highest
        Register-ScheduledTask `
            -TaskName $TaskName `
            -Action $taskAction `
            -Trigger $taskTrigger `
            -Settings $taskSettings `
            -Description $description `
            -Principal $principal | Out-Null
    }
}
catch {
    Write-Host ""
    Write-Host "Register-ScheduledTask refused the new definition: $_"
    if ($backupPath) {
        schtasks /Create /TN $TaskName /XML $backupPath /F | Out-Null
        Write-Host "Put the previous task back from $backupPath -- the schedule is intact."
        $retry = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($retry) { Show-TaskFacts -Task $retry | Out-Null }
    }
    else {
        Write-Host "There was no previous task to restore, so none is registered."
    }
    exit $EXIT_ERROR
}

$task = Get-ScheduledTask -TaskName $TaskName
Write-Host ""
Write-Host "Registered '$TaskName' for $User ($LogonType, Highest)."
Write-Host ("Next run: {0}" -f (Get-ScheduledTaskInfo -TaskName $TaskName).NextRunTime)
Write-Host ("Every {0} hour(s); action: {1}" -f $EveryHours, $runner)
Write-Host ""
Write-Host "What Task Scheduler actually kept:"
$verdict = Show-TaskFacts -Task $task
Write-Host ""
Write-Host "Useful commands:"
Write-Host "  powershell -File scripts\install_journalist_task.ps1 -Audit"
Write-Host "  Get-ScheduledTaskInfo -TaskName '$TaskName'"
Write-Host "  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "  scripts\run_journalist.cmd --skip-scrape --skip-process"
Write-Host ""
Write-Host "Before the first run: run scripts\apply_power.cmd as Administrator and make sure Ollama is running."
exit $(if ($verdict.Differ -eq 0) { $EXIT_OK } else { $EXIT_MISMATCH })
