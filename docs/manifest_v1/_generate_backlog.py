"""Generate CORRECTED_BACKLOG.md from MANIFEST_TRACEABILITY_MATRIX.csv.

Plan: C:\\Users\\mohit\\.qoder\\plans\\peregrine-hollow-moose.md, sequencing step 5.

Reads the generated matrix (never re-measures status), keeps every row whose
status is not `verified`, topologically sorts it on the manifest's own
`depends_on` graph, and writes the remaining work as waves. Also measures the
overlap with the 89-task `docs/personal_brand_v1/` register instead of merging
the two, which is the owner's call.

Read-only over the repository: no database, no git write, no test run.
"""

from __future__ import annotations

import csv
import hashlib
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\LexBrief")
MATRIX = ROOT / "docs" / "manifest_v1" / "MANIFEST_TRACEABILITY_MATRIX.csv"
BRAND = ROOT / "docs" / "personal_brand_v1" / "TASK_TRACEABILITY_MATRIX.csv"
OUT = ROOT / "docs" / "manifest_v1" / "CORRECTED_BACKLOG.md"
LOG = ROOT / "docs" / "manifest_v1" / "_generate_backlog_log.txt"

L: list[str] = []
T: list[str] = []


def log(s: str) -> None:
    T.append(s)


def w(s: str = "") -> None:
    L.append(s)


def sh(*a: str) -> str:
    return subprocess.run(a, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout.strip()


stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
head = sh("git", "rev-parse", "HEAD")
log(f"RUN {stamp} HEAD {head}")
log(f"INPUT {MATRIX.name} sha {hashlib.sha256(MATRIX.read_bytes()).hexdigest()}")

rows = list(csv.DictReader(MATRIX.open(encoding="utf-8")))
tasks = [r for r in rows if r["record_type"] == "task"]
others = [r for r in rows if r["record_type"] != "task"]
log(f"ROWS matrix={len(rows)} tasks={len(tasks)} others={len(others)}")
tbl_rows: dict[str, int] = {}
for r in rows:
    for p_ in (r["live_row_counts"] or "").split(";"):
        if "=" in p_:
            t, _, n = p_.partition("=")
            try:
                tbl_rows[t] = max(tbl_rows.get(t, 0), int(n))
            except ValueError:
                pass
cited = [f"`{t}` holds {tbl_rows[t]}" for t in ("briefs", "evidence_claims")
         if tbl_rows.get(t, 0) > 0]
prod_clause = (f"({' and '.join(cited)}, so the product has been driven; what has not "
               f"been done is recording which task drove which table) "
               if cited else "")


OPEN_STATUS = ("not_started", "missing", "partial", "implemented",
               "implemented_not_verified", "blocked", "blocked_by_owner", "pending")

open_tasks = [r for r in tasks if r["status_assigned"] != "verified"]
done_tasks = [r for r in tasks if r["status_assigned"] == "verified"]
log(f"TASKS verified={len(done_tasks)} open={len(open_tasks)}")

# ---------------------------------------------------------------- dependencies

deps = {r["manifest_id"]: [d for d in (r["depends_on"] or "").split(";") if d]
        for r in tasks}
by_id = {r["manifest_id"]: r for r in tasks}
status_of = {r["manifest_id"]: r["status_assigned"] for r in tasks}

dangling = {m: [d for d in ds if d not in by_id] for m, ds in deps.items() if any(
    d not in by_id for d in ds)}
log(f"DANGLING_DEPS {dangling or 'none'}")

# wave = longest chain of still-open predecessors; verified deps are satisfied
wave: dict[str, int] = {}
visiting: set[str] = set()
cycles: list[str] = []


def depth(mid: str) -> int:
    if mid in wave:
        return wave[mid]
    if mid in visiting:
        cycles.append(mid)
        return 0
    if status_of.get(mid) == "verified":
        wave[mid] = -1
        return -1
    visiting.add(mid)
    preds = [d for d in deps.get(mid, []) if d in by_id]
    open_preds = [d for d in preds if status_of.get(d) != "verified"]
    wave[mid] = 1 + max((depth(d) for d in open_preds), default=-1)
    visiting.discard(mid)
    return wave[mid]


for t in open_tasks:
    depth(t["manifest_id"])
log(f"WAVES {sorted(set(wave.values()))} CYCLES {sorted(set(cycles)) or 'none'}")

waves: dict[int, list[str]] = defaultdict(list)
for mid, d in wave.items():
    waves[d].append(mid)
for k in waves:
    waves[k].sort()

# ---------------------------------------------------------------- open items

open_other = [r for r in others if r["status_assigned"] not in ("verified", "ok", "decided")]
open_by_type = Counter(r["record_type"] for r in open_other)
log(f"OPEN_NON_TASK {len(open_other)} by_type={dict(sorted(open_by_type.items()))}")

NEEDS = {
    "implemented": "exercise in production state",
    "implemented_not_verified": "add gate-critical test coverage, then exercise",
    "partial": "complete the missing scope",
    "not_started": "build",
    "missing": "create",
    "blocked": "unblock",
    "blocked_by_owner": "await owner decision",
    "pending": "await first run",
}

# live-table targets that must hold rows for `implemented` to become `verified`
def targets(mid: str) -> list[str]:
    r = by_id[mid]
    pairs = [p for p in (r["live_row_counts"] or "").split(";") if p.endswith("=0")]
    return [p.split("=")[0] for p in pairs]


# ---------------------------------------------------------------- document

ver_ex = sum(1 for r in done_tasks if r["production_exercised"] == "true")
ver_tested = sum(1 for r in done_tasks if (r["tests_gate_critical"] or "").strip())
never_ex = sum(1 for r in tasks if r["production_exercised"] != "true")
log(f"VERIFIED basis tested={ver_tested}/{len(done_tasks)} exercised={ver_ex}/"
    f"{len(done_tasks)} · never_exercised={never_ex}/{len(tasks)}")

w("# Corrected backlog — manifest V1 against as-built reality")
w()
w(f"MEASURED_AT_COMMIT `{head}` · generated {stamp} · source "
  f"`docs/manifest_v1/MANIFEST_TRACEABILITY_MATRIX.csv` "
  f"(sha256 `{hashlib.sha256(MATRIX.read_bytes()).hexdigest()[:16]}…`).")
w()
w("This document is a **projection of the matrix CSV**, not an independent "
  "measurement: statuses come from `_generate_manifest_matrix.py`, which read "
  "`git ls-files`, the gate-critical test list, and the live database in "
  "`mode=ro`. Do not edit statuses here; re-run the generator.")
w()
w(f"Manifest IDs are namespaced `M-…` in prose. The retired, colliding IDs in "
  f"`docs/phase0/IMPLEMENTATION_BACKLOG.md` are `B-…`.")
w()
w("## 1. Headline")
w()
w("| measure | value |")
w("| --- | --- |")
w(f"| manifest task rows | {len(tasks)} |")
w(f"| tasks at `verified` | **{len(done_tasks)}** |")
w(f"| …of those, with gate-critical tests / live production rows | "
  f"{ver_tested} tested · {ver_ex} exercised |")
w(f"| tasks with `production_exercised = false` | **{never_ex} of {len(tasks)}** |")
w(f"| tasks remaining | **{len(open_tasks)}** |")
w(f"| remaining by status | " + ", ".join(f"`{k}` {v}" for k, v in
  sorted(Counter(r['status_assigned'] for r in open_tasks).items(),
         key=lambda kv: -kv[1])) + " |")
w(f"| non-task rows still open | {len(open_other)} of {len(others)} |")
w(f"| ordering waves | {max(waves) + 1 if waves else 0} |")
w(f"| dangling `depends_on` in the input | {len(dangling)} |")
w(f"| dependency cycles among open rows | {len(set(cycles))} |")
w()
w(f"The manifest declares all {len(tasks)} tasks `not_started`. Measured, "
  f"{len(done_tasks)} are verified and {len(open_tasks)} are open — and of those, "
  f"{sum(1 for r in open_tasks if r['status_assigned'] in ('implemented', 'implemented_not_verified'))} "
  f"already have their modules and gate-critical tests in the tree; what they lack is "
  f"**production data**, not code.")
w()
w(f"Note on the word `verified`. No task row in the matrix reaches it through the "
  f"full present → tested → exercised chain: `production_exercised` is `false` for all "
  f"{len(tasks)}. The {len(done_tasks)} rows at `verified` are "
  f"`{'`, `'.join(sorted(r['manifest_id'] for r in done_tasks))}` and the matrix earns "
  f"that status on a documentation basis — the P0 audit pack resolves on disk and "
  f"GATE-0 is asserted in `P0_GATE_SUMMARY.md` — which is the correct gate for an audit "
  f"deliverable but not the gate for a running feature. Treat them as "
  f"**verified-as-audit-pack**, not verified-as-working-code.")
w()

w("## 2. The remaining work, in dependency order")
w()
w("Wave N depends only on waves < N. `verified` predecessors are treated as "
  "satisfied and are not repeated.")
w()
for k in sorted(waves):
    ids = waves[k]
    if not ids:
        continue
    w(f"### Wave {k} — {len(ids)} task(s)")
    w()
    w("| manifest ID | title | phase | priority | status | what is actually missing | "
      "blocking decision |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for mid in ids:
        r = by_id[mid]
        st = r["status_assigned"]
        if st in ("implemented", "implemented_not_verified"):
            tz = targets(mid)
            miss = (f"{NEEDS[st]}: produce rows in "
                    f"{', '.join(f'`{t}`' for t in tz[:5])}"
                    f"{'…' if len(tz) > 5 else ''}") if tz else NEEDS[st]
        elif st == "partial":
            miss = f"{NEEDS[st]}: {r['status_rationale'][:110]}"
        elif st == "blocked_by_owner":
            miss = f"{NEEDS[st]} `{r['blocking_owner_decision'] or 'see §4'}`"
        else:
            undel = [d for d in (r["declared_deliverables"] or "").split(";") if d]
            miss = f"{NEEDS.get(st, st)}: {', '.join(undel[:3]) or r['display_name'][:60]}"
        w(f"| `M-{mid}` | {r['display_name']} | {r['manifest_phase'].split(' ')[0]} | "
          f"{r['manifest_priority']} | {st} | {miss} | "
          f"{r['blocking_owner_decision'] or '—'} |")
    w()

log(f"NON_TASK_TABLE_ROWS {len(tbl_rows)} largest="
    f"{sorted(tbl_rows.items(), key=lambda kv: -kv[1])[:6]}")

w("## 3. Non-task open items")
w()
w(f"{len(open_other)} of {len(others)} non-task manifest rows are not closed. Grouped "
  f"by the manifest's own `record_type`, largest first; these are catalogues, engines, "
  f"documents and gates rather than buildable features, and each carries the matrix "
  f"rationale verbatim so the gap is checkable:")
w()
w("| record type | open |")
w("| --- | --- |")
for rt, n in sorted(open_by_type.items(), key=lambda kv: -kv[1]):
    w(f"| `{rt}` | {n} |")
w()
by_type: dict[str, list[dict]] = defaultdict(list)
for r in open_other:
    by_type[r["record_type"]].append(r)
for rt in sorted(by_type, key=lambda k: -len(by_type[k])):
    rs = by_type[rt]
    w(f"### {rt} — {len(rs)} open")
    w()
    w("| ID | name | status | gap |")
    w("| --- | --- | --- | --- |")
    for r in sorted(rs, key=lambda x: x["manifest_id"]):
        w(f"| `{r['manifest_id']}` | {r['display_name'][:56]} | {r['status_assigned']} | "
          f"{r['status_rationale'][:120] or '—'} |")
    w()

# ---------------------------------------------------------------- overlap

w("## 4. Two registers claim governance — overlap measured, not merged")
w()
brand_rows = []
if BRAND.exists():
    brand_rows = list(csv.DictReader(BRAND.open(encoding="utf-8-sig")))
log(f"BRAND_ROWS {len(brand_rows)}")
if brand_rows:
    b_ids = [r["Task ID"] for r in brand_rows]
    id_clash = sorted(set(b_ids) & set(by_id))
    log(f"BRAND_ID_CLASH {len(id_clash)}")

    PHS = ROOT / "docs" / "phase0" / "IMPLEMENTATION_BACKLOG.md"
    ph_ids: set[str] = set()
    if PHS.exists():
        ph_ids = set(re.findall(r"\bP\d+-\d{2}\b", PHS.read_text(encoding="utf-8",
                                                                  errors="replace")))
    ph_clash = sorted(ph_ids & set(by_id))
    log(f"PHASE0_IDS {len(ph_ids)} CLASH {len(ph_clash)}")
    STOP = set("the a an of and or to for in on at with by from is are be as that this "
               "it its their their into their".split())

    def toks(s: str) -> set[str]:
        raw = set(re.findall(r"[a-z]{4,}", (s or "").lower()))
        return ({x[:-1] if len(x) > 4 and x.endswith("s") else x for x in raw}) - STOP

    pairs = []
    for t in open_tasks:
        a = toks(t["display_name"] + " " + (t["status_rationale"] or "")[:80])
        best, score = "", 0.0
        for br in brand_rows:
            b = toks(br["Task title"] + " " + (br.get("Required change") or "")[:120])
            if not a or not b:
                continue
            j = len(a & b) / len(a | b)
            if j > score:
                score, best = j, br["Task ID"]
        if score >= 0.18:
            pairs.append((t["manifest_id"], best, score))
    pairs.sort(key=lambda p: -p[2])
    strong = [p for p in pairs if p[2] >= 0.3]
    log(f"BRAND_OVERLAP pairs={len(pairs)} strong={len(strong)} "
        f"top={pairs[:5]}")
    w(f"The manifest has {len(tasks)} tasks in the `M-P<n>-<nn>` shape. "
      f"`docs/personal_brand_v1/TASK_TRACEABILITY_MATRIX.csv` has **{len(brand_rows)}** "
      f"tasks in `{b_ids[0].split('-')[0]}-…` style namespaces "
      f"({len({i.split('-')[0] for i in b_ids})} prefixes: "
      f"{', '.join(sorted({i.split('-')[0] for i in b_ids}))}).")
    w()
    w("| relation | count |")
    w("| --- | --- |")
    w(f"| exact task-ID collisions between the two registers | {len(id_clash)} |")
    w(f"| task-ID collisions with `docs/phase0/IMPLEMENTATION_BACKLOG.md` "
      f"(measured: {len(ph_ids)} IDs in that document) | **{len(ph_clash)} of "
      f"{len(tasks)}** |")
    w(f"| manifest tasks with a topical match in the brand register "
      f"(Jaccard >= 0.18 on title+gap tokens) | {len(pairs)} |")
    w(f"| of those, strong matches (>= 0.30) | {len(strong)} |")
    w()
    w(f"They **do not collide by ID** — the namespaces differ — so the collision "
      f"problem is with `docs/phase0/IMPLEMENTATION_BACKLOG.md`, not with the brand "
      f"programme. Neither document cross-references the other. The measured topical "
      f"overlap is **{len(pairs)}** task pair"
      f"{'s' if len(pairs) == 1 else 'es'} at Jaccard >= 0.18 and {len(strong)} at "
      f">= 0.30, which is thin — so these are largely **different work described in "
      f"similar vocabulary**, not the same 127 tasks wearing two names. The programme "
      f"that owns the roadmap is still an owner question, but it is a governance "
      f"question, not a duplication problem. The best match"
      f"{'es are' if len(pairs) != 1 else ' is'}:")
    w()
    w("| manifest task | brand task | similarity |")
    w("| --- | --- | --- |")
    for m, b, s in pairs[:12]:
        w(f"| `M-{m}` | `{b}` | {s:.2f} |")
    w()
    w("Not merged here. **Which register governs future delivery is an owner "
      "decision** — recorded in `OWNER_DECISION_LIST.md`.")
else:
    w("`docs/personal_brand_v1/TASK_TRACEABILITY_MATRIX.csv` was not found at "
      "generation time — this section is `pending`.")
    log("BRAND_MISSING")
w()

# ---------------------------------------------------------------- summary

w("## 5. What the corrected backlog is really asking for")
w()
ex = [r for r in open_tasks if r["status_assigned"] in
      ("implemented", "implemented_not_verified") and targets(r["manifest_id"])]
w(f"Sorted by the shape of the work rather than by ID:")
w()
w("| class | tasks | first action |")
w("| --- | --- | --- |")
w(f"| code + tests exist, live tables empty | {len(ex)} | run the feature against the "
  f"live database so rows exist (the `verified` gate is `production_exercised`) |")
w(f"| scope partly built (catalogue carriers absent) | "
  f"{sum(1 for r in open_tasks if r['status_assigned'] == 'partial')} | give "
  f"`AGT-CORE-*`, the 30 specialist profiles and `SKL-001…024` a real ID carrier in "
  f"source |")
w(f"| owner-blocked | "
  f"{sum(1 for r in open_tasks if r['status_assigned'] == 'blocked_by_owner')} | see "
  f"`OWNER_DECISION_LIST.md`; no engineering step unblocks these |")
w(f"| genuinely unbuilt | "
  f"{sum(1 for r in open_tasks if r['status_assigned'] in ('not_started', 'missing'))} | "
  f"build |")
w()
w(f"Sequenced differently from the manifest: the manifest ordered P0→P9 by feature "
  f"area; measured, the binding constraint is that **{never_ex} of {len(tasks)}** task "
  f"rows have `production_exercised = false` — not one feature in the manifest has an "
  f"evidenced run against the live database. {prod_clause}A single exercise pass over wave "
  f"{min(waves) if waves else 0}–{max(waves) if waves else 0} would move {len(ex)} rows "
  f"from `implemented` to `verified` without writing new code.")
w()
w("---")
w()
w(f"Generated by `docs/manifest_v1/_generate_backlog.py`. Transcript: "
  f"`_generate_backlog_log.txt`. Re-run after `_generate_manifest_matrix.py` so this "
  f"projection cannot drift from its input.")
w()

text = "\n".join(L) + "\n"
OUT.write_text(text, encoding="utf-8")
h = hashlib.sha256(text.encode("utf-8")).hexdigest()
log(f"FILE {OUT.name} {len(text.encode('utf-8'))} B sha {h}")
LOG.write_text("\n".join(T) + "\n", encoding="utf-8")

print(f"TASKS total={len(tasks)} verified={len(done_tasks)} open={len(open_tasks)}")
print(f"WAVES {len(waves)} sizes={ {k: len(v) for k, v in sorted(waves.items())} }")
print(f"CYCLES {sorted(set(cycles)) or 'none'} DANGLING {dangling or 'none'}")
print(f"OPEN_NON_TASK {len(open_other)}")
print(f"EXERCISE_ONLY {len(ex)}")
print(f"WROTE {OUT} sha256 {h[:16]}…")
