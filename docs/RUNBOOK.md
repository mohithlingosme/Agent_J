# LexBrief RUNBOOK

LexBrief is a local AI journalist for an **8 GB Windows laptop**. It scrapes an
allow-list of sources, cleans and clusters articles into events, and writes one
grounded brief per event with `deepseek-r1:latest` through Ollama.

> **Two hard limits**
>
> 1. **One model call at a time.** Never run `generate-briefs`, a scheduled
>    `run_journalist.cmd` and `eval.cmd` together. The model call lock and the
>    `data/logs/ai/generate.lock` file enforce this; do not bypass them.
> 2. **8 GB of RAM.** Keep the laptop on AC power, close memory-heavy
>    applications during a run, and do not raise `OLLAMA_MAX_CTX` without a
>    benchmark. A low-RAM event is skipped and retried later, not lost.

Scraping, the model and the picture rendering are all local. The only internet
calls are the news sources; no account, image service or cloud AI API is used.
Publishing is a manual action and nothing leaves the machine until you
approve a brief.

## 1. Quick reference

| Task | Command |
| --- | --- |
| One-line health | `scripts\status.cmd` |
| Start Ollama | `start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"` |
| Check the model | `"%LOCALAPPDATA%\Programs\Ollama\ollama.exe" list` |
| Preview a full cycle | `scripts\run_journalist.cmd --dry-run` |
| Run one full cycle now | `scripts\run_journalist.cmd` |
| List briefs to review | `scripts\publish.cmd list-pending` |
| Approve, publish, deploy | panel **Review** page, or `scripts\publish.cmd approve brf_...` |
| Reject and delete | panel **Review** page, or `scripts\publish.cmd reject brf_...` |
| Content item state + history | `scripts\content.cmd list` / `show itm_...` (§5.9) |
| Check briefs against items | `scripts\content.cmd gaps` |
| What the evidence ledger says | `scripts\evidence.cmd summary` (§5.10) |
| The report an approval answers to | `scripts\evidence.cmd report --brief brf_... --markdown data\report.md` |
| Check a draft's identifiers only | `scripts\evidence.cmd identifiers --brief brf_...` |
| Technical SEO audit of the exports | `scripts\seo.cmd audit` (§5.11) |
| On-page record for one piece | `scripts\seo.cmd show --brief brf_... --export` |
| Rebuild the stored SEO records | `scripts\seo.cmd build --write` |
| What SEO is *not* measured here | `scripts\seo.cmd demand` |
| What this machine can render | `scripts\creative.cmd probe` (§5.12) |
| Draw a piece's cards | `scripts\creative.cmd make --item itm_... --apply` |
| The media library and its open rights | `scripts\creative.cmd library` |
| Adopt a picture you made yourself | `scripts\creative.cmd incoming --item itm_... --apply` |
| What this machine can build a video with | `scripts\video.cmd tools` (§5.13) |
| Cut an article into a video project | `scripts\video.cmd open --item itm_... --format explainer-90s --apply` |
| Draw its frames and watch the cut | `scripts\video.cmd frames --project vid_... --apply` then `preview --project vid_... --apply` |
| The subtitle file, no encoder needed | `scripts\video.cmd subtitles --project vid_... --style srt --apply` |
| Why there is no MP4 yet | `scripts\video.cmd plan --project vid_...` |
| The morning publishing read | `scripts\distribute.cmd status` (§5.14) |
| What a ship would do, without doing it | `scripts\distribute.cmd plan --brief brf_...` |
| Build every package, send nothing | `scripts\distribute.cmd package --brief brf_...` |
| Ship one brief to the channels | `scripts\distribute.cmd ship --brief brf_...`, or the panel **Channels** page |
| Stop / release every send | `scripts\distribute.cmd pause --reason "..."` / `resume --reason "..."` |
| The publication ledger | `scripts\distribute.cmd log --limit 20` |
| The weekly numbers read | `scripts\analytics.cmd status` (§5.15) |
| What each source's crawl did | `scripts\analytics.cmd health` |
| File today's source health | `scripts\analytics.cmd health --apply` |
| Roll up the database for a day | `scripts\analytics.cmd snapshot --apply` |
| Enter numbers you read off a dashboard | `scripts\analytics.cmd import --manual --metric views=1240 --platform youtube --apply` |
| The editorial report | `scripts\analytics.cmd report weekly --markdown` |
| What the learning agent proposes | `scripts\analytics.cmd propose` then `scripts\analytics.cmd diffs` |
| Agree, refuse or undo a proposed band | `scripts\analytics.cmd approve prp_... --actor Mohit --apply`, or the three presses on `/studio/analytics` (§5.15, §5.2.1) |
| Back up the database | `scripts\publish.cmd backup` |
| Is anything restorable? | `scripts\restore.cmd status` (§5.16), or the **Can this be restored?** card on the morning screen (§5.2.1) |
| Prove a backup restores | `scripts\restore.cmd drill`, or **Walk the restore path with a copy** on `/` and `/studio` (§5.2.1) |
| Take a copy because the newest has gone stale | `scripts\restore.cmd ensure --apply`, or **Take a copy if one is due** on the same card |
| What is inside a copy? | `scripts\restore.cmd show` |
| Copy the panel secret off-disk | `scripts\restore.cmd snapshot --to <folder> --apply` |
| Restore a copy over the database | `scripts\restore.cmd restore --from <copy> --apply` |
| Open the desktop app | double-click **LexBrief** on the desktop, or `C:\LexBrief\LexBrief.exe` |
| Start the admin panel directly | `scripts\admin.cmd serve` |
| Read the five engines back, and move a piece along the pipeline | **Studio** in the panel: `http://127.0.0.1:8790/studio` (§5.2.1) |
| Create the admin | `scripts\admin.cmd setup --id editor` |
| Read the exports | `scripts\view_briefs.cmd` |
| Did the machine come up ready? | `scripts\startup.cmd check` (§6.1) |
| Walk the boot chain | `scripts\startup.cmd path` |
| What a cold start costs on 8 GB | `scripts\startup.cmd bench` |
| Does the task match the installer? | `scripts\install_journalist_task.ps1 -Audit` (§6) |
| Check the schedule | `Get-ScheduledTaskInfo -TaskName "LexBrief Journalist"` |
| Check power | `scripts\check_power.cmd` |
| Run evaluation | `scripts\eval.cmd run --limit 1` |
| Run the whole test suite | `.venv\Scripts\python.exe -m pytest -o addopts= --tb=short -q` — about 15 minutes (2,842 cases in 923.03 s, measured 2026-12-13), and only on an idle machine (§6.1). `pytest.ini` already sets `addopts = -q`, so a `-q` typed on top of it becomes `-qq`, which prints the dots and swallows the `N passed in Xs` line you ran it for; `-o addopts=` clears the file's flag so the typed one keeps the summary |

A normal scheduled pass does, in order:

1. **scrape** the selected sources into `data/raw/<source>/articles.json`
2. **process** new articles into SQLite and cluster them into events
3. **generate** up to 2 briefs with the local model
4. write a JSON report and one line to `data/logs/journalist.log`

Every stage is incremental and idempotent. Re-running is safe, and a successful
brief is never regenerated or overwritten.

### 1.1 Morning checklist (dashboard)

The dashboard is the single place to check each morning. Start the panel
(`scripts\admin.cmd serve`), open `http://127.0.0.1:8790`, log in — if a correct
authenticator code is refused, the login page has already said why: it prints the UTC
clock this machine believes, and a clock that disagrees with your phone rejects every
code (§5.2) — then walk the page top to bottom:

1. **Banners first.** A red *Low free RAM* banner means available memory is below
   the `LEXBRIEF_MIN_FREE_RAM_MB` floor (default 1500 MB) — close other apps before
   a cold model load. A resident model has a separate 256 MB headroom check, and a call
   refused by that check now asks the model to leave and re-reads once before it defers
   (§6).
   An amber *waiting for review* banner means briefs are pending;
   the same nudge lives in `data/notifications/pending.txt`. An amber **Master pause
   is ON** banner means no channel can send until you release it — packages still
   build and approvals still export, only the outbound steps are held (§5.14).
2. **Stat cards.** Read *Pending review*, *Instagram to post*, *YouTube ready*,
   *Published*, *Free RAM* and *Last backup*. Instagram counts all unposted packs,
   including incomplete or image-failed packs, with a ready/needs-attention split.
   YouTube shows ready folders and how many need rebuilding. Quick lists show
   up to eight packs; totals include all packs. The Free RAM card turns red when
   below the floor. Backup time is shown in UTC. Under *Published* the ledger line
   says how many rows are out, how many are waiting and how many failed, and names
   any channel you have let publish unattended.
3. **Review the queue.** Click *Review now*, read each pending brief with its
   sources, then **Approve** the clean ones (exports the site and runs deploy) or
   **Reject** the rest (permanently deletes the brief and its files). Nothing is
   published without your explicit approve. Before approving, press **Run verification**:
   it builds the evidence report from the stored sources and flashes whether the piece
   clears, and **full report** opens the plain-text version. A brief whose card reads
   *verification blocked* will refuse the approve button until you write an *Override
   reason* — that sentence is stored in the action log beside the report it answers to.
4. **Post Instagram packs.** Finish packs labelled *images failed*, *choose an
   image* or *rebuild folder* on their pack pages. For ready packs, *Open folder*
   opens the upload files. Post manually, then **Mark as posted** to remove the
   pack from the morning list. For incomplete packs, the button opens the pack
   directory instead.
5. **Record YouTube packs.** Under *YouTube ready*, click *Open folder* for the
   script, titles, description, tags and thumbnail idea. Record/upload manually.
   This is local packaging readiness, not an unposted-video count: YouTube
   recording/upload completion is not tracked, so ready packs remain listed.
6. **Check the Channels page.** The nav item **Channels** is the publishing surface
   (§5.14): the *Master pause* switch, the *Publication ledger* totals, which channels
   are configured, the per-channel **Allow unattended** box, and the rows themselves.
   Where you posted by hand, press **Mark as posted** — that is your word, kept apart
   from a platform's own answer. **Build packages** and **Ship now** run as one queued
   job at a time, and the job page prints the same lines the CLI prints.
7. **Last journalist run.** Confirm the status badge is `ok` (or `skipped`) and the
   finish time is recent. A `failed` or `partial` badge means attention — see §7.
8. **Backup and lock.** Confirm *Last backup* is recent (or press *Back up the
   database now*), and that the *Model job* card shows no stale lock. The card under it
   answers the two questions a file count cannot: how far behind the live file the copy a plain
   restore would pick has fallen, and when that path was last walked — *never drilled* is the
   honest state of a folder of copies nobody has opened (§5.16, §5.2.1).

A zero pending count means brief review is caught up; a zero Instagram count
means no local packs remain unposted. Check your YouTube recording/upload work
separately, since ready packs stay listed. Review *Recent actions* for approve, reject,
mark-posted, pause, ship and packages entries — each one names who pressed it. Stop the
panel when you are done.

Once a week, and not in a hurry, look at the engines between the approvals: **Studio** in the nav, or
`http://127.0.0.1:8790/studio` (§5.2.1). It shows the pipeline by state, the claims the ledger is unsure
of, the SEO records and their findings, what the media library holds and what it may show, which video
routes this machine can actually open, and what analytics has measured. Opening those pages writes nothing;
three of their buttons do (§5.2.1) — a lifecycle move, a re-verification, a claim decision — and each one is
the same call the CLI verb makes, so the screen is safe to leave open while you think and the press is a
decision you meant to take.

The same numbers are at a console too, and the console is the one that can write:
`scripts\analytics.cmd status` then `scripts\analytics.cmd report weekly` (§5.15).
`diffs` with nothing waiting is the normal state; a row there is a decision only
you can make.

### 1.2 Windows desktop app

Double-click the **LexBrief** desktop shortcut (or `C:\LexBrief\LexBrief.exe`).
The lightweight native launcher starts the localhost panel and opens the existing
protected dashboard in your default browser. It uses this checkout's `.venv`,
Python modules and data; it is not a portable installer or an Android APK. Keep
`LexBrief.exe` beside the `scripts` and `.venv` directories.

On first launch, **Create admin** opens a local console for your chosen ID and
password. TOTP remains enabled: save the displayed secret in an authenticator
before pressing Enter to close the console. The launcher never captures the
password or TOTP secret. An existing credential file is never overwritten.

Closing the launcher window minimizes it to the notification area. Use its tray
menu to reopen the window/dashboard or **Quit**. Quit stops only a panel started
by this launcher, allowing in-flight panel requests and model jobs to finish. If
it attached to an already-running panel, Quit leaves that panel running. It does
not stop Ollama or the scheduled journalist task. No elevated privileges,
firewall changes, public listeners or automatic publishing are added.

The dashboard manages the existing review/publish workflow, Instagram and
YouTube packs, jobs, logs and backups. This launcher does not silently run the
journalist or generate social content: every pack action still has to be asked for
on its admin page. The prior live Instagram pack was left `image_failed` by the
Perchance driver that has since been removed — opening it and pressing
**Regenerate images** draws its cards locally instead.

To rebuild locally (requires the Windows .NET Framework compiler):

```bat
scripts\build_desktop.cmd
```

The CMD builder works without changing PowerShell execution policy and keeps an
installed desktop shortcut valid. On systems that already permit PowerShell
scripts, `scripts\build_desktop.ps1 -InstallShortcut` can also compile and
install the shortcut. Do not weaken script policy just to run that option.

The locally built EXE is unsigned; no signing certificate is bundled.
Desktop lifecycle checks cover owned/external processes, safe EOF shutdown,
exclusive Windows port binding, login/Host guards and non-overwriting setup.
After adding the launcher, the full regression suite passed **279 tests**.

## 2. Start Ollama

The model runs in a separate local server. The scraper and processing stages do
not need it; only brief generation and evaluation do.

Start the tray app:

```bat
start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
```

Or start the server in a console window:

```bat
"%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve
```

Verify:

```bat
curl http://localhost:11434/api/tags
"%LOCALAPPDATA%\Programs\Ollama\ollama.exe" list
```

`list` must show `deepseek-r1:latest`. If the server is unreachable, the scrape
and process stages still finish, the brief stage is marked `skipped`, and the run
exits `1`. The next run retries.

The tray app belongs to the interactive session. An S4U scheduled task keeps
running after logoff, but the tray server does not. For true unattended operation,
keep the user logged in or run Ollama as a Windows service.

## 3. Manual cycle

Preview without writing anything:

```bat
scripts\run_journalist.cmd --dry-run
```

Run the whole chain once:

```bat
scripts\run_journalist.cmd
scripts\run_journalist.cmd --domain law --limit 2
scripts\run_journalist.cmd --skip-scrape --skip-process
```

Run individual stages when diagnosing:

```bat
scripts\scrape.cmd --domain law
scripts\pipeline.cmd process-new
scripts\pipeline.cmd process-new --dry-run
scripts\pipeline.cmd generate-briefs --limit 2
scripts\pipeline.cmd generate-briefs --limit 1 --event evt_xxxxxxxxxxxx
```

Exit codes: `0` ok, deferred or ignored because another run holds the lock; `1`
a stage failed or needs attention; `2` bad arguments or an unusable selection.

The run holds `data/logs/journalist/journalist.lock`. An overlapping run is
logged and ignored. The scrape and brief stages use the same locks as the manual
CLIs, so a scheduled run can never crawl or call the model at the same time as a
manual one. The orchestrator also holds the Windows keep-awake flag for its
duration.

## 4. Status, last run and power

Two-line status (last scheduled run, briefs generated today, approved count,
pending events and free RAM; then what the model gateway last observed):

```bat
scripts\status.cmd
scripts\status.cmd --json
```

Example, from the live install on 2026-12-12:

```
last run 2026-11-21 13:36 UTC (partial) | briefs today 0 | approved 0 | draft 29 | pending briefs 27 | published 2 | pending events 2204 | free 2763 MB
model FREE_AND_AVAILABLE | queued 0 | depth 0 | cost ₹0
```

The second line reads stored rows only — it never probes Ollama, so the morning check
cannot start work. What the fields mean:

- `model` — the provider state the last real probe or call produced. `unchecked` means
  nothing has asked yet, which is deliberately not the same as available. Run
  `scripts\providers.cmd --provider ollama` to re-probe it.
- `queued` — requests this gateway instance parked because they could not run now.
- `depth` — how many model jobs are waiting in the `jobs` table. They are drained by the
  next scheduled run, or by hand with the pipeline; a parked job carries its full prompt,
  so nothing has to be regenerated.
- `cost` — the ledger total. It is ₹0 because both ledger tables carry
  `CHECK (cost_inr = 0)`, so a priced call cannot be recorded even by a future adapter.

After a model call the Ollama server keeps the model resident for
`OLLAMA_KEEP_ALIVE` (5 minutes by default), which is roughly 4.2 GB here. Free RAM will
read near 400 MB during that window and a new caller is deferred rather than failed —
that is the gateway working, not a fault. Since #123 a caller that is refused *for that
reason* gets one bounded chance first: the transport asks the model to leave, waits up to
10 s for `/api/ps` to agree, and re-reads free RAM once (measured: 5,130 MB returned). If
it still cannot run, the deferral names both readings. See §6 for the trade.

Inspect the last scheduled run directly:

```bat
type data\reports\journalist\latest.json
type data\logs\journalist.log
Get-ScheduledTaskInfo -TaskName "LexBrief Journalist"
```

A PowerShell summary:

```powershell
$r = Get-Content data\reports\journalist\latest.json -Raw | ConvertFrom-Json
$r | Select-Object run_id, status, exit_code, started_at, duration_seconds
$r.stages | ConvertTo-Json -Depth 4
```

Important report fields: `status`, `exit_code`, `stages.scrape.stored`,
`stages.process.new`, `stages.process.events_created`,
`stages.briefs.generated`, `stages.briefs.requested`,
`stages.briefs.skipped_low_ram` and `errors`.

Power checklist:

```bat
scripts\check_power.cmd
scripts\check_power.cmd --skip-ollama
```

`check_power.cmd` is read-only and prints PASS/FAIL for each value:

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

Apply the settings from an **Administrator** prompt:

```bat
scripts\apply_power.cmd
```

This activates High performance, disables idle sleep/hibernate/hybrid sleep, the
hibernate file, disk spin-down, USB selective suspend and PCIe ASPM, sets lid
close to do nothing, and enables wake timers.

Rules for this laptop:

- Keep it on **AC power**. The task is allowed to start on battery, but a long
  CPU inference run drains an 8 GB laptop quickly.
- Keep the lid open or put the closed laptop in a ventilated stand. Lid close no
  longer suspends, so heat has nowhere to go inside a bag.
- **This box is S3, not Modern Standby.** `powercfg /a`, run on 2026-12-12, lists
  Standby (S3), Hibernate, Hybrid Sleep and Fast Startup as *available*, and says S0 Low
  Power Idle is unavailable because "the system firmware does not support this standby
  state" — which is what a Kaby Lake Latitude 5280 is. That is the better case for a long
  scheduled run: there is no S0 state where Windows throttles the CPU and drops the network
  while pretending to be awake. The flip side is that S3 is a *real* suspend, so a sleep
  triggered by lid close, by the idle timer or by a critical battery does not slow a pass
  down, it stops it mid-token — which is exactly what `apply_power.cmd` disables and why the
  lid rule above is not cosmetic.
- Re-run `scripts\apply_power.cmd` after a Windows feature update, which can
  restore the default power scheme.
- Windows Update can still restart the laptop. Set Active hours to cover the
  schedule, or install updates manually in a maintenance window.
- A critical battery level still forces a shutdown. Stay on AC for long runs.

## 5. Review, approve, publish and social packs

Briefs start as **pending**. Nothing is public until you explicitly approve one.
The status flow is:

```text
pending ──approve──> export + index + feed ──deploy ok──> published
   │                                             │
   │                                             └─deploy fails─> pending (export removed)
   └──reject──> brief row, Markdown and social packs deleted; event tombstoned
```

`publish_status` (`pending`/`published`) is separate from generation `status`
(`ok`/`error`) and the older `review_status` column. Failed briefs can never be
published. The event behind a rejected brief is marked `rejected`, so the next
scheduled run does not generate it again.

### 5.1 Approve, reject and deploy

```bat
scripts\publish.cmd list-pending
scripts\publish.cmd list-published
scripts\publish.cmd approve brf_xxxxxxxxxxxx
scripts\publish.cmd approve evt_xxxxxxxxxxxx --deploy-mode none
scripts\publish.cmd reject brf_xxxxxxxxxxxx --reason "wrong cluster"
scripts\publish.cmd backup
scripts\publish.cmd log --limit 30
```

Approval takes a database backup, marks the brief published, rewrites its
Markdown file and rebuilds `index-*.md`, `index.md` and `feed.xml` from **every**
published brief, then runs the deploy command. If deploy fails, the status
returns to pending, that brief's export is removed, the index and feed are
rebuilt and the failure is logged. Rejection backs up first, removes the exported
file and any Instagram/YouTube packs built from the brief, deletes the brief row,
tombstones the event and rebuilds the index and feed.

Every approve, reject, publish, deploy failure, login and backup is appended to
`data\logs\actions.jsonl`. The file never contains passwords, session tokens or
TOTP codes.

Both decisions also move the story's **content item** (see §5.9). Approving records
`drafting → approval → published` in its state history; rejecting retires it — `rejected`
if it never went out, `archived` if it did, because this lifecycle deliberately has no edge
that unsays a publication. Reject deletes the brief row and leaves the item and every
version intact, which matters because after the delete they are the only record left.

Deploy modes are configuration, never web input (set before starting the panel):

| `LEXBRIEF_DEPLOY_MODE` | What runs |
| --- | --- |
| `none` (default) | writes the export only; success |
| `git` | `git add -f <exports>`, commit and `git push` |
| `netlify` | `netlify deploy --prod --dir <exports>` |
| `custom` | `LEXBRIEF_DEPLOY_COMMAND` with `{brief_id}` and `{exports}` placeholders |

`data/` is gitignored, so the git preset forces only the export directory into
the commit; credentials, the database and logs stay local. A deploy command that
exits non-zero (or exceeds `LEXBRIEF_DEPLOY_TIMEOUT`, default 300s) is a failure.

### 5.2 The admin panel

Create the one super-admin, then serve the panel:

```bat
scripts\admin.cmd setup --id editor
scripts\admin.cmd serve
scripts\admin.cmd status
scripts\admin.cmd reset-password
```

`setup` asks for the password twice (minimum 12 characters), prints a TOTP secret
and an `otpauth://` URI, and writes `data\admin\admin.json`. Add the secret to an
authenticator app immediately; it is not shown again. `serve` prints
`http://127.0.0.1:8790` and blocks until `Ctrl+C`.

Security posture:

- the server binds `127.0.0.1` only, rejects non-loopback clients and unexpected
  `Host` headers (DNS-rebinding guard);
- exactly one admin id; passwords are PBKDF2-SHA256 with 600,000 iterations;
- optional TOTP (SHA1, 6 digits, 30-second step, ±1 step);
- five failed logins lock the account for 15 minutes; the lock survives restarts
  and `reset-password` clears it. A stored wait longer than twice the lock is
  dismissed as a clock artefact instead of honoured, and no wait is ever reported
  as longer than the lock itself;
- sessions are server-side and in memory, bound to the client address, expire
  after 30 minutes idle or 8 hours total, and vanish when the panel stops;
- a TOTP code is accepted once per 30-second step: the step that was used is recorded in
  `data\admin\totp_seen.json`, and presenting the same code again is refused with its own
  message rather than counted as a wrong password;
- the session cookie is `HttpOnly` + `SameSite=Strict` (not `Secure` because the
  panel is plain HTTP on loopback), every POST needs a per-session CSRF token,
  and a strict Content-Security-Policy blocks external assets and inline script.
- **two endpoints are exempt from the sign-in check, and the exemption is by endpoint name rather
  than by path prefix**: `PUBLIC_ENDPOINTS = {"login", "static", "healthz"}` in `lexbrief\admin\panel.py`.
  `/healthz` answers `ok` as `text/plain` to anyone on loopback, with no session created and no cookie
  set — the desktop launcher and any liveness probe need a route that cannot itself be the thing that
  fails. A prefix-shaped exemption (`/h*`) would have been a hole; `GET /` and `GET /log` from the same
  unauthenticated client still redirect to `/login`, which is what the guard is tested to do.
- **`POST /logout` is a write like any other**, so it needs the session's CSRF token: a tokenless press
  answers 400 and the session survives it, and no `logout` line reaches `data\logs\actions.jsonl`. A
  signed press destroys the server-side session, deletes the cookie, redirects to `/login` and records
  the actor who left. Closing the browser tab is *not* a logout — the session sits in memory until its
  30-minute idle or 8-hour absolute expiry, which matters on a machine anyone else can sit down at.

**The login page prints this machine's UTC clock**, because two of the ways this panel can
refuse a *correct* password are clock problems rather than credential problems.
TOTP is derived from the wall clock and accepts ±1 step, so a clock skewed by hours or
days rejects every code an authenticator app produces; and the lockout is a wall-clock
span kept in `data\admin\login_state.json`, so a lock written before a correction can
read as "locked for 43200 minutes" on a machine whose clock has simply moved. The panel
now ignores a wait longer than twice the lock, and says so on the page instead of
quietly enforcing it. So when a sign-in fails, read that line first and compare it with
your phone:

```bat
w32tm /query /status          :: read-only; what each answer means is below
net start w32time             :: elevated prompt required
w32tm /resync /force          :: elevated prompt required
```

Three answers to `w32tm /query /status` matter, and they are not the same problem. *"The service has
not been started. (0x80070426)"* means the clock is free-running. `Source: Local CMOS Clock` with
`Last Successful Sync Time: unspecified` means the service is running but has **never** set the clock
from anything, so the reading is only as good as the motherboard. `Leap Indicator: 0 (no warning)`
plus a real `Last Successful Sync Time` is what done looks like. On this machine as of 2026-12-12 the
service is **Running** in that second state, and `w32tm /resync /force` from an ordinary prompt
answers `Access is denied. (0x80070005)` — the resync needs the elevated window.

`scripts\admin.cmd status` prints the same clock reading, the enforced lockout and any
lockout it dismissed as impossible. Syncing the clock does not lift a lockout this panel
considers genuine — `scripts\admin.cmd reset-password` does, needs no elevation, keeps the
TOTP secret, and is the way back in when the five failures were real. Correcting the clock is
the owner's step: `docs\HARDWARE_AUDIT.md` §3.1 records `W32Time` stopped on this machine, and a
time service that has completed no sync leaves the clock free to drift again.

**A damaged `data\admin\admin.json` is not reported as a missing admin.** The credential loader
returns "nothing usable" for an absent file and for a truncated or hand-edited one, and the advice
for a missing admin is `setup` — which writes a new id and a new authenticator secret, so following
it used to destroy the only copy of a secret that is printed once, ever. Now `credential_problem()`
names the damage ("it is not valid JSON", "it holds no PBKDF2-SHA256 password hash", "it cannot be
read") without quoting the file's contents; the login page, `serve`, `status` and `reset-password`
all say *exists but* instead of *not configured*, and `setup` refuses without `--force`. Nothing in
this platform backs the file up — the verified backup path snapshots the database — so repairing it
means editing that file back to health, and `--force` means re-enrolling your authenticator app.

**`admin.json` is readable only by this Windows account, and `admin protect` is what makes that
true.** `lexbrief\privatefile.py` is the single writer for every credential-shaped file, and it
applies an NTFS access entry rather than the mode bit: `icacls <path> /grant:r *<SID>:F` first,
then `/inheritance:r`, then `/remove:g` for any principal still named in the list. The order is
the point. `os.chmod(path, 0o600)` — which all four writers used to call — sets or clears the
read-only attribute on Windows and discards everything else, so the file kept whatever access the
directory granted; until this module landed, `BUILTIN\Users` and `NT AUTHORITY\Authenticated
Users` could both open `data\admin\admin.json`. A `.part` file left by an interrupted write is
removed with its access restored first, so it can never sit unreadable in the credential
directory.

**The directory is narrowed too, and with a different right.** A file nobody else can read is still a
file anyone in `BUILTIN\Users` can *delete* if the folder accepts writes, and deleting `admin.json` is
its own outage. So a credential directory that `write_private` has to create gets the inheritable form
of the same entry — `*<SID>:(OI)(CI)F` — and hands its grant down to whatever is written inside it;
on POSIX a directory takes `0700` rather than `0600`, because a directory at 0600 cannot be entered at
all. A directory that already exists is left as its owner set it, which is why `protect` sweeps
`data\admin` as a named action instead of a write doing it quietly.

```bat
scripts\admin.cmd protect            :: tighten data\admin and every credential file in it
scripts\admin.cmd protect --parent   :: also tighten data itself, which holds the database
scripts\admin.cmd status             :: the "access", "directory" and "parent" lines report each
```

`status` reports `owner-only`, `inherited from its directory`, `unreachable (its access list holds
no entry at all)` or `unknown (icacls unavailable)` for all three paths, and names the verb to run
when one is still reachable by another principal. `protect` exits non-zero if it could not tighten
what it was asked to tighten, and never prints a value from the file.

**The third line is the part a tight folder cannot fix on its own.** `C:\LexBrief\data` currently
carries `NT AUTHORITY\Authenticated Users:(I)(M)`, and `(M)` includes *delete child* — so any local
account can remove the `data\admin` folder, however perfect that folder's own access list is.
`protect --parent` narrows `data` the same way (`icacls data /grant:r "*<SID>:(OI)(CI)F"`, then
`/inheritance:r`), and it is opt-in rather than automatic for two reasons: the same folder holds the
database and every backup in `data\backups`, and one level further up `C:\LexBrief` grants the same
`Authenticated Users:(M)`, so the chain is not closed by any single command. Before you narrow
`data`, know that `C:\LexBrief\.venv` and the scheduled task run as the same account this panel uses
(`schtasks /query /tn "LexBrief Journalist" /fo list /v` answers `Run As User: mohit`), so nothing
legitimate here needs the access that is being removed. To undo it:

```bat
icacls C:\LexBrief\data /reset
scripts\admin.cmd status
```

One warning, earned the hard way on this machine: **a protection step that cannot be verified
puts the old ACL back and says so, rather than pressing on.** Inside a directory whose own
inheritance has already been stripped, a new file arrives with *explicit* entries for the owner,
`BUILTIN\Administrators` and `NT AUTHORITY\SYSTEM` — no `(I)` marker — so `/inheritance:r` finds
nothing to drop there, and `/reset` has no inheritable values to go back to and produces an
**empty** access list. An empty DACL shuts out the owner exactly as thoroughly as it shuts out an
attacker, and `icacls` prints the path with nothing under it, which reads as "no other principal"
unless the code distinguishes an empty list from an unreadable one. That is how the first version
of this module turned a credential rotation into `PermissionError` plus an undeletable
`admin.json.part`. The current version removes extra principals by name, treats an empty list as
hostile rather than as success, and re-grants the owner after every reset. If `status` ever reports
`unreachable` for a credential file, do **not** run `setup` — the file still holds your only TOTP
secret. Make it readable again first:

```bat
icacls data\admin\admin.json /reset
icacls data\admin\admin.json /grant:r "*S-1-5-21-…:F"     :: your SID: whoami /user /fo csv /nh
scripts\admin.cmd status
```

`/reset` on a file inside a stripped directory is what produced the empty list, so follow it with
the explicit grant before anything tries to write through that path. `data\admin\admin.json` had no
second copy anywhere until §5.16 — `scripts\restore.cmd snapshot` is the route that gives it one, and
`verify` is how you check the copy still hashes — which is why nothing in this module is allowed to end
with a file nobody can open.

Pages: **Dashboard** (the morning check from §1.1 — pending count, Instagram
to post, YouTube ready, published count, free RAM with a low-memory warning,
last backup, last run status, model lock and deploy mode, with quick *Open folder*
buttons for ready social packs), **Review** (pending previews with sources,
Approve/Reject), **Channels** (master pause, the per-channel opt-ins and the publication
ledger — §5.14), **Instagram**, **YouTube**, **Studio** (the five engines, plus the pipeline move, the evidence presses and the
SEO and media presses — §5.2.1),
**Providers** (the route ledger and the ₹0 rules — §5.2.2),
**Log**. `data\admin\admin.json` is held
owner-only by an access entry rather than by trust (§5.2), but it is still the one file never to
copy into the repository, a chat, or a backup you upload somewhere you do not control. Stop the
panel when you are done.

**Every route on the panel is pressed in a test, and every press names who made it.** #69g closed the
phase by reading the surface instead of the task list: `.scratch\audit_panel_routes.py` parses the
`@app.get`, `@app.post` and `@app.route` registrations out of `lexbrief\admin\panel.py` — 66 of them, 45
of which answer POST and 44 once the login form is set aside —
and asks three questions of each one. Is the path written as a *string literal* somewhere in `tests\`,
read with `ast` so that a route named in a comment or a docstring is not coverage while
`f"/instagram/{pack}/choose"` still is? Does the view body attribute itself, by reading the session,
calling `create_app`'s `log` closure, handing the work to `start_job` so a `jobs` row names the press, or
passing the `require_human` gate (#69e)? Is its last path segment named in this file? All 66 answer yes.
The script also proves the matcher can say *no*, which is the only reason the three columns mean anything:
three routes that were never registered must match zero literals, and one route that delegates its logging
— `/studio/media/open-folder`, whose `log` call sits inside the `open_folder` helper rather than in the view
— must still read as attributed. Without that second control the extractor returned empty bodies for any
route whose signature was written over more than one line, and accused four routes whose audit lines are
real. Both directions of that failure were live in this file at different points in one evening, which is
what "a check that can only say yes" looks like from the inside.

**Four routes reach Explorer** — `POST /instagram/<brief_id>/<stamp>/open-folder`,
`POST /youtube/<week>/open-folder`, `POST /distribute/<channel>/<brief>/open-folder` and
`POST /studio/media/open-folder` — **and all four now write their record inside that helper rather than in
the view, because only the helper knows whether the folder was there**: `opened` when Explorer got it,
`open-refused` when the path is not a directory, `open-failed` when Windows rejected it. Before #69g three
of the four logged nothing at all and the fourth wrote `opened` *before looking*, so a pack somebody had
cleaned up was recorded as a window that appeared. The Channels route carries one guard its siblings do not
need: `distribute.packages.contents()` answers an **empty** folder string for a brief that never had an
Instagram or YouTube pack, and an empty path resolves to whatever directory the panel was started from, so
without it that press opened the source tree and logged it as a package folder. It now refuses with the
module's own sentence — "no Instagram pack exists for this brief, so there is no card folder to measure" —
and records `open-refused` with no folder named.

**What #69g measured, on a copy of the same file** (`.scratch\verify_panel_69g.py`, full output in
`.scratch\verify_panel_69g.txt`, `RESULT: 0 failure(s)` over 17 checks, elapsed 4.6 s). Every earlier sweep in
this phase answered one corner of the panel -- #124 two GETs, #125 three presses, #126 five, #127 three, #128
three, #129 two. This one answers the panel as a single surface: 19 screens, 31 tables, 66 route decorators
(68 method/path rules, because `/login` and `/healthz` each answer GET and POST), 44 POST routes outside the
login form, 208 forms read back off the rendered HTML. Key lines, quoted:

```
read sweep: 19 of 19 screens rendered 200, slowest /distribute at 0.13 s
PASS  a page load writes nothing across 31 tables  [all counts identical]
PASS  no backup copy appeared during the read sweep  [0 copies]
208 forms across 19 screens: 2 GET filter boxes that need no token, 206 POST forms carrying 206 token fields
sandbox audit trail before the presses: 164 bytes, 1 record(s) from ['login']
PASS  a session with no token is refused on all 44 POST routes, and every one the same way
PASS  and 2 x every POST route wrote no row either  [all counts identical]
PASS  the refused presses left the sandbox audit trail exactly as they found it  [164 -> 164 bytes over 44 presses]
PASS  the media route served the sandbox file, not the live one  [200, 72167 bytes from data\media\itm_4b3ed9dce94d\…]
live database now: 37519360 bytes  sha256 00e389c4f887e3c1…  (-wal 0 bytes)
PASS  all 4 live media files are unchanged  [4 re-hashed]
PASS  all 10 live pack files are unchanged  [10 re-hashed]
PASS  the live audit file grew by nothing  [2070 -> 2070 bytes]
```

Two of the seventeen checks were wrong on their first run and were rewritten rather than dropped, which is the
part of #69g worth keeping. The first counted every `<form>` on a page against every `name="csrf"` on that page
and failed 206 to 208 while the panel was right: the two forms it blamed are the `/distribute` brief and channel
filter boxes, which are `method="get"` and carry no token because `guard()` only refuses POSTs. Forms are now
read one block at a time, and the check names any POST form that renders without its own token. The second asked
that the refused presses leave *no* audit line in the sandbox and could never have passed, because signing in is
itself an audited act -- the 164 bytes it found were one `login` record written before the first press. What the
sweep can claim is narrower and is what it now measures: 44 presses, the file byte for byte unchanged.

Two limits are deliberate. The Explorer routes are pressed here only at guard level -- all 44 POSTs answer 400
inside `guard()`, before their view runs -- so no folder opened on the owner's screen during the sweep, and the
`opened` / `open-refused` records named above come from the tests instead. And nothing in the sweep reaches the
model gateway: the copy arrives with **40 `deferred` job rows** whose `run_after` is already past, so being the
thing that starts a gateway would run the owner's queue against the owner's hardware. Breadth is what this file
proves; each press is proven one surface at a time in §5.2.1 and §5.16.

### 5.2.1 The Studio pages (`/studio`) — the five engines read back

Open the hub at `http://127.0.0.1:8790/studio`. Six pages, one per engine plus the hub, and each is the
screen version of a command you could already run at a console. Since #69f the hub also links the two engine
screens of §5.2.2 — **Providers** and **Cost and network policy** — because every number on this page came from
a route one of those two pages says something about, and both are covered by the same four sweeps:
session, emptiness, read-only, no inline style, no unrunnable command.

| Page | What it reads | The CLI it mirrors |
| --- | --- | --- |
| `/studio` | items per lifecycle state, one card per engine, backup and drill counts, **the move card** | `scripts\content.cmd states`, `… move` |
| `/studio/evidence`, `?item=<id>` | claims, citations, the review queue, **a stored verdict** | `scripts\evidence.cmd summary`, `… report --item <id>` |
| `/studio/seo`, `?item=<id>` | scores, slugs, duplicate and near-duplicate findings | `scripts\seo.cmd summary`, `… show --item <id>` |
| `/studio/media`, `?item=<id>`, `/file/<asset_id>` | library rows, licence state, the renderer, the images themselves | `scripts\creative.cmd library`, `… gallery` |
| `/studio/video` | projects, the six routes, each tool probe and the registry's own state for it, **the open / storyboard / run presses** | `scripts\video.cmd tools`, `… list`, `… open`, `… storyboard`, `… run` |
| `/studio/analytics` | observations per channel, Search Console, source health, filed reports, the learner, **the diff queue with its three answers** | `scripts\analytics.cmd status`, `… health`, `… report`, `… diffs`, `… approve` |

**A page load reads; a press writes.** The rule was never *no buttons on these pages* — it was that a
`GET` cannot write. A verification report stored by a page load would make the audit trail a lie: the row
would say *verified* with no decision behind it. So `/studio/evidence?item=…` prints the report that exists
rather than rebuilding one, `/studio/seo?item=…` says *"it stays a command and never a page load"* instead of
quietly scoring a record, and the video page will not start an encode this machine cannot finish whichever
button on it is pressed. What
#69b added is the other half, and it kept the same shape: every write on a studio page is a `POST` with the
session's CSRF token, every one of them is the exact call the CLI verb makes, and the sweep test that counts
every table before and after still permits no exception.

| Press | Route | What it does | Backup? | The command it is |
| --- | --- | --- | --- | --- |
| Move a piece | `POST /studio/move` | `ContentStore.transition`, with `lifecycle.allowed_next` deciding which buttons exist | no | `scripts\content.cmd move` |
| Re-verify a piece | `POST /studio/evidence/verify` | `report_for_item`: build the report, append the row | no | `scripts\evidence.cmd report --item <id>` |
| Decide a claim | `POST /studio/evidence/claim` | `EvidenceLedger.set_status` with your reason and your session name | **yes** | `scripts\evidence.cmd status` |
| Build one SEO record | `POST /studio/seo/build` | `seo_studio.build_for_item` then `store` — the same builder, the same four compared fields | **yes** | `scripts\seo.cmd build --write`, narrowed to one `--item` |
| Mark a piece SEO-ready | `POST /studio/seo/ready` | `seo_studio.mark_ready`, which walks `lifecycle.route` and writes one `content_states` row per edge | **yes** | `scripts\seo.cmd ready --item <id>` |
| Choose a card | `POST /studio/media/select` | `library.select_asset` — refuses a row that is not `ready` or whose file has gone | **yes** | `scripts\creative.cmd select --asset <id>` |
| Record or withdraw a rights decision | `POST /studio/media/licence` | `library.mark_reviewed`, with `unmark=1` for the way back | **yes** | `scripts\creative.cmd review --asset <id>` (`--unmark` on the console) |
| Re-measure the rows against the files | `POST /studio/media/verify` | `library.verify(repair=True)` — a drifted row is corrected, its old hash kept in `detail` | **yes**, because repair is the write | `scripts\creative.cmd verify --repair` |
| Open a project for a piece | `POST /studio/video/open` | `video_studio.open_project(apply=True)` — same derived id, same shape, same target length | **yes** | `scripts\video.cmd open --item <id> --apply` |
| Cut the storyboard | `POST /studio/video/storyboard` | `video_studio.storyboard_stage(apply=True)` — scenes from the stored article, filed against the project | **yes** | `scripts\video.cmd storyboard --project <vid_…> --apply` |
| Run the stage the row names | `POST /studio/video/run` | a job queue entry that calls `video_studio.run(apply=True)`, after `plan_run` says this machine can finish it | **yes**, inside the job | `scripts\video.cmd run --project <vid_…> --apply` |
| Approve a profile diff | `POST /studio/analytics/approve` | `learning.decide_many([...], "approve")` — the band goes live through `profiles.set_fields`, the only function that can make a voice | **yes** | `scripts\analytics.cmd approve <prp_…> --actor <you> --apply` |
| Refuse a profile diff | `POST /studio/analytics/reject` | the same call with `reject`: the diff's status is the only write, the profile stays as it is | **yes** | `scripts\analytics.cmd reject <prp_…> --actor <you> --apply` |
| Put a field back | `POST /studio/analytics/reverse` | the same call with `reverse`, restoring the row's own `from_value` rather than today's defaults | **yes** | `scripts\analytics.cmd reverse <prp_…> --actor <you> --apply` |
| Walk the restore path | `POST /restore/drill` | `restore.rehearse`: rebuild the copy a plain restore would pick into a temp file, `quick_check` it, open it through the app, read the live database **read-only** for the delta, rewrite `data\backups\last_drill.txt` | no — it writes no row, so there is nothing a copy would protect | `scripts\restore.cmd drill` |
| Take a copy if one is due | `POST /restore/ensure` | `backup.backup_if_stale(apply=True)` at the module's own `STALE_AFTER_HOURS`; the newest copy seconds old means the press writes nothing at all | it *is* the copy | `scripts\restore.cmd ensure --apply` |

The backup column is not a preference either — it mirrors the commands one for one. `content.cmd move` takes
no copy because a move is an appended `content_states` row that the same lifecycle lets you move back, and
`data\backups` is fourteen copies deep, so a copy per click would spend the whole rotation on bookkeeping.
`evidence.cmd report` takes none because a report row is append-only and `latest_report` reads the newest, so
a press can add a verdict but cannot destroy one. `evidence.cmd status` **does** take a verified copy and the
panel refuses to write without one, because that press overwrites the ledger's own derivation with your word
— and `owner:` rationale is what a later recompute will hold rather than re-derive.

The five #69c presses follow the same reading. `seo.cmd build` and `creative.cmd select`/`review` take a verified
copy before they know whether anything will change, so an unchanged build and a refused selection cost a copy too
— measured, not assumed: a re-press of a record the builder reproduces byte for byte still spent one.
`creative.cmd verify` takes one *only* with `--repair`, which is why the button is the repairing form: an
unfiltered re-check that finds nothing writes nothing, and it still copied first. The one place the panel is
cheaper than the console is deliberate and stated in the route: a hand-made `POST` naming an item or an asset that
does not exist is answered before the copy is taken, because a nonexistent row cannot write anything and spending
one of fourteen slots on it would be the panel inventing a cost.

The three #69d presses follow the same reading with one difference worth naming, because it is the only place
the panel is *later* than the console rather than identical to it. The open and storyboard presses copy first
and call the engine second, and both answer a hand-made `POST` naming an item or a project that is not there
before the copy is taken. The run press takes no copy on the click at all: it asks `plan_run` whether this
machine can finish the stage it was handed, a yes goes onto the job queue, and the first thing the queued job
does is take its own verified copy before the engine writes. A press that only queued work has not changed a
row yet, so a copy made at click time would be a copy of the database as it stood before the decision was
carried out — and the honest refusals, which are most of what this page has to say on a machine with no
encoder, would each have spent one of fourteen slots. It is also why run is the only studio press that answers
with a redirect to `/jobs/<id>`: assembling is a sub-process that can outlast the request, and a route that
waited for it would look like a hung panel.

The three #69e presses are the only studio presses that are **identical in cost and order** to their console
rather than cheaper than it, and that is the point of them. `analytics.cmd approve` refuses a machine's actor
name and a diff id that is not in the ledger *before* it copies, so the page refuses them there too: no slot and
no row for either, and a machine's name does not even earn the ledger read, because `require_human` is the first
line of the route. Everything after them runs in the command's order: ledger read, verified copy,
`learning.decide_many` with a single id, audit line. A press the module then refuses (a diff already decided,
an approval a later approval overtook) has therefore already spent its copy, exactly as the console would
have. What the page adds is the two things a terminal does not have to hold side by side: the diff printed as
`learning.diff_lines` renders it, and the *reverse* button shown only while `learning.applied_since` says this
approval is still the one the house is running. One diff per press is a rule, not a shortcut — `approve --all`
exists at a console and has no button here, for the same reason `seo.cmd build --write` stayed a sweep, and
`reverse --all` is refused by the command outright because putting every field back at once is a profile reset.

The two #69f presses sit on the recovery card itself — `Can this be restored?` on the morning screen and
`Backups` on the hub, which is the same reader (`_restore_card`) rendered twice — and they invert #69e's rule
rather than repeat it. There, the page had to be as expensive as the console; here the console costs nothing,
so neither press takes a verified backup first. `drill` writes exactly one file, `data\backups\last_drill.txt`,
which is the record the card reads back, so the press cannot claim a clean restore the screen then contradicts;
`ensure --apply` *is* the copy, and backing up before it would spend two of fourteen rotation slots to make one
file. Neither is queued either, which was the plan until it was measured: a drill on this install's real
35 MiB database runs in **0.87 s** (and 1.16 s with a 296,672-byte `-wal` still beside the live file, because
that is the state the copy is made from), an `ensure` that finds a copy due in **0.39 s**, and one that finds
nothing due in **0.00 s**. Both therefore answer with a flash and a redirect back to the screen the button was
pressed on. That redirect is a table lookup, not a URL: the form posts `page=dashboard` or `page=studio`,
anything the panel does not recognise lands on the morning screen, and a hand-made
`page=https://example.com/` goes to `/` like every other unlisted value.

The card also stopped making its own arithmetic. `a copy is due` is now `backup_if_stale` asked as a dry run —
the identical call the `ensure` press makes with `apply` left off, which writes nothing — so the verdict printed
above the button and the decision the button takes cannot disagree about what `STALE_AFTER_HOURS` means, and the
three lines under `last drill` (`it read`, `copy vs live`, `it refused`) are the drill record's own fields. Those
three got a helper, `_drill_field`, because of a defect #69f found rather than made: `_drill_lines` writes the
word `none` into `missing_tables` and `refusals` for a clean run, both templates guarded on the value being
truthy, and so a *healthy* drill printed "The drill's own copy was missing tables this build later added: none"
on both screens. The hub now links `/providers` and `/policy` (§5.2.2) beside the six studio pages, and both are
in the read-only, session, inline-style and command-hint sweeps that cover this screen. What stays on a console
is the two things a button should not make easy: `restore --from <copy> --apply`, which refuses while anything
holds the live file, and `snapshot --to <folder> --apply`.

The move card is `allowed_next` rendered, not a dropdown of all seventeen states: a state the lifecycle cannot
reach from the piece's current one has no button, and a hand-made `POST` for it still gets refused by the
module and flashed with the module's own sentence, which names the states that are reachable. A reason is
demanded exactly where `requires_reason` says one is needed (the gate, and every exit that means *no*), and the
piece's `content_states` history is printed under the buttons with the session's name on the row the press made.

Three controls remain beside those: *open the folder this piece's images live in* on `/studio/media`, and the
pause / opt-in controls on **Channels** (§5.14). None of the sixteen presses above reaches a model, a platform or
a network, and every one of them lands a line in `data\logs\actions.jsonl` with the session's own name as the
actor — which is what the panel adds over the console, where the same command runs as whoever typed it. The three
video presses hold that rule for a reason worth spelling out: the storyboard is arithmetic on words the pipeline
already stored, the frames go through the same headless renderer as §5.12, and the encoder is the only outside
program any press can start — which is why the page is willing to show that button before FFmpeg exists and
answer the press with the probe's own refusal instead of a half-written file. The three analytics presses hold it
differently and more importantly: `lexbrief\analytics\learning.py` imports no orchestrator, no gateway and no
model lock, so approving a band changes the *prompt of the next brief* without spending a call on this one —
which is exactly why the press takes a verified copy first and why `provider_calls` was measured rather than
trusted to be still (§5.15). Drawing a card is still
`scripts\creative.cmd make --item <id> --apply`, because that is the one press on these pages that would need the
model; what #69c added is the choice about which drawn card a pack reads, which needs neither.
An SEO record is no longer command-only: `/studio/seo` builds one piece's record on a press, which is the narrower
form of the sweep `scripts\seo.cmd build --write` runs, and the sweep stays a command because a button that scored
thirty-six pieces is not a decision anybody made.

Nothing on the two pages is a button the module would refuse. `/studio/seo` prints the ready press only while
`lifecycle.route(state, 'seo_ready')` returns a path — a published piece gets the note that quotes the `None`
instead, and the build press it can still use — and `/studio/media` prints a select press only for a row that is
`ready`, has its file on disk and does not already hold its slot. A card that cannot be chosen is still named by
the console, so the route accepts the name and answers with `library.select_asset`'s own refusal sentence rather
than pretending the row was not there.

`/studio/video` is the one page whose buttons are not filtered by what the module would accept, and that is the
honest shape for it. The lifecycle decides which move buttons exist; nothing in the video engine knows the
machine, so the column names the stage the pipeline is waiting on, the button beside it queues exactly that
stage, and the route answers a press the box cannot finish with `plan_run`'s own reason and its own owner step.
A screen that hid the encode button until FFmpeg appeared would be telling the owner there was nothing left to
do. What the page *does* filter is the stage: a project whose next step is reviewing the film, or nothing
pending, keeps its sentence as text and has no form at all.

What was measured, on a **copy** of the live database (`.scratch\verify_studio_panel.py`) rather than
against the working file:

```
RESULT: 0 failure(s)
copy counts after the reads: {"evidence_claims": 496, "seo_records": 36, "media_assets": 5,
                              "verification_reports": 3, "analytics_observations": 0, "video_projects": 0}
live db sha256 unchanged: True   (791c862c7c97…e679)   live wal bytes: 0
hub pipeline chips: [["29","Drafting"],["2","Published"],["5","Failed"]]
video reasons: generic=0 install-hints=3
video tools: ["ffmpeg · pending","piper · pending","whisper-cpp · pending","graphics · ok"]
```

`verification_reports` staying at 3 is the line that matters: a page that decided to write a verdict
would move it. The `open-folder` control was exercised with `os.startfile` replaced by a recorder, so
the run proved the call and its argument (`C:\LexBrief\data\media\itm_4b3ed9dce94d`) without opening a
window, and refused with `400` before the token was sent.

**What #69b measured, on a copy of the same file** (`.scratch\verify_studio_presses.py`, full output in
`.scratch\studio-presses-125-verify.txt`, `RESULT: 0 failure(s)`). The copy carried the install's own ledger —
36 pieces, 496 claims, 40 state rows, 3 reports, 54 provider calls — and the subject was a live `drafting`
piece with 21 claims. Key lines, quoted:

```
five GETs -- both ?move= pages and both ?item= pages among them -- changed no row in any of the 31 tables
itm_281f6e6d5d32 is 'drafting'; the card offers ['editing', 'approval', 'deferred', 'failed', 'rejected', 'cancelled', 'archived']
   the card is allowed_next(drafting) rendered: 7 forms, in order
   reason-required inputs: 6 (lifecycle says 6); confirm dialogs: 4 (protected-or-exit says 4)
move -> approval bare: 302 -> The lifecycle refused: editing → approval is an allowed move, but it needs a written reason
   the refusal names the missing reason, not a missing edge
   state now 'editing'; rows written by four accepted presses: 3 content_states, tables touched {'content_states': 3}
   ver_a83ca65645d23e43 (clean) is on the page as the stored verdict
   one verified backup first, then the UPDATE: lexbrief-20261212T224337544613Z.db
   three refusals wrote no row and copied no database
no outbound request was attempted in the whole run: urlopen was never called
rows the whole run wrote to the copy: {'content_states': 4, 'verification_reports': 1}
live db sha256 unchanged: True   (8bd4e76ea51a4977…)
```

The 35.7 MiB copy named on the backup line is the only one the run took, and it landed in the sandbox's own
`backups` folder; nothing was written to `data\backups`.

The two refusals an owner sees on the page are different sentences on purpose, because they are different facts:
`editing → published` is a move the machine does not contain, and `editing → approval` with no reason is a move
it does. `lexbrief\content\lifecycle.py` used to print *"is not an allowed move"* for both, followed by a list of
next states that included the one it had just denied — so the gate's own card contradicted itself on the screen
where the reason is typed. Now only the first says that, and the panel's lead-in is the neutral *"The lifecycle
refused:"*. Pressing either one changes no row; the refusals were counted, not assumed.

**What #69c measured, on a fresh copy of the same file** (`.scratch\verify_studio_seo_media_presses.py`, full
output in `.scratch\seo-media-presses-126-verify.txt`, `RESULT: 0 failure(s)`). The copy held 36 pieces, 36 SEO
records, 5 media rows, 40 state rows and 54 provider calls, and the four subjects were picked off the live ledger
because each exercises a different branch: a record built before its brief had a headline, a record the builder
reproduces byte for byte, a piece at score 100 with a legal route to `seo_ready`, and a published piece whose
route does not exist. The five media rows all belong to that published piece, and all of them are
`card_identity` ids — the population the re-check used to fail on. Key lines, quoted:

```
build itm_79b59e7c5401: 302 -> record updated — score 95, 0 blocker(s), 1 warning(s)
   stored before: slug 'brief' title 'Untitled brief' score 55
   stored after : slug 'supreme-court-allows-bike-taxi-services-in-karnataka' title 'Supreme Court Allows Bike…' score 95
   unchanged, and updated_at stays 2026-12-12T23:28:13+00:00: no fake 'last touched by me'
build itm_281f6e6d5d32: 302 -> record unchanged — score 95 … it spent its copy before measuring
build unknown: 302 -> No content item itm_never_written — no record was built.
ready itm_21b516dd1371 from 'drafting': 302 -> drafting → editing → seo_ready — scored 100 and recorded … by editor
   route(drafting, 'seo_ready') = ['editing', 'seo_ready']; the press wrote [('drafting','editing','editor'), ('editing','seo_ready','editor')]
ready itm_4b3ed9dce94d (published): 302 -> not moved — no forward route from published to seo_ready
select ast_6d24b793562e2323 (unavailable): 302 -> Not selected: ast_6d24b793562e2323 is unavailable, not ready:
   ProviderDeferred. Fix the asset or choose another one.
licence ast_4f8ca804305953dd: 302 -> review recorded for the story asset … The audit log carries the name
verify after drift: 302 -> Re-measured 5 row(s) …: 1 corrected. Findings file_changed=1
   still the same 5 ids, and the repaired row is still ast_ee3b10c12ad81fc9
   ast_ee3b10c12ad81fc9.png is still in place at 72168 B, the size the drift left it
rows the whole run wrote to the copy: {'content_states': 4}
fifteen refused requests spent no backup slot and wrote no row: guard() answers before the route runs
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   live media files unchanged: True (4 files)
```

The only rows that grew are the four `content_states` lines the ready walk wrote and the hub's own walk back —
`seo_ready → editing → drafting`, pressed on `/studio/move` afterwards, because an SEO-ready piece is not stuck
there. Both media repairs ran against files in the sandbox: the script copies `data\media` and rewrites
`media_assets.path` into the copy first, since that column is absolute and a repair would otherwise have written
to the live cards. `provider_calls` stayed at 54 and `urlopen` was never called.

Two defects came out of running the presses rather than reading the code, and both are fixed where they live:

* `library.verify` corrected nothing for a locally drawn card. Its repair branch called `register_asset` without
  the row's own id, so the helper derived one from `(item_id, role, path)` — a different string from
  `card_identity`, which is what the graphics engine files a card under. The repair
  looked like a *new* asset and died on the `UNIQUE (item_id, role, path)` index instead of updating the row it
  had just measured, and it took `created_at` and `selected` with it. Passing `asset_id=asset["asset_id"]` back
  makes it the same row; the run above shows the id unchanged, `detail.previous_sha256` holding the old hash, and
  `selected`, `created_at`, `role`, `rights_reviewed` and `licence` untouched while `updated_at` moves.
  `scripts\creative.cmd verify --repair` was broken the same way, so this was never panel-only.
* The build press blanked `seo_records.updated_at`. `seo_studio.store` writes
  `record["updated_at"] or now`, and the panel passed neither, so the column the page prints as *stored …* went
  empty on an update — while `scripts\seo.cmd build` stamps it, because `build_many` computes one `now` and hands
  it to the builder and the writer. The route now takes a single `utc_now()` and passes it to both, which is what
  makes a panel press and a scheduled sweep agree about when a record was last measured. The old test only
  asserted the stamp *changed*, which a blank satisfied; it now asserts the full `…T…:…:…+00:00` shape.

**`/studio/media/file/<asset_id>` takes a key, never a path.** A row in `media_assets` knows where a
file is, and knowing is not permission: the library's two rules — the file sits inside
`data\media`, and its suffix is an image — decide whether the route serves it. On the live copy it
served the one card that should render (72,167 bytes, PNG magic `89504e47…`) and answered `404` for a
row whose path *is* the database file, for a row whose file was never written, for a key with no row,
for a string that is not a key, and for four traversal probes, with no `SQLite format 3` bytes in any
of those bodies. So it is safe to link from a page, and it will not become a file reader.

**The dashboard's restore card** (§1.1) is the panel half of `scripts\restore.cmd status` (§5.16), and since #69f
it is a screen rather than a report: three readings and two presses. The readings are how many copies
`data\backups` holds and how far behind the live file the newest one has fallen; when the path was last actually
walked, with the drill record's own `it read`, `copy vs live` and `it refused` lines under it; and whether a copy
is *due*, which is `backup_if_stale` as a dry run rather than the panel comparing an age against a number it
invented. The presses are `drill` and `ensure --apply`, on both this card and the hub's `Backups` card, and the
sentence under them names what no button does: `restore --from <copy> --apply` and `snapshot --to <folder>
--apply` stay at a console. It is what turns *"there are files in that folder"* into *"this database has been
restored from a copy, here is when, and here is the button that checks it again."*

**What #69d measured, on a copy of the same file** (`.scratch\verify_studio_video_presses.py`, full output in
`.scratch\video-presses-127-verify.txt`, `RESULT: 0 failure(s)`). The machine's own probe was read first, and this
is a machine with no encoder: `routes ['captions', 'draw', 'storyboard'] open / ['assemble', 'narrate',
'transcribe'] shut`, `can_render=False`, `encoder=none`, and FFmpeg's absence worded by the probe as
`ffmpeg is not on PATH on this machine`. The subject is `itm_f79dfdcebf1f`, the §5.13 piece, picked off the live
ledger because it holds the longest stored article the pipeline has and already has a measured ten-scene
`explainer-90s` cut. `video_projects` and `video_scenes` were empty in the copy and empty in the live file, so
every video row below is this run's. Key lines, quoted:

```
open itm_f79dfdcebf1f (explainer-90s): 302 -> vid_cb92fe4e679b132f: project created — Landscape explainer (16:9), 16:9, 90s target
   1 new project row, status 'planned', aspect 16:9, target 90.0s, title 'Supreme Court Urges Calcutta High Court to E' taken from the stored article
   one verified backup first, then the INSERT: lexbrief-20261213T002357627780Z.db
open again: 302 -> vid_cb92fe4e679b132f: project existing … Re-read as it stands; the row was already exactly this.
   the same id and still 1 rows: the id is derived from (item, shape), so a re-press cannot start a second film
   it spent one anyway (lexbrief-20261213T002357985662Z.db): open_project has no unchanged branch, so the copy goes first as the command's does
open landscape-4k: 302 -> The engine refused to open a project for itm_f79dfdcebf1f: unknown video format 'landscape-4k'; …
   the engine's sentence, not a panel's: the format list lives in storyboard.formats() and nothing here repeats it
storyboard vid_cb92fe4e679b132f: 302 -> 10 scene(s) totalling 67.8s are stored against vid_cb92fe4e679b132f … Backup first: lexbrief-20261213T002358565019Z.db
   10 rows, positions 1..10, kinds [closing, context, hook, outro, point, quote], 67.8s of board, statuses [planned]
   provider_calls stays 54: the board is arithmetic on words the pipeline already stored, so no call is owed
run assemble (before frames): 302 -> vid_cb92fe4e679b132f: not queued, because this machine cannot finish the job.
                                     Nothing was spent: no job, no backup, no frame drawn, no process started.
                                     assemble — none of the board's 10 scene(s) has a drawn frame, so there is nothing to encode.
   no job, no copy, no row, no file: the refusal is the whole response
run frames: 302 -> /jobs/veJIzRLM2rOT   job ok in 13.0 s   durable job row: ('veJIzRLM2rOT', 'video-run', 'ok')
   the copy belongs to the job, not the click: lexbrief-20261213T002359045955Z.db (35.8 MiB)
   10/10 scenes carry an asset; 10 new media rows   all 10 frames are PNGs inside the sandbox media root, 29-64 KiB each
   rows the queued run wrote to the copy: {'media_assets': 10, 'jobs': 1}   live media folder untouched: 4 files, same sizes
run assemble (every frame drawn): 302 -> … not queued … assemble — ffmpeg is not on PATH on this machine.
   the reason in the flash is the reason `tools` prints -- the panel adds no opinion of its own about why FFmpeg is missing
   no job row, no copy, no output_path: 10 frames are still all this project has
run preview: 302 -> /jobs/RuhWSSA0f12H   job ok in 0.4 s -> …\reports\video\vid_cb92fe4e679b132f\preview.html
   13120 B of preview under the sandbox reports root (True), naming 10 frame file(s)
vid_cb92fe4e679b132f: module says next_stage=assemble / scenes 10 drawn 10 / status framed / the page offers [('/studio/video/run', 'assemble')]
   all 1 project row(s) put the engine's own next_stage on the page as their button, with the console command printed under it
rows the whole run wrote to the copy: {'media_assets': 10, 'video_projects': 1, 'video_scenes': 10, 'jobs': 2}
nine refused requests spent no backup slot and wrote no row: guard() answers before the route runs
itm_f79dfdcebf1f is still drafting: this engine reads the article and never edits it
distinct verified backups the run took: 6, rotation holding 6 of 14
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   live media files unchanged: True (4 files)
```

The two `assemble` refusals are one route saying two different true things, and they are why the press consults
`plan_run` before the queue exists: while no scene has a frame, the shut route is *this board has nothing to
encode*; once the ten PNGs are on disk, it is the probe's own sentence about FFmpeg. Neither press made a job
row, took a copy, or set `video_projects.output_path`. The stages this machine can finish were queued and
reported on their own page — `frames` is the only press in the panel whose verified copy is taken *inside* the
job, and `preview` wrote its HTML under the reports root and named every frame file it drew.

Two defects came out of pressing rather than reading, and both are fixed where they live:

* `video_studio.get_project` answers a project nobody filed with an **empty mapping**, never `None`, and the panel
  tested `is None`. So a storyboard press for a made-up project id fell through to the stage and took a verified
  backup before failing, and a run press answered the module's `require_project` sentence instead of its own. Both
  routes now read `if not found:` — the same test `scripts\video.py` makes.
* A refusal that quotes two shut stages, each with the probe's reason and the install hint, is longer than
  `FLASH_MESSAGE_LIMIT` (400), and a cut that lands mid-sentence loses the refusal itself. The message now leads
  with the panel's own two claims — not queued, and nothing spent — puts the probe's reason next, and *drops* the
  install hints rather than truncating them, because the tool block at the top of the same page already prints
  each hint in full.

One difference is worth stating instead of smoothing over. The *open* press spends a verified copy on a re-press
that changes nothing and on a format the engine refuses, because `open_project` has no unchanged branch and the
copy goes before the call — which is exactly what `scripts\video.cmd open --item … --apply` does. The only place
this press is cheaper than the console is the piece that does not exist, checked before the copy. A page that
quietly refunded slots the command spends would make the two surfaces disagree about what a decision costs.

**What #69e measured, on a copy of the same file** (`.scratch\verify_studio_analytics_presses.py`, full output in
`.scratch\analytics-presses-128-verify.txt`, `RESULT: 0 failure(s)`). This is the one studio page whose live queue
is genuinely empty, and the run prints that instead of working around it: the live file holds 37 stored versions,
*every one of them* `author='agent'`, 0 diffs, 0 profile rows and 0 memory rows — so there was nothing to approve,
and the evidence the presses answer had to be created the way the review queue creates it, by writing owner
versions on the copy with the same `ContentStore.add_version(author="owner", …)` a person's edit goes through,
reusing each piece's own stored words. Two live drafting briefs, one owner rewrite each, a second pass over both
later, then the learner at its own gate and again with the gate lowered. Key lines, quoted:

```
live db: [('agent', 37)] version(s) by author, 0 profile diff(s), 0 profile row(s), 0 memory row(s); wal 296672 B
the copy holds 36 item(s) and 37 version(s) across 31 tables; profile_proposals=0 editorial_profiles=0
   ok  an empty queue offers no button the module would refuse
   ok  nine refused requests spent no copy and wrote no row
propose at the default gate (minimum_n=5): 0 diff(s) filed, 9 held
   why: nothing to propose: every field is measurable in fewer than 5 owner rewrite(s) in this window, or only
   within one piece, so the measurements are real and the sample is thin (§19)
propose --minimum-n 1 --apply: 8 diff(s) filed in bat_live, 1 held
   diffs filed: [('body_words', [300, 450], [143, 251]), ('caveats', [1, 4], [1, 2]), ('headline_words', [4, 16],
   [6, 9]), ('key_points', [3, 5], [2, 3]), ('lead_words', [35, 60], [24, 39]), ('what_happened_paragraphs', [3, 5],
   [1, 2]), ('what_happened_words', [180, 280], [109, 205]), ('why_it_matters_words', [70, 120], [20, 58])]
   ok  the learner's own contract check still passes on this data -- []
approve -> prp_c82e75e89903561e: approve by editor — headline length is now 6-9 words in the house profile
   (it was 4-16 words) Backup first: lexbrief-20261213T010429417030Z.db.
   ok  the live voice moved to the diff's band -- [4, 16] -> [6, 9]
   ok  no other field of the voice moved
   ok  the write is the profile row and the diff's own UPDATE -- {'editorial_profiles': 1}
reject -> prp_dbccedc779c1e33b: reject by editor — lead length stays exactly as the profile has it: the diff's
   status is the only write, and the feedback it rested on is left unapplied, because it still is.
   ok  a rejection left the live voice exactly where it was
   ok  the reject still copies first, as the command does -- lexbrief-20261213T010429855421Z.db
reverse -> prp_c82e75e89903561e: reverse by editor — headline length went back from 6-9 words to 4-16 words,
   read off this row's own ``from_value`` rather than recomputed from today's defaults
   ok  the voice went back to the row's own from_value -- [6, 9] -> [4, 16]
   ok  a reversal updates the profile row rather than filing a new one
second answer -> prp_c82e75e89903561e: approve refused — prp_c82e75e89903561e is already reversed, so it cannot
   be approved again — run propose again to ask about this field with the current evidence
   ok  the refusal wrote nothing -- {}
   ok  and it still spent the copy the command would have spent -- lexbrief-20261213T010431263364Z.db
a second batch filed 7 diff(s) in bat_second
   ok  the second diff starts where the first approval left the profile -- [143, 251] -> [134, 242]
   ok  the older approval names the decision that overtook it
   ok  and offers no button the module refuses for a superseded diff
   ok  the module's own refusal: prp_0827e6bc5b475a02: reverse refused — body_words was approved again after this
   diff (prp_07999d85735eaccd on 2026-12-13); reversing this one would overwrite the later decision, so propose
   the number again
   ok  signed in as 'learning-agent' through the panel's own login -- login page 200, token found, POST 302 -> /
   ok  'learning-agent' refused by the learner, not the page: approve refused: approve the house style needs the
   owner's name: learning-agent is a program, and agent auto automatic backfill cli learning-agent lexbrief model
   orchestrator pipeline system unknown are the names automation is allowed to write under (a proposal, never an
   approval)
   ok  an unsigned press cost no copy, no lookup and no row -- {}
   ok  the diff it aimed at is still waiting
rows the whole run wrote to the copy: {'content_versions': 4, 'content_states': 4, 'editorial_feedback': 4,
   'editorial_profiles': 1, 'profile_proposals': 15}
   ok  the two tables this page owns are the only ones that grew -- diffs 15, profiles 1
   ok  no outbound request was attempted: urlopen was never called -- []
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   wal: 296672 B -> 296672 B, mtime moved=False
live rows now: 0 diff(s), 0 profile row(s) -- the copy holds 15/1
distinct verified backups the run took: 7, rotation holding 7
RESULT: 0 failure(s)
```

Seven copies for the seven presses that reached the module, and not one for the nine the guard refused before a
route ran — that is the parity claim in numbers. `analytics_decide` gates in the console's order and no further:
`require_human` first, so the `learning-agent` press above cost no copy, *no ledger read* and no row, was audited
under the machine's own name, and left its target still `proposed`; then a blank form; then the ledger read; then
a made-up id; and only after all three does `backup_or_refuse` take its copy. The first two are free on the CLI
too — an argparse error and a `--diff` the ledger has never seen — and both are pinned live in
`tests\test_admin_studio.py::test_an_id_that_is_not_in_the_ledger_is_refused_before_anything_is_spent`, which
counts the three `*-refused` audit lines and asserts none of them carries a `backup` key. What is *not* free
is a refusal the module itself makes: answering a reversed diff and reversing a superseded one each cost a copy
and wrote nothing, exactly as `scripts\analytics.cmd` does when it copies before it asks.

What the three verdicts write is different, and the page says which rather than reporting a generic success.
`approve` went through `profiles.set_fields` — the only path in this codebase that makes a voice live — and moved
exactly one field (`headline_words [4, 16] → [6, 9]`, every other field checked unchanged) while creating the
copy's first `editorial_profiles` row, which is what `editorial_profiles=0` in the live file says has never
happened here. `reject` wrote the diff's status and nothing else: the voice came back identical, and no profile
row came from it. `reverse` restored the row's own `from_value` (`[6, 9] → [4, 16]`) rather than recomputing from
today's defaults, and updated the existing profile row instead of filing a new one. The supersede half is what no
unit test can show: after a second approval of the same field, the older card reads `Superseded:` with the newer
id, offers no reverse button, and the module's own refusal names the decision that would have been overwritten.

The WAL is measured here rather than demanded. `data\lexbrief.db-wal` was 296,672 bytes before and after, with an
unchanged mtime — the honest statement is *"it did not move while this run read it"*, not *"a read-only
connection leaves no WAL"*, because a last connection out can checkpoint one and change the file without changing
a row. `8bd4e76ea51a4977…` is the same live hash every #69 run has printed, and the live ledger and profile table
read back 0/0.

**What #69f measured, on a copy of the same file** (`.scratch\verify_studio_restore_presses.py`, full output in
`.scratch\verify_studio_restore_presses.txt`, `ALL CHECKS PASSED`). The copy carried this install's real numbers —
2,589 events, 35 briefs, 145 runs, 36 pieces, 37 stored versions, 496 claims — because the point of these two
presses is what they print, and a two-row seed prints nothing worth reading. Key lines, quoted:

```
0.00s -> / [warn] The drill did not reach the end of the path, so nothing is proven restorable, and no row of
         the live database changed. Why: nothing to drill: …\data\backups holds no restorable copy
   PASS  no drill record was written
   PASS  the card still reads never drilled
0.38s -> / [ok] lexbrief-20261213T014428236188Z.db written, and it opens (ok), because the folder held no copy
         of this database at all. The card's gap line re-reads itself from the folder.
   PASS  last_backup.txt names the press and the admin  [lexbrief-…Z.db / panel owner]
   PASS  the card now reads not yet
0.00s -> / [ok] Nothing was due, so nothing was written: the newest copy is 0 h 0 m old, inside the 20 h allowance.
0.87s -> /studio [ok] Drilled lexbrief-20261213T014428236188Z.db: it restores, opens through the app and answers
         (pending events = 2553, pending publications = 29). The live database was untouched; the card re-reads
         this drill from its own record. It is 0 row(s) behind live.
   tables: 31   quick_check: ok   missing_tables: none   refusals: none
   app_reads: pending events=2553, pending publications=29
   deltas_vs_live: events=0, briefs=0, runs=0, … , publications=0, analytics_observations=0
   PASS  no row of the database moved  [{events: 2589, briefs: 35, …} -> unchanged]
   PASS  no job was queued for a press that answered inside its own request  [jobs 40 -> 40]
   PASS  the folder still holds the one copy
   PASS  page='studio' lands on /studio · page='https://example.com/' lands on / · page='Owner' lands on /
   statuses logged: drill, drill-refused, ensure, ensure-none-due
live database sha256 after: 8bd4e76ea51a4977…   PASS  the real data\lexbrief.db is byte-identical
   PASS  …and so is its write-ahead log  [296672 bytes]
```

Three things in that block are the claims, and each is a count rather than a sentence. **The drills cost no row
and no slot**: four drills and two ensures ran against the copy, and the only things that moved were in
`data\backups` — one `lexbrief-…db`, `last_backup.txt`, `last_drill.txt` — beside the appended audit lines in
`data\logs\actions.jsonl`, with `jobs` flat at the 40 rows the copied database already held. **The refusal is
inert**: the first press had nothing to drill, `rehearse` returned before the `finally` that writes the record,
and the card went on saying `never drilled` instead of trading a true emptiness for a claim. **The card reads what
the press wrote**: `pending events=2553` and `events=0` are on the screen because they are in the record, and the
two `none` fields print no caveat line — which is the defect found here, since both templates guarded on a truthy
value and the record's word for *nothing* was the string `none`, so every healthy drill on this install had been
reporting that its own copy was missing tables.

The `0 row(s) behind live` is not the state of the real machine: this copy was drilled seconds after it was made,
so the delta was zero by construction. The record on the live install — `data\backups\last_drill.txt`, drilled at
`2026-12-12T13:12:25+00:00` against `lexbrief-20261211T231959694289Z.db`, which is now 12 h old — reads
`deltas_vs_live: events=-117, … runs=-17, …`, which is exactly the gap `ensure` exists to close and the reason the
`a copy is due` badge is on the card.

"A page load writes nothing" no longer needs the word *mostly*. It used to: every page in this panel draws the
header's distribution summary, and `lexbrief\distribute\controls.py`'s `state()` answered that question by
seeding a default row per channel — six rows, `actor='system'`, inserted and committed inside a function
documented as reading, on a database that had never published anything. Idempotent, harmless, and still a
write on a read path, which is the kind of thing that makes "the panel changed nothing" unfalsifiable.
Since #122 `state()` describes an absent row from the same defaults `_ensure` would have inserted, so
`publish_controls` stays empty until a person pauses a channel or opts one in to automatic publishing — and
the row the pause needs is created by the pause, not by the page that shows it. This install's table is *not*
empty, and nothing has deleted it: six rows all stamped `2026-12-12T07:02:32+00:00` are the residue of the old
read path, left alone because a row holding the defaults and no row at all answer every caller the same way. A
fresh database does now stay at zero — checked on a copy of the live file, where clearing those six and asking
`state()` twice, plus `check()` for each channel, `is_paused()` and `wants_automatic()`, left the count at
**0**, and the `pause()` pressed afterwards created exactly one row (`'*'`).
`tests\test_admin_studio.py`
counts every table before and after a sweep of every page and now permits no exception at all;
`tests\test_distribute_store.py::test_reading_the_controls_does_not_seed_them` pins the same rule at the
module, including that a read still answers for all five channels.

### 5.2.2 The Providers and policy pages (`/providers`, `/policy`)

`http://127.0.0.1:8790/providers` is the screen version of `scripts\providers.cmd`, and `/policy` the screen
version of `lexbrief\policy.py`. They exist because Phase 1 wrote both returns for a dashboard it never got:
`panel_view()` groups the 16 declared routes by capability with the honest wording already computed — a route
nobody has probed reads **not checked**, and a quota no provider reports reads **not exposed by provider** —
and `policy.report()` prints the rules the engine actually enforces. The page renders them unchanged. It
queries nothing of its own, so the panel and the CLI cannot disagree about a number you are about to act on.

| On the page | Where it comes from |
| --- | --- |
| the stats strip (routes, usable, not checked, by hand, calls, spend) | `ProviderRegistry.summary()` and the grouped rows |
| one table per capability, with state, meaning, cost model, licence, quota, last call | `ProviderRegistry.panel_view()` |
| *Catalogue problems* | `catalogue.validate()` — empty means every row is usable as declared |
| the last 25 calls, with the seconds each took | `provider_calls`, newest first |
| `/policy`: budget, the 12 flags, per-capability hosts, blocked hosts, billing markers | `policy.report()` |

**Two buttons, and they are not the same thing.** *Sync catalogue* is bookkeeping: it adds a row per declared
route and updates one whose declaration changed, after taking a backup — and if the backup fails, nothing is
written. It probes nothing, so an automatic route still reads `not checked` afterwards, and a row that already
matches is left completely alone. That last part is not tidiness: `providers.updated_at` is the column the
model gate ages a latched refusal against (§3), and a sync that re-stamped it on every press would keep a
`FREE_BUT_QUEUED` permanently fresh and park a pass forever. *Re-check every route* is the measurement. It runs
as a job — it asks the model server (4 s), reads free RAM, looks for a Chromium build, and with the tick,
fetches each declared public Space (8 s each) — and it stores what the probes answer.

Read the warning on that button before pressing it during a pass. A check that finds free RAM under
`LEXBRIEF_MIN_FREE_RAM_MB` (1,500 MB here) writes `ollama` as `FREE_BUT_QUEUED`, and the next model call
defers. The state expires into a new measurement on its own after thirty minutes, so this is never a dead end
— but it is a consequence, and pressing Re-check while a scheduled pass is running measures the machine that
pass is working on. The `remote` tick is off by default; left alone, *"no request left this machine"* is what
the job reports, and a route whose only open question is remote stays `not checked` rather than being guessed
in either direction.

What was measured, on a **copy** of the live database (`.scratch\verify_providers_panel.py`) rather than
against the working file. The run was made twice four minutes apart and both agree; the second is saved
verbatim in `.scratch\providers-panel-124-verify.txt`, which is where the lines below were taken from.

```
RESULT: 0 failure(s)
providers rows on the copy: 16 calls: 54
200   44086 B  41 ms  /providers      200   14423 B  27 ms  /policy
the two GETs changed no row in any table
sync 1: 0 row(s) added, 0 declaration(s) changed  → rewrote 0 of 16 rows
two syncs left every updated_at untouched, incl. the latched row (ollama FREE_BUT_QUEUED @ 2026-12-12T20:26:03+00:00)
backups taken by the panel: 2 (newest lexbrief-20261212T214521866837Z.db)
job provider-check: ok  checked: 16 → 3 FREE_AND_AVAILABLE · 8 TEMPORARILY_UNAVAILABLE · 2 MANUAL_BROWSER_REQUIRED · 3 UNSUPPORTED_OR_PAID
no outbound probe was attempted: default_remote was never called
provider_calls unchanged at 54
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   live wal bytes: 0
```

`checked: 16` with `provider_calls` still 54 is the line that says a probe is not a call, and the untouched
hash is the line that says none of it reached the working file. One row is worth knowing about: the copy's
`ollama` went `FREE_BUT_QUEUED → FREE_AND_AVAILABLE` on the strength of *"http://localhost:11434 is answering
with 1 model(s) installed; 3756 MB free"* (3,923 MB on the first run — a reading, not a constant) — the
20:26:03Z latch describing a machine it no longer described. That is what Re-check is for when you want the
answer now rather than within thirty minutes. Do it against a
copy if you want to see it first: `scripts\providers.cmd --dry-run` prints the same states without writing.

**The policy page has no controls, on purpose.** It carries one `<form>` — the shared sign-out in the header —
and prints `editable: False` beside the flag list, because `FLAGS` is a read-only mapping with every value
`False` and nothing in the codebase reads an environment variable to change one. A switch there would be a way
to spend money, which is the single thing Phase 1 was written to make impossible. Blocked hosts are listed
even for capabilities that would never reach them, so a future allow-list edit cannot accidentally open a paid
endpoint, and the billing markers are screened into the URL and credential shapes regardless of host.

A routing detail the verification records so nobody "fixes" it: a POST with no token answers **400**, not 405,
even on a route that does not accept POST — Flask defers a method mismatch until after `before_request`, so
`guard()` speaks first. A GET on a POST-only route reaches the router and answers 405.

### 5.3 Instagram agent

Only **published** briefs can be selected. One Instagram pack is three steps:

1. one DeepSeek call writes the caption (90–160 words), 8–12 hashtags, a
   description of the picture the story implies, and alt text;
2. the creative studio draws up to four cards **on this machine** from the brief's
   own stored headline, figures and quotes — a square feed tile, a wide header, a
   vertical story frame, plus a quote card and a chart card when the piece holds
   the words or the numbers for them. Each card is rendered by local headless
   Chromium at its declared size, registered in `media_assets`, and copied into
   the pack folder. No network, no account, no quota: ₹0;
3. one DeepSeek call scores relevance, quality and Instagram suitability from 1
   to 10, lists problems and returns `publish` only when every score is at least
   7 and the caption is 90–160 words.

If the first caption falls outside 90–160 words, the agent makes one bounded
rewrite call before drawing the cards. A rewrite that is still out of range is
discarded and the reviewer flags the original length, so the target is enforced
without looping model calls.

**Limitation:** DeepSeek-R1 cannot see pixels. The scores judge the written pack
and technical image metadata (count, dimensions, aspect), not the actual visual
quality. Each image card also shows a deterministic technical score (resolution,
whether it matches the shape its slot was drawn for, file size); it is not a
visual review. Look at the contact sheet and
choose the image yourself. The panel shows the caption, hashtags, prompt, scores
and problems for each pack, a five-step status strip (caption, images, review,
chosen image, ready/posted) and a **Copy caption** button that copies the caption
and hashtags together.

Choose an image to write `chosen.json` beside the caption and build the
ready-to-post folder (see 5.7); otherwise regenerate the images (the caption is
kept and re-reviewed), re-run the review, or delete the pack. Layout:

```text
data\social\instagram\<brief_id>\<timestamp>\
  pack.json      caption, hashtags, prompt, images, metrics
  caption.md     copy-ready caption and hashtags
  images\01.png  up to four cards (square, wide, story, quote, chart) — and if you
                 selected your own picture in the library (§5.12), that file is 01
                 and the drawn cards follow it
  review.json    scores, problems, verdict and the text-only limitation
  chosen.json    the selected image with its caption pack
  ready\         caption.txt, hashtags.txt, post.png, metadata.txt (see 5.7)
  posted.json    manual "posted" flag, written by Mark as posted (see 5.7)
```

The cards are files of the media library wearing a second hat. The addressed
original stays at `data\media\<item_id>\<asset_id>.png` with its ledger row, and
the pack copy is what you drag into the Instagram app. Deleting a pack therefore
does not delete the studio's card, and **Prune media** can still find it.

Renderer install (once): `.venv\Scripts\python.exe -m playwright install chromium`
— Chromium only; no Firefox or full Chrome installation is needed. Nothing else
is downloaded and nothing is contacted: the browser is opened against a local
temporary file.

If no cards can be drawn the caption is kept with status `image_failed`, and the
pack page shows a plain-language reason instead of a placeholder picture:

* **"not enough memory free"** means the renderer declined to start a browser
  below the RAM floor rather than risk the Ollama run. Close memory-heavy
  applications and press **Regenerate images**. The cards were *deferred*, not
  lost — the media ledger records them as `deferred`.
* **"nothing worth drawing"** means the stored brief has no headline, no lead and
  no figures, so a card would be decoration. Fix or rewrite the brief; the studio
  will not draw empty quotation marks or a chart with no numbers.
* **"no Chromium build"** means the renderer is not installed on this machine;
  run the install command above.
* **"a render is already running"** — one browser at a time on this host; wait
  for the first card and retry.

To get a photograph instead of a card, make one yourself in a browser and adopt
it: save it into `data\media\<item_id>\incoming\`, run
`scripts\creative.cmd incoming --item <item_id> --apply` (the dry run prints the asset id each file
will get, and names the two commands below with it), then
`scripts\creative.cmd review --asset <asset_id> --licence <terms>` and
`scripts\creative.cmd select --asset <asset_id>`. A chosen image is copied
to the **front** of the pack on the next **Regenerate images** press, ahead of the
cards, and a pack whose chosen file still has an outstanding rights review says so
in its notes. That is the only remaining image route that involves a website, and
it is manual by decision — the old automated Perchance driver scripted past a human
check and never produced an image here, so it was removed in Phase 4 rather than
left to fail quietly.

A failed image step clears the image list, keeps the caption, and re-running
**Regenerate images** restores status `reviewed` after the automatic review. A
failed caption call removes the half-written pack directory, so the Instagram
page never lists an empty pack.

### 5.4 YouTube agent

The YouTube page builds a weekly or on-demand pack from published briefs. Select
up to four, or leave the selection empty to use the newest briefs from the last
seven days, multi-source items first. One DeepSeek call returns three title
options, a hook, 3–5 chapters with talking points, an outro, a description, tags
and a thumbnail idea.

Each pack is written to `data\social\youtube\<week>\` as `pack.json`, `script.md`
and `script.txt`, plus a `ready\` folder of copy-ready files (see 5.7); the panel
previews it, has **Copy outline** and **Copy description** buttons and links to
download both script files. A status strip shows whether the outline, titles,
chapters and tags are present. The
2048-token context makes this a compact working outline (roughly 700 words),
not a complete narration; expand it by hand. Rejecting a source brief deletes
every YouTube pack that references it. If the model returns an incomplete
outline, the generation fails and removes its directory, so no empty pack is
left behind; generate again.

Social generation uses the same `data\logs\ai\generate.lock` as brief generation,
and the panel runs only one background job at a time. Do not start a social pack
while a scheduled run or `eval.cmd` is active.

### 5.5 Export and viewer

The approval path owns `data\exports\briefs`. For manual or draft exports the
older command still exists (it selects by `review_status`, not `publish_status`):

```bat
scripts\pipeline.cmd export-briefs --review all --since 2026-11-01 --index weekly
```

Each brief carries YAML front matter (including `publish_status` and
`published_at`), linked sources, the generation date and model/prompt versions.
Multi-source briefs carry `source_count` and `multi_source`, a **Multiple
sources** line, a feed category and a "Multiple sources: N articles from ..."
summary. `feed.xml` is RSS 2.0, and `sitemap.xml` is written beside it from the same page list.
`--feed-url` sets the base for feed item links, sitemap locations and each page's
`seo_canonical`; unset, it comes from `LEXBRIEF_FEED_URL`. Every page also carries the `seo_*`
front matter and one JSON-LD block described in §5.11.

Read the exports offline:

```bat
scripts\view_briefs.cmd
scripts\view_briefs.cmd --no-open --port 8765
```

The viewer is a standard-library HTTP server bound to `127.0.0.1`. It renders the
Markdown on the fly, shows the multi-source badge and serves `/feed.xml`. Stop it
with `Ctrl+C`.

### 5.6 Verified end-to-end check (2026-11-08)

The review path was exercised twice: once against an isolated copy of the
database with a temporary admin, and once on the live database through the panel
on `127.0.0.1:5000`.

Isolated check, all passing:

1. Approved brief A from the panel; export, daily index, `index.md`, `feed.xml`
   and the deploy marker were written and the site showed only A.
2. Approving A again was refused and changed nothing.
3. Rejected brief B; the brief row, export, index entry, feed item, tombstone
   handling and any social pack were removed.
4. Forced a deploy failure on brief C; approval rolled back to `pending`,
   removed C's export and left `index.md` and `feed.xml` unchanged.
5. The action log recorded approve, rejection and the failed deploy.

Live check on the real database: approved `brf_2d98b705f17c` (Tamil Nadu, event
`evt_31789047eb46`), which wrote
`data\exports\briefs\2026-11-07-tamil-nadu-discontinues-high-level-committee-on-union-state-rela-brf_2d98b705f17c.md`,
`index-2026-11-07.md`, `index.md` and `feed.xml`, then rejected the previously
published Maharashtra brief, confirming its export, index entry, feed item and
social packs were deleted and its event tombstoned. The database ended with
12 briefs and exactly one published brief.

Live social check: the YouTube pack `2026-W45` was generated from the Tamil Nadu
brief with three titles, a hook, four chapters, an outro, a description and eight
tags. The Instagram pack `brf_2d98b705f17c/20261108T125616Z` holds a 95-word
caption, 11 hashtags, an image prompt and alt text. Perchance returned its
anti-bot challenge (`token_required`) on every session that day, so that pack is
saved as `image_failed` with an explanatory error. That driver is gone: Phase 4
replaced it with cards drawn locally from the brief's own text, so **Regenerate
images** on that pack now needs no website at all — only enough free memory for a
headless Chromium launch. This remains the one step whose *timing* depends on the
machine rather than the code.

Full test suite as it stood that day: 272 cases, all passing. There is no test wrapper in `scripts\` —
the suite is `.venv\Scripts\python.exe -m pytest`, and only ever on an idle machine, because a scheduled pass
owns the model and the RAM (§1, §6.1). Type no `-q`: `pytest.ini` sets `addopts = -q`, so a second one on the
command line becomes `-qq`, which prints the dots and then prints no summary line at all. That is how #130's
run lost its own timing figure and had to be counted off the record instead — 2,841 result characters, 0 `F`,
0 `E`, 0 `s`, exit code 0, and `--collect-only -q` summing 2,841 over 89 files, so count and collection still
agree from two places.

The authoritative run is #105's, and it kept its own line: **2838 passed, 4 skipped in 923.03 s (0:15:23)**,
exit code 0 — **2,842 tests** on the tree, the 2,841 above plus the deck-removal case §5.8 describes. Started
10:57:24, finished 11:12:49 local on a box the idle waiter certified at 3.95 GB free with no `llama-server`
and no `running` pass, 10 minutes clear of the 11:22:49 scheduled pass. The command was
`.venv\Scripts\python.exe -X utf8 -m pytest -o addopts= --tb=short -q` — the documented command with the
second `-q`'s enabler removed: `-o addopts=` clears `pytest.ini`'s `addopts = -q`, so the one typed `-q` is
the whole of the quietness and the summary survives. The four skips are
`tests\test_distribute_carousel.py`'s independent-reader cross-checks (1063, 1077, 1101, 1129 — *no
independent PDF reader installed*), and they are a statement about the shell the run inherited, not about the
deck: with `PATH` reduced to `C:\WINDOWS\system32;C:\WINDOWS` that file reports `89 passed, 4 skipped`, and
with `pdftotext` resolvable it reports `93 passed` in 28.61 s. It replaces **2743 passed in 574.87 s** on
2026-12-12 (21:07:09Z → 21:16:46Z, on a box measured idle at 21:06:44Z and finishing 36 min before the
21:52:52Z pass). The run before that collected 2736 and took ~787 s, so wall time swings between 9 and
15½ minutes without following the test count. The shape of the dots explains the swing and defeats any early
estimate: in the run above the first 196 results took 8 of the 15¼ minutes (the `test_admin_*` files, where
each case builds a sandbox, boots an app and presses a form — ~2.4 s apiece) while the middle of the suite ran
at ~10 tests/s, so **a rate read off the first ten per cent of a run predicts nothing about its end**. Treat
"about a quarter of an hour" as the order of magnitude, and schedule the run by the pass, not by the clock.
The caption, prompt, review, selection and all panel actions work when images are unavailable.
Temporary admin accounts used for the checks were deleted; set the permanent
super-admin with `scripts\admin.cmd setup --id <name>`.

### 5.7 Notifications and ready-to-post folders

**Pending nudge.** When a journalist run finishes with briefs still waiting for
review, the orchestrator writes `data\notifications\pending.txt`. The file lists
the pending count, how many were new this run, the run id, a short list of the
waiting briefs and the review URL (`http://127.0.0.1:<port>/cms`). It is replaced
atomically and **removed when nothing is pending**, so its presence always means
"open the panel and review". The panel refreshes it after every approve/reject,
so the count never lies. Nothing in this file publishes anything.

A Windows desktop toast is optional and off by default. Set
`LEXBRIEF_DESKTOP_NOTIFY=1` in the environment to also show a toast when the file
is written; it is best-effort and never fails a run. The dashboard shows a
prominent banner, and the Review navigation link carries a pending badge whenever
the queue is non-empty.

**Instagram ready-to-post folder.** Choosing an image builds a `ready\` subfolder
inside the pack:

```text
data\social\instagram\<brief_id>\<timestamp>\ready\
  caption.txt    the caption, ready to paste
  hashtags.txt   the hashtags on one line
  post.jpg       the chosen image, renamed for upload
  metadata.txt   brief id, date, review scores, alt text, upload reminder
```

The pack page has **Open folder** (opens `ready\` in Explorer, or the pack folder
if no image is chosen yet), **Rebuild folder** and **Mark as posted**. Marking
writes `posted.json` and an `instagram_posted` audit entry; it is manual tracking
only and never uploads anything. Regenerating images clears the choice, the
`ready\` folder and the posted flag, so a stale pack is never posted by accident.
Each of the page's other four presses writes its own line now — `instagram_choose`
with the pack and the file, `instagram_ready` with the folder it built,
`instagram_delete` with the pack it removed, and `instagram_open` with the folder
Explorer was handed — so the trail answers *which card did you pick and who said
so*, not merely *the pack was touched*. A press the module refuses writes nothing:
three rejected image names leave one `instagram_choose` line behind, and deleting a
pack that is already gone leaves no second deletion. (#69g.)

**YouTube ready-to-record folder.** Every generated pack also gets a `ready\`
subfolder:

```text
data\social\youtube\<week>\ready\
  script.md        the formatted outline
  titles.txt       one title option per line
  description.txt  the video description
  tags.txt         comma-separated tags
  thumbnail.txt    the thumbnail idea
```

The pack page has **Open folder** and **Rebuild folder**. Record from `script.md`
and copy the metadata by hand; nothing is uploaded. The three writes on this page are
audited as `youtube_ready`, `youtube_delete` and `youtube_open`, each naming the week —
`2026-W45` rather than a pack id, because a week is the only name the folder ever had
(#69g).

Both folders are plain files: copy, upload or edit them freely. They are derived
from `pack.json`, so **Rebuild folder** always regenerates a clean copy.

### 5.8 Full-loop smoke test

`scripts\smoke_test.py` runs **two passes**, and prints one `[PASS]`/`[FAIL]` line per check
across both. Exit code 0 means every check in both passes passed; 1 means at least one failed.

```bat
.venv\Scripts\python.exe scripts\smoke_test.py
```

**Pass 1 — an install built from nothing.** It exercises the whole daily loop in a throwaway temp data
root, so it never touches live `data\`. It drives the **real** orchestrator, Flask panel, background jobs, approve
(with the evidence gate in front of it, and a custom deploy marker), Instagram generate →
choose → ready → mark posted, YouTube generate → ready, and reject of a second brief. It then asserts
the
notification file refreshes and clears, the run report exists, locks are clean,
approve/reject/mark-posted are logged, and the test brief's export/social/ready
files and index/feed references are removed after reject, while the surviving
brief remains. Scraping, model responses, the card renders and Explorer launches
are simulated; the deploy command writes a local marker. This checks workflow
plumbing, not model quality or an external deployment.

**Pass 2 — the same code over a copy of this install.** Pass 1 can only prove what its fixtures
describe, and on this machine the fixtures never disagree with reality: a synthetic brief is short
because the fixture is short, a synthetic media row points where the test put it. Pass 2 takes the
install that actually exists and drives the Phase 8 surfaces across it — the panel's screens and
presses, the learner's approve and reverse, the reports' minimum-n gate, the master pause and the
packages it holds, the SEO sweep, the media library's real files, and the restore round-trip. Two
rules make that safe, and both are checked rather than asserted in prose:

* **the live install is measured before and after, and must come out identical.** Every file under
  `data\` is recorded as size, mtime and (below 8 MB) sha256, and the database gets a full md5 and
  sha256, before the first line of work and again after the last. If a byte moved, the run says which
  file — with one exception it names in the transcript, `data\lexbrief.db-shm`: that is sqlite's
  write-ahead-log index, which opening the database rewrites even through a read-only connection, while
  the `.db` itself is proven identical by the md5 and sha256. A `-wal` difference is not exempt, because
  it means a transaction was written or checkpointed mid-pass, which is the very race the guard exists
  for. The copy is taken with sqlite's backup API against a read-only connection, so a snapshot
  cannot land mid-transaction, and the copy's `media_assets.path` values are re-rooted into the
  sandbox — a card the panel serves during the pass is served from the copy, not from the install.
  Every root then points into the sandbox: data, db, raw, reports, logs, exports, social, media,
  backups, admin credentials, with `LEXBRIEF_DEPLOY_MODE=none`.
* **nothing may leave the machine.** `urllib.request.urlopen`, `http.client.HTTPConnection` and
  `HTTPSConnection`, `subprocess.Popen`, both model seams and `os.startfile` are replaced by counters
  that raise and record. A pass that reached a platform, a process, a browser or the model reports
  the seam it touched by name. The card renders and the Instagram images are injected rather than
  raised, because a pack legitimately needs them and the real engine is covered by
  `tests\test_creative_studio.py`. Two commands are allowed through the process seam and the pass
  asserts the allowance is what it looks like: `whoami` and `icacls`, each run with every path argument
  checked to sit inside the sandbox, and each refused command line recorded in the transcript. The
  first version of the pass banned all processes and could not answer the only question that mattered
  when the temp sandbox refused to delete — whether the ACL was wrong or a foreign handle was holding
  the directory. Nothing else may spawn, and the counters prove it: an egress seam touched by name is
  a failure the run cannot talk its way out of.

Pass 2 wants the install **idle**. A scheduled pass owns `data\lexbrief.db` on its own two-hour
cadence; run on top of one and the guards fail on purpose rather than race it, so the transcript is
either trustworthy or loud. Pick a window where `scripts\status.cmd` shows no run in progress and the
model has been released, and let the sandbox copy of the tree do the work: it carries the database
and the folders the rows point at — `media`, `social`, `exports`, `reports`, `logs`, `raw`,
`notifications` — and deliberately not `backups` or `raw_backups`, which are most of the tree and
nothing a brief reads. Removal is checked at the level that matters: **no file of the copy survives**.
The pass closes every sqlite connection and every open file handle it can reach, retries the removal,
and sweeps the leftover directory skeleton from the bottom up, because Windows lets a handle owned by
another process hold an *empty* directory for minutes after that process exits — the files go, the
shell does not, and `icacls` shows a normal owner-full-control ACL, so it is a handle and not a
permission. When that happens the transcript says so in those words rather than claiming a deletion it
could not prove, and the next pass 2 sweeps any stale sandbox at its start and asserts it found no
file of the install left in the temp tree.

Verified 2026-11-11: **39/39 smoke checks** and **272 regression tests** passed.
Verified again 2026-12-12 after the content lifecycle was wired in: **48/48 smoke checks**
and **592 regression tests** passed. Six of the new checks are about the mirror — every
generated brief has an item, an approval leaves `drafting → approval → published` in the
state history without adding a version, and a rejected brief's item survives as `archived`
with its versions and an explanation.
And again the same day after the evidence gate landed: **61/61 smoke checks** and
**746 regression tests**. Thirteen of those checks are the gate on a real database: A's
approval stored its report *before* the brief changed and cost ₹0, it cleared across an empty
ledger, `backfill` lifted the pipeline's own extraction context into claims, a lead rewritten to
name an invented cause title was **refused** (brief still `pending`, no export, report
`blocked / fabrication_risk`, one log entry and not a `failed`), and the same click with an
override reason published, flashed that the report said no, and logged the sentence it was given.
And again the same day after the SEO studio shipped: **73/73 smoke checks** and
**927 regression tests**. The sandbox now also runs with a configured site origin instead of the
viewer default, which is what makes twelve new checks worth having: the approved page carries its
`seo_*` front matter and exactly one readable `NewsArticle` whose `url` is that page's canonical,
the canonical is the *configured* host plus the file's own name, the demand fields say
`not_connected`, the sitemap lists every exported page and nothing from the rejected brief, the
in-process audit reports zero blockers and zero orphan findings, `scripts\seo.cmd build --write`
stores a record per piece behind a backup it names the reason for, no stored row claims demand
data, and `seo ready` refuses to walk a published piece backwards — exit 1, state still `published`,
no `seo_ready` row in its history.
And again 2026-12-13, with the second pass over a copy of this install: **114/114 smoke checks** in
47 s — 73 on the synthetic install, 41 on the live copy, exit code 0 — and **2838 passed, 4 skipped in
923.03 s** for the regression suite, with pytest's own summary line intact (§5.6 says what the four skips
are, and why they are the machine's). `docs\smoke-test-output.txt` is
that run, transcript and all. The copy carries the shapes a fixture cannot invent: 2,889 articles,
39 briefs, 2,607 events, 496 evidence claims, 5 media assets, 147 run rows, a 37,765,120-byte database
across 330 files under `data\`, measured in 0.9 s on a box with 3.95 GB free. It is enough to break on:
the SEO sweep runs over 39 records the sandbox's own build stored on top of the live 36, and the restore
round-trip damages that copy deliberately (39 → 36) and brings it back (→ 39), after which a *fresh*
panel boots over the restored file and answers 200 on `/studio/seo`. Through both, the live tree came
out byte-identical — same md5, `changed=none removed=none` across all 330 files, `tripwire calls=none`.

Three things came out of the harshening: one real leak, and two facts about running the thing at all. Pass 1's
cleanup is now a sweep rather than a spot-check — after the reject it walks both the export and social trees
for any file naming the rejected brief *and* reads every `.md`/`.xml`/`.json`/`.txt` for the same id — and on
its second run that sweep failed on one file: the rejected brief's **LinkedIn deck**, because approve's ship
hook builds `social\linkedin\<brief>\deck` while `_remove_social_files` only knew the flat post files. Fixed
in `lexbrief\publishing.py`, with `tests\test_publishing.py::test_reject_removes_the_linkedin_deck_the_phase_six_builder_wrote`
proving the deck goes and an unrelated brief's deck stays, and the green run reading `0 orphan(s)`. Nothing
live had been orphaned by the gap: `data\social` holds only `instagram` and `youtube`, and no stored brief is
`rejected` — the leak was reachable, not reached. Cleaning up after the pass needed two things
prose had assumed: closing *every* sqlite connection (the long-lived job connection `create_app` holds is
one, and a panel check that runs after it raises `ProgrammingError: Cannot operate on a closed database`),
and sweeping open file handles, because Windows lets a handle owned outside the process hold an empty
directory for minutes. And `whoami` plus a sandbox-scoped `icacls` are the two commands allowed through the
process tripwire, since the first version of the pass could delete its sandbox but not answer *why*.
See [smoke-test-report.txt](smoke-test-report.txt) for scope and limitations,
[smoke-test-output.txt](smoke-test-output.txt) for all checks, and
[dashboard-smoke-preview.png](dashboard-smoke-preview.png) for the sandbox UI.
No live content was approved, posted or rejected during this test. Backup
snapshots and event tombstones are retained by design; this is not a secure
purge. Reject rebuilds local exports but does not itself deploy a remote removal.

### 5.9 The content lifecycle (`scripts\content.cmd`)

Every brief the pipeline writes also exists as a **content item**: one row with a lifecycle
state, an append-only version history, and a state history that says who moved it, when and
why. Later phases attach to an item — SEO records, creative assets, scheduling, analytics —
which is why this exists even while the day-to-day flow is still brief-shaped.

```bat
scripts\content.cmd states
scripts\content.cmd list --state drafting
scripts\content.cmd show itm_xxxxxxxxxxxx
scripts\content.cmd sync --dry-run
scripts\content.cmd sync
scripts\content.cmd backfill --dry-run
scripts\content.cmd gaps
scripts\content.cmd move itm_xxxxxxxxxxxx editing --reason "structural edit"
scripts\content.cmd lock itm_xxxxxxxxxxxx
```

| Command | What it does |
| --- | --- |
| `states` | prints the machine: the mainline, every allowed move, what needs a written reason |
| `list` | items newest-touched first, with version, word count and the per-state totals; `--state`, `--domain`, `--kind`, `--include-archived`, `--json` |
| `show` | one item: current version, flags, and its whole state history with reasons |
| `sync` | brings items up to step with briefs that have none, then re-reads the ones that do |
| `backfill` | the same, expressed as the one-off job for a database that predates the tables |
| `gaps` | reports briefs and items that disagree. Writes nothing, ever |
| `move` | a manual transition. Illegal jumps are refused, and exits from the mainline need `--reason` |
| `lock` / `--unlock` | freezes an item against pipeline and panel writes; unlocking needs a reason |

Nothing here calls a model and nothing edits a brief: `content.py` reads `briefs`, `events`
and `event_sources` and writes only `content_items`, `content_versions` and
`content_states`. `sync` and `backfill` take a timestamped backup into `data\backups` before
they write, and refuse to write at all if that backup fails. Run `--dry-run` first — it
prints the same plan the real pass performs, including the `approval` row a publish records.

Two things the mirror guarantees, because both have been true problems:

* **A publish moves the item.** `approve` sets `publish_status='published'`, and the lifecycle
  will not move a `drafting` item straight to `published`. So the mirror walks the route the
  edges allow and records `drafting → approval → published`, the gate that a publication
  proves. It will not invent more than that one stage: an item in `idea` whose brief reads as
  published is reported, not reconstructed, because `researching` and `verified` assert an
  editorial history nobody witnessed.
* **A content failure cannot lose a brief.** The brief row is the only copy of work that cost
  an eight-minute model call, so a sync that throws is caught, noted, and left out of the
  pipeline's way. `data\logs` still shows the run as `ok`; the discrepancy is visible as an
  unlinked brief in `gaps`, and `sync` repairs it later.

`gaps` is the morning check on this install. It currently reports two briefs deployed while
`review_status` was still `draft` (`brf_2d98b705f17c`, `brf_4a43bfd2cf26`) — a real
inconsistency in the record that only you can settle, so nothing normalises it away.

### 5.10 The evidence ledger and the approval gate (`scripts\evidence.cmd`)

The ledger holds one row per **claim** — a quotation, a figure, a section number, a case name —
attached to a content item, with the stored articles that support it linked underneath. It exists
to answer one question before you approve a brief: *can this piece be held up using only what the
sources on disk actually say?*

Every claim carries one of the six §11 statuses, and a claim may only be as strong as the weakest
check that supports it:

| Status | What it means |
| --- | --- |
| `verified` | the wording, or every hard identifier inside it, is present in a stored source |
| `partially_verified` | the claim holds for part of its scope, or rests on a soft match |
| `conflicting` | two stored sources say different things, and the ledger will not pick |
| `unverified` | nothing links to it yet. This is where every claim starts |
| `outdated` | it was true as of a date the sources no longer support |
| `requires_human_review` | the check ran and asked for you by name |

```bat
scripts\evidence.cmd summary
scripts\evidence.cmd backfill --dry-run
scripts\evidence.cmd backfill
scripts\evidence.cmd verify --all
scripts\evidence.cmd claims --brief brf_xxxxxxxxxxxx --limit 0
scripts\evidence.cmd show clm_xxxxxxxxxxxx
scripts\evidence.cmd status clm_xxxxxxxxxxxx --set verified --reason "checked the certified copy"
scripts\evidence.cmd report --brief brf_xxxxxxxxxxxx --markdown data\report.md
scripts\evidence.cmd identifiers --brief brf_xxxxxxxxxxxx
scripts\evidence.cmd identifiers --file exports\briefs\brf_xxxxxxxxxxxx.md
```

| Command | What it does |
| --- | --- |
| `summary` | ledger totals, the status breakdown, the newest stored reports |
| `backfill` | lifts each brief's `context_json` (facts, numbers, quotes, legal points, uncertainties) into claims and grounds them. Takes a backup first; needs the item mirror, so run `scripts\content.cmd sync` if it says an item is missing |
| `verify` | re-derives statuses from stored sources for `--item`, `--brief` or `--all`. Idempotent, and it never moves a claim you set by hand |
| `claims` | every claim recorded for a piece, weakest first, so the first line is the one to read. `--status verified` narrows it to one status; the panel's shorter list is §5.2.1 |
| `show` | one claim: its links, its identifier findings, its rationale |
| `status` | **your** decision on a claim. Needs `--reason`, stores it as `owner:<reason>` and the checkers leave it alone after that |
| `report` | the verification report: verdict, blockers, warnings, and whether an approval needs an override. `--no-store` reads without recording |
| `identifiers` | extracts and grounds case names, citations, provisions, law names, courts, quotes and URLs without touching the ledger. `--file` checks a draft that was never briefed |

Nothing here calls a model, and `verification_reports.cost_inr` is pinned to `0` by a table
`CHECK` — the whole gate is text and arithmetic over what is already on disk.

**What the gate does at approval.** `approve` (panel button, or `scripts\publish.cmd approve`)
builds and stores the report *before* the brief changes state, so the record shows what was in
front of you at the moment of approval rather than what the ledger says afterwards. Two outcomes
refuse, and they ask you for different work:

* `fabrication_risk` — an identifier the stored sources do not contain. A case name, reporter
  citation or section that appears in the piece and nowhere in its sources.
* `unverified_claims` — a material claim with nothing linking it to a source, or one sitting on
  `conflicting` / `outdated` / `requires_human_review`.

Neither is a dead end; both are answered the same way, and the answer is written down:

```bat
scripts\publish.cmd approve brf_xxxxxxxxxxxx --override-reason "cause title confirmed against the certified copy"
```

The panel puts the same thing in the *Override reason* box on the approve card. The action log then
holds a `verification_overridden` entry with your sentence beside the `report_id` it answers to, and
`verification_blocked` is recorded when you refuse without one — once, by the gate, and not again by
the panel as a `failed` publish: a refusal is the system making the decision you asked it to make,
so the dashboard does not colour it as a defect. A `blocked` report never changes the brief: it stays
`pending`, nothing is exported, no deploy runs.

Two deliberate absences, because a gate that is wrong in these directions stops a working system:

* **An empty ledger does not block.** A brief written before the tables existed has no claims, and
  "nothing has been checked" is a warning, not a refusal — otherwise the ledger would hold the site
  hostage until backfill caught up.
* **A report that cannot be built does not block either.** If the checker itself fails — a sqlite
  error, an out-of-memory on an 8 GB host — it is logged as `verification_failed`, the result says
  *"nothing was checked"*, and the publish proceeds. A defect in new code must not wedge the thing
  it was added to protect. It is the one asymmetry in the gate, and it is visible in the log.

In the panel: each pending card starts as *not verified yet* and says approval will run the
check first. **Run verification** builds and stores the report, flashes what it found, and turns
the badge green (*verification clear*), amber (*verification: override needed*) or red
(*verification blocked*) with the reason beside it, plus a **full report** link to
`/cms/<brief>/report.md` — plain text, computed fresh, stores nothing. The approve form carries an
*Override reason* box that says on its face when it is needed, so the way through a refusal is
visible before the click rather than after it.

Current live ledger: **496 claims · 91 citations · 546 links** over 30 backfilled items and **3
stored reports**. Statuses: 88 `verified`, 272 `partially_verified`, 134 `unverified`, 2
`requires_human_review`. All ₹0.

What that means tomorrow morning, measured on the live database rather than guessed: running
today's gate across all 36 content items gives **3 clear, 27 needing an `unverified_claims`
override, 0 fabrication blocks, 6 with nothing recorded yet**. The two published briefs split —
`brf_4a43bfd2cf26` clears, `brf_2d98b705f17c` does not:

```
- Verdict: **clean** — nothing looks invented here; the refusal below is about claims the ledger
  cannot tie to a stored source
- Ready for approval: no — 3 of 14 material claim(s) are not verified against a stored source
  (3 unverified). Approving needs an explicit override with a reason.
```

Read that as what it is. Nothing in the piece looks *invented* — no case name, section or citation
goes unsupported — but three of its sentences appear in no stored article, because most briefs here
are written from a single source and the extractor also records what that article implies.
[`evidence-report-example.md`](evidence-report-example.md) is that report, in full, from the live
database. The rule is §11's and stays as written; what reduces the friction is more sources per
event (the multi-source path in §7), not a looser gate.

### 5.11 The SEO studio (`scripts\seo.cmd`)

The studio answers the on-page questions this machine can actually answer: is there an H1, does the
title fit the budget, what does this page repeat, which two of my pages compete for the same
phrase, is `sitemap.xml` telling crawlers about files that exist. It is string analysis over the
rows in `content_items` and the files in `data\exports\briefs` — no model call, no network, no
₹0-violating API, and it runs the whole corpus in well under a second, so it is safe to re-run
every time a draft changes.

```bat
scripts\seo.cmd summary
scripts\seo.cmd build
scripts\seo.cmd build --write
scripts\seo.cmd show --brief brf_xxxxxxxxxxxx --export
scripts\seo.cmd show --item itm_xxxxxxxxxxxx --markdown data\seo.md --write
scripts\seo.cmd audit
scripts\seo.cmd sitemap --write
scripts\seo.cmd jsonld --brief brf_xxxxxxxxxxxx
scripts\seo.cmd overlaps
scripts\seo.cmd links --item itm_xxxxxxxxxxxx
scripts\seo.cmd ready --item itm_xxxxxxxxxxxx --reason "title, meta and headings settled"
scripts\seo.cmd demand
```

| Command | What it does |
| --- | --- |
| `summary` | records stored, average score, findings by code, duplicate slugs, the lowest six pieces, and the not-measured statement below |
| `build` | computes a record for every content item. Dry run by default; `--write` stores them. `--only-missing` skips items that already have one |
| `show` | one record: title tag, meta description, focus terms, headings, links, findings, score. `--export` reads the shipped file instead of the database text |
| `audit` | technical checks over the exported files — front matter, H1, heading skips, alt text, internal links, the JSON-LD block, `sitemap.xml` and `feed.xml` against the files on disk, plus orphan and duplicate detection |
| `sitemap` | renders `sitemap.xml` for the published briefs; `--write` puts it in the export directory |
| `jsonld` | the exact `<script type="application/ld+json">` block for one brief (`--out` writes bare JSON) |
| `overlaps` | cannibalisation candidates: pairs of stored pieces sharing focus terms, with the count and a Jaccard coefficient |
| `links` | internal-link suggestions for one piece, from shared source articles first and then shared terms |
| `ready` | walks an item to `seo_ready` through the lifecycle — a real transition, with a reason and a backup |
| `demand` | states, in as many words, that no search-demand number exists on this machine |

**Two of these are presses on `/studio/seo`** (§5.2.1, added in #69c). *build this record* is
`build --write` narrowed to the one piece on screen — `build_for_item` and `store`, behind a verified backup —
and *mark SEO ready* is `ready --item <id> --reason …` with your session name as the actor. Same functions, same
order, same `lifecycle.route` answer, so a click and a console run cannot disagree about a score or a state; the
build press even stamps `updated_at` with the instant it wrote, which is the one thing the panel used to get
wrong. `summary`, `audit`, `sitemap`, `overlaps`, `links`, `demand` and the full sweep stay commands. A page that
scored thirty-six pieces on load, or rewrote `sitemap.xml` on a click nobody meant, has stopped being a read.

**Nothing here invents a metric.** There is no keyword volume, no difficulty score and no ranking
position anywhere in the output, because there is no source for one. The record carries
`keyword_data: not_connected`, `ranking_data: not_connected` and `measured_with:
local-deterministic` — pinned in the schema by column defaults and re-asserted by tests on every
shipped page and stored row. Focus terms are *counts of phrases inside your own text*, which is a
fact about that page and not a claim about search demand. When Search Console is connected
(§7 / Phase 7), those numbers arrive as measured rows in `analytics_snapshots` and nothing before
that point has to be unsaid.

**Budgets are characters, as a proxy.** A 600-pixel title measurement is not available offline, so
`seo_title` and `seo_description` are cut to character and byte budgets (title 60, description 158)
and the record states the truncation rather than hiding it. The score is a review ordering across
findings, not a grade — a 55 means *read this one first*, not *this is bad writing*.

**Two faces, and they can disagree.** `summary`, `show` and `overlaps` read `seo_records` — what the
database knows. `audit` reads the files in `data\exports\briefs` — what a crawler gets. A record can
be newer than its page (you rebuilt after the last export) or older (you edited and re-exported
without rebuilding), and `show --export` is how you look at the second case. The usual order after a
batch of work is `build --write`, re-export, then `audit`.

**What writes, and what it does first.** `build --write`, `show --write` and `ready` all take a
verified backup into `data\backups` and *refuse to write* if that backup fails; a dry run decides
before the backup, so a preview leaves no copy behind. `sitemap --write` needs no snapshot because
it is reproducible from the database on the next run. `ready` is a lifecycle move, not a rename: it
needs `--reason`, and it refuses a piece that has already been published — a story that went out
does not walk backwards to make a command look productive.

**Exit codes**, the same convention as `evidence.cmd` and `content.cmd`: `0` the command did what it
was told; `1` it ran and the answer was no (a blocking audit finding, a lifecycle refusal, a failed
backup); `2` it could not be carried out as typed (a bad flag, an id that matches no row).

**The page you ship already carries it.** `approve` and `export-briefs` build the bundle themselves
— `seo_*` front matter, one JSON-LD `NewsArticle`, and the matching `sitemap.xml` entry written from
the same list the RSS feed is built from, so feed and sitemap cannot disagree. The host for all
three comes from `LEXBRIEF_FEED_URL` (default the local viewer on `127.0.0.1:8765`); set it to your
real domain before a deploy or every canonical URL on the site names the wrong host. Note what the
front matter is *not*: the file on disk is `2026-12-11-<headline-slug>-brf_xxxx.md`, while
`seo_slug` is the stable slug a site generator would use, and `seo_canonical` points at the dated
file because that is the path this export serves.

`audit` is offline and honest about it. It checks only **relative** link targets against files on
disk; an absolute URL is a claim about someone else's server and this build does not go looking at
it. That is why there is no `link_health` command: pretending to have checked a URL the machine
cannot reach is the exact failure the whole module is written against. Likewise it audits the
export directory, not the deployed site — after a deploy, the live page is the host's copy.

Measured on this install today, from the live database: **36 records for 36 content items** (0
without one), average **88.1/100**, **12 blockers / 38 warnings / 8 info** across stored records,
one duplicate-slug group, and 3 cannibalisation candidate pairs. Every one of the 12 blockers belongs
to the same six rows — and those six rows are the same thing as the six lowest scores (all 55, all
slugged `brief`): *failed* brief rows whose model call never produced a headline, so there is no
title to measure against the title budget and no description to measure against its own. They are
not six bad pages; they are the six failures in §7's model-call backlog, visible from a new angle. Over the exported files
the audit is clean: **2 files, 0 blockers, 0 warnings** — both published pages have their front
matter, a readable `NewsArticle` under the configured host, and matching sitemap and feed entries.
The full-loop smoke test (§5.8) now proves that seam end to end: 114 checks across both passes,
including that an approve writes the bundle, that the canonical URL comes from the configured host rather
than a literal, that a reject removes the page from the sitemap without leaving a false alarm, and that
`seo ready` refuses a published piece and records no state change — and, on the copy pass, that the sweep
runs over the 39 records this install actually holds, that `seo audit` exits clean over the copy while
naming the one export the sitemap does not list instead of hiding it, and that a deliberately damaged copy
restores to exactly the row count it had before a panel boots over it.

### 5.12 The creative studio (`scripts\creative.cmd`)

The card templates, the media library and the two image routes, behind one CLI. Nothing in it calls a
language model: every word on a card is read out of rows the pipeline already stored, so drawing
pictures never takes the single inference slot and never competes with a brief for RAM. §5.3 is what a
social pack then does with the files this layer makes.

```bat
scripts\creative.cmd probe
scripts\creative.cmd templates
scripts\creative.cmd plan --item itm_xxxxxxxxxxxx
scripts\creative.cmd make --item itm_xxxxxxxxxxxx --apply
scripts\creative.cmd make --brief brf_xxxxxxxxxxxx --templates square,quote --gallery data\cards.md --apply
scripts\creative.cmd gallery --item itm_xxxxxxxxxxxx --out data\gallery.md
scripts\creative.cmd library
scripts\creative.cmd library --item itm_xxxxxxxxxxxx --markdown data\media.md
scripts\creative.cmd show --asset ast_xxxxxxxxxxxxxxxx
scripts\creative.cmd select --asset ast_xxxxxxxxxxxxxxxx --reason "lead image"
scripts\creative.cmd review --asset ast_xxxxxxxxxxxxxxxx --licence "CC BY 4.0" --attribution "..."
scripts\creative.cmd review --asset ast_xxxxxxxxxxxxxxxx --unmark
scripts\creative.cmd note --asset ast_xxxxxxxxxxxxxxxx --error "wide card ran out of body lines"
scripts\creative.cmd verify
scripts\creative.cmd verify --repair
scripts\creative.cmd incoming --item itm_xxxxxxxxxxxx --apply
scripts\creative.cmd prune --older-than-days 90 --keep-per-item 6 --apply
scripts\creative.cmd flux-probe
scripts\creative.cmd flux --item itm_xxxxxxxxxxxx --prompt "..." --apply --select
```

| Command | What it does |
| --- | --- |
| `probe` | the renderer this machine actually has — engine, browser path, free memory against the launch floor, cost ₹0.00 — and the last observed state of every image route. `--check` re-observes instead of reading the table; `--remote` also asks a free route about itself |
| `templates` | the five layouts, each with its pixel size, the slots it can fill, its type ladder and how many lines it holds |
| `plan` | what would be drawn for one piece, and the reason anything would be skipped. Writes no file and starts no browser |
| `make` | renders those cards into `data\media\<item_id>\` and registers one row each. Dry run unless `--apply`. `--templates` picks, `--scale` sizes, `--timeout-ms` bounds a page, `--no-select` leaves a slot empty, `--gallery` also writes the Markdown contact sheet |
| `gallery` | that contact sheet on its own: one row per card with what the template used, omitted and truncated |
| `library` | the whole media library on one screen — counts by status, role, kind and provider, and how many rights reviews are outstanding |
| `show` | one asset, with dimensions, byte count, mime and hash measured back out of its own file |
| `select` | make one asset *the* one for its (item, role), saying what it replaced. Refuses a row that is not `ready` or whose file has disappeared |
| `review` | the owner's rights decision — licence, where it is written, attribution, the reviewed flag. `--unmark` returns it to the queue |
| `note` | correct one field of a row (`--prompt`, `--error`, `--status`, `--provider-state`, `--model`), which is a fix, not a rewrite |
| `verify` | compare every row with the file it claims: drift, missing files, files no row describes. `--repair` re-measures what moved |
| `incoming` | the files dropped in `data\media\<item_id>\incoming\` that no row describes; `--apply` moves each to its addressed path as `provider="manual"`. Dry run unless `--apply` |
| `prune` | retention: older than `--older-than-days`, or past `--keep-per-item` per piece. Selected rows are protected unless `--include-selected`. Dry run unless `--apply` |
| `flux-probe` | ask the FLUX.1 Schnell Space which API it really exposes, read from its own `/gradio_api/info` rather than assumed |
| `flux` | one image from that Space, filed as a library row, behind the zero-cost policy. Dry run unless `--apply`; needs `HF_TOKEN`, or `--anonymous` inside the Space's own short cap |

**Four of these are presses on `/studio/media`** (§5.2.1, added in #69c): *select* is `select --asset`, *mark
reviewed* and *withdraw review* are `review --asset` and `review --asset --unmark`, and *re-check the rows* is
`verify --repair`. A repair corrects the row it measured and keeps its identity — the hash it used to hold moves
to `detail.previous_sha256`, and `selected`, `created_at` and the rights columns stay where the owner left them —
which is what #69c had to fix before the button could promise it (`card_identity` ids are not derived from the
path, and the repair branch was deriving one). `make --apply` stays a command because drawing a card needs the
renderer and the free-RAM floor, and `prune --apply` stays one because retiring rows is not a side effect of a
page you reload.

**No route is claimed as working unless it has worked.** `probe` prints the state a real check observed,
and says so: on this install today that is `local-graphics → FREE_AND_AVAILABLE`, `hf-flux-schnell →
TEMPORARILY_UNAVAILABLE (HF_TOKEN not set)` and `perchance → MANUAL_BROWSER_REQUIRED`. The last one is a
decision, not a failure — its old driver scripted past a human check on a site that put that check there
on purpose and never produced an image here, so it was deleted in Phase 4 and stays documented as the
manual route in §5.3.

**What writes, and what it does first.** `make --apply`, `incoming --apply`, `prune --apply`,
`flux --apply`, `select`, `review`, `note` and `verify --repair` each take a verified backup into
`data\backups` and refuse to write if that backup fails; a dry run decides before the backup, so a
preview leaves no copy and no row behind. A render asks for free RAM first and files the card as
`deferred` when the machine is busy — the pack is then honest about having no image rather than
half-writing one.

**The picture you made yourself** goes to the front of a pack: drop it in
`data\media\<item_id>\incoming\`, `incoming --apply`, `review --asset ... --licence ...`, `select
--asset ...`, then regenerate. A chosen file whose rights review is still open, whose file has gone, or
whose format is not a picture is named in the pack's notes instead of disappearing.

**Measured on this install today, from the live database:** `probe` → chromium-headless available,
4,126 MB free against the 1,500 MB floor, ₹0.00; `library` → 5 assets, 0.3 MB, 4 selected, one piece — 4
`ready` cards drawn here plus 1 `unavailable` FLUX attempt — with 4 rights reviews outstanding, because
licence and attribution are the owner's call and are never guessed; `verify` → no findings over all 5
rows. 160 tests cover the five creative and social suites.

**Exit codes**, the same convention as `content.cmd`, `evidence.cmd` and `seo.cmd`: `0` the command did
what it was told; `1` it ran and the answer was no (a refusal, a failed backup, a route that is not
available); `2` it could not be carried out as typed (a bad flag, an id that matches no row).

### 5.13 The video engine (`scripts\video.cmd`)

A stored article, cut into scenes, drawn frame by frame, and encoded where the machine has an encoder.
Nothing in it calls a language model or a paid service: the words are read out of the rows the pipeline
already saved, the pictures come from the same headless Chromium §5.12 uses, and every timing is arithmetic
from an assumed speaking rate rather than a measured voice. It has its own CLI, its own two tables
(`video_projects`, `video_scenes`) beside the shared `media_assets`, and its own launcher, and it never writes
to an article, a brief or a pack.

```bat
scripts\video.cmd tools
scripts\video.cmd formats
scripts\video.cmd list
scripts\video.cmd open --item itm_xxxxxxxxxxxx --format explainer-90s --apply
scripts\video.cmd storyboard --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd scenes --project vid_xxxxxxxxxxxxxxxx
scripts\video.cmd script --project vid_xxxxxxxxxxxxxxxx
scripts\video.cmd frames --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd frames --project vid_xxxxxxxxxxxxxxxx --positions 3,7 --apply
scripts\video.cmd preview --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd subtitles --project vid_xxxxxxxxxxxxxxxx --style srt --apply
scripts\video.cmd show --project vid_xxxxxxxxxxxxxxxx
scripts\video.cmd plan --project vid_xxxxxxxxxxxxxxxx
scripts\video.cmd assemble --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd run --project vid_xxxxxxxxxxxxxxxx --stages storyboard,frames,preview --apply
```

Every command takes `--project vid_…`, or the `--item` / `--brief` it can derive the project from, and
every one answers with a readable screen unless `--json` is given.

| Command | What it does |
| --- | --- |
| `tools` | measures the machine now: FFmpeg, Piper, whisper.cpp, and the local renderer, each with the reason it said yes or no, plus the owner step that would change the answer. Cost ₹0.00, and it never downloads anything |
| `formats` | the three shapes — `explainer-90s` 16:9 1280×720, `cards-60s` 1:1 1080×1080, `shorts-45s` 9:16 1080×1920 — with each one's target length, scene budget and which card templates its frames come from |
| `list` | every video project, its state, its render state and the next step; `--item` / `--brief` narrow it |
| `show` | one project: its rows, its scenes, its film if there is one, and the exact encoder command it would run |
| `scenes` | the stored scene rows as a running order — position, start, length, kind, which positions have a picture on disk |
| `script` | the narration script and the chapter markers, in the words the article already has |
| `open` | create or re-read the project row for one (article, shape). The id is derived from those two, so opening again returns the same project instead of starting a second one. Dry run unless `--apply` |
| `storyboard` | cut the stored article into scenes against the shape's budget: hook, context, points, quote, closing, outro, each with narration, on-screen text and its own duration. `--max-scenes` caps it. Dry run unless `--apply` |
| `frames` | draw one frame per scene through the local graphics engine and register each as a `scene` asset in `data\media\<item_id>\`. `--positions` re-draws a subset, `--palette` and `--scale` adjust. Dry run unless `--apply` |
| `preview` | write `data\reports\video\<project>\preview.html` — the frames in order on the storyboard's own timings, with play, step, click-to-jump and a scene list. Needs no encoder |
| `subtitles` | write the `.srt` or `.vtt` cue file from the same timings, into the media library. This stage works on a machine with no FFmpeg, which is why it is separate from `assemble` |
| `plan` | what each stage would do, with the machine's real answer for each — `can`, `cannot`, the reason, and whose step it is |
| `assemble` | the FFmpeg command, and the encode where the tool exists. `--encoder` is honoured only if FFmpeg lists it, `--fps` / `--crf` / `--preset` / `--subtitles` shape it, `--min-free-mb` defers rather than thrashes. One encode at a time behind `logs\video\assemble.lock`. Dry run unless `--apply` |
| `run` | the stages in order — `--stages storyboard,frames,preview,assemble` — keeping the rows the stages that already succeeded wrote. A stage that cannot go on stops the walk and says where |

**No film is claimed unless a file was measured.** On this install FFmpeg, Piper and whisper.cpp are all
absent, so `assemble` exits non-zero, prints the command it could not run, files `render_state =
unavailable` with the reason `ffmpeg is not on PATH on this machine`, and leaves no `.mp4` behind. `tools`
says which step is the owner's: approve and install a static FFmpeg build and put its directory on PATH.
This platform never downloads a binary, and no render is attempted until it finds one. Narration and
transcription are the same story — `narrate=no` and `transcribe=no` in the route line, and the cue file
this engine writes comes from the storyboard's timings, so it needs neither.

**The preview is the deliverable while there is no encoder.** It is one file, with no server, no plugin and
nothing fetched from anywhere: the frames are addressed relatively from the page, and a scene with no
picture is shown as a named hole rather than a black rectangle. The page states on screen that there is no
audio, that the timings are an estimate at the board's words-per-minute, and that it cost ₹0.00.

**What writes, and what it does first.** `open`, `storyboard`, `frames`, `preview`, `subtitles`, `assemble`
and `run` each take a verified backup into `data\backups` before writing under `--apply`, and refuse to
write if that backup fails; a dry run decides before the backup, so a preview of a plan leaves no copy and
no row behind. `tools`, `formats`, `list`, `show`, `scenes`, `script` and `plan` take `--apply` as an error
rather than ignoring it. Re-cutting a storyboard replaces that project's scene rows and nothing else, and a
subset frame run (`--positions 3`) updates scene 3 without clearing what the other scenes resolved to.
Approved articles are read, never rewritten: no command in this CLI touches `content_items`, `briefs` or a
ready-to-post pack, and nothing publishes.

**Three of these commands are presses on `/studio/video` now (§5.2.1), and they are this engine's own code, not a
second implementation of it.** The open press files the project row; the storyboard press cuts the board and
stores the scene rows; the run press queues the stage the project's *Next* column names — `scripts\video.cmd run
--project vid_xxxxxxxxxxxxxxxx --stages frames --apply` is the same call with the same stage list. Each of the two
that write on the click takes its verified backup first, exactly as `--apply` does; the queued one takes it
inside the job, before the engine runs, because a press that only queued work has not changed a row yet. A stage
the tool probe has shut is refused before a job exists — no queue entry, no copy, no frame, no process started —
with the reason and the owner step that `tools` already prints. `subtitles` and `preview` stay console commands,
no press on the page reaches a model or a network, and the panel writes no article, brief or pack any more than
this CLI does.

**Measured on this install today, against a copy of the live database.** The real stored brief
`itm_f79dfdcebf1f` (588 words) cut `explainer-90s` into 10 scenes over 67.8s across six different scene
kinds, including a quote scene from the article's own words; `frames --apply` drew 10/10 PNGs at 1280×720
with `engine=chromium-headless`, filed each as a `scene` asset, and a re-cut produced the same 10 rows and
the same length; `--positions 3` re-drew one scene and left the other nine statuses and asset ids intact;
`preview` wrote a page whose payload resolves all ten frames and which plays, steps and jumps in a real
browser; `subtitles` wrote 19 timed cues ending exactly on 67.8s, as `.srt` and as `.vtt`; `plan`, `show`,
`assemble --apply` and `run --apply` each said no to the encode and named FFmpeg as the reason; the same
article in `shorts-45s` became its own project with 6 scenes over 43.0s in its own folder. Through all of
it the live `data\lexbrief.db` was byte-identical and no row claimed `scheduled` or `published`. 368 tests
cover the five video suites, 1447 the whole platform.

**Exit codes**, the same convention as `content.cmd`, `evidence.cmd`, `seo.cmd` and `creative.cmd`: `0` the
command did what it was told; `1` it ran and the answer was no (a refusal, a failed backup, an encoder that
is not there); `2` it could not be carried out as typed (a bad flag, an id that matches no row).

### 5.14 Distribution, the master pause and the **Channels** page (`scripts\distribute.cmd`)

The last mile: one approved brief, out through five channels, with every attempt and every refusal written
to a ledger this machine owns. Nothing here decides what is true about a brief — it reads the stored piece,
the exports §5.7 already wrote, and the packs §5.3 and §5.4 built, and it adds one table (`publications`),
one control table (`publish_controls`) and the outbound calls a platform's own API accepts. Cost is ₹0.00 on
every row by construction: the schema pins it, and the four providers used here (a static host, YouTube,
Instagram Graph, RSS) bill this build nothing.

```bat
scripts\distribute.cmd status
scripts\distribute.cmd status --brief brf_...
scripts\distribute.cmd check
scripts\distribute.cmd plan --brief brf_...
scripts\distribute.cmd plan --brief brf_... --automatic
scripts\distribute.cmd package --brief brf_...
scripts\distribute.cmd package --brief brf_... --no-deck --check
scripts\distribute.cmd ship --brief brf_...
scripts\distribute.cmd ship --brief brf_... --platform rss --no-deck
scripts\distribute.cmd push instagram --brief brf_... --pack pck_...
scripts\distribute.cmd mark-posted --platform linkedin --brief brf_... --url https://...
scripts\distribute.cmd pause --reason "holiday, nothing goes out"
scripts\distribute.cmd pause --platform youtube --reason "codec trouble"
scripts\distribute.cmd resume --reason "back to normal"
scripts\distribute.cmd auto --platform website --on --i-understand --reason "the deploy is idempotent"
scripts\distribute.cmd auto --platform website --off
scripts\distribute.cmd log --limit 20
scripts\distribute.cmd log --brief brf_... --out-only
scripts\distribute.cmd youtube-authorize --no-browser
```

| Verb | What it does |
| --- | --- |
| `status` | the morning read: the pause, the five channels, the ledger totals, this month's outbound count, and with `--brief` that piece's packages and what a ship would do |
| `check` | what each channel is missing, reading nothing from the database — the verb for a machine that has published nothing yet |
| `plan` | rung by rung, per channel: local step, send step, the row it would write, and why. Writes nothing, opens no socket |
| `package` | build every package this build can make (the RSS file, the website export check, the LinkedIn carousel PDF and slides). Sends nothing, so the pause does not stop it. `--check` measures the folders without building; `--no-deck` skips up to eight renderer launches |
| `push` | reach the named channel(s) for one brief, and only those |
| `ship` | the whole ladder in ship order — website, youtube, instagram, linkedin, rss — each rung asking the same three gates |
| `mark-posted` | record that *you* posted a manual channel yourself. Writes `marked_posted`, verified false, and never bumps an attempt count |
| `pause` / `resume` | stop or release sending, for everything or one `--platform`, with the `--reason` the next refusal will quote back |
| `auto` | let, or stop letting, a schedule act on one channel. `--on` needs `--i-understand` **and** `--reason`; `--off` needs neither |
| `log` | the ledger, newest touched first, filterable by `--brief`, `--platform`, `--state`, `--out-only` |
| `youtube-authorize` | the one-time Google consent that writes the refresh token into `data\admin\` — the only place a secret is ever stored, and it is gitignored |

**Three gates, and a send has to clear all three.** The **master pause** (`publish_controls` row `*`) stops
every outbound call while leaving local work running. A **channel opt-in** (`auto --on`) is what lets the
scheduled run press a channel at all; without it a schedule defers, and the row records why. The **provider
catalogue** is the third and cannot be switched: `instagram` and `linkedin` are declared manual routes, so
even opted in and unpaused a schedule will defer them and wait for a person. `plan --automatic` prints that
reading without touching anything, which is the safest way to see what tonight's run would and would not do.

**A refusal is news, not a crash.** `ship` never stops at the first no: each channel's answer is written to
its own row and the run reports `sent`, `held`, `deferred`, `failed`, `skipped` together. The ledger states,
with the sentence the panel and the CLI both read out of `store.STATE_MEANING`:

| State | What it means |
| --- | --- |
| `planned` | meant to go out; nothing has been sent or built yet |
| `package_ready` | files are on disk for the owner's manual step |
| `held` | the master pause stopped this before it left the machine |
| `uploading` | an attempt is in progress |
| `published` | the platform accepted it; not yet checked by this build |
| `marked_posted` | the owner posted it by hand and said so |
| `deferred` | not now: credentials, quota or a missing dependency |
| `failed` | attempted, and the answer was no |
| `cancelled` | withdrawn on purpose; nothing further will happen |

`verified` on a row means *this build measured the claim* — a file parsed on disk, or a page read back — so a
`marked_posted` row carries a deliberate false. That distinction is the reason the ledger keeps
`published` and `marked_posted` apart, and the panel prints the difference on every row.

**The panel's Channels page** (`http://127.0.0.1:8790/distribute`, linked from the nav as **Channels**) is the
same five verbs with buttons on it, and it decides nothing of its own: the pause, the opt-in and the refusal
wording come from `lexbrief.distribute.controls`, the ledger numbers from `lexbrief.distribute.store`, the
readiness rows from `lexbrief.distribute.credentials` and the run from `lexbrief.distribute.ship` — the same
functions the CLI calls, so a press and a command cannot describe the state two ways. On the page: the
*Master pause* card and its per-channel *Hold this channel* / *Release it*, the *Allow unattended* box (the
panel's copy of `--i-understand`) with its reason field, the *Publication rows* table with **Mark as posted**
and **Open folder** on each row, the plan preview for the selected brief, and **Build packages** / **Ship now**
below it. Both heavy buttons go through the panel's job queue, so they obey the one-job-at-a-time rule and the
page comes back at once; the ship report the job prints is the CLI's own lines. When a send is held the
dashboard shows an amber *Master pause is ON* banner and the nav shows **held**, because an owner who never
opens the page still has to know nothing will go out. `Ship now` while paused is allowed on purpose: it
writes `held` rows, which is the ledger telling you what the pause cost, rather than a dead button.

**Approving a brief runs the ladder by itself.** `approve` files the deploy that already happened on the
website row, builds what can be built locally, and reaches only channels that are configured, opted in and
declared automatic. That hook cannot raise: an approval whose LinkedIn deck would not assemble must not turn
red and lose the fact that the brief is live. `reject` removes the brief's publication rows, so the ledger
never describes a piece that no longer exists. `distribute=False` on `approve_brief` skips the hook entirely,
which is what a rehearsal of the publish path wants.

**Measured on this install today, against a copy of the live database.** The staging copy was given its own
`data\admin` (no real credential, and `LEXBRIEF_DEPLOY_MODE=none`), and 52 checks passed with 0 failures: the
page listed all five channels and defaulted to the newest real brief; the CLI's `ledger: 0 row(s), out 0, held
0, failed 0` line matched the panel's four stat cards exactly; **Hold publishing** put the banner on the
dashboard, the word `held` in the nav and the pause on the Channels page; a **Ship now** press under the pause
finished as a job, printed `master pause ON`, wrote `held` for website and youtube, `deferred` for instagram
and linkedin, and left `out` at 0; **Build packages** reported `ready=website,rss` and `nothing was sent`,
leaving 36 files in the copy; **Mark as posted** on `linkedin` stored `marked_posted`, verified 0, attempts 0,
kept the URL, and the CLI's `log` showed the same row; the four refusals (opt-in with no box, opt-in with no
reason, an unknown channel in the URL, a nonsense filter) each answered in the module's own words and changed
nothing. Through all of it `C:\LexBrief\data\lexbrief.db` was byte-identical, checksum for checksum. 564 tests
cover the twelve Phase 6 suites — 26 of them in `tests\test_admin_distribute.py` — and 2011 the whole platform.

**On the live install right now, `status` says this machine has never published anything**, and that is the
accurate reading rather than a fault: `master pause: off`, `channels: 2/5 configured, 0/5 able to act unattended
(manual: instagram, linkedin)`, `ledger: 0 row(s), out 0, held 0, failed 0, checked 0`, `this month, by this
machine: — nothing has gone out`, `cost: 0.00 INR`. `linkedin` and `rss` are ready (one is a folder, one is a file
the website deploy already uploads); `website` waits on `LEXBRIEF_DEPLOY_MODE` and `LEXBRIEF_PUBLIC_BASE_URL`;
`youtube` waits on its own OAuth client file and `scripts\distribute.cmd youtube-authorize`; `instagram` waits on
a professional account, Meta's Advanced Access approval and — because the API takes a URL — a site that is already
deployed. `status` prints those as the exact `next:` commands rather than a shrug, and every one of them is an
owner decision the ₹0 policy and the approval rule reserve for you.

**Exit codes**, the same convention as the other four CLIs: `0` it did what it was told; `1` it ran and the
answer was no (a held channel, a missing credential, a platform that refused); `2` it could not be carried out
as typed (a bad flag, an unknown platform, a pause with no actor).

### 5.15 Analytics, the learning agent, and what you decided about it (`scripts\analytics.cmd`)

The number layer: what the platforms actually reported, how the sources are doing, what a brief earned,
what the agent thinks the house style has become, and — in a table this machine owns — whether you agreed.
Seven tables, none of which hold an invented figure: `analytics_observations` (one metric, one day, one
thing measured, tagged `api` / `manual` / `imported`), `analytics_snapshots` (a whole-database rollup,
tagged `local-db` for exactly that reason), `source_health` (one crawl's real outcome, stored per source),
`analytics_reports` (a filed report and its Markdown path), `editorial_feedback` (your own notes, which the
learner reads but never writes), and `profile_proposals` plus `editorial_profiles`
(the diff, your verdict, and the band that is live because of it). Cost is ₹0.00 on every row: this module
imports no orchestrator, no gateway and no model lock, so it never queues behind — or in front of — an
inference run, and it writes no `provider_calls` row.

Four rules hold across the whole surface, and each one is a refusal this command line makes rather than a
habit you are asked to remember.

**Nothing writes until you say `--apply`.** Every verb shows its answer first and prints `dry run: nothing
was written`. `--apply` is offered by *every* verb, including the five that only read — `status`, `list`,
`show`, `diffs`, `log` — so the refusal is ours and names the verbs that do change the thing you were
looking at, instead of argparse's `unrecognized arguments`.

**Every `--apply` is preceded by a verified database backup.** The copy is made, reopened read-only,
answered with `PRAGMA quick_check`, and checked for every table the live database has. A copy that fails
any of those stops the verb with `1` and writes nothing. The backup's file name is printed on the same
screen that did the write, and travels in the `--json` payload, so "I could go back" is a fact on the
record rather than an assumption.

**Only a person decides a diff.** `approve`, `reject` and `reverse` take `--actor` through the same rule the
profile module uses: `agent`, `cli`, `system`, `pipeline`, `learning-agent` and the rest of
`AUTOMATION_ACTORS` are refused at `2` — and so is a blank `--actor ""`, which is how a scheduled task with
an unset variable would otherwise file an approval under your name. Proposing is automation's job and needs
no name: the ledger's honest ceiling for anything unattended is `proposed`. Since #69e the same three answers
are buttons on `/studio/analytics` (§5.2.1), and the actor is the signed-in admin's name rather than a flag —
which makes the wall the *same* wall, not a panel copy of it: a session named `learning-agent` was pressed live
against a real filed diff and was refused by `require_human` before the route read the ledger or copied the
database, with the refusal audited under that name and the diff left `proposed`.

**A single post proves nothing.** §19 is a number in the code, `--minimum-n`, default 5. A section that has
fewer pieces than that is withheld from the report and named in its *withheld* list with the count it was
short, and the learner says so in the same words rather than proposing a band from two rewrites.

```bat
scripts\analytics.cmd status
scripts\analytics.cmd health --apply
scripts\analytics.cmd health --source rss --history 5
scripts\analytics.cmd list --platform search --metric clicks --from 2026-12-01
scripts\analytics.cmd list --rollups 10
scripts\analytics.cmd show itm_...
scripts\analytics.cmd snapshot --apply
scripts\analytics.cmd snapshot --day 2026-12-11 --apply
scripts\analytics.cmd import search-console-export.csv --platform search --apply
scripts\analytics.cmd import --paste --platform search --apply
scripts\analytics.cmd import --manual --metric views=1240 --metric minutes_watched=88 ^
    --platform youtube --day 2026-12-11 --note "YouTube Studio, read at 9pm" --apply
scripts\analytics.cmd search-console
scripts\analytics.cmd search-console --authorize --apply
scripts\analytics.cmd search-console --collect --days 28 --apply
scripts\analytics.cmd report daily
scripts\analytics.cmd report weekly --markdown
scripts\analytics.cmd report window --from 2026-12-01 --to 2026-12-12 --section topics
scripts\analytics.cmd report --list 10
scripts\analytics.cmd propose
scripts\analytics.cmd propose --since 2026-11-01 --apply
scripts\analytics.cmd diffs
scripts\analytics.cmd diffs --status approved --batch bat_...
scripts\analytics.cmd approve prp_... --actor Mohit --reason "matches how I actually write" --apply
scripts\analytics.cmd reject prp_... --actor Mohit --reason "the sample was all court briefs" --apply
scripts\analytics.cmd reverse prp_... --actor Mohit --apply
scripts\analytics.cmd approve --all --actor Mohit --apply
scripts\analytics.cmd log --limit 20
scripts\analytics.cmd log --section proposals
```

| Verb | What it does |
| --- | --- |
| `status` | the whole read on one screen: observations by provenance, coverage per platform (rows, of them the platform's own answer), Search Console state, source health by state with the failing and stale sources named, last snapshot, filed reports, the learning sample and what it is short of, the live profile, the last backup |
| `health` | per source: newest check, its state, the streak behind it, and the longest runs with nothing stored. `--apply` files today's check from the real crawl outcomes only; `--history N` prints stored checks |
| `list` | the observation rows, filtered by platform, metric, provenance, piece, term, page and window. `--rollups N` lists stored snapshots instead; `--metrics` prints what may be stored at all |
| `show` | everything known about one `itm_`/`brf_` id: its numbers, its evidence, its report entries — and for a `prp_`/`bat_` id it refuses and points at `diffs`, because a diff is not a measurement |
| `snapshot` | 32 counts over the whole database (pieces, versions, states, claims, SEO records, media, video projects, publications, cost) for one day. `--apply` files it as `local-db` and never sums it with an observation |
| `import` | a Search Console CSV, a `--paste` from stdin, or `--manual` numbers you typed. A file maps row by row and lists every refusal; one bad `--metric` in a hand-typed command cancels the whole command, because half a day's numbers reads like a measurement with a hole in it |
| `search-console` | with no flag it says what is missing. `--authorize --apply` runs the one-time browser consent; `--properties --apply` asks which property strings it can see; `--collect --apply` reads a window into `source=api`. Nothing sends without `--apply`, because a request spends a quota and can refresh a token |
| `report` | `daily`, `weekly` or `window` — best topics, best formats, underperformers, SEO refresh candidates, each with its sample size shown and each withheld under `--minimum-n`. `--markdown` prints the file's text; `--apply` files the row and the Markdown; `--list N` shows what is filed |
| `propose` | the learning agent measures every owner rewrite of an agent version in the window and drafts the profile diffs. `--apply` files them as `proposed`, which is as far as automation goes |
| `diffs` | the ledger: field, current band, remembered band, n, the evidence ids behind it, and the verdict if there is one |
| `approve` / `reject` / `reverse` | your answer to a diff, signed with `--actor`. Approve makes the band live for the *next* brief; reject changes the diff's status only; reverse puts the field back to the number stored in `from_value` — the one the profile held then, not the one the registry defaults to now |
| `log` | the four ledgers and the action lines on one screen: `--section proposals` / `reports` / `rollups` / `health` / `actions` |

**Provenance is the column that matters.** `api` means the platform answered with that number; `manual`
means a person wrote it down and nobody checked it against a dashboard; `imported` means it came out of a
console a person clicked, which is owner-supplied even when the console was showing Google's own figures.
A report may rank on `manual` and `imported` rows, but it says so beside them, and `status` prints the split
so a week of hand-typed numbers cannot quietly read as a measurement. Each metric is only accepted on the
platforms that report it — `views`, `minutes_watched` and `subscribers_gained` are YouTube's, `position` is
Search Console's, `saves` and `reach` are Instagram's and LinkedIn's — and a number typed for a channel that
has no such field is refused rather than rounded into something nearby.

**Approved articles are never rewritten.** `approve` writes `editorial_profiles` through the one function in
the codebase allowed to make a voice live, and nothing else: no `content_items` row, no `content_versions`
row, no export, no republish. What changes is the prompt the next brief is asked to write. `tests\test_analytics_cli.py`
hashes every content row before and after a decision for exactly that reason.

**Measured against a copy of the live database, on the install as it stood when Phase 7 landed.** The copy was
made with the SQLite
online-backup API (36,495,360 bytes, 32 tables, none missing) and every verb ran against it with
`Transport.request`, `socket.connect`, `socket.create_connection` and `urlopen` patched to raise. All 16
screens and writes returned the code this install should give. The real database said what the plan
predicted it would: **36 content items, 36 versions, 2 published, 0 of them an owner rewrite of an agent
draft** — so `propose` read 36 versions, found 0 pairs, filed 0 diffs and printed the sentence instead of a
guess:

> no owner rewrite of an agent version is stored anywhere in the database, so there is nothing measured to
> learn from — the agent proposes nothing rather than guessing at the house style from the briefs it wrote
> itself

and `status` adds `§19: fewer than 5 rewrite(s) is not a sample, so nothing has been proposed from it. This
is the normal state until briefs get edited in the panel.` Writing did work: one snapshot row, 13
`source_health` checks (9 `ok`, 4 `stale` — `inc42`, `indiankanoon`, `sebi`, `yourstory`, each with its own
age and article count named), 2 filed reports with their Markdown, and 3 hand-typed `manual` observations,
each `--apply` behind its own verified backup. `provider_calls` stayed at the 40 rows this install already
had, and the live `data\lexbrief.db` was byte-identical at the end: `07065f4b1e8e569d539fc3df44e3992c`
before and after. 350 tests cover the seven Phase 7 suites — 118 of them in `tests\test_analytics_cli.py`,
and the 22 in `tests\test_content_feedback.py` that guard the memory the learner reads.

Re-measured on the copy #69e pressed (`data\lexbrief.db` still `8bd4e76ea51a4977…`, byte-identical before and
after that run): **36 items, 37 stored versions, every one of them `author='agent'`, 0 diffs, 0 profile rows,
0 memory rows**. The scheduler has added a version since Phase 7 was measured and the owner has not edited one,
so the sentence above is still this install's real state and `propose` still files nothing at the default gate —
which is why the panel card prints the empty ledger as *"No diff has been filed for the house profile"* with the
command that would fill it, rather than a table of buttons for rows that do not exist.

**Exit codes**, the same convention as the other command lines here: `0` it did what it was told, including a dry run
that correctly wrote nothing; `1` it ran and this machine was the obstacle — a diff already decided, a route
not connected, a backup that would not verify; `2` the command was wrong as typed — a metric nobody defined,
`--apply` on a verb that only reads, a machine name on a verb that needs a person, `reverse --all`, which is
a profile reset rather than a decision.

**What is still the owner's step.** Search Console reports `not_connected` because this machine has no
`LEXBRIEF_GSC_CREDENTIALS` file, no stored token and no `LEXBRIEF_GSC_SITE`; `search-console --authorize
--apply` needs a browser and a Google-registered Desktop OAuth client, and until then the offline route —
`scripts\analytics.cmd import <export.csv> --apply`, or `import --manual` — is the one that fills the table.
And the learning agent stays silent until briefs are edited rather than accepted as written: the sample it
needs comes from your rewrites, so editing in the panel is what makes this layer have anything to say. The page
has carried the numbers since #104c, and #69e gave the queue its three answers (§5.2.1): `/studio/analytics`
now shows the observation counts per platform, the Search Console state, source health, the learner's own sample
counts, the filed reports, and the diff list with *approve*, *reject* and — once a diff is decided — *reverse*,
with the console command printed under the card so the two surfaces name the same verb.
The console is still the way in for what needs a typed value or a browser — `import <csv>`/`import --manual`,
`search-console --authorize`, and `propose`, whose card prints the command instead of guessing at a `--since`
window nobody asked for.

### 5.16 The recovery path: drilling a copy, restoring it, and the file no backup held (`scripts\restore.cmd`)

`scripts\publish.cmd backup` has run before every publish, reject and CLI write since §5.1, and on the
day this was written the folder held sixteen real SQLite copies — 540 MB, 35 MB each. What nothing in this
platform had ever done is **read one back**. A backup nobody has restored is a file whose only proven
property is that it exists, and the moment it is needed is the worst moment to learn how to use it. Three
findings came out of looking, and this section is the answer to all three:

* **No restore route existed.** `lexbrief\restore.py` now has one, and `drill` is the part that turns
  copies into recovery: it rebuilds a copy into a throwaway file, runs `PRAGMA quick_check` on it, opens it
  through the app's own `connect()` so the real schema initialisation runs, and reads two panel counts out
  of it. On this install that took 1.6 s and proved the newest copy restores.
* **`data\admin\admin.json` had no second copy anywhere** — on-disk or off. It holds the only instance of
  this machine's authenticator secret, it is printed once at `setup` and never again, and the backup path
  copies *a database*, not a folder. Losing it means losing the panel. `snapshot` now copies it with a
  SHA256 manifest, and refuses to put it in a synced folder unless you say you mean it.
* **The copies were twelve hours behind the live database** (13 h 52 m today). Every backup call is attached
  to an action that might destroy something — approve, reject, a CLI write — and the journalist pass does
  none of those, so a day of events, briefs and claim rows sat in one file with no second copy.
  `lexbrief\backup.py` gained `backup_if_stale` (`STALE_AFTER_HOURS = 20`), and `scripts\run_journalist.py`
  calls it before the pass, so the scheduled run now takes a daily copy by *age* instead of only by event.

```
scripts\restore.cmd status
scripts\restore.cmd list
scripts\restore.cmd show lexbrief-20261211T231959694289Z.db
scripts\restore.cmd drill
scripts\restore.cmd ensure --apply
scripts\restore.cmd snapshot --to E:\lexbrief-keys --apply
scripts\restore.cmd verify --to E:\lexbrief-keys
scripts\restore.cmd restore --from lexbrief-20261211T231959694289Z.db --apply
```

That order is the order to use them on the day something goes wrong: `status` says whether there is
anything to restore and how far back it goes, `show` says which Tuesday you are looking at, `drill` proves
the route without touching the live file, `restore --apply` is the last resort.

**`drill` and `ensure --apply` are buttons too, since #69f** (§5.2.1): *Walk the restore path with a copy* and
*Take a copy if one is due* on the **Can this be restored?** card, on the morning screen and on `/studio`. They
are the module calls with the verbs' own defaults — no `--from`, no `--max-age-hours`, no typed path — and they
cost what the verbs cost, which for these two is nothing: a drill writes only `last_drill.txt`, and an `ensure`
that finds the newest copy fresh writes nothing at all. What is deliberately *not* a button is `restore --from
<copy> --apply` and `snapshot --to <folder> --apply`: one replaces the live database and the other writes the
instance's only authenticator secret somewhere else, and both should be typed by someone who means it.

| Verb | What it does |
| --- | --- |
| `status` | the folder, the rotation count against `keep 14`, the newest file and newest *rotating* copy (a hand-named `phase5-verify.db` is newer and is not what a plain restore picks), the live database, **the gap a restore loses**, any copy still holding a write-ahead log, the last drill and its age, whether `admin.json` exists, and a one-line verdict. `--max-age-hours` overrides the 20 h allowance |
| `list` | every copy newest first with size, age, whether it is in the rotation, and which ones have `-wal`/`-shm` beside them. `--limit N` |
| `show` | read one copy and report `quick_check`, its 26 tables, `user_version`/`schema_version`, the row counts a restorer compares against memory (`events`, `briefs`, `runs`, `content_items`, `content_versions`, `evidence_claims`, `seo_records`, `media_assets`, `publications`, `analytics_observations`), which of those tables the copy **predates**, and how it was read. A name or a path; default newest rotating |
| `drill` | the rehearsal described above, into a temp folder that is then deleted (`--keep-workspace` leaves it). Writes exactly one file: `data\backups\last_drill.txt`, which is what `status` reads to say how long ago the route last worked |
| `ensure` | take a copy now if the newest one is older than the allowance. `--max-age-hours`, `--reason`, `--apply`; the dry run prints the age and the allowance it measured, and free space is only reported when it would actually copy |
| `snapshot` | copy `data\admin\*.json` to a folder outside `data\`, with a `lexbrief-credentials.txt` manifest of SHA256s and owner-only ACLs on every file written. `--to` is required, `--apply` writes, `--cloud-acknowledged` is needed for a OneDrive/Dropbox/iCloud path, `--inside-data` for a target inside the data directory |
| `verify` | read a bundle back, re-hash every file against its manifest, name any file that changed, went missing or appeared, and check each one is still owner-only. `--to` |
| `restore` | the swap, planned first: inspect the source, take a fresh safety copy of the live database, rebuild, verify, replace — and leave the file it replaced on disk as `lexbrief.db.before-restore-<stamp>`. `--from`, `--reason`, `--apply` |

Four rules hold the path together, and each one exists because the obvious implementation breaks something.

**Nothing is overwritten before it is copied.** `restore --apply` calls `backup_database` first and checks
the copy it just made, then renames with the replaced file kept. A restore that went wrong should be
recoverable by hand, without a second tool.

**A copy is only restored after it has been read**, and reading one must not damage it. This is the finding
that took the most work: `file:...?mode=ro` **does not** stop SQLite from creating `-shm` and `-wal` beside
the file it opens, so the first version of `show` left two files in the backup folder on every run — a
backup folder that is quietly no longer "one file per copy". Reads now go one of two ways, and `show` prints
which: `immutable=1` when the copy is self-contained (it cannot create anything, anywhere), or a **staged
copy** of the main file plus its log into a temp folder when the log is non-empty, because that is the read
that is both complete and harmless. The same route is used for the source of a `drill` and of a `restore`, so
neither dirties the copy it is proving.

**The database must be closed, and the module proves it rather than hoping.** Swapping the main file under
an open connection leaves that connection writing into a database that is no longer the one on disk, and an
orphan `-wal` then gets applied to whatever replaced it. A written-to `-wal` is only the *trigger* though —
a process that dies leaves one behind with nobody holding it — so `restore --apply` asks SQLite `BEGIN
IMMEDIATE` and refuses only when the answer is *"database is locked"*, naming the panel or the scheduled
task to stop. A dry run never even probes: the probe is a write-capable open.

**An off-disk copy of a secret is an off-machine copy of a secret.** The obvious target on this laptop is a
OneDrive folder, which would upload the authenticator seed to whoever syncs that account. That is your call,
not a default: a synced path is refused until `--cloud-acknowledged` is in the command, and every warning
says what leaves the machine if it goes ahead. `snapshot` also warns when the target is on the same volume as
`data\` — a folder on C: survives a deleted file, not a dead disk.

**Exit codes**, the platform's convention again: `0` the thing happened, including a dry run that correctly
wrote nothing and a drill that proved the route; `1` this machine got in the way — no copies in the folder,
the database held by the panel, a bundle that no longer hashes, a snapshot target that is inside `data\`; `2`
the command was wrong as typed. `--json` keeps stdout to exactly one object and repeats the refusal sentence
on stderr, so a scheduled task can branch on the number without stripping prose out of a document.

**Measured on this install today, against the real `data` folder.** Nothing here wrote to the live database:
`data\lexbrief.db` was `2d56788e35298b48125da23b9a9fe9f8d1b8e789fa957376db8bb8b1c2ca3e99` (36,970,496 bytes)
before every command and after it. `status` reported 16 copies / 14 in the rotation / 566,759,424 bytes and
`gap a restore loses 48,131 s (13 h 22 m)`. `show` of the newest rotating copy: `quick_check ok`, 26 tables,
`events=2429, briefs=36, runs=120, content_items=36, content_versions=36, evidence_claims=496, seo_records=36,
media_assets=5`, `absent tables publications, analytics_observations` — so a restore of *that* copy would bring
back the articles and lose the publication ledger, which is exactly the thing to know before agreeing it is the
right Tuesday. `drill` (1.6 s): rebuilt 33.9 MiB, `quick_check ok`, and the app read **2392 pending events and
28 pending publications** out of the rebuilt file, with the delta against live printed beside it
(`events=-117, runs=-17`, everything editorial `+0`). `list`, `show` and `drill` run as separate processes
changed **exactly one file** in `data\backups` — `last_drill.txt`, hashed and mtime-diffed across all eighteen
entries. `ensure`, `snapshot --to` and `restore` were each run without `--apply` and wrote nothing. One cleanup
came out of it: the newest copy had a 0-byte `-wal` and a 32 KiB `-shm` left beside it by an earlier script that
opened a backup through the app; both are now deleted, the copy's own hash was re-checked as unchanged afterwards,
and `lexbrief.backup._prune` deletes a copy's sidecars with it so the folder cannot drift again.

**What is still the owner's step.** Three things, and none of them are code:

1. `snapshot --apply` to a folder that is not on this disk. The platform can take the copy and prove it
   hashes (`verify`), but it cannot choose where your secret lives. `scripts\restore.cmd snapshot --to <folder>
   --apply` then `verify --to <folder>`, and then read it from somewhere else.
2. Pressing `restore --apply` against the real `data\lexbrief.db`. The swap itself is no longer unproven:
   it was rehearsed end to end against **a copy of this machine's database**, with the whole CLI pointed at
   that copy through `LEXBRIEF_DATA_ROOT`, `LEXBRIEF_DB_FILE` and `LEXBRIEF_BACKUPS_ROOT` — the same trick
   the tests use, and the one to reach for before you ever press this on the real file.

   ```
   restore  safety copy of live   C:\…\data\backups\lexbrief-20261212T131743566993Z.db
   restore  write and check the staging copy C:\…\data\lexbrief.db.restoring-20261212T131744307982Z
                                 quick_check ok  rows events=2429, briefs=36, runs=120, …
   restore  kept previous         C:\…\data\lexbrief.db.before-restore-20261212T131745110953Z
   restore  result                the database on disk is now the copy. Restart the panel and the
                                  scheduled task will pick it up.
   ```

   36,970,496 bytes became 35,569,664, `events` went 2546 → 2429 exactly as the dry run predicted, no
   sidecar was left anywhere in the tree, and the app opened the result and read 2392 pending events out of
   it. The owner's own database was `2d56788e35…` before that session and after it. What is left is your
   press, because it is the only command here that destroys the current state on purpose.
3. Whether `ensure --apply` should run outside the scheduled pass. It is now automatic inside
   `scripts\run_journalist.py` (wrapped so a copy that will not fit can never fail the day's journalism), so
   the manual verb is for the day you change the allowance.

`tests\test_restore.py` (42) and `tests\test_restore_cli.py` (46) cover the module and the command line: exit
codes verb by verb, whole-tree hashes before and after every write verb, a transport bomb armed across all
eight verbs, and the authenticator seed searched for in both streams of `snapshot` and `verify` in text and in
`--json`. The dashboard surface for this is Phase 8 (§1.1, task #69); today the console is it.

### 5.17 MohithBrief Studio — the newsroom pages (`/studio/newsroom` …) and the Phase 9 commands

The Studio is the second generation of the panel, built beside the legacy pages in Phases 1–9.
Its primary action is **Start Newsroom Run** on `/studio/newsroom`: the run is recorded stage by
stage in `workflow_runs` / `workflow_stages` / `agent_runs`, stops at `awaiting_approval`, and
only proceeds after the owner freezes an approval (`approval.freeze_campaign`). A stage that
fails is stored as failed — the Studio never reports success from model text. The executor
(`newsroom-v1`) is deterministic and offline: no model call, no network, no real platform.

**The pages** (all behind the same admin login, CSRF-checked, in the same Flask app on
`127.0.0.1:8790`):

| Page | Route | What you do there |
| --- | --- | --- |
| Newsroom | `/studio/newsroom` | Start a run, read the stages and the approval gate; shows the local-model probe |
| Brand | `/studio/brand` | Edit the brand profile, pillars and audience seeds (seed data only; no renaming of exports) |
| Research | `/studio/research` | Add/toggle sources, score and decide topics, build a dossier |
| Scripts | `/studio/scripts` | Generate one of 11 formats, edit, diff versions, view claim coverage |
| Publishing | `/studio/publishing` | Accounts and readiness, the master pause, manual packages, dispatch (mock only today) |
| Goals | `/studio/goals` | Goals, measurements (missing stays missing, never zero) |
| Performance | `/studio/performance` | Comparisons behind the minimum-n gate |
| Operations | `/studio/operations` | Agents and scopes, workflows, schedules, audit-chain verification |
| Knowledge | `/studio/knowledge` | FTS5 knowledge notes used by later runs |
| Settings | `/studio/settings` | `studio.env` key editor (non-secret), the DPAPI secret vault, connection checks |

`/studio/performance` and `/studio/operations` print only measured values; where the data
does not exist the page says so.

**Two pages wait on the local model.** `/studio/newsroom` and `/studio/settings` call
`envsettings.connection_checks`, which issues a live `GET <OLLAMA_BASE_URL>/api/tags` with a
2.0 s timeout on every load. Measured on this host on 2026-12-17: `http://localhost:11434`
took **2,048 ms** per load, `http://127.0.0.1:11434` took **31 ms**. `.env.example` now sets
`OLLAMA_BASE_URL=http://127.0.0.1:11434`. Writes to `.env` / the environment override the
value for the next panel start; the other nine Studio pages are 47–146 ms.

**Secrets.** Credentials are never stored in `studio.env` or in SQLite. `/studio/settings`
puts them in the DPAPI vault (`<data_root>/secrets/<ref_id>.json`, owner-only ACL); the
`secret_refs` row holds only name, provider, purpose and a SHA-256 of the ciphertext. Rotation
and revocation are buttons on the same page. `studio.env` (plaintext) is for non-secret
settings only.

**Publishing.** The legacy master pause is the kill switch. No platform sends automatically
until `set_automatic(platform, enabled=True, confirm=True, reason=…)` is called with the
owner's confirmation; disclosures are frozen with the approval and re-checked at dispatch.
No real platform adapter is connected yet — every real platform reports
`publishing_unavailable`; only `MockAdapter` exists.

**Schedules.** `newsroom.schedule` jobs exist and are tested but nothing ticks them in the
background; `scripts\work.cmd tick` is unchanged. Run them explicitly through the
operations routes (or choose a cadence later — the owner's decision).

**Phase 9 commands** (all run against a fresh temporary data root, never the live `data`):

```
scripts\studio_acceptance.cmd --out <dir>   # 13-step §12 acceptance flow (mock adapter)
scripts\restore_drill.cmd --out <dir>       # schema v9 backup → rebuild → read back + row counts
scripts\studio_perf.cmd --out <dir>         # page latency, job time, RAM, model probe
scripts\release_gate.cmd --out <dir>        # full pytest suite, checks, rollback-path check
.venv\Scripts\python.exe scripts\secret_scan.py [--root <dir>]   # credential-shaped scan
```

`secret_scan.py` scans git-tracked files inside a repository (`git ls-files`), and walks a
directory when given a `--root` that is not a repository; new untracked files are skipped by
the in-repo run, so copy them to a folder outside the repository and scan that with `--root`
until the owner commits them. Exit 0 clean, 1 findings, 2 usage error.

**Evidence** from the last recorded runs lives in the Qoder workspace
`…\Agent_j\mohithbrief-studio\docs\phase9\`: `acceptance_evidence.md` (13/13),
`SECURITY_REVIEW.md` (18-point §9 checklist), `restore_drill_evidence.md` (24/24),
`studio_perf_evidence.md` (20/20; page medians and the localhost probe above). Each JSON beside
it is the machine-readable copy of the same run.

**Rollback.** Schema v7–v9 are additive. The pre-upgrade copy stays under `data\backups`
(`backup.py`, 14 kept). To roll back: stop the panel and the scheduled task, restore the
chosen pre-upgrade backup with `scripts\restore.cmd drill` then `restore --apply` against
`data\lexbrief.db` (§5.16), and keep the old code tree. A backup older than schema v7
loses the Studio tables, exactly as a drill reports in its `absent tables` line.

## 6. The scheduled task

Install or replace it from an **Administrator** prompt:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1
```

`-EveryHours 1`, `2`, `3`, `4`, `6`, `8` or `12` selects the cadence (default 2).
`-LogonType S4U|Interactive|Password` picks the principal (`-UsePassword` is the old name for
`-LogonType Password`; the password is prompted for and is never written by the script). Replace an
existing task with `-Force`; remove it with `-Uninstall`; read the installed task without changing
anything with `-Audit`, which needs no elevation.

| Setting | Value |
| --- | --- |
| Trigger | daily at start time, repeated every 2 hours for 1 day |
| Action | `cmd.exe /c scripts\run_journalist.cmd` in the project folder |
| MultipleInstances | `IgnoreNew` |
| StartWhenAvailable | `True` |
| DisallowStartIfOnBatteries | `False` |
| StopIfGoingOnBatteries | `False` |
| ExecutionTimeLimit | unlimited (`PT0S`) |
| Restart on failure | 2 attempts, 15 minutes apart |
| RunLevel | `Highest` |
| Principal | current user, `S4U` by default |

**This machine's live task matches none of the principal rows.** Read from the task's own definition on
2026-12-12, the installed task is `LogonType=InteractiveToken` with **no `RunLevel` element at all** — so
`Limited` — beside a description this script has never contained and a trigger start boundary of
`2026-11-07T13:22:49+05:30`. That is not Windows quietly turning an S4U request into an interactive one.
The evidence says the task was registered on 7 November by whatever path existed that day, and
`install_journalist_task.ps1` in its current form has never run on this machine. The script's own check
printed `$task.Principal.RunLevel` and nothing else, so the gap could not be seen: it reported one field it
agreed with and stayed silent about every field it did not.

Three changes follow from that, and all three are in the script now. It reads the whole definition back
after registering and prints one row per fact — logon type, run level, account, description, action, each setting
in the table above, the trigger repetition — with `match` or `DIFFER`, and exits 3 when any row differs. The
account row sends both sides through a SID and back first, because this build reports the principal as a bare
`mohit` while the script was handed `LATITUDE\mohit`, and a verbatim comparison would report a difference that is
not there. `-Audit` runs that comparison on its own, unelevated, so it works as a morning check.

The script now refuses to register or remove the task while `data\logs\journalist\journalist.lock` names a live
process: either operation ends the running instance, which is precisely the `0xC000013A` residue 6.1 describes,
and `-Audit` on a running machine is exactly where you find that out (`Task state … Running`).
`-AllowWhileRunning` overrides.

And because unregister-then-register is not atomic — S4U needs the *Log on as a batch job* right, a
`Password` logon needs a machine that can reach a domain controller — `-Force` exports the current definition to
`data\task-scheduler-backup\<utc-stamp>.xml` before removing it, keeps the ten newest, and puts that file back
with `schtasks /Create` if the new registration is refused. A failed re-register leaves the old schedule intact
rather than no schedule at all.

`LogonType=InteractiveToken` is still worth understanding before changing rather than just fixing. The chain
needs an interactive session anyway, because Ollama starts from a *user* Startup folder, so `S4U` alone does
not buy the independence it appears to. What it does buy is that a logoff no longer takes a pass down
mid-stage. That is the owner's decision to make, and `-Audit` will keep reporting it until it is made.

Inspect or run it now:

```powershell
Get-ScheduledTask -TaskName "LexBrief Journalist" | Select-Object -ExpandProperty Settings
Get-ScheduledTaskInfo -TaskName "LexBrief Journalist"
Start-ScheduledTask -TaskName "LexBrief Journalist"
```

**What one pass can hold on this laptop.** Read the summary line as one brief, not two: the 17:52:52Z
pass on 2026-12-12 ended `status=partial … briefs=1/2` in 2,570.3 s, and it stopped where it did for
arithmetic rather than for a fault. One event is extraction + brief + (sometimes) a length repair, and
the three calls that pass cost **490.963 + 449.283 + 357.094 = 1,297.34 s of the model** at the ~1 tok/s
this machine sustains. Two briefed events are therefore about 2,600 s of model plus a ~500 s scrape, which
fits a two-hour interval with an hour to spare — **the clock is not the binding constraint, the resident
model is.** `llama-server` stays resident for `OLLAMA_KEEP_ALIVE=5m` after the last call, and the gate
measures free RAM at the moment each call starts, so event two's brief was refused with *"only 176.7 MB
free, below the 256 MB inference headroom"*; `provider_calls` stamps at completion, so that refusal landed
about a second after event one's extraction returned. Nothing was wrong with the refusal as a refusal — it
is the one-call rule protecting a machine with 8,465,231,872 bytes, and §7's rule that a deferral does not
retire an event keeps the event `pending`. What was wrong is that it was the last word: the RAM the gate was short of was RAM that
same pass's previous call was still holding.

**Since #123 the gate gets one bounded chance to undo that.** When a call would be refused *while the model
is resident* — against the 256 MB headroom, not the load floor — `OllamaClient` now posts the same
`keep_alive: 0` request the benchmark's unload makes, waits up to 10 s for `/api/ps` to stop listing the
model, re-reads free RAM once and re-decides. Measured live on this laptop on 2026-12-12 at about 21:00Z
(`.scratch\verify_release_123.py`, `RESULT: 0 failure(s)`): 1,037.9 MB free with `deepseek-r1:latest`
resident, **6,167.9 MB** free after the release — 5,130.0 MB returned — the whole gate taking 6.217 s, with
`waited_seconds: 0.0` because Ollama's answer to the release POST was already an empty `/api/ps`. The reload
that recovery risks is the 37-47 s of §6.1 (41.432 s in that same run), and the trade is arithmetic rather
than taste: a reload costs under a minute, a deferred brief costs the event and the extraction that fed it.
Three rules survive the convenience. A release that recovers nothing defers, and its reason now names **both**
readings and the floor each belongs to. The release is issued under the same `_MODEL_CALL_LOCK` as a real
call, so it cannot drop weights another call is generating with. And the morning pre-flight in the
orchestrator stays a pure read — asking whether a call could run never spends the model. `ai.log` records each
recovery as `model released for RAM: <before> -> <after> MB free, load floor <n> MB, waited <n> s`, so
`findstr "model released" data\logs\ai.log` answers "did a pass pay a reload to keep a brief?"

**That lookup answered for the first time on 2026-12-13**, from the 01:52:53Z pass, and the two lines came out
of a real pass rather than a harness:

```
2026-12-13T02:32:12+00:00 model released for RAM: 202.0 -> 5296.0 MB free, load floor 1500 MB, waited 0.0 s
2026-12-13T02:32:12+00:00 brief ok event=evt_86729b02c284 words=266 extract_calls=1 brief_attempts=1 …
2026-12-13T02:55:02+00:00 model released for RAM: 217.2 -> 5163.3 MB free, load floor 1500 MB, waited 0.0 s
2026-12-13T03:02:58+00:00 brief ok event=evt_151df2864004 words=167 extract_calls=1 brief_attempts=1 …
```

Each release is followed by the `brief ok` line for the event it was blocking -- in the same second for the
first, seven minutes and 56 seconds for the second, which is the generation itself rather than the gate. The
release returned 5,094 MB and 4,946 MB on a box that had 202 and 217 MB free, `waited 0.0 s` both times, so
the arithmetic of the paragraph above held in production exactly as it did in the harness. And
`evt_86729b02c284` is the event that had been `skipped low RAM` twice the previous evening — 18:35:43Z and
20:26:03Z — so this is the difference between a stored brief and a third deferral on an event the queue had
already tried. What the recovery bought is still visible in the same lines: both briefs came in under the
280-550 word band and #115's guard kept the nearer draft.

### 6.1 The boot path, and what it costs to start (`scripts\startup.cmd`)

Six links stand between a cold power button and a brief on the panel. Any one of them being down
looks identical from the panel: nothing happened.

| # | Link | What it needs | See it with |
| --- | --- | --- | --- |
| 1 | Windows logon | you signing in — nothing below runs before it | this install adds no service and no boot task |
| 2 | Ollama starts | `%APPDATA%\…**\Startup\Ollama.lnk` | `tasklist /fi "imagename eq ollama.exe"` |
| 3 | `127.0.0.1:11434` answers | step 2; the port belongs to the tray app, not a service | `scripts\providers.cmd --dry-run --provider ollama` |
| 4 | the model is resident | free RAM at the moment of the first call; nothing keeps it warm | `tasklist /fi "imagename eq llama-server.exe"` — Ollama 0.40.18 names it `llama-server.exe`, older tray builds `ollama_llama_server.exe`; `startup.cmd` matches either |
| 5 | the task fires | a registered task, running in **your** logon session | `scripts\install_journalist_task.ps1 -Audit`, or `schtasks /query /tn "LexBrief Journalist" /fo list /v` |
| 6 | the runner takes its locks | `.venv\Scripts\python.exe` in the working directory | `scripts\startup.cmd check --only locks,interpreter` |

```bat
scripts\startup.cmd path              the chain in order, each link's state right now
scripts\startup.cmd check             can the next pass run?  writes nothing, calls nothing
scripts\startup.cmd check --only task,locks --json
scripts\startup.cmd bench --no-panel  boot-path cold starts and RAM cost, against a copy of the database
scripts\bench_deepseek.cmd --check    is Ollama reachable with the model installed?  two GETs, no generation
```

`check` is read-only by construction — every database open in it is `file:…?mode=ro`, so it is safe
to run while a pass is in flight, which is exactly when it is useful. It does not test integrity
against the live file, because a `PRAGMA quick_check` needs a read-write open and closing one on a
WAL database can checkpoint it; that is 5.16's job on a snapshot. Exit codes are the platform's
usual ones: `0` nothing to look at, `1` at least one `warn` or `fail`, `2` a usage error. `info` rows
never raise the verdict.

`bench` measures the boot path and nothing else: four command cold starts, the `importtime` breakdown,
what each import costs inside one process, the copy's connect and `quick_check`, and — unless
`--no-panel` — a panel boot. It takes its database copy through the SQLite backup API, which is why a
bare file copy is not enough: one would capture the last checkpoint instead of the database, the trap
in §7's "two copies disagree" row. Its only writes go to `.scratch\startup-bench`, and **it prints
rather than saving** — `--json` dumps the whole report to stdout. It makes no model call, so it is not
a second caller on the one model this box allows.

Two things about it are worth knowing before the first run, both learned the hard way at
`2026-12-12T17:08:29+00:00`:

* With the panel enabled, `panel_boot` points `LEXBRIEF_ADMIN_ROOT` at the sandbox — and the sandbox had
  no `admin.json`, so `serve()` exited inside its thread while the probe waited out its full 30-second
  deadline on a port that never answered: `"panel": {"boot_seconds": null, "error": "URLError: <urlopen
  error timed out>"}`. That was 30 s of the 43 s the run took, and the row measured nothing. `bench` now
  provisions its own random-password admin under `.scratch` (gitignored; the live `admin.json` is never
  read or copied — `auth._admin_root` follows the overridden `settings.admin_root`), and the same run
  takes 13.8 s with a real `boot_seconds`. Its first working run exposed a second bug on the way: Flask
  writes its startup banner to **stdout**, so `bench --json > file` produced a file beginning
  `* Serving Flask app 'lexbrief.admin.panel'` that would not parse; the banner is now redirected to
  stderr for the duration of the probe. The port is 8794, hardcoded — the live panel listens on
  `admin_port`, 8790 by default — so a bench can never be measuring the panel you are looking at.
* Nothing here writes `docs\benchmarks`. That file — `bench_<host>_<stamp>.json` — is written by
  `scripts\bench_deepseek.cmd` (`lexbrief\bench.py`), and *that* is the tool which must never run
  beside a scheduled pass: it posts straight to `/api/generate`, bypassing the gateway and its lock,
  and unless `--keep-loaded` is passed it calls `unload_model()` (`keep_alive: 0`) before the run and
  again after every case. It would evict a model the pass is generating with, and it would be the
  second caller. Its `--check` form is the harmless half — two GETs, no generation, verified above —
  and its case runs refuse to start below `--min-free-ram-mb` (default 1,500) unless `--force`.

**The boot path, measured on this laptop.** `scripts\startup.cmd bench --json > docs\benchmarks\boot_<host>_<stamp>.json`
— it prints, so redirecting it is how the artifact gets kept; the two runs of 2026-12-12 are in
[docs/benchmarks/](benchmarks/). Model unloaded, no pass running, on a host `platform_info` reports as
**`Latitude`** (not `LATITUDE` — that is the string every artifact name is built from): 8,073.1 MB total,
4,743.8 MB free before / 4,736.2 after, 4 CPUs, 162 GB disk free.

*What machine that is, settled from WMI rather than from a document.* `Win32_ComputerSystem.Model` answers
**Latitude 5280**, `Win32_Processor` an **Intel i5-7300U @ 2.60 GHz, 2 cores / 4 logical processors**,
`TotalPhysicalMemory` 8,465,231,872 bytes, `Win32_BIOS` 1.39.0. The README's "production target: Latitude 5520"
was the platform brief's assumption; [HARDWARE_AUDIT.md §1](HARDWARE_AUDIT.md) caught it on 2026-12-11 and said
"every timing figure measured on this box is the only one worth trusting" — and that audit was read from this
machine. So **MODEL_BENCHMARK_PLAN §1's November baseline was taken on this laptop**, not on another one, and the
line repeated across these docs for a month — that its 1.77 tok/s "came from a Latitude 5280 and has never been
reproduced here" — was describing a second machine that does not exist. Corrected in §6.1, in that file, in
`IMPLEMENTATION_PLAN.md` and in the README.

| What | Run 1 (17:08Z) | Run 2 (17:20Z) | Free RAM it took |
| --- | --- | --- | --- |
| `python -c pass` | 0.106 s | 0.106 s | 1–4 MB |
| `import lexbrief` (fresh process) | 0.104 s | 0.106 s | 0–2.5 MB |
| `import lexbrief.orchestrator` | **1.263 s** | **1.372 s** | 33–37 MB |
| `lexbrief --show-config` | 0.204 s | 0.207 s | 2–8 MB |
| SQLite backup-API copy of the live DB | 0.399 s | 0.358 s | 35.5 MB written |
| connect + first query on the copy ×3 | 0.009 s | 0.007 s | — |
| `PRAGMA quick_check` on 35.52 MB | 0.065 s → `ok` | 0.072 s → `ok` | — |
| panel boot to first byte on `/login` | null (no admin) | **0.548 s** | — |
| panel request latency, 10 GETs | — | 6.2 ms median / 13.9 ms slowest | — |
| whole `bench` run | 43.4 s | 13.8 s | — |

`-X importtime` says where the 1.26 s goes: `lexbrief.orchestrator` is 1,441 ms cumulative, of which
`lexbrief.ai.client` is 846 ms and **`requests` alone is 839 ms** — 58% of the orchestrator's import is
one third-party library, and `bs4` adds 207 ms. `import lexbrief` itself is 2 ms in-process, so the
whole cost of a runner start is `requests` plus the package graph behind `ai.client`. On a box where a
pass costs 700 s of model time, 1.3 s is noise; it is recorded because #103 asked what the boot path
costs, and the answer is: under two seconds, and none of it is the database.

**Why the model costs more than the machine.** `OLLAMA_KEEP_ALIVE` is `5m` and passes are 20/40 minutes
apart, so every pass call loads the model from cold. Watching the release directly after the 16:34:56Z
pass died (`console-close` at 17:00:45Z):

| UTC | Free RAM | `/api/ps` |
| --- | --- | --- |
| 17:02:00 | 353.9 MB (95% used) | `deepseek-r1:latest`, size 5.64 GB, `size_vram: 0`, ctx 2048, `expires_at 17:05:47Z` |
| 17:05:45 | 800.6 MB | same row, still resident (`llama-server.exe` working set 4,557,548 K) |
| 17:06:30 | **4,851.0 MB (39% used)** | `[]` — released on schedule |

So the resident model costs about **4.5 GB of the 8.07 GB**, and the box never has more than ~4.85 GB
free at rest. The model reports 5.64 GB. It does not fit. Every token after that is written into a KV
cache that competes with whatever else is running, which is the mechanism behind the ~1 tok/s the ledger
measures, and behind `skipped_low_ram`. It also says the 1,500 MB floor is the wrong gate: 1,500 MB free
is nowhere near enough to *load* a 5.6 GB model, so a call that passes the gate can still be the one
that thrashes.

What the same ledger says about throughput — `provider_calls` 45, 46, 47 (and note that
`record_call` inserts the row when the outcome exists, so `requested_at` is a **completion** stamp;
subtract `duration_seconds` for the start):

| Call | Stage | In → out | Seconds | tok/s |
| --- | --- | --- | --- | --- |
| 45 | extraction | 998 → 752 | 682.87 | 1.10 |
| 46 | brief | 1,111 → 470 | 493.41 | 0.95 |
| 47 | extraction | 998 → 721 | 707.229 | 1.02 |

Call 46 began the second 45 ended (the one-call rule, visible as a 0–1 s gap), so it ran with the model
resident — and it is the *slowest* per token of the three. A cold/warm split cannot be read out of
three calls that differ in prompt size and in how much RAM was left when they ran, which is the honest
reason the ledger figures are quoted as ~1 tok/s rather than as a rate for either state.

**The model benchmark, finally run on this laptop.** `scripts\bench_deepseek.cmd --contexts 2048,4096`
at 17:10Z, between the dead 16:34:56Z pass and the scheduled 17:52:52Z one, deliberately two cases rather
than the planned three so it would finish with the pass still half an hour away. It wrote
[`docs/benchmarks/bench_Latitude_20261212T171811Z.json`](benchmarks/bench_Latitude_20261212T171811Z.json),
and its numbers come from Ollama's own `load_duration` / `prompt_eval_duration` / `eval_duration`, not
from wall-clock guesses. The cut case ran next, at 17:22Z, as a single-`num_ctx` pass into
[`bench_Latitude_20261212T172638Z.json`](benchmarks/bench_Latitude_20261212T172638Z.json) — done at 17:26:38Z,
26 minutes before the next call was allowed to start, with the model unloaded afterwards and 4,977 MB free:

| `num_ctx` | Load | Prefill (365 tok) | Generation (256 tok) | tok/s | Wall | Free RAM at the worst sample |
| --- | --- | --- | --- | --- | --- | --- |
| 2048 | 47.471 s | 44.261 s | 154.225 s | **1.66** | 248.78 s | **0.5 MB** (99% used, 954 samples) |
| 4096 | 42.911 s | 42.970 s | 136.674 s | **1.873** | 225.042 s | **0.2 MB** (100% used, 868 samples) |
| 8192 | 37.544 s | 41.666 s | 140.244 s | **1.825** | 222.764 s | **0.4 MB** (99% used, 854 samples) |

Three things fall out of this, and only one of them is good news.

*The November load time does transfer.* 43.6 s became 47.5, 42.9 and 37.5 s here. That half of the inherited
figures was never the problem.

*Generation is not the bottleneck; prompt handling is.* Prefill of 365 tokens cost 44 s — **8.3 tok/s**,
five times slower per token than generation. A production brief prompt of 1,111 tokens is roughly 135 s
of prefill before the first token of prose, and #103's leverage is therefore in shortening the context
the platform sends, not in chasing a faster sampler.

*The box has no margin at all.* All three cases drove available RAM to **half a megabyte**, which is why
every report's own recommendation is `safe: false` — *"no context kept free RAM above the floor; do not
schedule AI until memory is freed or the target is upgraded"* — where "the floor" is the 1,500 MB that
`LEXBRIEF_MIN_FREE_RAM_MB` defaults to. That floor gates the *start* of a call; it does not predict the
trough, because the model wants ~4.5–5.6 GB and the machine never has more than ~4.85 GB free at rest.

The third case buys something for nothing, and it is worth knowing before anyone spends effort on it: a
4,096-token context was assumed to be safer than an 8,192 one, but at a 365-token prompt the KV cache is
allocated rather than filled, so 8192 loaded *faster* (37.5 s) and generated at 1.825 tok/s with the same
zero RAM margin. `num_ctx` is not this machine's throughput lever, and turning it down will not rescue the
floor — prompt length is, and only for prefill.

So the two rates are now both on the record, measured on the same hardware twenty minutes apart, and they
disagree: 1.66–1.87 tok/s under the benchmark's 365-token prompt, 0.95–1.10 tok/s per token in the
ledger's 998–1,111-token calls. The benchmark's `tokens_per_second` column is Ollama's *generation*
duration only; the ledger's is the whole call, load and prefill included. Subtracting a 47 s load and
~8.3 tok/s of prefill from the ledger rows leaves roughly 1.3–1.5 tok/s of generation — the same machine,
the same model, the same order of magnitude. **Quote 1 tok/s per whole production call, and about
1.5 tok/s for generation once the prompt is in.** That reconciliation is an estimate built by applying
benchmark-derived constants to ledger rows that cannot separate the phases, and it should be replaced the
moment a call is measured with Ollama's own timing fields.

**A session event, and what it now leaves behind.** Because the task is `InteractiveToken`, a console
close, a logoff or a shutdown ends a pass from outside the process, and that is not an exception:
Windows notifies the process, waits a few seconds, and terminates it. No `finally`, no `atexit`.
Four passes on 2026-12-12 ended that way (`Last Result: -1073741510` = `0xC000013A` =
`STATUS_CONTROL_C_EXIT`). The two that died before the guard landed — 13:52:53Z and 14:34:56Z — left
`generate.lock` held by a process that no longer existed, with their `runs` rows stuck at `running` and
no line anywhere saying why.

`lexbrief\console_guard.py` installs one Win32 console control handler in the runner, so the residue
is now clean and the cause is on the record:

* **Ctrl+C / Ctrl+Break are left alone.** Python raises `KeyboardInterrupt`, your own `finally`
  blocks run, and the pass finishes the way a manual stop should. Overriding those would take away
  your ability to stop a run you started yourself.
* **console-close / logoff / shutdown are cleaned.** The handler releases the locks this process
  took, marks its *own* `runs` row `abandoned` with `abandoned_by: "console-guard"` and the event
  name in `runs.error`, writes one line to `data\logs\journalist.log`, and asks to exit `130`.
* It opens its own short-timeout connection and issues one `UPDATE` — no migrations, no gateway, no
  network, no model. If the database is busy it gives up rather than blocking the teardown, and
  `maintenance.reconcile_runs` finishes the row later. A pass never fails because a guard did not
  install; `journalist.log` says `console guard inert (…)` instead.

| Exit | Where you see it | Meaning |
| --- | --- | --- |
| `0` | `Last Result` | the pass ran and returned 0 |
| `1` | `Last Result` | attention: something in the run needs a look |
| `-1073741510` (`0xC000013A`) | `Last Result` | ended by a session event — **guarded or not, this is still what you see.** Same number for a keystroke, a logoff and a power button, and it carries no cause: which is why the guard exists, and why the *log line* rather than the code is the signal |
| `267009` (`0x00041301`) | `Last Result` | the task is still running |

`130` is the code `console_guard.py` requests (`EXIT_INTERRUPTED`), and it is worth knowing that neither
of the two production console-closes reported it: `Last Result` came back `0xC000013A` both times while
the log line, the released locks and the abandoned row prove the cleanup ran. Whether Windows overrode
the exit status as it tore the console down or the scheduler preferred the termination status is not
visible from this side of the boundary; what is visible is that **the exit code cannot tell you whether a
death was clean.** Read `journalist.log` for that, which is what `check --only task` does.

`check --only task` answers the question those codes cannot on their own: it prints the newest
`console guard installed` line from `journalist.log` (row `last guarded pass`), and when the last task
result is `0xC000013A` it pairs that result with the newest `recorded by the console guard` line
(row `guard record for that event`). `ok` means the termination is on the record with its locks
released; `warn` means it is not — the pass predates the handler, or the process died before the
handler wrote — and the row says what happens instead. Both branches are in
`tests/test_startup.py` (`paired` / `missing`), and the live half appeared on 2026-12-12 while the last
result still carried the death: `INFO last guarded pass … console guard installed (console window
0x1C70488)` for the 15:52:53Z pass. With a pass running, the same command shows why the code alone is not
the answer — `last result 267009 0x00041301` prints no pairing row at all, because nothing has died.

**The guard then fired for real, on that same pass.** At 21:55:36 local (16:25:36Z) — thirty minutes
into the first scheduled pass that had reached the model in two days, with `llama-server.exe` resident
and extraction complete — the console that hosted it was closed. This is the record it left behind:

```text
journalist.log  2026-12-12T16:25:37+00:00 journalist pass terminated by console-close at
                2026-12-12T16:25:36Z; locks released: journalist.lock, generate.lock;
                run row: finished as abandoned
runs            status=abandoned  finished_at=2026-12-12T16:25:36Z
                stats_json={"abandoned_by":"console-guard","event":"console-close",
                            "locks_released":["journalist.lock","generate.lock"]}
                error=terminated by console-close at 2026-12-12T16:25:36Z, recorded by the console guard
schtasks        Last Result: -1073741510        (the same 0xC000013A as the two 2026-12-12 deaths
                                                 that #102 could only infer after the fact)
data\logs\**    no .lock files        no orphaned python.exe
```

The `finished_at` above ends in `Z` and the `started_at` beside it in `+00:00`, which is itself a bug this
pass caught: the guard built its stamp with `time.strftime(…, gmtime)` while every other writer on this
platform goes through `repo.utc_now()`. Same instant, different text, and `Z` (0x5A) sorts after `+` (0x2B) — so
a string comparison reads the older row as the newer one. Fixed the same day, and `tests/test_console_guard.py`
now asserts the guard's stamp has `repo.utc_now()`'s exact shape and equals the `finished_at` it writes. This
row stays `Z`, because it is history and not a bug to scrub; a row written from here on reads
`2026-12-12T16:25:36+00:00`.

**The next pass died the same way, 35 minutes later, and that row is the proof the fix works.** The
16:34:56Z pass finished its extraction call at 16:53:58 (`agent_runs` 47: 998 in / 721 out in 707.229 s,
1.02 tok/s, ₹0) and was mid-brief when its console closed:

```text
journalist.log  2026-12-12T17:00:46+00:00 journalist pass terminated by console-close at
                2026-12-12T17:00:45+00:00; locks released: journalist.lock, generate.lock;
                run row: finished as abandoned
runs            status=abandoned  started_at=2026-12-12T16:34:56+00:00
                finished_at=2026-12-12T17:00:45+00:00        ← +00:00 now, like every other stamp
                error=terminated by console-close at 2026-12-12T17:00:45+00:00, recorded by the console guard
schtasks        Last Result: 0xC000013A       Last Run Time: 12/12/2026 22:04:34 local
```

Two things that are easy to misread here. `provider_calls` has no row for the brief that was in flight:
`registry.record_call` inserts when the outcome exists, so a call killed mid-generation leaves nothing —
its absence, beside a `terminated by console-close` line, *is* the record. And `evt_d4a6609417f0` is
still `pending` with zero brief rows although its extraction is `ok`: the next pass reclaims it through
the ordinary path, which is the residue the machinery was built for. Nothing about this death calls for a
hand-started pass.

A killed call also means `requested_at` is not what its name suggests — it is the **completion** stamp
(`stamp = at or utc_now()` at insert time), so `requested_at − duration_seconds` is when the model was
handed the prompt. That is how the 0–1 s gap between calls 45 and 46 was read as the one-call rule rather
than as a coincidence.

`Last Result` still carries no cause — that is Windows' doing and does not change. What changed is
everything underneath it: the same event that earlier left `generate.lock` held by a dead PID and two
`running` rows for maintenance to guess at left nothing to guess about.

One boundary worth knowing before you go looking. The guard writes the `runs` row and the log line; it
does **not** rewrite `data\reports\journalist\<run_id>.json`. That file is written when each stage
finishes, so an abandoned pass keeps the last stage state it had — the 21:22 pass's report still reads
`status: running`, `briefs: pending` for a run that finished at 21:55:36. Rewriting a multi-kilobyte
report from inside a console control handler is exactly the work this module refuses to do in its last
seconds. `runs` and `journalist.log` are the record; the report is a stage log.

The right response to a `0xC000013A` has not changed: **do not start a second pass by hand to make up
for the lost one.** The lock is what keeps the one-model-call rule true; let the schedule run.

### 6.2 The work selector (`scripts\work.cmd`, hourly)

The desktop migration's 61 tasks live in `docs\DESKTOP_MIGRATION_BACKLOG.md`, one checkbox per
task with `size`, `depends:` and `done when:` bullets. The **LexBrief Work Selector** task runs
`scripts\work_tick.cmd` every hour; that runs `scripts\work.cmd tick`, which claims the next
selectable task into LexBrief's own queue — kind `migration.claim`, job id `mig_<TASK>`,
priority 40 — so two sessions cannot pick up the same task. A tick is deliberately small: it
never loads a model, opens no socket and edits no code. It writes at most one jobs row, one
`claimed:` line in the backlog, one line in `docs\DESKTOP_MIGRATION_LOG.md` (append-only) and
the reminder block in `TODO.md`.

Install or replace it without elevation — it registers for the current interactive user:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_work_selector_task.ps1
```

`-Status` reads it back and exits 0, `-Force` replaces it, `-Uninstall` removes it.
`-Background` uses the S4U/Highest principal so a tick can fire while logged off; Task
Scheduler requires an elevated prompt for that principal, which is why interactive is the
default.

| Setting | Value (read back 2026-12-13 16:01 IST) |
| --- | --- |
| Task | LexBrief Work Selector |
| Trigger | daily at start time, repeated every hour for 1 day |
| Action | `cmd.exe /c ""<project>\scripts\work_tick.cmd""` in the project folder |
| MultipleInstances | `IgnoreNew` |
| StartWhenAvailable | `True` |
| ExecutionTimeLimit | 10 minutes |
| Principal | current user, interactive (no elevation) |
| First manual run | result 0 |

The verbs:

| Command | What it does |
| --- | --- |
| `scripts\work.cmd status` | The open claim or the next task, then per-phase done counts |
| `scripts\work.cmd list [--all] [--phase NN]` | The backlog as parsed, with each task's state |
| `scripts\work.cmd next --json` | The next selectable task and its `depends:`, machine-readable |
| `scripts\work.cmd tick [--dry-run]` | One selection — exactly what the hourly task runs |
| `scripts\work.cmd claim P01-03` | Claim a named task under the same guards as `tick` |
| `scripts\work.cmd done P01-03 --note "…"` | Close a task; the note is evidence and needs 12+ characters |
| `scripts\work.cmd release P01-03 --why "…"` | Put a claimed task back |
| `scripts\work.cmd sync` | Rewrite only the TODO reminder block |

What to expect:

- `BUSY P01-03 claimed …` from a tick is normal — one claim at a time is the point. Finish it
  with `done`, or give it back with `release`. The tick restores a missing `mig_<TASK>` row
  for the open claim, and cancels a queued claim row whose backlog task was un-claimed by hand
  (naming it in the output).
- `claim` and `tick` refuse a task whose `depends:` are not all `[x]`, and refuse while any
  other claim is open. `release` refuses a task that is not claimed.
- `done` closes the task you name, writes the `finished:` line, appends to the log, updates
  the TODO block and closes `mig_<TASK>` as `ok`. It does not insist on a claim, so the owner
  can record work done by hand; the selector itself only ever claims one task.
- Only the claimed task's block and the delimited TODO block are rewritten, the file's own
  line endings are kept, and the write lands through `os.replace` — a tick killed mid-write
  leaves the previous file intact. Without `<!-- migration:begin -->` markers, `sync` is a
  no-op and says so.
- Measured 2026-12-13: the loop closed P01-01 (claimed 10:29:44Z, done 10:30:21Z) and P01-02
  (claimed 10:31:19Z by the scheduled instance, done 10:34:01Z); the 16:02 scheduled fire
  returned 0 while a claim was open. `tests	est_workqueue.py` passes 12 cases in 0.35 s.

### 6.3 Lean mode and the laptop report (`scripts\resources.cmd`)

This machine has 8 GB of RAM and the evaluation waits below a 3.2 GB free floor, so the
owner needs a way to stand LexBrief's own work down without unregistering anything. Lean
mode is that switch. Its state is one file, `<data_root>\lean.json`, written atomically
(contains `enabled`, `since`, `reason`); `LEXBRIEF_LEAN=1` or `LEXBRIEF_LEAN=0` overrides
the file for a single shell.

| Command | What it does |
| --- | --- |
| `scripts\resources.cmd status [--top N]` | Lean state, free RAM, resident model(s), top processes by working set |
| `scripts\resources.cmd lean on [--reason "…"]` | Pause the hourly selector; records the time and reason |
| `scripts\resources.cmd lean off` | Resume; the next tick claims again |
| `scripts\resources.cmd lean status` | State only, machine-readable enough to script |
| `scripts\resources.cmd apps [--top N]` | Process report grouped by image name |
| `scripts\resources.cmd close NAME --yes [--force]` | Stop a running app; without `--yes` it only reports what it would close |
| `scripts\resources.cmd startup` | The per-user and machine Run keys, read-only |

What it touches, and what it does not:

- **Lean on** changes exactly one thing: `scripts\work.py tick` checks lean first and prints
  `LEAN paused — selector off since … (reason); nothing claimed`, exit 0. A manual
  `work.py claim P02-01` still works — the owner can override the pause deliberately.
  Nothing is unregistered from Task Scheduler, so `lean off` resumes at the next hourly fire.
- **close** refuses every image outside a six-name allow-list (`msedge`, `chrome`,
  `firefox`, `brave`, `opera`, `vivaldi`) and closes browsers gracefully, only with `--yes`;
  `--force` adds `/F /T` for a wedged process. It cannot touch Ollama, Python, Qoder or any
  other process, even by name.
- **startup** reads `HKCU`/`HKLM` Run keys and reports; it never writes or deletes a value.

Measured 2026-12-13 16:19 IST on this box: `status` reported lean off (absent), 3,153 MB
free, no resident model, `Qoder.exe` 16 processes / 2,358.2 MB and `msedge.exe` 11
processes / 867.9 MB — the largest consumers were outside LexBrief, which is why the report
measures before it closes anything. With lean on at `2026-12-13T16:19:31+05:30`, a dry-run
tick printed the `LEAN paused` line; with lean off the same dry run printed
`WOULD SELECT P02-01`. `close msedge` without `--yes` reported "would close 11 process(es)
of msedge.exe (857 MB)" and closed nothing. Mode was left **off** so the hourly tick resumes.
The tests are `tests\test_resources.py` (8 cases). The desktop Cost and Resource Manager will
surface this same state and switch — tracked as P06-07 in the backlog.

## 7. Failure recovery

| Symptom | Action |
| --- | --- |
| Ollama unreachable | Start the tray app or `ollama serve`; check `curl http://localhost:11434/api/tags`; rerun the brief stage. |
| Model missing | `"%LOCALAPPDATA%\Programs\Ollama\ollama.exe" pull deepseek-r1:latest` |
| Low RAM (`skipped_low_ram`) | Close memory-heavy apps; the events stay pending and retry next run. Do not raise the floor without a benchmark. |
| Task result `3221225786` (`0xC000013A`) | The process was terminated (Ctrl+C/logoff/console close). `schtasks /query /tn "LexBrief Journalist" /fo list /v` prints it as `Last Result: -1073741510`. The task is registered `LogonType=InteractiveToken` — see 6.1 — so a console event in your own session can end a pass mid-stage wherever it stands: seen three times on 2026-12-12, once in its opening seconds, once seconds after it took `generate.lock`, and once 33 minutes into the first pass that had reached the model. The runner now installs `lexbrief\console_guard.py`, so a pass ended that way releases its locks, marks its own `runs` row `abandoned` with `abandoned_by: "console-guard"` and the event named in `runs.error`, and prints one line to `journalist.log`. **That line, not the exit code, is the signal**: every death on 2026-12-12 reported `0xC000013A`, including the
guarded one, even though the handler asks to exit `130` (6.1 explains the table). A `0xC000013A` with **no** such line is a pass that ended before the guard, or one whose process was killed too fast for the handler to write: read `latest.json` and the last log lines, find the PID in the lock, and if the process is gone the next run reclaims the dead-PID lock and the row goes `abandoned` at the 180-minute grace. `scripts\startup.cmd check` prints both findings — the result code and the session binding — with what each one means. Do not start a second pass by hand to make up for the lost one: the lock is what keeps the one-call rule true. |
| A run never finishes | Read `latest.json` and the last log lines; find the PID in the lock; if the process is gone, the next run reclaims a dead-PID lock. |
| Brief failed | `scripts\pipeline.cmd list-briefs --status all`; read `data\logs\ai.log`; retry one event with `--event`. |
| Brief stage reports `deferred` | Nothing failed and nothing was lost: the machine was busy, so the model was never asked and the events stayed `pending`. `scripts\maintenance.cmd` (dry) names them. See §7 *What a failure leaves behind*. |
| `ollama` has read `FREE_BUT_QUEUED` for hours | It now re-derives itself on the next pass (one loopback probe + a RAM read, once per 30 minutes). `scripts\providers.cmd --provider ollama` forces one immediately — that form *writes* the state and takes a backup; add `--dry-run` to look without touching anything. Before #102 a single honest deferral latched the row forever — and the re-derivation then needed a second fix, because `ProviderRegistry.sync()` re-stamped `updated_at` on a pass's first gateway, so the 30-minute clock never elapsed. Read `state`, `detail` and `updated_at` together: a fresh timestamp beside an old `detail` is a re-stamp, not an observation. Since #114 a latch the gate lifts itself writes one line — `findstr "gate refresh" data\logs\ai.log`. |
| A `failed` run row says nothing | #102 made that impossible for new rows: `runs.error` now carries the per-event reasons, and an invariant guard writes *"status=X with no reason recorded"* rather than a blank. The older ones are history — 38 of them on this install — and their stage numbers are still in `stats_json`, so the row is incomplete rather than useless. List them with the venv (read-only): `.venv\Scripts\python.exe -c "import sqlite3;from lexbrief.config import Settings as S;c=sqlite3.connect(str(S.from_env().database_file));[print(dict(r)) for r in c.execute(\"SELECT run_id,command,status,started_at FROM runs WHERE status IN ('failed','partial','abandoned') AND (error IS NULL OR error='') ORDER BY started_at DESC\")]"` |
| Output looks wrong | Run `scripts\eval.cmd run --case <case>`; see section 8. |
| Deploy failed | The brief is pending again and its export was removed. Read the action log, fix `LEXBRIEF_DEPLOY_MODE`/command, approve again. |
| Panel login locked | `scripts\admin.cmd status` says how long is still enforced — never more than the 15-minute lock. Wait it out, or run `scripts\admin.cmd reset-password`, which clears the lockout and leaves the TOTP secret alone. A stored wait longer than 30 minutes is reported as a moved clock and ignored, not enforced. |
| Authenticator code refused | The login page prints the clock this machine believes (§5.2). If it disagrees with your phone, the code cannot match: correct the clock (`net start w32time`, `w32tm /resync /force`) and retry. The password is not the problem, so do not reset it. |
| The page says no admin but `data\admin\admin.json` exists | The file is damaged, not missing, and `scripts\admin.cmd status` names how. If you took the §5.16 snapshot, `scripts\restore.cmd verify --to <folder>` tells you the bundle still hashes and you can copy `admin.json` back by hand; otherwise repair the file by hand, and reach for `setup --force` only knowing it enrols a new authenticator secret and abandons the old one. |
| `admin status` prints `access  unreachable` | The file's access list holds no entry at all: nobody, including you, can open it. Do not delete it and do not run `setup`. Follow the recovery block in §5.2 — `/reset` then an explicit grant to your own SID — then `scripts\admin.cmd protect` and `status` again. |
| A credential write raises `PermissionError` | The protection step went wrong on that path (§5.2). The old file is untouched — the write never left its `.part` — and the half-written temporary is removed with its access restored. Run `scripts\admin.cmd protect`; if it reports a path another principal can still reach, that is the write to look at, not the credential. |
| `admin status` prints `parent  inherited from its directory` | Not a defect, and `protect` alone will not change it. `data` is an ordinary folder, and a folder that accepts writes can have the credential directory deleted from above however tight its own list is. `scripts\admin.cmd protect --parent` narrows it — read §5.2 first, since the same folder holds the database and the backups. |
| Panel port busy | Set `LEXBRIEF_ADMIN_PORT` to another port and restart `scripts\admin.cmd serve`. |
| Pack images failed | Pack status is `image_failed` and the caption is kept; the pack page states which local reason it was. Most often the laptop had less free RAM than a browser launch needs — close applications and press **Regenerate images**. If it says the brief has nothing to draw, the writing is the fix, not the renderer. See 5.3. |
| Social job says busy | One model job is already running in the panel; wait for it to finish. Never start a second model job. |
| A send reports `held` | The master pause, or that channel's own row, is on. `scripts\distribute.cmd status` names who holds it, since when and why; `pause`/`resume` change nothing else. A held channel still builds its package, so pressing **Build packages** while paused is expected to work. See 5.14. |
| A channel refused | The last word is in the row, not in a stack trace: read **Address / last word** on the **Channels** page or `scripts\distribute.cmd log --limit 20`. `missing_credential` means the token file is absent (§5.14 prints the `youtube-authorize` step), `manual_only` means that route is human-pressed by design, and a `needs_confirmation`/`needs_reason` refusal means the opt-in was pressed without the box or a written reason. Nothing was half-sent. |
| A schedule did not post | Being configured is not consent. Unattended publishing is off until you turn it on per channel with the checkbox and a reason, so check `scripts\distribute.cmd status` for `automatic publishing is on for:` and `plan --automatic` for what a schedule is actually allowed to reach. |
| A row and its folder disagree | **row disagrees with disk** means the ledger claims files the folder no longer holds (or the reverse). Press **Build packages** again — it re-measures from `Path.stat` and rewrites the row; the folder, not the row, is the file truth. |
| Two copies of the database disagree | A bare `copy data\lexbrief.db …` captures the **last checkpoint**, not the current database: uncommitted-to-main writes live in `lexbrief.db-wal`, so a copy made minutes after a pass can look like a machine that never ran it. Take the copy with `scripts\publish.cmd backup` (or any route through the SQLite backup API) and the disagreement disappears. See 5.16. |
| The post is gone but the row says published | Tick **replace** and press **Mark as posted** (or `mark-posted --force`). The new row stores `replaces: published`, and the state is `marked_posted` — your word, kept apart from a platform's own answer and counted unverified. |
| Ship did nothing, says busy | The panel runs one job at a time so an 8 GB laptop never builds two decks at once. Open the running job, wait for it, press again; the refused press wrote no ledger row. |
| An analytics `--apply` refuses over the backup | `backup <name> failed quick_check`, `is empty` or `holds none of … that the live database has` means the copy was proved and did not prove, so **nothing was written** — that is the guard working, not a broken verb. Free disk under `data\backups`, or run `scripts\publish.cmd backup`, then repeat. See 5.15. |
| A decision is refused as typed | `… is a program, and agent auto cli … are not names a decision may carry` means `--actor` was a machine's name or blank; pass your own. `X is already approved, so it cannot be approved again` at `1` is a fact about the ledger, not a typo: a decided diff is not re-decided, so press `reverse` instead — which is the verb that exists for changing your mind. |
| `propose` files nothing | Normal until briefs get edited. It prints how many versions it read and how many owner rewrites it found; `0 pairs` with the §19 sentence means there is no sample yet, not that the learner is broken. Editing a draft in the panel is what creates the evidence. |
| A report section says withheld | §19, working as designed: the section names the count it had and the count it needed. Add days to the window (`report window --from … --to …`) rather than lowering `--minimum-n`, which only makes the recommendation mean less. |
| `search-console` says `not_connected` | Three things are missing and the screen names all three (`LEXBRIEF_GSC_CREDENTIALS`, the token store, `LEXBRIEF_GSC_SITE`). Until they exist the offline routes are the real ones: `import <export.csv>` or `import --manual`. No analytics verb sends anything without `--apply`, so a `not_connected` answer with no socket opened is the expected behaviour. |
| A bad write landed, or the database will not open | Go through §5.16 in order: `scripts\restore.cmd status`, then `show <copy>` to confirm it is the Tuesday you want, then `drill` to prove it restores, then `restore --from <copy> --apply`. Nothing is overwritten before it is copied, and the file it replaced stays on disk as `lexbrief.db.before-restore-<stamp>`. |
| `restore` refuses with *database is locked* | Correct, and the only safe answer: the panel or a scheduled pass has the file open, and swapping underneath it leaves that process writing into a database that is no longer on disk. Close the panel tab, wait for the run in `data\logs\journalist\journalist.lock`, repeat. A `1` here means nothing moved. |
| `status` says the newest copy is past the allowance | `scripts\restore.cmd ensure --apply` takes one now. The scheduled pass does the same by age (`STALE_AFTER_HOURS = 20`), so this is for the day the machine was asleep for a day and a half. |
| A credential bundle no longer verifies | `verify` exits `1` and names each file: changed, missing, or present-but-never-manifested. It also says when a file stopped being owner-only, which is the one finding that means *rotate the secret* rather than *copy it back*. |
| `snapshot` refuses the folder you picked | Either it is inside `data\` (`--inside-data` if you mean it, which only survives a deleted file) or the path looks synced — OneDrive, Dropbox, Google Drive, iCloud — in which case `--cloud-acknowledged` is the switch, and the refusal is the platform declining to upload your authenticator seed on your behalf. |
| Schedule did not start | `Get-ScheduledTaskInfo`; confirm the task is enabled, the project path is correct and the user can run it. |

Retry specific stages:

```bat
scripts\run_journalist.cmd --skip-scrape --skip-process
scripts\run_journalist.cmd --skip-scrape --skip-process --event evt_xxxxxxxxxxxx
scripts\run_journalist.cmd --skip-scrape
scripts\run_journalist.cmd --skip-process --skip-briefs
```

### Locks

- `data\logs\journalist\journalist.lock` — the whole scheduled/manual run.
- `data\logs\scraper\controller.lock` — the crawl stage.
- `data\logs\ai\generate.lock` — brief generation, evaluation and every social
  caption/review/YouTube call. The panel also runs only one background job.
- Inside `ModelGateway`, an in-process lock held across a whole attempt loop, so one
  model call is in flight per process even when several modules ask at once. It is not
  the same thing as `generate.lock` and does not replace it; the orchestrator holds that
  one for an entire brief stage.

A lock whose recorded PID is verifiably dead is reclaimed automatically by the
next run. If a live PID still blocks and you are certain it is stale, use the
CLI's `--force-lock` (for the journalist and scraper commands). Do not delete the
AI lock while `generate-briefs` or `eval.cmd` is running.

### Where a model call went

A call that reached the model leaves exactly one `agent_runs` row **and** one `provider_calls`
row, both at ₹0, labelled with the stage that asked. A call the gate refused to send leaves the
`agent_runs` row and *no* `provider_calls` row, and moves no provider state — because
`provider_calls` answers "what did this provider last do for us", and a request stopped in front
of the socket has no answer to that (#102). The row is distinguishable by its status alone:

| `agent_runs.status` | reached the model? | `provider_calls` row | provider state moved |
| --- | --- | --- | --- |
| `ok` | yes | yes | yes |
| `error` | yes | yes | yes |
| `unavailable` | yes, if the transport is what failed (the usual case, and the one `provider_calls` is for); no if the row is `cause=client_error` with *"ollama is not in the declared catalogue"*, which is a bug to fix rather than a provider to wait on | only in the first case | only in the first case |
| `queued` | no — the gate was held by another caller | no | no |
| `deferred` | no — the gate refused on state, or the gate timed out | no | no |
| `refused` | no — the policy or the catalogue said never | no | no |

Read it from the ledger:

```bat
.venv\Scripts\python.exe -c "import sqlite3;from lexbrief.config import Settings;c=sqlite3.connect(Settings.from_env().database_file);[print(r) for r in c.execute('SELECT agent_run_id,stage,agent,status,attempts,repairs,seconds,cost_inr FROM agent_runs ORDER BY agent_run_id DESC LIMIT 10')]"
```

(`sqlite3.exe` is not installed on this machine — read the ledger through the project
venv, which needs no extra dependency.)

`tests\test_ai_gateway.py` covers the paths that matter — a call that could not run
parks in `jobs` rather than vanishing, a policy refusal is never retried or routed
elsewhere, and a paid-shaped host is refused before any request.

### What a failure leaves behind

Phase 8 broke each of these on purpose and kept the answer as the contract
(`tests\test_failure_injection.py`, 36 cases). The rule running through all seven is that
**"the machine was busy" and "the model answered badly" are different facts**, and only the
second one is allowed to end a story.

1. **A call that never reached the provider is not a call.** A gate block or a gate timeout
   writes one `agent_runs` row (status `deferred` or `queued`, `reached = False`) and nothing
   else: no `provider_calls` row, no provider state change, no moved `updated_at`. It used to
   write all three, which is how one honest 2026-12-11 low-RAM reading decided every pass for
   the next 16 hours on a machine that had long since had 2,400 MB free.
2. **A latched provider reopens by itself.** Before the gate consults the stored state, a
   queued or unchecked `ollama` row older than `retry_in_minutes` (30) is re-derived from a
   real probe — a loopback `/api/tags` request and a RAM read, `allow_network=False`, so no
   metered host is ever contacted from the hot path. A probe that cannot answer changes
   nothing; a probe that finds the server still busy leaves it gated. `scripts\providers.cmd
   check` is still there to force one, and is no longer the only way out of a latch.
   "Older than `retry_in_minutes`" is measured against `providers.updated_at`, so that column
   has to mean *the last time anything real happened to this route*. `ProviderRegistry.sync()`
   used to stamp it on every existing row, and `gateway_for()` syncs the registry on a process's
   first gateway — once per pass, at its start — so every pass re-aged the whole catalogue to its
   own opening minute and read that as a fresh observation of a route it had never probed. The
   clock of a latch therefore never elapsed, and no test caught it because none built a gateway
   over a row that already carried history. `sync()` now writes nothing when nothing it owns has
   changed, and `test_building_a_gateway_does_not_make_a_latched_provider_look_fresh`
   drives exactly that case. If a provider ever reads latched for longer than an interval with
   a healthy model behind it, read `state`, `detail` **and `updated_at`** together: a fresh
   `updated_at` beside a stale `detail` means something is re-stamping without observing.
   Since #114 the reopen also announces itself: `data\logs\ai.log` gains
   `provider ollama FREE_BUT_QUEUED -> FREE_AND_AVAILABLE (gate refresh)` when the refresh moves the
   state, and no line at all when it confirms it. Look for one with
   `findstr "gate refresh" data\logs\ai.log`; nothing there means no latch has needed lifting since, not
   that the code is dead — on a healthy row `_refresh_stale_state()` returns before it probes.
3. **A deferral does not retire an event.** `generate_pending` has a `deferred` counter, a
   `GatewayDeferred` branch that writes no brief and changes no event status, and stops the
   pass there (the cause is the machine, so trying the next event would only repeat it). A
   genuine model failure still writes its `error` brief and still retires the event — that
   distinction is the whole point.
4. **Parked work is one row per request.** A queued model request is parked under an id
   derived from `(kind, item, prompt)`, so a re-park updates the row and moves the backoff
   instead of adding another. `scripts\pipeline.cmd status` reads the same table and prints it
   as `queued <n> | depth <n>`, without opening a socket.
5. **A bad pass always names why.** `runs.error` is filled from the per-event reasons, and an
   invariant guard writes *"status=X with no reason recorded (requested …, failed …)"* rather
   than a blank if a stage ever loses its message again. `deferred` is a run status of its own
   now, so a busy laptop no longer reads as a broken generator.
6. **A renderer killed mid-write leaves no card.** The PNG is written to `<name>.part` and
   renamed only after it is proved to be a PNG of the size the template asked for; a
   half-written `.part` measures `0x0`, is skipped by `creative library`'s untracked survey,
   and cannot be registered. The next render finishes the file.
7. **A ledger write that dies halfway is healed by the same call.** `verify_claim` links, then
   updates the claim; killed in between, the claim is still `unverified` with its links
   present, and re-running the same verb reaches the same status without doubling the ledger
   (links dedupe on claim + citation + locator).

Maintenance carries the repair for history this bug already wrote. `run_maintenance` and
`summarize` now report an `events` block, and
`scripts\maintenance.cmd --dry-run` prints which events a deferral retired and that they *would
return to pending*; without `--dry-run` it requeues them and deletes the placeholder brief,
leaving any event whose last word was a real model failure untouched. It is idempotent, and the
hourly pass runs it — so on this machine it needed nobody. `data\reports\journalist\20261212T135253623034Z.json`
records the 13:52:53Z pass returning `evt_d4a6609417f0` and `evt_86729b02c284` to the queue (their only briefs
were `brf_c00bcc3b45d9`, `brf_8c78e4c5c847`) while leaving the four `InvalidModelOutput` failures exactly as
they were: `checked 2, requeued 2, briefs_removed 2`. If you want to see it before it happens, the block is in
every pass report under `"maintenance" → "events"`.

What the two faces of the command look like, run against a copy of this install's own database with one
deferral-retired event in it:

```bat
scripts\maintenance.cmd --dry-run
rem   events: 1 event(s) would return to pending — their only brief records a deferral, not a failure
rem     evt_759ad2c8fb4c: brief brf_44ef3d0c7f71 records a deferral, not a failure — would return the event to pending

scripts\maintenance.cmd
rem   events: 1 of 1 deferral-retired rows back to pending, 1 placeholder brief(s) removed
rem     evt_759ad2c8fb4c: returned to pending at 2026-12-12T14:29:17+00:00 — its only brief (brf_44ef3d0c7f71) said GatewayDeferred, which means the model was never asked
rem   backup: <data root in use>\backups\lexbrief-20261212T142917006690Z.db

scripts\maintenance.cmd --dry-run
rem   (no events line — the second pass has nothing left to do, which is the promise)
```

The applying run takes its verified backup first, same as every other write verb here, and prints it.

One trap this surfaced, and it belongs to §5.16 as much as here: **a file copy of this database is a copy of
the last checkpoint, not of the database.** The live file is in WAL mode, so `copy data\lexbrief.db somewhere`
loses every commit that has not been checkpointed — on 2026-12-12 that was a whole scheduled pass, and two
"copies of the live database" taken an hour apart gave two different, each internally honest, answers. Take a
copy with `scripts\publish.cmd backup` or through the SQLite backup API, and treat a bare file copy as a
snapshot of some moment in the past.

## 8. Quality evaluation and prompts

Evaluation is manual and never part of the scheduler:

```bat
scripts\eval.cmd run --dry-run
scripts\eval.cmd run --case law_br_shetty
scripts\eval.cmd run --limit 1
scripts\eval.cmd run --limit 0
```

The golden set is `evaluation\golden_set.json` plus frozen snapshots in
`evaluation\articles\`. Each case runs through the real generator in a throwaway
in-memory database, so production briefs are untouched. Scoring covers length,
expected-fact coverage, unsupported numbers and quotes, forbidden claims, caveat
use and tone.

Reports go to `data\reports\evaluation\<run_id>.json` and `.md`; `latest.json` and
`latest.md` mirror the newest run. Exit codes: `0` pass or review, `1` any failed
case or an aborted model layer, `2` bad arguments or an invalid golden set.

An abort saying "below the 256 MB inference headroom" means another application
holds the remaining RAM: the transport has already tried releasing the resident model once
(#123), and when the message names a second figure — *"releasing it left N MB free against the
M MB load floor"* — that release happened and N was still too little. Close or park the other
application and rerun; the case is not scored.

To tune quality:

1. Edit expected facts, thresholds or style notes in `evaluation\golden_set.json`.
2. Edit the extraction or brief contract in `lexbrief\ai\prompts.py`.
3. Bump `EXTRACTION_PROMPT_VERSION` and `BRIEF_PROMPT_VERSION`.
4. Run one case, inspect the report, then run the full set.
5. Existing briefs keep their original prompt version and are never regenerated.

Evaluation takes the same AI lock as brief generation. Never overlap it with a
scheduled run or a manual `generate-briefs`.

## 9. Files and data

```text
evaluation/                              golden set and frozen article snapshots
data/lexbrief.db                         articles, events, briefs, runs, publications, publish controls
data/reports/journalist/latest.json      latest scheduled/manual run
data/reports/pipeline/<run_id>-*.json    process and brief stage reports
data/reports/evaluation/latest.md        latest evaluation report
data/exports/briefs/*.md                 exported briefs
data/exports/briefs/index-*.md           daily or weekly indexes
data/exports/briefs/index.md             newest index
data/exports/briefs/feed.xml              RSS 2.0 of the published briefs
data/exports/briefs/sitemap.xml           one entry per published page, same list as the feed
data/admin/admin.json                    admin id, password hash, TOTP secret — owner-only NTFS ACL (§5.2)
data/admin/login_state.json              failed-login lockout (temporary; a stored wait
                                         past twice the lock is read as a moved clock)
data/admin/totp_seen.json                the last accepted TOTP step, so one code works once
data/admin/youtube_oauth.json            the YouTube refresh token, written only by §5.14
data/admin/search_console_oauth.json     the Search Console authorisation, §5.15
data/backups/lexbrief-*.db               last 14 database copies (+ their -wal/-shm, pruned together)
data/backups/last_backup.txt             newest copy and reason
data/backups/last_drill.txt              the last restore rehearsal: the copy, its hash, what the app read
                                         out of it — the only file `drill` writes (§5.16)
data/logs/actions.jsonl                  approve/reject/login/backup/posted/pause/opt-in/ship audit trail
data/notifications/pending.txt           review nudge; present only while briefs are pending
data/social/instagram/<brief_id>/<stamp>/ caption, images, review, choice, ready/, posted.json
data/social/youtube/<week>/               pack.json, script.md, script.txt, ready/
data/social/linkedin/<pack-slug>/         the deck a package build draws: carousel.pdf, slides.json,
                                          alt.txt, slides/slide-01.png …
data/media/<item_id>/<asset_id>.png       the media library: one addressed file per asset
data/media/<item_id>/incoming/            pictures you made, waiting for `creative incoming --apply`
data/reports/creative-<item_id>.md        the Markdown contact sheet from `creative gallery`
data/reports/video/<project_id>/preview.html  the cut, watchable with no encoder and no server
data/reports/video/<project_id>/manifest.json what each stage did, and what it refused
data/reports/analytics/<kind>-<window>.md the readable half of every `report … --apply` (§5.15);
                                          one path per window, so a re-run updates instead of piling up
data/reports/scraper/                       per-run crawl outcome files the source-health read parses
data/media/<item_id>/<asset_id>.srt|.vtt  the cue file, filed beside the frames it captions
data/media/<item_id>/<asset_id>.mp4       the film — only once an encoder exists to make one
data/voices/                              Piper voices, if you install Piper; each needs its own licence
data/models/                              whisper.cpp ggml models, if you install whisper.cpp
data/logs/journalist.log                 one line per full run
data/logs/pipeline.log                   process, review and export runs
data/logs/ai.log                         per-event model outcomes
data/logs/social.log                     social pack outcomes
data/logs/notifications.log              pending-nudge writes
data/logs/evaluation.log                 one line per evaluation
data/logs/render.lock                    one headless browser at a time (cards and frames)
data/logs/video/assemble.lock            one encode at a time, separate so a render cannot block a card
data/logs/*/*.lock                       run, scrape and model locks
```

Back up `data\lexbrief.db`, `data\raw\`, `data\exports\briefs\` and
`data\social\` if the briefs and packs matter. Approve/reject takes an automatic
database backup first. `data\admin\admin.json` and `data\admin\youtube_oauth.json`
are credentials: keep them private, never commit them and never paste them into a
chat; `data/` is gitignored. Being gitignored is a publishing choice, not an access
control — every file written under `data\admin` (`admin.json`, `login_state.json`,
`totp_seen.json`, and any `youtube_oauth.json` later) goes through `lexbrief\privatefile.py`,
which narrows it to this Windows account as it is written, along with the directory that holds
them; `scripts\admin.cmd protect` re-applies it to anything already there, `--parent` extends it
to `data` itself, and `admin status` reports all three levels. `lexbrief\distribute\credentials.py`
and `lexbrief\analytics\searchconsole.py` use the same writer for their token files. The database also holds
`publications` (one row per channel per brief, with its state, attempts, address and
verification) and `publish_controls` (the master pause and the per-channel opt-in) — releasing the
pause or opting a channel in changes those rows and nothing else. Phase 7 adds three
more — `analytics_observations` (one metric, one day, one measured thing, tagged `api` /
`manual` / `imported` by a CHECK rather than a convention), `analytics_reports` (a filed
report with its window, its sample size and what the §19 gate withheld) and
`profile_proposals` (one row per field the learner wants changed, with the value it found,
the value it proposes, your verdict and who gave it) — and reads four that were already
there: `analytics_snapshots`, `source_health`, `editorial_feedback` and `editorial_profiles`.
Nothing in them is invented: a blank is stored as a blank and shown as unmeasured. Every
`analytics.cmd … --apply` takes its own verified backup into `data\backups\` first, so a
decision you regret has a file behind it, and `data/logs/actions.jsonl` gains the matching
audit lines. The golden
set and prompts are ordinary project files; keep them with the code.
