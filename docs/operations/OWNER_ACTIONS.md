# Owner Actions — LexBrief

Status: R11, 2026-12-18. Source: spec §27.5, §28, §2.3, §11.1, §16.5, §26 (R11). These are the items engineering must NOT do autonomously. Everything else proceeds with mocks and temporary data roots.

## Blocking gates (need owner explicitly, before the feature can go live)

| # | Action | Why the owner | Needed for | Status |
|---|---|---|---|---|
| 1 | Provide cloud model provider API key(s) through the cloud/local secret store (never in Git) | Payment and account ownership; data-use terms | Live model calls after R1 golden-set gate | Pending — R1 adapter is ready and mock-tested. Owner steps: store the key as a DPAPI vault secret named e.g. `anthropic-api-key` (Studio secrets panel / `lexbrief.studio.secrets.set_secret`), then set `LEXBRIEF_MODEL_PROVIDER` (anthropic/openai/google), `LEXBRIEF_CLOUD_MODEL` (must match a `model_prices` row), `LEXBRIEF_FX_INR_PER_USD`, and `LEXBRIEF_CLOUD_CREDENTIAL` (the secret name, not the key). No live cloud call happens until then |
| 2 | Create the cloud accounts selected in ADR-025 (Fly.io account + payment method for the selected machine; Cloudflare account for the free R2 bucket off-disk copy) and approve any cloud hosting plan above ₹500/month (and any paid upgrade) | Account ownership; payment method; budget rule §16.5; owner gate §28 | R2 cloud execution activation, live off-disk backups (FR-072, FR-074) | Pending — live-verified prices 2026-12-17 (ADR-025): the cheapest qualifying durable option is Fly.io shared-cpu-1x 512 MB + 1 GiB volume at $3.84 ≈ ₹354.10/month, under the ₹500 hosting budget, so no above-budget approval is needed for it; runner-up DigitalOcean $4.00 ≈ ₹368.85 also qualifies; options above ₹500 (Hetzner CX23 €5.99 ≈ ₹589.66; Cloudflare Workers Paid $5 ≈ ₹461.07 plus D1/R2 overage; GitHub Actions beyond included minutes) still need explicit approval. Nothing is activated: no account, payment method, bucket or plan exists; worker, scheduler, secret backends, off-disk adapter and hosting ledger are tested locally with stand-ins |
| 3 | Create the Mohith's Brief **Facebook Page** and authorise the app | Account ownership | R8 live Facebook connector | Pending (mock in R8 until then) |
| 4 | Authorise **LinkedIn personal profile** OAuth (only if official API eligibility confirmed); otherwise approve ready-to-publish pack | Account ownership; scope eligibility | R8 LinkedIn | Pending |
| 5 | Authorise **Instagram Creator** account connection and **YouTube** channel OAuth; approve the first live test | Public posting is irreversible | R8 live test of existing adapters | Pending |
| 6 | Decide **X**: authorise OAuth and, if required, manually purchase prepaid API credit (no automated purchase exists) | Payment; current metered pricing must be verified | R8 X | Pending |
| 7 | Authorise **Threads** account | Account eligibility | R8 Threads | Pending |
| 8 | Approve any **website DNS / mail-record** change after a zone export (MX/SPF/DKIM/DMARC preserved) | DNS is production infrastructure | R7 go-live on mohithbrief.in | Pending — no DNS automation exists |
| 9 | Confirm **public biography / brand facts** (only confirmed facts are used) | Public identity | First-person and biography content | Pending |
| 10 | Approve **newsletter** enablement (consent, double opt-in, unsubscribe, deletion) | Compliance and vendor choice | FR-048 (optional) | Pending |
| 11 | Separate release decision for **commercial multi-tenant launch** after the validation gates (§26.1) | Terms, tenancy, pricing, support | Not before paid commitment | Not started |
| 12 | Review source rights/robots for the 18 registered sources (13 are `rights_status = "unreviewed"`; 5 legal sources — `ecourts`, `egazette`, `indiacode`, `sansad`, `supreme_court_india` — are `manual_only`) and decide which may be fetched live; supply manual extraction for the manual-only legal sources | Licensing/terms are the owner's call | R3/R4 live ingestion (sources stay blocked from fetching until reviewed; `python -m lexbrief.source_registry report --json`) | Pending — `sync_registry` is additive and never resets owner-set rights unless `--overwrite` is passed |
| 13 | Read the R11 release checklist and sign it: `python -m lexbrief.hardening checklist --evidence-dir docs\evidence\r11`, then, only if satisfied, `python -m lexbrief.hardening signoff --evidence-dir docs\evidence\r11 --signer "<name>" --statement "<one sentence>" --i-am-the-owner` | Spec §26 R11 exit gate requires the release checklist to be **signed**; the signature is the owner's acceptance, not engineering's | R11 release decision | Pending — engineering leaves `owner_signoff` as `pending_owner` and never runs `signoff` against live. The sign-off is stored at `admin_root/release_signoff.json` and its `checklist_digest` must match the current engineering checklist (`docs/operations/RELEASE_RUNBOOK.md` §4). The evidence directory is `docs\evidence\r11` (it holds `release_gate_evidence.json`, `hardening_eval.json`, `restore_drill.json`); passing the `gate` subdirectory would leave two evidence files missing. Measured 2026-12-18T17:33Z: 7 of 8 engineering items pass, `slo_state` is `fail` (see gate #14) so `engineering_ready: false` and sign-off is refused until #14 is cleared |
| 14 | Clear the stale deferred `model.extraction` backlog on the live database: either run the worker (`python -m lexbrief.worker`) so the deferred jobs drain (each is a local model call, time and RAM on the 8 GB host), or cancel stale jobs one by one with `JobStore.cancel(job_id, reason=...)` / the desktop `job.cancel` action — then re-run `python -m lexbrief.hardening checklist --evidence-dir docs\evidence\r11` | Live operational decision on the owner's queue and local model budget; engineering does not mutate live job rows | R11 `slo_state` item and the owner sign-off in gate #13 | Pending — measured read-only 2026-12-18T16:52Z: `queue_backlog` **breached**, oldest open job `job_EdiaWWJ_3s3c` (`model.extraction`, created 2026-12-11T19:16:49+00:00) 165.60 h old; 50 open jobs (49 `deferred`, 1 `queued`), the deferred ones parked with message "only … MB free, below the 256 MB inference headroom". Because of this the checklist reports `slo_state` `fail` and `engineering_ready: false`, so the gate #13 sign-off is refused until the queue is resolved (`docs/evidence/r11/live_db_readonly_slo.json`) |

## Decisions that are NOT owner gates (engineering proceeds)

- Framework/library choices within the existing repo (Flask panel, SQLite migrations, PySide6 desktop).
- Technical model/provider selection inside the budget after the golden-set evaluation — only material spend/term changes need approval (§28 row 2).
- Test and development with mocks for all connectors.
- Offline implementation of budget enforcement, ledger, job durability, retrieval, legal lifecycle models.

## Ongoing owner hygiene (report, do not act unasked)

- `restore.cmd drill` against live `data\backups` (Phase 9 left this to the owner; the R11 `restore_drill` SLO is `met` within 35 days of a successful drill and `at_risk` within 42 days, so run it at least monthly and before a release).
- Rotate/revoke any provider or platform token via the existing secrets panel when compromised.
- Pending legacy tasks #30 (Instagram pack), #70/#131/#132 (final/golden evaluation), #137 (Phase 1 backlog status), #143–147 (migration doc steps) are reconciled with R1–R11 as each lands; none requires owner action now.

## What the owner should never be asked

Routine framework choices, routine test runs, or permission to read the repository. Do not ask the owner to approve mocked-connector tests.
