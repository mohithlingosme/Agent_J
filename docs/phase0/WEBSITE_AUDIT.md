# Website audit — mohithbrief.in

**Phase 0 deliverable 8 of 13.** Live, read-only checks on 2026-12-13 at
17:32 UTC (23:02 IST), repeated from the earlier audit the same afternoon. No
DNS record, page, certificate or account was changed. No backup was needed
because there is no site to back up; the check is documented so that claim can
be re-verified.

---

## 1. Measurements

| Check | Result | Method |
|---|---|---|
| A record | `mohithbrief.in` and `www.mohithbrief.in` → **66.116.209.249** | `nslookup` |
| Reverse/host | the IP answers as **BigRock** hosting; TLS certificate is BigRock's wildcard | certificate + DNS |
| NS records | Google DoH returned **no Answer** for type NS; the reply came from a BigRock server (66.116.209.32) | `https://dns.google/resolve?name=mohithbrief.in&type=NS` |
| MX records | **no Answer** for type MX | DoH, same |
| TXT records | **no Answer** for type TXT (so no SPF/DKIM/DMARC visible from here) | DoH, same |
| HTTP homepage | `200 OK`, `Server: Apache`, `Content-Type: text/html`, chunked, no cache | `curl -sS -D - http://mohithbrief.in/` |
| HTTP body | 195-byte placeholder: `<h3>Error. Page cannot be displayed. Please contact your service provider for more details.</h3>` | `curl` |
| HTTPS | `302 Found` → `/404.html`, with `X-Robots-Tag: noindex, nofollow`; the certificate is **`CN=*.bigrock.com`** (DigiCert RapidSSL, 2026-10-28 → 2027-05-14) and does not cover the domain, so a browser fails the name check unless verification is disabled | `openssl s_client`, `curl -k` |
| robots.txt | `User-agent: *` / `Disallow: /` | `curl` |
| sitemap.xml | returns the same HTML error page, not XML | `curl` |
| CMS markers | none: no WordPress paths, no generator tag, no article URLs, no admin page, no feed | page and path checks |
| Search indexing | cannot be indexed usefully: robots disallows all, and HTTPS sends `noindex` | robots + header |

**Registrar and DNS control are not verifiable from this machine.** The domain
resolves, so it is delegated somewhere, but NS, MX and TXT queries return no
answer through Google's resolver and the reply source is a BigRock server. The
owner's registrar login is required before any DNS work.

## 2. Interpretation

This is a **parked domain on shared hosting**, not a website with a CMS. There
is:

- no content to preserve,
- no theme to keep,
- no plugin or SEO configuration,
- no analytics property visible,
- no backup to take,
- no migration in the conventional sense.

The supplied audit's conclusion — "the domain needs a new website rather than a
CMS migration" — is confirmed by the measurements above.

Two additional facts matter for launch:

1. **TLS is unusable as-is.** A certificate for `*.bigrock.com` presented for
   `mohithbrief.in` is a browser warning, not a website.
2. **Search engines are told to stay away.** `Disallow: /` plus `noindex` means
   the domain currently has no organic presence to protect or migrate. That is
   an advantage: launch cleanly rather than inherit problems.

## 3. Options

| Option | What it means | Monthly cost | Fit |
|---|---|---|---|
| **A. Astro on Cloudflare Pages** (recommended) | static site built from Markdown/MDX in the private repo; preview deployments; Pages CDN; custom domain attached after approval | ₹0 on the free tier; domain renewal is the only recurring cost | matches the existing wrangler deploy path, the ₹500 hosting ceiling, and the preview/rollback requirement |
| B. WordPress on BigRock | install WordPress on the current host; REST adapter; plugins for SEO | current hosting fee (unknown; within ₹500 if already paid) | fits a non-technical editor, but the host is shared, TLS is currently broken, plugin maintenance is ongoing, and the REST/SEO plugin contracts must be verified |
| C. Decide after a design brief | no architecture yet | ₹0 | delays every website acceptance test |

**Recommendation: Option A.** Reasons, in order: the existing build already runs
`wrangler pages deploy`; previews and rollback are native; there is no server to
patch; the content is Markdown, which the evidence-first workflow can generate
and diff; and the cost fits the ceiling without a plugin budget.

## 4. Proposed site (content model, not copy)

| Page | Content source | Notes |
|---|---|---|
| Home | `brand_profile`, featured `articles`, `projects` | hero, bio summary, latest, newsletter, social links |
| About | `brand_profile` + `brand_facts` | education, experience, skills, achievements — **only owner-supplied facts**; empty sections are omitted, never filled |
| Articles | `articles` collection | news, legal explainers, business, finance/tech, AI |
| Legal Briefings | `articles` with `kind=legal-briefing` | judgments, legislation, regulatory developments, case analysis |
| Projects | `projects` collection | LexBrief, research tools, documented case studies |
| Research | `dossiers` + long-form features | publications only where verified |
| Newsletter | signup form + archive | consent, double opt-in, unsubscribe |
| Contact | form + professional links | spam protection; no unnecessary visitor data |

Editorial rules carried into the site build:

- Every article keeps its evidence dossier and citation list.
- Canonical URL is the site URL; social variants link back to it.
- Person/WebSite/Article schema generated from the same records.
- No invented biography, credential or achievement. The audit found none in the
  build, and none may be introduced by the site.

## 5. Launch sequence (after approval)

1. Owner confirms registrar access and that the domain is paid.
2. Create the Pages project and deploy to `*.pages.dev`; verify the preview.
3. Add the custom domain in Pages; owner approves the DNS records.
4. Only then change DNS at the registrar. Keep the old A record documented for
   rollback.
5. Verify: HTTPS certificate for `mohithbrief.in` and `www`, HSTS decision,
   `robots.txt` allows crawling, `sitemap.xml` is XML and lists the pages,
   canonical URLs are absolute, 404 returns 404.
6. Submit the sitemap to Search Console; do not claim indexing, only request it.
7. Rollback: restore the previous DNS record and Pages deployment; both are
   recorded before the change.

## 6. What must not happen

- No DNS or nameserver change before owner approval.
- No MX/SPF/DKIM/DMARC edit as part of the website work.
- No domain transfer.
- No paid theme or plugin without approval.
- No claim that the site is "live" until the certificate, robots, sitemap and a
  real page fetch all pass from outside the owner's network.
- No content migration claim: there is nothing to migrate, and saying otherwise
  would be false.

## 7. Owner inputs needed

1. Registrar login (or confirmation of who controls it) and renewal status.
2. Confirmation that BigRock hosting may be left idle or cancelled after
   cutover (billing impact).
3. Real biography, education, experience, skills and achievements for About —
   or an explicit decision to launch About with only the tagline and links.
4. Contact email and whether a form provider is acceptable.
5. Newsletter provider choice and consent wording.