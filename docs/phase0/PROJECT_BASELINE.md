# Project baseline — LexBrief / Mohith's Brief

**Phase 0 deliverable 1 of 13.** Read-only audit of `C:\LexBrief`, taken
2026-12-13 between 17:25 and 17:40 UTC (22:55–23:10 IST). Nothing in the
project, the database, the website, the domain or any external account was
modified. The hourly selector was **not** run.

**Evidence rule:** every number below was read from the working tree, the
read-only database handle, or a live network check. Where a value could not be
verified, the row says so instead of guessing.

---

## 1. What is authoritative

| Item | Value | Evidence |
|---|---|---|
| Working directory | `C:\LexBrief` | directory listing |
| Package version | `0.1.0` | `lexbrief/__init__.py` |
| Version control | **none.** `git status` exits 128: "not a git repository" | `git status` from the project root; no `.git` directory within three levels |
| Source baseline | `C:\LexBrief-backups\lexbrief-src-20261213T103008Z.zip`, 2,741,903 B, SHA-256 `1401bf07…d70862` | `docs\DESKTOP_MIGRATION.md` P01-01; file present, 2.7 MiB |
| Database baseline | `C:\LexBrief-backups\lexbrief-db-20261213T103008Z.db`, 38,506,496 B, SHA-256 `39d5d6cf…f6f242`, integrity check `ok` | same; file present, 37 MiB |
| Latest source edits | `lexbrief\resources.py`, `scripts\resources.py`, and the user-guide sources on 2026-12-13 | file timestamps |

**Consequence:** there is no commit history to compare against. "The latest
uploaded ZIP" and "the installed project" cannot be reconciled by Git here; the
P01-01 archive is the only dated snapshot. Phase 1 must create a private
repository with a first commit of the current tree before any cloud work, or
every later change is unprovable.

## 2. Codebase size

| Measurement | Value |
|---|---|
| Python files under `lexbrief\` | 133 |
| Lines under `lexbrief\` | 70,166 |
| Largest module | `lexbrief\admin\panel.py` — 3,878 lines |
| Next largest | `video\studio.py` 1,902; `analytics\searchconsole.py` 1,776; `analytics_cli.py` 1,718; `distribute\ship.py` 1,660 |
| Test files under `tests\` | 92 |
| Test lines | 50,100 |
| Service modules (P01-02 count) | 106 |
| CLI verbs (P01-02 count) | 127 |
| Panel routes (counted again today) | 66 (`grep -c '@app\.(route\|get\|post)'`) |
| Import health (P01-04, 16:20 IST) | 0 unresolved imports across 157 files; 1 deliberate `SystemExit` entry point; 10 `TODO` string hits, all in `TODO.md` handling |

The claim in the supplied audit that the panel has **12 routes** is obsolete.
The same document's "11 modules under `distribute\`" is still true.

## 3. Runtime and dependencies

| Fact | Value | Source |
|---|---|---|
| Python | 3.11.9, in `.venv\Scripts\python.exe` | P01-05, re-checked |
| Web server | Flask 3.1.3, `ThreadedWSGIServer` | `requirements.txt`, `admin\desktop.py` |
| HTTP client | `requests` 2.32.3, wrapped by `distribute\http.py` | `requirements.txt` |
| HTML/feed parsing | BeautifulSoup 4.14.3, lxml 6.0.2, feedparser 6.0.11 | `requirements.txt` |
| Rendering | Playwright 1.64.1 (Chromium), local only | `requirements.txt` |
| Data layer | stdlib `sqlite3`, WAL, schema version 5 | `data\lexbrief.db` |
| Local model | Ollama `deepseek-r1:latest`, fixed in code, one call at a time | `lexbrief\config.py` |
| **PySide6** | **not installed** (`find_spec` returns `False`) and absent from `requirements.txt` | venv check today |
| Hardware | i5-7300U, 2 cores / 4 threads, 8,073 MB RAM, Intel HD 620, 173.6 GB free on C: | P01-05 |

The desktop migration plan describes a PySide6 application; the current
"desktop" is a console lifecycle helper (`scripts\desktop_app.py` →
`lexbrief\admin\desktop.py`) that starts the Flask server and a 28 KB
`LexBrief.exe` wrapper. It is not a native Qt application.

## 4. Interfaces

- **Admin panel**: `http://127.0.0.1:8790/`, binds loopback only, rejects
  non-loopback `remote_addr`, requires a PBKDF2-SHA256 password hash with
  600,000 iterations, optional TOTP, a 15-minute lockout after failures, and a
  per-session CSRF token.
- **CLI**: `scripts\*.py` wrappers; 127 verbs measured in P01-02.
- **Desktop launcher**: starts the panel, waits, opens the default browser.
  There is no Qt window.
- **No public API**: nothing listens beyond loopback; no HTTPS server.

## 5. Data state (read-only queries today)

| Table | Rows |
|---|---|
| `articles` | 2,997 |
| `events` | 2,707 |
| `event_sources` | 2,997 |
| `briefs` | 44 (40 `ok`, 4 `error`) |
| `content_items` | 44 (38 `drafting`, 4 `failed`, 2 `published`) |
| `content_versions` | 47 |
| `evidence_claims` / `evidence_links` | 496 / 546 |
| `runs` | 153 (92 `abandoned`, 27 `partial`, 24 `failed`, 8 `ok`, 1 `empty`, 1 `running`) |
| `jobs` | 55 (44 `deferred`, 6 `ok`, 4 `error`, 1 `queued` migration claim) |
| `publications` | **0** |
| `publish_controls` | 6 platforms; `website` paused = 1, all others live; automatic = 0 everywhere |
| `providers` | 16 rows (see `EXISTING_PUBLISHING_ADAPTER_REPORT.md`) |
| `seo_records` | 36 |
| `analytics_snapshots` / `analytics_observations` | 0 / 0 |
| `media_assets` | 10 |

Database file: 38 MiB plus a 4 MiB WAL. Backups: **543 MiB** of automatic copies
in `data\backups\` (19 files of ~34 MiB each), pruned by the platform.

`runs` is the clearest reliability signal: **92 of 153 runs were abandoned**,
mostly by console-close or maintenance reconciliation. The console guard names
the cause, which is good, but the rate is not acceptable for an unattended
cloud workflow.

## 6. Automation state

| Item | State | Evidence |
|---|---|---|
| Hourly work selector | registered Windows task; lean mode **off** | `data\lean.json` (`enabled: false`) |
| Backlog | 63 tasks: 6 done, 56 open, 1 claimed | `docs\DESKTOP_MIGRATION_BACKLOG.md` |
| Open claim | `P02-01` "Service layer: every CLI verb becomes a callable service", since 11:32 UTC | `jobs` row `mig_P02-01`, status `queued` |
| Journalist pass | Windows scheduled task, local only | `scripts\install_journalist_task.ps1` |
| Cloud execution | **none** | no Worker, no Actions workflow, no cloud DB |

Phase 0 instructions forbid running `scripts\work.cmd tick`; it was not run.
Phase 0 also forbids inserting speculative tasks into this backlog; the new
backlog in `IMPLEMENTATION_BACKLOG.md` is separate and inert.

## 7. Test suite

- 92 test files, 50,100 lines, `pytest.ini` points at `tests\`.
- Last recorded whole-suite run in `TODO.md`: **2,841 passed across 89 files**,
  exit 0, 03:26:30Z → 03:40:24Z. `--collect-only` summed to 2,841 on that tree.
- `docs\IMPLEMENTATION_PLAN.md` records **2,802 collected** after #127 landed;
  later tasks #128, #129 and #130 added cases whose full-suite total has not
  been recorded in one line.
- No suite was run during this audit, because tests may write to a data root and
  Phase 0 forbids touching records. The next Phase 1 task must run the full
  suite against a copied database and record the count.

## 8. External surfaces as measured today

| Surface | State |
|---|---|
| `mohithbrief.in` | A record → 66.116.209.249; HTTP 200 serving the BigRock placeholder; TLS certificate `CN=*.bigrock.com`; robots `Disallow: /`; sitemap is not XML |
| X / Twitter | no adapter, no host in the policy allow-list, no credential slot |
| Buffer | no adapter, no reference in source |
| LinkedIn | manual deck only; catalogue state `UNSUPPORTED_OR_PAID` |
| Instagram | direct Graph adapter; catalogue state `MANUAL_BROWSER_REQUIRED` |
| YouTube | direct upload adapter; catalogue state `TEMPORARILY_UNAVAILABLE` |
| Cloudflare Pages | documented wrangler command path; deploy mode `none` |
| Search Console | adapter present; provider `TEMPORARILY_UNAVAILABLE` (no credential) |
| Newsletter | package text only; provider `UNSUPPORTED_OR_PAID` |

Full measurements: `WEBSITE_AUDIT.md` and
`EXISTING_PUBLISHING_ADAPTER_REPORT.md`.

## 9. What this baseline means

1. The installed project is a substantial, tested, **local-first** editorial
   system. It is not a prototype, but it is not the cloud product either.
2. Its strongest assets — evidence ledger, lifecycle, publishing controls,
   backup/restore, analytics honesty — are worth preserving and are the hardest
   parts to rebuild.
3. Its structural mismatch with the new brief is total in four places: the
   AI brain is local and fixed, the budget is hard-pinned to ₹0, there is no
   version control, and nothing runs without the laptop.
4. There is nothing at the domain to preserve, so the website is a build, not a
   migration.