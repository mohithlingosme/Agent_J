# LexBrief Personal Brand & PR System V1 — Owner Decisions Register

Status: **baseline draft, produced by the Part C baseline audit**
Generated: 2026-12-19, from the live installation at `C:\LexBrief` (schema v17)
Owner of this document: the owner/operator. Maintained by: Qoder.
Companion documents: `AS_BUILT_BASELINE.md`, `GAP_AND_RISK_REGISTER.md`, `GOAL_DEPENDENCY_GRAPH.md`, `TASK_TRACEABILITY_MATRIX.md`, `V1_IMPLEMENTATION_ROADMAP.md`.

---

## 1. Purpose and rules of use

Part C3 of the master goal requires an `OWNER_DECISIONS_REGISTER.md`. Part K condition 9 requires
that **"all owner decisions and external credentials needed for later goals"** are listed **before**
implementation starts. This document is that list.

It is deliberately **additive** to, and not a replacement for, the existing authoritative owner-gate
document [`docs/operations/OWNER_ACTIONS.md`](../operations/OWNER_ACTIONS.md), which carries the R11
gates **#1–#14**. Per the master goal's rule *"Do not duplicate an existing authoritative document"*,
every decision below that is already an existing gate says so and links to it rather than restating it.
Where this register adds a decision the R11 gate list did not contain — because the personal-brand
objective is new — it is marked **NEW**.

Standing rules that apply to every entry:

1. **No secret values are ever written here.** Only DPAPI vault *key names* and *environment variable
   names* appear. The master goal is explicit: *"Do not request secrets in chat or write them to
   repository files."*
2. **Owner-gated work is not "blocked on Qoder."** Of the 89 register tasks, **67 carry an
   owner responsibility in their `**Responsibility:**` line** (`GOAL_DEPENDENCY_GRAPH.md` §4). Those
   tasks cannot reach *verified working* by writing code alone.
3. **Silence is not approval.** An unanswered decision never becomes an implicit "yes"; the dependent
   task stays at *configuration-dependent* or *not implemented*, and the release note says why.
4. **Qoder must not fabricate an answer, pre-fill a decision, or edit an evidence artefact to make a
   gate pass** (register GOV-004: *"Do not clear a warning by editing evidence files or hard-coding a
   passing state"*; master goal G3: *"Do not fabricate approval"*).
5. Budget values are owner-controlled. The current documented LexBrief budget is **unchanged** in this
   audit: monthly AI ₹1,000, warning ₹640, automated hard stop ₹800, protected reserve ₹200, hosting
   allocation ₹500 separately (`lexbrief/budget.py:43-47`, verified read-only).

**Status vocabulary used in the "State" column:** `OPEN — awaiting owner` (nothing decided),
`PARTIAL` (a related R11 gate exists but does not cover the personal-brand extension),
`PRE-ANSWERED BY THIS AUDIT` (the audit can answer it and only needs ratification).

---

## 2. Decision index

| Block | IDs | Subject | Count |
|---|---|---|---|
| A | D-01…D-06 | Operational integrity, must clear before any expansion | 6 |
| B | D-07…D-14 | Personal identity, brand and authority | 8 |
| C | D-15…D-20 | Monitoring sources, rights and watchlists | 6 |
| D | D-21…D-25 | Research, verification and editorial policy | 5 |
| E | D-26…D-36 | Channels, accounts and credentials | 11 |
| F | D-37…D-42 | Cloud models, budget and host dependencies | 6 |
| G | D-43…D-48 | Website, deployment and public content | 6 |
| H | D-49…D-56 | Measurement, PR, launch and document reconciliation | 8 |

**56 decisions.** Fourteen of them **carry forward an existing R11 gate** rather than inventing a new
one — D-02 (#14), D-03 (#2), D-07 (#9), D-26 (#5), D-27 (#5), D-28 (#4), D-29 (#6), D-30 (#7),
D-31 (#3, and #11 is referenced by D-56), D-33 (#2, #8), D-34 (#8), D-36 (#10), D-37 (#1), D-55 (#13).
The remaining **42 are new or newly-scoped by the personal-brand objective.**

---

## 3. Block A — Operational integrity (clear before expansion)

These six map to register **GOV-004** and risk items **R-01…R-06**. They are deliberately first:
automating a personal brand on top of a breached queue and an uncommitted tree would amplify the
existing faults instead of the brand.

### D-01 — Authorise how the uncommitted R0–R11 working tree becomes commits
- **Why owner-only:** the repository has **no commit for the entire R1–R11 implementation**; 185 paths
  are modified/untracked (`AS_BUILT_BASELINE.md` §2). Commit strategy decides what is reviewable, what
  is squashed, and what stays out of Git. Writing history is the owner's repository decision.
- **Gates:** GOV-002, GOV-004, REL-002, REL-005 (no release can be "verified against a commit" while
  the baseline is a dirty tree).
- **Options:** (a) one baseline commit "R11 as-audit state", then per-programme commits;
  (b) per-release commits reconstructed by module; (c) leave uncommitted and work additively.
- **Recommended:** (a) — it makes every later V1 change diffable and gives REL-005 something to point at.
- **State:** OPEN. **Qoder will not commit without this instruction.**

### D-02 — Clear the stale deferred `model.extraction` backlog
- **Existing gate:** **OWNER_ACTIONS.md #14** (do not restate; run the worker or cancel one by one).
- **New scope added by this audit:** measured 2026-12-19, the oldest open job is now **189.74 h**
  (was 165.60 h at the R11 measurement) — the backlog is aging, not draining. 49 `deferred` + 1 `queued`.
- **Gates:** GOV-004, MON-005, AN-003, REL-001; unblocks SLO `queue_backlog`.
- **State:** OPEN (carried from R11).

### D-03 — Choose and secure an off-machine backup destination
- **Why owner-only:** it creates an external location holding the owner's entire private corpus and
  brand facts. `lexbrief/offsite.py` exists and is tested with stand-ins; **no bucket, path or account
  is configured**.
- **Gates:** GOV-004, OPS-005 (disaster recovery and continuity), REL-005. Related: R11 gate **#2**
  (Fly.io / Cloudflare R2, ≤ ₹500/month).
- **Owner must specify:** destination type (R2 bucket / off-disk folder / removable), and whether the
  copy is encrypted at rest. **Do not paste account keys here** — vault key names only (§9).
- **State:** OPEN.

### D-04 — Approve the data-root permission hardening (`protect --parent`)
- **Why owner-only:** it changes filesystem ACLs on `C:\LexBrief\data` (and the parent), i.e.
  permissions on production infrastructure, and can lock the owner out if applied wrongly.
- **Evidence:** the fresh security posture run reports the `admin_cli status` ACL finding; `admin.json`
  is plaintext-but-ACL-protected, deliberately distinct from the DPAPI vault (`AS_BUILT_BASELINE.md` §7).
- **Gates:** OPS-001 (security and access-control review), OPS-004, GOV-007.
- **State:** OPEN.

### D-05 — Disposition the migration-ledger anomaly
- **Why owner-only:** the audit found the migration ledger records v5→v17 but the live `schema_version`
  bookkeeping and one v16/v17 entry need a decision on whether to re-baseline the ledger or annotate it.
  Touching the ledger of a live database is data-sensitive.
- **Gates:** GOV-004, OPS-005.
- **Recommended:** annotate, do not rewrite; `PRAGMA user_version` stays unused and `meta.schema_version`
  remains the single source of truth.
- **State:** OPEN.

### D-06 — Ratify the baseline re-measurement instead of the carried R11 evidence
- **Why owner-only:** release readiness is an acceptance statement. The fresh SLO run in this audit
  reproduces `queue_backlog` breached and adds the 189.74 h age measurement; `engineering_ready`
  remains false.
- **Gates:** GOV-002, GOV-004, REL-005.
- **State:** PRE-ANSWERED BY THIS AUDIT (needs ratification in `BASELINE_TEST_REPORT.md`).

---

## 4. Block B — Personal identity, brand and authority

The single largest finding of the audit (`AS_BUILT_BASELINE.md` §9, `GAP_AND_RISK_REGISTER.md` R-08):
Brand Studio is **schema-complete and data-empty** — `brand_profiles` 0, `brand_pillars` 0,
`brand_templates` 0, `audience_segments` 0, `voice_rules` 0 rows of usable configuration. **Sixty-one of
the 89 tasks transitively block REL-003, and this block is the root of that chain.** No code change can
supply these facts.

### D-07 — Confirm the master personal brand profile
- **Existing gate:** **OWNER_ACTIONS.md #9** ("Confirm public biography / brand facts — only confirmed
  facts are used"). Extended here to the actual field set BRAND-001 requires.
- **Owner supplies:** preferred public name; display name; short bio; long bio; approved profile links;
  current education, qualifications, roles, projects, publications, achievements.
- **Hard rule carried from the master goal (A2/G2):** *"Never invent or exaggerate biography,
  credentials, appointments, professional experience, client relationships or achievements."* Any field
  left unconfirmed is marked `pending confirmation` and is **unusable in public copy** — Qoder will not
  infer a law licence, employer, or client.
- **Gates:** BRAND-001, BRAND-005, WEB-003, CNT-005, PR-004, REL-003.
- **State:** OPEN. **Highest-leverage decision in the programme.**

### D-08 — Confirm the five content pillars, their boundaries and priorities
- **Owner supplies:** for each of law/regulation, finance/accounting, technology/AI,
  automobiles/petrolhead, interdisciplinary commentary — subjects included, excluded, preferred depth,
  intended audience, source standard; plus the named intersections (law×technology, finance×business,
  AI×professional practice, automotive engineering×ownership).
- **Code consequence found by the audit:** `studio/scoring.py:44 PILLAR_KEYWORDS` currently holds **four**
  pillars, not five, and the 5th (interdisciplinary) has no scoring keywords, so cross-pillar items
  score lowest by construction. This is a real defect to fix once boundaries are approved (BRAND-002).
- **Gates:** BRAND-002, MON-001, MON-002, EDT-001, AN-005.
- **Note:** register BRAND-002 AC3 lets the owner change pillar priorities through Brand Studio —
  *initial proportions are configurable hypotheses, not fixed facts.*
- **State:** OPEN.

### D-09 — Confirm the audience segments and which matter most
- **Owner supplies:** which of the provisional five audiences (law students & professionals;
  finance/accounting learners & practitioners; technology & AI builders; automotive enthusiasts;
  interdisciplinary professionals) are primary, secondary, or out of scope — plus each one's questions,
  knowledge level and useful formats.
- **Gates:** BRAND-003, EDT-001, AN-005.
- **State:** OPEN.

### D-10 — Approve the voice and tone guide, including the sample corpus
- **Owner supplies:** approval of the tone set (informed, curious, analytical, clear, credible,
  approachable, intellectually honest); tone per content type; preferred vocabulary, sentence length,
  technical depth, headline style, first-person policy; prohibited habits; **and 3–5 positive plus 3–5
  negative writing examples the owner has actually written or endorses.**
- **Why owner-only:** the voice is the owner's public identity; a rubric derived from material the owner
  did not approve would score drafts against a voice that is not his (master goal: *"Prompt changes
  cannot silently alter the voice rules"*).
- **Gates:** BRAND-004, CNT-001, CNT-004, EDT-004, RES-006.
- **State:** OPEN.

### D-11 — Supply the personal evidence register documents
- **Owner supplies:** for each biographical claim an evidence source (document, link, date) or an
  explicit owner confirmation, plus visibility (public / private / prohibited) and an approved wording.
- **Code consequence:** no table or service exists for this (R-09 — `verification_reports` is
  claim-shaped, not biography-shaped). Until **BRAND-005** is built, Qoder can store these as
  owner-confirmed text but cannot satisfy the acceptance criterion *"a correction can identify every
  profile and content item using the fact."*
- **Gates:** BRAND-005, CNT-005, PR-004, WEB-003.
- **State:** OPEN (and requires a build, not only a decision).

### D-12 — Approve the public display identity and the media label
- **Owner decides:** whether the public identity is the personal name; whether **"Mohith's Brief"** is
  the editorial label; whether **LexBrief** stays internal-only; and approval of logo, colour,
  typography, profile image, cover images, watermark and avatar/banner derivatives.
- **Why owner-only:** BRAND-006 AC3 — *"the personal brand does not imply a law firm, financial advisory
  firm or business that does not exist."* That is a reputational and legal judgement, not an engineering one.
- **Gates:** BRAND-006, WEB-002, MED-001, SOC-001.
- **State:** OPEN. Assets may need generation (D-41/D-42 territory) or owner-provided photographs.

### D-13 — Approve editorial boundaries and the sensitive-topic policy
- **Owner supplies:** allowed commentary categories; excluded categories; the **do-not-publish topic and
  phrase list**; which subjects require enhanced evidence review (legal claims, financial topics,
  allegations, political/current-affairs commentary, claims about identifiable persons); and which
  require explicit owner review (personal disclosures, controversial opinions, endorsements,
  advice-like wording).
- **Prohibited regardless of answer (master goal G1/G3):** impersonation, fabricated experience, fake
  testimonials, undisclosed paid endorsements, invented affiliations.
- **Gates:** BRAND-007, CNT-002, RES-002, PR-001.
- **State:** OPEN.

### D-14 — Approve the action-authority matrix
- **Owner decides:** for each action class — research, draft, edit, profile change, schedule, publish,
  deploy, connect an account, delete, spend — whether the agent may **do it**, may **prepare it**, or
  must **ask**.
- **Invariants Qoder enforces whatever the answer is (GOV-006):** approval binds to the exact content
  version + hash + platform + target account + media versions + time/visibility; material edits
  invalidate approval; the emergency pause blocks every channel; agents cannot grant permissions,
  override budgets, or change their own scopes; no agent approves its own high-risk output.
- **Evidence:** `agents.py` `PROTECTED_SCOPES` = `approval.approve, agents.manage, budget.override,
  publishing.bypass_gate, security.secrets` — the self-protection half is already implemented; the
  approval *hash-binding* half is not (R-18: `content_versions` has no hash column).
- **Gates:** GOV-006, EDT-005, SOC-002, SOC-008.
- **State:** OPEN.

---

## 5. Block C — Monitoring, sources, rights and watchlists

### D-15 — Source rights and robots review for the registered sources
- **Existing gate:** **OWNER_ACTIONS.md #12** — 18 registered sources, **13 `rights_status =
  "unreviewed"`**, 5 legal sources (`ecourts`, `egazette`, `indiacode`, `sansad`,
  `supreme_court_india`) are **`manual_only`**. Sources stay blocked from fetching until reviewed.
- **New owner input required by the personal-brand objective:** whether the same review extends to the
  *finance/accounting, technology/AI and automotive* sources the five pillars need — the current
  registry is law-weighted, and the audit found **`source_registry` is CLI-only**
  (`python -m lexbrief.source_registry …`) with **no Studio/desktop route**, and the legacy
  `scraper/registry.py` still carries a **different, 13-entry** list. The owner's decision should name
  which list becomes authoritative (MON-001; register R-11).
- **Gates:** MON-001, MON-002, MON-003, RES-001, RES-003.
- **State:** PARTIAL (gate exists, scope must be widened).

### D-16 — Approve each new monitored source, feed or account
- Adding a source is a scope change (GOV-005) and a rights decision (D-15). Owner approves the list;
  Qoder may implement the adapter but not enrol the source.
- **Gates:** MON-001, GOV-005.
- **State:** OPEN.

### D-17 — Supply the reputation watchlist identity set
- **Owner supplies:** name variants and spellings, handles on each platform, personal domain(s),
  project names, employer/alumni names to include **and to exclude** (common-name noise control).
- **Evidence:** `watchlists.py` matches legal instruments only; there is no owner-identity watchlist, so
  PR-001's "monitor mentions of the owner" has no input to work from.
- **Gates:** MON-004, PR-001, PR-002.
- **State:** OPEN.

### D-18 — Confirm the platform-access red line
- **Owner confirms:** the system will **not** use unofficial browser automation to bypass platform APIs
  or approval gates, and will **not** implement automated likes, follows, mass comments, unsolicited
  DMs, mass outreach, or bought engagement (master goal G3; register ACs on MON-006/SOC-005/SOC-006).
- This needs ratifying because two existing Playwright-based capabilities (`creative/render.py` uses
  headless Chromium for **local SVG→PNG rendering only**) could otherwise be read as a licence to add
  browser posting. They are separate, and the register's `playwright 1.64.1` dependency stays rendering-only.
- **Gates:** MON-006, SOC-005, SOC-006, SOC-007, PR-002.
- **State:** OPEN (Qoder treats it as already binding by default).

### D-19 — Set the realistic monitoring and publishing cadence
- **Owner decides** cadence knowing the measured constraint: local Ollama throughput, 8 GB host, one
  model call at a time, `LEXBRIEF_MIN_FREE_RAM_MB` headroom gate, **539–612 s** measured per pipeline
  run, and 49 jobs deferred on RAM alone. V1 planning must assume **a few items per day, not
  continuous publishing** (`GAP_AND_RISK_REGISTER.md` R-21).
- **Gates:** MON-005, OPS-003, EDT-001, AN-003.
- **State:** OPEN.

### D-20 — Approve any external trend/analytics data provider
- Trend and discovery feeds may require third-party endpoints or keys (and, in some cases, payment).
  None is configured; `ZERO_COST_PROVIDER_PLAN.md` is the current default.
- **Gates:** MON-002, MON-006, AN-001.
- **State:** OPEN.

---

## 6. Block D — Research, verification and editorial policy

### D-21 — Approve the citation and source standard per pillar
- **Owner decides** what counts as sufficient authority for each domain (e.g. for law: primary source —
  judgment text, gazette notification, statute section — vs. secondary reporting), and the depth of
  legal/financial caveat wording.
- **Critical code finding (R-12, RES-004):** the evidence/QC layer **never reads**
  `legal_instruments`, `legal_provisions` or `precedent_treatments`. Statutory and citation validation
  is therefore *ungrounded* — the tables exist and are written by the legal lifecycle, but no checker
  consults them. Fixing this is a build item; the *standard* is an owner decision.
- **Gates:** RES-003, RES-004, EDT-004, CNT-002.
- **State:** OPEN.

### D-22 — Approve the verification threshold that lets a draft become "ready"
- **Owner decides** the minimum evidence/quality bar (claim coverage, citation presence, originality
  score, voice-rubric score) at which an item may enter the approval queue, and which items always need
  human review regardless of score.
- **Evidence:** the only originality computation today is intra-draft (`qc.py:1004-1014`: 0.4 when a
  >25-character sentence repeats within the same version, else 1.0; threshold 0.7) — it cannot detect
  overlap with the owner's own back-catalogue or with a source article (R-19).
- **Gates:** RES-002, EDT-004, CNT-006, BRAND-007.
- **State:** OPEN.

### D-23 — Approve the editorial calendar commitments
- **Owner decides** cadence per pillar and per channel, and the seasonality/quiet periods. The register
  is explicit that pillar proportions are hypotheses.
- **Evidence:** `studio/schedules.py` exists with routes (`POST /studio/schedules/create`,
  `…/<id>/toggle`, `…/due`), but the audit measured **2 Windows scheduled tasks and 0 in-app schedule
  rows**, and `ScheduleType.EVERY = ("daily",)` — so weekly/biweekly editorial cadence is not yet
  expressible (OPS-003, EDT-001).
- **Gates:** EDT-001, EDT-002, MON-005, AN-003.
- **State:** OPEN.

### D-24 — Approve the approval-invalidation semantics
- **Owner decides** what counts as a *material* change after approval (text edit? media swap? hashtag
  change? scheduled-time change? audience/visibility change?) and the required re-approval path.
- **Gates:** EDT-005, GOV-006, SOC-002.
- **State:** OPEN. (Build dependency: hash binding on `content_versions` — R-18.)

### D-25 — Corrections, retractions and takedown policy
- **Owner decides** the public correction standard, who authorises a retraction, and whether the site
  publishes a visible corrections record. Today `website.py` renders a **static corrections policy page**
  while asserting "corrections are noted on the article with the date" — **no table and no code
  implements that assertion**, which is a live credibility risk (R-18).
- **Gates:** EDT-005, PR-005, WEB-004.
- **State:** OPEN.

---

## 7. Block E — Channels, accounts and credentials

All eleven decisions in this block are **account-ownership or irreversible-publication** decisions.
Nothing here makes a connector live: per register SOC-002/SOC-003 and master goal G3, *"a connector is
not live until a real authorised test succeeds and the resulting publication is independently
verified."*

| ID | Decision | Existing R11 gate | Channels/tasks gated | Credential needed (name only) |
|---|---|---|---|---|
| D-26 | Approve Instagram Creator connection **and the first live test post** | #5 | SOC-001, SOC-003 | vault secret for `LEXBRIEF_IG_ACCESS_TOKEN`; env `LEXBRIEF_IG_USER_ID` |
| D-27 | Approve YouTube channel OAuth **and the first live upload test** | #5 | SOC-004 | OAuth file for `LEXBRIEF_YT_CREDENTIALS` |
| D-28 | Decide LinkedIn: official-API eligibility for a **personal** profile, else accept package-first | #4 | SOC-005, SOC-002 | none if package-first |
| D-29 | Decide X: authorise OAuth **and manually purchase prepaid API credit** if required | #6 | SOC-006 | vault secret for X token(s) |
| D-30 | Authorise Threads account | #7 | SOC-006 | vault secret for Threads token |
| D-31 | Create the "Mohith's Brief" Facebook Page and authorise the app | #3 | SOC-007 | vault secret for Page token |
| D-32 | Verify the Search Console property and authorise read-only OAuth | — (new) | WEB-007, AN-001 | env `LEXBRIEF_GSC_CREDENTIALS`, `LEXBRIEF_GSC_SITE`; file `search_console_oauth.json` |
| D-33 | Confirm domain ownership/registrar account and hosting plan (≤ ₹500/month) | #2, #8 | WEB-005 | registrar + host credentials (names only) |
| D-34 | Approve each DNS / mail-record change **after a zone export** | #8 | WEB-005 | registrar API token if any; `dns_gate` is `blocked_no_backup` by design |
| D-35 | Choose the deployment target (`none` / `git` / `netlify` / `custom`) | — (new) | WEB-005, REL-003 | env `LEXBRIEF_DEPLOY_MODE`, `LEXBRIEF_DEPLOY_COMMAND` |
| D-36 | Approve newsletter enablement, vendor, consent wording, and confirm real API access | #10 | WEB-006, GOV-007 | vendor API key name; **note: `newsletter.py` sends no email — no mail provider is connected** |

**Audit facts the owner needs before answering D-26…D-31** (`AS_BUILT_BASELINE.md` §5–§6):
`social_accounts` = 0 rows, `channel_connectors` = 0, `connector_health_checks` = 0,
`publication_records` = 0; only **two real HTTP publishing adapters exist** (Instagram, YouTube) plus a
shell-command website push; **LinkedIn has no API adapter at all** (the provider row reads
`UNSUPPORTED_OR_PAID` — the Community Management API requires a registered legal entity); **X, Threads
and Facebook have declared specs but no builder** (`packages.BUILDERS = ("linkedin","instagram")`);
and the studio publishing registry contains only a mock adapter
(`studio/publishing.py:551 _ADAPTERS = {"mock": MockAdapter()}`).
Consequence: for at least four of the seven declared channels, the honest V1 answer is
**package-first + owner-marked-as-posted**, which is exactly what the register's own acceptance wording
allows. Deciding D-28/D-29/D-30/D-31 as "package-first for V1" would remove 4 credential dependencies
without reducing integrity.

---

## 8. Block F — Cloud models, budget and host dependencies

### D-37 — Provide cloud model credentials and authorise paid inference
- **Existing gate:** **OWNER_ACTIONS.md #1**, with the exact owner steps already documented there.
- **Names only:** DPAPI vault secret (e.g. `anthropic-api-key`) set through the Studio secrets panel /
  `lexbrief.studio.secrets.set_secret`; env `LEXBRIEF_MODEL_PROVIDER`, `LEXBRIEF_CLOUD_MODEL`
  (**must match a `model_prices` row**), `LEXBRIEF_FX_INR_PER_USD`, `LEXBRIEF_CLOUD_CREDENTIAL`.
- **Data precondition found by the audit:** only **3 rows exist in `model_prices`**, so any provider/model
  outside those three cannot be cost-accounted — and the rule *"do not make paid calls when price or FX
  data is missing"* will correctly refuse it. The owner's answer to D-37 should therefore name the model
  **and** authorise the price/FX rows that go with it.
- **Gates:** AI-001, AI-002, AI-004, MON-005, RES-006, CNT-001.
- **State:** OPEN. **No paid inference was performed during this audit** (`model_calls: 0`).

### D-38 — Ratify or change the budget values
- **Owner ratifies:** monthly ₹1,000 · warning ₹640 · automated stop ₹800 · reserve ₹200 (and the
  separate ₹500 hosting allocation). Verified present in `lexbrief/budget.py:43-47` and unchanged by
  this audit.
- **Rule:** agents may never alter the budget; no automatic top-up, paid fallback, or provider switch
  without authorisation.
- **Gates:** AI-004 (cost estimation and reconciliation), GOV-005, REL-003.
- **State:** OPEN (ratification).

### D-39 — Approve the per-task model routing policy and prompt-version registry
- **Owner decides** which task classes may use cloud models versus the local route, and the
  cost ceiling per task.
- **Code findings:** the nine `agents.py AGENT_SPECS` currently share **identical defaults**
  (`config.py:29 MODEL = "deepseek-r1:latest"`) — there is **no model-profile layer** (AI-002 absent);
  and prompt versions are **Python string constants** (`extract-v3`, `brief-v3`, `eic-v1`,
  `newsroom-v1`) with **no prompts table**, so prompt versioning cannot be audited or rolled back (AI-005).
- **Gates:** AI-002, AI-003, AI-005, AI-006.
- **State:** OPEN.

### D-40 — Approve the data-classification policy for cloud requests
- **Owner decides** which data classes may leave the machine: public source material yes/no, owner
  biography facts yes/no, unpublished drafts yes/no, subscriber records **no**, credentials **never**.
- **Requirement:** *"Do not upload the whole local database"*; record classification per request;
  prevent prompt injection from escalating tool permissions; treat external content as untrusted.
- **Gates:** GOV-007, AI-003, AI-006, WEB-006.
- **State:** OPEN.

### D-41 — Approve installing FFmpeg on the host
- **Why:** FFmpeg is **not installed**. MP4 assembly is genuinely gated on it —
  `video/assembly.py:889 plan()` returns a `setup_hint` when `can_ffmpeg` is false, and
  `media/worker.py build_qc` validates duration/resolution/loudness only on rendered files.
  Detection is measured (`video/tools.py ffmpeg_report` uses `environment.which("ffmpeg")`), not assumed.
- **Gates:** MED-003, MED-005, REL-001.
- **State:** OPEN.

### D-42 — Approve installing a local voice stack (Piper) and/or STT (whisper.cpp)
- **Why:** both binaries are **absent**; `media/tts.py provider_states` returns
  `cloud_tts: "not configured; paid speech is outside the zero-cost policy"` and `refusal()` is the
  default narration path, so **every narration/voice-over output is currently `unavailable`**.
- **Owner also decides** the voice-consent question: whether the owner's own voice may be synthesised,
  and what disclosure applies to synthetic audio (MED-004).
- **Gates:** MED-004, MED-003.
- **State:** OPEN. **Note:** `local-graphics` renders via **Chromium, not Pillow** — Pillow is also
  absent, which affects image paths that assume it.

---

## 9. Block G — Website, deployment and public content

### D-43 — Approve the site information architecture
- **Evidence:** `website.py REQUIRED_PAGES` = **15** page types, but `bootstrap_required_pages` is
  **never called** outside `website_eval.py:148` and `tests/test_r7_website.py:53` — no route, CLI or
  scheduler invokes it, and `site_pages` = **0 rows** (WEB-001).
- **Owner decides:** which pages exist for V1 and in what order they go live.
- **Gates:** WEB-001, WEB-003, REL-003.
- **State:** OPEN.

### D-44 — Approve the public visual design direction
- **Evidence:** `build_site` emits page HTML, `404.html`, `sitemap.xml`, `robots.txt`, `_redirects`,
  `manifest.json` — and **zero stylesheets** (`grep -c stylesheet lexbrief/website.py` = 0;
  `_html_shell` emits no `<link rel="stylesheet">`). The only CSS in the repo is the admin panel's.
  The site is therefore structurally valid and visually unstyled.
- **Owner decides:** design direction, and whether the brand asset pack (D-12) supplies it.
- **Gates:** WEB-002, BRAND-006.
- **State:** OPEN.

### D-45 — Approve portfolio/project entries and first-person content
- **Evidence:** `about` and `projects` exist as **page slots only**; there is **no projects/portfolio
  entity, table or CRUD** anywhere in the codebase.
- **Owner supplies:** project descriptions, links, dates, demonstrable outcomes — and confirms nothing
  is exaggerated (BRAND-001 rule).
- **Gates:** WEB-003, BRAND-005, CNT-005.
- **State:** OPEN.

### D-46 — Approve article/series presentation templates
- **Evidence:** rendering is semantic Markdown→HTML with JSON-LD `Article`, series/tag/category listing
  pages keyed off revision fields, but **no public template files** exist.
- **Gates:** WEB-004, CNT-004.
- **State:** OPEN.

### D-47 — Approve the privacy, contact and retention rules
- **Owner decides:** purpose, storage location, permitted recipients and retention/deletion rules for
  newsletter subscribers and any contact-form data; approve the public privacy notice wording.
- **Evidence:** `newsletter.py` implements a consent-aware state machine (double opt-in tokens,
  unsubscribe, deletion) but **sends no email — no mail provider is connected**, so the feature cannot
  honestly be presented as live until D-36 is answered; and there is **no contact-submissions table** —
  the contact page is static text.
- **Gates:** GOV-007, WEB-006, PR-003.
- **State:** OPEN.

### D-48 — Confirm the public persona wording boundary
- **Owner confirms** the wording that keeps a personal brand from reading as an institution: no
  implication of a law firm, financial advisory practice, or agency that does not exist; no claim of
  professional services offered; appropriate "personal views / not legal or financial advice" framing
  where commentary touches law or finance.
- **Gates:** BRAND-006, BRAND-007, WEB-001, CNT-002.
- **State:** OPEN. Qoder proposes this be treated as **binding** for all drafts once answered.

---

## 10. Block H — Measurement, PR, launch and document reconciliation

### D-49 — Supply platform analytics access, or accept manual observations
- **Evidence:** platform analytics are absent; `metric_definitions` has **0 rows** because
  `ensure_metric_definitions` is **never called at startup**; Search Console is credential-gated (D-32).
- **Owner decides:** connect read-only analytics where available, otherwise enter observations manually
  (which the register allows: *"manual posts are labelled as owner-reported"*).
- **Gates:** AN-001, AN-002, AN-004.
- **State:** OPEN.

### D-50 — Approve the metric definitions and the north-star metric
- **Owner decides** which metrics define "quality of public presence" and explicitly **rejects**
  vanity proxies as targets (master goal A1: *"not a promise of followers, reach, clients, income or
  social engagement"*).
- **Gates:** AN-001 (KPI framework), AN-004, AN-005.
- **State:** OPEN.

### D-51 — Approve the KPI/goal thresholds and reporting cadence
- **Evidence:** report kinds are `KINDS = ("daily","weekly","window")` — **there is no monthly report**
  (AN-003), yet monthly is the natural brand-review period. Existing goals/KPI functions are present but
  unpopulated with owner-approved targets.
- **Gates:** AN-003, AN-005, REL-004.
- **State:** OPEN.

### D-52 — Decide whether a public newsletter/digest is in V1
- **Owner decides** yes/no. If yes, D-36 (vendor + real delivery path) must be answered before the
  feature is presented as live. If no, PR-003 and the newsletter half of WEB-006 are recorded as
  deferred-scope-like work and **not** left as silent half-implementations.
- **Gates:** WEB-006, GOV-007, OPS-004.
- **State:** OPEN.

### D-53 — Approve reputation-incident handling
- **Owner supplies** response templates/approved wording for corrections, misleading attribution,
  plagiarism accusations, and negative commentary; and names who may respond publicly (only the owner
  by default).
- **Evidence:** `incidents.py` exists and is the only substantial PR-family implementation (PR-005
  partial); PR-001…PR-004 are **absent** (keyword census: `endorsement` 0 hits, `milestone` 1 fixture hit).
- **Gates:** PR-005, OPS-006, EDT-005.
- **State:** OPEN.

### D-54 — Approve the opportunity-handling rules
- **Owner confirms** that professional opportunities, introductions, collaboration requests, interview
  acceptance and public replies **remain owner-approved**, and defines the triage/SLA for surfacing them.
- **Gates:** PR-001, PR-003, GOV-006.
- **State:** OPEN.

### D-55 — Ratify the V1 acceptance criteria and sign the release checklist
- **Existing gate:** **OWNER_ACTIONS.md #13** — read then sign
  `python -m lexbrief.hardening checklist --evidence-dir docs\evidence\r11` and, only if satisfied,
  `… signoff --signer "<name>" --statement "<one sentence>" --i-am-the-owner`.
- **New scope:** V1 acceptance must be stated against the **personal-brand** outcome (REL-003), not
  only the R11 engineering checklist. The audit's honest position: sign-off is currently **refused by the
  tool itself** because `slo_state: fail` — and that is correct behaviour, not a defect to route around.
- **Gates:** REL-002, REL-003, REL-005, GOV-004.
- **State:** OPEN (blocked behind D-02).

### D-56 — Reconcile the predecessor planning documents with this register
- **Why:** the repository already carries `docs/PERSONAL_BRAND_PLATFORM_PLAN.md` (explicitly marked
  *"proposal. Nothing in this document has been implemented"*, with §8 owner questions overlapping
  GOV-001/WEB-005/SOC-006) and `docs/IMPLEMENTATION_PLAN.md`, plus the separate requirement ID space
  `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (**FR-001…FR-075**).
- **Existing gate referenced:** **OWNER_ACTIONS.md #11** ("separate release decision for commercial
  multi-tenant launch") — under V1 that decision is **recorded as deferred, not cancelled**, and it is
  the same decision as FUT-001/FUT-002.
- **Owner decides:** which document is authoritative going forward, whether the plan proposal is
  superseded by this register, and confirmation that **FUT-001 (multi-client/business marketing)** and
  **FUT-002 (lead generation / campaign services)** remain explicitly deferred.
- **Gates:** GOV-001, GOV-003, GOV-005, R-26, R-27.
- **State:** OPEN.

---

## 11. Credential inventory — names only, never values

Part K requires listing *"external credentials needed for later goals"*. Values must be supplied through
the DPAPI vault / Studio secrets panel or environment, **never** in chat, Git, or this file.

| Kind | Name | Purpose | Decision that unlocks it |
|---|---|---|---|
| DPAPI vault secret | `anthropic-api-key` *(example name; owner chooses)* | Cloud model inference | D-37 |
| Environment | `LEXBRIEF_MODEL_PROVIDER` | Selects anthropic / openai / google | D-37 |
| Environment | `LEXBRIEF_CLOUD_MODEL` | Must match a `model_prices` row | D-37 (+ price rows) |
| Environment | `LEXBRIEF_CLOUD_CREDENTIAL` | Points at the vault **secret name**, not the key | D-37 |
| Environment | `LEXBRIEF_FX_INR_PER_USD` | Cost conversion; paid calls are refused without it | D-37 |
| Environment | `LEXBRIEF_SECRET_BACKEND` | Chooses the secret backend | OPS-006 |
| Environment | `LEXBRIEF_IG_ACCESS_TOKEN`, `LEXBRIEF_IG_USER_ID` | Instagram Graph publishing | D-26 |
| Environment | `LEXBRIEF_YT_CREDENTIALS` | YouTube OAuth/upload | D-27 |
| Environment | `LEXBRIEF_GSC_CREDENTIALS`, `LEXBRIEF_GSC_SITE` (+ `search_console_oauth.json`) | Search Console read-only | D-32 |
| Environment | `LEXBRIEF_DEPLOY_MODE`, `LEXBRIEF_DEPLOY_COMMAND`, `LEXBRIEF_PAGES_COMMAND` | Website deploy | D-35 |
| Environment | `LEXBRIEF_PUBLIC_BASE_URL`, `LEXBRIEF_FEED_URL`, `LEXBRIEF_SITE_NAME` | Canonical URLs once the site is public | D-33/D-35 |
| Environment | `HF_TOKEN` | Optional image/video providers (`hf-ltx-2-3`) | D-20/D-42 — **paid/quota, needs explicit approval** |
| Vendor API key | newsletter provider (beehiiv or chosen vendor) | Newsletter delivery | D-36 |
| Registrar/host | Domain registrar + hosting account | DNS and deployment | D-33/D-34 |

**Host software dependencies that are not credentials but block tasks:** FFmpeg (D-41), Piper (D-42),
whisper.cpp (D-42), **Pillow** (absent; `local-graphics` currently renders through Chromium instead).

---

## 12. Decision → task coverage summary

| Decision block | Owner-gated register tasks it unblocks |
|---|---|
| A (D-01…D-06) | GOV-002, GOV-004, OPS-001, OPS-002, OPS-005, REL-002, REL-005 |
| B (D-07…D-14) | BRAND-001…BRAND-007, GOV-001, GOV-006, WEB-003, CNT-003 (D-10), EDT-003 (D-08/D-10), MED-002 (D-12), SOC-009 (D-12) |
| C (D-15…D-20) | MON-001…MON-006, RES-001, PR-001, PR-002, OPS-003 |
| D (D-21…D-25) | RES-002, RES-003, RES-004, RES-005, EDT-001, EDT-003 (D-23), EDT-004, EDT-005, EDT-006 (D-23), CNT-006 |
| E (D-26…D-36) | SOC-001…SOC-009, WEB-005, WEB-006, WEB-007, PR-003 |
| F (D-37…D-42) | AI-001…AI-007, MED-003, MED-004, MED-005, CNT-003 (D-37/D-39), OPS-004 (D-40), GOV-007 |
| G (D-43…D-48) | WEB-001…WEB-006, CNT-004, CNT-005, BRAND-006, MED-002 (D-44), OPS-004 (D-47) |
| H (D-49…D-56) | AN-001…AN-005, PR-001…PR-005, EDT-006 (D-50), OPS-006, REL-001…REL-005, GOV-005, FUT-001, FUT-002 |

Coverage check: **all 89 register task IDs appear in this table or in Block E's ranges**, and every
decision cited above is the same ID recorded in that task's row of the matrix. A task is listed under the
block containing its *principal* decision; several tasks cite decisions in more than one block (e.g.
RES-005 cites D-21/D-22 in D and D-37 in F), so the matrix column is the authority for the full set.

The authoritative per-task owner column lives in `TASK_TRACEABILITY_MATRIX.csv` (column
`owner_decision_or_credential`), which cites these IDs.

---

## 13. What Qoder will not do while these are open

- Will not read, export, or request the value of any vault secret, token, or key.
- Will not make a paid model call, buy credits, enable auto top-up, add a paid fallback, or switch
  providers without D-37/D-38.
- Will not publish, schedule a live publication, connect an account, push a deploy, or touch DNS
  without the matching decision in Block E/G.
- will not alter global policy, the emergency-pause state, budget constants, or agent permission scopes.
- Will not mark a task *verified working* on the strength of a screenshot, a registered agent, a UI
  button, a code file, or an empty-but-correct table (Part B2: *"a brochure, screenshot, database row,
  registered agent, UI button or code file does not independently prove that a complete working feature
  exists"*).
- Will not implement the deferred scope: client marketing workspaces, multi-brand workspaces, agency
  functionality, lead generation/CRM, paid advertising management, business-client campaigns, unsolicited
  DM campaigns, automated likes/follows/mass comments/engagement farming, bought followers, or
  unrestricted autonomous outreach.
