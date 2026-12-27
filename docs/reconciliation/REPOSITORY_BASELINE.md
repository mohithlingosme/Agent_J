# Repository Baseline - authoritative tree (P0-01, re-baselined after OD-01)

Generated 2026-12-27T18:54:33 +0530 by `docs/reconciliation/_generate_p04.py`. Owner decision OD-01 on 2026-12-27 established `C:\LexBrief` as authoritative and `https://github.com/mohithlingosme/Agent_J` as the publishing target, which matches the pre-existing ADR-001.

## Git state

| Measure | Value |
| --- | --- |
| HEAD | `6ba7850dbc2b5a599232371ecef7dd84b0b78f37` |
| Branch | main |
| Commits | 3 |
| Tracked files | 364 |
| Remotes | 0 (none configured) |
| Dirty paths | 186 = 149 untracked + 36 modified + 1 deleted |

## The material risk this audit found

Of 214 modules under `lexbrief/`, **55 are untracked** - they exist on disk and are imported by the running system but have never been committed. Of 159 test files, **66 are untracked**. Deleted file pending owner decision: `todo.md.txt`.

Modified tracked files: 36, including `.env.example`, `CHANGELOG.md`, `README.md`, `docs/RUNBOOK.md`, `lexbrief/admin/panel.py`, `lexbrief/admin/static/panel.css`, `lexbrief/admin/templates/base.html`, `lexbrief/ai/gateway.py`, `lexbrief/ai/generator.py`, `lexbrief/config.py`, `lexbrief/creative/library.py`, `lexbrief/jobs.py`.

Consequence: this tree has no off-site copy and no commit covering the majority of its current capability. Before any publishing step, the owner should authorise a local commit of the untracked source and tests. Nothing was staged, committed or pushed by this audit.

## Scale

| Measure | Value |
| --- | --- |
| `lexbrief/` modules | 214 |
| Application lines of code | 140812 |
| Test files | 159 |
| Test lines | 78180 |
| Modules with a test reference | 183 of 214 |
| Database tables | 115 |

## Relation to the published Agent_J snapshot

Measured in this same run against `C:\Users\mohit\OneDrive\Desktop\Agent_j`: 49 `lexbrief/` modules there and 20 test files, against 214 modules and 159 test files here. Set relations on module paths: `COMMON 49`, `ONLY_IN_AGENT_J 0`, `ONLY_IN_C_LEXBRIEF 165` - a strict subset, so the GitHub tree cannot be a newer implementation of anything here. ADR-001 already described it as "a stale LexBrief 0.1.0 copy with no git" on 2026-12-16; this audit re-measured that claim and it holds.
