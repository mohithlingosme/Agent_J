# Desktop migration backlog

Source: the ten-phase migration plan in the owner's specification ("LexBrief /
Mohith's Brief — native Windows desktop application", §15), expanded into
tasks small enough to finish in one sitting and evidence each one can point at.

The hourly selector (`scripts\work.cmd tick`) reads this file. It claims one
task at a time and changes three things: the checkbox, a `claimed:` line and,
when the work is finished, a `finished:` line. **Keep the task line's
`- [ ] Pxx-yy — ` prefix and the `size` / `depends` / `done when` bullets
machine-readable**; edit the prose around them freely. A task is done only with
a `work done` note that names the evidence; the log at
`docs\DESKTOP_MIGRATION_LOG.md` keeps every claim and finish.

Rules carried from the platform's own brief:

- Nothing here may break the journalist pass or the golden evaluation. The
  selector only reads and writes this file, one jobs row, the log and a TODO
  block; it never loads a model.
- The browser is not the desktop application. A workspace that still needs the
  Flask panel is not migrated, whatever its name in the navigation.
- A task is not done because a screen exists. Its workflow must be exercised.
- Existing data and settings survive every step; backups come first.

## Phase 01 — Repository audit and migration plan

- [x] P01-01 — Verified backup and source snapshot of the live tree
  - size: S
  - depends: —
  - done when: a timestamped sqlite backup plus a source archive exist outside the install, and `docs\DESKTOP_MIGRATION.md` lists both with sha256 values.
  - finished: 2026-12-13T10:30:21+00:00 by mohit — sqlite snapshot 38,506,496 B sha256 39d5d6cf... integrity ok (2,949 articles / 2,664 events / 41 briefs) and 354-file source+content archive sha256 1401bf07..., both in C:\LexBrief-backups, listed in docs\DESKTOP_MIGRATION.md
- [x] P01-02 — Feature inventory mapped to the 25 workspaces
  - size: M
  - depends: P01-01
  - done when: `docs\DESKTOP_MIGRATION.md` carries a table of every CLI verb, panel route and service with its destination workspace, and the table has no unmapped row.
  - finished: 2026-12-13T10:34:01+00:00 by mohit — docs\DESKTOP_MIGRATION.md maps 122 CLI verbs, 66 panel routes and 105 service modules onto the spec's 25 workspaces; .scratch\p01_02_inventory.py re-parses decorators and parsers and exits non-zero on any unmapped item (exit 0 here), and five workspaces are recorded as having no surface yet rather than as empty rows
- [x] P01-03 — Frontend-dependence inventory
  - size: M
  - depends: P01-02
  - done when: every asset that assumes the Flask panel, templates, session cookies, `viewer.py` or localhost is listed with either its desktop replacement or an explicit "stays CLI" decision.
  - finished: 2026-12-13T10:36:17+00:00 by mohit — 19 templates, 2 static files, 4 cookie/credential records and 16 loopback-bearing runtime files are each mapped to a destination with a replacement or stays-CLI decision; .scratch\p01_03_inventory.py compares the tables with the filesystem and panel.py and exits non-zero on drift (exit 0); it separates the loopback that must survive (Ollama, OAuth callbacks, policy, tests) from the panel server that retires
- [x] P01-04 — Import health and technical-debt census
  - size: S
  - depends: P01-01
  - done when: an stdlib-only scan reports unresolved imports, modules unimportable outside a request, and TODO/FIXME counts per package, and the report explains every non-zero count.
  - finished: 2026-12-13T10:38:51+00:00 by mohit — DESKTOP_MIGRATION.md P01-04 measured 2026-12-13 16:08 IST with .venv python: 0 unresolved imports over 155 files, 1 unimportable (lexbrief.__main__ SystemExit 2 by design as the -m entry), 10 TODO hits all TODO.md names with FIXME/XXX/HACK at zero; scan in .scratch/p01_04_census.py
- [x] P01-05 — Measured runtime and hardware baseline
  - size: S
  - depends: P01-01
  - done when: `docs\DESKTOP_MIGRATION.md` records Python and Windows versions, `sysinfo` RAM/CPU/GPU detection output, and disk layout, each with the timestamp it was measured.
  - finished: 2026-12-13T10:37:31+00:00 by mohit — DESKTOP_MIGRATION.md P01-05: Python 3.11.9, Win 11 build 22631, i5-7300U 2c/4t, 8073.1 MB RAM, disk 255.0/81.5/173.6 GB measured 2026-12-13 16:07 IST; GPU read via Win32_VideoController because sysinfo has no GPU detection
- [x] P01-06 — The migration document itself
  - size: M
  - depends: P01-02, P01-03, P01-05
  - done when: `docs\DESKTOP_MIGRATION.md` answers every heading in §4–§9 of the specification (preserve, architecture A–D, data directories, credentials, budget) with a decision, not a placeholder.
  - finished: 2026-12-13T10:41:22+00:00 by mohit — DESKTOP_MIGRATION.md P01-06 answers spec sections 4-9 with decisions: preserve rules, layers A-D (PySide6 UI with a no-WebEngine test; services behind parity tests), shell and 25-workspace order, measured hardware and the single-model/RAM-floor rules, budget constants 1000/640/800 over the current 0.0 free-only default, DPAPI credentials, and the LOCALAPPDATA layout with a copy-first import that leaves the original as rollback

## Phase 02 — Extract and stabilise Python services

- [~] P02-01 — Service layer: every CLI verb becomes a callable service
  - size: L
  - depends: P01-02
  - done when: each verb in `scripts\*.py` delegates to an importable function with no argparse in the service layer, and a parity test proves verb and service return the same values.
  - claimed: 2026-12-13T11:32:11+00:00 by work-selector
- [ ] P02-02 — One bootstrap for settings, repository, jobs and gateway
  - size: M
  - depends: P02-01
  - done when: a single constructor wires `Settings`, `Repository`, `JobStore` and the AI gateway for both CLI and desktop, and no module resolves settings at import time.
- [ ] P02-03 — A generic non-model job runner
  - size: M
  - depends: P02-02
  - done when: a job kind outside `model.*` can be claimed, run, finished and abandoned through one documented runner, with a test for each outcome.
- [ ] P02-04 — Desktop dependencies isolated from the CLI venv
  - size: S
  - depends: P02-02
  - done when: PySide6 lives in a separate environment with pinned versions, and the pure-CLI venv still passes its suite without Qt installed.
- [ ] P02-05 — Test baseline after the refactor
  - size: M
  - depends: P02-01, P02-04
  - done when: the full suite passes with the service refactor and the desktop environment absent, and the run's own summary line is recorded.
- [ ] P02-06 — Request-bound code inventory (what dies with Flask)
  - size: S
  - depends: P01-03
  - done when: each use of `g`, `session`, `flash`, `url_for` or a request form in business code has a service-level replacement named in `docs\DESKTOP_MIGRATION.md`.

## Phase 03 — PySide6 shell and application lifecycle

- [ ] P03-01 — QApplication bootstrap, single instance, standard paths
  - size: M
  - depends: P02-02
  - done when: a second launch focuses the first and exits cleanly, and data, cache, log and temporary directories resolve through `QStandardPaths` under `%LOCALAPPDATA%\MohithsBrief`.
- [ ] P03-02 — Main window shell
  - size: L
  - depends: P03-01
  - done when: the window has a title bar, a collapsible navigation sidebar with all 25 workspace entries, a workspace stack, a status bar and a working command palette; an unmigrated workspace says so honestly.
- [ ] P03-03 — Light and dark themes, font scale, resizable panels
  - size: M
  - depends: P03-02
  - done when: theme, font size, panel sizes and window geometry persist in `QSettings` across restarts, and every control remains readable in both themes.
- [ ] P03-04 — Background execution without freezing the UI
  - size: L
  - depends: P03-02
  - done when: a long synthetic job runs through `QThreadPool` and the durable queue while the window stays interactive, and cancel and progress both work.
- [ ] P03-05 — Tray, notifications and graceful shutdown
  - size: M
  - depends: P03-04
  - done when: closing to the tray keeps jobs running, Windows notifications fire, and exit waits for or defers in-flight work and releases locks.
- [ ] P03-06 — Crash recovery and session restore
  - size: M
  - depends: P03-04
  - done when: a killed application reopens with abandoned runs and jobs reconciled, a named cause recorded, and the last workspace restored.

## Phase 04 — Dashboard, news intelligence and research

- [ ] P04-01 — Control Room dashboard from real services
  - size: L
  - depends: P03-02
  - done when: priorities, queue depth, model availability, provider status, spend and recent failures all read from services (no placeholder numbers), and a refresh shows live changes.
- [ ] P04-02 — News Intelligence workspace
  - size: L
  - depends: P04-01
  - done when: sources, articles and events are browsable with model/view tables, search and filters, and opening an article shows its stored text without a browser.
- [ ] P04-03 — Source Intelligence workspace
  - size: M
  - depends: P04-02
  - done when: per-source health, failure history and last-crawl outcome come from stored data, with an honest "unmeasured" state where nothing has been observed.
- [ ] P04-04 — Research Workspace dossiers
  - size: L
  - depends: P04-02
  - done when: an item's dossier shows its claims, sources and links from the evidence ledger, and the view survives a restart.
- [ ] P04-05 — The brief reading surface replaces the local viewer
  - size: M
  - depends: P04-02
  - done when: stored briefs are readable, searchable and exportable inside the application, and no workflow requires `viewer.py` or the localhost panel.
- [ ] P04-06 — Measured dashboard boot on the target box
  - size: S
  - depends: P04-01
  - done when: cold start and dashboard load times are measured on the i5-7300U / 8 GB machine and recorded with the date.

## Phase 05 — Evidence, editorial and SEO

- [ ] P05-01 — Evidence and Fact Checking workspace
  - size: L
  - depends: P04-04
  - done when: claims can be filtered by status, a verification report can be run, and a claim decision requires a typed reason — each press calling the same service the CLI calls.
- [ ] P05-02 — Editorial Studio: editor, versions and lifecycle
  - size: L
  - depends: P04-01
  - done when: a piece can be opened, edited, versioned with per-version diffs, and moved through the lifecycle, with refusals quoting the lifecycle's own sentence.
- [ ] P05-03 — Editorial Memory workspace
  - size: M
  - depends: P05-02
  - done when: approved voice fields and feedback history are readable, and a profile change can only arrive through an owner decision.
- [ ] P05-04 — SEO Studio workspace
  - size: M
  - depends: P05-02
  - done when: records can be built and marked ready from the UI, unmeasured fields stay visibly unmeasured, and no route decides a state the module does not.
- [ ] P05-05 — Evaluation and Quality Centre
  - size: M
  - depends: P05-02
  - done when: golden-set scores, verdict flags and run history are shown from stored reports, and the panel never invents a score.
- [ ] P05-06 — Parity test: every UI press equals its CLI call
  - size: S
  - depends: P05-01, P05-02, P05-04
  - done when: one test walks every workspace press and asserts it reaches the same service function with the same arguments as the console verb.

## Phase 06 — Local models, paid APIs and provider management

- [ ] P06-01 — AI and Model Manager workspace
  - size: L
  - depends: P03-04
  - done when: installed models list real availability, load and unload work, memory estimates and context limits are shown, and only one large model can be resident.
- [ ] P06-02 — Local inference backends behind the one gateway
  - size: L
  - depends: P06-01
  - done when: Ollama, llama.cpp, OpenVINO GenAI and BitNet adapters share one gateway contract, health checks report real states, and no adapter can be called outside the single-call rule.
- [ ] P06-03 — Credentials in Windows storage, never in the tree
  - size: L
  - depends: P02-02
  - done when: API keys are written through DPAPI or Credential Manager, no key appears in logs, the database or source, and a test greps the tree for the test key and finds nothing.
- [ ] P06-04 — Cost and Resource Manager with the INR limits
  - size: L
  - depends: P06-03
  - done when: the ₹1,000 allocation, ₹640 warning and ₹800 hard stop are enforced by code, displayed in INR, and a simulated call past the stop is refused with the reason.
- [ ] P06-05 — Provider and policy pages as native views
  - size: M
  - depends: P06-04
  - done when: the provider ledger and the ₹0 rule report the same values as `scripts\providers.cmd` and `scripts\policy` reads, and no read writes a row.
- [ ] P06-06 — Hardware-aware model selection and benchmarks
  - size: M
  - depends: P06-01
  - done when: RAM, CPU and quantisation estimates drive model choice, a benchmark run is recorded, and HD 620 acceleration is claimed only after it is measured working.
- [ ] P06-07 — Lean mode and optional-feature switches in the Cost and Resource Manager
  - size: S
  - depends: P06-04
  - done when: the Cost and Resource Manager shows the live lean state and the laptop memory report, toggling lean from the UI persists to `lean.json` exactly as `resources.cmd lean` does, the hourly tick obeys it, and stopping a process still refuses anything outside the browser allow-list unless the owner confirms.

## Phase 07 — Creative, image and video

- [ ] P07-01 — Media Library workspace
  - size: M
  - depends: P04-01
  - done when: assets browse by item and role, duplicates are detected, deletion is safe and verified, and integrity checks report the real file status.
- [ ] P07-02 — Image and Creative Studio
  - size: M
  - depends: P07-01
  - done when: card generation, selection and licence review work from the UI through the library service, and a selection actually reaches the pack.
- [ ] P07-03 — Thumbnail Studio
  - size: M
  - depends: P07-02
  - done when: thumbnails can be generated at required sizes, previewed and stored with their hashes, and a failed generation names its cause.
- [ ] P07-04 — Infographic Studio
  - size: M
  - depends: P07-02
  - done when: a chart or infographic can be produced from stored numbers only, rendered locally, and filed in the library.
- [ ] P07-05 — Video Production Studio
  - size: L
  - depends: P07-01
  - done when: a project can be opened, storyboarded and run through the job queue with progress and cancel, and a refusal (no ffmpeg, nothing to encode) costs no job row.
- [ ] P07-06 — Honest tool detection surfaced
  - size: S
  - depends: P07-05
  - done when: ffmpeg, Piper and whisper.cpp presence is shown from a real probe, and each missing tool's consequence is named where it matters.

## Phase 08 — Publishing, scheduling and analytics

- [ ] P08-01 — Social Media Studio
  - size: M
  - depends: P07-02
  - done when: platform packs are previewed and managed from stored files, and a ready-to-post package can be opened without a browser.
- [ ] P08-02 — Publishing Management
  - size: L
  - depends: P08-01
  - done when: approval-gated publication runs through the adapters, master pause and per-platform opt-in are visible and enforced, and a failed upload is never shown as success.
- [ ] P08-03 — Content Calendar and scheduled automation
  - size: L
  - depends: P08-02
  - done when: scheduled items and automation jobs are visible and editable, and a due item is enqueued by the same durable queue the pass uses.
- [ ] P08-04 — Analytics workspace
  - size: M
  - depends: P08-02
  - done when: snapshots and source health come from stored observations, profile diffs can be approved or reversed with an actor, and the ledger is never seeded by a read.
- [ ] P08-05 — Audience and Community workspace
  - size: M
  - depends: P08-04
  - done when: audience signals that exist in stored data are shown with provenance, and anything not measured is not displayed as a number.
- [ ] P08-06 — Content Knowledge Base
  - size: M
  - depends: P05-03
  - done when: stored pieces, dossiers and claims are searchable as one corpus, with links back to their items.
- [ ] P08-07 — Automation and Job Queue workspace
  - size: M
  - depends: P02-03
  - done when: queued, running, deferred and failed jobs can be inspected, retried, paused and cancelled from the UI, and the selector's claims are visible here.

## Phase 09 — Windows integration, installer and backup

- [ ] P09-01 — Backup and Recovery workspace
  - size: M
  - depends: P02-02
  - done when: a drill and an ensure can be run from the UI with the same cost and order as the console verbs, and a restore is rehearsed and recorded.
- [ ] P09-02 — Security and Audit Centre
  - size: M
  - depends: P06-03
  - done when: the action log, file permissions and credential presence are readable, and nothing shown is inferred when the record is absent.
- [ ] P09-03 — Windows integration
  - size: M
  - depends: P03-05
  - done when: an opt-in start-with-Windows setting exists, desktop and Start Menu shortcuts are created by the installer, and the log folder is reachable from the app.
- [ ] P09-04 — pyside6-deploy and Nuitka build
  - size: L
  - depends: P03-02, P02-04
  - done when: a standalone build produces an executable with the application icon and version information on this machine's Windows, recorded in `docs\DESKTOP_MIGRATION.md`.
- [ ] P09-05 — Installer and uninstaller
  - size: L
  - depends: P09-04
  - done when: an MSI or EXE installs to a clean profile, launches from the Start Menu shortcut, uninstalls without leaving user data damaged, and the clean-install test is recorded.
- [ ] P09-06 — Optional headless scheduled worker, opt-in
  - size: M
  - depends: P09-03
  - done when: the headless worker is installable only by explicit choice, its resource use is stated at install time, and removing it leaves no scheduled task behind.

## Phase 10 — End-to-end acceptance and performance

- [ ] P10-01 — Acceptance matrix for the fifteen criteria
  - size: M
  - depends: P09-05
  - done when: each of the specification's fifteen acceptance criteria has a row naming its test or evidence and a pass/fail verdict measured on this machine.
- [ ] P10-02 — pytest-qt coverage of every workspace press
  - size: L
  - depends: P05-06
  - done when: each migrated workspace has at least one UI test that exercises its real workflow against a database copy, and the suite's own summary line is recorded.
- [ ] P10-03 — Installer tests on a clean Windows profile
  - size: M
  - depends: P09-05
  - done when: install, first run, upgrade and uninstall are each tested on a profile with no development paths, and the transcript is kept.
- [ ] P10-04 — Performance on the target hardware
  - size: M
  - depends: P09-04
  - done when: cold start, RAM at idle, workspace switch time and a long job's UI responsiveness are measured on the i5-7300U / 8 GB box and recorded.
- [ ] P10-05 — Qt and PySide6 licensing review
  - size: S
  - depends: P09-04
  - done when: the chosen distribution's licence terms are recorded and the commercial-distribution question is answered in writing.
- [ ] P10-06 — Keep the old build recoverable until acceptance passes
  - size: M
  - depends: P10-01
  - done when: the pre-migration build is archived and restorable, acceptance has passed, and the decision to retire it is recorded with its date.
