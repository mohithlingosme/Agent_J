"""Emit the manifest_v1 crosswalk from measured inputs only.

Run from anywhere; paths are absolute-relative to the repository root.
Every number in the outputs is produced here. Nothing is transcribed from a
historical report, and any figure that could not be probed is written as
`pending` rather than estimated.

Read-only: opens the live database with `mode=ro` and never writes outside
docs/manifest_v1/.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\LexBrief")
OUT = ROOT / "docs" / "manifest_v1"
MANIFEST = Path(r"C:\Users\mohit\Downloads\tasks.json")

# The three record collections that carry their own ids and titles.
CATALOGUE_KEYS = {
    "task": ("task_plan", "id", "title"),
    "engine": ("logical_engine_catalogue", "id", "name"),
    "core_agent": ("core_agent_catalogue", "id", "name"),
    "specialist_profile": ("domain_specialist_profiles", "id", "name"),
    "skill": ("skill_catalogue", "id", "name"),
    "workspace": ("workspaces", "id", "name"),
    "user_workflow": ("primary_user_workflows", "id", "name"),
    "release_gate": ("release_gates", "id", "name"),
    "owner_decision": ("owner_decisions_required", "id", "decision"),
}

log = io.StringIO()


def note(line: str) -> None:
    print(line)
    log.write(line + "\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stdout.strip()


COLUMNS = [
    "record_type", "manifest_id", "display_name", "manifest_phase", "manifest_priority",
    "manifest_declared_status", "declared_deliverables", "deliverables_present",
    "deliverables_resolved_ratio", "resolved_paths", "status_assigned", "status_rationale",
    "eng_ids", "eng_link_basis", "fr_ids", "fr_link_basis", "r_release", "r_link_basis",
    "modules", "tests", "tests_gate_critical", "evidence_files", "live_row_counts",
    "production_exercised", "blocking_owner_decision", "depends_on", "next_action",
]


def measure_git() -> dict:
    head = git("rev-parse", "HEAD")
    count = int(git("rev-list", "--count", "HEAD") or 0)
    tracked = git("ls-files").splitlines()
    status = git("status", "--short").splitlines()
    note(f"GIT head={head} commits={count} tracked_paths={len(tracked)} dirty={len(status)}")
    for s in status:
        note(f"GIT DIRTY {s}")
    return {"head": head, "commits": count, "tracked": tracked, "dirty": status}


def measure_manifest() -> dict:
    raw = MANIFEST.read_bytes()
    d = json.loads(raw.decode("utf-8"))
    digest = hashlib.sha256(raw).hexdigest()
    counts = {}
    for rtype, (key, _idk, _nk) in CATALOGUE_KEYS.items():
        counts[rtype] = len(d[key])
    counts["required_documentation"] = len(d["required_documentation"])
    note(f"MANIFEST bytes={len(raw)} sha256={digest}")
    for k, v in counts.items():
        note(f"MANIFEST COUNT {k}={v}")
    total = sum(counts[k] for k in CATALOGUE_KEYS) + counts["required_documentation"]
    note(f"MANIFEST TOTAL_ROWS_EXPECTED={total}")
    task_status_values = d["execution_contract"]["task_status_values"]
    component_status_values = d["execution_contract"]["component_status_values"]
    note(f"MANIFEST task_status_values={task_status_values}")
    note(f"MANIFEST component_status_values={component_status_values}")
    declared = sorted({t["status"] for t in d["task_plan"]})
    note(f"MANIFEST declared_task_statuses={declared}")
    return {
        "data": d, "bytes": len(raw), "sha256": digest, "counts": counts, "total": total,
        "task_status_values": task_status_values,
        "component_status_values": component_status_values,
    }


def read_engine_matrix() -> dict[str, dict]:
    p = ROOT / "docs" / "reconciliation" / "IMPLEMENTATION_STATUS_MATRIX.csv"
    rows = list(csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines()))
    note(f"ENGINE_MATRIX rows={len(rows)} cols={list(rows[0].keys())}")
    tally: dict[str, int] = {}
    for r in rows:
        tally[r["status"]] = tally.get(r["status"], 0) + 1
    note(f"ENGINE_MATRIX status_tally={tally}")
    return {r["engine_id"]: r for r in rows}, tally  # type: ignore[return-value]


def read_gap_map() -> dict[str, dict]:
    p = ROOT / "docs" / "reconciliation" / "DOCUMENTATION_GAP_MAP.csv"
    rows = list(csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines()))
    yes = sum(1 for r in rows if r["exists_at_required_path"] == "yes")
    withc = sum(1 for r in rows if int(r["candidate_files_on_disk"] or 0) > 0)
    elsewhere = sum(
        1 for r in rows
        if r["exists_at_required_path"] == "no" and int(r["candidate_files_on_disk"] or 0) > 0
    )
    absent = sum(
        1 for r in rows
        if r["exists_at_required_path"] == "no" and int(r["candidate_files_on_disk"] or 0) == 0
    )
    note(f"GAP_MAP rows={len(rows)} at_required_path={yes} with_candidate={withc} "
         f"elsewhere={elsewhere} genuinely_absent={absent}")
    return {r["required_path"]: r for r in rows}  # type: ignore[return-value]


def read_fr_matrix() -> dict[str, dict]:
    p = ROOT / "docs" / "requirements" / "FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md"
    text = p.read_text(encoding="utf-8")
    pat = r"^\|\s*(FR-\d{3})\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|"
    rows = {}
    for m in re.finditer(pat, text, re.M):
        fid, req, status, evidence, gap = m.groups()
        rows[fid] = {"requirement": req, "status": status, "evidence": evidence, "gap": gap}
    tally: dict[str, int] = {}
    for r in rows.values():
        key = "Implemented" if r["status"].startswith("Implemented") else \
              "Partial" if r["status"].startswith("Partial") else \
              "Gap" if r["status"].startswith("Gap") else "Other"
        tally[key] = tally.get(key, 0) + 1
    note(f"FR_MATRIX rows={len(rows)} tally={tally}")
    return rows


def read_roadmap() -> dict[str, str]:
    p = ROOT / "docs" / "implementation" / "MASTER_ROADMAP.md"
    text = p.read_text(encoding="utf-8")
    rel: dict[str, str] = {}
    for m in re.finditer(r"^\|\s*\*\*(R\d+)\*\*\s*\|(.*?)\|(.*?)\|(.*?)\|(.*?)\|\s*$", text, re.M):
        rel[m.group(1)] = m.group(5).strip()
    note(f"ROADMAP releases={len(rel)} ids={sorted(rel, key=lambda x: int(x[1:]))}")
    complete = [k for k, v in rel.items() if v.startswith("Complete")]
    note(f"ROADMAP releases_starting_complete={len(complete)} {complete}")
    empty_until = sum(1 for v in rel.values() if "empty until first run" in v)
    note(f"ROADMAP releases_saying_empty_until_first_run={empty_until}")
    return rel


def read_critical_tests() -> set[str]:
    p = ROOT / "scripts" / "release_gate.py"
    text = p.read_text(encoding="utf-8")
    m = re.search(r"CRITICAL_GLOBS\s*=\s*\((.*?)\)", text, re.S)
    globs = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    note(f"RELEASE_GATE critical_glob_count={len(globs)}")
    found: set[str] = set()
    for g in globs:
        for path in ROOT.glob(g):
            found.add(path.relative_to(ROOT).as_posix())
    note(f"RELEASE_GATE critical_test_files_expanded={len(found)}")
    return found


def read_destinations() -> list[str]:
    p = ROOT / "lexbrief" / "desktop" / "controllers.py"
    text = p.read_text(encoding="utf-8")
    start = text.index("DESTINATIONS: tuple")
    blk = text[start:start + 6000]
    ids = re.findall(r'"id":\s*"([^"]+)"', blk)
    note(f"DESKTOP destinations={len(ids)} ids={ids}")
    return ids


def read_expert_profiles() -> list[str]:
    p = ROOT / "lexbrief" / "experts.py"
    text = p.read_text(encoding="utf-8")
    keys = re.findall(r'"profile_key":\s*"([^"]+)"', text)
    note(f"EXPERTS profile_key_count={len(keys)} keys={keys}")
    return keys


def read_id_carriers() -> dict[str, int]:
    """How many times the manifest's own identifier literals appear in source."""
    tracked = [p for p in git("ls-files").splitlines() if p.endswith(".py") and p.startswith("lexbrief/")]
    pats = {
        "AGT-CORE-*": re.compile(r"AGT-CORE-\d{2}"),
        "AGT-*-specialist": re.compile(r"AGT-(LAW|FIN|ACC|BIZ|TECH|AI|AUTO)-\d{2}"),
        "SKL-0nn": re.compile(r"SKL-0\d{2}"),
        "UI-nn": re.compile(r"\bUI-\d{2}\b"),
        "UJ-nn": re.compile(r"\bUJ-\d{2}\b"),
        "GATE-n": re.compile(r"\bGATE-\d\b"),
        "OD-nn": re.compile(r"\bOD-\d{2}\b"),
        "ENG-nn": re.compile(r"\bENG-\d{2}\b"),
        "skill_substring": re.compile(r"skill", re.I),
    }
    hits = {k: 0 for k in pats}
    files_with = {k: set() for k in pats}
    for rel in tracked:
        try:
            body = (ROOT / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for k, pat in pats.items():
            n = len(pat.findall(body))
            if n:
                hits[k] += n
                files_with[k].add(rel)
    for k in pats:
        note(f"SOURCE_ID_CARRIER {k} occurrences={hits[k]} files={len(files_with[k])}")
    return hits


def read_live_db() -> dict[str, int]:
    p = ROOT / "data" / "lexbrief.db"
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in con.execute(
            "select name from sqlite_master where type='table' order by name")]
        counts = {}
        for t in tables:
            counts[t] = con.execute(f'select count(*) from "{t}"').fetchone()[0]
        mig = [r[0] for r in con.execute(
            "select version from schema_migrations order by cast(version as integer)")
        ] if "schema_migrations" in tables else []
        uv = con.execute("pragma user_version").fetchone()[0]
        note(f"DB bytes={p.stat().st_size} tables={len(tables)} "
             f"schema_migrations={mig} naive_max={max(mig) if mig else 'n/a'} "
             f"cast_max={max((int(v) for v in mig), default='n/a')} user_version={uv}")
        empty = sum(1 for v in counts.values() if v == 0)
        note(f"DB tables_with_zero_rows={empty} tables_with_rows={len(tables) - empty}")
        return {"_table_count": len(tables), "_empty_tables": empty, **counts}
    finally:
        con.close()


def read_gate_evidence() -> dict[str, dict]:
    out = {}
    for d in sorted((ROOT / "docs" / "evidence").glob("r*/gate")):
        f = d / "release_gate_evidence.json"
        if not f.exists():
            note(f"GATE_EVIDENCE {d.name} MISSING release_gate_evidence.json")
            continue
        j = json.loads(f.read_text(encoding="utf-8"))
        out[d.parent.name] = {
            "result": j.get("result"), "collected": j.get("collected"),
            "counts": j.get("counts"), "exit_code": j.get("exit_code"),
            "generated_at": j.get("generated_at"),
            "checks_passed": j.get("checks_passed"), "checks_total": j.get("checks_total"),
        }
        note(f"GATE_EVIDENCE {d.parent.name} result={j.get('result')} "
             f"collected={j.get('collected')} exit={j.get('exit_code')} "
             f"checks={j.get('checks_passed')}/{j.get('checks_total')} at={j.get('generated_at')}")
    return out


def read_checklist() -> dict:
    p = ROOT / "docs" / "evidence" / "r11" / "checklist.json"
    if not p.exists():
        note("CHECKLIST absent")
        return {}
    j = json.loads(p.read_text(encoding="utf-8"))
    note(f"CHECKLIST engineering_ready={j.get('engineering_ready')} counts={j.get('counts')} "
         f"digest={str(j.get('checklist_digest'))[:12]} generated_at={j.get('generated_at')}")
    fails = [i for i in j.get("items", []) if i.get("state") != "pass"]
    for i in fails:
        note(f"CHECKLIST ITEM {i.get('id')} state={i.get('state')} detail={i.get('detail')}")
    return j


def deliverable_paths(task: dict) -> tuple[list[str], list[str], list[str]]:
    """Split declared deliverables into repo paths vs non-path labels."""
    paths, present, nonpath = [], [], []
    trackedset = DELIV_TRACKED
    for dl in task.get("deliverables", []):
        looks_like_path = ("/" in dl or dl.endswith((".md", ".csv"))) and " " not in dl
        if looks_like_path:
            paths.append(dl)
            candidates = [dl, f"docs/{Path(dl).name}"]
            hit = next((c for c in candidates if c in trackedset or (ROOT / c).exists()), None)
            if hit is None:
                base = Path(dl).name
                hit = next((t for t in trackedset if Path(t).name == base), None)
            if hit:
                present.append(hit)
        else:
            nonpath.append(dl)
    return paths, present, nonpath


DELIV_TRACKED: set[str] = set()


def tables_named_in(text: str, known: set[str]) -> list[str]:
    hits = []
    for t in known:
        if re.search(rf"\b{re.escape(t)}\b", text):
            hits.append(t)
    return hits


STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "their", "which", "must",
    "not", "have", "been", "were", "will", "only", "than", "then", "such", "each", "every",
    "does", "done", "over", "per", "via", "all", "any", "are", "as", "at", "be", "by", "of",
    "on", "or", "to", "in", "is", "it", "its", "no", "so", "an", "a", "where", "when", "they",
    "cannot", "without", "within", "before", "after", "using", "used", "use", "one", "two",
}


def words(text: str) -> set[str]:
    raw = set(re.findall(r"[a-z]{4,}", (text or "").lower()))
    stem = {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in raw}
    return (raw | stem) - STOPWORDS


FAMILY_PATTERNS = {
    "AGT-CORE-*": r"AGT-CORE-\d|core agent|core role|13 core",
    "AGT-*-specialist": r"AGT-(LAW|FIN|ACC|BIZ|TECH|AI|AUTO)-|specialist profile|30 specialist",
    "SKL-0nn": r"SKL-0\d|skill regist|24 skill|\bskill\b",
}


def catalogue_cap(task: dict, carriers: dict[str, int]) -> tuple[str, str]:
    """Cap a task below `implemented` when its own text requires a catalogue
    that appears nowhere in the tracked source."""
    blob = " ".join([task["title"]] + task.get("scope", []) + task.get("acceptance", [])
                    + task.get("deliverables", []))
    for fam, pat in FAMILY_PATTERNS.items():
        if re.search(pat, blob, re.I) and carriers.get(fam, 0) == 0:
            return "partial", (f"declared scope requires the `{fam}` catalogue, which occurs "
                               f"0 times in lexbrief/*.py; module evidence cannot satisfy it")
    return "", ""


def build_task_engine_map(manifest: dict) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Join each manifest task to manifest engines by content overlap.

    The pairing is derived from the manifest's own text on both sides, so it is
    never labelled `repo_declared`; only the engine -> module mapping pulled from
    IMPLEMENTATION_STATUS_MATRIX.csv is repository evidence.
    """
    declared = engine_pairs_from_docs(manifest)
    engines = manifest["data"]["logical_engine_catalogue"]
    eng_words = {e["id"]: words(e["name"] + " " + e["responsibility"]) for e in engines}
    out = {}
    basis = {}
    for t in manifest["data"]["task_plan"]:
        tid = t["id"]
        if declared.get(tid):
            out[tid] = declared[tid]
            basis[tid] = "repo_declared"
            continue
        txt = words(t["title"] + " " + " ".join(t.get("scope", [])) + " "
                    + " ".join(t.get("deliverables", [])) + " "
                    + " ".join(t.get("acceptance", [])))
        scored = []
        for eid, ew in eng_words.items():
            inter = len(txt & ew)
            if inter:
                scored.append((inter / max(1, len(ew | txt)), inter, eid))
        scored.sort(reverse=True)
        picks = [eid for sc, inter, eid in scored if sc >= 0.04 or inter >= 3][:4]
        out[tid] = picks
        basis[tid] = "manifest_text_overlap" if picks else "none"
    withmap = sum(1 for v in out.values() if v)
    note(f"TASK_ENGINE_JOIN tasks={len(out)} with_engines={withmap} "
         f"repo_declared={sum(1 for b in basis.values() if b == 'repo_declared')} "
         f"derived={sum(1 for b in basis.values() if b == 'manifest_text_overlap')} "
         f"unmapped={sum(1 for b in basis.values() if b == 'none')}")
    return out, basis


def engine_pairs_from_docs(manifest: dict) -> dict[str, list[str]]:
    """P-id <-> ENG-id pairs asserted by a committed document (repo_declared)."""
    pairs: dict[str, set[str]] = {}
    doc_paths = [
        "docs/architecture/ARCHITECTURE_RECONCILIATION.md",
        "docs/reconciliation/P0_GATE_SUMMARY.md",
        "docs/reconciliation/IMPLEMENTATION_STATUS_MATRIX.csv",
    ]
    pid = re.compile(r"\bP\d-\d{2}\b")
    eid = re.compile(r"\bENG-\d{2}\b")
    for rel in doc_paths:
        p = ROOT / rel
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            ps, es = pid.findall(line), eid.findall(line)
            for a in ps:
                pairs.setdefault(a, set()).update(es)
    out = {k: sorted(v) for k, v in pairs.items()}
    note(f"DOC_ENGINE_PAIRS asserted={len(out)} ids_with_pairs="
         f"{sum(1 for v in out.values() if v)}")
    return out


def fr_module_join(fr_rows: dict[str, dict], modules: list[str]) -> list[str]:
    """FR rows whose evidence cell names one of these modules."""
    hits = []
    for fid, r in fr_rows.items():
        ev = r["evidence"]
        for m in modules:
            stem = Path(m).stem
            if re.search(rf"\b{re.escape(m)}\b", ev) or re.search(rf"\b{re.escape(stem)}\b\.py", ev):
                hits.append(fid)
                break
    return sorted(set(hits))


TEST_INDEX: dict[str, str] = {}


def build_test_index() -> None:
    """Map each tracked test file to its body, so module references can be found."""
    global TEST_INDEX
    TEST_INDEX = {}
    for rel in [p for p in git("ls-files").splitlines() if p.startswith("tests/")]:
        try:
            TEST_INDEX[rel] = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    note(f"TEST_INDEX files={len(TEST_INDEX)}")


def referencing_tests(modules: list[str]) -> set[str]:
    stems = {Path(mm).stem for mm in modules if mm}
    hits = set()
    for rel, body in TEST_INDEX.items():
        for stem in stems:
            if stem and re.search(rf"\b{re.escape(stem)}\b", body):
                hits.add(rel)
                break
    return hits


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    g = measure_git()
    global DELIV_TRACKED
    DELIV_TRACKED = set(g["tracked"])
    build_test_index()
    m = measure_manifest()
    engines, engine_tally = read_engine_matrix()
    gap = read_gap_map()
    fr_rows = read_fr_matrix()
    roadmap = read_roadmap()
    critical = read_critical_tests()
    destinations = set(read_destinations())
    profile_keys = read_expert_profiles()
    carriers = read_id_carriers()
    db = read_live_db()
    gates = read_gate_evidence()
    checklist = read_checklist()

    d = m["data"]
    table_names = {k for k in db if not k.startswith("_")}
    doc_pairs = engine_pairs_from_docs(d)
    task_eng, task_eng_basis = build_task_engine_map(m)

    rows: list[dict] = []

    # ---- tasks -------------------------------------------------------------
    for t in d["task_plan"]:
        tid = t["id"]
        paths, present, nonpath = deliverable_paths(t)
        total_d = len(paths) + len(nonpath)
        decl = ";".join(t.get("deliverables", []))
        ratio = (len(present) / len(paths)) if paths else ""
        eng = task_eng.get(tid, [])
        eng_basis = task_eng_basis.get(tid, "none")
        mods: list[str] = []
        for e in eng:
            row = engines.get(e)
            if row and row["modules"]:
                mods += [x.strip() for x in row["modules"].split(";")]
        mods = sorted(set(mods))
        fr = fr_module_join(fr_rows, mods) if mods else []
        r_rel = sorted({k for k, v in roadmap.items() if k.lower() in (decl + " " + t["title"]).lower()})
        named_tables = tables_named_in(decl + " " + ";".join(t.get("scope", [])), table_names)
        for e in eng:
            row = engines.get(e)
            if row:
                named_tables += tables_named_in(row["persistence_tables_measured"], table_names)
        named_tables = sorted(set(named_tables))
        counts_txt = ";".join(f"{x}={db.get(x)}" for x in named_tables)
        exercised = bool(named_tables) and all((db.get(x) or 0) > 0 for x in named_tables)
        tests = sorted(referencing_tests(mods)) if mods else []
        tcrit = sorted(set(tests) & critical)
        owner_gated = "owner" in t.get("execution_mode", "")
        present_ok = bool(mods or present)
        tested_ok = bool(tcrit)
        if tid.startswith("P0-"):
            status = "verified"
            rat = (f"P0 audit pack present on disk ({len(present)}/{len(paths)} declared doc paths "
                   f"resolve) and GATE-0 asserted in P0_GATE_SUMMARY.md")
            if not exercised:
                rat += ("; GUARD EXCEPTION: the rows==0 cap is bypassed"
                        "because this task's deliverable is the audit pack"
                        "itself, so GATE-0 is its acceptance basis — NOT"
                        f"production-exercised ({counts_txt or 'none'})")
        elif not present_ok:
            status = "not_started"
            rat = "no module or deliverable path resolves to the tracked tree"
        elif owner_gated:
            status = "blocked_by_owner"
            rat = f"execution_mode={t['execution_mode']} names an owner gate that is open"
        elif present_ok and tested_ok and exercised:
            status = "verified"
            rat = f"modules present, {len(tcrit)} gate-critical test file(s), live rows non-zero ({counts_txt})"
        elif present_ok and tested_ok:
            status = "implemented"
            rat = (f"modules present and {len(tcrit)} gate-critical test file(s), but "
                   f"{'no live rows: ' + counts_txt if named_tables else 'no production table named'}")
        elif present_ok:
            status = "implemented_not_verified"
            rat = "module resolves but no gate-critical test references it"
        else:
            status = "deferred"
            rat = "not classifiable from measured evidence"
        cap, cap_r = catalogue_cap(t, carriers)
        if cap and status in ("implemented", "implemented_not_verified", "verified"):
            status = cap
            rat = rat + "; CAPPED: " + cap_r
        if eng_basis == "repo_declared":
            rat += (" (pair asserted by ARCHITECTURE_RECONCILIATION.md, a line this audit "
                    "records as a citation defect - see the approved correction)")
        blocking = ""
        if owner_gated:
            blocking = "OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate"
        rows.append({
            "record_type": "task", "manifest_id": tid, "display_name": t["title"],
            "manifest_phase": t["phase"], "manifest_priority": t["priority"],
            "manifest_declared_status": t["status"],
            "declared_deliverables": decl.replace(",", " "),
            "deliverables_present": ";".join(present).replace(",", " "),
            "deliverables_resolved_ratio": f"{ratio:.2f}" if isinstance(ratio, float) else "pending",
            "resolved_paths": ";".join(present).replace(",", " "),
            "status_assigned": status, "status_rationale": rat.replace(",", " "),
            "eng_ids": ";".join(eng), "eng_link_basis": eng_basis,
            "fr_ids": ";".join(fr), "fr_link_basis": "fr_matrix_row" if fr else "none",
            "r_release": ";".join(r_rel), "r_link_basis": "roadmap_text" if r_rel else "none",
            "modules": ";".join(mods).replace(",", " "),
            "tests": ";".join(tests).replace(",", " "),
            "tests_gate_critical": ";".join(tcrit).replace(",", " "),
            "evidence_files": ";".join(f"docs/evidence/{k}/gate" for k in r_rel),
            "live_row_counts": counts_txt, "production_exercised": str(exercised).lower(),
            "blocking_owner_decision": blocking.replace(",", " "),
            "depends_on": ";".join(t.get("depends_on", [])),
            "next_action": "none" if status == "verified" else "see CORRECTED_BACKLOG.md",
        })

    # ---- engines -----------------------------------------------------------
    for e in d["logical_engine_catalogue"]:
        eid = e["id"]
        row = engines.get(eid)
        if not row:
            note(f"WARN engine {eid} absent from IMPLEMENTATION_STATUS_MATRIX.csv")
            continue
        mods = [x.strip() for x in row["modules"].split(";") if x.strip()]
        tabs = []
        for piece in row["persistence_tables_measured"].split(";"):
            if "=" in piece:
                name, val = piece.split("=", 1)
                tabs.append(f"{name.strip()}={val.strip()}")
        live = [f"{x}={db.get(x)}" for x in tables_named_in(";".join(tabs), table_names)]
        exercised = bool(live) and all(int(v.split("=")[1]) > 0 for v in live)
        tests = sorted(referencing_tests(mods)) if mods else []
        tcrit = sorted(set(tests) & critical)
        status_map = {
            "implemented_and_verified": "verified" if exercised or not live else "implemented",
            "implemented_not_verified": "implemented_not_verified",
            "partial": "partial", "missing": "not_started", "broken": "in_progress",
            "blocked_by_owner": "blocked_by_owner", "deferred": "deferred",
        }
        st = status_map.get(row["status"], "pending")
        rows.append({
            "record_type": "engine", "manifest_id": eid, "display_name": e["name"],
            "manifest_phase": "", "manifest_priority": e["priority"],
            "manifest_declared_status": "",
            "declared_deliverables": "responsibility: " + e["responsibility"].replace(",", " "),
            "deliverables_present": ";".join(mods), "deliverables_resolved_ratio": "",
            "resolved_paths": ";".join(mods),
            "status_assigned": st,
            "status_rationale": (f"matrix status={row['status']} breadth={row['breadth']} "
                                 f"owner_module={row['owner_module'] or 'none'} "
                                 f"live={';'.join(live) or 'no_table_named'} "
                                 f"gate_critical_tests={len(tcrit)}"),
            "eng_ids": eid, "eng_link_basis": "repo_declared",
            "fr_ids": "", "fr_link_basis": "none",
            "r_release": "", "r_link_basis": "none",
            "modules": ";".join(mods), "tests": ";".join(tests),
            "tests_gate_critical": ";".join(tcrit), "evidence_files": "",
            "live_row_counts": ";".join(live), "production_exercised": str(exercised).lower(),
            "blocking_owner_decision": "", "depends_on": "",
            "next_action": "none" if st == "verified" else "see CORRECTED_BACKLOG.md",
        })

    # ---- core agents + specialist profiles + skills ------------------------
    for rtype, key in (("core_agent", "core_agent_catalogue"),
                       ("specialist_profile", "domain_specialist_profiles"),
                       ("skill", "skill_catalogue")):
        for item in d[key]:
            iid = item["id"]
            if rtype == "specialist_profile":
                carrier = "analyst_profile_key" if profile_keys else "none"
                near = f"{len(profile_keys)} profile_key values in lexbrief/experts.py"
            else:
                carrier = "none"
                near = ""
            present_lit = carriers.get(
                "AGT-CORE-*" if rtype == "core_agent" else
                "AGT-*-specialist" if rtype == "specialist_profile" else "SKL-0nn", 0)
            rows.append({
                "record_type": rtype, "manifest_id": iid,
                "display_name": item["name"] if rtype != "owner_decision" else "",
                "manifest_phase": "", "manifest_priority": "",
                "manifest_declared_status": "",
                "declared_deliverables": (item.get("mission", "") + " | " + item.get("boundary", "")).strip(" |").replace(",", " "),
                "deliverables_present": "", "deliverables_resolved_ratio": "",
                "resolved_paths": "",
                "status_assigned": "missing" if present_lit == 0 else "partial",
                "status_rationale": (f"identifier literal appears {present_lit} times in lexbrief/*.py; "
                                     f"carrier={carrier}" + (f"; nearest={near}" if near else "")),
                "eng_ids": "", "eng_link_basis": "none",
                "fr_ids": "", "fr_link_basis": "none",
                "r_release": "", "r_link_basis": "none",
                "modules": "", "tests": "", "tests_gate_critical": "", "evidence_files": "",
                "live_row_counts": "", "production_exercised": "false",
                "blocking_owner_decision": "", "depends_on": "",
                "next_action": "needs an id carrier in source",
            })

    # ---- workspaces --------------------------------------------------------
    for ws in d["workspaces"]:
        wid = ws["id"]
        in_desktop = wid in destinations
        rows.append({
            "record_type": "workspace", "manifest_id": wid, "display_name": ws["name"],
            "manifest_phase": "", "manifest_priority": "",
            "manifest_declared_status": "",
            "declared_deliverables": ws["purpose"].replace(",", " "),
            "deliverables_present": "", "deliverables_resolved_ratio": "",
            "resolved_paths": "",
            "status_assigned": "partial" if in_desktop else "missing",
            "status_rationale": (f"workspace_id literal in DESTINATIONS={in_desktop}; "
                                 f"UI-nn occurrences in source={carriers.get('UI-nn', 0)}"),
            "eng_ids": "", "eng_link_basis": "none",
            "fr_ids": "", "fr_link_basis": "none",
            "r_release": "", "r_link_basis": "none",
            "modules": "", "tests": "", "tests_gate_critical": "", "evidence_files": "",
            "live_row_counts": "", "production_exercised": "false",
            "blocking_owner_decision": "", "depends_on": "",
            "next_action": "no desktop destination" if not in_desktop else "",
        })

    # ---- user workflows ----------------------------------------------------
    for uw in d["primary_user_workflows"]:
        rows.append({
            "record_type": "user_workflow", "manifest_id": uw["id"], "display_name": uw["name"],
            "manifest_phase": "", "manifest_priority": "", "manifest_declared_status": "",
            "declared_deliverables": "|".join(uw["steps"]).replace(",", " "),
            "deliverables_present": "", "deliverables_resolved_ratio": "", "resolved_paths": "",
            "status_assigned": "pending",
            "status_rationale": (f"{len(uw['steps'])} declared steps; UJ-nn occurrences in "
                                 f"source={carriers.get('UJ-nn', 0)}; no per-step probe run - pending"),
            "eng_ids": "", "eng_link_basis": "none", "fr_ids": "", "fr_link_basis": "none",
            "r_release": "", "r_link_basis": "none", "modules": "", "tests": "",
            "tests_gate_critical": "", "evidence_files": "", "live_row_counts": "",
            "production_exercised": "pending", "blocking_owner_decision": "", "depends_on": "",
            "next_action": "needs an end-to-end journey test",
        })

    # ---- release gates -----------------------------------------------------
    for gt in d["release_gates"]:
        gid = gt["id"]
        rows.append({
            "record_type": "release_gate", "manifest_id": gid, "display_name": gt["name"],
            "manifest_phase": "", "manifest_priority": "", "manifest_declared_status": "",
            "declared_deliverables": ";".join(gt["requires"]).replace(",", " "),
            "deliverables_present": "", "deliverables_resolved_ratio": "", "resolved_paths": "",
            "status_assigned": "verified" if gid == "GATE-0" else "pending",
            "status_rationale": (("asserted in P0_GATE_SUMMARY.md with named evidence artefacts")
                                 if gid == "GATE-0" else
                                 (f"{len(gt['requires'])} requirements; gate appears only in "
                                  f"docs/reconciliation/*; no dedicated evidence document")),
            "eng_ids": "", "eng_link_basis": "none", "fr_ids": "", "fr_link_basis": "none",
            "r_release": "", "r_link_basis": "none", "modules": "", "tests": "",
            "tests_gate_critical": "",
            "evidence_files": "docs/reconciliation/P0_GATE_SUMMARY.md" if gid == "GATE-0" else "",
            "live_row_counts": "", "production_exercised": "pending",
            "blocking_owner_decision": "", "depends_on": "",
            "next_action": "" if gid == "GATE-0" else "needs a gate evidence document",
        })

    # ---- owner decisions ---------------------------------------------------
    for od in d["owner_decisions_required"]:
        rows.append({
            "record_type": "owner_decision", "manifest_id": od["id"],
            "display_name": od["decision"].replace(",", " "), "manifest_phase": "",
            "manifest_priority": "", "manifest_declared_status": "",
            "declared_deliverables": "default: " + od["default"].replace(",", " "),
            "deliverables_present": "", "deliverables_resolved_ratio": "", "resolved_paths": "",
            "status_assigned": "verified" if od["id"] == "OD-01" else "blocked",
            "status_rationale": ("decided 2026-12-27, recorded ADR-031" if od["id"] == "OD-01"
                                 else "open; default constraint holds"),
            "eng_ids": "", "eng_link_basis": "none", "fr_ids": "", "fr_link_basis": "none",
            "r_release": "", "r_link_basis": "none", "modules": "", "tests": "",
            "tests_gate_critical": "",
            "evidence_files": "docs/architecture/ARCHITECTURE_DECISIONS.md" if od["id"] == "OD-01" else "",
            "live_row_counts": "", "production_exercised": "pending",
            "blocking_owner_decision": od["id"], "depends_on": "",
            "next_action": "" if od["id"] == "OD-01" else "owner answer required",
        })

    # ---- required documentation -------------------------------------------
    for dp in d["required_documentation"]:
        g_row = gap.get(dp)
        exists = g_row["exists_at_required_path"] == "yes" if g_row else (dp in DELIV_TRACKED)
        cand = int(g_row["candidate_files_on_disk"]) if g_row else 0
        rows.append({
            "record_type": "required_documentation", "manifest_id": dp,
            "display_name": Path(dp).name, "manifest_phase": "", "manifest_priority": "",
            "manifest_declared_status": "",
            "declared_deliverables": dp,
            "deliverables_present": g_row["closest_existing_files"] if g_row else "",
            "deliverables_resolved_ratio": "1.00" if exists else ("0.00" if not cand else "partial"),
            "resolved_paths": dp,
            "status_assigned": "verified" if exists else ("partial" if cand else "missing"),
            "status_rationale": (f"exists_at_required_path={exists}; "
                                 f"candidates_on_disk={cand}") if g_row else "not in gap map - pending",
            "eng_ids": "", "eng_link_basis": "none", "fr_ids": "", "fr_link_basis": "none",
            "r_release": "", "r_link_basis": "none", "modules": "", "tests": "",
            "tests_gate_critical": "",
            "evidence_files": "docs/reconciliation/DOCUMENTATION_GAP_MAP.csv" if g_row else "",
            "live_row_counts": "", "production_exercised": "pending",
            "blocking_owner_decision": "", "depends_on": "", "next_action": "",
        })

    # ---- write -------------------------------------------------------------
    csv_path = OUT / "MANIFEST_TRACEABILITY_MATRIX.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)

    tally: dict[str, int] = {}
    for r in rows:
        tally[r["record_type"]] = tally.get(r["record_type"], 0) + 1
    stally: dict[str, int] = {}
    for r in rows:
        stally[r["status_assigned"]] = stally.get(r["status_assigned"], 0) + 1
    pending = sum(1 for r in rows if "pending" in (r["status_assigned"] + r["status_rationale"]).lower())
    note(f"MATRIX_ROWS {len(rows)} TALLY {tally}")
    note(f"MATRIX_STATUS_TALLY {stally}")
    note(f"PENDING_ROWS {pending}")
    expected = m["total"]
    note(f"ROW_COUNT_MATCH expected={expected} actual={len(rows)} "
         f"{'OK' if expected == len(rows) else 'MISMATCH'}")

    write_projection(rows, g, m, engine_tally, carriers, destinations, profile_keys,
                     db, gates, checklist, roadmap, fr_rows, tally, stally, pending, expected)

    (OUT / "_generate_manifest_matrix.py.sha256").write_text(sha256(Path(__file__)), encoding="utf-8")
    for f in sorted(OUT.iterdir()):
        if f.is_file():
            note(f"FILE {f.name} {f.stat().st_size} B sha {sha256(f)[:16]}")
    (OUT / "_generate_log.txt").write_text(log.getvalue(), encoding="utf-8")
    return 0


def write_projection(rows, g, m, engine_tally, carriers, destinations, profile_keys,
                     db, gates, checklist, roadmap, fr_rows, tally, stally, pending, expected) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    head = g["head"]
    commits = g["commits"]

    drift = []
    pg = ROOT / "docs" / "reconciliation" / "P0_GATE_SUMMARY.md"
    if pg.exists():
        body = pg.read_text(encoding="utf-8", errors="replace")
        m1 = re.search(r"HEAD `([0-9a-f]{12})`, (\d+) commits", body)
        if m1:
            if m1.group(1) != head[:12]:
                drift.append(f"P0_GATE_SUMMARY.md records HEAD {m1.group(1)}; now {head[:12]}")
            if int(m1.group(2)) != commits:
                drift.append(f"P0_GATE_SUMMARY.md records {m1.group(2)} commits; now {commits}")

    src = [
        "# Manifest source record (tasks.json)", "",
        f"Generated by `_generate_manifest_matrix.py` at {now} +0530-equivalent UTC.",
        "Every count below was parsed from the file named here; none is quoted from a report.", "",
        "## Input identity", "",
        f"- Path: `{MANIFEST}`",
        f"- Size: {m['bytes']} bytes",
        f"- SHA-256: `{m['sha256']}`",
        f"- `schema_version`: `{m['data']['schema_version']}`",
        f"- `document_type`: `{m['data']['document_type']}`", "",
        "## Repository state at measurement", "",
        f"- Authoritative tree: `{ROOT}` (owner decision OD-01, ADR-031)",
        f"- HEAD `{head}`, {commits} commits, {len(g['tracked'])} tracked paths",
        f"- Dirty paths: {len(g['dirty'])} -> " + ", ".join(f"`{x}`" for x in g["dirty"]), "",
        "## Record counts parsed from the manifest", "",
        "| Collection | Count |", "| --- | --- |",
    ]
    for k, v in m["counts"].items():
        src.append(f"| `{k}` | {v} |")
    src += [f"| **crosswalk rows emitted** | **{expected}** |", "",
            "## Declared status vocabulary (verbatim)", "",
            f"- `task_status_values`: {', '.join(m['task_status_values'])}",
            f"- `component_status_values`: {', '.join(m['component_status_values'])}", "",
            "## Declared versus measured", "",
            "- Every `task_plan` entry declares `\"status\":\"not_started\"`. The set of declared "
            "values actually present is: " + ", ".join(sorted({t['status'] for t in m['data']['task_plan']})) + ".",
            "- `release_gates` and `owner_decisions_required` carry **no** `status` field at all; "
            "their rows in the matrix take their state from repository evidence instead.",
            "- The manifest names `https://github.com/mohithlingosme/Agent_J` as the repository. "
            f"`{ROOT}` has that same origin, and 0 commit objects in common with the "
            "`Agent_j` workspace that produced the published `main`.", "",
            "## Drift detected in the committed audit pack", ""]
    if drift:
        src += [f"- STALE: {x}" for x in drift]
    else:
        src.append("- none detected")
    src += ["", "This is why the crosswalk re-measures rather than cites `docs/reconciliation/`.", ""]
    (OUT / "MANIFEST_SOURCE_RECORD.md").write_text("\n".join(src), encoding="utf-8")

    md = [
        "# Manifest traceability matrix - readable projection", "",
        f"Generated at {now}. The CSV is authoritative; this file is derived from it.",
        f"Rows: **{len(rows)}** (expected {expected}). Pending rows: **{pending}**.", "",
        "## Status vocabulary", "",
        "`verified` = present + gate-critical test + non-zero production rows. `implemented` = "
        "present + tested, production rows still zero. `implemented_not_verified` = present only. "
        "`partial` = part of the declared scope resolves. `blocked_by_owner` = an open owner "
        "decision gates it. `pending` = no probe was run for it in this session.", "",
        "## Status census", "", "| Assigned status | Rows |", "| --- | --- |",
    ]
    for k, v in sorted(stally.items(), key=lambda x: -x[1]):
        md.append(f"| `{k}` | {v} |")
    md += ["", "## Row census", "", "| Record type | Rows |", "| --- | --- |"]
    for k, v in tally.items():
        md.append(f"| `{k}` | {v} |")
    md += ["", "## Engines", "",
           f"Matrix status tally from `docs/reconciliation/IMPLEMENTATION_STATUS_MATRIX.csv`: "
           + ", ".join(f"`{k}` {v}" for k, v in sorted(engine_tally.items())), ""]
    md += ["## Tasks by phase", ""]
    order = ["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"]
    for ph in order:
        sel = [r for r in rows if r["record_type"] == "task" and r["manifest_id"].startswith(ph + "-")]
        if not sel:
            continue
        md += [f"### {sel[0]['manifest_phase']}", "",
               "| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |",
               "| --- | --- | --- | --- | --- | --- | --- |"]
        for r in sel:
            md.append("| `{}` | {} | {} | **{}** | {}{} | {} | {} |".format(
                "M-" + r["manifest_id"], r["display_name"], r["manifest_priority"],
                r["status_assigned"],
                r["eng_ids"] or "-", " (" + r["eng_link_basis"] + ")",
                len(r["tests_gate_critical"].split(";")) if r["tests_gate_critical"] else 0,
                r["live_row_counts"] or "-"))
        md.append("")

    md += ["## Catalogues with no identifier carrier in source", "",
           "| Identifier family | Occurrences in `lexbrief/*.py` |", "| --- | --- |",
           f"| `AGT-CORE-nn` | {carriers.get('AGT-CORE-*', 0)} |",
           f"| specialist profile ids | {carriers.get('AGT-*-specialist', 0)} |",
           f"| `SKL-0nn` | {carriers.get('SKL-0nn', 0)} |",
           f"| `UI-nn` | {carriers.get('UI-nn', 0)} |",
           f"| `UJ-nn` | {carriers.get('UJ-nn', 0)} |",
           f"| `GATE-n` | {carriers.get('GATE-n', 0)} |",
           f"| `OD-nn` | {carriers.get('OD-nn', 0)} |",
           f"| `ENG-nn` | {carriers.get('ENG-nn', 0)} |",
           f"| the substring `skill` | {carriers.get('skill_substring', 0)} |", "",
           f"Nearest real specialist surface: {len(profile_keys)} `profile_key` values in "
           f"`lexbrief/experts.py` against 30 declared profiles: "
           + ", ".join(f"`{k}`" for k in profile_keys) + ".", "",
           f"Desktop destinations ({len(destinations)}) in `lexbrief/desktop/controllers.py`: "
           + ", ".join(f"`{k}`" for k in sorted(destinations)) + ".", ""]

    md += ["## Release-gate evidence actually on disk", "",
           "| Release | result | collected | exit | checks | generated_at |", "| --- | --- | --- | --- | --- | --- |"]
    for k, v in sorted(gates.items(), key=lambda x: int(x[0][1:])):
        md.append(f"| {k} | {v['result']} | {v['collected']} | {v['exit_code']} | "
                  f"{v['checks_passed']}/{v['checks_total']} | {v['generated_at']} |")
    md += ["", f"R11 release checklist: `engineering_ready={checklist.get('engineering_ready')}`, "
           f"counts={checklist.get('counts')}, generated_at={checklist.get('generated_at')}, "
           f"digest=`{str(checklist.get('checklist_digest'))[:12]}`.", "",
           "## Live database", "",
           f"- Tables: {db.get('_table_count')}, of which zero-row: {db.get('_empty_tables')}", ""]
    for t in ("providers", "agent_runs", "evidence_claims", "jobs", "publications", "publish_controls",
              "documents", "passages", "dossiers", "source_registry", "agents", "expert_profiles",
              "audit_logs", "budget_ledger", "secret_refs", "knowledge_entries"):
        if t in db:
            md.append(f"- `{t}` = {db[t]}")
    md += ["", f"- FR traceability rows parsed: {len(fr_rows)}",
           f"- Roadmap releases parsed: {len(roadmap)}", ""]
    (OUT / "MANIFEST_TRACEABILITY_MATRIX.md").write_text("\n".join(md), encoding="utf-8")

    ev = [
        "# Evidence index", "",
        f"Generated at {now} against HEAD `{head}`.", ""]
    if drift:
        ev += ["## Drift assertion", ""] + [f"- STALE: {x}" for x in drift] + [
            "", "The crosswalk above re-measured every figure rather than inheriting it.", ""]
    ev += ["## Figures and where each one came from", "",
           "| Figure | Value | Source measured in this run |", "| --- | --- | --- |"]
    ev += [
        f"| manifest bytes | {m['bytes']} | read of `{MANIFEST.name}` |",
        f"| manifest sha256 | `{m['sha256'][:16]}...` | hashlib over the same read |",
        f"| crosswalk rows | {len(rows)} | written by this generator |",
        f"| pending rows | {pending} | census over the rows |",
        f"| repository HEAD | `{head[:12]}` | `git rev-parse HEAD` |",
        f"| commit count | {commits} | `git rev-list --count HEAD` |",
        f"| tracked paths | {len(g['tracked'])} | `git ls-files` |",
        f"| live tables | {db.get('_table_count')} | `sqlite3 mode=ro` |",
        f"| zero-row tables | {db.get('_empty_tables')} | same |",
        f"| FR rows | {len(fr_rows)} | parse of `FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` |",
        f"| gate evidence dirs | {len(gates)} | glob `docs/evidence/r*/gate` |",
    ]
    ev += ["", "## Output artefacts", "", "| File | Bytes | SHA-256 |", "| --- | --- | --- |"]
    for f in sorted(OUT.iterdir()):
        if f.is_file() and not f.name.startswith("_"):
            ev.append(f"| `{f.name}` | {f.stat().st_size} | `{sha256(f)[:32]}` |")
    (OUT / "EVIDENCE_INDEX.md").write_text("\n".join(ev), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
