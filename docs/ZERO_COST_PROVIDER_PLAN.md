# Zero-cost provider plan (Phase 0)

The platform brief's absolute rule: **₹0 on AI inference, image generation, video
generation, voice, transcription and any compulsory third-party AI service.** No paid
fallback, no trial credits used as a substitute, no silent downgrade path to a paid
endpoint, and no evasion of someone else's free quota.

Everything below was verified against primary sources on 2026-12-11. Anything I could
not confirm is labelled **UNVERIFIED** and must not be relied on by code.

## 1. The policy is enforced in code, not in a flag

`.env` values alone are not a control — anything can set them. The enforcement point is
a single module every outbound adapter must import:

```python
# lexbrief/policy.py  (new)
AI_BUDGET_INR = 0
ALLOW_PAID_AI = False
ALLOW_PAID_IMAGE_GENERATION = False
ALLOW_PAID_VIDEO_GENERATION = False
ALLOW_PAID_INFERENCE = False
ALLOW_PAID_TTS = False
ALLOW_AUTO_BILLING = False
ALLOW_CREDIT_PURCHASE = False
ALLOW_PAID_FALLBACK = False
```

Rules the module enforces, each with a test:

1. **Allow-list of hosts, deny by default.** Only hosts registered as free in the
   provider table may be contacted. A URL that is not on the list raises
   `PolicyViolation` before any socket is opened. This is what stops a "free" Space
   that quietly proxies to fal.run (see §4).
2. **No credential may look like a billing handle.** The policy refuses to store a
   field named like an API key for a provider marked paid.
3. `provider_calls.cost_inr` has a database `CHECK (cost_inr = 0)`, so even a bug
   cannot record spend silently.
4. **Paid fallback is structurally impossible**: an adapter returns
   `DEFERRED` when its provider is unavailable; there is no code path that selects a
   different provider by cost. The queue keeps the job, the prompt and the storyboard,
   exactly as §5-D of the brief requires.
5. `.env.example` documents the flags but the constants are not overridable to `true`
   by a config value; changing them is a code change with a test that fails if flipped.

Acceptance test 10 in the brief maps to these five rules directly.

## 2. Verified facts about the requested providers

| Claim | Value | Source |
| --- | --- | --- |
| Public Spaces are callable as APIs | "If you can use a Space in your browser, you can call it as an API"; no owner opt-in needed | [Spaces API endpoints](https://huggingface.co/docs/hub/spaces-api-endpoints) |
| Hub rate limits, 5-minute window | Anonymous **500 API calls/IP**; free account **1,000**; PRO 2,500 | [Hub rate limits](https://huggingface.co/docs/hub/rate-limits) |
| **ZeroGPU GPU time per day** | Unauthenticated **2 min**, free account **5 min**, PRO 40 min; resets 24 h after first use; remaining quota affects queue priority | [Spaces ZeroGPU](https://huggingface.co/docs/hub/spaces-zerogpu) — **re-read directly on 2026-12-11** |
| Card requirement | A free account needs **no card** and **cannot** buy more GPU time on the free tier — usage simply stops. Only PRO/Team/Enterprise extend, at $1 per 10 min | same |
| `black-forest-labs/FLUX.1-schnell` Space | running, `zero-a10g`, public, not gated, `/infer` with Prompt/Seed/Width/Height/steps | [model card](https://huggingface.co/black-forest-labs/FLUX.1-schnell) |
| FLUX.1 Schnell licence | **Apache-2.0**, explicitly allows commercial use of outputs | same |
| `Lightricks/LTX-2-3` Space | running, official Lightricks org, `zero-a10g`, `/generate_video`, wraps LTX 2.3 Distilled (22B) | [LTX-2 repo](https://github.com/Lightricks/LTX-2) |
| LTX-2 weights licence | community licence: **commercial use free under $10M annual revenue**, paid agreement above that | [LICENSE-2_x](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x) |
| FFmpeg Quick Sync on HD 620 | `h264_qsv` works since Sandy Bridge; the MSDK runtime ships with the Intel driver, no SDK install | [FFmpeg QSV wiki](https://trac.ffmpeg.org/wiki/Hardware/QuickSync) |
| FFmpeg licence | LGPL 2.1+ by default, GPL if GPL components are enabled | [FFmpeg legal](https://ffmpeg.org/legal.html) |
| whisper.cpp | MIT; tiny 75 MiB/~273 MB, base 142 MiB/~388 MB, **small 466 MiB/~852 MB**, medium ~2.1 GB, large ~3.9 GB | [whisper.cpp](https://github.com/ggml-org/whisper.cpp) |
| Piper TTS | engine **GPL-3.0**; *"makes no license grant of its own over voice models"* — per-voice chains, curated `COMMERCIAL_USE.md` list exists | [piper1-gpl](https://github.com/OHF-Voice/piper1-gpl) |

## 3. Image generation — what the system will actually do

**Order of preference, cheapest and most reliable first:**

1. **Programmatic graphics (no quota, no account, no network).** Pillow +
   matplotlib + SVG rendered locally, driven by HTML/CSS templates and the brand
   identity file. This covers headline cards, quote cards, charts, timelines, legal
   and financial diagrams, comparison graphics, Instagram carousel slides, YouTube
   thumbnail *layouts*. It is also what §6 and §15 of the brief ask for ("do not depend
   on AI image generation for every design"), and it is the only route that reliably
   produces the same look every day.
2. **FLUX.1 Schnell through its public Space API** — text-to-image for featured images
   and thumbnail backgrounds. Requires a **free Hugging Face account plus a read
   token** (owner creates it; no card). Budget: **5 minutes of shared GPU per day**,
   which realistically means a couple of images per day, not a batch. Queue it, never
   retry against the wall clock.
3. **Local `stable-diffusion.cpp`, SD1.5 fp16 at 512×512 — about 2.3 GB RAM and, on a
   4-thread CPU, roughly 10–20 minutes per image** (community datapoint on an i7-4770S
   is ~32 s per sampling step; this U-series CPU is slower). Use only as an overnight
   batch when nothing else is queued. **UNVERIFIED on this laptop.**
4. **Manual browser generation**, with the prompt, negative prompt, size and target
   filename pre-filled by the app, and the file dropped into
   `data/media/<item_id>/incoming/` for registration. This is a first-class mode, not a
   failure state: the Control Room shows `MANUAL_BROWSER_REQUIRED`.

## 4. Video — the honest position

- **Local generation is out.** The smallest open model, Wan2.1-T2V-1.3B (Apache-2.0),
  needs **8.19 GB of VRAM**; on 2 CPU cores it is hours per clip. Nothing on this
  machine generates video.
- **Hosted free generation is thin, not absent.** The card-free route is HF ZeroGPU
  Spaces — `Lightricks/LTX-2-3` is official, running and exposes `/generate_video`, but
  the whole pipeline shares **5 GPU-minutes per day** with everything else you do on
  that account. A single short clip can consume the day's allowance. Plan for **one
  cloud clip per day at most**, queued, with the storyboard preserved when it does not
  complete.
- **`FrameAI4687/Omni-Video-Factory` must not be integrated.** Its `app.py` is
  deliberately obfuscated (`base64` + `zlib` + `exec()`, a sourceless `config.pyc`,
  packed workflow JSON), the underlying weights are undisclosed, and its
  `requirements.txt` pins `fal-client`, `runwayml`, `openai`, `groq`, `google-genai` —
  it is wired to route requests to **paid third-party inference APIs**. That is a
  silent paid fallback, which the brief forbids, and an obfuscated dependency on a
  media pipeline that publishes under your name is an editorial risk as well.
- **The real video engine is local assembly:** script → storyboard → locally rendered
  graphics and animated text → narration (Piper, voices chosen from its commercial-use
  list) → subtitles (whisper.cpp `small`, 852 MB, practical on 4 threads) → FFmpeg
  assembly with `h264_qsv` so 2 CPU cores are not doing software x264. Cloud clips are
  an enhancement to individual scenes, never a dependency of the render.
- **FFmpeg is not installed yet.** It is LGPL by default; the owner must approve
  downloading a static Windows build (gyan.dev / BtbN — **UNVERIFIED** as the
  authoritative source, so this is a deliberate owner decision, not a silent step).

## 5. Perchance must come out of the existing code

This affects what is already running. A research pass reports that
[Perchance's terms](https://perchance.org/terms-of-service) (stated as last updated
2026-07-18) include *"you will not access the Services through automated or non-human
means, whether through a bot, script or otherwise."*

**I could not verify that sentence from this environment.** Both
`perchance.org/terms-of-service` and `perchance.org/terms` returned **HTTP 403** to our
fetcher, and a web search restricted to `perchance.org` returned nothing. Treat the
quote as **UNVERIFIED** and read the terms in a normal browser before deciding.

What is verified is the behaviour, from this machine:

- Six automated attempts on Instagram pack `brf_2d98b705f17c / 20261108T125616Z` were
  stopped by a **Turnstile challenge**, and the pack is still `image_failed`.
- The terms pages refuse the same automated client with 403.

So automated Perchance access is **not dependable here, whatever the wording says**, and
the current `lexbrief/social/images.py` Playwright driver cannot be relied on for
production images. That alone is enough reason to replace it; if the quoted terms sentence
is accurate, the driver is additionally a terms violation. Either way the outcome below is
the same.

- **Remove the Perchance driver**, or leave it disabled by default with an explicit
  owner-driven manual mode only.
- **Add an HF Space adapter** for FLUX.1 Schnell (documented Gradio API, Apache-2.0
  outputs, free account) as the new automated image route.
- Keep everything the Instagram pack already does: caption, hashtags, review scores,
  chosen image, `ready/` folder, mark-as-posted. Only the pixel source changes.
- Note the useful part of Perchance's terms: they claim no restriction on how you use
  generated images and require no attribution — so any image the owner generates by
  hand in a browser remains usable.

**Resolved in Phase 4 (#65), 2026-12-12.** The driver is deleted, not gated: scripting past a
Turnstile check is bypassing a control the site puts up on purpose, and it had never produced an
image here. Packs draw their cards from the local graphics engine instead, at ₹0; the FLUX adapter
was written as the one remote route and still needs an owner `HF_TOKEN` before it can generate
anything. The manual route survives exactly as this section argued it should — a picture the owner
makes in a browser and drops into `data\media\<item_id>\incoming\`, adopted with its licence stated
rather than assumed — and it now runs all the way through: a selected file is copied to the front of
the pack by `studio.pack_images()`, so the route ends at the folder the owner posts from. Proven on a
copy of the live database with the real browser, ₹0.00.

## 6. Publishing and analytics

| Channel | Verdict | What it actually takes |
| --- | --- | --- |
| Website | **(a) documented API, free, no card** | Cloudflare Pages Direct Upload: 500 builds/month, 1 concurrent, [documented limits](https://developers.cloudflare.com/pages/platform/limits/). GitHub Pages prohibits commercial sites, so it is not the default. |
| YouTube | **(b) API + approval** | [Data API v3](https://developers.google.com/youtube/data/revision_history): free, OAuth, upload dropped from ~1,600 to **~100 units** on 2025-12-04 into its own bucket, 10,000 units/day. An **unverified project can upload public/unlisted videos**; an audit is needed only to scale. Needs a Google Cloud OAuth client the owner creates. |
| Instagram | **(b) API + approval, with a catch** | [Content publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing) requires an **Instagram professional account**, app review for Advanced Access, **100 API-published posts per rolling 24 h**, and — the real obstacle — the media **must already be on a publicly accessible server**. So Instagram publishing is only possible *after* the website deploy, using the deployed image URL. |
| LinkedIn | **(c) not available to you** | [Community Management API review](https://learn.microsoft.com/en-us/linkedin/marketing/community-management-app-review) is limited to *"registered legal organizations for commercial use cases"*, needs a business email (*"personal email addresses won't pass"*), a verified organisation and Page super-admin. **Honest output: a ready-to-post package plus the manual step.** |
| Search Console | **(a) free API** | [Usage limits](https://developers.google.com/webmaster-tools/limits): Search Analytics 1,200 queries/minute and 30M/day; URL inspection 2,000/day/site. Needs OAuth and a verified property. This is the only *real* analytics source, and the only place SEO numbers come from. |
| Newsletter | **partly UNVERIFIED** | beehiiv Free: $0, no card, 2,500 subscribers, unlimited sends — but **whether the REST API is enabled on the free tier is unverified**, so do not build against it until confirmed. |

§18 of the brief already provides the correct fallback for every one of these: when an
operation is not available through an official interface, produce a ready-to-upload
package and clearly identify the remaining manual step. That is the default for
LinkedIn today and for Instagram until both the account upgrade and the public URL
exist.

## 7. Dashboard states, no invented numbers

Every provider row renders as one of exactly these, derived from a real health check
or the last real call — never from a guess:

`FREE_AND_AVAILABLE` · `FREE_BUT_QUEUED` · `FREE_QUOTA_EXHAUSTED` ·
`TEMPORARILY_UNAVAILABLE` · `MANUAL_BROWSER_REQUIRED` · `UNSUPPORTED_OR_PAID`

Quota is shown as **"reported by provider"** or **"not exposed by provider"**. HF gives
us a documented daily GPU allowance and `RateLimit`/429 headers, so those are displayed
with the source; anything else stays blank. A failed generation is recorded as failed.

### 7.1 This is now code, not a plan (2026-12-11)

`lexbrief/providers/` implements it, and `scripts\providers.cmd` prints the table:

- `catalogue.py` declares 16 routes. Each carries its licence, its documented allowance
  **with the source**, and the evidence for the claim. A route that is not declared here
  cannot be required by an adapter.
- `checks.py` produces a state from an observation only: `shutil.which` for a binary,
  `find_spec` for a module, presence (never value) of an environment variable, a loopback
  call to Ollama, or one unauthenticated GET of a public Space. The GET happens only when
  the owner passes `--remote`; without it a Space-dependent route reads `unchecked`, not
  "available".
- `registry.py` writes `providers` and the `provider_calls` ledger. A non-zero cost is
  rejected in Python *and* by `CHECK (cost_inr = 0)`. `require()` is the gate adapters
  use, and it answers in four ways only: proceed, **deferred** (the job and its storyboard
  stay in the queue), **manual** (build the package, name the remaining step), or
  **unsupported**. There is no path that chooses a different provider by price.

Measured on this machine when the module landed:

| Route | Observed state | Why |
| --- | --- | --- |
| Ollama | `FREE_AND_AVAILABLE` | `/api/tags` answered, 1 model installed, ~2.6 GB free |
| Local analytics | `FREE_AND_AVAILABLE` | it is this database |
| FLUX.1 Schnell Space | `TEMPORARILY_UNAVAILABLE` | the Space answers **HTTP 200**; `HF_TOKEN` is unset |
| LTX-2.3 Space | `TEMPORARILY_UNAVAILABLE` | the Space answers **HTTP 200**; `HF_TOKEN` is unset |
| Programmatic graphics | `TEMPORARILY_UNAVAILABLE` | **Pillow is not installed in `.venv`** (nor numpy/matplotlib) |
| FFmpeg, Piper, whisper.cpp | `TEMPORARILY_UNAVAILABLE` | none of the three is on PATH |
| Search Console, YouTube | `TEMPORARILY_UNAVAILABLE` | no owner credentials exist yet |
| Website deploy | `TEMPORARILY_UNAVAILABLE` | `LEXBRIEF_DEPLOY_MODE` is unset, so exports stay on disk |
| Perchance, Instagram | `MANUAL_BROWSER_REQUIRED` | declared manual; policy refuses automated calls |
| LinkedIn, beehiiv API, local video model | `UNSUPPORTED_OR_PAID` | not obtainable, unverified, or impossible on this hardware |

The Pillow line is the one that changes a coming phase: Phase 4 has no image route at all
until the owner approves a one-time `pip install pillow`. Nothing else in the plan changed.

**Both of those forward-looking lines are superseded (Phase 4, #65).** Pillow was never installed
and is not needed: the graphics engine composes SVG and rasterises it through the headless Chromium
already on this machine, and reads image dimensions out of the file headers instead of through an
imaging library. `local-graphics` now measures `FREE_AND_AVAILABLE`, and the Perchance row's
`MANUAL_BROWSER_REQUIRED` is what the deleted driver's route was replaced with — the manual browser
step remains, the automation does not.


## 8. Owner actions this plan needs

None of these can be done for you, and the system must say so plainly rather than
mocking them up:

1. Create a **free Hugging Face account** and a **read token** (no card) → enables
   FLUX.1 Schnell images and LTX clips within 5 GPU-minutes/day.
2. Approve or refuse **installing FFmpeg** → gates the entire video pipeline.
3. Decide the **Perchance question** (§5) — automated access demonstrably fails here, and
   the terms wording still needs your own read in a browser. *(Answered for you in Phase 4:
   the driver is gone, packs draw locally. Nothing left for you to do unless you want a
   hand-made picture in a pack, which is the `incoming/` adopt route.)*
4. Create a **Google Cloud OAuth client** for YouTube upload and a verified property +
   OAuth client for Search Console, when you want those connections.
5. Start the **Windows Time service** (see the hardware audit) — unrelated to cost, but
   it is what makes TOTP login work.
6. Decide on **automatic vs approval-only publishing** (§5.1 of the architecture
   audit). Until then every upload stays behind an explicit click.
