# Risks and rollback plan

**Phase 0 deliverable 13 of 13.** A risk register and a per-phase rollback
design, written before any code exists so that the answer to "how do we undo
this" is decided while it is still cheap. Every likelihood and impact judgement
is ours; every measured fact is dated and traceable to `PROJECT_BASELINE.md`,
`WEBSITE_AUDIT.md`, `COST_FORECAST.md` or `API_AND_CREDENTIAL_REQUIREMENTS.md`.

**Severity:** Likelihood and impact are L / M / H. A row is reviewed weekly
during Phases 1–7 and monthly afterwards.

---

## 1. Risk register

### 1.1 Platform and vendor

| ID | Risk | L | I | Early signal | Mitigation | If it happens | Phase |
|---|---|---|---|---|---|---|---|
| R-01 | **GitHub scheduled workflows are delayed or dropped.** Documented behaviour; the schedule is not a guarantee. | H | M | A run missing from the expected window | Cloudflare cron dispatches `workflow_dispatch`; leases, catch-up, idempotency; alert when a window has no run | Manual dispatch; the catch-up run completes the work once | P1-06, P1-07 |
| R-02 | **Free-tier limits change or are exhausted.** GitHub ≈2,000 Linux minutes from $12 compute; Workers 100 k req/day and 10 ms CPU; D1/R2 quotas read at setup; the Gemini free tier can change its terms. | M | H | Usage meter near a limit; a 429/402 from a vendor | Meters with 80 % warnings; heavy work on Actions, not Workers; no essential function depends on a paid tier | Pause non-essential jobs; deterministic local work continues; owner decides on the ₹500 hosting ceiling | P1-03, P1-07 |
| R-03 | **Budget breach through a retry loop, a read loop or a forgotten paid provider.** The forecast's own conclusion: totals are low, unmeasured usage is the danger. | M | H | Ledger climbing without new content; a single parent with many calls | Every metered call writes a row; per-workflow caps; ₹640 warning, ₹800 hard stop; no auto top-up; X create variants priced separately | Hard stop; queue preserved; owner reviews the ledger before resuming | P5-02 |
| R-04 | **X pricing changes, or the URL-post premium is understated.** Measured 2026-12-13: $0.015 text, **$0.200 with URL**, $0.001 owned reads. A single $0.015 rate understates a link post ≈13×. | H | M | A ledger row that does not match the X console | Dated price registry; two create variants; cap URL posts at two a month; re-read the pricing page monthly | Text-only posts plus a pinned link; re-budget with the owner | P6-06 |
| R-05 | **Buffer Free exposes no API key.** Public docs describe the API but not plan eligibility. | M | M | Settings → API has no key | Probe first (`P6-03`) before building the adapter; keep the manual package path | Run direct adapters where they exist; LinkedIn stays a ready-to-publish package and is recorded as unavailable; no pretence | P6-03 |
| R-06 | **Instagram Creator eligibility or Meta app review blocks publishing.** | M | H | The API returns a permission or account-type error | Test the real account before building (`P6-01`); keep the existing adapter; record unsupported formats honestly | Manual pack; the channel is marked unavailable until resolved | P6-01 |
| R-07 | **YouTube OAuth, audit or quota blocks uploads.** Default quota and audit requirements were not verified from this machine. | M | M | 403 quotaExceeded or an unverified-app warning | Test the real channel; read the quota from the console after the first upload; upload as unlisted first if the owner prefers | Manual upload pack; the ledger records what was not attempted | P6-02 |
| R-08 | **X OAuth token loss or expiry.** | M | M | 401 on a scheduled send | Refresh token in DPAPI; re-auth flow; queue survives auth failure | Re-authorise; queued items send when the token returns | P6-05 |
| R-09 | **Google OAuth refresh token expiry.** Apps in testing mode are known to expire refresh tokens; the publishing status of this project's app is an owner decision. | M | M | Weekly re-auth prompts | Publish/verify the app, or accept a scheduled re-auth; record which | Re-authorise; the outbox pauses rather than retrying forever | P3-05, P10-01 |
| R-10 | **Credential leak into Git, logs or the UI.** | L | H | A secret-scan hit; a token-shaped string in a log | Secret scan in CI; never print tokens; DPAPI/Credential Manager; redaction in evidence; credentials outside the source tree | Revoke and rotate within the hour; audit access; tell the owner; record the incident | P1-02, P6-05 |

### 1.2 Data, versioning and recovery

| ID | Risk | L | I | Early signal | Mitigation | If it happens | Phase |
|---|---|---|---|---|---|---|---|
| R-11 | **No version control today.** `git status` exits 128. The only dated copy is the P01-01 archive, on the same disk. | H | H | — (already true) | `P1-01` creates a private repo and commits the current tree before any change | Restore from the P01-01 archive; accept the loss of changes since it was taken | P1-01 |
| R-12 | **Backups on the same disk.** 543 MiB of automatic copies sit in `data\backups\`. | M | H | Disk error, ransomware, theft | Off-disk encrypted backup plus a verified restore drill (`P3-06` pattern reused) | Restore from off-disk; the local copies are a convenience, not a backup | P1-02 |
| R-13 | **Data loss during the D1 migration or a bad schema change.** Seven live tables carry `CHECK (cost_inr = 0)`; changing that requires a table rebuild. | M | H | Row counts differ after migrate; a failed constraint | JSONL export before migrate; idempotent, versioned migrations; no dual-write; scratch-database restore test | Restore the previous snapshot; the old schema remains readable by the old code | P1-04 |
| R-14 | **Local SQLite corruption or a half-written WAL.** | L | H | Integrity check fails | WAL already; integrity check before and after migrations; export | Restore from the newest verified copy; re-run the ingest if needed | P1-04 |

### 1.3 Website and domain

| ID | Risk | L | I | Early signal | Mitigation | If it happens | Phase |
|---|---|---|---|---|---|---|---|
| R-15 | **A DNS or registrar mistake takes the domain down.** Measured: A → 66.116.209.249; NS/MX/TXT were not visible from this resolver, so registrar control is unverified. | L | H | The site stops resolving; mail stops | Record every current value before any change; owner approval gate; one change at a time; a written revert table | Restore the recorded values at the registrar; no second change until resolution is verified | P3-05 |
| R-16 | **TLS or SEO damage from the parked state.** Already true: certificate `CN=*.bigrock.com`, robots `Disallow: /`, sitemap is HTML, HTTPS redirects to a `noindex` 404. | H | M | Search Console sees nothing | Launch with a valid certificate, robots allow, XML sitemap, canonicals, schema; ask for indexing, never claim it | Revert the deploy; robots and noindex are reversible within a crawl cycle | P3-05, P10-02 |
| R-17 | **The new site invents credentials or achievements.** | M | H | A sentence on About that is not in the facts register | Facts register with a source field; About page generated only from approved rows; empty fields render "not provided" | Unpublish the page; correct the fact; version the change | P2-01, P3-02 |

### 1.4 Editorial, legal and product

| ID | Risk | L | I | Early signal | Mitigation | If it happens | Phase |
|---|---|---|---|---|---|---|---|
| R-18 | **Legal or editorial harm**: defamation, contempt or sub judice comment, SEBI/RBI-sensitive claims, copyright in quoted material. | M | H | A draft names a person or a live matter without a primary source | Evidence gate; sensitive-content human review; quotations carry a source and a date; no legal advice framing | Unpublish or retract; record why; the owner decides the wording | P4-04, P5-05 |
| R-19 | **AI-invented citations or quotations.** | M | H | A cited URL 404s or does not contain the extract | Verification gate; the model cannot certify its own claim; adversarial test (`E1`); extracts stored, not paraphrases | Block the draft; mark the claim unsupported; re-research | P4-03, P5-04 |
| R-20 | **Model quality regression or deprecation.** The local model is pinned to `deepseek-r1:latest`; cloud models change. | M | M | Golden-set score drops; a 404 for the model | Model registry with dated entries; golden-set evaluation before switching; pin versions | Switch back to the previous model in the registry | P5-01, P5-04 |
| R-21 | **Autopilot overreach or approval fatigue.** | M | H | The owner approves without reading; sensitive items slip through | Exception-based approvals; a named sensitive list; a daily digest; master pause always available | Switch to manual approval for the affected channel; review the last week's posts | P7-03 |
| R-22 | **Duplicate public posts through retries.** | M | H | Two posts with the same text close together | Idempotency key parent + destination; ledger check before send; one publisher per channel; injected-timeout test (`18`) | Pause the channel; reconcile the ledger; delete the duplicate where the platform allows; record it | P6-08 |
| R-23 | **Owner absence or a long laptop-off period.** | M | M | Jobs older than the catch-up window | Queue preserved; catch-up cap; stale-claim reconciliation (the pattern already exists in `work.py`) | The next tick reconciles; nothing is sent twice | P1-06 |
| R-24 | **Host saturation on 8 GB.** Measured: 4 Instagram job errors at 1,479 MB free RAM. | M | M | RAM floor messages | Heavy work moves to the cloud; local concurrency stays 1; the RAM floor stays | Defer, as today, with a named cause | P1-08, P9-03 |
| R-25 | **Desktop migration breaks what the Flask panel does.** PySide6 is absent; the panel has 66 routes. | M | M | A parity test fails; a route has no service behind it | Extract services first (`P9-01`); keep the panel until parity; no WebEngine | Ship the Flask panel; fix the workspace later | P9-01 |
| R-26 | **Vendor terms change** (X automation rules, Meta platform terms, LinkedIn restrictions). | M | M | A policy email or a documentation change | Re-read the terms at each phase gate; keep a manual fallback per channel | Stop the channel; keep the manual path; record the change | all channel phases |

---

## 2. Rollback per phase

The rule in every row: **the local LexBrief keeps working while the cloud is
built**, because nothing in Phase 1 couples the two. A cloud failure is not a
local outage.

| Phase | What changes | Rollback | Data consequence | Owner step |
|---|---|---|---|---|
| 1 Cloud foundation | Private repo, CI, cloud accounts, schema v6, Worker API, job engine | Stop the workflows; delete the Worker and the D1 database; the local app is untouched and still runs | Cloud rows are lost; the local database is unchanged because export is one-way | None after the fact; account deletion optional |
| 2 Brand | Brand record, facts workflow, visual tokens | Point the active version at the previous record; versions are immutable | None; every change is a new version | Approve the revert |
| 3 Website | Astro skeleton, preview, then production | Delete previews freely; production rolls back to the recorded previous deployment; DNS reverts to the recorded table | Content lives in Git; no article is lost | Approve DNS and production changes |
| 4 Research | Ingestion and dossiers in Actions | Disable the ingestion workflow; the local ingestion path still exists until cutover | Cloud dossiers remain readable | None |
| 5 Content | Gemini adapter, budget v2, drafting | Switch the model registry back; stop paid generation; the ₹800 stop is automatic | Drafts are rows; nothing is published by this phase | Decide whether to resume |
| 6 Channels | Instagram/YouTube validation, Buffer, X | Provider switch back to the previous publisher; revoke the new tokens; fall back to packages | Publications stay as records with their URLs | Revoke tokens in the vendor console |
| 7 Distribution | Parent IDs, calendar, gates | Pause the calendar; no scheduling runs | Nothing destructive; queued items wait | Approve resuming |
| 8 Media | Rendering in Actions, templates | Turn the render workflows off; local templates still work | R2 objects remain; they cost storage only | None |
| 9 Desktop | PySide6 shell and screens | Keep and ship the Flask panel; uninstall the app | None; the API is the same | Choose which UI to use |
| 10 SEO/analytics | Search Console reads, reports, learning | Analytics is read-only; stop the schedule; reports are disposable | None | None |
| 11 Release | Soak, drills, release tag | Pause the schedule; the previous tag is the known-good state | Jobs wait; nothing is deleted | Decide the next step |

---

## 3. Stop rules

Automatic (the system acts without asking, then tells the owner):

1. **₹800 AI/API in a month**: all metered calls refuse; zero-cost work
   continues; the owner is notified with the remaining balance.
2. **₹640**: a warning is written and shown; spending continues.
3. **A credential appears in a log, a commit or a screenshot**: the workflow
   fails closed, the token is treated as compromised, and the owner is told to
   revoke it.
4. **A duplicate send is detected**: that channel pauses; the ledger is
   reconciled before it resumes.
5. **A test suite is red on the main branch**: no deploy, cloud or website.
6. **A scheduled window has no run**: an alert is raised; the next tick
   catches up.

Human (the owner decides):

7. Any DNS, registrar, certification or nameserver change.
8. Any purchase: X credits, a Buffer plan, a newsletter plan, hosting, a paid
   theme or plugin.
9. Any change to the sensitive list: homepage, biography, branding, navigation,
   domain, migration.
10. Retracting or deleting a published item.
11. Raising the budget above ₹800, which is owner-only up to ₹1,000.

---

## 4. Incident runbook (short form)

1. **Detect**: alert, failed run, owner report, or a console discrepancy.
2. **Contain**: pause the affected channel or workflow; do not delete evidence.
3. **Protect**: if credentials are involved, revoke first and investigate after.
4. **Tell the owner** with the time, the affected channel, what was sent and
   what was not.
5. **Fix and verify** on a copy or a preview, never straight to production.
6. **Record** the incident, the cause, the fix and the artefact in the log.
7. **Re-run the relevant acceptance rows** before resuming.

---

## 5. What Phase 0 itself changed

Nothing. For the record:

- The project, database, website, DNS and every external account were read-only.
- The database was opened read-only; no row was written.
- `scripts\work.cmd tick` was not run; the backlog was not edited.
- The open claim `P02-01` remains as it was.
- Every file created is under `docs\phase0\` (13 documents); no source file was
  modified.
- The only network calls were GET requests and DNS-over-HTTPS lookups.

---

## 6. Residual risks the owner is accepting by proceeding

These cannot be eliminated by design; they can only be watched:

1. **Free tiers are not contracts.** GitHub, Cloudflare and Gemini can change
   limits. The architecture degrades to "no cloud" rather than "unexpected bill",
   but it can stop working.
2. **X is metered and its prices are set by X.** The ledger bounds the damage;
   it cannot prevent a price change.
3. **Buffer Free may not do LinkedIn.** The honest fallback is a manual package.
4. **Registrar control is unverified from this machine.** The owner must confirm
   access before Phase 3.
5. **The 8 GB host remains a constraint** for anything left local.
6. **There is no history before today.** The first commit is the baseline; older
   states exist only in the P01-01 archive.
7. **Editorial judgement remains human.** The system can refuse to publish; it
   cannot guarantee that an approved claim is legally safe.

## 7. Review cadence

| When | What is reviewed |
|---|---|
| Each phase gate | This register; the vendor terms; the price registry; the acceptance rows for that phase |
| Weekly during Phases 1–7 | Budget ledger vs consoles; failed runs; open incidents |
| Monthly after launch | Free-tier usage; X price page; credential ages; restore drill; backup off-disk |
| At release | The full `ACCEPTANCE_TEST_MATRIX.md`, re-run, not copied forward |