# Existing publishing adapter report

**Phase 0 deliverable 6 of 13.** What the installed `lexbrief\distribute\`
package can actually publish, what it cannot, and what the ledger proves. Read
from source and from the live database on 2026-12-13; nothing was sent.

---

## 1. Package map

| Module | Lines | Responsibility |
|---|---:|---|
| `controls.py` | ~370 | master pause, per-platform opt-in, gate checks |
| `credentials.py` | 1,056 | requirement declarations, presence checks, OAuth token files |
| `http.py` | ~640 | policy-guarded transport, multipart, redaction, call rows |
| `store.py` | ~480 | publication rows, states, duplicate guard, monthly outbound count |
| `ship.py` | 1,660 | orchestration: decide, package, push, verify, settle, hooks |
| `website.py` | ~560 | run the configured deploy command, read the page back |
| `instagram.py` | 1,358 | Graph API container → publish → verify; quota probe |
| `youtube.py` | 1,529 | OAuth loopback, token refresh, resumable upload, thumbnail, metadata |
| `packages.py` | 1,332 | ready-to-post folders for manual channels |
| `pieces.py` | — | per-platform text pieces from a brief |
| `carousel.py` | 1,317 | LinkedIn document-post PDF with invisible text layer |

Eleven modules, matching the supplied audit. The audit's "12 panel routes" for
publishing is now **20+** distribute-related routes in a 66-route panel.

## 2. Channel state (live rows)

| Provider row | Capability | State | Manual-only |
|---|---|---|---|
| `instagram-graph` | publish | `MANUAL_BROWSER_REQUIRED` | yes |
| `linkedin` | publish | `UNSUPPORTED_OR_PAID` | yes |
| `newsletter` | publish | `UNSUPPORTED_OR_PAID` | yes |
| `website-deploy` | publish | `TEMPORARILY_UNAVAILABLE` | no |
| `youtube-upload` | publish | `TEMPORARILY_UNAVAILABLE` | no |

`TEMPORARILY_UNAVAILABLE` here means **no credential or tool present**, not a
provider outage. It is the honest state, and it means "not tested on this
machine", not "works elsewhere".

## 3. Channel detail

### 3.1 Instagram (direct Graph API)

- Real adapter: create media container, poll status, `media_publish`, then
  `verify_publish` reads the object back.
- Requires `LEXBRIEF_IG_ACCESS_TOKEN` and `LEXBRIEF_IG_USER_ID`; the token needs
  `instagram_content_publish`.
- The catalogue marks the provider manual-only because the *route* requires an
  owner-created Meta app and account eligibility; the code can call it, but the
  owner must have configured it.
- Live evidence: 4 `instagram` jobs in `error`, all with the same measured
  cause — free RAM 1,479 MB, below the 1,500 MB load floor. No successful
  platform publish is recorded in `publications`.
- Formats: single image and carousel paths exist. Reels are **not** assumed.

### 3.2 YouTube (direct Data API)

- OAuth 2.0 installed-app flow with a loopback callback (`_open_loopback`),
  token refresh against `oauth2.googleapis.com`, resumable upload, thumbnail,
  title/description/tags, captions hooks.
- Requires a client JSON (`LEXBRIEF_YT_CREDENTIALS`) and writes
  `data\admin\youtube_oauth.json` (gitignored).
- State `TEMPORARILY_UNAVAILABLE`; no credential on this machine, so no upload
  has been proven here.

### 3.3 Website (deploy command)

- Does **not** call a CMS. It runs the owner-configured command
  (`LEXBRIEF_DEPLOY_MODE` = `none` | `git` | `netlify` | `custom`; Cloudflare
  Pages via `wrangler pages deploy {exports}`), then GETs the resulting page to
  verify.
- Deploys **brief export HTML**, not site pages. There is no page model, no
  draft/preview, no revision history, no SEO fields for pages.
- `LEXBRIEF_DEPLOY_MODE=none`; `LEXBRIEF_PUBLIC_BASE_URL` unset.
- Cloudflare's Pages upload is deliberately not reverse-engineered;
  `api.cloudflare.com` was removed from the allow-list on 2026-12-12 for that
  reason.

### 3.4 LinkedIn (manual only, by design)

- A PDF carousel deck with an invisible text layer, a slide manifest and alt
  text; the owner uploads it.
- Policy comment: the Community Management API is limited to registered
  organisations; a personal profile cannot be automated through it.
- No Buffer adapter exists. Buffer's public API documents "Create Scheduled
  Post" and API-key auth, but **which plans may create a key is not documented**
  (developers.buffer.com, read 2026-12-13). This must be checked from the
  owner's own Buffer settings, not assumed.

### 3.5 X / Twitter — **absent**

- No adapter, no host in `PUBLISH_HOSTS`, no credential requirement, no ledger
  rows.
- X API v2 is credit-based pay-per-usage (docs.x.com, read 2026-12-13):
  - `Post: Create` **$0.015 per request**
  - `Post: Create` **with a URL: $0.200 per request**
  - `Posts: Read` $0.005 per resource, capped at 3 M reads per cycle
  - Owned reads $0.001 per resource
  - No recurring free tier; a one-time $20 credit offer requires a saved card.
- At the planned cadence (4–6 text posts plus ~1 thread per week, plus weekly
  link posts), the link variant dominates: 4–5 × $0.20 ≈ $0.80–$1.00 per month
  before text posts. Any estimate that uses only $0.015 is wrong.

## 4. Orchestration and safeguards that already work

| Safeguard | Implementation | Verified |
|---|---|---|
| Master pause | `controls` row `*`; every adapter checks `is_paused` | table + tests |
| Per-channel opt-in | `automatic` per platform; default off | 0 automatic today |
| Duplicate prevention | `UNIQUE (platform, brief_id)` in `publications` | schema |
| Retry protection | attempts counter, `last_attempt_at`, state machine | source |
| Publication verification | `verify_publish` / read-back; `verified` is separate from `state` | source |
| Cost guard | `policy.assert_free` before and after; DB `CHECK = 0` | source + schema |
| Redaction | `http.mask_literals`, `redact`, `redact_url` | source + tests |
| Ledger write | every attempt lands in `publications` / `provider_calls` | source |

These are the parts the new build should reuse, not rewrite.

## 5. Gaps against the master prompt

| Requirement | Gap |
|---|---|
| X OAuth 2.0 PKCE, posts, threads, media, URL posts | all absent |
| X cost ledger with per-endpoint prices | absent; current schema forbids cost |
| Buffer routing for Instagram/LinkedIn/YouTube | absent; direct adapters exist |
| Provider switch with one publisher per channel | absent |
| Parent content ID across variants | absent |
| Website CMS publish (draft → preview → approve → deploy) | absent; deploy of brief exports only |
| Newsletter send | package text only |
| Analytics from X/Instagram/YouTube APIs | only Search Console + offline import |
| Cloud outbox / PC-off publishing | absent |

## 6. Recommended routing (for approval, not implemented)

| Channel | Publisher | Fallback |
|---|---|---|
| Website | Astro on Cloudflare Pages via wrangler; Git is the source of truth | existing export deploy until cutover |
| X | direct X API, OAuth 2.0 user context + PKCE | manual post package |
| Instagram | existing direct Graph adapter | Buffer **only if** the owner's plan exposes a key; never both |
| YouTube | existing direct upload adapter | manual upload pack |
| LinkedIn | Buffer **if** a key exists and the plan permits API posting | carousel + text package |
| Newsletter | provider chosen in Phase 6 (free tier) | export/Markdown |

The rule from the brief is adopted verbatim: **exactly one active publisher per
channel**, recorded in the ledger, with duplicate prevention keyed by parent
content ID and destination.