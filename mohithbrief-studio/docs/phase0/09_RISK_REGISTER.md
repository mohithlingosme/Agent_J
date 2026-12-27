# 09 — Risk register

**Phase 0 deliverable 9 of 13.** Likelihood/impact rated Low/Med/High for the
MohithBrief Studio programme on this machine as observed 2026-12-16.

| ID | Risk | L | I | Mitigation | Owner |
| --- | --- | --- | --- | --- | --- |
| R-01 | Building on the wrong copy: workspace `Agent_j` has a stale LexBrief 0.1.0, `C:\LexBrief` is live | Med | High | ADR-001 names `C:\LexBrief` as sole codebase of record; Studio docs live in workspace `mohithbrief-studio/`; never edit the stale copy | Implementer |
| R-02 | Recommended stack (Node/Docker/Postgres/Redis/FFmpeg) absent; attempting to install Docker Desktop on an 8 GB laptop starves the model floor (1,500 MB free RAM) | High | Med | ADR-001…004: evolve existing Python/SQLite/Flask stack; installs only by explicit owner decision, one at a time, measured against RAM floor | Owner + implementer |
| R-03 | Scope is very large (14 spec pages, ~34 entities, 9 agents, media pipeline) and will not fit in a single pass | High | Med | Backlog split Phases 1–9 with smallest complete units; first usable release is the text workflow with mock adapter (§15) | Implementer |
| R-04 | Platform API access denied or gated: Meta app review / professional-account linking, LinkedIn partner gates, YouTube quota, Threads, X paid | High | High | Capability matrix with honest states; manual fallback packages; official docs verified at each adapter phase; never simulate success | Owner + implementer |
| R-05 | X API cost conflicts with ₹0 / no-paid-fallback policy | Med | Med | X stays manual-fallback unless owner explicitly approves spend inside the ₹1,000 AI envelope (hard stop ₹800) | Owner |
| R-06 | Secret leakage (env vars, tokens) into logs, panel responses, git, or skill/plugin files | Low | High | DPAPI vault (MB1-03), masked settings, `secret_scan.py` in CI, no-secrets-in-templates test, review before any extension install | Implementer |
| R-07 | Prompt injection through fetched pages/documents steers an agent | Med | Med | Treat external text as untrusted data; adversarial fixtures (MB3-07); no instruction execution from sources | Implementer |
| R-08 | Approval freeze bypass: content edited after approval but hash not re-checked — publishes unapproved change | Low | High | Content hash covers all frozen versions/media/targets/disclosures; publish re-verifies hash before send (MB3-05, MB6-04) | Implementer |
| R-09 | Live DB migration damage (v6→v7 additive) | Low | High | Verified backup first; test on copy; idempotent migration; `PRAGMA foreign_key_check`; rollback = restore pre-migration copy | Implementer |
| R-10 | Uncommitted v6 work lost / baseline confusion | Med | Med | MB1-01 owner commits or confirms; no commit made by assistant unless asked | Owner |
| R-11 | Full suite takes ~15 min on this machine; slow feedback or suite run alongside model job causes false failures | High | Low | Targeted test runs during work; full suite only on idle machine; never while a scheduled pass runs | Implementer |
| R-12 | Stale goal targets or demo values mistaken for real objectives | Med | Med | Goals ship unset or explicitly demo-labelled; tests forbid default targets | Implementer |
| R-13 | Media rights violation (unlicensed footage/music/images; synthetic scenes passed off as footage) | Med | High | Provenance/licence required on every external asset; QC flags; "no authentic footage" wording on synthetic scenes; licence record for FFmpeg build and Remotion tier | Owner + implementer |
| R-14 | Remotion licence threshold crossed if team grows past 3 people | Low | Med | Record Free License eligibility date; re-check at each major phase; budget approval for Company License if needed | Owner |
| R-15 | Browser profile `.edge-perchance-profile` and old scratch scripts in workspace tempt copy/paste into new code | Low | Med | Not inspected; not reused; legacy Perchance driver already removed from live code | Implementer |
| R-16 | UI collage never supplied → design rework at review | Med | Low | Textual direction implemented via tokens; flagged as open input; UI is token-driven so a collage can adjust variables/templates | Owner |
| R-17 | Brand naming mismatch (LexBrief vs MohithBrief) causing inconsistent exports/feeds | Med | Med | Decision recorded in ADR-011; do not rewrite published pages/feeds without instruction | Owner |
| R-18 | Deferred infra chosen now later forces a data-layer rewrite (SQLite → PostgreSQL) | Low | Med | Keep repository boundaries and standard SQL; triggers table in architecture assessment; earlier cloud-migration design kept SQLite-family semantics | Implementer |
| R-19 | Scheduler/model reliability: partial runs and provider latch (B-02, B-10) leave briefs stalled | Med | Low | Existing retry/deferral design; add explicit stage failure reasons and dashboard warnings (MB8-02) | Implementer |
| R-20 | Panel exposed beyond loopback without rate limiting/roles | Low | High | Loopback binding kept; no public listener without explicit decision; rate limit added (S-05); roles before multi-user | Owner + implementer |
| R-21 | Disk growth from DB backups and media assets | Low | Low | Existing backup retention; asset library sizes checked in Phase 5; media in local storage only for now | Implementer |

## Rollback positions

- Schema v7 migration: restore the pre-migration backup (taken by the app's own
  backup path); old code ignores new tables.
- Secrets vault: feature-flagged read path falls back to existing env/token-file
  readiness check; nothing requires a secret to be moved into the vault to run
  existing features.
- Studio UI: routes added beside existing panel; existing morning dashboard
  remains at its current path.
- Any queue/worker change: existing `jobs` rows remain compatible; new job kinds
  are additive.
