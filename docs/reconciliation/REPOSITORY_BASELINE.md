# Repository Baseline - authoritative tree (P0-01, re-baselined after OD-01)

Generated 2026-12-27T21:35:36 +0530 by `docs/reconciliation/_generate_p04.py`. Owner decision OD-01 on 2026-12-27 established `C:\LexBrief` as authoritative and `https://github.com/mohithlingosme/Agent_J` as the publishing target, which matches the pre-existing ADR-001.

## Git state

| Measure | Value |
| --- | --- |
| HEAD | `30389d4eeb133904ec330aaadbaab366a29b8760` |
| Branch | main |
| Commits | 9 |
| Tracked files | 698 |
| Remotes | 0 (none configured) |
| Dirty paths | 12 = 1 untracked + 10 modified + 1 deleted |

## Working-set status after the owner-authorised commit series

Nothing that the running system imports is uncommitted: **0 of 214 `lexbrief/` modules** and **0 of 159 test files** are untracked, and **0 product files are modified**. The owner authorised the commit series on 2026-12-27; it was made with `-c user.name` / `-c user.email` overrides on the command line only, so no git config was written.

The only modified files here are this audit's own outputs, rewritten by the run that produced them (10 paths); they are committed as a separate housekeeping step so the pack never disagrees with HEAD.

Still outstanding: `todo.md.txt` is deleted on disk and that deletion is deliberately unstaged (owner decision pending); `docs/onboarding/` is deliberately excluded.

The risk that remains is copies, not commits. With 0 remote(s) configured, 698 tracked files exist on one disk only, and the history is 9 commits deep on `main`.

## Scale

| Measure | Value |
| --- | --- |
| `lexbrief/` modules | 214 |
| Application lines of code | 140812 |
| Test files | 159 |
| Test lines | 78185 |
| Modules with a test reference | 183 of 214 |
| Database tables | 115 |

## Relation to the published Agent_J snapshot

Measured in this same run against `C:\Users\mohit\OneDrive\Desktop\Agent_j`: 49 `lexbrief/` modules there and 20 test files, against 214 modules and 159 test files here. Set relations on module paths: `COMMON 49`, `ONLY_IN_AGENT_J 0`, `ONLY_IN_C_LEXBRIEF 165` - a strict subset, so the GitHub tree cannot be a newer implementation of anything here. ADR-001 already described it as "a stale LexBrief 0.1.0 copy with no git" on 2026-12-16; this audit re-measured that claim and it holds.
