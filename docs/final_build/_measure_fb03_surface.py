"""FB-03 - live application surface inventory (read-only).

Writes only inside docs/final_build/. Emits WORKSPACE_AND_API_INVENTORY.csv,
ENGINE_TO_MODULE_TRACEABILITY.csv and _fb03_measurements.json, then renders
AS_BUILT_APPLICATION_MAP.md from the same measured values so no figure in the
document is retyped.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\LexBrief")
DIR = ROOT / "docs" / "final_build"
PROD_DB = ROOT / "data" / "lexbrief.db"
TASKS_JSON = Path(r"C:\Users\mohit\Downloads\tasks.json")
FB_MANIFEST = Path(r"C:\Users\mohit\Downloads\LexBrief_Final_Build_and_Validation_Plan.json")

T: list[str] = []
PENDING: list[str] = []


def log(l: str) -> None:
    T.append(l)
    print(l)


def sh(args, cwd=ROOT):
    try:
        r = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=240)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:                                        # noqa: BLE001
        return -1, "probe-failed: {}: {}".format(type(e).__name__, e)


def git(*a):
    return sh(["git"] + list(a))


def pend(why):
    PENDING.append(why)
    return "pending"


rc, HEAD = git("rev-parse", "HEAD")
HEAD = HEAD.strip()
rc, out = git("ls-files", "lexbrief", "scripts", "tests", "*.py")
TRACKED_PY = [p for p in out.splitlines() if p.endswith(".py")]
rc, out = git("ls-files")
TRACKED = [p for p in out.splitlines() if p]
log("HEAD {} tracked {} py {}".format(HEAD[:7], len(TRACKED), len(TRACKED_PY)))

LB = [p for p in TRACKED if p.startswith("lexbrief/")]
log("LEXBRIEF_FILES {}".format(len(LB)))


def read(rel):
    try:
        return (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    except Exception:                                             # noqa: BLE001
        return ""


LB_TEXT = {p: read(p) for p in LB}
TESTS = [p for p in TRACKED if p.startswith("tests/") and p.endswith(".py")]
TEST_TEXT = {p: read(p) for p in TESTS}
log("CORPUS loaded: lexbrief {} files, tests {} files".format(len(LB_TEXT), len(TEST_TEXT)))


# ------------------------------------------------------------------ entry points
entry = {}
rc, out = git("ls-files", "lexbrief", "scripts", "root")
cand = [p for p in out.split() if re.search(r"(__main__|app|desktop|worker|cli|run_|launch|studio)",
                                            Path(p).stem, re.I)]
mains = []
for p in TRACKED:
    if not p.endswith(".py"):
        continue
    src = read(p)
    if re.search(r"^def main\(", src, re.M) or 'if __name__ == "__main__"' in src:
        mains.append(p)
entry["executable_modules"] = len(mains)
entry["sample_executables"] = mains[:12]
desktop = [p for p in TRACKED if re.search(r"desktop|qt|gui", p, re.I)]
entry["desktop_files"] = desktop[:10]
entry["qapplication_sites"] = [p for p in LB if "QApplication" in read(p)]
log("ENTRY_POINTS executables={} qapplication_in={}".format(
    entry["executable_modules"], entry["qapplication_sites"]))

# ---------------------------------------------------------------- web route map
routes = []
for p in LB:
    src = read(p)
    for m in re.finditer(r"@(?:[A-Za-z_]+)\.(route|get|post|put|delete|patch)\(\s*[\"']([^\"']+)[\"']",
                         src):
        line = src.count("\n", 0, m.start()) + 1
        verb = m.group(1) if m.group(1) != "route" else "ANY"
        routes.append({"path": m.group(2), "method": verb.upper(),
                       "module": p, "line": line})
for p in LB:                                                     # add_url_rule form
    for m in re.finditer(r"add_url_rule\(\s*[\"']([^\"']+)[\"'](?:\s*,\s*[\"']([^\"']*)[\"'])?",
                         read(p)):
        routes.append({"path": m.group(1), "method": "ANY", "module": p, "line": 0})
log("ROUTES {} across {} modules".format(len(routes), len({r["module"] for r in routes})))

blueprints = defaultdict(list)
for p in LB:
    for m in re.finditer(r"(\w+)\s*=\s*Blueprint\(\s*[\"']([^\"']+)[\"']", read(p)):
        blueprints[m.group(2)].append(m.group(1) + "@" + p)
rc, out = git("grep", "-n", "register_blueprint")
REG = out.splitlines()
log("BLUEPRINTS defined={} register_sites={}".format(len(blueprints), len(REG)))
unreg = []
for name, where in blueprints.items():
    registered = False
    for site in LB:
        for m in re.finditer(r"register_blueprint\(\s*([A-Za-z_][A-Za-z0-9_]*)", LB_TEXT[site]):
            for w in where:                       # "var@file"
                if m.group(1) == w.split("@")[0]:
                    registered = True
    if not registered:
        unreg.append(name)
log("BLUEPRINTS_NEVER_REGISTERED {}".format(unreg or "none"))

route_paths = sorted({r["path"] for r in routes})
log("ROUTE_PATHS {} sample {}".format(len(route_paths), route_paths[:10]))

# ------------------------------------------------------- desktop destinations
dest_ids, dest_labels, dest_titles = [], [], []
for p in LB:
    src = LB_TEXT[p]
    m = re.search(r"DESTINATIONS[^=]*=\s*[\(\[]", src)
    if m:
        body = src[m.start():]
        pairs = re.findall(r'"id":\s*"([^"]+)"[^}]*?"title":\s*"([^"]+)"', body, re.S)
        if pairs:
            dest_ids = [i for i, _ in pairs]
            dest_titles = [t for _, t in pairs]
            dest_labels = [i + "|" + t for i, t in pairs]
            entry["destinations_module"] = p
            entry["destination_count"] = len(pairs)
            entry["destination_ids"] = dest_ids
            break
log("DESTINATIONS module={} entries={}".format(
    entry.get("destinations_module", "not found"), len(dest_ids)))

# ------------------------------------------------- engines -> module traceability
td = json.load(open(str(TASKS_JSON), encoding="utf-8"))
engines = td["logical_engine_catalogue"]
workspaces = td["workspaces"]
log("CATALOGUE engines={} workspaces={}".format(len(engines), len(workspaces)))

STOP = set("the a an of and or for to in on at by with from that this it is as data".split())


def tokens(name):
    return [w for w in re.findall(r"[A-Za-z]{4,}", name.lower()) if w not in STOP]


priors = {}
pm = ROOT / "docs" / "reconciliation" / "IMPLEMENTATION_STATUS_MATRIX.csv"
if pm.exists():
    for r in csv.DictReader(pm.open(encoding="utf-8")):
        key = (r.get("engine_id") or r.get("id") or "").strip()
        if key:
            priors[key] = r
log("PRIOR_ENGINE_MATRIX rows={}".format(len(priors)))

db = {}
try:
    conn = sqlite3.connect("file:{}?mode=ro".format(PROD_DB.as_posix()), uri=True)
    tables = [r[0] for r in conn.execute(
        "select name from sqlite_master where type='table' and name not like 'sqlite_%'")]
    for t in tables:
        try:
            db[t] = conn.execute('select count(*) from "%s"' % t).fetchone()[0]
        except Exception:                                         # noqa: BLE001
            db[t] = None
    entry["carrier_tables"] = {}
    for t in ("agents", "expert_profiles", "brand_profiles", "editorial_profiles",
              "profile_proposals", "skills", "prompts", "tools", "tool_registry",
              "knowledge_entries", "source_registry"):
        entry["carrier_tables"][t] = db.get(t, "no table")
        if t in db:
            cols = [r[1] for r in conn.execute('pragma table_info("%s")' % t)]
            entry["carrier_tables"][t] = {"rows": db[t], "cols": cols[:12]}
    entry["scheduler_tables"] = {t: db.get(t) for t in ("jobs", "schedules", "incidents",
                                                        "audit_log", "budget_ledger")}
    conn.close()
    log("DB tables={} rows={}".format(len(db), sum(v for v in db.values() if v)))
    log("CARRIER_TABLES {}".format(json.dumps(
        {k: (v if not isinstance(v, dict) else v["rows"])
         for k, v in entry["carrier_tables"].items()})))
except Exception as e:                                            # noqa: BLE001
    entry["carrier_tables"] = pend("carrier table probe")
    log("DB probe failed {}".format(e))

engine_rows = []
LB_STEM = {Path(p).stem for p in LB}
for e in engines:
    eid, name = e["id"], e["name"]
    prior = priors.get(eid, {})
    prior_status = prior.get("status", "pending")
    claimed = [c.strip() for c in prior.get("modules", "").split(";") if c.strip()]
    present, absent = [], []
    for c in claimed:
        full = "lexbrief/" + c if not c.startswith("lexbrief/") else c
        (present if full in LB and LB_TEXT.get(full) is not None else absent).append(c)
    refs = prior.get("persistence_tables_measured", "")
    tables = dict(re.findall(r"([a-z_]+)=(\d+)", refs))
    live = {t: db.get(t, "no table") for t in tables}
    nonzero = [t for t, v in live.items() if isinstance(v, int) and v > 0]
    tested = sorted({tp for tp in TESTS
                     for c in claimed
                     if Path("lexbrief/" + c).stem in TEST_TEXT[tp]})
    if not claimed:
        derived = "no_module_claimed"
    elif absent:
        derived = "module_missing"
    elif tested and nonzero:
        derived = "present_tested_with_live_rows"
    elif tested:
        derived = "present_tested_zero_live_rows"
    else:
        derived = "present_untested"
    engine_rows.append({
        "engine_id": eid, "engine_name": name, "priority": e.get("priority", ""),
        "p0_claimed_modules": ";".join(claimed) or "none",
        "modules_present_now": "{}/{}".format(len(present), len(claimed)),
        "modules_absent_now": ";".join(absent) or "none",
        "test_modules": ";".join(Path(t).name for t in tested[:4]) or "none",
        "test_module_count": len(tested),
        "persistence_tables": refs or "none",
        "persistence_rows_now": json.dumps(live, default=str) if live else "none",
        "tables_nonzero": len(nonzero),
        "derived_state": derived,
        "prior_p0_status": prior_status,
        "agree": "pending" if not claimed else ("yes" if not absent else "DRIFT"),
        "evidence": "paths re-tested against git ls-files at {} and row counts from the "
                    "live database opened mode=ro".format(HEAD[:7]),
    })
drift = sum(1 for r in engine_rows if r["agree"] == "DRIFT")
log("ENGINE_ROWS {} state={} drift_vs_p0={}".format(
    len(engine_rows), dict(Counter(r["derived_state"] for r in engine_rows)), drift))

# ------------------------------------------------ destination -> real route join
DEST_ROUTES = {}
for i in dest_ids:
    key = i.split(":")[0]
    pat = re.compile(r"(^|/|-|_)" + re.escape(key) + r"($|/|-|_|\b)", re.I)
    per_mod, paths = Counter(), []
    for r in routes:
        if pat.search(r["path"]) or pat.search(r["module"]):
            per_mod[r["module"]] += 1
        if pat.search(r["path"]):
            paths.append(r["path"])
    DEST_ROUTES[i] = {"by_module": dict(per_mod), "paths": sorted(set(paths))}
log("DEST_ROUTE_JOIN destinations={} with_own_route_paths={}".format(
    len(DEST_ROUTES), sum(1 for v in DEST_ROUTES.values() if v["paths"])))
DEST_BY_TITLE = dict(zip(dest_titles, [DEST_ROUTES.get(i, {}) for i in dest_ids]))

# ------------------------------------------------------------ workspace inventory
ws_rows = []
for w in workspaces:
    uid, uname = w["id"], w["name"]
    n = re.sub(r"[^a-z0-9]", "", uname.lower())
    title_hit = [d for d in dest_titles
                 if n and (n in re.sub(r"[^a-z0-9]", "", d.lower())
                           or re.sub(r"[^a-z0-9]", "", d.lower()) in n)]
    id_hit = uid in dest_ids
    tk = [t for t in tokens(uname) if len(t) > 3]
    mods = sorted({p for p in LB if any(t in Path(p).stem.lower() for t in tk)})
    rts = sorted({r["path"] for r in routes
                  if any(t in r["path"].lower() or t in r["module"].lower() for t in tk)})
    ws_rows.append({
        "workspace_id": uid, "workspace_name": uname, "purpose": w.get("purpose", "")[:160],
        "desktop_destination_title": ";".join(title_hit) or "none",
        "desktop_destination_id": (dest_ids[dest_titles.index(title_hit[0])]
                                   if title_hit else "none"),
        "id_in_destinations": "yes" if id_hit else "no",
        "candidate_modules": ";".join(mods[:5]) or "none",
        "candidate_routes": ";".join(rts[:6]) or "none",
        "module_count": len(mods), "route_count": len(rts),
        "dest_own_route_paths": ";".join(
            DEST_BY_TITLE.get(title_hit[0] if title_hit else "", {}).get("paths", []))[:220]
        if title_hit else "no_destination_match",
        "dest_route_counts": json.dumps(
            DEST_BY_TITLE.get(title_hit[0] if title_hit else "", {}).get("by_module", {}),
            default=str) if title_hit else "none",
        "join_confidence": "",
    })
rcs = Counter(r["route_count"] for r in ws_rows)
sat = {n for n, c in rcs.items() if c >= 3}
for r in ws_rows:
    if r["id_in_destinations"] == "yes":
        r["join_confidence"] = "id"
    elif r["desktop_destination_title"] != "none":
        r["join_confidence"] = "title"
    elif r["route_count"] in sat or r["module_count"] in sat:
        r["join_confidence"] = ("UNRELIABLE generic-token match (count saturated at {} of "
                                "{} routes)".format(r["route_count"], len(routes)))
    else:
        r["join_confidence"] = "weak-name-heuristic"
log("WORKSPACE_JOIN_CONFIDENCE {}".format(
    dict(Counter(r["join_confidence"].split(" (")[0] for r in ws_rows))))
log("WORKSPACES ids={} destination_ids={} id_join={} title_join={} with_routes={}".format(
    len(workspaces), len(dest_ids),
    sum(1 for r in ws_rows if r["id_in_destinations"] == "yes"),
    sum(1 for r in ws_rows if r["desktop_destination_title"] != "none"),
    sum(1 for r in ws_rows if r["route_count"])))

# --------------------------------------------------------- stubs, dead, duplicate
stubs, todos = [], []
for p in LB:
    src = read(p)
    if re.search(r"NotImplementedError|TODO|FIXME|placeholder|stub", src, re.I):
        n = len(re.findall(r"NotImplementedError", src))
        t = len(re.findall(r"TODO|FIXME", src, re.I))
        (stubs if n else todos).append({"module": p, "not_implemented": n, "todo": t})
log("STUB_MODULES {} TODO_ONLY_MODULES {}".format(len(stubs), len(todos)))
dupe = Counter(Path(p).name for p in LB)
log("DUPLICATE_FILE_NAMES {}".format(
    {k: v for k, v in dupe.items() if v > 1}))
conn_sites = []
for p in LB:
    src = read(p)
    if "sqlite3.connect" in src and not p.startswith("lexbrief/storage/"):
        conn_sites.append({"module": p, "count": src.count("sqlite3.connect")})
log("SQLITE_CONNECT_OUTSIDE_STORAGE {}".format(conn_sites))

migr = [p for p in LB if re.search(r"migrations", Path(p).name)]
log("MIGRATION_MODULES {} -> {}".format(len(migr), [Path(m).name for m in migr]))

adapters = sorted({p for p in LB if p.startswith("lexbrief/scraper/sources/")})
distribute = sorted({p for p in LB if p.startswith("lexbrief/distribute/")})
log("SCRAPER_SOURCE_ADAPTERS {} DISTRIBUTE_ADAPTERS {}".format(
    len(adapters), len(distribute)))

# ---------------------------------------- is this the tree Qoder previously touched
rc, HEAD = git("rev-parse", "HEAD")
ORIGIN = ""
cmp_ = {}


def tree_of(ref):
    rc, out = git("ls-tree", "-r", ref, "--", "lexbrief")
    d = {}
    for l in out.splitlines():
        mm = re.match(r"^\d+ blob ([0-9a-f]{40})\t(.*)$", l)
        if mm:
            d[mm.group(2)] = mm.group(1)
    return d


ours = tree_of("HEAD")
for side, ref in (("published_archive_114e9d5", "114e9d52c982fb24b7fb3e45c1fd17b4b5e346d1"),):
    theirs = tree_of(ref)
    common = set(ours) & set(theirs)
    cmp_[side] = {"their_files": len(theirs), "our_files": len(ours),
                  "common": len(common),
                  "identical_blobs": sum(1 for p in common if ours[p] == theirs[p]),
                  "differing_blobs": sum(1 for p in common if ours[p] != theirs[p]),
                  "only_in_head": len(set(ours) - set(theirs)),
                  "only_in_theirs": len(set(theirs) - set(ours)),
                  "only_in_theirs_sample": sorted(set(theirs) - set(ours))[:8]}
    log("TREE {} probe_rc={} files_theirs={} files_ours={}".format(
        side, rc, len(theirs), len(ours)))
log("TREE_IDENTITY {}".format(json.dumps(cmp_, default=str)[:700]))

# FB-00 measurement at the previous HEAD, for reconciliation
fb00 = {}
try:
    fb00 = json.loads((ROOT / "docs" / "final_build" / "_fb01_measurements.json")
                      .read_text(encoding="utf-8"))
except Exception:                                               # noqa: BLE001
    fb00 = {}

# ------------------------------------------------------------------------ writes
with (DIR / "WORKSPACE_AND_API_INVENTORY.csv").open("w", encoding="utf-8", newline="") as fh:
    wr = csv.DictWriter(fh, fieldnames=list(ws_rows[0].keys()))
    wr.writeheader()
    wr.writerows(ws_rows)
with (DIR / "ENGINE_TO_MODULE_TRACEABILITY.csv").open("w", encoding="utf-8", newline="") as fh:
    wr = csv.DictWriter(fh, fieldnames=list(engine_rows[0].keys()))
    wr.writeheader()
    wr.writerows(engine_rows)
payload = {
    "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
    "head": HEAD, "tracked": len(TRACKED), "lexbrief_files": len(LB),
    "python_modules_tracked": len(TRACKED_PY),
    "entry": entry, "routes": routes, "route_count": len(routes),
    "routes_by_module": dict(Counter(r["module"] for r in routes).most_common(12)),
    "blueprints": {k: v for k, v in blueprints.items()},
    "dest_route_join": DEST_ROUTES,
    "blueprints_unregistered": unreg, "destinations": dest_labels,
    "engines": engine_rows, "workspaces": ws_rows, "db_rows": db,
    "stubs": stubs[:20], "todo_modules": [s["module"] for s in todos[:20]],
    "todo_count": len(todos), "duplicate_names": {k: v for k, v in dupe.items() if v > 1},
    "connect_outside_storage": conn_sites, "migration_modules": migr,
    "adapters": {"scraper": len(adapters), "distribute": len(distribute)},
    "tree_identity": cmp_, "fb01": {k: fb00.get(k) for k in
                                    ("head", "oldest_open_job_h", "isolation", "guards")
                                    if fb00},
}
(DIR / "_fb03_measurements.json").write_text(json.dumps(payload, indent=1, default=str),
                                             encoding="utf-8")
log("PENDING {}".format(PENDING or "none"))
log("WROTE WORKSPACE_AND_API_INVENTORY.csv ({} rows) ENGINE_TO_MODULE_TRACEABILITY.csv "
    "({} rows)".format(len(ws_rows), len(engine_rows)))
print("files:", [f.name for f in sorted(DIR.iterdir())])
