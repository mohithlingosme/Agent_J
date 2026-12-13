# P1-01 and P1-02 — evidence

**Taken 2026-12-13, 23:18–23:56 IST.** Every value below is a command result,
not an intention. Where a step is incomplete it says so.

---

## P1-01 — private repository and baseline tag

| Item | Value |
|---|---|
| Repository | `C:\LexBrief\.git`, initialised with `git init -b main` at 23:18 |
| Baseline commit | `4c8f99b963f8860ea7cb073bdf4fdbbd25888f3b` — "Baseline: local-first LexBrief at the end of Phase 0" |
| Tag | `phase0-baseline` (annotated, object `6c7ebd1e…`), resolves to `4c8f99b9…` |
| Tag clone check | `git clone --branch phase0-baseline` checked out exactly `4c8f99b9…`; `git describe --tags --exact-match` printed `phase0-baseline` |
| Files committed | 360 at the baseline; 363 after P1-02 |
| Size committed | 11.8 MiB, largest `docs/LexBrief-User-Guide.pdf` 5.3 MiB |
| Excluded and verified absent from the index | `data/`, `.venv/`, `.scratch/`, `.sandbox/`, `.pytest_cache/`, `*.db`, `*.db-wal`, `*.db-shm` — `git ls-files` matched none |
| Working tree after commit | clean (`git status --short` printed nothing) |
| Author identity | `Mohith <mohit@localhost>` — local placeholder; no global Git config exists and none was written |

**Done-when status:** a clean clone runs the suite (see P1-02 evidence) and the
tag hash matches — both verified. **The remote half is blocked:** `gh` is not
installed, no remote exists, and creating a private GitHub repository requires
the owner's authorisation. Branch protection is therefore also pending.

## P1-02 — CI with the real suite and a secret scan

| Item | Value |
|---|---|
| Commit | `f29eb2a78d767eec5d4749dacc6bfa8231c572b5` — "P1-02: CI with the real suite and a secret scan" |
| Scanner | `scripts/secret_scan.py` — reads `git ls-files`, skips binaries, 15 provider patterns, credential filenames, values redacted to 4 characters + length |
| Allowlist | 11 fixture values, exact strings only (a redaction test needs a real-shaped value); any new token-shaped literal fails until deliberately added |
| Scanner result on the tree | `secret_scan: clean (363 files checked)`, exit 0 |
| Scanner tests | `tests/test_secret_scan.py`, 5 passed |
| Workflow | `.github/workflows/ci.yml` — `windows-latest`, Python 3.11, pip cache, install, scan, `pytest --durations=10`, summary line and duration to the step summary, log artefact kept 7 days |
| Runner choice | Windows, because `privatefile`, `console_guard`, `locks` and `notifications` exercise NT-only behaviour; Linux would silently skip them |
| Clean-clone run | `.sandbox/p1-clone-20261213`, cloned from `main` (`f29eb2a`) |
| Database for the run | `sqlite3` backup API from `data/lexbrief.db` opened `mode=ro` into the clone's `data/`; the live database was only read |
| Result | **2,867 passed, 0 failed, 0 skipped; pytest 1,202.00 s (20:01); wall 1,227 s; exit 0** |
| Slowest setup | 6.70 s `test_seo_cli.py::test_build_reads_the_exported_file_so_links_describe_the_page` |
| Coverage note | The clone is the baseline plus the three P1-02 files; the tag itself was cloned and checked out separately, and its only difference from the tested tree is those files. The 5 added tests passed on their own run. |

**Done-when status:** the exact count and duration are now recorded. **CI has
not run on GitHub yet**, because the repository has no remote; the local run is
evidence of the same commands, not a substitute for a green Actions run.

## What the remote step needs from the owner

1. Create a **private** empty repository on GitHub (no README, no licence).
2. From `C:\LexBrief`:

   ```
   git remote add origin https://github.com/<account>/<repo>.git
   git push -u origin main --tags
   ```

3. Open the repository's **Actions** tab and confirm the `CI` run on `f29eb2a`
   is green; the step summary prints the test line and duration.
4. Settings → Branches → protect `main`: require the `test` check, no direct
   pushes, no force pushes.

If the owner wants their GitHub address on the baseline commit, it must be
re-authored **before the first push**; after a push it is a history rewrite.

## Cost and rollback

- No money spent. GitHub private repositories include $12 of compute a month;
  a 20-minute Windows run counts as roughly 40 billable minutes, so about 25–30
  runs fit. The workflow cancels superseded runs on the same ref.
- **Rollback P1-01:** delete the remote; the local tree and its files are
  untouched by the repository existing.
- **Rollback P1-02:** disable the workflow or delete `.github/workflows/ci.yml`;
  the scanner can still be run by hand and has no runtime dependency.

## What was not done

- No source file was changed to make a test pass.
- No database row was written: the live database was opened read-only and
  copied through SQLite's backup API.
- No credential, account, website, DNS record or scheduled task was touched.
- The hourly selector and its `P02-01` claim were not run or edited.