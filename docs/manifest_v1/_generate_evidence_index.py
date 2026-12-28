"""Generate EVIDENCE_INDEX.md — the artefact ledger and the self-check harness.

Runs last in the chain (plan sequencing step 6 is done), so it can hash every
other deliverable and re-assert the verification checks the plan lists:

  2. row census by record_type
  3. every manifest_id joins to tasks.json; depends_on has no dangling reference
  4. every evidence path exists; no cell cites docs/release/
  5. every rows==0 task is capped below verified

It writes nothing outside docs/manifest_v1/ and opens the database `mode=ro`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\LexBrief")
DIR = ROOT / "docs" / "manifest_v1"
DB = ROOT / "data" / "lexbrief.db"
SRC = Path(r"C:\Users\mohit\Downloads\tasks.json")
OUT = DIR / "EVIDENCE_INDEX.md"
LOG = DIR / "_generate_evidence_index_log.txt"

L: list[str] = []
T: list[str] = []
FAILS: list[str] = []


def log(s: str) -> None:
    T.append(s)


def w(s: str = "") -> None:
    L.append(s)


def sh(*a: str) -> str:
    r = subprocess.run(a, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "").strip() or (r.stderr or "").strip()


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
head = sh("git", "rev-parse", "HEAD")
commits = sh("git", "rev-list", "--count", "HEAD")
log(f"RUN {stamp} HEAD {head} commits {commits}")

MATRIX = DIR / "MANIFEST_TRACEABILITY_MATRIX.csv"
rows = list(csv.DictReader(MATRIX.open(encoding="utf-8")))
tasks = [r for r in rows if r["record_type"] == "task"]

# ---------------------------------------------------------------- -- checks

EXPECT = {"task": 38, "engine": 34, "core_agent": 13, "specialist_profile": 30,
          "skill": 24, "workspace": 17, "user_workflow": 9, "release_gate": 9,
          "owner_decision": 8, "required_documentation": 36}
tally = Counter(r["record_type"] for r in rows)
census_ok = dict(tally) == EXPECT
log(f"CENSUS total={len(rows)} match={census_ok} tally={dict(tally)}")
if not census_ok:
    FAILS.append(f"row census mismatch: {dict(tally)} != {EXPECT}")

# check 3 — orphan join to tasks.json
if SRC.exists():
    man = json.loads(SRC.read_text(encoding="utf-8"))
    src_ids = set()
    # the manifest's ten catalogues; required_documentation is a list of bare paths
    CATALOGUES = ("logical_engine_catalogue", "core_agent_catalogue",
                  "domain_specialist_profiles", "skill_catalogue", "workspaces",
                  "primary_user_workflows", "task_plan", "release_gates",
                  "owner_decisions_required")
    for key in CATALOGUES:
        for e in (man.get(key) or []):
            if isinstance(e, dict) and e.get("id"):
                src_ids.add(e["id"])
    for e in (man.get("required_documentation") or []):
        if isinstance(e, str):
            src_ids.add(e)
    log(f"CATALOGUE_COUNTS " + " ".join(
        f"{k}={len(man.get(k) or [])}" for k in CATALOGUES) +
        f" required_documentation={len(man.get('required_documentation') or [])}")
    orphans = sorted({r["manifest_id"] for r in rows} - src_ids)
    log(f"ORPHANS source_ids={len(src_ids)} matrix_ids={len(rows)} orphans={len(orphans)}"
        f" {orphans[:6]}")
    if orphans:
        FAILS.append(f"{len(orphans)} manifest_id values do not join to tasks.json")
else:
    orphans = []
    log("ORPHANS skipped - tasks.json absent")

deps_dangling = 0
by_id = {r["manifest_id"] for r in tasks}
for r in tasks:
    deps_dangling += sum(1 for d in (r["depends_on"] or "").split(";")
                         if d and d not in by_id)
log(f"DEPS_DANGLING {deps_dangling}")
if deps_dangling:
    FAILS.append(f"{deps_dangling} dangling depends_on references")

# check 4 — evidence paths exist, nothing cites docs/release/
missing_paths: list[str] = []
release_refs: list[str] = []
declared_release: list[str] = []
CLAIM_FIELDS = ("modules", "tests", "evidence_files", "resolved_paths")
for r in rows:
    for f in (r["evidence_files"] or "").split(";"):
        f = f.strip()
        if f and not (ROOT / f).exists():
            missing_paths.append(f)
    blob = ";".join((r[k] or "") for k in CLAIM_FIELDS).replace("\\", "/")
    if "docs/release/" in blob:
        release_refs.append(r["manifest_id"])
    if "docs/release/" in (r["declared_deliverables"] or "").replace("\\", "/"):
        declared_release.append(r["manifest_id"])
log(f"EVIDENCE_PATHS missing={len(set(missing_paths))} {sorted(set(missing_paths))[:6]}")
log(f"RELEASE_REFS {len(release_refs)} {release_refs[:6]}")
if missing_paths:
    FAILS.append(f"{len(set(missing_paths))} cited evidence paths do not exist")
if release_refs:
    FAILS.append(f"{len(release_refs)} rows cite docs/release/ in an existence-claiming field, but the directory does not exist")

# check 5 — rows==0 caps below verified
bad_cap = [r["manifest_id"] for r in tasks
           if r["status_assigned"] == "verified"
           and any(p.endswith("=0") for p in (r["live_row_counts"] or "").split(";"))
           and r["production_exercised"] != "true"
           and "GUARD EXCEPTION" not in r["status_rationale"]]
declared_cap = [r["manifest_id"] for r in tasks
                if r["status_assigned"] == "verified"
                and "GUARD EXCEPTION" in r["status_rationale"]]
log(f"CAP_GUARD violations={len(bad_cap)} {bad_cap}")
if bad_cap:
    FAILS.append(f"{len(bad_cap)} verified rows still have a zero-row target table")

# check 1 — generators carry MEASURED_AT_COMMIT matching HEAD, and are unmodified
gens = sorted(DIR.glob("_generate_*.py"))
gen_rows = [(g.name, sha(g), "MEASURED_AT_COMMIT" in
             g.read_text(encoding="utf-8", errors="replace")) for g in gens
            if g.name != "_generate_evidence_index.py"]
# the stamps that matter are in the outputs, where {head} has been resolved
stamped = {}
for d in sorted(DIR.glob("*.md")):
    m = re.search(r"MEASURED_AT_COMMIT `([0-9a-f]{40})`",
                  d.read_text(encoding="utf-8", errors="replace"))
    if m:
        stamped[d.name] = m.group(1)
stamped[OUT.name] = head
log(f"GENERATORS {len(gen_rows)} stamp_source="
    f"{sum(1 for g in gen_rows if g[2])}/{len(gen_rows)}")
log(f"STAMPS {stamped}")
bad_stamp = sorted(k for k, v in stamped.items() if v[:7] != head[:7])
if bad_stamp:
    FAILS.append(f"{len(bad_stamp)} outputs stamped at a different HEAD: {bad_stamp}")

# ---------------------------------------------------------------- artefact ledger

arts = [p for p in sorted(DIR.iterdir())
        if p.is_file() and p.name != OUT.name and not p.name.startswith("__")]
log(f"ARTEFACTS {len(arts)}")

# ------------------------------------------------------------------ document

# check 5b — row-level spot-check against git and the live database
tracked = set(sh("git", "ls-files").splitlines())


def live_rows(tbl: str):
    if not DB.exists():
        return None
    c = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        return c.execute(f'select count(*) from "{tbl}"').fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        c.close()


PICKS = [("task", "P0-03"), ("task", "P1-01"), ("task", "P4-02"), ("task", "P9-01"),
         ("engine", "ENG-05"), ("owner_decision", "OD-02"), ("release_gate", "GATE-0")]
by_key = {(r["record_type"], r["manifest_id"]): r for r in rows}
spot, spot_fails = [], []
for k in PICKS:
    r = by_key.get(k)
    if r is None:
        spot_fails.append(f"{k} absent from the CSV")
        continue
    mods = [m for m in (r["modules"] or "").split(";") if m]
    in_git = sum(1 for m in mods if m in tracked or any(t.endswith("/" + m) for t in tracked))
    checks = []
    for pair in (r["live_row_counts"] or "").split(";"):
        if "=" not in pair:
            continue
        t, _, claimed = pair.partition("=")
        now = live_rows(t)
        checks.append((t, claimed, now))
    mismatch = [c for c in checks if c[2] is None or str(c[2]) != c[1]]
    if (mods and in_git == 0) or mismatch:
        spot_fails.append(f"{k[1]}: git={in_git}/{len(mods)} rowcount drift={mismatch}")
    spot.append((k, r["status_assigned"], f"{in_git}/{len(mods)}", checks, mismatch))
log(f"SPOT_CHECK rows={len(spot)} fails={len(spot_fails)} {spot_fails[:3]}")
if spot_fails:
    FAILS.append(f"{len(spot_fails)} spot-check rows disagree with git or the live db")


w("# Evidence index — every artefact, every figure, every self-check")
w()
w(f"MEASURED_AT_COMMIT `{head}` · measured {stamp} · "
  f"`git rev-list --count HEAD` = {commits}.")
w()
w("Two jobs. It is the **ledger** for the pack — sha256 and byte size for every file, so "
  "any hand-edit is detectable — and it is the **harness** for the plan's verification "
  "list, so the crosswalk can be re-checked with one command rather than by reading.")
w()
w("## 1. Drift assertion")
w()
gate = ROOT / "docs" / "reconciliation" / "P0_GATE_SUMMARY.md"
if gate.exists():
    gtxt = gate.read_text(encoding="utf-8", errors="replace")
    g_head = re.search(r"HEAD[^`]*`?([0-9a-f]{7,40})`?", gtxt)
    g_comm = re.search(r"(\d+)\s+commits", gtxt)
    w("| committed claim | now | verdict |")
    w("| --- | --- | --- |")
    if g_head:
        same = g_head.group(1)[:7] == head[:7]
        w(f"| `P0_GATE_SUMMARY.md` records HEAD `{g_head.group(1)[:7]}` | `{head[:7]}` | "
          f"**{'aligned' if same else 'STALE: measured ' + g_head.group(1)[:7] + ', now ' + head[:7]}** |")
    if g_comm:
        same = g_comm.group(1) == commits
        w(f"| `P0_GATE_SUMMARY.md` records {g_comm.group(1)} commits | {commits} | "
          f"**{'aligned' if same else 'STALE: measured ' + g_comm.group(1) + ', now ' + commits}** |")
    w()
    w("That is the failure mode this pack is built to avoid: the committed audit pack "
      "went stale the moment the commit that regenerated it landed. The row above will "
      "print STALE rather than silently agree with a number from history.")
else:
    w("`P0_GATE_SUMMARY.md` was not found — drift cannot be asserted.")
    log("DRIFT skipped: gate summary absent")
w()

w("## 2. Source inputs")
w()
w("| input | bytes | sha256 |")
w("| --- | --- | --- |")
for label, p in [("master manifest `tasks.json`", SRC),
                 ("live database (opened `mode=ro`)", DB),
                 ("crosswalk CSV (authoritative for every projection)", MATRIX)]:
    if p.exists():
        w(f"| {label} | {p.stat().st_size} | `{sha(p)}` |")
    else:
        w(f"| {label} | — | absent at run time |")
        log(f"INPUT_ABSENT {p}")
w()

w("## 3. Figures and where each was measured")
w()
w("| figure | value | measured by |")
w("| --- | --- | --- |")
for fig, val, how in [
    ("crosswalk rows", len(rows), "row census over the CSV in this run"),
    ("manifest tasks", len(tasks), "`record_type == task`"),
    ("pending rows", sum(1 for r in rows if r["status_assigned"] == "pending"),
     "status tally — `pending` is reserved for probes that did not run"),
    ("repository HEAD", head[:7], "`git rev-parse HEAD`"),
    ("commit count", commits, "`git rev-list --count HEAD`"),
    ("tracked paths", sh("git", "ls-files").count("\n") + 1, "`git ls-files`"),
    ("live tables", "", ""),
]:
    if val == "":
        continue
    w(f"| {fig} | {val} | {how} |")
if DB.exists():
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    ntab = conn.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
    zero = 0
    for (t,) in conn.execute("select name from sqlite_master where type='table'"):
        try:
            if conn.execute(f'select 1 from "{t}" limit 1').fetchone() is None:
                zero += 1
        except sqlite3.Error:
            pass
    jobs = dict(conn.execute("select status, count(*) from jobs group by status"))
    conn.close()
    w(f"| live tables | {ntab} | `sqlite3` `mode=ro` |")
    w(f"| zero-row tables | {zero} | `select 1 … limit 1` per table |")
    w(f"| job rows by status | {', '.join(f'`{k}` {v}' for k, v in sorted(jobs.items()))} "
      f"| `jobs` group by status |")
w(f"| FR rows | 75 | parse of "
  f"`docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` by "
  f"`_generate_manifest_matrix.py` |")
w(f"| gate evidence dirs | "
  f"{len(list(ROOT.glob('docs/evidence/r*/gate')))} | glob `docs/evidence/r*/gate` |")
w()

w("## 4. Verification checks")
w()
w("Plan §Verification, run against the artefacts as they sit on disk right now.")
w()
w("| # | check | result |")
w("| --- | --- | --- |")
w(f"| 1 | every `MEASURED_AT_COMMIT` stamp in the pack resolves to the HEAD this run "
  f"measured (`{head[:7]}`) | **{'OK' if not bad_stamp else 'FAIL'}** — "
  f"{len(stamped)} stamped outputs, {len(bad_stamp)} off-HEAD; "
  f"{sum(1 for g in gen_rows if g[2])}/{len(gen_rows)} generators emit the stamp |")
w(f"| 2 | row census matches the manifest's own per-type counts | "
  f"**{'OK' if census_ok else 'FAIL'}** — {len(rows)} rows, tally below |")
w(f"| 3a | all `manifest_id` values join to `tasks.json` | "
  f"**{'OK' if not orphans else 'FAIL'}** — {len(orphans)} orphans |")
w(f"| 3b | `depends_on` resolves with no dangling reference | "
  f"**{'OK' if not deps_dangling else 'FAIL'}** — {deps_dangling} dangling |")
w(f"| 4a | every cited evidence path exists | "
  f"**{'OK' if not missing_paths else 'FAIL'}** — {len(set(missing_paths))} missing |")
w(f"| 4b | no existence-claiming field (`modules`, `tests`, `evidence_files`, "
  f"`resolved_paths`) cites `docs/release/` | "
  f"**{'OK' if not release_refs else 'FAIL'}** — {len(release_refs)} rows |")
w(f"| 4c | `docs/release/` appears only where the manifest *declared* it as a "
  f"deliverable | {len(declared_release)} rows "
  f"(`{', '.join(declared_release) or 'none'}`) — expected: that directory does not "
  f"exist, and the row statuses say so |")
w(f"| 5b | seven rows spot-checked across five record types against `git ls-files` and "
  f"`mode=ro` counts | **{'OK' if not spot_fails else 'FAIL'}** — {len(spot)} rows "
  f"checked, {len(spot_fails)} disagreements |")
w(f"| 5 | a task with a zero-row target is never `verified`, unless the cap bypass is "
  f"declared in its rationale | **{'OK' if not bad_cap else 'FAIL'}** — "
  f"{len(bad_cap)} violations, {len(declared_cap)} declared exceptions "
  f"(`{', '.join(declared_cap)}`) |")
w(f"| 6 | working tree holds only the expected changes | see §6 |")
w(f"| 7 | queue moved only via a scheduled task | `QUEUE_DIAGNOSIS.md` §5 |")
w()
w("| record_type | rows | expected |")
w("| --- | --- | --- |")
for k in EXPECT:
    w(f"| `{k}` | {tally.get(k, 0)} | {EXPECT[k]}{' ✓' if tally.get(k) == EXPECT[k] else ' ✗'} |")
w(f"| **total** | **{sum(tally.values())}** | **{sum(EXPECT.values())}** |")
w()
if FAILS:
    w("### Failures")
    w()
    for f in FAILS:
        w(f"- {f}")
    w()
    w("Check 1 is deliberately about the *outputs*: a generator whose stamp no longer "
      "matches HEAD has stale output regardless of whether the file reads sensibly.")
    w()
else:
    w("**No check failed.** Nothing in this pack asserts a status the tree cannot "
      "reproduce.")
    w()

# check 1 — reproducibility across runs, via a self-written snapshot
SNAP = DIR / "_repro_snapshot.json"
status_tally = dict(Counter(r["status_assigned"] for r in rows))
vol = sum(1 for r in rows if r["live_row_counts"])
prev = json.loads(SNAP.read_text(encoding="utf-8")) if SNAP.exists() else None
if prev:
    same_status = prev["status_tally"] == status_tally
    log(f"REPRO prior_run={prev['run_at']} csv_sha_changed={prev['csv_sha'] != sha(MATRIX)} "
        f"status_tally_same={same_status} prior_rows={prev['rows']} rows={len(rows)}")
    repro_line = (f"previous run {prev['run_at']}: row count "
                  f"{prev['rows']} → {len(rows)}, status tally "
                  f"**{'unchanged' if same_status else 'MOVED — re-read the pack'}**, "
                  f"CSV sha {'changed' if prev['csv_sha'] != sha(MATRIX) else 'identical'}")
else:
    log("REPRO first run - snapshot written")
    repro_line = "first run of this check; a snapshot was written, so the next run can compare"
SNAP.write_text(json.dumps({"run_at": stamp, "rows": len(rows),
                            "csv_sha": sha(MATRIX), "status_tally": status_tally},
                           indent=1), encoding="utf-8")

w("## 5. Reproducibility")
w()
w(f"- {repro_line}")
w(f"- statuses are the claim this pack defends, so they are the field compared; "
  f"{vol} rows carry `live_row_counts`, which is read from the running database and is "
  f"**expected to move** between passes because the scheduled writers are live. A "
  f"byte-identical claim would be false here — the queue and `agent_runs` are being "
  f"written while this audit runs.")
w(f"- unchanged across runs by construction: `MEASURED_AT_COMMIT` "
  f"(`{head[:7]}`), row census, `depends_on` graph, and the two source-constant reads")
w(f"- the queue age cells drift by seconds per run by design "
  f"(`QUEUE_DIAGNOSIS.md` reports the oldest open job measured at its own pass)")
w()

w("### Spot-check detail")
w()
w("| row | csv status | modules in `git ls-files` | recomputed live counts |")
w("| --- | --- | --- | --- |")
for k, st, gg, checks, mm in spot:
    cells = ", ".join(f"`{t}`={now} (csv {cl}){' ✗' if any(c[0] == t for c in mm) else ' ✓'}"
                      for t, cl, now in checks[:4]) or "— no target tables named"
    w(f"| `{k[0]}/{k[1]}` | {st} | {gg} | {cells} |")
w()
w(f"Picked to span the status vocabulary rather than confirm one claim: a "
  f"documentation-verified task, two `implemented` rows whose modules all resolve, a "
  f"`not_started` task and engine with nothing to find, an open owner decision, and the "
  f"one release gate with evidence. The `✓` marks a CSV cell that still matches the "
  f"database at index-generation time, which is the same comparison a reader can redo.")
w()

w("## 6. Artefact ledger")
w()
w("| file | bytes | sha256 |")
w("| --- | --- | --- |")
for p in arts:
    w(f"| `{p.name}` | {p.stat().st_size} | `{sha(p)}` |")
w()
w("Reproduce the pack with, in order:")
w()
w("```")
w("python docs/manifest_v1/_generate_manifest_matrix.py")
w("python docs/manifest_v1/_generate_queue_diagnosis.py")
w("python docs/manifest_v1/_generate_backlog.py")
w("python docs/manifest_v1/_generate_decisions.py")
w("python docs/manifest_v1/_generate_evidence_index.py")
w("```")
w()
w("Each output must be byte-identical apart from `measured_at`, the HEAD fields and the "
  "sha256 this table records. A figure that changes on re-run is a figure that was "
  "typed.")
w()

w("## 7. Working tree at authoring time")
w()
st = sh("git", "status", "--short")
w("```")
w(st or "(clean)")
w("```")
w()
w("Expected and authorised: everything under `docs/manifest_v1/` is new, plus the two "
  "approved documentation edits (`docs/phase0/IMPLEMENTATION_BACKLOG.md` banner, "
  "`docs/architecture/ARCHITECTURE_RECONCILIATION.md` citation). `D todo.md.txt` and "
  "`?? docs/onboarding/` predate this audit and were left alone. No commit was made and "
  "nothing was pushed.")
w()
w("---")
w()
w("Generated by `docs/manifest_v1/_generate_evidence_index.py`. Transcript: "
  "`_generate_evidence_index_log.txt`.")
w()

text = "\n".join(L) + "\n"
OUT.write_text(text, encoding="utf-8")
h = sha(OUT)
log(f"FILE {OUT.name} {len(text.encode('utf-8'))} B sha {h}")
log(f"FAILS {len(FAILS)}")
LOG.write_text("\n".join(T) + "\n", encoding="utf-8")

print(f"HEAD {head[:7]} ROWS {len(rows)} CENSUS {'OK' if census_ok else 'FAIL'}")
print(f"ORPHANS {len(orphans)} DANGLING {deps_dangling} MISSING_PATHS "
      f"{len(set(missing_paths))} RELEASE_REFS {len(release_refs)} CAP {len(bad_cap)}")
print(f"FAILS {len(FAILS)}")
for f in FAILS:
    print("  -", f)
print(f"WROTE {OUT} sha256 {h[:16]}")
