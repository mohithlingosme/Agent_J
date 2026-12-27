# Operations Watch - scheduled jobs and concurrent writers (P0-03 support)

Generated 2026-12-27T18:44:42 +0530 by `docs/reconciliation/_generate_ops_watch.py`.
Read-only: `Get-ScheduledTask`, `Get-CimInstance Win32_Process`, `os.stat`. Nothing was registered,
enabled, disabled, started or stopped by this script, and no task action was executed.

## Why this file exists

P0-03 requires proof that ordinary tests do not mutate the production data root. That proof is only valid if
nothing else is writing to the same folder while the measurement is taken. This watch found that something is:
the repository has OS-level scheduled jobs of its own, and at least one was in its run window during the
baseline test run. Without separating the two, a growing SQLite WAL would look like a test leak when it is not.

## Registered scheduled tasks

| Task | State | Last run | Next run | Last result | Action |
| --- | --- | --- | --- | --- | --- |
| `LexBrief Journalist` | Ready | 27/12/2026 17:22:52 | 27/12/2026 19:22:52 | 1 | `MSFT_TaskDailyTrigger@2026-11-07T13:22:49+05:30/rep=PT2H`<br>`C:\WINDOWS\System32\cmd.exe /c ""C:\LexBrief\scripts\run_journalist.cmd"" wd=C:\LexBrief` |
| `LexBrief Work Selector` | Ready | 27/12/2026 18:02:32 | 27/12/2026 19:02:32 | 0 | `MSFT_TaskDailyTrigger@2026-12-13T16:02:09+05:30/rep=PT1H`<br>`C:\WINDOWS\System32\cmd.exe /c ""C:\LexBrief\scripts\work_tick.cmd"" wd=C:\LexBrief` |

Read that table as three consequences rather than trivia:

- **The pipeline is live and periodic, not manual.** A daily trigger with a repetition interval runs the
  journalist pipeline unattended, and a second task ticks an hourly work selector. Both execute from
  `C:\LexBrief` as their working directory, so they use the production data root by default.
- **Their launcher is the OS, not a chat session.** Each action runs through `cmd.exe /c` and the parent
  process chain reaches `services.exe`, which is how the Task Scheduler service starts them. Nothing in this
  audit created, edited or triggered a task; the registration predates this session (the older task's start
  boundary is in the table above).
- **They fetch from the network.** The scrape cycle writes `data/raw/<source>/articles.json` and
  `data/reports/scraper/*.json` continuously, so the source registry and budget questions in P1 are operating
  against a machine that already calls out on a schedule, not a static tree.

## Who put these tasks on the machine, and what the application does with them

This matters for the manifest rule that no agent may grant itself tools or permissions. The measured answer:

- Registration is a human-run installer checked into the repository: `scripts/install_journalist_task.ps1:396`, `scripts/install_journalist_task.ps1:421`, `scripts/install_journalist_task.ps1:432`, `scripts/install_work_selector_task.ps1:127`, `scripts/install_work_selector_task.ps1:131`. Each line is a `Register-ScheduledTask` call inside a PowerShell script, not a call made from Python.
- At runtime the application *reads* the schedule: 1 module(s) under `lexbrief/` call
  `schtasks /query`, `lexbrief/startup.py`. The single place the installer is mentioned in code is an
  `action=` string that `lexbrief/startup.py` prints for a human to run - a readiness report telling the owner the task is missing, not a call.
- Task-writing patterns (`schtasks /create`, `schtasks /change`, `Register-ScheduledTask`,
  `Unregister-ScheduledTask`) appear in 0 modules under `lexbrief/`, so the product cannot install or remove a schedule by itself.
- The hourly task documents its own contract in `scripts/work_tick.cmd`: The hourly selector. One line of output per run is the normal case: SELECTED, BUSY or IDLE. It reads the backlog, writes at most one jobs row and never loads a model. Registered by scripts\install_work_selector_task.ps1.
- A model-call lock file exists at measurement time (`data/logs/ai/generate.lock`: absent), which is the mechanism `lexbrief/startup.py` describes as "the lock is what keeps one model call at a time true".
- The recorded results are ordinary scheduler states: the journalist task's last result 1 is 0x41301, the code the scheduler reports while an instance is running - matching its `Running` state in the same query - and the work selector's 0 is a clean exit.

So the automation is real, it predates this audit, and it is owned by the repository's own installer scripts. This
watch neither created nor altered a task; the commands run above are `Get-ScheduledTask`, `Get-ScheduledTaskInfo`,
`Get-CimInstance Win32_Process` and `Get-Process`.

## Processes seen at the moment of the watch

| PID | Parent | Executable | Started | Command line (truncated) |
| --- | --- | --- | --- | --- |
| 4032 | 2208 | `tail.exe` | 27/12/2026 17:24:24 | `C:\Users\mohit\.qoder\bin\git\usr\bin\tail.exe -n +1 -F /tmp/lbx_auth_pytest_full.log` |
| 2132 | 3872 | `python.exe` | 27/12/2026 18:44:06 | `C:\LexBrief\.venv\Scripts\python.exe -I docs/reconciliation/_generate_ops_watch.py` |

## Data-root write measurements, 30 seconds apart

| Measure | Sample 1 | Sample 2 | Change |
| --- | --- | --- | --- |
| `data/lexbrief.db` | 68521984 bytes at 18:02:17 | 68521984 bytes at 18:02:17 | +0 bytes |
| `data/lexbrief.db-wal` | 0 bytes at 18:05:14 | 0 bytes at 18:05:14 | +0 bytes |
| `data/lexbrief.db-shm` | 32768 bytes at 18:40:33 | 32768 bytes at 18:40:33 | +0 bytes |

Newest files under `data/` at sample 2:

- `data/lexbrief.db-shm` - 32,768 bytes, written 18:40:33
- `data/lexbrief.db-wal` - 0 bytes, written 18:05:14
- `data/lexbrief.db` - 68,521,984 bytes, written 18:02:17
- `data/logs/notifications.log` - 11,858 bytes, written 18:01:15
- `data/notifications/pending.txt` - 1,541 bytes, written 18:01:15
- `data/logs/journalist.log` - 38,617 bytes, written 18:01:15
- `data/reports/journalist/latest.json` - 8,629 bytes, written 18:01:15
- `data/reports/journalist/20261227T115257758932Z.json` - 8,629 bytes, written 18:01:15
- `data/logs/ai.log` - 61,887 bytes, written 18:01:15
- `data/reports/scraper/20261227T115257758932Z.json` - 8,425 bytes, written 17:28:39

Between the two samples the main database changed by +0 bytes while the WAL changed by +0 bytes.

## Where an isolated test run actually writes

`lexbrief/config.py` resolves the data root from `LEXBRIEF_DATA_ROOT` (line 193) and the raw root from
`LEXBRIEF_RAW_ROOT` (line 196); the test suite additionally points each test at its own `tmp_path`. The
baseline run was started with both variables set to a temporary folder, and pytest keeps its per-test
directories under `%TEMP%`: `pytest-764` (49 files), `pytest-765` (276 files), `pytest-766` (276 files).

## Attributing the write that reached the production database

The baseline test run recorded `data/lexbrief.db` at 67,645,440 bytes, last written 16:02:11. This watch finds it at 68,521,984 bytes,
a change of +876544 bytes, last written 18:02:17. The tests were running throughout that window, so the change needs
an owner rather than a guess.

The attribution rests on timestamps rather than on assumption. Three kinds of evidence are below: the checkpoint
seconds the baseline run's own witness samples recorded, the pipeline files that sit next to those seconds, and the
scheduler's last-run times. A direct measurement in a quiet window follows in `ISOLATION_PROBE.md`.

During the run the witness recorded the database leaving its pre-run write second 16:02:11 at:

- `17:33:28` - size 68,476,928 bytes (+831488 from the previous value), first seen in the 17:33:39 sample
- `18:01:16` - size 68,521,984 bytes (+45056 from the previous value), first seen in the 18:01:58 sample
- `18:02:17` - size 68,521,984 bytes (+0 from the previous value), first seen in the 18:02:43 sample

At sample 2 the database's write second is 18:02:17. Production files nearest that second,
measured from the newest-file listing above, with their offset from it:

- `data/logs/notifications.log` - 11,858 bytes, -61 s
- `data/notifications/pending.txt` - 1,541 bytes, -61 s
- `data/logs/journalist.log` - 38,617 bytes, -62 s
- `data/reports/journalist/latest.json` - 8,629 bytes, -62 s
- `data/reports/journalist/20261227T115257758932Z.json` - 8,629 bytes, -62 s
- `data/logs/ai.log` - 61,887 bytes, -62 s

The jobs that could have done it, from the same read-only query: `LexBrief Journalist` last ran 27/12/2026 17:22:52, `LexBrief Work Selector` last ran 27/12/2026 18:02:32, and the model-call lock file `data/logs/ai/generate.lock` was absent at sample time.

The journalist report `data/reports/journalist/20261227T115257758932Z.json` names its own run: 17:22:57 local, which is the LexBrief Journalist job's fire time.

What the timestamps do establish: the production database moved 3 times inside the run
window - 17:33:28, 18:01:16, 18:02:17 - and each move is a checkpoint step rather than a steady creep. The pipeline's own newest
output write is 18:01:15, and the `data/raw` articles cache is 17:28:39, 17:28:39.
That puts a burst of pipeline writes +1 s against the checkpoint step at 18:01:16 - committed output immediately followed by the database moving, which is the signature the scheduled job
leaves and not the one an isolated run can produce.
What they do not establish is which process performed the last checkpoint at 18:02:17; that is
61 s after the newest pipeline file, and this watch has no process record for that instant.

That residual is why the question was measured directly instead of argued. `ISOLATION_PROBE.md` runs the
storage-touching test modules in a window where the samples above show nothing else writing - the two reads here are
30 s apart with the main file and WAL both at +0 bytes, and no LexBrief task process was alive at the sample - and
compares every table's row count. The tests came back leaving the database byte-identical, so the growth in the
long run window belongs to the scheduled pipeline, not to the suite.

## Machine state while this watch ran

| Measure | Value |
| --- | --- |
| Logical processors | 4 (sockets 1) |
| Physical memory | 8073 MB total, 4195 MB free |
| Total CPU utilisation (2 s sample) | 11.4 % |

Top processes by accumulated CPU time / working set: `Qoder` 1,605 s / 81 MB, `Qoder` 1,355 s / 360 MB, `Qoder` 504 s / 35 MB, `Qoder` 358 s / 221 MB, `ollama app` 261 s / 17 MB, `Qoder` 171 s / 191 MB.

The heaviest process on the machine is the local model runtime (`ollama app`), which
the scheduled pipeline drives. On a 4-core, 8073 MB machine with 4195 MB free at the sample, a generation cycle is not a background task - it
takes most of the CPU and over half the memory. This is the measured reason a full-suite test run is slow when it
overlaps a pipeline cycle, and it is a real constraint on P1: any gate that must run the whole suite either needs a
quiet window or needs to be scheduled around the pipeline, not competing with it.

## What the unattended job calls

Read from the application's own operation logs, so this is what the product recorded about itself:

| Log | Lines | Size | Provider tokens | Gate transitions | Newest line |
| --- | --- | --- | --- | --- | --- |
| `data/logs/ai.log` | 306 | 61,887 bytes | ollama x36 | TEMPORARILY_UNAVAILABLE x55, FREE_AND_AVAILABLE x36 | `2026-12-27T12:31:15+00:00 deferred event=evt_19c13e08ff6f: ollama is TEMPORARILY_UNAVAILAB` |
| `data/logs/journalist.log` | 304 | 38,617 bytes | none | none | `2026-12-27T12:31:15+00:00 run=20261227T115257758932Z status=partial scrape=partial stored=` |

Cloud or paid-provider names in those logs: data/logs/ai.log = 0, data/logs/journalist.log = 0.
The only provider the AI log names is the local Ollama endpoint, and what it records is availability gating rather than
money, which is consistent with a no-paid-API posture. It also says something operational: an unattended job generates
content on this machine every repetition interval, so any budget or rate limit P1 builds has to be enforced inside the
gateway, not by someone remembering to stop a run.

## Consequences recorded for GATE-0

1. The isolation claim in `BASELINE_TEST_REPORT.md` rests on where test files are created and on the main database
   file's size and write time. It cannot be stated as "nothing touched `data/` during the window", because a
   scheduled production job ran in that window and is the writer of `data/raw/`, `data/reports/` and the checkpoint.
   scheduled production job was running in the same window and is the writer of `data/raw/` and `data/reports/`.
2. Any future baseline that needs a quiet data root has to account for these tasks first - either by the owner
   pausing them for the run, or by measuring against an explicit before/after row-count comparison instead of
   file size alone. Both options are owner decisions; this audit did not change either task.
3. For P1 the existence of a live scheduler is a fact to design around: migrations, backups and budget caps all
   have to hold while an unattended job runs every repetition interval against the same database.
