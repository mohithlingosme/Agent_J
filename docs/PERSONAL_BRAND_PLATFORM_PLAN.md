# Personal brand platform — addendum plan

**Status:** proposal. Nothing in this document has been implemented, no backlog
task has been created, and no credential, website file or live record has been
touched. It exists so the owner can approve or change the shape of the work
before any of it starts.

**Source:** the owner's *MASTER ADDENDUM — X platform + complete personal
website management* (received 13 December 2026). Section numbers below refer to
that document.

**Why it is not in the hourly backlog yet:** that file is read by
`scripts\work.cmd tick`, which claims one task per hour. Writing speculative
phases there would start work automatically; they go in only after the three
decisions in §8 are answered.

---

## 1. What today's evidence says

Everything here was measured on 2026-12-13 between 16:56 and 17:12 IST, from
this machine, read-only.

### 1.1 The website audit the addendum makes mandatory

| Check | Result | How |
|---|---|---|
| DNS | `mohithbrief.in` and `www` both resolve to `66.116.209.249`; NS/MX/TXT answers were not returned by the local resolver, so registrar control could not be verified from here | `nslookup` |
| HTTP homepage | `200 OK`, `Server: Apache`, body is the host's placeholder: *"Error. Page cannot be displayed. Please contact your service provider for more details."* | `curl http://mohithbrief.in/` |
| HTTPS | certificate is `CN=*.bigrock.com` (DigiCert RapidSSL, 2026-10-28 → 2027-05-14). It does not cover the domain, so a browser fails the name check; with verification off the host answers `302 → /404.html` with `X-Robots-Tag: noindex, nofollow` | `openssl s_client`, `curl -k` |
| robots.txt | `User-agent: *` / `Disallow: /` | `curl` |
| sitemap.xml | returns the same 195-byte error page, not XML | `curl` |
| CMS / content | none detectable. No WordPress markers, no generator tag, no article paths — the domain is parked on BigRock hosting, not serving a site | homepage body |

**Consequence:** the addendum's two routes ("existing WordPress" or "existing
custom/static") both assume a site that exists. There is nothing to preserve,
nothing to back up and nothing to migrate; the work starts at *building* the
site. That makes the architecture choice an owner decision, not an audit
finding (§8, question 1). The HTTP-only `/404.html` redirect and the mismatched
certificate also mean search engines currently see nothing useful.

### 1.2 X API — measured, not assumed

The addendum asks for the official API and says to verify its documentation
first. What the official docs say today:

- X API v2 is **credit-based pay-per-usage**, not a monthly free tier
  (`docs.x.com/x-api/getting-started/about-x-api`, read 2026-12-13: "X API v2
  uses pay-per-usage pricing… Purchase credits, deducted per request").
- The pricing page lists `Post: Create` at **$0.015 per request**, `Posts: Read`
  at $0.005 per resource, and owned reads at $0.001 per resource
  (`docs.x.com/x-api/getting-started/pricing`, read 2026-12-13).
- No recurring free allowance is described; the page mentions a one-time
  "$20 in free X API credits" for a first eligible saved card.

**Consequence:** X posting is possible and cheap but **not ₹0**. At the
addendum's cadence (4–6 original posts plus about one thread a week, call it
17–26 post creations a month) the measured rate is roughly **$0.26–$0.39 per
month** before reads. The rupee figure depends on the card's rate at top-up.
This needs a deliberate exception to the current ₹0 policy (§3.1), a spend
registry and a manual top-up step — never automatic recharge.

### 1.3 Buffer — API exists, plan eligibility unverified

The addendum routes Instagram, LinkedIn and YouTube through Buffer Free and
keeps direct X API for X. `developers.buffer.com` documents a public API with
"Create Scheduled Post" and key-based authentication ("Settings → API", bearer
token). The public docs do **not** state which plans may create an API key, and
the authentication guide does not mention plan tiers (both read 2026-12-13).

**Consequence:** whether Buffer Free can publish through the API must be
checked from the owner's own Buffer settings before the routing in Part D is
built. If Free has no API key, the honest fallbacks are the current direct
Instagram/YouTube adapters plus ready-to-post packages, not a claim that Buffer
is doing it.

---

## 2. What the installed build already has

| Addendum area | Already in `C:\LexBrief` | Gap |
|---|---|---|
| Publishing store, ledger, master pause, per-channel opt-in | `distribute/*` (11 modules), 12 panel routes, `publish.cmd` / `distribute.cmd`, approve/reject hooks | — |
| Website deploy | `distribute/website.py` runs the documented Cloudflare Pages direct upload through Wrangler; deploy mode `none` on this machine | no CMS adapter; no site to deploy |
| Instagram | direct Graph API adapter + local card renderer + ready-to-post package | addendum wants Buffer routing; must not double-post |
| YouTube | direct upload adapter (when a credential exists) + ready-to-record pack | same routing question |
| LinkedIn | **no adapter**; policy deliberately excludes it (Community Management APIs are for registered organisations), packs are manual | Buffer is the only plausible route; unverified on Free |
| X | **nothing**: no adapter, no host in the allow-list, no credential slot | entire Part A |
| Website management (Parts B, C, E) | nothing | entire workstream |
| Brand identity record (Part E) | nothing | entire workstream |
| Budget | `policy.py` pins `BUDGET_INR = 0.0`, all twelve flags `False`, allow-listed hosts only; the ₹1,000 module is planned as P06-04 | the X/Buffer exception has to be designed, not flipped |
| Credentials | `distribute/credentials.py` holds platform credentials; DPAPI storage is planned as P06-03 | X OAuth token storage |
| Cloud execution | none. One model call at a time on this laptop; scheduling is a Windows task; the panel is 127.0.0.1 | the addendum's "continues while the local PC is switched off" |
| Desktop surfaces | Flask panel today; PySide6 migration phases 3–10 are planned, 6/62 tasks done | 16-item navigation (Part G) |

---

## 3. Conflicts that need a decision before code

### 3.1 ₹0 versus X credits

The policy module is written so that a cost above zero cannot even be recorded
(`CHECK (cost_inr = 0)`). The addendum keeps a ₹1,000 ceiling, warns at ₹640,
hard-stops at ₹800 and includes X requests in it. That is a real change of
rule, and the honest way is a new, explicit budget path for metered publishing
with its own registry — not editing `policy.py` to look permissive.

Proposal: **inference and generation stay at ₹0**; only *publishing* routes may
be metered, behind a prepaid-credit ledger, a per-request cost table read from a
configurable registry (the addendum forbids hardcoded costs), and the same
warning/hard-stop constants. Nothing auto-recharges.

### 3.2 Local newsroom versus "PC switched off"

Writing and verification run on this laptop's model, one call at a time. That
part cannot move to a cloud without a paid model. What *can* run with the PC
off is the outbox: an approved, scheduled post sent through a platform API by a
small cloud job.

Proposal: split the promise in two — **the laptop writes and approves; a cloud
outbox only sends what is already approved.** The addendum's integrated test 8
("the whole workflow continues while the local PC is switched off") is met for
publishing, not for drafting; the acceptance text should say so.

### 3.3 Direct adapters versus Buffer

The installed build already posts Instagram and uploads YouTube directly.
Routing them through Buffer as well would create two publishers for one post.
Whatever is chosen, one channel has exactly one publisher; the ledger records
which, and a `provider_switch` decides per channel, with duplicate prevention
keyed on the parent content ID.

### 3.4 Navigation

Part G lists 16 top-level destinations; the desktop plan has 25 workspaces.
Proposal: the 16 are the sidebar; the 25 remain the screens behind them. The
mapping table is in §5.

---

## 4. Proposed workstreams

Each task is sized to finish in one sitting and names the evidence it must
leave. IDs continue the existing P-numbers; none is written to the backlog
until §8 is answered.

### Phase 11 — Brand identity and X (Parts A, E)

- B11-01 — **Brand record and facts register.** One versioned record (name,
  tagline, biography, professional facts, project records, pillars, audience,
  tone, restricted topics, social links, website metadata), owner-approved
  before use, every change versioned and audit-logged. No invented biography:
  empty fields stay empty and render as "not provided". *Evidence:* schema, a
  test that refuses a fact with no source field, an audit row per change.
- B11-02 — **Metered-publishing budget path.** Prepaid-credit ledger, pricing
  registry (endpoint, unit, price, date read), warning/hard-stop constants,
  manual top-up recording. Inference remains ₹0. *Evidence:* tests for
  warn/stop/refuse, a refusal message naming the remaining balance.
- B11-03 — **X OAuth and identity.** OAuth 2.0 user context with PKCE, token
  stored through the credential layer (DPAPI), identity check that stores the
  handle and user ID. *Evidence:* a real sign-in, a stored token that never
  appears in logs, revoke-and-retry test.
- B11-04 — **X adapter: posts, threads, media.** Post creation, thread chains,
  link posts, media upload where still supported, post URL and ID stored,
  duplicate and retry protection, rate-limit back-off. *Evidence:* one real
  original post and one thread in the owner's account, URLs in the ledger.
- B11-05 — **X costs and metrics.** Per-request cost rows (endpoint, unit,
  date), owned-post metrics when the plan permits reads, honest "not exposed"
  where it does not. *Evidence:* a measured month-to-date total that matches a
  manual recount.
- B11-06 — **X Studio surface.** Compose (short post, thread editor, link
  preview), schedule, queue, sent list with URLs, cost meter, account state.
  *Evidence:* the parity test — every press equals its CLI call.

### Phase 12 — Website (Part B)

- B12-01 — **Architecture decision record + backup discipline.** One page
  stating the chosen route, why, cost, rollback and what proves it; a full
  export of every produced file before the first deploy. *Evidence:* the ADR
  and a restorable archive.
- B12-02 — **Site skeleton** (Home, About, Articles, Legal briefings,
  Projects, Research, Newsletter, Contact) with the CMS-neutral content model
  from Part B; no invented credentials or achievements. *Evidence:* every page
  renders locally with its content source named.
- B12-03 — **CMS adapter interface.** One interface with two implementations
  as routes appear (WordPress REST, static/MDX + git). Draft, preview, publish,
  update, unpublish, archive, revisions. *Evidence:* the same contract test
  passes for both, and a publish writes an audit row.
- B12-04 — **Deploy pipeline.** Preview deployment, owner approval, production
  deployment, rollback — via the existing Wrangler path if Pages is chosen.
  *Evidence:* one preview URL, one approved production deploy, one rollback.
- B12-05 — **SEO and Search Console.** Metadata, schema, sitemap, robots,
  redirects, broken links, duplicate metadata; Search Console read-only
  queries with the existing free adapter. *Evidence:* measured checks with
  timestamps; indexing never claimed, only asked for.
- B12-06 — **Website analytics and technical health.** Authorised provider
  only; scheduled status/TLS/uptime/link/alt-text/perf checks reported as
  measured values. *Evidence:* a run's report with times and values.
- B12-07 — **Newsletter and contact.** Consent, double opt-in, unsubscribe,
  spam protection, submissions stored only as permitted. *Evidence:* a test
  subscription through the whole cycle, then deletion.

### Phase 13 — Unified distribution (Parts C, D)

- B13-01 — **Parent content ID** across website article, LinkedIn, X, thread,
  Instagram, YouTube, newsletter; canonical URL preserved; variations are
  adaptations, never the same text everywhere. *Evidence:* one topic produces
  seven artefacts sharing one ID.
- B13-02 — **Provider switch per channel** (Buffer or direct), duplicate
  prevention, single-publisher rule. *Evidence:* a test that refuses a second
  publisher for the same post.
- B13-03 — **Publishing calendar** with approval gates for the sensitive list
  (homepage, biography, domain, DNS, theme, navigation, plugins, destructive
  actions, migration, branding). *Evidence:* a blocked action and its audit
  row.

### Phase 14 — Cloud outbox (Part D's "PC off")

- B14-01 — **Outbox design** (what leaves the laptop, what never does), signed
  payloads, credential scopes limited to publishing. Owner approval first.
- B14-02 — **A scheduled sender** (GitHub Actions cron or Cloudflare cron;
  free tier only) that sends approved items and writes results back for the
  ledger. *Evidence:* one post sent with the laptop asleep, URL stored.
- B14-03 — **Failure and revocation** drills. *Evidence:* a revoked token
  stops the outbox and reports it.

### Phase 15 — Desktop surfaces and nav (Part G)

- B15-01 — Map the 16 destinations onto the 25 workspaces and the new screens
  (Brand Studio, Website Management, X Studio, Publishing Calendar).
- B15-02 — Build the new screens as native workspaces per the existing PySide6
  rules (controllers call services; no WebEngine; every press has a parity
  test).
- B15-03 — Update the acceptance matrix (Part H) and the runbook.

---

## 5. Navigation mapping (Part G → existing workspaces)

| Part G destination | Existing workspace(s) | Status |
|---|---|---|
| 1 Autopilot Control | 1 Central Control Room, 20 Job Queue, 15 Content Calendar | calendar is new |
| 2 Brand Studio | — | new (B11-01) |
| 3 News Intelligence | 2 Source Intelligence, 3 News Intelligence | exists |
| 4 Research and Evidence | 4 Research, 5 Evidence | research is partial |
| 5 Editorial Studio | 6 Editorial Studio, 7 Editorial Memory | exists |
| 6 Website Management | — | new (Phase 12) |
| 7 SEO and Search Console | 8 SEO Studio, 16 Analytics | exists |
| 8 LinkedIn Studio | 13 Social Media Studio | packs only; adapter new |
| 9 Instagram Studio | 13 Social Media Studio | exists (direct) |
| 10 YouTube Studio | 12 Video, 13 Social | exists |
| 11 X Studio | — | new (Phase 11) |
| 12 Publishing Calendar | 15 Content Calendar | new |
| 13 Media and Video Studio | 9, 10, 12, 18 | exists (+2 new studios) |
| 14 Analytics | 16 Analytics | exists |
| 15 API and Cost Management | 21 Providers, 25 Cost and Resource | partial |
| 16 Security and System Health | 23 Security, 24 Backup | exists |

---

## 6. Budget, using measured numbers

| Item | Basis | Expected monthly |
|---|---|---|
| X post creation | $0.015 × 17–26 requests | $0.26–$0.39 |
| X reads (owned) | $0.001/resource, capped by the same hard stop | small; "not exposed" where the plan forbids |
| Website hosting | Cloudflare Pages free tier if that route is chosen; BigRock hosting fee otherwise | ₹0 or the current host's fee, inside the ₹500 ceiling |
| Buffer | Free plan, if its API is usable from the account | ₹0 |
| Inference | local Ollama | ₹0 |
| Ceiling | ₹1,000/month, warning ₹640, hard stop ₹800, ₹200 reserve protected | unchanged |

One-time: $20 of X credits requires a saved card; whether that offer applies is
X's decision at the time. No automatic recharge, no auto-upgrade, no paid theme
or plugin without approval.

---

## 7. Approval gates carried over verbatim

Homepage, biography, domain, DNS, theme, navigation restructuring, plugin
installation, destructive page actions, migration, major branding changes — AI
may suggest, never apply. Code deployments need a preview first. Credentials
never enter the source tree, logs or Git.

---

## 8. Three decisions needed

1. **Website route** — static site on Cloudflare Pages (fits the existing
   Wrangler deploy and the ₹500 ceiling), WordPress on the current BigRock
   hosting, or decide after a design brief.
2. **X route** — direct X API with prepaid credits (measured above), Buffer for
   X as well if the owner's Buffer plan exposes an API key, or defer X.
3. **PC-off promise** — accept a cloud outbox for publishing only, keep the
   laptop-on rule for now, or defer the question.

Until these are answered, the work that is unambiguously safe is B11-01 (brand
record) and B12-01/B12-02 (architecture record and site skeleton with no
deploy) — both produce reviewable files and touch no external account.
