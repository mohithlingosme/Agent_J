# Cloud migration architecture

**Phase 0 deliverable 7 of 13.** A proposed target and a migration path. It is
not implemented; it is the design the owner is asked to approve before Phase 1.
Prices and free-tier values are dated where they were read, and anything not
verified says so.

---

## 1. Forces on the design

1. **PC-off autonomy.** The editorial loop must run with the laptop shut. That
   rules out the current Windows Task Scheduler + local Flask design.
2. **₹1,500/month total ceiling** (₹1,000 AI/API, ₹500 hosting), with ₹200
   protected reserve, ₹640 warning and ₹800 hard stop for AI/API.
3. **8 GB laptop** is the control surface, not the compute. It must stay light.
4. **8–10 ms CPU per Worker request** and 128 MB per isolate. Cloudflare Workers
   cannot run the Python editorial pipeline; they can serve API and job control.
5. **No invented capability.** Every provider must be evidenced, and a paid
   fallback must be impossible rather than merely discouraged.
6. **One publisher per channel**, duplicate-proof by parent content ID.
7. **The owner's facts are not generated.** Brand data is stored and read, never
   invented.

## 2. Target topology

```
                 ┌────────────────────────────────────────────┐
                 │ PySide6 desktop (owner's laptop)           │
                 │  - live status via HTTPS API               │
                 │  - offline read-only cache (SQLite)        │
                 │  - approvals, edits, pause switches        │
                 └───────────────┬────────────────────────────┘
                                 │ HTTPS + signed session
                 ┌───────────────▼────────────────────────────┐
                 │ Cloudflare Worker: control API             │
                 │  auth, jobs, approvals, status, read-only  │
                 │  analytics; no editorial compute           │
                 └───────┬───────────────────────┬────────────┘
                         │                       │
        ┌────────────────▼──────┐      ┌─────────▼──────────────┐
        │ Cloudflare D1         │      │ Cloudflare R2          │
        │ canonical records:    │      │ media, renders,        │
        │ brand, content, jobs, │      │ snapshots, exports     │
        │ evidence, ledger      │      └────────────────────────┘
        └────────────────▲──────┘
                         │ service token
        ┌────────────────┴────────────────────────────────────┐
        │ GitHub Actions (private repo, scheduled + dispatch) │
        │  research → verify → write → adapt → render →       │
        │  queue publishing; Python 3.11; one job at a time   │
        └───────┬──────────────────────┬──────────────────────┘
                │                      │
     ┌──────────▼─────────┐   ┌────────▼─────────────────────┐
     │ Gemini API         │   │ Platform APIs / Buffer       │
     │ Flash-Lite + image │   │ X, Meta, YouTube, LinkedIn   │
     └────────────────────┘   └──────────────────────────────┘

        Website: Astro in the same repo → Cloudflare Pages
        (preview per branch, production only after approval)
```

## 3. Why each component

| Component | Role | Why not the alternative |
|---|---|---|
| **GitHub private repo** | source of truth, review, rollback | there is no VCS today; cloud changes otherwise unprovable |
| **GitHub Actions** | heavy Python: research, drafting, validation, rendering, publishing prep | Workers have 10 ms CPU and no Python; a VPS costs money |
| **Cloudflare Worker** | authenticated API, job leases, status, approvals, config | one always-on endpoint without a server bill |
| **D1** | canonical structured store | SQLite semantics, same SQL family as today's schema |
| **R2** | media and snapshots | no egress fee; D1 is for rows, not blobs |
| **Cloudflare Pages** | the website | existing wrangler path; preview and rollback built in |
| **Cloudflare cron trigger** | 15-minute catch-up tick that dispatches due GitHub jobs | GitHub schedules alone can be delayed or dropped |
| **GitHub schedule** | primary daily/periodic workflow | free minutes are sufficient for this workload |

## 4. Job engine

The single most important piece. Requirements from the brief: persistent state,
catch-up, idempotency, retry, monitoring, failure reporting.

### 4.1 Model

`cloud_jobs` row: `job_id`, `kind`, `parent_id`, `due_at`, `state`
(`queued|leased|running|done|failed|dead`), `attempts`, `lease_until`,
`idempotency_key`, `payload_json`, `result_json`, `error`, timestamps.

1. A cron tick (Cloudflare Worker, every 15 min) asks D1 for due jobs.
2. For each due job it calls GitHub's `workflow_dispatch` with the job id,
   using a fine-grained token with only `actions:write` on this repo.
3. The workflow claims the job with a **lease** (compare-and-set on `state` and
   `lease_until`), runs it, writes the result, and releases the lease.
4. If the workflow never starts (GitHub delay or drop), the job stays `queued`
   and the next tick dispatches it again. A job that is `leased` past
   `lease_until` is reclaimed, with `attempts += 1`.
5. After N attempts it becomes `dead` and raises an owner notification. It is
   never silently dropped.

### 4.2 Idempotency

Every external write carries a key: `parent_id + channel + variant + revision`.
X create, Instagram publish, YouTube upload and website deploy all check D1 for
an existing `publications` row with the same key before sending. A retry after a
timeout reads the platform first (owned reads for X; media object for
Instagram; video id for YouTube) rather than posting again.

### 4.3 What stays on the laptop

- The owner's approvals and edits (the desktop writes to the API).
- Read-only cached copies for offline viewing.
- Local rendering only when a preview is explicitly requested and the tools are
  present. Normal production rendering happens in Actions.

## 5. Data ownership and migration

1. **D1 becomes canonical** once Phase 1 is accepted. The local SQLite file is a
   read-only cache plus the historical archive.
2. One-way export first: `sqlite3 .backup` → JSONL per table → D1 import, with
   row counts and checksum per table. No dual-write during migration.
3. Historical rows keep `cost_inr = 0`; the new `cost_ledger` is additive.
4. Every media asset is copied to R2 with its SHA-256; the local file remains
   until the first verified restore from R2.
5. Schema changes run as numbered SQL files (`0001_init.sql`, …) applied by a
   migration job, with a snapshot before each.

## 6. AI layer

| Item | Decision |
|---|---|
| Primary | Gemini Flash-Lite class, chosen from a registry rather than hardcoded |
| Verified prices (2026-12-13) | 2.5 Flash-Lite: $0.10 in / $0.40 out per 1 M tokens; 3.1: $0.25/$1.50; 3.5: $0.30/$2.50; all list a free tier |
| Free-tier caveat | the brief forbids sending confidential unpublished material to a free-tier endpoint; free tier is acceptable only for public-source extraction, not for drafts |
| Registry | `provider, model, endpoint, unit, price, currency, read_date`; a model change is data, not a code edit |
| Guard | the editorial workflow calls a gateway that refuses when the model is not in the registry or the budget is at the hard stop |
| Evaluation | the 10-case golden set runs before a model is promoted; a regression blocks the switch |
| Fallback | local Ollama remains available **only** as an explicitly chosen development fallback; it is not required in production |

## 7. Research providers

- Keep the existing RSS/Atom and primary-site scrapers.
- Tavily, Firecrawl and Exa are optional; each needs a declared price and a
  monthly cap inside ₹100. Free-tier limits must be read from the provider at
  setup time, not assumed.
- Cache by canonical URL and content hash; never pay twice for the same page.
- No circumvention of paywalls or access controls.

## 8. Website

- Astro + Markdown/MDX in the same private repo, built by Actions or Pages.
- Cloudflare Pages project `mohithbrief`; preview URL per pull request.
- Production deploy only after owner approval; rollback = redeploy the previous
  commit (Pages keeps deployments).
- The custom domain is attached only after DNS approval. Certificate and
  redirects are verified after attach.
- The existing `distribute\website.py` export deploy is retired as the primary
  route once the Astro deploy passes the same read-back test.

## 9. Security

| Concern | Control |
|---|---|
| Repo | private; branch protection on `main`; no force-push |
| Actions secrets | encrypted repo/environment secrets; scoped per environment |
| Worker | bearer token + HMAC-signed desktop requests; rate limit; no secret in responses |
| Platform tokens | X/Meta/Google OAuth tokens in Actions secrets and Worker secrets, never in D1 plaintext |
| Desktop | no credentials in the executable; DPAPI for the local session token |
| Audit | every write to D1 via the API carries actor, timestamp, request id |
| Redaction | logs scrub known secret shapes before write |
| Revocation | one command revokes the Worker token and the platform token; jobs fail closed |

## 10. Free-tier facts verified today

| Service | Limit | Source |
|---|---|---|
| Cloudflare Workers Free | 100,000 requests/day; 10 ms CPU per request and per cron; 5 cron triggers; 128 MB per isolate; 50 subrequests | developers.cloudflare.com/workers/platform/limits/, read 2026-12-13 |
| GitHub Free (private) | $12 USD compute/month ≈ 2,000 Linux minutes at $0.006/min; 500 MB artifacts, 10 GB cache; usage blocked without a payment method once exhausted | docs.github.com billing, read 2026-12-13 |
| X API | no recurring free tier; Post: Create $0.015, with URL $0.200; credits prepaid | docs.x.com pricing, read 2026-12-13 |
| Gemini | Flash-Lite free tier listed; paid rates per §6 | aistudio.google.com/docs/pricing, read 2026-12-13 |
| Buffer | public API documented; plan eligibility for API key **not documented** | developers.buffer.com, read 2026-12-13 |
| D1 / R2 / Pages | limits not verified in this pass | must be read at account setup |

**Not enough free GitHub minutes?** At approximately 4 scheduled runs a day of
5–10 minutes each, monthly use is 600–1,200 minutes, inside 2,000. A render-heavy
week could approach the cap; the job engine must measure minutes and warn.

## 11. Delivery sequence

| Phase | Outcome | Acceptance evidence |
|---|---|---|
| 0 | this audit | 13 documents, no writes |
| 1 | repo, CI, D1, Worker skeleton, job engine | a due job runs from cron with the laptop off |
| 2 | brand record and facts registry | owner-approved record; empty fields stay empty |
| 3 | Astro skeleton, preview | preview URL, no production |
| 4 | research + evidence in the cloud | dossier from real sources, claims traceable |
| 5 | Gemini content production + budget v2 | golden-set score; hard-stop refusal |
| 6 | Instagram/YouTube validation; LinkedIn/X | one real post each, URLs in ledger |
| 7 | unified distribution + calendar | one parent ID → seven artefacts |
| 8 | creative/video in Actions | render job completes and stores in R2 |
| 9 | PySide6 app | launches without browser; live status; offline cache |
| 10 | SEO, Search Console, analytics, learning | measured provider data only |
| 11 | autopilot reliability + release | 20 acceptance criteria with evidence |

## 12. Open architecture questions (owner input)

1. Domain registrar and DNS control: who holds the BigRock login, and is the
   domain paid up? Nothing can be attached without it.
2. Buffer plan: does the owner's account expose an API key? If not, LinkedIn is
   manual and Instagram/YouTube stay direct.
3. Newsletter provider: free-tier choice (e.g. Buttondown/Listmonk/Substack)
   with consent and unsubscribe; none is assumed.
4. Image generation: local templates at ₹0 first; a paid image model only inside
   the ₹150 allocation.
5. Whether historical content is imported into D1 or stays as a read-only
   archive. Recommendation: archive only; new content starts in D1.