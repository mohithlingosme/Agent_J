# Cost forecast

**Phase 0 deliverable 10 of 13.** A forecast built from measured unit prices and
the owner's stated cadence. It is deliberately conservative and shows the
arithmetic so it can be corrected.

**Currency rule:** every price below is the vendor's own USD figure, read on
2026-12-13. No rupee rate is stored in code or assumed in the ledger. The INR
examples use ₹84 and ₹88 per USD **only to show scale**; the real figure is
whatever the card charged, recorded per top-up.

---

## 1. The envelope (owner-fixed)

| Bucket | Monthly ceiling |
|---|---|
| AI/API total | **₹1,000** |
| — text and reasoning | ₹400 |
| — image generation | ₹150 |
| — paid research/search | ₹100 |
| — X API | ₹100 |
| — experiments | ₹50 |
| — protected reserve | ₹200 (inside the ₹1,000, not spendable by automation) |
| Hosting/infrastructure | **₹500** |
| Warning | ₹640 AI/API |
| Hard stop | ₹800 AI/API |
| Total planned | ₹1,500 |

The reserve is protected: automation may spend only up to ₹800. The ₹800–₹1,000
band is owner-only and requires an explicit manual decision.

## 2. Measured unit prices

| Item | Price | Source |
|---|---|---|
| X Post: Create (text) | $0.015 / request | docs.x.com pricing, 2026-12-13 |
| X Post: Create **with URL** | $0.200 / request | same |
| X owned reads | $0.001 / resource | same |
| X general reads | $0.005 / resource | same |
| Gemini 2.5 Flash-Lite | $0.10 in / $0.40 out per 1 M tokens | aistudio pricing, 2026-12-13 |
| Gemini 3.1 Flash-Lite | $0.25 / $1.50 | same |
| Gemini 3.5 Flash-Lite | $0.30 / $2.50 | same |
| GitHub Actions | $12 compute included; ≈2,000 Linux minutes | docs.github.com, 2026-12-13 |
| Cloudflare Workers | free 100 k req/day | developers.cloudflare.com, 2026-12-13 |
| Buffer, newsletter, Tavily, Firecrawl, Exa | **not verified** | read at signup |

## 3. X

Cadence: 4–6 original posts/week plus about one thread; website announcements.

| Line | Monthly quantity | Unit | Monthly USD |
|---|---|---|---|
| Text posts | 17–26 | $0.015 | $0.255–$0.390 |
| Link posts (article announcements) | 4–5 | $0.200 | $0.800–$1.000 |
| Owned reads (metrics for own posts) | 30–100 resources | $0.001 | $0.030–$0.100 |
| **Total** | | | **$1.09–$1.49** |

At ₹84/USD that is **₹92–₹125**; at ₹88 it is **₹96–₹131**. The X allocation is
₹100, so a month with five URL posts and heavy reads **can exceed it**.

Options, in order of preference:

1. **Two URL posts a month**, with the rest as text plus a pinned link in the
   profile. Forecast drops to ≈$0.75–$1.05 (₹63–₹92).
2. Treat the URL premium as an experiment draw (₹50) in launch months.
3. Raise the X allocation to ₹150 by reducing "experiments" — an owner decision,
   still inside ₹1,000.

The price registry must distinguish the two create variants; a single $0.015
rate would understate the bill by about 13× on link posts.

## 4. Gemini

Assumption per researched article: 211 k input tokens and 36 k output tokens
across extraction, drafting, fact-check and six adaptations. Four articles a
month:

| Model | Input cost | Output cost | Monthly | With 2× retries |
|---|---|---|---|---|
| 2.5 Flash-Lite | 0.844 M × $0.10 = $0.084 | 0.144 M × $0.40 = $0.058 | **$0.14** | $0.28 |
| 3.1 Flash-Lite | $0.211 | $0.216 | **$0.43** | $0.86 |
| 3.5 Flash-Lite | $0.253 | $0.360 | **$0.61** | $1.22 |

Even the most expensive option with retries is about **$1.22 ≈ ₹102–₹107**,
well inside the ₹400 text allocation. The allocation is not the constraint;
the model's quality and the free-tier data policy are.

Free tier: all three list a free tier. The brief forbids sending confidential
unpublished material through a free-tier endpoint. Proposal: free tier only for
public-source extraction; drafts and unpublished analysis use the paid tier.
That keeps the paid spend at the figures above.

## 5. Images, video, research

| Line | Assumption | Monthly USD | INR note |
|---|---|---|---|
| Local templates (Pillow/SVG) | default for cards, carousels, thumbnails | $0 | ₹0 |
| Paid image model, if enabled | 15–30 images at ~$0.02–$0.04 | $0.30–$1.20 | inside ₹150 at typical rates |
| Video | FFmpeg + templates in Actions; no paid clips | $0 compute beyond Actions minutes | ₹0 marginal |
| Tavily / Firecrawl / Exa | optional; cap at ₹100; free tiers unverified | $0–$1.20 | stop at cap |

## 6. Hosting

| Line | Cost |
|---|---|
| Cloudflare Pages | $0 on the free tier |
| Cloudflare Workers / D1 / R2 | $0 if within free limits; limits to be read at account setup |
| GitHub private repo + Actions | $0 within $12 compute; blocked without a card when exhausted |
| Domain renewal `mohithbrief.in` | **unknown**; owner must state the renewal price |
| BigRock hosting | current fee unknown; can be cancelled after cutover if the owner agrees |

The ₹500 hosting ceiling is likely unused except for domain renewal. That is a
good outcome, not a reason to spend it.

## 7. Monthly total scenarios

| Scenario | AI/API USD | Approx INR at ₹84 | Hosting INR | Total |
|---|---|---|---|---|
| Lean: 2.5 Flash-Lite, 2 URL posts, local images, no paid search | $0.9–$1.2 | ₹76–₹101 | domain only | well under ₹1,500 |
| Expected: 2.5 Flash-Lite, 4 URL posts, 20 paid images | $1.5–$2.3 | ₹126–₹193 | domain only | under ₹700 |
| Heavy: 3.5 Flash-Lite with retries, 5 URL posts, paid search at cap | $3.5–$4.5 | ₹294–₹378 | domain only | under ₹900 |
| Ceiling breach test | — | — | — | automation stops at ₹800 |

Nothing in these scenarios approaches ₹1,000. The real risk is not the totals;
it is **unmeasured usage** — a retry loop, a read loop, or a forgotten paid
provider. The ledger and hard stop exist for that, not for normal months.

## 8. Controls the forecast assumes

1. Every metered call writes a row: provider, endpoint, unit, quantity, USD,
   INR charged, date, workflow, parent id.
2. The gateway refuses at ₹800 for automation; ₹640 triggers a warning to the
   owner.
3. No automatic top-up, recharge, plan upgrade or paid theme/plugin.
4. X create calls are split by variant (text vs URL) in the registry.
5. A weekly cost report compares the ledger with the provider consoles; a
   mismatch is a defect, not a rounding error.
6. If the budget is exhausted: paid generation stops, deterministic zero-cost
   work continues, queued work is preserved, the owner is notified.

## 9. Unknowns that can change the forecast

- The INR/USD rate at each top-up.
- X's price changes; the page is the authority, not this document.
- Buffer plan cost if Free cannot use the API.
- Newsletter provider cost at list size.
- Domain renewal and any BigRock cancellation rules.
- Cloudflare D1/R2 overage prices, if usage ever leaves the free tier.

Each unknown is an owner input in `IMPLEMENTATION_BACKLOG.md`, not a hidden
assumption.