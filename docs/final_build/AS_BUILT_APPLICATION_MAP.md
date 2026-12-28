# FB-03 — As-built application map

Programme: LexBrief Final Build · task `FB-03` (`inspect`) · class **read-only inventory** of the live tree at `5215b72`.
MEASURED_AT_COMMIT `5215b721109a005af70cbe49972242054041450a` · measured `2026-12-28T06:48+00:00` · probes `_measure_fb03_surface.py` + `_measure_fb01_baseline.py` · machine data `_fb03_measurements.json`, `_fb01_measurements.json` · companion tables `WORKSPACE_AND_API_INVENTORY.csv` (17 rows), `ENGINE_TO_MODULE_TRACEABILITY.csv` (34 rows).

This document describes what **is** built, in the shape it is built, and where the new plan's assumptions do not match the tree.

## 1. Repository and environment inventory

| item | measured |
| --- | --- |
| authoritative workspace | `C:\LexBrief` · branch `main` · HEAD `5215b72` · 11 commits |
| published | `origin/main` = `5215b72`; previous tip kept as `refs/heads/archive/agent-j-main-20261228` = `114e9d5` |
| tracked paths | 724 (414 `.py`; 246 under `lexbrief/`; 159 test files) |
| working tree | ` D todo.md.txt` (owner's deletion, untouched) + new untracked probe files in `docs/final_build/` |
| product LOC in the four console/API modules | `admin/panel.py` 3,909 · `desktop/controllers.py` 2,961 · `studio/api.py` 2,444 · `studio/web.py` 1,955 |
| runtime | Python (`python -I` used for every probe), SQLite in `data/lexbrief.db`, Flask on `127.0.0.1:8790`, PySide6 desktop console, local Ollama on `:11434` |
| live now | Ollama **up** (pid 4044); **no listener on 8790** — Studio panel not running; free RAM 1,706 MB of 8,073 MB vs `DEFAULT_MIN_FREE_RAM_MB = 1500` |
| database | 114 tables, 20,503 rows, 25 non-empty, opened `mode=ro`, write refused |
| backups | 39 files / 819 MB in `data/backups/`, newest 2026-12-27 |

**Lineage answer to "is this the tree Qoder previously touched?"** Comparing `lexbrief/` blob lists of HEAD against the previously published `114e9d5`: all **50** of its files exist here, **38 byte-identical**, **12 differing**, **196 exist only in HEAD**, **0 lost**. Same tree, superseded content — not a fork, not a rewrite.

## 2. Three delivery surfaces, not one

| surface | entry | route/render count | notes |
| --- | --- | --- | --- |
| Studio JSON API | `lexbrief/studio/api.py` | **98** routes | blueprint `studio_api` (`studio_api_bp`), registered at `lexbrief/admin/panel.py:2922` |
| Studio pages | `lexbrief/studio/web.py` | **54** routes | blueprint `studio_panel` (`studio_bp`), registered at `:2923` |
| Legacy admin console | `lexbrief/admin/panel.py` | **66** routes | no blueprint; 3,909-line module |
| Desktop console | `lexbrief/desktop/` (`__main__.py`, `app.py`, `controllers.py`) | **19 destinations**, 0 HTTP routes | `QApplication` in `desktop/app.py` and `desktop_eval.py` |

Total **218 route declarations** across 3 modules. **2 blueprints defined, both registered — 0 orphaned blueprints.** 67 modules have a `main()`/`__main__` guard.

The desktop surface is **one generic renderer**: `DESTINATIONS` at `lexbrief/desktop/controllers.py:92` declares 19 entries (`id`, `order`, `title`, `description`), indexed by `_DEST_BY_ID` (`:197`), and `_make_workspace()` (`:501`) builds every one of them from whatever `sections` a controller hands it — columns come from the first non-empty section, `actions` is hardcoded `[]` at workspace level, state is derived from section states. The view (`desktop/app.py:414`) renders **section**-level actions and dispatches through `DesktopController.perform_action`.

Consequence for `FB-20`/`FB-21` (UI validation): destination *coverage* is uniform by construction, so counting destinations proves nothing. Per-destination capability is a runtime property of which sections are non-empty, and **cannot be established statically** — it needs the harness.

### Destination → own-route join (`WORKSPACE_AND_API_INVENTORY.csv`, `dest_*` columns)

Matching each of the 19 destination ids to route paths/that name it:

| destinations with their own Flask routes | own-path count | destinations with none |
| --- | --- | --- |
| `research` | 15 | `autopilot`, `news`, `legal`, `editorial`, `website`, `linkedin`, `facebook`, `xthreads`, `calendar`, `system`, `global`, `notifications:pending` |
| `brand` | 12 | |
| `instagram` | 11 | |
| `knowledge` | 7 | |
| `youtube` | 7 | |
| `analytics` | 6 | |
| `seo` | 3 | |

**7 of 19 destinations have a route surface; 12 do not.** Those 12 are served by the desktop controller reading the store directly, or not served at all. Which of the two is the single most valuable question `FB-20` can ask, and it is unresolved here.

⚠ **Correction to an interim FB-03 figure.** The workspace inventory's first pass matched the 17 manifest `UI-*` workspace names to modules and routes by shared English tokens. Six workspaces came back with an identical `163` routes each — the signature of a generic-token match, not a measurement. The CSV now carries `join_confidence` on every row and the token-derived columns must be read through it: **0 of 17 `UI-*` ids join to any desktop destination id**, only 3 join by title, and 3 match no module at all. The manifest's workspace taxonomy and the implemented navigation are **different taxonomies**, not a subset. `FB-04` must re-anchor the UI register on the 19 implemented destinations or rename the destinations; either way this is a register defect, not an implementation gap.

## 3. Engine reality — `ENGINE_TO_MODULE_TRACEABILITY.csv`

The 34 `logical_engine_catalogue` entries were re-tested rather than re-quoted: every module path the prior P0 gate claimed was checked against `git ls-files` at this HEAD, and every persistence table it cited was re-counted in the live DB.

| result | count |
| --- | --- |
| claimed module paths still present | **33 of 34 → `agree = yes`, 0 path drift** |
| engine with no module claim at all | 1 — `ENG-05 Skill Execution` (`prior_p0_status: missing`) |
| present, tested, **with non-zero live rows** | **12** |
| present, tested, live tables all at **0 rows** | **21** |
| product modules containing `NotImplementedError` | **0** |
| modules containing TODO/FIXME | 44 |

The 12 with live evidence are the app's actual centre of gravity: `ENG-01` AI gateway (providers 19, provider_calls 312), `ENG-02` routing (model_prices 3), `ENG-04` agent runtime (**agent_runs 338**), `ENG-15` evidence (evidence_links 1,992 / claims 1,764 / citations 272), `ENG-17` events (events 4,605), `ENG-19` content strategy (content_items 109), `ENG-21` generation (briefs 109), `ENG-23` creative (media_assets 15), `ENG-25` publishing (publications 5), `ENG-27` API management (providers 19), `ENG-28` workflow (jobs 72), `ENG-30` approval/policy (publish_controls 6).

Read `ENG-04` carefully: **338 `agent_runs` rows against 0 `agents` rows.** The runtime executes and records; the registry it would consult is empty. That is the single clearest statement of what this application currently is — a working pipeline with a hard-coded or default agent path, and an unbuilt catalogue.

The 21 zero-row engines are not failures: they are tables that exist, code that exists, tests that exist, and no accumulated production data — `workflow_runs` 0, `knowledge_entries` 0, `source_registry` 0, `research_sources` 0, `ml_evaluations` 0, `media`/`video_projects` 0 (except 15 assets), `channel_connectors` 0, `secret_refs` 0.

## 4. Agent, specialist and skill runtime-carrier assessment

FB-09…FB-16 certify 13 core roles + 30 domain profiles + 24 skills = **67 catalogue entries**. Carrier probe, all plausible table names and any naming:

| carrier | state |
| --- | --- |
| `agents` | table **exists**, correct columns (`agent_id,name,role,description,enabled,provider,model,prompt_version,tools_json`), **0 rows** |
| `expert_profiles` | exists, **0 rows** |
| `brand_profiles` | exists, **0 rows** |
| `editorial_profiles` | exists, **0 rows** |
| `profile_proposals` | exists, **0 rows** |
| `knowledge_entries` | exists, **0 rows** |
| `source_registry` | exists, **0 rows** |
| `skills` / `prompts` / `tools` / `tool_registry` | **no such table** |
| `AGT-CORE%` occurrences in the live DB | 0 |
| modules under `lexbrief/` mentioning `skill` | 0 |
| catalogue ID prefixes found in `lexbrief/` | 0 of 9 |

**Conclusion, unchanged from FB-00 and now strengthened by the wider table sweep: no runtime carrier exists for any of the 67 entries.** FB-00 proved it by ID-absence in source; FB-03 proves it by row-absence across every plausible persistence target, and by `ENG-05` being the one engine with no module claim.

Two structural notes FB-09 should carry:
1. The profile *tables* exist while the *registry* tables do not. Whoever builds the carrier extends 5 tables and creates 1 (or a `skills` table + a `prompts` table), which is a migration decision — and migrations are D-5-blocked.
2. `docs/agents/AGENT_REGISTRY_AND_CONTRACTS.md` defines 14 agent IDs (`O`, `T`, `C`, `L`, `W`, `E1`…`E6`, `EIC`, `J`, `S`, `QC`, `LR`, `PUB`, `ANA`, `IR`) with permission classes at release status `R0`, none of which are the manifest's `AGT-CORE-01`…`13`. That is a **fourth ID space** for the same concept. `FB-09` cannot "verify classifications" until one register is designated authoritative (owner decision D-2).

## 5. Implementation gaps and blocked capabilities (exact list)

| # | gap | measured basis | blocks |
| --- | --- | --- | --- |
| 1 | No carrier for 67 catalogue entries | §4: 0 rows / no table / 0 ID occurrences | FB-09…FB-16 |
| 2 | "Fail closed if a test points to production data" unimplemented | §FB-01: 3 named guards absent; conftest deletes the override | FB-02, FB-05 |
| 3 | 12 of 19 destinations have no route surface | §2 join | FB-20, FB-21 |
| 4 | `agent_runs` 338 rows against `agents` 0 rows | §3 `ENG-04` | FB-09, FB-11, FB-12 |
| 5 | `schedules`, `incidents`, `audit_log` have no tables | `entry.scheduler_tables` = None | FB-07, FB-08, FB-18 |
| 6 | Stale `running` job with an expired lease | `DCRldBX0K91E`, lease expired `06:24:49`, row still `running` | FB-08 |
| 7 | `mig_P02-01` queued 348 h with `max_attempts=0`, `timeout_seconds=0` | §FB-01 §5 | FB-08 |
| 8 | 16 modules bypass the storage layer with direct `sqlite3.connect` | `admin/panel.py`, `startup.py`×4, `backup.py`×3, `restore.py`×5, 10 eval harnesses | FB-02, FB-05, FB-18 |
| 9 | No metered-route configuration path | 0 of 6 cloud vars in settings surface; `secret_refs` 0; no `.env`; vault dir absent | FB-06, FB-23, OD-02/03 |
| 10 | Manifest UI taxonomy (17 `UI-*`) does not join the implemented taxonomy (19 destinations) | §2 ⚠ note | FB-04, FB-20 |
| 11 | `UJ-01`…`UJ-09` reused for different journeys in the two registers | FB-00 §6 | FB-04, FB-19 |
| 12 | 21 of 34 engines have no live data at all | §3 | FB-17…FB-24 evidence depth |
| 13 | Three disagreeing migration ledgers | `schema_migrations` 12 rows · max version 17 · `user_version` **0** | FB-18, D-5 |
| 14 | 44 modules carry TODO/FIXME | §3 | quality gate FB-24 |

Not gaps, stated to prevent over-counting: `NotImplementedError` count is **0** in 246 modules; no orphaned blueprints; the cloud transport (`ai/cloud.py`), the host allow-list (`policy.CLOUD_MODEL_HOSTS`), vault-by-name secrets and the FX/budget guards are all implemented, and provider state `unchecked` is the designed state for a metered route.

## 6. Queue and scheduled-task diagnosis

`docs/manifest_v1/QUEUE_DIAGNOSIS.md` measured 55 open rows and one `ok` completion on 2026-12-19. Re-measured at this HEAD:

| item | then | now |
| --- | --- | --- |
| open rows (deferred + queued) | 55 | **55** (54 deferred + 1 queued) |
| `running` | 0 | **1** — stale lease, `lease_owner=panel` |
| `error` | — | **5** (last `2026-12-19T02:07:43`) |
| oldest open | 394.34 h | **395.47 h** |
| last `ok` | 2026-12-19T02:07:23 | unchanged |
| scheduled tasks | 2, `LexBrief Journalist` exiting `0xC000013A` | 2 Ready; `Journalist` last result **1**, `Work Selector` last result **0**, both ran today |

Backlog growth is flat (newest deferred created `2026-12-27T12:31:15`), the queue is not draining, and a panel-owned lease expired unclaimed. The `0xC000013A` (3221225786, `STATUS_CONTROL_C_EXIT`) pattern recorded by FB-00 has changed shape: the task is now exiting `1` and a job row is stranded in `running`. **D-1 (drain / cancel / leave) remains an owner decision; nothing was cancelled, drained or expired in this Goal.**

## 7. Task-register reconciliation at the current HEAD

`_generate_prior_reconciliation.py` was **re-run against `5215b72`**, not carried over. Result: `OK rows=218 pending=0 unmapped=151` with an aggregate **identical** to the `0d68f3b` pass — `working_with_limitations` 85 · `proposed` 67 · `unknown` 26 · `not_implemented` 18 · `deferred` 11 · `partially_implemented` 6 · `verified_working` 5.

That is the reconciliation finding: HEAD moved by exactly one docs commit, so the crosswalk of prior work is unchanged; **the blockers are what moved.**

| FB-00 gap | status now |
| --- | --- |
| **G-6** evidence not in version control | **CLOSED** — pack committed in `5215b72`, published to `origin/main` |
| **G-5** two repos, no shared history | **OVERTAKEN** — resolved by the authorised force-push; `archive/agent-j-main-20261228` retains the old tip |
| G-1 carrier | unchanged, widened by §4/§5-5 |
| G-2 no live evidence | unchanged — no test executed in this Goal |
| G-4 queue | worsened by one row (stale `running`) |
| G-8/G-10/G-11 (ID spaces, `UJ-*` collision, dropped provider journeys) | unchanged, plus a **new** fifth namespace: 14 audit agent IDs vs 13 `AGT-CORE-*` |
| G-9 three migration ledgers | unchanged; `user_version = 0` re-confirmed |

## 8. Dependency graph and recommended next Goal

Verified-dependency walk, using what is measured rather than what the plan's `depends_on` field implies:

```
FB-00 ──► FB-01 ✔ done here ──► FB-02  (suite baseline; now unblocked — HEAD is committed)
      └─► FB-03 ✔ done here ──► FB-04  traceability (needs the §5-10/§5-11 register repair)
                                   └─► FB-05 harness ─► FB-06 FB-07 FB-08
FB-09…FB-16 certification ──► BLOCKED on §4 carrier, not on FB-05
                              └─ needs: D-2 (which agent register governs) + a migration decision (D-5)
FB-17…FB-24 ──► BLOCKED on FB-05 evidence surfaces (§5-5: no incidents/audit/schedules tables to write into)
FB-25…FB-26 ──► BLOCKED on FB-17/FB-18 and on D-1 queue disposition
```

Recommended next Goal: **`FB-02` alone** — a test-suite baseline against committed HEAD `5215b72` — executed with the fingerprint discipline in `TEST_ISOLATION_PROOF.md` §4. It is now genuinely unblocked (G-6 closed means the SHA is reproducible, which FB-00 §7 said it was not), it produces the first real evidence for FB-04/FB-05, and it mutates nothing if the pre/post fingerprints match. It still needs **your explicit go-ahead**, because it is the first action in this programme that runs application code, and because §5-2 shows no guard would catch a rogue test.

If you would rather not run code yet, the alternative next step is **`FB-04`-lite**: repair the two register defects that are pure bookkeeping (§5-10 UI taxonomy, §5-11 `UJ-*` namespace) — no execution, no owner gate, and it is strictly upstream of every certification task.

## 9. Unverified after FB-03

- Section-level action availability per destination, and which of the 12 route-less destinations are genuinely served — needs a running console.
- Whether `agent_runs` 338 rows were produced by the default path or by any registry row since deleted.
- The 4 `NotImplementedError`-free modules' internal branch coverage — LOC/TODO counts are not depth measures.
- `docs/evidence/` contents were not re-verified; only `docs/reconciliation/IMPLEMENTATION_STATUS_MATRIX.csv` claims were re-tested.
- No test was run, so no capability here is `production_live_verified`. Everything in §3 tops out at `isolated_integration` at best.
