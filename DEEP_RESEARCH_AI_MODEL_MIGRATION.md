# Deep research: LexBrief — product identity, goal, and the scope of changes to move the production brain from local models to the best models within budget

**Date:** 2026-12-15 · **Depth:** standard · **Deliverable:** citation-backed report + phased migration plan · **Project root:** `C:\LexBrief`

**Research question.** Identify this product and its goal, then explain the scope of changes needed for best usage and for migrating the production AI model from local inference (`deepseek-r1:latest` on Ollama) to the best available cloud models within the owner's budget.

**Binding frames from the owner (Phase 0 answers).** Scope is "now → target": LexBrief as it exists today and the platform its brief describes, compared. Model choice is "best within budget": the highest quality per rupee under the ₹1,000/month AI ceiling (₹640 warning, ₹800 automation hard stop, ₹200 protected reserve). The deliverable is this report plus a concrete migration plan. Local mode is "replace entirely": local inference leaves the production path; the cloud model becomes the production brain.

All web prices and terms below were read on **15 December 2026** and are cited to the page that stated them. All project facts are cited to the Phase 0/1 evidence files in `docs/phase0` and `docs/phase1`, or to a direct read of the source. Every claim carries a confidence label: `[High]` where at least one Tier 1 source was fetched and the claim was spot-checked by the verification pass; `[Medium]` where the evidence is a single strong source or a snippet; `[Low]` where only weak or partial evidence exists.

---

## TL;DR

LexBrief is a real, tested, local-first editorial engine trapped inside the wrong delivery vehicle. Today it runs on one 8 GB laptop, generates briefs with a fixed local model, has produced **0 publications**, and pins its AI budget to **₹0.00 in code**. Its goal, from the Master Execution Prompt, is a cloud platform that turns one researched topic into a website article plus channel-specific social outputs and publishes them on a schedule without the laptop, under guardrails, approval gates, and one active publisher per channel.

The model migration itself is an adapter job; the **₹0 policy is the real migration**. The local model sits behind one gateway and one client class, so a cloud provider can slot in behind the same calls. But the zero-cost rule is encoded in the policy module, the HTTP host blocklist, seven database `CHECK (cost_inr = 0)` constraints, the provider catalogue, the call ledger, and roughly 340 behavioural test assertions across a dozen test files. Those must change together, or the first paid call fails at four layers at once.

Within budget, **price is not the constraint at LexBrief's real cadence**. The Phase 0 cost model assumes about 0.84 M input and 0.14 M output tokens per month for four articles. At those volumes every shortlisted paid model costs roughly **₹8–₹550 a month** — two orders of magnitude below the ₹640 warning for the leading candidates. The binding constraints are (1) **data-use terms**: only paid tiers are safe for unpublished drafts; Gemini's free tier is documented as "used to improve our products" while the paid tier is not `[High]`; (2) **model lifecycle**: several cheap models were shut down in the last two months and Google publishes no minimum notice period `[High]`; (3) **measured quality on LexBrief's own golden set**, not vendor claims or a general leaderboard.

The recommended path is to build foundations first (schema v6, budget-v2 ledger, cloud adapter behind a provider interface), then select between **Claude Haiku 5.5** (default first candidate, $0.10/$0.50 per 1M tokens for prompts up to 100K, ≈$0.16–$0.31/month at LexBrief scale `[High]`), **GPT-6 Luna** ($0.10/$0.50, cached $0.01, batch $0.05/$0.25 `[High]`), and **Gemini 3.5 Flash-Lite** ($0.30/$2.50, 1M-token context, current generation with no shutdown date listed `[High]`) by running the frozen 10-case golden set through the existing evaluation harness. Free tiers, DeepSeek's API, and frontier-priced models are rejected with reasons.

---

## Executive Summary

1. **What the product is.** LexBrief ("Mohith's Brief") is a single-user, local-first AI journalism system: a Flask admin panel on loopback, 127 CLI verbs, 106 service modules, an evidence ledger, a brief-generation pipeline driven by Ollama `deepseek-r1:latest`, publishing controls, backup/restore, and a 2,867-case test suite that passes in about 20 minutes from a clean clone `[73][79]`. It is substantial, not a prototype — and not yet the product its brief describes.

2. **What the goal is.** The target is an autonomous personal-branding platform: one researched topic multiplied into a website article, a LinkedIn post, an X post and thread, an Instagram carousel, and a Reel script; a website at `mohithbrief.in`; cloud execution without the laptop; one active publisher per channel with duplicate prevention; approval gates (draft, preview, approval, deploy, verification, rollback); ₹1,000/month AI ceiling with a ₹800 hard stop; ₹500/month hosting ceiling; credentials in Windows Credential Manager or DPAPI; content and version history preserved `[75][76][78]`.

3. **Why the local model must go.** The current brain is boxed in by design: one fixed model name in `config.py`, one call at a time, a 2,048-token context default, a 1,500 MB free-RAM floor, a ₹0 budget constant, and six provider hosts on a blocklist — Google's included `[73][80]`. The local model also cannot be the reliable engine for an unattended workflow: 92 of 153 recorded runs were abandoned, mostly when the laptop closed `[73]`.

4. **What the 15 December 2026 market looks like.** Cheap "Lite/mini/Haiku" tiers now sit at $0.03–$0.30 input and $0.13–$2.50 output per million tokens `[1][11][17][28]`. All three major vendors sell batch processing at 50% off and prompt-cache reads at roughly a tenth of input price `[1][11][17]`. But models churn fast (Gemini 2.5 Flash and Pro retired 2026-12-01; Gemini 3.1 Flash-Lite shuts down 2027-05-07; OpenAI's gpt-5-mini shut down 2026-12-11; gpt-4o-mini on 2027-01-14) `[2][12]`, free tiers are being disciplined or retired (GitHub Models fully retired 2026-07-30; Gemini free tier trains on content), and Google's docs have moved from `ai.google.dev` to `aistudio.google.com` (observed redirects today).

5. **The budget verdict.** At LexBrief's real four-articles-a-month cadence, Haiku 5.5 or GPT-6 Luna cost about **$0.16/month base and $0.31/month with 2× retries (≈₹14–₹28)**; Gemini 3.5 Flash-Lite about **$0.61 / $1.23 (≈₹54–₹108)**; even Claude Sonnet 5.5 stays under the warning at about **₹275–₹551**. The ₹800 hard stop only bites at 6–7× the assumed volume for Sonnet-class models, 30× for Gemini 3.5 Flash-Lite, and about 116 articles/month for Haiku 5.5. The ledger and hard stop are for runaway loops, not normal months `[1][11][17][74]`.

6. **The quality verdict.** The Artificial Analysis Intelligence Index puts Claude Haiku 5.5 (Max) at 37, GPT-6 Luna (Max) at 28, Gemini 3.5 Flash-Lite at 12, and Gemini 2.5 Flash-Lite at 6 — but the index weights agentic coding and knowledge work and is not a drafting-and-extraction benchmark `[64]`. No official per-model hallucination figures for the cheap tiers could be retrieved. A 2026 structured-output study found near-perfect schema compliance yet lagging exact-value accuracy, so JSON validity must never be mistaken for factual accuracy `[67]`. Model selection must therefore be decided by LexBrief's own golden-set evaluation `[80]`.

7. **The data-use verdict.** Only paid tiers are safe for unpublished drafts. Gemini's terms state that free-tier content is used "to improve our products" and that paid prompts are not; the published table reads "Used to improve our products: Yes (Free) / No (Paid)" `[High]`. Anthropic's paid API excludes training by default with 30-day standard retention and a by-agreement zero-data-retention option `[22][23]`. DeepSeek's own privacy policy places data processing in the People's Republic of China and lists training as a purpose — DeepSeek is unsuitable for confidential drafts `[26]`. Most small providers publish no retrievable data-use wording at all.

8. **The migration scope, in one sentence.** Add a cloud model adapter behind the existing gateway contract, rebuild seven tables to drop the `cost_inr = 0` checks and add a price registry and budget ledger (schema v6), replace the ₹0 policy with a budget-v2 guard (₹1,000 / ₹640 / ₹800 / ₹200, one allow-listed paid host, per-call costed rows, no auto top-up), register providers and probes, bump prompt versions, generalize the evaluator's error handling, run the golden-set gate to pick the model, then remove the Ollama path from production behind a documented rollback.

---

## 1. Status Quo

### 1.1 What the product is today ("now")

LexBrief is a local-first, single-user editorial system in `C:\LexBrief` on an 8 GB Windows 11 laptop. It is large and disciplined: 133 Python files and 70,166 lines under `lexbrief\`, 106 service modules, 127 CLI verbs, a 66-route Flask panel on `127.0.0.1:8790` protected by PBKDF2-SHA256 with 600,000 iterations, optional TOTP, a 15-minute lockout and per-session CSRF, and 92 test files with 50,100 lines `[73]`. On a clean clone against a copied database the whole suite passed: **2,867 tests in 1,202.00 seconds**, exit code 0, wall time 1,227 seconds `[79]`. The repository now exists (`main`), with commit `4c8f99b` at tag `phase0-baseline` `[79]`.

Its working data tells the story of where the product paused. There are 2,997 articles, 2,707 events and 2,997 event-source links; 44 briefs, of which 40 are `ok` and 4 `error`; 44 content items (38 drafting, 4 failed, 2 published); 47 content versions; 496 evidence claims and 546 evidence links; and 36 SEO records. But there are **0 publications**, six publish-control rows on which `automatic = 0` everywhere (the `website` control is additionally paused), 16 provider rows, and 0 analytics snapshots. Reliability is the weak spot: of 153 runs, 92 were abandoned, 27 partial, 24 failed, and only 8 `ok`; 44 of 55 jobs are deferred `[73]`. There is no cloud execution anywhere — no Worker, no Actions workflow, no cloud database — and the public website is still a BigRock placeholder page `[73]`.

The AI brain is deliberately pinned. `lexbrief/config.py` fixes `MODEL = "deepseek-r1:latest"` (line 29), `MAX_CONCURRENT_JOBS = 1` (line 30), `DEFAULT_MAX_CTX = 2048` (line 36) and a `DEFAULT_MIN_FREE_RAM_MB = 1500` floor. `lexbrief/policy.py` sets `BUDGET_INR = 0.0` (line 32), keeps 12 read-only `False` flags, and blocks outbound calls to, among others, `api.openai.com`, `api.anthropic.com`, `api.groq.com`, `api.fireworks.ai`, `inference.googleapis.com`, `generativelanguage.googleapis.com` and the Hugging Face inference hosts (lines 130–156). Seven live tables carry `CHECK (cost_inr = 0)`, so the database itself refuses a non-zero cost row `[77][80]`. The only model catalogue entry is Ollama `[80]`. The Phase 0 feature inventory and the code reuse-and-replacement map classify this corpus asset by asset for reuse, replacement or retirement, and are the reference for what the migration must preserve `[81][82]`.

### 1.2 What the product is meant to be ("target")

The Master Execution Prompt and the Phase 0 architecture describe a different reach for the same core. The target is an autonomous personal-branding journalism platform: it researches public sources, keeps an evidence ledger, produces a website article and multiplies one topic into channel-appropriate outputs (LinkedIn post, X post, X thread when appropriate, Instagram carousel, Instagram Reel script), publishes through one active publisher per channel with a provider-switch setting and permanent duplicate prevention keyed by parent content ID and destination, and runs on a cloud schedule so the laptop can be closed `[75][76]`. The publishing path must support Draft → Preview → Approval → Deploy → Verification → Rollback while preserving content and version history; existing direct Instagram Graph and YouTube upload adapters are to be preserved, not replaced; X is to be integrated through the official API (OAuth 2.0 user-context with PKCE) with a dedicated X cost ledger; LinkedIn uses Buffer if a usable API key exists, otherwise a ready-to-publish package; credentials are stored in Windows Credential Manager or DPAPI `[76][78]`. The money envelope is fixed: ₹1,000/month AI and API with a ₹640 warning, ₹800 automation hard stop and ₹200 owner-only reserve; ₹500/month hosting; no automatic top-up, recharge, upgrade or paid fallback `[74][75]`. The implementation backlog sequences this as Phases 1–11 with evidence-based "done when" criteria `[75]`.

### 1.3 Where the local model actually sits — and why "migrate the model" means "lift the ₹0 spine"

The model surface is narrower than it looks. Every production model call passes through `lexbrief/ai/gateway.py` (`generate`, lines 356–448), which gates on `ProviderRegistry.require("ollama")` (line 459) and writes an `agent_runs` row with `cost_inr = 0` (lines 688–692). The HTTP call itself is made by `OllamaClient` in `lexbrief/ai/client.py` (`generate_json`, lines 393–448; `_call`, lines 450–537; `policy.guard` at line 478), which holds a per-process lock and checks free RAM before releasing the model. The callers are the brief generator (`ai/generator.py` — extraction, brief, length repair, model name stored at line 515), the Instagram pack (caption, rewrite, pack review in `social/instagram.py`, prompt version `ig-v1`), the YouTube metadata step (`social/youtube.py`, `yt-v1`), the orchestrator (`orchestrator.py`, line 276) and the pipeline CLI. There is **no separate LLM fact-check stage**: verification lives in the deterministic evidence modules. A small number of places bypass the gateway entirely — `bench.py`, `power/audit.py` (`ollama_status`, lines 224–249, with no `policy.guard`) and `resources.py` (lines 284–288) — which is itself a migration hazard.

The ₹0 rule is the hard part because it has been encoded in layers: the `BUDGET_INR` constant and `guard()` loopback-only model rule in `policy.py` (lines 249–294, with `assert_free` at 302–312); the seven `CHECK (cost_inr = 0)` constraints in `storage/migrations.py` (lines 181, 316, 355, 412, 481, 503, 530); the single Ollama entry in `providers/catalogue.py` (lines 135–151); the Ollama-specific probe in `providers/checks.py` (lines 232, 308); `CallOutcome` cost defaulting to 0 and `record_call` writing 0 in `providers/registry.py` (lines 111, 348–352); the validation that rejects `cost_model == "paid"` on automatic providers (lines 509–513); and the evaluator's Ollama-flavoured error handling in `evaluation.py` (lines 915–952). The test suite locks the behaviour in: roughly 340 behavioural assertions across about a dozen files (notably `test_ai_gateway.py` 48, `test_ai_prompts_client.py` 18, `test_policy.py` 16, `test_config.py` 10, `test_migrations_v5.py` 28, `test_providers.py` 51, `test_failure_injection.py` 41, `test_ai_generator.py` 23, `test_evaluation.py` 12, `test_orchestrator.py` 13) and string occurrences of "ollama" (255 in `lexbrief\`, 199 in `tests\`) and "deepseek" (22 and 78) that will need review rather than blind replacement `[80]`.

### 1.4 What the cloud model market offers on 15 December 2026

The paid market relevant to LexBrief's workload — short prompts, JSON-shaped outputs, a handful of articles a month — is concentrated in the cheap tiers, and the spread is wide. The table below lists the candidates and reference points whose prices were read from the vendor pricing pages today (Google, OpenAI, Anthropic, DeepSeek, Alibaba, Mistral and xAI pages are Tier 1; the same figures were confirmed for the first six rows in the verification pass).

| Model | Input $/1M | Output $/1M | What else matters |
|---|---|---|---|
| Claude Haiku 5.5 | 0.10 | 0.50 | Prompts ≤100K tokens; $0.50/$2.50 above 100K; cache read $0.01 `[17][24]`; batch 50% off `[17]`; AA index 37 (Max) `[64]` |
| GPT-6 Luna | 0.10 | 0.50 | Cached $0.01; batch $0.05/$0.25; >272K context $0.20/$0.75 `[11]`; AA 28 (Max) `[64]` |
| Gemini 3.5 Flash-Lite | 0.30 | 2.50 | Cached $0.03 + $1.00/1M tokens/hour storage; batch $0.15/$1.25 `[1]`; 1,048,576 in / 65,536 out; structured outputs `[4]`; AA 12 `[64]` |
| Gemini 2.5 Flash-Lite | 0.10 | 0.40 | Cached $0.01 `[1]`; AA 6 `[64]`; 2.5 Flash and Pro retired 2026-12-01 `[2]` |
| DeepSeek Flash (V4.1) | 0.15–0.30 | 0.60–1.20 | Off-peak/peak; cache hit $0.003–0.006 `[25]`; data processed in PRC `[26]` |
| Qwen3.7 Flash | 0.030 | 0.130 | 0–32K-token band `[28]` |
| Qwen3.5 Flash | 0.10 | 0.40 | 0–1M-token band `[28]` |
| Mistral Small 4 | 0.15 | 0.60 | 50% batch discount `[29]` |
| Gemini 3.8 Flash | 0.75 → 1.50 | 3.75 → 7.50 | Introductory price to Jan 2027 `[1]`; AA 31 at High `[64]` |
| Claude Sonnet 5.5 | 2.00 | 10.00 | Batch 50%; cache read 0.1× `[17]` |
| Grok 4.7 | 2.00 | 6.00 | Cached $0.50; ≥200K context doubles `[30]` |
| GPT-5.6 Luna | 0.20 | 1.20 | `[11]` |
| GPT-4o mini / GPT-5.4 nano | 0.15 / 0.20 | 0.60 / 1.25 | Both on published shutdown dates `[11][12]` |
| GLM-5.3 / 5.4 | 1.40 | 4.40 | Cached $0.14 `[29]` |

Gemini's wider line-up and add-ons matter for context: Google Search grounding includes 5,000 free requests a month for Gemini 3+ then $14 per 1,000 grounded prompts; Flex processing is 0.5× and priority 1.8×; cached input is $0.01–$0.03 per 1M; from 12 January 2027 cache writes on the Gemini 4 tier cost 1.25× base input `[1]`. The Gemini 4 models (Hydrogen $1.50/$7.50 invite-only, Neon $3/$15, Carbon $4/$20) are frontier-priced and out of scope for a ₹1,000 envelope `[1]`. On the OpenAI side, the batch tier halves both directions and cached input is $0.01 `[11]`. On the Anthropic side, Haiku 4.5 ($1/$5), Sonnet 5.5 ($2/$10) and Opus 5.5 ($4/$20) sit above Haiku 5.5, and the standard cache-read multiplier is 0.1× `[17]`.

---

## 2. Emerging Trends

**Cheap tiers are where the competition is.** The "lite/mini/Haiku" class has become the volume product for every major vendor, with input prices from $0.03 to $0.30 per million and output from $0.13 to $2.50 `[1][11][17][28]`. Artificial Analysis notes prices vary by up to 54× across the market, but the index of measured intelligence still spans a wide band inside that cheap class — 6 to 37 points between the models in the table above `[64]`. Cheap now means "affordable", not "equivalent".

**Batch and caching turned into standard cost levers.** Google, OpenAI and Anthropic all sell batch processing at 50% off `[1][11][17][71]`. Prompt-cache reads are priced at roughly a tenth of input (Gemini 3.5 Flash-Lite $0.03, Gemini 2.5 Flash-Lite $0.01, gpt-6-luna $0.01, Haiku 5.5 $0.01 per million), with Gemini adding a storage fee of $1.00 per million cached tokens per hour `[1][11][17][72]`. For LexBrief, whose extraction and brief system prompts are fixed strings and whose extraction calls are not latency-critical, both levers are directly usable.

**Model lifecycle has shortened, and notice periods are thin.** Google retired Gemini 2.0 Flash/Lite on 2026-06-01 and Gemini 2.5 Flash and Pro on 2026-12-01, and lists Gemini 3.1 Flash-Lite for shutdown on 2027-05-07 with Gemini 3.5 Flash-Lite as the recommended replacement `[2]`. The deprecations page qualifies every date as "the earliest possible date on which a model might be retired" and states no minimum notice period `[High]`. OpenAI publishes a more explicit policy — six months for generally available models, three for specialised variants, about two weeks for previews — and its current table shows gpt-5-mini shut down on 2026-12-11, gpt-4.1-nano on 2026-10-23, gpt-4o-mini on 2027-01-14 and gpt-5.4-nano on 2027-04-01 `[12]`. Anthropic launched Haiku 5.5 on 7 October 2026 and re-priced Sonnet cache reads mid-life, a reminder that price itself can move `[21]`. On this single day Google's API documentation URLs under `ai.google.dev/gemini-api/docs/…` were observed redirecting to `aistudio.google.com/docs/…` `[1][2][5]`.

**Free tiers are being rationed, tied to paid plans, or used as training-data currency.** GitHub Models was fully retired on 30 July 2026 `[57][58][High]`; Google also cut free users of its consumer app to the Flash-Lite model in October 2026 `[10]`. Google's free API tier is labelled "used to improve our products: Yes", its published rate-limit page no longer shows free-tier interactive rows for Flash-Lite models, and community threads report projects being marked "Restricted" `[3][5][8]`. Cloudflare Workers AI keeps a free allocation of 10,000 Neurons per day but since 2026-07-28 requires the $5/month Workers Paid plan for select models `[33][34][35]`. Hugging Face Inference Providers grants monthly credits only to PRO or enterprise accounts `[48][49]`, and community threads report access being withdrawn `[50]`. OpenRouter's free tier is 20 requests/minute and 50/day until $10 of credits has been purchased `[51][52][53][54]`. Groq's free plan for gpt-oss-120b is 10 RPM / 100 RPD / 8K TPM / 200K TPD `[41][High]`. Cerebras offers $5 of trial credits `[45]`. Cohere still issues free trial keys "free but limited in usage" `[59][60]`. Together AI's pricing page shows no free model endpoints `[61]`.

**Structured output is solved; factual accuracy is not.** A 2026 structured-output benchmark reports "near-perfect schema compliance" while the best exact-value accuracy still lags, meaning a syntactically valid JSON object can still carry wrong facts `[67]`. Official guidance from vendors still centres on strict schemas, and a user report on gpt-6-luna notes an occasional extra message item on structured-output requests, arguing for defensive parsing `[16]`. Benchmarks for factuality exist — SimpleQA Verified with 1,000 prompts and Vectara's HHEM-2.3 leaderboard — but no per-model hallucination numbers for the cheap tiers could be retrieved from either the Artificial Analysis leaderboard or the Vectara repository today `[66][68][Low]`. The practical consequence is that LexBrief's existing deterministic evidence verification remains the right control, and a single cheap-model call must never be trusted to verify itself.

---

## 3. Critical Assessment

### 3.1 Budget fit at LexBrief's real scale

The Phase 0 cost forecast assumes, per researched article, about 211k input tokens and 36k output tokens across extraction, drafting, fact-check and six adaptations — about 0.844 M input and 0.144 M output tokens for four articles a month `[74]`. Applying today's verified unit prices to that volume gives the following monthly figures; the retry column doubles both quantities once, which is a reasonable allowance for one repair round or one provider re-call.

| Candidate | $/month base | $/month with 2× retries | ≈₹/month at ₹88/USD |
|---|---|---|---|
| Claude Haiku 5.5 | 0.16 | 0.31 | ₹14 – ₹28 |
| GPT-6 Luna | 0.16 | 0.31 | ₹14 – ₹28 |
| Gemini 3.5 Flash-Lite | 0.61 | 1.23 | ₹54 – ₹108 |
| Gemini 2.5 Flash-Lite | 0.14 | 0.28 | ₹13 – ₹25 |
| Qwen3.7 Flash | 0.04 | 0.09 | ₹4 – ₹8 |
| Mistral Small 4 | 0.21 | 0.43 | ₹19 – ₹38 |
| DeepSeek Flash (off-peak) | 0.21 | 0.43 | ₹19 – ₹38 |
| Gemini 3.8 Flash (introductory) | 1.17 | 2.35 | ₹103 – ₹207 |
| Grok 4.7 | 2.55 | 5.10 | ₹225 – ₹449 |
| Claude Sonnet 5.5 | 3.13 | 6.26 | ₹275 – ₹551 |

The arithmetic is plain: the ₹640 warning is about $7.27 and the ₹800 hard stop about $9.09 at an illustrative ₹88/USD (no rupee rate is stored in code; this is scale only, as the cost forecast insists) `[74]`. At the assumed cadence **nothing in the shortlist approaches the warning**, and Sonnet 5.5 at its most expensive with retries still stays below it. Read the other way: the hard stop would be reached at roughly 6–7× the assumed volume for Sonnet 5.5 with retries, about 7× for Gemini 3.5 Flash-Lite with retries, about 7–8× for Grok 4.7, and only at about 29× (roughly 116 articles a month) for Haiku 5.5. Price therefore stops being a selection criterion at this scale and becomes a guardrail for abnormal months: a retry loop, a duplicated scheduler, or a misconfigured background job. That is exactly the risk the cost forecast names — "the real risk is not the totals; it is unmeasured usage" `[74]`. The decision that price still influences is at the margin of headroom: choosing a ₹540–₹1,085/month model at 12× volume (about 48 articles) would cross the warning, whereas Haiku-class models would not.

### 3.2 Quality: what the numbers do and do not say

The only cross-vendor, Tier 1 comparable retrieved is the Artificial Analysis Intelligence Index (v5.0.2): Gemini 3.8 Flash High 31 and Low 22, Gemini 3.5 Flash-Lite 12, Gemini 3.1 Flash-Lite 6, with cost per task ranging from $0.067 (2.5 Flash-Lite) to $0.69 (3.5 Flash-Lite) `[64][65]`. The gap-fill pass also read the leaderboard rows for GPT-6 Luna Max at 28 and Claude Haiku 5.5 Max at 37 `[64]`, which makes Haiku 5.5 the strongest measured model of the budget class on that index — and cheaper per token than Gemini 3.5 Flash-Lite. But three cautions apply. First, the index weights agentic coding and knowledge-work tasks, and Flash-Lite models score low partly because they are not agentic; the index does **not** establish per-rupee leadership for extraction-plus-drafting plus typed JSON. Second, the Max suffix on the Haiku and Luna rows denotes an effort setting whose token cost is not the $0.10/$0.50 base price; budget comparisons must use the standard setting. Third, no cheap-tier hallucination figures were obtainable: LiveBench returned no content, Artificial Analysis has no hallucination column in its main table, and Vectara's HHEM leaderboard could not be fetched `[68][69][Low]`; a Tier 3 summary notes the leaderboard's aggregate best rate but gives no cheap-tier breakdown `[70]`. The academically grounded signal is methodological: schema-valid output is not factually valid output `[67]`. LexBrief is unusually well placed here because its evidence verification is deterministic and does not call an LLM. The implication for selection is firm: the decision must be made by running the existing golden set — 10 frozen cases with fact-coverage and review thresholds of 0.8 and 0.6 — through the evaluation harness and comparing candidate models on score and verdict `[80]`.

### 3.3 Lifecycle risk is the hidden cost

A model that is cheap today can be on a shutdown table next quarter. The concrete dates retrieved today are: Google — Gemini 2.0 Flash/Lite ended 2026-06-01, Gemini 2.5 Flash and Pro ended 2026-12-01, Gemini 3.1 Flash-Lite scheduled 2027-05-07, and Google states dates are "the earliest possible" with no minimum notice period `[2][High]`; OpenAI — gpt-5-mini ended 2026-12-11, gpt-4.1-nano ended 2026-10-23, gpt-4o-mini ends 2027-01-14, gpt-5.4-nano ends 2027-04-01, with a stated six-month policy for GA models and about two weeks for previews `[12]`; Anthropic — Haiku 5.5 is the newest model in the lineup, launched 7 October 2026 and positioned for extraction and classification workloads `[20][21]`. Two observations follow. OpenAI's cheap-tier churn is real and rapid — the very "mini/nano" family shows successive retirements — which makes `gpt-6-luna` attractive on price but requires treating the model name as configuration, not a constant. Google's newer `gemini-3.5-flash-lite` is the recommended successor to a retiring sibling and has no shutdown date listed, which is a stronger lifecycle position than either `gemini-3.1-flash-lite` or the older `gemini-2.5-flash-lite`. Haiku 5.5 is the newest of the three default candidates. The documentation-domain migration observed today is a second churn signal: code, probes and runbooks that hard-code `ai.google.dev` URLs will need updating. The migration design consequence is that the model identifier, the price row and the provider probe must all live in a registry table that an owner can update in one place, exactly as the backlog's model-registry idea anticipates `[75]`.

### 3.4 Data-use terms decide the tier

For a journalism product that holds unpublished drafts, the data-use question outranks price. Google publishes the cleanest statement: the pricing page's "Used to improve our products" column reads Yes for the free tier and No for the paid tier, and the terms state that when paid services are used Google does not use the prompts for product improvement `[3][High]`. Anthropic's paid API excludes training by default and its documentation describes a 30-day standard retention with a zero-data-retention arrangement available through agreement and approval for eligible API products `[22][23][Medium]`. OpenAI's and Anthropic's paid-API "not used for training by default" position came from Tier 3 summaries in the first wave, not from a fetched official policy page, so it is recorded at `[Medium][32]`. DeepSeek is disqualifying on its own policy: the privacy policy states data is collected, processed and stored in the People's Republic of China, lists training models as a purpose, and offers an opt-out — while also noting that applications built by developers on the open platform are not covered by that policy, leaving API inputs in an unresolved zone `[26][27][High for the policy text; Medium for its application to API inputs]`. Groq's Services Agreement contains a contractual ban on training with customer inputs and outputs with no free-tier exception visible, and its data page describes 30-day retention with a zero-data-retention setting gated to "Eligible Customers" `[42][43][44][63][Medium — snippet only]`. Cloudflare's Workers AI data-usage page exists but the no-training sentence could not be retrieved; a Tier 3 analysis asserts it `[36][62][Low]`. No training or retention wording surfaced for Cerebras, OpenRouter or Hugging Face Inference Providers `[46][47][55][56][Low]`, and OpenRouter's zero-data-retention feature is an opt-in whose eligibility for free models is unverified `[56][Low]`. The practical rule for LexBrief: **unpublished drafts go only to a paid tier of a vendor whose written terms were read and stored with the credential record; free-tier keys are never configured for any stage that touches unpublished text.**

### 3.5 Free tiers are not a production option

Even before terms, the free routes fail on reliability grounds. GitHub Models no longer exists `[57]`. Gemini's free tier trains on content and its rate limits are unpublished for Flash-Lite and reported restricted `[3][5][8]`. Groq's free 100 requests/day at 8K tokens per minute is below one extraction-plus-brief cycle's worth of calls at any realistic retry rate and its ZDR eligibility is unconfirmed `[41][44]`. Cloudflare Workers AI's 10,000 Neurons/day is a usable ceiling only for prototyping, its selected models now need a $5/month paid plan, and its data-use wording is not retrievable `[33][34][35][36]`. Cloudflare's AI Gateway layer adds analytics, caching, rate limiting and a unified credits control plane `[37][38][39][40]`, which is useful plumbing if Cloudflare ever hosts a zero-cost public-source extraction fallback — but it is not a reason to route drafts there. Hugging Face credits require PRO `[49]`. OpenRouter free is capped at 50 per day until $10 is spent `[52][54]`. Cerebras gives $5 of trial credits `[45]`; Cohere trial keys are free but capped and their training stance is not stated `[59][60][Risk: unquantified]`. Together AI no longer advertises free endpoints `[61]`. The conclusion is structural, not a comment on quality: free tiers cannot carry an unattended, contract-bound, budget-governed workflow, and the ₹0 spend they promise is already achievable within budget through paid tiers at LexBrief's volume. The one defensible zero-cost use — public-source extraction only, never drafts — would still need a provider whose written terms were verified first; on today's evidence only Groq's contract qualifies, and its daily cap makes it a fallback for nothing more than a smoke test `[42]`.

### 3.6 Recommendation

The default order for the golden-set gate is:

1. **Claude Haiku 5.5 — default first candidate.** $0.10 input / $0.50 output per 1M tokens for prompts up to 100K tokens, with the tier becoming $0.50/$2.50 above 100K (LexBrief's prompts are orders of magnitude smaller) `[17][High]`; highest measured index of the budget class at 37 (Max) `[64][Medium]`; launched 7 October 2026, the newest model in the shortlist `[21]`; batch 50% off and a 0.1× cache-read multiplier confirmed `[17][High]`; a structured-outputs documentation page exists, but Haiku 5.5's inclusion in its support list was not confirmed and must be checked at adapter build time `[19][Medium]`; paid-API training exclusion and a ZDR option are documented `[22][Medium]`. Monthly at LexBrief scale: about $0.16 base, $0.31 with 2× retries.
2. **GPT-6 Luna — close second and the swap-in if Haiku 5.5 fails the structured-output or golden-set check.** $0.10/$0.50, cached input $0.01, batch $0.05/$0.25 `[11][High]`; index 28 (Max) `[64][Medium]`; JSON-schema structured outputs reported by a Tier 3 aggregator and by the official guide's existence, with a documented parsing quirk to tolerate `[15][16][31][Low–Medium]`; OpenAI's published deprecation policy is the most explicit of the three vendors `[12][High]`. The same monthly cost as Haiku 5.5.
3. **Gemini 3.5 Flash-Lite — the capability-rich alternative.** $0.30/$2.50, cached $0.03, batch $0.15/$1.25 `[1][High]`; 1,048,576-token input context, 65,536-token output, and a model card that lists structured outputs, function calling, context caching and thinking `[4][High]`; current generation with no shutdown date listed `[2][High]`; index 12 `[64][Medium]`; paid-tier data-use exclusion verified `[3][High]`. About $0.61 base, $1.23 with retries. Its larger context and native features make it the best candidate if LexBrief decides to send whole articles instead of extracts, at roughly four times the cost of the first two.

Do not choose from this report alone: run all three through the golden set (Section 4.6), record score, verdict, failure modes, latency and measured token use, and pick on that evidence. Do not use the free tier of any provider for drafting or adaptation. Do not use DeepSeek for drafts. Do not move to Sonnet 5.5, Opus 5.5, Grok 4.7 or Gemini 3.8 Flash unless the golden set shows the budget class fails a threshold that a higher tier passes — they are affordable at four articles a month but 5–20× the cost with no demonstrated need.

---

## 4. Action Plan

The plan below is scoped to the owner's "replace entirely" decision and the backlog's own vocabulary: P1-04 (schema v6), P5-01 (cloud model adapter and registry), P5-02 (budget-v2 ledger and hard stop), P5-03 (drafting/adaptation), P5-04 (golden-set gate), P5-05 (editorial review), P5-06 (cost report), with the later cloud tasks unchanged `[75]`. Nothing here is implemented by this report; it is the proposal to approve before code is written.

### 4.1 Decisions to lock before code

- **Spend posture.** Paid API only for anything that touches unpublished text; one active provider at a time; a config switch to change provider (never an automatic switch, never an automatic paid fallback) `[3][74][75]`.
- **Budget constants and currency.** ₹1,000 ceiling, ₹640 warning, ₹800 automation hard stop, ₹200 owner-only reserve; ledger stores USD from the invoice and the INR rate recorded per top-up, never a hard-coded rupee rate `[74]`.
- **Credential storage.** Windows Credential Manager or DPAPI, bound to the Windows account; no keys in source, logs, git, or unprotected SQLite columns `[78]`.
- **Provider shortlist.** Haiku 5.5, GPT-6 Luna, Gemini 3.5 Flash-Lite as the three candidates for the gate `[1][11][17]`.
- **Remote half of Phase 1.** Still open: create the private GitHub repo, `git remote add origin …`, `git push -u origin main --tags`, confirm CI is green on `f29eb2a`, and protect `main` requiring the `test` check; the clean-clone half is already verified at 2,867 passed `[79]`.

### 4.2 Step 1 — Schema v6: remove the zero-cost invariant, add the ledger (P1-04)

- In `lexbrief/storage/schema.py`, bump `SCHEMA_VERSION` (line 20) from "5" to "6" and register the migration in `initialize_schema` (lines 170–182) / `repository.py` line 52.
- In `lexbrief/storage/migrations.py`, write `MIGRATION_V6_SQL` and `migrate_v6()`. Rebuild the seven tables that carry `CHECK (cost_inr = 0)` — `verification_reports` (line 181), `provider_calls` (316), `agent_runs` (355), `publications` (412), `analytics_observations` (481), `analytics_reports` (503), `profile_proposals` (530) — replacing the constraint with `CHECK (cost_inr >= 0)`. The repository already has a tested table-rebuild template in `_OBSERVATION_TABLE_SQL` (lines 702–723) with index map `_OBSERVATION_INDEXES` (725–729), `unique_key_columns` (732–748) and `ensure_observation_key` (751–794); reuse that pattern rather than inventing a new one, and verify every index, trigger and foreign key survives.
- Add tables for the migration: `model_prices` (provider, model, input_usd_per_m, output_usd_per_m, cached_input_usd_per_m, batch multipliers, effective_from, source_url, retrieved_on) and `budget_ledger` (month, provider, model, endpoint, input_tokens, output_tokens, cached_tokens, usd, inr, fx_rate, workflow, parent_id, created_at). Extend `agent_runs` with the fields `_record` already writes (model, prompt_version, tokens, seconds, cost_inr) plus provider and a request id.
- Add migration tests in `tests/test_migrations_v5.py`'s mould: a v5 database upgrades with all rows intact, a non-zero cost row is now accepted, a negative cost row is still refused, and a rebuild is idempotent. `CHECK (cost_inr = 0)` is the single hardest tripwire to remove safely — test it explicitly, including that `publications` and `verification_reports` keep their uniqueness and state constraints.

### 4.3 Step 2 — Cloud model adapter and provider registry (P5-01)

- Define the model-client contract once: `generate_json(prompt, schema, model_key)` returning the parsed object plus a usage record (input/output/cached tokens, latency, provider request id), raising typed errors for auth, rate-limit (with retry-after), budget refusal and schema failure. Keep the existing `GatewayClient` surface so the generator, social modules, orchestrator and pipeline CLI do not learn a new API.
- Add a `CloudModelClient` for the selected providers in `lexbrief/ai/` (one module per provider or a shared HTTP client with small provider adapters, consistent with the `distribute/http.py` pattern). Use each vendor's structured-output facility rather than prompt-shaped JSON: Gemini's `responseSchema`/JSON mode `[6]`, OpenAI's strict JSON schema `[15]`, Anthropic's structured outputs `[19]` — confirming per-model support at build time. Implement retries as paced retries that honour the vendor's `Retry-After` wording: Anthropic says wait the header's seconds and ramp by at most one step per minute `[18]`; OpenAI says pace requests and follow `Retry-After`, with SDKs growing the delay between attempts `[13][14]`; Gemini's official retry wording could not be retrieved, so treat it as unverified and rely on a bounded retry with `retryDelay` if present `[7][9][Low]`. Cap retries, count every attempt in the ledger, and never retry past the budget check.
- In `lexbrief/ai/gateway.py`, replace the hard-coded `MODEL_PROVIDER = "ollama"` (line 78) and the `ProviderRegistry.require("ollama")` gate (line 459) with a provider key resolved from the registry. Change `_record` (lines 681–734) so the `agent_runs` insert writes the real token counts, model, provider and `cost_inr` from the price table and the month's FX rate instead of the literal zero at lines 688–692. Change `status()` (line 336), which currently hard-codes `cost_inr 0.0`. Generalize the evaluator's error handling in `evaluation.py` (lines 915–952) from `OllamaError`/`InsufficientMemory`/`OllamaUnavailable` to the adapter's typed errors, keeping `skipped_low_ram` behaviour for the legacy local path if retained.
- In `lexbrief/config.py`, remove `MODEL` (line 29) as a fixed constant and the `ollama_*` settings from the production path; make `model_key`, `provider` and `max_concurrent_cloud_calls` configuration. The one-call-at-a-time rule (line 30) exists because the laptop has 8 GB; with a cloud model the constraint becomes rate limits and budget, so set a modest concurrency (for example 2) and record the change; drop `DEFAULT_MAX_CTX = 2048` (line 36) as a production limit and keep prompt sizes as budgets (compact prompts remain cheaper). Remove the local-RAM gate from the cloud path (keep `check_memory` only for legacy/bench).
- In `lexbrief/providers/catalogue.py`, add the three candidate entries with `cost_model = "paid"`, price rows and feature flags (structured output, batch, cache); keep the Ollama entry only as an explicitly disabled legacy. In `lexbrief/providers/checks.py`, replace the Ollama probe (lines 232, 308) with a provider probe that performs a minimal authenticated call and reads the model list without spending more than one tiny request. In `lexbrief/providers/registry.py`, change `validate()` (lines 509–513) so `cost_model == "paid"` is permitted only when a price row exists and the budget guard is active; `record_call` (lines 330–381) and `CallOutcome` (line 111) must take their default cost from the price row, not zero.
- Clean up direct Ollama callers: `bench.py`, `power/audit.py` (`ollama_status`, lines 224–249 — it has no `policy.guard`, add one or retire the function), `resources.py` (lines 284–288), `scripts/smoke_test.py` (`http://localhost:11434` at line 173 and the `model_client` patch at lines 400–430), and the "local deepseek-r1 model" wording in `pipeline_cli.py` (line 67) and the "DeepSeek-R1 cannot inspect pixels" strings in `social/instagram.py` (lines 13, 574, 731).

### 4.4 Step 3 — Budget v2 ledger and hard stop (P5-02)

- Replace the ₹0 policy in `lexbrief/policy.py`: `BUDGET_INR` (line 32) becomes the budget-v2 constants (₹1,000 ceiling, ₹640 warn, ₹800 automation stop, ₹200 reserve); the read-only `False` flags (lines 36–51) and the model loopback-only allow-list (line 186) are rewritten for the cloud model path; remove only the `generativelanguage.googleapis.com` entry (line 149) — or the chosen provider's host — from `BLOCKED_HOSTS` (lines 130–156), leaving every other blocked host in place. `guard()` (lines 249–294) becomes: blocked host, then billing-shaped path, then paid-host allow-list for model endpoints, then price lookup and month-to-date ledger check against ₹640/₹800, then action class. `assert_free()` (lines 302–312) stays for zero-cost deterministic calls and stops being the gate for model calls; `report()` (lines 323–341) reports month spend against the three thresholds. The `guard(model)` call sites in `client.py` (lines 125, 277, 478) and `catalogue.py` (line 500) are the places to re-wire.
- Costing rules: every metered response writes one `budget_ledger` row with provider, model, endpoint, input/output/cached tokens, USD at the vendor's unit prices and INR at the recorded rate. The automation guard refuses a call before it is made when month-to-date spend has reached ₹800; at ₹640 it allows the call and raises a warning to the owner. The ₹800–₹1,000 band is owner-only and refused to automation unconditionally. There is no automatic top-up, recharge, plan upgrade or paid fallback `[74][75]`.
- A weekly reconciliation report (P5-06) compares ledger totals with the provider console and flags a mismatch as a defect, per the forecast's control 5 `[74]`.

### 4.5 Step 4 — Prompts and stages for a cloud model (P5-03)

- In `lexbrief/ai/prompts.py`, bump the prompt versions from `extract-v3`/`brief-v3` so every ledger row records which prompt produced which cost; keep `EXTRACTION_SYSTEM` (line 27), `BRIEF_SYSTEM` (line 33) and `REPAIR_INSTRUCTION` (line 44) as the canonical fixed strings so caching can apply (a stable prefix is what cache hits require). Revisit the 2,048-token-era compaction only where measurements show truncation — the golden-set run will reveal it.
- In `lexbrief/ai/generator.py`, the stored model name (`settings.model`, line 515) becomes the resolved `model_key`; the extraction call (lines 394–407), brief call (431–438) and length repair (452–460) switch to the structured-output contract with one repair attempt preserved. The social pack's caption/rewrite/review calls (`social/instagram.py` lines 387–411, 534–539; `social/youtube.py` lines 255–262) move to the same contract and bump `ig-v1`/`yt-v1`. `orchestrator.py` (line 276) and `pipeline_cli.py` (lines 337–339, 979) keep calling `model_client(...)` and `ModelGateway` unchanged once the gateway resolves the provider.
- Optional cost levers, enabled only after the ledger works: submit non-urgent extraction or adaptation batches through the vendor's batch API (50% off at all three shortlisted vendors) `[1][11][17][71]`, and rely on prompt-cache reads for the fixed system prompts `[1][11][17][72]`. Do not enable both on interactive approval flows where 24-hour batch latency is unacceptable.

### 4.6 Step 5 — Golden-set gate and model selection (P5-04)

- Build the adapter, then run the existing harness: `lexbrief/evaluation.py` `run_evaluation` (line 855) with the frozen `evaluation/golden_set.json` (version 1, 10 cases, thresholds `fact_coverage_pass` 0.8 and `review` 0.6) and the 10 frozen articles; `score_brief` (line 400), the weight map (lines 721–724), score (725–731) and verdict (733–739) stay as they are so scores remain comparable with the baseline `[80]`. Use `scripts/evaluate.py` → `lexbrief.evaluation_cli.main`; record exact model keys and prices alongside the results.
- Run the baseline on the current local model first on the same copied database so the comparison is like-for-like, then each candidate in ascending cost order: Gemini 2.5 Flash-Lite, GPT-6 Luna, Claude Haiku 5.5, Gemini 3.5 Flash-Lite. For each: record overall score, verdict counts, per-case failures, average tokens per call (to calibrate the 211k/36k assumption), retry count and latency. Choose the cheapest model that meets the 0.8 fact-coverage threshold and does not regress against the baseline; if two meet it, pick the one with the higher score; if none meet it, try the next tier up (Sonnet 5.5, Gemini 3.8 Flash at introductory price) and report before proceeding.
- Separately test the adapter's structured-output conformance on the vendor's own JSON-schema feature (do not rely on prompt-shaped JSON): the 2026 finding that schema compliance does not imply value accuracy means a passing schema test is a gate condition, not a quality signal `[67]`.

### 4.7 Step 6 — Cutover, and removal of the local path from production

- Credential: store the chosen provider key in Windows Credential Manager via DPAPI-backed storage, record its target name in the credential registry, and have the adapter read it there only `[78]`.
- Configure: set provider, model key and price row in the registry; run the provider probe; verify the policy allows only the chosen host and still blocks the other providers' hosts.
- Staged run: copy the production database to a temporary root, run one article end to end with the cloud model, inspect the `agent_runs`, `budget_ledger`, `events`, brief and evidence rows, and confirm the cost matches the hand calculation in Section 3.1.
- Approval gates: leave `publish_controls.automatic = 0` on every channel until the owner approves enabling any; the website remains paused as configured `[73]`.
- Guardrail proofs: with a temporary reduced budget constant in the sandbox, prove that the ₹640 threshold warns and the ₹800 threshold refuses before any HTTP call is made; prove that a non-zero `cost_inr` row is accepted by schema v6 and that the month total shown in `report()` matches the rows.
- Remove the local path from production: after the gate passes, make the Ollama client and model an explicitly disabled legacy component (or delete it, per the owner's "replace entirely"), remove `ollama` from `requirements`-independent paths, update `bench_deepseek.py` (`lexbrief.bench.main`) and `run_journalist.py` entry points, and keep an archived branch/tag for rollback. Because the owner chose full replacement, the final state has no production code path that opens `http://127.0.0.1:11434`.
- Update the test suite as you go: the ~340 behavioural assertions across `test_ai_gateway.py`, `test_ai_prompts_client.py`, `test_policy.py`, `test_config.py`, `test_migrations_v5.py`, `test_providers.py`, `test_failure_injection.py`, `test_ai_generator.py`, `test_evaluation.py`, `test_orchestrator.py`, `test_startup.py` and `test_maintenance.py` will need to be reviewed rather than bulk-edited, because they encode the invariants being deliberately changed `[80]`.

### 4.8 Verification checklist for the migration

- [ ] `migrations.py` v6: all seven tables rebuilt, `cost_inr = 0` checks gone, row counts unchanged, uniqueness/state constraints preserved, rebuild idempotent.
- [ ] `policy.py`: the chosen provider host allowed; every other blocked host still blocked; model loopback rule replaced; `assert_free` no longer gates model calls.
- [ ] `gateway.py`/`registry.py`: a single cloud call produces one `agent_runs` row with real tokens and cost, and one `budget_ledger` row with USD, INR and FX rate.
- [ ] Budget proofs: ₹640 warns; ₹800 refuses before the network call; ₹800–₹1,000 is refused to automation; no auto top-up path exists.
- [ ] Credentials: key read from Windows Credential Manager/DPAPI only; secret scanner clean (`scripts/secret_scan.py`); no key in git, logs, UI or SQLite.
- [ ] Golden-set gate: all candidates run on the frozen set; scores and verdicts recorded; chosen model documented with the evidence.
- [ ] Clean-clone test suite green with the new count recorded; CI green on `main` after the GitHub remote steps.
- [ ] Cutover: one staged end-to-end article on a copied database with cost reconciliation; `publications` still zero until the owner approves publishing.
- [ ] Local path absent from production (no call reaches `localhost:11434`).

### 4.9 Rollback

The migration is reversible in layers. The schema migration is a rebuild; keep a pre-migration database backup (the platform's automatic backup already copies on a schedule) and write the down-migration to restore the constraints for a roll back of v6→v5 only before any non-zero cost row exists. The policy, gateway and provider changes revert by commit. The local Ollama path is kept (disabled or on an archive tag) until a full month of paid operation has passed, so a provider outage or a bad golden-set result reverts by configuration change, not redeployment. The remote is untouched until the owner pushes; deleting the remote leaves the local tree intact `[75]`.

### 4.10 Test and string inventory to plan for

`lexbrief/` contains 255 occurrences of "ollama", 22 of "deepseek", 35 of `MIN_FREE_RAM`, 145 of `cost_inr`, 10 of "2048" and 2 of "11434"; `tests/` contains 199, 78, 25, 137, 23 and 27 respectively. Roughly 19 test files contain model or cost literals; about 12 of them carry behavioural assertions (~340 tests) that must be consciously rewritten, while another ~15 carry fixtures that only need the new names if the interfaces stay stable `[80]`. Budget the migration accordingly: the adapter is a day; the test-and-policy rewrite is the larger, slower half, and it is the part that keeps the rest of the platform honest.

---

## 5. Open Questions & Caveats

- **Golden-set outcome is unknown.** The intelligence index and the price arithmetic do not predict LexBrief's per-case scores. The gate in Step 5 is deliberately placed before model commitment; treat any model choice until then as provisional `[64][67]`.
- **Haiku 5.5 structured-output support was not confirmed** from the official structured-outputs page; if it is absent at build time, move GPT-6 Luna to first position `[19][Medium]`.
- **GPT-6 Luna structured outputs are officially unconfirmed** at this depth (official guide exists, per-model list not captured); a user report of an occasional extra message item means defensive parsing is required regardless `[15][16]`.
- **Gemini's official 429/retry guidance was not retrieved**; the official troubleshooting page exists but its body did not load within budget `[7][Low]`. Anthropic's and OpenAI's guidance was retrieved `[13][14][18]`.
- **Per-model hallucination figures for cheap tiers are missing.** LiveBench returned no content; Artificial Analysis has no hallucination column; Vectara's HHEM leaderboard could not be fetched `[68][69][Low]`. Do not claim relative factuality between Haiku 5.5, GPT-6 Luna and Gemini 3.5 Flash-Lite from this report.
- **Google's Gemini free-tier interactive limits are unpublished on the rate-limit page** (only Batch tables name Flash-Lite), and the AI Studio dashboard is the stated source `[5]`. Any free-tier plan needs a live key check; the recommendation does not depend on it.
- **Data-use statements for Cloudflare, Cerebras, OpenRouter and Hugging Face Inference Providers were not retrievable**; Groq's is contractual but snippet-only and its free-plan ZDR eligibility is unconfirmed `[36][42][44][46][55][56][Low]`. These are recorded as gaps, not as clearances.
- **DeepSeek's privacy policy explicitly excludes applications on its open platform**, leaving API inputs in an unresolved zone even though the policy's China storage and training language is clear `[26][Medium]`.
- **Together AI free endpoints and Cohere trial caps** could not be confirmed beyond the pricing page statements `[59][60][61][Low]`.
- **Vendor prices change.** The X-link premium, the Gemini 3.8 Flash introductory rate and the 12 January 2027 Gemini 4 cache-write multiplier show that per-token prices and price shapes move; the price registry must store `effective_from`, `source_url` and `retrieved_on` and the ledger must record every top-up's real exchange rate `[1][11][74]`.
- **The project's own figures** (2,867 passing tests in 1,202 s; baseline commit `4c8f99b`) are from the Phase 1 evidence recorded 2026-12-13; re-run the suite after each migration step `[79]`.

---

## Methodology

**Phase 0 (clarify).** Four questions were put to the owner and answered: scope "now → target"; model budget "best within budget"; deliverable "report + migration plan"; local mode "replace entirely". Those answers are binding on this report.

**Phase 1 (scope).** The question was decomposed into six areas: (1) the product as built and its target; (2) the local model's footprint in code; (3) Google/Gemini pricing, terms, lifecycle and features; (4) other paid vendors' pricing and terms; (5) free and low-cost routes and their limits; (6) quality, factuality and lifecycle evidence. Depth: standard.

**Phase 2 (retrieve).** Five parallel retrieval agents ran on 2026-12-15: Gemini/Google; paid rivals (OpenAI, Anthropic, DeepSeek, Alibaba/Qwen, Mistral, xAI and Tier 2/3 roundups); free routes (Cloudflare, Groq, Cerebras, Hugging Face, OpenRouter, GitHub Models, Cohere, Together); quality and lifecycle (Artificial Analysis, arXiv, Vectara, LiveBench, deprecation policies, data-retention terms); and a read-only map of the LexBrief code and test surface. A gap-fill wave of two agents followed on the levers identified in Phase 3: free-tier data terms and rate limits, and lifecycle/backoff/benchmark data. A verification agent then fetched the primary pages for the ten highest-impact claims (prices of Gemini 3.5/2.5 Flash-Lite, cached input and batch discount, 3.1 Flash-Lite shutdown date, Gemini free/paid data-use terms, gpt-6-luna price, Haiku 5.5 tiered price, GitHub Models retirement, Workers AI free allocation, Groq free limits, Anthropic batch and cache multipliers). Result: **10 SUPPORTED, 0 PARTIAL, 0 UNSUPPORTED, 0 NOT CHECKED**.

**Sources.** 82 entries: vendor pricing pages, terms, deprecation tables, rate-limit and data-use pages, model cards and documentation (Tier 1); one trade-press item (Tier 2); forum threads, aggregators and vendor/third-party blogs (Tier 3); and LexBrief's own Phase 0/1 evidence files as primary internal sources (Tier 1 for project facts). All web sources accessed 2026-12-15.

**Confidence and triangulation.** `[High]` requires a fetched Tier 1 source, and in this report the verified pricing/terms claims were additionally spot-checked by the verification pass. `[Medium]` covers single-source Tier 1 claims not spot-checked, official snippets not fetched, or Tier 3 snippets corroborated elsewhere. `[Low]` covers unverified or absent evidence and is stated as a gap, not filled by inference.

**Gaps and honest degradation.** LiveBench returned no content; the Artificial Analysis leaderboard is JS-rendered, exposes no hallucination column, and its "Max" rows carry reasoning-effort settings not comparable to base prices; Vectara's HHEM leaderboard was located but not fetched; Gemini's free-tier interactive limits and its official retry/troubleshooting wording were not retrievable; the official per-model structured-output lists for Haiku 5.5 and gpt-6-luna were not captured; Cloudflare/Cerebras/OpenRouter/Hugging Face data-use wording was not retrievable; Together free endpoints and Cohere trial caps were not confirmed. Google's documentation URLs redirected from `ai.google.dev/gemini-api/…` to `aistudio.google.com/docs/…` during retrieval and the bibliography cites the resolving URLs.

**Change footprint of this research.** This report is the only file written. LexBrief source, database, website, DNS, credentials and external accounts were not modified; no hourly task was run; nothing was committed to the repository.

---

## Bibliography

1. Google — Gemini API pricing — https://aistudio.google.com/docs/pricing (301 from https://ai.google.dev/gemini-api/docs/pricing) — accessed 2026-12-15 — Tier 1.
2. Google — Gemini API deprecations — https://aistudio.google.com/docs/deprecations (301 from https://ai.google.dev/gemini-api/docs/deprecations) — accessed 2026-12-15 — Tier 1.
3. Google — Gemini API terms — https://aistudio.google.com/docs/terms (301 from https://ai.google.dev/gemini-api/terms) — accessed 2026-12-15 — Tier 1.
4. Google — Gemini API models (Gemini 3.5 Flash-Lite model card) — https://ai.google.dev/gemini-api/docs/models — accessed 2026-12-15 — Tier 1.
5. Google — Gemini API rate limits — https://aistudio.google.com/docs/rate-limits (301 from https://ai.google.dev/gemini-api/docs/rate-limits) — accessed 2026-12-15 — Tier 1.
6. Google — Gemini API structured output — https://ai.google.dev/gemini-api/docs/generate-content/structured-output — accessed 2026-12-15 — Tier 1.
7. Google — Gemini API troubleshooting — https://aistudio.google.com/docs/troubleshooting — accessed 2026-12-15 — Tier 1.
8. Google AI Developers Forum — "Gemini API free tier unavailable — project marked restricted" — https://discuss.ai.google.dev/t/gemini-api-free-tier-unavailable-project-marked-restricted/204620 — accessed 2026-12-15 — Tier 3.
9. Google AI Developers Forum — "429 errors despite waiting after retryDelay" — https://discuss.ai.google.dev/t/429-errors-despite-waiting-after-retrydelay/96899 — accessed 2026-12-15 — Tier 3.
10. The Decoder — "Google's new Gemini tiers cut free users to its weakest model…" — https://the-decoder.com/googles-new-gemini-tiers-cut-free-users-to-its-weakest-model-and-lock-5-month-subscribers-out-of-pro/ — accessed 2026-12-15 — Tier 2.
11. OpenAI — API pricing — https://developers.openai.com/api/docs/pricing — accessed 2026-12-15 — Tier 1.
12. OpenAI — Deprecations — https://developers.openai.com/api/docs/deprecations — accessed 2026-12-15 — Tier 1.
13. OpenAI — Error codes — https://developers.openai.com/api/docs/guides/error-codes — accessed 2026-12-15 — Tier 1.
14. OpenAI — Rate limits — https://developers.openai.com/api/docs/guides/rate-limits — accessed 2026-12-15 — Tier 1.
15. OpenAI — Structured model outputs — https://developers.openai.com/api/docs/guides/structured-outputs — accessed 2026-12-15 — Tier 1.
16. OpenAI Developer Community — "gpt-6-luna occasionally returns an additional message item for structured outputs" — https://community.openai.com/t/gpt-6-luna-occasionally-returns-an-additional-message-item-for-structured-outputs/1401886 — accessed 2026-12-15 — Tier 3.
17. Anthropic — Claude pricing — https://platform.claude.com/docs/en/about-claude/pricing — accessed 2026-12-15 — Tier 1.
18. Anthropic — Rate limits — https://platform.claude.com/docs/en/api/rate-limits — accessed 2026-12-15 — Tier 1.
19. Anthropic — Structured outputs — https://platform.claude.com/docs/en/build-with-claude/structured-outputs — accessed 2026-12-15 — Tier 1.
20. Anthropic — Claude Haiku 5.5 overview — https://platform.claude.com/docs/en/models/haiku-5-5/overview — accessed 2026-12-15 — Tier 1.
21. Anthropic — "Introducing Claude Haiku 5.5" — https://www.anthropic.com/claude-haiku-5-5 — accessed 2026-12-15 — Tier 1.
22. Anthropic — "I have a zero data retention agreement with Anthropic. What products does it apply to?" — https://privacy.claude.com/en/articles/8956058-i-have-a-zero-data-retention-agreement-with-anthropic-what-products-does-it-apply-to — accessed 2026-12-15 — Tier 1.
23. Claude Docs — Data usage — https://code.claude.com/docs/en/data-usage — accessed 2026-12-15 — Tier 1.
24. LiteLLM Models — Claude Haiku 5.5 API pricing — https://models.litellm.ai/models/claude-haiku-5-5 — accessed 2026-12-15 — Tier 3.
25. DeepSeek — Models & pricing — https://api-docs.deepseek.com/quick_start/pricing — accessed 2026-12-15 — Tier 1.
26. DeepSeek — Privacy Policy — https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html — accessed 2026-12-15 — Tier 1.
27. DeepSeek — Terms of Use — https://cdn.deepseek.com/policies/en-US/deepseek-terms-of-use.html — accessed 2026-12-15 — Tier 1.
28. Alibaba Cloud Model Studio — Model pricing — https://www.alibabacloud.com/help/en/model-studio/model-pricing — accessed 2026-12-15 — Tier 1.
29. Mistral AI — Pricing (and docs) — https://mistral.ai/pricing/ · https://docs.mistral.ai/inference/pricing — accessed 2026-12-15 — Tier 1.
30. xAI — Models — https://docs.x.ai/docs/models — accessed 2026-12-15 — Tier 1.
31. OpenRouter — "GPT-6 Luna: API pricing & benchmarks" — https://openrouter.ai/openai/gpt-6-luna — accessed 2026-12-15 — Tier 3.
32. Hardshell — "DeepSeek, Grok, Mistral, Perplexity data policies" — https://hardshell.ai/deepseek-grok-mistral-perplexity-data-policies — accessed 2026-12-15 — Tier 3.
33. Cloudflare — Workers AI pricing — https://developers.cloudflare.com/workers-ai/platform/pricing/ — accessed 2026-12-15 — Tier 1.
34. Cloudflare — Workers AI limits — https://developers.cloudflare.com/workers-ai/platform/limits/ — accessed 2026-12-15 — Tier 1.
35. Cloudflare — Changelog (2026-07-28): select models require Workers Paid — https://developers.cloudflare.com/changelog/post/2026-07-28-models-require-workers-paid/ — accessed 2026-12-15 — Tier 1.
36. Cloudflare — Workers AI data usage — https://developers.cloudflare.com/workers-ai/platform/data-usage/ — accessed 2026-12-15 — Tier 1.
37. Cloudflare — AI Gateway docs — https://developers.cloudflare.com/ai-gateway/ — accessed 2026-12-15 — Tier 1.
38. Cloudflare — AI Gateway pricing — https://developers.cloudflare.com/ai-gateway/reference/pricing/ — accessed 2026-12-15 — Tier 1.
39. Cloudflare — AI Gateway rate limiting — https://developers.cloudflare.com/ai-gateway/features/rate-limiting/ — accessed 2026-12-15 — Tier 1.
40. Cloudflare Blog — "Unifying Workers AI and AI Gateway into a single AI control plane" — https://blog.cloudflare.com/workers-ai-gateway-unification/ — accessed 2026-12-15 — Tier 3.
41. Groq — Rate limits — https://console.groq.com/docs/rate-limits — accessed 2026-12-15 — Tier 1.
42. Groq — Services Agreement — https://console.groq.com/docs/legal/services-agreement — accessed 2026-12-15 — Tier 1.
43. Groq — "Your Data in GroqCloud" — https://console.groq.com/docs/your-data — accessed 2026-12-15 — Tier 1.
44. Groq — Policies & Notices archive — https://console.groq.com/docs/legal/archive/ — accessed 2026-12-15 — Tier 1.
45. Cerebras — Rate limits — https://inference-docs.cerebras.ai/support/rate-limits — accessed 2026-12-15 — Tier 1.
46. Cerebras — Terms of Use — https://www.cerebras.ai/terms-of-service — accessed 2026-12-15 — Tier 1.
47. Cerebras — Privacy Policy — https://www.cerebras.ai/privacy-policy — accessed 2026-12-15 — Tier 1.
48. Hugging Face — Inference Providers pricing — https://huggingface.co/docs/inference-providers/pricing — accessed 2026-12-15 — Tier 1.
49. Hugging Face — PRO subscription — https://huggingface.co/subscribe/pro — accessed 2026-12-15 — Tier 1.
50. Hugging Face Forum — "I can't use the service anymore" — https://discuss.huggingface.co/t/i-cant-use-the-service-anymore/174970 — accessed 2026-12-15 — Tier 3.
51. OpenRouter — Pricing — https://openrouter.ai/pricing — accessed 2026-12-15 — Tier 1.
52. OpenRouter — `openrouter/free` — https://openrouter.ai/openrouter/free — accessed 2026-12-15 — Tier 1.
53. OpenRouter — API limits — https://openrouter.ai/docs/api-reference/limits — accessed 2026-12-15 — Tier 1.
54. OpenRouter — FAQ — https://openrouter.ai/docs/faq — accessed 2026-12-15 — Tier 1.
55. OpenRouter — Privacy Policy — https://openrouter.ai/privacy — accessed 2026-12-15 — Tier 1.
56. OpenRouter — Zero Data Retention guide — https://openrouter.ai/docs/guides/features/zdr — accessed 2026-12-15 — Tier 1.
57. GitHub — GitHub Models — https://docs.github.com/github-models — accessed 2026-12-15 — Tier 1.
58. GitHub — "Prototyping with AI models" — https://docs.github.com/en/github-models/use-github-models/prototyping-with-ai-models — accessed 2026-12-15 — Tier 1.
59. Cohere — Pricing — https://cohere.com/pricing — accessed 2026-12-15 — Tier 1.
60. Cohere — Rate limits — https://docs.cohere.com/docs/rate-limits — accessed 2026-12-15 — Tier 1.
61. Together AI — Pricing — https://www.together.ai/pricing — accessed 2026-12-15 — Tier 1.
62. Pryv — "Does Cloudflare Workers AI train on your code? (2026)" — https://www.pryv.ai/ai-tools/cloudflare-workers-ai — accessed 2026-12-15 — Tier 3.
63. Humla — "Groq data retention (2026)" — https://humla.team/blog/groq-data-retention-policy — accessed 2026-12-15 — Tier 3.
64. Artificial Analysis — Model leaderboard — https://artificialanalysis.ai/leaderboards/models — accessed 2026-12-15 — Tier 1.
65. Artificial Analysis — Google models — https://artificialanalysis.ai/models/creators/google — accessed 2026-12-15 — Tier 1.
66. arXiv 2509.07968 — SimpleQA Verified — https://arxiv.org/abs/2509.07968 — accessed 2026-12-15 — Tier 1.
67. arXiv 2604.25359 — structured-output benchmark (schema compliance vs value accuracy) — https://arxiv.org/abs/2604.25359 — accessed 2026-12-15 — Tier 1.
68. Vectara — hallucination-leaderboard (HHEM) — https://github.com/vectara/hallucination-leaderboard — accessed 2026-12-15 — Tier 1.
69. LiveBench — https://livebench.ai/ — accessed 2026-12-15 — Tier 1 (no content retrieved).
70. Klevere.ai — "AI hallucination rate: benchmarks across models in 2026" — https://www.klevere.ai/blog/ai-hallucination-rate-benchmarks — accessed 2026-12-15 — Tier 3.
71. Safeguard.sh — "Batch API discounts: Anthropic, OpenAI, Gemini" — https://safeguard.sh/resources/blog/batch-api-discounts-anthropic-openai-gemini — accessed 2026-12-15 — Tier 3.
72. LeanOpsTech — "Prompt caching: OpenAI, Claude, Gemini" — https://leanopstech.com/blog/prompt-caching-openai-claude-gemini/ — accessed 2026-12-15 — Tier 3.
73. LexBrief — `docs/phase0/PROJECT_BASELINE.md` — read-only baseline audit, 2026-12-13 — Tier 1 (internal primary).
74. LexBrief — `docs/phase0/COST_FORECAST.md` — measured unit prices and scenarios, 2026-12-13 — Tier 1 (internal primary).
75. LexBrief — `docs/phase0/IMPLEMENTATION_BACKLOG.md` — Phase 1–11 implementation backlog, 2026-12-13 — Tier 1 (internal primary).
76. LexBrief — `docs/phase0/CLOUD_MIGRATION_ARCHITECTURE.md` — Tier 1 (internal primary).
77. LexBrief — `docs/phase0/CURRENT_DATABASE_AND_MIGRATION_REPORT.md` — Tier 1 (internal primary).
78. LexBrief — `docs/phase0/API_AND_CREDENTIAL_REQUIREMENTS.md` — Tier 1 (internal primary).
79. LexBrief — `docs/phase1/P1_EVIDENCE.md` — baseline tag and clean-clone suite record, 2026-12-13 — Tier 1 (internal primary).
80. LexBrief — `docs/phase0/TECHNICAL_DEBT_REPORT.md` and direct read-only code map of `lexbrief/` and `tests/` (file and line references in Sections 1.3 and 4) — Tier 1 (internal primary).
81. LexBrief — `docs/phase0/CODE_REUSE_AND_REPLACEMENT_MAP.md` — Tier 1 (internal primary).
82. LexBrief — `docs/phase0/EXISTING_FEATURE_INVENTORY.md` — Tier 1 (internal primary).

---

## Source Extracts

The following verbatim short quotes were the basis of specific claims above.

- Gemini paid versus free data use: the pricing table's label is "Used to improve our products", with "Yes" for Free and "No" for Paid; the terms state "When you use Paid Services… Google doesn't use your prompts." `[3]`
- Gemini deprecation dates: "The shutdown dates listed in the table indicate the earliest possible dates on which a model might be retired." `[2]`
- Gemini rate-limit page: "Specified rate limits are not guaranteed and actual capacity may vary." `[5]`
- Anthropic retry guidance: "When the response has a retry-after header, wait that many seconds before retrying." and, for ramp limits, "Hold your traffic at a level where requests succeed, then increase it by at most one step per minute." `[18]`
- OpenAI error guidance: "429 - Rate limit reached for requests … Solution: Pace your requests and follow the Retry-After header" `[13]`; rate-limit guide: "The SDK increases the delay between attempts when it retries a request after a temporary error, such as a rate limit (HTTP 429) or model overload (HTTP 503)." `[14]`
- Anthropic batch and cache: batch offers "a 50 percent discount on both input and output tokens"; cache reads use "the standard 0.1x multiplier." `[17]`
- Haiku 5.5 positioning: "Claude Haiku 5.5 is built for high-volume, latency-sensitive work such as classification, routing, extraction, and subagent tasks." `[20]`
- Haiku 5.5 announcement (7 Oct 2026): "Cache reads now cost 50% less: $0.10 per million tokens" (about Sonnet 5.5; shows cache pricing is moving). `[21]`
- GitHub Models: "As of July 30, 2026, GitHub Models has been fully retired." `[57]`
- Cloudflare Workers AI free allocation: "Our free allocation allows anyone to use a total of 10,000 Neurons per day at no charge." `[33]`
- Groq contract: "Groq is not permitted to use Inputs or Outputs for training or fine-tuning any AI Model Services or other models, unless explicitly…" `[42]`; archive: "Eligible Customers may enable Groq's zero data retention setting in the Console…" `[44]`
- DeepSeek privacy policy: "we directly collect, process and store your Personal Data in People's Republic of China"; purposes include "to train and improve our technology, such as our machine learning models and algorithms." `[26]`
- Cohere trial keys: "API calls made from a Trial API key will be free." `[59]`; "Trial keys are free but limited in usage." `[60]`
- Cloudflare Workers AI data usage (snippet): "Cloudflare processes certain customer data to provide Workers AI, subject to our Privacy Policy…" `[36]`
- Structured outputs: "near-perfect schema compliance, yet the best Value Accuracy (exact leaf-value match)" still lags `[67]`; gpt-6-luna report: "Only one item holds the schema-valid JSON." `[16]`; OpenRouter model page: "It also supports structured outputs via a JSON schema in response_format." `[31]`
- Phase 0 baseline on reliability: "92 of 153 runs were abandoned, mostly by console-close or maintenance reconciliation." `[73]`
- Cost forecast on the real risk: "the real risk is not the totals; it is unmeasured usage." `[74]`
- Phase 1 clean-clone record: "2,867 passed in 1202.00s (0:20:01)", "EXIT=0 DURATION=1227s." `[79]`
