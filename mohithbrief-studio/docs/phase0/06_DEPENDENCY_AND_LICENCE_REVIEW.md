# 06 — Dependency and licence review

**Phase 0 deliverable 6 of 13.** Versions and licences read 2026-12-16 from
installed package metadata in `C:\LexBrief\.venv`, from the PyPI JSON API and the
npm registry. Items not verified in this pass say so.

## 1. Installed runtime (`C:\LexBrief\.venv`, Python 3.11.9)

| Package | Installed version | Licence (from installed metadata) | Use |
| --- | --- | --- | --- |
| requests | 2.32.3 | Apache-2.0 | Scraper HTTP, policy-guarded platform HTTP |
| pydantic | 2.12.5 | MIT | Input/output validation |
| beautifulsoup4 | 4.14.3 | MIT License | HTML extraction |
| lxml | 6.0.2 | BSD-3-Clause | Fast HTML parser backend |
| feedparser | 6.0.11 | BSD-2-Clause | RSS/Atom discovery |
| Flask | 3.1.3 | BSD-3-Clause | Localhost admin panel (`127.0.0.1:8790`) |
| playwright | 1.64.1 | Apache-2.0 | Local SVG→PNG card renderer (Chromium installed locally; no network at render) |
| pytest | 8.4.2 | MIT | Test runner (dev) |

Python 3.11.9 itself is PSF-licensed (not re-verified from metadata in this pass).
No package in the installed set forbids commercial use or requires attribution in
the UI. Playwright's bundled Chromium is fetched by its own installer and used
locally.

## 2. Toolchains the brief recommends but which are **not installed**

Latest versions read from registries on 2026-12-16 (not audited for licence here;
confirm each package's metadata before installing — none was installed).

**PyPI**

| Package | Latest on PyPI (2026-12-16) |
| --- | --- |
| fastapi | 0.168.1 |
| pydantic (installed 2.12.5) | 2.14.4 |
| sqlalchemy | 2.1.10 |
| alembic | 1.20.1 |
| uvicorn | 0.57.0 |
| psycopg | 3.3.10 |
| redis | 8.2.1 |
| temporalio | 1.38.0 |
| httpx | 0.29.0 |
| pgvector | 0.5.1 |

**npm**

| Package | Latest (2026-12-16) | Notes |
| --- | --- | --- |
| next | 16.5.2 | `engines.node: >=20.9.0` (matches the Next.js docs installation page checked 2026-12-04) |
| react | 19.3.1 | |
| typescript | 7.0.2 | |
| tailwindcss | 4.3.5 | |
| remotion / @remotion/cli | 4.0.550 | Licence below |

System binaries absent on PATH: `node`, `npm`, `docker`, `psql`, `pg_ctl`,
`ffmpeg`. PostgreSQL, Redis, Docker and FFmpeg are also not present as installed
packages (verified by probe).

## 3. Licence positions that affect product decisions

1. **Remotion** — read 2026-12-16 from `remotion.dev/docs/license/pricing`:
   Free License applies to "individuals and companies of up to 3 people", with
   unlimited commercial use and all features; larger entities need a Company
   License (Automators: $0.01/render in 1,000-render increments, minimum
   $100/month; Creators: $25/seat/month; Enterprise from $500/month). A
   single-owner operation qualifies for the Free License **today**; if the
   operation grows past 3 people, a paid Company License becomes mandatory and
   would need explicit budget approval. Not installed (no Node).
2. **FFmpeg** — not installed, licence of a specific build not verified in this
   pass. FFmpeg builds differ (commonly LGPL or GPL depending on configuration);
   the exact build and its licence must be recorded in
   `ASSET/provenance` notes and `docs/` before the first render. Video `assemble`
   remains an honest `unavailable` until then.
3. **Qoder plugin packaging** — manifest format verified 2026-12-16 from
   `docs.qoder.com/cli/plugins-reference` (see `12_PROJECT_SKILLS_AND_TOOLKIT_PLAN.md`).
   No licence-bearing third-party code is bundled into any skill or plugin we
   author.
4. **Python/Node licences** — the 12 project skills and the toolkit plugin will
   contain only our own Markdown/Python; no vendored third-party code.

## 4. Platform API terms that shape the adapters

Checked 2026-12-16; official sources preferred, secondary marked.

| Platform | Official facts verified | Secondary/dated notes (re-verify before connecting) | Impact |
| --- | --- | --- | --- |
| YouTube (Data API v3) | Google quota calculator page (snippet dated 2026-12-03): default allocation of 100 `search.list`, 100 `videos.insert` calls and 10,000 units per day per project | Third-party posts (2026) say `videos.insert` moved to its own 100/day bucket on 1 June 2026 | Uploads are feasible without payment; quota is the limit. Adapter must surface quota exhaustion as a real error state, never retry blindly |
| Instagram (Meta Graph / Instagram Platform) | Official Meta content-publishing doc: publishing only for professional accounts linked to a Facebook Page; scopes via Instagram Login (`instagram_business_basic`, `instagram_business_content_publish`) or Facebook Login (`instagram_basic`, `instagram_content_publish`, `pages_read_engagement`); media must be on a publicly accessible URL; container → publish two-step; 100 API-published posts per 24 h moving window; carousels up to 20 items; JPEG images; alt_text for image posts | — | Requires app review/advanced access; requires public media hosting (S3-compatible or website). Carousel PDFs currently built locally are a manual-posting aid, not the API path |
| LinkedIn | — (no official page fetched this pass) | `w_member_social` for member posting via self-serve 3-legged OAuth; company pages need `w_organization_social` and an eligible Page role; some product access is partner-gated with low approval rates | Member posting is the realistic first adapter; keep manual fallback and honest `Permission missing` status |
| X | Official X developer community post (2025-10-20) announced a pay-per-use pricing pilot alongside existing tiers (Free $0, Basic $200/mo, Pro $5,000/mo) | 2026 posts report pay-per-use: $0.015 per post created, $0.20 if the post contains a link, ~$0.005 per read; free tier for new developers reportedly withdrawn | **Conflicts with the ₹0 / no-paid-fallback policy.** Treat X as manual-fallback only unless the owner explicitly approves paid API access inside the ₹1,000 AI budget envelope |
| Threads | — (no official page fetched this pass) | Secondary guides: Meta Threads API with container/publish flow; 250 posts/24 h | Build adapter behind feature/capability state; do not claim support until official docs verified at implementation time |
| Facebook Page | — (no official page fetched this pass) | Graph API Page publishing | Same as above; capability-checked stub + manual fallback |
| Website / CMS | Existing `distribute/website.py` (Cloudflare Pages Direct Upload) and Markdown/RSS/sitemap export | — | Working path already; canonical articles remain in `data/exports/briefs` |
| Search Console / GA4 | Existing `analytics/searchconsole.py` adapter | — | Already honours "not connected = not measured" |

## 5. Supply-chain and secret hygiene

- `scripts/secret_scan.py` exists and CI (`commit f29eb2a`, `.github/workflows/ci.yml`
  present, 1,877 bytes) runs it per the commit message.
- No third-party Qoder extension was installed in Phase 0; any proposed install
  must pass the review recorded in `11_QODER_EXTENSION_INVENTORY.md`.
- `.env.example` exists in `C:\LexBrief`; real `.env`/token files are git-ignored
  and ACL-protected per README. Never bundle real keys into skills/plugins.
