# Scrapers

LexBrief's scrape layer is request-only: `requests`, `BeautifulSoup` and
`feedparser`. No browser engine is installed, so a crawl fits comfortably beside
the 8 GB target's other work. Discovery is RSS/Atom first; sources that do not
publish a usable feed fall back to listing HTML.

## Running

```bat
scripts\scrape.cmd --list-sources
scripts\scrape.cmd --source livelaw --limit 10 --dry-run
scripts\scrape.cmd --domain law
scripts\scrape.cmd --source mint,techcrunch
scripts\scrape.cmd --all
```

`--dry-run` prints the resolved plan (including absolute output paths) and exits
without creating a lock, an HTTP session, or any file. Use it to check a path or
a selection before a real run.

Useful flags:

| Flag | Meaning |
| --- | --- |
| `--source NAME` | one source; repeatable or comma-separated |
| `--domain NAME` | `law`, `business`, `finance`, `technology` or `ai` |
| `--all` | every registered source |
| `--limit N` | articles per source (default `LEXBRIEF_MAX_ITEMS_PER_SOURCE`, 25) |
| `--max-pages N` | listing pages per source; each source caps the value |
| `--delay SECONDS` | minimum gap between requests (default 1.5) |
| `--timeout SECONDS` | HTTP read timeout (default 30) |
| `--retries N` | attempts per URL (default 3) |
| `--force-lock` | replace a stale controller lock |
| `--no-backup` | do not copy the previous articles file |
| `--json` | print the run report as JSON |

## Output contract

```
data/raw/<source>/articles.json   bare JSON list, one record per article
data/raw/<source>/failed.json     bare JSON list of failed URLs
data/reports/scraper/<run_id>.json
data/raw_backups/<source>/articles-<run_id>.json
data/logs/scraper/controller.lock
```

An article record contains `article_id`, `source`, `domain`, `url`,
`canonical_url`, `title`, `author`, `published_at`, `summary`, `content`,
`content_chars`, `content_source`, `content_truncated`, `category`,
`attachments`, and `fetched_at`.

Runs are incremental. The controller loads the existing list, indexes it by URL,
merges the new records over the old ones (a URL seen again takes the newer
record), sorts newest-first, and writes atomically. A run that finds nothing new
leaves the article file untouched. Only the selected sources are touched; a
`--domain law` run never rewrites a business source.

A failure entry has `stage` (`feed`, `listing`, `discover`, `article`, `extract`,
`run`), `url`, `category`, and `reason`. Failures are recorded, not fatal: the
controller continues with the remaining items and sources.

Exit codes: `0` every selected source finished without failures, `1` at least
one source was partial or failed, `2` the selection, lock or arguments were
rejected before crawling.

## Registered sources

| Source | Domain | Discovery | Extraction | Known limitation |
| --- | --- | --- | --- | --- |
| `livelaw` | law | HTML section listings (`news-updates`, `top-stories`, `supreme-court`, `high-court`), `?page=N`, max 10 pages | JSON-LD `NewsArticle`, `[itemprop=articleBody]` fallback | No usable RSS; author profile URLs also end in a numeric id, so two path segments are required |
| `barandbench` | law | RSS `/feed` (redirects to `/stories.rss`); `/news` listing fallback | JSON-LD `articleBody`; article-body selectors | Feed only carries the latest stories |
| `indiankanoon` | law | Search for the last 30 days, `doctypes:supremecourt`, `sortby=date` | `h2.doc_title`, `article p, article pre` | Anonymous search exposes only the first page; long judgments are capped at 200k characters |
| `mint` | business | RSS `/rss/news` | JSON-LD `NewsArticle`; `.storyContent` fallback | — |
| `businessstandard` | business | RSS top-stories and latest | JSON-LD `NewsArticle`; `article` fallback | The WAF returns 403 for a non-browser UA, so this source sends a browser-compatible string that still ends in `LexBrief/0.1` |
| `rbi` | finance | Press-release and notification RSS | Table-based page: centred headline, right-aligned date, `.tablecontent1` body | Release id is in the query string, so `prid`/`Id` are preserved; no byline; footer PDFs are excluded from attachments |
| `sebi` | finance | Circulars table (first page) | Title, date, circular number and the embedded PDF URL | The circular body is a PDF, not HTML; PDF text extraction belongs to the processing phase. Listing pagination is JavaScript-only |
| `inc42` | technology | RSS `/feed/` | JSON-LD; `.entry-content` fallback | — |
| `yourstory` | technology | RSS `/feed` | JSON-LD; article/story containers | Date-prefixed URLs (`/<year>/<month>/<slug>`) |
| `techcrunch` | technology | RSS `/feed/` | JSON-LD; `.entry-content` fallback | — |
| `huggingface` | ai | RSS `/blog/feed.xml` | JSON-LD `SocialMediaPosting` for metadata; body is the largest direct child of `.blog-content` | Organization posts use two path segments after `/blog/` |
| `openai` | ai | RSS `/news/rss.xml` | `[data-toc-content]` body; JSON-LD when present | The feed is long-lived; `--limit` keeps a run bounded |
| `googleai` | ai | RSS at the AI section (`/technology/ai/rss/`, redirects to `/innovation-and-ai/...`) | Joins `.uni-article-paragraph` sections | Blog paths span several top-level sections; the URL pattern accepts those sections |

### Deferred: Economic Times

`economictimes.indiatimes.com` resets every connection (`10054`) from the
development network, for both the default User-Agent and a browser-compatible
one, across the top-stories, markets, tech and industry feeds and the HTML
listings. No ET scraper is registered because none could be verified. When the
site is reachable, add a module using the same `SourceSpec` shape, register it,
and repeat the checks below before enabling it in `--all`.

## Adding a source

1. Create `lexbrief/scraper/sources/<name>.py` with one `SOURCE = SourceSpec(...)`.
   Prefer `kind="rss"`; set `feeds`, `hosts`, `url_patterns`, and the body/title
   selectors. Use `custom_discover` / `custom_parse` only when the generic engines
   cannot express the page.
2. Append the module to `_MODULES` in `lexbrief/scraper/registry.py`.
3. Add an offline fixture test in `tests/test_scraper_sources.py` for any custom
   parser and for URL accept/reject rules.
4. Verify without writing:

   ```bat
   scripts\scrape.cmd --source <name> --limit 2 --dry-run
   scripts\scrape.cmd --source <name> --limit 2 --delay 1.5
   ```

5. Check that the stored records have a title, a plausible date, and a body over
   `content_min_chars`. If a selector breaks later, update the tuple in that one
   module; the engines and the controller do not change.

Keep the default User-Agent (`LEXBRIEF_HTTP_USER_AGENT`) honest. A per-source
`user_agent` override is reserved for a WAF that rejects every non-browser string;
the override should still identify LexBrief.

## Politeness and memory

- One `requests.Session` per source, a descriptive User-Agent, and a 1.5 s
  minimum gap between requests.
- Transient failures (429, 5xx, connection reset) are retried up to three times
  with exponential backoff and jitter; `Retry-After` is honoured.
- A response is capped at 5 MB and an article body at 200,000 characters.
- At most five PDF links are stored per record; PDFs are never downloaded.
- The controller runs sources sequentially. Nothing here calls the model.
