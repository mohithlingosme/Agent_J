# Implementation plan — Mohith's Brief on top of LexBrief

Phase 0 (this audit) is complete. This plan sequences §25 of the platform brief against
what the [hardware audit](HARDWARE_AUDIT.md),
[architecture audit](ARCHITECTURE_AUDIT.md),
[provider plan](ZERO_COST_PROVIDER_PLAN.md),
[migration plan](DATABASE_MIGRATION_PLAN.md) and
[benchmark plan](MODEL_BENCHMARK_PLAN.md) actually allow on a 2-core, 8 GB, GPU-less
laptop with a ₹0 budget.

The governing idea: **LexBrief's spine — discover, cluster, ground, approve, export,
deploy, log — is already the hardest part and it works. Everything else is added
around it, in order of dependency and certainty.** Phases are ordered so that the parts
which depend on things outside our control (HF quotas, FFmpeg, platform app review) come
after the parts that depend only on this machine.

## Sequencing at a glance

| Phase | Name | Blocked on | Deliverable that works at the end |
| --- | --- | --- | --- |
| 0 | Audit | — | **done** — five documents, real numbers |
| 0.5 | Stabilise (recommended insert) | owner approval for 2 system changes | truthful schedule, reliable login |
| 1 | Local AI infrastructure | owner model downloads | policy-enforced gateway, registry, persistent queue |
| 2 | Research and evidence | Phase 1 | dossiers, claim ledger, editorial memory, article types |
| 3 | SEO | Phase 2 | deterministic on-page SEO, sitemap, schema; real data later |
| 4 | Creative studio | HF account | programmatic graphics engine + FLUX adapter + media library |
| 5 | Video production | FFmpeg approval, for the encode only | **done except the MP4** — storyboard, drawn frames, watchable preview, cue file, all at ₹0 |
| 6 | Publishing | app review / accounts | **done except the sends** — five channels with a ledger row each, measured packages, and a master pause nothing walks past |
| 7 | Analytics and learning | Phase 6 connections | **done except the connected numbers** — provenance in a CHECK, §19 as a threshold in the code, diffs only a named person can make live, and a learner that files nothing here because no brief has been edited |
| 8 | Hardening | all above | backup/restore, security pass, end-to-end proof |

## Phase 0.5 — stabilise what already runs

The brief says "keep the application operational after each completed phase". Today it
is not fully operational, and the causes are cheap to fix. This is where I would start.

1. **Start and configure the Windows Time service.** A clock skewed by days makes TOTP
   login impossible and corrupts every timestamp. *(System service change — needs owner
   approval.)*
2. **Fix lock identity in `lexbrief/locks.py`.** A lock must be validated by PID **and**
   process start time / executable, because `journalist.lock` currently names a PID that
   belongs to an unrelated live process, which can wedge the pipeline forever.
3. **Reconcile dead run rows.** 78 `runs` rows say `running` with no report. On the next
   start, mark rows whose lock is provably stale as `abandoned`, and write the report
   file at start so a killed run is still visible.
4. **Schedule the task so it survives.** `WakeToRun=False` plus a visible `cmd.exe`
   console, and `LastTaskResult = 0xC000013A` on the last run, means runs die on
   sleep/logoff. Options: detached launch, `WakeToRun=True`, or accept and record
   `abandoned` honestly. *(Task Scheduler change — needs owner approval.)*
5. **Persist the job queue.** `JobManager` keeps jobs in a plain dict (`admin/jobs.py:51`)
   pruned at 30 entries. Move it to the `jobs` table from Phase 1's schema so a panel
   restart no longer loses queued work — this is a prerequisite for everything in
   Phases 4 and 5, which are long-running and quota-limited.
6. **Decide the Perchance question.** `social/images.py` automates a site whose terms
   reportedly prohibit it (unverifiable from this machine — the terms page returns 403)
   and whose Turnstile challenge already blocks the automation in practice. Remove the
   driver, or gate it to an explicitly manual mode, and plan the FLUX replacement in
   Phase 4. *(Resolved in Phase 4, #65: removed, not gated — and the local graphics
   engine, not FLUX, is what packs draw from.)*
7. **Trim `data/raw_backups` (312 MB vs a 30 MB database) and add a `restore` command.**

Acceptance: the full 268-test suite green plus new tests for lock identity, abandoned
rows, and queue persistence; a scheduled run that finishes or is honestly recorded.

## Phase 1 — local AI infrastructure

Build on `ai/client.py`, `bench.py`, `config.py`, `locks.py`.

- `policy.py` — the eight ₹0 flags and the host allow-list, imported by every adapter.
  **Done** (`lexbrief/policy.py`, #59).
- `ai/registry.py` — models, licences, resident size, measured tok/s, per-suite role.
  **Not done** — superseded in part by `providers/`, which records capability routes
  rather than model roles; the per-suite model matrix is still unrun.
- `ai/gateway.py` — the single entry point: queue → lock → RAM gate → call → schema
  validation → repair (counted) → `agent_runs` row. Every existing call site migrates to
  it; nothing bypasses it. **Done** (#61) — provider gate → one-call gate → RAM gate →
  transport → validation → counted repair → `agent_runs` + `provider_calls`. Deferrals
  park a `jobs` row instead of dropping the prompt. Two source-scanning tests fail if a
  pipeline module builds a transport again.
- Hardware detection command (`scripts\audit.cmd`) that regenerates
  `docs/HARDWARE_AUDIT.md` facts as JSON, and a `providers`/`jobs` schema migration
  (v5, additive, per the migration plan). **Half done**: the migration landed with #60 and #61
  (`providers`, `provider_calls`, `jobs`), but no `audit.cmd` was ever written and none is
  planned — the audit's numbers are refreshed by reading them off `scripts\startup.cmd check`,
  which asks the live machine through `GlobalMemoryStatusEx` (RUNBOOK §6.1), and
  `scripts\providers.cmd --dry-run --no-check`, which prints the states the registry last
  recorded without probing, syncing or writing (`--provider ollama` limits it to one row).
- Run the model matrix overnight with the existing harness extended by `--model` and
  `--task-suite`; publish `docs/MODEL_MATRIX.md` and switch to the routed models.

Acceptance: acceptance test 1 in the brief (Ollama detected, model answers via
localhost, lock enforced, limits respected) **plus** a demonstration that a second
gateway caller queues rather than running concurrently, and that a paid-shaped host
raises before any network call.

Met for the gateway part, on 2026-12-12: Ollama detected and answering on loopback, one
real call through `model_client()` recorded an `agent_runs` + `provider_calls` pair at
₹0; three concurrent gateway callers were proven to run one after the other and never
together (`max_active == 1`); a paid-shaped host raises before any socket opens. Phase 1
as a whole stays open on the audit command and the model matrix.

## Phase 2 — editorial and research infrastructure

- `content_items` lifecycle + per-platform states (§23), backfilled from the 29
  successful briefs. **Done for the editorial half** (#62): `lexbrief/content/` is four
  modules — a pure 17-state `lifecycle.py`, an insert-only `items.py` store with a lock and
  a committed-content guard, `backfill.py` which derives each item's state from the brief
  columns that record a decision, and `sync.py`, the mirror that keeps `Repository` brief
  writes and content items in step. All 34 briefs then existing were backfilled, and the
  one written afterwards was picked up by `content.py sync` — 35 briefs, 35 items, 35
  versions on the live install. `migrations.backfill_items()` is now a shim over
  `backfill_from_briefs` rather than a second implementation that hardcoded `approval`.
  The platform-specific publishing states are not modelled yet; they arrive with Phase 6.
  One production bug came out of probing the wiring rather than the tests: approving a brief
  left its item in `drafting`, because `drafting → published` is not an edge (#71). Fixed by
  `lifecycle.route()` — the shortest strictly-forward mainline path, capped at one
  intermediate state, so an outcome records the gate it implies (`published` proves the owner
  said yes) and cannot invent editorial history beyond that.
- Research dossiers, `citations`, `evidence_claims`, `evidence_links` — the ledger the
  brief's §11 describes, with the six verification statuses. **Done except dossiers** (#63):
  `lexbrief/evidence/` is `text.py` (quote/identifier folding), `identifiers.py` (seven kinds
  extracted from prose, each grounded against the stored corpus as `grounded` / `weak` /
  `unmatched` / `unchecked`), `ledger.py` (`derive_status` pure, worst evidence wins, `owner:`
  rationales final) and `report.py` (the verdict an approval has to answer to), driven by
  `scripts\evidence.cmd`. The tables arrived with schema v5 and are now written; the claims that
  schema seeded as `partially_verified` are gone — `migrations.backfill_claims()` is a shim over
  `evidence.ledger.backfill_claims_from_briefs`, and a claim gets whatever status the stored text
  supports. Live install: 496 claims, 91 citations, 546 links over 30 items, ₹0.
  **Dossiers are the gap**: `dossiers` and `evidence_claims.dossier_id` exist and the ledger will
  store the link, but nothing creates a dossier row, so claims group by content item rather than by
  story. That arrives with the research loop, not as a table populated for its own sake.
- Verification report generated **before** approval is possible; approval on an
  unverified material claim requires an explicit override that is logged. **Done** (#63):
  `approve_brief` builds and stores the report before the brief changes state, refuses on
  `fabrication_risk` or `unverified_claims` without `--override-reason`, and logs the owner's
  sentence against the `report_id`. Each pending card in the panel has **Run verification** and a plain-text
  **full report**; an empty ledger, a `partially_verified` claim and an unbuildable report are the
  three things that deliberately do *not* block, each with a test saying why.
- Editorial memory: `editorial_feedback` capture from your edits and verdicts, and
  `editorial_profiles` where automation may only write `proposed`, never `approved`.
- New content types (long-form, explainers, opinion, investigative) as additional prompt
  versions with their own schema and budgets — versioned alongside `extract-v3` /
  `brief-v3`, and the golden set extended rather than replaced.
- Never invent a judgment, section, citation, URL or quote: a hard validator on legal
  identifiers, comparing them against the citation list, rejecting the draft if a
  citation is not present in the source material. **Done** (#63) as the `unmatched` state in
  `identifiers.ground()` plus the `fabrication_risk` category in the approval gate. The gate
  refuses an approval rather than rejecting a generation: by the time a piece is approvable the
  model call is spent, and §18's rule is that the owner decides with the evidence in front of them.

Acceptance: acceptance tests 2 and 3 on a real story, with the dossier, ledger and
verification report visible in the panel. **Partly met** — the verification report is visible and
load-bearing in the panel (verdict on the card, **Run verification**, plain-text **full report**), the
claim-level ledger is readable through `scripts\evidence.cmd claims / show` and the evidence
suites, and the dossier view waits for both the dossier model (#63's remaining line) and the
Phase 8 dashboard, which is where per-module views belong.

## Phase 3 — SEO studio, deterministic first

Everything computable offline ships here: slugs, meta titles/descriptions within byte
budgets, heading structure checks, image alt text presence, canonical URLs, sitemap
generation, internal-link suggestions from the existing event graph, cannibalisation
detection by headline/keyword overlap, and a JSON-LD `NewsArticle`/`Article` block in the
export. Technical checks run against the exported files. **Done** (#64): `lexbrief/seo/` is
`onpage.py` (the record), `structured.py` (the block, the sitemap, the export seam),
`audit.py` (the file-level technical pass, six blocking codes) and `studio.py` (the store,
the overlap and link views, `summary()`), driven by `scripts\seo.cmd` — ten commands, three
write paths each behind a verified backup, exit codes `0` done / `1` ran and the answer was no /
`2` could not be carried out as typed. The bundle ships through `approve` and `export-briefs`
themselves, and `sitemap.xml` is rendered from the same list `feed.xml` is built from, so the two
can never disagree about which pages exist. Budgets are characters, as a proxy for a pixel
measurement this machine cannot take, and truncation is reported rather than hidden.

Search Console — impressions, clicks, CTR, queries — arrives only when the owner connects
it; until then those panels say "not connected" and **no volume or rank number is
displayed anywhere**, which is what §14's "never fabricate" demands. **Held in code, not in
intent** (#64): `seo_records.keyword_data` / `ranking_data` are `not_connected` by column default,
`measured_with` is `local-deterministic`, `seo demand` exists only to state it, and a test asserts
the exact set of `seo_*` keys a shipped page may carry — so a later field cannot arrive quietly
holding an invented number. The measured numbers go into `analytics_snapshots` in Phase 7, when
there is a real source for them.

Acceptance: every published export validates against the SEO checks; a seeded broken link
and a duplicate slug are both detected. **Met** — on the live install `seo audit` reports 0
blockers / 0 warnings over both exported pages (and reported 7 blockers with remediation lines
before the re-export that shipped the bundle), `seo summary` finds the duplicate-slug group among
36 stored records, and the audit/CLI suites seed a broken link, a sitemap that lists nothing, a
sitemap that was never written and a duplicate slug, asserting each is caught. Proven again
end-to-end in the isolated loop: 114 smoke checks (#105's two passes: 73 over an install built from
nothing, 41 over a copy of this one) now include the approved page's front matter and
single readable `NewsArticle` at its own canonical URL, the sitemap dropping a rejected brief
without leaving an orphan finding, `seo build --write` storing a record behind a backup it names the
reason for, and `seo ready` refusing to move a published piece. The copy pass adds what a fixture
cannot supply: the sweep over the 39 records this install actually stores, `seo audit` exiting clean over
the copy while naming the one export the sitemap omits, and a deliberately damaged copy restored to its
former count with a fresh panel answering 200 over the restored file. 181 tests across six suites; suite
747 → **928**.

## Phase 4 — creative and image studio

1. **Graphics engine first** (no quota, no account, deterministic): HTML/CSS + SVG
   templates rendered by a headless browser, plus Pillow/matplotlib for charts. Covers
   featured-image layouts, YouTube thumbnails, Instagram carousels, LinkedIn documents,
   news cards, quote cards, timelines, legal and financial diagrams, comparison graphics.
   Brand identity (colours, type, ratios, templates) lives in one versioned file.
   **Done** (#65) — five templates in `lexbrief/creative/templates.py` (square, wide, story, quote,
   chart) in three palettes, with the brand wordmark, the ratios and the type ladder in that one
   file, rendered by the Chromium build already on this machine. Pillow and matplotlib were *not*
   installed: the chart is drawn as SVG from the numbers the piece states, which needs neither, so
   the plan's "plus Pillow" is recorded as superseded rather than quietly dropped.
2. **FLUX.1 Schnell adapter** via its public Space API, behind the policy module and the
   gateway queue, with the provider state machine reporting the real 5-GPU-minute daily
   allowance and 429 headers. **Done as code, unproven live** (#65) — `lexbrief/providers/flux.py`
   reads the Space's own `/gradio_api/info` instead of assuming a shape, passes every request through
   `policy.guard()`, records a spent allocation as `rate_limited`, and writes the token nowhere. It
   has produced no image on this install: `HF_TOKEN` is not set, which is an owner action, and the
   state recorded for that route says so.
3. **Media library** on `media_assets`, addressed `data/media/<item_id>/<asset_id>`, with
   sha256, licence, provider, prompt, attribution and a rights-review flag on every asset.
   **Done** (#65) — `lexbrief/creative/library.py`, with the dimensions and hash measured from the
   file rather than from the intent, `verify()` against six findings, retention that protects selected
   rows, and an `incoming/` adopt path for pictures the owner made by hand — which now runs all the way
   through: an adopted, reviewed and selected file is copied to the **front of a social pack** by
   `studio.pack_images()`, ahead of the cards the engine draws.
4. Retire or fully disable the Perchance driver here if Phase 0.5 chose to. **Done** (#65) — deleted,
   not disabled: it scripted past a human check on a site that put that check there on purpose, and it
   had never produced an image here. `social/images.py` now draws packs through the local engine.

Acceptance: acceptance test 4 — a real image generated, downloaded, stored locally,
registered with provider and prompt metadata, at ₹0 — plus a programmatic infographic
built from real numbers in a brief. **Met for the local route, and honestly not for the remote
one** (#65): four cards drawn on the live install for `itm_4b3ed9dce94d` (1080×1080, 1280×720,
1080×1920, 1080×1080), each registered with provider, template, licence and hash, `creative verify`
returning no findings, and each one looked at as an image. Nothing was downloaded, because nothing had
to be. The infographic template exists, is tested against real numbers and renders — but no stored
item carries figures yet, so the live chart card reports *"no usable numbers"* and skips rather than
inventing a series. The manual route is proven too, on a copy of the live database with the real browser:
an adopted, reviewed and selected 1200×800 photograph arrived as the pack's `01.png`, ahead of the drawn
wide, story and quote cards, at ₹0.00 — and running it is what exposed adoption minting two ids for one
file, now fixed so the plan, the row and the filename agree.

## Phase 5 — video production

Built so that the owner's FFmpeg decision gates the *encode* and nothing else: steps 1, 2 and the subtitle
half of 3 work today, and the pipeline says which step is missing rather than stopping the phase. Order
inside the phase:

1. Storyboard and scene model (`video_projects`, `video_scenes`) from an approved article.
2. Locally rendered scenes: animated text, charts, cards, diagrams, transitions — the
   majority of an explainer.
3. Narration with **Piper**, restricted to voices on its commercial-use list, and
   subtitles with **whisper.cpp `small`** (~852 MB, fits).
4. FFmpeg assembly using `h264_qsv` on the HD 620, with a low-res preview pass before the
   final render, and per-scene assets kept so one scene can be replaced without a full
   rebuild.
5. **LTX-2.3 clips as an opportunistic add-on** for 1–2 hero scenes per video, queued
   against the daily GPU allowance; if the quota is gone, the render still completes with
   a locally rendered placeholder and the job stays queued.

Measured expectation on this laptop: 5–10 min explainer = minutes of graphics rendering
plus a few minutes of QSV assembly — feasible. A cloud clip = 1 day's free GPU budget.

Acceptance: acceptance tests 5 and 6 produce a real playable MP4 locally, with narration,
subtitles, chapters, description, tags and thumbnail, all connected to the dossier.

**Met for everything this machine can do, and honestly not for the MP4** (#73–#79). Steps 1 and 2 landed
and were run against a copy of the live database: the real 588-word brief `itm_f79dfdcebf1f` cut
`explainer-90s` into 10 scenes over 67.8s across six scene kinds, each with its own frame drawn at
1280×720 by `chromium-headless` and filed as a `scene` asset, and a re-cut produced the same rows rather
than a second project. The subtitle half of step 3 landed in a different form than planned and a better one
for a machine without the tools: cues are generated from the storyboard's own timings, so 19 timed cues
ending exactly on the cut's length were written as `.srt` and `.vtt` with neither Piper nor whisper.cpp
present. Chapters and the description come from the same board; the thumbnail is a frame.

What is *not* met, and why: there is no MP4 and no narration, because FFmpeg and Piper are absent from
this machine and installing them is the owner's decision (§"Blocked on an owner decision" in `TODO.md`).
Animated transitions belong to the encode, so they are unproven here; step 5's LTX-2.3 clips were not
attempted, since that route needs the owner's `HF_TOKEN` and spends a daily free GPU allowance — the
policy forbids evading a quota, so a video completes from locally drawn frames instead. The measured
expectation above therefore stands untested: graphics rendering was timed (10 frames, ₹0.00, one browser at
a time), assembly was never run.

What the phase is judged on, and what it changed: 368 tests across the five video suites, 1447 in the
platform, and a live walk of the whole pipeline that found seven real defects and fixed them — a subset
render erasing the other scenes' frames, a preview labelling its own pictures as failures, a run reporting
"nowhere, it finished" with no film, a player clock that jumped forward while the owner read a caption, a
cue file that never said its timings were an estimate, an error type escaping its module, and a plan that
named no next step. `docs/RUNBOOK.md` §5.13 documents the 14 commands.

## Phase 6 — platform production and publishing

| Platform | What ships | Honest limit |
| --- | --- | --- |
| Website | Cloudflare Pages Direct Upload behind the existing deploy hook | free tier: 500 builds/month, 1 concurrent |
| YouTube | Data API v3 upload (~100 units of 10,000/day), thumbnail, description, chapters, tags, scheduled privacy | needs an owner-created OAuth client; unverified app can publish public/unlisted |
| Instagram | package + (later) Graph API Reels | needs a professional account, app review, **and the media already public** — so it can only run *after* the website deploy |
| LinkedIn | ready-to-post package: text, carousel PDF, alt text | automated posting is not obtainable without a registered legal entity; manual until that changes |
| RSS / newsletter | existing `feed.xml`, daily/weekly digest | beehiiv API availability on the free tier is unverified, so no code until confirmed |

Every path records `publications` rows with state, external id, URL, attempts and
verification, and every platform gets its own status. **Default stays approval-based**,
with a master pause, and automatic publishing is only ever an explicit per-platform
opt-in the owner turns on. Acceptance test 8 is satisfied for the website and for any
platform whose credentials exist; for the others the deliverable is a working package and
a documented remaining step — which the brief explicitly allows.

**Built as code, held at the credential** (#80–#91). All five channels exist as their own module with their own
`publications` row, their own state and their own next step: website pushes the owner's configured deploy and
then reads the deployed page back; youtube uploads a verified local file under the owner's own OAuth client and
reports only the quota the provider's headers gave; instagram refuses a card it cannot fetch from the public
internet — because that is the platform's rule, not ours — so it follows the website deploy instead of racing it;
linkedin ships as a real, self-parsed PDF deck plus alt text; rss is the `feed.xml` the website deploy already
uploads, recorded when the owner says they posted. The master pause lives in the database and is read by the one
function every socket passes through, so nothing — not a schedule, not a manual press, not a caller that forgot —
can step around it; unattended publishing is off until a checkbox and a written reason turn it on per channel, and
that switch does not override the catalogue's judgement that linkedin and instagram are manual routes.

What is *not* met, and why: no bytes have left this machine, because no platform credential exists on it. The live
ledger for the two published briefs reads `out 0`; `youtube-authorize` needs a browser and a Google-registered
Desktop client, the Cloudflare route needs `LEXBRIEF_DEPLOY_MODE` plus the vendor CLI, Instagram needs a
professional account and app review, and LinkedIn needs a registered legal entity. That is the plan's own honest
limit column, recorded in `TODO.md` rather than papered over with a mock send.

What the phase is judged on, and what it changed: 564 tests across twelve suites, 2011 in the platform, the
orchestrator and evaluation path untouched; a panel **Channels** page and a CLI that read the same functions, so a
press and a command cannot disagree; and a 52-check live walk of the whole thing against a copy of the real
database — checksum unchanged — that found eight real defects and fixed them: a retry crashing the ledger it was
meant to write, one attempt counted twice, the git deploy route unable to resolve its own command, a resumable
upload stopping at the first `308`, a test seam that could double-count the quota ledger, a package check blind to
a listed pack's ready folder, a PDF whose page tree would not open, and slide text printing every wrapped line on
one baseline. `docs/RUNBOOK.md` §5.14 documents the 12 verbs, the three gates, the nine states and the page.

## Phase 7 — analytics and learning

Collect only what a connected API returns, into `analytics_snapshots` tagged `api` /
`manual` / `imported`. Daily and weekly editorial reports, best topics, best formats,
underperformers, SEO refresh candidates — each with the sample size shown, and the rule
from §19 that a single post proves nothing enforced by a minimum-n threshold before any
recommendation appears. The Editorial Learning Agent proposes profile diffs; you approve
or reverse them; approved articles are never rewritten.

**Built as code, silent on this install by design** (#92–#99). The collection layer is `analytics_observations`
with provenance enforced by a `CHECK` — `api` means a platform answered, `manual` means a person typed it,
`imported` means it came from a file the owner exported, and a rollup of our own row counts is kept in
`analytics_snapshots` as `local-db` precisely so it can never be summed with a platform's number. Health is
derived from the crawl records this machine already wrote, with no socket opened at all, so a source nobody
has crawled reads `unobserved` rather than fine. Reports rank topics, formats, underperformers and refresh
candidates over count- and duration-additive metrics only — a rate is derived from summed clicks over summed
impressions and labelled derived, a position is averaged and never summed — and a section with fewer pieces
than `--minimum-n` (default 5) is withheld and named with the count it was short. The learner measures the
gap between an agent version and the owner's overwrite, proposes one profile band at a time, and can only
write `proposed`; a human name moves it, and a blank `--actor` is refused like a machine's. Approved articles
are never rewritten: no path in the phase touches an item's content, its state, the model lock or the network.

What is *not* met, and why: the plan's `analytics_snapshots` tag list grows a fourth value, `local-db`, because
the alternative was to present a database count as a platform answer. Search Console returns `not_connected`
on this machine — no credentials file, no OAuth client, so the table fills from `import` until the owner
connects it. And on the live install the reports rank on local counts alone and the learner files nothing,
because 36 content items hold 36 agent versions and **no owner rewrite**: the evidence Phase 7 learns from is
edited briefs, which is Phase 8's panel surface. `docs/RUNBOOK.md` §5.15 documents the 14 verbs and the four
gates.

What the phase is judged on, and what it changed: 350 tests across seven suites, 2367 in the platform, the
orchestrator, pipeline and evaluation path untouched; a CLI whose every write names its own verified backup,
whose read-only verbs refuse `--apply` in our words rather than argparse's, and whose exit code is a number
even when argparse itself objected; and a live walk against a copy of the real database — md5 unchanged, zero
sockets attempted, `provider_calls` and cost unmoved — that found eight real defects and fixed them: a rollup
that kept the stale provenance tag, a blank string counted as a search term, a blank `--actor` borrowing the
owner's name from the environment, a CLI that raised instead of returning, a negative threshold silently
clamped to one, two screens that reported a truncated list as the total, an import refusal that named the
wrong column, and a backup test that could not reach the branch it claimed to cover.

## Phase 8 — hardening

Security pass (localhost-only still, CSP, CSRF, no secrets in the tree, credential
storage for platform tokens), verified backup **and restore** drill off-disk, failure
injection against the queue (quota exhaustion, provider death, kill mid-render),
performance on 8 GB, Windows startup scripts, docs refresh, and a second, harsher smoke
test that runs the whole platform end to end in a sandbox.

**Landed: the security pass (#100).** It found the exposure the earlier phases had assumed away —
`data\admin\admin.json`, the only copy of the authenticator secret on this machine, carried an
access list that `BUILTIN\Users` and `NT AUTHORITY\Authenticated Users` could read, because
`os.chmod(path, 0o600)` does nothing to an NTFS DACL and three writers had treated it as the
protection. `lexbrief/privatefile.py` is now the single writer for every file that holds a secret:
explicit grant to the owner's SID, inheritance stripped, extra principals removed **by name**, the
result read back, and the previous ACL put back if any step cannot be verified — including the
directory a credential is written into, since an owner-only file in a group-writable folder is
still a file anyone in that group can delete. The pass then broke the panel it was protecting: the
first version's `/reset` emptied a `.part` file's access list, because a file created inside a
directory whose own inheritance was stripped arrives with *explicit* rather than inherited entries,
and `icacls` printing a path with nothing under it reads as "no other principal" unless empty and
unread are kept apart. Both halves are now tests — 26 in `test_privatefile.py`, two of them replayed
against real NTFS — plus `admin protect` (`--parent` for the folder above), `admin status` reporting
`access`, `directory` and `parent`, TOTP
replay refusal, pack errors answering 404/redirect instead of 500, and a brief-id guard in front of
the one `shell=True` deploy path that interpolated it. `.scratch/phase8-security/live_panel_check.py`
drives the real panel over loopback: 23 checks, all green, ending with a credential rotation inside
an already-tightened directory.

**Landed: the recovery path (#101).** Sixteen copies, 566 MB, and nothing in the platform had ever read
one back — so the security pass had just written code whose failure mode was losing `admin.json` with no
way back for it. `lexbrief/restore.py` inspects a copy (`quick_check`, its tables, its row counts, and which
later-phase tables it *predates*), rehearses a restore into a throwaway file and opens it through the app's
own `connect()` so the real migration path runs, and only then swaps — safety copy first, replaced file kept
as `lexbrief.db.before-restore-<stamp>`, `--apply` required. `lexbrief/restore_cli.py` +
`scripts\restore.cmd` put eight verbs on it (`status`, `list`, `show`, `drill`, `ensure`, `snapshot`,
`verify`, `restore`), and `snapshot`/`verify` are the second copy `admin.json` never had, with a SHA256
manifest and a refusal to write into a synced folder until `--cloud-acknowledged` says the owner means it.
Two findings changed the code rather than the docs. `file:?mode=ro` is not a read-only open on a WAL
database — it creates `-shm` and `-wal` beside the copy it inspects, so the tool meant to prove backups were
quietly adding files to the backup folder; reads now go `immutable=1` when a copy is self-contained and
through a staged temp copy when its log still holds pages. And a written-to `-wal` is a *trigger*, not a
verdict — a killed process leaves one behind with nobody holding it — so `restore` asks SQLite `BEGIN
IMMEDIATE` and refuses only on *"database is locked"*, while a dry run never probes at all. The third finding
is a number: copies sat 12–14 hours behind the live database because every backup call hangs off an action
that might destroy something and the journalist pass does none of those, so `backup_if_stale`
(`STALE_AFTER_HOURS = 20`) now runs before each scheduled pass — by age, not by event, since an unconditional
copy per run would spend the `KEEP = 14` rotation in fourteen hours. 88 tests (`test_restore.py` 42,
`test_restore_cli.py` 46); verified against a copy of this machine's own database, including the swap itself,
with the live `data\lexbrief.db` byte-identical throughout. See [RUNBOOK §5.16](RUNBOOK.md).

**Landed: failure injection (#102).** The last brief was 16 h 42 m old on a machine with 2,400 MB free and an
Ollama that answered `/api/tags`, and the provider row said why in a sentence that repeated itself five times:
*"last real attempt at …: deferred — ollama is FREE_BUT_QUEUED: last real attempt at …"*. A call the gate
refused was being recorded as a call that had been made, and the record of the refusal was the reason the next
call was refused. `GatewayResult.reached` is now the single flag that decides whether the ledger may move: a
gate block or timeout leaves one `agent_runs` row and nothing else — no `provider_calls` row, no state change,
no moved `updated_at`. `_refresh_stale_state()` re-derives a queued or unchecked `ollama` row older than
`retry_in_minutes` from one loopback probe (`allow_network=False`) per interval, so a latch closes itself;
proved live with `socket.socket.connect` wrapped — hosts touched `['127.0.0.1', '::1']` — and the row moving
from `FREE_BUT_QUEUED @ 12:42:10` to `FREE_AND_AVAILABLE @ 14:06:50`. `GatewayDeferred` left the generator's
generic branch: a deferral writes no `error` brief and changes no event status, because `pending_events` selects
`status='pending'` and a busy laptop was retiring stories it had never tried — two on this install
(`evt_d4a6609417f0`, `evt_86729b02c284`), which `maintenance` returned to `pending`, idempotently, while leaving
four real `InvalidModelOutput` failures alone; the hourly pass did it unattended at 13:52:53Z and its report
carries `checked 2, requeued 2, briefs_removed 2`. Queue rows are keyed by `(kind, item, prompt)`
(`queue_job_id`) with `jobs.create` preserving a given `run_after`, which turned **38 parked `model.*` rows
into 3 distinct requests** on this database. `runs.error` is never blank for a bad status any more — 38 such
rows existed, 22 of them `failed` — and `deferred` is a run status of its own, so a busy laptop no longer reads
as a broken generator. The renderer writes to `<name>.part` and renames only after proving a PNG of the asked
size, so a kill mid-write leaves a `0x0` scratch file that `library` skips and refuses to register;
`verify_claim`'s link-then-update split heals on the same call because links dedupe. 36 tests in
`test_failure_injection.py`, all seven promises run against a copy of this machine's own database — and one
**unmocked** brief on that copy (783.4 s, `prediction aborted, token repeat
limit reached`) to prove the other half: a model that was actually reached still retires its event and still
moves the state. The verification found two defects of its own, and both are now fixed and tested rather than
noted. The first is procedural: the working copy was made by `copy`-ing `data\lexbrief.db`, and **a file copy of
a WAL-mode database is a copy of the last checkpoint** — the 13:52:53Z pass had already applied the repair to the
live database, in `lexbrief.db-wal`, and the bare copy could not see it. Two "copies of the live database", an
hour apart, gave two internally honest answers; the backup-API copy is the one that describes today. The second
is a fifth code defect that no test could reach: driving the reopen on a copy the way a pass does — stamp
`FREE_BUT_QUEUED @ 12:42:10Z`, build the gateway, ask — probed nothing, because the row read
`updated_at = 14:32:30Z`, the minute the gateway was built, with **zero sockets opened**.
`ProviderRegistry.sync()` stamped `updated_at = now` on every existing row, and `gateway_for()` calls it on a
process's first gateway (`lexbrief/ai/gateway.py:765`) — once per pass, at its start — so every pass re-aged the
whole catalogue and read that as a fresh observation. A latch that ages 0 minutes cannot expire, so the mechanism
written to unstick it was inert in production while green in tests. (The live row's own `12:42:10Z` was honest: nothing stamped it after that. The two scheduled passes that
followed it were terminated — the 13:52:53Z one in its opening seconds, with all three stages still `pending`,
and the 14:34:56Z one after `process: ok` — so neither reached the AI stage to re-age anything.)
`sync()` now reads the row and skips the write when nothing it owns changed,
`test_sync_is_idempotent_and_keeps_observations` inverted
from asserting `updated == len(CATALOGUE)` to `updated == 0` (the old expectation was the bug written as a spec),
and a gateway built over a latched copy reopens it for real: hosts `['127.0.0.1', '::1']`,
`FREE_AND_AVAILABLE @ 14:35:08` with *"… 4071 MB free. One call at a time, ₹0."*, then a call that genuinely
reaches the model (55.2 s, `reached: True`) moves it again. Nothing outside the scheduler wrote to the live file,
whose main body stayed `2d56788e35298b48…` — with the caveat attached, because that hash is not what it was being
used to prove. See [RUNBOOK §7, *What a failure leaves behind*](RUNBOOK.md).
The one thing that block knowingly left undone — a latch the gate lifted wrote no log line, so #111 had to be
proved by reading `provider_calls` backwards — is closed by **#114**: `_refresh_stale_state()` now appends
`provider ollama <old> -> <new> (gate refresh)` to `ai.log` when and only when the state moves, outside
`_db_lock`, under `except OSError`, so a diagnostic cannot decide whether a model call goes ahead.

**Landed: a console or session event leaves clean residue and a named cause (#113), and five of the things that
describe this machine were wrong (#103).** The first scheduled pass in two days that reached the model was
killed by a `console-close` 33 minutes in, and the guard written for #113 turned it into the clearest evidence
this phase has: `journalist.lock` and `generate.lock` released, the `runs` row finished as `abandoned` with
`abandoned_by: "console-guard"`, `event: "console-close"` and `locks_released` in its `stats_json`, one line in
`journalist.log`, zero `.lock` files and no orphaned `python.exe` afterwards — against the same
`Last Result: -1073741510` that previously meant *"something may still hold the lock"*. Its boundary is on the
record too: the guard does not rewrite `data\reports\journalist\<run_id>.json`, which still reads `running`.

Measuring the machine is what found the rest, and each of the four was caught by running a documented command
and comparing it with the box:

* `providers.cmd --no-check --dry-run` printed `unchecked` for a provider the database held as
  `FREE_AND_AVAILABLE` — the one combination recommended for looking without probing was the one that lied, and
  a tool built never to overstate a state was understating one. Dry runs that probe show what they *would*
  write; dry runs that do not show what the registry holds.
* `providers.cmd --check` and `python -m lexbrief.providers status` appear in `startup.py`, RUNBOOK §6.1,
  `scripts\creative.py` and `lexbrief\providers\registry.py`. Neither exists. Worse, plain `--no-check`
  without `--dry-run` *writes* — a backup and a `sync()` — which is the cost the documented sentence hid.
* The warm-model check matched `ollama_llama_server.exe` while Ollama 0.40.18 was running a 4.9 GB
  `llama-server.exe`, so every boot report said `cold` and the RUNBOOK advised budgeting a load that had
  already been paid. Detection is one helper over `MODEL_PROCESS_NAMES` now, tested for both names.
* The guard, `bench`'s `measured_at` and `check`'s `checked_at` wrote `…Z` into columns that every other row
  fills with `+00:00`. Same instant; `Z` (0x5A) sorts after `+` (0x2B), so a string comparison reads the older
  row as the newer one. All three now reproduce `repo.utc_now()` exactly.
* §6.1 said a guarded death reports `Last Result: 130`. The one production console-close reported
  `0xC000013A` — the same code as the unguarded deaths — because the handler's `os._exit(130)` is not what the
  scheduler prints when Windows is tearing the console down. The table now says what is actually observable:
  the `console-guard` line in `journalist.log` is the signal, the exit code never was, and
  `check --only task` pairs the two (both branches in `test_startup.py`).

The fifth finding cost 1,176 s of the only model on the machine. `provider_calls` 45 (extraction, 682.87 s) and
46 (brief, 493.41 s) are both `ok`, one second apart at the boundary — the one-call rule visible in data — and
the pass then died 343 s into the brief's *length repair*, whose exception was not caught: the completed brief
was never stored, because asking once for a better-shaped version was allowed to destroy the version in hand.
The repair is now attempted inside its own guard; its outcome (`from_words`, `band`, `to_words` or
`error`/`kept_words`) travels in `raw_output.length_repair` and the pass report, and an out-of-band brief is
stored and logged rather than discarded — the same rule #110 established, applied one stage further along.

**#103 is measured now, on this box, in an idle window between two passes.** What was blocking it was a
conflation in these docs: `scripts\startup.cmd bench` times the *boot path* and writes only into
`.scratch\startup-bench`, while `docs\benchmarks\bench_<host>_<stamp>.json` is written by
`scripts\bench_deepseek.cmd`, which posts straight to `/api/generate` and unloads the model between cases. RUNBOOK
§6.1, this file and the README have been corrected. Both tools have been run here, and four reports are the
result: `boot_Latitude_20261212T170829Z_before_the_panel_fix.json`, `boot_Latitude_20261212T172001Z.json`,
`bench_Latitude_20261212T171811Z.json` and `bench_Latitude_20261212T172638Z.json`.

The second thing the exercise corrected was the machine's own identity. This file and `MODEL_BENCHMARK_PLAN.md`
have described §1's November baseline as coming from a *different* laptop — "a Latitude 5280, never reproduced
here" — because the README's target line said 5520. WMI says otherwise: `Win32_ComputerSystem.Model` is
**Latitude 5280**, `Win32_Processor` is an **i5-7300U, 2 cores / 4 threads**, `TotalPhysicalMemory` is
8,465,231,872 bytes, and `HARDWARE_AUDIT.md` §1 had already recorded exactly that on 2026-12-11 and flagged the
README as wrong. It is one laptop. Every inherited figure in this plan was measured on the machine that has to
live with it, which is why the reproduction below lands where it does.

The model benchmark — [`bench_Latitude_20261212T171811Z.json`](benchmarks/bench_Latitude_20261212T171811Z.json)
and [`bench_Latitude_20261212T172638Z.json`](benchmarks/bench_Latitude_20261212T172638Z.json), phases from
Ollama's own timing fields — says November's numbers transfer after all: load 47.471 / 42.911 / 37.544 s
(`num_ctx` 2048 / 4096 / 8192) against §1's 43.6 s, and 1.66 / 1.873 / 1.825 tok/s of generation against §1's 1.77.
So this laptop is not 40 % slower, and the ledger's 0.95–1.10 tok/s is not a slower machine either — it is the
*whole* call, load and prefill included, where §1's column is generation only. Applying this file's own measured
phases back to the three ledger rows (47 s load, prefill ~8.3 tok/s) gives 1.31, 1.46 and 1.34 tok/s of generation
for `provider_calls` 46, 45 and 47. The reconciliation is an estimate from four data points, and it is quoted as one.

Three things no one had measured: **prefill runs at a fifth of the generation rate** (365 tokens = 44 s, so a
1,111-token brief prompt is ~135 s before the first word of prose exists); **the harness's own recommendation
is `safe: false` at every context** — 0.2–0.5 MB available at 2048, 4096 and 8192 against a `min_free_ram_mb` of
1500 that is checked at call *start* and cannot see the trough; and **`num_ctx` is not the lever**, since 8192
loaded faster and generated as fast as 4096 with the same zero margin, because a 365-token prompt allocates the
cache rather than filling it. Model resident ≈ 5.64 GB on an 8.07 GB box that never rests above ~4.85 GB
free. Consequence for this plan's ceilings: **≤ 1 brief/day** stays, now on measured grounds, and every throughput
figure below is inherited and should be read as such. (#123, below, removes the *reason* the second brief died but
has not yet produced a production pass with two briefs, so it changes the ceiling's cause and not its figure.) The boot path cost 43.4 s with a null panel row and 13.8 s
after `panel_boot` was fixed to provision its own sandbox admin and keep Flask's stdout banner out of the JSON;
`-X importtime` attributes 839 ms of a 1,263 ms `path` cold start to `requests` alone. #103's last owed item is
now delivered rather than owed: the full suite ran on a machine verified idle — no `llama-server`, 4,322 MB
available — from 18:43:45Z to 18:54:42Z on 2026-12-12 and reports **2716 passed in 655.25s**, no failures and
no skips, which is the same figure `--collect-only` reads on the tree, so the count was observed and not
arithmetic. 8 new tests (2 `test_startup`, 2 `test_providers`, 1 `test_console_guard`, 3 `test_ai_generator`).
The figure measured after #130 (#69g) landed was **2841**: exit code 0 from 03:26:30Z to 03:40:24Z on
2026-12-13 (834 s) on a box certified idle at 03:08:10Z — 4,326 MB free, load 46, no `llama-server`, no `running`
`runs` row, 37 minutes clear of the 03:52:52Z pass (`.scratch/idle-130.log`, `.scratch/suite-130.txt`). The
count is read three ways because that run has no summary line: 2,841 result characters with 0 `F`, 0 `E` and 0
`s`, and `--collect-only -q` on the same tree summing **2,841 across 89 module lines**
(`.scratch/collect-130.txt`). **Why the summary line is missing is itself a finding**: `pytest.ini` sets
`addopts = -q`, so the `-q` the RUNBOOK told people to type makes `-qq`, which prints the dots and swallows the
`N passed in Xs` line. RUNBOOK §1.1 and §5.6 now say to type no `-q`, and #105's clean run kept its own line:
**`2838 passed, 4 skipped in 923.03s (0:15:23)`**, exit code 0, 10:57:24 → 11:12:49 local on a box the idle
waiter certified at 3.95 GB free — **2,842** on the tree, the +1 being #105's own deck-removal case, and the
4 skips `test_distribute_carousel.py`'s independent-reader cross-checks skipping on a detached PATH with no
`pdftotext.exe` (the same file reports 93 passed where it resolves). The +98 over 2743 decomposes against the tasks that landed since: #124 18, #125 18, #126 23, #127
11, #128 11, #129 6, and #69g's own 11.
The figure before it, measured after #123 landed, was **2743**: exit code 0 from 21:07:09Z to 21:16:46Z on the same
idle-box rule — 4,347 MB free and an empty `/api/ps` measured at 21:06:44Z, thirty-six minutes before the
21:52:52Z pass — reporting **2743 passed in 574.87 s** and collecting 2743 under `--collect-only -q`, so run and
collection agree and this one kept its summary line
(`.scratch/phase8-release-123-full-suite.txt`). Before it, the figure measured after #104 and #122 was **2736**:
exit code 0 from 20:32:07Z to 20:45:14Z on
the same idle-box rule (that pass's own summary line was lost with the shell that started it, so the count is
the 2736 result dots and the elapsed time is the output file's own timestamps), and `--collect-only -q` on the
same tree sums to 2736 across 88 module lines. The +7 is #123's cases — `--collect-only` reads
18 in `test_ai_prompts_client.py` and 41 in `test_failure_injection.py`, 59 together.

**Landed next: three things the first self-finished pass in two days exposed (#115, #116, #117).**
`20261212T175252941218Z` ran 17:52:52Z → 18:35:43Z, `partial`, `briefs=1/2`, and it is the pass that finally
stored `evt_d4a6609417f0` — so for the first time a completed brief could be read rather than predicted. Its
`provider_calls` rows and its `briefs` row disagreed with each other in three ways. A length repair had spent
**357.094 s** taking a 232-word draft to **173 words against the 280-550 band** and the store kept the shorter
one as `status: ok`, because the code only ever asked whether the repair *answered*; `generate_event_brief`
now compares both drafts with `_off_band()` and keeps the nearer one, recording `kept: repaired|original` and
writing a `brief length repair backfired …` line when it declines. `_LENGTH_INSTRUCTION` hardcoded *"between
300 and 450 words"* while the trigger that calls it reads `profiles.repair_band()`, which is derived from
`body_words` — the exact drift `lexbrief/content/profiles.py` documents as the reason the band is derived
instead of set — so the instruction now takes the live target and defaults to `VOICE_DEFAULTS`, leaving the
no-profile render byte-identical. And `created_at`/`updated_at`/`events.updated_at` carried the stamp taken at
the top of the function, **18:01:09Z against a brief `ai.log` says was finished at 18:22:47Z**: `list_briefs`
orders by that column, and `--since` falls back to it when an event has no `event_date`, so a row is now
stamped when it is written unless the caller injected a moment, which the evaluation harness and the tests
still do and still get verbatim. The same pass left a fourth finding that is *not* a code defect: event two's
extraction completed (`ok`, **774.607 s**) and its brief was then refused for free RAM, and because extraction
text is only persisted inside a finished brief, those thirteen minutes are gone and will be spent again — the
TODO item asks for a per-event extraction cache (a schema change) and for the pass to release the model between
events, which is what made the refusal necessary in the first place — #123 has since landed the narrow version of
that release, described below. Six new cases in `test_ai_generator.py`,
plus the default sentence pinned in `test_ai_prompts_client.py` — and because the suite was launched at
18:43:45Z, after all three edits, the **2716 passed** above counts them: they were not merely collected, they
ran. What the same pass measured about throughput is worth stating here explicitly, because it reads backwards
at first glance: two briefed events are ~2,600 s of calls plus the ~500 s of scraping, so they
*do* fit a two-hour interval with an hour to spare. The binding constraint is memory, not the schedule — the
model still being resident from event one is what made event two's brief unfillable.

**#123 makes that constraint survivable rather than owner-decided.** The refusal above is now a recoverable
event: when the RAM gate would fail *on the resident floor* (`RESIDENT_MIN_FREE_MB = 256`), the client asks the
model it is about to displace to leave — one `keep_alive: 0` POST under `_MODEL_CALL_LOCK` with a 10 s ceiling,
clear `_warm`, poll `/api/ps`, re-read free RAM against the real `min_free_ram_mb` of 1500 and re-decide once.
It is reachable only from `generate_json`, never from the pre-flight read in `orchestrator.py`, and never for a
model that is not resident, so the one-call rule and the "don't unload what isn't loaded" rule both hold. Live at
21:01Z on an idle box: resident reading 1,037.9 MB → released 6,167.9 MB, gate decided in 6.217 s, on top of a
41.432 s load. That is the arithmetic the plan was missing — a reload is ~40 s, a deferred brief is the event
plus the 1,538.795 s extraction that was thrown away with it. It does not make `OLLAMA_KEEP_ALIVE` between events
an owner decision any less open (the per-event extraction cache is still the other half), but a pass no longer has
to wait on that decision to keep its second brief.

**Still to do in this phase:** the finding #102's verification left behind — the journalist task is
registered `Logon Mode: Interactive only`, and four passes on 2026-12-12 ended with
`Last Result: -1073741510` (`0xC000013A`), two of them before the guard existed, so the production path still
depends on the owner's console staying intact. #113 makes that dependency *clean and named* rather than
removing it; switching the task to `Run whether user is logged on or not` is the owner's call, and changing it
during a running pass is not something this platform does.

**Landed 2026-12-12 (#104): the panel surfaces.** Six routes under `/studio` — the hub, the evidence ledger,
the SEO studio, the media library, the video engine, the analytics store — plus the restore card on the morning
screen, documented in `docs/RUNBOOK.md` §5.2.1. They read and do not write — including the publish controls,
which #122 stopped seeding on a page load. Measured on a copy of the live database, `evidence_claims 496`,
`seo_records 36`, `media_assets 5`, `verification_reports 3`, `analytics_observations 0` and `video_projects 0`
were the same after every page had been fetched twice; `publish_controls` stayed at the six rows a pre-fix read
had seeded, every one of them still stamped `2026-12-12T07:02:32+00:00`; and the live file's sha256 did not move
(`RESULT: 0 failure(s)` from `.scratch\verify_studio_panel.py`). The media route
serves a file by library key and refuses the row whose path is the database itself, the junk key, and four
traversal probes. Where a page declines to write, it hands over the command that will — and 19 cases in
`tests\test_admin_studio.py`, 18 when the four wrong commands were found and 19 once the guard gained a negative
control proving it can still fail, reject a printed command that names a verb or a flag the checkout does not
register. That is how six wrong ones were found. What remained of the surface was one control, not a page:
approving or reversing a
profile diff (§5.15) was still a CLI verb rather than a press. It landed as #69e (#128), below. Then the harsher
end-to-end smoke test (#105).

**Landed 2026-12-12 (#124, #69a): the ledger and the rule get screens.** Phase 1 wrote
`ProviderRegistry.panel_view()` and `policy.report()` for a dashboard that did not exist, so the ₹0 policy and
the seven-state provider ledger lived only in a console. `GET /providers` and `GET /policy` are now in the nav,
and the two writes are `POST /providers/sync` and `POST /providers/check` — both POST-only behind `guard()`,
both logged, both refusing to write without a verified backup first, which is the CLI's own rule. The reader in
`panel.py` calls those module returns rather than writing a query, so the page and `scripts\providers.cmd`
cannot disagree. A sync is bookkeeping that skips unchanged rows (the same non-re-aging rule #102 found and
#123 depends on, since `providers.updated_at` is what the gate ages a latch against); a check measures, and the
`remote` tick is off unless the owner asks, because a ticked sweep is the only way these pages can make an
outbound request. Measured twice against a copy of the live database on 16 rows and 54 calls: 0 of 16 rows
rewritten by a sync or a re-sync, the live latch (`ollama FREE_BUT_QUEUED @ 2026-12-12T20:26:03+00:00`) intact
across both presses, `default_remote` never called while unticked, and the live file's sha256 unmoved
(`RESULT: 0 failure(s)`, `.scratch\verify_providers_panel.py` →
`.scratch\providers-panel-124-verify.txt`). 18 cases in `tests\test_admin_providers.py`.

**Landed 2026-12-12 (#125, #69b): the pipeline strip and the ledger page get their buttons.** Where #69a added
two pages, this added the presses on two that had existed since #104 as read-only surfaces: `POST /studio/move`,
`POST /studio/evidence/verify`, `POST /studio/evidence/claim`, each calling the same function the CLI verb calls
(`ContentStore.transition`, `report_for_item(store=True)`, `EvidenceLedger.set_status`) so the panel contributes
an actor name to the audit trail and no new opinion about what a state means. The hub's move card renders
`lifecycle.allowed_next` rather than a dropdown of all seventeen states, demands a reason exactly where
`requires_reason` says one is owed, and re-reads itself from the state a press produced. The backup rule is the
CLI's, copied rather than chosen: a move and a re-verify append a row and take no copy, a claim decision
overwrites the ledger's own derivation and takes a **verified copy first** — with its three refusals spending no
slot. Measured on a copy of the live database (`.scratch\verify_studio_presses.py` →
`.scratch\studio-presses-125-verify.txt`, `RESULT: 0 failure(s)`): five GETs changed no row in any of 31 tables,
the card for a live `drafting` piece printed 7 forms / 6 required inputs / 4 confirm dialogs against the
lifecycle's own three answers, four accepted moves wrote 4 `content_states` rows and nothing else, one re-verify
appended `{'verification_reports': 1}` with no backup, the claim press wrote
`lexbrief-20261212T224337544613Z.db` before its UPDATE and named it in `actions.jsonl`, and a patched `urlopen`
never fired with `provider_calls` unmoved at 54. Building it turned up two defects worth their own lines: the
panel had hand-spelled the weak-claim set that `EvidenceLedger.weak_claims()` filters on and the two disagreed on
`outdated` (a piece printed "1 weak" above a table listing none — now one derived `WEAK_STATUSES` behind an
import-time assert, with the disagreement reproduced by reverting it), and `IllegalTransition` used one sentence
for both of its refusals, so a move to the gate without a reason was flashed as *"editing → approval is not an
allowed move; from editing the next states are … approval …"*. 18 new cases across three files; the twelve
admin+evidence files together **304 passed in 355.87 s**, and the tree collects **2779** where #124 left it at
2761.

**Landed 2026-12-12 (#126, #69c): the SEO and media pages get their buttons.** Five presses, each the CLI verb's
own call — `POST /studio/seo/build` (`seo_studio.build_for_item` + `store`), `POST /studio/seo/ready`
(`mark_ready`, reason typed, session name as actor), `POST /studio/media/select` (`library.select_asset`),
`POST /studio/media/licence` (`library.mark_reviewed`, one route for the decision and its withdrawal) and
`POST /studio/media/verify` (`library.verify(repair=True)`). Both pages gate on the module's answer instead of a
panel rule: the ready press exists only while `lifecycle.route(state, 'seo_ready')` returns a path, and a select
press only for a row that is `ready`, has its file on disk and does not already hold its `(item, role)` slot. The
backup rule is again the CLI's — build, select, review and `verify --repair` each copy before they know the
outcome, so an unchanged build and a refused selection each cost a copy too — with one stated exception: a press
naming a row that does not exist is refused before the copy, because a nonexistent row cannot write anything and
spending one of fourteen slots on it would be the panel inventing a cost. Measured on a fresh copy of the live
database (`.scratch\verify_studio_seo_media_presses.py` → `.scratch\seo-media-presses-126-verify.txt`,
`RESULT: 0 failure(s)`): the drifted record went `slug 'brief' / score 55` →
`'supreme-court-allows-bike-taxi-services-in-karnataka' / 95`; a `drafting` piece walked `drafting → editing →
seo_ready` as exactly the lifecycle's two edges and was walked back through the hub's own card; a published piece
answered `no forward route from published to seo_ready` and kept its 2 state rows; the whole run wrote
`{'content_states': 4}` and no table else, seven GETs changed nothing in any of 31 tables, fifteen refused
requests (405 / 400 / 302) wrote no row and spent no slot, `urlopen` never fired with `provider_calls` unmoved at
54, and `data\lexbrief.db` hashed `8bd4e76ea51a4977…` before and after with all four live media cards
byte-identical. Pressing them found two real defects: `library.verify`'s repair branch re-derived the asset id
from `(item_id, role, path)` while drawn cards are filed under `card_identity`, so a repair died on the `UNIQUE`
index instead of correcting the row it had measured — for every card on this machine, from the console as much as
the page; and the build press blanked `seo_records.updated_at`, because `store` writes `record["updated_at"] or
now` and the route passed neither while `build_many` passes one `now` to both. The first test had asserted only
that the stamp *changed*, which a blank satisfies; it now asserts the instant's shape. 21 new cases in
`tests\test_admin_studio.py` (35 → 56 collected) plus the repair-identity and stamping cases in the module files;
the tree collects **2802**.

**Landed 2026-12-13 (#127, #69d): the video page gets its three buttons, and the run goes through the job
queue.** `POST /studio/video/open` is `video_studio.open_project(apply=True)` — no title box and no length box,
because the module takes the title from the stored article and the seconds from the format, and the id is derived
from `(item, shape)` so a re-press cannot start a second film. `POST /studio/video/storyboard` is
`storyboard_stage(apply=True)`. `POST /studio/video/run` queues `video_studio.run(apply=True)` — the same
`stages=` list the console names, with the machine's measured `capabilities` handed in so no stage probes twice
behind the panel — and is the only studio press that answers with a redirect to `/jobs/<id>`, because an encode can
outlast the request and a route that waited for it would look like a hung panel. The honest refusal is the task:
the run press asks `plan_run` first, and a stage answering `can: False` stops it with the probe's own `reason` and
`owner_step` and nothing else spent — no job, no backup, no frame, no process. A job that starts and stops itself
is an owner watching a spinner to learn their machine has no FFmpeg. This page deliberately does *not* hide the
buttons a module would refuse, the way #69c's two pages do: a shut route is a state with a reason, and the page is
where you find out you have one; what it filters is the stage, so a project whose next step is reviewing the film
keeps its sentence as text. Measured on a copy of the live database
(`.scratch\verify_studio_video_presses.py` → `.scratch\video-presses-127-verify.txt`, `RESULT: 0 failure(s)`), on
the §5.13 piece and a machine whose probe reads `[assemble, narrate, transcribe]` shut: open filed
`vid_cb92fe4e679b132f` (`planned`, 16:9, 90.0 s, title taken from the stored article) behind a verified copy; the
re-press answered `project existing` and spent one anyway, which is what the command does; `landscape-4k` refused
with the engine's own format sentence; the cut filed 10 scenes / 67.8 s with `provider_calls` unmoved;
`run assemble` refused twice for two different true reasons — *nothing to encode* before the frames, *ffmpeg is
not on PATH on this machine* after — and set no job row, no copy and no `output_path` either time; `run frames`
queued `veJIzRLM2rOT`, ended `ok` in 13.0 s, took its own 35.8 MiB verified copy *inside the job* and wrote 10 PNG
frames (29-64 KiB) and 10 `media_assets` rows inside the sandbox; `run preview` wrote 13,120 B of HTML naming all
ten. Whole run: `{'media_assets': 10, 'video_projects': 1, 'video_scenes': 10, 'jobs': 2}` and nothing else, the
piece still `drafting`, three GETs and nine refused requests writing nothing, `urlopen` never called, 6 backups
against a rotation of 14, live `8bd4e76ea51a4977…` and all four live media files unchanged. Two defects came out of
pressing them: `get_project` answers an unfiled project with an empty mapping, never `None` (the CLI's own test),
while both routes tested `is None` — so a made-up project id spent a verified backup before failing; and a
two-stage refusal exceeds `FLASH_MESSAGE_LIMIT`, so the message now leads with the panel's claims and drops the
install hints whole rather than cutting the refusal mid-sentence. 9 new cases in `tests\test_admin_studio.py`
(56 → 65 passing in 137.96 s) — including the refusal test asserting against `plan_run`'s own `reason`, so the
panel cannot invent a stage-to-route table — with `tests\test_video_studio.py` at 104 passing in 3.78 s and the
engine needing no edit; the tree collects **2813**, the hint guard 0 failures over **408** commands.

**Landed 2026-12-13 (#128, #69e): the profile-diff queue gets its three answers, at its console's cost.**
`POST /studio/analytics/approve`, `…/reject` and `…/reverse` are each one `learning.decide_many(conn, [id], verdict,
actor=…)` call — the module's own, so a refusal arrives as its sentence and the flash reads `applied_json` rather
than the panel's arithmetic — with the actor taken from the session rather than a form field. That last choice is
the task's security half: `require_human` is the first line of the route, so a cookie named `learning-agent` or
`system` is refused by the learner before the ledger is read, before a copy is taken and before anything is
written, and the refusal is audited under that name. One diff per press is a rule — `approve --all` has no button,
`reverse --all` is refused by the command because putting every field back at once is a profile reset — and the
*reverse* button is rendered from `learning.applied_since`, so a superseded approval shows the decision that
overtook it instead of a press that would be turned away. Unlike every earlier studio page, this one is **identical
to its console in cost and order** rather than cheaper: the command already refuses its two cheap cases before
copying, so the page does too, and a press the module then refuses has spent its verified copy exactly as the
terminal would. Measured on a copy of the live database (`.scratch\verify_studio_analytics_presses.py` →
`.scratch\analytics-presses-128-verify.txt`, `RESULT: 0 failure(s)`), with the live ledger empty — **36 items, 37
stored versions, all `author='agent'`, 0 diffs, 0 profile rows** — so the queue was filed on the copy through the
panel's own `ContentStore.add_version(author="owner")` and the gate shown from both sides: `propose` at
`minimum_n=5` filed 0 and held 9 with its thin-sample sentence, `--minimum-n 1 --apply` filed 8 in `bat_live`, a
second batch 7 in `bat_second`. `approve` moved one field (`headline_words [4, 16] → [6, 9]`, nothing else) and
made the copy's first `editorial_profiles` row; `reject` wrote a status only and left the voice identical; `reverse`
restored the row's own `from_value`. Two refusals — answering a reversed diff, reversing a superseded one — wrote
nothing and cost a copy each; a `learning-agent` press cost no copy, no lookup, no row. Whole run
`{'content_versions': 4, 'content_states': 4, 'editorial_feedback': 4, 'editorial_profiles': 1,
'profile_proposals': 15}` and no other table, nine guard refusals spending nothing, two page loads writing no row,
`check_contract()` still `[]`, `urlopen` never called, `provider_calls` unmoved, **7 verified backups** against a
rotation of 14, live `8bd4e76ea51a4977…` unchanged and its WAL measured identical before and after. Eleven new cases
took `tests\test_admin_studio.py` to **76 passing**, and the three files that cover this module's surface to
**216 passed in 189.04 s**; nothing in `lexbrief\analytics\` or `profiles.py` changed, which was the test of
whether the panel had invented a rule. Four assumptions in the *checking* did change: a `_diff_cell` that read the
row after its anchor, `voice()` legitimately carrying the derived `acceptable_words`, `create_admin` holding one
credential file so the machine-name refusal had to run last, and a live WAL of 296,672 B between passes rather than
the 0 earlier scripts assumed. The tree collects **2824** against **2813** at #127's close.

**Landed 2026-12-13 (#129, #69f): the recovery card's two commands become two presses.** The card that prints
`never drilled` and `behind live` now carries *Walk the restore path with a copy* and *Take a copy if one is due*,
on the morning screen and on `/studio`, and they are `restore.rehearse(settings)` and
`backup.backup_if_stale(settings, reason="panel <name>", apply=True)` — the verbs' own calls at their own defaults,
with no `--from`, no `--max-age-hours` and no path taken from a form field. Neither takes a verified backup first,
because neither has anything for one to protect: a drill writes only `data\backups\last_drill.txt`, and an `ensure`
*is* the copy. Neither is queued, which is the plan ("job-queued") overridden by the stopwatch — 0.87 s for a drill
against this install's real 35 MB copy, 1.16 s with the 296,672-byte WAL a live copy arrives with, 0.38 s for an
`ensure` with a copy due and 0.00 s without — so each answers with a flash and a redirect to a screen picked out of
`RESTORE_PAGES`, never out of the posted `page`. The card also stopped doing its own arithmetic: `a copy is due` is
now `backup_if_stale` as a dry run, the same call the press makes with `apply` left off, so the verdict above the
button and the decision inside it are one reading of `STALE_AFTER_HOURS = 20`. Two shipped defects surfaced:
`_drill_lines` writes the literal `none` for `missing_tables` and `refusals` while both templates guarded on the
value being truthy, so a clean drill had been printing a missing-tables caveat since #120 shipped the card
(`_drill_field` fixes it centrally), and the paragraph explaining the buttons rendered on a card that could not read
its folder and so had none. The hub links `/providers` and `/policy` and `STUDIO_PAGES` grew to eight, which pulls
those two into the session, empty-render, read-only, inline-style and command-hint sweeps with no change needed —
#124 had already written them to the same rules. On a **copy** of the live database the presses took a folder from
empty to one verified copy (`last_backup.txt` reading `panel owner`), drilled it clean (`tables: 31`,
`app_reads: pending events=2553, pending publications=29`, `missing_tables: none`) with every one of those numbers
then printed on both cards, wrote no row (`jobs` flat at the 40 rows the copy carried) and spent no slot beyond the
one `ensure` was owed, while a drill against an empty folder refused at `warn` and left the previous record alone.
Live `8bd4e76ea51a4977…` identical, WAL hash identical, all four statuses in the audit trail. Six new cases took
`tests\test_admin_studio.py` to **82 passing** and the three files that cover this surface to **142 passed in
225.91 s**, run idle (3,749 MB free, no `llama-server`) and finished 01:40:18Z, clear of the 01:52:52Z pass. The
command-hint guard is at **0 failures over 420 commands**, and the tree collects **2830**.

**#69 is closed (#69g, landed as #130).** The last sub-task read `lexbrief\admin\panel.py` as a route table rather
than a task list: **66 registrations** (43 `@app.post`, 21 `@app.get`, 2 `@app.route`), 66 distinct paths, **68**
(method, path) rules, because `/login` and `/healthz` each answer both verbs — of which **44** are POST outside
the login form. `.scratch\audit_panel_routes.py` asks per registration whether the path is a string literal in
`tests\` (parsed with `ast`, so a comment is not coverage), whether the view body names an actor, and whether its
last segment is printed in the RUNBOOK, and it now carries the controls that make those answers trustworthy: 3
ghost routes matching 0 literals, an extractor reading 4,221 chars of a delegating view to find its audit call,
and the two counts in its own exit status (`registrations read from panel.py : 66   not exercised in tests/ : 0`,
`POST view bodies read : 44   POST views naming no actor : 0`). Nine routes had never been pressed — the
dashboard's backup button, four Instagram pack controls, both generate buttons, YouTube's download and YouTube's
delete — and six verbs logged nobody; the four Explorer routes now share one `open_folder()` writer (`opened` /
`open-refused` / `open-failed`), which is where the real bug was: `distribute.packages.contents()` returns an
empty folder string for a brief that never had a pack and `Path("").resolve()` is `C:\LexBrief`, so that press
opened the source tree in Explorer and logged it as a package folder. All nine are pressed by name
(`tests\test_admin_panel.py` **42**, `test_admin_distribute.py` **27**), and the whole panel was then swept once
against a **copy** of the live database: 19 of 19 screens 200 with no row changed across 31 tables, 44 POST
routes refusing a stranger with 302 and a tokenless session with 400 identically, 208 rendered forms read one
block at a time (2 GET filter boxes that need no token, 206 POST forms with 206 token fields), the sandbox audit
trail flat at 164 → 164 bytes across 44 refused presses, live database 37,519,360 bytes `00e389c4f887e3c1…` and
WAL byte-identical after, 4 media and 10 pack files unchanged, live `actions.jsonl` 2,070 → 2,070 —
`RESULT: 0 failure(s)` over 17 checks in 4.6 s (`.scratch\verify_panel_69g.py`). The suite re-run on the idle box
above is **2841**. Documentation is RUNBOOK §1.1, §5.2, §5.6, §5.7 and §6, plus the CHANGELOG entry for
2026-12-13.

**Landed 2026-12-13 (#105): the smoke test runs twice, and the second pass runs on this install.**
`scripts\smoke_test.py` now drives 73 checks over an install built from nothing and 41 over a copy of the
machine's own database — **114/114, exit code 0, 47 s** — with two rules the run proves rather than claims:
the live tree comes out byte-identical (330 files measured, `changed=none removed=none`, the database md5
equal on both sides, and the single exception named in the transcript because it is the one file a read-only
open legitimately rewrites, `lexbrief.db-shm`), and nothing leaves the machine (`urlopen`, both
`http.client` classes, `subprocess.Popen`, both model seams and `os.startfile` counted and raising;
`tripwire calls=none`; two local commands allowed and scoped — `whoami` and `icacls`, each with every path
token proven inside the sandbox). The copy carries the shapes a fixture cannot invent — 2,889 articles, 39
briefs, 2,607 events, 496 claims, 5 media assets, 147 run rows, `seo_records` 36 → 39 inside the sandbox →
36 by deliberate damage → 39 by restore, with a fresh panel boot answering 200 over the restored file. The
harshening is what earned the pass its keep: pass 1's new post-reject residue sweep — every file under
`exports` and `social` named for the rejected brief, then every `.md`/`.xml`/`.json`/`.txt` read for the same
id — failed on its second run over one file, `linkedin\brf_d999c5aa0487\slides.json`, because approve's
distribution hook builds `social\linkedin\<brief>\deck` while `publishing._remove_social_files` only knew the
flat post files (fixed in `lexbrief\publishing.py`; the regression test also moves the publish CLI's reject
case from `1 file(s) removed` to `2`). Nothing on this install was orphaned by the gap — `data\social` holds
only `instagram` and `youtube`, and no stored brief is `rejected` — so the leak was reachable, not reached.
Two more findings belonged to the harness rather than the product: closing every connection also closes
`create_app`'s job connection, and Windows keeps an *empty* directory alive on a handle this process does not
own — so the cleanup claim is the provable one (no file of the copy survives) and the next pass sweeps the
skeleton.
Phase 8's acceptance for #105 — harsher end-to-end, refreshed docs with measured numbers only, and a suite
run that keeps pytest's own summary line — is met by that 114/114, by `2838 passed, 4 skipped in 923.03s`
above, and by RUNBOOK §1/§5.6/§5.8/§5.11, `docs\smoke-test-output.txt`, `docs\smoke-test-report.txt`,
README, this file and the CHANGELOG. **What remains of Phase 8, and of the plan, is #70.**

## What this plan does not promise

Stated plainly so nothing has to be faked later:

- **No local AI video generation** on this hardware, ever, unless the laptop changes.
- **No dependable cloud video generation**: 5 shared GPU-minutes/day is a sample of
  clips, not a production line.
- **No automated LinkedIn posting** without a registered organisation and API approval.
- **No keyword volumes or rankings** until Search Console is connected.
- **No high-frequency article publishing**: at **~1 tok/s per whole production call** — measured on this
  laptop, which is the same Latitude 5280 that produced the 1.77 tok/s figure below (§1's baseline was never a
  different machine; the README's "5520" was an assumption, corrected by `HARDWARE_AUDIT.md` and by WMI on
  2026-12-12) — with `provider_calls` 45–47 at 1.10, 0.95 and 1.02 tok/s, and 2,536 events still un-briefed,
  throughput is set by the CPU. A faster routed model from Phase 1 is
  the only real fix, which is why that phase comes early.
- **No multi-agent concurrency**: the agents are stages, and the lock is global.

## First concrete step

Phase 0.5, items 1–3: clock service, lock identity, abandoned-run reconciliation. They are
small, they are testable, they need two approvals from you, and they fix the login and
schedule problems you are already hitting.
