# Acceptance test matrix

**Phase 0 deliverable 12 of 13.** This file is the test plan, not a test result.
No row below has been executed: the product it describes does not exist yet.
Every row names the method, the artefact that proves it, the phase and task that
will produce it, and what the owner must do. Where today's build can already be
measured, the last column records that measurement and it is **not** a pass.

**The rule this file exists to enforce** (master prompt, final acceptance): a
dashboard, a mock-up, a successful API smoke test or a generated article is not
proof of completion. A row passes only when the real end-to-end action happened
on the real account or the real site and left an artefact a second person could
check.

---

## 0. Rules of evidence

1. **Every pass names an artefact**: a public URL, a provider ID (post ID, video
   ID, deployment ID), a ledger row, a file path, or a provider-console export.
   "It worked" is not evidence.
2. **Timestamped.** Each artefact carries the date and time it was produced and
   the date and time it was checked. Provider data changes; an old pass is stale.
3. **Witnessed where the owner's account is involved.** The owner sees the post,
   the upload or the deployment, or the console export, at the time of the test.
4. **Test content is labelled.** A test post says TEST in its text where the
   platform allows it, and is archived or deleted after capture unless the owner
   wants the first real post to be the launch. Deletion is itself recorded.
5. **Spending rows are gated.** Any test that creates an X post spends $0.015,
   or $0.200 if it contains a URL, at the price measured 2026-12-13. It runs
   only after the owner approves the spend and only against the prepaid balance;
   the cost row is part of the evidence.
6. **Blocked is an honest result.** A row with a missing credential or an
   unapproved owner input is recorded as `BLOCKED — <what is missing>`, never as
   passed, and never filled in from prediction.
7. **A failure stays in the file.** The matrix is a record, not a pitch.
8. **No secrets in evidence.** Screenshots and exports are redacted before
   storage: no tokens, no cookies, no full credential files.

---

## 1. The twenty final criteria

Baseline column: what was measured on 2026-12-13 (see `PROJECT_BASELINE.md`).
"Not built" means the capability does not exist; "partial" means something
related exists but cannot satisfy the criterion as written.

| # | Criterion | How it is proven | Evidence artefact | Phase / task | Owner role | Baseline today |
|---|---|---|---|---|---|---|
| 1 | The native desktop app launches independently of a browser | Launch the installed app with the default browser closed and no `python -m` console; the window renders and a control performs a real action (e.g. reads the job list from the API) | Screen recording with clock; process list showing no browser process; the API call in the Worker log | P9-02, P9-03, P9-05 | Installs and launches | Not built: PySide6 absent; "desktop" starts Flask and opens a browser |
| 2 | The cloud executes the editorial workflow with the PC switched off | Shut the laptop down at a recorded time; a scheduled run ingests, researches and drafts, writes D1 rows and an artefact; the owner starts the laptop the next day and sees the result | GitHub run log with start/end timestamps **after** the shutdown time; D1 row IDs; artefact URL; laptop shutdown/start times | P1-08, P4-01, P5-03 | Shuts laptop down; confirms result afterwards | Not built: no cloud job, no cloud DB |
| 3 | Research dossiers are generated from real sources | Open one dossier; fetch every cited source URL; compare the stored extract with the live page | Dossier file; per-source HTTP status and retrieval date; extract diff for a 3-source sample | P4-02 | None | Local research exists; no dossier object |
| 4 | Important claims have traceable evidence | Sample 10 consequential claims from one article; each must resolve to an evidence row with URL, exact extract, publication date, retrieval date and verification state; re-check 3 by hand | Evidence rows with IDs; the article's claim IDs; a re-check note per sampled claim | P4-03, P4-04 | None | Partial: 496 claims / 546 links exist locally; no cloud ledger |
| 5 | Content follows the owner's approved identity and voice | Diff a draft against the approved brand record and two approved writing samples; every first-person fact must exist in the facts register with a source field | Brand record version; facts rows; draft; diff note; owner's written approval | P2-01, P2-02, P5-03 | Supplies real biography and approves voice | Not built: no brand record |
| 6 | The website is operational on mohithbrief.in | `curl -I https://mohithbrief.in/` returns 200 with a certificate valid for the hostname; the page is the site, not a placeholder; sitemap is XML; robots allows crawling; canonical and schema present | Command output with date; certificate subject/SAN; page body hash; sitemap and robots files | P3-05, P10-02 | Approves DNS change and deploy | Fails: parked page, `CN=*.bigrock.com`, robots `Disallow: /`, sitemap is HTML |
| 7 | Instagram Creator publishing works | Publish a test image post through the adapter; fetch the post back by ID; confirm media URL and caption | Graph API response ID; public post URL; ledger row; screenshot | P6-01 | Signs in; confirms eligibility | Adapter exists; never published (**0** rows in `publications`) |
| 8 | LinkedIn publishing works through an authorised provider **or** a documented manual fallback | Path A: Buffer scheduled post to the personal profile returns an ID and the post appears. Path B: Buffer Free has no API key → a ready-to-publish package exists and a record says the connector is unavailable | Buffer post ID + URL, **or** package file path + the unavailability record + the probe result | P6-03, P6-04 | Checks Buffer Settings → API | Not built; catalogue says `UNSUPPORTED_OR_PAID` |
| 9 | YouTube Shorts publishing works | Upload a ≤60 s vertical video as a Short; confirm title, description, tags, thumbnail, captions, status and remote URL | Video ID, public URL, thumbnail fetch, caption track list | P6-02 | Authorises the channel | Adapter exists; state `TEMPORARILY_UNAVAILABLE` (no credential) |
| 10 | X/Twitter publishing works | OAuth 2.0 PKCE sign-in; create one text post and one thread; fetch each back; post IDs and URLs stored; cost row per create | Post IDs/URLs; OAuth identity (handle, user ID); ledger rows with the $0.015 unit | P6-05, P6-06 | Creates the app; approves prepaid credit | Not built: no adapter, no host, no credential slot |
| 11 | Every published item has a verified destination record | Query all publications; every row has platform, external ID, URL, timestamp and parent content ID; zero published items without a row; fetch 3 rows back from the platform | SQL result; 3 fetch-backs | P7-01, P11-03 | None | Vacuously true (0 publications); proves nothing yet |
| 12 | Media is correctly stored and attached | Upload an image; the R2 object hash equals the local hash; the public post displays it; the media row links object → post | SHA-256 of both copies; object key; post URL; ledger row | P8-01, P6-01 | None | Local media library has 10 assets; no cloud store |
| 13 | Scheduled content queues replenish safely | Let the queue fall below the threshold; the scheduled run tops it up; run twice and confirm idempotency (no duplicate items) | Queue depth before/after; the two run logs; duplicate check query | P1-06, P7-03 | None | No cloud queue |
| 14 | Analytics display actual provider data | Compare the app's figure with the provider console at the same timestamp (±10 min); where a plan does not expose a metric, the app says "not exposed" | Console screenshot; app screenshot; delta calculation; the "not exposed" label | P10-03 | Provides console access | 0 analytics snapshots; nothing to display |
| 15 | The monthly budgets are enforced | Seed the ledger to ₹641 → a warning appears; to ₹799 → a metered call is refused with the remaining balance named; to ₹801 → automation refuses; zero-cost work continues | Ledger rows; refusal messages; the run that continued | P5-02 | Approves the ₹640/₹800 limits | Policy pins ₹0; 7 live tables carry `CHECK (cost_inr = 0)` |
| 16 | API keys remain protected | `git grep` and log grep for token prefixes return nothing; the credential store is DPAPI/Credential Manager; the UI never renders a token; CI secret scan passes | Grep output; storage location proof; UI screenshot; CI run | P1-02, P6-05, P9-03 | Supplies credentials only through the approved store | Credentials exist on disk, not DPAPI (TD-13) |
| 17 | Jobs recover after interruptions | Kill a runner mid-job; the lease expires; the retry completes; the result is single, not doubled | Killed run log; lease timestamp; retry log; output count | P1-06, P11-02 | None | Local only: 92 of 153 runs abandoned |
| 18 | No duplicate posts are generated through retries | Inject a timeout after a successful create; the retry must see the ledger and not re-post; repeat for a thread | Ledger row; the single post ID; the retry log | P6-08 | None | No cross-channel duplicate guard; `UNIQUE (platform, brief_id)` exists locally |
| 19 | The owner can pause every channel | Press master pause; a scheduled post is skipped and the reason logged; press per-channel pause; only that channel skips; resume restores | Run log; control row; skipped-item reason | P7-03 | Presses the control | Controls exist: 6 platforms, `automatic = 0` everywhere; nothing consumes them yet |
| 20 | The application produces a reliable weekly personal brand report | A weekly report exists with measured values, source links, cost totals and next week's plan; the owner reads it and the numbers match the consoles | Report file; ledger totals; console comparison | P10-04 | Reads and accepts | No report |

---

## 2. Website tests (Part 7)

These sit behind an approval gate: no DNS or production change runs without the
owner's explicit approval (`WEBSITE_AUDIT.md`, `P3-05`).

| ID | Test | Pass condition | Task |
|---|---|---|---|
| W1 | Local build | `npm run build` produces the eight pages with zero errors; every page names its content source | P3-02 |
| W2 | Preview deployment | A Pages preview URL exists, is HTTPS, is not the production domain, and robots is `noindex` | P3-04 |
| W3 | Approval gate | Attempting a production deploy without the approval record is refused and logged | P3-05 |
| W4 | Production deploy | Deploy after approval; record the deployment ID, the DNS values that were live before and after, and the previous deployment that rollback would target | P3-05 |
| W5 | Verification | TLS valid for `mohithbrief.in` and `www`; 200 for the homepage; sitemap XML; robots allow; canonical and schema on article pages | P3-05, P10-02 |
| W6 | Rollback | Roll back to the recorded previous deployment; the site serves the previous version; record the time taken | P3-06 |
| W7 | Version history | Edit an article; the previous version is retrievable and the diff is visible | P3-03 |

**Current site state, for contrast:** HTTP 200 placeholder; HTTPS certificate
`CN=*.bigrock.com`; HTTPS 302 → `/404.html` with `X-Robots-Tag: noindex,
nofollow`; robots `Disallow: /`; sitemap not XML. Nothing here can be mistaken
for W5.

---

## 3. Channel tests beyond the twenty

### 3.1 Instagram (`P6-01`)

| Test | Pass condition |
|---|---|
| Authentication | Token belongs to the intended account; account ID recorded |
| Creator eligibility | The API reports a professional/creator account; if not, the result is a named refusal, not a retry loop |
| Single image | Published, fetched back, media URL resolves |
| Carousel | If the API still supports it: 2–3 slides published as one post; if not: an explicit "not supported" record |
| Reel | Same rule: one real Reel, or an explicit "not supported" record |
| Scheduling | A scheduled item publishes at the expected time (± platform tolerance), or the platform's own scheduler is used and recorded |
| Verification | The post URL is public and the caption matches the approved text |

### 3.2 YouTube (`P6-02`)

| Test | Pass condition |
|---|---|
| OAuth | Channel ID and title recorded; scope list recorded |
| Upload | Video ID returned; status polled to the intended visibility |
| Metadata | Title, description, tags match the approved item |
| Thumbnail | Set and fetched back |
| Captions | A caption track exists and matches the script |
| Remote URL | `https://youtu.be/<id>` resolves |
| Quota | Units consumed recorded from the console, not guessed |

### 3.3 X (`P6-05`–`P6-07`)

| Test | Pass condition |
|---|---|
| PKCE sign-in | Authorise URL uses S256; callback exchanges code; handle and user ID stored |
| Token protection | Token in the credential store only; absent from logs, Git and the UI |
| Text post | Created; ID and URL stored; cost row $0.015 |
| Thread | N posts chained; order verified by fetching the conversation |
| URL post | Created; cost row **$0.200**, recorded as the URL variant, not $0.015 |
| Media | If still supported on the plan: one image post; if not: an explicit record |
| Rate limit | A 429 backs off and retries once; no duplicate |
| Revoke-and-retry | Revoked token stops the queue and reports it; re-auth restores it |
| Metrics | Owned-post reads create cost rows at $0.001; where reads are not exposed, the app says so |
| Console match | Month-to-date ledger equals the X console's usage for the same period |

### 3.4 LinkedIn and Buffer (`P6-03`, `P6-04`)

| Test | Pass condition |
|---|---|
| Eligibility probe | On the owner's own Buffer account, Settings → API either shows a key (Path A) or does not (Path B); the result is recorded with a screenshot |
| Path A | A scheduled post to the personal profile returns an ID and appears |
| Path B | No claim of publishing; a ready-to-publish package exists; the connector is recorded as unavailable; any paid alternative is proposed, not bought |
| Fallback honesty | The UI and the report both say which path is active |

### 3.5 One publisher per channel (`P6-08`)

| Test | Pass condition |
|---|---|
| Provider switch | The setting names exactly one publisher per channel |
| Second-publisher refusal | Asking a second publisher to send the same parent item is refused with a named reason |
| Duplicate key | The key is parent content ID + destination; a re-run is a no-op |

---

## 4. Cloud and reliability tests

| ID | Test | Pass condition | Task |
|---|---|---|---|
| C1 | Schedule drop | Disable the schedule, enqueue work, re-enable: the catch-up run completes the work once | P1-06, P1-07 |
| C2 | Lease expiry | A dead runner's lease expires; another runner takes over; no double write | P1-06 |
| C3 | Worker CPU bound | A Worker invocation reports its CPU time and stays under 10 ms; heavy work is dispatched, not run inline | P1-05, P1-07 |
| C4 | GitHub minutes | Usage measured against the included allowance; an 80 % warning exists | P1-07 |
| C5 | D1 export and restore | Export, drop into a scratch database, restore, row counts match | P1-04 |
| C6 | R2 integrity | Uploaded object hash equals the local hash on download | P8-01 |
| C7 | Secret rotation | Rotating one credential does not require a code change; the old one stops working | P1-02, P6-05 |
| C8 | Offline desktop | With the network cut, the app shows a cached, read-only recent view and says it is stale | P9-04 |
| C9 | Selector stays model-free | `work.cmd tick` still claims without loading a model or touching the network | existing behaviour, regression test |

---

## 5. Editorial integrity tests

| ID | Test | Pass condition | Task |
|---|---|---|---|
| E1 | No invented citations | An adversarial draft with a plausible but fake citation must be marked unsupported, not verified; the fake URL is not followed as evidence | P4-03, P4-04 |
| E2 | Conflicting evidence | A claim with two opposing sources shows both and the conflict state | P4-03 |
| E3 | Sensitive-content gate | Legal, political, financial and unverified items require human review; an attempt to auto-publish is refused and logged | P5-05, P7-03 |
| E4 | First-person facts | An unapproved experience cannot appear in a draft; the facts register test refuses a fact with no source field | P2-01, P2-02 |
| E5 | Restricted topics | A restricted-topic request is refused with the reason | P2-01 |
| E6 | Verification states | Every claim moves only through the allowed states; "verified" cannot be set by the model itself | P4-04 |

---

## 6. Integrated end-to-end tests

| ID | Test | Pass condition | Task |
|---|---|---|---|
| I1 | One topic, seven artefacts | One parent ID yields website article, LinkedIn post, X post, thread, Instagram carousel, Reel script, Shorts script and newsletter excerpt; all share the parent ID; the canonical URL points at the article | P7-04 |
| I2 | Adaptation, not duplication | No two channels carry identical text; a diff shows platform-appropriate changes | P7-02 |
| I3 | Approval to publication | An approved calendar item publishes on schedule; a rejected item does not | P7-03 |
| I4 | Cloud with the laptop off | Acceptance 2 repeated end-to-end: research → draft → queue while the laptop is off; publish the approved item on schedule | P1-08 |
| I5 | Weekly report | The report's numbers match the ledger and the consoles; the owner can act on it | P10-04 |
| I6 | Pause everything | Master pause stops all scheduled sending within one cycle; queued work is preserved | P7-03 |

---

## 7. Where the build stands today

This is the honest starting line, measured 2026-12-13:

| Area | Measurable today |
|---|---|
| Unit/regression suite | 2,841 passed across 89 files; 2,802 collected after #127; no authoritative whole-suite run recorded after #130 |
| Publications | 0 rows — no channel has ever published through this build |
| Reliability | 92 of 153 runs abandoned; 44 of 55 jobs deferred |
| Memory | 4 Instagram job errors at 1,479 MB free RAM on an 8 GB host |
| Desktop | Flask panel, 66 routes; PySide6 absent |
| Policy | ₹0 pinned; 7 live tables reject any recorded cost |
| Cloud | none |

Consequently: criteria 1, 6, 7–14 (for the new channels), 16–20 are **not
testable today**; criteria 3–5 and 15 are partial; criteria 11 and 19 exist only
as vacuously true or unused controls. No row is passed.

---

## 8. Evidence storage

At execution time, evidence lives outside the source tree:

- `docs/phase0/evidence/` for this audit's own artefacts (none yet — Phase 0
  produced documents, not test results).
- A separate evidence directory per release, named `evidence-<date>-<phase>/`,
  containing: run logs, command output, console exports, redacted screenshots
  and the filled matrix.
- Each row's evidence is referenced by relative path plus a one-line description.
- The filled matrix is committed with the release tag, so a later reader can tell
  which claims were proven when.

## 9. What would make a pass invalid

- The provider changed the API or the plan (a stale pass).
- The credential was revoked after the test.
- The site was redeployed after W5 without re-running it.
- The ledger was edited by hand without a matching console export.
- The test artefact was produced by a mock or a fixture rather than the real
  service. Mocked tests are unit tests, not acceptance tests.