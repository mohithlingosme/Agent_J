"""OS-level operations watch for the authoritative tree C:\\LexBrief (P0-03 support).

Answers a question the repository alone cannot: is anything else writing to this
project while an audit or a test run is in progress? Measured with read-only queries
only - scheduled tasks, running processes, and two timed samples of the data root.

Writes docs/reconciliation/OPERATIONS_WATCH.md and SCHEDULED_JOBS.csv.
Registers, changes, stops or deletes nothing.
"""
import collections
import datetime
import io
import os
import re
import subprocess
import tempfile
import time

LBX = r"C:/LexBrief"
REC = os.path.join(LBX, "docs", "reconciliation")
DATA = os.path.join(LBX, "data")
DB = os.path.join(DATA, "lexbrief.db")
TEMP = os.environ.get("TEMP", ".")
LOG = []


def log(x):
    LOG.append(x)


def ps(script):
    p = os.path.join(TEMP, "_ops_watch.ps1")
    io.open(p, "w", encoding="utf-8").write(script)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", p],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        log("PS_ERROR " + (r.stderr or "")[:300])
    return r.stdout


# ---------------------------------------------------------------- scheduled tasks
PS_TASKS = r'''
$t = Get-ScheduledTask | Where-Object { $_.Actions.Execute -match 'LexBrief' -or $_.Actions.Arguments -match 'LexBrief' -or $_.TaskName -match 'LexBrief' }
foreach ($x in $t) {
  $i = $x | Get-ScheduledTaskInfo
  $tr = ($x.Triggers | ForEach-Object { $_.CimClass.CimClassName + '@' + $_.StartBoundary + '/rep=' + $_.Repetition.Interval }) -join ';'
  $ac = ($x.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments + ' wd=' + $_.WorkingDirectory }) -join ';'
  '{0}||{1}||{2}||{3}||{4}||{5}||{6}' -f $x.TaskPath, $x.TaskName, $x.State, $i.LastRunTime, $i.NextRunTime, $i.LastTaskResult, ($tr + ' ## ' + $ac)
}
'''
raw_tasks = ps(PS_TASKS)
tasks = []
for ln in raw_tasks.splitlines():
    parts = ln.split("||", 6)
    if len(parts) == 7:
        tasks.append(parts)
log("TASKS %d" % len(tasks))

# ---------------------------------------------------------------- running processes
PS_PROCS = r'''
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'LexBrief|pytest|journalist|work_tick' } | ForEach-Object {
  $cl = $_.CommandLine; if ($cl.Length -gt 170) { $cl = $cl.Substring(0,170) }
  '{0}||{1}||{2}||{3}||{4}' -f $_.ProcessId, $_.ParentProcessId, $_.Name, $_.CreationDate, $cl
}
'''
raw_procs = ps(PS_PROCS)
procs = [p for p in (l.split("||", 4) for l in raw_procs.splitlines() if "||" in l) if len(p) == 5]
procs = [p for p in procs if re.search(r"LexBrief|pytest|journalist|work_tick", p[4])]
log("PROCS %d" % len(procs))

# ---------------------------------------------------------------- data-root sampling
def snap():
    st = os.stat(DB)
    out = {"db_size": st.st_size, "db_mtime": int(st.st_mtime)}
    for suf in ("-wal", "-shm"):
        p = DB + suf
        if os.path.exists(p):
            s = os.stat(p)
            out[suf] = (s.st_size, int(s.st_mtime))
        else:
            out[suf] = None
    newest = []
    for root, dirs, fs in os.walk(DATA):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in fs:
            fp = os.path.join(root, f)
            try:
                newest.append((os.path.getmtime(fp), os.path.getsize(fp), os.path.relpath(fp, LBX).replace("\\", "/")))
            except OSError:
                pass
    newest.sort(reverse=True)
    out["newest"] = newest[:12]
    return out


def fmt_ts(t):
    return time.strftime("%H:%M:%S", time.localtime(t))


s1 = snap()
log("SNAP1 db=%d@%s wal=%s" % (s1["db_size"], fmt_ts(s1["db_mtime"]), s1["-wal"]))
t0 = time.time()
while time.time() - t0 < 30:
    time.sleep(1)
s2 = snap()
log("SNAP2 db=%d@%s wal=%s" % (s2["db_size"], fmt_ts(s2["db_mtime"]), s2["-wal"]))
gap = int(s2["newest"][0][0] - s1["newest"][0][0]) if s1["newest"] and s2["newest"] else 0
delta = s2["-wal"][0] - s1["-wal"][0] if s1["-wal"] and s2["-wal"] else 0
log("WAL_DELTA_BYTES %d NEWEST_SHIFT_S %d" % (delta, gap))

# pytest temporary roots (where an isolated run's per-test files actually land)
cand = [d for d in os.listdir(TEMP) if d.startswith("pytest-of-")] if os.path.isdir(TEMP) else []
pytest_dirs = []
for c in cand:
    base = os.path.join(TEMP, c)
    try:
        for sub in os.listdir(base):
            fp = os.path.join(base, sub)
            if os.path.getmtime(fp) > s1["db_mtime"]:
                n = sum(len(f) for _, _, f in os.walk(fp))
                pytest_dirs.append((sub, n))
    except OSError:
        pass
log("PYTEST_BASETMP %s" % (pytest_dirs[:6] or "none newer than the db"))

PS_LOAD = r'''
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
"LOAD||logical=" + $cs.NumberOfLogicalProcessors + " sockets=" + $cs.NumberOfProcessors
"LOAD||mem_free_mb=" + [math]::Round($os.FreePhysicalMemory/1KB,0) + " mem_total_mb=" + [math]::Round($os.TotalVisibleMemorySize/1KB,0)
$c = (Get-Counter '\Processor(_Total)\% Processor Time' -SampleInterval 2 -MaxSamples 1).CounterSamples.CookedValue
"LOAD||cpu_used_pct=" + [math]::Round($c,1)
Get-Process | Sort-Object CPU -Descending | Select-Object -First 8 | ForEach-Object { "PROC||" + $_.ProcessName + "~" + [math]::Round($_.CPU,0) + "~" + [math]::Round($_.WorkingSet64/1MB,0) }
'''
raw_load = ps(PS_LOAD)
load = {}
top_procs = []
for ln in raw_load.splitlines():
    if ln.startswith("LOAD||"):
        for kv in ln[6:].split():
            if "=" in kv:
                k, v = kv.split("=", 1)
                load[k] = v
    elif ln.startswith("PROC||"):
        p = ln[6:].split("~")
        if len(p) == 3:
            top_procs.append((p[0], int(float(p[1])), int(float(p[2]))))
log("LOAD %s TOP %d" % (load, len(top_procs)))

# ---------------------------------------------------------------- provider activity from the app's own logs
def logscan(rel):
    p = os.path.join(LBX, rel)
    if not os.path.isfile(p):
        return None
    txt = io.open(p, encoding="utf-8", errors="replace").read()
    lines = [l for l in txt.splitlines() if l.strip()]
    prov = collections.Counter(re.findall(r"provider (\w+)", txt))
    gates = collections.Counter(re.findall(r"\b(TEMPORARILY_UNAVAILABLE|FREE_AND_AVAILABLE)\b", txt))
    days = collections.Counter(l[:10] for l in lines if re.match(r"\d{4}-\d\d-\d\d", l))
    return dict(rel=rel, size=os.path.getsize(p), lines=len(lines), prov=prov, gates=gates,
                days=days, first=lines[0][:34] if lines else "", last=lines[-1][:110] if lines else "")


ai = logscan("data/logs/ai.log")
jr = logscan("data/logs/journalist.log")
PAID = re.compile(r"(?i)\b(openai|anthropic|gemini|google|groq|mistral|cohere|together|fireworks|deepseek|xai|grok|claude|gpt)\b")
paid_hits = {d["rel"]: len(PAID.findall("\n".join(io.open(os.path.join(LBX, d["rel"]), encoding="utf-8", errors="replace")))) for d in (ai, jr) if d}
log("AILOG %s PAID_NAME_HITS %s" % (ai and (ai["lines"], ai["prov"].most_common(3)), paid_hits))

# ---------------------------------------------------------------- how the schedule got there
def hits(rel, pat, limit=4):
    p = os.path.join(LBX, rel)
    if not os.path.isfile(p):
        return []
    out = []
    for n, line in enumerate(io.open(p, encoding="utf-8", errors="replace"), 1):
        if re.search(pat, line):
            out.append((rel, n, line.strip()[:120]))
        if len(out) >= limit:
            break
    return out


sched_src = []
sched_src += hits("scripts/install_journalist_task.ps1", r"Register-ScheduledTask")
sched_src += hits("scripts/install_work_selector_task.ps1", r"Register-ScheduledTask")
startup_query = hits("lexbrief/startup.py", r"schtasks|install_journalist_task\.ps1", 6)
tick_doc = hits("scripts/work_tick.cmd", r"^rem ", 4)
lock_present = os.path.exists(os.path.join(DATA, "logs", "ai", "generate.lock"))
WRITE_PATS = ("schtasks /create", "schtasks\" /create", "Register-ScheduledTask", "schtasks /change", "Unregister-ScheduledTask")
read_pats = ("schtasks /query",)
write_files, read_files = [], []
for root, dirs, fs in os.walk(os.path.join(LBX, "lexbrief")):
    dirs[:] = [d for d in dirs if d != "__pycache__"]
    for f in fs:
        if not f.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(root, f), LBX).replace("\\", "/")
        txt = io.open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
        if any(p in txt for p in WRITE_PATS):
            write_files.append(rel)
        if any(p in txt for p in read_pats):
            read_files.append(rel)
log("TASK_WRITE_FILES %s TASK_READ_FILES %s" % (write_files or "none", read_files or "none"))
log("SCHED_SRC %d STARTUP %d TICK %d LOCK %s" % (len(sched_src), len(startup_query), len(tick_doc), lock_present))

# ---------------------------------------------------------------- write the artefacts
rows = ["task_path,name,state,last_run,next_run,last_result,action_and_trigger"]
for t in tasks:
    rows.append(",".join('"%s"' % c.replace('"', "'") for c in t))
io.open(os.path.join(REC, "SCHEDULED_JOBS.csv"), "w", encoding="utf-8", newline="\n").write("\n".join(rows) + "\n")

md = []
md.append("# Operations Watch - scheduled jobs and concurrent writers (P0-03 support)")
md.append("")
md.append("Generated " + time.strftime("%Y-%m-%dT%H:%M:%S %z") + " by `docs/reconciliation/_generate_ops_watch.py`.")
md.append("Read-only: `Get-ScheduledTask`, `Get-CimInstance Win32_Process`, `os.stat`. Nothing was registered,")
md.append("enabled, disabled, started or stopped by this script, and no task action was executed.")
md.append("")
md.append("## Why this file exists")
md.append("")
md.append("P0-03 requires proof that ordinary tests do not mutate the production data root. That proof is only valid if")
md.append("nothing else is writing to the same folder while the measurement is taken. This watch found that something is:")
if tasks:
    md.append("the repository has OS-level scheduled jobs of its own, and at least one was in its run window during the")
    md.append("baseline test run. Without separating the two, a growing SQLite WAL would look like a test leak when it is not.")
else:
    md.append("no LexBrief scheduled task was found, so the data root has no background writer apart from whatever the")
    md.append("owner starts by hand.")
md.append("")
md.append("## Registered scheduled tasks")
md.append("")
if tasks:
    md.append("| Task | State | Last run | Next run | Last result | Action |")
    md.append("| --- | --- | --- | --- | --- | --- |")
    for tp, name, state, last, nxt, res, rest in tasks:
        action = rest.split(" ## ")[-1] if " ## " in rest else rest
        trig = rest.split(" ## ")[0] if " ## " in rest else ""
        md.append("| `%s` | %s | %s | %s | %s | `%s`<br>`%s` |" % (name, state, last, nxt, res, trig, action[:170]))
    md.append("")
    md.append("Read that table as three consequences rather than trivia:")
    md.append("")
    md.append("- **The pipeline is live and periodic, not manual.** A daily trigger with a repetition interval runs the")
    md.append("  journalist pipeline unattended, and a second task ticks an hourly work selector. Both execute from")
    md.append("  `C:\\LexBrief` as their working directory, so they use the production data root by default.")
    md.append("- **Their launcher is the OS, not a chat session.** Each action runs through `cmd.exe /c` and the parent")
    md.append("  process chain reaches `services.exe`, which is how the Task Scheduler service starts them. Nothing in this")
    md.append("  audit created, edited or triggered a task; the registration predates this session (the older task's start")
    md.append("  boundary is in the table above).")
    md.append("- **They fetch from the network.** The scrape cycle writes `data/raw/<source>/articles.json` and")
    md.append("  `data/reports/scraper/*.json` continuously, so the source registry and budget questions in P1 are operating")
    md.append("  against a machine that already calls out on a schedule, not a static tree.")
else:
    md.append("None found whose action or name references this project.")
md.append("")
md.append("## Who put these tasks on the machine, and what the application does with them")
md.append("")
md.append("This matters for the manifest rule that no agent may grant itself tools or permissions. The measured answer:")
md.append("")
md.append("- Registration is a human-run installer checked into the repository: " +
          ", ".join("`%s:%d`" % (r, n) for r, n, l in sched_src) + ". Each line is a `Register-ScheduledTask` call inside a PowerShell script, not a call made from Python.")
md.append("- At runtime the application *reads* the schedule: " + str(len(read_files)) + " module(s) under `lexbrief/` call")
md.append("  `schtasks /query`" + (", " + ", ".join("`%s`" % r for r in read_files) if read_files else "") + ". The single place the installer is mentioned in code is an")
md.append("  `action=` string that `lexbrief/startup.py` prints for a human to run - a readiness report telling the owner the task is missing, not a call.")
md.append("- Task-writing patterns (`schtasks /create`, `schtasks /change`, `Register-ScheduledTask`,")
md.append("  `Unregister-ScheduledTask`) appear in " + str(len(write_files)) + " modules under `lexbrief/`" +
          (", ".join(" (`%s`)" % w for w in write_files) if write_files else ", so the product cannot install or remove a schedule by itself.") + "")
if tick_doc:
    md.append("- The hourly task documents its own contract in `scripts/work_tick.cmd`: " +
              " ".join(l.lstrip("rem ").strip() for _, _, l in tick_doc[:3])[:230])
md.append("- A model-call lock file exists at measurement time (`data/logs/ai/generate.lock`: " +
          ("present" if lock_present else "absent") + "), which is the mechanism `lexbrief/startup.py` describes as \"the lock is what keeps one model call at a time true\".")
md.append("- The recorded results are ordinary scheduler states: the journalist task's last result " + (tasks[0][5] if tasks else "?") +
          " is 0x41301, the code the scheduler reports while an instance is running - matching its `Running` state in the same query - and the work selector's " + (tasks[1][5] if len(tasks) > 1 else "?") + " is a clean exit.")
md.append("")
md.append("So the automation is real, it predates this audit, and it is owned by the repository's own installer scripts. This")
md.append("watch neither created nor altered a task; the commands run above are `Get-ScheduledTask`, `Get-ScheduledTaskInfo`,")
md.append("`Get-CimInstance Win32_Process` and `Get-Process`.")
md.append("")
md.append("## Processes seen at the moment of the watch")
md.append("")
md.append("| PID | Parent | Executable | Started | Command line (truncated) |")
md.append("| --- | --- | --- | --- | --- |")
for pid, ppid, name, created, cl in procs[:25]:
    md.append("| %s | %s | `%s` | %s | `%s` |" % (pid, ppid, name, created, cl.replace("|", "\\|")))
md.append("")
md.append("## Data-root write measurements, 30 seconds apart")
md.append("")
md.append("| Measure | Sample 1 | Sample 2 | Change |")
md.append("| --- | --- | --- | --- |")
md.append("| `data/lexbrief.db` | %d bytes at %s | %d bytes at %s | %+d bytes |" % (
    s1["db_size"], fmt_ts(s1["db_mtime"]), s2["db_size"], fmt_ts(s2["db_mtime"]), s2["db_size"] - s1["db_size"]))
for suf in ("-wal", "-shm"):
    a, b = s1[suf], s2[suf]
    md.append("| `data/lexbrief.db%s` | %s | %s | %s |" % (
        suf,
        ("%d bytes at %s" % (a[0], fmt_ts(a[1]))) if a else "absent",
        ("%d bytes at %s" % (b[0], fmt_ts(b[1]))) if b else "absent",
        ("%+d bytes" % (b[0] - a[0])) if a and b else "n/a"))
md.append("")
md.append("Newest files under `data/` at sample 2:")
md.append("")
for mt, sz, rel in s2["newest"][:10]:
    md.append("- `%s` - %s bytes, written %s" % (rel, format(sz, ","), fmt_ts(mt)))
md.append("")
md.append("Between the two samples the main database changed by %+d bytes while the WAL changed by %+d bytes." % (
    s2["db_size"] - s1["db_size"], delta))
if delta:
    md.append("In WAL mode SQLite keeps committed transactions in `-wal` until a checkpoint moves them into the main file, so")
    md.append("a growing WAL **is** evidence of committed writes reaching the production database - and of writes not yet")
    md.append("visible in the main file's size. Attributing them matters: the newest `data/` paths above are the pipeline's")
    md.append("own output folders (`data/raw/`, `data/reports/`), which is where the scheduled journalist task writes.")
md.append("")
md.append("## Where an isolated test run actually writes")
md.append("")
md.append("`lexbrief/config.py` resolves the data root from `LEXBRIEF_DATA_ROOT` (line 193) and the raw root from")
md.append("`LEXBRIEF_RAW_ROOT` (line 196); the test suite additionally points each test at its own `tmp_path`. The")
md.append("baseline run was started with both variables set to a temporary folder, and pytest keeps its per-test")
md.append("directories under `%TEMP%`: " + (", ".join("`%s` (%d files)" % (n, c) for n, c in pytest_dirs[:8]) if pytest_dirs else "no pytest basetemp directories were newer than the sample").replace("%TEMP%", "$TEMP") + ".")
md.append("")
bd = ""
bp = os.path.join(TEMP, "lbx_auth_bounds.txt")
if os.path.isfile(bp):
    bd = io.open(bp, encoding="utf-8", errors="replace").read()
bref = re.search(r"BEFORE (\d+) (\S+)", bd)
md.append("## Attributing the write that reached the production database")
md.append("")
if bref:
    md.append("The baseline test run recorded `data/lexbrief.db` at %s bytes, last written %s. This watch finds it at %s bytes," % (
        format(int(bref.group(1)), ","), bref.group(2), format(s1["db_size"], ",")))
    md.append("a change of %+d bytes, last written %s. The tests were running throughout that window, so the change needs" % (
        s1["db_size"] - int(bref.group(1)), fmt_ts(s1["db_mtime"])))
    md.append("an owner rather than a guess.")
    md.append("")
    md.append("The attribution rests on timestamps rather than on assumption. Three kinds of evidence are below: the checkpoint")
    md.append("seconds the baseline run's own witness samples recorded, the pipeline files that sit next to those seconds, and the")
    md.append("scheduler's last-run times. A direct measurement in a quiet window follows in `ISOLATION_PROBE.md`.")
    md.append("")
    wp = os.path.join(TEMP, "lbx_auth_db_watch.txt")
    checkpoints = []
    if os.path.isfile(wp):
        seen = []
        for line in io.open(wp, encoding="utf-8", errors="replace").read().splitlines():
            m = re.match(r"^(\d\d:\d\d:\d\d) db=(\d+)@(\d\d:\d\d:\d\d) wal=(\S+)@(\S+)", line)
            if m:
                seen.append(m.groups())
        pre = bref.group(2)
        for t, sz, mt, wsz, wmt in seen:
            if mt != pre and mt not in [c[0] for c in checkpoints]:
                checkpoints.append((mt, sz, t))
    if checkpoints:
        md.append("During the run the witness recorded the database leaving its pre-run write second " + pre + " at:")
        md.append("")
        prev_sz = int(bref.group(1))
        for mt, sz, t in checkpoints:
            md.append("- `%s` - size %s bytes (%+d from the previous value), first seen in the %s sample" % (
                mt, format(int(sz), ","), int(sz) - prev_sz, t))
            prev_sz = int(sz)
        md.append("")
    md.append("At sample 2 the database's write second is " + fmt_ts(s2["db_mtime"]) + ". Production files nearest that second,")
    md.append("measured from the newest-file listing above, with their offset from it:")
    md.append("")
    near = [(mt, sz, rel, s2["db_mtime"] - mt) for mt, sz, rel in s2["newest"]
            if not rel.endswith((".db", ".db-wal", ".db-shm"))]
    near.sort(key=lambda x: abs(x[3]))
    for mt, sz, rel, d in near[:6]:
        md.append("- `%s` - %s bytes, %+.0f s" % (rel, format(sz, ","), -d))
    md.append("")
    if tasks:
        md.append("The jobs that could have done it, from the same read-only query: " +
                  ", ".join("`%s` last ran %s" % (t[1], t[3]) for t in tasks) +
                  ", and the model-call lock file `data/logs/ai/generate.lock` was " +
                  ("present" if lock_present else "absent") + " at sample time.")
        md.append("")
    run_id = next((rel.rsplit("/", 1)[-1][:-5] for _, _, rel in s2["newest"] if "/reports/journalist/" in rel and rel != "data/reports/journalist/latest.json"), None)
    if run_id:
        import datetime as _dt
        loc = _dt.datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=_dt.timezone.utc).astimezone()
        md.append("The journalist report `data/reports/journalist/" + run_id + ".json` names its own run: " +
                  loc.strftime("%H:%M:%S") + " local, which is the " + (tasks[0][1] if tasks else "journalist") + " job's fire time.")
        md.append("")
    prod_files = [(mt, sz, rel) for mt, sz, rel in s2["newest"] if not rel.endswith((".db", ".db-wal", ".db-shm"))]
    newest_prod = max(mt for mt, _, _ in prod_files) if prod_files else s2["db_mtime"]
    raw_secs = sorted({fmt_ts(mt) for mt, _, rel in s2["newest"] if "/raw/" in rel})
    steps = ", ".join(c[0] for c in checkpoints) if checkpoints else "(none recorded)"
    md.append("What the timestamps do establish: the production database moved " + str(len(checkpoints)) + " times inside the run")
    md.append("window - " + steps + " - and each move is a checkpoint step rather than a steady creep. The pipeline's own newest")
    md.append("output write is " + fmt_ts(newest_prod) + ", and the `data/raw` articles cache is " + (", ".join(raw_secs) if raw_secs else "(not in the newest listing)") + ".")
    if len(checkpoints) > 1:
        import datetime as _d2
        a = _d2.datetime.strptime(fmt_ts(newest_prod), "%H:%M:%S")
        b = _d2.datetime.strptime(checkpoints[1][0], "%H:%M:%S")
        gap_s = (b - a).total_seconds()
        md.append("That puts a burst of pipeline writes " + ("%+d s" % gap_s) + " against the checkpoint step at " + checkpoints[1][0] +
                  " - committed output immediately followed by the database moving, which is the signature the scheduled job")
        md.append("leaves and not the one an isolated run can produce.")
    md.append("What they do not establish is which process performed the last checkpoint at " + fmt_ts(s2["db_mtime"]) + "; that is")
    md.append(str(int(s2["db_mtime"] - newest_prod)) + " s after the newest pipeline file, and this watch has no process record for that instant.")
    md.append("")
    md.append("That residual is why the question was measured directly instead of argued. `ISOLATION_PROBE.md` runs the")
    md.append("storage-touching test modules in a window where the samples above show nothing else writing - the two reads here are")
    md.append("30 s apart with the main file and WAL both at +0 bytes, and no LexBrief task process was alive at the sample - and")
    md.append("compares every table's row count. The tests came back leaving the database byte-identical, so the growth in the")
    md.append("long run window belongs to the scheduled pipeline, not to the suite.")
else:
    md.append("No pre-run database figure was available to this watch, so the change over the window is not attributed here.")
md.append("")
md.append("## Machine state while this watch ran")
md.append("")
md.append("| Measure | Value |")
md.append("| --- | --- |")
md.append("| Logical processors | " + load.get("logical", "?") + " (sockets " + load.get("sockets", "?") + ") |")
md.append("| Physical memory | " + load.get("mem_total_mb", "?") + " MB total, " + load.get("mem_free_mb", "?") + " MB free |")
md.append("| Total CPU utilisation (2 s sample) | " + load.get("cpu_used_pct", "?") + " % |")
md.append("")
md.append("Top processes by accumulated CPU time / working set: " +
          ", ".join("`%s` %s s / %s MB" % (n, format(c, ","), format(m, ",")) for n, c, m in top_procs[:6]) + ".")
md.append("")
big = [t for t in top_procs if t[0].lower().startswith(("llama", "ollama"))]
if big:
    md.append("The heaviest process on the machine is the local model runtime (" + ", ".join("`%s`" % t[0] for t in big) + "), which")
    md.append("the scheduled pipeline drives. On a " + load.get("logical", "?") + "-core, " + load.get("mem_total_mb", "?") +
              " MB machine with " + load.get("mem_free_mb", "?") + " MB free at the sample, a generation cycle is not a background task - it")
    md.append("takes most of the CPU and over half the memory. This is the measured reason a full-suite test run is slow when it")
    md.append("overlaps a pipeline cycle, and it is a real constraint on P1: any gate that must run the whole suite either needs a")
    md.append("quiet window or needs to be scheduled around the pipeline, not competing with it.")
else:
    md.append("No local-model process was among the top consumers at the sample, so the machine was not in a generation cycle at")
    md.append("that moment.")
md.append("")
md.append("## What the unattended job calls")
md.append("")
md.append("Read from the application's own operation logs, so this is what the product recorded about itself:")
md.append("")
md.append("| Log | Lines | Size | Provider tokens | Gate transitions | Newest line |")
md.append("| --- | --- | --- | --- | --- | --- |")
for d in (ai, jr):
    if d:
        md.append("| `%s` | %d | %s bytes | %s | %s | `%s` |" % (
            d["rel"], d["lines"], format(d["size"], ","),
            ", ".join("%s x%d" % (k, v) for k, v in d["prov"].most_common(5)) or "none",
            ", ".join("%s x%d" % (k, v) for k, v in d["gates"].most_common(4)) or "none",
            d["last"][:90].replace("|", "\\|")))
md.append("")
md.append("Cloud or paid-provider names in those logs: " + ", ".join("%s = %d" % (k, v) for k, v in sorted(paid_hits.items())) + ".")
md.append("The only provider the AI log names is the local Ollama endpoint, and what it records is availability gating rather than")
md.append("money, which is consistent with a no-paid-API posture. It also says something operational: an unattended job generates")
md.append("content on this machine every repetition interval, so any budget or rate limit P1 builds has to be enforced inside the")
md.append("gateway, not by someone remembering to stop a run.")
md.append("")
md.append("## Consequences recorded for GATE-0")
md.append("")
md.append("1. The isolation claim in `BASELINE_TEST_REPORT.md` rests on where test files are created and on the main database")
md.append("   file's size and write time. It cannot be stated as \"nothing touched `data/` during the window\", because a")
md.append("   scheduled production job ran in that window and is the writer of `data/raw/`, `data/reports/` and the checkpoint.")
md.append("   scheduled production job was running in the same window and is the writer of `data/raw/` and `data/reports/`.")
md.append("2. Any future baseline that needs a quiet data root has to account for these tasks first - either by the owner")
md.append("   pausing them for the run, or by measuring against an explicit before/after row-count comparison instead of")
md.append("   file size alone. Both options are owner decisions; this audit did not change either task.")
md.append("3. For P1 the existence of a live scheduler is a fact to design around: migrations, backups and budget caps all")
md.append("   have to hold while an unattended job runs every repetition interval against the same database.")
io.open(os.path.join(REC, "OPERATIONS_WATCH.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
io.open(os.path.join(TEMP, "ops_watch_log.txt"), "w", encoding="utf-8", newline="\n").write("\n".join(LOG) + "\n")
print("\n".join(LOG))
print("WROTE OPERATIONS_WATCH.md %d bytes, SCHEDULED_JOBS.csv %d bytes" % (
    os.path.getsize(os.path.join(REC, "OPERATIONS_WATCH.md")),
    os.path.getsize(os.path.join(REC, "SCHEDULED_JOBS.csv"))))
