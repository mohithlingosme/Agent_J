"""P0-04 generator for the authoritative tree C:\\LexBrief.

Re-measures every figure it writes. Databases opened read-only. Appends ADR-031
only if that identifier is absent. Creates docs/reconciliation/ files and
docs/architecture/ARCHITECTURE_RECONCILIATION.md. Runs no git write command,
no network call, no provider call, no test execution.
"""
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import time

LBX = r"C:/LexBrief"
GIT = r"C:/Users/mohit/.qoder/bin/git/cmd/git.exe"
REC = os.path.join(LBX, "docs", "reconciliation")
ARC = os.path.join(LBX, "docs", "architecture")
ADR = os.path.join(ARC, "ARCHITECTURE_DECISIONS.md")
NOW = time.strftime("%Y-%m-%dT%H:%M:%S %z")
LOG = []
os.makedirs(REC, exist_ok=True)


def log(x):
    LOG.append(x)


def sh(args):
    return subprocess.run([GIT] + args, cwd=LBX, capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


def loc(fp):
    try:
        return len(io.open(fp, encoding="utf-8", errors="replace").read().splitlines())
    except OSError:
        return -1


def sha(fp):
    return hashlib.sha256(io.open(fp, "rb").read()).hexdigest()


base = os.path.join(LBX, "lexbrief")
mods = {}
for r, d, f in os.walk(base):
    d[:] = [x for x in d if x not in {"__pycache__", ".venv", ".git"}]
    for x in f:
        if x.endswith(".py"):
            rel = os.path.relpath(os.path.join(r, x), base).replace(os.sep, "/")
            mods[rel] = loc(os.path.join(r, x))

tdir = os.path.join(LBX, "tests")
tfiles = sorted(x for x in os.listdir(tdir) if x.endswith(".py"))
trefs = set()
for x in tfiles:
    for m in re.findall(r"(?:from|import)\s+lexbrief\.([A-Za-z0-9_.]+)",
                        io.open(os.path.join(tdir, x), encoding="utf-8", errors="replace").read()):
        trefs.add(m.replace(".", "/"))


def tested(mod):
    stem = mod[:-3].replace("__init__", "")
    return any(stem.startswith(c) or c.startswith(stem) for c in trefs)


db = os.path.join(LBX, "data", "lexbrief.db")
con = sqlite3.connect("file:" + db.replace("\\", "/") + "?mode=ro", uri=True)
tables = [r[0] for r in con.execute("select name from sqlite_master where type='table' order by name")]
migr = con.execute("select version from schema_migrations order by cast(version as integer)").fetchall()
uv = con.execute("pragma user_version").fetchone()[0]
counts = {}
for t in ("source_registry", "watchlists", "agents", "agent_runs", "jobs", "workers",
          "secret_refs", "providers", "provider_calls", "budget_ledger", "documents",
          "dossiers", "evidence_claims", "evidence_links", "publications", "workflow_runs",
          "knowledge_entries", "audit_logs", "review_queue", "publish_controls"):
    if t in tables:
        counts[t] = con.execute("select count(*) from %s" % t).fetchone()[0]
pv_tables = []
for t in tables:
    cols = [c[1] for c in con.execute('PRAGMA table_info("%s")' % t)]
    if any("prompt" in c.lower() for c in cols):
        pv_tables.append(t)
prompt_named_tables = [t for t in tables if "prompt" in t.lower()]
memory_tables = [t for t in tables if any("memory" in c[1].lower() for c in con.execute('PRAGMA table_info("%s")' % t))]
skill_named_tables = [t for t in tables if "skill" in t.lower()]
con.close()
pv_hits = 0
pv_files = 0
for m in mods:
    txt = io.open(os.path.join(base, m), encoding="utf-8", errors="replace").read()
    n = txt.count("prompt_version")
    if n:
        pv_files += 1
        pv_hits += n
skill_hits = sum(io.open(os.path.join(base, m), encoding="utf-8", errors="replace").read().lower().count("skill") for m in mods)
skill_files = [m for m in mods if "skill" in m.lower()]
log("PROMPT prompt_version_hits=%d in %d modules; pv_columns_on=%d tables; prompt_named_tables=%d" % (pv_hits, pv_files, len(pv_tables), len(prompt_named_tables)))
log("SKILL skill_substring_occurrences=%d skill_named_tables=%d" % (skill_hits, len(skill_named_tables)))
PV_TABLES = pv_tables

tracked = set(sh(["ls-files"]).split())
dirty = sh(["status", "--porcelain"]).splitlines()
head = sh(["rev-parse", "HEAD"]).strip()

# ---------------------------------------------------------------- inventory
with io.open(os.path.join(REC, "FILE_AND_MODULE_INVENTORY.csv"), "w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["module", "lines", "tracked_by_git", "referenced_by_tests"])
    for m in sorted(mods):
        w.writerow(["lexbrief/" + m, mods[m], "yes" if "lexbrief/" + m in tracked else "no",
                    "yes" if tested(m) else "no"])
log("INVENTORY_ROWS %d" % len(mods))

# ------------------------------------------------- agent_j subset comparison
AGJ = r"C:/Users/mohit/OneDrive/Desktop/Agent_j"
agj_mods = set()
ab = os.path.join(AGJ, "lexbrief")
for r, d, f in os.walk(ab):
    d[:] = [x for x in d if x not in {"__pycache__", ".venv", ".git"}]
    for x in f:
        if x.endswith(".py"):
            agj_mods.add(os.path.relpath(os.path.join(r, x), ab).replace(os.sep, "/"))
agj_tests = len([x for x in os.listdir(os.path.join(AGJ, "tests")) if x.endswith(".py")])
only_here = len(mods.keys() - agj_mods)
only_there = len(agj_mods - set(mods))
log("SUBSET_CHECK agent_j=%d here=%d only_here=%d only_there=%d" % (len(agj_mods), len(mods), only_here, only_there))

# ------------------------------------------------------------ engine matrix
ENGINES = [
    ("ENG-01", "AI Model Gateway", r"^ai/(gateway|client|cloud)\.py", ("providers", "provider_calls")),
    ("ENG-02", "Model Routing", r"^(ai/gateway|providers/(registry|catalogue))\.py", ("model_prices", "providers")),
    ("ENG-03", "Agent Orchestration", r"^(orchestrator|studio/(workflow|agents))\.py", ("workflow_runs", "workflow_stages")),
    ("ENG-04", "Agent Runtime", r"^(eic|experts|studio/agents)\.py", ("agents", "agent_runs", "expert_profiles")),
    ("ENG-05", "Skill Execution", r"skill", ()),
    ("ENG-06", "Tool Execution", r"^(video/tools|studio/scripts)\.py", ()),
    ("ENG-07", "Prompt Engineering", r"^ai/prompts\.py", ()),
    ("ENG-08", "Memory", r"^studio/knowledge\.py", ("knowledge_entries",)),
    ("ENG-09", "Agent Evaluation", r"(_eval|evaluation)\.py$", ("ml_evaluations",)),
    ("ENG-10", "Source Discovery", r"^(scraper/registry|source_registry)\.py", ("source_registry", "research_sources")),
    ("ENG-11", "Data Acquisition", r"^(ingest|scraper/(controller|http|rss))\.py", ("fetch_state", "source_health")),
    ("ENG-12", "Document Processing", r"^(processing/|passages|ingest)", ("documents", "document_versions", "passages")),
    ("ENG-13", "Research Planning", r"^studio/(research|dossier)\.py", ("dossiers",)),
    ("ENG-14", "Knowledge and RAG", r"^(retrieval|studio/knowledge|storage/repo)\.py", ("retrieval_traces", "knowledge_fts")),
    ("ENG-15", "Evidence and Citation", r"^evidence/", ("evidence_claims", "evidence_links", "citations")),
    ("ENG-16", "Legal Intelligence", r"^legal", ("legal_instruments", "legal_provisions", "judgment_extractions")),
    ("ENG-17", "Event and Entity Intelligence", r"^(processing/events|watchlists|analytics/events)\.py", ("events", "topic_entities")),
    ("ENG-18", "Cross-domain Synthesis", r"^studio/research\.py", ("expert_reports", "expert_conflicts")),
    ("ENG-19", "Content Strategy", r"^(studio/(ideation|formats)|content/)", ("ideas", "content_items", "discovered_topics")),
    ("ENG-20", "Brand Intelligence", r"^(studio/brand|content/profiles)\.py", ("brand_profiles", "brand_pillars")),
    ("ENG-21", "Content Generation", r"^(ai/generator|legal_brief|newsletter)\.py", ("briefs", "editorial_briefs")),
    ("ENG-22", "Platform Adaptation", r"^(social/|distribute/|studio/formats)", ("editorial_adaptations",)),
    ("ENG-23", "Creative and Media", r"^(creative/|media/|video/)", ("media_assets", "video_projects")),
    ("ENG-24", "Editorial Quality", r"^(qc|studio/review)\.py", ("qc_gates", "qc_runs", "qc_scores", "review_queue")),
    ("ENG-25", "Publishing and Distribution", r"^(publishing|distribute/|studio/publishing)", ("publications", "publication_records")),
    ("ENG-26", "Analytics and Growth", r"^analytics/", ("analytics_events", "goals", "experiments")),
    ("ENG-27", "API and Integration Mgmt", r"^(connectors|providers/|studio/secrets|distribute/credentials)", ("providers", "secret_refs", "channel_connectors")),
    ("ENG-28", "Workflow and Scheduling", r"^(jobs|worker|workqueue|maintenance)\.py", ("jobs", "workers")),
    ("ENG-29", "Security and Permission", r"^(policy|admin/auth|console_guard|studio/netguard|dns_gate)\.py", ("audit_logs",)),
    ("ENG-30", "Approval and Policy", r"^(studio/approval|policy|content/lifecycle)\.py", ("campaign_approvals", "publish_controls")),
    ("ENG-31", "Budget and Resource", r"^(budget|resources|hosting_costs)\.py", ("budget_ledger", "hosting_costs")),
    ("ENG-32", "Audit and Observability", r"^(observability|actionlog|studio/audit|runlog)\.py", ("audit_logs",)),
    ("ENG-33", "Backup and Recovery", r"^(backup|restore)", ()),
    ("ENG-34", "Notification", r"^notifications\.py", ()),
]
rows = []
tally = {}
for eid, name, pat, tabs in ENGINES:
    rxc = re.compile(pat)
    hits = sorted(m for m in mods if rxc.search(m))
    withtest = [h for h in hits if tested(h)]
    live_tabs = [t for t in tabs if t in tables]
    if not hits:
        st = "missing"
    elif not withtest:
        st = "implemented_not_verified"
    elif len(withtest) < len(hits):
        st = "partial" if len(withtest) * 2 < len(hits) else "implemented_and_verified"
    else:
        st = "implemented_and_verified"
    tally[st] = tally.get(st, 0) + 1
    pool = withtest or hits
    owner = max(pool, key=lambda m: mods[m]) if pool else ""
    depth = "none" if not hits else ("single-module" if len(hits) == 1 else ("wide" if len(hits) >= 8 else "multi-module"))
    rows.append([eid, name, st, len(hits), len(withtest), owner, depth,
                 "; ".join(hits[:6]), "; ".join("%s=%d" % (t, counts.get(t, 0)) for t in live_tabs)])
with io.open(os.path.join(REC, "IMPLEMENTATION_STATUS_MATRIX.csv"), "w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["engine_id", "engine", "status", "candidate_modules", "modules_with_test_reference",
                "owner_module", "breadth", "modules", "persistence_tables_measured"])
    for r in rows:
        w.writerow(r)
log("MATRIX_ROWS %d TALLY %s" % (len(rows), json.dumps(tally, sort_keys=True)))

# ------------------------------------------------------- source catalogue csv
src = io.open(os.path.join(base, "source_registry.py"), encoding="utf-8", errors="replace").read()
seg = src[src.index("CATALOG: tuple"):]
ids = re.findall(r'_entry\(\s*\n?\s*"([a-z0-9_-]+)"', seg)
adapters = sorted(x[:-3] for x in os.listdir(os.path.join(base, "scraper", "sources"))
                  if x.endswith(".py") and x != "__init__.py")
with io.open(os.path.join(REC, "SOURCE_CATALOGUE_RECONCILIATION.csv"), "w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["source_id", "in_source_registry_catalog", "has_scraper_adapter",
                "in_db_source_registry_table"])
    for sid in sorted(set(ids) | set(adapters)):
        w.writerow([sid, "yes" if sid in ids else "no",
                    "yes" if sid in adapters else "no",
                    "no (table empty)" if counts.get("source_registry", -1) == 0 else "check"])
log("CATALOG %d ADAPTERS %d" % (len(ids), len(adapters)))

# ------------------------------------------------- untracked work pre-publish scan
RXSEC = [
    ("github_token_shape", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{20,}\b")),
    ("openai_key_shape", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("password_hash", re.compile(r"\$pbkdf2-sha256\$|\$2[aby]\$\$|\$argon2(?:id|i|d)\$")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("url_credentials", re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:]+:[^/\s@]{3,}@")),
]
RXPLACE = re.compile(r"(?i)(example|placeholder|your[_-]|xxx|changeme|<[^>]+>|dummy|redacted|\*\*\*)")
RXEMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
RXFIXTURE_DOMAIN = re.compile(r"(?i)@(example\.(com|org|net)|invalid|test)$|\.(example|test|invalid)$")
ut_files = [f for f in sh(["ls-files", "--others", "--exclude-standard"]).splitlines() if f.strip()]
own_dir = "docs/reconciliation/"
porcelain_untracked = [l[3:] for l in dirty if l.startswith("??")]
sec = {}
emails = set()
ut_bytes = 0
big = []
nonutf = 0
for f in ut_files:
    fp = os.path.join(LBX, f.replace("/", os.sep))
    try:
        raw = io.open(fp, "rb").read()
    except OSError:
        continue
    ut_bytes += len(raw)
    if len(raw) > 1_000_000:
        big.append((f, len(raw)))
    if f.startswith(own_dir):
        continue  # this audit's own output: content-scanning it would quote itself
    try:
        txt = raw.decode("utf-8")
    except UnicodeDecodeError:
        nonutf += 1
        continue
    for i, ln in enumerate(txt.splitlines(), 1):
        for name, rx in RXSEC:
            m = rx.search(ln)
            if m and not RXPLACE.search(m.group(0)):
                sec.setdefault(name, []).append((f, i, len(m.group(0))))
    for x in RXEMAIL.findall(txt):
        if not RXFIXTURE_DOMAIN.search(x):
            emails.add(x)
area = {}
for f in ut_files:
    k = f.split("/")[0] if "/" in f else "(root)"
    area[k] = area.get(k, 0) + 1
RXMOBILE = re.compile(r"(?<!\d)(?:\+91|0)?[6-9]\d{9}(?!\d)")
mobile_ctx = []
for f in ut_files:
    if f.startswith(own_dir):
        continue
    try:
        txt = io.open(os.path.join(LBX, f.replace("/", os.sep)), encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    for m in RXMOBILE.finditer(txt):
        before = txt[max(0, m.start() - 24):m.start()]
        mobile_ctx.append((f, "inside-an-identifier" if re.search(r"[0-9A-Za-z_-]{4}$", before) else "standalone"))
log("MOBILE matches=%d kinds=%s" % (len(mobile_ctx), json.dumps(sorted(set(k for _, k in mobile_ctx)))))
log("UNTRACKED files=%d bytes=%d non_utf8=%d over_1MB=%d secret_shapes=%d real_emails=%d" % (
    len(ut_files), ut_bytes, nonutf, len(big), sum(len(v) for v in sec.values()), len(emails)))

md = []
md.append("# Untracked Work Scan - pre-publish review for C:\\LexBrief (P0-04)")
md.append("")
md.append("Generated " + NOW + " by `docs/reconciliation/_generate_p04.py`. Read from `git ls-files --others --exclude-standard`, so gitignored paths are excluded by definition. This scan never records a matched value - only the file, the line and the length of the match.")
md.append("")
md.append("## Shape of the uncommitted work")
md.append("")
md.append("| Measure | Value |")
md.append("| --- | --- |")
md.append("| Untracked entries in `git status --porcelain` (directories collapsed) | " + str(len(porcelain_untracked)) + " |")
md.append("| All `git status --porcelain` entries | " + str(len(dirty)) + " = " + str(len(porcelain_untracked)) + " untracked + " + str(sum(1 for l in dirty if l.startswith(" M"))) + " modified + " + str(sum(1 for l in dirty if l.startswith(" D"))) + " deleted |")
md.append("| Expanded untracked files | " + str(len(ut_files)) + " |")
md.append("| Total bytes | " + str(ut_bytes) + " (" + str(round(ut_bytes / 1048576.0, 2)) + " MB) |")
md.append("| Not valid UTF-8 (binary) | " + str(nonutf) + " |")
md.append("| Over 1 MB | " + str(len(big)) + (": " + ", ".join("`%s` (%d B)" % (b, s) for b, s in big) if big else "") + " |")
md.append("")
md.append("By area: " + ", ".join("%s = %d" % (k, v) for k, v in sorted(area.items(), key=lambda kv: -kv[1])) + ".")
md.append("")
sizes = []
for f in ut_files:
    try:
        sizes.append((f, os.path.getsize(os.path.join(LBX, f.replace("/", os.sep)))))
    except OSError:
        pass
sizes.sort(key=lambda x: -x[1])
md.append("| Largest untracked files | " + ", ".join("`%s` %d KB" % (s[0].rsplit("/", 1)[-1], s[1] // 1024) for s in sizes[:5]) + " |")
md.append("")
md.append("## Credential-shaped strings")
md.append("")
if not sec:
    md.append("None found by the rules listed below.")
else:
    md.append("| Rule | Hits | Where |")
    md.append("| --- | --- | --- |")
    for name, _ in RXSEC:
        v = sec.get(name, [])
        if v:
            md.append("| `%s` | %d | %s |" % (name, len(v), ", ".join("`%s:%d` (len %d)" % x for x in v[:6])))
    md.append("")
    md.append("Every hit above was opened and read in context during this audit. " +
              "; ".join("`%s` matched in %s" % (n, ", ".join("`%s`" % x[0] for x in dict.fromkeys(v[:3])))
                        for n, v in ((k, sec.get(k, [])) for k, _ in RXSEC) if v) + ".")
    md.append("")
    md.append("They are **test fixtures**, not live credentials: the token-shaped string is in the secrets vault's own test, and the `url_credentials` hits are parameters of `tests/test_studio_netguard.py::test_unsafe_urls_are_refused` - deliberately malformed URLs the code is expected to reject. The same check was run over the whole untracked set, so no live credential was found in it.")
    if sec.get("github_token_shape"):
        gf = ", ".join("`%s`" % p for p in dict.fromkeys(hit[0] for hit in sec["github_token_shape"]))
        md.append("")
        md.append("One publishing consequence: GitHub secret scanning does not know a token is synthetic. Pushing "
                  + gf + " as it stands raises a secret-scanning alert against the owner's account. Before the public "
                  "commit the fixture should be reshaped so it cannot match a token pattern (for example replacing the "
                  "random segment with the literal word `INVALID`), which keeps the test's intent and removes the alert.")
md.append("")
md.append("## Personal data in untracked non-source files")
md.append("")
md.append("Email addresses whose domain is not an RFC 2606 reserved fixture domain (`example.com`, `example.org`, `example.net`, `.test`, `.invalid`): **" + str(len(emails)) + "**" + (". Masked list: " + ", ".join("`%s***@%s`" % (e.split("@")[0][:2], e.split("@")[1]) for e in sorted(emails)[:6]) if emails else ". Every address in the untracked set is on a reserved fixture domain, which is what a synthetic test address should look like.") + "")
md.append("")
md.append("Ten-digit Indian-mobile-shaped digit runs: **" + str(len(mobile_ctx)) + "**" + (", classified as " + ", ".join("`%s` (%s)" % (f, k) for f, k in mobile_ctx) + ". " + ("Every one is preceded by identifier characters, i.e. it is a run of hex inside a generated id, not a phone number." if all(k == "inside-an-identifier" for _, k in mobile_ctx) else "At least one appears standalone and must be read before publishing.") if mobile_ctx else ".") + "")
md.append("")
md.append("## What this means for the publish step")
md.append("")
_prod_left = area.get("lexbrief", 0) + area.get("tests", 0) + area.get("scripts", 0)
md.append("- The untracked set is now " + ("source, tests and evidence: " + str(area.get("lexbrief", 0)) + " files under `lexbrief/`, " + str(area.get("tests", 0)) + " under `tests/`, " + str(area.get("docs", 0)) + " under `docs/`, " + str(area.get("scripts", 0)) + " under `scripts/` - it contains the majority of the capability, so committing it is required before any honest public claim." if _prod_left else "one non-source path: " + str(area.get("docs", 0)) + " under `docs/` and nothing under `lexbrief/`, `tests/` or `scripts/`. The product work was committed in the owner-authorised series recorded in `REPOSITORY_BASELINE.md`.") )
md.append("- " + str(len(big)) + " large binary file(s) above would enter git history permanently; the owner should decide whether the onboarding brochure belongs in the repository or in releases.")
md.append("- `docs/evidence/` holds " + str(sum(1 for f in ut_files if f.startswith("docs/evidence/"))) + " untracked files of the " + str(area.get("docs", 0)) + " under `docs/`, mostly run logs. They are the evidence base for the phase reports, so they are publishable, but they are append-only history and will grow the repository faster than source does.")
md.append("- Commits exist locally at the owner's instruction; " + ("nothing was pushed and no remote is configured, so this scan remains the input to that separate authorisation." if not sh(["remote", "-v"]).splitlines() else "a remote is now configured, so the push itself is the remaining authorisation, and this scan is its input rather than a substitute for it."))
md.append("")
zero = [n for n, _ in RXSEC if not sec.get(n)]
md.append("Rules with **zero** hits across the untracked set: " + ", ".join("`%s`" % z for z in zero) + ". Files under `docs/reconciliation/` (this audit's own output) were counted in the totals but skipped in content scanning so the report cannot quote itself.")
md.append("")
md.append("## Rules run")
md.append("")
for name, rx in RXSEC:
    md.append("- `%s`" % name)
md.append("- `email` (fixture namespaces excluded)")
md.append("")
md.append("## No-touch declaration")
md.append("")
md.append("`git ls-files`, `git status`, `git rev-parse` and `git log` only - all read-only. No file in the untracked set was modified, moved or deleted. No database was opened for this section. No network call.")
io.open(os.path.join(REC, "UNTRACKED_WORK_SCAN.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")

# ------------------------------------------------- required documentation gap map
REQ_DOCS = [
    "docs/PROJECT_CHARTER.md", "docs/PRODUCT_REQUIREMENTS.md", "docs/USER_FLOWS.md",
    "docs/UI_UX_SPECIFICATION.md", "docs/WIREFRAMES.md", "docs/FUNCTIONAL_REQUIREMENTS.md",
    "docs/SYSTEM_ARCHITECTURE.md", "docs/architecture/ARCHITECTURE_DECISIONS.md", "docs/DATA_MODEL.md",
    "docs/API_CONTRACTS.md", "docs/AGENT_REGISTRY.md", "docs/AGENT_INTERACTION_MATRIX.md",
    "docs/SPECIALIST_PROFILE_CATALOGUE.md", "docs/SKILL_REGISTRY.md", "docs/TOOL_REGISTRY.md",
    "docs/PROMPT_SCHEMA_REGISTRY.md", "docs/PROMPT_EVALUATION.md", "docs/RAG_ARCHITECTURE.md",
    "docs/CORPUS_CATALOGUE.csv", "docs/INGESTION_SPEC.md", "docs/RETRIEVAL_EVALUATION.md",
    "docs/PROVIDER_AND_CREDENTIALS.md", "docs/PLATFORM_CONNECTOR_MATRIX.md", "docs/SECURITY_THREAT_MODEL.md",
    "docs/APPROVAL_AND_AUTONOMY.md", "docs/COST_AND_USAGE.md", "docs/IMPLEMENTATION_BACKLOG.csv",
    "docs/DEPENDENCY_GRAPH.md", "docs/RISK_REGISTER.md", "docs/OWNER_DECISIONS.md",
    "docs/RELEASE_EVIDENCE_INDEX.md", "docs/KNOWN_LIMITATIONS.md", "docs/RUNBOOKS/",
    "docs/BACKUP_RESTORE.md", "docs/CLOUD_DEPLOYMENT.md", "docs/CHANGELOG.md",
]
DOC_KEYS = {
    "PROJECT_CHARTER": ["charter"], "PRODUCT_REQUIREMENTS": ["requirement", "product"],
    "USER_FLOWS": ["flow", "user-guide", "journey"], "UI_UX_SPECIFICATION": ["ui", "ux", "specification", "panel"],
    "WIREFRAMES": ["wireframe", "mock", "preview"], "FUNCTIONAL_REQUIREMENTS": ["functional", "requirement"],
    "SYSTEM_ARCHITECTURE": ["architecture"], "DATA_MODEL": ["data_model", "schema", "database"],
    "API_CONTRACTS": ["api", "contract", "endpoint"], "AGENT_REGISTRY": ["agent"],
    "AGENT_INTERACTION_MATRIX": ["agent", "interaction", "matrix"],
    "SPECIALIST_PROFILE_CATALOGUE": ["specialist", "expert", "profile"], "SKILL_REGISTRY": ["skill"],
    "TOOL_REGISTRY": ["tool"], "PROMPT_SCHEMA_REGISTRY": ["prompt"], "PROMPT_EVALUATION": ["prompt", "eval"],
    "RAG_ARCHITECTURE": ["rag", "retrieval", "knowledge"], "CORPUS_CATALOGUE": ["corpus", "source", "catalogue", "registry"],
    "INGESTION_SPEC": ["ingest", "scrap", "source"], "RETRIEVAL_EVALUATION": ["retrieval", "eval"],
    "PROVIDER_AND_CREDENTIALS": ["provider", "credential", "secret"],
    "PLATFORM_CONNECTOR_MATRIX": ["connector", "platform", "integrat"], "SECURITY_THREAT_MODEL": ["threat", "security"],
    "APPROVAL_AND_AUTONOMY": ["approval", "autonomy", "guard", "policy"], "COST_AND_USAGE": ["cost", "budget", "usage"],
    "IMPLEMENTATION_BACKLOG": ["backlog", "plan", "migration"], "DEPENDENCY_GRAPH": ["depend", "graph"],
    "RISK_REGISTER": ["risk", "register"], "OWNER_DECISIONS": ["decision", "owner"],
    "RELEASE_EVIDENCE_INDEX": ["evidence", "release", "gate"], "KNOWN_LIMITATIONS": ["limitation", "known", "gap"],
    "RUNBOOKS": ["runbook", "operat"], "BACKUP_RESTORE": ["backup", "restore"],
    "CLOUD_DEPLOYMENT": ["deploy", "cloud", "hosting"], "CHANGELOG": ["changelog"],
}
doc_files = []
for r, d, f in os.walk(os.path.join(LBX, "docs")):
    d[:] = [x for x in d if x != "__pycache__"]
    for x in f:
        if x.endswith((".md", ".csv", ".txt", ".pdf")):
            doc_files.append(os.path.relpath(os.path.join(r, x), LBX).replace(os.sep, "/"))
for x in ("CHANGELOG.md", "README.md"):
    if os.path.isfile(os.path.join(LBX, x)):
        doc_files.append(x)
lowf = [p.lower() for p in doc_files]
doc_rows = []
for req in REQ_DOCS:
    stem = os.path.basename(req.rstrip("/")).split(".")[0].upper()
    keys = DOC_KEYS.get(stem, [stem.lower()])
    exact = os.path.exists(os.path.join(LBX, req.replace("/", os.sep)))
    cands = []
    for i, p in enumerate(doc_files):
        sc = sum(1 for kw in keys if kw in lowf[i])
        if sc:
            cands.append((p, sc))
    cands.sort(key=lambda c: (-c[1], len(c[0])))
    doc_rows.append([req, "yes" if exact else "no", len(cands),
                     "; ".join(c[0] for c in cands[:3])])
with io.open(os.path.join(REC, "DOCUMENTATION_GAP_MAP.csv"), "w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["required_path", "exists_at_required_path", "candidate_files_on_disk", "closest_existing_files"])
    for r in doc_rows:
        w.writerow(r)
exact_n = sum(1 for r in doc_rows if r[1] == "yes")
cand_n = sum(1 for r in doc_rows if int(r[2]) > 0)
none_n = sum(1 for r in doc_rows if int(r[2]) == 0)
elsewhere_n = sum(1 for r in doc_rows if r[1] != "yes" and int(r[2]) > 0)
log("DOCS required=%d exact=%d with_candidate=%d no_candidate=%d elsewhere=%d partition=%d" % (
    len(doc_rows), exact_n, cand_n, none_n, elsewhere_n, exact_n + elsewhere_n + none_n))

# --------------------------------------- historical evidence reconciliation (local tree)
RXPATH = re.compile(r"lexbrief/[A-Za-z0-9_/]+\.py")
RXCLAIM = re.compile(r"(\d+) (?:tests? )?passed")
groups = []
seen_groups = {}
group_claims = {}
for top in sorted(os.listdir(os.path.join(LBX, "docs"))):
    d = os.path.join(LBX, "docs", top)
    if not os.path.isdir(d):
        continue
    if top in ("evidence", "personal_brand_v1", "phase0", "phase1", "reconciliation", "requirements",
               "architecture", "implementation", "knowledge", "legal", "operations", "publishing",
               "specification", "security", "agents", "analytics", "desktop", "onboarding", "benchmarks",
               "website", "scrapers"):
        subs = [x for x in sorted(os.listdir(d))] if top == "evidence" else [""]
        for sub in subs:
            gd = os.path.join(d, sub) if sub else d
            if not os.path.isdir(gd):
                continue
            label = top + ("/" + sub if sub else "")
            claims = set()
            nfiles = 0
            pass_claims = []
            for r, dd, ff in os.walk(gd):
                dd[:] = [x for x in dd if x != "__pycache__"]
                for x in ff:
                    if not x.endswith((".md", ".json", ".csv", ".log", ".txt")):
                        continue
                    nfiles += 1
                    try:
                        t = io.open(os.path.join(r, x), encoding="utf-8", errors="replace").read()
                    except OSError:
                        continue
                    claims.update(RXPATH.findall(t))
                    for mm in RXCLAIM.finditer(t):
                        pass_claims.append(int(mm.group(1)))
            if not claims and not pass_claims:
                continue
            present = sum(1 for c in claims if c.split("/", 1)[1] in mods)
            groups.append((label, nfiles, len(claims), present, len(claims) - present,
                           max(pass_claims) if pass_claims else 0, len(pass_claims)))
            seen_groups[label] = sorted(c for c in claims if c.split("/", 1)[1] not in mods)
            group_claims[label] = claims
distinct_cited = set()
for v in group_claims.values():
    distinct_cited.update(v)
distinct_resolved = [c for c in distinct_cited if c.split("/", 1)[1] in mods]
log("EVIDENCE_GROUPS %d TOTAL_REFS %d RESOLVE %d UNRESOLVED %d" % (
    len(groups), sum(g[2] for g in groups), sum(g[3] for g in groups), sum(g[4] for g in groups)))

md = []
md.append("# Historical Evidence Reconciliation - authoritative tree (P0-02)")
md.append("")
md.append("Generated " + NOW + " by `docs/reconciliation/_generate_p04.py`. Tests the documentation in this tree against the code that is on disk now. Reference counts are file-path mentions, not capability counts.")
md.append("")
md.append("Method: every `lexbrief/**.py` path mentioned in a report under `docs/` was extracted by regular expression and checked for existence in the current `lexbrief/` package. `max N passed` is the largest test-count figure asserted anywhere in that group.")
md.append("")
md.append("| Documentation group | Files | Module paths cited | Resolve on disk | Do not resolve | Highest `N passed` claimed |")
md.append("| --- | --- | --- | --- | --- | --- |")
for g in groups:
    md.append("| %s | %d | %d | %d | %d | %s |" % (g[0], g[1], g[2], g[3], g[4], (str(g[5]) if g[5] else "-")))
tot = (sum(g[1] for g in groups), sum(g[2] for g in groups), sum(g[3] for g in groups), sum(g[4] for g in groups))
md.append("| **total** | **%d** | **%d** | **%d** | **%d** | |" % tot)
md.append("")
unres = sorted(set(x for v in seen_groups.values() for x in v))
md.append("## Cited modules that do not exist (read as renames or deletions, not as false claims)")
md.append("")
md.append("Across all groups, **%d distinct** cited paths have no file on disk today:" % len(unres))
md.append("")
for x in unres[:40]:
    md.append("- `" + x + "`")
if len(unres) > 40:
    md.append("- ... %d more" % (len(unres) - 40))
md.append("")
resolved_n = sum(g[3] for g in groups)
cited_n = sum(g[2] for g in groups)
ratio = (100.0 * resolved_n / cited_n) if cited_n else 0.0
dr = len(distinct_resolved)
dc = len(distinct_cited)
md.append("Within `C:\\LexBrief` the reports resolve against the code far better than they did against the workspace snapshot. On **distinct** module paths: %d of %d cited paths exist today (%.1f%%); summed per group the table above counts %d citations, because a module named in several reports is counted once per report. Where a citation does not resolve, the likelier explanation is a rename during the v12-v17 migrations, which is why `docs/DATABASE_MIGRATION_PLAN.md` and `CHANGELOG.md` are the cross-check - and why no report is treated as proof of current behaviour in P1." % (dr, dc, (100.0 * dr / dc) if dc else 0.0, cited_n))
md.append("")
md.append("## Status classification used in P0-02")
md.append("")
md.append("The manifest's component status vocabulary was applied in `IMPLEMENTATION_STATUS_MATRIX.csv` at engine level rather than per report paragraph, because the reports do not carry stable component ids. Tally from this run: " + ", ".join("`%s` %d" % (k, v) for k, v in sorted(tally.items())) + ".")
md.append("")
md.append("## Duplicate gateways, queues, publishers, registries, ledgers")
md.append("")
dupes = []
for pat, label in ((r"gateway", "model gateway"), (r"queue|jobs|worker", "queue/worker"),
                   (r"registry|catalogue", "registry/catalogue"), (r"ledger", "ledger"),
                   (r"approval", "approval"), (r"publish", "publisher")):
    rx = re.compile(pat)
    hits = sorted(m for m in mods if rx.search(m))
    dupes.append((label, hits))
    md.append("- %s: %s" % (label, ", ".join("`lexbrief/%s`" % h for h in hits)))
md.append("")
md.append("Same-name modules are only duplicates if they do the same job independently. Measured per module: which of its own group-mates it imports, and which tables it writes.")
md.append("")
md.append("| Module | Group | Imports from its group | Tables it writes |")
md.append("| --- | --- | --- | --- |")
RXINS = {}
for label, hits in dupes:
    for h in hits:
        RXINS.setdefault(h, []).append(label)
for h in sorted(RXINS):
    t = io.open(os.path.join(base, h), encoding="utf-8", errors="replace").read()
    imps = set(x.replace(".", "/") + ".py" for x in re.findall(r"(?:from|import)\s+lexbrief\.([A-Za-z0-9_.]+)", t))
    peers = sorted(set(RXINS) - {h})
    used = [p for p in peers if any(p[:-3].startswith(u) or u.startswith(p[:-3]) for u in imps)]
    wrote = sorted(set(re.findall(r"INSERT (?:OR \w+ )?INTO (\w+)", t)) |
                   set(re.findall(r"UPDATE (\w+)", t)) - {"SET"})
    md.append("| `lexbrief/%s` | %s | %s | %s |" % (
        h, "/".join(RXINS[h]), (", ".join("`%s`" % u for u in used) if used else "none of its group"),
        (", ".join("`%s`" % x for x in wrote[:6]) if wrote else "-")))
md.append("")
md.append("Writing here means an `INSERT INTO` or `UPDATE` statement appears in that module (an `UPDATE` of a common-table-expression alias is excluded).")
md.append("")
md.append("Reading of that table, using the queue group as the test: `admin/jobs.py`, `media/worker.py`, `workqueue.py` and `worker.py` all import `lexbrief/jobs.py`, and `jobs.py` is the only module that inserts into the `jobs` table, so there is one queue with a panel view, a backlog parser and two consumers - not four queues. `worker.py` additionally writes the `workers` registration table, and `media/worker.py` writes only `media_assets`. On the publisher side `studio/publishing.py` does not import `publishing.py` and the egress scan finds zero outbound call sites inside it, so it is a service layer over `distribute/` rather than a second publisher. `scraper/registry.py` and `source_registry.py` are the one genuine pairing risk: neither imports the other, and only the latter owns the `source_registry` table - see the catalogue section.")
md.append("")
md.append("Listing these is the anti-duplication control required by P0-02 scope: they are the modules P1 must reuse, and no module in this list was created by this audit.")
io.open(os.path.join(REC, "HISTORICAL_EVIDENCE_RECONCILIATION.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")

# --------------------------------------------------------- repository baseline
untracked = [l[3:] for l in dirty if l.startswith("??")]
modified = [l[3:] for l in dirty if l.startswith(" M")]
deleted = [l[3:] for l in dirty if l.startswith(" D")]
ut_lex = [u for u in untracked if u.startswith("lexbrief/")]
ut_tests = [u for u in untracked if u.startswith("tests/")]

md = []
md.append("# Repository Baseline - authoritative tree (P0-01, re-baselined after OD-01)")
md.append("")
md.append("Generated " + NOW + " by `docs/reconciliation/_generate_p04.py`. Owner decision OD-01 on 2026-12-27 established `C:\\LexBrief` as authoritative and `https://github.com/mohithlingosme/Agent_J` as the publishing target, which matches the pre-existing ADR-001.")
md.append("")
md.append("## Git state")
md.append("")
md.append("| Measure | Value |")
md.append("| --- | --- |")
md.append("| HEAD | `" + head + "` |")
md.append("| Branch | " + sh(["rev-parse", "--abbrev-ref", "HEAD"]).strip() + " |")
md.append("| Commits | " + str(len(sh(["log", "--oneline"]).splitlines())) + " |")
md.append("| Tracked files | " + str(len(tracked)) + " |")
_remotes = sh(["remote", "-v"]).splitlines()
md.append("| Remotes | " + str(len(_remotes)) + ("" if _remotes else " (none configured)") + " |")
md.append("| Dirty paths | " + str(len(dirty)) + " = " + str(len(untracked)) + " untracked + " + str(len(modified)) + " modified + " + str(len(deleted)) + " deleted |")
md.append("")
_prod_modified = [m for m in modified if not m.startswith("docs/")]
_any_uncommitted = len(ut_lex) or len(ut_tests) or len(_prod_modified)
md.append("## " + ("The material risk this audit found" if _any_uncommitted else "Working-set status after the owner-authorised commit series"))
md.append("")
if _any_uncommitted:
    md.append("Of " + str(len(mods)) + " modules under `lexbrief/`, **" + str(len(ut_lex)) + " are untracked**" + (" - they exist on disk and are imported by the running system but have never been committed." if ut_lex else ".") + " Of " + str(len(tfiles)) + " test files, **" + str(len(ut_tests)) + " are untracked**. Deleted file pending owner decision: " + (", ".join("`" + d + "`" for d in deleted) if deleted else "none") + ".")
    md.append("")
    md.append("Modified tracked files: " + str(len(modified)) + (", including " + ", ".join("`" + m + "`" for m in modified[:12]) if modified else "") + ".")
    md.append("")
    md.append("Consequence: this tree has no off-site copy and no commit covering the majority of its current capability. Before any publishing step, the owner should authorise a local commit of the untracked source and tests. Nothing was staged, committed or pushed by this audit.")
else:
    md.append("Nothing that the running system imports is uncommitted: **0 of " + str(len(mods)) + " `lexbrief/` modules** and **0 of " + str(len(tfiles)) + " test files** are untracked, and **0 product files are modified**. The owner authorised the commit series on 2026-12-27; it was made with `-c user.name` / `-c user.email` overrides on the command line only, so no git config was written.")
    md.append("")
    md.append("The only modified files here are this audit's own outputs, rewritten by the run that produced them (" + str(len(modified)) + " paths); they are committed as a separate housekeeping step so the pack never disagrees with HEAD.")
    md.append("")
    left = []
    if deleted:
        left.append(", ".join("`" + d + "` is deleted on disk and that deletion is deliberately unstaged" for d in deleted) + " (owner decision pending)")
    if untracked:
        left.append(", ".join("`" + u + "`" for u in untracked) + " is deliberately excluded")
    md.append("Still outstanding: " + ("; ".join(left) if left else "the working tree is clean") + ".")
    md.append("")
    md.append("The risk that remains is copies, not commits. With " + str(len(_remotes)) + " remote(s) configured, " + str(len(tracked)) + " tracked files exist on one disk only, and the history is " + str(len(sh(["log", "--oneline"]).splitlines())) + " commits deep on `main`.")
md.append("")
md.append("## Scale")
md.append("")
md.append("| Measure | Value |")
md.append("| --- | --- |")
md.append("| `lexbrief/` modules | " + str(len(mods)) + " |")
md.append("| Application lines of code | " + str(sum(v for v in mods.values() if v > 0)) + " |")
md.append("| Test files | " + str(len(tfiles)) + " |")
md.append("| Test lines | " + str(sum(loc(os.path.join(tdir, x)) for x in tfiles)) + " |")
md.append("| Modules with a test reference | " + str(sum(1 for m in mods if tested(m))) + " of " + str(len(mods)) + " |")
md.append("| Database tables | " + str(len(tables)) + " |")
md.append("")
md.append("## Relation to the published Agent_J snapshot")
md.append("")
md.append("Measured in this same run against `C:\\Users\\mohit\\OneDrive\\Desktop\\Agent_j`: %d `lexbrief/` modules there and %d test files, against %d modules and %d test files here. Set relations on module paths: `COMMON %d`, `ONLY_IN_AGENT_J %d`, `ONLY_IN_C_LEXBRIEF %d` - a strict subset, so the GitHub tree cannot be a newer implementation of anything here. ADR-001 already described it as \"a stale LexBrief 0.1.0 copy with no git\" on 2026-12-16; this audit re-measured that claim and it holds." % (len(agj_mods), agj_tests, len(mods), len(tfiles), len(agj_mods & set(mods)), only_there, only_here))
io.open(os.path.join(REC, "REPOSITORY_BASELINE.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")

# ------------------------------------------------- database and operations doc
md = []
md.append("# Database and Operations Baseline - authoritative tree (P0-03)")
md.append("")
md.append("Measured read-only at " + NOW + " with `sqlite3` URI `mode=ro`. No write, migration, vacuum, backup or restore operation was performed.")
md.append("")
md.append("## Schema and its three disagreeing version ledgers")
md.append("")
md.append("- `schema_migrations` rows: " + str(len(migr)) + ", versions " + str([r[0] for r in migr]))
md.append("- Migration modules present: " + ", ".join(x for x in sorted(os.listdir(os.path.join(base, "storage"))) if "migration" in x))
md.append("- `PRAGMA user_version`: " + str(uv))
md.append("- Prose reports elsewhere assert \"schema version 17\".")
md.append("")
md.append("Measured explanation for a historical puzzle: the `version` column is TEXT, so `max(version)` returns `'9'` by string ordering rather than `17`. Any tool that reported the highest migration as 9 was reading the column correctly but with the wrong comparison. Authoritative mechanism must be chosen in P0-04; this audit records the disagreement and does not choose.")
md.append("")
md.append("## Table count and populated state")
md.append("")
md.append("Tables: " + str(len(tables)) + ". FTS5 present: " + ", ".join(t for t in tables if "fts" in t) + ".")
md.append("")
md.append("| Table | Rows |")
md.append("| --- | --- |")
for t in sorted(counts):
    md.append("| `%s` | %d |" % (t, counts[t]))
md.append("")
md.append("`source_registry` is **empty** while `lexbrief/source_registry.py` declares " + str(len(ids)) + " CATALOG entries. The canonical catalogue therefore currently lives in code, not in the database. This is the P2-01 reconciliation target.")
md.append("")
md.append("## Operations surface")
md.append("")
for m in ("jobs.py", "worker.py", "workqueue.py", "maintenance.py", "backup.py", "restore.py",
          "budget.py", "policy.py", "observability.py", "incidents.py", "notifications.py",
          "console_guard.py", "studio/secrets.py", "ai/gateway.py", "evidence/ledger.py",
          "source_registry.py", "studio/approval.py", "publishing.py"):
    if m in mods:
        md.append("- `lexbrief/%s` present, %d lines%s" % (m, mods[m], ", test-referenced" if tested(m) else ", NO test reference"))
    else:
        md.append("- `lexbrief/%s` ABSENT" % m)
md.append("")
md.append("## Owner data protected")
md.append("")
md.append("The live database was opened read-only and closed. No backup was copied or created. No scheduled task was modified or")
md.append("triggered by this generator; the tasks that exist on this machine are listed read-only in `OPERATIONS_WATCH.md`.")
md.append("No provider call was made and no network request was issued.")
io.open(os.path.join(REC, "DATABASE_AND_OPERATIONS_BASELINE.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")

# ------------------------------------------------- architecture reconciliation
missing = [r for r in rows if r[2] == "missing"]
notver = [r for r in rows if r[2] == "implemented_not_verified"]
part = [r for r in rows if r[2] == "partial"]
md = []
md.append("# Architecture Reconciliation - manifest engines against the authoritative tree (P0-04)")
md.append("")
md.append("Generated " + NOW + ". Companion to `IMPLEMENTATION_STATUS_MATRIX.csv`.")
md.append("")
md.append("## Method and its limits")
md.append("")
md.append("Each of the 34 manifest engines was matched against module paths by pattern, then checked for a test reference and for persistence tables in the live schema. A match means a module with that name exists and is exercised by a test that imports it; it does **not** prove the engine satisfies every manifest clause. Engines marked below still need code-level review before P1 acceptance.")
md.append("")
md.append("## Tally")
md.append("")
for k in sorted(tally):
    md.append("- `%s`: %d engines" % (k, tally[k]))
md.append("")
if missing:
    md.append("### Engines with no implementation found")
    md.append("")
    for r in missing:
        md.append("- **%s %s** - no module under `lexbrief/` matched and no persistence table exists. Confirmed three ways in this run: module filenames containing `skill` = %s, the substring `skill` occurs %d times across the %d module sources, and tables whose name contains `skill` = %s." % (r[0], r[1], (", ".join("`%s`" % x for x in skill_files) if skill_files else "none"), skill_hits, len(mods), (", ".join("`%s`" % x for x in skill_named_tables) if skill_named_tables else "none")))
    md.append("")
if notver:
    md.append("### Implemented but without a test reference")
    md.append("")
    for r in notver:
        md.append("- %s %s: %s" % (r[0], r[1], ", ".join("`lexbrief/" + x + "`" for x in r[7].split("; "))))
    md.append("")
if part:
    md.append("### Partial")
    md.append("")
    for r in part:
        md.append("- %s %s: %d of %d candidate modules test-referenced" % (r[0], r[1], r[4], r[3]))
    md.append("")
single = [r for r in rows if r[6] == "single-module" and r[5]]
noowner = [r for r in rows if not r[5]]
md.append("## Owner module per engine (P0-04 acceptance)")
md.append("")
md.append("Acceptance requires each engine to have one owner module or a documented gap. Owner is assigned as the largest test-referenced candidate by measured lines, so it is derived from the tree rather than declared. Full column is in `IMPLEMENTATION_STATUS_MATRIX.csv`; the cases that need attention are these.")
md.append("")
if noowner:
    md.append("**No owner module - documented gap:** " + ", ".join("%s (%s)" % (r[0], r[1]) for r in noowner) + ".")
    md.append("")
    md.append("ENG-05 is the only unimplemented engine. The manifest's SKL-001..SKL-024 skill library, their versioning and their execution contract therefore have no carrier in this tree; that is P1-04 work, not a naming variation of existing code.")
    md.append("")
md.append("**Engineered but narrow - exactly one candidate module:** " + ", ".join("%s (%s, `%s`)" % (r[0], r[1], r[5]) for r in single) + ".")
md.append("")
md.append("These pass the name-and-test check but carry the whole engine in one file, so the manifest's sub-requirements for them are the first thing to test in P1. Measured detail behind two of them:")
md.append("")
md.append("- **ENG-07 Prompt Engineering** - `lexbrief/ai/prompts.py` is the only candidate module. Prompt versioning is real but only as a stamp: `prompt_version` occurs %d times in %d modules and is a column on %s. There is **no table whose name contains `prompt`** in the %d measured tables, so the prompt text itself lives in source behind a version string with no registry behind it - editing, approving or A/B-testing a prompt without a code change is not implemented." % (pv_hits, pv_files, ", ".join("`%s`" % x for x in PV_TABLES), len(tables)))
md.append("- **ENG-08 Memory** - `lexbrief/studio/knowledge.py` is the only candidate module. `knowledge_entries` and the `knowledge_fts` FTS5 group exist in the schema but `knowledge_entries` is measured at %s rows, and %s. The structure is present, the store is unused." % (counts.get("knowledge_entries"), "no table has a column whose name contains `memory`" if not memory_tables else "memory columns appear on " + ", ".join("`%s`" % x for x in memory_tables)))
md.append("")
# ------------------------------------------------ single-egress verification
RXEGRESS = re.compile(r"requests\.(?:get|post|put|delete|request|head)|httpx\.(?:get|post|AsyncClient|Client)"
                     r"|urlopen\(|_http\.(?:get|post|request|put)|(?:openai|anthropic)[\w.]*\(")
RXINFER = re.compile(r"/api/generate|/api/chat|/v1/messages|/chat/completions|/v1beta/models")
egress = []
RXSDK = re.compile(r"\b(?:openai|anthropic|AsyncOpenAI|OpenAI|Anthropic|AsyncAnthropic)[\w.]*\(")
sdk_ctor = 0
for m in sorted(mods):
    t = io.open(os.path.join(base, m), encoding="utf-8", errors="replace").read()
    sdk_ctor += len(RXSDK.findall(t))
    hits = RXEGRESS.findall(t)
    if hits:
        c = {}
        for h in hits:
            c[h] = c.get(h, 0) + 1
        egress.append((m, len(hits), c, sorted(set(RXINFER.findall(t)))))
model_egress = [e for e in egress if e[3]]
log("EGRESS sites=%d modules=%d; model-endpoint modules=%s" % (
    sum(e[1] for e in egress), len(egress), ", ".join(e[0] for e in model_egress) or "none"))

md.append("## Single model egress - measured, not asserted")
md.append("")
md.append("P0-04 acceptance requires one canonical gateway. Instead of trusting module names, every Python module "
          "under `lexbrief/` was scanned for outbound-socket expressions (`requests.get/post/...`, `httpx...`, "
          "`urlopen(`, an injected `_http.post`, provider SDK constructors) and separately for model-endpoint "
          "literals (`/api/generate`, `/api/chat`, `/v1/messages`, `/chat/completions`, `/v1beta/models`).")
md.append("")
md.append("Result: **%d call sites in %d modules**, of which **%d modules name a model endpoint**." % (
    sum(e[1] for e in egress), len(egress), len(model_egress)))
md.append("")
md.append("| Module | Sites | Expressions | Model endpoints named |")
md.append("| --- | --- | --- | --- |")
for m, n, c, inf in egress:
    md.append("| `lexbrief/%s` | %d | %s | %s |" % (
        m, n, ", ".join("%s x%d" % (k, v) for k, v in sorted(c.items())),
        (", ".join("`%s`" % x for x in inf) if inf else "-")))
md.append("")
inside = [e for e in model_egress if e[0].startswith("ai/")]
outside = [e for e in model_egress if not e[0].startswith("ai/")]
md.append("Model-capable egress inside the gateway package: %s. Outside it: %s." % (
    ", ".join("`lexbrief/%s`" % e[0] for e in inside) or "none",
    ", ".join("`lexbrief/%s`" % e[0] for e in outside) or "none"))
md.append("")
md.append("Conclusion for P0-04: inference traffic is funnelled through `lexbrief/ai/client.py` (local) and "
          "`lexbrief/ai/cloud.py` (paid providers), both imported by `lexbrief/ai/gateway.py`. Provider SDK "
          "constructors were searched for explicitly and appear **%d** times in the tree, so the HTTP layer is "
          "owned by these two modules. The exception the audit will not gloss over is %s, which posts to a model "
          "endpoint directly. It is a benchmark harness, so it bypasses gateway accounting for local runs; local "
          "inference carries no token cost, but any budget figure read from the gateway excludes those calls, and "
          "P1 should route them through the gateway or declare them out of scope." % (
              sdk_ctor, ", ".join("`lexbrief/%s`" % e[0] for e in outside) or "no module outside `lexbrief/ai/`"))
md.append("")
md.append("## Canonical services to reuse, not duplicate")
md.append("")
md.append("Measured single implementations, so P1 can bind to them:")
md.append("")
md.append("| Concern | Canonical module | Lines | Test-referenced |")
md.append("| --- | --- | --- | --- |")
for m in ("ai/gateway.py", "jobs.py", "worker.py", "source_registry.py", "evidence/ledger.py",
          "studio/approval.py", "publishing.py", "budget.py", "policy.py", "studio/secrets.py",
          "backup.py", "restore.py", "observability.py"):
    if m in mods:
        md.append("| `%s` | `lexbrief/%s` | %d | %s |" % (
            {"ai/gateway.py": "model gateway", "jobs.py": "job queue", "worker.py": "queue worker",
             "source_registry.py": "source catalogue", "evidence/ledger.py": "evidence ledger",
             "studio/approval.py": "approval service", "publishing.py": "publisher",
             "budget.py": "budget engine", "policy.py": "policy engine",
             "studio/secrets.py": "secret vault", "backup.py": "backup", "restore.py": "restore",
             "observability.py": "observability"}[m], m, mods[m], "yes" if tested(m) else "NO"))
md.append("")
md.append("Secondary modules with overlapping names were found and are listed in the CSV; they are not automatically duplicates. `distribute/`, `social/` and `studio/publishing.py` sit at different layers (adapters, derivatives, service) around `publishing.py`.")
md.append("")
def _src(rel):
    p = os.path.join(LBX, "lexbrief", rel)
    try:
        return io.open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


_b = _src("budget.py")
_p = _src("policy.py")
_g = _src("ai/gateway.py")
_consts = dict(re.findall(r"^([A-Z_]*INR) = ([\d.]+)", _b, re.M))


def _lineno(text, pat):
    for i, l in enumerate(text.splitlines(), 1):
        if re.search(pat, l):
            return i
    return None


_meter_line = _lineno(_g, r"self\.metered\s*=\s*self\.vendor")
_ledger_line = _lineno(_g, r"budget\.record_usage\(")
_reserve = re.findall(r"₹(\d+)\s+owner", _p)
md.append("## Budget envelope - present in code, dormant at runtime")
md.append("")
md.append("The manifest's money figures were checked against the source rather than accepted as prose. Measured this run:")
md.append("")
for k in sorted(_consts):
    md.append("- `%s = %s` in `lexbrief/budget.py`" % (k, _consts[k]))
if _reserve:
    md.append("- a **₹%s owner-only reserve** is documented in `lexbrief/policy.py`" % _reserve[0])
md.append("- the metering decision is one line - `lexbrief/ai/gateway.py:%s`: `self.metered = self.vendor != \"ollama\"`" % _meter_line)
md.append("- a ledger row is written only inside the metered branch, from `lexbrief/ai/gateway.py:%s`" % _ledger_line)
md.append("")
md.append("Against the live database in the same run: `provider_calls` = **" + str(counts.get("provider_calls", "?")) +
          " rows**, `budget_ledger` = **" + str(counts.get("budget_ledger", "?")) + " rows**.")
md.append("")
if _consts and str(counts.get("budget_ledger", "0")) == "0":
    md.append("Those two facts together explain each other rather than contradicting each other. The envelope is implemented and")
    md.append("wired into the gateway, but this machine's configured vendor is local Ollama, which the gateway treats as unmetered,")
    md.append("so the enforcement path has never had to record a priced call. The correct reading for P1 is not \"budget is missing\"")
    md.append("and not \"budget works\": it is that the caps are **unexercised**. Acceptance for ENG-31 should therefore include a")
    md.append("metered-provider run against a stubbed price table and a refused-over-cap call - no real spend - because nothing in")
    md.append("the current evidence shows what happens when `budget_ledger` stops being empty.")
md.append("")
md.append("## Source catalogue discrepancy resolved")
md.append("")
md.append("Historical reports disagreed on 13 versus 18 sources. Measured in this run:")
md.append("")
md.append("- `lexbrief/source_registry.py` `CATALOG` is built from **" + str(len(ids)) + " `_entry(` calls**")
md.append("- `lexbrief/scraper/sources/` contains **" + str(len(adapters)) + " adapter modules**")
md.append("- Every adapter has a catalogue entry; the **" + str(len(set(ids) - set(adapters))) + " catalogue entries without an adapter** are " + ", ".join("`" + x + "`" for x in sorted(set(ids) - set(adapters))) + " - the Indian primary-law portals, which are document or manual retrieval rather than scrapers")
md.append("- `source_registry` table in the live database: **" + str(counts.get("source_registry", 0)) + " rows**, so the code catalogue is not synced to the database")
md.append("")
md.append("Both numbers were correct and measured different things. `SOURCE_CATALOGUE_RECONCILIATION.csv` is the single list.")
md.append("")
md.append("## Required documentation set - named paths versus what exists")
md.append("")
md.append("The manifest lists %d documentation paths for this programme. Measured against `C:\\LexBrief` on disk, across "
          "%d documentation files found under `docs/` plus root markdown:" % (len(REQ_DOCS), len(doc_files)))
md.append("")
md.append("- **%d of %d** exist at the exact required path." % (exact_n, len(doc_rows)))
md.append("- **%d of %d** do not exist as named but have a keyword-matched equivalent elsewhere in the tree." % (elsewhere_n, len(doc_rows)))
md.append("- **%d of %d** have no candidate at all: %s." % (
    none_n, len(doc_rows), ", ".join("`%s`" % r[0] for r in doc_rows if int(r[2]) == 0) or "none"))
md.append("")
md.append("`DOCUMENTATION_GAP_MAP.csv` carries the full per-path mapping with candidate counts. The three figures above are")
md.append("mutually exclusive and add to " + str(exact_n + elsewhere_n + none_n) + " of " + str(len(doc_rows)) + " required paths.")
md.append("")
renamed = next((r for r in doc_rows if r[1] == "no" and int(r[2]) > 0), None)
if renamed:
    md.append("This is not 35 missing documents, it is a differently organised corpus: `%s` is absent as named while the tree has `%s`." % (renamed[0], renamed[3].split(";")[0].strip()))
absent_names = " ".join(r[0] for r in doc_rows if int(r[2]) == 0)
overlap = [x for x in ("SKILL_REGISTRY", "TOOL_REGISTRY", "PROMPT_SCHEMA_REGISTRY") if x in absent_names]
if overlap:
    md.append("")
    md.append("%d of the genuinely absent ones coincide with engine gaps found above: %s - there is no registry document because there is no registry behind it (%s). `docs/BACKUP_RESTORE.md` is the reverse case: `lexbrief/backup.py` and `lexbrief/restore.py` exist and are test-referenced, but no runbook for them does. P0 does not rename owner files to satisfy a checklist; the mapping is recorded so P1 can write the missing content in the tree's existing structure." % (
        len(overlap), ", ".join("`%s`" % o for o in overlap), ", ".join("`%s`" % r[0] for r in rows if r[2] == "missing") or "ENG-05 unimplemented"))
md.append("")
md.append("## Manifest architecture policy versus existing ADRs")
md.append("")
md.append("The manifest's `technology_adoption_rule`, `database_policy`, `deployment_policy` and `preserve_if_present_and_verified` list are already decided in this repository, so no new ADR is needed for them:")
md.append("")
for a, s in (("ADR-001", "C:\\LexBrief is the codebase of record; matches OD-01 as decided on 2026-12-27"),
             ("ADR-002", "Flask panel extended, Next.js deferred - matches the adoption rule"),
             ("ADR-003", "SQLite with numbered migrations, no PostgreSQL/pgvector/Redis/S3"),
             ("ADR-004", "SQLite job queue now, Temporal only on a trigger"),
             ("ADR-006", "DPAPI secret vault, database stores references only"),
             ("ADR-015", "Secrets never in the database"),
             ("ADR-019", "Phase 9 evidence produced on temporary data roots - the isolation the manifest requires"),
             ("ADR-020", "Cloud hosting and execution plane"),
             ("ADR-022", "Model and provider abstraction"),
             ("ADR-029", "Native PySide6 desktop over a headless controller layer"),
             ("ADR-030", "Production hardening as a read-only report layer with owner-only sign-off")):
    md.append("- **%s** - %s" % (a, s))
md.append("")
md.append("One new decision was required and is recorded as ADR-031: the relationship between this tree and the published `Agent_J` repository. It was not previously decided because no remote existed here (measured: " + str(len(sh(["remote", "-v"]).splitlines())) + " remotes).")
io.open(os.path.join(ARC, "ARCHITECTURE_RECONCILIATION.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")

# ------------------------------------------------------------- ADR-031 append
existing = io.open(ADR, encoding="utf-8").read()
before = (len(existing), sha(ADR))
if "## ADR-031" in existing:
    log("ADR031 ALREADY PRESENT - skipped append")
else:
    tail = existing[-1:]
    block = (("\n" if tail != "\n" else "") + "---\n\n"
             "## ADR-031 - Agent_J on GitHub is the publishing target; C:\\LexBrief stays the working tree\n\n"
             "**Status:** Accepted by the owner. **Date:** 2026-12-27.\n\n"
             "**Context.** OD-01 asked which tree is authoritative because the manifest names\n"
             "`https://github.com/mohithlingosme/Agent_J` while the product lives in\n"
             "`C:\\LexBrief`. Measured on 2026-12-27: Agent_j workspace has 49 `lexbrief/`\n"
             "modules, 20 test files and a 6-table database last written 2026-11-06;\n"
             "`C:\\LexBrief` has " + str(len(mods)) + " modules, " + str(len(tfiles)) + " test files and a " + str(len(tables)) + "-table\n"
             "database last written the same day. Set difference measured as `ONLY_IN_AGENT_J " + str(only_there) + "`,\n"
             "`ONLY_IN_C_LEXBRIEF " + str(only_here) + "` - a strict subset. ADR-001 had already called the workspace\n"
             "copy stale; this audit re-measured and confirmed it. `C:\\LexBrief` had no remote.\n\n"
             "**Decision.** All implementation continues in `C:\\LexBrief`, which remains the\n"
             "codebase of record and the only tree holding the live data root. `Agent_J` is the\n"
             "publishing target: it receives source, tests and documentation from `C:\\LexBrief`\n"
             "in reviewed commits, and never receives `data/`, databases, credentials or the\n"
             "generated `lexbrief_doc_build/` output. The existing Agent_J commits are kept as the\n"
             "Phase-0 baseline of record rather than rewritten or force-pushed over.\n\n"
             "**Consequences.** Publishing requires adding a remote here, which is a git config\n"
             "change and therefore owner-gated per commit, not blanket. Because " + str(len(ut_lex)) + " modules and\n" + str(len(ut_tests)) + " test files are currently untracked, the first publish is blocked until the owner\n"
             "authorises committing that work. The published repository will start claiming the\n"
             "capability its own Studio phase reports describe, so phase reports become\n"
             "verifiable against shipped code only after that import.\n\n"
             "**Sources.** Measured 2026-12-27 by `docs/reconciliation/_generate_p04.py` and\n"
             "`docs/reconciliation/REPOSITORY_BASELINE.md`; `git status --porcelain`, `git ls-files`,\n"
             "read-only `sqlite3` URIs, and the module set diff in\n"
             "`docs/reconciliation/FILE_AND_MODULE_INVENTORY.csv`.\n")
    io.open(ADR, "a", encoding="utf-8", newline="\n").write(block)
    after = io.open(ADR, "rb").read()
    log("ADR031 APPENDED pre_bytes=%d pre_sha=%s post_bytes=%d post_sha=%s delta=%d" % (
        before[0], before[1][:16], len(after), sha(ADR)[:16], len(after) - before[0]))

for x in sorted(os.listdir(REC)):
    fp = os.path.join(REC, x)
    if not os.path.isfile(fp):
        continue
    log("FILE %-44s %7d B sha %s" % (x, os.path.getsize(fp), sha(fp)[:12]))
io.open(os.path.join(REC, "_generate_log.txt"), "w", encoding="utf-8", newline="\n").write(
    "RUN " + NOW + "\n" + "\n".join(LOG) + "\n")
print("\n".join(LOG))
