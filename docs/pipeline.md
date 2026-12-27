# Processing pipeline and brief generation

The pipeline turns the scraper corpus into at most one signature brief per event.
It is deliberately small and local: SQLite, deterministic text processing, and the
fixed `deepseek-r1:latest` model through Ollama. Nothing here calls a cloud API or
runs more than one model call at a time.

## Commands

```bat
scripts\pipeline.cmd process-new
scripts\pipeline.cmd process-new --dry-run
scripts\pipeline.cmd generate-briefs --limit 2
scripts\pipeline.cmd generate-briefs --limit 1 --event evt_xxxxxxxxxxxx
scripts\pipeline.cmd list-briefs --limit 10
scripts\pipeline.cmd list-briefs --status all --json
```

`process-new` exits `0` on a successful pass, `1` if the pass itself failed, and
`2` only for argument or database-open errors. `generate-briefs` exits `0` when
every selected event was handled, `1` on partial/failed generation, RAM skip or an
aborted model layer, and `2` for a held lock or an unavailable model/server.
`list-briefs` exits `0` even when the list is empty.

## Stage 1: clean, deduplicate, tag

Input is the scraper contract: a bare list at
`data/raw/<source>/articles.json`, one article per record. The pipeline reads every
directory found under `LEXBRIEF_RAW_ROOT`; it does not care which registry source
names exist, so old corpora remain processable.

1. **Validate** — a record needs an `http(s)` URL and a title. Content shorter than
   40 characters falls back to the summary, then to the title; if there is still no
   usable body the record is counted as `skipped` rather than stored.
2. **Normalise** — HTML entities are unescaped, Unicode is NFKC-normalised,
   control characters and non-breaking spaces are removed, and whitespace is
   collapsed per line.
3. **Remove boilerplate** — whole lines that are only a template element
   (`Also read:`, `Subscribe to…`, `Share`, `Photo credit:`, `Disclaimer`,
   `Copyright`, `Tags:`) are dropped. Lines longer than 300 characters are kept,
   so a sentence that happens to start with "Also read" is not destroyed.
4. **Hash** — SHA-256 of the normalised, case-folded body. Duplicate URLs and
   duplicate content hashes are rejected by unique indexes; a second URL carrying
   the same article text is counted as a duplicate.
5. **Tag** — a capped keyword vote over title (weighted twice), summary and the
   first 2,000 body characters. The scraper's source domain gets a +2 vote and
   wins ties. Domains are exactly `law`, `business`, `finance`, `technology`, `ai`.
6. **Chunk only when needed** — storage keeps the full cleaned text. Short
   articles are sampled head (60%)/middle (20%)/tail (20%) with `[...]` gap
   markers. An article longer than 12,000 characters is split into 3,800-character
   chunks (200 overlap); up to three are sent to extraction (head, middle, tail)
   and the extracted facts are merged before the brief call. A 100k-character
   judgment therefore stays inside the 2048-token context without being silently
   truncated at the start.

## Stage 2: event clustering

Event matching is greedy and deterministic. New (or previously unclustered)
articles are sorted oldest-first; each is compared with existing events in the same
domain.

For every member title the pipeline computes:

- token Jaccard similarity (stopwords removed, simple plural folding);
- `difflib.SequenceMatcher` ratio on punctuation-normalised titles;
- shared token count and overlap coefficient (`shared / min(|A|, |B|)`);
- the absolute difference between the article date and the event date.

An event matches when either:

```text
jaccard >= 0.30 and sequence_ratio >= 0.55
```

or

```text
shared_tokens >= 4 and overlap >= 0.50 and sequence_ratio >= 0.40
```

The date window is **3 days** when both dates are known; a missing date does not
block a title match. Score is
`0.5 * jaccard + 0.35 * ratio + 0.03 * min(shared, 5)`, and the best qualifying
event wins. Otherwise a new event id is derived from the article URL
(`evt_` + first 12 hex of SHA-1), which makes re-ingestion stable.

The overlap requirement exists because two unrelated Supreme Court stories can
share `supreme court ask plea` while differing in parties and relief. Requiring
half of the shorter title's meaningful tokens to overlap separates that pair from
a real same-event pair such as two Mint stories about oil prices after the US
midterms.

Limitations: this is not semantic clustering. It will miss the same event reported
with completely different vocabulary, and it will not merge events after they have
been created. Those are deliberate trade-offs for an 8 GB, CPU-only target.

## Storage

`data/lexbrief.db` uses WAL mode and foreign keys. `Repository` is the only writer.

| Table | Purpose | Key guarantees |
| --- | --- | --- |
| `articles` | cleaned corpus plus original `raw_json` | `url` unique, `content_hash` unique |
| `events` | one row per clustered event | `event_id` deterministic, `article_count` maintained |
| `event_sources` | article-to-event links with similarity and source | PK `(event_id, article_id)` |
| `briefs` | final brief, extraction context, raw model output | `event_id` unique; successful rows are immutable |
| `runs` | one row per processing or generation run | `stats_json` mirrors the report |

The raw article JSON is retained in `articles.raw_json` so an extraction mistake
can be repaired without re-scraping.

## Stage 3: DeepSeek-R1 agent layer

Two prompts, both versioned in `lexbrief/ai/prompts.py`.

**`extract-v2`** reads the event material and returns:

```json
{
  "summary": "2-4 factual sentences",
  "facts": ["..."],
  "numbers": ["..."],
  "dates": ["..."],
  "quotes": [{"text": "verbatim quote", "speaker": "name and role"}],
  "parties": ["..."],
  "legal_or_policy_points": ["..."],
  "uncertainties": ["..."]
}
```

**`brief-v2`** reads only that extraction and returns:

```json
{
  "headline": "short, specific, no clickbait",
  "lead": "1-2 sentences",
  "what_happened": "3-5 paragraphs",
  "why_it_matters": "one paragraph",
  "key_points": ["3-5 one-line takeaways"],
  "caveats": ["what is unconfirmed or limited"],
  "source_article_ids": ["supplied ids actually used"]
}
```

`what_happened` (and the other prose fields) may come back as a string or a list
of paragraphs; both are accepted and paragraphs are joined with blank lines. The
stored `body` is `lead + what_happened + why_it_matters`. The prompt asks for
300–450 words; if the assembled body is outside 280–650 words, the generator makes
one corrective call. A brief that still misses the range is stored with its actual
`word_count` so the failure is visible instead of hidden.

### Why the prompts are terse

This DeepSeek-R1 build emits inline `<think>` reasoning. With `think: false` and
Ollama's JSON grammar, a prompt that pushes the model into long reasoning can
collapse to `{}`; with thinking enabled, the reasoning alone consumed more than
1,600 tokens in testing and never reached the answer. The prompts are therefore
short, the schema is one compact paragraph, and each stage asks for one object
without a chain-of-thought. Temperature is 0.6 as R1 recommends; at 0.0 the model
repeated itself until Ollama aborted the request with "token repeat limit reached". That is also why the 3,600-character material budget
and `OLLAMA_MAX_CTX=2048` are enough: measured extraction used 885–1,230 prompt
tokens plus up to ~690 answer tokens, and the brief ~772 plus ~660.

### Prompt input budget

- Metadata (id, source, date, title, URL) is included for every source in the event.
- The longest article contributes sampled full text.
- Secondary sources contribute a short summary, reserved before the primary body is
  sampled.
- An article longer than 12,000 characters makes one extraction call per selected
  chunk (at most three: head, middle, tail); the per-chunk contexts are unioned and
  deduplicated before the brief call. All extraction outputs are stored.
- The material target is 3,600 characters, leaving room for the compact system and
  schema instructions plus the answer inside `OLLAMA_MAX_CTX=2048`.

### Safety

- `check_memory()` runs before **every** request and raises `InsufficientMemory`
  when RAM is too low. `LEXBRIEF_MIN_FREE_RAM_MB` (default 1,500 MB) is the
  **load** floor. Once the model is resident (`/api/ps`, or after a completed
  call), the floor drops to a 256 MB inference headroom, because the 5.6 GB of
  model weights have already been counted in `available_mb`. A low-RAM event is
  left pending, not marked failed, so a later run can pick it up.
- If the first extraction call succeeds and the brief call is skipped for RAM,
  the event stays pending; a later run repeats that event from the start.
- A module-level `threading.Lock` serialises model calls; a process-level lock at
  `data/logs/ai/generate.lock` prevents a second `generate-briefs` process.
- The model must return JSON. Fenced blocks, prose around an object, and bare
  objects are accepted; invalid JSON gets one repair prompt. Raw output from both
  stages is stored in `briefs.raw_output`.
- Model availability is checked before the run starts, and the fixed model name is
  never configurable.
- `keep_alive` comes from `OLLAMA_KEEP_ALIVE` (default `5m`). The model is shared
  across the two calls for an event and released by Ollama afterwards.

## Idempotency

- Re-running `process-new` finds no new URL/hash and no unclustered article. It also
  clusters any article left orphaned by an interrupted run.
- `generate-briefs` only selects events without a successful brief. A successful
  brief cannot be overwritten by the repository's `ON CONFLICT ... WHERE status <>
  'ok'` guard. Failed briefs stay retryable.
- Brief and event ids are derived from stable keys, not timestamps.

## Reports and logs

```text
data/reports/pipeline/<run_id>-process.json
data/reports/pipeline/<run_id>-briefs.json
data/logs/pipeline.log
data/logs/ai.log
```

Each report contains the run id, timings, counts, per-source or per-event detail,
memory before/after (brief runs), prompt versions and model metrics returned by
Ollama (load time, prompt/eval tokens, tokens per second, wall time). The same
summary is written to the `runs` table.
