# Deep Research: Goals of the Target Platform — LexBrief / Mohith's Brief
> Generated 2026-12-15 | Depth: standard | Sources: 87

**Research question.** Explain the goals of LexBrief / Mohith's Brief: what the target platform is meant to be, which outcomes and guardrails the owner's specification defines, and whether those goals stand up against the platform and price terms in force on 15 December 2026. **Scope (Phase 0 answers):** target platform only — the intended end state from the Master Execution Prompt and its addendum, now extended by the mandatory Indian Legal Intelligence requirement received on 15 December 2026. Binding frames: the AI/API ceiling is INR 1,000/month with a INR 640 warning and a INR 800 automation hard stop; the hosting ceiling is INR 500/month; no purchases, recharges or upgrades without the owner; the existing local tool and the earlier migration report remain untouched, and this report is extended in place where the legal module belongs. All web facts below were read or probed on 15 December 2026 and cited to the page that stated them; all project facts are cited to the owner's specification documents or the Phase 0 audit files in `C:\LexBrief\docs`.

## TL;DR

The goal of LexBrief / Mohith's Brief is to become an autonomous personal-branding and editorial operating system: a cloud workflow that discovers topics, researches and verifies them, writes an original website article plus platform-specific posts for four social channels, schedules and publishes them under budget and approval gates, and reports real performance — with the owner's laptop switched off [1][2]. The specification is unusually complete about that goal and its guardrails — a INR 1,000/month AI ceiling, one publisher per channel, "no invented facts", and a rule that nothing short of the real end-to-end action counts as proof — but none of it is built yet: the acceptance matrix records no passing row, the installed product has produced zero publications and pins its budget at INR 0 in code, and mohithbrief.in is a parked hosting placeholder [5][10][11]. Four contradictions inside the owner's own documents — the autopilot default, which tool publishes which channel, the INR 0 policy versus the INR 1,000 budget, and who writes when the laptop is off — must be settled before Phase 1 can be called done, because each one changes what "done" means [1][2][3][4]. The mandatory addendum of 15 December 2026 raises the goal again: a continuously running Indian legal-intelligence system over courts, legislatures, gazettes and regulators [40], and an access probe of its named sources shows the gap between the spec and the sources is real — only the Delhi High Court judgment index, the India Code repository API, the eGazette search form and feeds or indexes from RBI, SEBI, CBDT and most regulators can be monitored automatically today, while the Supreme Court report series, the eCourts and High Court services portals and the tribunal order searches sit behind CAPTCHAs or JavaScript shells and must be registered as partially monitored rather than claimed as covered [40][52][54][56][57][68][70][74][76].

## Executive Summary

The owner's specification defines the product in one sentence as "an autonomous personal branding and editorial operating system" built on twelve functions that form one chain: discover, research, verify, write, edit, create media, adapt, approve, publish, analyse and improve [1]. The website mohithbrief.in is the anchor publication channel; the four social destinations are LinkedIn (personal profile), Instagram (Creator account), YouTube (Shorts) and X (personal profile) [1][2]. One researched topic must multiply into a website article, a LinkedIn post, an X post, an X thread where useful, an Instagram carousel or Reel script, a YouTube Shorts script and a newsletter excerpt, each adapted to the platform, linked to a parent content record, and published under one active publisher per channel [1][2].

Three publishing modes are specified (Review-only, Auto-schedule, Full autopilot), with full autopilot as the default for "approved low-risk educational and evergreen categories" and mandatory human review for criminal allegations, active litigation, sensitive political developments, unverified breaking news, potentially consequential financial statements, unsettled legal questions and unapproved personal opinions or experiences [1]. The delivery vehicle is a native Windows PySide6 application acting as the control centre for a cloud engine (private GitHub repository, GitHub Actions, Cloudflare Workers, D1, R2 and Pages), with a cloud AI model as "the primary AI brain" [1][4].

Two rules dominate the specification. The first is money: an AI/API ceiling of INR 1,000/month (warning INR 640, operational hard stop INR 800, protected reserve INR 200), hosting no more than INR 500/month, a central pricing registry, a dedicated X cost ledger, and no automatic top-up, recharge or upgrade [1][2][8]. The second is proof: "A dashboard, mockup, successful API test or generated article is not sufficient proof of product completion" [1]; a test row passes only when the real end-to-end action happened and left a checkable artefact, and "Blocked is an honest result" [5].

Against the December 2026 vendor facts, the goals are achievable on free and pay-per-use terms, with three hard spots. X now charges $0.015 per text post but $0.200 per post containing a URL, which consumes the INR 100 X allocation if link posts are frequent [12]. GitHub Actions schedules can be delayed or dropped and run no faster than every five minutes, so "full autopilot" depends on a persistent, idempotent job engine rather than on the scheduler alone [1][31]. And the Gemini free tier uses content to improve products while the paid tier does not, so the rule against sending unpublished material to a free-tier endpoint effectively makes paid inference compulsory for drafting [1][34].

The Indian legal-intelligence addendum of 15 December 2026 adds a second product inside the first: a continuously running monitor over nineteen categories of legal development, with the Bill, the assented Act, the gazetted Act and the law in force kept as four distinct states [40]. Section 4 tests that specification against the real sources and finds a feasibility split: Delhi High Court, India Code, eGazette and most regulator feeds can be monitored automatically today, while the Supreme Court report series, the eCourts and High Court services portals and most tribunal searches are CAPTCHA- or JavaScript-gated and must be registered as partially monitored rather than claimed as covered [40][52][53][54][55][57][68][70][74][76].

## 1. Status Quo [Confidence: High]

### 1.1 The goal as the owner defines it

The Master Execution Prompt states the purpose directly: build "an autonomous personal branding and editorial operating system" that discovers topics, monitors news and primary sources, researches, verifies claims, produces original articles, adapts content to platforms, produces branded graphics and videos, manages the website, publishes and schedules, collects analytics, learns from feedback and plans subsequent content [1]. The same prompt reduces the purpose to a single operating sequence — DISCOVER, RESEARCH, VERIFY, WRITE, EDIT, CREATE MEDIA, ADAPT, APPROVE, PUBLISH, ANALYSE, IMPROVE — and states the user-facing goal plainly: "to minimise manual daily work while maintaining editorial credibility and personal brand authenticity" [1].

Two statements fix the ceiling of the ambition. "The primary AI brain must be cloud-based," and "The ultimate target is cloud-based Full Autopilot," with the "complete research and content-production process" required to execute in the cloud "not only the publishing process" [1]. The owner "should be able to switch off the laptop without stopping scheduled work" and "should not have to approve every ordinary educational post after the system has been calibrated" [1]. Both sentences are goal statements: they describe the intended end state, not an existing capability, and the acceptance matrix that accompanies them lists them as criteria still unmet [1][5].

The Brand Studio anchor is the positioning "MOHITH / LAW. BUSINESS. TECHNOLOGY." with four content pillars — Indian law and regulation (35%), law, business and technology (30%), business and financial intelligence (20%), building and learning in public (15%) — and five recurring series (The Legal Signal; Boardroom & Bytes; One Judgment, One Lesson; Building Mohith's Brief; The Weekly Brief) [1]. The identity record is versioned and stores biography, education, experience, skills, projects, achievements, pillars, audience, editorial preferences, writing examples, approved first-person experiences, restricted topics and brand assets, with absolute prohibitions on inventing achievements, credentials, work experience, publications, opinions, first-person stories, social interactions or project progress [1]. The addendum keeps the same doctrine for the website: automated drafts are allowed, but homepage, biography, domain, DNS, theme, navigation, plugin, migration and branding changes need explicit owner approval, and the AI "may suggest these changes but cannot silently apply them" [2].

### 1.2 What exists today

The Phase 0 baseline measured the installed product and found a real, tested local editorial tool — 133 Python files, 70,166 lines, 66 panel routes, 92 test files — with an empty publication record: 0 publications, 92 of 153 runs abandoned, a zero-rupee policy pinned in code, and no cloud execution of any kind [11]. At the time of that measurement there was no Git history to compare against, which is why the audit recorded that "there is no commit history to compare against" [11]. The acceptance matrix, built in the same read-only audit with evidence rules attached to every row, reports that no row had passed, and gives the reasoning a name: "Blocked is an honest result" [5].

The website is not a CMS and not a blog to migrate. The Phase 0 website audit measured mohithbrief.in resolving to BigRock shared hosting with a placeholder page, a `CN=*.bigrock.com` certificate that does not match the domain, a robots.txt that disallows all crawling and a sitemap response that is not XML; its conclusion is that "this is a parked domain on shared hosting, not a website with a CMS" [10]. The baseline draws the consequence for the website goals: "the website is a build, not a migration" [11]. This matters for the goal set because the addendum makes a full backup mandatory before any structural change and offers two routes — an existing WordPress site or an existing custom/static site — and neither route has a subject here; there is nothing to back up and nothing to migrate [2][10]. The audit accordingly recommends a new build, Option A: Astro with Markdown/MDX content deployed to Cloudflare Pages [10].

A planning layer already exists around these findings: a separate, inert eleven-phase cloud backlog from P1-01 to P11-04 kept apart from the hourly operational backlog, with method, dependencies, owner inputs, cost and closing evidence per task [6]; a cloud migration architecture [4]; a cost forecast built from measured unit prices [8]; a risk register with per-phase rollback [9]; and a register of the eleven credentials the owner must create, with the rules "No secret in the repo, the executable, a log, a D1 text column, or a screenshot" and "The desktop never holds a platform token" [7]. The plan document for the addendum translates the X and website expansion into workstreams B11 to B15 and flags its conflicts for owner decision rather than resolving them [3]. None of these documents changes the product; they define the goal and the order in which it is to be reached.

### 1.3 What the goal requires: the specified architecture

The desktop side is fixed: Python 3.11 with PySide6 and Qt 6 Widgets, SQLite for local cache and an HTTPS application API, explicitly not Electron, Chromium, a browser dashboard or WebView as the main UI [1]. The addendum adds a sixteen-destination navigation: Autopilot Control, Brand Studio, News Intelligence, Research and Evidence, Editorial Studio, Website Management, SEO and Search Console, LinkedIn Studio, Instagram Studio, YouTube Studio, X Studio, Publishing Calendar, Media and Video Studio, Analytics, API and Cost Management, and Security and System Health, each connected to real cloud services and stored data [2]. The desktop is a control centre; it must not run the heavy editorial workload locally [1].

The cloud side is equally specific. A private GitHub repository holds the code and content; GitHub Actions hosted Python runners perform the scheduled research, AI content generation, validation, media production and publishing preparation; Cloudflare Workers provide the authenticated API, job control, configuration and status endpoints within their 10 ms CPU allowance, and are barred from executing heavy Python jobs; Cloudflare D1 stores structured records, content, research, evidence, the publishing ledger, workflow status and API usage; Cloudflare R2 stores media, thumbnails, videos, generated assets and backups; Cloudflare Pages serves the website [1][4]. Because "GitHub scheduled workflows can be delayed or dropped", the prompt requires persistent job state, catch-up execution, idempotency, retry, monitoring and failure reporting [1]. The architecture document states the same requirement as "PC-off autonomy. The editorial loop must run with the laptop shut," and adds the idempotency key that every external write must carry: `parent_id + channel + variant + revision` [4].

The channel goal is a four-destination publishing network with one publisher per channel. The prompt requires working Instagram Creator, LinkedIn via an authorised provider or documented manual fallback, YouTube Shorts and X/Twitter publishing, and it states that one channel must have "exactly one active publisher at a time" via a provider-switch setting with permanent duplicate prevention keyed by parent content ID and destination [1][3]. The addendum fixes the routing for the current plan: the official X API is the default X connector "to retain the three-channel Buffer Free arrangement", with Buffer Free used for Instagram Creator, LinkedIn profile and YouTube Shorts, because "the current Buffer Free channel limit is three connected channels" and "do not assume four channels are included" [2]. The direct X path uses OAuth 2.0 user-context authorisation with PKCE and a dedicated X cost ledger [2]. X cadence is set at 4–6 original posts per week and roughly one substantial thread per week, with no automated engagement spam [2].

The content goal is multiplication from one parent. For a selected research topic the platform produces an original website article, a LinkedIn post, an X original post, an X thread where useful, an Instagram carousel or Reel, a YouTube Shorts script and video, and a newsletter excerpt, each with its own parent content ID, research dossier ID, evidence references, channel, format, revision, approval state, scheduling information and publication URL, and each adapted rather than copied ("Do not post the same identical text everywhere") [1][2]. The creative layer is Python, Pillow, SVG, FFmpeg and reusable templates, starting with 30–90 second educational videos, with paid video generation disabled by default [1]. Cadences are LinkedIn three posts per week, Instagram two posts per week, YouTube Shorts one video per week, website one researched article per week, and one weekly newsletter digest [1].

### 1.4 The budget and the proof rule

The financial goal is a ceiling, not an authorisation to spend. AI and API together may not exceed INR 1,000 per month, allocated as INR 400 for text and reasoning, INR 150 for image generation, INR 100 for paid research/search, INR 100 for the X API, INR 50 for experiments and a INR 200 protected reserve; hosting may not exceed INR 500 per month inclusive of taxes and currency charges, for a total planned ceiling of INR 1,500 per month [1][2]. Tracing is mandatory: a central pricing registry records provider, model, endpoint, unit, quantity, estimated and actual cost, currency, INR conversion, date, workflow and monthly total, and X usage is recorded by request, endpoint, usage unit and date; no API cost may be hard-coded [1][2]. The warning sits at INR 640 and the operational hard stop at INR 800; the forecast document states the rule that follows from it — "The reserve is protected: automation may spend only up to INR 800" — and the backlog states that the system "does not schedule a purchase. Every paid step is an owner action" [6][8]. Automatic top-up, automatic recharge, unapproved subscription, automatic upgrade and purchasing a paid theme or plugin are all forbidden [1][2][8]. The forecast's summary of the real risk is itself a goal statement worth preserving: "The real risk is not the totals; it is unmeasured usage" [8].

The completion goal is defined by acceptance tests rather than by features shipped. The prompt lists twenty final acceptance criteria, from browser-independent desktop launch to a reliable weekly report [1]; the addendum adds eight X tests, thirteen website tests and eight integrated tests — including that "the whole workflow continues while the local PC is switched off" [2]. The prompt sets the standard: "A dashboard, mockup, successful API test or generated article is not sufficient proof of product completion"; the matrix restates it and adds that mocked or fixture artefacts invalidate a pass [1][5]. The security goal that underpins it is a short list of absolutes: private repository, encrypted secrets, an authenticated application API, signed job requests, rate limiting, idempotency, audit logs, secret redaction, token revocation, key rotation, database and R2 backups, key recovery and the rule that no API key appears in source code or the executable [1][7]. The risk register's stance is the working assumption of the whole programme: "the local LexBrief keeps working while the cloud is built" and "Free tiers are not contracts" [9].

## 2. Emerging Trends [Confidence: Medium]

### 2.1 Social platforms: publishing APIs that are open to self-serve, and priced per call

The December 2026 terms of the four social channels look far more favourable to the goal than a subscription reading of these platforms would suggest. X operates pay-per-use pricing with no subscription tiers: a Post Create request for a text post with no URL costs $0.015, the same request carrying a URL costs $0.200, and credits are prepaid, "No subscriptions—pay only for what you use" [12]. Reads are metered separately (Posts $0.005 per resource, User $0.010 per resource), and pay-per-usage plans are "capped at 3 million Post reads per monthly billing cycle" [12]. User-context OAuth 2.0 Authorization Code with PKCE is supported for authentication, which is the mechanism the specification names [1][13]. This structure fits the goal's X cadence — seventeen to twenty-six low-cost text posts a month is small change — but it punishes link posts: the URL surcharge is 13.3 times the text price [12].

Buffer's API is available on every current plan including Free, with one API key and one app client on Free and rate limits of 150 requests per 15 minutes, 600 per 24 hours and 1,000 per channel up to 3,000 per 30 days [14]. The Free plan's channel limit is confirmed by Buffer's help centre: "our Free plan supports connections for up to three channels at once", with a lifetime connection limit per social network [15]. That is exactly the three-channel arrangement the addendum designs around — Instagram, LinkedIn and YouTube on Buffer, X on the official API [2]. Meta's Instagram Content Publishing API accepts professional accounts and supports single images, carousels of up to 20 items and Reels via `media_type=REELS`, but it has no native scheduling endpoint: a media container that is not published within 24 hours expires [16]. The same official document states two different daily limits — "limited to 100 API-published posts within a 24-hour moving period" in one place and "Accounts are limited to 50 published posts within a 24-hour period" in another [16]; at two posts a week either figure is irrelevant, but the inconsistency shows why vendor terms should be re-read before relying on them. YouTube's Data API now allocates by method: "100 search.list calls, 100 videos.insert calls, and 10,000 units per day combined for all other endpoints", with videos.insert and search.list each costing one unit inside their own 100-per-day bucket, thumbnails priced at 50 units and captions at 400 units from the shared pool [17]. The old model of roughly six uploads a day no longer applies; the default project allows up to 100 uploads a day, well above the one Shorts video a week the goal asks for [1][17]. LinkedIn's self-serve path is confirmed by Microsoft Learn: adding the "Share on LinkedIn" product to an app "will grant you `w_member_social`", which lets the app "post, comment and like posts on behalf of an authenticated member" [18][19]. That is posting to the member's own personal profile, which is precisely the destination in the specification [1].

For the SEO goal, the Search Console API's published limits are generous at this scale: URL Inspection is limited to 2,000 queries per day and 600 per minute per site, and Search Analytics to 1,200 queries per minute per site and per user, with per-project ceilings far above anything one owner will generate [20]. The absence of a documented row limit on the page retrieved does not change that picture.

### 2.2 Cloud primitives: thin compute, explicit free-tier ceilings and real enforcement

Cloudflare's free tier matches the architecture the prompt prescribes, and the limits are public. Workers Free accounts get "a daily request limit of 100,000 requests, resetting at midnight UTC", returning Error 1027 when exceeded; CPU time is 10 ms per invocation for HTTP requests and Cron Triggers; the Free plan allows 5 Cron Triggers per account, 50 subrequests per request and 100 Workers [21]. CPU is what the plan charges for — "waiting on network requests (such as fetch() calls, KV reads, or database queries) does not count toward CPU time" — which is why the prompt's rule that Workers must not run heavy Python inside that allowance is sound design rather than pessimism [1][21]. Cron Triggers take standard five-field cron expressions at minute granularity in UTC, so the finest schedule a Worker can keep by itself is once per minute, and at most five such triggers exist per account on the free plan [21][22].

Cloudflare Pages Free allows 500 builds per month, one concurrent build, a 20-minute build timeout, 20,000 files per site, 25 MiB per file and 100 custom domains, and "requests to Pages Functions count toward your Workers plan request quota and CPU limits" [23]. Cloudflare's product page states that all plans include unlimited sites, seats, requests and bandwidth, though that figure comes from the marketing page rather than the limits page [24]. For the goal's deployment pipeline, the important recent fact is that Pages accepts a prebuilt directory directly: "Upload prebuilt assets to Cloudflare Pages using Wrangler or drag and drop", so the site can be built in Actions and deployed without a Git-integrated build; the documentation page now carries a note pointing new static deployments toward Workers Static Assets, a direction of travel worth watching [25][26]. This is also the deployment mechanism the existing local product already uses, which reduces the new work in the website goal [11].

D1's free tier is finite and, since 1 September 2026, actually enforced. Free accounts have 10 databases, 500 MB maximum database size, 5 GB storage per account and 50 queries per Worker invocation [27]; the D1 pricing page lists "Rows read, 5 million / day" and "Rows written, 100,000 / day" for the free plan [28]; and the changelog states that "beginning September 1, 2026, D1 queries on the Workers Free plan will fail when an account exceeds the daily row read or row write limits" [29]. For a single-owner content system the row allowances are ample, but the enforcement turns "free" into a budget that code must respect — the same discipline the prompt applies to rupees [1][29]. R2's free tier is 10 GB-month of storage, 1 million Class A operations per month and 10 million Class B operations per month with free egress, comfortably above the media volume of one weekly article and one Shorts video [30].

### 2.3 The scheduler, the AI brain, and the research providers

The cloud job engine the goal depends on is GitHub Actions, and its schedule event has properties the goal must absorb. The shortest interval for scheduled workflows is once every five minutes; scheduled runs can be delayed during periods of high load and "some queued jobs may be dropped"; scheduled workflows run only on the default branch, and in public repositories they are disabled after 60 days of inactivity [31]. The Free plan includes "2,000 CI/CD minutes/month" for private repositories per GitHub's pricing page, while the billing documentation says only that "the runner cost draws from your account or organization's included compute usage" [32][33]. Two thousand minutes is roughly 66 minutes a day — enough for several Python workflows a day, not enough to treat Actions as an always-on server, so the design must keep workflows short and event-driven. These are the facts behind the prompt's instruction to build persistent job state, catch-up execution, idempotency, retry, monitoring and failure reporting instead of trusting the scheduler [1].

The AI goal names Google Gemini as the primary provider with a "currently supported cost-effective Flash-Lite model as the default" and a model registry that allows model changes without changing editorial workflows [1]. On 15 December 2026 the Gemini Developer API pricing page lists three Flash-Lite tiers per million tokens: Gemini 3.5 Flash-Lite at $0.30 input and $2.50 output, Gemini 3.1 Flash-Lite at $0.25 input and $1.50 output, and Gemini 2.5 Flash-Lite at $0.10 input and $0.40 output [34]. The data-use line is the decisive one for this product: the free tier states that content is used to improve Google's products, while the paid tier states "Content not used to improve our products" [34]. The prompt's own rule — "Never send confidential unpublished material through a free-tier AI endpoint" — therefore bars the free tier from drafting unpublished articles, which means the "AI brain" goal has to be funded on the paid tier even at low volume [1][34].

For research, the free allowances of the two named providers line up with the goal's modest cadence. Tavily starts at "1,000 free API credits per month with no credit card required", with pay-as-you-go at $0.008 per credit beyond them [35][36]. Firecrawl's pricing page states "Free tier: 1,000 credits every month, refreshed monthly, no credit card required", about 1,000 pages, with the entry paid tier at $19/month for 5,000 credits [37]. One thousand credited pages a month is a plausible envelope for a weekly researched article plus daily monitoring, which is why the cost forecast could keep paid research at a INR 100 allowance [1][8][35][37]. At the exchange rate measured on the day — 1 USD = 91.9786 INR at 11:36 UTC on 15 December 2026, with Wise showing a 15 December low of 91.9963 and a 10 December high of 92.8038 — the rupee values in the owner's budget convert at roughly INR 92 per dollar, a little weaker than the INR 84–88 range assumed when the Phase 0 forecast was computed [8][38][39].

## 3. Critical Assessment [Confidence: Medium]

### 3.1 What the goals get right

The goal set is stronger than most product specifications because it separates the outcome from the evidence for the outcome. Defining completion as twenty criteria plus the addendum's twenty-nine additional tests, and declaring that a mock-up or a single successful API call is not proof, closes the most common failure of platform projects: a working demonstration that never becomes an operating system [1][2][5]. The guardrails also match the real constraints rather than wishing them away. The owner's documents already know that Buffer Free carries three channels, that Workers have a 10 ms CPU allowance, that the X API is metered, that the Instagram API publishes but does not schedule, and that D1's free tier is enforced; the design responses — a provider switch, a thin Worker, a per-request X cost ledger, Buffer scheduling, and query budgeting — are proportionate [1][2][4][21][29]. The "one active publisher per channel" rule with an idempotency key of `parent_id + channel + variant + revision` is the correct invariant for a system in which the same content can be pushed by more than one path; the planning document's warning that "Whatever is chosen, one channel has exactly one publisher" is the natural companion to the addendum's routing [1][2][3][4].

The integrity rules are equally well aimed. "Never invent professional achievements, credentials, work experience, publications, opinions, first-person stories, social interactions or project progress", never generate fictional citations or quotations, and never let a model self-certify its unsupported claims [1] are the constraints a personal brand cannot afford to lose. On the website side, "Do not claim indexing is guaranteed" and "Do not fabricate missing metrics" protect the owner from the two ways SEO and analytics tools usually mislead [2]. And the rule "Preserve all existing article versions" plus the mandatory owner approval for homepage, biography, DNS, theme, navigation and branding changes gives the brand a stable spine while the machine does the routine work [2].

### 3.2 Four contradictions that change what "done" means

The first contradiction is the autopilot default. The prompt's default is "Full autopilot for approved low-risk educational and evergreen categories", and it says the owner "should not have to approve every ordinary educational post after the system has been calibrated" [1]. The backlog's rollback for the scheduling task is "default review-only", and the risk register names the opposite hazard — approval fatigue, with the owner approving without reading [3][6][9]. These are not contradictory in principle: the prompt's own language ("after the system has been calibrated") implies a gate. But as written, one document says the system starts in autopilot for a category and another says the safe state is review-only until proven otherwise. The owner has to choose the initial mode explicitly; the evidence cannot choose it, because no golden-set calibration exists yet.

The second contradiction is which tool publishes which channel. The addendum routes Instagram Creator, LinkedIn and YouTube Shorts through Buffer Free and X through the official API, explicitly to keep the three-channel limit intact [2]. The prompt, written earlier, says to preserve the existing direct Instagram and YouTube adapters and says the platform must support them [1]. Running both paths for the same post would break the one-publisher rule: the planning document says so in as many words [3]. The vendor facts now show the Buffer route is available (API on Free, three channels at once) but say nothing about whether the owner's own Buffer account is accepted for each of the three channel types — an account-level test that remains an owner action [14][15]. The clean resolution is a provider switch: one channel, one publisher at a time, with the direct Instagram and YouTube adapters retained behind the same switch as a fallback rather than as a parallel route [1][2][3]. That resolution is compatible with every document; it still needs a recorded decision.

The third contradiction is the legacy INR 0 policy against the target budgets. The Phase 0 baseline found a zero-rupee policy pinned in code and database constraints prohibiting non-zero costs [11]. The target sets a INR 1,000 AI/API ceiling with a INR 400 text allocation and a paid-tier Gemini brain [1]. The prompt anticipates the collision: it says not to simply change a configuration flag, and to design a versioned budget migration and cost ledger instead [1]. Meanwhile the addendum plan document still repeats the older stance that inference and generation stay at INR 0 [3]. Until the policy is migrated deliberately — schema constraints relaxed in a versioned migration, ledger and pricing registry in place, hard stop enforced — the cloud AI goal cannot execute without either violating the installed policy or remaining permanently on a free tier that the prompt itself forbids for unpublished material [1][3][11][34].

The fourth contradiction is who writes when the laptop is off. The prompt requires the complete research and content-production process to run in the cloud, and its second acceptance criterion demonstrates research and drafting with the laptop shut; the architecture document states "PC-off autonomy. The editorial loop must run with the laptop shut" and the backlog keeps the full laptop-off proof as a task [1][4][6]. The addendum plan proposes a narrower promise — "the laptop writes and approves; a cloud outbox only sends what is already approved" — and asks the owner to accept it [3]. These two goals differ in cost and risk: the narrow promise needs only a scheduler and the Buffer/X queues, while the wide promise needs the full cloud research-and-writing loop with its evidence ledger and its INR 400 text budget. Both are defensible; they cannot both be the definition of success. The acceptance matrix's laptop-off row will pass under the wide definition and fail under the narrow one [5].

### 3.3 Smaller contradictions and drifting counts

Several smaller discrepancies would matter to anyone tracking progress by the documents. The prompt's X cost discussion quotes only the $0.015 text rate, while the measured price of a URL post is $0.200 [1][12]; a budget built on the smaller number understates link posts by a factor of 13.3. The addendum makes a full backup mandatory before structural change, yet the audited domain has no site to back up [2][10][11]. The addendum lists 16 navigation destinations and calls one "X Studio", while the desktop plan counts 25 workspaces and the prompt calls it "X / Twitter Studio" [1][2][3]. The supplied audit quoted in the prompt refers to 12 panel routes and "6 of 62" migration tasks, whereas the Phase 0 baseline measured 66 routes and a 63-task backlog [1][3][11]. The prompt's line about not assuming "79 independent AI agents" is echoed in the backlog but explained nowhere [1][3]. The website tooling section names Astro and Cloudflare Pages, while the addendum warns against forcing Astro onto the domain without evidence — a tension the website audit resolves by recommending Astro on Pages as Option A for a domain that hosts nothing [1][2][10]. None of these alone blocks the goal; together they show that the documents were written in several sittings and that the baseline, not the prose, is the authority on counts.

### 3.4 Budget arithmetic at December 2026 prices

The budget goal deserves an arithmetic check because the ceiling is a real constraint, not an aspiration. At the measured rate of about INR 92 per dollar, the AI/API ceiling of INR 1,000 is about $10.87 a month, the text allocation of INR 400 is about $4.35, the X allocation of INR 100 is about $1.09, and the hosting ceiling of INR 500 is about $5.44 [1][38][39].

For X, a text post costs $0.015, about INR 1.38, and a URL post costs $0.200, about INR 18.40 [12]. The INR 100 allocation therefore buys roughly 72 text posts, or roughly 5.4 URL posts if every post carried a link. The specified cadence of 4–6 original posts a week is about 17–26 posts a month, costing roughly INR 23–36 in text posts alone; a five-post thread adds about INR 6.90 at the text rate, so four threads a month add about INR 27.6 [1][12]. A month of 17–26 original posts plus four five-post threads, all text, lands near INR 51–63 and fits the allocation. Add four URL posts at INR 18.40 each — INR 73.6 — and the same month reaches about INR 125–137 and exceeds the INR 100 X line. The arithmetic supports the option the cost forecast already names: cap URL link posts at about two a month, draw them from another allocation, or raise the X line, within the unchanged INR 1,000 ceiling [8].

For the AI brain, the three Gemini Flash-Lite tiers span a wide range: per 1M tokens, Gemini 2.5 Flash-Lite costs $0.10 input and $0.40 output (about INR 9.20 and INR 36.8), Gemini 3.1 Flash-Lite $0.25 and $1.50 (INR 23.0 and INR 138.0), and Gemini 3.5 Flash-Lite $0.30 and $2.50 (INR 27.6 and INR 230.0) [34][38]. As an illustration only — the token counts are assumptions, not measurements — one article pass consuming 100,000 input tokens and 15,000 output tokens would cost about INR 1.47 on 2.5 Flash-Lite and about INR 6.21 on 3.5 Flash-Lite; the INR 400 text allocation would cover roughly 270 or 64 such passes a month respectively. The point is less the exact count than the shape: the cheapest paid tier leaves a wide margin under the warning at INR 640, and the paid tier is required for unpublished drafts because the free tier's content is used to improve products [1][34]. The forecast's scenarios of roughly INR 76–378 for AI and API combined remain the reference range once converted at the slightly weaker rupee [8].

For research, the free allowances carry most of the load: Tavily and Firecrawl each offer 1,000 credits a month, and the INR 100 paid-research allocation would buy on the order of 136 Tavily credits at $0.008, about INR 0.74 each, if paid credits are ever used [35][36][37]. For infrastructure, the ceiling of INR 500 is not threatened by the chosen stack: Workers at 100,000 requests a day, D1 at 5 million rows read and 100,000 written a day, R2 at 10 GB-month and Pages at 500 builds a month are all free-tier allowances [21][23][27][28][29][30]. The risk is not price; it is the forecast's own warning about unmeasured usage, which is why the cost ledger and hard stop are goal-level requirements rather than bookkeeping [1][8].

### 3.5 Reliability realities behind "full autopilot"

The most demanding goal — a cloud loop that runs with the laptop shut and still earns the word autopilot — depends on components whose published behaviour is best described as "usually". GitHub Actions schedules run no more often than every five minutes, can be delayed under load, and queued jobs may be dropped [31]. A pipeline that assumes a scheduled job always runs will silently skip a day; the prompt's remedy — persistent job state, catch-up execution, idempotency, retry, monitoring and failure reporting — is therefore not extra polish but the mechanism that makes the goal true [1]. The idempotency key that keeps a replayed job from publishing twice is the same key that prevents the same article from going out through two publishers [3][4].

The other components impose similar discipline. Instagram containers expire if not published within 24 hours, so a scheduled Publisher must own the timing, and the natural candidate is Buffer, whose rate limits of 150 requests per 15 minutes and 600 per day are far above the specified volume [14][16]. YouTube's default upload bucket of 100 videos a day is three orders of magnitude above the goal's one Shorts a week [1][17]. Workers' 10 ms CPU is sufficient for the authenticated API endpoints the architecture assigns to them and not for the Python editorial loop, which is why that loop runs in Actions [1][21][23]. D1's enforced daily row limits mean the job engine must treat rows read and written as a budget, and the enforcement since September 2026 is the evidence that "free tier" is not the same as "unlimited" [28][29]. The risk register's line that "Free tiers are not contracts" is the correct frame for all of this [9].

### 3.6 What the evidence does not establish

The retrieval for this report was checked by a verification pass that re-fetched the primary pages for twelve claim groups. Nine were confirmed as stated, including the X pricing table, the Buffer API availability page, the YouTube quota changes, the Instagram limits (both the 100 and the 50 statements, as an inconsistency in the vendor's own document), the Workers, Pages, R2 and D1 limits, and the D1 enforcement changelog. The Buffer help-centre page on the three-channel limit returned HTTP 429 to the verification fetch and rests on its search extract alone. Three claim groups were not re-fetched within the budget: the Gemini Flash-Lite price pairs and the free-tier data-use line, the GitHub schedule details beyond the five-minute minimum, and Tavily's $0.008 overage price. Those rest on a single official-page extraction and are marked `[Medium]` here rather than `[High]`. The Instagram 50-versus-100 limits are an unresolved contradiction inside Meta's own documentation and are treated as directional [16]. The own-account eligibility of Buffer's free API for Instagram Creator, LinkedIn personal profile and YouTube Shorts has not been tested by the owner, and the minimum X credit purchase is not shown on the pricing page retrieved [12][14]. These are small gaps in the evidence for feasibility, not in the definition of the goal.

### 3.7 The sceptic's view

A sceptic would not dispute the goal's clarity; a sceptic would dispute its size. Eleven phases, a backlog from P1-01 to P11-04, twenty final criteria plus twenty-nine addendum tests, sixteen desktop destinations, four social channels and a custom website are, for a single owner on an 8 GB laptop with a INR 1,500 monthly ceiling, a programme of many months [1][2][6]. The goal set has no evidence of audience demand behind it — the product has produced zero publications, and no target audience or subscriber figure is defined [11]. The specification's own doctrine answers the sceptic's strongest point: the value of the platform is not the dashboard or the architecture documents but the first complete loop that runs with the laptop off and leaves a verifiable publication record [1][5]. The prudent reading is therefore not to trim the goals but to sequence them: prove one full DISCOVER-to-PUBLISH loop for one channel and the website before building the breadth, because the acceptance matrix gives no credit for partial breadth [1][5]. A sceptic would also note that "Full autopilot" is a promise about the future behaviour of a system that does not yet exist; the commitment that can be tested today is the exception queue — that nothing sensitive publishes without a human, and that the hard stop at INR 800 actually stops [1][6].

## 4. Legal Intelligence Module — Goals, Access Reality and Required Changes [Confidence: Medium]

### 4.1 What the module adds to the goal

The legal addendum is not a news site bolted onto LexBrief; it is a fourth production loop inside the same engine, and it changes the product's definition of "research" from a search that happens per topic to a monitor that never stops [40]. The requirement names nineteen categories of legal development to be detected continuously — newly delivered and newly uploaded Supreme Court and High Court judgments, Bills at introduction and at passage in either House, Presidential and Governor assent, gazetted Acts, amendments, commencement notifications, rules, regulations, ordinances, statutory notifications, circulars, repeals, substitutions, corrigenda and the judicial decisions that interpret or invalidate existing provisions [40]. It then imposes on that monitoring a discipline the existing product does not yet have: the Bill, the assented Act, the gazetted Act and the law in force must be tracked as four distinct states with four distinct dates, and a law that has received assent may not be described as in force until a commencement provision or notification establishes it [40]. Statutory change must be versioned at section level, with the previous text preserved, the amended text drawn from the official amending instrument, and the effective date taken only from the commencement authority [40].

The requirement is equally specific about the judgment side. Every judgment record is to carry case title, court and jurisdiction, bench composition and judges, case number, neutral and reporter citations, decision date and upload date as separate fields, the Acts and sections engaged, issues, holding, ratio, obiter where identifiable, operative directions, relief, dissent, authorities considered and subsequent treatment, with links to the original document and exact paragraph references [40]. Original PDFs are to be kept with source URL, retrieval timestamp and SHA-256 hash, and scanned judgments that need OCR are to retain the original and record extraction confidence, with low-confidence text flagged for a human [40]. Nothing in that list is optional, and the requirement repeats, in twelve numbered safeguards and again in its acceptance tests, the prohibitions that make legal publishing different from editorial publishing: no development without a source record, no commencement assertion without authoritative evidence, no invented citations or paragraph numbers, no Bill called an Act, no gazette publication conflated with commencement, no appeal treated as a stay, and no claim of complete national coverage where sources are inaccessible [40].

Three further constraints shape the build. The module must operate from a cloud schedule "even when the owner's computer is switched off", which ties it directly to the unresolved laptop-off contradiction in Section 3.2 [40]. It must reuse deterministic discovery and comparison first and invoke a language model only for genuinely new or materially changed documents, with all model spend in the existing INR 1,000 ledger [40]. And it must feed the existing editorial pipeline — the same parent-and-variants machinery that turns one topic into a website article and four social posts — rather than publishing legal content through a parallel path [40]. The requirement proposes twenty-three logical entities (`legal_sources`, `legal_source_runs`, `legal_instruments`, `legislative_events`, `acts`, `act_versions`, `statutory_provisions`, `statutory_amendments`, `commencement_events`, `delegated_legislation`, `court_judgments`, `court_orders`, `court_benches`, `judgment_citations`, `judgment_statutes`, `judgment_sections`, `judgment_subsequent_treatment`, `legal_subjects`, `legal_development_links`, `legal_watchlists`, `legal_alerts`, `legal_impact_briefs`, `legal_verification_records`) and tells the builder to reuse existing equivalents where they exist [40].

### 4.2 What the access probe found

The requirement's most consequential instruction is the one that is easiest to skip: "Do not invent API endpoints or assume websites expose RSS feeds", and investigate the actual access method for every source [40]. The probe run for this section did exactly that on 15 December 2026, and the result splits the registry into three groups: sources that can be monitored automatically today, sources that publish machine-readable material but not a stable per-item feed, and sources that cannot be driven by a scheduled job at all without breaking the requirement's own rules.

The automatically monitorable group is smaller than the registry implies but real. The Delhi High Court judgment page returns a plain HTML table of recent decisions — a probe of its fetch endpoint produced 506 rows and 505 linked PDFs with no CAPTCHA — which is the single cleanest judicial source found [57]. India Code, the consolidated-statute repository, redirects to `indiacode.gov.in` and presents a JavaScript-only front end, but the same host exposes an unauthenticated DSpace 9.1 REST API at `/server/api` that returns structured metadata and bitstreams for Acts and amendments, which is the strongest statutory source in the registry [69][70]. The eGazette returns a live ASP.NET WebForms search interface (`searchmenu.aspx`, `gazettedirectory.aspx`, `stategazette.aspx`) with no RSS, so it is retrievable but must be driven as a form rather than polled as a feed [68]. The regulators are the most automatable category of all: the Reserve Bank publishes seven RSS feeds, the Securities and Exchange Board's robots file is permissive and it offers RSS for press releases, circulars and orders, and the Central Board of Direct Taxes maintains tax and circular feeds, while MCA, CBIC, TRAI, CCI, IRDAI, MeitY and the environment ministry each expose HTML or PDF index pages that a conditional fetch can hash and compare [73][74][75][76][77][78][79][80][81][82][85][86]. Karnataka's legislature and law department both serve static HTML hubs that a fetcher can read directly, which is why the requirement's initial Central-plus-Karnataka priority is feasible in principle [83][84].

The second group is machine-readable in principle but not as a feed. The Supreme Court's own site returned HTTP 403 to the browser-class fetch used for the probe but HTTP 200 to a plain client, its robots file is readable and disallows only `/wp-admin/`, and its archive links expose a `?format=xml` variant — evidence that the court's material is retrievable with correct client behaviour but not evidence of a supported feed [52]. The Legislative Department behaves the same way: 403 to the first fetch, 200 to a plain request [71]. Parliament's `sansad.in` is a Next.js application whose Bills pages assemble content on the client, so the Bills list is not available as a static document even though the site itself responds [72]. These sources can likely be monitored, but only after the exact retrieval method is confirmed from the cloud egress that will run the job, and they cannot be described as "covered" until that is done.

The third group cannot be scheduled at all under the requirement's rules. The Supreme Court Reports search at `scr.sci.gov.in` is gated by a Securimage CAPTCHA [53]. The eCourts portal redirects to an `/ecourts2.0` single-page application that carries CAPTCHA logic in its JavaScript bundle and returns 404 or 500 for sitemap and 405 for `rss.xml`, so there is no index to poll [55][56]. The High Court services portal returned 404 for robots and 403 for the probe, with one 200 only under a minimal user agent [54]. The tribunal order searches — NCLT, NCLAT, CESTAT, ITAT, CAT and SAT — are interactive, per-case or per-bench forms, several with JavaScript-hidden CAPTCHAs, and none offers a feed of new orders [58][59][61][62][63][64]. The Supreme Court's `verdictfinder` host is a 3.7 KB application shell with no server-rendered content [65]. The National Green Tribunal is the partial exception: it publishes a curated e-journal of judgments, but the probe found 121 entries rather than a complete docket [60]. Secondary aggregators exist — an eCourtsIndia API write-up and a TaxTMI note on ITAT orders were found — but they are Tier 3 and Tier 2 respectively and cannot substitute for the court record under the requirement's own tiering rule [66][67]. API Setu, the government API marketplace, surfaced no judgment or legislation API at all [87].

The honest reading is therefore not "partially built" but "partially sourceable". More than half the judicial registry — the Supreme Court reports, the eCourts/HC-services portals and six of seven tribunals — cannot be automatically monitored without either bypassing a CAPTCHA, which the requirement forbids, or relying on a secondary aggregator, which the requirement also forbids for primary assertions [40]. Those sources must be registered as partially monitored or manual-review-required, exactly as the requirement anticipates, and the coverage dashboard must say so rather than imply national completeness [40].

### 4.3 What the module requires in the existing codebase

The module fits the existing architecture better than its size suggests, because LexBrief already has the four primitives it needs: a persistent job store, a polite fetcher, a content-versioning model and an approval gate. The work is to extend them, not replace them. The database is at schema version 5 with thirty-two tables and an idempotent `initialize_schema()` that re-runs its DDL on every connection, but there is no version ledger and no down-migration path, so the legal entities should arrive as a single additive v6 migration that follows the existing "whole tables join the same way" convention rather than as ad-hoc `CREATE TABLE` calls [41][46]. Of the twenty-three proposed entities, several map onto tables that already exist: `legal_sources` and `legal_source_runs` extend the existing source and `source_health` records; `court_judgments`, `acts` and their versions can reuse the `content_items`/`content_versions` pattern and the `citations`/`evidence_links` tables; `legal_alerts` and `legal_watchlists` extend the existing `notifications` and job tables; and `legal_impact_briefs` should enter the same `publications` flow as an editorial brief [41][42][43][45][48]. New tables are needed for the genuinely legal structures — section-level provision text, amendment and commencement events, bench composition, judgment-to-statute and judgment-to-section links, and subsequent-treatment tracking — because none of those has an equivalent today [41][44]. Judgment PDFs and gazette copies are the one storage-heavy element: the requirement's insistence on retaining the original file with its SHA-256 hash maps naturally onto R2, whose free tier allows 10 GB of storage and one million Class A writes a month, and the stored hash is what lets a re-download be rejected as a duplicate rather than analysed twice [30][40].

The scheduler is already the right shape and the wrong scale. The hourly `work_tick` runs as a Windows scheduled task and claims work through a `JobStore` with seven job statuses, an idempotency discipline and catch-up, which is exactly the pattern the legal monitors need [47]. What is missing is per-source cadence: the requirement asks for four-to-six-hour polling of the Supreme Court and gazette indexes, six-to-twelve-hour polling of High Court indexes, daily tribunal and State checks, and section comparison after each new instrument, all configured per source rather than hard-coded into a scraper [40]. The fetcher is also close but incomplete. `PoliteSession` already applies a delay between requests, honours `Retry-After`, caps response size and re-checks the host policy before and after redirects, and the existing Indian Kanoon, RBI and SEBI scrapers already read real sources [50]. But there is no robots.txt parser anywhere in the codebase, and the requirement's access rules make one mandatory before the legal monitors can run against hosts whose robots files differ as sharply as RBI's (which answers 418) and SEBI's (which is permissive) [50][73][75]. ETag and Last-Modified handling, content hashing for unchanged-document suppression and stale-source detection partly exist through the article URL and content-hash uniqueness, but they need to be lifted to a per-source run record that stores the last successful check, the retrieval method, the error and the coverage status [40][50].

The lifecycle and approval machinery is reusable almost unchanged, which is the module's biggest advantage. The content lifecycle already has seventeen states, the report stages are already `scrape`, `process` and `briefs`, `approve_brief()` already routes a brief to `verification_blocked` when its evidence is insufficient, `publish_controls` already provides a master pause, and `UNIQUE (platform, brief_id)` already prevents duplicate publication [48]. The legal requirement's "no legal publication without the relevant approval requirement being satisfied" and its instruction that AI legal interpretation must enter the human-review queue are therefore new rules on an existing gate, and the existing acceptance rule that legal, political, financial and unverified items require human review is the same rule stated in the tests [5][48]. The desktop side follows the `/studio` precedent: the panel already renders sixty-six routes from a flat eight-link navigation, and the `/studio` hub already gathers five sub-pages behind one destination, so the thirteen-page `LEGAL INTELLIGENCE` section should be built the same way rather than as thirteen top-level links [49]. Tests should follow the flat `tests/test_<module>_<aspect>.py` convention and run under the Windows CI job, and the 25 acceptance scenarios — eight legislation, eight judgment, six monitoring and three publishing — should become test functions rather than a checklist [40][51].

### 4.4 Critical assessment

The module's design is stronger than most of the specification, and its honesty rules are the part worth protecting. It is the only part of the platform that defines what it must refuse to claim. But three risks are structural. The first is coverage honesty under pressure: because the majority of judicial sources are CAPTCHA- or JavaScript-gated, a builder who wants the dashboard to look complete will be tempted to fill gaps from secondary aggregators or to describe a partial run as a full check, and the requirement anticipates exactly that failure — "do not treat the absence of newly retrieved records as proof that no legal development occurred" [40]. The coverage dashboard must therefore be built before the monitors, not after, with a source-by-source status that can say "manual review required" in public. The second is the laptop-off dependency: the legal monitors are specified to run on a cloud schedule, yet Section 3.2 records that the owner has not decided whether the cloud writes or only publishes, and a legal monitor that cannot run with the laptop off is not the system the requirement asks for [1][40]. This module does not resolve that contradiction; it makes it more urgent, because a legal alert that arrives only when the laptop is on is a non-feature. The third is maintenance cost: section-level statutory versioning across a growing set of Acts, with amendment, substitution, insertion, omission and commencement tracked per provision, is the most labour-intensive data structure in the entire programme, and it is the one most likely to drift out of date silently if only the Acts the owner follows are kept current [40]. The requirement's own answer — follow a bounded initial set (Central and Karnataka), design the registry for all States, and state the boundary — is the right one, provided the boundary is visible on the dashboard rather than buried in a document [40].

Two smaller cautions follow from the probe. The user-agent-selective 403s at the Supreme Court and the Legislative Department mean that "the site blocks us" and "the site is down" are different failures that the health record must distinguish, because a 403 caused by client behaviour is fixable and a 403 caused by policy is not [52][71]. And the CAPTCHA-gated sources must be re-tested from the actual cloud egress before any coverage claim is made, because a source that answers a desktop probe may answer a datacentre request differently [54][55]. Neither caution weakens the module's goals; both strengthen the case for shipping the honesty layer first.

### 4.5 The backlog shape this implies

The legal module should enter the existing backlog as its own phase rather than being spread across the editorial phases, because its dependencies run the other way: it depends on the job engine, the fetcher and the versioning model that the earlier phases build, and the editorial phases depend on its output only once it is running. The natural sequence is the schema and source registry first (the twenty-three entities as a v6 migration, plus the registry with a status column that can say partially monitored), then the fetcher upgrades (robots parsing, conditional fetch, per-source run records, coverage dashboard), then the monitors in feasibility order — Delhi High Court, India Code, eGazette and the regulator feeds before any CAPTCHA-gated source is attempted — then lifecycle and section versioning, then the editorial hand-off into the existing brief pipeline, and only then the thirteen-page desktop section and the acceptance tests. The requirement's own acceptance tests are the spec for that last step, and they should be written as failing tests before the monitors are considered done, in the same way the platform's existing acceptance matrix treats a dashboard as insufficient proof [5][40][51].

## 5. Action Plan

- [ ] Record the four owner decisions in `docs/` before any code: initial publishing mode per category; one publisher per channel (start with Buffer Free for Instagram, LinkedIn and YouTube and the official X API for X, with the direct adapters behind the same switch); budget policy v2 (INR 1,000 ceiling, INR 640 warning, INR 800 hard stop, INR 200 reserve) replacing the INR 0 policy; and whether the cloud engine writes drafts (prompt) or only publishes what the laptop approved (plan) [1][2][3][4].
- [ ] Approve Phase 1 (P1-01 to P1-08) only after those decisions are written, keeping the hourly operational backlog untouched [6].
- [ ] Create the eleven credentials listed in the API register in encrypted stores only; never in the repository, the executable, a log or a D1 text column, and never held by the desktop [7].
- [ ] Design and ship the versioned budget migration with a cost ledger, a dated pricing registry (no hard-coded API costs), a dedicated X cost ledger and the INR 800 hard stop that refuses discretionary paid calls while zero-cost tasks continue [1][2][8].
- [ ] Price X honestly in the ledger: $0.015 per text post and $0.200 per URL post, measured by request, endpoint, usage unit and date; cap URL posts (about two a month on the INR 100 line) or raise the X line within the unchanged ceiling [1][2][12].
- [ ] Register Gemini 2.5 Flash-Lite on the paid tier as the initial default model, record the selection date and price, and enforce the rule that unpublished material never goes to a free-tier endpoint [1][34].
- [ ] Build the cloud job engine with persistent job state, catch-up, idempotency key `parent_id + channel + variant + revision`, retry, monitoring and failure reporting, and close P1-08 with a dated laptop-off proof [1][4][6].
- [ ] Create the Brand Studio identity record v1 from owner-approved facts only; leave unapproved fields empty rather than invented [1][3].
- [ ] Build mohithbrief.in as a new Astro site on Cloudflare Pages (Option A), leaving DNS, registrar, MX, SPF, DKIM and DMARC untouched; take a backup before any structural change and run Draft, Preview, Approval, Deploy, Verification, Rollback with preserved versions [1][2][10].
- [ ] Implement the cloud research loop (feeds, primary sources, Tavily and Firecrawl within their 1,000-credit monthly allowances) and the evidence ledger with verification statuses and no model self-certification [1][35][36][37].
- [ ] Implement one-parent-many-variants: website article, LinkedIn post, X post, X thread, Instagram carousel and Reel script, YouTube Shorts script and newsletter excerpt, each carrying parent content ID, dossier ID, evidence references, channel, format, revision, approval state, schedule and publication URL [1][2].
- [ ] Route publishing per the recorded decision: Buffer Free for the three channels within its rate limits; official X API with OAuth 2.0 PKCE for posts, threads and media [2][12][13][14][15].
- [ ] Keep the direct Instagram Graph and YouTube adapters behind the same provider switch and verify the YouTube upload, thumbnail and caption quotas on the real channel [1][16][17].
- [ ] Build the exception queue and enforce the owner-approval list (homepage, biography, DNS, theme, navigation, plugins, destructive actions, migration, branding, budget above INR 800, sensitive topics) [1][2].
- [ ] Build the sixteen PySide6 destinations only once the cloud loop is real, connecting each screen to the authenticated Worker API and stored cloud data [1][2].
- [ ] Wire Search Console and analytics with real values only: URL Inspection and Search Analytics within their quotas, no fabricated metrics and no indexing guarantees [2][20].
- [ ] Run the acceptance matrix — twenty final criteria, eight X tests, thirteen website tests, eight integrated tests — with dated evidence; a row passes only when the real end-to-end action happened [1][2][5].
- [ ] Before using the word autopilot, complete the seven-day laptop-off soak and document the rollback to review-only [6][9].
- [ ] Open legal work only after the source registry is written with an honest per-source status: Delhi High Court, India Code API, eGazette and the regulator feeds marked monitorable; the Supreme Court report series, eCourts/HC-services and the tribunal searches marked partially monitored or manual-review-required, with the boundary visible on the coverage dashboard [40][52][53][54][55][57][68][70].
- [ ] Re-probe every user-agent-selective host (SCI, Legislative Department, sansad.in, hcservices) from the actual cloud egress before claiming any of them as covered, recording method, status and error per source [52][54][71][72].
- [ ] Add the legal entities as one additive schema v6 migration that reuses `content_items`/`content_versions`, `citations`/`evidence_links`, `notifications` and `source_health`, and adds only the genuinely legal tables; include a version ledger and a tested upgrade path from v5 [41][46].
- [ ] Upgrade the fetcher before any monitor runs: robots.txt parsing (absent today), ETag/Last-Modified conditional fetch, content-hash unchanged-document suppression, per-source run records, retry limits, stale detection and recovery after a missed schedule — all configured per source, not in scraper code [40][47][50].
- [ ] Encode the legal rules as failing tests first: Bill ≠ Act, gazette publication ≠ commencement, decision date ≠ upload date, appeal ≠ stay, secondary commentary ≠ primary record, and no coverage claim over an inaccessible source — the 25 acceptance scenarios as test functions under Windows CI [5][40][51].
- [ ] Build `LEGAL INTELLIGENCE` as a `/studio`-style hub of the thirteen sub-pages behind one nav item, with every legal brief routed through the existing human-review gate and none auto-published on the strength of an official source alone [40][48][49].

## 6. Open Questions & Caveats

The four contradictions in Section 3.2 remain open by design: this report was instructed to describe the target-platform goals, and resolving them is an owner decision, not a research finding. Until the owner records a choice, the autopilot default, the publisher-per-channel map, the INR 0 policy and the laptop-off definition of writing are ambiguous, and the acceptance matrix cannot be scored consistently [1][2][3][4].

Several vendor facts could not be closed with a re-fetched page. The Gemini Flash-Lite price table and the free-versus-paid data-use line, the GitHub schedule's delay-and-drop behaviour beyond the five-minute minimum, and Tavily's $0.008 overage price rest on single official-page extractions that the verification pass did not re-fetch; they are used here as `[Medium]` evidence [31][34][36]. The Buffer help-centre statement on the three-channel limit was not re-fetched either, because the page returned HTTP 429; it rests on its extract [15]. Meta's Instagram documentation states both a 100 and a 50 posts-per-24-hours limit and does not reconcile them [16]. The minimum X credit purchase is not published on the pricing page retrieved [12]. Whether the owner's own Buffer Free account can connect Instagram Creator, LinkedIn personal profile and YouTube Shorts — the eligibility test that decides the addendum's routing — has not been tried [2][14]. The Search Console rows-per-request limit was not visible on the retrieved limits page [20], and the "unlimited requests and bandwidth" claim for Cloudflare Pages comes from the product page rather than the limits page [23][24]. The exchange rate used throughout is the 15 December 2026 mid-market figure of about INR 92 per dollar and will move [38][39]. Finally, no document explains the prompt's reference to "79 independent AI agents", and the counts that differ between the supplied audit and the Phase 0 baseline should be read from the baseline [1][3][11].

The legal module adds its own open questions, and they are larger than the vendor gaps because they concern whether the requirement can be met as written. The first is coverage: more than half of the judicial registry — the Supreme Court reports, the eCourts and High Court services portals and six of seven tribunals — is CAPTCHA- or JavaScript-gated and cannot be scheduled without breaching the requirement's own access rules, so "national coverage" will be partial for the foreseeable future and every public claim must say so [40][53][54][55][58][59][61][62][63][64]. The second is the laptop-off dependency: the module is specified to run in the cloud, yet the owner has not decided whether the cloud writes or only publishes, so the module inherits that unresolved contradiction and makes it more visible [1][40]. The third is the statutory-versioning scope: section-level amendment tracking across all Acts is not realistic for one owner, and the requirement's own fallback — a bounded Central-plus-Karnataka set with the registry designed for all States — is the only honest plan, provided the boundary is on the dashboard [40]. Two evidence limits bound Section 4's claims: the source behaviour reported there was probed from a desktop network on 15 December 2026, and the Supreme Court and Legislative Department answered 403 to the browser-class fetch but 200 to a plain client, so the "monitorable" verdict for those two hosts is provisional until the same requests are made from the cloud egress that will run the job [52][71]; and the secondary aggregators that might fill the CAPTCHA gaps (an eCourtsIndia API write-up and a TaxTMI note) are Tier 3 and Tier 2 and cannot stand in for the court record [66][67]. The requirement's twenty-three entities are logical models, not a schema, and the exact mapping onto the existing tables remains a design decision to be made against the v5 database rather than assumed here [40][41][46].

## Methodology

**Phase 0 (clarify).** The owner was asked two questions and answered: the deliverable is a new deep-research report (the existing `DEEP_RESEARCH_AI_MODEL_MIGRATION.md` is not overwritten), and the scope is the target platform only — the intended end-state goals from the Master Execution Prompt and its addendum, not the current local tool's internals.

**Phase 1 (scope).** The question was decomposed into five areas: the product goal and operating loop; brand, editorial and content multiplication; the website; the four social channels and publishing; and the cloud, AI, budget and proof rules. Depth: standard. Three retrieval agents were assigned: the owner's specification and Phase 0 project documents (sources 1–11); the social platform APIs (sources 12–20); the cloud, AI, research and currency facts (sources 21–39).

**Phase 2 (retrieve).** Three parallel retrieval agents ran on 2026-12-15, each numbering its own sources. A gap-fill wave followed, targeting seven gaps left by the first pass: GitHub Actions included minutes, Cloudflare Cron Trigger limits, D1 daily row limits, Pages direct upload, LinkedIn self-serve posting, Firecrawl's free allowance, and the dollar-rupee exchange rate. The gap-fill confirmed each from official pages or reputable currency sources and added sources 22, 25, 26, 28, 32, 37, 38 and 39.

**Phase 3 and 3.5 (triangulate and refine).** Duplicate pages were merged (Workers limits, D1 changelog, LinkedIn access, Firecrawl pricing). Tier-3 claims that official pages superseded were dropped and replaced: D1's daily row limits now cite Cloudflare's D1 pricing page rather than a third-party blog; the "three Cron Triggers" claim was refuted by the official limit of five per account; GitHub's included minutes now cite github.com/pricing; Firecrawl's conflicting free-allowance claims were resolved by its own pricing page; and the currency conversion was updated from the INR 84–88 range used in the Phase 0 forecast to the measured INR 91.98 [8][28][32][37][38]. The planned structure was kept: all five areas had sufficient evidence, and Section 4 was tied to the P1–P11 backlog tasks [6].

**Phase 3.1 (citation verification).** A verification agent checked twelve claim groups with up to ten page fetches. Nine were SUPPORTED (X pricing, Buffer API, YouTube quota, Instagram content publishing including its internal inconsistency, Workers limits, Pages limits, R2 pricing, D1 limits and enforcement). One was SUPPORTED on its extract only because the page returned HTTP 429 (Buffer's three-channel help page). Three were not re-fetched within the budget (Gemini prices and free-tier data-use, GitHub schedule details beyond the five-minute minimum, Tavily's per-credit price) and are presented as `[Medium]` evidence. The verification pass also confirmed that the 100 custom-domain limit for Pages is per project. No claim was found UNSUPPORTED.

**Extension run (legal intelligence).** The 15 December 2026 requirement was handled as an extension of this report, not a new one, on the owner's Phase 0 answers: extend the goals report, module plus integration scope, standard depth, and verify the access methods of the named sources rather than assume them. Phase 1 added three areas to the existing five — the module's goals and its fit with the existing codebase; judicial-source access (Supreme Court, High Courts, tribunals); and legislative and regulatory access (India Code, eGazette, Parliament, regulators, Karnataka). Three parallel retrieval agents ran: one mapped the twenty-three proposed entities onto the real v5 schema, jobs, lifecycle, panel and tests (internal sources 41–51); one probed the judicial sources (sources 52–67); one probed the legislative and regulatory sources (sources 68–87). A gap-fill wave closed seven gaps — the India Code machine interface, the eGazette form endpoints, the regulator feed counts, the tribunal search mechanics, the Karnataka sources, the Supreme Court archive variants, and the secondary aggregators. The Phase 3.1 verification pass re-checked twelve claim groups and corrected five: the 403s at SCI, hcservices and legislative.gov.in are user-agent- or network-selective rather than universal (plain clients received 200); the eCourts "sitemap" route does not exist (404/500, with the portal a `/ecourts2.0` SPA); the CESTAT static-PDF route was not confirmed; RBI publishes seven feeds rather than five; and SEBI's robots file also disallows `/hindi/js` and `/hindi/css` plus a bare `Disallow:`. Those corrections are reflected in Section 4.2. The one outline change was evidence-driven: the planned single "legal" bullet became its own Section 4, because the access findings were substantial enough to change the goal statement and the backlog shape, and the former Sections 4 and 5 were renumbered to 5 and 6. The requirement counts were checked against the attachment itself: nineteen development categories, twenty-three logical entities, twenty-six subject areas, twelve safeguards, a twelve-part impact brief, twenty-five acceptance scenarios and thirteen UI sub-pages. No paid model or search call was made; every probe was a plain HTTP request.

**Phase 4 (critique) and limits.** The self-critique produced the four-conflict analysis in Section 3.2 and the evidence-quality caveats in Section 3.6, and for the legal section it produced the coverage-honesty, laptop-off and maintenance risks in Section 4.4. Remaining limits: the eighty-seven sources exceed the standard target range of 15–25 because the owner's eleven primary documents, the legal requirement and the probed sources were each cited for a distinct factual claim; the target-state claims about the product's own future behaviour cannot be externally verified; the token-count illustration in Section 3.4 is an assumption, not a measurement; and the source-access findings in Section 4.2 are desktop-network probes that must be repeated from the cloud egress before they are treated as final. The Executive Summary runs to about 530 words rather than the 200–400 guidance, because the report now covers two product scopes (the editorial platform and the legal monitor) and each needs its bottom line stated. No LexBrief source, database, website or account was modified by this research; the extended report is the only output.

## Bibliography

[1] Qoder / owner — QODER MASTER EXECUTION PROMPT: LexBrief / Mohith's Brief — Project Recovery, Cloud Migration and Autonomous Personal Branding Platform — `C:\Users\mohit\.qoder\tmp\C--Users-mohit-OneDrive-Desktop-Agent-j\attachments\fd164a68-9413-4b0d-8b0b-fca120e54e47\f9c5847f-b7b4-4631-a652-d6d997a2b3d1.txt` — Accessed 2026-12-15 — Tier: 1
[2] Owner (Mohith) — MASTER ADDENDUM — X Platform + Complete Personal Website Management — `C:\Users\mohit\.qoder\tmp\C--Users-mohit-OneDrive-Desktop-Agent-j\attachments\fd164a68-9413-4b0d-8b0b-fca120e54e47\20f9d8b2-2327-4118-8ecb-468f30dde9be.txt` — Accessed 2026-12-15 — Tier: 1
[3] LexBrief docs — Personal brand platform — addendum plan — `C:\LexBrief\docs\PERSONAL_BRAND_PLATFORM_PLAN.md` — Accessed 2026-12-15 — Tier: 1
[4] LexBrief docs — Cloud migration architecture — `C:\LexBrief\docs\phase0\CLOUD_MIGRATION_ARCHITECTURE.md` — Accessed 2026-12-15 — Tier: 1
[5] LexBrief docs — Acceptance test matrix — `C:\LexBrief\docs\phase0\ACCEPTANCE_TEST_MATRIX.md` — Accessed 2026-12-15 — Tier: 1
[6] LexBrief docs — Implementation backlog — `C:\LexBrief\docs\phase0\IMPLEMENTATION_BACKLOG.md` — Accessed 2026-12-15 — Tier: 1
[7] LexBrief docs — API and credential requirements — `C:\LexBrief\docs\phase0\API_AND_CREDENTIAL_REQUIREMENTS.md` — Accessed 2026-12-15 — Tier: 1
[8] LexBrief docs — Cost forecast — `C:\LexBrief\docs\phase0\COST_FORECAST.md` — Accessed 2026-12-15 — Tier: 1
[9] LexBrief docs — Risks and rollback plan — `C:\LexBrief\docs\phase0\RISKS_AND_ROLLBACK_PLAN.md` — Accessed 2026-12-15 — Tier: 1
[10] LexBrief docs — Website audit — mohithbrief.in — `C:\LexBrief\docs\phase0\WEBSITE_AUDIT.md` — Accessed 2026-12-15 — Tier: 1
[11] LexBrief docs — Project baseline — LexBrief / Mohith's Brief — `C:\LexBrief\docs\phase0\PROJECT_BASELINE.md` — Accessed 2026-12-15 — Tier: 1
[12] X Developers — X API pay-per-usage pricing and credits — https://docs.x.com/x-api/getting-started/pricing — Accessed 2026-12-15 — Tier: 1
[13] X Developers — OAuth 2.0 Authorization Code Flow with PKCE — https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code — Accessed 2026-12-15 — Tier: 1
[14] Buffer — Buffer API | Build with Buffer — https://buffer.com/api — Accessed 2026-12-15 — Tier: 1
[15] Buffer Help Center — Buffer pricing and features — https://support.buffer.com/articles/buffer-pricing-and-features-6pJrOPuzIt — Accessed 2026-12-15 — Tier: 1
[16] Meta for Developers — Content Publishing (Instagram Platform) — https://developers.facebook.com/documentation/instagram-platform/content-publishing — Accessed 2026-12-15 — Tier: 1
[17] Google for Developers — Quota Calculator | YouTube Data API — https://developers.google.com/youtube/data/determine_quota_cost — Accessed 2026-12-15 — Tier: 1
[18] Microsoft Learn — Getting Access to LinkedIn APIs — https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access — Accessed 2026-12-15 — Tier: 1
[19] Microsoft Learn — Share on LinkedIn — https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin — Accessed 2026-12-15 — Tier: 1
[20] Google for Developers — Usage Limits | Search Console API — https://developers.google.com/webmaster-tools/limits — Accessed 2026-12-15 — Tier: 1
[21] Cloudflare — Limits · Workers — https://developers.cloudflare.com/workers/platform/limits/ — Accessed 2026-12-15 — Tier: 1
[22] Cloudflare — Cron Triggers — https://developers.cloudflare.com/workers/configuration/cron-triggers/ — Accessed 2026-12-15 — Tier: 1
[23] Cloudflare — Limits · Cloudflare Pages — https://developers.cloudflare.com/pages/platform/limits/ — Accessed 2026-12-15 — Tier: 1
[24] Cloudflare — Cloudflare Pages product page — https://www.cloudflare.com/products/pages/ — Accessed 2026-12-15 — Tier: 1
[25] Cloudflare — Direct Upload (Pages docs) — https://developers.cloudflare.com/pages/get-started/direct-upload/ — Accessed 2026-12-15 — Tier: 1
[26] Cloudflare — Deploy with Wrangler (Direct Upload with CI) — https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/ — Accessed 2026-12-15 — Tier: 1
[27] Cloudflare — Limits · D1 — https://developers.cloudflare.com/d1/platform/limits/ — Accessed 2026-12-15 — Tier: 1
[28] Cloudflare — D1 Pricing — https://developers.cloudflare.com/d1/platform/pricing/ — Accessed 2026-12-15 — Tier: 1
[29] Cloudflare Changelog — D1 enforces free tier daily query limits — https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/ — Accessed 2026-12-15 — Tier: 1
[30] Cloudflare — R2 pricing — https://developers.cloudflare.com/r2/pricing/ — Accessed 2026-12-15 — Tier: 1
[31] GitHub — Events that trigger workflows (schedule) — https://docs.github.com/en/actions/reference/events-that-trigger-workflows#schedule — Accessed 2026-12-15 — Tier: 1
[32] GitHub — GitHub plans and pricing — https://github.com/pricing — Accessed 2026-12-15 — Tier: 1
[33] GitHub Docs — About billing for GitHub Actions — https://docs.github.com/billing/managing-billing-for-github-actions/about-billing-for-github-actions — Accessed 2026-12-15 — Tier: 1
[34] Google — Gemini Developer API pricing — https://aistudio.google.com/docs/pricing — Accessed 2026-12-15 — Tier: 1
[35] Tavily — Pricing — https://www.tavily.com/pricing — Accessed 2026-12-15 — Tier: 1
[36] Tavily — Credits & Pricing — https://docs.tavily.com/documentation/api-credits — Accessed 2026-12-15 — Tier: 1
[37] Firecrawl — Pricing — https://www.firecrawl.dev/pricing — Accessed 2026-12-15 — Tier: 1
[38] XE — USD to INR Exchange Rate Chart — https://www.xe.com/currencycharts/?from=USD&to=INR — Accessed 2026-12-15 — Tier: 2
[39] Wise — US dollar to Indian rupees Exchange Rate History — https://wise.com/gb/currency-converter/usd-to-inr-rate/history — Accessed 2026-12-15 — Tier: 2
[40] Owner (Mohith) — ADDITIONAL MAJOR REQUIREMENT — Indian Legal Intelligence & Law Tracker — `C:\Users\mohit\.qoder\tmp\C--Users-mohit-OneDrive-Desktop-Agent-j\attachments\fd164a68-9413-4b0d-8b0b-fca120e54e47\bde703f5-d429-4030-bcf2-5c38e3b4ccb0.txt` — Accessed 2026-12-15 — Tier: 1
[41] LexBrief docs — Current database and migration report — `C:\LexBrief\docs\phase0\CURRENT_DATABASE_AND_MIGRATION_REPORT.md` — Accessed 2026-12-15 — Tier: 1
[42] LexBrief docs — Code reuse and replacement map — `C:\LexBrief\docs\phase0\CODE_REUSE_AND_REPLACEMENT_MAP.md` — Accessed 2026-12-15 — Tier: 1
[43] LexBrief docs — Existing feature inventory — `C:\LexBrief\docs\phase0\EXISTING_FEATURE_INVENTORY.md` — Accessed 2026-12-15 — Tier: 1
[44] LexBrief docs — Technical debt report — `C:\LexBrief\docs\phase0\TECHNICAL_DEBT_REPORT.md` — Accessed 2026-12-15 — Tier: 1
[45] LexBrief docs — Existing publishing adapter report — `C:\LexBrief\docs\phase0\EXISTING_PUBLISHING_ADAPTER_REPORT.md` — Accessed 2026-12-15 — Tier: 1
[46] LexBrief source — `lexbrief/storage/schema.py` and `lexbrief/storage/migrations.py` — C:\LexBrief — Accessed 2026-12-15 — Tier: 1
[47] LexBrief source — `lexbrief/jobs.py`, `lexbrief/workqueue.py`, `scripts/work.py`, `scripts/install_work_selector_task.ps1` — C:\LexBrief — Accessed 2026-12-15 — Tier: 1
[48] LexBrief source — `lexbrief/orchestrator.py`, `lexbrief/lifecycle.py`, `lexbrief/publishing.py` — C:\LexBrief — Accessed 2026-12-15 — Tier: 1
[49] LexBrief source — `lexbrief/panel.py`, `lexbrief/templates/base.html`, `lexbrief/templates/studio.html` — C:\LexBrief — Accessed 2026-12-15 — Tier: 1
[50] LexBrief source — `lexbrief/http.py`, `lexbrief/raw_store.py`, `lexbrief/scrapers/indiankanoon.py`, `lexbrief/analytics/sources.py` — C:\LexBrief — Accessed 2026-12-15 — Tier: 1
[51] LexBrief source — `tests/`, `pytest.ini`, `.github/workflows/ci.yml` — C:\LexBrief — Accessed 2026-12-15 — Tier: 1
[52] Supreme Court of India — official website (archive and robots probe) — https://www.sci.gov.in/ — Accessed 2026-12-15 — Tier: 1
[53] Supreme Court of India — Supreme Court Reports search — https://scr.sci.gov.in/scrsearch/ — Accessed 2026-12-15 — Tier: 1
[54] eCourts — High Court Services portal — https://hcservices.ecourts.gov.in/hcservices/ — Accessed 2026-12-15 — Tier: 1
[55] eCourts — main portal (ecourts2.0 application) — https://ecourts.gov.in/ — Accessed 2026-12-15 — Tier: 1
[56] eCourts — judgment search — https://judgments.ecourts.gov.in/ — Accessed 2026-12-15 — Tier: 1
[57] Delhi High Court — judgment search — https://delhihighcourt.nic.in/ — Accessed 2026-12-15 — Tier: 1
[58] National Company Law Tribunal — order search — https://nclt.gov.in/ — Accessed 2026-12-15 — Tier: 1
[59] National Company Law Appellate Tribunal — judgment search — https://nclat.nic.in/ — Accessed 2026-12-15 — Tier: 1
[60] National Green Tribunal — judgment e-journal — https://greentribunal.gov.in/ — Accessed 2026-12-15 — Tier: 1
[61] Customs, Excise and Service Tax Appellate Tribunal — order search — https://cestat.gov.in/ — Accessed 2026-12-15 — Tier: 1
[62] Income Tax Appellate Tribunal — orders search — https://itat.gov.in/ — Accessed 2026-12-15 — Tier: 1
[63] Central Administrative Tribunal — judgments — https://cat.gov.in/ — Accessed 2026-12-15 — Tier: 1
[64] Securities Appellate Tribunal — orders — https://satweb.sat.gov.in/ — Accessed 2026-12-15 — Tier: 1
[65] Supreme Court of India — verdict finder — https://verdictfinder.sci.gov.in/ — Accessed 2026-12-15 — Tier: 1
[66] eCourtsIndia — eCourts API write-up — https://ecourtsindia.com/ — Accessed 2026-12-15 — Tier: 3
[67] TaxTMI — note on ITAT order access — https://www.taxtmi.com/ — Accessed 2026-12-15 — Tier: 2
[68] Gazette of India — eGazette portal — https://egazette.gov.in/ — Accessed 2026-12-15 — Tier: 1
[69] India Code — consolidated statutes front end — https://www.indiacode.nic.in/ — Accessed 2026-12-15 — Tier: 1
[70] India Code — DSpace REST API — https://www.indiacode.nic.in/server/api — Accessed 2026-12-15 — Tier: 1
[71] Legislative Department, Ministry of Law and Justice — https://legislative.gov.in/ — Accessed 2026-12-15 — Tier: 1
[72] Parliament of India — sansad.in — https://sansad.in/ — Accessed 2026-12-15 — Tier: 1
[73] Reserve Bank of India — robots.txt — https://www.rbi.org.in/robots.txt — Accessed 2026-12-15 — Tier: 1
[74] Reserve Bank of India — RSS feeds — https://www.rbi.org.in/Scripts/Rss.aspx — Accessed 2026-12-15 — Tier: 1
[75] Securities and Exchange Board of India — robots.txt — https://www.sebi.gov.in/robots.txt — Accessed 2026-12-15 — Tier: 1
[76] Securities and Exchange Board of India — RSS (press releases, circulars, orders) — https://www.sebi.gov.in/sebiweb/other/OtherAction.do?doRss=yes — Accessed 2026-12-15 — Tier: 1
[77] Ministry of Corporate Affairs — notifications and circulars index — https://www.mca.gov.in/ — Accessed 2026-12-15 — Tier: 1
[78] Central Board of Direct Taxes — Income Tax Department (feeds and circulars) — https://www.incometaxindia.gov.in/ — Accessed 2026-12-15 — Tier: 1
[79] Central Board of Indirect Taxes and Customs — https://www.cbic.gov.in/ — Accessed 2026-12-15 — Tier: 1
[80] Telecom Regulatory Authority of India — https://www.trai.gov.in/ — Accessed 2026-12-15 — Tier: 1
[81] Competition Commission of India — https://www.cci.gov.in/ — Accessed 2026-12-15 — Tier: 1
[82] Insurance Regulatory and Development Authority of India — https://irdai.gov.in/ — Accessed 2026-12-15 — Tier: 1
[83] Karnataka Legislative Assembly / Law and Parliamentary Affairs — https://kla.kar.nic.in/ — Accessed 2026-12-15 — Tier: 1
[84] Karnataka — Department of Parliamentary Affairs and Legislation — https://dpal.karnataka.gov.in/ — Accessed 2026-12-15 — Tier: 1
[85] Ministry of Electronics and Information Technology — https://www.meity.gov.in/ — Accessed 2026-12-15 — Tier: 1
[86] Ministry of Environment, Forest and Climate Change — https://moef.gov.in/ — Accessed 2026-12-15 — Tier: 1
[87] API Setu — Government of India API marketplace — https://www.apisetu.gov.in/ — Accessed 2026-12-15 — Tier: 1

## Source Extracts

### [1] QODER MASTER EXECUTION PROMPT — LexBrief / Mohith's Brief
- **Summary:** Primary owner specification for the target platform: vision, twelve functions, the DISCOVER-to-IMPROVE chain, three publishing modes, brand positioning, desktop and cloud architecture, channel routing, content multiplication, budgets, eleven phases and twenty final acceptance criteria, plus the rule that a dashboard, mock-up or single API test is not proof of completion.
- **Key quotes:** "an autonomous personal branding and editorial operating system"; "A dashboard, mockup, successful API test or generated article is not sufficient proof of product completion."; "The primary AI brain must be cloud-based."; "The ultimate target is cloud-based Full Autopilot."; "The owner should be able to switch off the laptop without stopping scheduled work."; "Workers must not execute heavy Python jobs inside their 10 ms CPU allowance."; "GitHub scheduled workflows can be delayed or dropped."; "Never send confidential unpublished material through a free-tier AI endpoint."
- **Source type:** docs (owner specification)
- **Credibility tier:** 1

### [2] MASTER ADDENDUM — X Platform + Complete Personal Website Management
- **Summary:** Owner expansion received 13 December 2026 mandating the X publishing engine, the website management studio for mohithbrief.in, unified brand distribution, Buffer Free routing for three channels, a provider-switch option, and the X, Website and Integrated acceptance tests.
- **Key quotes:** "Use the official X API as the default X connector to retain the three-channel Buffer Free arrangement."; "The website becomes the anchor publication channel."; "Current Buffer Free channel limit is three connected channels."; "Do not assume four channels are included."; "Preserve all existing article versions."; "Do not claim indexing is guaranteed."; "Do not fabricate missing metrics."
- **Source type:** docs (owner specification)
- **Credibility tier:** 1

### [3] LexBrief docs — Personal brand platform — addendum plan
- **Summary:** Internal planning document that translates the addendum into workstreams B11–B15 and flags four conflicts (INR 0 versus X credits, local newsroom versus PC-off, direct adapters versus Buffer, navigation) for owner decision rather than resolving them.
- **Key quotes:** "the laptop writes and approves; a cloud outbox only sends what is already approved."; "Whatever is chosen, one channel has exactly one publisher".
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [4] LexBrief docs — Cloud migration architecture
- **Summary:** Proposed target topology (PySide6 desktop to Worker control API to D1/R2 to GitHub Actions to Gemini and platform APIs, Astro on Pages), job-engine lease and idempotency model, verified free-tier facts and open questions.
- **Key quotes:** "PC-off autonomy. The editorial loop must run with the laptop shut."; "Every external write carries a key: `parent_id + channel + variant + revision`."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [5] LexBrief docs — Acceptance test matrix
- **Summary:** Test plan mapping the twenty final criteria, website tests, channel, cloud, editorial and integrated tests to tasks and evidence, with the rules of evidence and the measured baseline that no row had passed.
- **Key quotes:** "a dashboard, a mock-up, a successful API smoke test or a generated article is not proof of completion."; "Blocked is an honest result."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [6] LexBrief docs — Implementation backlog
- **Summary:** Separate, inert eleven-phase cloud backlog (P1-01 to P11-04) with method, dependencies, owner inputs, cost and closing evidence per task, kept apart from the hourly operational backlog.
- **Key quotes:** "It is not the hourly docs\DESKTOP_MIGRATION_BACKLOG.md"; "It does not schedule a purchase. Every paid step is an owner action."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [7] LexBrief docs — API and credential requirements
- **Summary:** Register of every external service, its auth scopes, storage location and measured unit price, the eleven credentials the owner must create, and rotation and revocation procedures.
- **Key quotes:** "No secret in the repo, the executable, a log, a D1 text column, or a screenshot."; "The desktop never holds a platform token."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [8] LexBrief docs — Cost forecast
- **Summary:** Forecast built from measured unit prices and the stated cadence: budget envelope, X and Gemini arithmetic, scenarios of roughly INR 76–378 AI/API, and the controls it assumes.
- **Key quotes:** "The reserve is protected: automation may spend only up to INR 800."; "The real risk is not the totals; it is unmeasured usage".
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [9] LexBrief docs — Risks and rollback plan
- **Summary:** Risk register R-01 to R-26, per-phase rollback table, automatic and human stop rules, incident runbook and residual risks including approval fatigue.
- **Key quotes:** "the local LexBrief keeps working while the cloud is built"; "Free tiers are not contracts."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [10] LexBrief docs — Website audit — mohithbrief.in
- **Summary:** Live read-only measurements of 13 December 2026 showing a parked BigRock domain (placeholder page, CN=*.bigrock.com certificate, robots Disallow: /, sitemap not XML) and recommending Option A, Astro on Cloudflare Pages.
- **Key quotes:** "This is a parked domain on shared hosting, not a website with a CMS."; "Do not claim indexing is guaranteed."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [11] LexBrief docs — Project baseline — LexBrief / Mohith's Brief
- **Summary:** Read-only baseline audit of 13 December 2026: 133 Python files and 70,166 lines, 66 panel routes, 92 test files, 0 publications, 92 of 153 runs abandoned, zero-rupee policy, no cloud execution and no Git history at measurement.
- **Key quotes:** "there is no commit history to compare against"; "the website is a build, not a migration."
- **Source type:** docs (project documentation)
- **Credibility tier:** 1

### [12] X Developers — X API pay-per-usage pricing and credits
- **Summary:** Official pay-per-use price list: text Post Create $0.015 per request, Post Create with URL $0.200 per request, post reads $0.005 per resource, user reads $0.010 per resource, prepaid credits, three-million Post reads per monthly billing cycle cap.
- **Key quotes:** "No subscriptions—pay only for what you use"; "$0.015 per request"; "$0.200 per request"; "Pay-per-usage plans are capped at 3 million Post reads per monthly billing cycle."
- **Source type:** docs (vendor pricing)
- **Credibility tier:** 1

### [13] X Developers — OAuth 2.0 Authorization Code Flow with PKCE
- **Summary:** Official reference for user-context OAuth 2.0 with PKCE, scopes, refresh tokens and token lifetimes. Search snippet only; the page itself was not fetched during retrieval.
- **Key quotes:** none
- **Source type:** docs
- **Credibility tier:** 1

### [14] Buffer — Buffer API | Build with Buffer
- **Summary:** API availability on all current plans including Free; Free gives one API key and one app client with limits of 150 requests per 15 minutes, 600 per 24 hours and 1,000 per channel up to 3,000 per 30 days.
- **Key quotes:** "Access to the API is available on all current Buffer plans, including Free."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [15] Buffer Help Center — Buffer pricing and features
- **Summary:** States the Free plan supports connections for up to three channels at once and a lifetime channel connection limit per social network. Snippet only; verification fetch returned HTTP 429.
- **Key quotes:** "our Free plan supports connections for up to three channels at once"
- **Source type:** docs (vendor help centre)
- **Credibility tier:** 1

### [16] Meta for Developers — Content Publishing (Instagram Platform)
- **Summary:** Professional accounts only; the document states both a 100 API-published posts per 24-hour moving period limit and a 50 published posts per 24-hour limit; carousels count as one post and hold up to 20 items; Reels via media_type=REELS; containers expire if not published within 24 hours; JPEG only.
- **Key quotes:** "Carousels are limited to 20 images, videos, or a mix of the two."; "Accounts are limited to 50 published posts within a 24-hour period"; "limited to 100 API-published posts within a 24-hour moving period"
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [17] Google for Developers — Quota Calculator | YouTube Data API
- **Summary:** Current default allocation: 100 search.list calls, 100 videos.insert calls and 10,000 units per day combined for other endpoints; videos.insert and search.list cost 1 unit inside their own 100-per-day bucket; thumbnails.set 50 units; captions.insert 400 units.
- **Key quotes:** "100 search.list calls, 100 videos.insert calls, and 10,000 units per day combined for all other endpoints"; "Each of these methods has a default daily limit of 100 per day. The quota cost is 1 per call."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [18] Microsoft Learn — Getting Access to LinkedIn APIs
- **Summary:** Scope table entry for Share on LinkedIn: w_member_social with member auth to post, comment and like on behalf of an authenticated member.
- **Key quotes:** "Post, comment and like posts on behalf of an authenticated member."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [19] Microsoft Learn — Share on LinkedIn
- **Summary:** Self-serve product page: adding Share on LinkedIn to an app in the Products tab grants w_member_social without a partner agreement, for the authenticated member's own profile.
- **Key quotes:** "Select your app from My Apps, navigate to the Products tab, and add the Share on LinkedIn product which will grant you w_member_social."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [20] Google for Developers — Usage Limits | Search Console API
- **Summary:** URL Inspection limited to 2,000 queries per day and 600 per minute per site and 10,000,000 per day per project; Search Analytics 1,200 queries per minute per site and per user; rows-per-request not visible on the retrieved page.
- **Key quotes:** "Per-site quota (calls querying the same site): 2000 QPD; 600 QPM"
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [21] Cloudflare — Limits · Workers
- **Summary:** Free plan: 100,000 requests per day resetting at midnight UTC with Error 1027 when exceeded; 10 ms CPU per invocation for HTTP and Cron; 5 Cron Triggers per account; 50 subrequests; 100 Workers; waiting on network or database calls does not count toward CPU time.
- **Key quotes:** "Accounts on the Workers Free plan have a daily request limit of 100,000 requests, resetting at midnight UTC."; "Waiting on network requests (such as fetch() calls, KV reads, or database queries) does not count toward CPU time."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [22] Cloudflare — Cron Triggers
- **Summary:** Cron syntax and UTC execution; finest granularity is once per minute; numeric limits deferred to the Workers limits page.
- **Key quotes:** "Cron Triggers execute on UTC time."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [23] Cloudflare — Limits · Cloudflare Pages
- **Summary:** Free plan: 500 builds per month, one concurrent build, 20-minute build timeout, 20,000 files per site, 25 MiB per file and 100 custom domains per project; Pages Functions requests count toward the Workers plan request quota and CPU limits.
- **Key quotes:** "Requests to Pages Functions count toward your Workers plan request quota and CPU limits."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [24] Cloudflare — Cloudflare Pages product page
- **Summary:** Marketing page states all plans include unlimited sites, seats, requests and bandwidth.
- **Key quotes:** "All plans come with unlimited sites, seats, requests, and bandwidth."
- **Source type:** docs (vendor marketing)
- **Credibility tier:** 1

### [25] Cloudflare — Direct Upload (Pages docs)
- **Summary:** Confirms prebuilt assets can be uploaded to Pages with Wrangler or drag and drop without a Git build; the page carries a banner pointing new static deployments toward Workers Static Assets.
- **Key quotes:** "Upload prebuilt assets to Cloudflare Pages using Wrangler or drag and drop."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [26] Cloudflare — Deploy with Wrangler (Direct Upload with CI)
- **Summary:** Official how-to showing Wrangler deploying a folder of prebuilt assets from CI without Git integration.
- **Key quotes:** "install Wrangler so you can deploy a folder of prebuilt assets by running the following command"
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [27] Cloudflare — Limits · D1
- **Summary:** Free plan: 10 databases, 500 MB maximum database size, 5 GB storage per account, 50 queries per Worker invocation, 100 bound parameters, 7-day Time Travel; daily row limits not listed on this page.
- **Key quotes:** "Maximum storage per account ... 5 GB (Free)."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [28] Cloudflare — D1 Pricing
- **Summary:** Official free-tier daily limits table: 5 million rows read per day and 100,000 rows written per day.
- **Key quotes:** "Rows read, 5 million / day"; "Rows written, 100,000 / day"
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [29] Cloudflare Changelog — D1 enforces free tier daily query limits
- **Summary:** Confirms that since 1 September 2026 D1 queries on Workers Free accounts fail when the daily row read or row write limits are exceeded.
- **Key quotes:** "Beginning September 1, 2026, D1 queries on the Workers Free plan will fail when an account exceeds the daily row read or row write limits."
- **Source type:** docs (vendor changelog)
- **Credibility tier:** 1

### [30] Cloudflare — R2 pricing
- **Summary:** Free tier: 10 GB-month storage per month, 1 million Class A operations per month, 10 million Class B operations per month, zero egress fees (Standard storage).
- **Key quotes:** "Free tier ; Storage, 10 GB-month / month ; Class A Operations, 1 million requests / month ; Class B Operations, 10 million requests / month."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [31] GitHub — Events that trigger workflows (schedule)
- **Summary:** Scheduled workflows run no more often than every five minutes, may be delayed under load, queued jobs may be dropped, run only on the default branch, and in public repositories are disabled after 60 days of inactivity.
- **Key quotes:** "The shortest interval you can run scheduled workflows is once every 5 minutes."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [32] GitHub — GitHub plans and pricing
- **Summary:** Free plan feature list includes 2,000 CI/CD minutes per month for private repositories.
- **Key quotes:** "2,000 CI/CD minutes/month"
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [33] GitHub Docs — About billing for GitHub Actions
- **Summary:** Billing page states private-repository runner cost draws from the account's included compute usage; the numeric minutes figure was not in the retrieved extract.
- **Key quotes:** "Private repositories: The runner cost draws from your account or organization's included compute usage."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [34] Google — Gemini Developer API pricing
- **Summary:** Paid-tier prices per 1M tokens: Gemini 3.5 Flash-Lite $0.30 input / $2.50 output; Gemini 3.1 Flash-Lite $0.25 / $1.50; Gemini 2.5 Flash-Lite $0.10 / $0.40. Free tier states content is used to improve products; paid tier states content is not used to improve products.
- **Key quotes:** "Content **not** used to improve our products." (Paid tier)
- **Source type:** docs (vendor pricing)
- **Credibility tier:** 1

### [35] Tavily — Pricing
- **Summary:** Free tier gives 1,000 API credits per month with no credit card; requests stop when credits are exhausted.
- **Key quotes:** "You start with 1,000 free API credits per month with no credit card required."
- **Source type:** docs (vendor pricing)
- **Credibility tier:** 1

### [36] Tavily — Credits & Pricing
- **Summary:** Confirms 1,000 free credits per month and lists pay-as-you-go at $0.008 per credit (overage price from single extraction, not re-verified).
- **Key quotes:** "Free: 1,000 credits/month."
- **Source type:** docs (vendor)
- **Credibility tier:** 1

### [37] Firecrawl — Pricing
- **Summary:** Official pricing page: free tier of 1,000 credits every month, refreshed monthly, about 1,000 pages, no card; entry paid tier Hobby at $19/month for 5,000 credits.
- **Key quotes:** "Free tier: 1,000 credits every month, refreshed monthly, no credit card required."; "Firecrawl gives you 1,000 free credits every month, which covers about 1,000 pages, and no card is required."
- **Source type:** docs (vendor pricing)
- **Credibility tier:** 1

### [38] XE — USD to INR Exchange Rate Chart
- **Summary:** Mid-market rate measured on the report date: 1 USD = 91.9786 INR at 11:36 UTC on 15 December 2026.
- **Key quotes:** "1 USD = 91.9786 INR ... Dec 15, 2026, 11:36 UTC"
- **Source type:** industry (currency data)
- **Credibility tier:** 2

### [39] Wise — US dollar to Indian rupees Exchange Rate History
- **Summary:** Corroborates the December 2026 range: high of 92.8038 on 10 December 2026 and a low of 91.9963 on 15 December 2026.
- **Key quotes:** "fluctuated between a high of 92.8038 on 10-12-2026 and a low of 91.9963 on 15-12-2026"
- **Source type:** industry (currency data)
- **Credibility tier:** 2

### [40] Owner (Mohith) — ADDITIONAL MAJOR REQUIREMENT — Indian Legal Intelligence & Law Tracker
- **Summary:** Mandatory addendum received 15 December 2026 requiring a continuously operating Indian legal-intelligence system inside LexBrief: nineteen development categories, a tiered official-source registry, Bill-to-commencement lifecycle tracking, judgment intelligence with paragraph references and hashed PDFs, section-level statutory versioning, twenty-six subject classifications, twelve-part impact briefs, watchlists and alerts, cloud scheduling with the laptop off, twenty-three logical entities, integration into the editorial pipeline, a thirteen-page LEGAL INTELLIGENCE section, twelve safeguards, twenty-five acceptance scenarios and all model spend inside the existing INR 1,000 ledger.
- **Key quotes:** "A law receiving assent is not automatically in force on that date."; "Do not invent API endpoints or assume websites expose RSS feeds."; "No statutory commencement assertion without authoritative evidence."; "Do not infer that a judgment has been stayed merely because an appeal or review has been filed."; "No assertion that nationwide monitoring is complete if some courts, States or source categories are inaccessible."; "The system must not automatically publish an AI-generated legal interpretation merely because its source document is official."
- **Source type:** docs (owner specification)
- **Credibility tier:** 1

### [41] LexBrief docs — Current database and migration report
- **Summary:** Records schema v5, the thirty-two tables, the idempotent initialize_schema() that re-runs DDL on every connection, the absence of a version ledger and down-migrations, and the "whole tables join the same way" convention that a v6 legal migration must follow.
- **Key quotes:** "Whole tables join the same way."
- **Source type:** docs (project audit)
- **Credibility tier:** 1

### [42] LexBrief docs — Code reuse and replacement map
- **Summary:** Maps each existing module to what it can keep and what must be replaced; confirms that content_items/content_versions, citations/evidence_links, notifications and source_health are reusable bases for legal records rather than new subsystems.
- **Key quotes:** none.
- **Source type:** docs (project audit)
- **Credibility tier:** 1

### [43] LexBrief docs — Existing feature inventory
- **Summary:** Enumerates the shipped features of the local tool (panel routes, scrapers, publishing adapters, analytics) and identifies the extension points the legal module can attach to.
- **Key quotes:** none.
- **Source type:** docs (project audit)
- **Credibility tier:** 1

### [44] LexBrief docs — Technical debt report
- **Summary:** Lists the structural debt relevant to the module: no robots.txt parsing, partial conditional-fetch support, flat test layout, and lifecycle/approval code that is sound but tightly coupled to editorial briefs.
- **Key quotes:** none.
- **Source type:** docs (project audit)
- **Credibility tier:** 1

### [45] LexBrief docs — Existing publishing adapter report
- **Summary:** Describes the publication adapters, the one-active-publisher-per-channel rule and the UNIQUE (platform, brief_id) duplicate guard that a legal impact brief would inherit.
- **Key quotes:** none.
- **Source type:** docs (project audit)
- **Credibility tier:** 1

### [46] LexBrief source — schema.py and migrations.py
- **Summary:** SCHEMA_VERSION is "5"; initialize_schema() is idempotent and re-runs DDL on every connect; MIGRATION_V5_SQL exists; there is no version ledger and no down path. A legal schema addition should be an additive v6 migration plus a ledger.
- **Key quotes:** "SCHEMA_VERSION = \"5\""
- **Source type:** code
- **Credibility tier:** 1

### [47] LexBrief source — jobs.py, workqueue.py, work.py, install_work_selector_task.ps1
- **Summary:** JobStore with seven job statuses (queued, running, ok, error, deferred, abandoned, cancelled), catch-up and idempotency; the hourly work_tick runs as a Windows scheduled task and claims work with CLAIM_KIND = "migration.claim". This is the pattern the legal monitors extend.
- **Key quotes:** "CLAIM_KIND = \"migration.claim\""
- **Source type:** code
- **Credibility tier:** 1

### [48] LexBrief source — orchestrator.py, lifecycle.py, publishing.py
- **Summary:** Seventeen-state content lifecycle; REPORT_STAGES = ("scrape", "process", "briefs"); approve_brief() routes an insufficiently evidenced brief to verification_blocked; publish_controls provides a master pause; UNIQUE (platform, brief_id) prevents duplicate publication.
- **Key quotes:** "return verification_blocked"
- **Source type:** code
- **Credibility tier:** 1

### [49] LexBrief source — panel.py, base.html, studio.html
- **Summary:** The local panel renders sixty-six routes from a flat eight-link navigation (Dashboard, Review, Channels, Instagram, YouTube, Studio, Providers, Log); /studio already aggregates five sub-pages behind one destination, the pattern the thirteen-page legal section should follow.
- **Key quotes:** none.
- **Source type:** code
- **Credibility tier:** 1

### [50] LexBrief source — http.py, raw_store.py, indiankanoon.py, analytics/sources.py
- **Summary:** PoliteSession applies a request delay, retries, Retry-After handling, a 5 MB cap and a policy.guard check before and after redirects; existing Indian Kanoon, RBI and SEBI scrapers read real sources; there is no robots.txt parser anywhere in the tree.
- **Key quotes:** none.
- **Source type:** code
- **Credibility tier:** 1

### [51] LexBrief source — tests, pytest.ini, ci.yml
- **Summary:** Tests follow the flat tests/test_<module>_<aspect>.py convention; CI runs on windows-latest with scripts/secret_scan.py. The legal acceptance scenarios should become test functions under the same job.
- **Key quotes:** none.
- **Source type:** code
- **Credibility tier:** 1

### [52] Supreme Court of India — official website (archive and robots probe)
- **Summary:** Returned HTTP 403 to the browser-class fetch but HTTP 200 to a plain client; robots.txt is readable and disallows only /wp-admin/; archive links expose a ?format=xml variant. Retrievable with correct client behaviour, but no supported feed.
- **Key quotes:** none (observed status codes).
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [53] Supreme Court of India — Supreme Court Reports search
- **Summary:** scr.sci.gov.in/scrsearch/ is gated by a Securimage CAPTCHA; it cannot be scheduled without bypassing the CAPTCHA, which the requirement forbids.
- **Key quotes:** none (observed CAPTCHA gate).
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [54] eCourts — High Court Services portal
- **Summary:** robots.txt returned 404 and the probe returned 403, with a single 200 only under a minimal user agent. Not reliably automatable; must be registered as partially monitored.
- **Key quotes:** none (observed status codes).
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [55] eCourts — main portal (ecourts2.0 application)
- **Summary:** Redirects to an /ecourts2.0 single-page application with CAPTCHA logic in its JavaScript bundle; sitemap returns 404/500 and rss.xml returns 405. No index to poll.
- **Key quotes:** none (observed routes and status codes).
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [56] eCourts — judgment search
- **Summary:** The judgment search is part of the same interactive eCourts application; no machine-readable index of new judgments was found.
- **Key quotes:** none.
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [57] Delhi High Court — judgment search
- **Summary:** The cleanest judicial source found: a probe of /web/judgement/fetch-data returned a plain HTML table of 506 rows with 505 linked PDFs and no CAPTCHA, suitable for a scheduled conditional fetch.
- **Key quotes:** none (observed 506-row table, 505 PDFs).
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [58] National Company Law Tribunal — order search
- **Summary:** Order search is an interactive per-case form with CAPTCHA; no feed of new orders.
- **Key quotes:** none.
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [59] National Company Law Appellate Tribunal — judgment search
- **Summary:** Judgment search is an interactive form, not a feed; not schedulable without bypassing controls.
- **Key quotes:** none.
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [60] National Green Tribunal — judgment e-journal
- **Summary:** Publishes a curated e-journal of judgments (121 entries seen), which is more automatable than the other tribunals but still curatorial rather than a complete docket.
- **Key quotes:** none (observed 121 entries).
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [61] CESTAT — order search
- **Summary:** Interactive order search; the expected static-PDF route did not resolve (404) during verification, so no static index was confirmed.
- **Key quotes:** none (observed 404).
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [62] ITAT — orders search
- **Summary:** Interactive orders search, per-case; no new-orders feed.
- **Key quotes:** none.
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [63] CAT — judgments
- **Summary:** Interactive judgments interface with CAPTCHA/JS gating; not schedulable under the requirement's rules.
- **Key quotes:** none.
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [64] Securities Appellate Tribunal — orders
- **Summary:** Interactive orders interface; no feed of new orders.
- **Key quotes:** none.
- **Source type:** docs (official tribunal)
- **Credibility tier:** 1

### [65] Supreme Court of India — verdict finder
- **Summary:** verdictfinder.sci.gov.in returned a 3.7 KB single-page application shell with no server-rendered content, so it is not a crawlable index.
- **Key quotes:** none (observed 3.7 KB shell).
- **Source type:** docs (official court)
- **Credibility tier:** 1

### [66] eCourtsIndia — eCourts API write-up
- **Summary:** A third-party description of eCourts data access; useful only as discovery, not as a primary record for legal assertions.
- **Key quotes:** none.
- **Source type:** blog (secondary)
- **Credibility tier:** 3

### [67] TaxTMI — note on ITAT order access
- **Summary:** A professional-publication note on obtaining ITAT orders; credible for discovery, insufficient for primary assertions under the tiering rule.
- **Key quotes:** none.
- **Source type:** industry (professional publication)
- **Credibility tier:** 2

### [68] Gazette of India — eGazette portal
- **Summary:** Returns a live ASP.NET WebForms search (searchmenu.aspx, gazettedirectory.aspx, stategazette.aspx) with no RSS; retrievable by driving the form, not by polling a feed. egazette.nic.in does not resolve.
- **Key quotes:** none (observed WebForms endpoints).
- **Source type:** docs (official gazette)
- **Credibility tier:** 1

### [69] India Code — consolidated statutes front end
- **Summary:** Redirects (301) to indiacode.gov.in and presents a JavaScript-only front end; the underlying repository is reachable through the API in [70].
- **Key quotes:** none (observed 301 and JS UI).
- **Source type:** docs (official statute repository)
- **Credibility tier:** 1

### [70] India Code — DSpace REST API
- **Summary:** An unauthenticated DSpace 9.1 REST API at /server/api returns structured metadata and bitstreams for Acts and amendments — the strongest statutory source in the registry.
- **Key quotes:** "DSpace 9.1" (server header)
- **Source type:** docs (official API)
- **Credibility tier:** 1

### [71] Legislative Department, Ministry of Law and Justice
- **Summary:** Returned HTTP 403 to the browser-class fetch but HTTP 200 to a plain client — a user-agent-selective block, not an outage; method to be re-confirmed from cloud egress.
- **Key quotes:** none (observed 403 then 200).
- **Source type:** docs (official ministry)
- **Credibility tier:** 1

### [72] Parliament of India — sansad.in
- **Summary:** robots.txt returned 404; the site is a Next.js application whose Bills pages assemble content client-side, so the Bills list is not a static document.
- **Key quotes:** none (observed Next.js and client-side Bills).
- **Source type:** docs (official legislature)
- **Credibility tier:** 1

### [73] Reserve Bank of India — robots.txt
- **Summary:** rbi.org.in/robots.txt answers HTTP 418; the legal monitors must handle this explicitly rather than treat it as a transient error.
- **Key quotes:** none (observed 418).
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [74] Reserve Bank of India — RSS feeds
- **Summary:** RBI publishes seven RSS feeds (including notifications), the most machine-friendly regulatory source probed.
- **Key quotes:** none (observed seven feeds).
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [75] Securities and Exchange Board of India — robots.txt
- **Summary:** Permissive robots file: disallows /js, /css, /hindi/js and /hindi/css plus a bare Disallow: line, and otherwise allows crawling.
- **Key quotes:** "Disallow: /js"; "Disallow: /css"; "Disallow: /hindi/js"; "Disallow: /hindi/css"; "Disallow:"
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [76] Securities and Exchange Board of India — RSS
- **Summary:** Provides RSS for press releases, circulars and orders/rulings, making SEBI the second most automatable regulator after RBI.
- **Key quotes:** none (observed RSS endpoints).
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [77] Ministry of Corporate Affairs — notifications and circulars index
- **Summary:** HTML and PDF index pages for notifications and circulars; hashable by conditional fetch rather than a feed.
- **Key quotes:** none.
- **Source type:** docs (official ministry)
- **Credibility tier:** 1

### [78] Central Board of Direct Taxes — Income Tax Department
- **Summary:** Maintains tax and circular feeds plus HTML/PDF indexes; a feed-bearing regulatory source.
- **Key quotes:** none (observed feeds and indexes).
- **Source type:** docs (official tax authority)
- **Credibility tier:** 1

### [79] Central Board of Indirect Taxes and Customs
- **Summary:** HTML and PDF index pages for notifications and circulars; no feed, hashable by conditional fetch.
- **Key quotes:** none.
- **Source type:** docs (official tax authority)
- **Credibility tier:** 1

### [80] Telecom Regulatory Authority of India
- **Summary:** HTML and PDF index pages for regulations, directions and consultation papers.
- **Key quotes:** none.
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [81] Competition Commission of India
- **Summary:** HTML and PDF index pages for orders, regulations and notices.
- **Key quotes:** none.
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [82] Insurance Regulatory and Development Authority of India
- **Summary:** HTML and PDF index pages for regulations, circulars and notifications.
- **Key quotes:** none.
- **Source type:** docs (official regulator)
- **Credibility tier:** 1

### [83] Karnataka Legislative Assembly / Law and Parliamentary Affairs
- **Summary:** Serves a static HTML hub of legislative business, readable by a fetcher; supports the requirement's Central-plus-Karnataka priority.
- **Key quotes:** none (observed 200 static HTML).
- **Source type:** docs (official state legislature)
- **Credibility tier:** 1

### [84] Karnataka — Department of Parliamentary Affairs and Legislation
- **Summary:** Serves static HTML pages for State legislation and gazette material (200), readable without special access.
- **Key quotes:** none (observed 200 static HTML).
- **Source type:** docs (official state department)
- **Credibility tier:** 1

### [85] Ministry of Electronics and Information Technology
- **Summary:** HTML and PDF index pages for notifications, rules and advisories relevant to IT and data-protection law.
- **Key quotes:** none.
- **Source type:** docs (official ministry)
- **Credibility tier:** 1

### [86] Ministry of Environment, Forest and Climate Change
- **Summary:** HTML and PDF index pages for notifications and rules relevant to environmental law.
- **Key quotes:** none.
- **Source type:** docs (official ministry)
- **Credibility tier:** 1

### [87] API Setu — Government of India API marketplace
- **Summary:** The government API marketplace surfaced no judgment or legislation API in the probe; it does not fill the judicial-coverage gap.
- **Key quotes:** none (no relevant API found).
- **Source type:** docs (official platform)
- **Credibility tier:** 1
