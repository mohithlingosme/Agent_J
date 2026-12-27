# Historical Evidence Reconciliation - authoritative tree (P0-02)

Generated 2026-12-27T21:35:36 +0530 by `docs/reconciliation/_generate_p04.py`. Tests the documentation in this tree against the code that is on disk now. Reference counts are file-path mentions, not capability counts.

Method: every `lexbrief/**.py` path mentioned in a report under `docs/` was extracted by regular expression and checked for existence in the current `lexbrief/` package. `max N passed` is the largest test-count figure asserted anywhere in that group.

| Documentation group | Files | Module paths cited | Resolve on disk | Do not resolve | Highest `N passed` claimed |
| --- | --- | --- | --- | --- | --- |
| analytics | 1 | 5 | 5 | 0 | - |
| architecture | 3 | 65 | 64 | 1 | 556 |
| desktop | 1 | 3 | 3 | 0 | 25 |
| evidence/r0 | 3 | 0 | 0 | 0 | 3181 |
| evidence/r1 | 6 | 0 | 0 | 0 | 3212 |
| evidence/r10 | 9 | 0 | 0 | 0 | 3531 |
| evidence/r11 | 13 | 0 | 0 | 0 | 3556 |
| evidence/r2 | 6 | 0 | 0 | 0 | 3276 |
| evidence/r3 | 5 | 0 | 0 | 0 | 3323 |
| evidence/r4 | 6 | 0 | 0 | 0 | 3355 |
| evidence/r5 | 10 | 0 | 0 | 0 | 3377 |
| evidence/r6 | 18 | 0 | 0 | 0 | 3416 |
| evidence/r7 | 11 | 0 | 0 | 0 | 3460 |
| evidence/r8 | 9 | 0 | 0 | 0 | 3488 |
| evidence/r9 | 8 | 0 | 0 | 0 | 3506 |
| implementation | 3 | 63 | 63 | 0 | 3556 |
| knowledge | 1 | 5 | 5 | 0 | - |
| legal | 1 | 6 | 6 | 0 | - |
| operations | 5 | 20 | 20 | 0 | 3212 |
| personal_brand_v1 | 17 | 124 | 121 | 3 | 556 |
| phase0 | 13 | 1 | 1 | 0 | 841 |
| phase1 | 1 | 0 | 0 | 0 | 867 |
| publishing | 1 | 5 | 5 | 0 | - |
| reconciliation | 17 | 218 | 214 | 4 | 3556 |
| requirements | 2 | 38 | 38 | 0 | - |
| security | 1 | 6 | 6 | 0 | - |
| specification | 1 | 2 | 2 | 0 | - |
| website | 1 | 7 | 7 | 0 | 3460 |
| **total** | **173** | **568** | **560** | **8** | |

## Cited modules that do not exist (read as renames or deletions, not as false claims)

Across all groups, **4 distinct** cited paths have no file on disk today:

- `lexbrief/agents.py`
- `lexbrief/campaigns/lifecycle.py`
- `lexbrief/ship.py`
- `lexbrief/storage/restore.py`

Within `C:\LexBrief` the reports resolve against the code far better than they did against the workspace snapshot. On **distinct** module paths: 214 of 218 cited paths exist today (98.2%); summed per group the table above counts 568 citations, because a module named in several reports is counted once per report. Where a citation does not resolve, the likelier explanation is a rename during the v12-v17 migrations, which is why `docs/DATABASE_MIGRATION_PLAN.md` and `CHANGELOG.md` are the cross-check - and why no report is treated as proof of current behaviour in P1.

## Status classification used in P0-02

The manifest's component status vocabulary was applied in `IMPLEMENTATION_STATUS_MATRIX.csv` at engine level rather than per report paragraph, because the reports do not carry stable component ids. Tally from this run: `implemented_and_verified` 28, `implemented_not_verified` 2, `missing` 1, `partial` 3.

## Duplicate gateways, queues, publishers, registries, ledgers

- model gateway: `lexbrief/ai/gateway.py`
- queue/worker: `lexbrief/admin/jobs.py`, `lexbrief/jobs.py`, `lexbrief/media/worker.py`, `lexbrief/worker.py`, `lexbrief/workqueue.py`
- registry/catalogue: `lexbrief/providers/catalogue.py`, `lexbrief/providers/registry.py`, `lexbrief/scraper/registry.py`, `lexbrief/source_registry.py`
- ledger: `lexbrief/evidence/ledger.py`
- approval: `lexbrief/studio/approval.py`
- publisher: `lexbrief/publish_cli.py`, `lexbrief/publishing.py`, `lexbrief/studio/publishing.py`

Same-name modules are only duplicates if they do the same job independently. Measured per module: which of its own group-mates it imports, and which tables it writes.

| Module | Group | Imports from its group | Tables it writes |
| --- | --- | --- | --- |
| `lexbrief/admin/jobs.py` | queue/worker | `jobs.py` | - |
| `lexbrief/ai/gateway.py` | model gateway | `jobs.py`, `providers/catalogue.py`, `providers/registry.py` | `agent_runs` |
| `lexbrief/evidence/ledger.py` | ledger | none of its group | `citations`, `evidence_claims`, `evidence_links` |
| `lexbrief/jobs.py` | queue/worker | none of its group | `jobs` |
| `lexbrief/media/worker.py` | queue/worker | `jobs.py` | `media_assets` |
| `lexbrief/providers/catalogue.py` | registry/catalogue | none of its group | - |
| `lexbrief/providers/registry.py` | registry/catalogue | `providers/catalogue.py` | `provider_calls`, `providers` |
| `lexbrief/publish_cli.py` | publisher | `publishing.py` | - |
| `lexbrief/publishing.py` | publisher | none of its group | - |
| `lexbrief/scraper/registry.py` | registry/catalogue | none of its group | - |
| `lexbrief/source_registry.py` | registry/catalogue | none of its group | `source_registry` |
| `lexbrief/studio/approval.py` | approval | none of its group | `campaign_approvals`, `campaigns` |
| `lexbrief/studio/publishing.py` | publisher | `jobs.py` | `publication_records`, `publish_controls`, `social_accounts` |
| `lexbrief/worker.py` | queue/worker | `jobs.py` | `guarded`, `workers` |
| `lexbrief/workqueue.py` | queue/worker | `jobs.py` | - |

Writing here means an `INSERT INTO` or `UPDATE` statement appears in that module (an `UPDATE` of a common-table-expression alias is excluded).

Reading of that table, using the queue group as the test: `admin/jobs.py`, `media/worker.py`, `workqueue.py` and `worker.py` all import `lexbrief/jobs.py`, and `jobs.py` is the only module that inserts into the `jobs` table, so there is one queue with a panel view, a backlog parser and two consumers - not four queues. `worker.py` additionally writes the `workers` registration table, and `media/worker.py` writes only `media_assets`. On the publisher side `studio/publishing.py` does not import `publishing.py` and the egress scan finds zero outbound call sites inside it, so it is a service layer over `distribute/` rather than a second publisher. `scraper/registry.py` and `source_registry.py` are the one genuine pairing risk: neither imports the other, and only the latter owns the `source_registry` table - see the catalogue section.

Listing these is the anti-duplication control required by P0-02 scope: they are the modules P1 must reuse, and no module in this list was created by this audit.
