# LexBrief — Source Reconciliation Register

| Field | Value |
| --- | --- |
| Document | `SOURCE_RECONCILIATION_REGISTER.md` |
| Version | v1.0 |
| Date authored | 2026-12-20 |
| Owner | Mohith (LexBrief / Mohith's Brief) |
| Master Goal | QODER MASTER GOAL — LEXBRIEF FINAL BUILD, RESEARCH, SKILLS AND CONTROLLED IMPLEMENTATION (Prompt v2.0, prepared 2026-12-20) |
| Mandate section | §1 (Source reconciliation), §1.1 (inventory), §1.2 (read everything), §1.3 (conflict records), §1.4 (master CSV schema), §7 (live re-measurement) |
| Phase | **P0-A — research and ratification only** |
| Classification | DRAFT FOR OWNER RATIFICATION |
| Production writes | **0** |
| Database writes | **0** |
| Model calls | **0** |
| Network calls | **0** |
| Git state changed | **no** (nothing added, committed, staged, stashed, reset or cleaned) |
| External accounts touched | **none** |

---

## 0. Purpose and status

This register is the P0-A deliverable required by Master Goal §1. It does three things and
nothing else:

1. **Inventories** every source input that governs LexBrief work — the master build package,
   its loose Downloads copies, and the in-repo governance set — with absolute paths, sizes and
   hashes (§3).
2. **Validates structurally** the two task registers rather than summarising them by eye, so
   their counts, IDs, dependencies and status vocabularies are machine-confirmed facts (§4).
3. **Records conflicts** between sources, and between documents and the live system, in the
   five-part form §1.3 requires, together with the numbers that current measurement superseded
   and the claims this project retracted (§6, §7, §8).

**What this document is not.** It is not a plan, not a roadmap, not a status report, and not
approval of anything. It creates no new source of truth for task identity, dependency order or
owner decisions: those remain in `TASK_TRACEABILITY_MATRIX.csv`,
`LexBrief_Master_TODO_and_Research_Task_Register_v1.0.csv` and
`OWNER_DECISIONS_REGISTER.md` respectively. §14 of the Master Goal forbids building duplicate
registries to satisfy a filename list, and this file deliberately holds no task rows of its own.

**Status of the P0 gate.** §2 of the Master Goal is explicit that silence, elapsed time, a
completed report or a recommendation is not approval. Authoring and finishing this register
therefore does **not** open the P0 implementation gate. See §10.

**Evidence discipline.** Every number in this file was measured in this project's own read-only
passes on 2026-12-20, or read verbatim from a cited line of a cited file. Where a historical
baseline figure differs from the current measurement, both are shown and the measured one is
labelled controlling. No figure is projected forward, and no outcome is asserted that was not
observed.

---

## 1. How to read this register

### 1.1 Evidence paths

Two locations hold the raw evidence produced by the read-only passes. They are cited throughout
as short forms:

| Short form | Absolute path | What it is |
| --- | --- | --- |
| `[AUDIT]` | `C:\Users\mohit\.qoder\tmp\lexbrief_audit\` | Scratch evidence directory for this project's measurements. Not part of the repository. 30 entries at time of writing. |
| `[REPO]` | `C:\LexBrief\` | The live LexBrief installation and repository. **Outside this Qoder workspace**, so all access is by absolute path. |
| `[PKG]` | `C:\Users\mohit\Downloads\LexBrief_Master_Final_Build_Package_v1.0\LexBrief_Master_Final_Build_Package_v1.0\` | The extracted master build package. Note the **double-nested** directory — see CR-27. |
| `[DL]` | `C:\Users\mohit\Downloads\` | Loose downloads, including duplicate copies of package documents. |

Named evidence files inside `[AUDIT]` that this register relies on:

| File | Size | Contains |
| --- | --- | --- |
| `[AUDIT]schema_probe.txt` | 4,452 B | Live schema-version record, `schema_migrations` ledger, PRAGMA set, current row counts, non-mutation verdict. |
| `[AUDIT]collect_now.txt` | 313,087 B | Whole-platform `--collect-only` output: test totals, per-file counts, error-line disambiguation. |
| `[AUDIT]pytest_baseline.xml` | 452,407 B | The stored baseline JUnit XML (copied for reading, not regenerated). |
| `[AUDIT]pytest_baseline.log` | 4,143 B | The stored baseline log — see CR-05, its documented size is wrong. |
| `[AUDIT]copy2\lexbrief.db` | 57,896,960 B | The **fresh** read-only copy that was the only database opened for SQL. |
| `[AUDIT]copy\` | — | An earlier copy (15:16) whose row counts are now **stale** — see CR-08. |
| `[AUDIT]tasks.json`, `[AUDIT]register.json` | — | Machine-parsed dumps of the two task registers used for §4. |
| `[AUDIT]parse_register.py`, `rows1–4.py`, `remeasure.py`, `remeasure_ledger.py`, `run_collect.py`, `schema_probe.py`, `gen_matrix.py`, `gen_graph.py`, `fix_decisions.py` | — | The read-only measurement scripts, retained so results are reproducible. |

### 1.2 Conflict-record anatomy

Every record in §6 uses the five parts §1.3 mandates, and nothing else:

- **(a) Both statements and their source locations.** Quoted or precisely cited, never paraphrased
  into a single "truth".
- **(b) Impact** — what changes in practice if each reading is correct.
- **(c) Current controlling interpretation** — what this project is working under right now, and
  why, stated against the §2 authority order.
- **(d) Proposed resolution** — the concrete act that would close it.
- **(e) Owner approval needed** — `YES`/`NO`, and if yes, what exactly is being asked.

Where a record's (a) could not be reproduced verbatim from the package because §1.3's transcript
recovery failed (CR-30), the record is labelled **re-derived from measured findings, not
recovered verbatim**.

### 1.3 Markers

- **MEASURED** — produced by a tool run in this project against the live system on 2026-12-20.
- **DOCUMENTED** — read from a cited line; true of the document, not necessarily of the system.
- **SUPERSEDED** — a DOCUMENTED figure a later MEASURED value replaced; retained for history only.
- **RETRACTED** — a claim this project previously made and has withdrawn. See §8.
- **UNVERIFIED** — stated by a source this project has not yet read; carried into §9 rather than
  asserted here.

## 2. Source authority map (mandate §1 order, applied)

Mandate §1 fixes a seven-level authority order. This section records what actually occupies each
level for LexBrief as measured on 2026-12-20, and how the order was applied when levels disagreed.

| Level | Authority per mandate §1 | What occupies it here | Where it is evidenced |
| --- | --- | --- | --- |
| 1 | Latest explicit owner decisions | `OWNER_DECISIONS_REGISTER.md` D-01…D-56 (616 lines) and the pre-existing `docs/operations/OWNER_ACTIONS.md` gates **#1–#14**. Measured status: **every D-nn is OPEN except D-06** (pre-answered, still needs ratification), **D-15** (PARTIAL) and **D-55** (blocked behind D-02). Level 1 therefore currently supplies *constraints*, not permissions — including its own §1 rule that silence is not approval. | `[REPO]docs\OWNER_DECISIONS_REGISTER.md`, `[REPO]docs\operations\OWNER_ACTIONS.md` |
| 2 | Consolidated Master Final Build Specification + Master TODO/CSV register | The package's controlling set: specification MD 94,616 B (`5acc3fb2656fffe4224d04f322d290d3`), master task CSV 205,535 B (`96945f40538b1d0adaf43963dd10a377`), register MD 114,397 B (`802f4cd4eda91264f8e780f77ea8a5f8`), plus `LexBrief_Qoder_Master_Complete_Development_Goal_v1.0.md` and the package README. | `[PKG]`, §3 inventory |
| 3 | Live repository / DB / deployment — **evidence of what exists, never authority to weaken the target** | `[REPO]` source tree, `lexbrief.db` at 57,896,960 B (sha256 `a04261d6…`), the read-only copies and the test harness. Re-measurement results are in §5. | `[AUDIT]schema_probe.txt`, `[AUDIT]collect_now.txt`, §5 |
| 4 | Original technical specification and addenda | Root-level and `docs/` engineering narrative: `docs\RUNBOOK.md`, `docs\IMPLEMENTATION_PLAN.md`, `DEEP_RESEARCH_AI_MODEL_MIGRATION.md`, `DEEP_RESEARCH_TARGET_PLATFORM_GOALS.md`. **Partly unread** — see §9; only the regions cited in §5/§6 were read. | `[REPO]docs\`, `[REPO]` root |
| 5 | Personal-brand / PR register and backlog — a public layer that must not narrow LexBrief | `[REPO]docs\personal_brand_v1\` governance set (the nine documents that preceded this register) and the package's brand/PR tasks (BRAND, PR, WEB, SOC, REL prefixes). | §3, §4 prefix census |
| 6 | Historical baseline reports, roadmaps, earlier plans — dated or superseded evidence | `AS_BUILT_BASELINE.md` (381 lines; baseline window 2026-12-19 22:23–22:40 IST), `BASELINE_TEST_REPORT.md`, `V1_IMPLEMENTATION_ROADMAP.md` (329 lines), `EXECUTIVE_STATUS_REPORT.md`, `GAP_AND_RISK_REGISTER.md`, `TASK_TRACEABILITY_MATRIX.csv` / `.md`. Every figure reused from these was **re-measured**; drift is documented rather than reconciled away. | §5, §6, §7 |
| 7 | External research — never silently overriding an owner decision | **None performed during P0-A.** The §18 reference set (OWASP ASVS, OWASP Top 10 for LLM Applications, NIST AI RMF GenAI Profile, W3C WCAG 2.2, OpenTelemetry) is still unpinned to versions and is listed as an open item, not as evidence. | §9 |

### 2.1 How the order was applied

Three rules did the work, and each is illustrated by an entry in §6.

Level 3 was never allowed to override level 2. `publication_records` holds **0 rows** while the
legacy `publications` ledger holds **5**; the measured state explains *why* two publishers can exist,
it does not make two ledgers the target. Mandate §8.1 keeps "one authoritative publishing ledger"
and "one active publisher per channel", so the modern table remains the target and the duplication
is recorded as a gap (CR-01, GOV-003).

Level 6 figures were treated as claims about the past. Where §5 could re-measure them, the live
number was used and the document's number kept as dated evidence — for example the database size
series 55,812,096 → 57,663,488 (+WAL) → 57,896,960 → 57,896,960 with an identical hash, and article
counts 4,089 → 4,231 → 4,239 (CR-09, CR-08).

Level 1 was read as a gate, not a menu. No §6 resolution in this document asserts that the owner
approved anything, and §10 states the gate position explicitly. Where a document appeared to grant
permission that no D-nn records, the absence was logged rather than inferred around (constraint 2,
constraint 5, constraint 7).

### 2.2 What level 1 does not yet contain

No owner decision in the register approves P0→P1 implementation, production writes, migrations,
ACL changes, job drains, backup transfers, publishing, account connection, credential provisioning
or a launch. Nothing in this document changes that, and nothing in this document should be read as
having obtained it.

## 3. Source inventory (mandate §1.1)

Mandate §1 requires a register of every input "with its absolute path, size, modification date, and classification", built "without mutating inputs". This section is that register. Sizes and modification times come from read-only directory listings taken on 2026-12-20; an MD5 is stated only where one was actually computed over the whole file. **A listing proves a file's size and mtime, not its content identity** — where identity matters it is said explicitly, and where it was not measured the row says so.

No inventory item was opened for writing, moved, renamed, overwritten or deleted. Path aliases are §1.1's.

### 3.1 `[PKG]` — the master final build package (authority level 2)

**CR-27 is structural, not cosmetic.** The unpacked root is double-nested:

```
C:\Users\mohit\Downloads\LexBrief_Master_Final_Build_Package_v1.0\      <- listing: total 12, one entry
└── LexBrief_Master_Final_Build_Package_v1.0\                          <- the real package root
```

Measured on 2026-12-20: the outer directory contains **exactly one entry**, the inner directory of the same name (mtime 2026-12-20 07:56). Every path in this register therefore carries the repeated segment. Any script, plan or acceptance test that assumes a single-nested root resolves to nothing.

Files measured in the inner root on 2026-12-20 (`ls`; all ten entries mtime 2026-12-20 07:56). An MD5 is stated only for the three files over which one was actually computed. A size without an MD5 proves size and mtime, not content identity, and is marked as such:

| File | Size | MD5 | Status |
|---|---|---|---|
| `LexBrief_Master_Final_Build_Specification_v1.0.md` | 94,616 B | `5acc3fb2656fffe4224d04f322d290d3` | **consolidated specification** — level-2 authority; parsed for its section structure, **not read end-to-end** (§9) |
| `LexBrief_Master_TODO_and_Research_Task_Register_v1.0.csv` | 205,535 B | `96945f40538b1d0adaf43963dd10a377` | **the master task register** — read structurally, §4 |
| `LexBrief_Master_TODO_and_Research_Register_v1.0.md` | 114,397 B | `802f4cd4eda91264f8e780f77ea8a5f8` | prose companion — section skeleton extracted, **not read end-to-end** (§9) |
| `LexBrief_Qoder_Master_Complete_Development_Goal_v1.0.md` | 6,880 B | not computed | level-2 goal document; **contents not read** (§9) |
| `README_LexBrief_Master_Final_Build_Package_v1.0.md` | 2,467 B | not computed | package manifest; lists contents, no independent authority; **contents not read** (§9) |
| `LexBrief_Master_Final_Build_Specification_v1.0.docx` | 74,171 B | not computed | rendered counterpart of the specification `.md` — **not opened** (§9) |
| `LexBrief_Master_Final_Build_Specification_v1.0.pdf` | 663,406 B | not computed | rendered counterpart of the specification `.md` — **not opened** (§9) |
| `LexBrief_Master_TODO_and_Research_Register_v1.0.docx` | 64,412 B | not computed | rendered counterpart of the register `.md` — **not opened** (§9) |
| `LexBrief_Master_TODO_and_Research_Register_v1.0.pdf` | 606,228 B | not computed | rendered counterpart of the register `.md` — **not opened** (§9) |
| `source_inputs\` | directory | — | duplicate set, §3.3 |

### 3.1.1 Two corrections to this section's first draft

- **The manifest filename.** The draft row read `README.md`. Measured, the file is `README_LexBrief_Master_Final_Build_Package_v1.0.md` — the name mandate §1.1 itself uses. **No file named `README.md` exists in the package root.**
- **The register filename.** The draft row read `LexBrief_Master_TODO_and_Research_`**`Task`**`_Register_v1.0.md`. Measured, `Task` appears in the **CSV name only**. The size and MD5 in that row were right; the name was not.

Both rows were transcribed from an expected-name list before the directory listing was taken, which is the same root cause as §3.3's retracted size deltas. See §8 for the generalised lesson.

### 3.1.2 The register ships under two base names

The naming variance is a **measured intra-package fact**, not a transcription error to be normalised away:

| Base name | Extensions using it |
|---|---|
| `LexBrief_Master_TODO_and_Research_Task_Register_v1.0` | `.csv` only |
| `LexBrief_Master_TODO_and_Research_Register_v1.0` | `.docx`, `.md`, `.pdf` |

Consequence for later phases: one logical artefact ("the master TODO and research task register") resolves to two different stems, so any script that builds a path as *stem + extension* fails on the other half. Automation in P1+ must address these files by full measured name, and owner-facing citations must say which stem is meant. Carried into §9 as a naming risk rather than corrected here — renaming a source input would violate the no-mutation rule in §3.

### 3.1.3 The ZIP and the attachment list

`LexBrief_Master_Final_Build_Package_v1.0.zip` is **absent from the extracted root**: the listing above is the complete root, nine files plus `source_inputs\`. The archive itself sits in `[DL]` at 7,149,511 B (mtime 2026-12-20 07:52, MD5 `09c00734…`), §3.2. The per-turn attachment list this session receives repeats the double-nested prefix for all ten entries and never lists the ZIP; all ten of its paths match the measured listing, and the earlier single-nested observation has not recurred since CR-27 was measured. Per mandate §1.2 that list is treated as an announcement of filenames only — it is not evidence of contents, and it is not a substitute for the parse in §4.

The specification and the register each also exist as `.docx` and `.pdf` renderings. Those four files were **not opened at all** in P0-A: they are unexamined alternate encodings of a document whose `.md` form is present, and mandate §1.2's structural-validation requirement was satisfied against the `.md`/`.csv` forms. Rendering-level inspection is an open item (§9) because a table can be visually significant in a PDF and lost in text extraction.

The package archive itself:

| File | Size | mtime | MD5 |
|---|---|---|---|
| `[DL]LexBrief_Master_Final_Build_Package_v1.0.zip` | 7,149,511 B | 2026-12-20 07:52 | `09c00734039bdc30315a4922d64be4e9` |

**Attachment-list path ambiguity — UNVERIFIED.** A machine-generated attachment reference for this session lists ten entries (specification `.md`/`.docx`/`.pdf`, register `.md`/`.docx`/`.pdf`, task CSV, goal `.md`, the manifest `README_LexBrief_Master_Final_Build_Package_v1.0.md` and `source_inputs\`); the register `.md` appears there under the `Task`-less base name recorded in §3.1.2. In the current and the previous occurrence all ten appear under the **double-nested** root; an earlier observation recorded two register paths as **single-nested**. The two ZIPs are absent from that list in every occurrence. The discrepancy is not resolved by any measurement available to me, so it is carried as an open ambiguity against CR-27 rather than being asserted either way. It does not affect §4: every figure there was computed from the file at the double-nested path whose MD5 is in the table above.

### 3.2 `[DL]` — loose copies, duplicates and unrelated assets

`C:\Users\mohit\Downloads\` is **not** part of the package and carries no authority of its own. It is inventoried because it holds same-named copies of level-2 documents, and a same-named file in two locations is a live risk of reconciling against the wrong one.

| File | Size | mtime | Classification |
|---|---|---|---|
| `LexBrief_Master_Final_Build_Specification_v1.0.md` | 94,616 B | 2026-12-20 07:52 | loose copy of the **consolidated** spec. Same size as `[PKG]`'s; **MD5 of this copy was not computed**, so identity with the packaged file is unproven |
| `LexBrief_Comprehensive_Technical_Development_Specification_v1.0.md` | 121,463 B | 2026-12-17 08:27 | **the original technical specification** — authority level 4, a different and larger document than the consolidated one above |
| `LexBrief_Qoder_Engineering_Package_v1.0.zip` | 1,998,823 B | 2026-12-17 08:23 | **a second archive, previously uninventoried.** Not opened. Contents unknown; see §9 and CR-27 |
| `LexBrief_Final_Build_and_Subagent_Deep_Research_Mandate_v1.0.pdf` | 514,512 B | 2026-12-20 07:02 | the mandate as delivered; superseded in substance by the prompt-version-2.0 text in force |
| `LexBrief_Final_Implementation_Plan_v1.0.pdf` | 440,203 B | 2026-12-20 07:09 | duplicate pair, below |
| `LexBrief_Final_Implementation_Plan_v1.0 (1).pdf` | 440,203 B | 2026-12-20 07:10 | same size, one minute later — the browser-re-download signature. **Content identity not verified (no MD5 pair taken)** |
| `LexBrief_Personal_Brand_PR_System_Completion_Task_Register_v1.0.md` | 99,443 B | 2026-12-19 22:12 | **the public-layer register** — authority level 5 |
| `LexBrief_Personal_Brand_PR_System_Completion_Task_Register_v1.0 (1).md` | 99,443 B | 2026-12-19 22:13 | same size, one minute later — same caveat |
| `LexBrief-Onboarding-Brochure.pdf` | 6,209,280 B | 2026-12-19 12:57 | marketing artefact; **not a specification and not evidence of implemented capability** |
| `LearnNw_Master_Product_Engineering_and_Quality_Charter_v3(1).pdf` | 1,119,257 B | 2026-12-19 21:41 | **unrelated project** (LearnNw). Not LexBrief; excluded from all reconciliation |
| `MohithBrief Studio Dashboard Collage.png` | 2,009,182 B | 2026-12-16 11:48 | a design/reference image. Retained for the public layer; not a task source |

Note the filename detail, so the duplicate claim stays reproducible: the Implementation Plan pair has a **space** before `(1)`; the LearnNw charter has **no space**. Both pairs were left exactly where they are. Mandate §1.1's handling rule and absolute constraint 4 both forbid resolving a duplicate by overwriting or deleting one side — a same-named file at a different path is a separate file until the owner says otherwise.

### 3.3 `[REPO]` — the governance set, and the `source_inputs\` question

`[REPO]docs\personal_brand_v1\` held **exactly 9 files** when P0-A began measuring, all untracked (`git status` → `?? docs/personal_brand_v1/`, which is R-01 / D-01 evidence). It now holds **10**: the tenth is `SOURCE_RECONCILIATION_REGISTER.md`, this document, authored by Qoder under mandate §1.2's instruction to create working documents in the established structure. **The "9 entries / all untracked / 7 ABSENT" measurements describe the pre-write state and must not be read as describing the directory as it is now.**

| File | Size | Role |
|---|---|---|
| `AS_BUILT_BASELINE.md` | 29,565 B | 381 lines; level-6 dated baseline, window 2026-12-19 22:23–22:40 IST |
| `BASELINE_TEST_REPORT.md` | 14,593 B | level 6; its §21 test total is CONFIRMED current, its log-size claim is CR-05 |
| `EXECUTIVE_STATUS_REPORT.md` | 16,443 B | level 6 |
| `GAP_AND_RISK_REGISTER.md` | 25,280 B | R-01…R-28, V-01…V-07, severities S1–S4 |
| `GOAL_DEPENDENCY_GRAPH.md` | 21,994 B | level 6 |
| `OWNER_DECISIONS_REGISTER.md` | 40,823 B | 616 lines; **D-01…D-56 — authority level 1** |
| `TASK_TRACEABILITY_MATRIX.csv` | 133,052 B | 89 × 19 columns; the legacy V1 register, §4.3 |
| `TASK_TRACEABILITY_MATRIX.md` | 191,846 B | 1,950 lines; the prose companion, §4.4 |
| `V1_IMPLEMENTATION_ROADMAP.md` | 24,074 B | 329 lines; G0…G13 |
| `SOURCE_RECONCILIATION_REGISTER.md` | this file | created by P0-A; **not user work** |

**The `source_inputs\` identity claim is now MD5-verified, and an earlier claim is retracted.** Nine filenames exist in both `[PKG]source_inputs\` and `[REPO]docs\personal_brand_v1\`. Compared by MD5, all nine are `IDENTICAL`, byte for byte; seven further `source_inputs` names have **no counterpart in the repository** (`ABSENT`). The package therefore duplicates the in-repo governance set exactly and adds a set of documents the repo does not carry. Earlier in this session a pair of "1-byte deltas" (14,594 / 16,444 B) was reported between the two trees; that observation is **retracted** — it was a size comparison across differently-named evidence, not a content comparison, and the measured hashes show no delta. See §8.

Two consequences, recorded because they will otherwise be re-derived wrongly. First, `source_inputs\` is a convenience copy: the repository tree is the citable location for those nine documents, and a citation that resolves in both places is ambiguous, not doubly sourced. Second, the seven `ABSENT` names are the only copy of their content, so they are inputs to reconcile rather than already-in-repo material — they must not be assumed to be reflected in any existing governance document.

### 3.4 `[AUDIT]` — the working evidence directory

`C:\Users\mohit\.qoder\tmp\lexbrief_audit\` — **30 entries**, all created by P0-A measurement. It sits outside `[REPO]`, so nothing in it can be mistaken for project documentation, and every `[AUDIT]` citation in this register resolves there.

Probes and generators (18): `schema_probe.py`, `run_collect.py`, `remeasure.py`, `remeasure_ledger.py`, `parse_register.py`, `gen_graph.py`, `gen_matrix.py`, `fix_decisions.py`, `rows1.py`, `rows2.py`, `rows3.py`, `rows4.py`, `probe1.py`, `probe2.py`, `probe.ps1`, plus `copy\`, `copy2\` and `__pycache__`.

Evidence (12): `schema_probe.txt` 4,452 B · `collect_now.txt` 313,087 B · `pytest_baseline.xml` 452,407 B · `pytest_baseline.log` 4,143 B · `register.json` · `tasks.json` · `fresh_checklist.json`/`.txt` · `fresh_posture.json`/`.txt` · `fresh_slo.json`/`.txt`.

Two entries carry a specific warning. `copy\lexbrief.db` is an **earlier snapshot (15:16)** whose row counts are stale — CR-08; `copy2\lexbrief.db` (57,896,960 B, sha256 `a04261d6…`) is the fresh read-only copy and the only database opened for SQL. `pytest_baseline.log` and `pytest_baseline.xml` are **baseline artefacts inherited from the V1 documentation set, not P0-A output** — they are cited as the repository's own test evidence, and §5 records the two measurements taken against them plus the re-measurement that replaced the log size (CR-05).

Every script here is read-only by construction: hash → copy → query the copy → re-hash the originals, with `meta` values masked on output except the one key under measurement (absolute constraint 6).

### 3.5 Classification summary

| Class | Items | Authority |
|---|---|---|
| Level 1 — owner decisions | `OWNER_DECISIONS_REGISTER.md`, `docs\operations\OWNER_ACTIONS.md` | constraints and gates only; no approval granted (§2.2) |
| Level 2 — consolidated target | `[PKG]` spec `.md`, master CSV, register `.md`, goal `.md` | controlling specification of the target |
| Level 3 — live system | `[REPO]` tree, `data\lexbrief.db`, `[AUDIT]` measurements | evidence of what exists, never a licence to weaken the target |
| Level 4 — original technical spec | `LexBrief_Comprehensive_Technical_Development_Specification_v1.0.md` 121,463 B + repo `docs\RUNBOOK.md`, `docs\IMPLEMENTATION_PLAN.md` | subordinate to level 2 |
| Level 5 — public layer | `LexBrief_Personal_Brand_PR_System_Completion_Task_Register_v1.0.md` 99,443 B | BRAND/PR/WEB/SOC/REL scope; must not narrow LexBrief |
| Level 6 — dated history | the nine baseline governance documents | claims about the past; re-measured in §5 |
| Level 7 — external research | **none performed in P0-A** | empty by choice, not by oversight (§2) |
| Unauthorised duplicate | `[DL]` loose spec + register, both `(1)` copies | same content *class*, separate files; never overwrite |
| Uninventoried archive | `LexBrief_Qoder_Engineering_Package_v1.0.zip` 1,998,823 B | contents unknown (§9) |
| Out of scope | `LearnNw_…_v3(1).pdf`, brochure PDF, collage PNG | not task sources (PNG retained as public-layer reference) |

## 4. Structural validation of the task registers (mandate §1.2 and §1.4)

Mandate §1.2 requires the machine-readable register to be read *structurally* and names the checks: "Validate its headers, row count, unique IDs, dependencies, acceptance fields, baseline statuses and legacy crosswalk. Do not rely on a partial terminal preview." Mandate §1.4 fixes the expected schema at twelve named columns and asserts two load-bearing counts — "232 unique tasks, comprising 143 new tasks plus all 89 legacy task IDs" — with the instruction "Re-validate these facts from the actual file". This section is that re-validation. Everything here is **MEASURED** unless explicitly marked **DOCUMENTED** or **UNVERIFIED**.

**Parse method.** `[PKG]LexBrief_Master_TODO_and_Research_Task_Register_v1.0.csv` was read whole as bytes (**205,535 B**, MD5 `96945f40538b1d0adaf43963dd10a377`, §3.2), decoded `utf-8-sig` so a leading byte-order mark cannot contaminate the first header cell, and handed to `csv.reader` over an `io.StringIO` stream rather than a list of split lines. That choice is deliberate and is what makes the "no partial preview" instruction satisfiable: `csv.reader` honours quoted fields, embedded commas and embedded newlines, so a `Description / required work` cell containing a line break produces **one** record rather than two truncated ones. `[AUDIT]parse_register.py` (2,406 B) is the generator; its output is retained as `[AUDIT]tasks.json` (23,078 B) and `[AUDIT]register.json` (20,358 B), which every census below was computed from.

Parse result: **233 parsed rows = 1 header + 232 records**, and **`distinct widths: [12]`** across all 232 records. The width census is the important one. It is the only cheap proof that no row was mis-split by an unescaped delimiter, an embedded newline or a stray quote — the failure mode a terminal preview hides. **No physical newline count was taken for this file, so no "line count" is asserted here; the arithmetic rests on parsed rows, which is the correct unit for CSV.**

### 4.1 Header row versus mandate §1.4

Header as it appears in the file, verbatim and in file order: `Task ID` · `Phase` · `Workstream` · `Title` · `Description / required work` · `Dependencies` · `Deliverables / evidence` · `Acceptance criteria` · `Priority` · `Owner gate / dependency` · `Baseline status` · `Related legacy IDs`.

Compared against §1.4's twelve names: **equal in content, equal in order, twelve of twelve, no extra column, no missing column, no case or spacing divergence** — including the two names that are easy to get wrong by paraphrase, `Description / required work` and `Deliverables / evidence`, each with its spaced solidus. A consumer that builds column indices by fuzzy-matching "Description" or "Deliverables" will work here by luck; a consumer that uses the parsed header list works by construction.

### 4.2 Row count, unique IDs and ID format

| Check | Measured |
|---|---|
| Records (excluding header) | **232** |
| Distinct `Task ID` values | **232** — no duplicates, so "unique tasks" is confirmed, not assumed |
| Blank or whitespace-only IDs | **0** |
| IDs fully matching `IDPAT` | **232 / 232** |
| IDs **not** fully matching `IDPAT` | **0** (`[]`) |
| Hyphen-segment histogram | `{2: 189, 3: 43}` |

`IDPAT` is `r"\b[A-Z]{2,6}-(?:[A-Z]{2,6}-)?\d{2,3}\b"` — an uppercase prefix of 2–6 letters, an optional middle segment, then 2–3 digits. Two properties of this check must be stated or the number above will be misread later.

First, "0 format misses" means **0 full matches failing**, not "0 substring hits". A regex `\b`-anchored search that merely *finds* a pattern inside a longer cell would report success for a malformed ID such as `FND-001-A`; `fullmatch` does not. The census is therefore a claim about the whole cell, which is what §1.4's "unique IDs" needs.

Second, the segment histogram disposes of an expectation this project carried into §4 and never tested. The working hypothesis was that four-segment IDs — the shape `AGT-XX-YY-001` would produce — exist and silently escape a two/three-segment pattern. **They do not exist in this file:** no ID exceeds three hyphen-delimited segments, and all 232 full-match. Because the hypothesis was refuted *before* it was written anywhere on disk, §1.3's **RETRACTED** marker does not apply and §8 carries no entry for it; this is a method note, recorded so the claim is not re-derived as fact in a later goal.

Related, and stated precisely because it is tempting: the 43 three-segment IDs and the 43 `AGT-` prefixed IDs are equal **in count only**. The per-row correspondence was not established, so §4 does **not** assert "every three-segment ID is an AGT ID" or the converse.

The 21 prefix values, taken as the **first hyphen-delimited segment of the `Task ID` cell** (that is the definition; a different delimiter or a second-segment rule yields a different census), sum to exactly 232: `AGT 43 · IMP 27 · RAG 24 · SKL 24 · FND 15 · ORCH 10 · SOC 9 · AI 7 · BRAND 7 · GOV 7 · WEB 7 · CNT 6 · EDT 6 · MON 6 · OPS 6 · RES 6 · AN 5 · MED 5 · PR 5 · REL 5 · FUT 2`.

§1.4's composition claim re-validates arithmetically from independent measurements rather than from the package's own prose: 232 records − 89 IDs shared with the in-repo legacy register (§4.3) = **143 new**. The phase column agrees from the other direction: 89 `'Legacy V1 task crosswalk'` + 43 + 24 + 24 + 15 + 10 across the five P0-labelled phases = **232**, and the remaining 27 rows fall in P1–P8 phases (§4.5). Both routes reach the same total, so the "232 = 143 + 89" figure is **MEASURED**, not **DOCUMENTED**.

### 4.3 The in-repo legacy register — `TASK_TRACEABILITY_MATRIX.csv`

The anchor row in §3.3 pins this subsection to that file. `[REPO]docs\personal_brand_v1\TASK_TRACEABILITY_MATRIX.csv` — **133,052 B**, MD5 `e886e627423ac80620012d68ccb4a93a`, **89 records × 19 columns**. Header verbatim, in file order: `Task ID` · `Task title` · `Priority` · `Programme` · `Existing application module` · `Relevant source files` · `Existing classes and functions` · `Routes / API endpoints` · `Database tables and fields` · `Background workers / scheduled operations` · `Existing tests` · `Actual implementation status` · `Evidence supporting that status` · `Missing functionality` · `Dependencies` · `Required change` · `Owner decision or credential` · `Acceptance test IDs` · `Release milestone`.

Structural measurements, from the same BOM-aware `csv.reader` path: dependency graph **206 edges, 0 dangling references, 19 levels, maximum depth 18**; the only row whose dependency cell is the literal string `None` is **`GOV-001`**; **87 distinct** values in `Owner decision or credential`; release-milestone census `V1-M4 27 · V1-M3 25 · V1-M1 13 · V1-M2 9 · V1-M5 9 · V1-M0 4 · Deferred 2` (sums to 89).

Cross-register identity against §4's package CSV was tested three ways and all three hold. The package's 89 shared IDs are **89 = 89, equal? True** against this file's row count. Every `@`-token in the package register's owner-gate cells — **278** of them — matches the set in this register's `Owner decision or credential` cells, **278 = 278, identical? True**. Of the 89 shared IDs, **status mismatches: 0**. This file is therefore the *same* legacy inventory the package carried forward, not a divergent copy — which is what makes the §4.6 crosswalk finding a finding about the package rather than about a transcription error.

Two consequences for later work. The 19-column shape is **not** a superset of the package's 12 columns in any mechanically reusable way: only `Task ID`, `Priority`, `Dependencies` and a status column share names, and `Actual implementation status` is not `Baseline status`. Any tool that migrates rows between the two registers must map columns explicitly. And 206 edges for 89 nodes (versus 909 for 232 in the package graph, §4.6) means the two graphs are different densities, not the same graph filtered — dependency reasoning must say which register it used.

### 4.4 The prose companion — `TASK_TRACEABILITY_MATRIX.md`

`[REPO]docs\personal_brand_v1\TASK_TRACEABILITY_MATRIX.md` — **191,846 B / 1,950 lines**, MD5 `4c6926880da4552ddadde2c95bee5a0a`. **113 headings**: 1 at level 1, 7 at level 2, 105 at level 3. §5 begins at **line 232** and is where the per-task records live.

Per-record structure, parsed rather than sampled: **89 records × 16 labels**, label-count histogram `{16: 89}` — every record carries all 16, and the label sets are **identical across records**. The 16 labels in file order: `Priority`; `Existing module`; `Relevant source files`; `Existing classes and functions`; `Routes / API endpoints`; `Database tables and fields`; `Background workers / scheduled operations`; `Existing tests`; `Actual implementation status`; `Evidence`; `Missing functionality`; `Dependencies`; `Required change`; `Owner decision or credential`; `Acceptance test IDs`; `Release milestone`.

Fidelity against §4.3's CSV: all 89 records match by ID (**matched 89, unique 89**), and the field-level comparison yields exactly one variant pattern repeated on all 89 records — `('Priority', 'Existing module', 'Relevant source files')` — i.e. the markdown renders 18 fields per record where the CSV declares 19 columns, and the label spellings differ from the column names for three fields (`Existing module` vs `Existing application module`, plus two aliases). Two structural facts follow. **`Programme` is never rendered** in the markdown, so any process that needs a task's programme must read the CSV; the prose companion is not a substitute. And `TASK_TRACEABILITY_MATRIX.md:7` states "17 Part C4 columns per task", which matches **no measured count anywhere** — not 19 (CSV columns), not 16 (markdown labels), not 18 (markdown fields). Recorded as **CR-31**, with the column-fidelity series, in §6.

### 4.5 Column censuses: phase, priority, baseline status, workstream, owner gate

`Phase` has **22 distinct values, summing to 232**. Six carry multiple rows:

| Phase | Rows |
|---|---|
| `Legacy V1 task crosswalk` | 89 |
| `P0 Deep Research` | 43 |
| `P0/P1 Skills Research` | 24 |
| `P0 Deep Research / P2-P3 Build` | 24 |
| `P0 Research` | 15 |
| `P0 Research / P3 Build` | 10 |
| `P1 Stabilisation` | 6 |
| `P4 Specialists` | 4 |
| `P5 Editorial` | 3 |
| `P3 Knowledge` | 2 |

The remaining **twelve** phases carry exactly one row each — `P2 Cloud`, `P2 AI runtime`, `P2 Workflow`, `P2 Source`, `P3 Legal`, `P3 Orchestration`, `P6 Presence`, `P6 PR`, `P7 Distribution`, `P7 Analytics`, `P8 Integration`, `P8 Release` — giving 6·… arithmetic 220 + 12 = **232**. Note that `Phase` is free text with compound values, not an enumeration: `'P0 Deep Research / P2-P3 Build'` and `'P0/P1 Skills Research'` are single distinct values in their own right. Filtering "the P0 tasks" by substring `P0` therefore collects five phases (**116 rows**), while filtering by exact equality collects far fewer. Both readings are defensible; a report must state which one it used.

`Priority`: `{P0 162, P1 64, P2 4, FUTURE 2}` — 232.

`Baseline status`: **9 distinct values, summing to 232** — `Not started 101 · Proposed 42 · partially implemented 33 · working with limitations 25 · not implemented 15 · configuration-dependent 11 · verified working 2 · deferred 2 · broken 1`. Mixed casing and wording across the set (`Not started` capitalised, `not implemented` lower) confirms it is a hand-maintained vocabulary, not a constrained enum. Its partition by ID prefix is clean enough to be worth recording because it is checkable arithmetic, not a coincidence:

- `Not started` 101 = `AGT 43 + SKL 24 + RAG 24 + ORCH 10` — exactly the four research-authoring families, with no exceptions.
- `Proposed` 42 = `IMP 27 + FND 15` — the implementation and foundation families, again with no exceptions.
- Every other status is spread across the 13 delivery-workstream prefixes (e.g. `partially implemented` 33 over 13 prefixes; `working with limitations` 25 over 11).

That partition has a direct bearing on §9: the entire P0 authoring population is labelled `Not started` or `Proposed`, so no P0 claim of prior completion can be sourced from this column. It also raises a vocabulary question — whether `Proposed` is inside or outside the specification's own status domain, which has not been read (§9) — recorded as **CR-35** and deliberately labelled **UNVERIFIED** rather than resolved.

`Workstream`: **68 distinct values** for 232 rows. `Owner gate / dependency`: **130 distinct values** (278 `@`-tokens, §4.3). Both are effectively unconstrained text; neither is a key.

Cell population across the twelve columns: **eleven columns are non-blank in all 232 rows**; the twelfth, `Related legacy IDs`, is non-blank in **190**. That single asymmetry is the whole of §4.6.

### 4.6 The legacy crosswalk — the column is not what its name says

Mandate §1.4 describes `Related legacy IDs` as the "legacy crosswalk" and §1.2 requires validating it. Measured, the column cannot be doing that job.

It has exactly **one distinct value across all 89 legacy rows**: the constant string `'Legacy V1 register; retain exact ID'`, appearing 89 times. Its **token histogram is `{0: 89}`** — zero rows in the legacy-crosswalk phase contain an actual legacy ID in this column. Globally it is non-blank in 190 rows, **token-bearing in 101**, and the distinct legacy references it ever mentions number **10**: `AI-006 77 · AI-007 53 · RES-002 48 · AI-005 34 · RES-004 30 · RES-001 24 · RES-006 24 · AI-003 24 · OPS-002 10 · OPS-006 10`. Meanwhile **79 of the 89 legacy IDs are never referenced by it at all.** The arithmetic ties: 190 non-blank − 89 constant cells = 101 token-bearing rows, which is the non-legacy population.

So the legacy ↔ new relationship is carried by **shared `Task ID` plus `Phase = 'Legacy V1 task crosswalk'`**, which §4.2 measured as exact (89 = 89, 0 status mismatches), and *not* by the column named for it. Any tool, acceptance test or progress metric that reads `Related legacy IDs` to recover the crosswalk will find 89 legacy tasks unaccounted for and will conclude — wrongly — that coverage is 10/89. Recorded as **CR-33** in §6; the resolution is a documented reading rule, not a CSV edit, because §1.4 forbids silently renumbering or restructuring task IDs and §1.2 forbids mutating source inputs.

### 4.7 Dependency graph (package register) and cycles

Generated read-only by `[AUDIT]gen_graph.py` (9,846 B) from the parsed records. **Nodes 232** (one per task, including unreferenced ones), **edges 909**, **230 rows declare at least one dependency / 2 declare none**, **dangling references 0**, **cycles 0**, **levels 19**, **maximum depth 18**.

Two facts do the planning work. The **roots are exactly `FND-001` and `GOV-001`, and only those two** — every one of the other 230 tasks has at least one declared predecessor, so the P0 programme has exactly one legal entry point per register (§4.3's legacy root is `GOV-001`, whose dependency cell is the literal `None`; the package root is `FND-001`). That is machine-confirmed, not inferred from the manifest, and it is why §10's P0 plan starts at `FND-001`.

The **deepest tier at level 18** is `{FUT-001, FUT-002, IMP-027, REL-004, REL-005}`, with `IMP-026` at 17 — i.e. the release, future-work and public-relationship tasks sit at the end of the longest chains, which is the shape you want if the graph is honest. Zero dangling references and zero cycles means the dependency column is internally consistent and topologically sortable as written; no repair pass is needed, and none was performed (§1.2, no mutation of inputs).

### 4.8 Acceptance and deliverable fields — the §11.5 evidence-path inventory

Mandate §11.5 requires "Validate IDs, dependencies and evidence paths programmatically after every batch", so the path-bearing fields were measured now to give that validator a baseline. `Acceptance criteria` and `Deliverables / evidence` are both **non-blank in all 232 rows** — no task ships without a stated criterion or a stated artefact.

Within `Deliverables / evidence`, **188 of 232 rows** contain at least one path-shaped token, and those tokens are **284 distinct** values. Resolution of the 284 against the live tree (`[REPO]`, `[PKG]source_inputs\`, or the deliverable locations the spec defines) has **not** been performed; it belongs to §9's open items, and until then the correct statement is "284 distinct deliverable path tokens declared, 284 unresolved", not "284 missing files". The 44 rows without a path token carry prose deliverables such as a named report or a decision, which is a legitimate shape and must not be reported as a defect by a future validator that assumes a path in every cell.

### 4.9 Method notes carried forward

Four rules this section established that later goals must not silently violate.

**A count is meaningless without its definition.** §4.2's 21 prefixes, §4.5's 22 phases and 68 workstreams, §4.3's 206 edges and §4.6's 10 legacy references are each reproducible only under the stated extraction rule. §3.4's "18 probes and generators" is the same failure class from the other direction: it is a *complete* enumeration (15 scripts + 3 directories = 18, and 18 + 12 = 30 entries), but its heading calls all eighteen "probes and generators" when three are directories — recorded as a taxonomy note plus the scope inconsistency **CR-36**, not as a numeric retraction.

**An expected filename is not a measured filename** — and the expectation may come from the mandate's §1.1 table, an attachment list, or one's own earlier section. §4 was planned with the dependency graph at §4.3 and the crosswalk at §4.4; §3.3's published table already pinned §4.3 and §4.4 to the two in-repo registers, so the plan was wrong and the anchors govern. That is why §4.6, §4.7 and §4.8 exist in this order.

**A parsed-row count is not a physical-line count.** The CSV has 233 parsed rows; its newline count was never measured and is not needed.

**"0 misses" is a `fullmatch` result.** Where §4.2 reports no format misses, that is a whole-cell assertion. A substring test would have reported the same zero for the wrong reason.

## 5. Re-measurement of the historical baseline (mandate §7)

Mandate §7 says the baseline facts in the supplied documents "are not current facts. Re-measure them," and §3.5 classified the nine level-6 baseline documents as "claims about the past; re-measured in §5." This section is that re-measurement. Everything below was produced by read-only inspection of `C:\LexBrief` — source reads, `PRAGMA`/`SELECT` queries against a **copy** of the live database, and one `--collect-only` test run in which no test body executes. Nothing here is copied forward from a baseline document; where a baseline figure is quoted, it is quoted in order to be confirmed, superseded or refuted against a measurement taken in this session.

Two rules govern the section. First, **every count carries its definition**, because §5's counts and the baseline documents' counts are not always the same count (§5.2). Second, **a constant in source is not the live database value**, so §5.1 reports the code path and the persisted row separately, and §5.8 reports the proof that this session changed neither.

### 5.1 The schema-version mechanism is three things, not one

**MEASURED.** Reading `lexbrief\storage\schema.py` lines 98–115 gives the head constant verbatim at line 105:

```python
SCHEMA_VERSION = "17"
```

immediately followed by `SCHEMA_SQL = """` at 107 and the table that carries the durable value at 108–111:

```sql
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
```

So the version is a *head constant* in a Python module plus *one row* in a key/value table. The write path is `schema.py:274` and `:277`, plus one `INSERT` or `UPDATE` per migration step at `migrations.py:618, 628, 1306, 1951, 2096, 2217, 2400, 2691` and `migrations_v12.py:402`, `migrations_v13.py:293`, `migrations_v14.py:356`, `migrations_v15.py:334`, `migrations_v16.py:191`, `migrations_v17.py:382`. The read path is `lexbrief\hardening.py:662-666`, registered at `:683` inside exactly 12 `_posture_check` appends (lines 671–684), plus `lexbrief\restore.py:401, 466, 474, 476, 478, 901` and `restore_cli.py:297`. `lexbrief\studio\api.py:184` echoes the *constant*, which is why a health check can be right for the wrong reason.

**MEASURED.** The migration ledger table is `schema_migrations` — created at `migrations.py:974`, re-declared at `:1380`, inserted at `:1296, 1941, 2086, 2207, 2390, 2681`. Its payload columns are declared at `migrations_v13.py:47`, `migrations_v14.py:71` and `migrations_v17.py:91, 154, 192`. Two plausible mechanisms are **not** the mechanism: `PRAGMA user_version` is `0`, which is consistent with a design that never uses it, and `PRAGMA schema_version` is **319**, which is SQLite's internal schema cookie and changes on any DDL.

**MEASURED, live.** Against the fresh copy: `meta.schema_version = '17'` (matching the constant), `COUNT(*)` of `schema_migrations` = **12** covering versions 6 through 17 — 7 migration modules producing 12 ledger rows — with v6 timestamps `2026-12-19T02:03:46+00:00` and `2026-12-19T05:05:54+00:00`, v7/v8/v9 at `05:05:54`, and v10–v17 at `05:05:55`. `lexbrief\hardening_eval.py:197` writes `17` into its own fixture.

**DOCUMENTED, CONTRADICTED.** `schema.py:81-82` states of v16→v17 that `migrate_v17` "alters nothing from v16 and writes no row". A v17 ledger row exists in the live database. Recorded as a clarification record in §6 rather than a defect claim: the sentence may be describing DDL rather than bookkeeping, and the module was not read in full (§9).

### 5.2 Database state

**MEASURED.** `C:\LexBrief\data\lexbrief.db` is **57,896,960 bytes**, sha256 `a04261d65f5d2518b41ffa2cc6a2d5f736dc9201ecd8f94d1b82958001f76b6c`. `lexbrief.db-wal` and `lexbrief.db-shm` were **ABSENT** at both measurement points, so the file on disk is the whole database. `journal_mode` is `wal`, `page_size` is 4096, `page_count` is **14,135** — 14,135 × 4,096 = 57,896,960 exactly, which is what makes the page count worth recording. `PRAGMA integrity_check` and `PRAGMA quick_check` both return `ok`.

**MEASURED.** `sqlite_master` holds **115** table-shaped entries, of which five are FTS5 shadow tables (`knowledge_fts_config`, `knowledge_fts_content`, `knowledge_fts_data`, `knowledge_fts_docsize`, `knowledge_fts_idx`). **This is not comparable with the baseline documents' "114 live tables plus 6 FTS5 shadows"** and must not be reported as a one-table drift: the two figures count different things (§5's rule about counts carrying their definitions). `meta` holds exactly **one** row — so the only `meta` key ever persisted is `schema_version`, and the write at `lexbrief\analytics\cohorts.py:405` has never executed on this machine.

**MEASURED, drift series.** Across the session's snapshots the database went 55,812,096 → 57,663,488 (with `-wal` 1,100,072 and `-shm` 32,768 present) → 57,896,960 → an identical re-hash of 57,896,960. `articles` went 4,089 → 4,231 → 4,239. The system is live and growing while this register is written, which is why §5.3's counts came from a **re-copy taken in this session** rather than from an earlier one; the earlier copies' counts are relabelled stale (**CR-08**, §6).

### 5.3 Row counts on the fresh copy

**MEASURED**, by `copy2` → query the copy → re-hash the live file (the live database was never opened for writing):

| table | rows |
| --- | --- |
| `passages` | **0** |
| `evidence_claims` | 1,264 |
| `evidence_links` | 1,426 |
| `articles` | 4,239 |
| `briefs` | 81 |
| `content_items` | 81 |
| `publications` (legacy ledger) | 5 |
| `publication_records` (studio ledger) | **0** |
| `publish_controls` | 6 |
| `jobs` | 67 |
| `budget_ledger` | **0** |

`passages = 0` alongside `evidence_claims = 1,264` is the single most consequential pair in this table: the system holds claims and links but no retrieval layer beneath them, which is why the package puts `RES-001`/`RES-002` (build the passage layer) ahead of any RAG work, and why `AS_BUILT_BASELINE.md` records `passages = 0` independently. `budget_ledger = 0` is the accounting counterpart of §5.7's "unrecorded is not free."

### 5.4 Three state ledgers, not one (17 / 7 / 9)

**MEASURED.** The repository defines three separate state vocabularies, in three modules, over two tables and one in-memory model:

1. **Content lifecycle — 17 states**, `lexbrief\content\lifecycle.py` (lines 48, 71, 80, 84, 90, 100, 112, 132, 208, 251).
2. **Studio publication records — 7 states**, `lexbrief\studio\publishing.py:258-267`: `ready`, `scheduled`, `publishing`, `published`, `failed`, `needs_correction`, `cancelled`; with `PUBLISH_JOB_KIND` at `:270`, `PUBLISH_WORKER` at `:273` and `DEFAULT_PAUSED_RETRY_MINUTES = 15.0` at `:276`. Backing table `publication_records`: **0 rows** (§5.3).
3. **Legacy publications — 9 states**, `lexbrief\distribute\store.py:56-66`: `planned`, `package_ready`, `held`, `uploading`, `published`, `marked_posted`, `deferred`, `failed`, `cancelled`, with `OUT_STATES` at `:69`, `HELD_STATES` at `:72`, `WRITABLE_STATES` at `:77`, `require_state` at `:114`/`:117`, `INSERT` at `:322`, `UPDATE` at `:330`, the `GROUP BY` aggregate at `:377`, `COUNT` at `:387` and `STATE_MEANING` at `:447`. Line 56's comment is worth keeping verbatim: "`published` — the platform accepted it. Not the same as verified." Backing table `publications`: **5 rows**.

Two consequences. The earlier hypothesis that the "17" was a channel enumeration is **RETRACTED** (§8) — 17 is the content lifecycle, and the channel count is 5. And the coexistence of `studio\publishing.py`'s record model with `lexbrief\distribute\`'s is exactly the duplication the master specification forbids in its §8.1 ("one authoritative publishing ledger and one active publisher per channel"), so it belongs to `GOV-003` rather than to a new finding.

### 5.5 What the publication ledger actually holds

**MEASURED.** The five `publications` rows are, in full: `pub_68f8a0bd0d135164` (website / `website-deploy`, `held`, attempts=0, verified=1, automatic=1); `pub_fd8e783eeb15de20` (instagram / `instagram-graph`, `deferred`, attempts=2, reason `missing_pack`); `pub_5fdc56a769e3700a` (youtube / `youtube-upload`, `deferred`, automatic=1, not configured); `pub_20b2c09064899fd0` (linkedin, `package_ready`, attempts=1, verified=1); `pub_6d932cf309a73ace` (rss / `website-deploy`, `package_ready`, verified=1). All five share the same brief, event and content-item keys (`brf_8a839aa975d4`, `evt_0b5747d20b44`, `itm_e4ea8d0473a4`), the same `created` of `2026-12-16T04:38:03+00:00` and the same actor `cli` — one dry run of one brief across five channels, not five publications.

**MEASURED, TWO CONTRADICTIONS.** First, all six `publish_controls` rows have `automatic = 0` (including the `'*'` wildcard, `paused = 0`), yet two ledger rows carry `automatic = 1`. Second, `docs\RUNBOOK.md` line 2213 states verbatim, as a live reading of this machine: "`ledger: 0 row(s), out 0, held 0, failed 0, checked 0`" — against 5 rows and `held = 1`. Lines 2211–2219 are otherwise precise about this machine's posture (`master pause: off`, `channels: 2/5 configured, 0/5 able to act unattended (manual: instagram, linkedin)`, `this month, by this machine: — nothing has gone out`, `cost: 0.00 INR`), and 2219 closes with "every one of them is an owner decision the ₹0 policy and the approval rule reserve for you." The *cause* of the mismatch is **UNVERIFIED**: the `status` code path in `lexbrief\distribute\` was not re-read in this session (§9), and `docs\IMPLEMENTATION_PLAN.md:331` corroborates the RUNBOOK's wording rather than the measured rows. Recorded in §6; no claim is made about which side is stale.

### 5.6 Test baseline

**MEASURED, current.** One command, run from the repository root:

```
cd /c/LexBrief && PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe \
  -m pytest -o addopts= --collect-only -q -rs --no-header -p no:cacheprovider
```

`exit=0`; last line verbatim **"3557 tests collected in 69.59s (0:01:09)"**; captured to `[AUDIT]collect_5.txt` (313,082 bytes, 3,559 physical lines). Read-only parsing of that capture, using the definitions recovered from `[AUDIT]run_collect.py`, gives **3,557 node-id lines, 3,557 distinct node ids and 158 distinct test files** — and the arithmetic closes: 3,557 node lines + 1 blank + 1 summary line = 3,559 physical lines. So the suite total is now **twice-confirmed at 3,557** (this run and the earlier `collect_now.txt`, 313,087 bytes, also 3,557), and the test-file count of **158** is re-derived from captured output rather than inferred from a directory listing. All 158 keys begin `tests/`. `pytest.ini` is `testpaths = tests`, `pythonpath = .`, `addopts = -q`, which is why `evaluation/` and `scripts/` contribute nothing to the figure.

**CONFIRMED.** `BASELINE_TEST_REPORT.md:217`'s §21 statement that the recorded baseline is current holds against this run. The stored XML (`pytest_baseline.xml`) carries sha256 `25c4464654b959a69fb48b14ecf97daf9c3326756cd63d2937153e61de81a1a3`, 3,557 `<testcase>` elements, 0 `failure`, 0 `error`, 1 `skipped`, `time="4192.002"` and `timestamp="2026-12-19T22:26:57.290842+05:30"`. **The 52 "lines mentioning error" reported by the collector are a test-name artefact, not failures** — that print is a substring test for `error` (`run_collect.py`: `bad = [ln for ln in lines if "error" in ln.lower() or "ERROR" in ln]`), and the node-id parse shows 0 collection errors. The recorded `time="4192.002"` is *elapsed seconds of the full run*, which is why **CR-05** matters: `BASELINE_TEST_REPORT.md:25` records the log as "4,192 B" while the file measures **4,143 B**, and 4192.002 is a duration.

**REFUTED.** `docs\RUNBOOK.md:2208-2209`, verbatim: "Through all of it `C:\LexBrief\data\lexbrief.db` was byte-identical, checksum for checksum. 564 tests cover the twelve Phase 6 suites — 26 of them in `tests\test_admin_distribute.py` — and 2011 the whole platform." The platform figure is stale by 1,546 tests. The "564 / 26" sub-claim was **not re-measured** and is therefore neither confirmed nor refuted here (§9). `BASELINE_TEST_REPORT.md:170` remains valid and is retained deliberately: "**It does not re-establish the R11 gate.**"

**SUPERSEDED in this session.** The figure "8.1 s" for the collection run, carried in earlier notes, is replaced by the measured **69.59 s** (§7).

### 5.7 Environment, dependencies and posture

**MEASURED / DOCUMENTED, sixteenfold corroborated.** Host `Latitude`, Windows 10 build 22631, 4 CPUs, 8,073 MB RAM (7.88 GB), Python 3.11.9, `sqlite3` module 3.45.1; extraction 612.5 s and brief 539.1 s per item; one model call at a time. `AS_BUILT_BASELINE.md` (29,565 B / 381 lines) records `model_calls: 0, network_calls: 0` for its own run, PySide6-Essentials 6.12.1, Flask 3.1.3, playwright 1.64.1, and Pillow, FFmpeg, Piper and whisper.cpp **absent** — an absent module is a fact about the interpreter, not about the requirement. It records "No `.env` file exists", Ollama reachable at `127.0.0.1:11434` serving `deepseek-r1` (no production path per mandate §8.1), branch `main` at HEAD `6ba7850dbc2b5a599232371ecef7dd84b0b78f37`, 3 commits, and **185 dirty paths** (148 `??`, 1 ` D`, 36 ` M`) — the reason §2 treats Git state as unprotected rather than clean. It also records `passages = 0` (§5.3), an `audit_chain: ok` over 0 entries (**vacuous: an empty chain always verifies**), 67 jobs of which deferred 49 / error 5 / ok 11 / queued 1 with the oldest open job `job_EdiaWWJ_3s3c` at **189.74 h** (R11 still breached), 0 rows in the workers table, and both `\LexBrief Journalist` and `\LexBrief Work Selector` in state `Ready`.

**MEASURED from source, with a hard consequence.** `EVERY` in `lexbrief\studio\schedules.py` supports `("daily",)` only. There is no weekly, monthly or cron-shaped interval to schedule against, which blocks `EDT-001`, `MON-005` and `REL-004` at the deterministic-code layer regardless of any UI work — and mandate §8.4 puts interval logic in code, not in a prompt.

**MEASURED, budget and security posture.** SLO `ai_budget` is 1000 / warn 640 / hard stop 800 (matching mandate §8.2), `budget_ledger` is 0 rows, `hosting_costs` is 0 rows — hence "**unrecorded is not free**". `policy_flags_locked` holds 11 spending flags all false with `flags_editable=False`. Security posture is 10 ok / 2 warning / 0 fail with TOTP enabled and the panel bound to `127.0.0.1:8790`; `data\admin\admin.json` is 288 bytes holding a PBKDF2-SHA256 verifier and a TOTP secret (deliberate per `lexbrief\admin\auth.py:4-7`; **no value from that file is reproduced here, per absolute constraint 6**) with open parent inheritance whose remedy is `scripts\admin.cmd protect --parent`, and `secret_refs` is 0 rows. The release gate is all-false with 7 pass / 1 fail / 1 `pending_owner` and `checklist_digest bfe7c6bc…`; "**Overall SLO state: breached**". `mohithbrief.in` resolves to `66.116.209.249`, presents a certificate `CN=*.bigrock.com` and serves `robots.txt` `Disallow: /` — "The domain is **parked**." On `scripts/`: the convention is `.cmd`/`.py` pairs, and **no `scripts\backup.cmd` exists** although the register's own citation implies one; `RUNBOOK.md:3128` shows the real invocation as `scripts\publish.cmd backup`. That is a documentation error in the source I am reconciling, recorded as such.

### 5.8 Proof that this re-measurement changed nothing (§7.2)

**MEASURED.** `[AUDIT]run_collect.py` bracketed the run with a `data/` snapshot before and after and printed, verbatim in form: `== data/ snapshot BEFORE files=589 digest=e292d82d38cc8d7b`, `== data/ snapshot AFTER files=589 digest=e292d82d38cc8d7b`, then `== verdict`, `   data/ unchanged: True` and `   lexbrief.db unchanged: True (before=a04261d6… after=a04261d6…)`. The digest method is recovered from that script rather than assumed:

```python
blob = "|".join("%s=%s" % r for r in rows)          # rows = (rel, "%d/%d" % (size, int(mtime)))
return len(rows), hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
```

over `os.walk` of `C:\LexBrief\data` with sorted directories and sorted files, `rel = os.path.relpath(p, DATA_DIR).replace("\\", "/")`, and the string `"ERR"` in place of a stat that raises `OSError`.

**STATED LIMITATION, and it matters.** That digest is **(count, size, mtime)-based and deliberately content-blind**: it proves no file was added, removed, resized or re-saved, but it would not detect a same-size rewrite that preserved mtime. The content claim therefore rests on the second leg — the live database's full sha256 being identical before and after, with `-wal` and `-shm` `ABSENT` on both sides, so there was no unmerged write-ahead content. Together: 589 files, unchanged digest, byte-identical database. The script's own docstring scope holds: "`--collect-only` only so no test body executes", "Only side effects are files written under this tmp audit directory." One standing tooling nit is unfixed and recorded in §8: `sha256(path, limit=None)` accepts `limit` and never uses it.

### 5.9 What §5 does not establish

No test *body* was executed, so this section confirms the collection total and nothing about pass state on this machine today. It does not establish why the ledger counts differ from the RUNBOOK reading, because the `status` code path was not read. It does not resolve the "564 / 26" Phase 6 sub-claim. It does not read the specification's status vocabulary, so §6's `CR-35` stays labelled **UNVERIFIED** rather than asserting an `unknown` status. It does not open the four rendered counterparts (§3.1.3), and `passages = 0` is a measurement of the current database, not a claim that the passage layer cannot be built. Every figure in §5 that a later section depends on is re-statable from the named evidence file or source line; where it is not, §5 says so instead of quoting the old number.

## 6. Conflict records (mandate §1.2)

### 6.1 How these IDs were allocated

Ten conflict IDs were already cited in §1–§5 before this section existed. They appear on nineteen lines — 66, 76, 78, 95, 130, 135, 157, 201, 211, 221, 240, 262, 334, 363, 375, 395, 440, 489 and 518 — as **CR-01, CR-05, CR-08, CR-09, CR-27, CR-30, CR-31, CR-33, CR-35** and **CR-36**. Those ten are published here in §6.2 with exactly the subjects §1–§5 promised for them; none was dropped, and none is left as a dangling reference. The remaining twenty-six records in §6.3 were newly opened from measurements already printed in §1–§5. That makes thirty-six records: ten pinned plus twenty-six new. **No CR ID is reused, renumbered, merged away or deleted** — mandate §1.4's rule for task IDs is applied to conflict records for the same reason.

Numbers were allocated while writing this section, ascending by presentation order within §6.3, and they carry **no severity, phase or priority meaning**. A reader who wants severity should read field (b) of the record, not its number.

Line numbers quoted in this section are **pre-§6 numbering**. §6 is appended after the old line 520, so the lines it cites keep the numbers §1–§5 gave them.

### 6.2 Records already pinned by §1–§5

#### CR-01 — two tables claim the publishing ledger

**(a)** Mandate §8.1 requires "one authoritative publishing ledger". The database carries two candidates: `publications` with 5 rows and `publication_records` with 0 rows (`[AUDIT]copy_5/db_counts.txt`, re-quoted in §5.3). The shipped write path touches only the first — `lexbrief/distribute/store.py` INSERT at :322, UPDATE at :330.

**(b)** Any statement about "the publishing ledger" is ambiguous unless it names a table. Counting the wrong one returns 0 and reads as "nothing has ever been published", while the right one holds five rows including a held item.

**(c)** `publications` is canonical: the code that runs writes it and the rows live there. Whether some other writer of `publication_records` exists is **UNVERIFIED** — `lexbrief/storage/migrations.py` and `lexbrief/storage/restore.py` were not read (§9).

**(d)** No schema change in P0. Constraints 4 and 5 forbid a silent migration or drop, and the register has no authority to authorise one. Deduplication belongs to **GOV-003**, whose acceptance evidence includes a single-writer test. Everywhere else in this register, the ledger is named by table.

**(e)** Not required for this interpretation. Any drop, rename or merge needs a D-nn gate; which gate is open until the specification's decision list is read (§9).

#### CR-05 — a documented log size the file does not have

**(a)** `BASELINE_TEST_REPORT.md:25` records the pytest baseline log as 4,192 bytes. `[AUDIT]pytest_baseline.log` measures **4,143 bytes** (§3.4, re-measured at line 489 in §5.6).

**(b)** A reader verifying the evidence by size fails to match and may conclude the file was replaced.

**(c)** The measured size controls; the documented one is **SUPERSEDED** (§7). The report's substantive claim — the §21 test total at `BASELINE_TEST_REPORT.md:217` — is **CONFIRMED** independently from the JUnit XML (`testcase 3557`, `failure 0`, `error 0`). The most plausible cause of the number 4192 in a size field is the run's elapsed seconds, 4192.002, but how the document came to hold it is **UNVERIFIED**.

**(d)** The register publishes the measured size and the mechanism of the confusion without asserting it. `BASELINE_TEST_REPORT.md` is not edited: it is level-6 evidence, and correcting it in place would rewrite the record rather than annotate it.

**(e)** Not required. If the owner wants the baseline document itself amended, that is an approved-increment item.

#### CR-08 — earlier copies whose counts went stale mid-session

**(a)** §3.4 registered row counts taken from an earlier `[AUDIT]copy/`. §5.2 (line 440) measures live drift across the session: 55,812,096 → 57,663,488 (with `-wal` 1,100,072 and `-shm` 32,768 present) → 57,896,960 → an identical re-hash, and `articles` 4,089 → 4,231 → 4,239.

**(b)** Two sections publish different counts for one table, and nothing on the page says which is current.

**(c)** §5.3's counts — from a re-copy taken inside this session — are the register's operative snapshot. §3.4's are relabelled **stale**, not wrong when written.

**(d)** §7 records the supersession. §3.4 stays as authored: the sequence of measurements is itself the evidence that the platform is live and growing while its register is written, which is the point §5 was made to prove.

**(e)** Not required.

#### CR-09 — one table, three published row counts

**(a)** `articles` appears as 4,089, 4,231 and 4,239 across §2.2, the earlier copies and §5.3, and the level-6 baseline documents carry figures from the same family.

**(b)** Any "current corpus size" claim in a P0 document is unfalsifiable without a snapshot time and a read method.

**(c)** No count is meaningful without its definition, snapshot and method — the first of §5's two published reading rules, restated here as a record so it can be cited.

**(d)** Every future citation of a row count names its evidence file and whether it was read live or from a copy. §11.5's validator enforces the naming.

**(e)** Not required.

#### CR-27 — the package root is double-nested

**(a)** Mandate §1.1 lists package inputs as bare filenames. Measured on disk the unpacked root is doubled: `[PKG]` = `LexBrief_Master_Final_Build_Package_v1.0\LexBrief_Master_Final_Build_Package_v1.0\…` (line 157, which states "**CR-27 is structural, not cosmetic.**").

**(b)** A citation that resolves at one depth fails at the other, so an expected file can look ABSENT for path reasons alone. That failure mode was hit and is the reason the alias convention exists.

**(c)** The aliases defined in §1.2 — `[PKG]`, `[DL]`, `[AUDIT]` — keep every citation resolvable regardless of nesting depth, and are the controlling convention for this register and for P0's documents.

**(d)** Keep the aliases. Whether the manifest intends the nesting is unresolved and stays in §9. The machine-generated attachment list seen in this session shows the same doubled prefix, which **corroborates** the measurement but is not one.

**(e)** Not required. Flattening the tree would be a write to source inputs, forbidden during P0.

#### CR-30 — a re-derived record, not a verbatim transcript

**(a)** §1.2 (line 95) states that transcript recovery failed and that its record is "**re-derived from measured findings, not**" verbatim.

**(b)** A reader may treat §1.2's phrasing as a quotation from the tool output that produced it.

**(c)** The figures in §1.2 are **MEASURED**; the prose around them is a reconstruction. Both facts are disclosed rather than smoothed over.

**(d)** Keep the disclosure. Where a number matters downstream, cite the evidence file that carries it rather than this section.

**(e)** Not required.

#### CR-31 — "17 Part C4 columns per task" matches nothing measured

**(a)** `TASK_TRACEABILITY_MATRIX.md:7` asserts "17 Part C4 columns per task". Measured: the MD renders **16** field labels, an MD record carries **18** fields, the in-repo CSV header has **19** columns, the `[PKG]` CSV has **12** (§4.3, §4.4, §4.9). Line 334 recorded this as CR-31.

**(b)** If 17 were adopted as canonical, three of four measured structures would look defective.

**(c)** **UNVERIFIED** — no measured count equals 17, so the claim's referent is unknown. §4.9's rule governs: cite 12 / 16 / 19 / 18 as four measured structures, not one canonical count with three errors.

**(d)** The register publishes the set and declines to choose a winner. §7 supersedes any earlier single-count phrasing.

**(e)** Not required, unless the owner names the document that defines the 17.

#### CR-33 — the crosswalk lives in two places at two granularities

**(a)** Legacy-to-new mapping exists as the in-repo `TASK_TRACEABILITY_MATRIX.csv` (89 × 19) and as the `[PKG]` register's phase label 'Legacy V1 task crosswalk' (89 rows). Measured agreement is currently perfect: 89 rows both sides, 278 `@`-tokens identical, **0 status mismatches** (§4.6, line 375).

**(b)** Agreement today is not a maintenance guarantee. Two representations of one fact diverge quietly.

**(c)** §4.6's verbatim ruling stands: "**the resolution is a documented reading rule, not a CSV edit**". The CSV is structural truth; prose is derived from it.

**(d)** Edit the CSV, re-derive the prose, never the reverse. This is also §14's rule against building parallel sources of truth.

**(e)** Not required. Regenerating either artefact is an approved-increment item.

#### CR-35 — `Proposed` may be outside the specification's status domain

**(a)** 42 of 232 `[PKG]` CSV rows carry status `Proposed` (line 363, §4.5). Mandate §1.4 and §9.1 discuss work in completion terms; the specification `.md` (94,616 B) and the register `.md` (114,397 B) that would define the status vocabulary have not been read (§5.9, line 518).

**(b)** If `Proposed` is outside the domain, those 42 rows cannot be read as "not started", and any completion percentage taken from the status column — including anything P0 might want to report — is wrong.

**(c)** **UNVERIFIED**, deliberately. Until the domain is read, describe the 42 as "status column not informative", not "not started". §9.1's own P0 population is labelled `Not started` or `Proposed`, so no P0 claim of prior completion can be sourced from this column either way.

**(d)** §9 schedules the full read of both documents, with the status domain named as one of its outputs.

**(e)** Not required for the register. Only if the owner wants the label renamed in the tracker, which is a level-2 edit.

#### CR-36 — §3.4 under-counted and mislabelled its own evidence directory

**(a)** §3.4 (line 256) enumerated the audit directory as "(18)". Measured against §3.4's own totals at line 262 and the §5 re-count: **30 registered entries** — 3 directories, 15 scripts, 12 evidence files — plus two artifacts created later in the session (`collect_5.txt` 313,082 B, `parse_collect5.py`), i.e. **32 files on disk against 30 registered**.

**(b)** The register understated its own evidence base, and "(18)" presented a mixed set of directories, scripts and evidence files as though it were a list of scripts.

**(c)** The over-statement was mine, measured and confirmed. §3.4 is **SUPERSEDED** on this point. Three of the eighteen were directories, which is why a script count of eighteen could not be right.

**(d)** Publish the correction here rather than retro-editing §3.4: line 256's full text is not held verbatim in this session, and an Edit driven by a paraphrase carries transcription risk. §7 supersedes the count; §8 logs the error. Chronological self-correction is the register's method, not its failure.

**(e)** Not required.

### 6.3 Records newly opened in this section

The twenty-six records below were opened while writing this section. Each one names the evidence, source line or measured output that created it; a record with no named source is not a conflict, it is a guess, and none is included. They continue the ascending numbering introduced in §6.1, so CR-28, CR-29, CR-32 and CR-34 appear after CR-26 rather than inside §6.2.

#### CR-02 — a source comment says v17 writes no row; the migration ledger has a v17 row

**(a)** `lexbrief\storage\schema.py:81-82` carries the comment that `migrate_v17` "alters nothing from v16 and writes no row". §5.1 measured `schema_migrations` holding **12 rows, versions 6 through 17**, with v10–v17 all stamped `2026-12-19T05:05:55`, and lists `migrations_v17.py:382` among the write sites.

**(b)** Impact: if the comment is read as describing the migration mechanism, an implementer would conclude v17 is a no-op and skip the ledger semantics that §9's FND and RAG tasks inherit. The register's own claim about how schema versioning works depends on which reading is correct.

**(c)** Controlling interpretation: the measured ledger controls what exists. The comment cannot mean the ledger stamp, because every migration path in §5.1's write list stamps one, so it most plausibly refers to content tables. **UNVERIFIED** — the body of `migrate_v17` was not read in P0-A.

**(d)** Proposed resolution: read `migrations_v17.py` (open item in §9), then either narrow the comment to "writes no content row" or retract it. Until then §5.1's wording describes the measured rows and does not quote the comment as fact.

**(e)** Owner approval needed: no, for this register. Editing the source comment is a production code write and is therefore behind the implementation gate.

#### CR-03 — the runbook shows an empty publishing ledger; the ledger has five rows

**(a)** `docs\RUNBOOK.md:2213` records verbatim `ledger: 0 row(s), out 0, held 0, failed 0, checked 0`, echoed by `docs\IMPLEMENTATION_PLAN.md:331`. §5.5 measured `publications` at **5 rows**, one of them `held` (`pub_68f8a0bd0d135164`).

**(b)** Impact: an operator who follows the runbook expects an empty ledger and would conclude the publishing plane has never been exercised. The held approval that the owner still has to act on would be invisible to them.

**(c)** Controlling interpretation: **UNVERIFIED as to cause.** Either the document predates the ledger rows or the health-check path it shows reads a different state than `publications`. This register makes no claim about which side is stale, because both are level-4 documents and the measuring script's output is the only level-3 evidence here.

**(d)** Proposed resolution: read the `status` code path in `lexbrief\distribute\` and `RUNBOOK.md` §5.15 from line 2225 (both open in §9), then state which figure the runbook is meant to show.

**(e)** Owner approval needed: no, for this register. A `RUNBOOK.md` edit is an approved-increment item.

#### CR-04 — two tables disagree about whether publishing is automatic

**(a)** §5.5 measured `automatic = 1` on two `publications` rows (the website-deploy and youtube-upload entries). §5.4 and §5.7 measured all **six** `publish_controls.automatic = 0`.

**(b)** Impact: this is the most consequential disagreement in the register. Absolute constraint 7 and §8.5 both govern automatic publication, and a document citing the wrong table would state either that a channel publishes without the owner or that no channel can — both of which are wrong in the direction that matters.

**(c)** Controlling interpretation: the authoritative table is **UNVERIFIED**; the read path that produces the operator-visible "publishing is paused" answer was not traced. Until it is traced, no P0 or P1 document in this programme may state that automatic publishing is on or off for any channel.

**(d)** Proposed resolution: trace the read path in `lexbrief\distribute\` and `lexbrief\studio\publishing.py` (§9), record which table the interface actually consults, and name it as the single authority.

**(e)** Owner approval needed: no, for this register. Changing any control value is a production write that needs both a D-nn gate and separate publishing authorisation.

#### CR-06 — three state vocabularies where the mandate speaks of one ledger

**(a)** §5.4 measured three distinct state sets: 17 lifecycle states (`content\lifecycle.py` lines 48, 71, 80, 84, 90, 100, 112, 132, 208, 251), 7 publish-job states (`studio\publishing.py:258-267`) and 9 distribution states (`distribute\store.py:56-66`). Mandate §8.1 and §8.5 speak of "one authoritative publishing ledger and one active publisher per channel".

**(b)** Impact: read as "one state machine", the mandate invites a refactor that merges two of the three vocabularies as duplicates. That would collapse the distinction between an editorial state, a job state and a distribution outcome, which is exactly the idempotency boundary §8.4 assigns to deterministic code.

**(c)** Controlling interpretation: the three sets are three planes of one pipeline, not competing copies of one ledger. The earlier hypothesis that the 17 lifecycle states correspond to the channel count is **RETRACTED** and logged in §8.

**(d)** Proposed resolution: name the planes explicitly in §10's P0 plan so no increment proposes merging them, and carry the naming rule to GOV-003 (§6.4).

**(e)** Owner approval needed: no.

#### CR-07 — the publish path exists twice, so "one publisher per channel" is not assertable

**(a)** §5.4 measured `PUBLISH_JOB_KIND` at `studio\publishing.py:270`, `PUBLISH_WORKER` at :273 and `DEFAULT_PAUSED_RETRY_MINUTES = 15.0` at :276, alongside a separate insert/update path in `distribute\store.py:322` and `:330`.

**(b)** Impact: §8.5's one-active-publisher invariant cannot be claimed as current state. A second writer of the same outcome also means a retry could be governed by either path, which is where double-publication bugs live.

**(c)** Controlling interpretation: two code paths exist — measured. Whether both execute in production is **UNVERIFIED**, because neither call graph was traced in P0-A. The invariant is therefore a target state, not a description of the repository.

**(d)** Proposed resolution: trace both call graphs, then consolidate under GOV-003, which now carries three concrete findings rather than a general cleanup label (§6.4).

**(e)** Owner approval needed: **yes — before any consolidation work.** Changing the publisher changes the publishing gate.

#### CR-10 — claims and links exist while passages are zero

**(a)** §5.3 measured `passages = 0` against `evidence_claims = 1,264` and `evidence_links = 1,426`.

**(b)** Impact: §9.5 requires citation precision, citation completeness and unsupported-claim rate as measured metrics. With a zero passage table the denominator is zero, so any number produced today would be vacuous rather than passing.

**(c)** Controlling interpretation: whether this is intentional source-anchoring or an unpopulated retrieval layer is **UNVERIFIED** — the foreign-key targets of `evidence_links` were not read. §5.9's caveat stands: the counts describe a snapshot, not a health verdict.

**(d)** Proposed resolution: report the citation metrics as "not measurable at this snapshot"; read the FK targets (§9) before designing the RAG-001..024 retrieval tests so they assert against the lineage model that actually exists.

**(e)** Owner approval needed: no.

#### CR-11 — one `meta` row exists and a key the code writes is not among them

**(a)** §5.2 measured exactly one row in `meta` (`schema_version = '17'`). `lexbrief\analytics\cohorts.py:405` writes a `meta` key that is not present in that table.

**(b)** Impact: reported naively this reads as "the cohort feature is broken", which is a stronger claim than the evidence supports and would send an implementer to fix the wrong thing.

**(c)** Controlling interpretation: the code path **never ran on this machine** — that is what the missing row proves. It is not proof that the path is defective, and the distinction is the record.

**(d)** Proposed resolution: enumerate every `meta` key the code writes and report the set difference as a single finding, instead of treating one key as an anomaly.

**(e)** Owner approval needed: no.

#### CR-12 — the documented backup script is absent from disk

**(a)** `docs\RUNBOOK.md` documents `scripts\backup.cmd`; §5's file probe measured it **ABSENT**. `RUNBOOK.md:3128` instead shows the form `scripts\publish.cmd backup`.

**(b)** Impact: the documented recovery route cannot be followed as written. That matters twice over here: backups are the safety net for any later migration task, and §5.8's non-mutation argument is stronger if a backup exists without being run.

**(c)** Controlling interpretation: whether `scripts\publish.cmd backup` exists and works is **UNVERIFIED** — the file was not read and, per absolute constraint 5, no backup transfer was performed against live resources.

**(d)** Proposed resolution: read `scripts\publish.cmd` (§9, read-only) and record the actual backup interface before any task assumes one.

**(e)** Owner approval needed: no, for this register. **Executing** any backup path needs the specified approval.

#### CR-13 — the non-mutation digest is content-blind

**(a)** §5.8's proof rests on `run_collect.py`'s `data_snapshot()`, whose rows are `(relpath, "%d/%d" % (size, mtime))`. The published verdict `data/ unchanged: True` (589 files, digest `e292d82d38cc8d7b`) therefore means "no observable change in size or modification time", not "byte-identical content".

**(b)** Impact: if the register phrases the result as content equality it over-states its own evidence, and §7.2's test-isolation requirement is verified by exactly this digest.

**(c)** Controlling interpretation: the digest is sound for its purpose — detecting whether the audit touched `data/` — and weaker than the word "unchanged" implies when quoted alone.

**(d)** Proposed resolution: state the limitation next to the figure in §7, and rely on the stronger independent evidence: the live database sha256 `a04261d65f5d2518b41ffa2cc6a2d5f736dc9201ecd8f94d1b82958001f76b6c` measured identical BEFORE and AFTER, with `-wal` and `-shm` absent on both sides.

**(e)** Owner approval needed: no.

#### CR-14 — the scratch hasher accepts a limit argument and ignores it

**(a)** `run_collect.py`'s `sha256(path, limit=None)` never uses `limit`.

**(b)** Impact: had any caller passed a limit, a published hash would have been a full-file hash under a name implying truncation — an unreadable evidence trail. Every hash quoted in §5 was computed without a limit, so no published figure is affected.

**(c)** Controlling interpretation: a defect in the audit tooling, not a finding about the repository. It is recorded because it touches the interpretation of a published digest claim, which is what separates it from ordinary scratch-tooling nits.

**(d)** Proposed resolution: fix on the next run of the collector; §8's retraction ledger carries the entry.

**(e)** Owner approval needed: no. The file lives in the audit directory, not in the repository.

#### CR-15 — the runbook states 2,011 tests; the suite collects 3,557

**(a)** `docs\RUNBOOK.md:2209` states "2011 the whole platform". §5.6 measured `3557 tests collected in 69.59s (0:01:09)` from two independent runs — `collect_5.txt` (313,082 B) and `collect_now.txt` (313,087 B), each yielding 3,557 node ids — across **158 distinct test files**, all under `tests/`.

**(b)** Impact: the documented baseline understates the suite by 1,546 tests, so any coverage or effort estimate built on it is wrong by that margin, including estimates about how much of P0 is already covered.

**(c)** Controlling interpretation: **REFUTED by measurement.** The document is stale; the count is current and reproducible from the named evidence files.

**(d)** Proposed resolution: §7 supersedes the figure with the re-measurable one. The `RUNBOOK.md` edit is an approved-increment item, not a P0-A write.

**(e)** Owner approval needed: no.

#### CR-16 — the documented collection time is an order of magnitude off

**(a)** The same documentation records roughly "8.1 s" for a collection run; §5.6 measured **69.59 s** on this host.

**(b)** Impact: eight seconds versus seventy decides whether re-measuring the suite on every batch is cheap enough to be routine. On an 8 GB host that runs one model call at a time, that difference is the reason baseline figures go stale in the first place.

**(c)** Controlling interpretation: the measured figure controls for this machine. The cause of the gap is **UNVERIFIED** — cache state, plugin loading and collection depth all differ between environments, and none of them was isolated.

**(d)** Proposed resolution: budget approximately seventy seconds per collection run in §10's plan and in the verification steps of each batch.

**(e)** Owner approval needed: no.

#### CR-17 — two sub-claims in the same paragraph stay unverified

**(a)** The documented paragraph also asserts 564 tests in a subset and 26 in `test_admin_distribute.py`. §5.6 verified neither.

**(b)** Impact: both numbers are quotable and would look measured if they were carried forward without their label. They are **DOCUMENTED, unverified**.

**(c)** Controlling interpretation: no claim is made in either direction. Neither number is supported nor contradicted by anything measured in P0-A.

**(d)** Proposed resolution: one filtered `--collect-only` run answers both, which is why they are both listed as open items in §9 rather than argued here.

**(e)** Owner approval needed: no.

#### CR-18 — the scheduler supports one cadence and the platform needs more

**(a)** `lexbrief\studio\schedules.py` defines `EVERY = ("daily",)` as the complete set of supported cadences. §5.7 measured two Windows scheduled tasks registered and Ready: `\LexBrief Journalist` and `\LexBrief Work Selector`.

**(b)** Impact: hourly, weekly and monthly cadences cannot be expressed without a code change. That structurally blocks EDT-001, MON-005 and REL-004 regardless of how they are otherwise implemented.

**(c)** Controlling interpretation: this is a design constraint rather than a configuration gap, so no amount of setting changes satisfies those tasks. The register records the constraint instead of working around it.

**(d)** Proposed resolution: §10 schedules the cadence increment behind its gate rather than assuming the set can be widened quietly.

**(e)** Owner approval needed: **yes — the cadence set is an owner decision and its D-nn gate is OPEN.** §2's posture stands: no D-nn is treated as approved except D-06 as pre-answered, D-15 partial and D-55 blocked behind D-02.

#### CR-19 — the mandate's 56 gates and the registers' 130 gate values are different vocabularies

**(a)** Mandate §13 enumerates owner decisions D-01…D-56. §4 measured **130 distinct values** in the `[PKG]` CSV's `Owner gate / dependency` column and **87** distinct values in the in-repo register's `Owner decision or credential` column.

**(b)** Impact: no task can be proven ungated by string matching, which is the mechanism that would otherwise let implementation proceed safely. The risk is starting work on a gated task while believing it was free.

**(c)** Controlling interpretation: §2's measured posture is operative — every D-nn is OPEN except D-06 (pre-answered), D-15 (PARTIAL) and D-55 (blocked behind D-02). The two vocabularies are unreconciled, and nothing in this record infers approval.

**(d)** Proposed resolution: build the D-nn → task-ID map programmatically after the specification's decision list is read (§9). Until it exists, §10 plans only tasks that are provably ungated.

**(e)** Owner approval needed: no, to building the map. **The map is not approval.**

#### CR-20 — the manifest names a file that is not on disk under that name

**(a)** The package manifest names the readme `README.md`. §3 measured `README_LexBrief_Master_Final_Build_Package_v1.0.md` at 2,467 B.

**(b)** Impact: any tool resolving the manifest's filename fails to find it, and a citation written from the manifest points at a path that does not exist.

**(c)** Controlling interpretation: the measured name controls. Mandate §1 places the live filesystem above document claims as evidence of what exists — while never letting it weaken the target.

**(d)** Proposed resolution: cite the measured filename throughout. Whether a generic `README.md` alias is also intended stays as an open question in §9.

**(e)** Owner approval needed: no.

#### CR-21 — seven of the fifteen expected `source_inputs/` items are absent

**(a)** Mandate §1.1 expects fifteen items under `source_inputs/`. §3's MD5 comparison measured **nine IDENTICAL and seven ABSENT**.

**(b)** Impact: §1.2's instruction to read the DOCX and PDF counterparts cannot be discharged from that directory, so an explicit requirement of the mandate is unmet rather than merely deferred. It also means the register cannot rule out that the absent files carry decisions.

**(c)** Controlling interpretation: the nine identical items are verified; the seven absent ones are unavailable, and no inference is drawn about their content. This is the legitimate place to ask the owner rather than to substitute a nearby file.

**(d)** Proposed resolution: §9 lists them first among open items and asks for them explicitly.

**(e)** Owner approval needed: **yes — supply the seven absent items or waive the §1.2 requirement for them.**

#### CR-22 — two copies of the specification, different sizes, same title

**(a)** A loose `[DL]` copy of the technical specification measures 94,616 B; the controlling `[PKG]` copy measures 121,463 B.

**(b)** Impact: the two are cited interchangeably across package documents. A requirement that exists only in the larger copy could be missed entirely, and a §1 authority ranking applied to the wrong file silently downgrades an owner decision.

**(c)** Controlling interpretation: sizes and hashes differ, which proves the copies are not identical but **not which is newer**. §2 cites the `[PKG]` copy as level 4.

**(d)** Proposed resolution: an optional read-only diff of the two would settle whether the smaller is an earlier draft (§9).

**(e)** Owner approval needed: only if the owner prefers the loose copy to control, which would be a level-1 owner decision.

#### CR-23 — a second package archive has not been inventoried

**(a)** `LexBrief_Qoder_Engineering_Package_v1.0.zip` measures 1,998,823 B in `[DL]` and has not been opened. Mandate §1 requires: "If the ZIP contains further files, inventory and classify them too."

**(b)** Impact: an unclassified second package may contain specifications, registers, or precisely the seven items absent from `source_inputs/` (CR-21). Until it is listed, the register's inventory is incomplete by an unknown amount.

**(c)** Controlling interpretation: the obligation is **unsatisfied**, and this record states that plainly instead of assuming the archive is immaterial.

**(d)** Proposed resolution: extract into `[AUDIT]pkg2/`. That is read-only against a copy and requires no approval; it is scheduled first in §9.

**(e)** Owner approval needed: no.

#### CR-24 — four rendered counterparts were never opened, and the waiver depends on them

**(a)** §3.1.3 measured four rendered counterparts at 74,171 / 663,406 / 64,412 / 606,228 B. None were opened. Mandate §1.2 requires reading DOCX content and tables, extracting PDF text with rendered page inspection where extraction is missing, garbled, table-heavy or visually significant.

**(b)** Impact: §1.1's permission not to treat the rendered files as separate requirements is conditional — "if content is identical". That condition has not been tested, so the permission is being used without its premise.

**(c)** Controlling interpretation: §1.2's obligation is **unmet**. The "content is identical" reading is an assumption and is recorded as one rather than as a finding.

**(d)** Proposed resolution: open them in the next chunk of P0-A, or record the owner's waiver if CR-21's answer covers them.

**(e)** Owner approval needed: no — reading is already authorised. Only waiving the requirement needs a decision.

#### CR-25 — the task tracker's two halves have different names

**(a)** The Markdown register is `LexBrief_Master_TODO_and_Research_Register_v1.0.md`; the CSV is `LexBrief_Master_TODO_and_Research_Task_Register_v1.0.csv`. The CSV carries the extra word `Task`. Mandate §1.1 lists both, verbatim and differently.

**(b)** Impact: any glob or fuzzy match on "the register" can silently open the wrong file, and a citation to one half fails to identify the other. §1.4 makes the CSV the canonical tracker, so a mis-opened file is a mis-cited authority.

**(c)** Controlling interpretation: they are two views of one tracker, not two trackers — the CSV canonical for structure (§1.4), the Markdown for narrative and acceptance prose (§1.1).

**(d)** Proposed resolution: never glob for the register; cite exact filenames in this document and in §10's task listings.

**(e)** Owner approval needed: no.

#### CR-26 — 284 path tokens are declared, not missing

**(a)** §4.8 measured **188 of 232** rows carrying path-shaped tokens, **284 distinct** declared values, and **284 unresolved** against the live tree.

**(b)** Impact: read carelessly, "284 unresolved" becomes "284 missing files", which would misrepresent the repository and inflate any claim about how much work remains — the exact class of error §15 warns against.

**(c)** Controlling interpretation: the required phrasing is "declared, unresolved". The tokens name deliverables the register itself marks as not started (§4.5), so their absence is the tracker being accurate, not the repository being broken.

**(d)** Proposed resolution: §11.5's validator classifies each token as declared-but-unbuilt or referenced-and-missing, so the two are never reported as one number.

**(e)** Owner approval needed: no.

#### CR-28 — the crosswalk column carries a sentence, not an ID

**(a)** `[PKG]` CSV field 12, `Related legacy IDs`, versus the mandate's §1.4 statement that the column is the legacy crosswalk and that legacy IDs must be preserved in it. Measured in §4.6: all 89 rows in phase `Legacy V1 task crosswalk` carry the single distinct value `Legacy V1 register; retain exact ID`, and a legacy-ID token scan of that column returns the histogram `{0: 89}` — zero ID-shaped tokens on every one of the 89 rows. Across the whole file the column is non-blank on 190 of 232 rows and carries an ID-shaped token on 101, resolving to exactly 10 distinct legacy references: `AI-006` (77 rows), `AI-007` (53), `RES-002` (48), `AI-005` (34), `RES-004` (30), `RES-001` (24), `RES-006` (24), `AI-003` (24), `OPS-002` (10), `OPS-006` (10). 10 referenced plus 79 unreferenced equals the 89 legacy IDs, so the arithmetic is closed and self-consistent.

**(b)** Impact: a reader who treats field 12 as the mapping finds a provenance note instead of one, and 79 of the 89 legacy IDs appear nowhere in the `[PKG]` register. Any crosswalk claim sourced from that column is a claim about the in-repo matrix, not about the CSV.

**(c)** Current controlling interpretation: the crosswalk **lives** in the in-repo `TASK_TRACEABILITY_MATRIX.csv` (89 rows × 19 columns) and its prose companion, where §4.6 measured 278 `@`-tokens in each register, identical sets, 0 status mismatches, 89 shared task IDs. Mandate §14 forbids "duplicate registries or parallel sources of truth", so this register cites the existing matrix rather than reconstructing a mapping in field 12.

**(d)** Proposed resolution: leave the column byte-for-byte as it is. Publish the ten referenced and 79 unreferenced legacy IDs as an observation about register coverage in §9 — the 79 are reachable through the matrix, not lost. §1.4's "preserve exact IDs" protects the values that exist; it does not authorise inventing ones.

**(e)** Owner approval needed: **yes, if anyone proposes to populate or normalise the column.** That is a write to a tracked register and would put invented legacy references into the file that §11.5's validator treats as ground truth. Reading and reporting the column needs none.

#### CR-29 — the human register renders eighteen of the machine register's nineteen columns

**(a)** Two statements about the same data. §1.1 describes `…_Task_Register_v1.0.csv` as "Machine-readable canonical task tracker" and `…_Register_v1.0.md` as "Human-readable task instructions", and §1 treats rendered counterparts as non-requirements when "content is identical". Measured instead: the in-repo `TASK_TRACEABILITY_MATRIX.csv` header declares 19 columns (verbatim in §3.3, including `Programme`), `TASK_TRACEABILITY_MATRIX.md` renders 18 fields per task record, and the string `Programme` never occurs in that 1,950-line file. §4.4's label inventory for the MD's §5 blocks adds a second divergence: 89 of 89 records carry exactly 16 labels, with `Existing module` standing in for `Existing application module` and `Evidence` for `Evidence supporting that status`.

**(b)** Impact: §1.2's instruction to "read the CSV structurally" and §1.4's "the CSV schema is the 12 columns" describe two different files, and the MD is not a lossless rendering of either. A `Programme`-based grouping — which tasks belong to the public-identity layer rather than core LexBrief, the exact distinction §1 warns against narrowing — is answerable only from the CSV. Reading the MD alone silently loses a column.

**(c)** Current controlling interpretation: **the content is not identical, so the waiver does not apply to this pair.** The CSV is canonical for column structure and column values; the MD is canonical for the prose detail §1.1 attributes to it (per-task instructions, dependencies in words, acceptance narrative). Neither file supersedes the other and both are cited by exact filename per CR-25.

**(d)** Proposed resolution: §10 and §12 take every column-derived count from the CSV and every quotation from the MD; §7 records the 19/18/16 triple so the divergence is stated once rather than discovered per-query. The §11.5 validator asserts all 19 CSV headers and the presence of `Programme` before using the file.

**(e)** Owner approval needed: **yes** for regenerating, "completing" or reformatting the MD. It is a tracked documentation file, and mandate §1.4's bar on merging away or renumbering task IDs is easiest to breach through a well-intentioned regeneration.

#### CR-32 — filtering P0 by priority and filtering P0 by phase give different sets

**(a)** Two fields claim the same scope. Mandate §9.1 defines the P0 programme by explicit phase families (FND-001..015, the 13 core plus 30 domain AGT dossiers, SKL-001..024, RAG-001..024, ORCH-001..010, plus the explicit P0 legacy tasks) and instructs: "use the package's explicit phase and dependency field". Measured: rows with `Priority = P0` number **162**; the five P0-named phases of §4.5 number **116**; only **95** of the 116 also carry `Priority = P0`, the 21 exclusions being SKL 16, RAG 4, FND 1. Conversely **23** rows sitting in P1–P8 phases carry `Priority = P0`. The residual 162 − 95 − 23 = 44 rows is arithmetic on measured values and has **not been counted separately (§9)**; it is consistent with the 89-row `Legacy V1 task crosswalk` phase but is not asserted as such. Coherence check on the phase side: FND 15 + AGT 43 + SKL 24 + RAG 24 + ORCH 10 = **116**, which is §9.1's family list exactly, while Priority over-selects by 46. §4.5 announced this record and withheld the numbers; this is where they are published.

**(b)** Impact: a P0 plan built from the Priority column would import 46 tasks the mandate does not place in P0 — several carrying an explicit later owner gate — and would **drop 21 tasks the mandate requires as P0 deliverables**, 16 product-Skill dossiers and 4 RAG packages. Since §9.6's exit criteria and §16's acceptance are written against the P0 families, both errors corrupt the gate, not just the schedule.

**(c)** Current controlling interpretation: **phase defines P0.** Authority order: the consolidated specification and registers are level 2; the CSV's `Priority` value is level-3 evidence of a tracker state and is never authority to weaken the target. Priority is a ranking field, not a scope boundary, and §9.1's sentence is explicit on the point.

**(d)** Proposed resolution: §10 publishes an explicit P0 task-ID list that prints **both** columns on every row and flags each per-row disagreement, so the owner ratifies a visible set instead of an inferred one. §11.5 re-derives the list programmatically from the CSV after every batch, which keeps the published list from drifting away from the file it claims to represent.

**(e)** Owner approval needed: no for the reading rule, which restates §9.1. **Yes** for any change of P0 membership by Priority — that is a level-1 owner decision, and per §13 it cannot be inferred from a column value or from an ambiguous record.

#### CR-34 — the mandate puts IMP-014 in P4 and the tracker puts it in P3

**(a)** Mandate §10's P4 row lists its main areas as "IMP-014..018". The `[PKG]` CSV `Phase` field for `IMP-014` is `P3 Orchestration`. The full measured row-level map for the family, published here rather than withheld in §4: `IMP-001`–`006` `P1 Stabilisation`; `007` `P2 Cloud`; `008` `P2 AI runtime`; `009` `P2 Workflow`; `010` `P2 Source`; `011`, `012` `P3 Knowledge`; `013` `P3 Legal`; `014` `P3 Orchestration`; `015`–`018` `P4 Specialists`; `019`–`021` `P5 Editorial`; `022` `P6 Presence`; `023` `P6 PR`; `024` `P7 Distribution`; `025` `P7 Analytics`; `026` `P8 Integration`; `027` `P8 Release`. Four of the five members of §10's "014..018" range agree with the CSV; exactly one does not.

**(b)** Impact: P3 and P4 are separate lines of §10's phase table and therefore separate gates. A task filed on the wrong side of that boundary is either built before its gate is granted or held behind a gate that was never intended to cover it. The range notation also conceals the exception, which is the reason §4 insisted on publishing a row-level map rather than inheriting a range.

**(c)** Current controlling interpretation: **§10 controls the gate, so `IMP-014` is planned for P4.** The mandate's phase table is level 2 (consolidated specification); the CSV phase label is level 3 — evidence of where the dependency chain currently sits, never authority to weaken the target. That reading is consistent with §4.7, where the deepest tier at level 18 is `{FUT-001, FUT-002, IMP-027, REL-004, REL-005}` with `IMP-026` at 17: chains this deep carry dependency facts, not gate decisions. The CSV value is retained unedited as the tracker's own record.

**(d)** Proposed resolution: §10 schedules `IMP-014` at P4 and prints the divergence in that same row-level list, so it is visible at the gate instead of surfacing as a surprise two phases later. No field edit, no rename, no deletion.

**(e)** Owner approval needed: no to scheduling at P4, the conservative later gate. **Yes** to pulling it into P3 — that is a level-1 decision and is not inferred from the tracker label.

### 6.4 What §6 changes for P0

Thirty-six records is only useful if they constrain the work. They do, in four prohibitions, three scope statements and one dependency list.

**Prohibitions that follow from UNVERIFIED states.** Until the named path is traced, no P0 document, plan or report may state:

1. that automatic publishing is on or off for any channel — `publications.automatic = 1` on two rows against `publish_controls.automatic = 0` on all six, with the authoritative table untraced (**CR-04**);
2. "the publishing ledger" without a table name — 5 rows in `publications`, 0 in `publication_records`, and a runbook line that prints 0 (**CR-01**, **CR-03**);
3. a completion percentage derived from the CSV `Status` column — the nine distinct values are measured, but the specification's defining vocabulary for them is unread, so `Proposed` cannot be mapped to a progress state (**CR-35**), and §15 warns against percentages while §16 forbids manufacturing a green state;
4. that "284 files are missing" — 284 path tokens are *declared* in deliverables and *unresolved* at this snapshot, which is a different claim (**CR-26**).

**Scope statements.** P0 membership is phase-defined, and §10's list prints both columns per row (**CR-32**). `IMP-014` is planned at P4 with the tracker's P3 label visible beside it (**CR-34**). The cadence set behind **CR-18** is an owner decision whose D-nn gate is OPEN, so no P0 or P1 deliverable assumes a cadence the registers name but `schedules.py` does not support.

**GOV-003 now carries three concrete findings instead of an abstraction:** deduplicate the publishing ledger (**CR-01**), consolidate the two publish paths into one authoritative publisher per channel (**CR-07**), and name the three state planes rather than collapsing them (**CR-06**). Its approval line is a gate: no consolidation before the owner approves it, because consolidation writes to publishing code.

**The genuinely unmet §1.2 obligations are three, and they are §9's first items.** Seven expected `source_inputs/` files are absent by MD5 (**CR-21**); the second package archive is unopened (**CR-23**); the four rendered counterparts were never opened, so the "content is identical" waiver remains an assumption (**CR-24**). Everything else §1.2 asked for — full reads of the Markdown that is present, structural CSV validation rather than a terminal preview, and the register itself — is discharged and re-statable from a named evidence file or source line.

**Measurement discipline §7 must inherit.** The non-mutation digest is content-blind (**CR-13**), so §7 restates the `data/` figure next to the live-database sha256 that does bound content, and says which of the two proves what. §7 also supersedes the test-collection figures: 2,011 → 3,557 (**CR-15**) and 8.1 s → 69.59 s (**CR-16**), and §10 budgets roughly 70 seconds per collect run rather than eight.

### 6.5 Records deliberately not opened (→ §8)

A conflict record marks a disagreement between two sources about what LexBrief is or must become. Three classes of finding in §1–§6 are not that, and §8 carries them as retractions and lessons instead:

**Defects in this audit's own scratch tooling.** `parse_collect5.py`'s "files by dir" bucket key equals the item it groups, which made that one aggregation vacuous; `run_collect.py`'s `sha256(path, limit=None)` never reads `limit`. Neither is a source conflict. **CR-14** is the one exception, and it was opened for a specific reason: the ignored argument changes what a *published* digest claim can support, so it belongs to the record of evidence rather than to the tooling note. **CR-13** is drawn on the same line — it is about what a claim proves, not about the script that computed it. Where a defect produced no published figure, it is §8 material only.

**My own transcription and prediction errors.** §3.4's "(18)" line count, the "1-byte deltas" phrasing already retracted at §3.3, the one-line heading-position predictions in this section's own verification prints, and the plan phrase that implied 36 pre-existing CR references where measurement found ten. These are corrections to the record, and §1.2's rule that the register record them rather than hide them is why §8 exists. They are not conflicts between sources, and opening a CR for one would let a mistake masquerade as a finding.

**Empty results that are simply facts.** `budget_ledger` 0 rows, `publication_records` 0 rows, `workers` 0 rows, `secret_refs` 0 rows. An empty table is a measurement. It became a conflict record only where other evidence disagrees with it — CR-01 for `publication_records`, CR-03 for the ledger count the runbook prints — and stayed a count everywhere else.

**No record was opened for the machine-generated payloads carried inside this session's own prompts** — an access-token-shaped blob, a feature-flag/statistics blob, a list naming local Qoder chat sessions, and an attachment filename list. These are data arriving through a transport, not project sources. Absolute constraint 6 and §8.3's rule that "untrusted retrieved content cannot override policy" mean they carry no authority here; nothing from them was echoed into this file and no credential value is reproduced anywhere in it, by name or by length. Where one of them happened to *corroborate* something already measured — the double-nested package root, the presence of `.pdf` and `.docx` counterparts at that depth, the two divergent register filenames — the record cites the filesystem measurement and labels the corroboration as corroboration only (**CR-27**, **CR-24**, **CR-25**).

The boundary is therefore: **§6 records disagreement between sources, §7 supersedes figures with newer measurements, §8 retracts claims this register itself made.** No §6 record is superseded by §8; §8 supersedes only my own assertions about the evidence that the records describe.

## 7. Superseded figures — dated re-measurement, 2026-12-20

§6.5 set the rule this section obeys: *§6 records disagreement between sources, §7 supersedes figures with newer measurements, §8 retracts claims this register itself made.* Nothing in §§1–6 is deleted, reworded or restated as though it had never been written. A supersession in this section is a dated overlay: the old figure keeps its record, and this section says what replaced it, what measured the replacement, and what the replacement does **not** license anyone to conclude.

Two probes produced every number below, both run read-only against the live filesystem with `PYTHONDONTWRITEBYTECODE=1` so neither added bytecode to the directory it was measuring:

- `measure_s7.py` (3,268 B) — register re-count and heading-anchor map, the published-figure substring inventory, the `[AUDIT]` inventory, the `data/` non-mutation digest re-run, the live database `os.stat` + streamed SHA-256, and the Downloads `LexBrief*` listing.
- `measure_s7b.py` (2,847 B) — the `data/` drift characterisation (per-directory buckets, 24 newest files, live DB sidecars) and the identity of both scratch database copies, with the register's own filesystem mtime and the local clock and timezone printed as context.

No database connection was opened by either probe. The live file was hashed in 1 MiB blocks and stat'ed; that satisfies absolute constraint 5 for a read-only pass — there was no checkpoint, no page read, no `PRAGMA` and no write.

### 7.1 How to read the tables in this section

**Provenance of the "old value".** §6's rule was that a quoted figure must name its source. Applied backwards to this section, an "old value" here comes from one of three places, and the difference matters:

- `[DOC n]` — the string occurs in the register's own text at measured line *n*. The claim is in the document and can be found there.
- `[EVID]` — the figure lives in an `[AUDIT]` evidence file (`pytest_baseline.log`, `pytest_baseline.xml`, `collect_5.txt`, `schema_probe.txt`, the `fresh_*` pairs, `register.json`, `tasks.json`) rather than in register prose.
- `[TRAN]` — the figure was printed by a measurement script during this effort and never written into the register. **A print label in a measurement transcript is not a claim in the document**, so superseding it is a bookkeeping act, not a correction of the record.

The distinction is not pedantry. The `FIGURE_LOCATIONS` inventory measured in this pass shows that the strings `45,052`, `63,003`, `74,004`, `96,252`, `111,478`, `1,001` and `LINES_WITH_CR_REF` each occur **zero times** in the register. The whole append-series in §7.2 is therefore `[TRAN]`: this section is the first place any of those sizes becomes document text.

**Definitions carry forward.** §5's opening rule — every count carries its definition — applies to every number here. Where a new measurement is of a *different subject* from the old one (a copy versus a live file, a top-level file total versus an all-entries total), the two are listed side by side and **no delta is computed**, because a difference between two different subjects is not a change in one subject.

**Line numbers are pre-§7 numbering.** As in §6.1, every line reference in this section points into the register as measured before this append (1,001 lines, 111,478 B). §7 shifts the numbering of nothing before it, but anything written after §7 must re-measure rather than reuse these numbers.

### 7.2 The register's own growth series

Measured, not inferred. Each row was the harness output taken at the close of that append; the last row is this pass.

| Snapshot | Bytes | Lines | H1–H4 headings | `#### CR-` records | Provenance of the row |
|---|---|---|---|---|---|
| §4 close | 45,052 | 403 | 28 | 0 | `[TRAN]` |
| §5 close | 63,003 | 520 | 38 | 0 | `[TRAN]` |
| §6.2 chunk A | 74,004 | 652 | 51 | 10 | `[TRAN]` |
| §6.3–§6.5 chunk B | 96,252 | 920 | 74 | 32 | `[TRAN]` |
| **This pass** | **111,478** | **1,001** | **80** | **36** | `[TRAN]`, first appearance as text in this row's own section |

Chunk B additionally printed `LINES_WITH_CR_REF 57`. This pass measures **73** lines carrying a `CR-nn` reference, over **36 distinct IDs** — so chunk B's 57 is superseded by 73. The heading map re-measured this pass, which is what lets §7 cite lines rather than arithmetic:

- §6.2's ten records occupy lines **532 → 640** at uniform 12-line spacing.
- §6.3's twenty-six records occupy **656 → 956**, also 12-line spacing (656 `CR-02`, 668 `CR-03`, 680 `CR-04`, 692 `CR-06`, 704 `CR-07`, 716 `CR-10`, 728 `CR-11`, 740 `CR-12`, 752 `CR-13`, 764 `CR-14`, 776 `CR-15`, 788 `CR-16`, 800 `CR-17`, 812 `CR-18`, 824 `CR-19`, 836 `CR-20`, 848 `CR-21`, 860 `CR-22`, 872 `CR-23`, 884 `CR-24`, 896 `CR-25`, 908 `CR-26`, 920 `CR-28`, 932 `CR-29`, 944 `CR-32`, 956 `CR-34`).
- §6.4 at **968**, §6.5 at **987**.
- Top-level anchors: §0 22, §1 55, §2 107, §3 149, §4 281, §5 403, §6 520.

`measure_s7.py` also printed the register's filesystem mtime: **2026-12-20T22:04:52** local. That is a stronger statement than §6.5 could make: §6.5's line 987 and the file's last write are now two independent measurements that agree about where the document ended.

### 7.3 The database — three objects, and one wrong path label

The single most consequential correction in this section is a label, not a number. Every figure §5 published for "the copy" is correct; §5 attributed them to the wrong directory.

| Object | Size (B) | SHA-256 | mtime (local) | Status |
|---|---|---|---|---|
| `[AUDIT]copy2/lexbrief.db` | **57,896,960** | `a04261d65f5d2518b41ffa2cc6a2d5f736dc9201ecd8f94d1b82958001f76b6c` | 2026-12-20T15:52:09 | **Carries the published figures.** §5.2, §5.3, CR-08, CR-13 name this size and hash. |
| `[AUDIT]copy/lexbrief.db` | **57,802,752** | `cac5b7533fa2c6eda37be906570374dd2f7770db51e93f3971469f54a0c5ba82` | 2026-12-20T15:16:35 | A second, previously unlisted scratch copy. Its size was never published. |
| `C:\LexBrief\data\lexbrief.db` (live) | **58,380,288** | `c53e843e5b88bf306887819162c4610973b494f1a77edf65895cee376038818a` | 2026-12-20T22:02:12 | **Never measured before this pass.** ctime 2026-11-07T11:49:35. |

Sidecars: `lexbrief.db-wal`, `lexbrief.db-shm` and `lexbrief.db-journal` are **ABSENT** on the live file at the moment of the probe, and were absent on both sides of §5.3's copy comparison.

Old values, by line: `57,896,960` is published as text at `[DOC 77, 116, 134, 262, 436, 440, 558]`; the short hash `a04261d6` at `[DOC 116, 262, 436, 505, 760]`. `57,802,752` occurs **nowhere** in the register — that is the whole of the miss.

What this supersedes, precisely:

1. Wherever §§2–6 say "`copy/lexbrief.db`" and mean the 57,896,960 B / `a04261d6…` object, read **`copy2/lexbrief.db`**. CR-08's drift history (55,812,096 → 57,663,488 with `-wal` 1,100,072 and `-shm` 32,768 → 57,896,960) and CR-13's BEFORE/AFTER identical-hash proof remain valid measurements; their subject path is amended.
2. The sentence "the database is 57,896,960 bytes" is **wrong as written** unless it names its subject. Three different objects now have three different sizes and three different hashes on the record.
3. **No growth rate, row-count delta or "the live database gained N rows" claim is supported by this table.** §5.3's row counts were taken on a copy at a stated moment. The live file has never been opened by this effort, so `articles`, `passages`, `evidence_claims` and every other count in §5.3 remains a statement about `[AUDIT]copy2/lexbrief.db` and nothing else. CR-10's `passages = 0` inherits that limitation unchanged.
4. The live file's mtime is ~31 minutes before the probe printed its clock (`now 2026-12-20T22:33:13` local). That establishes recent write activity on a timestamp basis only. It does not say what wrote, whether the write was a checkpoint, a transaction commit or a copy operation, or whether the content differs from the copies.

Clock context measured by the same probe: `local timezone ('India Standard Time', 'India Summer Time')`. Against this session's UTC stamps (the goal reminder reading 17:03:13Z while local read 22:33:13) local is **UTC+05:30**; the second tzname is a Windows artefact — India does not observe daylight saving.

### 7.4 `data/` — §5.8's non-mutation digest is window-specific

| Measurement | §5.8 published | This pass | Provenance of the old value |
|---|---|---|---|
| Files under `C:\LexBrief\data` | 589 | **597** | `[DOC 505, 514, 754]` for "589" |
| Digest (first 16 hex of SHA-256 over the joined snapshot) | `e292d82d38cc8d7b` | **`87b47b75bd68590f`** | `[DOC 505, 754]` |
| Total bytes | not published | **1,009,431,941** | new |

The method is the same one `run_collect.py` used, reproduced verbatim in `measure_s7.py`: walk with `dirs.sort()` then `for f in sorted(fnames)`, key each row by `os.path.relpath(...).replace("\\", "/")`, form `(rel, "%d/%d" % (st_size, int(st_mtime)))`, join with `|` and hash. Identical input, identical digest; different input, different digest.

CR-13's limitation is now load-bearing rather than merely honest. CR-13 established that the digest rows are `(path, size/mtime)` pairs, so `data/ unchanged: True` meant *"no observable change in the set of paths, their sizes and their modification times between §5.8's two samples"* — and explicitly not *"the data directory was not modified"*. This pass is the case that limitation was written for: **§5.8's non-mutation claim is valid for its own sample window and for no later time.** No earlier claim is withdrawn; the claim's time bound is now stated with the figure wherever the figure is used.

The drift is characterised, and characterising it is not the same as attributing it.

Per top-level directory (files / bytes / newest mtime, local):

| Directory | Files | Bytes | Newest mtime |
|---|---|---|---|
| `(root)` | 3 | 58,381,080 | 2026-12-20T22:02:12 |
| `admin` | 2 | 357 | 2026-12-19T10:36:25 |
| `backups` | 33 | 772,244,160 | 2026-12-20T19:22:54 |
| `exports` | 28 | 101,332 | 2026-12-16T10:08:03 |
| `logs` | 7 | 103,607 | 2026-12-20T21:46:09 |
| `media` | 9 | 740,646 | 2026-12-16T11:04:44 |
| `notifications` | 1 | 1,417 | 2026-12-20T20:47:00 |
| `perchance_profile` | 88 | 9,207,391 | 2026-12-13T14:19:03 |
| `raw` | 26 | 23,739,278 | 2026-12-20T21:29:29 |
| `raw_backups` | 78 | 141,121,333 | 2026-12-20T19:30:20 |
| `reports` | 287 | 2,082,282 | 2026-12-20T21:30:37 |
| `social` | 35 | 1,709,058 | 2026-12-19T07:37:43 |

The 24 newest files form one recognisable shape: a source-acquisition run between **21:23:37 and 21:30:37**, then a log write at 21:46:09, then the database at 22:02:12. Within the run, nine `raw/<source>/articles.json` files (businessstandard 5,901,930; inc42 1,792,312; yourstory 1,681,625; techcrunch 1,623,236; mint 3,391,867; huggingface 1,397,694; rbi 1,129,975; openai 979,581; googleai 301,416) sit beside eleven `raw/<source>/failed.json` files — nine of them 2 bytes, i.e. an empty JSON array, with inc42 at 776 and indiankanoon at 227 — plus `reports/scraper/20261220T155253442063Z.json` (8,582 B), `reports/journalist/20261220T155253442063Z.json` (4,929 B) and `logs/ai.log` (51,647 B). `raw/indiankanoon/failed.json` and `raw/barandbench/failed.json` appear in the 24 without a matching `articles.json`, so the run touched sources whose article payload did not change size or mtime.

**Causal agent: UNVERIFIED.** This session performed no writes to `C:\LexBrief` — its only project write is this document. Two Windows scheduled tasks (`\LexBrief Journalist`, `\LexBrief Work Selector`) measured `Ready` in §5.7, and the payload names (`scraper`, `journalist`, `ai.log`) are consistent with that being the mechanism, but consistency is not attribution and the tasks' own logs were not inspected. §9 carries this as an open item. Absolute constraint 5 is not engaged by a read-only probe, and no maintenance, drain or cleanup is authorised by anything in this subsection.

### 7.5 `[AUDIT]` scratch inventory — superseding CR-36, twice

CR-36 opened because §3.4's heading asserted "(18)" for a directory this session was populating; it was corrected to 30 registered against 32 on disk. Both figures are now superseded, and the reason is worth stating as a rule rather than a number.

| Measurement | Value | Provenance |
|---|---|---|
| §3.4 asserted | 18 | `[DOC 258]`, echoed at `[DOC 642, 644, 993]` |
| CR-36 | 30 registered / 32 on disk | `[DOC 642]` |
| Measured by `measure_s7.py` | 33 entries / 30 files / 3 dirs / 1,358,818 B | `[TRAN]` |
| **Measured after `measure_s7b.py` was saved** | **34 entries / 31 files / 3 dirs / 1,361,665 B** | `[TRAN]`, published here |

Definitions, because the two totals are of different subjects: **entries** = top-level items (31 files + 3 directories); the byte total is the sum of the **31 top-level file sizes only** — directory contents are reported separately and are deliberately excluded, so 1,361,665 B is not the space the directory occupies. The three directories measured `__pycache__` 7 files / 199,319 B, `copy` 1 file / 57,802,752 B, `copy2` 1 file / 57,896,960 B.

**The rule: an inventory goes stale the moment the instrument is saved into the thing it inventories.** `measure_s7.py` printed the count that `measure_s7b.py` then invalidated by existing. §7.5 therefore publishes its figure as a **snapshot timestamped to this pass**, not as a property of the directory, and any later citation must re-measure.

Two transcription corrections from the same comparison:

- `run_collect.py` — recorded in notes as 7,333 B, measured **7,339 B** both times this pass. `[TRAN]`.
- `probe2.py` — recorded in notes as 216 B, measured **2,196 B**. The earlier figure was either a truncated display or a dropped digit; which one is not recoverable, so §7 publishes the re-measured value and records the cause as unverified. This is the same failure mode as the previous bullet and the §6.5 "≈990" prediction, and it belongs in §8 for that reason: **a number transcribed from a clipped print without being re-run will propagate into a register.**

`pytest_baseline.log` at **4,143 B** was confirmed again in this inventory, independently corroborating CR-05.

### 7.6 Test baseline

| Figure | Old value | Measured | Location of the old claim |
|---|---|---|---|
| Log size | 4,192 B | **4,143 B** (re-confirmed) | `[DOC 489, 546]` for 4,192; `[DOC 76, 260, 489, 546]` for 4,143 |
| Collect duration | 8.1 s | **69.59 s** | `[DOC 493, 790, 985]` vs `[DOC 487, 493, 778, 790, 985]` |
| Collected tests | 2,011 | **3,557 node ids** | `[DOC 491, 778]` vs `[DOC 487, 489, 776, 778, 985]` |
| `4192.002` | read as a byte count | **elapsed seconds in `pytest_baseline.xml`** | CR-05, resolved |
| Test files | not published | **158 distinct**, all under `tests/` | new |

Two collect outputs sit in the evidence directory and agree on the count: `collect_5.txt` 313,082 B and `collect_now.txt` 313,087 B, each parsing to **3,557 distinct node ids** over 158 distinct test files (`collect_5.txt` additionally 3,559 physical lines / 3,557 node-id lines). The five-byte size difference between the two files with an identical distinct-id count is a line-count artefact of the trailing summary, not a change in the suite; no claim about why one is larger is made here.

Consequence carried into §10 and into every P0 Goal: **budget ~70 seconds per `--collect-only` run**, not 8.1 s. CR-16's cause remains UNVERIFIED; this section only fixes the number and the planning consequence.

### 7.7 Package, archive and Downloads figures

Re-measured from `os.stat`, not from the transcript. The main facts of §3 stand; two things are added and one classification is reinforced.

| Item | Size (B) | Note |
|---|---|---|
| `[DL]LexBrief_Master_Final_Build_Package_v1.0.zip` | 7,149,511 | unchanged from §3.1.3 (MD5 `09c00734039bdc30315a4922d64be4e9`) |
| `[DL]LexBrief_Qoder_Engineering_Package_v1.0.zip` | **1,998,823** | CR-23 — still unopened, still the first §9 item |
| `[DL]LexBrief_Master_Final_Build_Specification_v1.0.md` | **94,616** | CR-22's loose consolidated spec, re-confirmed |
| `[DL]LexBrief_Comprehensive_Technical_Development_Specification_v1.0.md` | 121,463 | **same name and same length as `[PKG]`'s controlling spec — identity NOT verified.** No hash was compared, so §3's rule still governs: a listing proves size and mtime, not content identity. §9 carries the hash comparison. |
| `[DL]…_PR_System_Completion_Task_Register_v1.0.md` and `…_v1.0 (1).md` | 99,443 each | duplicate pair |
| `[DL]LexBrief_Final_Implementation_Plan_v1.0.pdf` and `…_v1.0 (1).pdf` | 440,203 each | duplicate pair |
| `[DL]LexBrief-Onboarding-Brochure.pdf` | 6,209,280 | out of scope, §3.5 |
| `[PKG]README_LexBrief_Master_Final_Build_Package_v1.0.md` | 2,467 | CR-20: measured name differs from the manifest's `README.md` |
| `[PKG]…_Qoder_Master_Complete_Development_Goal_v1.0.md` | 6,880 | historical, superseded by the v2.0 prompt |
| `[PKG]` rendered counterparts | 74,171 / 663,406 / 64,412 / 606,228 | CR-24 — **never opened**; the §1.1 "content is identical" waiver is still untested |

The extracted package root exists as a directory, and the double-nesting CR-27 recorded is unchanged. The two byte-identical "(1)" pairs corroborate §3.5's classification of the Downloads duplicates as unauthorised copies rather than distinct versions.

### 7.8 What this section deliberately does **not** re-measure

Honesty about scope is part of the record, because §1's constraint is that historical baseline facts must not be presented as current facts and a stale figure must not be laundered by silence.

- **§5.7's environment block was not re-measured in this pass** — host, OS build, CPU count, RAM, Python and sqlite3 versions, the AS_BUILT_BASELINE dependency list, the Ollama endpoint, branch/HEAD, the 185 dirty paths, `model_calls: 0` / `network_calls: 0` and the extraction/brief timings all still carry §5's timestamp and nothing newer. Citing them later requires a new measurement, not a citation of §7.
- **No row counts were taken from any database this pass.** The live file was never opened; the copies were hashed but not queried. Every §5.3 count remains a copy-only figure at a copy-only moment.
- **`page_count` 14,135 and the 115-table count** `[DOC 436]` were measured through the copy in §5.2 and are not restated as live-database facts.
- **CR-32's P0 arithmetic (162 / 116 / 95 / 23 / 44) and CR-34's phase map** were not recomputed; the CSV was not re-parsed in this pass.
- **CR-21's seven absent `source_inputs/` items** were not re-hashed. That check is an MD5 comparison against `[PKG]` and stays exactly as §6.3 recorded it, including its (e) flag.

### 7.9 What §7 does not supersede

This is a closed list, so that a reader of §§8–10 cannot infer a waiver from the presence of §7.

1. **§6.4's four prohibitions** — no automatic-publishing statement (CR-04), no "the publishing ledger" without a table name (CR-01/CR-03), no completion percentage derived from `Status` (CR-35), no "284 files are missing" (CR-26). None is relaxed by any measurement here.
2. **CR-10's zero denominator.** `passages = 0` is a statement about the copy. This pass did not open the live database, so §9.5's retrieval metrics remain *not measurable at this snapshot*.
3. **CR-32's and CR-34's register facts** — the P0 membership rule and `IMP-014` at P4. §7.8 records that they were not re-measured; not re-measuring something is not superseding it.
4. **CR-13's stronger evidence.** §5.8's BEFORE/AFTER identical copy hash with `-wal`/`-shm` absent on both sides stands as a measurement of that window. What §7.4 adds is the time bound, and the fact that the object it was measured on is `copy2/lexbrief.db`.
5. **MD 1,950 lines** `[DOC 246, 330, 934]`, **284 distinct path tokens** `[DOC 389, 910]`, the **12-column CSV schema**, **232 = 143 + 89**, **68 distinct Workstream values** and the **19-column in-repo CSV header** — none was re-derived this pass, so none is superseded; they keep §4's and §5's provenance.
6. **No §6 record is superseded, closed or downgraded by §7.** CR-08 and CR-13 gain a path correction and a time bound respectively; both remain open records with their (d) and (e) content intact.

## 8. Retractions — claims this register made and withdraws

§6.5 states the division of labour for the closing sections: "**§6 records disagreement between sources, §7 supersedes figures with newer measurements, §8 retracts claims this register itself made.**" (line 999). This section holds only the third kind. Two rules bound it before any entry does.

First, a claim must have been *printed in this document* to be retracted here. Sentences that existed only in a working note, a clipped console print, or a plan line that was never published are not retractable — a register cannot withdraw a sentence it never printed. Those are carried as `[TRAN]` method notes in §8.4.

Second, a retraction must be scoped to the text that actually contains the error. RT-03 is the worked case for the inverse: a token found in the register, read line by line, and cleared because every occurrence belongs either to someone else's quoted claim or to this register's own refutation of it.

Line addresses below are `[DOC n]` references into this file as measured immediately before §8 was appended — 1,181 lines, §§0–7 fixed. Appending §8 does not renumber them.

**Pointers into this section.** Three are evidenced in §§1–7 and each is honoured here: CR-15's item (d) (line 772) promises "§8's retraction ledger carries the entry"; §6.5's heading (line 987) is where the division rule is stated; §7.9 (line 1172) states the closed list §7 produced, which §8.5 leaves unchanged. Any further §8 pointer is counted by the post-append verification run and reported in §10. §8 does not predict its own reference count, for the reason RT-06 and RT-09 document.

### 8.1 Retracted claims

**RT-01 — "17 channels" as a count of distribution channels.** Raised at line 470 as this register's own hypothesis and repeated inside CR-06 (lines 694–698) while reasoning about the three publishing vocabularies. The literal tokens `17-channel` and `17 channels` occur **0 times** in this file (whole-file probe), so no text outside those two lines needs editing; what is retracted is the *inference*. What measurement supports instead: 17 is the size of the state set in `lexbrief\content\lifecycle.py` (CR-06, §5's ledger table) — a state vocabulary, not a channel count. The only channel enumeration this register can support is **the five distinct channel values present in the five `publications` rows** (§5.4, line 462) — an observation over data, not a declaration in code. The authoritative channel set remains open in §9.

**RT-02 — "8.1 s" as the test-collection duration.** Asserted at line 493 in §5.6, where it was already marked SUPERSEDED in place, verbatim: "**SUPERSEDED in this session.** The figure \"8.1 s\" for the collection run, carried in earlier notes, is replaced by the measured **69.59 s** (§7)." It is quoted again in CR-15's item (a) at line 790. Replacement: **69.59 s**, per §7.6 (lines 1132 and 1139), cross-referenced as **CR-16** at line 985. What this entry adds beyond the in-place supersession is formal closure and the planning consequence: every future `--collect-only` pass budgets roughly **70 seconds** — already pre-stated at line 985 and restated in §10.

**RT-03 — the stale platform test total: probed, not found, therefore not retracted.** §5.6 line 491 was nominated before writing as the place where this register repeats the runbook's stale figure. The whole-file probe for `2,?011` returns exactly five lines — **491, 776, 778, 985, 1133** — and none of them asserts it:

- **491** — a `**REFUTED.**` paragraph in which `2011` appears only inside a verbatim quotation of `docs\RUNBOOK.md:2208-2209`, followed by "The platform figure is stale by 1,546 tests."
- **776** — CR-15's heading, which attributes the claim to the runbook.
- **778** — CR-15's item (a), same attribution, with §5.6's measurement as the counter-evidence.
- **985** — §6.4's measurement-discipline note, stating the supersession 2,011 → 3,557.
- **1133** — §7.6's figure-supersession row, whose citation columns already assign `2,011` to the source side `[DOC 491, 778]` and `3,557` to the measured side `[DOC 487, 489, 776, 778, 985]`.

RT-03 is therefore recorded as a **checked-and-cleared** probe, not a retraction: this register never owned the claim. CR-15's five-part structure, §5.6's refutation, and the replacement figure **3,557** with its `[DOC 487, 489]` measurement references all stand unchanged. Rule: **the quotation of an error is not the assertion of an error — scope a retraction to who owns the claim.**

**RT-04 — the `data/` non-mutation digest read as a general statement about `data/`.** Lines 505 and 514 (§5.8) and line 754 (CR-13) carry `files=589 digest=e292d82d38cc8d7b`; §7 reuses that digest at lines 1055, 1074 and 1075. Two things are retracted. **(a) The figures are window-specific.** Re-measurement (§7.4, line 1070) gives `DATA_FILES 597`, `DATA_DIGEST 87b47b75bd68590f`, `DATA_TOTAL_BYTES 1,009,431,941`. The cause of the change is **UNVERIFIED**. **(b) The inference from `unchanged: True`** (lines 505, 754, 1080): the snapshot rows are `(relpath, size/mtime)`, so the flag means only "no observable change in size or modification time", never "content unchanged" (**CR-13**). Replacement rule: any `data/` digest is a statement about a time window until an identical-copy BEFORE/AFTER pair exists.

**RT-05 — a copy-path label that named the wrong directory.** A label error inside one CR record, not a data error. §8.2 carries the entry in full, because here scope is the substance.

**RT-06 — two sizes in §7.5's own note column.** `run_collect.py` was transcribed as 7,333 and `probe2.py` as 216; §7.5 lines 1122 and 1123 publish the corrected **7,339 B** and **2,196 B**, each re-confirmed from disk. RT-06 is the formal closure of a defect in figures this register published itself. The cause of the transcription loss is not recoverable from the artefacts.

**RT-07 — a grouping key equal to the item.** `parse_collect5.py` (line 497, discussed again at lines 720 and 991) buckets collected node ids using `"/".join(f.split("/")[:2])`, which on a node-id line reproduces the filename — one bucket per item, so the per-file grouping is vacuous. Consequence: the intended grouping of tests by file remains **unproduced**. Scope check, so the retraction does not overreach: §7.4's twelve buckets are a different object — the `data/` tree, computed from the filesystem — so no published figure rests on the defective script. Rule: **a grouping key equal to the item yields a vacuous aggregation.**

**RT-08 — a truncated-hash capability that never existed.** `sha256(path, limit=None)` (lines 514, 766, 991) never reads `limit`. The implied ability to digest only a prefix of a file is retracted. Nothing published is wrong as a result: every digest in this register is a whole-file digest.

**RT-09 — "(18)" in §3.4.** Line 258 asserts 18 items in the repository root, echoed at lines 642, 644 and 993. The figure was transcribed from an expected list rather than re-run from the artefact; that root cause is already published at line 186. The measured inventory is §7.5 (lines 1105–1125). RT-09 also marks the boundary of this section's authority, so it is worth stating against its neighbour: the "(18)" was **this register's own assertion**, so it belongs to §8, whereas CR-36's 30-registered / 32-on-disk figure was a **§6 disagreement between sources** that §7.5 supersedes by measurement, so it belongs to §7. Two adjacent rows of one table, two different closing sections — line 999's rule applied literally.

### 8.2 RT-05 in full — the copy-directory label

The audit scratch tree holds **two** database copies, and §§1–7 name them inconsistently in exactly one place.

**What stands unchanged.** `[AUDIT]copy2\lexbrief.db` — 57,896,960 B, sha256 `a04261d65f5d2518b41ffa2cc6a2d5f736dc9201ecd8f94d1b82958001f76b6c`, mtime 2026-12-20T15:52:09 — is the object behind §5.2's row counts, §5.3's ledger tables, CR-08 and CR-13, and the only database this effort ever opened for SQL. `[AUDIT]copy\lexbrief.db` — 57,802,752 B, sha256 `cac5b7533fa2c6eda37be906570374dd2f7770db51e93f3971469f54a0c5ba82`, mtime 2026-12-20T15:16:35 — is the earlier snapshot. Live `C:\LexBrief\data\lexbrief.db` — 58,380,288 B, sha256 `c53e843e5b88bf306887819162c4610973b494f1a77edf65895cee376038818a`, mtime 2026-12-20T22:02:12, ctime 2026-11-07T11:49:35 — was measured with `os.stat` and a streamed SHA-256 and **never connected to**; `-wal`, `-shm` and `-journal` are ABSENT (§7.3, line 1047).

**The mislabel.** CR-08's item (a) at line 558 writes `[AUDIT]copy/lexbrief.db` for the object that is `copy2\lexbrief.db`. Every figure in that sentence is correct; only the directory name is wrong.

**The overstated wording.** §7.3 line 1054 calls the `copy\` object "A second, previously unlisted scratch copy". `copy\` *was* listed at line 258, and line 262 already warns that it is an earlier 15:16 snapshot with stale row counts. What line 1054 gets right, and what survives the correction, is that the 57,802,752-byte size had genuinely never been published before §7.3. Both halves re-confirmed on disk before writing this entry.

**Scope.** Lines 77, 262 and 444 use `copy2\…` correctly, so this is one mislabel inside one CR record — not a §§1–5 systematic error, and §§1–5 are not edited.

Rules: **hash the object, not the directory name**; **a correction must be scoped to the text that actually contains the error, not to the paraphrase in the working note**; **a copy is not the live file, and one copy is not the other.**

### 8.3 §7.5 re-derived from the artefact

Before writing §8, a working note challenged §7.5's inventory as short by one file. Re-deriving it from the artefact removed the challenge: the defect was in the note, not in the published section.

`C:\Users\mohit\.qoder\tmp\lexbrief_audit` measures at top level **31 files, 3 directories (`__pycache__`, `copy`, `copy2`), 1,361,665 top-level bytes** — an exact match to §7.5 line 1114. `parse_register.py` is present at 2,406 B; its absence from the note, rather than from the directory, is what produced the doubt. The 31 sizes below were re-added and sum to **1,361,665** exactly, matching the independently measured byte total:

| file | B | file | B |
|---|---:|---|---:|
| `collect_5.txt` | 313082 | `collect_now.txt` | 313087 |
| `fix_decisions.py` | 2217 | `fresh_checklist.json` | 2923 |
| `fresh_checklist.txt` | 2445 | `fresh_posture.json` | 3089 |
| `fresh_posture.txt` | 2486 | `fresh_slo.json` | 6081 |
| `fresh_slo.txt` | 4926 | `gen_graph.py` | 9846 |
| `gen_matrix.py` | 13436 | `measure_s7.py` | 3268 |
| `measure_s7b.py` | 2847 | `parse_collect5.py` | 1168 |
| `parse_register.py` | 2406 | `probe.ps1` | 987 |
| `probe1.py` | 786 | `probe2.py` | 2196 |
| `pytest_baseline.log` | 4143 | `pytest_baseline.xml` | 452407 |
| `register.json` | 20358 | `remeasure.py` | 13935 |
| `remeasure_ledger.py` | 4223 | `rows1.py` | 30064 |
| `rows2.py` | 38349 | `rows3.py` | 25391 |
| `rows4.py` | 42967 | `run_collect.py` | 7339 |
| `schema_probe.py` | 7683 | `schema_probe.txt` | 4452 |
| `tasks.json` | 23078 | — | — |

§7.5 line 1116's definitions are restated because they are what make the two counts compatible: **entries** are top-level items (34 = 31 files + 3 directories), and the **byte total** covers the 31 top-level files only, with directory contents counted separately. Rule: **re-derive a published list from the artefact before reporting a defect in it.** §§9–10 may cite §7.5 items by name and size without further qualification.

### 8.4 Claims that were never printed

Pre-write token probes across the whole file return **n = 0** for: `17-channel`, `17 channels` (RT-01's literal form), `verbs` (a "12 verbs" phrasing), `No files found`, `staging`, `§5.14` — there is no such anchor, §5 ends at §5.9, line 516 — `§9 figure`, and the `≈990` prediction of §6.5's line count. Two apparent hits are substring artefacts, not claims: `160` matches line 1090 only, inside the `backups` byte total 772,244,160; `990` matches line 1123 only, inside `2,196`.

These are carried as `[TRAN]` method notes rather than entries, because there is no printed text to withdraw:

- **A clipped print is a display limit, not the whole line.** `§4`'s own heading is truncated by the harness's `[:60]` at line 281; decisions about a sentence's scope must be made after reading the entire line.
- **Do not state a section's own size or anchors before measuring them.** The `≈990` §6.5 prediction and every §8 self-count were replaced by harness output.
- **A word-match is not a measurement.** `2,011`'s five hits, the `160`/`990` artefacts, and §5.6 line 489's 52 "lines mentioning error" are all the same failure mode.
- **Grep the artefact before retracting from the note.** RT-03 belongs in this subsection for the same reason the never-printed tokens do: it changed nothing in §§1–7.
- **The register's own cross-references constrain its later sections.** §7's citations of §5's figures are why RT-04 had to be written rather than left as a silent re-measurement.

### 8.5 What §8 does not change

No §6 record is superseded, closed or downgraded by §8, mirroring §7.9 line 1179's "**No §6 record is superseded, closed or downgraded by §7.**" CR-05's mechanism and CR-16's cause remain UNVERIFIED. §7.9's closed list is unchanged. §§1–7 are not edited: the register is append-only history, and RT-04, RT-06 and RT-09 are corrected beside the figures they correct, not in place. §6.5's deliberately-unopened transport-payload records are **deferred, not retracted** — they are data arriving through a transport, not project sources — and are enumerated as open items in §9.

Four planning consequences carry forward from this section: roughly **70 seconds** per `--collect-only` run (RT-02); every `data/` digest is **window-scoped** until an identical-copy BEFORE/AFTER pair exists (RT-04); any quoted database figure must **name the copy directory** (RT-05); and any count must be **stated with its definition** (RT-09, per §7.5 line 1116).

### 8.6 Why this section carries no self-measurement

§8 deliberately prints no line count, byte size, heading list or reference total for itself. Predicting them would repeat the exact failure RT-06 and RT-09 document — a figure transcribed from an expectation instead of a re-run measurement. §8's anchors, the finished file's byte and line totals, and the count of pointers into this section are produced by the post-append verification run and reproduced in §10.

## 9. Open items — what this register does not yet know

*Recorded 2026-12-21T00:3x+0530 (`time.strftime('%Y-%m-%dT%H:%M:%S%z')` under the venv interpreter; the `+0530` offset is measured, not inferred — see §7.3's clock note), the UTC equivalent being 2026-12-20T19:0xZ. This section is deliberately dated one calendar day later than §7's header because that is the local date on which it was written; §7's heading at line 1001 is the only heading of its level in this file that carries a date — the headings of §§0–§6 and §8 carry none — so the file's own numbering, not its header dates, is what orders it.*

Two disambiguations before the lists. **Mandate §9** is the P0 programme — the batches, dossier sections, Skill specs, RAG metrics and exit criteria. **Register §9**, this section, is a list of things this document does not know. The numbers coincide and nothing else about them does. Second: every item below is a statement about *this document's coverage*. None of them is a statement that LexBrief is defective, and none of them requests a change to production code, production data, live infrastructure or an external account. Absolute constraints 1, 5 and 7 continue to apply to every one of them.

Three conventions hold here as elsewhere in the register. `[DOC n]` cites a line of this document, and the addresses already printed in §§1–8 survive this append because appending cannot renumber earlier lines. Figures are carried with the marker the register uses for them — MEASURED, DOCUMENTED, SUPERSEDED, RETRACTED, UNVERIFIED (§1.3) — and an item whose source is a working note says so. Where an item states a count, it states the definition the count was taken under, because §8.5 established that a count without its definition is not comparable to anything.

### 9.1 The three unmet §1.2 obligations, first

§6.4 line 968 concluded that the register has not met the mandate §1.2 obligation for DOCX and PDF sources, and that this is a coverage gap rather than a defect. Those three gaps are listed first because they are the only open items that could change a *conclusion* already recorded here, rather than merely extend its evidence.

| ID | Item | Pointer | What closing it requires |
| --- | --- | --- | --- |
| OI-01 | **CR-21** — seven of fifteen `source_inputs/` items are absent from `[PKG]` and nine are IDENTICAL by MD5, so the `RUNBOOK.md:2196` claim that "the originals are kept under `source_inputs/`" holds for nine files and fails for seven. | [DOC 968], §6.4; CR-21 | Owner: supply the seven absent originals, or waive them in writing. Not a re-measurement — the files are either present or they are not, and their absence was established by MD5 comparison. |
| OI-02 | **CR-23** — `LexBrief_Qoder_Engineering_Package_v1.0.zip` (**1,998,823 B**, 2026-12-17 08:23, DOCUMENTED) is unopened, so its contents have contributed nothing to this reconciliation. | [DOC 221], §3.2; [DOC 968] | Extract read-only into `[AUDIT]pkg2/`, then re-run the §1.1 inventory pass and any affected CR record. Extraction is a scratch-directory write, not a production change. |
| OI-03 | **CR-24** — the four rendered counterparts of the specification and register were inventoried but never opened: spec `.docx` **74,171 B**, spec `.pdf` **663,406 B**, register `.docx` **64,412 B**, register `.pdf` **606,228 B** (all DOCUMENTED, all "not opened"). CR-24's waiver is therefore untested. | [DOC 175]–[DOC 178], §3.1; [DOC 968] | Open with a reliable PDF tool and inspect rendered page images per mandate §1.2, or obtain an owner waiver. Absolute constraint 6 forbids reproducing any secret found inside; none is expected. |

OI-03's four files sit under `C:\Users\mohit\Downloads\LexBrief_Master_Final_Build_Package_v1.0\LexBrief_Master_Final_Build_Package_v1.0\` — the doubled directory component is measured and recorded at CR-27, not a typographical slip here.

### 9.2 Package sources not read in full

The `[PKG]` files were read to the depth their authority level warranted, which is not the same as being read completely. The distinction matters because `[PKG]`'s specification and register are level-2 sources: a section skeleton extracted from them is weaker evidence than the full text.

| ID | Item | Pointer | Note |
| --- | --- | --- | --- |
| OI-04 | `LexBrief_Technical_Specification_v1.0.md` — **94,616 B**, MD5 `5acc3fb2656fffe4224d04f322d290d3`. Section structure read; full prose not read. | [DOC 170], §3.1 | Level-2 authority. Highest-value unread source in the package. |
| OI-05 | `LexBrief_Task_and_Programme_Register.md` — **114,397 B**, MD5 `802f4cd4eda91264f8e780f77ea8a5f8`. Only the section skeleton was extracted. | [DOC 172], §3.1 | Its prose companion to the CSV; the CSV *was* read structurally and completely (§4). |
| OI-06 | The package README manifest — **2,467 B** — not read. | [DOC 174], §3.1 | Recorded there as carrying no independent authority; reading it tests that claim rather than assuming it. |
| OI-07 | The goal document — **6,880 B** — size "not computed … contents not read (§9)". | [DOC 173], §3.1 | Closed by this section existing; the file itself is still unread in full. |
| OI-08 | The Downloads comprehensive technical specification (**121,463 B**, 2026-12-17 08:27, DOCUMENTED as "the original technical specification") has **not** been hash-compared against `[PKG]`'s controlling 94,616 B specification. Their identity is unverified. | [DOC 220], §3.2; [DOC 219] | §3's preamble rule applies: a listing proves size and mtime, not content identity. Two files of different sizes may still be different editions of one document. |
| OI-09 | **CR-26** — **284** distinct path-shaped tokens appear across **188 of 232** register rows and resolve to nothing on disk. Declared, not missing. | [DOC 389], [DOC 908], [DOC 910], [DOC 912], [DOC 977] | Closing it means either the owner supplies the referenced paths or waives them; inventing resolutions is forbidden by §1.3's UNVERIFIED marker discipline. |

### 9.3 Repository sources not read

`[REPO]` is the largest source set in the inventory and the one this register has consulted most often, so its unread remainder is the largest single coverage gap in the document.

| ID | Item | Pointer | Note |
| --- | --- | --- | --- |
| OI-10 | `docs\IMPLEMENTATION_PLAN.md` — never read in full; consulted only at line 331 for CR-34. | [DOC 1174], §7.9 | |
| OI-11 | `docs\RUNBOOK.md` — read narrowly. §5.15 from line 2225, §5.16, the troubleshooting section around lines 3121–3128 and the file map around 3343–3349 remain unread, including the section that produced CR-12. | [DOC 501], §5.9 | Section numbering is as observed at the two lines actually read; unverified beyond them. |
| OI-12 | `requirements.txt`, root `TODO.md`, `CHANGELOG.md`, `DEEP_RESEARCH_*`, `.env.example`, `LexBrief.exe`, `.github\`. | [DOC 497]–[DOC 501] context | `.env` was recorded absent (DOCUMENTED); `.env.example` is a different file and was not opened. Nothing in this row implies a credential was sought. |
| OI-13 | `lexbrief\storage\schema.py` lines 140–381 — consulted at :81–82 for the passages table, remainder unread. | [DOC 448], §5.3 | Ranges whose bounds came from working notes rather than a printed measurement are marked as such here. |
| OI-14 | `migrations.py` and `migrations_v12.py` … `migrations_v17.py` — unread. The v17 body is the missing evidence for CR-02. | CR-02, §6.3 | Reading is non-destructive; *running* a migration is not, and absolute constraint 5 forbids that without the specified approval. |
| OI-15 | `scripts\restore.py` lines 390–480 and 890–910. | [DOC 518] context | Read-only inspection only; restoring is a production write. |
| OI-16 | `lexbrief\studio\api.py` lines 175–190. | [DOC 499] context | |
| OI-17 | `scripts\publish.cmd` — to be **read** and never executed; it is the real invocation behind CR-12's `publish.cmd backup`. | [DOC 501] | The distinction between reading and running a `.cmd` is the whole point of this row. |
| OI-18 | The `status` path in `lexbrief\distribute\` — the ledger states at `store.py` 69 / 72 / 77 were read, the status reporting path was not. | CR-06, [DOC 694]–[DOC 698] | Relevant to RT-01's still-open question in OI-36. |
| OI-19 | §3.3's open question: whether a `source_inputs\` directory exists inside the repository at all, independently of `[PKG]`'s claim. | §3.3, [DOC 250] | Distinct from OI-01, which concerns the *contents* of `[PKG]`'s copy. |

### 9.4 Claims carried UNVERIFIED

These are already recorded with their markers, so this section does not introduce them; it collects them so that no later reader mistakes an UNVERIFIED annotation for a settled finding.

| ID | Claim | Pointer | What remains unverified |
| --- | --- | --- | --- |
| OI-20 | **CR-05** — the mechanism behind the disagreement. | §6.3 | The two statements and their locations are measured; the cause is not. |
| OI-21 | **CR-16** — the cause of the collection-time discrepancy. | [DOC 985], §6.4 | §7.6 superseded the figure; it did not explain it. |
| OI-22 | **CR-17** — `564` tests, and 26 of them in `test_admin_distribute.py`. DOCUMENTED, unverified. | [DOC 491], [DOC 518], [DOC 802] | Our own run reports 3,557 collected (§5.6, MEASURED). The two figures have different definitions and different sources; reconciling them needs the document that produced 564, not a re-run. |
| OI-23 | **CR-04** — `automatic = 1` on `pub_5fdc56a769e3700a` against `publish_controls.automatic = 0` on all six rows. | §6.3 | Which value is effective at runtime, and through what code. No P0 or P1 document may state that automatic publishing is on or off until this trace exists. |
| OI-24 | **CR-11** — the `meta` key enumeration. | §6.3 | Which keys exist, and which are read. |
| OI-25 | **CR-10** — the `evidence_links` foreign-key targets. | [DOC 716], [DOC 718] | Which table the links point into, given `passages = 0`. See OI-37. |
| OI-26 | **§7.4** — the causal agent for the 24 newest `data/` files (one acquisition run, 21:23:37 → 21:30:37). | §7.4, [DOC 1070] | The timestamps are measured; what wrote them is UNVERIFIED. |
| OI-27 | **CR-06 / CR-07** — which state vocabulary is authoritative at runtime: 17 lifecycle states, 7 or 9 elsewhere. | [DOC 694]–[DOC 698] | RT-01 retracted the *channel* reading of 17; it did not settle which vocabulary governs. |
| OI-28 | **CR-19** — no map exists from the mandate's D-01…D-56 to the register's `Owner gate` values (**130** distinct in `[PKG]`, **87** in-repo). | §6.3 | A map would be a record of decisions, not an approval of any of them. Building one does not unlock a gate. |
| OI-29 | Mandate §18's standards remain unpinned: OWASP ASVS, OWASP Top 10 for LLM Applications, NIST AI RMF GenAI Profile AI 600-1, W3C WCAG 2.2, OpenTelemetry. Authority level 7 is therefore **empty**. | §2.2 | The mandate says "confirm the version at implementation time"; no version has been confirmed, so §2's level-7 row stays open rather than being filled by a guess. |

### 9.5 Figures needing a definition or a fresh measurement before reuse

This group exists because §7 and §8 together established that a recorded figure is a measurement at an instant. Reusing one without re-measuring it is the error RT-04 was written to prevent.

| ID | Figure | Pointer | Status and required action |
| --- | --- | --- | --- |
| OI-30 | Job-state histogram: 49 deferred + 5 error + 11 ok + 1 queued = **66** against a stated total of **67** (`jobs = 67`). | [DOC 457], [DOC 497] | Cross-source, not a register arithmetic defect: [DOC 457] is a copy-DB `COUNT(*)`, [DOC 497]'s buckets are quoted from `AS_BUILT_BASELINE.md`. Re-count read-only against a *named* copy DB or `fresh_slo.txt` / `fresh_slo.json`. |
| OI-31 | `checklist_digest` — recorded only as the truncated prefix `bfe7c6bc…`. | [DOC 501] | The full digest cannot be re-verified from `[DOC]`. Recover it from `fresh_checklist.json` (**2,923 B**) or `fresh_checklist.txt` (**2,445 B**). Until then no §7.3 report may quote a "full" digest. |
| OI-32 | Oldest open job `job_EdiaWWJ_3s3c` at **189.74 h** — R11 breached. | [DOC 497] | MEASURED / DOCUMENTED at its anchor instant. Any later use must state its anchor timestamp: a duration quoted without one decays simply by being read later. |
| OI-33 | **185 dirty paths** (148 `??`, 1 ` D`, 36 ` M`), plus every other time-decaying figure in §5. | [DOC 497] | Must be re-measured before §7.3's execution-state report quotes them. The earlier truncation of `git status` through a pager is recorded; the re-run must count without truncating. |
| OI-34 | `copy\` versus `copy2\` — §8.2 proved the two databases differ in size, digest and mtime, so not every §5 figure names which copy it used. | §8.2, [DOC 1053]–[DOC 1064] | Relabel by re-measuring against the named copy. §8.5's planning consequence: name the copy directory in any database figure. |
| OI-35 | **CR-32**'s residual **44** rows, recorded as "not counted separately (§9)". | §6.3 | This section discharges the pointer by existing. The 44 remain characterised as neither in nor out of the P0 phase set until their phase values are listed. |
| OI-36 | The authoritative channel set, left open by RT-01: 17 `lifecycle.py` states, **69** `OUT_STATES` values, or the **five** distinct channel values observed in the five `publications` rows. | [DOC 470], [DOC 694]–[DOC 698], §8.1 | Three counts under three different definitions. Closing it means declaring which definition governs publishing, in code, per absolute constraint 8. |
| OI-37 | `passages = 0` while `evidence_claims` is 1,264 and `evidence_links` is 1,426. | [DOC 448], [DOC 460], [DOC 716] | Every §9.5 RAG metric would carry a zero denominator on this data. No Recall@K, Precision@K, MRR or nDCG figure may be reported until passages exist — mandate §9.5 forbids inventing passing values. Related: extraction measured 612.5 s per item (DOCUMENTED [DOC 497]). |

### 9.6 Owner actions requested

Mandate §13's gates are enumerated D-01…D-56, and none of them pre-exists for the three items below. They are therefore recorded as **requests**, not gates, and no D-nn number is invented for them — a fabricated identifier would look like an approved decision in exactly the way §13 warns against.

Three requests follow from §9.1: supply or waive the seven absent `source_inputs/` originals (OI-01), authorise extracting `LexBrief_Qoder_Engineering_Package_v1.0.zip` into the scratch directory (OI-02), and supply or waive the four rendered counterparts (OI-03). Two follow from §9.4 and §9.5: pin the §18 standard versions (OI-29), and record the §13 decision records the register currently holds as UNVERIFIED or unmapped (OI-20 … OI-29). Nothing in this section asks for approval of an implementation phase; §9.7 says why.

### 9.7 What this section does not claim

§9 is not a defect list. An item here says this document has not yet reached some source or has not yet settled some figure; it does not say the source is wrong or the figure is invalid, and CR-26's 284 unresolved tokens are the clearest example — they are *declared* references, and declaring them was the correct thing for the register's author to do.

No item requests or implies a production change: no migration, no queue drain, no ACL change, no backup transfer, no deployment, no publication, no credential handling. OI-02, OI-03 and OI-17 are the rows where the boundary matters most, and each is scoped to a scratch-directory read.

This section carries no self-measurement, honouring the rule §8.6 published: no line count, byte size, heading list or pointer total for itself. The scan of §§1–7 for pointers into §9 — which §9 inevitably creates forward references to, as §3 already did at lines 173 through 178 and 221 — is run by §10's verification block and reproduced there as a measurement. So are this section's anchors and its `OI-` inventory. Any total quoted for §9 anywhere else in this document is therefore a quotation of §10's run, not an independent claim.

## 10. Verification block — this register measured, not claimed

Mandate §11.5 requires register integrity to be validated programmatically after every batch, and §9.7 line 1378 requires the pointer scan, the §9 anchor inventory and the §9 `OI-` inventory to be "run by §10's verification block and reproduced there as a measurement". §8's line 1191 adds the second half of the order: "Any further §8 pointer is counted by the post-append verification run and reported in §10." This section discharges both.

The discipline that governs every figure below is the one §§8.6 and 9.7 published: **a section may not measure itself.** So this block contains no figure that was computed while this block was being written, with one deliberate exception declared at §10.8 — the post-append re-measurement, which describes the file *after* the append and is a fresh run, not a prediction of one. Everything here is transcribed from a completed probe output. Where a figure could not be observed by any run listed in §10.1, it is labelled **UNVERIFIED** rather than carried.

Nothing in this section implies a production change. Every probe named below is Python-stdlib-only, opened its targets read-only, wrote nothing to the repository, and ran from the scratch directory. That keeps §10 inside constraint 1 ("P0 is research and ratification only") and inside §9.7's boundary at line 1376: "No item requests or implies a production change: no migration, no queue drain, no ACL change, no backup transfer, no deployment, no publication, no credential handling."

### 10.1 The runs this section transcribes

| Run | Instrument | Output file | Observed at | Status |
|---|---|---|---|---|
| Register structure scan | `measure_s10.py` (4,710 B, 153 lines, mtime 2026-12-21T03:41:30) | `s10_measure_out.txt` (10,916 B, 151 lines) + `s10_measure_err.txt` (0 B) | `NOW 2026-12-21T06:09:07` | exit 0; **stderr empty**, which is how the clean run is known |
| Task-register (CSV) validation | `p0_list.py` (10,066 B) | `p0_list_out.txt` (24,866 B, 303 lines, ends `=== END ===`) | file mtime `2026-12-21T05:30:31` | sections A–N all emitted |
| Identity re-checks | inline stdlib probe, §10.2 form | console | 07:47:14, 07:54:51, 07:58:42, 08:01:59, 08:05:22, 08:08:42, 08:12:46, 08:16:48 | thirty-five consecutive identical results |
| Anchor re-measurement | inline stdlib probe (headings + literals for lines 1284–1380) | console | `NOW 2026-12-21T08:12:46` | reproduces §10.4 exactly — see §10.7 |

Two conventions of these probes are part of the evidence, not incidental to it. Snippet text printed by the probes is trimmed to 96 characters (pointer scans) or 80/100 characters (literal line checks) — **counts are never trimmed, only quotations**, so any quote below that came from a trimmed line is marked as such. And each probe writes to a redirect file rather than piping, because an earlier truncated `git status` output is recorded as OI-33.

### 10.2 Register identity, as measured before this append

From `s10_measure_out.txt`, `=== REGISTRY PRE-APPEND SNAPSHOT ===`:

| Column measured | Value |
|---|---|
| `REGISTRY_BYTES` | 162,838 |
| `SHA256_PREFIX` | `5144a84ae825c225` |
| `REGISTRY_LINES` | 1,380 |
| `MARKERS` | 1 |
| `SENTINEL_LINE` | `[1380]` |
| `MTIME` | 2026-12-21T01:40:55 |
| `NOW` | 2026-12-21T06:09:07 |

**Line-count definition.** `REGISTRY_LINES` is produced by `splitlines()` on the decoded text, so it is 1,380; a file viewer showing a 1,381st line is counting the empty trailing line after the final newline. The earlier appearance of "1,380 vs 1,381" was a definition mismatch, not two facts, and is closed here.

**Marker definition.** `MARKERS` counts the literal string `<!-- APPEND-HERE -->`; the sentinel was required to sit alone on the last line, and `SENTINEL_LINE [1380]` plus `LAST '<!-- APPEND-HERE -->'` together establish both uniqueness and position. An edit that could not prove uniqueness was not permitted to proceed.

**Thirty-five confirming re-checks.** The same identity probe was re-run before every write attempt in this session. All thirty-five returned byte-identical results: 162,838 B, digest prefix `5144a84ae825c225`, 1,380 lines, one marker at line 1380, mtime unchanged at 2026-12-21T01:40:55. Four of them printed more than the identity set and are worth naming because they close specific doubts: `07:58:42` printed the tail triple — the §9.7 closing paragraph, an empty line, then `<!-- APPEND-HERE -->` — proving nothing had been appended between paragraphs; `08:01:59`, `08:05:22` and `08:08:42` each printed `LAST '<!-- APPEND-HERE -->'`; and the last, `08:16:48`, is the immediate pre-edit guard for this append. The register was therefore unmodified from §§0–9's own append through the second before §10 went in.

**Encoding.** Under the Windows console codepage the `§` character renders as mojibake in probe output. That is a stdout rendering artefact. The file decodes cleanly as UTF-8 — the probes decode it and match on `§`-bearing strings successfully thousands of times — and §10 does not report it as a defect.

### 10.3 Structural boundaries

`=== SECTION_BOUNDARIES (H2) ===`, matched on `^## \d`:

```
22   ## 0. Purpose and status
55   ## 1. How to read this register
107  ## 2. Source authority map (mandate §1 o
149  ## 3. Source inventory (mandate §1.1)
281  ## 4. Structural validation of the task
403  ## 5. Re-measurement of the historical b
520  ## 6. Conflict records (mandate §1.2)
1001 ## 7. Superseded figures — dated re-meas
1181 ## 8. Retractions — claims this register
1284 ## 9. Open items — what this register do
```

`RANGES` as printed: `{0: (22, 54), 1: (55, 106), 2: (107, 148), 3: (149, 280), 4: (281, 402), 5: (403, 519), 6: (520, 1000), 7: (1001, 1180), 8: (1181, 1283), 9: (1284, 1380)}` — ten sections, contiguous, no gap and no overlap, which is what makes the "outside section n" exclusion in §10.4 and §10.5 well defined. Heading text is shown as the probe printed it, i.e. the measured first 40 characters; lines 107, 403, 1001 and 1284 are cut mid-word by that slice, not by the file.

### 10.4 Pointers into §9, and §9 measured

**§§1–7 pointers to §9: n = 53.** `POINTER_SCAN: references to section 9 from OUTSIDE section 9`, token `§9`, excluding lines 1284–1380:

```
[104, 117, 120, 170, 172, 173, 174, 175, 176, 177, 178, 197, 203,
 221, 278, 363, 389, 432, 476, 491, 538, 542, 588, 630, 634, 636,
 660, 664, 676, 688, 720, 724, 748, 808, 832, 844, 856, 868, 880,
 928, 946, 948, 950, 954, 983, 1103, 1148, 1150, 1175, 1195,
 1260, 1264, 1276]
```

The scan prints one line per hit, 53 lines, each a `--- SNIPPETS (lines outside 9 containing section-9 pointer) ---` entry trimmed to 96 characters. Their distribution is itself the finding: §2 contributes 3, §3 contributes 13, §4 contributes 3, §5 contributes 5, §6 contributes 27, §7 contributes 9, §8 contributes 4, §9 contributes 0 by construction. In other words the forward references into §9 are concentrated exactly where §6's conflict records are, which is where an unresolved item is most likely to be declared rather than answered.

**A divergence, recorded rather than resolved by assertion.** §9.7's line 1378 says the earlier forward references were made "as §3 already did at lines 173 through 178 and 221". The measurement finds §3's pointers at **170, 172, 173, 174, 175, 176, 177, 178, 197, 203, 221 and 278** — broader than §9's own prose. Both statements are the register's; the numbers come from the probe, so §10 publishes the measured set and leaves §9.7's prose standing as what its author believed at write time. This is the case the verification block exists for: prose about the document's own structure is the least reliable kind of claim in a document, so §9.7 delegated it here instead of asserting it.

**The `§§1`-form pointers: n = 6** — lines `1003, 1191, 1223, 1231, 1271, 1276`. These are references to "§§1–7" read as a range rather than to §9; they are reported because the scan matched them and §10 does not quietly discard a category it did not expect.

**§9 span and anchors.** `SECTION9_LINES 1284 1380 SPAN 97`; `SECTION9_ANCHORS 8`:

| Anchor | Line | Heading |
|---|---|---|
| §9 | 1284 | `## 9. Open items — what this register does not yet know` |
| §9.1 | 1292 | `### 9.1 The three unmet §1.2 obligations, first` |
| §9.2 | 1304 | `### 9.2 Package sources not read in full` |
| §9.3 | 1317 | `### 9.3 Repository sources not read` |
| §9.4 | 1334 | `### 9.4 Claims carried UNVERIFIED` |
| §9.5 | 1351 | `### 9.5 Figures needing a definition or a fresh measurement before reuse` |
| §9.6 | 1366 | `### 9.6 Owner actions requested` |
| §9.7 | 1372 | `### 9.7 What this section does not claim` |

Each heading string above is the measured literal as re-printed at 08:12:46 (lines 1366 and 1372 printed whole), not a reconstruction from prose. See §10.7 for why the anchor numbers needed a second run.

**§9 token inventory.** From `=== SECTION 9 TOKEN INVENTORY ===`, regexes `\bOI-\d{2,3}\b`, `\bCR-\d{2}\b`, `\bRT-\d{2}\b`, `\bD-\d{2}\b`, `\bIMP-\d{3}\b`:

| Token | Occurrences | Distinct | Range / membership |
|---|---|---|---|
| `OI-` | 50 | 37 | `OI-01` … `OI-37`, dense (no gaps in the distinct set) |
| `CR-` | 24 | 18 | CR-02, 04, 05, 06, 07, 10, 11, 12, 16, 17, 19, 21, 23, 24, 26, 27, 32, 34 |
| `RT-` | 4 | 2 | RT-01, RT-04 |
| `D-` | 4 | 2 | D-01, D-56 |
| `IMP-` | 0 | 0 | `sorted_first_last: None` |

Two readings matter. §9 cites 18 of §6's 36 conflict records and 2 of 9 rules-to-follow — §9 is a *selection* of open threads, not a mirror of §6, which is consistent with §9's stated purpose. And §9 names no `IMP-` task at all, so nothing in the open-items section asks for an implementation item to be started. That is the structural form of the P0 gate holding.

**Whole-file baseline** (`=== WHOLE-FILE TOKEN BASELINE ===`), for context on the same counts across §§0–9: `OI` 50 occurrences / 37 distinct; `CR` 199 / 36; `RT` 32 / 9; `D` 23 / 6.

Note the arithmetic that the two blocks make available: all 50 `OI-` occurrences in the file are inside §9's 97 lines, so §9 is the only section that introduces open items — no other section quietly opens one. For `CR`, §9 holds 24 of 199 occurrences; the remaining 175 sit in §§0–8 where the records are defined, which is the expected direction.

### 10.5 Pointers into §10, as a pre-append figure

`POINTER_SCAN: references to section 10 from OUTSIDE section 10`, token `§10`, **n = 21**:

```
[45, 138, 381, 700, 796, 820, 832, 904, 940, 952, 958, 960, 962,
 964, 979, 985, 1139, 1191, 1197, 1282, 1378]
```

**This figure is labelled pre-append and must be read as one.** §10 did not exist when the scan ran, so the probe applied no exclusion range; the 21 hits are every `§10` in the pre-append file, and the re-run in §10.8 will therefore find a larger number that includes this section's self-references. Publishing 21 without that caveat would create exactly the self-measurement §8.6 forbids. Line 1378 — §9.7's mandate of this block — is itself in the list.

Six of the 21, in their own words:

| Line | Section | What the pointer commits §10 to |
|---|---|---|
| 45 | §0 | Gate position. Verbatim: "therefore does **not** open the P0 implementation gate. See §10." → answered at §10.6 |
| 138 | §2.1 | "Level 1 was read as a gate, not a menu. No §6 resolution in this document asserts that the owner approved anything, and §10 states the gate position explicitly…" (trimmed at 96 chars by the probe) → §10.6 |
| 381 | §4 | The sentence that the P0 planning roots are "exactly `FND-001` and `GOV-001`, and only those" — §10's CSV validation is what makes that claim checkable → §10.9 |
| 796 | §7 | Budgets "approximately seventy seconds per collection run in §10's pl…" (trimmed) → the same figure appears verbatim at line 493 and line 1197, so it is not lost to the trim |
| 1191 | §8 | "Any further §8 pointer is counted by the post-append verification run and reported in §10." → §10.8 |
| 1378 | §9.7 | Pointer scan, §9 anchors and §9 `OI-` inventory "run by §10's verification block and reproduced there as a measurement" → §10.4 |

The other 15 (700, 820, 832, 904, 940, 952, 958, 960, 962, 964, 979, 985, 1139, 1197, 1282) commit §10 to: the CR-32 and CR-34 P0-list requirements discharged at §10.9, the CR-16 / RT-02 superseded-collection-time rule discharged at §10.10, and the "cite exact filenames, never glob" and no-self-measurement conventions honoured throughout. §10.9 and §10.10 each name which of these they close; none of the 21 is left dangling without an owner in this section.

### 10.6 The P0 gate position, stated explicitly

Because two pointers (45 and 138) require §10 by name to state the gate position, §10 states it rather than leaving §0's cross-reference pointing at prose about structure.

**The P0 implementation gate is closed.** This register is a research and ratification artefact. Writing §§0–10 changed one file, in the documentation directory, by appending to a sentinel that its own author placed there. It created no production change: no migration, no queue drain or cancellation, no ACL or permission change, no backup transfer, no deployment, no publication, no DNS change, no account connection, no credential handling, no model call and no network call. Nothing in this document constitutes approval of an implementation phase, and nothing in it is offered as such — per constraint 2, "Silence, an elapsed period, a completed report or a recommendation is not approval."

**What §10 cannot verify about the gate.** The Owner Decisions Register D-01…D-56 that mandate §13 requires the register to reconcile against was not read as a file in any run listed in §10.1; the 56 `D-nn` tokens §10.9 counts come from the CSV's own "Owner gate / dependency" column. So the claim "these gates exist and mean what §13 says" is carried **UNVERIFIED**, exactly as §9.4 records it, and is OI-20…OI-29's territory. §10's contribution is to prove the count is 56 distinct across 204 occurrences, matching the enumerated D-01…D-56 range in form — a consistency check, not a validation of contents.

### 10.7 One anomaly, closed by re-measurement rather than by argument

Before this block was written, a `Read` window displayed `### 9.6 Owner actions requested` at line **1372**, while `s10_measure_out.txt` records 1366 as 9.6 and 1372 as 9.7. A discrepancy about line numbers in the file being edited is not something §10 may settle by preferring whichever source is more convenient, and it is not something to assert either way.

It was settled by a second independent measurement: the 08:12:46 probe re-listed every heading in lines 1284–1380 and printed the literal contents of lines 1364–1374. It returned 1366 = `'### 9.6 Owner actions requested'`, 1368 = the D-01…D-56 sentence, 1370 = the three-request paragraph, 1372 = `'### 9.7 What this section does not claim'` — agreeing with the earlier run at every position. Two programmatic runs agree; the disagreement belonged to the display, not the file. §10 publishes the double-measured anchor set of §10.4 and records this as a measurement-vs-display observation, so a future reader knows the numbers were checked twice and why.

### 10.8 Environment snapshot, counted by the same run

`=== AUDIT_DIR (this probe counts itself: observer effect) ===` — the scratch directory `C:\Users\mohit\.qoder\tmp\lexbrief_audit`:

```
ENTRIES 39  FILES 36  DIRS 3
AUDIT_TOTAL_BYTES 1401307
SELF_PRESENT True  SELF_BYTES 4710  SELF_MTIME 2026-12-21T03:41:30
INSTRUMENT measure_s10.py 4710
INSTRUMENT measure_s7.py 3268
INSTRUMENT measure_s7b.py 2847
```

Three properties of this snapshot belong with it. It is **self-counting**: the probe enumerates its own source file and declares the observer effect in its own header. It is **contaminated by redirection in the benign direction**: `s10_measure_out.txt` and `s10_measure_err.txt` existed as empty redirect targets when the census walked the directory, so 1,401,307 B is a snapshot taken at the moment the run *finished writing*, not a clean pre-run figure — and 10,916 B of output did not exist at census time. And it is **the only environment figure §10 measures directly**; host facts used elsewhere in the register (host `Latitude`, Windows 10 build 22631, 4 CPUs, 8,073 MB, Python 3.11.9, sqlite3 3.45.1) are quoted at [DOC 497] from `AS_BUILT_BASELINE.md` and stay **UNVERIFIED by this run** — §10 re-measured none of them, and constraint 1's read-only boundary means §10 had no reason to.

**Post-append re-measurement — observed, not predicted.** The sentinel that ended this section was replaced by a fresh read-only run after the file was written. That run's results are recorded at §10.11, and no figure in §§10.1–10.10 depends on them.

### 10.9 Task-register validation, per mandate §11.5

Transcribed from `p0_list_out.txt` (24,866 B, 303 lines, sections A–N, `=== END ===`, file mtime 2026-12-21T05:30:31). The instrument read one file, named here rather than globbed, per the convention at line 904:

`C:\Users\mohit\Downloads\LexBrief_Master_Final_Build_Package_v1.0\LexBrief_Master_Final_Build_Package_v1.0\LexBrief_Master_TODO_and_Research_Task_Register_v1.0.csv`

**A — file integrity.** `SIZE_BYTES 205535`, `READ_BYTES 205535`, `EQUAL True`; mtime 2026-12-20T07:56:10, `UTC_OFFSET_SECONDS 19800`; SHA-256 `416dda8d1ac9f472f00f193250c86e6e74c0debc536f4a57895cf1796e6cab06` (prefix16 `416dda8d1ac9f472`); MD5 `96945f40538b1d0adaf43963dd10a377`; `BOM_UTF8 True`; `CRLF_COUNT 233`, `LF_TOTAL 233`, `QUOTE_TOTAL 1594`; `NUL_PRESENT False`; `NCOLS 12`; `NROWS 232`; `RAGGED_ROWS 0 []`. `DOUBLED_COMPONENT True` records that the package directory is nested twice — an observation about the supplied path, relevant because OI-30's lesson is that a glob can silently select the wrong file.

The 233 CRLF lines against 232 data rows is the header plus 232 rows, so the file is internally consistent; `LF_TOTAL` equal to `CRLF_COUNT` means every newline is CRLF with no bare LF hiding inside a quoted field, which is what makes the 12-column parse trustworthy.

**B — identifiers.** `EMPTY_TASK_ID_ROWS 0`; `DISTINCT_TASK_IDS 232` — every row has a unique ID, so the register's row count is a true count of tasks and not of rows. `DUPLICATE_IDS {}`. Family census, 21 families:

```
AGT 43 | IMP 27 | RAG 24 | SKL 24 | FND 15 | ORCH 10 | SOC 9 | AI 7
BRAND 7 | GOV 7 | WEB 7 | CNT 6 | EDT 6 | MON 6 | OPS 6 | RES 6
AN 5 | MED 5 | PR 5 | REL 5 | FUT 2
```

Sum: 232, matching `NROWS` exactly. `ID_SHAPE_NONCONFORMING` returns precisely the **43 `AGT` ids** — the agent dossiers use `AGT-CORE-01`…`AGT-CORE-13` plus the domain-specialist forms, which do not match the `FND-001`-style three-digit pattern the other families follow. This is a shape observation, not a defect claim: §3's dossier inventory is built on it. Legacy crosswalk: `ROWS_WITH_LEGACY_IDS 190`, `DISTINCT_LEGACY_IDS 16`, `ROWS_WITHOUT_LEGACY_IDS 42`. The probe also reports `LEGACY_IDS_PRESENT_AS_TASK_IDS 10` / `ABSENT 6`, but its `SAMPLE_ABSENT_LEGACY` is `['ID','Legacy','V1','exact','register','retain']` — ordinary words reaching the list because the probe tokenised on commas without stripping prose. **Those six are a tokenizer artefact and §10 does not treat them as missing tasks.** Closing that properly is part of OI-33's discipline: name the instrument's limitation next to its number.

**C — column completeness.** Zero empty cells in all eleven content columns; the only empty values are in `Related legacy IDs` (`EMPTY 'Related legacy IDs' 42`), matching B's `ROWS_WITHOUT_LEGACY_IDS 42` exactly. Two independent sections of the same run agree, which is the only reason the 42 is safe to reuse. Every other column is complete, so no row silently lacks a dependency, deliverable, acceptance criterion or owner gate.

**D — phase values: 22 distinct.**

```
Legacy V1 task crosswalk  89 | P0 Deep Research          43
P0 Deep Research / P2-P3 Build 24 | P0/P1 Skills Research  24
P0 Research               15 | P0 Research / P3 Build    10
P1 Stabilisation           6 | P4 Specialists             4
P5 Editorial               3 | P3 Knowledge               2
```
plus one row each: `P2 AI runtime`, `P2 Cloud`, `P2 Source`, `P2 Workflow`, `P3 Legal`, `P3 Orchestration`, `P6 PR`, `P6 Presence`, `P7 Analytics`, `P7 Distribution`, `P8 Integration`, `P8 Release`. Twelve values carrying one row each is the register's real shape: broad phase labels at the top, per-task labels at the bottom. Any filter written as `phase.startswith("P1")` or `phase == "P1 Stabilisation"` silently selects different populations — the reason §10.9's CR-32 block below uses both columns and prints the intersection.

**E — priority: 4 distinct.** `P0` 162, `P1` 64, `P2` 4, `FUTURE` 2. **F — baseline status: 9 distinct.** Not started 101, Proposed 42, partially implemented 33, working with limitations 25, not implemented 15, configuration-dependent 11, deferred 2, verified working 2, broken 1.

**G — CR-32's ambiguity, now with numbers.** The register calls tasks "P0" using two different columns, and §6's CR-32 said so without being able to say by how much. `p0_list_out.txt` measures it:

| Measure | Count |
|---|---|
| rows with `Phase` containing P0 | 116 |
| rows with `Priority` = P0 | 162 |
| both | 95 |
| phase-P0 but priority not P0 | 21 |
| priority-P0 but phase not P0 | 67 |
| union | **183** |
| check: 95 + 21 + 67 | 183 ✓ |
| union minus intersection | 88 |

So "P0" names **183 of 232 rows** under the widest reading and **95** under the strictest — a 88-row spread. Any P0 scope statement that does not say which column it means is unusable as a gate; §9's P0 ratification pack therefore has to publish both. Workstream detail: the 116 phase-P0 rows span 26 workstreams, led by RAG/knowledge infrastructure 24, Skills and tool layer 24, Core agent research 13, Orchestrator and agent runtime 10, LAW 8. The 21 phase-P0-not-priority rows are Skills 16, RAG 4, UX/product 1. The 67 priority-P0-not-phase rows spread across 36 workstreams, led by BRAND 6, GOV 6, AI 4, EDT 4, OPS 4, WEB 4.

**H — the 44 crosswalk rows, and where P0-priority work actually sits.** `OTHER_PHASE 'Legacy V1 task crosswalk' 44`, with all 44 IDs listed in the output. The 23 P0-priority rows carrying a *named* later phase distribute as: IMP-001…006 at P1 (6), IMP-015/016/017 at P4 (3), IMP-011/012 at P3 (2), IMP-019/020 at P5 (2), and one each at IMP-007 P2 Cloud, IMP-008 P2 AI runtime, IMP-009 P2 Workflow, IMP-010 P2 Source, IMP-013 P3 Legal, IMP-014 P3 Orchestration, IMP-022 P6 Presence, IMP-024 P7 Distribution, IMP-026 P8 Integration, IMP-027 P8 Release. `P0_PRIORITY_IN_NAMED_P1_P8_PHASES 23`, `P0_PRIORITY_IN_OTHER_PHASE_VALUES 44`, and `OI35_RESIDUAL_IDS` enumerates the remainder by family (AI-001, AI-003, AI-004, AI-007, AN-001, BRAND-001…005, BRAND-007, CNT-001, CNT-002, EDT-001, EDT-002, EDT-004, EDT-005, GOV-001…004, GOV-006, GOV-007, MON-001…003, OPS-001, OPS-002, OPS-005, OPS-006, PR-001, REL-001…003, RES-001, RES-002, RES-004, SOC-001, SOC-002, SOC-008, WEB-001, WEB-002, WEB-003, WEB-005). OI-35 asked what the P0 population is once you exclude the crosswalk rows; this is that answer, as a measurement.

**I — the 21 disagreements enumerated.** All 21 phase-P0 rows whose priority column says `P1`: FND-012; RAG-021, 022, 023, 024; SKL-007, 009, 010, 011, 012, 013, 014, 015, 016, 017, 018, 019, 021, 022, 023, 024. SKL-008 and SKL-020 are the two Skills rows that remain P0 on both columns. The concentration is diagnostic: the disagreements are almost entirely the Skills and RAG families, i.e. exactly the two research areas §9.5 and OI-37 say cannot be completed on the current host without model calls. Whoever set those rows to `P1` was plausibly signalling research feasibility, while the `Phase` column signals programme order. The register does not know which is intended, so §10 records the counts and leaves the meaning as an owner question — the honest residue of CR-32.

**J — the full 116-row phase-P0 list** is in `p0_list_out.txt` section J as `ID | WORKSTREAM | PHASE | PRIORITY | LEGACY | FLAG`, with legacy strings by family (AGT domain `RES-004,AI-006,AI-007`; AGT-CORE `AI-006, AI-007`; RAG `RES-001,RES-002,RES-006,AI-003`; FND `-`; ORCH `AI-005,AI-006,AI-007,OPS-002,OPS-006`; SKL `AI-005,AI-006,RES-002`) and a per-row flag of either `agree` or `DISAGREE-priority=P1`. §10 does not re-print 116 rows into the register; it names the file, the section and the column order so the list is reproducible. That is the §9.7 rule applied to §10: the register carries the measurement and the pointer to the full dump, not a transcription that could drift.

**K — CR-34 discharged.** CR-34 recorded a conflict over `IMP-014`'s priority without the row verbatim. The run dumped it: Phase `P3 Orchestration`; Workstream `Core orchestrator`; Title "Implement common orchestrator and agent registry"; Dependencies `ORCH-001;…;ORCH-010;IMP-009`; **Priority `P0`**; Owner gate "Owner approves permission matrix"; Baseline status `Proposed`; Related legacy IDs empty. So the conflict is real and mechanical — a P3-labelled row carrying P0 priority, with an owner gate ("Owner approves permission matrix") that does not pre-exist in D-01…D-56 as recorded by §9.6. CR-34 is closed as a *data* matter and stays open as a *decision* matter, which is the correct place for it.

**M — dependency integrity.** `DISTINCT_DEPENDENCY_ID_TOKENS 165`, `DEPENDENCY_TOKEN_TOTAL 729`, **`DEPENDENCY_TOKENS_NOT_RESOLVING_TO_A_TASK_ID 0`** (`[]`), `NON_ID_DEPENDENCY_FRAGMENTS 182` (prose fragments in the dependency cell, counted not discarded), `ROWS_WITH_EMPTY_DEPENDENCIES 0`, `SELF_DEPENDENCY_ROWS []`. This is the strongest structural result in the whole verification: **all 729 dependency references resolve to a real task ID, there are no cycles of length one, and no row depends on nothing.** §4's dependency reasoning is therefore built on a graph that is at least internally valid, and OI-33's residual doubt is about *reachability* (whether all 232 rows were considered), which this check does not settle.

**N — evidence, acceptance and gates.** `DISTINCT_EVIDENCE_TOKENS 275`; `ROWS_WITH_EMPTY_EVIDENCE 0`; `ROWS_WITH_EMPTY_ACCEPTANCE 0`; `ROWS_WITH_EMPTY_OWNER_GATE 0`; `DISTINCT_D_TOKENS_IN_GATE_COLUMN 56` with **204 occurrences total** (D-01 appears 4 times … D-56 6 times). Every row has a deliverable/evidence pointer, an acceptance criterion and an owner gate, and the gate column's 56 distinct tokens are numerically consistent with mandate §13's D-01…D-56 range.

**A divergence from §9.7's prose, recorded as measurement-vs-prose.** §9.7's line 1374 refers to "CR-26's 284 unresolved tokens". This run measures 275 distinct evidence tokens and **0 unresolved dependency tokens**, with 0 empty evidence, acceptance or owner-gate cells. §10 does not rewrite CR-26: §9.7's framing stands, that these are *declared* references and declaring them was correct. What §10 adds is that the unresolved-token figure in the prose (284) is not the figure any run in §10.1 produced (275 distinct evidence tokens; 0 unresolved dependencies; 182 non-ID dependency fragments — and 275 + 182 = 457, so no combination of these two obviously yields 284). The 284 therefore traces to CR-26's own earlier basis, not to this validation, and §10 marks it **UNVERIFIED by §10's runs** rather than adopting or deleting it.

### 10.10 Supersession and retraction checks

Three pointers (line 493's statement, RT-02 at 1197, RT-01 at 1195) require §10 to confirm the register's own superseded-figure discipline. Measured position:

**RT-02 / line 493 — honoured.** Line 493 reads, verbatim: "**SUPERSEDED in this session.** The figure \"8.1 s\" for the collection run, carried in earlier notes, is replaced by the measured **69.59 s** (§7)." The stale figure survives only inside an explicit supersession sentence, which is what §7's purpose requires, and the 69.59 s value is the one §5's line 487 environment record and §8.1's RT-02 both carry. Lines 796 and 1139 budget "approximately seventy seconds per collection run" from it — a derived planning figure, consistent, and labelled as derived wherever it is used.

**RT-01 — honoured, and now confirmable.** RT-01's rule was published because "17 channels" is unsupportable: the token pair `17-channel` / `17 channels` occurs **0 times** in the file, 17 is the size of a state set in `lifecycle.py`, 69 is `OUT_STATES`, and the only supportable enumeration is the **five distinct channel values present in the five `publications` rows**. The scan's zero count is the verification: the rule was followed rather than merely stated. The three competing channel definitions stay open as OI-36, because closing one needs a code declaration under constraint 8, not a document decision.

**What §10 cannot check about §10.** No run listed in §10.1 measured whether §§10.1–10.10's prose is accurate, because it did not exist yet. §10.11 is the first run that could, and it is scoped to structure (bytes, lines, digest, sentinels, headings) — the numbers transcribed above are checkable against the two output files, not against §10's own text. A reader who wants to audit this section should diff it against `s10_measure_out.txt` and `p0_list_out.txt`; that is the intended method.

### 10.11 Post-append re-measurement — observed

**Scope.** §10.10 promised a structural re-measurement — bytes, lines, digest, sentinels, headings — and said it would be checkable against output files rather than against §10's own prose. This section is that run. The instrument is `lexbrief_s11_append.py`, kept readable at `C:\Users\mohit\AppData\Local\Temp\lexbrief_s11_append.py` (stdlib only: `fnmatch`, `hashlib`, `os`, `re`, `sys`, `time`), so unlike the two instruments §10.1 names, this one can be found and re-run. Its full transcript is `s11_measure_out.txt` in this directory; `s11_measure_err.txt` is that run's stderr capture and is empty, which is how the clean run is known. Conventions are §10.1's, which is where they are recorded: counts are never trimmed, only quotations, and each probe writes to a file instead of piping.

**Line-count convention.** "Lines" here means newline characters (`s.count("\n")`), not split fields (`len(s.split("\n"))`). Before the append the two readings of the same bytes were **1,620** and **1,621**: the register ends in a newline, so the split form carries one empty trailing field. Both are in the transcript. The gap is a convention difference, not drift.

**Before / after, both measured in this process.**

| Metric | Before the append | After the append |
|---|---|---|
| bytes | 192,583 | 199,266 |
| lines (newline characters) | 1,620 | 1,651 |
| SHA-256 | `88142b09cf4a0abe53e83b8799abd814d9d7ff6aca2d2f92b8b02e4b5800c97d` | not stated here — see below |
| HTML comments counted | 5 | 4 |
| `##` headings | 11 | 11 |
| `###` headings | 69 | 69 |
| CRLF pairs | 0 | 0 |

The before column is not carried over from an earlier window. The writing process recomputed it and refused to touch the file unless the digest was exactly the value above and the bytes, newlines, comment count and heading counts matched the pre-flight baseline taken earlier the same morning. The after column is a genuine re-read of the file after the write, asserted against the pre-computed prediction; the append is reverted from an in-memory copy of the original bytes if the two disagree.

**Why the after-digest is absent from the table.** A file cannot carry its own SHA-256: writing the digest changes the bytes, which changes the digest. The post-append value is therefore recorded in `s11_measure_out.txt`, a separate file whose reading of the register does not alter it. Bytes, lines, comment counts and heading counts have no such dependency, so they appear above and are checked in place.

**Sentinels: 5 → 4, and the four left behind.** The before count of five was four copies of `APPEND-HERE` plus the single `POST-APPEND-MEASURE-HERE` marker that stood at line 1620 and was this section's write target. The append consumed the target, leaving the four `APPEND-HERE` placeholders in §§1–9 unreplaced. Filling them is not §10.11's scope — each marks a slot in a section that was written around it — but an unreplaced sentinel in a finished document is a defect, so the residue is recorded here instead of passing silently into the after count. **No literal comment syntax is reproduced anywhere in this section.** The scan counts HTML comment pairs by regular expression over the whole file, so a delimiter pair written here would be counted by the very measurement it reports. That is why both sentinel names appear above backticked and stripped of their delimiters.

**Headings: 11 and 69, unchanged — and invariance is the pass condition.** The `### 10.11` heading already existed at line 1618 before this body was written; the append filled the marker beneath it and adds no heading of its own, which is why the whole section below the heading is bold labels and one table. An after-count that differed from the before-count would mean the body had introduced a stray hash-prefixed line and broken the document's outline. Flat here means correct.

**Directory inventory: 11 → 13 entries.** `docs/personal_brand_v1` held 11 entries immediately before this run (10 files, 1 directory). This run adds `s11_measure_out.txt` and `s11_measure_err.txt`, so it holds 13. The change is intended and is recorded so a later count does not read as unexplained drift.

**OI-38 — the audit method §10.10 specifies is not currently reproducible.** Raised inside this section because measurement found no open-issues section to raise it in: a case-insensitive scan of every level-2 to level-4 heading for "open issue", "unresolved", "backlog", "finding" or "retraction" matches exactly two headings in the whole register, `## 8. Retraction` at line 1181 and `### 10.10 Supersession and retraction` at line 1608. The highest open-issue identifier present is OI-37 and the string OI-38 was absent before this section, checked by the writing process, so 38 is the next free number. What was observed on 2026-12-21, by this run:

§10.10 ends by telling a reader to diff this section against `s10_measure_out.txt` and `p0_list_out.txt` and calls that the intended method, and §10.9 points at section J of `p0_list_out.txt` for the phase/priority crosswalk table. Neither file is present. Direct existence checks in this directory return absent for both, and a depth-limited name walk over all of `C:\LexBrief` to five levels — no exclusions, so `.venv` and `.git` are inside the scope — returned zero matches for `*_out.txt` and `*_err.txt` and none for the instruments §10.1 names, `measure_s10.py` (reported there as 4,710 B, 153 lines, mtime 2026-12-21T03:41:30) or `p0_list.py` (reported as 10,066 B). Yet §10.1 transcribes those files' sizes and line counts and §10.2 cites a banner line from one of them, in the present tense, as available evidence.

Nothing here asserts the transcribed figures were false when taken. The likely reading is mundane: the runs executed from a scratch location that has since been cleaned, and §10's numbers were true of files that no longer exist. The present problem is narrower and does not depend on that guess — **the register's own acceptance evidence cannot be checked by the method the register specifies.** Under the supersession discipline §10.10 applies to stale figures, the remedy is not to reconstruct or restyle the missing transcripts, which would be inventing contents and is exactly what constraint-level evidence discipline forbids. It is to label a fresh run with today's date and make it self-describing, which is what this section and its transcript are. The residual work, for whichever section closes it: recover the two files from whatever scratch directory produced them, or re-author both instruments and re-emit them as new, dated §10.1 rows, and then re-point §10.9 J and §10.10 at the replacements. Tracked as **OI-38**.

## 11. Dated overlay — P0-A re-verification, 2026-12-22

**Status.** This section is an overlay in the sense established by §7: it is dated, it
supersedes specific figures, and it deletes and rewords nothing above it. Every number in
it was produced by a read-only instrument run against the live repository on 2026-12-22;
where an earlier section's figure still stands, this section says so instead of repeating
it silently. `[EVID]` marks a value measured this run, `[TRAN]` marks a value carried from
a retained transcript in this directory, `[DOC]` marks a value read from a document.

### 11.1 Why a new section was needed on this date

The register's last structural change was §10.11, which recorded an append of
192,583 → 199,266 B on 2026-12-21. Since then four further read-only instruments have run
against the register and returned the same identity **six times between 01:39:06 and
02:04:21**, and two direct read-only re-checks at **02:31:04** and **03:09:47 (+0530)** have
returned the same bytes, digest, line count and heading counts again; §11.2 gives the
measured stability window and states which of those readings are retained. The
material that had not yet been written down is: the divergence between §10.2's recorded
identity and today's measured identity, the location of the append sentinel, one retraction
of an inference this session carried forward, a live-database observation that narrows
§7.3, an instrument defect in the backup listing, and a definitional split in three
counting families. Those are recorded here rather than in new parallel documents, per
mandate §14's prohibition on creating duplicate sources of truth. `[EVID]`

### 11.2 Register identity: §10.2's recorded figures versus 2026-12-22

| Field | §10.2 recorded `[DOC]` | 2026-12-22 measured `[EVID]` | Relation |
| --- | --- | --- | --- |
| `REGISTRY_BYTES` | 162,838 | 199,266 | superseded |
| digest prefix | `5144a84ae825c225` | `b0272a45a65759e0` | superseded |
| `REGISTRY_LINES` (splitlines) | 1,380 | 1,651 | superseded |
| `MARKERS` | 1 | 4 occurrences on 2 lines | redefined, see 11.3 |
| `SENTINEL_LINE` | `[1380]` | `[1415, 1417]` | redefined, see 11.3 |
| `MTIME` | 2026-12-21T01:40:55 | 2026-12-21T14:36:57 | superseded |
| `H2` / `H3` | — | 11 / 69 | new measurement |
| `CRLF_PAIRS` | 0 | 0 | unchanged |
| `ENDSWITH_NEWLINE` | — | True | new measurement |

The full digest measured identically on 2026-12-22 at **01:39:06, 01:43:32, 01:48:46,
01:55:45, 01:59:20 and 02:04:21 (+0530)**, i.e. `b0272a45a65759e051783706935e4edd52b174ff
274b2b2832463fcdec1f28d7`. Four of those six are attributable to a named retained
transcript by header inspection — `s12_probe_out.txt` → 01:48:46, `s13_guard_out.txt` →
01:55:45, `s14_guard_out.txt` → 01:59:20, `s15_guard_out.txt` → 02:04:21 `[TRAN]`. The
earliest two are **not** attributable to a named instrument by measurement:
`s11_measure_out.txt` produced no matching `NOW`/`BYTES`/`SHA256` header line, so those
two observations are described here as "an earlier identity probe" and no instrument name
is asserted for them. `[EVID]`

Those six are the pre-overlay subset, not a closed count. Two further read-only re-checks in
this session — at **02:31:04** and **03:09:47 (+0530)** — returned the same bytes, digest,
`splitlines()` count and `H2`/`H3` counts, and this run's own `PRE_*` identity block is the
reading that actually gates the write performed below. Those two re-checks were interactive
probes whose output was not written to a retained transcript in this directory, so they carry
no `[TRAN]` attribution here; the retained evidence for the gate is `s16_append_out.txt`
itself. Extending the measured window from 01:39:06 to 02:31:04, the body was stable for
**51 min 58 s** under live production activity, and the six timestamps above alone span
**25 min 15 s** (both differences computed from the stated times, not measured by an
instrument). `[EVID]`

§10.2's figures are not wrong. They were true of the file as it stood at the moment §10.2
was written, which is exactly the failure mode §7.5 warns about — "an inventory goes stale
the moment the instrument is saved into the thing it inventories." What this section adds
is the date on which the next reading was taken.

### 11.3 The append sentinel: live marker versus historical description

§10.2 established `MARKERS 1` with `SENTINEL_LINE [1380]` and required the sentinel to sit
alone on the last line. Measured today the literal string occurs **4 times**, on **2 lines**
(1415 and 1417), and **neither is the last line**; the last non-empty line is 1650 and the
file ends `… Tracked as **OI-38**.` followed by a blank line `[EVID]`.

Both lines sit inside **§10.2** (which runs 1399–1420), not inside §§1–9 as §10.11's prose
states. Verbatim, with the sentinel's HTML comment delimiters stripped per §10.11's own
rule so that this quotation does not change the count it reports:

- line 1415: "**Marker definition.** `MARKERS` counts the literal string ``APPEND-HERE``;
  the sentinel was required to sit alone on the last line, and `SENTINEL_LINE [1380]` plus
  `LAST 'APPEND-HERE'` together establish…" `[TRAN]`
- line 1417: "**Thirty-five confirming re-checks.** … All thirty-five returned
  byte-identical results: 162,838 B, digest prefix `5144a84ae825c225`, 1,380 lin…" `[TRAN]`

**Definitional refinement.** Three different quantities were conflated under one label and
must be kept apart: *occurrences* of the literal string (4), *lines* carrying at least one
occurrence (2, at 1415 and 1417), and *bare substring* matches of the unwrapped phrase
(6) — the last larger because prose mentions the marker name without the comment
delimiters. §10.2's `MARKERS 1` measured the first quantity on an earlier revision and was
correct then. The consequence for the append protocol is operational, not editorial: the
protocol's guard "the sentinel sits alone on the last line" can no longer be satisfied by
the file as it stands, because the sentinel transitioned from a live marker to a historical
description when §10.2 was written. Appends therefore go at end-of-file after the last
non-empty line, and the sentinel's own line-number field is no longer maintained. This
overlay was appended under that revised rule, and the revision is recorded here rather than
being applied silently. `[EVID]`

§10.11's locator ("in §§1–9") is measurably wrong in its own file and is left unedited;
this subsection is the correction of record.

### 11.4 RT-10 — retraction of a carried inference about §11

**Retracted claim:** that "a §11 was appended at 2026-12-21T14:36:57".

**Basis for retraction, measured:** `H2_COUNT 11`, `'## 11'` **0 occurrences**,
`'### 11.'` **0 occurrences** in the whole file, while the file's mtime is indeed
2026-12-21T14:36:57 `[EVID]`. The mtime is explained by §10.11's own before/after row
(192,583 → 199,266 B; 1,620 → 1,651 newline chars; HTML comments 5 → 4; `##` 11 → 11; `###`
69 → 69; CRLF 0 → 0) `[DOC]`: the 2026-12-21 write grew §10 within the existing eleven H2
sections. It created no §11.

**What the retraction does not touch:** the mtime itself, the byte growth, and §10.11's
before/after figures all stand. Only the inference that a new numbered section appeared is
withdrawn.

**Identifier accounting for this retraction.** §10.4 records an inventory of `RT-` tokens
*within §9* as 4 occurrences / 2 distinct. Whole-file per-identifier counts measured today
`s14` `[TRAN]`: `RT-06` **5**, `RT-07` **1**, `RT-08` **1**, `RT-09` **6**, `RT-10` **0**,
`RT-11` through `RT-14` **0**, with `RT_DISTINCT [1, 2, 3, 4, 5, 6, 7, 8, 9]`. The earlier
plan for this overlay expected the next free id to be "RT-08 onward"; `s14` refuted that
for RT-08 and RT-09, so **RT-10 is the first measured-free retraction identifier** and is
the number used here. It was re-proven free by `s15` `[TRAN]` and by this run's pre-append
gate `[EVID]`.

### 11.5 Identifier availability: three counting scopes, three different answers

On the byte-identical file measured at 01:59:20 and again at 02:04:21 `[TRAN]`:

| Expression | Result | What it actually counts |
| --- | --- | --- |
| `'OI-'` bare substring, whole file | 71 | any "oi" immediately followed by a hyphen, including inside ordinary English words |
| `OI-\d\d` regex, whole file | 65 | real open-item identifiers only |
| `RT-` bare substring, whole file | 43 | inflated; roughly a third of matches fall inside words ending in "rt" before a hyphen |
| `RT-\d\d` regex, distinct | 9 | real retraction identifiers only |
| §10.4 `RT-` inventory | 4 occurrences / 2 distinct | scoped to §9 only, not whole-file |

**Rule adopted:** exhaustion of an identifier family is decided from the regex-derived
distinct list plus the per-identifier occurrence count for the specific candidate, never
from a bare substring count. The three scopes — section-local (§10.4's §9 inventory),
whole-file per-identifier, and whole-file bare substring — are reported with their scope
named, and are never averaged. `[EVID]`

### 11.6 Heading map as measured

`H2_COUNT 11`, `H3_COUNT 69` `[EVID]` (`s15` independently returned 11 / 69 `[TRAN]`). The
eleven H2 headings, with their line numbers:

| Line | Heading |
| --- | --- |
| 22 | `## 0. Purpose and status` |
| 55 | `## 1. How to read this register` |
| 107 | `## 2. Source authority map (mandate §1 order, applied)` |
| 149 | `## 3. Source inventory (mandate §1.1)` |
| 281 | `## 4. Structural validation of the task registers (mandate §1.2 and §1.4)` |
| 403 | `## 5. Re-measurement of the historical baseline (mandate §7)` |
| 520 | `## 6. Conflict records (mandate §1.2)` |
| 1001 | `## 7. Superseded figures — dated re-measurement, 2026-12-20` |
| 1181 | `## 8. Retractions — claims this register made and withdraws` |
| 1284 | `## 9. Open items — what this register does not yet know` |
| 1380 | `## 10. Verification block — this register measured, not claimed` |

§7 is the only H2 carrying a date in its heading, which is why today's overlay takes its
own dated H2 (`## 11. … 2026-12-22`) instead of extending §7: extending §7 would silently
move 2026-12-22 measurements under a heading that asserts 2026-12-20. `[EVID]`

**Naming collision, recorded to prevent mis-citation.** The mandate's §7.3 (the required
execution-state report) and this register's §7.3 (line 1047, the three-database
subsection) are different objects with the same label. Cross-references in the execution
report spell out "mandate §7.3" versus "register §7.3" accordingly. The same collision
exists for mandate §9 (the P0 programme) and register §9 (open items, line 1284). `[DOC]`

### 11.7 Live data state — narrowing §7.3

Two size/mtime measurements of the production database were taken inside one hour:

| Path | Bytes | mtime | `-wal` | `-shm` | `-journal` |
| --- | --- | --- | --- | --- | --- |
| `data/lexbrief.db` | 61,882,368 | 2026-12-22T01:29:16 | PRESENT 4,124,152 | PRESENT 32,768 | ABSENT |
| `data/lexbrief.db` | 61,898,752 | 2026-12-22T02:02:12 | **ABSENT** | **ABSENT** | ABSENT |

Delta **+16,384 B in ~33 minutes**, and the WAL sidecars that were present at 01:29 are
absent at 02:02 `[TRAN]` (`s12` section E and `s15`). Two conclusions, both narrow:

1. **Production writes continue throughout P0.** The scheduled tasks are running; the
   database is live. This is the strongest available support for treating all production
   roots as read-only (§7.2 of the mandate) and for the isolation-guard work item rather
   than as evidence of a problem.
2. **Sidecar presence oscillates in both directions**, not only from present to absent. A
   checkpoint removes the sidecars; new writes recreate them. §7.3's statement about WAL
   sidecars is therefore a *window-specific observation* in both directions, and this
   section supersedes any reading of it as a steady-state property of the database.

No query was run against the database for this section; no connection was opened. Only
`os.path` size and mtime were read, which is why the columns are labelled size/mtime and
not state `[EVID]`.

### 11.8 Backup freshness — an instrument defect and its correction

`s12` section E published `BACKUP_NEWEST_5` as
`['manual-20261212T012315-before-evidence-schema.db', 'phase5-verify.db', 'pre-v6-20261215T213224.db', …]`
`[TRAN]`. **Defect:** those are the first five names in *alphabetical* order, not the five
newest by mtime; the label does not describe the output, and a reader would have concluded
the latest backup predates December 20. `s15` replaced the probe with an mtime-sorted one
and measured `data/backups` at **33 entries** whose five most recent are
`lexbrief-20261221T115251911226Z.db` **60,436,480 B @ 2026-12-21T17:22:53**, its `-shm`
(32,768 B) and `-wal` (0 B), `last_backup.txt` (63 B) and the previous day's
`lexbrief-20261220T135252452291Z.db-shm` `[TRAN]`.

**Corrected path finding.** An earlier probe looked for the backup pointer at
`data/last_backup.txt` and found nothing, which produced a short transcript line and a
misleading absence claim. The file exists at **`data/backups/last_backup.txt`**, 63 B, mtime
2026-12-21T17:22:53 `[TRAN]`. Any prose in this repository that cites `data/last_backup.txt`
is citing a path that does not exist; the correct path is the one above. The latest
measured backup is therefore roughly **9 hours old** at the time of the 02:04:21 guard —
current enough that no new backup is required before continuing read-only work, and this
overlay takes no backup action `[EVID]`.

### 11.9 Git and data-preservation state

Measured by `s12` section F with `--no-optional-locks` and re-read here without
re-running `[TRAN]`: `GIT_STATUS_RC 0`, **185 dirty paths** = 148 untracked (`??`) + 36
modified (` M`) + 1 deleted (` D`); HEAD `6ba7850dbc2b5a599232371ecef7dd84b0b78f37`,
2026-12-13 23:42:54 +0530, "P1-01/P1-02 evidence: baseline tag and the clean-clone run";
branch `main`; tracked diff **37 files, +4,406 / −252**; `git ls-files --eol` **364 rows**,
`EOL_LF_WOULD_BE_CRLF 43`, `EOL_MIXED 2`.

The single deleted path is **`todo.md.txt`** — tracked, deleted in the working tree,
104 lines removed in `git diff --stat`, last touched by commit `4c8f99b` (2026-12-13
23:18:01), and an origin-of-project document. Under mandate §7.1 it is owner history, not
scratch, and it is recorded as an open data-preservation item awaiting an owner decision.
**No restore was performed and none will be without instruction.** `[DOC]`

**Line endings: 23 versus 43, both correct.** Twenty-three paths emit
"LF will be replaced by CRLF" during `git status`; `git ls-files --eol` reports **43**
paths with index `i/lf` and worktree `w/crlf`. The figures differ because they count
different things — warnings actually surfaced in one command's stderr versus index/worktree
attribute pairs across the whole tree. They are reported with their generating command
named and are not reconciled to a single number. Any future commit workflow must account
for CRLF conversion, and remains owner-gated. `[EVID]`

### 11.10 Dependency figures: 909 edges versus 729 token occurrences

`§10.9` records `DEPENDENCY_TOKEN_TOTAL 729` with
`DEPENDENCY_TOKENS_NOT_RESOLVING_TO_A_TASK_ID 0` `[DOC]`. A separate parse of the CSV
dependency column for the P0-A subgraph records `RESOLVED_EDGES 909`, `UNRESOLVED 0`,
`SELF_LOOPS []` `[EVID]`. Both stand, because they are different counts: **729 is
occurrences of identifier-shaped tokens** in the `Dependencies` cell text, while **909 is
resolved (task, dependency) edges** after the register's own cross-legacy expansion — one
token can denote several tasks (a family prefix expanding to members) and the legacy
crosswalk adds edges that are not literal tokens in the cell. Neither number is the
register's row count (232) and neither should be quoted as "the number of dependencies"
without its definition. `[EVID]`

The same reconciliation applies to the path-token conflict: **CR-26's 284** distinct
path-shaped tokens across **188 of 232 rows** resolve to nothing on disk (they are
*declared deliverables*, not missing files), whereas §10.9 measured
`DISTINCT_EVIDENCE_TOKENS 275` plus `NON_ID_DEPENDENCY_FRAGMENTS 182`. 284 versus 275+182
is a scope difference (path-shaped tokens in the `Deliverables / evidence` column versus
all tokens in the dependency and evidence columns) that this section does **not** claim to
have resolved to a single figure; the divergence remains open and is recorded as such.
`[DOC]`

Register-level structural facts, re-validated from the actual CSV rather than from memory
`[EVID]`: 12-column header verbatim; 233 lines including header; **232 data rows**; 232
unique IDs; ragged-row count 0; 22 distinct `Phase` values; priority P0 162 / P1 64 / P2 4 /
FUTURE 2; six new ID families summing to **143** (AGT 43, IMP 27, SKL 24, RAG 24, FND 15,
ORCH 10) and fifteen legacy families summing to **89** (SOC 9; GOV/BRAND/WEB/AI 7 each;
MON/RES/EDT/CNT/OPS 6 each; MED/PR/AN/REL 5 each; FUT 2), i.e. `LEGACY_ROWS 89 NEW_ROWS
143`, with `NONLEGACY_WITH_LEGACYREF 101`, `DISTINCT_LEGACY_REF_TOKENS 10` and
`REF_TOKENS_NOT_IN_LEGACY_IDS 0`. **No task ID has been renumbered, merged or deleted.**

### 11.11 Instrument transcripts retained in this directory

The register directory is itself part of the evidence trail, so its inventory is recorded
with its measurement limits. Measured values of `REGDIR_ENTRIES`: **13 at 01:48:46**
(`s12_probe_out.txt`, line 167) and **16 at 02:04:21** (`s15_guard_out.txt`, line 26)
`[TRAN]`. The intermediate values **14 and 15 are unmeasured inference** — an anchored
search of the retained transcripts confirms that `s13_guard_out.txt` and
`s14_guard_out.txt` contain no `REGDIR_ENTRIES` header line at all, so they cannot support
any inventory figure. Only 13 and 16 are measurements; the post-write value is measured by
this run's after-section and nowhere else. `[EVID]`

`s15` measured 16 entries as a **pre-write** snapshot, i.e. before its own transcript
existed, which is why the figure is 16 rather than 17 at that moment and is consistent with
the 13 of `s12` plus three guard transcripts. The sixteen were: `.qoder-office-csv-locks/`,
`AS_BUILT_BASELINE.md`, `BASELINE_TEST_REPORT.md`, `EXECUTIVE_STATUS_REPORT.md`,
`GAP_AND_RISK_REGISTER.md`, `GOAL_DEPENDENCY_GRAPH.md`, `OWNER_DECISIONS_REGISTER.md`,
`SOURCE_RECONCILIATION_REGISTER.md`, `TASK_TRACEABILITY_MATRIX.csv`,
`TASK_TRACEABILITY_MATRIX.md`, `V1_IMPLEMENTATION_ROADMAP.md`, `s11_measure_err.txt`,
`s11_measure_out.txt`, `s12_probe_out.txt`, `s13_guard_out.txt`, `s14_guard_out.txt` —
**15 files and 1 directory** `[TRAN]`.

**stderr cleanliness, per §10.11's literal test.** `s12` carried a 78-byte self-reported
status line; `s13`, `s14` and `s15` all returned **empty** stderr captures, which is the
condition §10.11 requires for a run to be called clean. This run's own stderr capture is
reported in the after-section rather than claimed here `[EVID]`.

`s15`'s transcript is 28 content lines where the instrument's structure predicted 29. The
difference is not a truncation: it is the `LAST_BACKUP_TXT` branch, which probed
`data/last_backup.txt`, did not exist, and therefore emitted nothing — the path correction
in 11.8 is the fix. Two further cosmetic defects in `s15` are recorded rather than hidden:
the backup-candidate tuple repeats `data/backups` (a harmless duplicate), and two `DB`
probes were listed for sidecars that had already checkpointed away `[TRAN]`.

### 11.12 Post-append re-measurement, and why it is not in this section

Per §8.6 no section may measure itself, and §10.11 states the physical reason: a file
cannot carry its own SHA-256. This section therefore publishes nothing about its own
post-append byte count, digest, line count, heading count or marker count. Those values —
together with this run's before/after comparison, the appended block's size, and the
stderr capture status — live in the retained transcript **`s16_append_out.txt`**, written
beside this file by the same instrument that performed the append, in §10.11's form
(before-column recomputed in-process, write refused unless the pre-append digest equals
`b0272a45a65759e051783706935e4edd52b174ff274b2b2832463fcdec1f28d7`, in-memory revert on
mismatch). The expected structural effects, stated as predictions of the instrument and
not as measurements: one additional H2 (11 → 12) and the H3 count rising by the number of
`### 11.n` subsections actually written. `[EVID]`

### 11.13 New open item — OI-39

**OI-39 — the append protocol's stated guard no longer matches the file it guards, and the
drift is now measured three times.** §10.2 requires, immediately before every write, that
`MARKERS 1`, `SENTINEL_LINE [<last line>]` and byte/line/digest values be re-proven. On
2026-12-22 the first two conditions are unsatisfiable for any revision after §10.2, and the
file's own history explains why: the sentinel became a historical description when §10.2
was written. `s13`, `s14` and `s15` each independently measured the divergence, so this is
not an artefact of one probe `[TRAN]`. **Remedy adopted for this overlay:** append at
end-of-file after the last non-empty line, gate the write on the SHA-256 alone, and record
the sentinel's line numbers as description rather than as a target. **Remedy not adopted,
and left to the owner:** rewriting §10.2 to match the current file, which would destroy a
historical measurement and is prohibited by the dated-overlay convention. **What remains
unknown:** whether future tooling that *depends* on a trailing sentinel will be repaired or
retired; no `D-nn` number is invented for that, per §9.6's rule that owner actions are
requests, not gates. `[EVID]`
