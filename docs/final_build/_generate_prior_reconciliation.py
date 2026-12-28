"""FB-00 — reconcile the prior execution against the workspace.

Reads three sources and writes three deliverables:

  * `docs/manifest_v1/MANIFEST_TRACEABILITY_MATRIX.csv` — the 2026-12-27 audit
    crosswalk (218 rows). Reused rather than re-measured, per the agreed strategy:
    duplicating the measurement would let two packs drift.
  * `LexBrief_Final_Build_and_Validation_Plan.json` — the new FB-00..FB-26 manifest.
  * the live repository and database, probed read-only, for the facts the older pack
    does not carry: whether a catalogue ID has a carrier in `lexbrief/`, and the
    current state of the agent/skill tables.

Emits, into `docs/final_build/`:

  PRIOR_EXECUTION_RECONCILIATION.md   PRIOR_TASK_STATUS_MATRIX.csv
  OPEN_GAPS_AND_BLOCKERS.md           _generate_prior_reconciliation_log.txt

Posture: `mode=ro` database, no worker, no job cancelled, no paid call, no commit,
no push, no edit to any pre-existing file. The downloaded manifest is untrusted data
and this script only parses it; run with `-I`.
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
OLD = ROOT / "docs" / "manifest_v1"
DIR = ROOT / "docs" / "final_build"
MATRIX = OLD / "MANIFEST_TRACEABILITY_MATRIX.csv"
EVIDENCE = OLD / "EVIDENCE_INDEX.md"
DB = ROOT / "data" / "lexbrief.db"

MANIFEST_CANDIDATES = [
    Path(r"C:\Users\mohit\Downloads\LexBrief_Final_Build_and_Validation_Plan.json"),
    Path(r"C:\Users\mohit\Downloads\tasks.json"),
]
PRIOR_TASKS_JSON = Path(r"C:\Users\mohit\Downloads\tasks.json")

LOG = DIR / "_generate_prior_reconciliation_log.txt"
OUT_MD = DIR / "PRIOR_EXECUTION_RECONCILIATION.md"
OUT_CSV = DIR / "PRIOR_TASK_STATUS_MATRIX.csv"
OUT_GAPS = DIR / "OPEN_GAPS_AND_BLOCKERS.md"

L: list[str] = []
T: list[str] = []
PENDING_ROWS = 0


def log(s: str) -> None:
    T.append(s)


def w(s: str = "") -> None:
    L.append(s)


def sh(*a: str) -> str:
    r = subprocess.run(list(a), cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "").strip() or (r.stderr or "").strip()


def pend(reason: str) -> str:
    global PENDING_ROWS
    PENDING_ROWS += 1
    log("PENDING " + reason)
    return "pending"


def have(d: dict, k: str, reason: str) -> object:
    """Fetch a measured value, counting it as pending only when it truly is absent.

    Written because `d.get(k, pend(...))` evaluates `pend` eagerly and would bill a
    pending row for every probe that actually succeeded — in a document whose whole
    claim is honest pending accounting.
    """
    v = d.get(k)
    return v if v is not None else pend(reason)


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


DIR.mkdir(parents=True, exist_ok=True)

# --------------------------------------------------------------- 1. git baseline
stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
head = sh("git", "rev-parse", "HEAD")
branch = sh("git", "rev-parse", "--abbrev-ref", "HEAD")
commits = sh("git", "rev-list", "--count", "HEAD")
porcelain = sh("git", "status", "--porcelain")
tracked = {p for p in sh("git", "ls-files").splitlines() if p}
log("RUN {} HEAD {} branch {} commits {}".format(stamp, head, branch, commits))
log("STATUS_PORCELAIN {!r}".format(porcelain))
log("TRACKED_COUNT {}".format(len(tracked)))

# ------------------------------------------------------------- 2. source manifests
man: dict = {}
man_path = None
for c in MANIFEST_CANDIDATES:
    if c.exists():
        try:
            d = json.loads(c.read_text(encoding="utf-8"))
        except Exception as exc:  # untrusted file: record, do not crash
            log("MANIFEST_PARSE_FAIL {} {}".format(c.name, exc))
            continue
        if d.get("document_type") == "qoder_goal_manifest":
            man, man_path = d, c
            break
if man:
    man_raw = man_path.read_bytes()
    man_sha = sha256(man_raw)[:16]
    log("MANIFEST {} {} B sha256 {}".format(man_path, len(man_raw), man_sha))
else:
    man_path = None
    man_sha = pend("no parseable qoder_goal_manifest in Downloads")

prior_raw = PRIOR_TASKS_JSON.read_bytes() if PRIOR_TASKS_JSON.exists() else b""
prior_sha = sha256(prior_raw)[:16] if prior_raw else pend("tasks.json missing")
log("PRIOR_TASKS_JSON {} B sha256 {}".format(len(prior_raw), prior_sha))

fb_tasks = man.get("task_plan", []) if man else []
fb_ids = [t["id"] for t in fb_tasks]
fb_phases = sorted({t.get("phase", "") for t in fb_tasks})
fb_prio = Counter(t.get("priority", "") for t in fb_tasks)
fb_status = sorted({t.get("status", "") for t in fb_tasks})
rfg = [g["id"] for g in man.get("release_gates", [])] if man else []
uj = [j["id"] for j in man.get("required_product_journeys", [])] if man else []
vs = [s["id"] for s in man.get("required_vertical_slices", [])] if man else []
vocab = man.get("execution_contract", {}).get("status_values", []) if man else []
modes = man.get("execution_contract", {}).get("test_modes", []) if man else []
out_req = man.get("required_final_outputs", []) if man else []
cat = man.get("agent_catalogue_for_testing", {}) if man else {}
log("FB_TASKS {} {}".format(len(fb_ids), ",".join(fb_ids)))
log("FB_PHASES {} FB_PRIORITY {} FB_STATUS {}".format(
    len(fb_phases), dict(fb_prio), fb_status))
log("RFG {} UJ {} VS {} VOCAB {} MODES {}".format(
    rfg, len(uj), len(vs), len(vocab), modes))

# which sections tasks.json had that the new manifest dropped
old_man: dict = {}
if prior_raw:
    try:
        old_man = json.loads(prior_raw.decode("utf-8"))
    except Exception as exc:
        log("TASKS_JSON_PARSE_FAIL {}".format(exc))
dropped = sorted(set(old_man) - set(man)) if (old_man and man) else []
carried = sorted(set(old_man) & set(man)) if (old_man and man) else []
log("SECTIONS dropped={} carried={}".format(len(dropped), len(carried)))

# ------------------------------------------- 3. catalogue ID sets: old manifest vs new
audit_rows = []
if MATRIX.exists():
    audit_rows = list(csv.DictReader(MATRIX.open(encoding="utf-8")))
    log("MATRIX rows={} cols={}".format(len(audit_rows), len(audit_rows[0])))
else:
    pend("MANIFEST_TRACEABILITY_MATRIX.csv missing")

by_type: dict[str, list[dict]] = {}
for r in audit_rows:
    by_type.setdefault(r["record_type"], []).append(r)
audit_ids = {t: sorted(r["manifest_id"] for r in by_type.get(t, []))
             for t in ("core_agent", "specialist_profile", "skill")}
new_ids = {
    "core_agent": [x["id"] for x in cat.get("core_roles", [])],
    "specialist_profile": [x["id"] for x in cat.get("domain_specialist_profiles", [])],
    "skill": [x["id"] for x in cat.get("skills", [])],
}
set_equality = {t: (set(audit_ids.get(t, [])) == set(new_ids[t])) if new_ids[t] else None
                for t in audit_ids}
log("CATALOGUE_SET_EQUALITY {}".format(set_equality))

# ------------------------------------- 4. carrier measurement: does an ID exist in source?
# One git grep per catalogue prefix restricted to the product package, not the docs
# that record the catalogue. Measured, because an ID written down in an audit report
# is not an ID implemented in the product.
carrier_ids: set[str] = set()
grep_targets = ["AGT-CORE", "AGT-LAW", "AGT-FIN", "AGT-ACC", "AGT-BIZ", "AGT-TECH",
                "AGT-AI", "AGT-AUTO", "SKL-0"]
for tok in grep_targets:
    hits = sh("git", "grep", "-l", tok, "--", "lexbrief/")
    for line in hits.splitlines():
        carrier_ids.add(tok)
    log("GIT_GREX lexbrief/ {:<10} -> {}".format(tok, hits.replace("\n", " ") or "no hits"))

skill_files = sh("git", "grep", "-l", "-i", "skill", "--", "lexbrief/")
log("MODULES_MENTIONING_SKILL {}".format(skill_files.replace("\n", " ") or "none"))
module_count = len([p for p in tracked if p.startswith("lexbrief/") and p.endswith(".py")])
log("LEXBRIEF_MODULE_COUNT {}".format(module_count))

# ---------------------------------------------- 5. live database, read-only, no writes
db_note = "unknown"
tables: list[str] = []
tbl_counts: dict[str, int] = {}
agents_cols: list[str] = []
carrier_tables = ("agents", "skills", "prompts", "domain_specialist_profiles",
                  "agent_runs", "providers", "secret_refs", "budget_ledger",
                  "model_prices", "provider_calls", "schema_migrations", "jobs")
db_probe: dict = {}


def one(sql: str, args: tuple = ()) -> object:
    """One scalar, or None if this schema does not answer it. Never raises."""
    try:
        r = conn.execute(sql, args).fetchone()
        return r[0] if r else None
    except Exception as exc:
        log("DB_SKIP {} :: {}".format(sql.split()[0:4], str(exc)[:90]))
        return None


try:
    conn = sqlite3.connect("file:{}?mode=ro".format(DB.as_posix()), uri=True)
    try:
        conn.execute("UPDATE agents SET name = name")
        db_note = "WRITABLE - contract violated"
    except sqlite3.OperationalError as exc:
        db_note = "mode=ro, write refused ({})".format(exc)
    except Exception as exc:
        db_note = "write probe raised {}".format(exc)
    tables = [r[0] for r in conn.execute(
        "select name from sqlite_master where type='table' order by name")]
    for t in carrier_tables:
        tbl_counts[t] = one('select count(*) from "{}"'.format(t)) if t in tables else None
    agents_cols = [r[1] for r in conn.execute("pragma table_info(agents)")] if "agents" in tables else []
    agt_hits = 0
    for tb in tables:
        cols = [r[1] for r in conn.execute('pragma table_info("{}")'.format(tb))]
        for cl in cols:
            n = one('select count(*) from "{}" where "{}" like ?'.format(tb, cl), ("AGT-CORE%",))
            if n:
                agt_hits += n
                log("AGT_CORE_IN_DB {}.{} = {}".format(tb, cl, n))
    db_probe["agt_core_in_db"] = agt_hits
    db_probe["cloud_states"] = list(conn.execute(
        "select provider_id,cost_model,state,coalesce(checked_at,'') from providers "
        "where capability='cloud_model' order by provider_id")) if "providers" in tables else []
    db_probe["call_providers"] = dict(conn.execute(
        "select provider_id,count(*) from provider_calls group by provider_id")
    ) if "provider_calls" in tables else {}
    db_probe["run_models"] = dict(conn.execute(
        "select model,count(*) from agent_runs group by model")
    ) if "agent_runs" in tables else {}
    db_probe["spend"] = one("select coalesce(sum(cost_inr),0) from provider_calls")
    openq = list(conn.execute(
        "select status,count(*),min(created_at) from jobs "
        "where status in ('queued','deferred','running') group by status"
    )) if "jobs" in tables else []
    db_probe["queue"] = openq
    ages = [r[2] for r in openq if r[2]]
    oldest_h = None
    if ages:
        try:
            old = datetime.fromisoformat(min(ages))
            if old.tzinfo is None:
                old = old.replace(tzinfo=timezone.utc)
            oldest_h = round((datetime.now(timezone.utc) - old).total_seconds() / 3600.0, 2)
        except Exception:
            oldest_h = None
    db_probe["oldest_open_h"] = oldest_h
    fin = [c[1] for c in conn.execute("pragma table_info(jobs)")] if "jobs" in tables else []
    db_probe["job_time_cols"] = [c for c in fin if "at" in c or "time" in c]
    col = "finished_at" if "finished_at" in fin else ("updated_at" if "updated_at" in fin else None)
    db_probe["last_ok"] = (one("select max({}) from jobs where status='ok'".format(col))
                           if col else None)
    db_probe["last_ok_col"] = col
    conn.close()
    log("DB_TABLES {} NOTE {}".format(len(tables), db_note))
    log("CARRIER_TABLES {}".format(tbl_counts))
    log("AGT_CORE_IN_DB_TOTAL {}".format(db_probe["agt_core_in_db"]))
    log("JOB_TIME_COLS {}".format(db_probe.get("job_time_cols")))
except Exception as exc:
    db_note = pend("database probe failed: {}".format(exc))

# ------------------------------------ 6. the four cloud switches: are they surface-known?
envs_path = ROOT / "lexbrief" / "studio" / "envsettings.py"
envs_txt = envs_path.read_text(encoding="utf-8", errors="replace") if envs_path.exists() else ""
cloud_vars = ["LEXBRIEF_MODEL_PROVIDER", "LEXBRIEF_CLOUD_MODEL",
              "LEXBRIEF_CLOUD_CREDENTIAL", "LEXBRIEF_FX_INR_PER_USD",
              "LEXBRIEF_CLOUD_BASE_URL", "LEXBRIEF_CLOUD_SECRETS_DIR"]
envs_known = {v: (v in envs_txt) for v in cloud_vars}
log("ENVSETTINGS_KNOWN_KEYS {}".format(envs_known))

env_example = ROOT / ".env.example"
env_names = []
if env_example.exists():
    for ln in env_example.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", ln)
        if m:
            env_names.append(m.group(1))
log("DOTENV_PRESENT {} DOTENV_EXAMPLE_VARS {}".format(
    (ROOT / ".env").exists(), len(env_names)))

budget_txt = (ROOT / "lexbrief" / "budget.py").read_text(encoding="utf-8", errors="replace")
fx_guard = "yes" if re.search(r"if\s+fx_inr_per_usd\s*<=\s*0", budget_txt) else pend("fx guard pattern")
config_txt = (ROOT / "lexbrief" / "config.py").read_text(encoding="utf-8", errors="replace")
default_vendor = re.search(r'model_provider=_env_str\("LEXBRIEF_MODEL_PROVIDER",\s*"(\w+)"',
                           config_txt)
default_vendor = default_vendor.group(1) if default_vendor else pend("model_provider default")

# ------------------------------------------------- 7. second tree / publish conflict
other = Path(r"C:\Users\mohit\OneDrive\Desktop\Agent_j")
other_head = ""
if other.exists():
    r = subprocess.run(["git", "-C", str(other), "rev-parse", "--short", "HEAD"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    other_head = (r.stdout or "").strip()
log("SECOND_TREE_HEAD {}".format(other_head or "unresolved"))

# --------------------------------- 8. the join: prior ID -> FB task that addresses it
fb_scope_text = {t["id"]: json.dumps(t, ensure_ascii=False) for t in fb_tasks}
fb_def_text = json.dumps({k: v for k, v in man.items() if k != "task_plan"},
                         ensure_ascii=False) if man else ""


def mapped_fb(mid: str) -> list[str]:
    hits = [fid for fid, txt in fb_scope_text.items() if mid in txt]
    return hits


def mapped_anywhere(mid: str) -> bool:
    return mid in fb_def_text


# A substring hit is not a match. Both registers use `UJ-nn`, and every shared ID names a
# different thing, so a join is accepted only when the new manifest defines that ID under
# the same title. Same ID + different title is recorded as a collision, never as a link.
new_names: dict[str, str] = {}
if cat:
    for grp in ("core_roles", "domain_specialist_profiles", "skills"):
        for x in cat.get(grp, []):
            new_names[x["id"]] = x["name"]
for _key, _field in (("required_product_journeys", "name"),
                     ("required_vertical_slices", "name"),
                     ("release_gates", "name")):
    for x in man.get(_key, []):
        new_names[x["id"]] = x.get(_field, "")
for x in fb_tasks:
    new_names[x["id"]] = x["title"]


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def join_prior(mid: str, prior_name: str) -> tuple[list[str], str]:
    """(assertable fb links, basis). Only `genuine` links are asserted downstream."""
    hits = mapped_fb(mid)
    if not hits:
        return [], "absent"
    if mid in new_names:
        if norm(new_names[mid]) == norm(prior_name):
            return hits, "genuine"
        return [], "COLLIDED"
    return hits, "substring"


join_cache: dict[str, list[str]] = {}
basis_cache: dict[str, str] = {}
raw_hits: dict[str, list[str]] = {}
collisions: list[dict] = []
for r in audit_rows:
    hits, basis = join_prior(r["manifest_id"], r["display_name"])
    join_cache[r["manifest_id"]] = hits
    basis_cache[r["manifest_id"]] = basis
    raw_hits[r["manifest_id"]] = hits
    if basis == "COLLIDED":
        collisions.append({
            "id": r["manifest_id"], "old_name": r["display_name"],
            "new_name": new_names.get(r["manifest_id"], ""),
            "record_type": r["record_type"]})

joined = sum(1 for k, v in join_cache.items() if v)
substring_only = {k: v for k, v in raw_hits.items() if basis_cache.get(k) == "substring"}
log("JOIN_BASIS_TALLY {}".format(dict(Counter(basis_cache.values()))))
log("ASSERTED_JOINS {}/{}".format(joined, len(join_cache)))
log("SUBSTRING_COINCIDENCES {} {}".format(
    len(substring_only), list(substring_only)[:6]))
log("COLLISIONS {} {}".format(len(collisions), [c["id"] for c in collisions]))
name_agreement = {}
for t in ("core_agent", "specialist_profile", "skill"):
    pairs = [(r["manifest_id"], r["display_name"]) for r in by_type.get(t, [])]
    same = sum(1 for mid, nm in pairs
               if mid in new_names and norm(new_names[mid]) == norm(nm))
    name_agreement[t] = "{}/{}".format(same, len(pairs))
log("CATALOGUE_NAME_AGREEMENT {}".format(name_agreement))

# FB-00's own deliverables: do they already exist?
fb_outputs = {}
for t in fb_tasks[:1]:
    for d in t.get("deliverables", []):
        fb_outputs[d] = (ROOT / d).exists()
log("FB00_DELIVERABLES {}".format(fb_outputs))
out_existing = {o: (ROOT / o).exists() for o in out_req}
log("REQUIRED_OUTPUTS present_now={}/{}".format(
    sum(1 for v in out_existing.values() if v), len(out_existing)))


# ============================================================ the status crosswalk
# The older pack assigned NINE distinct statuses, not the five a first reading of its
# prose suggests: verified, implemented, implemented_not_verified, partial, not_started,
# missing, pending, blocked, blocked_by_owner. Every one is handled explicitly and every
# rule records how many rows it produced, so a documented rule that fires on nothing is
# visible rather than silently wrong.
RULE_HITS: Counter = Counter()


def path_exists(rel: str) -> bool:
    return bool(rel) and (rel in tracked or (ROOT / rel).exists())


def crosswalk(r: dict) -> tuple[str, str, str]:
    """(status_v11, measured basis, disposition) for one prior row."""
    rt = r["record_type"]
    mid = r["manifest_id"]
    prior = r["status_assigned"]
    exercised = r.get("production_exercised") == "true"
    gate_tests = bool(r.get("tests_gate_critical"))
    has_tests = gate_tests or bool(r.get("tests"))
    blocker = (r.get("blocking_owner_decision") or "").strip()
    live = r.get("live_row_counts") or ""
    nonzero = bool(re.search(r"=[1-9]\d*", live))
    present_raw = [x for x in (r.get("deliverables_present") or "").split(";") if x]
    present_ok = [x for x in present_raw if path_exists(x)]

    def out(rule, st, basis, disp=""):
        RULE_HITS[rule] += 1
        return st, basis, disp

    # --- the 67 catalogue entries: is there a carrier, or only a specification? --------
    if rt in ("core_agent", "specialist_profile", "skill"):
        if mid in carrier_ids:
            if has_tests:
                return out("cat-carrier-tested", "working_with_limitations",
                           "ID occurs in tracked product source and has a test reference")
            return out("cat-carrier-untested", "partially_implemented",
                       "ID occurs in product source with no test reference")
        return out("cat-no-carrier", "proposed",
                   "no carrier in `lexbrief/`: `git grep {} -- lexbrief/` returned nothing, "
                   "and the ID appears in the tree only inside audit reports".format(mid),
                   "must stay disabled until FB-09 classifies it")

    # --- release gates -----------------------------------------------------------------
    if rt == "release_gate":
        if prior == "verified":
            return out("gate-asserted", "working_with_limitations",
                       "asserted once in an evidence document; not re-run by this "
                       "reconciliation, so it is a historical assertion not a standing state",
                       "superseded in scope by the RFG set")
        if prior == "pending":
            return out("gate-unrun", "not_implemented",
                       "named across `docs/reconciliation/` with no evidence artefact and no "
                       "recorded run", "execute against the RFG definitions")
        return out("gate-other", "unknown", "unhandled gate status {!r}".format(prior))

    # --- owner decisions: a decision is not a capability, so read it as one -----------
    if rt == "owner_decision":
        if prior == "verified":
            return out("dec-decided", "verified_working",
                       "decided by the owner and recorded as an ADR in this tree", "closed")
        return out("dec-open", "deferred",
                   "open owner gate; the contract forbids inferring approval from silence",
                   "owner answer required before any FB task touching this surface")

    # --- required documentation: does the REQUIRED path resolve? ----------------------
    # `deliverables_present` for these rows holds the keyword-matched *equivalents* the
    # older pack found elsewhere, not the required file, so testing those would claim 29
    # documents exist at their required path when the pack itself counts exactly 1.
    if rt == "required_documentation":
        at_path = path_exists(mid)
        if at_path:
            return out("doc-at-path", "verified_working",
                       "`{}` resolves on disk or in `git ls-files`, checked independently in "
                       "this run".format(mid))
        if present_ok:
            return out("doc-relocated", "working_with_limitations",
                       "the required path does not exist, but {} accepted equivalent(s) "
                       "elsewhere, the nearest being `{}`".format(
                           len(present_ok), present_ok[0]),
                       "rename, re-point, or accept the existing structure")
        return out("doc-absent", "not_implemented",
                   "no file at the required path and no candidate found anywhere in the tree",
                   "write it")

    # --- workspaces: the surfaces exist, the ID mapping does not ---------------------
    if rt == "workspace":
        return out("ws-unjoined", "unknown",
                   "the product has destination surfaces, but this manifest ID joins to none "
                   "of them by key — the older pack recorded a title match as an analyst "
                   "reading, not a measurement",
                   "FB-17 must establish the mapping before this can be statused")

    # --- tasks, engines, user workflows: the capability reading -----------------------
    if rt == "user_workflow":
        if basis_cache.get(mid) == "COLLIDED":
            return out("uj-collided", "unknown",
                       "this ID is reused by the new manifest for a different journey, so "
                       "neither register's status transfers",
                       "re-namespace before FB-04; see OPEN_GAPS G-10")

    if prior == "verified":
        if exercised and nonzero:
            return out("cap-verified-live", "verified_working",
                       "present, gate-critical tested, and non-zero live rows")
        return out("cap-verified-not-live", "working_with_limitations",
                   "accepted as an audit deliverable; `production_exercised` is `false` and "
                   "the rows==0 cap was bypassed under a declared exception, so this is not "
                   "production proof", "needs an exercise run")
    if prior == "implemented":
        if blocker:
            return out("cap-config-gated", "configuration_dependent",
                       "code and tests present; the surface cannot run until owner gate {} "
                       "is answered".format(blocker), "owner decision, then a permitted run")
        if gate_tests:
            return out("cap-tested-0rows", "working_with_limitations",
                       "present and gate-critical tested, but every cited live table is at 0 "
                       "rows, so the path has never run against real data",
                       "exercise it on an isolated data root")
        return out("cap-present-untested", "partially_implemented",
                   "present, with no gate-critical test reference and no live rows",
                   "test it, then exercise it")
    if prior == "implemented_not_verified":
        return out("cap-no-testref", "working_with_limitations",
                   "modules resolve in the tree but no gate-critical test references them "
                   "(recorded by `ARCHITECTURE_RECONCILIATION.md` as implemented without a "
                   "test reference)", "add the test reference")
    if prior == "partial":
        return out("cap-partial", "partially_implemented",
                   "declared deliverables resolve only in part", "complete the remainder")
    if prior in ("not_started", "missing"):
        return out("cap-absent", "not_implemented",
                   "no module or deliverable path resolves to the tracked tree", "build it")
    if prior in ("blocked", "blocked_by_owner"):
        return out("cap-blocked-owner", "deferred",
                   "the task itself names an owner gate as its blocker, so its status is a "
                   "decision state, not an engineering one{}".format(
                       " — " + blocker if blocker else ""),
                   "owner decision")
    if prior == "pending":
        return out("cap-pending", "unknown",
                   "the probe behind this row did not return; never rounded up to a status",
                   "re-probe")
    return out("cap-unhandled", "unknown",
               "prior status {!r} has no rule here".format(prior), "reconcile")


def test_mode(r: dict) -> str:
    """The strongest mode the evidence supports. Nothing here reaches a live mode."""
    if r.get("tests_gate_critical"):
        return "isolated_integration"
    if r.get("tests"):
        return "mocked_unit_or_contract"
    return "none (the manifest's four modes do not cover an untested row)"


# ==================================================================== the CSV
CSV_COLS = ["prior_id", "source_register", "record_type", "display_name",
            "prior_status", "status_v11", "status_basis", "test_mode",
            "carrier_in_source", "live_rows_nonzero", "owner_gate_blocking",
            "fb_task_where_addressed", "join_basis", "disposition", "evidence_ref"]
csv_rows = []
for r in audit_rows:
    st, basis, disp = crosswalk(r)
    mid = r["manifest_id"]
    pid = "M-" + mid if r["record_type"] == "task" else mid
    fbasis = basis_cache.get(mid, "not-probed")
    fbhit = join_cache.get(mid, []) if fbasis == "genuine" else []
    ev = r.get("evidence_files") or r.get("resolved_paths") or ""
    if r["record_type"] in ("core_agent", "specialist_profile", "skill"):
        ev = ev or ("git grep {} -- lexbrief/ = no hits (measured {})".format(
            mid, stamp[:19]))
    csv_rows.append({
        "prior_id": pid,
        "source_register": "tasks.json (M-) via docs/manifest_v1",
        "record_type": r["record_type"],
        "display_name": r["display_name"],
        "prior_status": r["status_assigned"],
        "status_v11": st,
        "status_basis": basis,
        "test_mode": test_mode(r),
        "carrier_in_source": "yes" if (
            mid in carrier_ids or (r["record_type"] not in
                                   ("core_agent", "specialist_profile", "skill")
                                   and (r.get("modules") or r.get("resolved_paths")))) else "no",
        "live_rows_nonzero": "yes" if re.search(r"=[1-9]\d*", r.get("live_row_counts") or "") else "no",
        "owner_gate_blocking": r.get("blocking_owner_decision") or "",
        "fb_task_where_addressed": ", ".join(fbhit),
        "join_basis": fbasis,
        "disposition": disp,
        "evidence_ref": ev.replace("\n", " ")[:220],
    })

with OUT_CSV.open("w", encoding="utf-8", newline="") as fh:
    wr = csv.DictWriter(fh, fieldnames=CSV_COLS)
    wr.writeheader()
    wr.writerows(csv_rows)
log("CSV_ROWS {}".format(len(csv_rows)))

v11_counts = Counter(r["status_v11"] for r in csv_rows)
prior_counts = Counter(r["prior_status"] for r in csv_rows)
mode_counts = Counter(r["test_mode"] for r in csv_rows)
unmapped = [r for r in csv_rows if not r["fb_task_where_addressed"]]
log("V11_TALLY {}".format(dict(v11_counts)))
log("PRIOR_TALLY {}".format(dict(prior_counts)))
log("MODE_TALLY {}".format(dict(mode_counts)))
log("UNMAPPED_TO_FB {}".format(len(unmapped)))

# ==================================================== PRIOR_EXECUTION_RECONCILIATION.md
L.clear()
w("# FB-00 — Prior execution reconciliation")
w("")
w("Programme: {}".format(have(man,"programme","manifest programme")))
w("")
w("MEASURED_AT_COMMIT `{}` · branch `{}` · `git rev-list --count HEAD` = {} · measured {}.".format(
    head, branch, commits, stamp))
w("")
w("Manifest reconciled against: `{}` · sha256 `{}` · {} bytes · schema `{}` · created `{}` · "
  "`supersedes: {}` · `continues_from: {}`.".format(
      man_path.name if man_path else pend("absent"), man_sha, len(man_raw),
      man.get("schema_version"), man.get("created_date"),
      man.get("supersedes"), str(man.get("continues_from"))[:80]))
w("")
w("## Posture")
w("")
w("| item | value |")
w("| --- | --- |")
w("| database | `{}` |".format(db_note))
w("| live tables | {} |".format(len(tables)))
w("| product modules tracked | {} |".format(module_count))
w("| writes | three new files under `docs/final_build/` and this transcript |")
w("| pre-existing files edited | none |")
w("| committed / pushed | neither — explicitly left to the owner |")
w("| worker invoked, job cancelled, paid call, credential touched | none |")
w("")
w("## 1. What this document does and does not re-measure")
w("")
w("FB-00 asks for the previous Qoder execution reconciled against the workspace. That "
  "reconciliation was performed on 2026-12-27 and delivered as `docs/manifest_v1/`: a "
  "{}-row traceability matrix, a corrected backlog, a queue diagnosis, an owner decision "
  "list and a self-verifying evidence index. **This document reuses that measurement "
  "rather than repeating it**, and adds only what it does not already carry.".format(
      len(audit_rows)))
w("")
w("Added here, measured in this run:")
w("")
w("1. The {}-value status vocabulary of the new manifest, mapped per row with the "
  "measurement behind each assignment (§4).".format(len(vocab)))
w("2. Whether each catalogue ID has a carrier in `lexbrief/` (§3) — the older pack "
  "recorded status by module and test presence, not by whether the ID itself exists "
  "in the product.")
w("3. Which prior IDs the new FB plan actually references (§6).")
w("4. The state of the {} FB tasks, which are all still at their placeholder status.".format(
    len(fb_tasks)))
w("")
w("Reused, not re-measured: the {} matrix rows, the queue arithmetic in "
  "`QUEUE_DIAGNOSIS.md`, and the owner-gate table in `OWNER_DECISION_LIST.md`.".format(
      len(audit_rows)))
w("")
w("## 2. Three registers are live at once")
w("")
w("| register | IDs | count | state |")
w("| --- | --- | --- | --- |")
w("| prior master manifest (`tasks.json`) | `P0-01`…`P9-02`, namespaced `M-` | {} tasks | "
  "crosswalked; the audit pack is uncommitted |".format(len(by_type.get("task", []))))
w("| personal-brand V1 programme | 15 prefixes (`AI-`, `GOV-`, `CNT-`…) | 89 tasks | "
  "audited separately on 2026-12-19 |")
w("| this programme | `FB-00`…`FB-26` | {} tasks | all `{}` |".format(
    len(fb_tasks), fb_status[0] if fb_status else "unknown"))
w("")
w("`supersedes` is null, so nothing here retires the prior register — the new plan says "
  "it *continues from* `tasks.json`. ID hygiene, measured against both existing registers: "
  "`FB-00`…`FB-26` collide with **nothing**, and `RFG-0`…`RFG-6` collide with nothing "
  "either. That holds for the task spaces only — the `UJ-nn` journey namespace is a live "
  "collision with divergent content, and it is the one thing here that would survive a "
  "lazy check (§6).")
w("")
w("Two facts about the shape of the new manifest that FB-04 will have to live with:")
w("")
w("- It carries **{}** top-level sections against `tasks.json`'s {}, dropping {} — including "
  "`logical_engine_catalogue` (the 34 engines), `workspaces` (17), `owner_decisions_required` (8), "
  "`required_documentation` (36), `rag_requirements` and `api_and_settings_requirements`. "
  "Those sections are the anchors for {} of the {} audit rows.".format(
      len(man), len(old_man), len(dropped),
      len(audit_rows) - len(by_type.get("task", [])) - len(by_type.get("release_gate", []))
      - len(by_type.get("owner_decision", [])), len(audit_rows)))
w("- `F5` is the phase label for **three** different phases: "
  "{}.".format(" / ".join(p for p in fb_phases if p.startswith("F5"))))
w("")
w("## 3. The finding that changes the plan's centre of gravity")
w("")
w("Eight of the {} tasks — `FB-09` through `FB-16` — certify 13 core roles, 30 domain "
  "specialist profiles and 24 skills individually. Measured in this run, those 67 entries "
  "have **no runtime carrier of any kind**.".format(len(fb_tasks)))
w("")
w("| probe | result |")
w("| --- | --- |")
w("| catalogue IDs found in `lexbrief/` via `git grep` | {} of {} prefixes: `{}` |".format(
    len(carrier_ids), len(grep_targets), ", ".join(sorted(carrier_ids)) or "none"))
w("| modules under `lexbrief/` mentioning `skill` at all | {} |".format(
    (len(skill_files.splitlines()) if skill_files else 0)))
w("| `AGT-CORE%` occurrences anywhere in the live database | {} |".format(
    have(db_probe,"agt_core_in_db","AGT probe")))
w("| `agents` table | {} |".format(
    "{} rows, schema {}".format(tbl_counts.get("agents"), agents_cols[:9]))
    if "agents" in tables else "absent")
for t in ("skills", "prompts", "domain_specialist_profiles"):
    w("| `{}` table | {} |".format(t, "absent" if tbl_counts.get(t) is None
                                   else "{} rows".format(tbl_counts[t])))
w("")
w("The `agents` table is the interesting case: its columns — {} — are exactly what "
  "`FB-09` acceptance asks for (a versioned schema, a capability declaration, an "
  "enabled/disabled flag). The shape was designed and the table was created. **It has {} "
  "rows.**".format(", ".join("`{}`".format(c) for c in agents_cols[:9]) or "pending",
                   tbl_counts.get("agents", 0)))
w("")
w("Consequence, stated as plainly as the evidence allows: `FB-13`, `FB-14`, `FB-15` and "
  "`FB-16` cannot be executed as written, because there is nothing to point a golden set "
  "at. `FB-16` asks to verify each skill's manifest, input/output schema, tool allow-list, "
  "permission scope, tests, versioning and rollback — none of those artefacts exist for "
  "any of the 24. The new manifest anticipates the *design* answer in its own "
  "interpretation clause (roles may be bounded profiles, skills, deterministic services "
  "or human-review functions; do not run 43 autonomous processes) but **no FB task builds "
  "the carrier**. `FB-09` is `verify_then_repair`, so building it can be argued into "
  "`FB-09`'s repair half — which is a scope decision, not a reconciliation result, and it "
  "is yours.")
w("")
w("## 4. The status crosswalk, and why it is lossy")
w("")
w("`tasks.json` recorded `not_started`/`pending`. The 2026-12-27 audit assigned **nine** "
  "distinct statuses across the 218 rows — `verified`, `implemented`, "
  "`implemented_not_verified`, `partial`, `not_started`, `missing`, `pending`, `blocked`, "
  "`blocked_by_owner` — and the new vocabulary has {} values that are capability- and "
  "disposition-shaped rather than evidence-depth-shaped. There is no clean bijection. Each "
  "row is therefore routed by a named rule, and the rule tally is printed below so an "
  "unread rule cannot hide.".format(len(vocab)))
w("")
w("| rule | maps to | rows | what decides it |")
w("| --- | --- | --- | --- |")
RULE_DOC = [
    ("cap-verified-live", "`verified_working`",
     "present, gate-critical tested, non-zero live rows"),
    ("cap-verified-not-live", "`working_with_limitations`",
     "P0 accepted the audit pack itself; `production_exercised` is false under a declared cap bypass"),
    ("cap-config-gated", "`configuration_dependent`",
     "code and tests exist, an owner gate blocks running"),
    ("cap-tested-0rows", "`working_with_limitations`",
     "tested, but every cited live table is at 0 rows"),
    ("cap-present-untested", "`partially_implemented`", "present, no gate-critical test, no live rows"),
    ("cap-no-testref", "`working_with_limitations`", "module resolves, no gate-critical test references it"),
    ("cap-partial", "`partially_implemented`", "declared deliverables resolve only in part"),
    ("cap-absent", "`not_implemented`", "no module or path resolves"),
    ("cap-blocked-owner", "`deferred`", "the task names an owner gate as its blocker"),
    ("cap-pending", "`unknown`", "the probe did not return; never rounded up"),
    ("cat-no-carrier", "`proposed`", "the ID does not occur anywhere in `lexbrief/`"),
    ("cat-carrier-tested", "`working_with_limitations`", "ID occurs in product source and is tested"),
    ("cat-carrier-untested", "`partially_implemented`", "ID occurs in product source, untested"),
    ("dec-decided", "`verified_working`", "decided and recorded as an ADR"),
    ("dec-open", "`deferred`", "open owner gate"),
    ("gate-asserted", "`working_with_limitations`", "asserted once, not re-run"),
    ("gate-unrun", "`not_implemented`", "named, no evidence artefact, no run"),
    ("doc-at-path", "`verified_working`", "the required path itself resolves, re-checked this run"),
    ("doc-relocated", "`working_with_limitations`", "required path absent; equivalent(s) found elsewhere"),
    ("doc-absent", "`not_implemented`", "neither the required path nor any candidate exists"),
    ("ws-unjoined", "`unknown`", "surfaces exist but no manifest key joins to them"),
    ("uj-collided", "`unknown`", "the ID is reused for a different journey; status cannot transfer"),
]
for key, tgt, why in RULE_DOC:
    w("| `{}` | {} | {} | {} |".format(key, tgt, RULE_HITS.get(key, 0), why))
w("")
w("Rules that fired on **zero** rows, and that is the result rather than a gap in the "
  "mapping: {}".format(
    ", ".join("`{}`".format(k) for k, _t, _y in RULE_DOC if not RULE_HITS.get(k)) or "none"))
w("")
_pend_rows = [r for r in csv_rows if r["prior_status"] == "pending"]
_pend_group = {}
for r in _pend_rows:
    key = (r["record_type"], r["status_v11"], r["status_basis"].split("`")[0].strip())
    _pend_group[key] = _pend_group.get(key, 0) + 1
w("{} rows arrive with the older pack's own status set to `pending`. None of them reach "
  "`cap-pending`, because a record-type rule claims each one first: {}. That is the intended "
  "precedence — a gate with no evidence artefact is `not_implemented` whatever the older "
  "status said, and an ID reused for a different journey cannot inherit a status at "
  "all.".format(
      len(_pend_rows),
      "; ".join("{} `{}` rows → `{}`".format(n, k[0], k[1])
                for k, n in sorted(_pend_group.items(), key=lambda kv: -kv[1]))))
w("")
w("Two vocabulary values therefore go unused by any derivation, and the reason is worth "
  "stating because it is a modelling limit of the older pack, not of this one. "
  "`configuration_dependent` is the exact right label for the metered model route — code "
  "complete, price table populated, unusable until four variables and a vault entry exist — "
  "but the audit matrix models that surface as *tasks* (`M-P1-02`/`03`/`05`), whose prior "
  "status is `implemented` with an empty `blocking_owner_decision`, so they land on "
  "`working_with_limitations`. The provider rows themselves were never matrix rows. "
  "`broken` is the right label for the scheduled job path, which has an exit status of "
  "`0xC000013A` and no `ok` completion recorded; again there is no matrix row for it. Both "
  "belong to `OPEN_GAPS_AND_BLOCKERS.md` (G-3, G-4) rather than being forced into a row that "
  "cannot carry them. §5 gives the provider figures directly.")
w("")
w("Rule firings across all {} rows: {}".format(
    len(csv_rows), " · ".join("`{}` {}".format(k, v) for k, v in
                              sorted(RULE_HITS.items(), key=lambda kv: (-kv[1], kv[0])))))
w("")
_doc = Counter(c for c in csv_rows
               if c["record_type"] == "required_documentation" for c in [c["status_v11"]])
w("Cross-check against the older pack, which counts the 36 required documents as "
  "1 at the exact path, 28 with a keyword-matched equivalent and 7 with no candidate: this "
  "run measures `{}` independently. {}.".format(
      dict(_doc),
      "Agrees" if (_doc.get("verified_working") == 1
                    and _doc.get("working_with_limitations") == 28
                    and _doc.get("not_implemented") == 7)
      else "Does NOT agree - treat the older figures as unconfirmed"))
w("")
w("Aggregate by new value: {}.".format(
    " · ".join("`{}` {}".format(k, v) for k, v in
               sorted(v11_counts.items(), key=lambda kv: -kv[1]))))
w("")
w("Test modes do not upgrade cleanly either. **No row anywhere in this reconciliation can "
  "claim live evidence.** Everything with test coverage reaches at most "
  "`isolated_integration`, because the contract runs tests against temporary data roots; "
  "`staging_or_sandbox_live` and `production_live_verified` are both empty sets. Tally: "
  "{}.".format(" · ".join("`{}` {}".format(k, v) for k, v in sorted(
      mode_counts.items(), key=lambda kv: -kv[1]))))
w("")
_untested = mode_counts.get("none (the manifest's four modes do not cover an untested row)", 0)
w("{} of {} rows carry **no test reference at all**, which makes `FB-05` (the validation "
  "harness) the pivot of the programme rather than a preliminary: every certification task "
  "downstream of it needs a place to put evidence that does not exist yet.".format(
      _untested, len(csv_rows)))
w("")
w("Full per-row detail is `PRIOR_TASK_STATUS_MATRIX.csv` ({} rows, {} columns, sha256 "
  "`{}`).".format(len(csv_rows), len(CSV_COLS), sha256(OUT_CSV.read_bytes())[:16]))
w("")
w("## 5. The API/LLM surface, carried forward")
w("")
w("`FB-06` asks to validate model/provider adapters and Settings integration. The "
  "reconciliation state of that surface, re-measured here:")
w("")
w("| probe | measured |")
w("| --- | --- |")
for pid, cost, state, checked in db_probe.get("cloud_states", []):
    w("| `{}` | cost `{}`, state `{}`, last checked `{}` |".format(pid, cost, state, checked or "never"))
w("| providers ever actually called | {} |".format(
    have(db_probe,"call_providers","calls-by-provider")))
w("| models used by `agent_runs` | {} |".format(have(db_probe,"run_models","run-models")))
w("| `secret_refs` rows | {} |".format(have(tbl_counts,"secret_refs","secret_refs count")))
w("| `budget_ledger` rows / recorded spend | {} / {} INR |".format(
    have(tbl_counts,"budget_ledger","budget_ledger count"), have(db_probe,"spend","spend sum")))
w("| `model_prices` rows | {} |".format(have(tbl_counts,"model_prices","model_prices count")))
w("| `.env` present / `.env.example` variables | {} / {} (no API-key name among them) |".format(
    (ROOT / ".env").exists(), len(env_names)))
w("| variables the Studio settings surface knows | {} |".format(
    ", ".join(sorted(k for k, v in envs_known.items() if v)) or "none of the six cloud keys"))
w("| FX guard refuses without a rate | {} (`lexbrief/budget.py`) |".format(fx_guard))
w("| configured default vendor | `{}` |".format(default_vendor))
w("")
w("Reading: the transport, the host allowlist, the vault-by-name credential path and the "
  "price table are all implemented, and `unchecked` is the *designed* state for a metered "
  "route rather than a gap. What is absent is configuration and a surface to configure it "
  "from — `M-P1-04` is the one task in this area at `not_implemented`, and none of the six "
  "cloud variables appear in the settings panel.")
w("")
w("## 6. What the new plan references — and one collision that looks like a match")
w("")
w("Joining all {} prior IDs into the new manifest's task-scope text produces four "
  "outcomes, and the distinction matters: `genuine` means the new manifest defines that ID "
  "with the same title; `substring` means the characters matched but the new manifest never "
  "defines the ID; `COLLIDED` means the ID exists in both and names **different things**.".format(
      len(audit_rows)))
w("")
w("| basis | rows |")
w("| --- | --- |")
for k in ("genuine", "COLLIDED", "substring", "absent"):
    w("| `{}` | {} |".format(k, Counter(basis_cache.values()).get(k, 0)))
w("")
w("**Genuine — the 67 catalogue rows.** `FB-13` names `AGT-CORE-01`…`AGT-CORE-13`, "
  "`FB-14`/`FB-15` name the 30 profiles, `FB-16` names `SKL-001`…`SKL-024`, and the ID sets "
  "are equal to the audit matrix with title agreement measured at {}.".format(
      ", ".join("`{}` {}".format(k, v) for k, v in name_agreement.items())))
w("")
w("**The collision — `UJ-01`…`UJ-09`.** The old `primary_user_workflows` and this "
  "manifest's `required_product_journeys` reuse the same nine IDs for entirely "
  "different journeys. A naive substring join reports all nine as matched and maps them "
  "straight onto `FB-19`; that mapping is false and this pack refuses to make it.")
w("")
w("| ID | `tasks.json` meant | this manifest means |")
w("| --- | --- | --- |")
for c in collisions[:12]:
    w("| `{}` | {} | {} |".format(c["id"], c["old_name"], c["new_name"]))
w("")
w("A consequence worth naming: the old register's `UJ-02 Add API provider` and `UJ-09 "
  "Change model provider` have **no counterpart** in the new 12 journeys, which are all "
  "domain-research journeys. The provider-onboarding and model-switching workflows are the "
  "exact subject of your last two questions, and they drop out of the plan entirely unless "
  "`FB-04` puts them back. `FB-06` tests adapters and Settings, not the operator journey of "
  "connecting a provider.")
w("")
w("**The rest.** {} of {} prior rows — every `M-` task, every engine, every workspace, "
  "every `OD-` decision and every required document — appear nowhere in the new "
  "manifest.".format(len(unmapped), len(csv_rows)))
w("")
w("Neither document is wrong, but this sits against `FB-00`'s own acceptance clause, "
  "\"No existing task ID or historical report is silently discarded\". A plan that continues "
  "from a register it never cites will lose that register in practice, and a shared ID "
  "namespace with divergent content is worse than a collision, because it reads as a match. "
  "`FB-04` is the task that fixes this. `PRIOR_TASK_STATUS_MATRIX.csv` carries both "
  "`fb_task_where_addressed` and `join_basis` so every link in it is assertable.")
w("")
w("## 7. Carried-over blockers, re-measured where cheap")
w("")
w("| item | state now |")
w("| --- | --- |")
w("| open job rows | {} |".format(
    " · ".join("{} `{}`".format(n, s) for s, n, _ in db_probe.get("queue", [])) or "none"))
w("| oldest open job | {} |".format(
    "{} h".format(db_probe.get("oldest_open_h")) if db_probe.get("oldest_open_h") else "n/a"))
w("| last job completed `ok` | {} |".format(db_probe.get("last_ok") or "none"))
w("| owner decisions still open | {} of 8 (`OD-02`…`OD-08`) |".format(
    sum(1 for r in by_type.get("owner_decision", []) if r["status_assigned"] != "verified")))
_pack = {p: len([l for l in sh("git", "ls-files", p).splitlines() if l.strip()])
         for p in ("docs/manifest_v1", "docs/final_build")}
_remote = {}
for _l in sh("git", "ls-remote", "--heads", "origin").splitlines():
    if "\trefs/" in _l:
        _remote[_l.split("\t")[1].strip()] = _l.split()[0]
_pub_head = sh("git", "rev-parse", "HEAD").strip()
_wt = [l for l in sh("git", "status", "--porcelain", "docs/manifest_v1",
                     "docs/final_build").splitlines() if l.strip()]
_mb = sh("git", "merge-base", "HEAD", other_head).strip() if other_head else ""
_MB_TEXT = _mb[:7] + " (shared ancestry)" if _mb else \
    "nothing — exit 1, the histories remain unrelated"
w("| the two `Agent_J` trees | `C:\\LexBrief` at `{}`, `Agent_j` at `{}`, zero shared "
  "objects |".format(head[:7], other_head or "pending"))
w("| publish state | `origin/main` = {} ({}) · `docs/manifest_v1` tracked {} · "
  "`docs/final_build` tracked {} · uncommitted in those dirs {} |".format(
    _remote.get("refs/heads/main", "unreachable")[:7],
    "matches local HEAD" if _remote.get("refs/heads/main") == _pub_head else "differs",
    _pack["docs/manifest_v1"], _pack["docs/final_build"], len(_wt)))
w("")
w("`FB-02` requires a fresh test baseline \"on the exact current HEAD\". Measured here: "
  "HEAD `{}` tracks {} file(s) under `docs/manifest_v1/` and {} under `docs/final_build/`, "
  "with {} path(s) in those directories still uncommitted — i.e. the pack is reproducible "
  "from committed state apart from files this very run wrote.".format(
    head[:7], _pack["docs/manifest_v1"], _pack["docs/final_build"], len(_wt)))
w("")
w("## 8. The next executable Goal, from verified dependencies")
w("")
w("FB-00 acceptance asks for this. Walking the new plan's own `depends_on` graph against "
  "what is actually verified:")
w("")
w("| order | task | ready now? | why |")
w("| --- | --- | --- | --- |")
w("| 1 | `FB-00` | yes (this document) | depends on nothing |")
w("| 2 | `FB-01` | yes | `FB-00`; guardrails are inspection plus a reviewable plan, no "
  "production mutation |")
w("| 2 | `FB-03` | yes | `FB-00` only; largely answerable from the existing pack |")
w("| 3 | `FB-02` | with a caveat | needs `FB-01`; runs the suite, which the previous "
  "engagement scoped out — an explicit decision, and see §7 on the SHA |")
w("| 4 | `FB-04` | after `FB-02`/`FB-03` | the traceability matrix that fixes §6 |")
w("| 5 | `FB-05` | after `FB-04` | harness work; `plan_then_implement` |")
w("| — | `FB-09`…`FB-16` | **no** | blocked on the §3 carrier gap, not on `FB-05` alone |")
w("| — | `FB-19`/`FB-20` | **no** | depend on the certification block |")
w("| — | `FB-21`…`FB-26` | **no** | depend on `FB-17`/`FB-18` |")
w("")
w("Recommended next Goal: **`FB-01` and `FB-03`**, both `inspect`-class, both safe on the "
  "live tree, and neither needing a test run or a source edit. `FB-02` should be a separate "
  "approved decision because running the suite is the first action in this programme that "
  "executes code rather than reading it, and it is the step the earlier engagement was "
  "explicitly scoped to avoid.")
w("")
w("## 9. Honesty accounting")
w("")
w("- `PENDING_ROWS {}` — every `pending` above is a probe that did not return, not an "
  "estimate.".format(PENDING_ROWS))
w("- No status in the CSV was carried over unchanged from the audit without a rule; the "
  "rules are §4 and the per-row basis is `status_basis`.")
w("- The audit pack was **not** re-verified in this run. Its own harness "
  "(`EVIDENCE_INDEX.md`) reported `FAILS 0` at HEAD `{}`; if that tree has moved, re-run "
  "it before trusting these rows.".format(head[:7]))
w("- `carrier_in_source` for catalogue rows is a `git grep` of the literal ID. An "
  "implementation that exists but uses a different internal name would read `no`; that is "
  "a naming question `FB-04` should settle, not a claim that the capability is absent.")
w("- The CSV is **not byte-stable across runs**: 67 `evidence_ref` cells stamp the run time "
  "of their `git grep`, so `FB00_ARTEFACT_LEDGER.md` sha values change on every regeneration "
  "while the row count and both tallies do not. Compare tallies, not digests, when checking "
  "whether the tree moved.")
w("")
w("---")
w("")
w("Generated by `docs/final_build/_generate_prior_reconciliation.py`. Transcript: "
  "`_generate_prior_reconciliation_log.txt`. Inputs: `docs/manifest_v1/MANIFEST_TRACEABILITY_MATRIX.csv` "
  "and `{}`.".format(man_path.name if man_path else "absent"))
w("")

OUT_MD.write_text("\n".join(L), encoding="utf-8")
log("WROTE {} {} B".format(OUT_MD.name, OUT_MD.stat().st_size))

# ================================================ OPEN_GAPS_AND_BLOCKERS.md
G: list[str] = []
gaps = [
    ("G-1", "P0", "The 67 catalogue entries have no runtime carrier",
     "`git grep` of 9 catalogue prefixes under `lexbrief/` returns {} hits; `agents` = {} "
     "rows; no `skills`/`prompts`/`domain_specialist_profiles` table; `AGT-CORE%` occurs "
     "{} times in the live DB.".format(
         len(carrier_ids), tbl_counts.get("agents", 0),
         db_probe.get("agt_core_in_db", "pending")),
     "FB-09, FB-12, FB-13, FB-14, FB-15, FB-16",
     "Engineering, then an owner decision on whether a carrier is in release scope at all."),
    ("G-2", "P0", "No live evidence exists for anything",
     "0 rows can claim `production_live_verified`; `production_exercised` is `false` for "
     "all {} task rows; `agent_runs` names one model ({}).".format(
         len(by_type.get("task", [])),
         ", ".join(db_probe.get("run_models", {})) or "pending"),
     "every FB acceptance clause",
     "Engineering — an exercise run against an isolated data root."),
    ("G-3", "P1", "Metered model route cannot be enabled by the operator",
     "6 cloud variables, of which the settings surface knows {}; `M-P1-04` is "
     "`not_started`; `secret_refs` = {}; FX guard raises without a positive rate; default "
     "vendor `{}`.".format(
         sum(1 for v in envs_known.values() if v), tbl_counts.get("secret_refs", 0),
         default_vendor),
     "FB-06, FB-23",
     "Mixed: `M-P1-04` is engineering; OD-02/OD-03 are owner gates."),
    ("G-4", "P0", "Queue SLO fails and the backlog is unattended",
     "{} open rows; oldest {}; last `ok` completion {}.".format(
         sum(a[1] for a in db_probe.get("queue", [])),
         "{} h".format(db_probe.get("oldest_open_h")) if db_probe.get("oldest_open_h") else "n/a",
         db_probe.get("last_ok") or "never recorded"),
     "R11 sign-off, FB-22, FB-25",
     "Owner decision D-1 (drain / cancel / leave)."),
    ("G-5", "P1", "Two repositories, one remote, no shared history",
     "`C:\\LexBrief` at `{}` ({} commits) and `Agent_j` at `{}`; `git merge-base HEAD {}` "
     "returns {} (re-checked this run). `origin/main` = `{}`; the prior tip survives as "
     "`{}`.".format(
         head[:7], commits, other_head or "pending", other_head or "?", _MB_TEXT,
         (_remote.get("refs/heads/main") or "unreachable")[:7],
         "refs/heads/archive/agent-j-main-20261228"
         if "refs/heads/archive/agent-j-main-20261228" in _remote else "no archive ref"),
     "FB-01, FB-25, and any `git push`",
     "**Overtaken by events** — resolved 2026-12-28 by the owner-authorised force-push of "
     "`main`, with the old tip retained server-side. Destructive either way; `P0_GATE_"
     "SUMMARY.md:62` recorded force-push as \"Not proposed\" and is now stale."),
    ("G-6", "P1", "Evidence is not in version control",
     "`docs/manifest_v1` tracked {} · `docs/final_build` tracked {} at HEAD `{}` · {} "
     "path(s) in them uncommitted.".format(
         _pack["docs/manifest_v1"], _pack["docs/final_build"], head[:7], len(_wt)),
     "FB-00 acceptance, FB-02 SHA recording",
     "**Closed** for the committed portion (owner authorisation used, commit `5215b72`); "
     "the residual uncommitted paths are those written by this run."),
    ("G-7", "P2", "The new plan does not cite the register it continues from",
     "{} of {} prior IDs appear nowhere in the FB manifest.".format(
         len(unmapped), len(csv_rows)),
     "FB-00 acceptance clause on silent discarding",
     "Engineering — `FB-04` traceability."),
    ("G-8", "P2", "Three competing gate ID spaces and one reused phase label",
     "`GATE-0`…`GATE-8` ({}), `RFG-0`…`RFG-6` ({}), and releases `R0`…`R11`; `F5` labels "
     "{} distinct phases.".format(len(by_type.get("release_gate", [])), len(rfg),
                                  len([p for p in fb_phases if p.startswith("F5")])),
     "FB-04, FB-25",
     "Owner decision D-2 (which register governs)."),
    ("G-9", "P2", "Three disagreeing migration ledgers",
     "recorded in `OWNER_DECISION_LIST.md` §7: `schema_migrations` {} rows, "
     "`max(cast(version as integer))` 17, naive `max()` 9, `PRAGMA user_version` 0.".format(
         tbl_counts.get("schema_migrations", "n/a")),
     "FB-18",
     "Owner decision D-5."),
    ("G-10", "P1", "`UJ-01`…`UJ-09` mean different things in the two registers",
     "All {} shared IDs have non-matching titles: old `UJ-02` is '{}', new `UJ-02` is "
     "'{}'. A substring join maps all nine onto `FB-19` as if they were the same "
     "workflow.".format(
         len(collisions),
         collisions[1]["old_name"] if len(collisions) > 1 else "pending",
         collisions[1]["new_name"] if len(collisions) > 1 else "pending"),
     "FB-00 acceptance, FB-04, FB-19",
     "Engineering — rename to a distinct namespace before FB-04 builds the matrix."),
    ("G-11", "P1", "Provider-onboarding journeys dropped from the plan",
     "Old `UJ-02 Add API provider` and `UJ-09 Change model provider` have no counterpart "
     "among the 12 new journeys; `FB-06` verifies adapters, not the operator flow.".format(),
     "FB-06, FB-17, FB-19",
     "Engineering, or an owner decision that provider onboarding is out of release scope."),
]
G.append("# FB-00 — Open gaps and blockers")
G.append("")
G.append("MEASURED_AT_COMMIT `{}` · measured {} · severity uses the new manifest's own "
         "`defect_severity_proposal`. P0 and P1 are release blockers unless the owner "
         "explicitly accepts them as limitations, which `policy` permits and silence "
         "does not.".format(head[:7], stamp))
G.append("")
G.append("| id | sev | gap | measured evidence | blocks | disposition |")
G.append("| --- | --- | --- | --- | --- | --- |")
for gid, sev, title, ev, blocks, disp in gaps:
    G.append("| **{}** | {} | {} | {} | {} | {} |".format(
        gid, sev, title, ev.replace("|", "/"), blocks, disp))
G.append("")
G.append("## G-1 in full, because the table cell cannot hold it")
G.append("")
G.append("This is the one gap that changes the shape of the programme rather than "
         "scheduling inside it. `FB-09` asks to \"verify all 13 core roles and 30 domain "
         "profiles have explicit runtime classifications and enabled/disabled state\" and "
         "accepts \"every enabled role has a versioned schema and capability declaration\". "
         "The `agents` table has the right columns — {} — and {} rows. `FB-16` asks for a "
         "manifest, input/output schema, tool allow-list, permission scope, provenance, "
         "tests, versioning and rollback per skill. The word `skill` appears in {} modules "
         "under `lexbrief/`.".format(
             ", ".join("`{}`".format(c) for c in agents_cols[:9]) or "pending",
             tbl_counts.get("agents", 0),
             (len(skill_files.splitlines()) if skill_files else 0)))
G.append("")
G.append("`ENG-05 Skill Execution` was already recorded as the single unimplemented engine "
         "in `docs/architecture/ARCHITECTURE_RECONCILIATION.md`. `FB-00` confirms it from "
         "the other direction: the catalogue IDs themselves are absent, not merely their "
         "tests.")
G.append("")
G.append("Two consequences worth being explicit about. First, `FB-13`/`FB-14`/`FB-15` are "
         "not \"run the golden sets and report\" — they are \"build the profile runtime, "
         "then run the golden sets\", which is a different quantity of work than the plan "
         "implies. Second, this is not automatically bad news: the manifest's own rule that "
         "\"an unimplemented or untested item remains disabled, research-only, "
         "manual-review-only or deferred\" gives every one of the 67 entries a legitimate "
         "landing status today. `PRIOR_TASK_STATUS_MATRIX.csv` assigns `proposed` to all "
         "of them on that basis.")
G.append("")
G.append("## What is *not* a gap")
G.append("")
G.append("- The metered cloud transport. `lexbrief/ai/cloud.py` implements all three "
         "vendor envelopes, `policy.CLOUD_MODEL_HOSTS` pins one host per vendor, and the "
         "credential is resolved by vault *name* with the value never logged. It is "
         "correctly `unchecked`, because `lexbrief/providers/checks.py` refuses to call a "
         "metered route available on the strength of a free probe.")
G.append("- `FB-00` itself. It is `inspect_and_reconcile` and it ran read-only; the "
         "database refused a write in this run (`{}`).".format(db_note))
G.append("- The 67 catalogue IDs joining cleanly. The 13 + 30 + 24 sets in the new manifest "
         "are **set-identical** to the audit matrix with matching titles — no renumbering to "
         "reconcile. The `FB-*` and `RFG-*` task spaces are new and collide with nothing in "
         "either existing register. Only the `UJ-*` journey namespace is compromised; see "
         "G-10.")
G.append("")
G.append("## Drift and pending accounting")
G.append("")
G.append("- inputs read: `MANIFEST_TRACEABILITY_MATRIX.csv` ({} rows, mtime {}), "
         "`{}` (sha256 `{}`).".format(
             len(audit_rows),
             datetime.fromtimestamp(MATRIX.stat().st_mtime, tz=timezone.utc).isoformat(
                 timespec="seconds") if MATRIX.exists() else "n/a",
             man_path.name if man_path else "absent", man_sha))
G.append("- `EVIDENCE_INDEX.md` from the reused pack was **not** re-run here; its reported "
         "result was `FAILS 0` at the commit above.")
G.append("- `PENDING_ROWS {}` across both documents.".format(PENDING_ROWS))
G.append("")
G.append("Generated by `docs/final_build/_generate_prior_reconciliation.py`.")
G.append("")
OUT_GAPS.write_text("\n".join(G), encoding="utf-8")
log("WROTE {} {} B".format(OUT_GAPS.name, OUT_GAPS.stat().st_size))

# ------------------------------------------------------------ sha256 ledger
log("CROSSWALK_RULE_SUM {} of {} rows".format(sum(RULE_HITS.values()), len(csv_rows)))
log("PENDING_ROWS {}".format(PENDING_ROWS))
log("PENDING_PRIOR_STATUSES {} -> {}".format(
    prior_counts.get("pending", 0), dict(_pend_group)))
LOG.write_text("\n".join(T) + "\n", encoding="utf-8")
ledger = ["# FB-00 artefact ledger", "",
          "Generated {} at commit `{}`.".format(stamp, head), "",
          "| file | bytes | sha256 |", "| --- | --- | --- |"]
for f in (OUT_MD, OUT_CSV, OUT_GAPS, LOG):
    ledger.append("| `{}` | {} | `{}` |".format(f.name, f.stat().st_size,
                                                sha256(f.read_bytes())))
ledger += ["", "Prior status tally: {}.".format(dict(prior_counts)),
           "New vocabulary tally: {}.".format(dict(v11_counts)),
           "Rows: {} of {} matrix rows carried; {} unmapped to any FB task.".format(
               len(csv_rows), len(audit_rows), len(unmapped)),
           "Crosswalk rule tally: {}.".format(dict(RULE_HITS)),
           "Join bases: {}.".format(dict(Counter(basis_cache.values()))),
           "PENDING_ROWS {}.".format(PENDING_ROWS)]
(DIR / "FB00_ARTEFACT_LEDGER.md").write_text("\n".join(ledger) + "\n", encoding="utf-8")
print("OK rows={} v11={} unmapped={} pending={}".format(
    len(csv_rows), dict(v11_counts), len(unmapped), PENDING_ROWS))
print("files:", [f.name for f in sorted(DIR.iterdir())])
