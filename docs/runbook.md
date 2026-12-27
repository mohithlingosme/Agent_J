# LexBrief runbook

One scheduled pass does, in order:

1. **scrape** every selected source into `data/raw/<source>/articles.json`
2. **process** new articles into SQLite and cluster events
3. **generate** up to 2 briefs with `deepseek-r1:latest`
4. write a JSON report and one line to `data/logs/journalist.log`

Every stage is incremental and idempotent, so re-running is always safe. A second
run started while the first is still going is logged and exits 0 without doing
anything (`MultipleInstances = IgnoreNew` also prevents it at the Task Scheduler
level).

## One-time setup on the Latitude 5520

Run from the project root in an **Administrator** command prompt:

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull deepseek-r1:latest

scripts\apply_power.cmd
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1
```

Then verify without waiting for the schedule:

```bat
scripts\check_power.cmd
scripts\run_journalist.cmd --dry-run
scripts\run_journalist.cmd --skip-scrape --skip-process
Get-ScheduledTaskInfo -TaskName "LexBrief Journalist"
```

`-EveryHours 1` or `-EveryHours 2` selects the cadence (default 2).
`-UsePassword` stores the Windows password instead of using S4U; the password is
prompted for and is never written by the script. Replace an existing task with
`-Force`, remove it with `-Uninstall`.

## Task Scheduler settings

`scripts\install_journalist_task.ps1` creates these exact values:

| Setting | Value |
| --- | --- |
| Trigger | daily at start time, repeated every 2 hours for 1 day (`-EveryHours`; 1, 2, 3, 4, 6, 8 or 12) |
| Action | `cmd.exe /c scripts\run_journalist.cmd` (project working directory) |
| MultipleInstances | `IgnoreNew` |
| StartWhenAvailable | `True` |
| DisallowStartIfOnBatteries | `False` |
| StopIfGoingOnBatteries | `False` |
| ExecutionTimeLimit | unlimited (`PT0S`) |
| Restart on failure | 2 attempts, 15 minutes apart |
| RunLevel | `Highest` |
| Principal | current user, `S4U` by default (runs logged off, no stored password) |

Inspect or change them later:

```powershell
Get-ScheduledTask -TaskName "LexBrief Journalist" | Select-Object -ExpandProperty Settings
Get-ScheduledTaskInfo -TaskName "LexBrief Journalist"
Start-ScheduledTask -TaskName "LexBrief Journalist"
```

## Power checklist

`scripts\apply_power.cmd` (Administrator) activates High performance, disables
idle sleep/hibernate/hybrid sleep, the hibernate file, disk spin-down, USB
selective suspend and PCIe ASPM, sets lid close to do nothing, and enables wake
timers. `scripts\check_power.cmd` re-reads every value and prints PASS/FAIL.

Expected rows (read-only audit):

```
PASS  SUB_SLEEP/STANDBYIDLE              AC=0 DC=0
PASS  SUB_SLEEP/HIBERNATEIDLE            AC=0 DC=0
PASS  SUB_SLEEP/HYBRIDSLEEP              AC=0 DC=0
PASS  SUB_SLEEP/RTCWAKE                  AC=1 DC=1
PASS  SUB_BUTTONS/LIDACTION              AC=0 DC=0
PASS  SUB_DISK/DISKIDLE                  AC=0 DC=0
PASS  SUB_USB/USBSELECTIVESUSPEND        AC=0 DC=0
PASS  SUB_PCIEXPRESS/ASPM                AC=0 DC=0
```

Manual checks:

```bat
powercfg /getactivescheme
powercfg /a
powercfg /requests
```

Guidance for this laptop:

- Keep it on **AC power**. The task is allowed to start and continue on battery,
  but a long CPU inference run will drain an 8 GB laptop quickly.
- Keep the lid open or place the closed laptop in a ventilated stand; lid close
  no longer suspends, so heat has nowhere to go if it is shut in a bag.
- Some Latitude 5520 builds use **Modern Standby (S0)**. The sleep index may then
  not appear in `powercfg /a`; do not rely on the sleep setting alone. The
  orchestrator also holds `SetThreadExecutionState(ES_SYSTEM_REQUIRED)` for the
  whole run, and hibernate is disabled.
- Re-run `scripts\apply_power.cmd` after a Windows feature update, which can
  restore the default power scheme.
- Windows Update can still restart the laptop. Set Active hours to cover the
  scheduled runs, or install updates manually in a maintenance window.
- A critical battery level still forces a shutdown. Stay on AC for long runs.
- `powercfg /hibernate on` restores manual hibernation once the project is done.

## Ollama must be running

The model runs in a separate local server, not in the task. Before a scheduled
run, `http://localhost:11434/api/tags` must answer and the model must be pulled.

```bat
curl http://localhost:11434/api/tags
scripts\check_power.cmd
scripts\pipeline.cmd generate-briefs --dry-run
```

If Ollama is not reachable, the scrape and process stages still complete, the
brief stage is marked `skipped`, the report records the error, and the run exits
**1**. The next run retries automatically.

Before loading the model the orchestrator requires `LEXBRIEF_MIN_FREE_RAM_MB`
(default 1500 MB) to be free. Below it, the brief stage is marked
`skipped_low_ram`, the run exits 0, and the same events are retried next time.
Raise the floor if the laptop swaps; lower it only if the Phase 0 benchmark says
the model fits.

> **S4U caveat:** an S4U task keeps running when the user is logged off, but a
> tray-launched Ollama server belongs to the interactive session and stops at
> logoff. For truly unattended operation, run Ollama as a Windows service (or
> keep the user logged in). Scraping itself works from an S4U task.

## Check the last run

```bat
type data\reports\journalist\latest.json
type data\logs\journalist.log
Get-ScheduledTaskInfo -TaskName "LexBrief Journalist"
scripts\pipeline.cmd list-briefs --limit 5
```

A one-line PowerShell summary:

```powershell
$r = Get-Content data\reports\journalist\latest.json -Raw | ConvertFrom-Json
$r | Select-Object run_id, status, exit_code, started_at, duration_seconds
$r.stages | ConvertTo-Json -Depth 4
```

Report fields worth reading: `status`, `exit_code`, `stages.scrape.stored`,
`stages.process.new`, `stages.process.events_created`,
`stages.briefs.generated`, `stages.briefs.requested`, and `errors`.

## Recovery

All stages can be re-run independently; successful briefs are immutable and are
never regenerated.

| Situation | Command |
| --- | --- |
| Retry only the brief stage | `scripts\run_journalist.cmd --skip-scrape --skip-process` |
| Retry one event's brief | `scripts\run_journalist.cmd --skip-scrape --skip-process --event evt_xxxxxxxxxxxx` |
| Retry ingest + briefs (raw files already downloaded) | `scripts\run_journalist.cmd --skip-scrape` |
| Refresh raw articles only | `scripts\run_journalist.cmd --skip-process --skip-briefs` |
| Inspect without writing anything | `scripts\run_journalist.cmd --dry-run` |

Exit codes: `0` ok, deferred for low RAM, or ignored because another run held the
lock; `1` a stage failed or needs attention (including Ollama unavailable); `2`
bad arguments or an unusable source selection.

### A run that never finishes

1. Read `data/reports/journalist/latest.json` and the last lines of
   `data/logs/journalist.log`.
2. Find the PID in `data/logs/journalist/journalist.lock`:
   `Get-Process -Id <pid>`.
3. If the process is gone, do nothing: a scheduled run reclaims a lock whose
   recorded PID is verifiably dead (for its own lock and for the scrape/AI locks).
   A live PID still blocks. Manual force-replace of the journalist lock:
   `scripts\run_journalist.cmd --force-lock`.
4. The scraper lock (`data/logs/scraper/controller.lock`) and the AI lock
   (`data/logs/ai/generate.lock`) are shared with the manual CLIs. Delete them
   only after checking the recorded PID; their CLIs also accept `--force-lock`.

### A brief failed

Failed events are retried on the next run. Use `scripts\pipeline.cmd list-briefs
--status all` to see the error rows, and `data/logs/ai.log` for the last event
outcome. A low-RAM skip is retried automatically once memory is available.

## Files

```
data/reports/journalist/<run_id>.json   full report for one run
data/reports/journalist/latest.json     same report, for quick inspection
data/reports/scraper/<run_id>.json      per-source crawl detail
data/logs/journalist.log                one line per run
data/logs/pipeline.log                  processing and manual brief runs
data/logs/ai.log                        per-event model outcomes
```
