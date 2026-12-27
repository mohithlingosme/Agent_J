# LexBrief

A local AI-journalist agent for law, business, finance, technology and AI news.
It scrapes an allow-list of sources, extracts facts with local DeepSeek-R1, and
writes short signature-style briefs with claim-level grounding.

LexBrief is a separate project. It reuses selected patterns from the sibling
`NexLexHub` codebase but never imports or modifies it.

## Status

**Foundation, Phase 0 harness, scraper layer, pipeline, unattended scheduling, the
quality loop, review/publish and social agents complete.** This repository
contains the package skeleton, centralized configuration, the CLI entry points,
the DeepSeek benchmark harness, the Windows power audit/keep-awake tools, 13
verified news scrapers, a processing pipeline that cleans articles into SQLite,
clusters them into events and writes one signature brief per event with local
DeepSeek-R1, and a single orchestrator that Task Scheduler can run every hour or
two. Briefs are scored against a frozen golden set, then reviewed in a
localhost-only admin panel. Nothing is published until an explicit approval: that
step exports Markdown, rebuilds the daily index and RSS feed and runs the
configured deploy command. Rejection permanently deletes the brief and its files.
The panel also builds Instagram packs (caption, locally drawn cards, a scored
quality review) and weekly YouTube script outlines, one model call at a
time. An offline viewer serves the exports on localhost. Every brief carries a
claim-level evidence ledger, and an approval has to answer to a verification report
built from the stored sources before the brief can change state — an identifier no
source contains, or a material claim nothing links to, refuses the approval until the
owner writes down that they are overriding, which is then logged. Every exported page also carries
its own SEO bundle — front matter, one `NewsArticle` JSON-LD block and a sitemap entry that cannot
disagree with the RSS feed — and the SEO studio reports what it can prove about each piece while
stating, in every output, that search demand and ranking positions are not connected on this machine.
An article that is already stored can also be cut into a video: `scripts\video.cmd` storyboards it into
scenes against one of three shapes, draws each scene through the same local graphics engine, writes its
cue file, and builds a preview page that plays the cut with nothing fetched from a server. Encoding needs
FFmpeg, which is not installed here, so `assemble` prints the command it could not run, files an
`unavailable` row and names the owner's next step — no film is claimed, no binary is downloaded, and
nothing is published by this CLI at all.

Publishing itself is a ledger rather than a log file. Five channels — website, YouTube, Instagram, LinkedIn,
RSS — each keep their own row stating where a brief got to, with the platform's own answer for any address it
records, and `scripts\distribute.cmd` plus the panel's **Channels** page read that same table through the same
functions. One master pause stops every send a schedule or a person could make, packages still build while it
is held, and unattended publishing stays off per channel until the owner turns it on with a checkbox and a
written reason. On this machine no platform credential exists, so `status` reports `out 0` and prints the exact
owner step for each channel — the code reaches the boundary and says so, rather than inventing a post.

The numbers a brief earns are kept with the only thing that makes them mean anything: where they came from.
`lexbrief/analytics/` stores one observation per (day, piece, platform, metric) tagged `api`, `manual` or
`imported` by a schema `CHECK`, keeps a rollup of this database's own counts separately as `local-db`, and reads
source health out of the crawl records already on disk without opening a socket. Daily and weekly editorial
reports rank topics, formats, underperformers and refresh candidates with the sample size beside every claim,
and withhold a section whose sample is too small rather than recommending on it — §19's rule as a number, not a
reminder. The Editorial Learning Agent measures the gap between what the model wrote and what the owner left the
piece at, and proposes profile diffs it is not allowed to apply: only a named person approves or reverses one,
either with `--actor` at a console or by pressing *approve*, *reject* or *reverse* on the panel's Analytics page
under their own session name, and no path in this layer rewrites an approved article, holds the model lock or
reaches the network. On this
machine it files nothing yet, and prints the reason — 36 stored pieces, 0 owner rewrites, so there is no
measured evidence to learn from. Details in the runbook (§5.15, and §5.2.1 for the page).

The recovery path is now the layer that makes all of the above survivable. `scripts\restore.cmd` inspects a
backup, drills one (rebuild, `quick_check`, open it through the app, read counts out of it) and restores one
behind `--apply` — nothing overwritten before it is copied, and a refusal while the panel holds the database — and
`snapshot`/`verify` finally give `data\admin\admin.json`, the file whose secret is printed once and never again, a
second copy that can be checked afterwards. The scheduled pass now also takes a daily copy by *age*, which closes
the twelve-hour hole measured on this install: backups existed, and nothing between them and the live database was
protected. Verified against a copy of this machine's own database, including the swap; `data\lexbrief.db` itself
was byte-identical throughout. Details in the runbook (§5.16).

The hardening pass then broke things on purpose to see what the database said afterwards. The first finding was
already sitting in `data\lexbrief.db`: the last brief was 16 h 42 m old on a laptop with 2,400 MB free, and the
provider row justified itself with a sentence that repeated *last real attempt* five times — a call the gate
refused to make had been written down as a call that had been made, thirty-eight times over. A refusal is now
recorded as a refusal (one `agent_runs` row, no provider state moved), a latched provider reopens itself on one
loopback probe per retry interval, a deferral leaves its story `pending`, and `maintenance` returned the two
events the old behaviour had retired. Details in the runbook (§7, *What a failure leaves behind*).

## Target hardware

- Development and production are the **same laptop**: Dell **Latitude 5280**, i5-7300U
  (2 cores / 4 threads), **8 GB RAM**, Windows 11 build 22631, no discrete GPU. Read from
  WMI on 2026-12-12; `docs/HARDWARE_AUDIT.md` §1 records the same and corrects the earlier
  "Latitude 5520" that the platform brief assumed.
- Model is fixed to `deepseek-r1:latest` through Ollama.
- Exactly **one** AI job may run at a time. Do not raise this even temporarily.
- Context starts at 2048 tokens (`OLLAMA_MAX_CTX`); the Phase 0 benchmark has now been run
  here and says raising it costs no measurable *time* (8192 generated at 1.825 tok/s against
  2048's 1.66), but it was measured at a 365-token prompt and all three contexts left the box
  with under 1 MB free — so the ceiling stays at 2048 until a real 1,100-token call is
  measured at each size.

## Quick start

Windows PowerShell or cmd:

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m lexbrief --version
.venv\Scripts\python.exe -m lexbrief --show-config
.venv\Scripts\python.exe -m pytest
```

Git Bash:

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m lexbrief --show-config
.venv/Scripts/python.exe -m pytest
```

`--show-config` prints the fully resolved settings as JSON. It never creates
directories or contacts Ollama, so it is safe to run on the target while checking
paths and limits. The Chromium download is the local card renderer (creative
studio and social packs); no image or inference service is contacted by it.

Run the suite when nothing else is on the machine. `lexbrief/creative/render.py` gates a card
launch on free memory — `_floor(settings)`, 1,500 MB here — and `tests/test_creative_studio.py`
drives that gate for real, so a suite running alongside a brief generation or a scheduled scrape
reports about eleven renders as failures when they were in fact deferred. That is this laptop's own
RAM rule working, not a broken suite: the same 32 subtests pass in 219 s on an idle machine, and the
whole suite is green when no pass is crawling 13 sources underneath it.

## Phase 0 harness

Run these on the **8 GB target**, not on the development machine.

Power audit (read-only, safe to run any time):

```bat
scripts\check_power.cmd
scripts\check_power.cmd --skip-ollama
```

Apply the power changes (needs an Administrator command prompt; changes the active
scheme, disables idle sleep/hibernate, sets lid-close to do nothing, disables disk/USB/
PCIe suspend, and enables wake timers):

```bat
scripts\apply_power.cmd
```

Benchmark the model without loading it, or inspect the plan:

```bat
scripts\bench_deepseek.cmd --check
scripts\bench_deepseek.cmd --dry-run
```

Full benchmark (this can take a long time on CPU; the model is unloaded between cases):

```bat
scripts\bench_deepseek.cmd --contexts 2048,4096,8192 --num-predict 256
```

The report is written to `docs/benchmarks/bench_<host>_<timestamp>.json`. It records
host specs, Ollama version, model presence, per-context load time, prompt/eval tokens,
tokens per second, wall time, and minimum free RAM. The recommended context is the
largest one whose lowest sampled free RAM stayed at or above
`LEXBRIEF_MIN_FREE_RAM_MB`; if no case keeps that floor, the recommendation is
marked unsafe and the AI stage should not be scheduled.

On this laptop — a **Latitude 5280**, i5-7300U, 2 cores / 4 threads, 8 GB, running
`deepseek-r1:latest` — all three contexts have now been run, and **none of them keeps the
floor**: 2048, 4096 and 8192 each bottomed out at 0.2–0.5 MB free, so every report says
`safe: false`. That is not a failure of the harness, it is the machine, and the pipeline
responds by gating on free RAM at the start of every call and deferring rather than
oversubscribing — which is why `skipped_low_ram` shows up in the ledger as a normal outcome
here, not an error. Generation is ~1.7–1.9 tok/s once the prompt is in, but a *production*
call runs ~1.0 tok/s, because model load (~40 s) and prefill (~8.3 tok/s, five times slower
per token than generation) sit inside it. **Plan on 1 tok/s per whole call.** The full
numbers, and the artifacts in `docs/benchmarks/`, are in [RUNBOOK §6.1](docs/RUNBOOK.md).

This is a different tool from `scripts\startup.cmd bench`, which measures the *boot path*
(command cold starts, import costs, the database copy and check, the panel start), writes
nothing to `docs/benchmarks/`, prints to stdout, and never calls the model.

## Scrapers

The scrape layer is request-only (`requests` + `BeautifulSoup` + `feedparser`) and
runs sequentially, so it stays inside the 8 GB target's budget. Discovery is
RSS/Atom first, with HTML listing fallback where a publisher has no usable feed.

```bat
scripts\scrape.cmd --list-sources
scripts\scrape.cmd --source livelaw --limit 10 --dry-run
scripts\scrape.cmd --domain law
scripts\scrape.cmd --source mint,techcrunch
scripts\scrape.cmd --all
```

`--dry-run` prints the resolved plan and writes nothing; it never creates an HTTP
session. A real run writes `data/raw/<source>/articles.json` (merged
incrementally, newest first), `data/raw/<source>/failed.json`, a run report under
`data/reports/scraper/`, and a backup of the previous articles file under
`data/raw_backups/<source>/`. Exit codes are `0` (clean), `1` (partial or failed
source) and `2` (bad selection or held lock).

Registered sources: LiveLaw, Bar & Bench, Indian Kanoon, Mint, Business Standard,
RBI, SEBI, Inc42, YourStory, TechCrunch, Hugging Face, OpenAI and Google AI. See
[`docs/scrapers.md`](docs/scrapers.md) for discovery/extraction details,
limitations, the output contract, and how to add a source. Economic Times is
documented there as deferred: it resets all connections from the development
network, so no ET scraper is registered without verification.

## Processing and briefs

The pipeline is incremental and offline until the brief stage. `process-new`
reads `data/raw/<source>/articles.json`, removes template lines, normalises text,
tags a domain, rejects exact URL/content-hash duplicates and groups articles into
events. `generate-briefs` calls the fixed `deepseek-r1:latest` model sequentially,
one event and one call at a time.

```bat
scripts\pipeline.cmd process-new
scripts\pipeline.cmd process-new --dry-run
scripts\pipeline.cmd generate-briefs --limit 2
scripts\pipeline.cmd generate-briefs --limit 1 --event evt_xxxxxxxxxxxx
scripts\pipeline.cmd list-briefs --limit 10
scripts\pipeline.cmd list-briefs --review draft --limit 10
```

`generate-briefs` checks free RAM against `LEXBRIEF_MIN_FREE_RAM_MB` before every
model call, skips the remaining queue if RAM is too low, and refuses to start when
another generate job holds `data/logs/ai/generate.lock`. Re-running it never
duplicates a brief; a successful brief is immutable and failed events may be
retried. `list-briefs` defaults to successful briefs; use `--status all` to include
errors. All pipeline commands accept `--json`.

Reports land in `data/reports/pipeline/`, one-line history in
`data/logs/pipeline.log` and `data/logs/ai.log`, and run rows in the `runs` table.
See [`docs/pipeline.md`](docs/pipeline.md) for the schema, clustering thresholds
and both prompt contracts.

## Quality evaluation

The golden set lives at `evaluation/golden_set.json` with frozen article
snapshots in `evaluation/articles/`. It holds 10 real events across all five
domains, six expected facts per event, word budgets, style notes and forbidden
claims. It is kept outside the git-ignored `data/` tree; runtime reports stay
under `data/`.

`scripts\eval.cmd` loads each case into a throwaway in-memory database, runs the
real `generate_event_brief` path once, and scores the result. It never writes to
`data/lexbrief.db`.

```bat
scripts\eval.cmd run --dry-run
scripts\eval.cmd run --case law_br_shetty
scripts\eval.cmd run --limit 3
scripts\eval.cmd run --limit 0
```

Scoring covers section and word budgets, expected-fact coverage (keywords plus
exact numbers), grounding (every number and quote must appear in the event or be
declared `unverified:` in caveats), forbidden claims, and tone (first person,
clickbait, speculation, exclamation, question headlines, emoji). Each case gets a
0–100 score and a `pass`, `review` or `fail` verdict; any failed case exits `1`.
Reports are written to `data/reports/evaluation/<run_id>.json` and `.md`, with
`latest.json` and `latest.md` kept in sync.

Evaluation takes the same `data/logs/ai/generate.lock` as `generate-briefs`, so it
can never overlap a scheduled or manual model job. One model call at a time still
applies and a full run can take hours on CPU; use `--case` and `--limit` for quick
checks. If Ollama is unavailable or RAM is below the floor, the run aborts before
scoring rather than producing misleading numbers.

## Review, publish and social packs

Briefs start as **pending**; nothing is public until you approve one. The
localhost-only admin panel is the normal path:

```bat
scripts\admin.cmd setup --id editor
scripts\admin.cmd serve
```

`setup` stores one super-admin (PBKDF2 password hash, optional TOTP) in
`data/admin/admin.json`; `serve` binds `127.0.0.1:8790` only. Five failed logins
lock the account for 15 minutes, sessions expire after 30 idle minutes and every
POST needs a CSRF token. Two of the ways this panel can refuse a correct password are
clock problems, so the login page prints the UTC time the machine believes and ignores a
stored lockout longer than the lock itself — `scripts\admin.cmd status` says the same.
And because that file is the only copy of the authenticator secret, `setup` refuses to
overwrite one it cannot read: a damaged file is named as damaged, never as "no admin
configured", which is the advice that would have replaced it.
Every credential file — and the directory that holds them — is narrowed to this Windows account
as it is written; `os.chmod(0o600)` does nothing on NTFS, so `lexbrief/privatefile.py` applies the
access control list instead, verifies it, and puts the old one back if it cannot. `scripts\admin.cmd
status` prints the result for the file, its folder and the folder above — the last because a tight
folder inside a writable one is still a folder that can be deleted — and `scripts\admin.cmd protect`
re-applies it to paths that already exist, with `--parent` if you want `data` narrowed too.
The panel has Dashboard, Review, Channels, Instagram, YouTube and Log pages.

CLI equivalents for the same guarded actions:

```bat
scripts\publish.cmd list-pending
scripts\publish.cmd approve brf_xxxxxxxxxxxx
scripts\publish.cmd reject brf_xxxxxxxxxxxx --reason "wrong cluster"
scripts\publish.cmd backup
scripts\publish.cmd log --limit 30
```

Approval takes a database backup, exports the brief, rebuilds the daily index and
`feed.xml` from all published briefs and runs the deploy command. A failed deploy
returns the brief to pending and removes its export. Rejection deletes the brief
row, its Markdown and its social packs, tombstones the event and rebuilds the
index and feed. Deploy mode comes from the environment only (`none`, `git`,
`netlify`, `custom`); see `.env.example`. Every action is appended to
`data/logs/actions.jsonl`.

The panel's Instagram page builds a pack from a published brief: one DeepSeek
call for the caption, hashtags and alt text; up to four cards drawn on this
machine by the creative studio from the brief's own headline, figures and quotes
(no network, no account, ₹0) as a square feed tile, a wide header, a vertical
story frame and — when the piece holds the words or the numbers for them — a
quote card and a chart; then one DeepSeek call scores relevance, quality and
Instagram suitability. DeepSeek cannot see pixels, so the
scores judge the text and image metadata and you choose the image by eye. The
YouTube page builds a weekly or on-demand outline (three titles, hook, chapters,
outro, description, tags) with one DeepSeek call. All model work uses the same
single-call lock as brief generation, and the panel runs one background job at a
time.

### Manual export and viewer

The older export path remains for drafts and bulk copies (it selects by
`review_status`, not `publish_status`):

```bat
scripts\pipeline.cmd export-briefs --review all --since 2026-11-01 --index weekly
scripts\pipeline.cmd export-briefs --review reviewed --output docs\drafts --limit 5
```

`export-briefs` writes one Markdown file per brief to `data/exports/briefs`
(YAML front matter plus headline, lead, what happened, why it matters, key
points, caveats, linked sources and a visible generation date). Briefs built
from more than one article carry `source_count` and `multi_source` in the front
matter and a **Multiple sources** line under the headline. It also writes a
daily linked index (`index-YYYY-MM-DD.md`), mirrors the newest index to
`index.md`, writes an RSS 2.0 feed (`feed.xml`, multi-source items tagged with a
`multi-source` category) and accepts `--index weekly|none`, an event-date
`--since YYYY-MM-DD` filter and `--feed-url` for the feed's base address.
Existing brief files are skipped unless `--force` is given; index and feed files
are regenerated on every export. All review and export commands accept `--json`.

Read the exports in an offline browser view:

```bat
scripts\view_briefs.cmd
scripts\view_briefs.cmd --no-open --port 8765
```

The viewer is a single standard-library HTTP server bound to localhost. It lists
the exported files, shows a **Multiple sources** badge on multi-source briefs and
serves the exported feed at `/feed.xml`. It has no framework, makes no network
requests and needs no extra packages.

For a quick health line without any model call:

```bat
scripts\status.cmd
```

It prints the last journalist run's time and status, today's brief count, the
approved/draft totals, pending and published briefs, pending events and free RAM, then a
model line — the provider state the gateway last observed, how many model calls are parked,
queue depth and the ledger cost (always ₹0). It reads stored rows only, so it never probes
anything. `scripts\pipeline.cmd status --json` returns the same fields as JSON.

Every local model call goes through `lexbrief/ai/gateway.py`, which serialises to one call
at a time, refuses any non-loopback inference host before opening a socket, defers rather
than fails when RAM is low by parking the request in the `jobs` table, and records one
₹0 row per call in `agent_runs` and `provider_calls`. `scripts\providers.cmd` prints what
this machine can actually do for free, per capability, with the observation behind it.

### The content lifecycle

Every brief is also a content item with its own history: `IDEA → RESEARCHING → VERIFIED →
DRAFTING → EDITING → SEO_READY → CREATIVE_READY → APPROVAL → SCHEDULED → PUBLISHED →
ANALYSING`, plus the exception states. `lexbrief/content/` holds the state machine
(`lifecycle.py`, pure — it reads and writes nothing), the version store (`items.py`,
insert-only, so an approved piece is never silently overwritten), the brief→item backfill
(`backfill.py`) and the mirror (`sync.py`) that keeps the existing `briefs` writes and the
items in step. Two guarantees matter day to day: **a publish moves the item** (approving a
brief walks it through `approval`, because a brief that reads as published could not have got
there without the owner gate), and **a content failure cannot lose a brief** — the mirror
degrades and reports instead of throwing into the pipeline.

```bat
scripts\content.cmd list
scripts\content.cmd show itm_xxxxxxxxxxxx
scripts\content.cmd gaps
scripts\content.cmd sync --dry-run
```

Nothing in that command calls a model, and it backs up before it writes. `gaps` is the
morning check: it names any brief and item that disagree instead of quietly normalising them.
Details in the runbook (§5.9).

### Evidence, and what an approval has to answer to

Under the lifecycle sits a ledger: one row per **claim** — a quotation, a figure, a section
number, a case name — with the stored articles that support it linked underneath. `lexbrief/
evidence/` is the folding rules (`text.py`), the identifier extractor and grounder
(`identifiers.py`), the ledger and its six §11 statuses (`ledger.py`) and the report builder
(`report.py`). A claim is only as strong as the weakest check on it, and a claim you have set by
hand stays set: `status` records it as `owner:<reason>` and the checkers stop touching it.

```bat
scripts\evidence.cmd summary
scripts\evidence.cmd backfill --dry-run
scripts\evidence.cmd verify --all
scripts\evidence.cmd claims --brief brf_xxxxxxxxxxxx --limit 0
scripts\evidence.cmd report --brief brf_xxxxxxxxxxxx --markdown data\report.md
scripts\evidence.cmd identifiers --file exports\briefs\brf_xxxxxxxxxxxx.md
```

`approve` — the panel button or `scripts\publish.cmd approve` — builds and stores that report
*before* the brief changes state. It refuses on two things, and they are different questions: an
identifier the stored sources do not contain (`fabrication_risk`), and a material claim with
nothing behind it (`unverified_claims`). Either is answered the same way, in writing, and the
sentence goes into the action log beside the report id:

```bat
scripts\publish.cmd approve brf_xxxxxxxxxxxx --override-reason "cause title confirmed against the certified copy"
```

Three things deliberately do **not** block, because a gate wrong in these directions stops a
working system: a ledger with no claims yet, a `partially_verified` claim, and a report that fails
to build — the last is logged as `verification_failed` and the publish goes ahead, so a defect in
new code cannot own the site. All ₹0: no model call, and `verification_reports.cost_inr` is pinned
to zero by a table `CHECK`. Details in the runbook (§5.10).

### SEO, and the numbers this machine does not have

Under the ledger sits the studio: a deterministic read of every content item and every exported
page. `lexbrief/seo/` is the record (`onpage.py` — title and description against character
budgets, focus terms counted inside the text, headings, links, findings and a review ordering),
the structured data (`structured.py` — a `NewsArticle` built only from fields this build can
support, a byte-stable sitemap, the exporter's bundle seam), the technical pass over files
(`audit.py`) and the store plus the editorial views (`studio.py` — records, cannibalisation
candidates, internal-link suggestions).

```bat
scripts\seo.cmd summary
scripts\seo.cmd build --write
scripts\seo.cmd show --brief brf_xxxxxxxxxxxx --export
scripts\seo.cmd audit
scripts\seo.cmd overlaps
scripts\seo.cmd links --item itm_xxxxxxxxxxxx
scripts\seo.cmd ready --item itm_xxxxxxxxxxxx --reason "title, meta and headings settled"
scripts\seo.cmd demand
```

Every exported page now carries its own `seo_*` front matter, exactly one JSON-LD block and a
sitemap entry written from the same list the RSS feed uses, and a reject takes the page out of
both. The host comes from `LEXBRIEF_FEED_URL`, so the canonical URL is the site you deploy to.

What it will not do is tell you what a keyword is worth. There is no keyword tool here and no
paid API is allowed to supply one, so `keyword_data` and `ranking_data` are `not_connected` in
the schema, on the page, in every stored record and in every command's output — and no command
prints a volume, a difficulty score or a ranking position at all. A focus term is a count of a
phrase inside your own text; a score orders which pieces to read first. Connecting Search Console
later puts measured numbers into `analytics_snapshots`, and nothing written before that has to be
unsaid. Details in the runbook (§5.11).

### The video engine, and the tool this machine does not have

`lexbrief/video/` cuts a stored article into a film. `storyboard.py` decides the scenes — hook, context,
points, a quote in the subject's own words, why it matters, a close — against one of three shapes
(`explainer-90s` 16:9, `cards-60s` 1:1, `shorts-45s` 9:16), and times each one by word count at a declared
speaking rate; `frames.py` draws each scene through the creative studio's own templates and headless
Chromium and files every PNG in the media library; `assembly.py` builds the FFmpeg command, encodes behind
a lock and a free-RAM floor, and measures the result back out of the file; `tools.py` is what any of them
asks before starting, and `studio.py` keeps the project rows, the plan and the screens.

```bat
scripts\video.cmd tools
scripts\video.cmd open --item itm_xxxxxxxxxxxx --format explainer-90s --apply
scripts\video.cmd storyboard --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd frames --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd preview --project vid_xxxxxxxxxxxxxxxx --apply
scripts\video.cmd subtitles --project vid_xxxxxxxxxxxxxxxx --style srt --apply
scripts\video.cmd plan --project vid_xxxxxxxxxxxxxxxx
scripts\video.cmd assemble --project vid_xxxxxxxxxxxxxxxx --apply
```

The preview is a real deliverable and needs no encoder: one HTML file beside the project's own manifest,
playing the frames on the storyboard's timings, with play, step, click-to-jump, a scene list that names any
hole instead of blacking it out, and a line on screen saying there is no audio and the timings are an
estimate. The cue file is written from the same numbers, so the sidecar and any burned-in text cannot
disagree.

What it will not do is pretend a film exists. This machine has no FFmpeg, so `assemble` exits non-zero,
prints the command it could not run, stores `render_state = unavailable` with the reason, leaves no `.mp4`,
and `tools` says the step is the owner's: approve and install a static build. Nothing is downloaded, no
route is marked available until a real check observes it, and no command in this CLI publishes or touches
an approved article. Measured against a copy of the live database, the whole chain runs for a real 588-word
brief: 10 scenes, 67.8s, 10 frames at 1280×720 drawn by `chromium-headless`, 19 cues ending on the cut's own
length, and an honest refusal at the encoder. Details in the runbook (§5.13).

### Distribution, the master pause and the Channels page

`lexbrief/distribute/` is the only place a brief leaves this machine. `store.py` keeps one `publications` row
per `(platform, brief_id)` — state, external id, URL, attempts, verification, cost pinned to ₹0 — with the id
derived from that pair, so a retry updates the row instead of hiding how many times it failed; `controls.py`
holds the master pause and a per-channel opt-in that defaults to off; `http.py` is the single socket, guarded
by the zero-cost policy before it connects and again on every redirect, with a credential placed in one header
and redacted out of anything written; `credentials.py` answers *what is missing* as presence and never as value;
`website.py`, `youtube.py` and `instagram.py` are the three automated routes; `carousel.py` and `packages.py`
make the files a person uploads by hand; and `ship.py` walks one brief through them in dependency order.

```bat
scripts\distribute.cmd status
scripts\distribute.cmd plan --brief brf_xxxxxxxxxxxx
scripts\distribute.cmd package --brief brf_xxxxxxxxxxxx
scripts\distribute.cmd ship --brief brf_xxxxxxxxxxxx
scripts\distribute.cmd pause --reason "holiday"
scripts\distribute.cmd resume --reason "back to normal"
scripts\distribute.cmd auto --platform website --on --i-understand --reason "..."
scripts\distribute.cmd log --limit 20
```

A send has to clear three gates: the master pause, the channel's own opt-in, and the provider catalogue's
judgement — `instagram` and `linkedin` are declared manual routes, so a schedule never presses them even if
somebody opts them in. Refusals are rows, not crashes: `held`, `deferred`, `refused`, `failed` and
`marked_posted` each say who stopped it and what would unblock it, and the panel's **Mark as posted** records
the owner's own word as unverified rather than dressing it up as a platform's answer. Nothing here has a
credential to use on this install, so `status` prints `ledger: 0 row(s), out 0` and the exact command that
would change that. Details in the runbook (§5.14).

### Analytics, the reports, and the diffs the owner decides

`lexbrief/analytics/` is the number layer, and it is built to refuse. `store.py` keeps one
`analytics_observations` row per (day, piece, platform, metric) and enforces the provenance word in the schema
— `api` means a platform answered, `manual` means a person typed it, `imported` means it came out of a file the
owner exported — while a rollup of this database's own counts is filed separately as `local-db` so it can never
be summed with a platform's answer. `sources.py` derives `source_health` from the crawl records already on disk
and opens no socket at all, so a source nobody has crawled reads `unobserved` rather than healthy.
`searchconsole.py` is the connected route plus the two offline ones, and it writes observations rather than
touching `seo_records`, because the studio's demand fields are `not_connected` on purpose. `reports.py` builds
the four sections — best topics, best formats, underperformers, SEO refresh candidates — and withholds any that
has fewer pieces behind it than `--minimum-n`, naming the shortfall instead of hiding it. `learning.py` reads
the gap between an agent version and the owner's overwrite and proposes one profile band at a time.

```bat
scripts\analytics.cmd status
scripts\analytics.cmd health --apply
scripts\analytics.cmd list --metric clicks
scripts\analytics.cmd import export.csv --apply
scripts\analytics.cmd import --manual --day 2026-12-11 --metric views=214 --apply
scripts\analytics.cmd report weekly
scripts\analytics.cmd report weekly --apply
scripts\analytics.cmd propose --apply
scripts\analytics.cmd diffs
scripts\analytics.cmd approve prp_xxxxxxxxxxxx --actor "Mohith" --apply
scripts\analytics.cmd reverse prp_xxxxxxxxxxxx --actor "Mohith" --apply
```

Four rules hold across all fourteen verbs, and each one is a refusal rather than a habit: nothing writes until
`--apply`, every write is preceded by a database backup that is reopened, `quick_check`ed and compared table by
table, only a person decides a diff (a machine name **or a blank `--actor`** is refused, so an unset variable in
a scheduled task cannot file an approval under your name — and the panel's three Analytics presses go through the
same `require_human`, with the session name as the actor), and §19's threshold is a number in the code that
cannot be typed down to zero. Approved articles are never rewritten — no path here touches an item's content,
its state, the model lock or the network, so a report never queues behind an inference run. On this install the
learner files nothing, and says why: 36 content items, 37 stored versions, **0 owner rewrites**, so there is no
measured evidence to learn from yet. Details in the runbook (§5.15).

### Backups, the drill, and the way back

`lexbrief/backup.py` had been producing real SQLite copies before every publish, reject and CLI write since
the beginning — sixteen files, 566 MB on this install — and nothing had ever read one back. `lexbrief/restore.py`
is that read, and it is the difference between having copies and having a way back. `inspect_copy` opens one and
reports `quick_check`, its tables, its row counts, and which of the platform's tables the copy **predates**, so a
restore of a Tuesday that is missing the publication ledger is a decision rather than a surprise. `rehearse`
(`drill`) rebuilds a copy into a throwaway file, checks it, opens it through the app's own `connect()` so the real
schema initialisation runs against it, and reads panel counts out of the result — on this machine in 1.6 seconds,
finding 2392 pending events and 28 pending publications in a file no one had ever opened. `restore` performs the
swap behind `--apply`, having copied what it is replacing first and leaving the replaced file on disk.
`snapshot_credentials` / `verify_snapshot` cover the smaller, worse gap: `data\admin\admin.json` holds the only
copy of this machine's authenticator secret and no backup had ever held it, because the backup path copies a
database rather than a folder.

```bat
scripts\restore.cmd status
scripts\restore.cmd list
scripts\restore.cmd show lexbrief-20261211T231959694289Z.db
scripts\restore.cmd drill
scripts\restore.cmd ensure --apply
scripts\restore.cmd snapshot --to E:\lexbrief-keys --apply
scripts\restore.cmd verify --to E:\lexbrief-keys
scripts\restore.cmd restore --from lexbrief-20261211T231959694289Z.db --apply
```

Three things this layer learned by measuring rather than by reading documentation. **A `mode=ro` open is not a
read-only open on a WAL database**: it creates `-shm` and `-wal` beside the file, so the tool built to prove
backups were healthy had been quietly adding files to the backup folder — reads now go `immutable=1` when a copy
is self-contained and through a staged temp copy when its log still holds pages, and the copy's own hash is
unchanged either way. **A written-to `-wal` is a trigger, not a verdict**: a process that dies leaves one behind
with nobody holding it, so refusing on its existence fires on the healthy case; `restore --apply` instead asks
SQLite `BEGIN IMMEDIATE` and refuses only when the answer is *"database is locked"*, while a dry run never probes,
because a probe is itself a write-capable open. **A backup folder is not a backup**: the newest copy was twelve
hours behind the live database, because every backup call is attached to an action that might destroy something and
the hourly journalist pass does none of those — so `backup_if_stale` now runs before each scheduled pass, keyed on
age (`STALE_AFTER_HOURS = 20`) rather than on the event, since an unconditional copy per run would spend the
fourteen-file rotation on fourteen hours and call that a week of history. Nothing here reaches a model or a socket,
`snapshot` copies a secret without ever printing its contents, and an off-disk target that looks synced — OneDrive,
Dropbox, Google Drive, iCloud — is refused until `--cloud-acknowledged` says the owner means it, because an
off-disk copy of a secret is an off-machine copy of a secret. Details in the runbook (§5.16).

### What a failure leaves behind

Phase 8 does not ask whether the happy path works; it asks what is left in the database when the machine gives
way, and whether that residue is true. `tests/test_failure_injection.py` breaks things on purpose — a provider
that stops answering, a gate another process will never release, a browser killed between the first byte and the
rename, a ledger write that dies in the middle — and checks the two things that matter each time: the state left
behind says what actually happened, and the same call recovers. Seven promises, five of which were broken by the
code before this task — the last of them surfacing only after the fix above it was in place, because a repair no
code path can reach tests green and does nothing:

A call that never reached the model is not a call. It leaves one `agent_runs` row and no `provider_calls` row, and
moves no provider state, because that row answers *"what did this provider last do for us"* — and a block recorded
as an attempt is what turned one honest low-RAM reading on 2026-12-11 into 38 blocked passes, a 16-hour gap in a
machine that had 2,400 MB free the whole time. A latched provider therefore reopens by itself: a queued state older
than the retry interval is re-derived from one loopback probe and a RAM read, never from the network — and the age
has to be trustworthy, which it was not: the registry sync that runs on a pass's first gateway stamped
`updated_at` on every row, so a latch stayed permanently young and the reopen could never fire. Both halves came
from injection and both have a test. A deferral
does not retire a story — only a model that answered badly does, and that distinction is the point — so
`maintenance` returns the two events this bug did retire — which the hourly pass went ahead and did on the live
database at 13:52:53Z, unattended, reporting `requeued 2, briefs_removed 2` in its own report file. Parked work is one row per request, keyed by
`(kind, item, prompt)`, which is how 38 queue rows turned out to be 3 requests. A `failed` run row always names
why. A renderer that dies mid-write leaves a `.part` that measures `0x0` and cannot be registered, not a card. And
a ledger write killed halfway is healed by the same call, because links dedupe.

One brief on that verification run was deliberately **not** mocked: 783 seconds, `prediction aborted, token repeat
limit reached`. The model was reached, so the event went `failed` and its error brief was written. That is the
other half of promise three, on real output.

## Unattended runs

`scripts\run_journalist.cmd` runs the whole chain once: scrape the selected
sources (all registered sources when neither `--source` nor `--domain` is given),
process and cluster new articles, then generate at most 2 briefs. Each stage is
skippable and idempotent.

```bat
scripts\run_journalist.cmd --dry-run
scripts\run_journalist.cmd --domain law --limit 2
scripts\run_journalist.cmd --skip-scrape --skip-process
scripts\run_journalist.cmd --skip-scrape --skip-process --event evt_xxxxxxxxxxxx
```

The run holds `data/logs/journalist/journalist.lock`; an overlapping run is logged
and ignored. A lock whose recorded PID is verifiably gone is reclaimed, so a
hard-killed run does not block the schedule forever. The scrape and brief stages
use the same locks as the manual CLIs, so a scheduled run can never crawl or call
the model at the same time as a manual one. It also holds the Windows keep-awake flag for its duration. Free RAM and
Ollama availability are checked before the model stage; if either is unavailable
the earlier stages keep their results and the report says what was deferred.

Reports go to `data/reports/journalist/` (`latest.json` plus one file per run),
one line per run to `data/logs/journalist.log`, and a row to the `runs` table.
Exit codes are `0` (ok, deferred, or ignored), `1` (failed or needs attention)
and `2` (bad arguments).

The pass installs a Windows console control handler at entry and logs that it did. `Ctrl+C` and
`Ctrl+Break` still unwind through Python as before. A console close, a logoff or a shutdown does not
unwind — the process is simply ended — so on those three the handler releases the locks the run was
holding, finishes the `runs` row as `abandoned` with `abandoned_by: "console-guard"` and the event name
recorded, and exits `130`, instead of leaving a lock and a `running` row for maintenance to guess at hours
later. `scripts\startup.cmd check` reads that residue back.

Install the every-2-hours task from an elevated prompt:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1 -Audit
```

The second line changes nothing: it prints what Task Scheduler actually holds against what the script
requests, one row per setting, and exits non-zero when they disagree. This machine's task came out that way
— `InteractiveToken`, `Limited`, a 7 November trigger — which is why the comparison exists.

See [`docs/runbook.md`](docs/runbook.md) for the exact Task Scheduler settings, the power checklist, how to
check the last run and how to recover a failed one. `scripts\startup.cmd path` walks the whole boot chain —
logon, Ollama, port 11434, the model resident, the task firing, the locks — and `scripts\startup.cmd bench`
times what *starting* costs on this 8 GB laptop (cold commands, imports, the database copy and check, the panel).
It is not the model benchmark, and it writes no report; that is `scripts\bench_deepseek.cmd`, above.

## Configuration

Precedence, highest first:

1. explicit constructor argument (tests, future CLI flags)
2. environment variable
3. literal default in `lexbrief/config.py`

Environment variables are read by `Settings.from_env()` at call time, not at import.
LexBrief does not auto-load `.env`; `.env.example` documents the available variables.
Relative path variables resolve against the project root, never the current directory.

The model and the single-job limit are hard-coded constraints, not settings.

## Layout

```
lexbrief/
  __init__.py       package version
  __main__.py       python -m lexbrief
  cli.py            argument parsing and inspection commands
  config.py         LEXBRIEF_* and OLLAMA_* settings
  sysinfo.py        physical memory and host facts
  bench.py          context/RAM/latency benchmark against Ollama
  locks.py          shared JSON locks for the run, crawl and model stages
  orchestrator.py   one scheduled scrape -> process -> briefs run
  power/
    keep_awake.py   SetThreadExecutionState guard for long runs
    audit.py        read-only powercfg audit
  scraper/
    base.py         SourceSpec and DiscoveredItem
    http.py         polite session: UA, delay, retries, size cap
    rss.py          feed discovery
    html.py         listing/search discovery
    extract.py      JSON-LD, meta, selector and feed fallbacks
    dates.py        date normalisation
    raw_store.py    absolute paths, merge, atomic writes, failure ledger
    registry.py     the list of sources, grouped by domain
    controller.py   selection, lock, backups, reports, exit codes
    sources/        one module per publisher
  processing/
    text.py         normalise, boilerplate strip, hash, chunk/sample
    tags.py         keyword domain tagging
    events.py       title/date/keyword event clustering
    pipeline.py     incremental raw JSON -> SQLite
  storage/
    schema.py       articles, events, event_sources, briefs, runs (schema v4)
    migrations.py   schema v5, additive: content, evidence, media, provider and job tables;
                    schema v6: the budget spine (schema_migrations, model_prices, budget_ledger)
                    and the seven cost-constrained tables rebuilt with cost_inr >= 0
    repo.py         idempotent queries, publish status, deletion, the content mirror
  content/          the editorial lifecycle, in six modules
    lifecycle.py    17 states, the edges that are allowed, route(), what needs a written
                    reason. Pure: reads nothing, writes nothing, opens nothing
    items.py        ContentStore — items, insert-only versions, locks, state history, counts
    backfill.py     briefs -> items, the state read from the columns that record a decision
    sync.py         the mirror every brief write goes through; a content failure never
                    costs a brief, and a publish is followed through the gate it implies
    profiles.py     the house-style bands a brief is written against, and the rule that an
                    automation may propose one but never name itself as the approver
    feedback.py     editorial memory: an owner's overwrite measured into numbers, a verdict's
                    words copied beside them, and a note where there is nothing to attach to
  evidence/         the claim ledger and the check an approval has to answer to
    text.py         the folding both checks compare through: case, quotes, hyphens
    identifiers.py  seven kinds extracted from prose, grounded as grounded / weak /
                    unmatched / unchecked — `unmatched` is the fabrication case
    ledger.py       EvidenceLedger, derive_status (pure, worst evidence wins), the six
                    §11 statuses, and `owner:` rationales the checkers must not move
    report.py       build_report / store_report / render_markdown, approval_gate,
                    cost_inr pinned to 0 by the table CHECK
  seo/              on-page SEO, in four modules — and no invented metric in any of them
    onpage.py       the record: title and description against character and byte budgets,
                    focus terms counted inside the page, headings, links, findings, score
    structured.py   NewsArticle from supportable fields only, escaped JSON-LD,
                    byte-stable sitemap, export_bundle() for the shipping path
    audit.py        technical checks over exported files, sitemap and feed against the
                    disk, duplicate and orphan detection; six blocking codes
    studio.py       records in SQLite, overlaps and link candidates, mark_ready through
                    the lifecycle, summary() — which states what is not measured
  creative/         the pictures, drawn here — four modules, no service that bills
    templates.py    five SVG compositions (wide, square, story, quote, chart) that only
                    use fields a piece holds, with a fit report of what was left out
    render.py       SVG → PNG through local headless Chromium; the RAM gate, the size
                    probe, and the honest deferred/unavailable states
    library.py      media_assets: addressed paths, measured facts, rights review, the
                    one-selected-row-per-slot rule, prune over a retention floor
    studio.py       plan_cards / make_cards / pack_images / render_gallery — which
                    templates a piece gets, in what order, and what happened to each;
                    a picture the owner selected in the library leads the pack
  video/            the film, cut and drawn here — five modules, and no paid render anywhere
    tools.py        measures FFmpeg, Piper, whisper.cpp and the local renderer on this
                    machine; every absence comes with the owner step that would change it,
                    and run_command is the only way any process is started
    storyboard.py   the three shapes and the cut itself: scenes, narration, on-screen text,
                    timings from an assumed speaking rate, chapters, and the cue rendering
                    both the sidecar file and the burned-in text read from
    frames.py       scene → template → PNG through the creative engine, one row per scene in
                    the media library, and preview.html — a single file that plays the frames
                    on the board's own timings with nothing fetched from a server
    assembly.py     the FFmpeg command, the encode behind a lock and a free-RAM floor, the
                    output verified back out of the file, and an honest refusal when the tool
                    is missing; the cue sidecar needs no encoder at all
    studio.py       project rows, the four stages, the plan that answers can/cannot for each,
                    and the readable screen every command ends with — all at ₹0.00
  distribute/       the only way a brief leaves this machine — ten modules, one socket, ₹0
    store.py        publications: one row per (platform, brief_id), derived id so a retry
                    updates it, states a person can read, url and external_id only from the
                    platform's own answer, cost_inr pinned to zero
    controls.py     the master pause and the per-platform opt-in, in the database and read by
                    every outbound call; turning unattended on needs a checkbox and a reason
    http.py         policy-guarded transport: guard before the connect and on every redirect,
                    every attempt ledgered, a credential in one header and redact() elsewhere
    credentials.py  readiness as presence, never as value; each gap carries its own owner
                    step, and DEPENDS_ON records that instagram needs the deployed site
    pieces.py       the brief a row points at — approved? headline? which exported file? —
                    with the URL composed from the filename the RSS feed itself writes
    website.py      runs the owner's configured push, then reads the deployed page back
    youtube.py      an owner-authorised resumable upload of a file measured on this disk,
                    308 treated as progress, quota only ever what the provider's headers said
    instagram.py    Graph publishing of a card the platform can already fetch, or a refusal
    carousel.py     the LinkedIn deck as a real PDF written with the standard library, then
                    parsed back before anything calls it uploadable
    packages.py     the manual channels' folders, measured with Path.stat — a row that
                    disagrees with its directory is flagged, not trusted
    ship.py         one brief as far as this machine is allowed, in dependency order: the
                    order, the held/deferred rows, the owner's mark-posted, and the summary
  analytics/        the number layer — five modules, one socket at most, ₹0 on every row
    store.py        analytics_observations with provenance in a CHECK (api / manual / imported),
                    a 13-metric allow-list carrying unit, direction and range, and the separate
                    local-db rollup that keeps a database count out of a platform's column
    sources.py      source_health derived from the crawl reports and raw folders already on disk;
                    opens no socket, so asking about health cannot itself be the outage
    searchconsole.py the Search Console route and the two offline ones (CSV, typed), writing
                    observations rather than seo_records, because demand is not_connected by design
    reports.py      daily / weekly / window reports over four sections, each with its sample,
                    its basis and what §19 withheld — a rate is derived, a position is averaged
    learning.py     the owner's rewrites measured into proposed profile bands, one field at a
                    time; only a human name makes one live, and nothing here rewrites an article
  ai/
    prompts.py      extract-v3 and brief-v3 JSON contracts
    client.py       Ollama transport, JSON repair, RAM gate, call lock
    gateway.py      the single entry point for every model call; queues, gates,
                    labels and records the ledger at ₹0 (model_client / gateway_for)
    generator.py    event -> extraction -> signature brief
  policy.py         ₹0 flags, capabilities, loopback-only host allow-list
  budget.py         the paid path's arithmetic before it is enabled: stored prices,
                    cached and batch rates, IST months, the 640/800/1000 envelope
  providers/        catalogue, real probes, honest states, require()/record_call()
  evaluation.py     golden-set loading, isolated runs, scoring, reports
  evaluation_cli.py lexbrief-eval entry point
  feed.py           RSS 2.0 rendering for exported briefs
  pipeline_cli.py   process-new, generate-briefs, list-briefs, review, export, status
  publishing.py     approve (export + deploy + rollback), reject (delete), export
  deploy.py         none/git/netlify/custom deploy presets; a brief id that would not survive
                    being quoted into a shell command is refused before one is built
  backup.py         pre-action SQLite backups with retention, plus backup_if_stale — a copy taken
                    by age (20 h) as well as by event, because the hourly pass writes and publishes nothing
  restore.py        the way back: inspect a copy, rehearse a restore into a throwaway file and open it
                    through the app, swap the live database behind --apply with the replaced file kept,
                    and snapshot/verify the credential file no database backup ever held. Reads never
                    create -wal/-shm beside a copy (immutable when self-contained, staged otherwise)
  privatefile.py    the only writer for a file that holds a secret: NTFS access control on
                    Windows (the mode bit does nothing there), 0600-before-the-bytes on POSIX,
                    the directory included, and the old ACL put back if a step cannot be verified
  actionlog.py      JSONL audit log
  publish_cli.py    list-pending, approve, reject, backup, log
  restore_cli.py    status, list, show, drill, ensure, snapshot, verify, restore — five read, three
                    write behind --apply, --json as one object, exit 0/1/2, and no socket or model
                    call anywhere in the path
  distribute_cli.py status, check, plan, package, push, ship, mark-posted, pause, resume,
                    auto, log, youtube-authorize — 0/1/2 exits, and the same functions the
                    panel's Channels page calls
  analytics_cli.py  status, health, list, show, snapshot, import, search-console, report,
                    propose, diffs, approve, reject, reverse, log — nothing writes without
                    --apply, every write behind a verified backup, exit 0/1/2
  admin_cli.py      lexbrief-admin setup/serve/status/reset-password
  admin/
    auth.py         one admin, PBKDF2, TOTP, lockout that refuses an impossible clock
                    wait, sessions, CSRF
    panel.py        Flask app, localhost guard, CMS, social and Channels pages
    jobs.py         one background model job at a time
    templates/ static/
  social/
    images.py       pack cards from the local engine; the manual route, described
    instagram.py    caption, cards, quality review, chosen pack
    youtube.py      weekly script outline pack
    common.py       model lock, pack paths, small helpers
  viewer.py         localhost-only Markdown viewer for exported briefs
  runlog.py         one-line stage logs
scripts/
  bench_deepseek.py / .cmd
  check_power.py / .cmd
  apply_power.cmd   Administrator-only power changes
  scrape.py / .cmd  scraper controller entry point
  pipeline.py / .cmd processing, review, export and status CLI
  publish.py / .cmd  approve, reject, backup and action log CLI
  content.py / .cmd  items, versions, state history, sync, gaps, manual moves
  evidence.py / .cmd claim ledger, backfill, verify, verification report, identifier checks
  seo.py / .cmd     on-page records, technical audit, sitemap, JSON-LD, overlaps, links,
                    demand — three write paths, each behind a verified backup
  creative.py / .cmd  cards and the media library: probe, templates, plan, make, gallery,
                    library, show, select, review, incoming, note, verify, prune,
                    flux-probe, flux — dry runs unless --apply, every write behind a
                    verified backup, and no language-model call anywhere
  video.py / .cmd    the video pipeline: tools, formats, list, show, scenes, script, open,
                    storyboard, frames, preview, subtitles, assemble, plan, run — dry runs
                    unless --apply, every write behind a verified backup, and a missing
                    encoder named with the step that would install it
  distribute.py / .cmd  the channel ledger: status, check, plan, package, push, ship,
                    mark-posted, pause, resume, auto, log, youtube-authorize — 0/1/2 exits,
                    nothing sent past the master pause, the same functions the panel calls
  analytics.py / .cmd   the number layer: status, health, list, show, snapshot, import,
                    search-console, report, propose, diffs, approve, reject, reverse, log —
                    dry runs unless --apply, every write behind a verified backup, only a
                    named person decides a diff, and no model lock or socket in the read path
  restore.py / .cmd   the way back: status, list, show, drill, ensure, snapshot, verify,
                    restore — the first five read only (and never leave -wal/-shm beside a
                    copy), the last three write behind --apply, each one after a verified
                    backup and a rehearsal against a throwaway file
  admin.py / .cmd    panel setup and localhost serve
  evaluate.py / eval.cmd  golden-set evaluation entry point
  run_journalist.py / .cmd  whole-run orchestrator
  smoke_test.py     full-loop check in two passes: scrape→brief→gate→approve→packs→reject on an
                    install built from nothing, then the Phase 8 surfaces over a byte-guarded copy
                    of the live install with every egress seam armed
  status.cmd        one-line run/brief/RAM summary plus the model gateway line
  providers.py / .cmd  provider registry table: state, cost and the probe behind it
  view_briefs.py / view_briefs.cmd  offline brief viewer
  install_journalist_task.ps1  Task Scheduler installer/remover
evaluation/
  golden_set.json   10 cases: expected facts, thresholds, style notes
  articles/         frozen article snapshots used by each case
docs/benchmarks/    benchmark reports from the target laptop
docs/scrapers.md    source table, output contract, adding a source
docs/pipeline.md    schema, clustering rules, prompts, safety behaviour
docs/runbook.md     setup, scheduler settings, power checklist, recovery
docs/OVERVIEW.md    what this project is, in plain terms
docs/IMPLEMENTATION_PLAN.md  the phased build order and each phase's acceptance test
CHANGELOG.md        development record: what landed, what proved it, what is still open
TODO.md             live pending work and the items blocked on an owner decision
tests/
  conftest.py       isolates tests from ambient environment variables
  test_config.py    defaults, precedence, validation, path resolution
  test_cli.py       in-process CLI and the real module entry point
  test_sysinfo.py   memory and host facts
  test_bench.py     metric math, server checks, dry-run/check modes (no network)
  test_power.py     powercfg parsing, desired-value evaluation, keep-awake
  test_scraper_*.py dates, store, HTTP policy, extraction, sources, controller
  test_processing_*.py text, tagging, clustering
  test_storage_repo.py schema and idempotent upserts
  test_ai_*.py      prompts, Ollama transport, fake-client generation
  test_evaluation.py golden-set loading, fact matching, scoring verdicts
  test_pipeline_cli.py end-to-end temp corpus and database
  test_review_export.py schema migration, review flow, Markdown export, indexes, feed
  test_publishing.py approve/reject, deploy rollback, deletion, action log
  test_admin_auth.py password hashing, TOTP vectors, lockout, clock artefacts, sessions,
                    damaged credential files
  test_admin_cli.py setup/reset/serve guards, status output, exit codes
  test_admin_panel.py localhost guard, CSRF, login page, approve/reject routes, media containment
  test_social.py Instagram and YouTube packs with a fake model and fake images
  test_viewer.py    front matter parsing, Markdown rendering, badges, viewer pages
  test_feed.py      RSS escaping, multi-source marker, empty feed
  test_orchestrator.py locks, stage skipping, reports and exit codes
  test_locks.py / test_jobs.py / test_maintenance.py / test_notifications.py
                    lock identity, the persisted job queue, retention, pending notices
  test_migrations_v5.py the additive schema: content, evidence, media, provider, job tables
  test_migrations_v6.py the budget spine: the seven rebuilds, kept rows/indexes/triggers,
                    seeded prices, the refusal of a negative cost
  test_budget.py    stored-price arithmetic, cached/batch rates, IST months, the stop
  test_policy.py    ₹0 flags, the loopback-only host list, paid-shaped endpoints refused
  test_providers.py the declared catalogue, real probes, honest capability states
  test_ai_gateway.py one call at a time, the RAM gate, the queue, ledger rows at ₹0
  test_desktop.py   the launcher's config, port guard and notification files
  test_content_*.py the 17-state machine, insert-only versions, the mirror and `gaps`
  test_evidence_*.py folding, identifiers, the ledger, the report, the CLI, the approval gate
  test_seo_*.py     the record, the JSON-LD and sitemap, the file audit, the store and
                    views, the CLI and its write guard, and what a shipped page may claim
  test_creative_*.py the templates that only use fields a piece holds, the renderer's RAM
                    gate and measured read-back, and the addressed library
  test_video_*.py   tool detection, the three shapes and their timings, frames and the
                    preview, the cue sidecar, and assembly that refuses without an encoder
  test_distribute_*.py the ledger, the pause and opt-in gates, the guarded transport,
                    credential presence, each channel adapter, the packages and the PDF
  test_admin_distribute.py  the Channels page's routes calling the same functions as the CLI
  test_content_feedback.py  an owner's overwrite measured, a verdict's words copied,
                    a note kept as the owner's own
  test_analytics_*.py provenance and the metric allow-list, health with no socket, the
                    Search Console and offline import paths, the four report sections and
                    what §19 withholds, the diffs and the human-only decision, and the CLI:
                    the --apply gate, the verified backup, the refusal of a blank actor
  test_privatefile.py the one writer for a file that holds a secret: grant by SID, strip
                    inheritance, remove by name, read it back, restore the old ACL on failure
  test_restore.py / test_restore_cli.py
                    a copy that predates a table, a read that leaves no sidecar, a killed
                    process's -wal, the swap and its safety copy, the eight verbs' exit codes
  test_failure_injection.py
                    a gate block that is not an attempt, a latch that reopens itself, a
                    deferral that keeps its story pending, one queue row per request, a
                    reason on every failed run, a render killed mid-rename, a ledger write
                    killed halfway — and the same call recovering
```

## Data

All runtime state lives under `data/` (git-ignored): raw source JSON, the SQLite
database, logs, scraper reports, backups and exports. Nothing is written outside
the project folder.

Scraper paths:

```
data/raw/<source>/articles.json   merged article corpus per source
data/raw/<source>/failed.json     failed URLs for the last run of that source
data/reports/scraper/<run_id>.json
data/raw_backups/<source>/        previous article file before a merge
data/logs/scraper/controller.lock
```

Pipeline paths:

```
data/lexbrief.db                  articles, events, source links, briefs, runs
data/reports/pipeline/<run_id>-process.json
data/reports/pipeline/<run_id>-briefs.json
data/logs/pipeline.log            one line per processing and brief run
data/logs/ai.log                  one line per event outcome
data/logs/ai/generate.lock        held while a brief or evaluation job runs
data/logs/evaluation.log          one line per evaluation run
data/reports/evaluation/<run_id>.json / .md
data/reports/evaluation/latest.json / .md
data/exports/briefs/              one Markdown file per exported brief
data/exports/briefs/index-YYYY-MM-DD.md  daily linked index
data/exports/briefs/index-YYYY-Www.md    weekly linked index (--index weekly)
data/exports/briefs/index.md      copy of the newest index
data/exports/briefs/feed.xml      RSS 2.0 feed of the exported selection
data/exports/examples/            sample draft export, kept out of the publisher output
data/social/instagram/<brief_id>/<stamp>/  caption, images, review and chosen image
data/social/youtube/<week>/       pack.json, script.md, script.txt
data/media/<item_id>/<asset_id>.png  the media library: one addressed file per asset
data/media/<item_id>/incoming/    pictures the owner made, waiting to be adopted
data/admin/admin.json             the one admin: hash + optional TOTP secret, owner-only ACL
data/admin/totp_seen.json         the last accepted authenticator step, so one code works once
data/backups/lexbrief-*.db        pre-action database copies (last 14)
data/logs/actions.jsonl           approve/reject/login/backup audit trail
```

Orchestrator paths:

```
data/reports/journalist/<run_id>.json
data/reports/journalist/latest.json
data/logs/journalist.log          one line per scheduled run
data/logs/journalist/journalist.lock
```

Distribution paths:

```
data/lexbrief.db                  publications (one row per platform and brief) and
                                  publish_controls (the master pause, the per-channel opt-in)
data/exports/briefs/              the tree the website channel pushes and the RSS package is read from
data/social/linkedin/<pack-slug>/  carousel.pdf, slides.json, alt.txt, slides/slide-01.png …
data/social/instagram/<brief_id>/<stamp>/ready/  the card, caption.txt and hashtags.txt to upload
data/admin/youtube_oauth.json     the refresh token, written only by youtube-authorize
data/logs/actions.jsonl           pause / opt-in / ship / packages / mark-posted entries, each naming
                                  who pressed it
```

Analytics paths:

```
data/lexbrief.db                  analytics_observations (api / manual / imported), analytics_snapshots
                                  (the local-db rollup), analytics_reports, profile_proposals,
                                  source_health, editorial_feedback, editorial_profiles
data/reports/analytics/<kind>-<window>.md  the readable half of each filed report; one path per
                                  window, so a re-run updates it instead of piling up copies
data/reports/scraper/<run_id>.json  read, never written, by `health` — the crawl outcome is the evidence
data/backups/lexbrief-*.db        one verified copy before every analytics write
data/logs/actions.jsonl           snapshot / import / report / propose / approve / reject / reverse
                                  entries, each naming the actor and the backup it was taken against
```
