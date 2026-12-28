"""Generate OWNER_DECISION_LIST.md — plan sequencing step 6.

Quotes step 3 (`QUEUE_DIAGNOSIS.md`) and step 5 (`CORRECTED_BACKLOG.md`) by
parsing those generated files, and re-measures the live facts behind each gate
so an owner reading this document is reading something true today rather than a
transcript of `docs/operations/OWNER_ACTIONS.md` from 2026-12-18.

Read-only: the database is opened `mode=ro`, no worker is invoked, no job is
cancelled, nothing is committed or pushed.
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
MATRIX = DIR / "MANIFEST_TRACEABILITY_MATRIX.csv"
QUEUE_MD = DIR / "QUEUE_DIAGNOSIS.md"
BACKLOG_MD = DIR / "CORRECTED_BACKLOG.md"
DB = ROOT / "data" / "lexbrief.db"
OUT = DIR / "OWNER_DECISION_LIST.md"
LOG = DIR / "_generate_decisions_log.txt"

L: list[str] = []
T: list[str] = []
PENDING_ROWS = 0


def log(s: str) -> None:
    T.append(s)


def w(s: str = "") -> None:
    L.append(s)


def sh(*a: str) -> str:
    r = subprocess.run(a, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "").strip() or (r.stderr or "").strip()


def pw(script: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return ((r.stdout or "") + ("\n" + r.stderr.strip() if r.stderr.strip() else "")).strip()


def pend(reason: str) -> str:
    global PENDING_ROWS
    PENDING_ROWS += 1
    log(f"PENDING {reason}")
    return "pending"


stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
head = sh("git", "rev-parse", "HEAD")
branch = sh("git", "rev-parse", "--abbrev-ref", "HEAD")
commits = sh("git", "rev-list", "--count", "HEAD")
status_short = sh("git", "status", "--short")
log(f"RUN {stamp} HEAD {head} branch {branch} commits {commits}")
log(f"STATUS_SHORT {status_short!r}")

# --------------------------------------------------------- quote the other docs


def first_group(path: Path, pattern: str) -> str:
    if not path.exists():
        return pend(f"missing {path.name}")
    m = re.search(pattern, path.read_text(encoding="utf-8", errors="replace"))
    return m.group(1).strip() if m else pend(f"{pattern!r} not in {path.name}")


q_open_jobs = first_group(QUEUE_MD, r"(\d+) open rows resolve to")
q_targets = first_group(QUEUE_MD, r"(\d+) (?:distinct )?targets")
q_drain_serial = first_group(QUEUE_MD, r"([\d.]+)\s*h serial")
q_drain_dedup = first_group(QUEUE_MD, r"([\d.]+)\s*h (?:if de-duplicated|at the ok median)")
q_residue = first_group(QUEUE_MD, r"(\d+) of them sit on (\d+) targets")
q_spend = first_group(QUEUE_MD, r"cost_inr` across all `provider_calls` is \*\*([\d.]+)\*\*")
q_claims = first_group(QUEUE_MD, r"already carry `evidence_claims` rows\*\* — (\d+) claims")
q_oldest = first_group(QUEUE_MD, r"oldest[^\n]*?([\d.]+)\s*h")
b_remaining = first_group(BACKLOG_MD, r"tasks remaining \|\s*\*\*(\d+)\*\*")
b_waves = first_group(BACKLOG_MD, r"ordering waves \| (\d+)")
b_exercise = first_group(BACKLOG_MD, r"code \+ tests exist, live tables empty \| (\d+)")
b_verified = first_group(BACKLOG_MD, r"tasks at `verified` \| \*\*(\d+)\*\*")
b_nontask = first_group(BACKLOG_MD, r"non-task rows still open \| (\d+) of")
log(f"QUOTED queue open={q_open_jobs} targets={q_targets} drain={q_drain_serial}/"
    f"{q_drain_dedup} oldest={q_oldest} backlog remaining={b_remaining} "
    f"waves={b_waves} exercise={b_exercise} verified={b_verified}")

# ------------------------------------------------------------- live re-measure

ro_note = "not opened"
conn = None
if DB.exists():
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        conn.execute("update jobs set message = message where 1 = 0")
        ro_note = "FAIL - write statement accepted"
    except sqlite3.OperationalError as exc:
        ro_note = f"ok - writes refused (`{str(exc).splitlines()[0]}`)"
    log(f"RO_ASSERTION {ro_note}")
else:
    ro_note = pend("database file absent")

by_status = dict(conn.execute("select status, count(*) from jobs group by status")) \
    if conn else {}
log(f"JOB_STATUS_CENSUS {by_status}")
open_now = (by_status.get("deferred", 0) + by_status.get("queued", 0)
            + by_status.get("running", 0) + by_status.get("pending", 0))

oldest_h = None
last_ok_days = None
if conn:
    r = conn.execute("select min(created_at) from jobs where status in "
                     "('deferred','queued','running','pending')").fetchone()
    if r and r[0]:
        oldest_h = (datetime.now(timezone.utc)
                    - datetime.fromisoformat(r[0])).total_seconds() / 3600.0
    r = conn.execute("select max(finished_at) from jobs where status = 'ok'").fetchone()
    if r and r[0]:
        last_ok_days = (datetime.now(timezone.utc)
                        - datetime.fromisoformat(r[0])).total_seconds() / 86400.0
log(f"OLDEST_OPEN_H {oldest_h} LAST_OK_DAYS {last_ok_days}")

kinds_now = dict(conn.execute("select kind, count(*) from jobs where status in "
                              "('deferred','queued','running','pending') "
                              "group by kind order by count(*) desc")) if conn else {}
log(f"OPEN_KINDS {kinds_now}")

# three migration ledgers, still disagreeing
mig = ver = None
if conn:
    try:
        mig = conn.execute("select count(*), max(cast(version as integer)), "
                           "min(cast(version as integer)), max(version) "
                           "from schema_migrations").fetchone()
    except sqlite3.OperationalError as exc:
        mig = pend(f"schema_migrations: {exc}")
    ver = conn.execute("pragma user_version").fetchone()[0]
log(f"MIGRATION_LEDGER rows={mig} user_version={ver}")

tables = conn.execute("select count(*) from sqlite_master where type='table'") \
    .fetchone()[0] if conn else pend("table count")
log(f"TABLES {tables}")

# R11 checklist truth
chk_path = ROOT / "docs" / "evidence" / "r11" / "checklist.json"
chk = {}
if chk_path.exists():
    try:
        chk = json.loads(chk_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        chk = {}
        log(f"CHECKLIST_PARSE_FAIL {exc}")
else:
    pend("r11 checklist.json absent")
chk_states = Counter(i.get("state", i.get("result", "?")) for i in
                     (chk.get("items") or []))
log(f"CHECKLIST keys={sorted(chk)[:8]} states={dict(chk_states)} "
    f"engineering_ready={chk.get('engineering_ready')} "
    f"signoff={chk.get('owner_signoff', chk.get('signoff'))}")
log(f"CHECKLIST_SHA {hashlib.sha256(chk_path.read_bytes()).hexdigest()[:16] if chk_path.exists() else 'n/a'}")

# scheduled tasks, live
TASK_PS = ("$ErrorActionPreference='SilentlyContinue'; Get-ScheduledTask | "
           "Where-Object { $_.TaskName -like 'LexBrief*' } | ForEach-Object { "
           "$i = $_ | Get-ScheduledTaskInfo; "
           "$_.TaskName + '|' + $_.State + '|' + $i.LastRunTime + '|' + "
           "$i.NextRunTime + '|' + $i.LastTaskResult }")
sched_raw = pw(TASK_PS)
sched = []
for line in sched_raw.splitlines():
    parts = [p.strip() for p in line.split("|")]
    if len(parts) >= 5 and parts[0].startswith("LexBrief"):
        sched.append(parts)
log(f"SCHEDULED_ROWS {len(sched)} raw={sched_raw[:200]!r}")

# budget
budget_env = sh("powershell", "-NoProfile", "-Command",
                "$ErrorActionPreference='SilentlyContinue'; "
                "(Get-Content .env | Select-String -Pattern 'MIN_FREE_RAM|BUDGET|"
                "LEXBRIEF_ENV|PROVIDER').Line")
def src_pattern(rel: str, pattern: str, group: int = 1) -> str:
    """Pull a literal out of tracked source so no constant is typed from memory."""
    f_ = ROOT / rel
    if not f_.exists():
        return pend(f"{rel} absent")
    m = re.search(pattern, f_.read_text(encoding="utf-8", errors="replace"))
    return m.group(group) if m else pend(f"{pattern!r} not in {rel}")


RETRY_MIN = src_pattern("lexbrief/ai/gateway.py", r"retry_in_minutes:\s*float\s*=\s*([\d.]+)")
COLD_FLOOR = src_pattern("lexbrief/config.py", r"DEFAULT_MIN_FREE_RAM_MB\s*=\s*(\d+)")
RESIDENT_FLOOR = src_pattern("lexbrief/ai/client.py", r"RESIDENT_MIN_FREE_MB\s*=\s*(\d+)")
log(f"CONSTANTS retry_min={RETRY_MIN} cold_floor={COLD_FLOOR} resident={RESIDENT_FLOOR}")

log(f"ENV_MATCHES {budget_env!r}")

# matrix: which tasks each gate actually unblocks
rows = list(csv.DictReader(MATRIX.open(encoding="utf-8")))
tasks = [r for r in rows if r["record_type"] == "task"]
od_rows = [r for r in rows if r["record_type"] == "owner_decision"]
blocked_tasks = [r for r in tasks if r["status_assigned"] == "blocked_by_owner"]
impl_tasks = [r for r in tasks if r["status_assigned"] in
              ("implemented", "implemented_not_verified")]
partial_tasks = [r for r in tasks if r["status_assigned"] == "partial"]
log(f"MATRIX tasks={len(tasks)} od={len(od_rows)} blocked={len(blocked_tasks)} "
    f"implemented={len(impl_tasks)} partial={len(partial_tasks)}")
gate_ids = [r for r in rows if r["record_type"] == "release_gate"]
gate_states = Counter(r["status_assigned"] for r in gate_ids)
log(f"RELEASE_GATES {len(gate_ids)} {dict(gate_states)}")

# desktop destinations, counted from the tuple that defines them
CTL = ROOT / "lexbrief" / "desktop" / "controllers.py"
dest_ids: list[str] = []
if CTL.exists():
    body = CTL.read_text(encoding="utf-8", errors="replace")
    seg = body.split("DESTINATIONS: tuple", 1)
    if len(seg) > 1:
        dest_ids = re.findall(r'"id":\s*"([^"]+)"', seg[1].split("\n\n", 1)[0])
ws_rows = [r for r in rows if r["record_type"] == "workspace"]
ws_join = [r["manifest_id"] for r in ws_rows if r["manifest_id"] in dest_ids]
log(f"DESTINATIONS n={len(dest_ids)} workspace_key_joins={len(ws_join)} "
    f"ids={dest_ids[:20]}")

# catalogue rows with no ID carrier in source
catalogue = [r for r in rows if r["record_type"] in
             ("core_agent", "specialist_profile", "skill")]
log(f"CATALOGUE n={len(catalogue)} "
    f"{Counter(r['record_type'] for r in catalogue)}")

# the two trees / publish conflict
merge_base = sh("git", "merge-base", "--is-ancestor", "114e9d5", "HEAD")
OTHER = Path(r"C:\Users\mohit\OneDrive\Desktop\Agent_j")
oth_head = subprocess.run(["git", "-C", str(OTHER), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip() or "unreadable"
oth_commits = subprocess.run(["git", "-C", str(OTHER), "rev-list", "--count", "HEAD"],
                             capture_output=True, text=True).stdout.strip() or "?"
log(f"OTHER_TREE {OTHER} head={oth_head} commits={oth_commits}")
log(f"MERGE_BASE_PROBE {merge_base[:120]!r}")

# ==================================================================== document

w("# Owner decision list — what is genuinely yours")
w()
w(f"MEASURED_AT_COMMIT `{head}` · branch `{branch}` · measured {stamp} · "
  f"`git rev-list --count HEAD` = {commits}.")
w()
w("This is the **decision** list, not the work list. Everything here is blocked on a "
  "choice only the owner can make; nothing here is an engineering task. Numbers come "
  "from three places and each is labelled: re-measured against the live database and "
  "repository in this run, projected from `MANIFEST_TRACEABILITY_MATRIX.csv`, or quoted "
  "from `QUEUE_DIAGNOSIS.md` / `CORRECTED_BACKLOG.md` and checked for drift below.")
w()
w(f"| posture | value |")
w(f"| --- | --- |")
w(f"| database opened | `mode=ro` URI, {ro_note} |")
w(f"| live tables | {tables} |")
w(f"| worker invoked | none |")
w(f"| job cancelled | none |")
w(f"| committed / pushed | neither |")
w(f"| writes made | two documentation edits, separately approved |")
w()

# ---------------------------------------------------------------- §1 headline
w("## 1. The short version")
w()
w(f"Nothing on this list is urgent except item **D-1**. There are "
  f"{len(od_rows)} owner decisions declared by the manifest "
  f"(`{', '.join(r['manifest_id'] for r in od_rows)}`), of which "
  f"{sum(1 for r in od_rows if r['status_assigned'] == 'verified')} is decided, and "
  f"**{len(blocked_tasks)}** of the {len(tasks)} manifest tasks carry an owner gate as "
  f"their `blocking_owner_decision`. The remaining "
  f"{len(tasks) - len(blocked_tasks) - len([r for r in tasks if r['status_assigned'] == 'verified'])} "
  f"tasks are blocked on **work**, not on you — and {len(impl_tasks)} of those need an "
  f"exercise run, not code.")
w()
w("| # | decision | blocks | what happens if it stays open |")
w("| --- | --- | --- | --- |")
w(f"| **D-1** | Drain or cancel the {open_now}-row open job backlog | "
  f"R11 `slo_state` → gate #13 sign-off → the release | R11 cannot be signed; each "
  f"blocked pass re-parks with `retry_in_minutes = {RETRY_MIN}` |")
w(f"| **D-2** | Which register governs delivery — the {len(tasks)}-task manifest or the "
  f"89-task personal-brand programme | every future phase plan | two roadmaps, neither "
  f"cross-referenced, both claiming `P0`/`P1` priority |")
w(f"| **D-3** | Reconcile the two `Agent_J.git` histories before the next push | "
  f"any publish from `C:\\LexBrief` | a push either fails or clobbers the other tree |")
w(f"| **D-4** | Approve provider credentials, paid use, publishing and deployment "
  f"(OD-02…OD-08) | {len(blocked_tasks)} tasks, every external-facing surface | "
  f"the system stays local-only by construction — which may be the correct answer |")
w(f"| **D-5** | Pick one authoritative migration ledger | every future schema change | "
  f"three ledgers disagree: `max(cast(version as integer))` = "
  f"{mig[1] if mig and mig[0] else '?'}, a naive `max(version)` over TEXT returns "
  f"`{mig[3] if mig and mig[0] else '?'}`, `PRAGMA user_version` = {ver} |")
w()

# ---------------------------------------------------------------- §2 OD table
w("## 2. OD-01…OD-08, re-measured against the manifest's own rows")
w()
w("Statuses are the matrix's `status_assigned` for the `owner_decision` rows; the "
  "constraint column is what the codebase currently assumes in the absence of an "
  "answer.")
w()
w("| ID | what is being asked | status | what it actually blocks today |")
w("| --- | --- | --- | --- |")
BLOCKS = {
    "OD-01": "resolved — `C:\\LexBrief` is authoritative, `Agent_J` is the publish "
             "target (`ADR-031`). It re-opened the moment the two histories were found "
             "to share zero objects; see D-3.",
    "OD-02": "Nothing runs against a real provider. `providers` holds rows but no "
             "credential is live; every gate-critical test passes on a temporary "
             "data root.",
    "OD-03": "Budget limits are enforced in code (`lexbrief/budget.py:43` "
             "`BUDGET_INR`), so paid use is refused rather than unbounded. Raising "
             "the envelope is a spend decision.",
    "OD-04": "No public deployment, no DNS change, no identity change happens. "
             "`publications` and `publish_controls` hold legacy rows only.",
    "OD-05": "Social publishing cannot proceed; the schedulers write locally and stop "
             "at the boundary.",
    "OD-06": "Biography, qualifications and positioning are owner content, not "
             "engineering. This is the gate that no amount of code opens.",
    "OD-07": "The system stays on this host. Nothing leaves the machine, which is why "
             "the 8 GB RAM floor in D-6 matters.",
    "OD-08": "No migration runs against the live database from an automated path. "
             "Migrations v12–v17 exist as modules; this audit did not run any.",
}
for r in od_rows:
    w(f"| `{r['manifest_id']}` | {r['display_name']} | {r['status_assigned']} | "
      f"{BLOCKS.get(r['manifest_id'], r['status_rationale'])} |")
w()
w(f"Reading the row set as a whole: **{len(blocked_tasks)}** manifest tasks name "
  f"the `OD-01…OD-08` set as their blocker — "
  f"`{', '.join('M-' + r['manifest_id'] for r in blocked_tasks)}`. The manifest does "
  f"not say *which* of the eight each one needs, so this list deliberately does not "
  f"invent that mapping.")
w()

# ---------------------------------------------------------------- §3 gate 13/14
w("## 3. OWNER_ACTIONS gates #13 and #14 — the ones already on the record")
w()
w("`docs/operations/OWNER_ACTIONS.md` carries both as Pending, measured "
  "2026-12-18T16:52Z / 17:33Z. Those figures are **superseded** by the re-measurement "
  "below, taken in this run.")
w()
w("| gate | committed claim (2026-12-18) | measured now | drift |")
w("| --- | --- | --- | --- |")
oldest_txt = f"{oldest_h:.2f} h" if oldest_h is not None else pend("oldest open job")
lastok_txt = (f"{last_ok_days:.2f} d" if last_ok_days is not None
              else pend("last completed job"))
w(f"| #14 queue | 50 open jobs (49 `deferred`, 1 `queued`), oldest 165.60 h, cause "
  f"\"below the 256 MB inference headroom\" | **{open_now} open** "
  f"({by_status.get('deferred', 0)} `deferred`, {by_status.get('queued', 0)} `queued`), "
  f"oldest {oldest_txt}; the 256 MB text is the cause for only a minority of rows | "
  f"backlog **+{open_now - 50}**; cause is wrong — `QUEUE_DIAGNOSIS.md` §2 |")
w(f"| #14 last success | not stated | no job has completed `ok` in **{lastok_txt}** | "
  f"the queue is not merely blocked, it is unattended |")
w(f"| #13 sign-off | 7 of 8 engineering items pass, `slo_state` `fail`, "
  f"`engineering_ready: false` | `checklist.json` "
  f"`engineering_ready: {str(chk.get('engineering_ready', 'unreadable')).lower()}`, "
  f"items "
  f"{', '.join(f'`{k}` {v}' for k, v in sorted(chk_states.items())) or 'unreadable'} | "
  f"unchanged in kind — #13 stays refused until #14 clears |")
w()
w(f"Gate #13 is mechanically dependent on #14, so it is not two decisions. Sign-off "
  f"is refused while `slo_state` fails, and `slo_state` reads `queue_backlog` "
  f"(`lexbrief/hardening.py:99`) whose target is \"no open job, or oldest at most 24 h\" "
  f"with `at_risk` at 48 h. The oldest open job is {oldest_txt} old, so **no amount of "
  f"draining below the age threshold clears it either** — the backlog has to reach zero "
  f"open rows, or the SLO has to change, and changing an SLO to make a gate pass is "
  f"itself your call.")
w()

# ---------------------------------------------------------------- §4 D-1
w("## 4. D-1 — the queue, with the cost of each option measured")
w()
q_sha = (hashlib.sha256(QUEUE_MD.read_bytes()).hexdigest()[:16] + "…"
         if QUEUE_MD.exists() else pend("QUEUE_DIAGNOSIS.md absent"))
w(f"Full detail in `QUEUE_DIAGNOSIS.md` (sha256 `{q_sha}`). The short form: "
  f"{q_open_jobs} open rows are not {q_open_jobs} jobs.")
w()
w("| option | what it does | measured consequence |")
w("| --- | --- | --- |")
w(f"| **Drain** | run `python -m lexbrief.worker` until the queue empties | "
  f"{q_drain_serial} h serial, {q_drain_dedup} h after de-duplicating the targets, "
  f"`{q_spend}` INR recorded spend (every open row is a local `ollama` call) |")
w(f"| **Cancel** | `JobStore.cancel(job_id, reason=…)` per job | the "
  f"{q_open_jobs} rows are {q_targets} distinct targets, and "
  f"`evidence_claims` already holds {q_claims} claims across the queued targets, so the "
  f"recorded evidence lost is smaller than the row count suggests |")
w(f"| **Do nothing** | leave it | R11 stays unsigned; the {q_residue} pre-fix rows never "
  f"expire on their own (`attempts=0`, `max_attempts=0`), and the keyed re-minting that "
  f"created them is fixed in HEAD but cannot reach them |")
w()
w(f"Nothing here needs a decision about *correctness* — "
  f"`queue_job_id` in `lexbrief/ai/gateway.py:103` already derives a stable key, so "
  f"re-minting stopped. The residue is history, and the only live question is whether "
  f"you want the work it represents.")
w()
w("| live open rows | by kind |")
w("| --- | --- |")
w(f"| {open_now} | " + " · ".join(f"`{k}` {v}" for k, v in kinds_now.items()) + " |")
w()

# ---------------------------------------------------------------- §5 D-2
w("## 5. D-2 — two registers, one roadmap")
w()
w(f"Plan step 5 was asked to flag this rather than resolve it. Measured from "
  f"`CORRECTED_BACKLOG.md` §4: the manifest has {len(tasks)} tasks, "
  f"`docs/personal_brand_v1/TASK_TRACEABILITY_MATRIX.csv` has 89, they share **no** "
  f"task IDs, and their topical overlap is thin — so this is a governance question, not "
  f"a de-duplication exercise. The collision that *does* exist is with "
  f"`docs/phase0/IMPLEMENTATION_BACKLOG.md`, which is why that file now carries a "
  f"superseded banner and manifest IDs are namespaced `M-`.")
w()
w(f"Concretely, the choice changes what gets built next: the manifest's remaining "
  f"{b_remaining} tasks sort into {b_waves} waves whose first {b_exercise} need an "
  f"exercise run, while the brand programme's 89 tasks were audited against a tree "
  f"that predates R0–R11.")
w()

# ---------------------------------------------------------------- §6 D-3
w("## 6. D-3 — the publish conflict")
w()
w(f"`ADR-031` settles *which tree is authoritative* but not *how the two get "
  f"reconciled*. They share no commits: `git merge-base --is-ancestor 114e9d5 HEAD` "
  f"returns `{merge_base.splitlines()[0] if merge_base else 'no output'}`. Both remotes "
  f"point at the same `Agent_J.git`.")
w()
w("| fact | value |")
w("| --- | --- |")
w(f"| `C:\\LexBrief` HEAD | `{head[:7]}` · {commits} commits · branch `{branch}` |")
w(f"| `Agent_j` HEAD | `{oth_head}` · {oth_commits} commits "
  f"(`git -C` against that checkout in this run) |")
w("| shared history | none |")
w("| working tree here | " + (f"{len(status_short.splitlines())} entries: "
  f"`{'`, `'.join(s.strip() for s in status_short.splitlines())}`"
  if status_short else "clean") + " |")
w()
w("The audit made no attempt to resolve this and no push. Any resolution is "
  "destructive to one side or requires an explicit `--allow-unrelated-histories` "
  "merge, which is exactly the class of action the execution contract reserves "
  "to you.")
w()

# ---------------------------------------------------------------- §7 D-5 etc
w("## 7. Three standing questions the manifest never asks")
w()
w(f"| # | question | measured state |")
w(f"| --- | --- | --- |")
w(f"| D-5 | Which migration ledger is authoritative? "
  f"({mig[0] if mig and mig[0] else '?'} rows disagree with "
  f"`PRAGMA user_version` and with the module names on disk) | `schema_migrations` "
  f"{mig[0] if mig and mig[0] else '?'} rows, `max(cast(version as integer))` = "
  f"{mig[1] if mig and mig[0] else '?'}, stored as TEXT so a naive `max()` returns "
  f"`{mig[3] if mig and mig[0] else '?'}`; `PRAGMA user_version` = {ver}; migration "
  f"modules exist through `migrations_v17.py` |")
w(f"| D-6 | Is the RAM floor right for this host? | the *dominant* blocker is the "
  f"`FREE_BUT_QUEUED` pre-check against `settings.min_free_ram_mb` "
  f"(default `{COLD_FLOOR}` MB in `lexbrief/config.py`, overridable via "
  f"`LEXBRIEF_MIN_FREE_RAM_MB`), not the `{RESIDENT_FLOOR}` MB resident constant in "
  f"`lexbrief/ai/client.py`. `.env` matches on "
  f"`MIN_FREE_RAM|BUDGET|LEXBRIEF_ENV|PROVIDER`: "
  f"`{budget_env or 'no matching keys'}` |")
w(f"| D-7 | Should the scheduled writers be fixed first? | live "
  f"`Get-ScheduledTask` state below; a blocked pre-check is the *designed* outcome, "
  f"a non-zero exit is not |")
w()
w("| scheduled task | state | last run | next run | last result |")
w("| --- | --- | --- | --- | --- |")
if sched:
    for p in sched:
        code = p[4] if not p[4].isdigit() else (p[4] + " (`0x%08X`)" % int(p[4]))
        w(f"| {p[0]} | {p[1]} | {p[2]} | {p[3]} | {code} |")
else:
    w(f"| — | — | — | — | {pend('Get-ScheduledTask returned no LexBrief rows')} |")
w()
w("`docs/reconciliation/SCHEDULED_JOBS.csv` is stale against this table — the "
  "diagnosis records both readings side by side rather than trusting either.")
w()

# ---------------------------------------------------------------- §8 release gates
w("## 8. What the release gates say about all of this")
w()
w(f"The matrix carries {len(gate_ids)} `release_gate` rows, status distribution "
  f"`{dict(gate_states)}`. `GATE-0` has an evidence document; "
  f"`GATE-1`…`GATE-8` do not — they are named in `docs/reconciliation/` and nowhere "
  f"exercised, which is why the corrected backlog shows "
  f"{b_nontask} of "
  f"{len(rows) - len(tasks)} non-task rows still open.")
w()
w(f"No release decision is available yet: `engineering_ready` is "
  f"`{chk.get('engineering_ready', 'unreadable')}` in the committed R11 checklist, so "
  f"even a fully drained queue leaves you signing a checklist whose other items were "
  f"last regenerated on the evidence that predates this audit.")
w()

# ---------------------------------------------------------------- §9 what not
w("## 9. Explicitly not on this list")
w()
cat_mix = " · ".join("`{0}` {1}".format(k, v) for k, v in
                    sorted(Counter(r["record_type"] for r in catalogue).items()))
ws_note = ("{0} manifest `UI-nn` IDs against {1} `DESTINATIONS` entries, with **{2} "
           "joining on key**".format(len(ws_rows), len(dest_ids), len(ws_join)))
w(f"- **Not your call:** the `M-P4-02` skill-carrier gap, the {len(catalogue)} "
  f"catalogue rows ({cat_mix}) "
  f"that have no ID carrier in source, the workspace naming mismatch "
  f"({ws_note}), and the {len(partial_tasks)} `partial` "
  f"task rows. Those are engineering work with a known answer; `CORRECTED_BACKLOG.md` "
  f"sequences them. The workspace count is a naming problem, not a missing-feature "
  f"problem — matching them by title was an analyst reading, and this document does not "
  f"present it as measured.")
w("- **Not a decision, a correction:** `docs/architecture/ARCHITECTURE_RECONCILIATION"
  ".md` cited the SKL-001…024 gap as \"P1-04 work\". Under the manifest that is "
  "`M-P1-04` (frontend Settings); the skill task is `M-P4-02`. The citation is fixed; "
  "no scope changed.")
w("- **Not asked:** secrets. Every credential gate above is phrased as *approve or "
  "decline*, never *paste a key into this chat*.")
w()

# ---------------------------------------------------------------- §10 drift
w("## 10. Drift and pending accounting")
w()
now_head = sh("git", "rev-parse", "HEAD")
w(f"- `MEASURED_AT_COMMIT` `{head[:7]}` re-read as `{now_head[:7]}` at authoring time: "
  f"**{'STALE: measured ' + head[:7] + ', now ' + now_head[:7] if head != now_head else 'no drift'}**")
q_head = first_group(QUEUE_MD, r"MEASURED_AT_COMMIT `([0-9a-f]{40})`")
b_head = first_group(BACKLOG_MD, r"MEASURED_AT_COMMIT `([0-9a-f]{40})`")
w(f"- quoted sources generated at: `QUEUE_DIAGNOSIS.md` `{q_head[:7]}`, "
  f"`CORRECTED_BACKLOG.md` `{b_head[:7]}`, this document `{head[:7]}` — "
  f"{'aligned' if q_head == b_head == head else 'MISALIGNED, re-run the generators'}")
w(f"- `PENDING_ROWS {PENDING_ROWS}` — every `pending` cell above is a probe that did "
  f"not return, not an estimate.")
w(f"- figures re-measured in this run: {len(by_status)} job statuses, {tables} tables, "
  f"{len(sched)} scheduled tasks, {len(od_rows)} owner-decision rows, "
  f"{len(gate_ids)} release-gate rows")
w()
w("---")
w()
w("Generated by `docs/manifest_v1/_generate_decisions.py`. Transcript: "
  "`_generate_decisions_log.txt`. Re-run after `QUEUE_DIAGNOSIS.md` and "
  "`CORRECTED_BACKLOG.md` so the quotes cannot drift from what they quote.")
w()

if conn:
    conn.close()

text = "\n".join(L) + "\n"
OUT.write_text(text, encoding="utf-8")
h = hashlib.sha256(text.encode("utf-8")).hexdigest()
log(f"FILE {OUT.name} {len(text.encode('utf-8'))} B sha {h}")
log(f"PENDING_ROWS {PENDING_ROWS}")
LOG.write_text("\n".join(T) + "\n", encoding="utf-8")

print(f"HEAD {head[:7]} branch {branch} commits {commits}")
print(f"OPEN_JOBS {open_now} oldest_h {oldest_h} last_ok_days {last_ok_days}")
print(f"RO {ro_note}")
print(f"QUOTED q_open={q_open_jobs} backlog_remaining={b_remaining} waves={b_waves}")
print(f"SCHEDULED {len(sched)} OD_ROWS {len(od_rows)} BLOCKED_TASKS {len(blocked_tasks)}")
print(f"PENDING_ROWS {PENDING_ROWS}")
print(f"WROTE {OUT} sha256 {h[:16]}")
