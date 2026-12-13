# Existing feature inventory

**Phase 0 deliverable 2 of 13.** What is actually installed in `C:\LexBrief` on
2026-12-13, by module and by user-facing capability. Counts marked "P01-02" were
measured during the desktop-migration audit earlier the same day and are
reproduced here with their source; counts marked "today" were re-measured for
this document.

The 25 workspaces are the owner's own list (§8 of the desktop-migration brief).
They are the useful unit of comparison because the new 16-destination navigation
has to map onto them.

---

## 1. Feature counts

| Layer | Count | Evidence |
|---|---|---|
| CLI verbs | 127 | P01-02 inventory, AST-parsed from `scripts\*.py` |
| Panel routes | 66 | today, `grep -c '@app\.(route\|get\|post)' lexbrief\admin\panel.py` |
| Service modules | 106 | P01-02 |
| Python modules total | 133 | today, `find lexbrief -name '*.py'` |
| Test files | 92 | today |
| Database tables | 32 | today, read-only `sqlite_master` |

## 2. The 25 workspaces

State vocabulary: **exists** = service and at least one surface; **partial** =
schema or one helper only; **new** = nothing.

| # | Workspace | What backs it | State |
|---|---|---|---|
| 1 | Central Control Room | dashboard, `/healthz`, studio hub, jobs, notifications | exists |
| 2 | Source Intelligence | `scraper\*` (9 modules), `scrape.cmd`, source health | exists |
| 3 | News Intelligence | `processing\*`, `ai.generator`, `ai.prompts`, pipeline | exists |
| 4 | Research Workspace | `dossiers` table and `RESEARCHING` state only | **partial** |
| 5 | Evidence and Fact-Checking | `evidence\*` (4 modules), 8 verbs, 4 routes | exists |
| 6 | Editorial Studio | content items, lifecycle, versions, CMS review | exists |
| 7 | Editorial Memory | feedback, profiles, learning, approve/reverse | exists |
| 8 | SEO Studio | `seo\*` (4 modules), 10 verbs, 3 routes | exists |
| 9 | Image Generation and Creative | `creative\*`, 7 verbs, local graphics engine | exists |
| 10 | Thumbnail Studio | one template purpose, no surface | **partial** |
| 11 | Infographic and Visualisation | nothing | **new** |
| 12 | Video Production | `video\*` (5 modules), 14 verbs, 4 routes | exists |
| 13 | Social Media Studio | `social\*`, 17 pack routes, ready folders | exists |
| 14 | Publishing Management | `distribute\*` (11 modules), 12 distribute routes, ledger | exists |
| 15 | Content Calendar | nothing; YouTube pack is weekly, not a calendar | **new** |
| 16 | Analytics and Intelligence | `analytics\*`, 9 verbs, `/studio/analytics` | exists |
| 17 | Audience and Community | nothing | **new** |
| 18 | Media and Asset Library | `creative.library`, 8 verbs, 6 media routes | exists |
| 19 | Content Knowledge Base | `viewer.py`, `view_briefs.py` (exports only) | partial |
| 20 | Automation and Job Queue | `jobs`, `workqueue`, `orchestrator`, `console_guard`, `locks`, `work.cmd`, `maintenance` | exists |
| 21 | Local Model and Free Providers | `ai\*`, `providers\*`, 3 routes | exists |
| 22 | Evaluation and Quality | `evaluation`, `smoke_test`, 10-case golden set | exists |
| 23 | Security and Audit | `admin.auth`, `actionlog`, `privatefile`, `runlog`, `/log` | exists |
| 24 | Backup and Recovery | `backup`, `restore`, 8 verbs, 2 routes, drill record | exists |
| 25 | Cost and Resource Manager | `policy` (₹0), `sysinfo`, `power\*`, `resources.cmd`, policy page | **partial** |

Source for the item counts: `docs\DESKTOP_MIGRATION.md` P01-02, measured
2026-12-13.

## 3. Capabilities that work today, by user task

| User task | Command / surface | Verified state |
|---|---|---|
| Scrape registered sources | `scrape.cmd`, scheduled pass | 2,997 articles stored; runs mostly partial/abandoned (see below) |
| Cluster events and score topics | pipeline | 2,707 events |
| Produce a brief with the local model | `pipeline.cmd`, Ollama | 40 ok briefs; 4 errored; model is DeepSeek-R1 at 2,048 ctx |
| Review / approve / reject | panel `/cms`, `publish.cmd` | implemented with audit rows |
| Build evidence claims | `evidence.cmd`, panel | 496 claims, 546 links |
| Build SEO metadata | `seo.cmd`, panel | 36 records, deterministic checks |
| Generate graphics, carousels | `creative.cmd`, panel | 10 media assets |
| Storyboard and assemble video | `video.cmd`, panel | code complete; ffmpeg currently unavailable |
| Build Instagram and YouTube packs | panel, `distribute.cmd` | folders on disk |
| Publish to Instagram | direct Graph adapter | provider `MANUAL_BROWSER_REQUIRED`; last 4 jobs failed on RAM floor |
| Upload to YouTube | direct adapter + OAuth loopback | provider `TEMPORARILY_UNAVAILABLE` (no credential) |
| Deploy the website | wrangler/git/netlify/custom command | mode `none`; publications table empty |
| Search Console | read-only adapter | no credential; provider unavailable |
| Back up and restore | `backup.py`, `restore.py`, drill | 19 automatic copies; drill record 2026-12-12 |
| Pause all publishing | `/distribute/pause` | 6 control rows; website paused |

## 4. What does **not** exist

- Any X / Twitter adapter, credential slot, host allow-list entry or cost row.
- Any Buffer integration or API key handling.
- LinkedIn publishing (by design: Community Management API is organisation-only);
  only a document-post deck and text package.
- A website CMS, page model, homepage editor or content adapter. The "website"
  channel deploys **brief export HTML** through a configured shell command; it
  does not create or edit site pages.
- A brand identity record (biography, pillars, audience, tone, restricted
  topics, visual system).
- A cloud runtime: no GitHub repository, no Actions workflow, no Worker, no D1,
  no R2, no Pages project. Everything is a Windows scheduled task on this laptop.
- A content calendar across channels (workspace 15 is new).
- A PySide6 application (package not installed).
- A budget above ₹0. `policy.BUDGET_INR = 0.0`, twelve flags are `False`, and
  seven live tables carry `CHECK (cost_inr = 0)`.

## 5. Reliability observations from the live database

These are not opinions; they are rows read today.

- **92 of 153 runs are `abandoned`.** Causes recorded: console-close by the
  guard, maintenance reconciliation of runs with no live process. This is the
  single largest obstacle to "PC off" autonomy.
- **4 Instagram jobs are `error`** with the same cause: free RAM 1,479 MB,
  below the 1,500 MB load floor. The 8 GB host is genuinely at its limit when
  the model is loaded.
- **44 jobs are `deferred`**, almost all `model.extraction` — the queue is doing
  what it was designed to do, but it also shows that the local model is the
  bottleneck for every downstream feature.
- **`publications` is empty.** No channel has ever recorded a platform-confirmed
  publish through this ledger, despite the adapters existing.

## 6. Inventory conclusion

The installed build is strongest exactly where the new brief is most demanding:
evidence, review gates, audit, backups, honest provider states. It is weakest
exactly where the brief now puts the product's centre of gravity: cloud
autonomy, website ownership, X, and cross-channel distribution. The inventory
supports **preserve and extend**, not rewrite.