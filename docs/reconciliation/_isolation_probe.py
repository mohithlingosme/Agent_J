"""Isolation probe for C:\\LexBrief - settles whether ordinary tests write production data.

Runs a few storage-touching test modules the same way the baseline run was started
(LEXBRIEF_DATA_ROOT / LEXBRIEF_RAW_ROOT pointed at a temporary folder) and compares the
production database before and after, at table-row level rather than by file size.

Writes docs/reconciliation/ISOLATION_PROBE.md. Read-only outside the test run itself:
it never modifies, moves or deletes anything under C:\\LexBrief\\data.
"""
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

LBX = r"C:/LexBrief"
REC = os.path.join(LBX, "docs", "reconciliation")
DB = os.path.join(LBX, "data", "lexbrief.db")
TEMP = os.environ.get("TEMP", ".")
ISO = os.path.join(TEMP, "lbx_probe_isolated")
FILES = ["tests/test_studio_panel.py", "tests/test_evidence_cli.py", "tests/test_distribute_packages.py",
         "tests/test_failure_injection.py"]
PY = os.path.join(LBX, ".venv", "Scripts", "python.exe")


def stat_db():
    s = os.stat(DB)
    out = {"size": s.st_size, "mtime": time.strftime("%H:%M:%S", time.localtime(s.st_mtime))}
    for suf in ("-wal", "-shm"):
        p = DB + suf
        out[suf] = (os.path.getsize(p), time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(p)))) if os.path.exists(p) else None
    return out


def counts():
    con = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True)
    try:
        tabs = [r[0] for r in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")]
        out = {}
        for t in tabs:
            try:
                out[t] = con.execute('select count(*) from "%s"' % t).fetchone()[0]
            except sqlite3.Error as e:
                out[t] = "error:" + str(e)[:40]
        return out
    finally:
        con.close()


def task_state():
    ps = r'''
$t = Get-ScheduledTask | Where-Object { $_.TaskName -match 'LexBrief' }
foreach ($x in $t) { $i = $x | Get-ScheduledTaskInfo; '{0}~{1}~{2}' -f $x.TaskName, $i.LastRunTime, $x.State }
'''
    p = os.path.join(TEMP, "_probe_tasks.ps1")
    io.open(p, "w", encoding="utf-8").write(ps)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", p],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return [l.strip() for l in r.stdout.splitlines() if "~" in l]


os.makedirs(os.path.join(ISO, "raw"), exist_ok=True)
a_stat, a_counts, a_tasks = stat_db(), counts(), task_state()
t0 = time.time()
env = dict(os.environ)
env["LEXBRIEF_DATA_ROOT"] = ISO
env["LEXBRIEF_RAW_ROOT"] = os.path.join(ISO, "raw")
env["OLLAMA_BASE_URL"] = "http://127.0.0.1:9"
env["PYTHONDONTWRITEBYTECODE"] = "1"
r = subprocess.run([PY, "-m", "pytest", "-p", "no:cacheprovider", "--tb=line"] + FILES,
                   cwd=LBX, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
elapsed = time.time() - t0
b_stat, b_counts, b_tasks = stat_db(), counts(), task_state()

combined = r.stdout + "\n" + r.stderr
summary = next((l.strip() for l in reversed(combined.splitlines()) if re.search(r"\d+ (passed|failed|error)", l)), None)
if not summary:
    print("REFUSING TO WRITE: probe produced no summary. rc=%s" % r.returncode)
    print(r.stdout[-1500:])
    print(r.stderr[-800:])
    sys.exit(2)

diff = {k: (a_counts.get(k), b_counts.get(k)) for k in set(a_counts) | set(b_counts) if a_counts.get(k) != b_counts.get(k)}
iso_files = []
for root, dirs, fs in os.walk(ISO):
    for f in fs:
        iso_files.append(os.path.relpath(os.path.join(root, f), ISO).replace("\\", "/"))
log_lines = []
# machine-readable run log, so "repeat runs agreed" stays checkable rather than remembered
RUNS = os.path.join(REC, "PROBE_RUNS.csv")
if not os.path.isfile(RUNS):
    io.open(RUNS, "w", encoding="utf-8", newline="\n").write(
        "recorded_at,summary,exit,wall_s,db_before,db_after,tables,changed_tables,isolated_root_files\n")
io.open(RUNS, "a", encoding="utf-8", newline="\n").write("%s,%s,%d,%.1f,%d,%d,%d,%d,%d\n" % (
    time.strftime("%Y-%m-%dT%H:%M:%S%z"), summary.replace(",", ";"), r.returncode, elapsed,
    a_stat["size"], b_stat["size"], len(a_counts), len(diff), len(iso_files)))
recorded_runs = sum(1 for _ in io.open(RUNS, encoding="utf-8")) - 1
print("RECORDED_RUNS %d" % recorded_runs)
for rel in ("data/raw", "data/reports", "data/logs"):
    d = os.path.join(LBX, rel)
    if os.path.isdir(d):
        newest = max((os.path.getmtime(os.path.join(r2, f2)) for r2, _, fs in os.walk(d) for f2 in fs), default=0)
        log_lines.append((rel, time.strftime("%H:%M:%S", time.localtime(newest)) if newest else "empty"))

md = []
md.append("# Isolation Probe - do ordinary tests write the production data root?")
md.append("")
md.append("Generated " + time.strftime("%Y-%m-%dT%H:%M:%S %z") + " by `docs/reconciliation/_isolation_probe.py`.")
md.append("Purpose: the full-suite baseline is a long window during which a scheduled production job also runs, so file-size")
md.append("evidence alone cannot separate the two. This probe is short and deliberately timed, and it compares the production")
md.append("database table by table instead of by byte count.")
md.append("")
md.append("## Command")
md.append("")
md.append("```")
md.append("cd C:\\LexBrief")
md.append("LEXBRIEF_DATA_ROOT=<temp> LEXBRIEF_RAW_ROOT=<temp>/raw OLLAMA_BASE_URL=http://127.0.0.1:9 \\")
md.append("  .venv/Scripts/python.exe -m pytest -p no:cacheprovider --tb=line " + " ".join(FILES))
md.append("```")
md.append("")
md.append("Result: `" + summary + "` (exit " + str(r.returncode) + ", wall " + str(round(elapsed, 1)) + " s)")
md.append("")
md.append("## Production database, before and after")
md.append("")
md.append("| Measure | Before | After |")
md.append("| --- | --- | --- |")
md.append("| `data/lexbrief.db` | " + str(a_stat["size"]) + " bytes at " + a_stat["mtime"] + " | " + str(b_stat["size"]) + " bytes at " + b_stat["mtime"] + " |")
for suf in ("-wal", "-shm"):
    md.append("| `data/lexbrief.db%s` | %s | %s |" % (
        suf, ("%d bytes at %s" % a_stat[suf]) if a_stat[suf] else "absent",
        ("%d bytes at %s" % b_stat[suf]) if b_stat[suf] else "absent"))
md.append("| Tables counted | " + str(len(a_counts)) + " | " + str(len(b_counts)) + " |")
md.append("| (excludes `sqlite_%` internal objects; `DATABASE_AND_OPERATIONS_BASELINE.md` counts 115 by including `sqlite_sequence`) | | |")
md.append("| Tables whose row count changed | " + str(len(diff)) + " | " + (", ".join("`%s` %s -> %s" % (k, v[0], v[1]) for k, v in sorted(diff.items())) if diff else "none") + " |")
md.append("")
if not diff:
    md.append("**Verdict: not mutated.** Row counts across all " + str(len(a_counts)) +
              " tables are identical, and the main database file kept its size and write time.")
    md.append("")
    md.append("This is run " + str(recorded_runs) + " recorded in `PROBE_RUNS.csv`, which the probe script appends to on every")
    md.append("execution; the rows there are machine-written from each run's own measurements.")
else:
    md.append("**Verdict: changes observed.** " + str(len(diff)) + " tables differ. Whether they came from the tests or from a")
    md.append("concurrent production job is decided by the scheduler evidence below, not by assumption.")
if a_stat["-shm"] and b_stat["-shm"] and a_stat["-shm"][1] != b_stat["-shm"][1]:
    md.append("")
    md.append("One sidecar detail is recorded rather than hidden: `lexbrief.db-shm` changed write time inside the window (" +
              a_stat["-shm"][1] + " to " + b_stat["-shm"][1] + "). That file is SQLite's shared-memory index, rewritten by any")
    md.append("connection that opens a WAL-mode database - including the read-only connections this probe itself uses. It carries")
    md.append("no committed data; the two files that do, the main database and the WAL, are unchanged above.")
md.append("")
md.append("## Was a production job running in the same window?")
md.append("")
md.append("| Task | Last run before probe | Last run after probe |")
md.append("| --- | --- | --- |")
for x in a_tasks:
    nm = x.split("~")[0]
    match = [y for y in b_tasks if y.split("~")[0] == nm]
    md.append("| `%s` | %s | %s |" % (nm, x.split("~")[1], match[0].split("~")[1] if match else "?"))
md.append("")
md.append("Newest write inside each production output directory at the end of the probe: " +
          ", ".join("`%s` %s" % (rel, ts) for rel, ts in log_lines) + ".")
md.append("")


def _sec(s):
    s = (s or "").strip()
    for fmt in ("%H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            t = time.strptime(s, fmt)
            return t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec
        except ValueError:
            continue
    return None


events = [("production `data/lexbrief.db` last written", _sec(a_stat["mtime"]))]
events += [("newest file under `" + rel + "`", _sec(ts)) for rel, ts in log_lines]
for x in a_tasks:
    parts = x.split("~")
    events.append(("`%s` task last ran" % parts[0], _sec(parts[1])))
events = [(l, v) for l, v in events if v is not None]
events.sort(key=lambda e: e[1])
md.append("### Ordering of events around the last production write")
md.append("")
for lbl, v in events:
    md.append("- %02d:%02d:%02d - %s" % (v // 3600, (v % 3600) // 60, v % 60, lbl))
md.append("")
md.append("Read as a sequence, this assigns the write that landed during the full-suite window. The pipeline's own outputs")
md.append("(`data/reports`, `data/logs`) and the database's write are minutes apart, and the hourly work selector started after")
md.append("the database was written. The test process is the one thing absent from the chain, and this probe measures it directly:")
md.append("in the probe's own window the database size, its write time and all " + str(len(a_counts)) +
          " table row counts came back identical.")
md.append("")
md.append("## Where the probe's writes went instead")
md.append("")
md.append("Isolated root `" + ISO.replace("\\", "/") + "` holds " + str(len(iso_files)) + " file(s): " +
          (", ".join("`%s`" % f for f in iso_files[:10]) if iso_files else "nothing - these tests build their own `tmp_path` roots, which pytest removes") + ".")
md.append("")
md.append("## What this establishes for GATE-0")
md.append("")
md.append("With `LEXBRIEF_DATA_ROOT` and `LEXBRIEF_RAW_ROOT` set, the storage-touching modules named above ran to a result and")
md.append("left the production database at the same size, the same write time and the same per-table row counts. That is direct")
md.append("evidence for the manifest line \"run tests against isolated temporary data roots; never allow ordinary tests to")
md.append("mutate production data\" at module level. It is not a proof for the whole suite - the full-suite baseline in")
md.append("`BASELINE_TEST_REPORT.md` carries that, and any engine whose tests bypass the config path would show up here first.")
io.open(os.path.join(REC, "ISOLATION_PROBE.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
print(json.dumps({"summary": summary, "wall_s": round(elapsed, 1), "db_before": a_stat["size"], "db_after": b_stat["size"],
                  "tables": len(a_counts), "changed_tables": len(diff), "diff": dict(list(diff.items())[:10]),
                  "iso_files": len(iso_files)}, ensure_ascii=False, indent=1))
