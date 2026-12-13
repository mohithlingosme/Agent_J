# API and credential requirements

**Phase 0 deliverable 9 of 13.** Every external service the target product needs,
what it authenticates with, where the secret lives, and what it costs. No secret
was read, printed or copied during the audit. Names and scopes are from vendor
documentation read on 2026-12-13; anything unverified says so.

---

## 1. Principles

1. **No secret in the repo, the executable, a log, a D1 text column, or a
   screenshot.** Secrets live in GitHub Actions secrets, Cloudflare Worker
   secrets, or Windows DPAPI for the local session.
2. **The desktop never holds a platform token.** It holds a short-lived session
   token for the control API.
3. **A credential's absence is a state, not an error to hide.** The existing
   seven-state provider vocabulary is reused.
4. **Least scope.** A token gets the narrowest scopes that make the documented
   call; no admin scope for a publish.
5. **Rotation and revocation are part of setup**, not an afterthought.

## 2. Register

### 2.1 Publishing

| Service | Used for | Auth | Scopes / permission | Stored in | Current state |
|---|---|---|---|---|---|
| **X API v2** | posts, threads, URL posts, media, owned metrics | OAuth 2.0 user context **with PKCE**, bearer token | `tweet.read`, `tweet.write`, `users.read`, `offline.access`, media write (verify current media endpoint) | Actions secret + Worker secret; refresh token encrypted | absent |
| **Buffer** | optional publisher for LinkedIn / Instagram / YouTube | API key from Settings → API, bearer | account's own key | Actions secret | absent; **plan eligibility unverified** |
| **Meta Graph / Instagram** | direct image and carousel publishing | long-lived user or system token | `instagram_basic`, `instagram_content_publish` (names have changed; verify in the Meta app) | Actions secret | adapter exists; token absent; provider manual-required |
| **YouTube Data API v3** | Shorts/video upload, thumbnail, metadata | OAuth 2.0 installed app + refresh token | `youtube.upload`, `youtube.readonly` | `LEXBRIEF_YT_CREDENTIALS` client JSON + DPAPI token file locally; Actions secret in cloud | adapter exists; credential absent |
| **Newsletter provider** | weekly digest, consent, unsubscribe | provider API key | list write, send | Actions secret | provider not chosen |

### 2.2 Measurement and research

| Service | Used for | Auth | Scopes | Stored in | Current state |
|---|---|---|---|---|---|
| **Google Search Console** | clicks, impressions, CTR, position, queries, sitemaps | OAuth 2.0 (or service account if the property permits) | `webmasters.readonly` | same Google credential file; cloud secret | adapter exists; credential absent |
| **Gemini API** | drafting, adaptation, extraction | API key | model invoke | Actions secret; never in the repo | absent |
| **Tavily** | paid search, if used | API key | search | Actions secret | not chosen |
| **Firecrawl** | page extraction, if used | API key | scrape | Actions secret | not chosen |
| **Exa** | optional search | API key | search | Actions secret | not chosen |
| **RSS / primary sites** | free ingestion | none | — | — | exists |

### 2.3 Infrastructure

| Service | Used for | Auth | Permission | Stored in |
|---|---|---|---|---|
| **GitHub** | repo, Actions, dispatch | fine-grained PAT for the cron dispatcher; `GITHUB_TOKEN` inside workflows | `actions:write`, `contents:read` for the dispatcher; workflow token scoped to the job | Worker secret (dispatcher PAT); GitHub-managed token inside Actions |
| **Cloudflare** | Workers, D1, R2, Pages | API token | Workers Scripts:Edit, D1:Edit, R2:Edit, Pages:Edit, zone read for domain verification | GitHub secret + local `.env` for wrangler; never D1 |
| **Domain registrar** | DNS records for Pages | owner login | DNS edit only | owner's password manager; **not** in this system |
| **Desktop session** | calls the control API | signed session token | read/write own data | Windows DPAPI (`CryptProtectData`) |

## 3. Credentials the owner must create (checklist)

| # | Credential | Where | Needed by |
|---|---|---|---|
| 1 | X developer app + OAuth 2.0 client id/secret, callback URL | developer.x.com | Phase 6 |
| 2 | X prepaid credits (manual, amount approved) | X developer console | Phase 6 |
| 3 | Buffer API key **if** the plan exposes one | publish.buffer.com → Settings → API | Phase 6 |
| 4 | Meta app with Instagram content publishing | developers.facebook.com | Phase 6 validation |
| 5 | Google Cloud project with YouTube Data API + OAuth desktop client | console.cloud.google.com | Phase 6 validation |
| 6 | Search Console property verification for `mohithbrief.in` | search.google.com/search-console | Phase 10 |
| 7 | Gemini API key | aistudio.google.com | Phase 5 |
| 8 | GitHub private repo + fine-grained PAT | github.com | Phase 1 |
| 9 | Cloudflare account, API token, Pages project | dash.cloudflare.com | Phase 1/3 |
| 10 | Newsletter provider + API key | provider of choice | Phase 6 |
| 11 | Registrar login for DNS | BigRock (assumed; verify) | Phase 3 launch |

## 4. What was found on disk

- `data\admin\admin.json` holds a PBKDF2-SHA256 hash with 600,000 iterations and
  TOTP state; it was **not** read beyond its schema.
- `data\admin\totp_seen.json` holds the last accepted TOTP counter.
- No platform token, API key or OAuth client file was found in the tree; the
  credential module reports absence rather than a placeholder.
- `.env.example` lists variable **names** only.
- `data\admin\youtube_oauth.json` is not present on this machine.

## 5. Cost summary (measured unit prices)

| Item | Unit price | Source |
|---|---|---|
| X `Post: Create` | $0.015 / request | docs.x.com pricing, 2026-12-13 |
| X `Post: Create` with URL | **$0.200 / request** | same |
| X owned reads | $0.001 / resource | same |
| X other reads | $0.005 / resource, 3 M/cycle cap | same |
| Gemini 2.5 Flash-Lite | $0.10 input / $0.40 output per 1 M tokens | aistudio pricing, 2026-12-13 |
| Gemini 3.1 Flash-Lite | $0.25 / $1.50 | same |
| Gemini 3.5 Flash-Lite | $0.30 / $2.50 | same |
| Buffer | plan-dependent; free tier unverified | developers.buffer.com |
| GitHub Actions | $12 compute/month included on Free; ≈2,000 Linux minutes | docs.github.com, 2026-12-13 |
| Cloudflare Workers | free: 100 k requests/day, 10 ms CPU, 5 crons | developers.cloudflare.com, 2026-12-13 |
| Search Console, RSS | free | vendor docs |
| Newsletter, Tavily, Firecrawl, Exa | plan-dependent; must be read at signup | not verified |

No exchange rate is hardcoded anywhere. The ledger stores the USD amount, the
card's INR amount and the date, so the rupee total is measured, not estimated.

## 6. Rotation and revocation

| Event | Action |
|---|---|
| Token leak suspected | revoke at the provider, rotate the GitHub/Worker secret, redeploy, audit `provider_calls` |
| X app compromise | revoke the app's tokens, regenerate client secret, re-run OAuth |
| Worker token compromise | rotate the bearer, invalidate desktop sessions |
| Owner loses a device | DPAPI token is useless on another Windows account; revoke API sessions |
| Provider plan change | update the catalogue row and the provider switch; never silently fall back |

## 7. Open questions

1. Does Buffer Free issue an API key? If not, LinkedIn stays manual and
   Instagram/YouTube stay direct — no pretending.
2. Which Google identity owns the Search Console property, and is the domain
   verified by DNS TXT or HTML file? TXT requires registrar access.
3. Newsletter: which provider, and does its free tier allow API sending?
4. X: is a business/company identity acceptable, or must it be the personal
   handle? The brief says personal profile.
5. Does the owner accept the free Gemini tier's data-use terms for
   **public-source extraction only**, with paid tier for drafts? If not, all
   generation is paid.