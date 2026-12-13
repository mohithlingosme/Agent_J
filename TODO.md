# TODO — Mohith's Brief

Live pending work. `todo.md.txt` is the original 2026-11 planning note and is kept for
history only; this file is the current truth. Phases are defined in
[`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md).

<!-- migration:begin -->
Desktop migration: 6/62 done, 1 claimed — claim P02-01 “Service layer: every CLI verb becomes a callable service” since 2026-12-13T11:32:11+00:00 by work-selector.
Backlog docs\DESKTOP_MIGRATION_BACKLOG.md · log docs\DESKTOP_MIGRATION_LOG.md · selector scripts\work.cmd tick
<!-- migration:end -->

Last updated 2026-12-13 at 05:42:49Z (11:12:49 local), after #105 landed and closed Phase 8's testing task.
**2838 passed, 4 skipped in 923.03s (0:15:23)**, exit code 0 — **2,842 tests** on the tree. That run is
10:57:24 → 11:12:49 local on a box the idle waiter certified at 3.95 GB free, no `llama-server` and no
`running` row in `runs`, 10 minutes clear of the 11:22:49 scheduled pass, and it is the first full-suite run
since #123's whose own summary line survived: the command was
`.venv\Scripts\python.exe -X utf8 -m pytest -o addopts= --tb=short -q`, where `-o addopts=` clears
`pytest.ini`'s `addopts = -q` — the flag that turned the documented `-q` into a silent `-qq`. The +1 over the
**2841** below is #105's own deck-removal case; the 4 skips are `tests\test_distribute_carousel.py`'s
independent-reader cross-checks, which are a statement about the detached `PATH` the runner inherited (no
`pdftotext.exe` on it) rather than about the product — that file reports 93 passed in 28.61 s where the reader
resolves. The same task's smoke loop reads **114/114 in 47 s** over two passes, 73 on an install built from
nothing and 41 on a copy of this install — RUNBOOK §5.8, verbatim transcript
`docs\smoke-test-output.txt`.

Before it: **2841 tests** — the whole-suite run from 03:26:30Z → 03:40:24Z on a box the idle waiter certified
at 03:08:10Z (4,326 MB free, no `llama-server`, no `running` row in `runs`), finishing 12½ minutes clear of the
03:52:52Z scheduled pass. Its log holds 2,841 result characters with no `F`, `E` or `s` among them and the
command exited 0, and `pytest --collect-only -q` on the same tree sums to **2,841 across 89 files**, so run and
collection agree from two independent places. The +98 over the **2743** it replaced is exactly the six tasks
in between: #124's 18, #125's 18, #126's 23, #127's 11, #128's 11, #129's 6 — which is the 2830 that entry
recorded — and #69g's own 11.

One gap in *that* record, stated rather than smoothed: #130's run has no pytest summary line, because
`pytest.ini` sets `addopts = -q` and the documented command added a second one — `-qq` prints the dots and then
prints nothing else. So its elapsed figure (**834 s**, measured as the output file's own birth and last
write) is the shell's clock and not the framework's. RUNBOOK §1 and §5.6 now tell you to type no `-q`,
and the run at the head of this file is that command actually run: it printed its own line, 923.03 s.

Nothing in any of it touched the install: the sweep that ran immediately before the suite copied
`data\lexbrief.db` (37,519,360 bytes, `00e389c4f887e3c1…`, WAL 0 bytes) into `.scratch`, and re-hashed the live
file, its 4 media and 10 pack files and `data\logs\actions.jsonl` afterwards to find every one of them
byte-identical.

It replaces 20:32:07Z → 20:45:14Z, **2736**, which had the same two independent readings (2736 dots, 2736 collected
across 88 module lines) and exited 0. One gap in *that* record, stated rather than smoothed: its own summary line
died with the background shell that started it, so its elapsed figure came from the output file's timestamps
(~787 s) rather than from pytest; #123's run kept the line. The +7 is #123's cases — 18 collected in
`tests/test_ai_prompts_client.py` and 41 in `tests/test_failure_injection.py`, 59 together — and the file is
`.scratch/phase8-controls-122-full-suite.txt`.

Before those, 18:43:45Z → 18:54:42Z read **2716 passed in 655.25 s**, exit 0, no skips, whose summary line
survived. The +20 to 2736 is #104's 19 studio cases and #122's seeding test. Why the wait before any of these
numbers is the point rather than an aside: `render.py` gates a card on free memory and the studio tests drive
that gate for real, so a suite run beside a scheduled pass reports ~11 renders as failures when they were in fact
deferred. Idleness was measured before each of the three runs — no `llama-server` and 4,322 MB available at
18:43Z, 5152 MB free at 20:32Z six minutes after the pass above finished, 4,347 MB free with an empty `/api/ps`
at 21:06Z.

The run before that one, 20:48 local the same day, read **2600 in 545 s**, and was the floor rather than the
figure; +37 on the 2563 recorded with #101, because `tests/test_failure_injection.py` was new and
`test_providers.py` gained the re-sync case. What stood here before that — "#103 adds 8 … so the next full run
should read **2610**" — was short by 100, and the reason is worth keeping: the eight were counted because they
were named in the item that added them, while the files rewritten after 20:48 were never re-counted at all. Six
of those have been recounted — `test_sysinfo` 21:16, `test_providers` 21:55, `test_console_guard` 21:58,
`test_ai_generator` 22:04, `test_startup` 23:07, `test_failure_injection` 23:13 — and the `--collect-only`
reading of **2710** they produced was in turn 6 short of the tree after #115-#117. Note that 2,716 against
2,600 is 116 more tests and 655.25 s against 545 s is 110 more seconds, and that one is not an explanation of
the other: nothing overlapped the run, so the difference stands here unattributed rather than guessed at. The
files those items touched run green in isolation: 87 passed in 10.89 s (`test_failure_injection.py` +
`test_ai_gateway.py`), 66 in 10.77 s (`test_startup.py`), 36 in 6.17 s (`test_ai_generator.py` +
`test_ai_prompts_client.py`). The isolated smoke loop reported 73/73 on 2026-12-12; it reports **114/114**
since #105 added a second pass over a copy of this install (73 + 41, 47 s, exit code 0), and the suite that
followed it kept the summary line #130's run lost: **2838 passed, 4 skipped in 923.03s (0:15:23)**, 2,842 on
the tree. Note what the elapsed time does *not* mean: the first 196 results of that run took 8 of its 15
minutes — the `test_admin_*` files, where a case builds a sandbox, boots an app and presses a form, at ~2.4 s
apiece — while the middle of the run went at ~10 tests/s. A rate read off the early dots is not a forecast,
which is the mistake worth remembering the next time a suite is timed against a scheduled pass.

## Blocked on an owner decision

- [ ] **Finish the Windows Time setup** — the clock has been skewed by up to 30 days, which breaks TOTP
      login and every stored timestamp. Re-checked 2026-12-12: **`w32time` is now Running**, and the machine
      clock reads the right date (`admin status` printed `12:12:21 UTC` against `17:41 IST`), but the service
      has never completed a sync — `w32tm /query /status` says `Source: Local CMOS Clock`,
      `Last Successful Sync Time: unspecified`, `Leap Indicator: 3 (not synchronized)` — so the correct date is
      not yet a *verified* correct time, and a drift large enough to break a 30-second TOTP window is still
      possible. `w32tm /resync /force` from this account answers `Access is denied. (0x80070005)`, as the
      earlier attempt did. This file used to say the elevated command was in `docs/RUNBOOK.md` — it was not,
      so §5.2 now carries `w32tm /query /status`, `net start w32time` and `w32tm /resync /force` with the
      elevation note. The code half of the login problem is fixed and tested (task #48): the panel prints the
      clock it believes, ignores a stored lockout longer than its own 15-minute lock, and `scripts\admin.cmd
      status` reports both. No code can make a phone's code match a wrong clock, so until one sync succeeds,
      sign in is still the owner's step.
- [x] **Restart the admin panel** — closed 2026-12-12. Nothing was listening on 127.0.0.1:8790, no journal
      run and no model call were in flight, so `scripts\admin.cmd serve` was started and checked over real
      HTTP: `/healthz` 200 with the CSP/nosniff/DENY/no-referrer/COOP headers, `/login` rendering the clock
      line, a hostile `Host` header still 403, the CSRF cookie still `HttpOnly … SameSite=Strict`, and no
      state file written by the GETs. Sessions live in memory, so whenever it is next stopped everyone is
      logged out — that is the design, not the bug this item was about.
- [ ] **Decide whether the live Instagram pack gets its cards now** — the Perchance
      question below is closed: the driver is deleted and packs draw from the local
      engine. Its piece already has four cards in the media library, so **Regenerate
      images** on `brf_2d98b705f17c / 20261108T125616Z` only copies them into the pack.
      Social generation stays an explicit owner action, so it has not been pressed.
- [ ] **Approve installing FFmpeg** — gates only the final encode (Phase 5). Verified absent on this machine
      (`shutil.which('ffmpeg')` → None, and `video tools` reports the same from PATH). Everything up to the
      MP4 works without it: a stored article is already storyboarded, drawn, previewed and captioned for
      real. A static build is the owner's call on a metered 8 GB laptop; this platform will not download one.
      The same decision covers **Piper** (narration, plus a voice and its licence in `data\voices`) and
      **whisper.cpp** (transcription) — both absent, both unnecessary for the cue files this engine writes.
- [ ] **Create a free Hugging Face account + read token** — the registry confirms both
      Spaces answer HTTP 200 (`black-forest-labs-flux-1-schnell.hf.space`,
      `lightricks-ltx-2-3.hf.space`), so the only thing missing is `HF_TOKEN`.
      5 shared GPU-minutes/day, no card. Without it the FLUX adapter can be tested
      offline but cannot produce a live image; the local engine is what packs use.
- [ ] **Choose automatic vs approval-only publishing** per platform (§18 of the brief
      allows auto-publish for routine content; the standing rule so far is never).

## Phase 0.5 — stabilise

- [x] Lock identity in `lexbrief/locks.py`: PID **and** process start time / executable.
      Proven in production — it reclaimed three orphaned locks on the live install.
- [x] Reconcile the 78 `runs` rows stuck at `running` (now `abandoned`, with a note);
      reports are checkpointed at run start and after each stage.
- [x] Persist the job queue into the `jobs` table; the panel mirrors and restores it.
- [x] Cap `data/raw_backups` retention (312 MB → 75 MB on the live install, and enforced
      as each copy arrives).
- [ ] Scheduled task: `WakeToRun=False` and `LastTaskResult=0xC000013A` — runs die on
      sleep or logoff. The second half is done (#113, 2026-12-12: the runner installs `lexbrief\console_guard.py`,
      and the first production console-close released both locks, finished its own `runs` row as `abandoned` with
      the event named, and left zero `.lock` files); `Logon Mode: Interactive only` and `WakeToRun=False` are
      re-registration decisions for the owner, since a non-interactive session has no console to close and no
      tray-resident Ollama to start. See Phase 8's #103 item and RUNBOOK §6.1.
- [x] **`scripts\restore.cmd` — the restore path exists, and it has been walked.** Closed 2026-12-12 (#101).
      `lexbrief/restore.py` inspects a copy (`quick_check`, tables, row counts, which later-phase tables it
      predates), rehearses it (`drill`: rebuild, check, open through the app's own `connect()`, read panel
      counts out of it) and performs the swap behind `--apply` — safety copy first, previous file kept as
      `lexbrief.db.before-restore-<stamp>`, and a refusal while the panel or a run holds the database. Verified
      against a copy of this machine's own database: 36,970,496 → 35,569,664 bytes, `events` 2546 → 2429 exactly
      as the dry run predicted, the app then reading 2392 pending events from the result. See
      [RUNBOOK §5.16](docs/RUNBOOK.md). Pressing `--apply` on the real `data\lexbrief.db` stays the owner's step.

## Phase 1 — local AI infrastructure

- [x] `lexbrief/policy.py` — ₹0 enforcement, host allow-list, refusal of paid-shaped
      endpoints, with 23 tests.
- [x] Schema v5 (additive): `providers`, `provider_calls`, `jobs`, `agent_runs`,
      `source_health` and 14 more, with `CHECK (cost_inr = 0)`.
- [x] `lexbrief/providers/` — declared catalogue, real probes, honest states, and
      `scripts\providers.cmd`. Verified against the live machine.
- [x] `lexbrief/ai/gateway.py` — the single queued entry point for every model call:
      provider gate → one-call gate → RAM gate → call → schema validation → counted
      repair → `agent_runs` + `provider_calls` at ₹0. All seven former
      `OllamaClient(settings)` sites now go through `model_client()`; a deferred call
      parks a `jobs` row instead of losing the prompt. 48 tests in
      `tests/test_ai_gateway.py`, including two that scan the source and fail if any
      pipeline module builds a transport directly again. Verified against the live
      machine: one real call, one ledger pair, ₹0, nothing parked.
- [ ] Hardware audit command regenerating the audit facts as JSON.
- [ ] Run the ten-suite model matrix overnight; publish `docs/MODEL_MATRIX.md`; switch to
      routed per-suite models.

## Phase 2 — research, evidence, editorial

- [x] `lexbrief/content/` — the lifecycle, the item store, the backfill and the mirror, and
      they are now load-bearing rather than adjacent. `lifecycle.py` is a pure 17-state
      machine (no imports from the storage layer, so it can be reasoned about on its own);
      `items.py` is insert-only versioning with a lock and a committed-content guard;
      `backfill.py` derives each item's state from the brief columns that actually record a
      decision; `sync.py` is the mirror that keeps `Repository` writes and content items in
      step, and it is built so that **a content failure cannot lose a brief**. Wired into
      `upsert_brief`, `set_review_status`, `set_publish_status` and `delete_brief`, with the
      last `sync_brief` outcomes held on the repository for the panel to read.
      `scripts\content.py` gained `sync` (with `--dry-run`). 121 tests across
      `tests/test_content_lifecycle.py`, `tests/test_content_sync.py` and
      `tests/test_content_cli.py`. Verified against the live install: 35 briefs → 35 items →
      35 versions, `sync --dry-run` found the one brief written before the wiring landed, and
      `gaps` still reports the two published-with-`review_status='draft'` briefs instead of
      quietly normalising them.
- [x] Fixed the one case the mirror got wrong in production: **a publish now moves the item.**
      Found by probing the live write path, not by a test — `approve_brief` sets
      `publish_status='published'` and nothing else, `drafting → published` is refused by the
      lifecycle on purpose, so every approval left its content item stranded in `drafting` with
      a note nobody reads. `lifecycle.route()` now returns the shortest strictly-forward path,
      capped at **one** intermediate state, and `sync_brief` walks it: the item records
      `drafting → approval → published`, and the `approval` row carries the reason ("a brief
      that reads as published could not have got there without it"). The cap is the safety:
      `idea → published` returns `None` rather than reconstructing `researching` and `verified`,
      because those assert an editorial history nobody witnessed. `sync --dry-run` names the
      gate too, so a preview can't differ from its run.
- [x] Retire the duplicate backfill in `lexbrief/storage/migrations.py`.
      `backfill_items()` used to write `state='approval'` for every brief it touched and took
      source ids from the generator's own `context_json` — which recorded 34 unreviewed drafts
      as approved content. It is now a documented shim over
      `lexbrief.content.backfill.backfill_from_briefs`, so there is one definition of
      "backfilled" instead of two that disagree. `backfill_claims()` is the same shape of shim over
      `evidence.ledger.backfill_claims_from_briefs`, so a claim cannot be seeded one way by the
      migration and another way by the CLI — which also retires the stale claim that backfilled
      claims start as `partially_verified`; they start as whatever the stored text supports.
- [x] Claim-level evidence ledger and the legal-identifier validator, with a verification report
      generated **before** approval. `lexbrief/evidence/` is four modules and one CLI:
      `text.py` folds case/quotes/hyphens so a quotation check is strict about words and not
      typography; `identifiers.py` extracts and grounds seven kinds against the stored corpus and
      calls an identifier that appears in the piece and nowhere in its sources `unmatched` — a
      fabrication risk, not a gap; `ledger.py` holds the six §11 statuses with `derive_status()`
      pure and the worst evidence winning, and treats `owner:` as final (a checker cannot un-decide
      a decision); `report.py` builds the verdict over every field except `body`, stores it with
      `cost_inr = 0` under a table `CHECK`, and separates *nothing has been checked* from *nothing
      was found*. `scripts\evidence.cmd` runs all of it — 8 commands, `--dry-run` before any write,
      `identifiers --file` for a draft that was never briefed. 154 tests across six suites.
      Documented as `docs/RUNBOOK.md` §5.10.
- [x] The gate is in the publish path, not beside it. `approve_brief` builds and stores the report
      **before** the brief changes state; a `blocked` report with no `--override-reason` raises, the
      brief stays `pending`, nothing exports and no deploy runs, and the refusal is logged with the
      `report_id` it answers to. With a reason it publishes and logs `verification_overridden`
      carrying the owner's sentence. Two named categories, because they ask for different work:
      `fabrication_risk` and `unverified_claims`. The panel gained **Run verification**, a plain-text
      `/cms/<brief>/report.md` and an *Override reason* box; `PublishError` gained `kind` so a
      refusal stops being logged as a breakdown. Three deliberate non-blocks, each with a test —
      an empty ledger, a `partially_verified` claim, and a report that cannot be built, because a
      defect in new code must not wedge the site it was added to protect.
- [ ] **Dossiers are the remaining gap in this line.** The table and `evidence_claims.dossier_id`
      exist and the ledger will store one, but nothing creates a dossier row yet, so claims are
      grouped by content item rather than by story. Needed before Phase 2 can claim a research
      spine: a dossier per event, the sources and claims under it, and the `verified` move on the
      item driven from it.
- [ ] Editorial memory: feedback capture + versioned profiles (`proposed` only from code).
- [ ] New content types as versioned prompts; extend the golden set, do not replace it.

## Phase 3 — on-page SEO, structured data and the technical audit

- [x] `lexbrief/seo/` as four modules and no more: `onpage.py` builds the record (title and
      description against character and byte budgets with truncation reported rather than hidden,
      focus terms counted inside the page, headings and links read from the shipped Markdown,
      findings and a review-ordering score), `structured.py` builds the `NewsArticle` from supportable
      fields only — no author, no image, no publisher logo, no word count invented for a validator,
      and a date the piece does not have is left out instead of filled with today — plus the
      byte-stable sitemap and the `export_bundle()` seam, `audit.py` runs the technical pass over the
      files on disk, and `studio.py` holds the store, the overlap and link views and `summary()`.
      `scripts\seo.cmd` exposes 10 commands. 181 tests across six suites. Documented as
      `docs/RUNBOOK.md` §5.11.
- [x] The unmeasured fields stay unmeasured, in code and in tests. `seo_records.keyword_data` and
      `ranking_data` default to `not_connected` and `measured_with` to `local-deterministic`; a
      shipped page carries only the nine front-matter fields this build can support; and **no command
      prints a volume, a difficulty or a rank** — `demand` exists to say that out loud. Tests assert
      the key set and the flags on generated output, so a future field cannot slip in carrying an
      invented number.
- [x] The bundle ships through the path the owner uses, not a side command. `approve` and
      `export-briefs` each build it, `sitemap.xml` is rendered from the same list `feed.xml` is, and
      building it is wrapped so a defect in a new module cannot stop a brief being written. Canonical
      host now comes from `LEXBRIEF_FEED_URL` on both export paths (an argparse literal was overriding
      it, which wrote two different canonical URLs into one site).
- [x] Every write path is behind a backup: `build --write`, `show --write` and `ready` share
      `_backup_or_refuse()` and refuse to write when the snapshot fails; `sitemap --write` is
      reproducible so it needs none; a dry run leaves no copy behind. Exit codes documented and
      tested: `0` done, `1` ran and the answer was no, `2` could not be carried out as typed.
- [x] Verified against the live install, not only the sandbox: 36 records for 36 content items,
      average 88.1/100, 12 blockers all on the six untitled *failed* briefs, and `seo audit` reporting
      **0 blockers / 0 warnings** over the 2 exported files after a re-export whose approved article
      text diffed byte-identical apart from `exported_at`. `seo ready` on a published item refused
      with exit 1 and logged no state change.
- [ ] **Search Console and any rank tracking are Phase 7 work, not a switch to flip here.** Until an
      owner-side account and authorisation exist, every demand field stays `not_connected`. Do not
      fill them from a guess, a competitor screenshot or a free tool's HTML.
- [ ] The audit reads the export directory, not the deployed site, and checks only relative link
      targets; there is deliberately no `link_health` command, because a machine that cannot reach a
      URL must not report that it checked one. A live check needs the owner's decision on outbound
      requests.
- [ ] `seo build --write` is manual. Wiring it into the scheduled pass is a one-line change, but it
      writes rows and takes a backup, so it belongs with the Phase 8 dashboard rather than silently
      joining the hourly run.

## Phase 4 — the local graphics engine, the media library and the image providers

- [x] `lexbrief/creative/` as four modules and no more: `templates.py` composes five SVG card layouts
      (square 1080², wide 1280×720, story 1080×1920, quote 1080², chart 1080²) in three palettes from
      fields a brief already holds, and returns `used` / `omitted` / `fit` so a shortened headline is
      reported instead of hidden; `render.py` turns SVG into PNG through the Chromium build already on
      this machine; `library.py` registers the result on `media_assets`; `studio.py` joins them.
      `scripts\creative.cmd` exposes 15 commands. 160 tests across five suites. Documented as
      `docs/RUNBOOK.md` §5.12 (the commands) and §5.3 (the pack they feed).
- [x] The renderer's four promises are code and are tested: it **measures** (dimensions, hash and byte
      count read back out of the file's own header — no Pillow, no matplotlib), it **defers** when free
      RAM is under `min_free_ram_mb` rather than risking the box, it **never writes a file it cannot
      stand behind** (bytes that are not a PNG of the requested size leave nothing on disk and a row
      whose status says why), and it runs **one browser at a time** across processes behind a lock that
      a crashed run cannot hold.
- [x] The media library is addressed, not strewn: `data\media\<item_id>\<asset_id>.<ext>`, one
      deterministic row per (item, slot, template) so a re-render corrects a row instead of starting a
      second one, sha256 + provider + prompt + licence + attribution + rights-review on every asset,
      `verify()` against six findings, retention that protects selected rows, and an `incoming/` adopt
      path for pictures the owner made by hand.
- [x] The Perchance driver is **deleted**, not disabled. It hid `navigator.webdriver` and injected a
      `Referer` to get past a human check — §"do not bypass website controls" — and it had never once
      produced an image here. `social/images.py` now draws packs through the local engine at ₹0, refuses
      when there is no piece to draw from, and refuses to file cards for a brief the mirror has not
      reached rather than burying them under `data\media\unnamed\`.
- [x] `lexbrief/providers/flux.py` is the one remote route, with the wire shape read from the Space's
      own `/gradio_api/info` on 2026-12-12, `policy.guard()` in front of every request, the token read
      at call time and written to no row, log or report, and a spent daily allocation recorded as
      `rate_limited` for tomorrow's queue rather than retried today.
- [x] Verified on the live install: `creative probe` → chromium-headless available, ₹0.00;
      `creative make --item itm_4b3ed9dce94d --apply` drew four cards (1080×1080 · 1280×720 ·
      1080×1920 · 1080×1080) and skipped the chart with *"no usable numbers"*; `creative verify` over 5
      rows → no findings; the cards were then **looked at as images**, which is how the banner overlap
      below was found. Eight defects were fixed on the way (deck over footer, chart claiming a slot it
      never drew, a re-render undoing a rights review, a stranded headline word, a story frame scored
      against a square, a CLI promising HTML and writing Markdown, a manual image route that stopped at a
      ledger row, and two different ids for one adopted file).
- [x] **The manual image route is complete end to end, and was run once for real.** A picture the owner
      made elsewhere goes to `data\media\<item_id>\incoming\`, is adopted by `creative incoming --apply`
      as `provider="manual"`, gets its rights decision from `creative review`, and — once `creative
      select` marks it — is copied to the **front of the pack** by `studio.pack_images()`, ahead of the
      cards the engine draws, with its licence and rights state travelling with it. A choice that cannot
      be carried (file gone, not a picture format, pack already full) is named in the pack's notes rather
      than dropped silently, and a slot the owner filled is not double-shipped with the card for it.
      Proven on a copy of the live database with the real browser: adopted `ast_d2bc9ba1f4fbccc0` →
      reviewed → selected → pack `01.png` the owner's 1200×800 file, then wide/story/quote, ₹0.00. That
      run also exposed adoption minting two ids for one file (plan hashed the incoming path, the row
      hashed the destination); plan, row and filename are one id now. Every place that told the owner to
      run a nonexistent `creative.cmd adopt` names the real sequence.
- [ ] **A live FLUX image needs the owner's `HF_TOKEN`.** The adapter is tested offline and its route
      state is honest (`TEMPORARILY_UNAVAILABLE: Not usable yet: environment variable HF_TOKEN`); no
      picture has come out of it on this machine.
- [ ] **The chart card has never been drawn from a real brief.** No stored item carries figures, so the
      template is proven by tests and one rendered demo. When a brief does state numbers, that is the
      first card worth generating.
- [ ] **Rights review is outstanding on the live cards** (4 of 5 rows) — the licence line says the card
      was drawn here, but marking it reviewed is the owner's call through `creative review`.
- [ ] There is a media library page but no media library *control* — corrected twice, 2026-12-12. The first
      half was #104: `/studio/media` lists every asset, its provider state, its licence line and serves the file by
      library key, which is what made this line's claim that the page did not exist wrong. The second half is #126:
      choosing which card an item uses, recording or withdrawing a rights decision and re-checking the rows against
      the files are presses on that page now, each the CLI verb's own call, each behind the backup that verb takes,
      and each proved on a copy of the live ledger (RUNBOOK §5.2.1). What stays CLI-only is drawing a card —
      `creative.cmd make --apply`, the one press on these pages that would need the renderer and the RAM floor.
- [ ] `creative make --apply` is manual by decision. It writes files and rows behind a backup, and a
      render needs ~1.5 GB free, so it stays out of the hourly run until the Phase 8 dashboard can show
      why a card deferred.

## Phase 5 — the video engine

- [x] `lexbrief/video/` as five modules and no more: `tools.py` measures FFmpeg, Piper, whisper.cpp and
      the local renderer off their own banners; `storyboard.py` cuts a stored article into timed scenes
      for one of three shapes and renders the script, chapters and cues from one timing source;
      `frames.py` draws one PNG per scene through the creative engine and writes the watchable
      `preview.html`; `assembly.py` builds the FFmpeg command, encodes behind a lock and a free-RAM floor
      and measures the film back out of its own container header; `studio.py` owns `video_projects` and
      `video_scenes`, the stages, the plan and the screens.
- [x] **The absence of a tool is a state, not a failure to hide.** `tools` prints
      `storyboard=yes, draw=yes, captions=yes, narrate=no, assemble=no, transcribe=no` on this machine,
      each no carrying the exact owner step. `assemble --apply` exits 1, prints the command it could not
      run, files `render_state = unavailable` with the reason, and leaves no `.mp4`. Nothing downloads a
      binary or a model, and no route is marked available from a documentation page.
- [x] The parts that need no encoder work today, and were run for real: storyboard, frames, preview and
      subtitles. 368 tests across the five video suites; suite total **1447 passing**; verified against a
      read-only snapshot of the live database with the original's size and mtime asserted unchanged.
- [x] `scripts\video.cmd` — 14 commands, dry runs unless `--apply`, a verified backup before every write,
      read-only commands that refuse `--apply`, and the same 0/1/2 exit convention as the other four CLIs.
      Documented as `docs/RUNBOOK.md` §5.13.
- [ ] **No MP4 exists on this install.** It needs FFmpeg on PATH, which is the owner's decision below;
      until then the deliverables are the frames, the preview page and the cue file.
- [ ] **No narration exists either** — Piper is absent and no voice is in `data\voices`, so the timings in
      every storyboard are the declared 150-words-per-minute estimate rather than a measured track. When a
      narration file does exist, assembly replaces the estimate with its real length automatically.
- [ ] **The video layer has a page but no presses** — corrected 2026-12-12, because this line claimed the page
      did not exist and `/studio/video` has been up since #104b: it renders `video status` — projects, the tool
      probe with each tool's own reason for being shut, and the route gates — and it is where the live install
      reads `video_projects 0`. What is still CLI-only is the writing: open a project, rebuild a storyboard, run
      a stage, which is #127. The watchable preview stays a file in the project folder opened from the console,
      not a panel route.
- [ ] **The live preview was watched, not screenshot-tested.** It was opened in a real browser against the
      verified sandbox — frames painted at 1280×720, Play advancing, stepping and scene-jumping working, no
      network requests — but nobody has watched it end to end for pacing judgement. That read is the owner's.

## Phase 6 — distribution, packages and the master pause

- [x] `lexbrief/distribute/` as one place a brief leaves the machine: `store.py` (a `publications` row per
      `(platform, brief_id)`, id derived so a retry updates the same row instead of hiding its attempts),
      `controls.py` (master pause and a per-platform opt-in that defaults to off), `http.py` (the only socket
      this package opens — policy-guarded before the connect and on every redirect, every attempt ledgered at
      ₹0, credentials never leaving one header), `credentials.py` (readiness as presence, never as value, each
      gap carrying its own owner step), and one adapter per channel.
- [x] **Nothing is claimed that was not measured.** `url` and `external_id` come only from a platform's own
      answer; `marked_posted` is the owner's word and stays `verified = 0`; `packages` reads its folder with
      `Path.stat` and flags a row that disagrees with disk; `carousel.write_pdf` parses the PDF it just made
      before calling it uploadable; `website.push` reads the deployed page back rather than trusting an exit
      code; `instagram.publish` refuses a card it cannot fetch over the public URL, because a row that says
      `published` about a picture Instagram never saw is the worst kind of green.
- [x] The pause cannot be walked past, and it is not a kill switch for local work. With it on, exporting,
      packaging, drawing and verifying all still run, and a press still leaves its `held` row — so releasing
      it is a decision, not a scramble. Unattended publishing needs a checkbox **and** a written reason per
      channel, and that switch does not overrule the catalogue's judgement that `instagram` and `linkedin` are
      manual routes: a schedule will never press them.
- [x] `lexbrief/distribute_cli.py` + `scripts\distribute.cmd` (12 verbs, 0/1/2 exits, the same `next:` block
      as the panel), and the panel's **Channels** page (8 routes) built on those same functions, so a press
      and a command cannot describe the state two ways. Ship and package builds queue as the one running job.
      Documented as `docs/RUNBOOK.md` §5.14, with six failure-recovery rows in §7.
- [x] 564 tests across the twelve Phase 6 suites, platform total **2011 passing**, orchestrator and evaluation
      untouched; and a 52-check live walk against a copy of the real database — checksum unchanged — that found
      and fixed eight defects, listed in `CHANGELOG.md`.
- [ ] **No bytes have left this machine, because no credential exists on it.** The live ledger reads
      `out 0`, and `status` prints the four owner steps rather than pretending otherwise: set
      `LEXBRIEF_DEPLOY_MODE` + `LEXBRIEF_PUBLIC_BASE_URL` for website, create a Google *Desktop app* OAuth
      client and run `youtube-authorize` for YouTube, and hold a professional Instagram account with Meta
      Advanced Access approved. Each is an account decision under the ₹0 rule, so none was made here.
- [ ] **Instagram is gated on the website channel by the platform, not by choice.** Its API takes an
      `image_url` and fetches the file itself, so the card must already be public. Until the first real deploy
      there is no URL to hand it, which is why `DEPENDS_ON` lists instagram under website and why a ship runs
      the deploy first.
- [ ] **LinkedIn stays manual until a legal entity holds the API.** The Community Management API is reviewed
      only for registered organisations with a verified Page, so the deliverable is the deck:
      `carousel.pdf`, `slides.json`, `alt.txt` and the slide PNGs in `data\social\linkedin\<pack-slug>\`.
- [ ] **The newsletter half of the plan's RSS row is unverified.** `feed.xml` is real and ships with the site,
      but beehiiv's free-tier API availability was never confirmed, so no code was written for it — the plan's
      own honest limit.
- [ ] **The distribution layer has no panel surface for a *single* platform's history yet** — the ledger table
      filters by channel and state, but there is no per-channel timeline page. Phase 8's dashboard work is
      where that belongs, alongside every other control that must do exactly what it advertises.

## Phase 7 — analytics, reports and the learning agent

- [x] `lexbrief/analytics/` as four read-mostly modules plus the store: `store.py` (13 metrics, each with its
      unit, direction and admissible platforms, provenance enforced by a schema `CHECK`), `sources.py` (health
      derived from the crawl records already on disk — **no socket opened**), `searchconsole.py` (the API
      route, the offline CSV route and the typed route), `reports.py` (four sections over three windows, each
      with its sample size and its withheld list), `learning.py` (the diffs, and the only path that makes one
      live). `lexbrief/content/feedback.py` gives `editorial_feedback` its first writer.
- [x] **A number carries where it came from or it does not get stored.** `api` / `manual` / `imported` on every
      observation, and a rollup of this database's own row counts is kept in `analytics_snapshots` as
      `local-db` so it can never be summed with a platform's answer. The write path picks the word — neither
      `collect()` nor `import_file()` accepts a `source` argument — so a downloaded CSV cannot be entered as
      a platform answer even by accident. A metric Google did not state is not derived here.
- [x] §19 is a number in the code, not a reminder. `--minimum-n` (default 5) with `MINIMUM_UNITS` behind it, so
      a section ranks only over a sample that could generalize, a failing section is **withheld and named**
      with the count it was short, and a mistyped `--minimum-n 0` is refused rather than clamped. Rates are
      derived from summed numerators and denominators and labelled derived; `position` is averaged, never
      summed.
- [x] The learner may only propose. `propose` writes `status='proposed'` and nothing else; `approve` /
      `reject` / `reverse` need a human name through `require_human`, and a **blank** `--actor` is refused like
      `agent` so an unset shell variable cannot file an approval under the owner's name. Reversing reads the
      stored `from_value` back instead of recomputing it. **No code path rewrites an approved article**, and
      that is asserted against the content digest, not just claimed.
- [x] `lexbrief/analytics_cli.py` + `scripts\analytics.cmd`: 14 verbs, 0/1/2 exits, every write behind a
      **verified** backup (copied, reopened read-only, `PRAGMA quick_check`, every live table name present) and
      a `--apply` the five read-only verbs refuse in our own words. `main()` returns argparse's refusals as
      numbers instead of raising. Documented as `docs/RUNBOOK.md` §5.15, with five failure-recovery rows in §7
      and the new tables in §9.
- [x] 350 tests across the seven Phase 7 suites, platform total **2367 passing**, with the orchestrator,
      the pipeline and the evaluation path untouched; plus a live walk against a copy of the real database —
      md5 unchanged, zero sockets attempted, `provider_calls` and cost unmoved — that found and fixed eight
      defects, listed in `CHANGELOG.md`.
- [ ] **Search Console is not connected, and the code says so rather than guessing.** `search-console
      --collect` answers `not_connected` until an owner creates a Google Desktop OAuth client, consents, and
      points `LEXBRIEF_GSC_CREDENTIALS` / `LEXBRIEF_GSC_SITE` at it. Until then `analytics.cmd import` is the
      route that fills the table, and every row it lands is tagged `imported`. Do not fill a demand field from
      a competitor screenshot or a free tool's HTML.
- [ ] **The learning agent has nothing to learn from yet, because nothing has been edited.** Re-measured
  2026-12-13 on the copy #69e pressed: the live install holds 36 items, 37 stored versions and **every version
      `author='agent'`** — 0 owner rewrites, 0 diffs, 0 profile rows — so `propose` files zero diffs at the
      default gate and prints the thin-sample sentence instead. That is the correct answer, and it is the reason
      the queue looks thin. Editing a brief in the panel is the owner step that starts this layer;
      the measured gap is the only evidence the module is allowed to use.
- [x] **The analytics panel surface was a reader; the one control it needed was not built.** Closed 2026-12-13
      (#128, #69e): `/studio/analytics` shows observations per channel, the Search Console state, source health,
      filed reports, the learner's pair counts and the diff ledger, and the ledger now has **three presses** —
      `POST /studio/analytics/approve`, `…/reject`, `…/reverse`, each a single-id call to
      `learning.decide_many` with the signed-in name as the actor. A write that changes what the platform proposes
      about *your* editorial voice is not a side effect of looking at a screen: it is a `POST` with the session's
      CSRF token, a verified copy taken first, its own `actions.jsonl` line and its own tests (11 new cases in
      `tests\test_admin_studio.py`), and the *reverse* button appears only while `learning.applied_since` says the
      approval is still the one the house is running. The refusals are the module's own sentences — a machine's
      actor name never reaches the ledger read, and a decided or superseded diff costs a copy and writes nothing,
      as it does at a console. Measured on a copy of the live file (`.scratch\verify_studio_analytics_presses.py`
      → `RESULT: 0 failure(s)`, 7 backups, live `8bd4e76ea51a4977…` unmoved): approve moved `headline_words
      [4, 16] → [6, 9]` and made the copy's only `editorial_profiles` row, reject left the voice exactly where it
      was, reverse put back the row's own `from_value`. What is still a command: `propose`, `import`,
      `search-console --authorize` — the card prints them rather than guessing at a window or a file.
- [ ] **No platform numbers exist because no channel has published.** Phase 6's live ledger is `out 0`, so the
      performance half of every report currently ranks on local counts or on rows you imported yourself. That
      is the state of the data, and each screen prints it as such.

## Phase 8 — hardening

- [x] **A gate block stopped rewriting the provider state.** Closed 2026-12-12 (#102). One honest low-RAM
      deferral on 2026-12-11T19:16:49Z latched `ollama` into `FREE_BUT_QUEUED`, every pass then recorded its own
      block as a fresh *"last real attempt"*, and the machine went 16 h 42 m without a brief while Ollama answered
      `/api/tags` with 2,400 MB free. `GatewayResult.reached` now decides whether `provider_calls` and the
      provider row may move; a refusal leaves one `agent_runs` row and nothing else.
      `tests/test_failure_injection.py` holds all seven promises — 36 cases.
- [x] **A latched provider reopens by itself.** Closed 2026-12-12 (#102). `_refresh_stale_state()` re-derives a
      queued or unchecked `ollama` row older than `retry_in_minutes` from one loopback probe and a RAM read
      (`allow_network=False`), so `scripts\providers.cmd --provider ollama` is no longer the only way out. Proven live on a
      copy with `socket.socket.connect` wrapped: hosts touched `['127.0.0.1', '::1']`, and the row moved from
      `FREE_BUT_QUEUED @ 12:42:10` to `FREE_AND_AVAILABLE @ 14:06:50`.
- [x] **…but the reopen could not age, and that was a fifth defect.** Closed 2026-12-12 (#102). Driving the
      reopen the way a pass does — stamp a copy's row to `FREE_BUT_QUEUED @ 12:42:10Z`, build the gateway, ask —
      probed **nothing**: the row read `updated_at = 14:32:30Z`, the minute the gateway was built, with zero
      sockets opened. `ProviderRegistry.sync()` stamped `updated_at = now` on every existing row, and
      `gateway_for()` calls it on a process's first gateway (`lexbrief/ai/gateway.py:765`) — once per pass, at its
      start — so every pass re-aged the whole catalogue and read that as a fresh observation. A latch that ages 0
      minutes cannot expire, so the mechanism written to unstick it was inert in production while green in tests.
      No test saw it because none built a gateway over a row that already carried history. `sync()` now reads the
      row and skips the write whole when nothing it owns has changed;
      `test_sync_is_idempotent_and_keeps_observations` went from `updated == len(CATALOGUE)` to `updated == 0` (the
      old assertion was the bug written as a spec) and two new tests hold the behaviour — one in
      `test_providers.py`, one driven through the gateway in `test_failure_injection.py`. Re-measured on the copy:
      probe fires, hosts `['127.0.0.1', '::1']`, `FREE_AND_AVAILABLE @ 14:35:08` with *"… 4071 MB free"*, then a
      real 55.2 s call that reaches the model (`reached: True`) moves the state again. Separately worth knowing:
      the live row's `12:42:10Z` was honest — `agent_runs` stops there too, because the 13:52:53Z pass died in the
      scrape stage and never built a gateway.
- [x] **A deferral no longer retires an event.** Closed 2026-12-12 (#102). `generate_pending` has its own
      `GatewayDeferred` branch — no brief, no event status change, pass stops — and `maintenance` returned the two
      events the old code burned (`evt_d4a6609417f0`, `evt_86729b02c284`) to `pending` on the copy, leaving the
      four genuine `InvalidModelOutput` failures alone. A second pass found nothing to do.
- [x] **One queue row per request, and a reason on every failed run.** Closed 2026-12-12 (#102). 38 parked
      `model.*` rows on this install group to **3** distinct requests under `queue_job_id`. 38 `runs` rows had a
      bad status and an empty `error` (22 of them `failed`); `runs.error` is now filled from the per-event reasons
      behind an invariant guard, and `deferred` is a run status of its own.
- [x] **The repair ran itself, unattended, on the live database.** Closed 2026-12-12 (#102). The hourly
      journalist pass at 13:52:53Z applied it: `data\reports\journalist\20261212T135253623034Z.json` records
      `"events": {checked 2, requeued 2, briefs_removed 2}` naming `evt_d4a6609417f0`, `evt_86729b02c284`,
      `brf_c00bcc3b45d9`, `brf_8c78e4c5c847`. Nothing needed pressing, and a later pass found 0 to do.
- [ ] **38 queue rows and 38 silent run rows are still on disk — and they are history, not a live fault.**
      Read off a proper (backup-API) copy at 14:0xZ: 38 parked `model.*` jobs grouping to **3** distinct
      requests, and 38 `runs` rows with a bad status and an empty `error` (22 `failed`: 20 `run-journalist` +
      2 `generate-briefs`; 16 `partial`). The code holds for anything written from now on; nothing retro-rewrites
      those rows, and it should not — they are the record of what the old code did. `scripts\pipeline.cmd status`
      prints the queue depth, and `scripts\maintenance.cmd --dry-run` reports the runs triage.
- [ ] **`run_grace_minutes = 180` means a dead pass stays `running` for three hours.** Observed end to end on
      2026-12-12: the 13:52:53Z row's PID was gone, its `finished_at` was empty, and its own maintenance pass
      correctly found *"0 stuck rows"* because the grace had not expired; the 17:52:52Z pass — the first to start
      past both 16:52:53Z and 17:34:56Z — marked it and the 14:34:56Z row `abandoned` with a named cause. The
      mechanism is right and now measured. If a three-hour window feels too long for the morning screen, shortening
      it is a setting, not a code change; the floor is that it must stay longer than the slowest legitimate stage,
      or a live pass gets buried. Owner's call.
- [x] **A console event no longer leaves stale locks or an unexplained `running` row.** Closed 2026-12-12
      (#113, inside #103), and proved by production rather than by a test: the 15:52:53Z pass — the first in two
      days to reach the model — was ended by a `console-close` at 16:25:36Z, 33 minutes in. It released
      `journalist.lock` and `generate.lock`, finished its own `runs` row as `abandoned` with
      `abandoned_by: "console-guard"`, `event: "console-close"` and `locks_released` in `stats_json`, named the
      cause in `runs.error`, printed one line to `journalist.log`, and left no `.lock` file and no orphaned
      `python.exe`. Two things this does **not** promise, both in RUNBOOK §6.1: the guard does not rewrite
      `data\reports\journalist\<run_id>.json` (that file still read `status: running` for a finished run), and
      it does not change what Task Scheduler prints — every death on 2026-12-12, guarded or not, reported
      `0xC000013A`, because `os._exit(130)` is not what the scheduler shows when Windows tears the console down.
      The log line is the signal; `scripts\startup.cmd check --only task` pairs it with the result code.
- [ ] **The journalist task still runs in the owner's console session.** Found while closing #102:
      `Logon Mode: Interactive only`, so a logoff, a console close or a shutdown can end a pass mid-stage
      wherever it stands — seen three times on 2026-12-12. #113 made the residue clean and the cause on the
      record; it did not remove the dependency, and this platform will not re-register a live task during a
      running pass. Making the path independent of an interactive console means re-registering with
      `Run whether user is logged on or not` (S4U / password), and that has its own cost: step 2 of
      `startup.cmd path` is a *user* Startup folder, so a machine that stays at the sign-in screen has no
      Ollama to ask. Owner's call, with the tradeoff written out in RUNBOOK §6.1.
- [x] **A latched provider reopened on the live machine, unattended.** Closed 2026-12-12 (#111). The row read
      `FREE_BUT_QUEUED @ 12:42:10Z`; the 15:52:53Z pass made two calls that reached the model — 682.87 s of
      extraction at 15:59:56 and 493.41 s of brief, both `ok` — which is only possible with the gate open, and
      the row now reads `FREE_AND_AVAILABLE @ 16:19:53`, detail *"last real attempt at 2026-12-12T16:19:53+00:00:
      ok — brief"*. `ai.log` holds no `failed event=… FREE_BUT_QUEUED` line after 12:42:10Z. One honest gap:
      nothing in `data\logs\*.log` records the refresh *moment*, because `gateway._refresh_stale_state()` has no
      logger and the row's `detail` is overwritten by each call — so the reopen is proved by inference from the
      ledger, not by a line saying `state refreshed`. Item below asks for that line.
      **It has stayed open through the next pass.** Re-read from the live database at 17:35:23Z — before the
      17:52:52Z one was allowed to start — the row reads `FREE_AND_AVAILABLE @ 2026-12-12T16:53:59+00:00`, detail
      *"last real attempt at 2026-12-12T16:53:59+00:00: ok — extraction · ok"*: call 47 restamped it, and the
      `·`-chained refusal history that #102 found repeated five times in one column is gone from it entirely.
      `evt_d4a6609417f0` and `evt_86729b02c284` are both still `pending`, which is #110 holding in production.
- [x] **The reopen says so.** Closed 2026-12-12 (#114). `_refresh_stale_state()` used to change a latched row
      and leave no log line, so the only trace was the next `provider_calls` row — and `providers.detail` is
      overwritten by every call after it, which is why #111 had to be proved by inference. It now appends
      `provider ollama <old> -> <new> (gate refresh)` to `ai.log` **only when the state moved**, outside
      `_db_lock`, inside `try/except OSError`: a diagnostic cannot be allowed to decide whether a model call
      goes ahead. Three cases in `tests/test_failure_injection.py` (the reopen writes, a confirming probe
      writes nothing, a full disk that raises still lets the call succeed and the row reopen);
      `test_failure_injection.py` + `test_ai_gateway.py` → 87 passed in 10.89 s. No live line existed at 17:45Z
      (the row read `FREE_AND_AVAILABLE @ 16:53:59Z`, so the refresh returned before probing — correctly). The
      first one is there now, at `ai.log` line 96:
      `2026-12-12T20:00:26+00:00 provider ollama FREE_BUT_QUEUED -> FREE_AND_AVAILABLE (gate refresh)`, written by
      the 19:52:52Z pass's first gateway against the latch the 18:35:43Z pass left. The row it moved reads
      `updated_at = 2026-12-12T20:00:22+00:00` with the probe's own detail — *"http://localhost:11434 is answering
      with 1 model(s) installed; 3486 MB free"* — so the log line and the ledger agree, which is what #111 could
      only infer. `findstr "gate refresh" data\logs\ai.log` is the command that looks for them.
- [x] **The pass that reopened the gate deferred its own brief on the RAM its last call was still holding
      (#123).** Closed 2026-12-12. Two consecutive passes, the same two seconds. 17:52:52Z: call 51
      `extraction · ok` ran 774.607 s and is stamped 18:35:42Z; call 52 `brief` is stamped one second later,
      `deferred` after 0.283 s, *"only
      176.7 MB free, below the 256 MB inference headroom"*. 19:52:52Z: call 53 `extraction · ok` ran 1538.795 s
      ending 20:26:01Z; call 54 `brief` follows at 20:26:03Z, *"only 168.0 MB free"*. `record_call` stamps at
      completion (`providers/registry.py:345`), so those stamps are finish times: the brief is being refused
      seconds after the call that filled the RAM returned. The 256 MB floor is `RESIDENT_MIN_FREE_MB`, chosen
      because `_model_resident()` is true — `OLLAMA_KEEP_ALIVE` defaults to `5m` (`config.py:214`) and every
      generate sends it (`ai/client.py:331`) — so the model is holding ~4.35 GB on a machine that reads
      **5152 MB free** at 20:32Z once Ollama has let go. The row reads `briefs=0/2
      briefs_status=skipped_low_ram duration=1990.66s`, and `evt_86729b02c284` is still `pending` with
      `updated_at = 13:52:53Z` for the second pass running, which is #110 holding rather than a new fault.
      This is the price of the "release the model between events" line in the owner-decision list, and it is
      arithmetic rather than taste: a reload costs 37-47 s, a deferred brief costs the event. **The fix is
      landed** and bounded: when `check_memory()` would raise *with the resident floor*, the client POSTs
      `keep_alive: 0` (the `bench.unload_model` shape) under `_MODEL_CALL_LOCK` with a 10 s ceiling, clears
      `_warm`, polls `/api/ps` until the model is gone, re-reads free RAM against the real
      `min_free_ram_mb` floor and re-decides exactly once. Never for a cold model, never a second time, and the
      pre-flight `check_memory()` in `orchestrator.py` stays a pure read — the release is reachable only from
      `generate_json(may_release=True)`, because there the model holding the RAM is the same model the next call
      is about to load. A release that recovers nothing defers with both readings in the reason; a release that
      buys the call writes `model released for RAM: <before> -> <after> MB free, load floor 1500 MB, waited 0.0 s`
      to `ai.log`, outside `_db_lock` and inside `try/except OSError` like #114's refresh line — the test asserts
      the exact rendering `model released for RAM: 168.0 -> 5152.0 MB free` + `load floor 1500 MB`. Measured live
      at 21:01Z on a verified-idle box (`.scratch/verify_release_123.py`, `RESULT: 0 failure(s)`): the model
      loaded in **41.432 s** and left the box reading 1,037.9 MB free; the gate blocked (the verifier forces the
      first reading to 168.0 MB to reproduce a real pass), released, re-read **6,167.9 MB** and passed the call
      in **6.217 s** — so the recovery costs a reload, not the event. `waited_seconds: 0.0` because Ollama
      answered `/api/ps` empty on the first poll. 5 new cases in `test_ai_prompts_client.py` (18 total, including
      one that holds the model lock to prove the release waits rather than stomping, and one that asks about
      memory and asserts no release POST) and 2 in `test_failure_injection.py` (41 total, the log line and its
      absence) → 107 passed in 10.92 s across client + injection + gateway, 252 passed in 26.75 s across the
      wider model layer. The full suite then ran on the same idle box at 21:07:09Z → 21:16:46Z: **2743 passed in
      574.87 s**, exit 0, with `--collect-only` reading 2743 on the same tree
      (`.scratch/phase8-release-123-full-suite.txt`).
      `findstr "model released" data\logs\ai.log` is the lookup; no production line exists
      yet, because it needs a pass whose *second* brief is genuinely RAM-blocked.
      *Closed 2026-12-13 by #130 (#69g)*: the 01:52:53Z pass wrote two of them — `202.0 -> 5296.0 MB free` at
      02:32:12Z and `217.2 -> 5163.3 MB free` at 02:55:02Z, `load floor 1500 MB, waited 0.0 s` both, `grep -c`
      reading **2** — each followed by the `brief ok` line for the event it unblocked. RUNBOOK §6 carries both.
- [x] **The benchmark artifact for this laptop exists — the last piece of #103 (#112).** RUNBOOK §6.1 used to
      point at `docs/benchmarks/` for numbers that had never been written, and it named the wrong tool for them:
      `scripts\startup.cmd bench --json` prints boot-path costs and writes nothing, while
      `scripts\bench_deepseek.cmd` is what writes `docs/benchmarks\bench_<host>_<stamp>.json`. Both were run on
      2026-12-12 in the gap between a dead pass and the next scheduled one, and four reports are now in that
      directory. `bench_Latitude_20261212T171811Z.json`: load 47.471 / 42.911 s, prefill 44.261 / 42.970 s for 365
      tokens (**8.3 tok/s — a fifth of the wall and 5× slower per token than generation**), generation
      **1.66 / 1.873 tok/s**, and available RAM bottoming at **0.5 and 0.2 MB**, so the tool's own recommendation
      reads `safe: false`. `bench_Latitude_20261212T172638Z.json` is the case cut from that run, executed four
      minutes later as `--contexts 8192` and finished at 17:26:38Z — 26 minutes before the next call was allowed
      to start: load 37.544 s, prefill 41.666 s, generation 140.244 s at **1.825 tok/s**, worst free RAM
      **0.4 MB**, `safe: false` again. So all three of `bench.DEFAULT_CONTEXTS` are measured, and 8192 is the
      finding nobody expected: a bigger context was neither slower nor safer, because at 365 prompt tokens the KV
      cache is allocated rather than filled. `num_ctx` is not this machine's lever — prompt length and model size
      are. `boot_Latitude_20261212T172001Z.json`: orchestrator cold start 1.372 s (of which
      `requests` is 839 ms by `-X importtime`), backup-API copy 0.358 s, `quick_check` 0.072 s on 35.52 MB, panel
      boot 0.548 s with 6.2 ms median requests, whole run 13.8 s. The reconciliation is in RUNBOOK §6.1 and
      MODEL_BENCHMARK_PLAN §1: **~1 tok/s is a whole production call, ~1.5 tok/s is generation inside it** — the
      1.77 tok/s of the November baseline has now been reproduced at 1.66–1.87 on the *same laptop*, because there
      is only one laptop: WMI answers **Latitude 5280**, i5-7300U, 2 cores / 4 threads, 8,465,231,872 bytes, which
      is what `HARDWARE_AUDIT.md` §1 recorded on 2026-12-11 when it flagged the README's "Latitude 5520". That
      5520 had since spread into the plan and the benchmark file as though it identified a second machine, and
      "§1 was taken on a Latitude 5280 and has never been reproduced here" was therefore describing a box that does
      not exist — the sentence that had excused every inherited figure in the project. All four docs now say what
      WMI says. Two bugs came out of
      the measurement, both in `startup.panel_boot`: the sandbox had no `admin.json` so `serve()` exited and the
      panel row was null for 30 s, and Flask's banner went to stdout so the redirected `--json` would not parse.
      Delivered, which closes #103 outright: the full suite ran on a machine verified idle first — no
      `llama-server` process, 4,322 MB available — from 18:43:45Z to 18:54:42Z on 2026-12-12 and reports
      **2716 passed in 655.25s**, exit code 0, no failures and no skips, verbatim at
      `.scratch/phase8-full-suite-115-117.txt`.
- [x] **Two `running` rows aged out on the grace, as designed, and were caught together.** Closed
      2026-12-12. `20261212T135253623034Z` and `20261212T143456400699Z` (pre-guard deaths) stayed `running`
      until `RUN_GRACE_SECONDS = 10800` passed — 16:52:53Z and 17:34:56Z respectively — and the 16:34:56Z pass
      started too early to catch either. The 17:52:52Z pass took both at once:
      `journalist.log` → `2026-12-12T17:52:53+00:00 run=20261212T175252941218Z maintenance: runs abandoned->2`,
      and both rows now read `abandoned` with
      `error: "marked abandoned by maintenance at 2026-12-12T17:52:52+00:00: no live process can finish this run"`
      and `stats_json` carrying `abandoned_by: "maintenance"`, `grace_seconds: 10800`, the original
      `started_at` and `stage_status_at_start`. Expected, not a fault, and the only `running` row on the
      machine now is the pass that reclaimed them. The separate item below — that three hours is a *setting*,
      not a code change — stays open as the owner's call.
- [x] **The repair fix worked on the live machine, and the pass that proved it named every reason it stopped.**
      Closed 2026-12-12. `20261212T175252941218Z` ran 17:52:52Z → 18:35:43Z, 2570.3 s, and finished `partial`
      with `scrape=partial stored=186 new=7 events+=7 briefs=1/2` and one honest error line. Four things this
      file has been waiting on are in that single pass: `evt_d4a6609417f0` finally has a stored brief
      (`brf_c00bcc3b45d9`, `status ok`, and the event `done`) where every earlier pass left it `pending` with a
      refusal — the #102 repair rule, seen working; both stale `running` rows were reclaimed at its start
      (item above); its second event was deferred by the RAM gate and **stayed `pending`**
      (`evt_86729b02c284`, `updated_at` still `13:52:53Z`) — #110 holding for a cause the tests never injected;
      and the provider latched `FREE_BUT_QUEUED @ 18:35:43Z` from a measurement rather than from history.
      That latch was #114's first live chance: `retry_in_minutes = 30.0` makes the row stale at 19:05:43Z, so the
      19:52:52Z pass reaches `_refresh_stale_state()` with a queued state and an expired age. Written above as the
      mechanism and the arithmetic, not as an observation — and the observation has since landed: `ai.log` line 96,
      `2026-12-12T20:00:26+00:00 provider ollama FREE_BUT_QUEUED -> FREE_AND_AVAILABLE (gate refresh)`, exactly the
      line that arithmetic predicts, with the row it moved carrying a probe's detail and 3486 MB free. So the
      latch was lifted by a refresh rather than by a call restamping it, which is the distinction #114 exists to
      make readable.
- [x] **A length repair that makes the brief worse is kept anyway (#115).** The only repair this install has
      produced in production moved `evt_d4a6609417f0` from **232 words to 173 against a [280, 550] band**
      (`raw_output.length_repair = {"from_words": 232, "band": [280, 550], "to_words": 173}`), and did it after
      **357.094 s** of the only model (call 50). `generator.py` assigns `brief = _require_brief(retry)` and never
      compares the result to the band it asked for, so the worse draft replaced the better one and the row still
      reads `status: ok`. Context, not excuse: 13 of the 31 stored `ok` briefs are below the 280 floor
      (min 34, median 282, max 588), and both December briefs are (230, 173) — this model overshoots short
      rather than long, so a repair asked to grow often shrinks. The fix costs nothing: keep whichever draft is
      nearer the band, record which was kept, and say so in the log line. **Landed 2026-12-12** as
      `_off_band()` in `generator.py` plus three of the six new `test_ai_generator.py` cases; green in the
      2716-test run above.
- [ ] **The repair asks for numbers the profile does not own (#116).** `_LENGTH_INSTRUCTION` in
      `lexbrief/ai/prompts.py` hardcodes *"total between 300 and 450 words"* while the trigger that fires it
      comes from `profiles.repair_band()` — `acceptable_words`, derived as `body_words` −20/+100. That is the
      drift `profiles.py`'s own docstring names as the reason the band is derived and not set: *"a profile whose
      prompt says 300-450 and whose repair trigger says something else."* Today they agree by coincidence
      (300-450 vs 280-550 of the same defaults); an approved `body_words` moves the prompt and the trigger and
      leaves the repair asking for the old target. Fix: pass the live `body_words` in, defaulting to
      `VOICE_DEFAULTS` so a machine with no approved profile renders a byte-identical instruction. **Landed
      2026-12-12**: `length_repair_instruction(words, body_words)` takes the live target, `_house_voice` returns
      it with the band, and `test_the_repair_instruction_asks_for_the_approved_body_range` plus the pinned default
      sentence in `test_ai_prompts_client.py` hold both sides.
- [ ] **A stored brief is stamped with the minute the pass picked it up, not the minute it was written (#117).**
      `generate_event_brief()` takes `now = now or utc_now()` at entry and reuses it for `briefs.created_at`,
      `briefs.updated_at` and `events.updated_at` after 21 minutes of model calls. Measured: `brf_c00bcc3b45d9`
      and `evt_d4a6609417f0` both read `18:01:09Z` — which is call 48's start (`18:09:20Z − 490.963 s`) — while
      `ai.log` stamped the finished brief `18:22:47Z`. What that drift actually costs, read off the queries:
      `list_briefs` ends `ORDER BY b.updated_at DESC`, so the pending list and the feed order by pick-up time
      rather than by writing time; `events.updated_at` carries the same stale stamp, so "when did this event
      last move" is wrong by the whole model phase; and `--since` compares
      `COALESCE(NULLIF(substr(e.event_date,1,10),''), substr(b.created_at,1,10))`, so for an event whose
      `event_date` is blank a pass that starts before midnight and stores after it files the brief on the day it
      *began*. It did not happen on this pass — `evt_d4a6609417f0` has an `event_date`, so export reads that —
      which is why the item is about the stamp being false rather than about today's export being wrong.
      Fix: take the write-time clock afresh for the row and for `mark_event`, keep an injected `now`
      authoritative so the tests stay deterministic. **Landed 2026-12-12**: `written = now if stamped_by_caller
      else utc_now()` covers `created_at`, `updated_at` and `mark_event`, and the last two of the six new cases
      pin it from both directions. Forward-only — `brf_c00bcc3b45d9` still reads `18:01:09Z`, because nothing
      rewrites a stored row to a moment nobody recorded.
- [ ] **A deferral after extraction discards the whole extraction — 774.607 s on this pass.** Call 51 ran
      `evt_86729b02c284`'s extraction to completion (`ok`, 774.607 s, 18:22:47Z → 18:35:42Z) and the very next
      call — its brief, refused after 0.283 s — answered *"only 176.7 MB free, below the 256 MB inference headroom"*.
      Nothing was written for it, because extraction text lives in `briefs.raw_output`, and that row is only
      created when a brief succeeds. So the next pass pays the same 13 minutes again. #110 did its job (the event
      is `pending`, not retired) but the money is spent twice. Fixing it means persisting extraction per event —
      a table or a column, with its own cache key on `prompt_version` and the article set — which is a schema
      change and a migration, so it is listed rather than done. Note the arithmetic this implies for the plan:
      on this laptop one event is 491 + 449 + 357 = **1,297 s of model**, so two briefed events are ~2,600 s of
      calls plus a ~500 s scrape — comfortably inside the 2-hour interval. The clock is not the constraint, the
      resident model is.
- [ ] **Let a pass release the model between events, and a second brief becomes possible.** The refusal above is
      a consequence of `OLLAMA_KEEP_ALIVE=5m`: after `evt_d4a6609417f0`'s repair finished at 18:22:47Z the server
      kept 4.1-4.4 GB, so the free-RAM reading each call takes saw ~176 MB and deferred the next brief — and
      would have deferred it again at 18:35:43Z, minutes later, for the same reason. An explicit unload at the end
      of an event (`keep_alive: 0`, or `POST /api/generate` with an empty prompt and `keep_alive: 0`) followed by
      waiting for the RAM to come back buys the second brief for the 37-47 s reload measured in RUNBOOK §6.1. It
      touches the gateway's one-call rule and the pass's own budget, so it is a proposal rather than a change
      made in passing: the wait must be bounded, and a pass that cannot get the RAM back has to stop honestly
      the way this one did.
- [x] **Panel surfaces for evidence, SEO, media, video and analytics (#104)** — closed 2026-12-12. Six routes
      under `/studio`, one dashboard card: the ledger reads back a stored verdict instead of recomputing one,
      the SEO page states `not_connected` for demand and rank, the media route serves a file by library key and
      refuses every row that points elsewhere, the video page prints each tool's own reason for being shut, and
      the analytics page names the emptiness in every block. `restore status` is on the morning screen.
      Verified against a copy of the live database (`.scratch/verify_studio_panel.py`, `RESULT: 0 failure(s)`,
      live `lexbrief.db` sha256 unchanged) and covered by `tests/test_admin_studio.py`, 19 cases — which ran
      green beside `test_distribute_store.py`'s 23 in 55.61 s.
- [x] **`controls.state()` writes, and its docstring says it does not (#104 finding, closed as #122).**
      `lexbrief/distribute/controls.py:53-77` — `state()` called `initialize()` and then `_ensure()` per
      platform, and both `INSERT` a default row and `COMMIT`. Every panel route reads it through the header's
      distribution summary, so the first `GET` on a database that has never been published from creates six
      rows (`'*'` plus the five channels, `actor='system'`). Idempotent and behaviour-neutral — an absent row
      already means those defaults — but a read path that commits is the kind of thing that turns into a
      surprise later, and it was why the studio hub could not say "nothing here writes" without a qualifier.
      **Landed 2026-12-12** as sketched: a new `_view()` answers from `DEFAULT_ROW` and writes nothing,
      `state()` reads through it, and `_ensure()` stays behind the writers so a pause still creates the row it
      records. `test_reading_the_controls_does_not_seed_them` asks the same question twice on an unseeded
      database and requires the table to stay empty in between, then presses the real pause. The live check ran
      on a copy of the real database: its six rows cleared to 0, then `state()` twice plus `check()`,
      `is_paused()` and `wants_automatic()` left **0**, and the `pause()` after them wrote only `[('*', 1)]`.
      Forward-only, like #117 — the six rows the old read path seeded at `2026-12-12T07:02:32+00:00` are still
      in `data/lexbrief.db`, and nothing that reads them can tell the difference.
- [x] **The provider ledger and the ₹0 policy had no screen (#69a, closed as #124).** Landed 2026-12-12.
      Phase 1 wrote `panel_view()` and `policy.report()` for a dashboard that did not exist; for a day the only
      way to read either was `scripts\providers.cmd`, and the closest the panel came was the `provider_state`
      badge on a `/studio/media` row — a state copied onto a picture, not the ledger it came from. Now
      `GET /providers` and `GET /policy` join the nav, and the two writes are `POST /providers/sync` and
      `POST /providers/check` (job-queued, with a `remote` tick that is off and prints *"no request left this
      machine"* when left alone). Every figure on both pages is a return value from
      `ProviderRegistry`/`policy.report()`, never a query written in `panel.py`, so the panel and the CLI
      cannot disagree about what `deferred` means. Both POSTs are autocommit-safe, `guard()`-protected, logged
      to `data\logs\actions.jsonl`, and take a verified backup first — a refused backup writes nothing.
      The policy page has no control at all, and prints `flags_editable: False` rather than hiding it.
      Verified twice against a **copy** of the live database (`.scratch\verify_providers_panel.py`, output
      saved to `.scratch\providers-panel-124-verify.txt`, `RESULT: 0 failure(s)`): the two GETs changed no row
      in any table; `sync` rewrote **0 of 16 rows** and a second press a second later left `updated_at` alone
      too — which is the property #123 depends on, since that is the column `_refresh_stale_state` ages a latch
      against, and the live latch (`ollama FREE_BUT_QUEUED @ 2026-12-12T20:26:03+00:00`) survived both syncs on
      the copy intact. The unticked check attempted **zero** outbound requests with `default_remote` wrapped to
      raise, reported `checked: 16` as `3 · 8 · 2 · 3`, and left `provider_calls` at 54 — a probe is not a
      call. `data\lexbrief.db` hashed `8bd4e76ea51a4977…` before and after with 0 WAL bytes. Tests: 18 cases in
      `tests\test_admin_providers.py` (36.17 s), admin group **116 passed in 210.84 s**, and the tree collects
      **2761** against the **2743** run figure, which #69g re-measures on an idle box. Documentation is
      RUNBOOK §5.2.2 and the CHANGELOG entry for #124 — the latter also records the routing-order finding
      (a tokenless POST answers **400, not 405**, because Flask defers a method mismatch past `before_request`).
      Still open, and said so on the page: the ticked path has only ever been exercised against a scripted
      Space, so nothing has newly reached `huggingface.co` from this panel.
- [x] **The studio hub and the ledger page had no buttons (#69b, closed as #125).** Landed 2026-12-12.
      `/studio` and `/studio/evidence` have been read-only surfaces since #104, and every decision they showed
      was still a console verb. Three writes now: `POST /studio/move` (`ContentStore.transition` with the
      session name as actor), `POST /studio/evidence/verify` (`report_for_item(store=True)`), and
      `POST /studio/evidence/claim` (`EvidenceLedger.set_status` with the typed reason). The move card is
      `lifecycle.allowed_next` rendered rather than a list of all seventeen states, so a state the machine
      cannot reach has no button — and a hand-made POST for it is refused by the module, not by the form. The
      backup rule is the CLI's, copied: `move` and `report` take no copy because a state row and a report row
      are both append-only and the newest one wins; `status` takes a **verified copy first** because that press
      overwrites a derivation with the owner's word, and its three refusals (blank reason, unknown status,
      unknown claim) spend no slot in the fourteen-deep rotation. Verified against a **copy** of the live
      database (`.scratch\verify_studio_presses.py` → `.scratch\studio-presses-125-verify.txt`,
      `RESULT: 0 failure(s)`): five GETs changed no row in any of 31 tables; the card for the live `drafting`
      piece `itm_281f6e6d5d32` printed 7 forms / 6 required-reason inputs / 4 confirm dialogs against
      `allowed_next`, `requires_reason` and the protected-or-exit rule respectively, and re-read itself from the
      new state after the press into `approval`; four accepted moves wrote 4 `content_states` rows and nothing
      else; the verify press grew `verification_reports` by exactly 1 with no backup; the claim press wrote
      `lexbrief-20261212T224337544613Z.db` before the UPDATE and named it in `actions.jsonl`; `urlopen` —
      patched in `urllib.request` *and* in the flux module's own namespace, the two ways the tree can reach a
      network — was **never called**, and `provider_calls` stayed at 54. Routing stayed as #124 measured it:
      405 / 400 / 400 / 302. Live file `8bd4e76ea51a4977…` unchanged, the same hash #124 recorded.
      **Two bugs came out of building this.** `LEDGER_WEAK` was spelled by hand in `panel.py` while
      `EvidenceLedger.weak_claims()` filtered on its own set, and they disagreed on `outdated`: the pieces row
      counted a weak claim the table beneath it refused to list — the read-through-the-module rule broken in
      the one file that had never broken it. There is now one `WEAK_STATUSES`, derived in the ledger as
      `CLAIM_STATUSES` minus `verified` so an unrecognised status arrives weak, imported by the panel behind an
      import-time assert; reverting the filter fails both page tests (measured: row printed 3, list held 2).
      And `IllegalTransition` used one sentence for every refusal, so a reason-less move to the gate read as
      *"editing → approval is not an allowed move; from editing the next states are … approval …"* — denying an
      edge and naming it in the same breath, on the screen where the reason gets typed. That branch is reached
      only along an existing edge, so it now says *"is an allowed move, but it needs a written reason"* and the
      panel's lead-in dropped "this move". Tests: 18 new cases (16 in `tests\test_admin_studio.py`, 1 in
      `test_evidence_ledger.py`, 1 in `test_content_lifecycle.py`); measured groups — evidence ledger 40 in
      0.54 s, studio 35 in 71.63 s, admin+evidence twelve files **304 passed in 355.87 s**, content three files
      122 in 8.12 s, and the eleven guard files — orchestrator, evaluation, publishing, review_export,
      admin_panel, jobs, evidence_gate, deploy, notifications, maintenance, console_guard — **205 passed in
      176.21 s** (`.scratch/critical_group_125.txt`, exit 0, and `--collect-only` on the same eleven names reads
      205, so the group is identified rather than assumed). The tree collects **2779** against **2761** at
      #124's close; the run figure stays **2743** until #69g. Documentation is RUNBOOK §5.2.1 (presses, backups,
      the measured block) plus the CHANGELOG entry.
      Not from this work but noticed while waiting on the 21:52:52Z pass: that pass has **no process** — its
      `runs` row still says `running` with an empty `finished_at`, the last write to `lexbrief.db-wal` and the
      last line in `ai.log` are both 22:00:16Z (the gate's `FREE_BUT_QUEUED → FREE_AND_AVAILABLE` refresh), no
      `python.exe` is running, and 3.66 GB is free. `maintenance.reconcile_runs()` marks such a row `abandoned`
      once the grace window passes, so nothing was written by hand — but the window is
      `RUN_GRACE_SECONDS = 3 * 3600` and `stale_runs` compares `started <= now - grace`, so a row opened at
      21:52:53.474Z is not stale until 00:52:53.474Z and the 23:52:52Z pass is one hour short of naming it.
      The first pass that will is **01:52:52Z on 2026-12-13**, which is the moment to re-read the row.
      `grep -c "model released" data\logs\ai.log` is still **0** at the time of writing, so #123's production
      observation remains owed — *it landed 2026-12-13: the count is **2** now, both lines from the 01:52:53Z
      pass, recorded in RUNBOOK §6 and in #130 below.*
- [x] **SEO scoring, card choice and rights decisions had no buttons (#69c, closed as #126).** Landed 2026-12-12.
      Five presses, each one the call the CLI verb already makes: `POST /studio/seo/build` (`seo_studio.build_for_item`
      + `store`), `POST /studio/seo/ready` (`mark_ready`, reason typed, `g.session.admin_id` as the actor),
      `POST /studio/media/select` (`library.select_asset`), `POST /studio/media/licence` (`library.mark_reviewed`,
      one route for the decision and its withdrawal) and `POST /studio/media/verify` (`library.verify(repair=True)`)
      — the re-check the media page's own comment had been naming since #104. The two pages gate on the module's
      answer, not on a panel rule: the ready press is printed only while `lifecycle.route(state, 'seo_ready')`
      returns a path (a published piece gets the note quoting `None`, an `seo_ready` piece gets neither), and a
      select press only for a row that is `ready`, has its file and does not already hold its slot. Backups follow
      the commands — build/select/review/`verify --repair` each copy first and so does each button, including for
      the unchanged build and the refused selection — with one deliberate exception stated in the route: a press
      naming a row that does not exist is answered before the copy, because spending one of fourteen slots on an
      id that cannot write would be the panel inventing a cost. Verified on a fresh copy of the live database
      (`.scratch\verify_studio_seo_media_presses.py` → `.scratch\seo-media-presses-126-verify.txt`,
      `RESULT: 0 failure(s)`, 8 s): the drifted record `itm_79b59e7c5401` came back `record updated — score 95`
      and moved from `slug 'brief' title 'Untitled brief' score 55` to
      `'supreme-court-allows-bike-taxi-services-in-karnataka' / 95`; the reproducing record
      `itm_281f6e6d5d32` came back `record unchanged` **and still spent a copy**; `itm_21b516dd1371` walked
      `drafting → editing → seo_ready` as exactly `lifecycle.route`'s two edges, each `content_states` row carrying
      actor `editor` and the typed reason, then refused a second press with the module's own
      `already seo_ready`, then came back to `drafting` through the hub's move card at no backup cost;
      `itm_4b3ed9dce94d` (published) answered `no forward route from published to seo_ready` with its 2 state rows
      intact; the unavailable card refused with `… is unavailable, not ready: ProviderDeferred. Fix the asset or
      choose another one.` after taking its copy; the rights press set `rights_reviewed=1` and left the blank
      `licence_url` box alone, and `unmark=1` moved the flag back without losing the licence text. Whole-run rows
      written to the copy: `{'content_states': 4}` — `media_assets` and `seo_records` counts never moved, because a
      build press is an UPDATE keyed on `item_id` and a repair is an UPDATE of the row it measured. Seven GETs
      changed no row in any of 31 tables, fifteen refused requests (5 routes × GET / tokenless / signed-out:
      405 / 400 / 302) wrote nothing and spent nothing, `urlopen` was never called, `provider_calls` stayed at 54,
      and the live file stayed `8bd4e76ea51a4977…` with all four live media cards byte-identical — the script
      copies `data\media` and rewrites `media_assets.path` into the sandbox first, because that column is absolute.
      15 distinct verified backups against a rotation holding 14 of 14, which is why the run counts copies by name.
      **Two bugs came out of pressing them.** `library.verify`'s repair branch called `register_asset` without the
      row's own id, so it derived one from `(item_id, role, path)` — while a drawn card is filed under
      `card_identity`, which hashes `(item, role, template)`. The repair looked like a *new* asset and died on the
      `UNIQUE (item_id, role, path)` index instead of correcting the row it had just measured, taking
      `created_at` and `selected` with it; every media row on this machine is a `card_identity` id, so
      `creative.cmd verify --repair` was broken for all of them and not only for the button. `asset_id=asset["asset_id"]`
      makes it the same row: two deliberate drifts (one file +1 B, another −8 B) each measured `1 corrected`, the
      five ids stayed the five ids, `detail.previous_sha256` held the old hash and the file stayed 72,168 B.
      Second, panel-only: the build press blanked `seo_records.updated_at` — `store` writes
      `record["updated_at"] or now` and the route passed neither, while `build_many` computes one `now` and gives it
      to both the builder and the writer, so the scheduled pass stamped the column and a click emptied it. One
      `utc_now()` now goes to both. The existing test asserted only that the stamp *changed*, which a blank string
      satisfies; it and its sibling now match the full `…T…:…:…+00:00` shape. Tests: 56 passing in 117.85 s in
      `tests\test_admin_studio.py` (was 35 at #125's close) and 141 in 2.11 s across
      `test_creative_library.py` + `test_seo_studio.py` + `test_content_lifecycle.py`, including
      `test_a_repair_corrects_the_row_it_measured_even_when_its_id_came_from_a_template`. The tree now collects
      **2802** against **2779** at #125's close; the run figure stays **2743** until #69g. The command-hint guard
      reports 0 failures over **402** commands (393 before this task's prose, which it also checks). Documentation
      is RUNBOOK §5.2.1 (the press table, the backup
      reasoning, the measured block, both fixes) and the §5.11 / §5.12 command tables, which now say which of their
      verbs are buttons.
- [x] **The video page printed a *Next* column and had no button for it (#69d, closed as #127).** Landed 2026-12-13.
      Three presses on `/studio/video`, each one the call the console verb already makes: `POST /studio/video/open`
      is `video_studio.open_project(apply=True)` — the form carries no title and no length, because the module
      takes the title from the stored article and the seconds from the format, and the id is derived from
      `(item, shape)` so a re-press cannot start a second film; `POST /studio/video/storyboard` is
      `video_studio.storyboard_stage(apply=True)`; `POST /studio/video/run` puts `video_studio.run(apply=True)` on
      the **job queue** with the same `stages=` the console names and `capabilities=video_tools.capabilities(…)`
      handed in, so no stage probes a second time behind the panel. The *Next* text column became the button for
      the stage it names, with the console command still printed under it.
      **The refusal this task exists for happens before a job row does.** A run press asks `video_studio.plan_run`
      first and stops on any stage answering `can: False`, quoting the probe's own `reason` and `owner_step`
      instead of a panel-authored table: *not queued, because this machine cannot finish the job. Nothing was
      spent: no job, no backup, no frame drawn, no process started.* That ordering is the whole point of gating on
      the plan — a job that starts and stops itself is an owner watching a spinner to learn their machine has no
      FFmpeg. Unlike the SEO and media pages this one does **not** hide buttons the module would refuse (a shut
      route is a state with a reason, and the page is where you find out you have one); what it filters is the
      *stage* — a project whose next step is reviewing the film, or nothing pending, keeps its sentence as text
      and grows no form.
      Verified on a fresh copy of the live database (`.scratch\verify_studio_video_presses.py` →
      `.scratch\video-presses-127-verify.txt`, `RESULT: 0 failure(s)`), subject `itm_f79dfdcebf1f` — §5.13's
      piece, the longest stored article the ledger holds, and the copy began at `video_projects=0
      video_scenes=0` so every video row is this run's. This machine's probe: `[captions, draw, storyboard]` open,
      `[assemble, narrate, transcribe]` shut, `can_render=False`, `encoder=none`. Measured: open wrote 1 project
      row (`vid_cb92fe4e679b132f`, `planned`, 16:9, 90.0 s, title `Supreme Court Urges Calcutta High Court to E…`
      taken from the stored article) behind `lexbrief-20261213T002357627780Z.db`; the re-press answered
      `project existing`, same id, still 1 row, **and spent a copy** because `open_project` has no unchanged
      branch; `landscape-4k` refused with the engine's sentence (`unknown video format 'landscape-4k'; this
      platform builds explainer-90s, cards-60s, shorts-45s and nothing else`) after its copy; the cut filed 10
      scenes totalling 67.8 s at positions 1..10 in kinds `[closing, context, hook, outro, point, quote]` with
      `provider_calls` unmoved at 54; `run assemble` **before** the frames refused with *none of the board's 10
      scene(s) has a drawn frame, so there is nothing to encode* and left no job, no copy, no row and no file;
      `run frames` queued `veJIzRLM2rOT`, ended `ok` in **13.0 s** as a durable `('video-run', 'ok')` row, took
      its own **35.8 MiB** verified copy *inside the job*, and wrote 10 `media_assets` rows whose PNGs (29-64 KiB
      each) all sit inside the sandbox media root; the identical assemble press afterwards refused with the
      probe's own `ffmpeg is not on PATH on this machine` and set no `output_path`; `run preview` ended `ok` in
      0.4 s as 13,120 B of HTML naming all 10 frames. Whole run wrote `{'media_assets': 10, 'video_projects': 1,
      'video_scenes': 10, 'jobs': 2}` and nothing else — `itm_f79dfdcebf1f` is still `drafting`; three GETs
      (62/35/33 ms, ~11 KiB) changed no row in any of 31 tables; nine refused requests (3 routes × GET 405 /
      tokenless 400 / signed-out 302) spent nothing; the three existence refusals spent no copy; `urlopen` was
      never called; 6 distinct verified backups against a rotation holding 6 of 14; live file still
      `8bd4e76ea51a4977…` and all four live media files the same sizes — the first studio verification that can
      write image files, so the media folder is listed before and after as well as the database hashed. Audit
      tail `login, project-created, project-existing, open-refused, storyboarded, run-refused, run, run-refused,
      run`, every line actor `editor`.
      **Two bugs came out of pressing them.** `video_studio.get_project` answers a project nobody filed with an
      **empty mapping, never `None`** (the CLI tests `if not project:`) while both new routes tested `is None` —
      so a storyboard press for a made-up id fell through to the stage and spent a verified backup before
      failing, and a run press answered `require_project`'s sentence rather than the route's own. Both now read
      `if not found:`. Second, a refusal quoting two shut stages with their reasons and hints exceeds
      `FLASH_MESSAGE_LIMIT` (400), and a cut landing mid-sentence loses the refusal: the message now leads with
      the panel's two claims, puts the probe's reason next, and drops the install hints whole rather than
      truncating them, since the tool block above already prints each hint in full on the same page.
      Tests: `tests\test_admin_studio.py` **65 passing in 137.96 s** (was 56 at #126's close — 9 new,
      `test_the_open_press_files_the_row_the_command_would_write` through
      `test_a_run_press_for_a_project_that_was_never_opened_answers_a_flash_not_a_job`, including the refusal test
      that asserts against `plan_run`'s own `reason` so the panel cannot invent a stage-to-route table, and the
      blocked-board test that keeps its copy because the project row really did change);
      `tests\test_video_studio.py` **104 passing in 3.78 s**, and the engine needed no edit for this task, which
      is the point. The tree now collects **2813** against **2802** at #126's close; the run figure stays **2743**
      until #69g. The command-hint guard reports 0 failures over **408** commands (402 before this task's prose).
      Documentation is RUNBOOK §5.2.1 (page table, three press rows, the queued-backup reasoning, the measured
      block, both fixes) and a new §5.13 paragraph naming which of the engine's verbs are buttons now.
      Two live observations, neither from this work. The 23:52:53Z pass is now `abandoned` with
      `terminated by console-close at 2026-12-13T00:04:04+00:00, recorded by the console guard` and both locks
      released — #113's naming worked unattended on the live machine. The 21:52:53Z row is still `running` with an
      empty `finished_at` at 00:26Z, which is correct: its grace expires at 00:52:53Z, so the 01:52:52Z pass is the
      first that can name it. `grep -c "model released" data\logs\ai.log` is still **0** as this entry is
      written, so #123's production line remains owed — closed the same day by **#130**: the count is **2** now,
      both lines from the 01:52:53Z pass, and that pass did name the 21:52:53Z row `abandoned`.
- [x] **The diff queue printed the command that decides it, and had no button (#69e, closed as #128).** Landed
      2026-12-13. Three presses on `/studio/analytics`, and every one of them is the CLI verb's own call rather
      than a panel-side write: `POST /studio/analytics/approve`, `…/reject` and `…/reverse` each take one
      `proposal` id and an optional reason, and call `learning.decide_many(conn, [id], verdict, actor=…)` — the
      only function in this codebase that can make a voice live, since `approve` routes the band through
      `profiles.set_fields`. The actor is `g.session.admin_id`, not a form field, so `require_human` is the wall a
      scheduled task would hit if it ever held a cookie. One diff per press is a rule: `approve --all` exists at a
      console and gets no button (a breath that decides every waiting diff is not a decision anybody made), and
      `reverse --all` is refused by the command outright because putting every field back at once is a profile
      reset. The *reverse* button is rendered from `learning.applied_since`, so a superseded approval shows the
      decision that overtook it instead of a press the module would turn away.
      **These are the only studio presses identical to their console, and that was the reading rather than an
      oversight.** Every earlier page was allowed to be cheaper in one stated place — a press naming a row that
      does not exist is refused before the copy. Here the command already refuses the two cheap things (a
      machine's actor name, an id the ledger has never seen) before it copies, so the page does the same, and
      everything past them runs in the command's order: ledger read, verified copy, `decide_many`, audit line.
      The consequence is measured: a press the module refuses — answering a reversed diff, reversing a superseded
      one — spends a copy and writes nothing, which is what `scripts\analytics.cmd` does with the same two rows.
      Measured on a copy of the live database (`.scratch\verify_studio_analytics_presses.py` →
      `.scratch\analytics-presses-128-verify.txt`, `RESULT: 0 failure(s)`). The live ledger is genuinely empty, so
      the evidence was made the way the review queue makes it — owner versions written on the *copy* with the
      panel's own `ContentStore.add_version(author="owner")`, reusing each piece's stored words — and the gate was
      shown from both sides: `propose` at `minimum_n=5` filed **0 diff(s) and held 9** with the module's own
      thin-sample sentence, `--minimum-n 1 --apply` filed **8 in `bat_live`**, a second batch filed **7 in
      `bat_second`**. `approve` moved exactly one field of the live voice (`headline_words [4, 16] → [6, 9]`,
      every other field checked unchanged) and made the copy's first `editorial_profiles` row; `reject` left the
      voice identical and wrote the status only; `reverse` restored the row's own `from_value` rather than
      recomputing from today's defaults. Whole run: `{'content_versions': 4, 'content_states': 4,
      'editorial_feedback': 4, 'editorial_profiles': 1, 'profile_proposals': 15}` and no other table, 9 refused
      requests spending nothing, `check_contract()` still `[]`, `urlopen` never called, **7 distinct verified
      backups**, live `8bd4e76ea51a4977…` unchanged with its WAL measured before and after at 296,672 B.
      Tests: `tests\test_admin_studio.py` **76 passing** (was 65 at #127's close — 11 new, from
      `test_the_diffs_card_prints_the_queue_the_command_reads` through `test_an_empty_ledger_says_what_would_fill_it`),
      and **216 passed in 189.04 s** with `test_analytics_cli.py` and `test_content_feedback.py`, the two suites
      whose module these presses call. The engine needed no edit, and neither did the panel: what the presses
      corrected were four assumptions in the *checking* — a `_diff_cell` that sliced the text after its anchor and
      so read the next row, `profiles.voice()` legitimately carrying the derived `acceptable_words` so equality
      with `FIELDS` is false by design, `auth.create_admin` holding one credential file (signing in as
      `learning-agent` removed `editor`, so that refusal moved to the end of the run), and the live WAL being
      296,672 bytes between passes rather than the 0 the earlier scripts assumed. The tree now collects **2824**
      against **2813** at #127's close; the run figure stays **2743** until #69g. The command-hint guard reports 0
      failures over **415** commands (408 before this task's prose). Documentation is RUNBOOK §5.2.1 (page row,
      three press rows, the parity paragraph, the measured block) and §5.15 (the *only a person decides a diff*
      rule now naming its panel half, the re-measured live numbers, and the sentence about which verbs remain
      commands). What remains of #69 is #130 (the idle-box suite re-run and the closing docs pass); #129 landed the
      day after as #69f, above.
- [x] **The recovery card pointed at two commands and had no buttons (#69f, closed as #129).** Landed
      2026-12-13. `POST /restore/drill` and `POST /restore/ensure` on the `Can this be restored?` card of both the
      morning screen and `/studio`'s `Backups` card — the same reader twice — so the check that takes four seconds at
      a console is available on the day it is needed. **Neither press takes a verified backup**, which inverts #69e's
      parity rule rather than breaking it: a drill writes exactly one file (`data\backups\last_drill.txt`, the record
      the card reads back), so a copy before it protects nothing, and an `ensure --apply` *is* the copy, so a copy
      before it spends two of fourteen slots to make one file. Both are the module calls at the verbs' own defaults —
      no `--from`, no `--max-age-hours`, no path from a request — and **neither is queued**, which is what the task
      said until it was measured: 0.87 s for a drill on this install's real 35 MB copy (1.16 s with a 296,672-byte
      `-wal` beside the live file), 0.38 s for an `ensure` with a copy due, 0.00 s with none due, so both answer with
      a flash and a redirect chosen from `RESTORE_PAGES = {dashboard, studio}` rather than from the posted `page`.
      `restore --from <copy> --apply` and `snapshot --to <folder> --apply` stay typed. The card gained a third
      reading — `backup_if_stale` as a dry run, the identical call the press makes with `apply` off — so `a copy is
      due` is the module's verdict and not the panel deciding what `STALE_AFTER_HOURS = 20` means, plus the record's
      own `it read` / `copy vs live` / `it refused` lines. **That is where the defect was**: `_drill_lines` writes
      the literal `none` for `missing_tables` and `refusals`, both templates guarded on truthiness, so every *healthy*
      drill had printed "The drill's own copy was missing tables this build later added: none" on both screens since
      #120 shipped the card; `_drill_field` now folds the word back into nothing. Two more guards of the same class
      went in the same pass — the closing "both buttons are these commands" paragraph printed above a card that
      could not read its folder and therefore had no buttons, on both screens. The hub now links `/providers` and
      `/policy`, and `STUDIO_PAGES` grew from six to eight, so the session, empty-render, read-only, inline-style and
      command-hint sweeps cover them too — all five unchanged, which is the claim. Verified on a **copy** of the live
      database (`.scratch\verify_studio_restore_presses.py` → `.scratch\verify_studio_restore_presses.txt`,
      `ALL CHECKS PASSED`): 2,589 events / 35 briefs / 145 runs / 496 claims in, `tables: 31`, `quick_check: ok`,
      `app_reads: pending events=2553, pending publications=29` out and printed on both cards, `jobs` flat at the 40
      rows the copy arrived with, one copy in the folder after four drills and two ensures, all four audit statuses
      (`drill`, `drill-refused`, `ensure`, `ensure-none-due`), live `8bd4e76ea51a4977…` byte-identical with its WAL
      hash unchanged. Tests: `tests\test_admin_studio.py` **82 passing** (was 76), and **142 passed in 225.91 s**
      with `test_admin_providers.py` and `test_restore.py` — run idle (3,749 MB free, no `llama-server`) and finished
      01:40:18Z, clear of the 01:52:52Z pass. The tree collects **2830** against **2824** at #128's close; the run
      figure stays **2743** until #69g. The command-hint guard reports **0 failures over 420 commands** (415 before
      this task's prose). One verification-script lesson worth keeping: `create_app` opens a **long-lived job
      connection** (`panel.py:151`, `connect(..., shared=True)`, closed only by an `atexit` hook) and every
      submitted job runs on its own daemon thread with its own connection, so a `rmtree` at exit left a whole
      copy of the live database in `.scratch` — the script now closes every reachable connection before deleting
      and reports `RESIDUE` rather than staying silent. Documentation is RUNBOOK §1.1 (three quick-reference rows), §5.2.1 (two
      press rows, the #69f paragraph, the rewritten restore-card paragraph, the measured block, the hub links) and
      §5.16 (which verbs are presses, and which two stay typed). What remains of #69 is #130 (the idle-box
      full-suite re-run that replaces **2743**, and the closing docs pass) — landed the same day, below.
- [x] **The panel was read as a route table, pressed as one surface, and the suite re-measured (#69g, closed as
      #130).** Landed 2026-12-13. Six of #69's sub-tasks built controls; this is the seventh, the one that
      decides whether the other six are claims or measurements. Three things: every registration in
      `lexbrief\admin\panel.py` asked whether it is tested, every screen rendered and every POST route pressed
      once against a **copy** of the live database, and the whole suite re-run on a certified-idle box so the
      authoritative figure stops being four tasks old.
      **The reading found nine routes no test ever reached and six verbs that logged nobody.**
      `.scratch\audit_panel_routes.py` (transcript `.scratch\panel-routes-130.txt`, re-run after the docs prose
      below) parses the decorators — **66** registrations (43 `@app.post`, 21 `@app.get`,
      2 `@app.route`), 66 distinct paths, **68** (method, path) rules, because `/login` and `/healthz` each answer
      both verbs — and asks three questions per registration: is the path a *string literal* in `tests\` (read
      with `ast`, so a route mentioned in a comment is not coverage), does the view body itself name an actor,
      is its last path segment printed in the RUNBOOK. The nine unlit paths are the dashboard's backup button,
      four Instagram pack controls, both generate buttons, YouTube's download and YouTube's delete; six of the
      nine write a file, a folder or a `jobs` row, and each was older than #69's sixteen presses — a module test
      had covered the function while the route stayed unpressed. All nine are pressed by name now, and the
      script now proves it can say *no*: 3 deliberately ghost routes match 0 literals, and the second self-test
      reads 4,221 chars of a delegating view to find its audit call, after `block_at()` was caught measuring
      indentation from the line after `def` and truncating multi-line signatures into empty bodies — four false
      **NO ACTOR** verdicts, which is what an extractor that reads nothing accuses. Current verdict:
      `registrations read from panel.py : 66   not exercised in tests/ : 0` and
      `POST view bodies read : 44   POST views naming no actor : 0`, `RESULT: 0 failure(s)`.
      **Four routes reach Explorer and three of them logged nothing at all.** `open_folder()` behind
      `instagram_open`, `youtube_open`, `studio_media_open` and `distribute`'s folder button: the record moved
      into the helper, where the truth is (`opened` / `open-refused` / `open-failed`, `detail=str(resolved_path)`),
      because the studio caller had been writing it *before looking*. Writing its test surfaced the real prize —
      `distribute.packages.contents()` answers an empty folder string for a brief that never had a pack, and
      `Path("").resolve()` is `C:\LexBrief`, so that press opened the **source tree** in Explorer and logged it
      as a package folder. The route now refuses before the helper sees the value, quoting the module's own
      sentence. Tests: `tests\test_admin_panel.py` **42**, `tests\test_admin_distribute.py` **27** (26 → 27),
      `tests\test_admin_studio.py` **82** unchanged in count with two new branches in the media-folder case —
      plus `test_restore.py` 42 and `test_admin_providers.py` 18, **211 result characters over those five files,
      0 `F`, 0 `E`, 0 `s`**, 03:17:35Z → 03:23:52Z on a box idle at 3,749 MB. Two assertions failed on first
      execution and both were the *test's* error, corrected by reading the template rather than relaxing the
      claim: `job.html` names a job by its title and never prints `job.id` (the id lives in the URL), and the
      website channel has no builder (`BUILDERS = ("linkedin", "instagram")`), so a `ok` package job leaves no
      tree behind — the case now asserts `folder.is_dir() is False` and creates the export tree by hand to reach
      the `opened` branch.
      **The consolidated live sweep: `.scratch\verify_panel_69g.py` → `RESULT: 0 failure(s)` over 17 checks,
      elapsed 4.6 s.** It copies the real `data\lexbrief.db` (37,519,360 bytes, `00e389c4f887e3c1…`) with its
      media and packs into `panel-69g-verify` and points every `LEXBRIEF_*` variable at it. **19 of 19 screens
      rendered 200**, slowest `/distribute` at 0.13 s, with 31 tables read before and after and no row changed
      and no backup copy appearing; **44 POST routes outside the login form** answered 302 to a sessionless
      client and 400 to a tokenless one, identically each time, and none of the 88 presses wrote a row. Two of
      its checks failed first and both were the script's own errors, so they were rewritten rather than deleted:
      it compared every `<form>` per page against every `name="csrf"` per page — blaming `/distribute`'s two
      **GET** filter boxes, which need no token because `guard()` only refuses POSTs — and it demanded that a
      refused press leave *no* audit line, which is impossible since signing in is itself audited (the 164 bytes
      it found were one `login` record). Forms are now read one block at a time: **208 forms across 19 screens,
      2 GET boxes that need no token, 206 POST forms carrying 206 token fields**; the log claim is the narrower
      true one, **164 → 164 bytes over 44 presses**. Afterwards: live database and WAL byte-identical to the
      readings taken before the run, 4 media files and 10 pack files re-hashed unchanged, live
      `data\logs\actions.jsonl` 2,070 → 2,070 bytes, no scheduler pass open at either end (newest row
      `20261213T015253298934Z`, `partial`, so the unchanged hash is this run's own claim), sandbox deleted with
      no residue. Two deliberate limits, stated: Explorer is pressed at *guard* level only (a sandbox cannot
      open a window on the owner's desktop), and nothing reaches the gateway because the copy arrived carrying 40
      `deferred` job rows, so no press had work to hand over.
      **The suite: 2743 → 2841 (+98).** Box certified idle at 03:08:10Z (4,326 MB free, no `llama-server`, no
      `running` `runs` row) by `.scratch\wait_for_idle_window.py` (`.scratch\idle-130.log`); run 03:26:30Z →
      03:40:24Z, ~835 s, exit 0, `.scratch\suite-130.txt`. Three readings agree: 2,841 result characters with
      0 `F`, 0 `E`, 0 `s` in that file, and `python -m pytest --collect-only -q` summing **2,841 across 89
      files** (`.scratch\collect-130.txt`). The +98 decomposes against the tasks that landed since 2743: #124 18,
      #125 18, #126 23, #127 11, #128 11, #129 6 → 2,830, plus #69g's 11. What the file does *not* hold is
      pytest's own `N passed in Xs` line, and the reason is a documentation bug worth keeping: `pytest.ini` sets
      `addopts = -q`, so the `-q` the RUNBOOK told readers to type makes `-qq`, which prints the dots and swallows
      the summary. RUNBOOK §1.1's row and §5.6 now say *type no* `-q`; that is why this run's elapsed figure is
      the shell's clock rather than the framework's.
      **Documentation:** RUNBOOK §1.1 (the corrected suite command), §5.2 (route coverage and the four Explorer
      routes, plus the #69g measured block), §5.7 (the social audit verbs), §5.6 (the authoritative run figure),
      §6 (the production release lines); `docs\IMPLEMENTATION_PLAN.md` Phase 8 status; the CHANGELOG entry for
      2026-12-13. It also closed #123's long-owed production observation: `data\logs\ai.log` carries two
      `model released for RAM` lines from the 01:52:53Z pass — `202.0 -> 5296.0 MB free` at 02:32:12Z and
      `217.2 -> 5163.3 MB free` at 02:55:02Z, `load floor 1500 MB, waited 0.0 s` both times — each followed by
      the `brief ok` line for the event it unblocked. The command-hint guard reports **0 failures over 425
      commands** (420 before this task's prose). **That closes #69.** What remains of Phase 8 is #105, then #70;
      still owed and unchanged by this task are the owner's `w32time` step, the open ACL on `C:\LexBrief\data`,
      2,382 of 2,417 events never briefed, and the live Instagram pack
      `brf_2d98b705f17c / 20261108T125616Z` still `image_failed` pending an explicit **Regenerate images** press.
- [x] **The harsher end-to-end smoke test (#105).** `scripts\smoke_test.py` now runs two passes and prints
      one verdict line per check across both: **114/114, exit code 0, 47 s** (10:49:10 → 10:49:58 local),
      73 checks on an install built from nothing and **41 on a copy of this one**. The copy is taken with
      sqlite's backup API against a read-only connection (37,765,120 bytes, `quick_check=ok`) and carries the
      shapes a fixture cannot invent — 2,889 articles, 39 briefs, 2,607 events, 496 evidence claims, 5 media
      assets, 147 run rows — with every `media_assets.path` re-rooted (5 of 5, none left behind) and every
      `LEXBRIEF_*` root redirected under `LEXBRIEF_DEPLOY_MODE=none`. Two rules are checked rather than
      asserted: the live tree comes out byte-identical (`changed=none removed=none` across 330 measured files,
      database md5 equal, with `lexbrief.db-shm` the one named exception because a read-only open rewrites
      sqlite's WAL index and a `-wal` difference still fails the run), and nothing leaves the machine
      (`tripwire calls=none`, with `whoami` and `icacls` the only commands allowed and each of their path
      arguments proven to sit inside the sandbox). The harshening paid for itself three times. Pass 1's post-reject
      sweep — every file under `exports` and `social` named for the rejected brief, then every
      `.md`/`.xml`/`.json`/`.txt` read for the same id — failed on its second run over one file,
      `linkedin\brf_d999c5aa0487\slides.json`: approve's ship hook builds `social\linkedin\<brief>\deck`
      and `_remove_social_files` only knew the flat post files. Nothing live was orphaned by the gap (no stored
      brief is `rejected`; `data\social` holds only `instagram` and `youtube`) — reachable, not reached.
      Fixed in `lexbrief\publishing.py`, covered
      by `tests\test_publishing.py::test_reject_removes_the_linkedin_deck_the_phase_six_builder_wrote`, and
      it corrected that file's CLI case from `1 file(s) removed` to `2`; closing every connection also closes
      `create_app`'s job connection, so the post-restore check boots a *fresh* app over the restored file
      (200 on `/studio/seo`), which is the stronger claim; and Windows holds an **empty** directory on a
      handle this process does not own, so cleanup asserts the provable thing — no file of the copy survives —
      and the next pass 2 sweeps the skeleton (this run: 0 predecessor files, 1 skeleton still held, 24 empty
      dirs, 0 files). The restore round-trip ran on live shapes: `seo_records` 36 on the copy → 39 after the
      sandbox's own sweep → 36 by deliberate damage → 39 by restore. Then the suite, which is the run #130
      owed a summary line from: `2838 passed, 4 skipped in 923.03s (0:15:23)`, exit code 0, 10:57:24 →
      11:12:49 local, 10 minutes clear of the 11:22:49 pass — **2,842** on the tree, the 4 skips being
      `test_distribute_carousel.py`'s independent-reader cross-checks on a detached PATH with no
      `pdftotext.exe` (93 passed where it resolves). Documentation refreshed on measured figures only:
      RUNBOOK §1 (the suite command that keeps its own line), §5.6 (the authoritative run, and why an early
      rate read off the `test_admin_*` files predicts nothing), §5.8 and §5.11, `docs\smoke-test-output.txt`
      (the 114-check verbatim transcript), `docs\smoke-test-report.txt`, README, `IMPLEMENTATION_PLAN.md` and
      the CHANGELOG. **That closes #105, and Phase 8 with it**; what remains is #70, and the still-open items
      above are unchanged by this task.

## Admin access — the login diagnosis and what it fixed (task #48)


- [x] **The lockout stopped trusting its own clock.** `lock_status()` honours a wait up to
      `LOCK_SECONDS` and dismisses anything past `LOCK_CEILING_SECONDS` as a clock artefact instead of
      enforcing a 43,200-minute lock that five failures could not have produced; `lock_remaining()`
      caps what the panel, the CLI and `LockedOut` may quote; `register_failure()` no longer lets an
      impossible lock swallow the failure that arrives underneath it. The impossible record is left on
      disk on purpose, so the page can keep naming the moved clock.
- [x] **A broken lockout file cannot take the panel down.** `_load_state()` used to raise
      `ValueError` from the read path on `GET /login` for a truncated file, a JSON list or
      `"locked_until": "NaN"` — the same class of failure as the ceiling bug. Unparseable, non-finite
      and negative values are now a clean slate.
- [x] **The login page, and `admin status`, print the UTC time the machine believes**, because TOTP is
      clock-derived: a refused code is now diagnosable from the page instead of guessed at. Verified
      live — the page and `scripts\admin.cmd status` agreed to the second on the real install.
- [x] **A damaged `admin.json` is no longer mistaken for a missing admin, and `setup` no longer
      paves over it.** New `credential_problem()` names the damage without quoting the file; the login
      page, `serve`, `status` and `reset-password` distinguish *exists but* from *not configured*; and
      `setup` refuses to replace a credential file it cannot read unless `--force` is typed. This was
      the destructive one: the old advice (`run setup`) writes a new admin id and a new authenticator
      secret, and the old secret is printed once, ever. `load_credentials()` also stopped accepting an
      `admin_id` of spaces, which the new distinction exposed as unusable-by-definition.
- [x] **`lexbrief-admin` has a test file of its own** — `tests/test_admin_cli.py`, 8 cases, none of
      which existed before; plus 10 new auth cases and 3 new panel cases.
- [ ] **`data\admin` is owner-only; the folder above it is not, by your decision.** `C:\LexBrief\data`
      carries `NT AUTHORITY\Authenticated Users:(I)(M)`, and `(M)` includes delete-child, so a second
      local account or a service running as one can still remove the credential folder whole — the
      access list *inside* it cannot prevent that. `scripts\admin.cmd status` prints this as its
      `parent` line and `scripts\admin.cmd protect --parent` closes it; the flag is opt-in because the
      same folder holds the database and all 14 backups, and one level further up `C:\LexBrief` grants
      the same `(I)(M)`, so no single command finishes the job. Checked first if you do run it: the
      scheduled task runs as `mohit` (`Run As User:` from `schtasks /query /tn "LexBrief Journalist"
      /fo list /v`), as does this shell, so nothing legitimate on the machine needs the access removed.
- [x] **`data\admin\admin.json` now has a route to a second copy.** Closed 2026-12-12 (#101). It used to be the
      one file with no second copy anywhere: `lexbrief/backup.py` snapshots a database, not a folder, and losing
      this file meant re-enrolling the authenticator app, because the TOTP secret is printed exactly once.
      `scripts\restore.cmd snapshot --to <folder> --apply` copies `data\admin\*.json` with a SHA256 manifest and
      owner-only access on every file written, `verify --to <folder>` reads the bundle back and names any file
      that changed, went missing or stopped being owner-only, and a target that looks synced (OneDrive, Dropbox,
      Google Drive, iCloud) is refused until `--cloud-acknowledged` is in the command — an off-disk copy of a
      secret is an off-machine copy of a secret, and that is the owner's call. Still the owner's step: actually
      running it to a folder that is not on C:. See [RUNBOOK §5.16](docs/RUNBOOK.md).
- [ ] **The owner's half is still the clock.** `w32time` is stopped and the panel is only as correct as
      the machine it runs on. `net start w32time` + `w32tm /resync /force` from an elevated prompt,
      then sign in and compare the code against the clock the page now names.

## Backlog / known limits

- [ ] 2,382 of 2,417 events have never been briefed; 116 multi-article events have no `ok`
      brief. (Counted on the live database 2026-12-12.)
- [ ] Live Instagram pack `brf_2d98b705f17c / 20261108T125616Z` is still `image_failed`, from the
      blocked Perchance attempts of 2026-11-08. The driver is gone, and its piece now has four locally
      drawn cards in the media library, so one **Regenerate images** press copies them into the pack;
      not taken, because social generation is an explicit owner action.
- [ ] Backups live on the same disk as the database. `data\backups` holds 14 rotating copies at
      ~35 MB each (566,759,424 bytes on this install, `KEEP = 14` in `lexbrief/backup.py`) plus a hand-named
      copy or two; 163 GB is free on C:, so this is a location problem, not a space problem. #101 gave the
      *credential* file an off-disk route (`snapshot`) and the copies a proven way back (`drill`, `restore`);
      it did not move the copies themselves, because choosing a second volume is an owner decision. The gap
      this used to imply — no copy younger than 20 hours — is now closed by age instead of by event:
      `scripts\run_journalist.py` calls `backup_if_stale` before each pass.
- [ ] `C:\LexBrief` is not a git repository — no history, no rollback safety net.
