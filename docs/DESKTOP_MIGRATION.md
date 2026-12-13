# Desktop migration — working document

This is the living record of the move from the Flask panel to a native
PySide6/Qt desktop application, written against the owner's ten-phase
specification. The task list lives in `docs\DESKTOP_MIGRATION_BACKLOG.md`; the
hourly selector (`scripts\work.cmd tick`) claims one task at a time and the
append-only log is `docs\DESKTOP_MIGRATION_LOG.md`.

Two rules decide every entry below:

1. A number appears only after it has been measured on this machine, with the
   moment it was measured.
2. Existing data, settings and the working journalist pass survive every step.
   The browser may remain a delivery channel; it is not the application.

## Phase 1 — Repository audit and migration plan (in progress)

### P01-01 — Pre-migration backup and source snapshot (done 2026-12-13)

Taken with the SQLite backup API from a read-only handle, so the copy is a
transactionally consistent snapshot even with WAL enabled. Both artifacts are
outside the install tree, in `C:\LexBrief-backups\`.

| Artifact | File | Size | SHA-256 |
|---|---|---|---|
| Database snapshot | `C:\LexBrief-backups\lexbrief-db-20261213T103008Z.db` | 38,506,496 B (36.7 MiB) | `39d5d6cfc12b320e1d4f46b7a9c8e02c7de7badc05647a224629de6b80f6f242` |
| Source and content archive | `C:\LexBrief-backups\lexbrief-src-20261213T103008Z.zip` | 2,741,903 B (2.6 MiB) | `1401bf076a74e0613b0a697a1d4c597e6e4d898cc4b32dc7ed77ba9ce3d70862` |

The snapshot's `PRAGMA integrity_check` returned `ok`, and the copy holds the
live rows at that moment: 2,949 articles, 2,664 events, 41 briefs, 150 runs and
48 jobs. The live file hashed `c6ed52b2e8db24c880279399ef9c9748355eebc4b1dde56fcac4b14308cd40bb`
at the moment of the copy; the two hashes differ because the snapshot is a
page-level copy taken while the WAL was open, not a byte-for-byte file copy —
the row counts and integrity check are the evidence for the copy, not hash
equality.

The archive holds 354 files: `lexbrief\`, `scripts\`, `tests\`, `docs\`,
`evaluation\`, the generated content under `data\media\` and `data\social\`
(18 files: 4 card images and the Instagram and YouTube packs), and the
top-level `requirements.txt`, `requirements-dev.txt`, `pytest.ini`, `README.md`,
`CHANGELOG.md`, `TODO.md`. Excluded on purpose: `.venv\` (rebuildable),
`data\raw\` (16 MB of crawl backups that already exist on disk beside the
database), the 543 MB of automatic copies in `data\backups\` (rotated by the
platform itself), `.scratch\` (working files, not product), `__pycache__\` and
`.pyc`.

Restore path for this snapshot: stop any pass, copy the `.db` file over
`data\lexbrief.db` (and delete the `-wal`/`-shm` pair), then run
`scripts\restore.cmd drill` to prove it opens.

### P01-02 — Feature inventory against the 25 workspaces (done 2026-12-13)

The owner's specification names 25 modules in section 8; they are the workspaces below. This install currently exposes **127 CLI verbs**, **66 panel routes** and **106 service modules**; every one of them is listed exactly once with its destination workspace, and the generator refuses to emit the table if any item is missing (`.scratch\p01_02_inventory.py` parses `ast` and Flask decorators, never imports the app).

The tables read 122 verbs and 105 modules when P01-02 closed. The lean-mode
feature of 2026-12-13 16:19 IST added `resources.cmd` (5 verbs) and
`lexbrief\resources.py`, so the numbers above are the current ones; the
generator exits zero for them, and the close note in the backlog keeps the
earlier figure as the historical measurement it was.

#### The 25 workspaces and what already backs them

| # | Workspace (spec §8 name) | Existing backing | State |
|---|---|---|---|
| 1 | Central Control Room | `admin.panel`, `admin.desktop`, `cli`, `config`, `notifications`, `storage/*`; dashboard, healthz, studio hub routes | exists (19 items) |
| 2 | Source Intelligence | `scraper/*` (9 modules), `scripts\scrape.py`, `analytics.sources` | exists (11 items) |
| 3 | News Intelligence | `processing/*`, `ai.generator`, `ai.prompts`, `pipeline.cmd` | exists (11 items) |
| 4 | Research Workspace | **schema only**: `dossiers` table, `claims.dossier_id`, `RESEARCHING` lifecycle state; no service, verb or route | partial (0 items) |
| 5 | Evidence and Fact-Checking System | `evidence/*` (4 modules), `evidence.cmd` (8 verbs), 4 panel routes | exists (17 items) |
| 6 | Editorial Studio | `content.items/lifecycle/backfill/sync`, `cms` review page, `/studio/move`, `pipeline.cmd review-brief` | exists (15 items) |
| 7 | Editorial Memory | `content.feedback`, `content.profiles`, `analytics.learning`, `analytics.cmd propose/diffs`, 3 approve/reverse routes | exists (8 items) |
| 8 | SEO Studio | `seo/*` (4 modules), `seo.cmd` (10 verbs), 3 routes | exists (17 items) |
| 9 | Image Generation and Creative Studio | `creative.studio/render/templates`, 7 `creative.cmd` verbs, `providers.flux` | exists (11 items) |
| 10 | Thumbnail Studio | **one template purpose** (`creative/templates.py` YouTube thumbnail background); no surface | partial (0 items) |
| 11 | Infographic and Visualisation Studio | **none** | new (0 items) |
| 12 | Video Production Studio | `video/*` (5 modules), `video.cmd` (14 verbs), 4 routes | exists (23 items) |
| 13 | Social Media Studio | `social/*` (4 modules), Instagram and YouTube pack routes (17), pack media route | exists (22 items) |
| 14 | Publishing Management | `distribute/*` (11 modules), `publishing`, `publish.cmd`, `distribute.cmd`, 12 routes, approve/reject | exists (42 items) |
| 15 | Content Calendar | **none**: the YouTube pack is weekly, not a calendar | new (0 items) |
| 16 | Analytics and Intelligence | `analytics.store/reports/searchconsole`, `analytics.cmd` (9 verbs), `/studio/analytics` | exists (14 items) |
| 17 | Audience and Community Management | **none** | new (0 items) |
| 18 | Media and Asset Library | `creative.library`, 8 `creative.cmd` verbs, 6 media routes | exists (15 items) |
| 19 | Content Knowledge Base | `viewer.py`, `scripts\view_briefs.py` (reads exports only) | partial (2 items) |
| 20 | Automation and Job Queue Engine | `jobs`, `workqueue`, `orchestrator`, `console_guard`, `locks`, `admin.jobs`, `work.cmd`, `run_journalist`, `maintenance`, `/jobs/<id>` | exists (18 items) |
| 21 | Local Model and Free Provider Manager | `ai.client/gateway`, `providers/*`, `bench`, `bench_deepseek`, `providers.cmd`, 3 routes | exists (11 items) |
| 22 | Evaluation and Quality Centre | `evaluation`, `evaluation_cli`, `smoke_test`, `evaluate.cmd` | exists (4 items) |
| 23 | Security and Audit Centre | `admin.auth`, `actionlog`, `privatefile`, `runlog`, login/logout, `/log` | exists (11 items) |
| 24 | Backup and Recovery Centre | `backup`, `restore`, `restore_cli`, `restore.cmd` (8 verbs), 2 routes, `publish.cmd backup` | exists (15 items) |
| 25 | Cost and Resource Manager | `policy` (`BUDGET_INR`), `sysinfo`, `power/*`, `resources.cmd` (5 verbs: lean pause and laptop report), `startup bench`, `check_power`, policy page | partial (13 items) |

Five workspaces have no working surface yet — 4 and 10 own a schema table and one template purpose respectively, 11, 15 and 17 own nothing — and two more are thin (19, 25). They are not empty rows: the table says exactly which foundation exists, so the desktop phases know what they inherit rather than starting from a claim of zero.

The item count is verbs, routes and modules together. Routes are mapped by the function they perform, not by the page they sit on, so a page built from more than one workspace appears in more than one row on purpose: `/cms` is the Editorial Studio review screen, its verify and report posts are Evidence, and its approve and reject posts are Publishing.

#### CLI inventory

One row per script-and-destination group; each verb is named once.

| Script | Verbs | Destination |
|---|---|---|
| `scripts\admin.cmd` | `serve` · `status` | 1 — Central Control Room |
| `scripts\desktop_app.py` | single command | 1 — Central Control Room |
| `scripts\startup.cmd` | `check` · `path` | 1 — Central Control Room |
| `scripts\scrape.cmd` | single command | 2 — Source Intelligence |
| `scripts\pipeline.cmd` | `process-new` · `generate-briefs` · `list-briefs` · `status` | 3 — News Intelligence |
| `scripts\evidence.cmd` | `summary` · `claims` · `show` · `backfill` · `verify` · `status` · `report` · `identifiers` | 5 — Evidence and Fact-Checking System |
| `scripts\content.cmd` | `states` · `list` · `show` · `move` · `lock` · `backfill` · `gaps` · `sync` | 6 — Editorial Studio |
| `scripts\pipeline.cmd` | `review-brief` | 6 — Editorial Studio |
| `scripts\analytics.cmd` | `propose` · `diffs` | 7 — Editorial Memory |
| `scripts\seo.cmd` | `summary` · `show` · `build` · `ready` · `audit` · `sitemap` · `jsonld` · `overlaps` · `links` · `demand` | 8 — SEO Studio |
| `scripts\creative.cmd` | `probe` · `templates` · `plan` · `make` · `gallery` · `flux-probe` · `flux` | 9 — Image Generation and Creative Studio |
| `scripts\video.cmd` | `tools` · `formats` · `list` · `show` · `scenes` · `script` · `open` · `storyboard` · `frames` · `preview` · `subtitles` · `assemble` · `plan` · `run` | 12 — Video Production Studio |
| `scripts\distribute.cmd` | `status` · `plan` · `package` · `push` · `ship` · `mark-posted` · `auto` · `log` · `check` · `youtube-authorize` | 14 — Publishing Management |
| `scripts\pipeline.cmd` | `export-briefs` | 14 — Publishing Management |
| `scripts\publish.cmd` | `list-pending` · `list-published` · `approve` · `reject` · `log` | 14 — Publishing Management |
| `scripts\analytics.cmd` | `status` · `health` · `list` · `show` · `snapshot` · `import` · `search-console` · `report` · `log` | 16 — Analytics and Intelligence |
| `scripts\creative.cmd` | `library` · `show` · `select` · `review` · `note` · `verify` · `incoming` · `prune` | 18 — Media and Asset Library |
| `scripts\view_briefs.cmd` | single command | 19 — Content Knowledge Base |
| `scripts\maintenance.cmd` | single command | 20 — Automation and Job Queue Engine |
| `scripts\run_journalist.cmd` | single command | 20 — Automation and Job Queue Engine |
| `scripts\work.cmd` | `status` · `list` · `next` · `tick` · `claim` · `done` · `release` · `sync` | 20 — Automation and Job Queue Engine |
| `scripts\bench_deepseek.cmd` | single command | 21 — Local Model and Free Provider Manager |
| `scripts\providers.cmd` | single command | 21 — Local Model and Free Provider Manager |
| `scripts\eval.cmd` | `run` | 22 — Evaluation and Quality Centre |
| `scripts\smoke_test.py` | single command | 22 — Evaluation and Quality Centre |
| `scripts\admin.cmd` | `setup` · `reset-password` · `protect` | 23 — Security and Audit Centre |
| `scripts\publish.cmd` | `backup` | 24 — Backup and Recovery Centre |
| `scripts\restore.cmd` | `status` · `list` · `show` · `drill` · `ensure` · `snapshot` · `verify` · `restore` | 24 — Backup and Recovery Centre |
| `scripts\check_power.cmd` | single command | 25 — Cost and Resource Manager |
| `scripts\resources.cmd` | `status` · `lean` · `apps` · `close` · `startup` | 25 — Cost and Resource Manager |
| `scripts\startup.cmd` | `bench` | 25 — Cost and Resource Manager |

#### Panel route inventory

| Routes | Destination |
|---|---|
| `/` | 1 — Central Control Room |
| `/healthz` | 1 — Central Control Room |
| `/studio` | 1 — Central Control Room |
| `/cms/<brief_id>/verify`<br>`/cms/<brief_id>/report.md` | 5 — Evidence and Fact-Checking System |
| `/studio/evidence`<br>`/studio/evidence/verify`<br>`/studio/evidence/claim` | 5 — Evidence and Fact-Checking System |
| `/cms` | 6 — Editorial Studio |
| `/studio/move` | 6 — Editorial Studio |
| `/studio/analytics/approve`<br>`/studio/analytics/reject`<br>`/studio/analytics/reverse` | 7 — Editorial Memory |
| `/studio/seo`<br>`/studio/seo/build`<br>`/studio/seo/ready` | 8 — SEO Studio |
| `/studio/video/open`<br>`/studio/video/storyboard`<br>`/studio/video/run`<br>`/studio/video` | 12 — Video Production Studio |
| `/instagram`<br>`/instagram/generate`<br>`/instagram/<brief_id>/<pack_stamp>`<br>`/instagram/<brief_id>/<pack_stamp>/choose`<br>`/instagram/<brief_id>/<pack_stamp>/regenerate`<br>`/instagram/<brief_id>/<pack_stamp>/review`<br>`/instagram/<brief_id>/<pack_stamp>/delete`<br>`/instagram/<brief_id>/<pack_stamp>/ready`<br>`/instagram/<brief_id>/<pack_stamp>/posted`<br>`/instagram/<brief_id>/<pack_stamp>/open-folder` | 13 — Social Media Studio |
| `/media/instagram/<path:filename>` | 13 — Social Media Studio |
| `/youtube`<br>`/youtube/generate`<br>`/youtube/<pack_name>`<br>`/youtube/<pack_name>/download`<br>`/youtube/<pack_name>/delete`<br>`/youtube/<pack_name>/ready`<br>`/youtube/<pack_name>/open-folder` | 13 — Social Media Studio |
| `/cms/<brief_id>/approve`<br>`/cms/<brief_id>/reject` | 14 — Publishing Management |
| `/distribute`<br>`/distribute/pause`<br>`/distribute/resume`<br>`/distribute/auto`<br>`/distribute/packages`<br>`/distribute/ship`<br>`/distribute/<platform>/<brief_id>/mark-posted`<br>`/distribute/<platform>/<brief_id>/open-folder` | 14 — Publishing Management |
| `/studio/analytics` | 16 — Analytics and Intelligence |
| `/studio/media`<br>`/studio/media/select`<br>`/studio/media/licence`<br>`/studio/media/verify`<br>`/studio/media/file/<asset_id>`<br>`/studio/media/open-folder` | 18 — Media and Asset Library |
| `/jobs/<job_id>` | 20 — Automation and Job Queue Engine |
| `/providers`<br>`/providers/sync`<br>`/providers/check` | 21 — Local Model and Free Provider Manager |
| `/log` | 23 — Security and Audit Centre |
| `/login` | 23 — Security and Audit Centre |
| `/logout` | 23 — Security and Audit Centre |
| `/backup` | 24 — Backup and Recovery Centre |
| `/restore/drill`<br>`/restore/ensure` | 24 — Backup and Recovery Centre |
| `/policy` | 25 — Cost and Resource Manager |

#### Service module inventory

| Module | Destination |
|---|---|
| `lexbrief/__init__.py` | 1 — Central Control Room |
| `lexbrief/__main__.py` | 1 — Central Control Room |
| `lexbrief/admin/desktop.py` | 1 — Central Control Room |
| `lexbrief/admin/panel.py` | 1 — Central Control Room |
| `lexbrief/cli.py` | 1 — Central Control Room |
| `lexbrief/config.py` | 1 — Central Control Room |
| `lexbrief/notifications.py` | 1 — Central Control Room |
| `lexbrief/startup.py` | 1 — Central Control Room |
| `lexbrief/storage/migrations.py` | 1 — Central Control Room |
| `lexbrief/storage/repo.py` | 1 — Central Control Room |
| `lexbrief/storage/schema.py` | 1 — Central Control Room |
| `lexbrief/analytics/sources.py` | 2 — Source Intelligence |
| `lexbrief/scraper/base.py` | 2 — Source Intelligence |
| `lexbrief/scraper/controller.py` | 2 — Source Intelligence |
| `lexbrief/scraper/dates.py` | 2 — Source Intelligence |
| `lexbrief/scraper/extract.py` | 2 — Source Intelligence |
| `lexbrief/scraper/html.py` | 2 — Source Intelligence |
| `lexbrief/scraper/http.py` | 2 — Source Intelligence |
| `lexbrief/scraper/raw_store.py` | 2 — Source Intelligence |
| `lexbrief/scraper/registry.py` | 2 — Source Intelligence |
| `lexbrief/scraper/rss.py` | 2 — Source Intelligence |
| `lexbrief/ai/generator.py` | 3 — News Intelligence |
| `lexbrief/ai/prompts.py` | 3 — News Intelligence |
| `lexbrief/pipeline_cli.py` | 3 — News Intelligence |
| `lexbrief/processing/events.py` | 3 — News Intelligence |
| `lexbrief/processing/pipeline.py` | 3 — News Intelligence |
| `lexbrief/processing/tags.py` | 3 — News Intelligence |
| `lexbrief/processing/text.py` | 3 — News Intelligence |
| `lexbrief/evidence/identifiers.py` | 5 — Evidence and Fact-Checking System |
| `lexbrief/evidence/ledger.py` | 5 — Evidence and Fact-Checking System |
| `lexbrief/evidence/report.py` | 5 — Evidence and Fact-Checking System |
| `lexbrief/evidence/text.py` | 5 — Evidence and Fact-Checking System |
| `lexbrief/content/backfill.py` | 6 — Editorial Studio |
| `lexbrief/content/items.py` | 6 — Editorial Studio |
| `lexbrief/content/lifecycle.py` | 6 — Editorial Studio |
| `lexbrief/content/sync.py` | 6 — Editorial Studio |
| `lexbrief/analytics/learning.py` | 7 — Editorial Memory |
| `lexbrief/content/feedback.py` | 7 — Editorial Memory |
| `lexbrief/content/profiles.py` | 7 — Editorial Memory |
| `lexbrief/seo/audit.py` | 8 — SEO Studio |
| `lexbrief/seo/onpage.py` | 8 — SEO Studio |
| `lexbrief/seo/structured.py` | 8 — SEO Studio |
| `lexbrief/seo/studio.py` | 8 — SEO Studio |
| `lexbrief/creative/render.py` | 9 — Image Generation and Creative Studio |
| `lexbrief/creative/studio.py` | 9 — Image Generation and Creative Studio |
| `lexbrief/creative/templates.py` | 9 — Image Generation and Creative Studio |
| `lexbrief/providers/flux.py` | 9 — Image Generation and Creative Studio |
| `lexbrief/video/assembly.py` | 12 — Video Production Studio |
| `lexbrief/video/frames.py` | 12 — Video Production Studio |
| `lexbrief/video/storyboard.py` | 12 — Video Production Studio |
| `lexbrief/video/studio.py` | 12 — Video Production Studio |
| `lexbrief/video/tools.py` | 12 — Video Production Studio |
| `lexbrief/social/common.py` | 13 — Social Media Studio |
| `lexbrief/social/images.py` | 13 — Social Media Studio |
| `lexbrief/social/instagram.py` | 13 — Social Media Studio |
| `lexbrief/social/youtube.py` | 13 — Social Media Studio |
| `lexbrief/deploy.py` | 14 — Publishing Management |
| `lexbrief/distribute/carousel.py` | 14 — Publishing Management |
| `lexbrief/distribute/controls.py` | 14 — Publishing Management |
| `lexbrief/distribute/credentials.py` | 14 — Publishing Management |
| `lexbrief/distribute/http.py` | 14 — Publishing Management |
| `lexbrief/distribute/instagram.py` | 14 — Publishing Management |
| `lexbrief/distribute/packages.py` | 14 — Publishing Management |
| `lexbrief/distribute/pieces.py` | 14 — Publishing Management |
| `lexbrief/distribute/ship.py` | 14 — Publishing Management |
| `lexbrief/distribute/store.py` | 14 — Publishing Management |
| `lexbrief/distribute/website.py` | 14 — Publishing Management |
| `lexbrief/distribute/youtube.py` | 14 — Publishing Management |
| `lexbrief/distribute_cli.py` | 14 — Publishing Management |
| `lexbrief/feed.py` | 14 — Publishing Management |
| `lexbrief/publish_cli.py` | 14 — Publishing Management |
| `lexbrief/publishing.py` | 14 — Publishing Management |
| `lexbrief/analytics/reports.py` | 16 — Analytics and Intelligence |
| `lexbrief/analytics/searchconsole.py` | 16 — Analytics and Intelligence |
| `lexbrief/analytics/store.py` | 16 — Analytics and Intelligence |
| `lexbrief/analytics_cli.py` | 16 — Analytics and Intelligence |
| `lexbrief/creative/library.py` | 18 — Media and Asset Library |
| `lexbrief/viewer.py` | 19 — Content Knowledge Base |
| `lexbrief/admin/jobs.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/console_guard.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/jobs.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/locks.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/maintenance.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/orchestrator.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/workqueue.py` | 20 — Automation and Job Queue Engine |
| `lexbrief/ai/client.py` | 21 — Local Model and Free Provider Manager |
| `lexbrief/ai/gateway.py` | 21 — Local Model and Free Provider Manager |
| `lexbrief/bench.py` | 21 — Local Model and Free Provider Manager |
| `lexbrief/providers/catalogue.py` | 21 — Local Model and Free Provider Manager |
| `lexbrief/providers/checks.py` | 21 — Local Model and Free Provider Manager |
| `lexbrief/providers/registry.py` | 21 — Local Model and Free Provider Manager |
| `lexbrief/evaluation.py` | 22 — Evaluation and Quality Centre |
| `lexbrief/evaluation_cli.py` | 22 — Evaluation and Quality Centre |
| `lexbrief/actionlog.py` | 23 — Security and Audit Centre |
| `lexbrief/admin/auth.py` | 23 — Security and Audit Centre |
| `lexbrief/admin_cli.py` | 23 — Security and Audit Centre |
| `lexbrief/privatefile.py` | 23 — Security and Audit Centre |
| `lexbrief/runlog.py` | 23 — Security and Audit Centre |
| `lexbrief/backup.py` | 24 — Backup and Recovery Centre |
| `lexbrief/restore.py` | 24 — Backup and Recovery Centre |
| `lexbrief/restore_cli.py` | 24 — Backup and Recovery Centre |
| `lexbrief/policy.py` | 25 — Cost and Resource Manager |
| `lexbrief/power/audit.py` | 25 — Cost and Resource Manager |
| `lexbrief/power/keep_awake.py` | 25 — Cost and Resource Manager |
| `lexbrief/resources.py` | 25 — Cost and Resource Manager |
| `lexbrief/sysinfo.py` | 25 — Cost and Resource Manager |

The generator's reverse check is the proof for “no unmapped row”: it parses the real decorators and parsers, compares both directions against these tables, and exits non-zero on any item without a destination. It exited zero for this revision (127 verbs / 66 routes / 106 modules).

### P01-03 — Frontend-dependence inventory (done 2026-12-13)

An *asset* here is something the application loads or executes: a template, a static file, a
cookie or credential record, or a runtime module that binds or links to loopback. Documentation
that tells the owner to open `http://127.0.0.1:8790` is an instruction, not an asset; it is
rewritten when the shell lands and read again at acceptance. The inventory was
generated by `.scratch\p01_03_inventory.py`, which compares the tables below against the
filesystem and the `panel.py` source and refuses to emit on any drift: **19 templates,
2 static files, 4 cookie/credential items and 16
loopback-bearing runtime files**, with no unmapped asset.

#### Panel templates

| Template | What it is | Destination | Desktop replacement |
|---|---|---|---|
| `base.html` | Shell: nav, footer, flash, CSRF hidden field | 1 | QMainWindow with a stacked page container; the footer's `127.0.0.1 only` line has nothing to say in a process |
| `dashboard.html` | `/` morning screen | 1 | Control Room home page |
| `studio.html` | `/studio` engine hub | 1 | studio navigation page |
| `studio_evidence.html` | `/studio/evidence` | 5 | Evidence ledger page |
| `cms.html` | `/cms` review queue | 6 (posts: approve/reject → 14, verify/report → 5) | Editorial review page with three action buttons |
| `studio_seo.html` | `/studio/seo` | 8 | SEO studio page |
| `studio_video.html` | `/studio/video` | 12 | Video studio page |
| `instagram.html` | `/instagram` pack list | 13 | Social media page, Instagram tab |
| `instagram_detail.html` | `/instagram/<brief>/<stamp>` | 13 | Pack detail page with image choice |
| `youtube.html` | `/youtube` pack list | 13 | Social media page, YouTube tab |
| `youtube_detail.html` | `/youtube/<pack>` | 13 | Pack detail page |
| `distribute.html` | `/distribute` channels | 14 | Publishing page with master pause |
| `studio_analytics.html` | `/studio/analytics` | 16 (approve/reject/reverse → 7) | Analytics page; the three profile presses live in Editorial Memory |
| `studio_media.html` | `/studio/media` | 18 | Media library page with thumbnails |
| `job.html` | `/jobs/<id>` | 20 | Job detail page |
| `providers.html` | `/providers` | 21 | Provider manager page |
| `log.html` | `/log` | 23 | Audit log page |
| `login.html` | `/login` unlock form | 23 | Native unlock dialog (password + TOTP, clock warning) |
| `policy.html` | `/policy` | 25 | Cost and policy page |

#### Shared static assets

| Asset | Size, measured | What it does | Destination | Desktop replacement |
|---|---|---|---|---|
| `panel.css` | 438 lines | every page's theme | 1 | Qt style sheet carrying the same colour/spacing tokens; nothing is embedded from CSS |
| `panel.js` | 53 lines | confirm-before-destructive-POST and copy-to-clipboard | every page | `QMessageBox.question` before the action and `QClipboard` for copy; no script engine |

#### Cookies and credential records

The browser panel's identity is a cookie token into an in-memory store, plus a double-submit
CSRF token. Neither exists in a native process, and neither is replaced by a weaker check:
the password and TOTP verification stay, the HTTP transport around them goes.

| Asset | What it is | Destination | Desktop replacement |
|---|---|---|---|
| `lexbrief_admin_session` | `panel.py` constant, HttpOnly + SameSite=Strict cookie, in-memory `SessionStore` token bound to `remote_addr` | 23 | in-process unlock state on the application; no cookie, no token, no remote address, state dies with the process |
| `lexbrief_login_csrf` | `panel.py` constant, HttpOnly 10-minute double-submit token on the login form | 23 | no equivalent: a native form cannot be posted from another origin; the guard retires with HTTP |
| password record | `admin/auth.py` PBKDF2-SHA256 record kept in `privatefile` with an owner-only ACL | 23 | DPAPI/Credential Manager blob; DPAPI's user binding replaces the ACL step and the plaintext never leaves the process |
| TOTP secret | `admin/auth.py` base32 secret beside the password record | 23 | DPAPI-protected secret; the TOTP entry stays as a native dialog field |

#### Every loopback consumer, and which ones must survive

The rows split three ways: the panel server, its templates and the cookie plumbing retire; the
viewer, the feed and the ops verbs stay CLI beside the desktop app; and Ollama, the two OAuth
loopbacks, the policy allow-list and the test harness stay on loopback because they are not UI.

| File | What it assumes | Destination | Decision |
|---|---|---|---|
| `lexbrief/admin/desktop.py` | starts a `_LocalServer` on 127.0.0.1 and opens `http://127.0.0.1:<port>/` in the browser | 1 | replaced by the PySide6 application lifecycle; the file retires |
| `lexbrief/admin/panel.py` | Host-header allow-list, CSRF, cookie security flags, `serve()` binding 127.0.0.1 | 1 | retires with the server; no Qt code calls it |
| `lexbrief/admin/templates/base.html` | footer line `127.0.0.1 only · deploy mode` | 1 | template retires with the shell |
| `lexbrief/admin_cli.py` | `serve` verb and the address it prints | 1 | `admin.cmd serve` stays CLI as the browser panel during the transition; the desktop app never calls it |
| `lexbrief/notifications.py` | `pending.txt` points at `http://127.0.0.1:<port>/cms` | 1 | native notification opens the Review page; the URL stays only while the panel exists |
| `lexbrief/startup.py` | `check` probes `http://127.0.0.1:<port>/login`; names Ollama at 11434 | 1 | shell readiness check replaces the login probe; `startup.cmd` stays CLI |
| `lexbrief/distribute/youtube.py` | installed-app OAuth: listens once on 127.0.0.1 for the redirect | 14 | stays: an OAuth loopback callback is not a UI, and removing it breaks YouTube authorisation |
| `lexbrief/feed.py` | RSS link base defaults to `http://127.0.0.1:8765` | 14 | stays CLI/export; a feed is a file, and the desktop app does not serve it |
| `lexbrief/analytics/searchconsole.py` | same loopback callback for the Search Console consent | 16 | stays, for the same reason |
| `lexbrief/analytics_cli.py` | help text: the consent page listens once on localhost | 16 | stays: help text for an OAuth flow that stays |
| `lexbrief/viewer.py` | standard-library HTTP server on loopback, opens a browser | 19 | in-app reader (Qt text rendering, no WebView); `scripts\view_briefs.cmd` stays CLI as an ops tool |
| `scripts/view_briefs.py` | wrapper that serves exports on loopback | 19 | stays CLI |
| `lexbrief/config.py` | `feed_url` default 8765; `OLLAMA_BASE_URL` default `localhost:11434`; User-Agent names `https://localhost` | 21 | stays: the Ollama address is the model server and the other two are strings |
| `scripts/smoke_test.py` | boots the panel and an Ollama stub on loopback | 22 | stays: the test harness may bind loopback; it is not the application |
| `lexbrief/admin/auth.py` | docstring: the panel binds 127.0.0.1 | 23 | text only; password/TOTP logic stays, transport changes |
| `lexbrief/policy.py` | treats loopback as a free host in the HTTP guard | 25 | stays: the policy is about where requests go, not about a panel |

Three rules come out of this table:

1. **A server process is not a screen.** `panel.py`, `admin/desktop.py`, the templates, the
   cookies and the Host guard are one system; porting the screens means replacing the system,
   not embedding it. The markdown reader is the sharp case: it must render with Qt's text
   engine, because a WebView is excluded by the same rule.
2. **Localhost is not automatically technical debt.** Ollama, the two OAuth loopbacks, the
   policy allow-list and the test harness stay on loopback. Removing them to satisfy a
   “no localhost” reading would break the model, YouTube authorisation and the smoke test.
3. **The CLI keeps its verbs.** `admin serve`, `view_briefs`, `feed` and `startup check` stay
   available as operations tools; the desktop app must not depend on them.

Coverage check: the generator asserted 19+2 files on disk, both cookie
names in `panel.py`, and exactly the 16 loopback files found by scanning
`lexbrief\` and `scripts\`; it exited zero for this revision.

### P01-04 — Import health and technical-debt census (done 2026-12-13)

Measured on **2026-12-13 16:08 IST** with `.venv\Scripts\python.exe` (Python
3.11.9). The scanner is `.scratch\p01_04_census.py`, standard library only: it
parses 155 Python files under `lexbrief\` and `scripts\` without importing the
app, then imports each of the 132 modules under `lexbrief\` in one subprocess
that has no Flask application and no request context.

| Measurement | Count | Reconciliation |
|---|---|---|
| Unresolved imports (static, 155 files) | **0** | Every absolute import resolves to the standard library, a local module, or an installed package; every relative import resolves inside `lexbrief`. |
| Modules that fail to import outside a request (132) | **1** | `lexbrief.__main__` raises `SystemExit 2`: it is the `python -m lexbrief` entry point, which calls `main()` at module scope so that argparse runs. Every other module imports cleanly with no app or request. |
| TODO/FIXME/XXX/HACK markers (155 files) | **10** | None is a debt marker. All ten are the word `TODO` inside `TODO.md` file handling: seven in `lexbrief\workqueue.py` (`TODO_BEGIN` / `TODO_END`, the block regex, the docstring, the paths dict) and three in `scripts\work.py` (the `--todo` flag and the `sync` help). FIXME, XXX and HACK: zero files. |

One measurement note matters for anyone repeating this: the same scanner run
under the system Python (`C:\Users\mohit\AppData\Local\Programs\Python\Python311\python.exe`)
reported 16 unresolved imports and 49 unimportable modules, every one of them
`flask`, `requests`, `bs4` or `feedparser`. Those packages live in `.venv`, so
that run measured the wrong interpreter, not the project. All counts above are
from the venv interpreter.

Re-run at **16:20 IST** after `lexbrief\resources.py` and `scripts\resources.py`
were added: 157 files, 133 modules, and the same 0 unresolved / 1 deliberate
entry point / 10 `TODO.md` hits. The exit code stays 1 because the entry point
raises `SystemExit` by design; that is the single reconciled count, not a new
defect.

What this means for the port: no module needs a Flask request to import, so a
PySide6 process can call the service modules without starting the panel. The
single `SystemExit` is the package's CLI entry point on purpose and stays
CLI-only.

### P01-05 — Measured runtime and hardware baseline (done 2026-12-13)

Every value below was measured on this host at **2026-12-13 16:07 IST
(10:37 UTC)**. They are a snapshot, not a specification: nothing in the table
is copied from the migration spec or from a hardware catalogue.

| Fact | Measured value | Source |
|---|---|---|
| Python | 3.11.9 | `sys.version` |
| Host name | `Latitude` | `sysinfo.platform_info()` |
| Windows | Microsoft Windows 11 Pro, version 10.0.22631, build 22631, 64-bit; `platform_info` reports release `10`, machine `AMD64` | `sysinfo.platform_info()` + `Win32_OperatingSystem` |
| CPU | Intel Core i5-7300U @ 2.60 GHz; 2 cores, 4 logical processors, max clock 2701 MHz | `platform_info()` (`cpu_count` 4, Intel64 Family 6 Model 142 Stepping 9) + `Win32_Processor` |
| RAM | 8,073.1 MB total, 3,079.0 MB available, 61 % in use | `sysinfo.system_memory()` |
| Process memory | working set 14.1 MB, peak 14.1 MB, private 9.3 MB, 3,776 page faults, `cb_accepted` 72 | `sysinfo.process_memory()` |
| GPU | Intel HD Graphics 620, driver 31.0.101.2130, `AdapterRAM` reported 1,073,741,824 bytes | `Win32_VideoController` — **not** `sysinfo` |
| System disk C: | 255.0 GB total, 81.5 GB used, 173.6 GB free (237.5 / 75.9 / 161.7 GiB) | `shutil.disk_usage("C:/")` |

Three notes that matter more than the numbers:

1. **`lexbrief/sysinfo.py` has no GPU detection.** It measures memory
   (`GlobalMemoryStatusEx`), platform facts and the current process only. The
   GPU row was read with `Get-CimInstance Win32_VideoController` in the same
   session; the catalogue's "integrated GPU sharing the 8 GB of RAM" is
   documented text, and the 1 GB `AdapterRAM` figure is what the adapter
   reports, not a reliable measure of shared memory.
2. **The free-RAM reading was below the evaluation floor.** At 3,079 MB it sat
   under the harness's 3,200 MB floor, which is why the 10-case baseline is
   still waiting rather than running. This is a live reading, not a forecast;
   the RAM available moves with whatever else the machine is doing.
3. **This is the planning envelope.** One four-thread i5, 8 GB shared with the
   model server, no dedicated graphics and 173.6 GB of free disk. Every shell
   and workspace decision in later phases has to fit inside those limits.

### P01-06 — The migration document itself (done 2026-12-13)

This section answers every heading in §4–§9 of the specification with a
decision. Each decision cites the audit that supports it; nothing here is a
placeholder, and where the spec leaves a choice to the owner the choice is
named rather than silently taken.

#### §4 Preserve the existing project

| Spec item | Evidence | Decision |
|---|---|---|
| 1. Inspect the repository | P01-02, P01-03, P01-04 | The audit is complete: 122 CLI verbs, 66 routes, 105 service modules, 155 Python files. |
| 2. Identify frontend, backend, database, dependencies, AI, automation | P01-02, P01-03 | Recorded in the tables above. The backend is Flask, not FastAPI as §5 assumes; the rest matches. |
| 3. Full backup | P01-01 | Taken before any change, with a verified restore drill (#101). |
| 4. Map features to the desktop architecture | P01-02 | Every verb, route and module has a destination workspace; the generator refuses drift. |
| 5. Frontend-dependent functionality | P01-03 | 19 templates, 2 static files, 4 cookie/credential records and 16 loopback files, each with a replacement or a stays-CLI decision. |
| 6. Missing modules, broken imports, debt | P01-04 | 0 unresolved imports, 1 deliberate `SystemExit` entry point, 10 `TODO.md` name hits, 0 FIXME/XXX/HACK. |
| 7. Migration document | this file | The plan of record; each later phase updates it rather than starting a second document. |
| 8. Preserve database content and settings | live schema v5 | The database is copied forward, never recreated; settings stay in `Settings.from_env()` with the same environment names. |
| 9. Migration scripts before schema changes | `storage/migrations.py` | Forward-only migrations, versioned and run before any new column is read; a backup precedes the first schema change. |

Three preservation rules follow from these items:

1. **The browser panel retires at Phase 10 acceptance, not before.** Until the
   desktop build passes acceptance, `admin.cmd serve` remains the working
   fallback, exactly as the spec's "keep the old build recoverable" requires.
2. **Services are reused, not rewritten.** Phase 2 adds call seams to the
   existing modules; a service is replaced only if a parity test shows the
   replacement returns the same values.
3. **Tests never touch live data.** They use temporary roots and database
   copies; restore drills run on copies. This is already the practice and
   becomes a written rule.

#### §5 Application architecture (A–D)

| Layer | Decision |
|---|---|
| **A. Desktop presentation** | A new `desktop\` package built on PySide6 6.x and Qt Widgets, with one `QMainWindow` and one controller per workspace. A test fails the build if any UI module imports `QWebEngineView` or `QtWebEngineWidgets`. Controllers call services; they never open a socket or SQLite directly. |
| **B. Application service** | Every CLI verb becomes a callable function (P02-01) that takes `Settings` and `Repository` as arguments. No argparse and no `sys.exit` in the service layer; a parity test proves verb and function return the same values. The existing modules already hold the business logic — the work is seams, not rewrites. |
| **C. Infrastructure** | The existing SQLite repository (WAL already enabled), the `jobs` table as the persistent queue, the current storage roots, the AI gateway, `runlog`/`actionlog` and `backup.py` carry over. Windows integration (tray, notifications, single-instance, start-with-Windows) is new and lands in Phase 9. |
| **D. External services** | All adapters stay: scrapers, Gemini/OpenAI/Anthropic clients, Tavily/Exa/Firecrawl when configured, platform publishing APIs and analytics. Outbound HTTPS stays permitted. OAuth loopback callbacks stay — they are consent flows, not a UI. |

The spec's instruction to "extract FastAPI business logic" is applied to
Flask, the framework actually in use: the logic moves into services and the
locally exposed server stops being an interface. If a worker process is ever
needed, it will use Windows named pipes restricted to the current user — not
a localhost HTTP server.

#### §6 Desktop application design

The shell is a `QMainWindow` with a collapsible left navigation sidebar, a
central stacked workspace, a right context panel where a workspace needs one,
a status bar, a command palette (`QLineEdit` + `QCompleter`) and tray
notifications. It supports light and dark QSS themes, adjustable font size,
resizable docks, full screen and keyboard navigation. No animations or
graphical effects: the measured host is a 2-core i5 with 8 GB (P01-05).

The dashboard reads what the current dashboard reads — priorities, pending
review, queue, provider state, spending — through services rather than
templates. The 25 workspaces are the sidebar, in the spec's §6 order; the
P01-02 table is the functional register. Items 2 and 3 swap between the
master prompt's §8 order and this spec's §6 order; the number is a label, the
sidebar follows §6. Five workspaces (Research, Thumbnail, Infographic,
Calendar, Audience) have no working surface today and are built as new
screens, not placeholders; two more (Knowledge Base, Cost Manager) are thin
and get real backing in their phases.

#### §7 Local AI and hardware management

Measured, not assumed (P01-05): i5-7300U, 2 cores / 4 threads, 8,073 MB RAM,
HD Graphics 620 on driver 31.0.101.2130. Decisions:

- Hardware facts are detected at startup through `sysinfo`; a GPU probe
  (WMI `Win32_VideoController`) is added there, because `sysinfo` has none
  today. The catalogue's "iGPU shares 8 GB" remains documented text until a
  test proves acceleration on this driver; the app will not claim it.
- One large model at a time stays enforced by the gateway and its lock. The
  queue is persistent (`jobs`); a pass starts only above the measured 3.2 GB
  free-RAM floor, which is why this machine's evaluation waits at 3.0 GB.
- Load/unload uses Ollama `keep_alive`; quantised selection, context size and
  predict limits are existing settings and stay owner-editable. No disk
  paging as a RAM substitute, and no simulated backend: an uninstalled
  backend reports "not installed".
- The app stays functional with every external API unavailable; local
  inference and the queue are independent of paid providers.

**Lean mode (implemented 2026-12-13, workspace 25).** The owner can suspend
LexBrief's own RAM consumers without unregistering the hourly selector. State
lives in `<data_root>/lean.json` (atomic write, env override `LEXBRIEF_LEAN`);
`resources.cmd lean on|off|status` toggles it, and the scheduled entry point
(`scripts/work.py tick`) checks it first — with lean on it prints
`LEAN paused` and claims nothing until switched off, while a manual
`work.py claim` still works. A read-only laptop report (`resources status`,
`apps`, `startup`) measures memory, resident models, top processes and
Run-key startup items; `resources close NAME --yes` can stop a running app but
refuses anything outside a six-name browser allow-list. Measured at
2026-12-13 16:19 IST: no model resident, Qoder ~2.36 GB across 16 processes,
Edge ~868 MB across 11 — i.e. the largest consumer was outside LexBrief, and
the report says so rather than closing it. This is the desktop "pause
optional work" switch that Phase 6 surfaces in the Cost and Resource Manager;
it is the §7 answer to running on a low-resource laptop.

#### §8 Paid API and cost management

The budget is code, not a setting hidden in a screen: INR 1,000 per month,
allocated 400 text/reasoning, 200 image, 100 paid search, 100 experiments,
200 reserve; warning at INR 640, hard stop at INR 800. `policy.py` currently
holds `BUDGET_INR = 0.0`, which refuses every paid call — the free-only
default is kept until the owner enters keys and a budget. Phase 6 adds the
monthly ledger and the warning/hard-stop constants; there is no automatic
credit purchase, no recharge, no unapproved provider switching and no paid
video by default.

Credentials move to DPAPI- or Credential-Manager-protected storage owned by
the current user, following the existing `privatefile` ACL pattern used for
the panel password and TOTP secret. The rule is absolute: no API key in UI
source, logs, Git, or an unprotected SQLite column. Owner-only settings
screens cover adding/removing keys, testing connections, selecting models,
usage and cost in INR, limits, disabling a provider and per-task provider
permissions.

#### §9 Desktop data management

| Concern | Decision |
|---|---|
| Layout | `%LOCALAPPDATA%\MohithsBrief\` with `database\`, `cache\`, `logs\`, `models\`, `runtime\`, `temporary\`, resolved through `QStandardPaths`; no hardcoded development paths in the desktop build. |
| Existing data | First run copies `C:\LexBrief\data\lexbrief.db` and the content roots into the new layout after `PRAGMA integrity_check`; the originals are left untouched as the rollback, not deleted. |
| Content storage | Configurable and outside the installation directory; the transition default points at the existing content root, so media paths do not break. |
| SQLite | WAL where appropriate (already on), explicit transactions, forward-only migrations, automatic backups kept outside the active database. |
| Media | SHA-256 duplicate prevention (already in `creative/library.py`), safe deletion to a trash location, integrity verification on restore and backup. |
| Recovery | Interrupted jobs reconcile at startup (already the behaviour); a crash must leave the queue and database consistent, and a restore drill proves it. |

**Owner-gated choices this document does not take:** the installer format
(MSI vs EXE vs both), whether the optional headless scheduled worker is
installed as a Windows task — and its resource cost must be shown before it
is, per §10 — and when paid providers are enabled. Each is a setting the
owner makes, not a default the build chooses.

### Still open in Phase 1

Nothing. Phase 1 is complete: six of six tasks are done, and every audit this
section cites exists in this document. The next claim is P02-01, which turns
each CLI verb into a callable service.
