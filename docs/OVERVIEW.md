# LexBrief — short explanation

LexBrief is a personal AI journalist that runs entirely on one Windows laptop. It
reads a fixed allow-list of news sources, works out which stories belong together,
and writes a short, sourced brief for each event using a local language model. You
read the briefs, decide what is good enough, and publish only what you approve.

It is not a chatbot and not a scraper dump. Its output is a small daily digest of
law, business, finance, technology and AI stories written in one consistent voice.

## How a story gets made

1. **Scrape** — a scheduled run fetches new articles from 13 registered sources
   (LiveLaw, Bar & Bench, Indian Kanoon, Mint, Business Standard, RBI, SEBI, Inc42,
   YourStory, TechCrunch, Hugging Face, OpenAI, Google AI) using plain RSS and HTML.
2. **Clean and group** — articles are normalised, boilerplate is stripped, exact
   duplicates are dropped, and related articles are clustered into one *event*.
3. **Write** — the local `deepseek-r1:latest` model reads the event in two steps:
   first an extraction of facts, numbers, dates and quotes, then the brief itself
   (headline, lead, what happened, why it matters, key points, caveats, sources).
4. **Wait for you** — every brief is stored as `pending`. Nothing is public yet.
5. **You decide** — in the admin panel you approve or reject. Before an approval can
   happen the system checks the brief against the articles it was written from: does
   every case name, section, citation, quote and link in the piece actually appear in a
   stored source? A brief that fails that check refuses the approve button until you
   write down that you are publishing anyway, and that sentence is kept in the audit log.
   Approval then exports the Markdown, rebuilds the daily index and RSS feed, and runs
   your deploy command. The page it writes carries its own search metadata — a title, a
   description, a canonical address and one structured-data block — and it is added to
   `sitemap.xml` from the same list the feed is built from, so the two can never disagree
   about which pages exist. Rejection deletes the brief and its files and stops that event
   being rewritten.

The whole loop is incremental and idempotent: running it twice never duplicates a
brief, and a brief you already approved is never silently overwritten.

## What you actually do each morning

Open the desktop app (or `http://127.0.0.1:8790` after `scripts\admin.cmd serve`)
and read the dashboard. It shows pending briefs, Instagram packs that still need
posting, YouTube packs that are ready, the last run, the latest backup, free RAM,
and shortcuts to the folders. From there you approve or reject, then ask for the
social packs.

Approving a brief can then produce two ready-to-use folders. **Instagram** gives a
caption, hashtags, the chosen image and a metadata note in a `ready` folder, and you
mark it posted by hand when it is live. **YouTube** gives a script, three titles, a
description, tags and thumbnail ideas in a `ready` folder for you to record from.
Neither one uploads anything anywhere.

## The two hard limits

The machine has **8 GB of RAM**, so **exactly one model call runs at a time** —
brief generation, evaluation, and social packs all share a single lock, and free
memory is checked before every call. A run that finds too little RAM skips the
model stage and retries later instead of crashing.

The other limit is trust: **nothing is published without your explicit approval**, and
that approval has to answer to a check first. The brief's claims live in a ledger with
the sources underneath them, so a judgment, section number or quotation that no stored
article contains is caught before the site ever sees it — and the only way past it is a
written override that stays in the log. Your word outranks the machine's: mark a claim
verified by hand with a reason and the checkers leave it alone.

The same rule covers search. The SEO studio reports what it can actually see — how the
page is built, how long its title is, which phrases it repeats, which of your own pieces
compete with it — and it states, everywhere, that keyword demand and ranking positions are
`not_connected` here. It has no source for those numbers and no command prints one anyway.

## Where things live

| Path | Contents |
| --- | --- |
| `data/lexbrief.db` | articles, events, briefs, run history, the evidence ledger, SEO records |
| `data/exports/briefs/` | published Markdown, daily index, `feed.xml`, `sitemap.xml` |
| `data/social/instagram/` | caption, generated images, review, `ready/` folder |
| `data/social/youtube/` | weekly script pack and `ready/` folder |
| `data/reports/` | one JSON report per scrape, pipeline and journalist run |
| `data/logs/actions.jsonl` | audit trail of logins, approvals, rejections, backups |
| `evaluation/` | frozen golden set used to score brief quality |
| `docs/RUNBOOK.md` | detailed operating procedures and recovery |

Everything stays inside the project folder and nothing leaves the machine except
the news requests, the optional image generation, and the deploy you trigger.

## What it deliberately does not do

It does not post to any platform, schedule uploads, run more than one model job,
or use a cloud AI API. It does not rewrite approved briefs. It does not invent search
numbers: no command reports a keyword volume, a difficulty score or a ranking position,
because there is nothing on this machine that knows them. It is not a semantic
search engine either — clustering is deterministic text overlap, so the same story
reported with entirely different vocabulary can end up as two events.
