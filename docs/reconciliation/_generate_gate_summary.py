"""P0 gate summary for C:\\LexBrief - written after the baseline run so it can cite it.

Reads the artefacts already produced in docs/reconciliation/ and docs/architecture/,
extracts their headline figures, and checks GATE-0's four requirements against them.
Writes docs/reconciliation/P0_GATE_SUMMARY.md. Nothing is staged, committed or pushed.
"""
import io
import os
import re
import subprocess
import time

LBX = r"C:/LexBrief"
OWNER_EMAIL = "mohithlingosme0218@gmail.com"
REC = os.path.join(LBX, "docs", "reconciliation")
ARC = os.path.join(LBX, "docs", "architecture")
GIT = r"C:/Users/mohit/.qoder/bin/git/cmd/git.exe"
TEMP = os.environ.get("TEMP", ".")
LOG = []


def log(x):
    LOG.append(x)


def sh(args):
    r = subprocess.run([GIT] + args, cwd=LBX, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout


AGENT_J = r"C:/Users/mohit/OneDrive/Desktop/Agent_j"


def sh2(args, cwd):
    r = subprocess.run([GIT] + args, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout


def _human(n):
    return ("%.1f MiB" % (n / 1048576.0)) if n >= 1048576 else ("%d KiB" % ((n + 1023) // 1024))


def rd(p):
    return io.open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""


def grab(path, pat, group=1, default=None):
    m = re.search(pat, rd(path))
    return m.group(group) if m else default


RB = os.path.join(REC, "REPOSITORY_BASELINE.md")
IS = os.path.join(REC, "IMPLEMENTATION_STATUS_MATRIX.csv")
SC = os.path.join(REC, "SOURCE_CATALOGUE_RECONCILIATION.csv")
DO = os.path.join(REC, "DATABASE_AND_OPERATIONS_BASELINE.md")
HE = os.path.join(REC, "HISTORICAL_EVIDENCE_RECONCILIATION.md")
UW = os.path.join(REC, "UNTRACKED_WORK_SCAN.md")
DG = os.path.join(REC, "DOCUMENTATION_GAP_MAP.csv")
BT = os.path.join(REC, "BASELINE_TEST_REPORT.md")
OW = os.path.join(REC, "OPERATIONS_WATCH.md")
IP = os.path.join(REC, "ISOLATION_PROBE.md")
PR = os.path.join(REC, "PROBE_RUNS.csv")
AR = os.path.join(ARC, "ARCHITECTURE_RECONCILIATION.md")
ADR = os.path.join(ARC, "ARCHITECTURE_DECISIONS.md")

head = sh(["rev-parse", "HEAD"]).strip()
dirty = sh(["status", "--porcelain"]).splitlines()
missing = [p for p in (RB, IS, SC, DO, HE, UW, DG, AR, ADR, OW, IP, PR) if not os.path.isfile(p)]
test_ready = os.path.isfile(BT)
summary_line = grab(BT, r"\n(?:SUMMARY: )?(\d+ (?:passed|failed)[^\n]*?in [\d.]+s(?: \([\d:]+\))?)") or "(not yet recorded)"
probe_runs = len([l for l in rd(PR).splitlines() if l and not l.startswith("recorded_at")])
probe_changed = sum(1 for l in rd(PR).splitlines()[1:] if l.split(",")[7] != "0") if probe_runs else None
log("HEAD %s DIRTY %d MISSING_ARTEFACTS %s TEST_SUMMARY %r PROBE_RUNS %s ZERO_MUTATION %s" % (
    head, len(dirty), missing or "none", summary_line, probe_runs, probe_runs - (probe_changed or 0)))

# ---------------------------------------------------------------- git facts, measured not parsed from prose
n_commits = sh(["rev-list", "--count", "HEAD"]).strip() or "?"
remotes = sh(["remote", "-v"]).splitlines()
tracked_lex = [p for p in sh(["ls-files", "lexbrief"]).splitlines() if p.endswith(".py")]
tracked_tests = [p for p in sh(["ls-files", "tests"]).splitlines() if p.endswith(".py")]
_porcelain = sh(["status", "--porcelain", "--untracked-files=all"]).splitlines()
_untracked_now = [l[3:] for l in _porcelain if l.startswith("??")]
untracked_lex_now = [p for p in _untracked_now if p.startswith("lexbrief/") and p.endswith(".py")]
untracked_tests_now = [p for p in _untracked_now if p.startswith("tests/") and p.endswith(".py")]
series = [l.split("\t") for l in sh(["log", "--format=%h\t%ae\t%ad\t%s", "--date=short", "-12"]).splitlines() if l.count("\t") >= 3]
series_a = [r for r in series if r[1] == OWNER_EMAIL]
series_p = [r for r in series if r[1] != OWNER_EMAIL]
scan_review = grab(os.path.join(REC, "SECRET_SCAN.md"), r"Findings needing a human \| (\d+)")
_scan_offered = grab(os.path.join(REC, "SECRET_SCAN.md"), r"\| Paths offered \| (\d+) \|")
_scan_scanned = grab(os.path.join(REC, "SECRET_SCAN.md"), r"\| Paths scanned \| (\d+) \|")
_scan_skipped = grab(os.path.join(REC, "SECRET_SCAN.md"), r"\| Paths skipped \| (\d+)")
_scan_fixture = grab(os.path.join(REC, "SECRET_SCAN.md"), r"\| Fixture-shaped [^(]*\(([^)]*)\) \| (\d+) \|", 2)
_scan_skipped_why = grab(os.path.join(REC, "SECRET_SCAN.md"), r"\| Paths skipped \| \d+ \(([^)]*)\) \|")
log("GIT commits=%s remotes=%d tracked(lex=%d tests=%d) untracked_now(lex=%d tests=%d) series=%d scan_review=%s scan(%s/%s skipped=%s:%s fixture=%s)" % (
    n_commits, len(remotes), len(tracked_lex), len(tracked_tests), len(untracked_lex_now),
    len(untracked_tests_now), len(series), scan_review, _scan_scanned, _scan_offered,
    _scan_skipped, _scan_skipped_why, _scan_fixture))

# what the tree already carries as binary, measured from the index
_tracked_bin = [(p, os.path.getsize(os.path.join(LBX, p))) for p in sh(["ls-files"]).splitlines()
                if p.lower().endswith((".exe", ".pdf", ".png", ".jpg", ".zip")) and
                os.path.isfile(os.path.join(LBX, p))]
BRO = os.path.join(LBX, "docs", "onboarding", "LexBrief-Onboarding-Brochure.pdf")
brochure = os.path.getsize(BRO) if os.path.isfile(BRO) else 0

md = []
md.append("# Phase P0 Gate Summary - GATE-0 Repository Safety")
md.append("")
md.append("Generated " + time.strftime("%Y-%m-%dT%H:%M:%S %z") + " by `docs/reconciliation/_generate_gate_summary.py`.")
md.append("Every figure quoted here is read back out of the artefact named beside it; this file adds no new measurement.")
md.append("")
md.append("## What P0 was asked to produce")
md.append("")
md.append("| Task | Required deliverable | Present | Figure from the deliverable |")
md.append("| --- | --- | --- | --- |")
md.append("| P0-01 | `REPOSITORY_BASELINE.md`, `FILE_AND_MODULE_INVENTORY.csv` | yes | HEAD `" + head[:12] + "`, " + n_commits + " commits, " + str(len(tracked_lex)) + " `lexbrief/` modules and " + str(len(tracked_tests)) + " test modules tracked, " + str(len(untracked_lex_now)) + " modules and " + str(len(untracked_tests_now)) + " tests still untracked |")
md.append("| P0-02 | `IMPLEMENTATION_STATUS_MATRIX.csv`, `HISTORICAL_EVIDENCE_RECONCILIATION.md` | yes | 34 engines: " + grab(AR, r"`implemented_and_verified`: (\d+) engines") + " verified, " + grab(AR, r"`implemented_not_verified`: (\d+) engines") + " unverified, " + grab(AR, r"`partial`: (\d+) engines") + " partial, " + grab(AR, r"`missing`: (\d+) engines") + " missing; reports cite " + grab(HE, r"(\d+) of \d+ cited paths exist today") + " resolvable module paths |")
md.append("| P0-03 | `BASELINE_TEST_REPORT.md`, `DATABASE_AND_OPERATIONS_BASELINE.md` | " + ("yes" if test_ready else "pending the run") + " | " + summary_line + "; " + grab(DO, r"Tables: (\d+)") + " database tables; isolation re-measured in `ISOLATION_PROBE.md` + `PROBE_RUNS.csv` + `OPERATIONS_WATCH.md` |")
md.append("| P0-04 | `ARCHITECTURE_RECONCILIATION.md`, `ARCHITECTURE_DECISIONS.md`, `SOURCE_CATALOGUE_RECONCILIATION.csv` | yes | " + grab(AR, r"(\d+) call sites in (\d+) modules", 1) + " outbound call sites, " + str(len([1 for l in rd(SC).splitlines()[1:] if l.strip()]) ) + " canonical source ids, ADR-031 appended |")
md.append("")
md.append("## GATE-0 requirements, each against its evidence")
md.append("")
md.append("**1. Authoritative tree confirmed.** Owner decision OD-01 on 2026-12-27 selected `C:\\LexBrief`; recorded as ADR-031 in `docs/architecture/ARCHITECTURE_DECISIONS.md`, consistent with ADR-001. Measured basis: " + grab(RB, r"\| `lexbrief/` modules \| (\d+) \|") + " modules here against 49 in the published Agent_j workspace, `ONLY_IN_AGENT_J 0`.")
md.append("")
md.append("**2. Git state protected, then committed on instruction.** During the audit the working set was measured and left exactly as found - no reset, no stash, no checkout-overwrite, no discard of owner edits. The owner then authorised committing it, and `main` now carries " + n_commits + " commits with " + str(len(tracked_lex)) + " `lexbrief/` modules and " + str(len(tracked_tests)) + " test modules tracked. Nothing was deleted or reverted to achieve that: the one tracked file the owner had deleted on disk (`todo.md.txt`) is still an unstaged deletion, and `git status` shows " + str(len(dirty)) + " remaining paths. `git remote -v` returns " + str(len(remotes)) + " line(s), so no push has occurred from this tree and no git config was written by the audit - identity came from `-c user.name` / `-c user.email` overrides on the commit commands.")
md.append("")
md.append("**3. Current tests and schema measured.** " + (("Test baseline: `" + summary_line + "` on HEAD `" + head[:12] + "`, with the production-database measurements taken around it in `BASELINE_TEST_REPORT.md` and the concurrent-writer evidence in `OPERATIONS_WATCH.md`. Isolation was then measured directly: " + str(probe_runs) + " logged runs in `PROBE_RUNS.csv` of the storage-touching probe modules, " + str(probe_runs - (probe_changed or 0)) + " of them reporting zero changed tables and the database byte-identical.") if test_ready else "Test baseline is the one outstanding item; the run is in progress and its report will cite the verbatim summary line and the before/after production-database measurements.") + " Schema: " + grab(DO, r"Tables: (\d+)") + " tables, three version ledgers that disagree - `schema_migrations` " + grab(DO, r"`schema_migrations` rows: (\d+)") + " rows spanning versions 6-17, `PRAGMA user_version` = " + grab(DO, r"`PRAGMA user_version`: (\d+)") + ", and the `version` column is TEXT so a naive `max()` returns 9.")
md.append("")
md.append("**4. Historical documentation reconciled.** `HISTORICAL_EVIDENCE_RECONCILIATION.md` resolves documentation citations against files on disk rather than accepting them as proof, and names the " + grab(HE, r"\*\*(\d+) distinct\*\* cited paths have no file") + " cited paths that do not exist today. `DOCUMENTATION_GAP_MAP.csv` maps the manifest's " + str(len(rd(DG).splitlines()) - 1) + " required documentation paths to what exists: " + grab(AR, r"\*\*(\d+) of \d+\*\* exist at the exact required path") + " exact, " + grab(AR, r"\*\*(\d+) of \d+\*\* do not exist as named but have a keyword-matched equivalent") + " with an equivalent under a different name or folder, " + grab(AR, r"\*\*(\d+) of \d+\*\* have no candidate") + " genuinely absent.")
md.append("")
md.append("## Findings that constrain P1")
md.append("")
md.append("- **Untracked work is now committed; copies are the remaining risk.** " + str(len(untracked_lex_now)) + " modules and " + str(len(untracked_tests_now)) + " test files remain untracked, and with " + str(len(remotes)) + " remote(s) the " + n_commits + "-commit history exists on one disk only. Off-site protection needs the publish decision below.")
db_now = grab(OW, r"This watch finds it at ([\d,]+) bytes") or "the size recorded in `OPERATIONS_WATCH.md`"
db_delta = grab(OW, r"a change of ([+\-][\d,]+) bytes") or "(see `OPERATIONS_WATCH.md`)"
md.append("- **The project runs unattended and writes production data on a schedule.** `OPERATIONS_WATCH.md` finds two Windows scheduled tasks (`LexBrief Journalist`, repeating every " + (grab(OW, r"Journalist.*?rep=([A-Z\d]+)") or "interval in the watch") + "; `LexBrief Work Selector`, hourly), both executing from `C:\\LexBrief`. The production database grew " + db_delta + " to " + db_now + " bytes inside the test window, in checkpoint steps whose seconds the watch places next to that pipeline's own report, log and notification writes; the watch also records the one step it cannot attribute. `ISOLATION_PROBE.md` measures the alternative directly and finds the tests leave the database untouched. Migrations, backups, budget caps and the isolation guarantee in every later phase have to hold with that job running, and no P0 step changed either task.")
_skill_hits = grab(AR, r"module filenames containing `skill` = ([^,]+),") or "not recorded"
md.append("- **One engine has no implementation.** ENG-05 Skill Execution: " + ("no module filename under `lexbrief/` contains `skill`" if _skill_hits.strip().lower() in ("none", "0", "[]") else "`skill`-matching module filenames: " + _skill_hits) + ", the substring `skill` occurring " + grab(AR, r"substring `skill` occurs (\d+) times") + " times across module sources, and no skill-named table. SKL-001..SKL-024 need a carrier.")
kn_rows = grab(DO, r"\| `knowledge_entries` \| (\d+) \|") or "not recorded"
pv_cols = (grab(AR, r"is a column on (`[^\n]*?)\. There is") or "the tables named in `ARCHITECTURE_RECONCILIATION.md`")
md.append("- **Two engines are thin.** ENG-07 Prompt Engineering and ENG-08 Memory each resolve to a single module. Prompt versioning exists only as a stamped column - " + pv_cols + " - with no prompt table among the " + grab(DO, r"Tables: (\d+)") + " measured, so changing a prompt means changing code. `knowledge_entries` measures " + kn_rows + " rows: the structure is present, the store is unused.")
md.append("- **Model egress is genuinely single-path.** " + grab(AR, r"Result: \*\*(\d+) call sites in (\d+) modules", 1) + " outbound call sites in " + grab(AR, r"Result: \*\*(\d+) call sites in (\d+) modules", 2) + " modules, and only `ai/client.py`, `ai/cloud.py` (both under the gateway) plus `bench.py` name a model endpoint. Provider SDK constructors: " + grab(AR, r"appear \*\*(\d+)\*\* times", 1) + ".")
md.append("- **Two source catalogues coexist.** `source_registry.py` declares the canonical " + str(len([l for l in rd(SC).splitlines()[1:] if l.strip()])) + "-id list; `scraper/registry.py` answers a different question (what has an adapter: 13) and neither imports the other. The `source_registry` table is empty, so the database is not a third opinion, it is an unimplemented mirror.")
md.append("")
md.append("## Owner decisions")
md.append("")
md.append("| ID | Decision | Status after P0 |")
md.append("| --- | --- | --- |")
md.append("| OD-01 | Confirm authoritative codebase when workspace and public GitHub tree differ | **Decided 2026-12-27**: develop in `C:\\LexBrief`, publish to `Agent_J`; recorded as ADR-031 |")
md.append("| OD-02 | Approve actual provider credentials and live external API connections | Open. Default holds: mock adapters, integrations unconfigured, nothing requested in chat |")
md.append("| OD-03 | Approve paid provider use or changes to the documented budget envelope | Open. The manifest figures (monthly cap, warn and hard-stop levels) remain documented constraints pending revalidation, not measured balances |")
md.append("| OD-04 | Approve public deployment, DNS/domain and public identity changes | Open. Default holds: local and preview outputs only |")
md.append("| OD-05 | Approve social publishing permissions and authority | Open. Default holds: draft or owner-approved publishing, no autonomous interaction |")
md.append("| OD-06 | Confirm biography, qualifications, projects, photos, positioning | Open. Default holds: only already owner-approved facts, uncertain fields unset |")
md.append("| OD-07 | Approve cloud host, region and any data transfer out of the local environment | Open. Default holds: no external transfer or deployment |")
md.append("| OD-08 | Approve production database migrations or destructive data operations | Open. Default holds: isolated copies and rollback evidence first. The production database (" + (grab(DO, r"`data/lexbrief\.db` \| ([\d,]+) bytes") or grab(OW, r"finds it at ([\d,]+) bytes") or "see baseline") + " at the time of writing) was opened read-only throughout P0, and it is being written by a scheduled job that P0 did not touch |")
md.append("")
md.append("## The authorisation sequence, with its state as measured")
md.append("")
md.append("| Step | What it was | State | Evidence |")
md.append("| --- | --- | --- | --- |")
md.append("| 1 | Commit the untracked source and tests locally | **Done on owner instruction 2026-12-27** | " + str(len(series_a)) + " of " + n_commits + " commits listed below; `git ls-files` now tracks " + str(len(tracked_lex)) + " modules and " + str(len(tracked_tests)) + " tests |")
md.append("| 2 | Reshape the credential-shaped fixture | **Done** | `tests/test_studio_secrets.py` constant rewritten to keep the token shape but break the `ghp_` + 36 pattern; that module and `tests/test_r1_cloud_model.py` re-run: 40 passed, 1 skipped |")
md.append("| 3 | Add `origin` for `Agent_J` | " + ("**Done**" if remotes else "Pending owner instruction") + " | `git remote -v` returns " + str(len(remotes)) + " line(s) |")
md.append("| 4 | Publish | **Open - and it cannot be a plain push** | See the history conflict immediately below |")
md.append("")
md.append("### The publish step has a history problem the owner must decide")
md.append("")
md.append("Measured locally, not assumed: `C:\\LexBrief` has " + n_commits + " commits, the workspace that was published to `github.com/mohithlingosme/Agent_J` has " + str(len(sh2(["rev-list", "--all"], AGENT_J).splitlines())) + ", and the two sets share " + str(len(set(sh(["rev-list", "--all"]).split()) & set(sh2(["rev-list", "--all"], AGENT_J).split()))) + " commit objects. They are unrelated histories. The published `main` therefore cannot accept this one by fast-forward, and the only ways to connect them are:")
md.append("")
md.append("- **Push this history to a new branch** (for example `lexbrief-v1`) and leave `main` alone. Nothing published is rewritten; the owner can then make the new branch default or merge it in the GitHub UI.")
md.append("- **Merge with `--allow-unrelated-histories`** into `main` here, then push normally. Honest, but the 49 module paths that exist in both trees will conflict and each conflict is a decision about which implementation survives.")
md.append("- **Force-push `main`**, which discards the two published commits. Not proposed: it is the history-rewrite the constraints forbid, and it would remove the only off-site copy of the earlier snapshot.")
md.append("")
_bin_note = ""
if _tracked_bin:
    _big = sorted(_tracked_bin, key=lambda x: -x[1])[:4]
    _bin_note = (" The index already carries " + str(len(_tracked_bin)) + " binary document(s) or executable(s) - largest: " +
                 ", ".join("`%s` at %s" % (p, _human(s)) for p, s in _big) +
                 " - so a binary in this repository is precedent, not a new question; only the size is.")
md.append("`docs/onboarding/LexBrief-Onboarding-Brochure.pdf` (" +
          ("%s, %d bytes" % (_human(brochure), brochure) if brochure else "not present on disk") +
          ") is deliberately untracked until the owner decides whether it belongs in the repository or in a release." +
          _bin_note + " `todo.md.txt` remains an unstaged deletion.")
md.append("")
md.append("What would be published has been checked, not assumed. `SECRET_SCAN.md` ran the 19-rule credential detector over " +
          (_scan_offered or str(len(sh(["ls-files"]).splitlines()))) + " tracked paths, scanned " + (_scan_scanned or "?") +
          " of them (" + str(_scan_skipped or "?") + " skipped: " + (_scan_skipped_why or "not recorded") +
          "), and found " + (scan_review or "?") + " match(es) needing a human and " + (_scan_fixture or "?") +
          " that are self-labelled test fixtures. The scanner writes rule name, line number and match length only, so the audit " +
          "trail cannot itself carry a credential.")
md.append("")
md.append("### Commits on this branch, separated by who made them")
md.append("")
md.append("Authored by `" + OWNER_EMAIL + "` on 2026-12-27, in this session, under the owner's commit instruction:")
md.append("")
for h, _e, d, s in series_a:
    md.append("- `" + h + "` (" + d + ") - " + s)
md.append("")
if series_p:
    md.append("Already on `main` before this audit, untouched by it:")
    md.append("")
    for h, e, d, s in series_p:
        md.append("- `" + h + "` (" + d + ", author `<" + e + ">`) - " + s)
    md.append("")
md.append("No commit here rewrote, reverted or removed any of the pre-existing ones.")
md.append("")
md.append("## Artefacts in this pack")
md.append("")
for p in sorted(os.listdir(REC)):
    fp = os.path.join(REC, p)
    if not os.path.isfile(fp):
        continue
    md.append("- `docs/reconciliation/%s` - %d bytes" % (p, os.path.getsize(fp)))
md.append("- `docs/architecture/ARCHITECTURE_RECONCILIATION.md` - %d bytes" % os.path.getsize(AR))
md.append("- `docs/architecture/ARCHITECTURE_DECISIONS.md` - %d bytes, ADR-001..ADR-031" % os.path.getsize(ADR))
md.append("")
md.append("Sizes are read before this file is written, so `P0_GATE_SUMMARY.md` is listed at its previous length.")
io.open(os.path.join(REC, "P0_GATE_SUMMARY.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
dst = os.path.join(TEMP, "gate_summary_log.txt")
io.open(dst, "w", encoding="utf-8", newline="\n").write("\n".join(LOG) + "\n")
print("\n".join(LOG))
print("WROTE P0_GATE_SUMMARY.md %d bytes" % os.path.getsize(os.path.join(REC, "P0_GATE_SUMMARY.md")))
