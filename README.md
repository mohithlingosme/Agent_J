# LexBrief

A local AI-journalist agent for law, business, finance, technology and AI news.
It scrapes an allow-list of sources, extracts facts with local DeepSeek-R1, and
writes short signature-style briefs with claim-level grounding.

LexBrief is a separate project. It reuses selected patterns from the sibling
`NexLexHub` codebase but never imports or modifies it.

## Status

**Foundation, Phase 0 harness, scraper layer, pipeline and unattended scheduling
complete.** This repository contains the package skeleton, centralized
configuration, the CLI entry point, the DeepSeek benchmark harness, the Windows
power audit/keep-awake tools, 13 verified news scrapers, a processing pipeline
that cleans articles into SQLite, clusters them into events and writes one
signature brief per event with local DeepSeek-R1, and a single orchestrator that
Task Scheduler can run every hour or two. There is no publish/quality-gate stage
yet.

## Target hardware

- Development happens on a separate machine.
- Production target: Dell Latitude 5520, **8 GB RAM**, Windows.
- Model is fixed to `deepseek-r1:latest` through Ollama.
- Exactly **one** AI job may run at a time. Do not raise this even temporarily.
- Context starts at 2048 tokens (`OLLAMA_MAX_CTX`); it is raised only after the
  Phase 0 benchmark on the target machine.

## Quick start

Windows PowerShell or cmd:

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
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
paths and limits.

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
```

`generate-briefs` checks free RAM against `LEXBRIEF_MIN_FREE_RAM_MB` before every
model call, skips the remaining queue if RAM is too low, and refuses to start when
another generate job holds `data/logs/ai/generate.lock`. Re-running it never
duplicates a brief; a successful brief is immutable and failed events may be
retried. `list-briefs` defaults to successful briefs; use `--status all` to include
errors. All three commands accept `--json`.

Reports land in `data/reports/pipeline/`, one-line history in
`data/logs/pipeline.log` and `data/logs/ai.log`, and run rows in the `runs` table.
See [`docs/pipeline.md`](docs/pipeline.md) for the schema, clustering thresholds
and both prompt contracts.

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

Install the every-2-hours task from an elevated prompt:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_journalist_task.ps1
```

See [`docs/runbook.md`](docs/runbook.md) for the exact Task Scheduler settings,
the power checklist, how to check the last run and how to recover a failed one.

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
    schema.py       articles, events, event_sources, briefs, runs
    repo.py         idempotent queries and upserts
  ai/
    prompts.py      extract-v2 and brief-v2 JSON contracts
    client.py       Ollama transport, JSON repair, RAM gate, call lock
    generator.py    event -> extraction -> signature brief
  pipeline_cli.py   process-new, generate-briefs, list-briefs
  runlog.py         one-line stage logs
scripts/
  bench_deepseek.py / .cmd
  check_power.py / .cmd
  apply_power.cmd   Administrator-only power changes
  scrape.py / .cmd  scraper controller entry point
  pipeline.py / .cmd processing and brief CLI
  run_journalist.py / .cmd  whole-run orchestrator
  install_journalist_task.ps1  Task Scheduler installer/remover
docs/benchmarks/    benchmark reports from the target laptop
docs/scrapers.md    source table, output contract, adding a source
docs/pipeline.md    schema, clustering rules, prompts, safety behaviour
docs/runbook.md     setup, scheduler settings, power checklist, recovery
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
  test_pipeline_cli.py end-to-end temp corpus and database
  test_orchestrator.py locks, stage skipping, reports and exit codes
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
data/logs/ai/generate.lock        held while a brief job is running
```

Orchestrator paths:

```
data/reports/journalist/<run_id>.json
data/reports/journalist/latest.json
data/logs/journalist.log          one line per scheduled run
data/logs/journalist/journalist.lock
```
