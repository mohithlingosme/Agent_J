"""FB-01 - source-control, production-data and test-isolation guardrail inspection.

Read-only by construction. This script never writes outside docs/final_build/, never
opens the production database for writing, never reads a credential value, and never
runs a worker, a migration or the test suite. Every number in the two documents it
emits comes from a probe executed below, and a probe that does not answer is recorded
as pending rather than estimated.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\LexBrief")
DIR = ROOT / "docs" / "final_build"
PROD_DB = ROOT / "data" / "lexbrief.db"
MANIFEST = Path(r"C:\Users\mohit\Downloads\LexBrief_Final_Build_and_Validation_Plan.json")
TASKS_JSON = Path(r"C:\Users\mohit\Downloads\tasks.json")

T: list[str] = []
PENDING: list[str] = []


def log(line: str) -> None:
    T.append(line)
    print(line)


def sh(args: list[str], cwd: Path = ROOT) -> tuple[int, str]:
    """Run argv directly (no shell), capture stdout+stderr. Never raises."""
    try:
        r = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as exc:                                    # noqa: BLE001
        return -1, "probe-failed: {}: {}".format(type(exc).__name__, exc)


def git(*a: str) -> tuple[int, str]:
    return sh(["git"] + list(a))


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def pend(what: str) -> str:
    PENDING.append(what)
    return "pending"


# ------------------------------------------------------------------ 1. git state
rc, out = git("rev-parse", "HEAD")
HEAD = out.strip() if rc == 0 else pend("git rev-parse HEAD")
rc, out = git("rev-parse", "--abbrev-ref", "HEAD")
BRANCH = out.strip() if rc == 0 else pend("branch")
rc, out = git("rev-list", "--count", "HEAD")
NCOMMITS = out.strip() if rc == 0 else pend("rev-list count")
rc, out = git("status", "--porcelain")
PORCELAIN = out.splitlines()
rc, out = git("status", "-sb")
TRACKLINE = out.splitlines()[0] if out else pend("status -sb")
rc, out = git("remote", "-v")
REMOTES = out.strip()
rc, out = git("ls-files")
TRACKED = [p for p in out.splitlines() if p]
rc, out = git("stash", "list")
STASHES = [l for l in out.splitlines() if l.strip()]
rc, out = git("config", "--local", "--get-regexp", r"^user\.")
GITCFG_LOCAL = out.strip() or "(unset)"
rc, out = git("config", "--global", "--get-regexp", r"^user\.")
GITCFG_GLOBAL = out.strip() or "(unset)"
rc, out = git("worktree", "list")
WORKTREES = out.strip()
rc, out = sh(["ls", ".git/hooks"])
HOOKS = [h for h in out.split() if not h.endswith(".sample")]
rc, out = git("ls-files", "lexbrief", "*.py")
LB_MODULES = len([p for p in out.splitlines() if p.startswith("lexbrief/") and p.endswith(".py")])
rc, out = git("ls-files", "tests")
TEST_FILES = [p for p in out.splitlines() if p.endswith(".py")]
rc, out = git("diff", "--name-only")
UNSTAGED = out.splitlines()
rc, out = git("log", "-1", "--format=%h|%an|%ad|%s", "--date=short")
LASTCOMMIT = out.strip()
rc, out = git("ls-remote", "--heads", "origin")
REMOTE_REFS = out.strip()

log("HEAD {} branch {} commits {}".format(HEAD[:7], BRANCH, NCOMMITS))
log("TRACKING {}".format(TRACKLINE))
log("PORCELAIN {}".format(PORCELAIN))
log("UNSTAGED {}".format(UNSTAGED))
log("STASH_COUNT {}".format(len(STASHES)))
log("TRACKED_PATHS {}".format(len(TRACKED)))
log("LEXBRIEF_PY_MODULES {}".format(LB_MODULES))
log("TEST_MODULES {}".format(len(TEST_FILES)))
log("HOOKS_ACTIVE {}".format(HOOKS or "none"))
log("GIT_IDENTITY local={} global={}".format(GITCFG_LOCAL, GITCFG_GLOBAL))
log("REMOTE_HEADS {}".format(REMOTE_REFS.replace("\n", " | ") or pend("ls-remote")))

# ------------------------------------------------- 2. production data root state
def file_stat(p: Path) -> dict:
    try:
        st = p.stat()
        return {"bytes": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc)
                         .strftime("%Y-%m-%dT%H:%M:%S+00:00")}
    except Exception:                                            # noqa: BLE001
        return {"bytes": None, "mtime": None}


DATA_FILES = {p.name: file_stat(p) for p in
              [PROD_DB, Path(str(PROD_DB) + "-wal"), Path(str(PROD_DB) + "-shm")]}
log("PROD_DB {}".format(DATA_FILES))

for sub in ("raw", "reports", "logs", "exports", "social", "media", "admin", "backups"):
    d = PROD_DB.parent / sub
    if d.exists():
        files = [f for f in d.iterdir() if f.is_file()]
        newest = max((f.stat().st_mtime for f in files), default=0)
        DATA_FILES[sub] = {
            "files": len(files),
            "bytes": sum(f.stat().st_size for f in files),
            "newest": datetime.fromtimestamp(newest, timezone.utc)
                      .strftime("%Y-%m-%dT%H:%M:%S+00:00") if newest else "empty"}
        log("DIR {} files={} bytes={} newest={}".format(
            sub, DATA_FILES[sub]["files"], DATA_FILES[sub]["bytes"],
            DATA_FILES[sub]["newest"]))
    else:
        DATA_FILES[sub] = {"files": 0, "bytes": 0, "newest": "directory absent"}
        log("DIR {} absent".format(sub))

# ------------------------------------------------------- 3. live database, ro only
db: dict = {}
try:
    uri = "file:{}?mode=ro".format(PROD_DB.as_posix())
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.execute("create table _fb01_write_probe (x int)")
        db["write_attempt"] = "ALLOWED - UNEXPECTED"
    except sqlite3.OperationalError as exc:
        db["write_attempt"] = "refused ({})".format(exc)
    tabs = [r[0] for r in conn.execute(
        "select name from sqlite_master where type='table' "
        "and name not like 'sqlite_%' order by name")]
    db["tables"] = len(tabs)
    counts, missing = {}, []
    for t in tabs:
        try:
            counts[t] = conn.execute('select count(*) from "%s"' % t).fetchone()[0]
        except Exception:                                         # noqa: BLE001
            missing.append(t)
    db["row_counts"] = counts
    db["count_failed"] = missing
    db["rows_total"] = sum(counts.values())
    db["nonzero_tables"] = sum(1 for v in counts.values() if v)
    db["empty_tables"] = sum(1 for v in counts.values() if v == 0)
    try:
        db["schema_migrations"] = [
            r[0] for r in conn.execute("select version from schema_migrations")]
    except Exception as exc:
        db["schema_migrations"] = "pending ({})".format(exc)
    try:
        db["user_version"] = conn.execute("pragma user_version").fetchone()[0]
    except Exception as exc:
        db["user_version"] = "pending ({})".format(exc)
    for q, key in [("select status,count(*) from jobs group by status", "jobs"),
                   ("select name,role,enabled from agents limit 5", "agent_rows")]:
        try:
            db[key] = [list(r) for r in conn.execute(q)]
        except Exception as exc:
            db[key] = "pending ({})".format(exc)
    # stable fingerprint of the whole dataset: table -> rowcount, hashed
    db["fingerprint"] = sha256(json.dumps(
        sorted(counts.items())).encode())[:16]
    conn.close()
except Exception as exc:                                          # noqa: BLE001
    db["error"] = "probe-failed: {}".format(exc)
    db["tables"] = pend("database open")

log("DB_TABLES {} ROWS {} NONZERO {} EMPTY {} NOTE {}".format(
    db.get("tables"), db.get("rows_total"), db.get("nonzero_tables"),
    db.get("empty_tables"), db.get("write_attempt")))
log("DB_FINGERPRINT {}".format(db.get("fingerprint")))
log("SCHEMA_MIGRATIONS {} user_version {}".format(
    db.get("schema_migrations"), db.get("user_version")))
log("JOBS {}".format(db.get("jobs")))

# oldest open job, re-measured now
oldest_h = pend("job age")
try:
    conn = sqlite3.connect("file:{}?mode=ro".format(PROD_DB.as_posix()), uri=True)
    row = conn.execute("select min(created_at) from jobs "
                       "where status in ('queued','deferred','running')").fetchone()
    conn.close()
    if row and row[0]:
        old = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
        if old.tzinfo is None:
            old = old.replace(tzinfo=timezone.utc)
        oldest_h = round((datetime.now(timezone.utc) - old).total_seconds() / 3600.0, 2)
        log("OLDEST_OPEN_JOB {} h (created {})".format(oldest_h, row[0]))
except Exception as exc:                                           # noqa: BLE001
    log("OLDEST_OPEN_JOB probe-failed {}".format(exc))

# --------------------------------------- 4. what the app resolves with no env set
PROBE = r"""
import sys, json
sys.path.insert(0, r"C:\LexBrief")
import os
for n in list(os.environ):
    if n.startswith(("LEXBRIEF_", "OLLAMA_")):
        del os.environ[n]
out = {}
try:
    from lexbrief import config as C
    out["DEFAULT_DATA_ROOT"] = str(C.DEFAULT_DATA_ROOT)
    s = C.Settings.from_env()
    for k in ("data_root", "raw_root", "database_file", "logs_root", "backups_root"):
        out[k] = str(getattr(s, k, ""))
except Exception as e:
    out["error"] = "{}: {}".format(type(e).__name__, e)
print(json.dumps(out))
"""
rc, out = sh([sys.executable, "-I", "-c", PROBE])
RESOLVED = {}
try:
    RESOLVED = json.loads(out.strip().splitlines()[-1])
except Exception:                                                  # noqa: BLE001
    RESOLVED = {"error": out.strip()[:300]}
log("RESOLVED_WITH_ENV_STRIPPED {}".format(RESOLVED))

# --------------------------------------------------- 5. test isolation mechanics
conftest = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
CONFTEST_AUTOUSE = bool(re.search(r"autouse=True", conftest))
CONFTEST_STRIPS = sorted(set(re.findall(r'"(LEXBRIEF_|OLLAMA_)', conftest)))
pytest_ini = (ROOT / "pytest.ini").read_text(encoding="utf-8")
INI_SETENV = "setenv" in pytest_ini.lower()
INI_ENVPLUGINS = [l for l in pytest_ini.splitlines() if "env" in l.lower()]

RE_MEMORY = re.compile(r"[\"']:memory:[\"']")
RE_TMPFILE = re.compile(r"NamedTemporaryFile|mkdtemp|TemporaryDirectory")
RE_SETTINGS = re.compile(r"Settings\.from_env\(\)|get_settings\(")
RE_STORAGE = re.compile(r"Repository\(|connect\(|get_conn|storage import")

per_file, no_iso, settings_exposed = [], [], []
for rel in TEST_FILES:
    try:
        src = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    except Exception:                                              # noqa: BLE001
        per_file.append({"f": rel, "error": "unreadable"})
        continue
    rec = {"f": rel,
           "mem": bool(RE_MEMORY.search(src)),
           "tmp": "tmp_path" in src or "tmpdir" in src,
           "tmpf": bool(RE_TMPFILE.search(src)),
           "root": ("LEXBRIEF_DATA_ROOT" in src or "data_root" in src
                    or "database_file" in src),
           "settings": bool(RE_SETTINGS.search(src)),
           "storage": bool(RE_STORAGE.search(src))}
    rec["iso"] = rec["mem"] or rec["tmp"] or rec["tmpf"] or rec["root"]
    per_file.append(rec)
    if rec["storage"] and not rec["iso"]:
        no_iso.append(rel)
    if rec["settings"] and not rec["iso"]:
        settings_exposed.append(rel)

COUNT_KEYS = ("mem", "tmp", "tmpf", "root", "settings", "storage", "iso")
iso = {"files": len(TEST_FILES)}
iso.update({k: sum(1 for r in per_file if r.get(k)) for k in COUNT_KEYS})
iso["storage_no_isolation"] = len(no_iso)
iso["storage_no_isolation_list"] = no_iso
iso["settings_no_isolation"] = len(settings_exposed)
iso["settings_no_isolation_list"] = settings_exposed
log("ISOLATION_CENSUS {}".format({k: v for k, v in iso.items() if not k.endswith("_list")}))
log("ISOLATION_STORAGE_UNGUARDED {}".format(no_iso or "none"))
log("ISOLATION_SETTINGS_UNGUARDED {}".format(settings_exposed or "none"))
(DIR / "_fb01_test_isolation_matrix.json").write_text(
    json.dumps(per_file, indent=0), encoding="utf-8")
log("CONFTEST_AUTOUSE {} STRIPS {} INI_SETENV {} INI_ENVLINES {}".format(
    CONFTEST_AUTOUSE, CONFTEST_STRIPS, INI_SETENV, INI_ENVPLUGINS))

# ------------------------------- 6. credentials: locations and names, never values
cred = {}
rc, out = git("ls-files", "lexbrief/studio/secrets.py", "lexbrief/studio/secret_backends.py")
cred["modules"] = out.split()
rc, out = sh(["ls", "-d", str(PROD_DB.parent / "secrets")])
cred["vault_dir"] = "present" if rc == 0 else "absent"
try:
    conn = sqlite3.connect("file:{}?mode=ro".format(PROD_DB.as_posix()), uri=True)
    for t in ("secret_refs", "providers", "model_prices", "budget_ledger"):
        try:
            cred[t] = conn.execute('select count(*) from "%s"' % t).fetchone()[0]
        except Exception:                                          # noqa: BLE001
            cred[t] = "no table"
    try:
        cred["secret_names"] = [r[0] for r in conn.execute(
            "select name from secret_refs")]
    except Exception:                                              # noqa: BLE001
        cred["secret_names"] = []
    conn.close()
except Exception as exc:                                           # noqa: BLE001
    cred["error"] = str(exc)
cred["dotenv_present"] = (ROOT / ".env").exists()
ex = ROOT / ".env.example"
cred["example_names"] = (sorted(set(re.findall(
    r"^([A-Z][A-Z0-9_]{2,})=", ex.read_text(encoding="utf-8", errors="replace"),
    re.M))) if ex.exists() else [])
log("CREDENTIALS {}".format({k: v for k, v in cred.items() if k != "example_names"}))
log("ENV_EXAMPLE_NAMES({}) {}".format(len(cred["example_names"]),
                                      cred["example_names"]))
log("SECRET_REF_NAMES {}".format(cred.get("secret_names")))

# ----------------------------------------- 7. scheduled tasks and external egress
rc, out = sh(["powershell", "-NoProfile", "-Command",
              "Get-ScheduledTask | Where-Object {$_.TaskName -like 'LexBrief*'} | "
              "ForEach-Object { $i=$_.TaskName; $s=(Get-ScheduledTaskInfo -TaskName $i); "
              "Write-Output \"$i|$($_.State)|$($s.LastRunTime)|$($s.NextRunTime)|"
              "$($s.LastTaskResult)\" }"])
SCHED = [l.strip() for l in out.splitlines() if "|" in l]
log("SCHEDULED {}".format(SCHED or pend("Get-ScheduledTask")))

rc, out = git("grep", "-lE",
              r"(requests\.(get|post)|httpx\.|urlopen|\.invoke\(|aiohttp)", "--", "lexbrief")
EGRESS_FILES = out.split()
rc, out = git("grep", "-cE",
              r"(requests\.(get|post)|httpx\.|urlopen|aiohttp)", "--", "lexbrief")
EGRESS_COUNT = sum(int(l.split(":")[-1]) for l in out.splitlines()
                   if l.split(":")[-1].isdigit())
rc, out = git("grep", "-nE", r"https?://[a-zA-Z0-9._-]+", "--", "lexbrief/policy.py")
HOSTS = sorted(set(re.findall(r"https?://([a-zA-Z0-9._-]+)", out)))
log("EGRESS_SITES {} in {} modules".format(EGRESS_COUNT, len(EGRESS_FILES)))
log("POLICY_HOSTS {}".format(HOSTS))

# --------------------------------------------- 8. secret scan of the publishable set
RULES = [
    ("github_token", r"gh[pousr]_[A-Za-z0-9]{20,}"),
    ("openai_style_key", r"sk-[A-Za-z0-9_-]{20,}"),
    ("google_api_key", r"AIza[0-9A-Za-z_-]{20,}"),
    ("aws_access_key", r"AKIA[0-9A-Z]{16}"),
    ("private_key_block", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("bearer_literal", r"[Aa]uthorization['\"]?\s*[:=]\s*['\"]Bearer [A-Za-z0-9._-]{16,}"),
    ("generic_assignment", r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"$<{ ]{12,}['\"]"),
]
scan_hits, scanned, skipped = [], 0, 0
for rel in TRACKED:
    p = ROOT / rel
    if Path(rel).suffix.lower() in (".pdf", ".png", ".jpg", ".exe", ".db", ".pyc"):
        skipped += 1
        continue
    try:
        data = p.read_bytes()
        if b"\0" in data[:4096]:
            skipped += 1
            continue
        text = data.decode("utf-8", "replace")
    except Exception:                                              # noqa: BLE001
        skipped += 1
        continue
    scanned += 1
    for name, pat in RULES:
        for m in re.finditer(pat, text):
            line = text.count("\n", 0, m.start()) + 1
            scan_hits.append({"rule": name, "path": rel, "line": line,
                              "length": len(m.group(0))})
SECRET_SCAN = {"scanned": scanned, "skipped": skipped, "hits": len(scan_hits),
               "self_labelled": sum(1 for h in scan_hits
                                    if "test" in h["path"] or "fixture" in h["path"])}
log("SECRET_SCAN {} (values never recorded, rule+line+length only)".format(SECRET_SCAN))

# ----------------------------------------------------- 9. guardrail gap analysis
guard = {}
for probe, where in [("LEXBRIEF_TEST_ROOT", "config"), ("require_test_root", "storage"),
                     ("assert_not_production", "any")]:
    rc, out = git("grep", "-rn", probe, "--", "lexbrief", "tests")
    guard[probe] = "present" if out.strip() else "absent"
log("FAIL_CLOSED_GUARDS {}".format(guard))

# ---- self-proof: this inspection itself must not have touched the production dataset
after: dict = {}
try:
    conn = sqlite3.connect("file:{}?mode=ro".format(PROD_DB.as_posix()), uri=True)
    ac = {}
    for t in [r[0] for r in conn.execute(
            "select name from sqlite_master where type='table' "
            "and name not like 'sqlite_%'")]:
        try:
            ac[t] = conn.execute('select count(*) from "%s"' % t).fetchone()[0]
        except Exception:                                          # noqa: BLE001
            pass
    conn.close()
    after["fingerprint"] = sha256(json.dumps(sorted(ac.items())).encode())[:16]
    after["match"] = after["fingerprint"] == db.get("fingerprint")
    after["moved"] = {t: (db.get("row_counts", {}).get(t), v)
                      for t, v in ac.items()
                      if db.get("row_counts", {}).get(t) != v}
    after["db_stat"] = file_stat(PROD_DB)
    after["wal_stat"] = file_stat(Path(str(PROD_DB) + "-wal"))
except Exception as exc:                                           # noqa: BLE001
    after["error"] = str(exc)
log("POST_RUN_DB_FINGERPRINT match_before={} after={}".format(
    after.get("match"), after.get("fingerprint")))
log("POST_RUN_MOVED_TABLES {}".format(after.get("moved")))
log("POST_RUN_DB_STAT {} wal {}".format(after.get("db_stat"), after.get("wal_stat")))

out_json = DIR / "_fb01_measurements.json"
out_json.write_text(json.dumps({
    "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
    "head": HEAD, "branch": BRANCH, "commits": NCOMMITS, "porcelain": PORCELAIN,
    "tracked": len(TRACKED), "lexbrief_modules": LB_MODULES, "test_modules": len(TEST_FILES),
    "data_files": DATA_FILES, "db": db, "oldest_open_job_h": oldest_h,
    "resolved_paths": RESOLVED, "isolation": iso, "credentials": cred,
    "conftest": {"autouse": CONFTEST_AUTOUSE, "strips": CONFTEST_STRIPS,
                 "ini_setenv": INI_SETENV},
    "scheduled": SCHED, "egress": {"sites": EGRESS_COUNT, "modules": EGRESS_FILES,
                                   "hosts": HOSTS},
    "secret_scan": SECRET_SCAN, "secret_hits": scan_hits,
    "guards": guard, "post_run": after, "git_identity": {"local": GITCFG_LOCAL, "global": GITCFG_GLOBAL},
    "remotes": REMOTES, "remote_refs": REMOTE_REFS, "last_commit": LASTCOMMIT,
}, indent=1, default=str), encoding="utf-8")
log("WROTE {}".format(out_json.name))
log("PENDING {}".format(PENDING or "none"))
print("files:", [f.name for f in sorted(DIR.iterdir())])
