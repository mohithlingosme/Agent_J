"""The on-page fields, built from the words that are already in the brief.

Everything here is deterministic and offline. Same brief, same record — no model call, no
network, no clock. That is the point: a field this module produces can be regenerated after a
crash and the owner can diff it against the previous one. The alternative — asking a language
model for "SEO-optimised metadata" — would produce plausible text that nobody can verify, which
is the failure mode the rest of ``lexbrief/`` is built to avoid.

Three ideas hold the module together.

**Budgets are character counts, not measurements.** Search engines truncate a title tag by
*rendered pixel width*, which nothing on this machine can measure without a browser and a live
URL. So ``TITLE_BUDGET_CHARS`` is a well-known proxy, and every field carries how it was judged
(``"basis": "character proxy"``) so a reader is never invited to believe the number is a
measurement of what a searcher sees.

**A headline is never rewritten to fit.** :func:`title_tag` ships the headline whole and reports
the budget as missed; the audit turns that into a warning that asks for a *retitle*. Only generated
text — the meta description — is cut, and :func:`fit` returns *how* it reached the limit
(``whole`` / ``trimmed`` / ``truncated``) so a mid-sentence cut is flagged rather than hidden.

**Nothing here claims demand.** There is no keyword volume, no difficulty score, no rank in any
function of this module, because the machine has no source for them. ``focus_terms`` counts
occurrences in the piece itself — a fact about this text — and
:mod:`lexbrief.seo.studio` stores ``keyword_data = 'not_connected'`` beside it.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Mapping, Sequence

from lexbrief.content.items import slugify
from lexbrief.evidence.text import fold, tokens

#: Character proxies for the pixel widths search engines truncate at. See the module docstring:
#: these are heuristics, and every record that uses them says so.
TITLE_BUDGET_CHARS = 60
DESCRIPTION_BUDGET_CHARS = 158
#: 60, matching ``content.items.slugify``'s own default. Two limits in two places is how an item
#: ends up with one slug in ``content_items`` and a different one in ``seo_records``; the stored
#: item slug is what a record is built from, so the budget has to agree with it.
SLUG_BUDGET_CHARS = 60
FOCUS_TERMS_MAX = 8

#: Terms shorter than this are noise even when they are not stopwords ("act", "sbi").
MIN_TERM_LEN = 4
#: Longer "phrases" are a sentence that lost its full stops, not a name.
MAX_PHRASE_WORDS = 5

_BUDGET_BASIS = "character proxy"

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_WHITESPACE = re.compile(r"\s+")


def clean(value: object) -> str:
    """Collapse the whitespace a JSON round-trip and a model both leave behind."""
    return _WHITESPACE.sub(" ", str(value or "")).strip()


def byte_len(value: str) -> int:
    """UTF-8 bytes. A slug and a URL are limited in bytes, a title in rendered width."""
    return len(value.encode("utf-8"))


def measure(value: str, *, budget: int) -> dict[str, Any]:
    """The shape every bounded field carries: length in both units, and whether it fits."""
    return {
        "chars": len(value),
        "bytes": byte_len(value),
        "budget_chars": budget,
        "within_budget": len(value) <= budget,
        "basis": _BUDGET_BASIS,
    }


# -- fitting text to a budget ------------------------------------------------


def fit(text: str, budget: int) -> tuple[str, str]:
    """Return ``(value, how)`` where ``how`` is ``whole``, ``trimmed`` or ``truncated``.

    ``trimmed`` means a real boundary was found inside the limit — a sentence end, or the dash
    that separates a headline from its clause — so what is left reads as written. ``truncated``
    means only a word boundary was found, which reads as cut off and is flagged as such by
    :func:`audit_of`. Nothing here returns a half-word.
    """
    value = clean(text)
    if not value:
        return "", "empty"
    if len(value) <= budget:
        return value, "whole"

    for boundary in (". ", " — ", " - ", "; ", ", "):
        head, separator, _ = value.partition(boundary)
        head = head.strip()
        # A cut is only worth taking if it keeps most of the text and there was something to cut.
        if separator and head and len(head) >= int(budget * 0.5) and len(head) <= budget:
            return head.rstrip(" ,;:-"), "trimmed"

    window = value[: budget + 1]
    cut = window.rfind(" ")
    if cut <= 0:
        return value[:budget].rstrip(), "truncated"
    kept = value[:cut].rstrip(" ,;:-")
    if not kept:
        return value[:budget].rstrip(), "truncated"
    return kept, "truncated"


def sentences(value: object) -> list[str]:
    """Split on sentence ends, keeping list markers out of the fragments."""
    text = clean(value)
    if not text:
        return []
    return [part.strip() for part in _SENTENCE_END.split(text) if part.strip()]


def meta_description(brief: Mapping[str, Any]) -> tuple[str, str, str]:
    """The summary line, and *which* field it came from.

    Preference order is an editorial one: the lead is written to stand alone, so it makes the
    best summary. When there is no lead, ``what_happened`` is the next most factual field. Only
    if the brief has neither does this fall back to the headline, and it says so — a description
    that is just the headline repeated is worth flagging, not hiding.
    """
    for field in ("lead", "what_happened", "body", "headline"):
        raw = brief.get(field)
        if not clean(raw):
            continue
        if field == "body":
            paragraphs = [part.strip() for part in str(raw).split("\n\n") if part.strip()]
            raw = paragraphs[0] if paragraphs else ""
        picked = " ".join(sentences(raw)[:2]) or clean(raw)
        picked = strip_markdown(picked)
        if not picked:
            continue
        value, how = fit(picked, DESCRIPTION_BUDGET_CHARS)
        return value, field, how
    return "", "none", "empty"


def strip_markdown(value: str) -> str:
    """Remove the syntax a Markdown body carries but a description meta tag must not.

    Square brackets stay because case names and quoted phrases in this corpus are written with
    them; the links, emphasis markers and heading hashes go.
    """
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", value)
    text = re.sub(r"[`*_]", "", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    return clean(text)


def title_tag(brief: Mapping[str, Any]) -> dict[str, Any]:
    """The title tag — the headline, whole.

    It is deliberately **not** truncated. Cutting a headline to fit a character budget changes
    what the sentence says ("Committee on Union-State" is not the same claim as "Committee on
    Union-State Relations"), and a headline is the one field a language model already wrote and
    an owner already read. So the whole thing ships, the budget is reported honestly as missed,
    and :func:`audit_of` turns that into a warning that asks for a *retitle* — an editorial fix —
    rather than quietly performing one.
    """
    headline = strip_markdown(clean(brief.get("headline")))
    missing = not headline
    display = headline or "Untitled brief"
    fits = len(display) <= TITLE_BUDGET_CHARS
    return {
        "text": display,
        "how": "missing" if missing else ("whole" if fits else "over_budget"),
        **measure(display, budget=TITLE_BUDGET_CHARS),
    }


# -- the text itself ---------------------------------------------------------


def body_of(brief: Mapping[str, Any], *, include_headline: bool = True) -> str:
    """Everything a reader of the page would call the article, as one string.

    ``body`` is the stored prose; the other columns are the structured view of the same text.
    Both are included because older briefs keep their substance only in the columns, and a
    focus term that appears twice in ``key_points_json`` is a term this page is about.

    ``include_headline`` is off for phrase extraction. A headline is written in a capitalised
    style — "Tamil Nadu Discontinues High-Level Committee" — and a run of capitals there is a
    sentence, not an entity, so counting it as a phrase yields the whole headline as the top
    "keyword". The headline still drives ``in_headline`` and the single-word tally.
    """
    parts: list[str] = []
    fields = ("headline", "lead", "what_happened", "body", "why_it_matters")
    for field in fields if include_headline else fields[1:]:
        text = clean(brief.get(field))
        if text:
            parts.append(text)
    for field in ("key_points_json", "caveats_json"):
        parts.extend(clean(item) for item in list_field(brief.get(field)))
    return "\n\n".join(parts)


def list_field(value: object) -> list[str]:
    """Read a ``*_json`` column without importing the storage layer into a pure module."""
    if isinstance(value, (list, tuple)):
        return [clean(item) for item in value if clean(item)]
    text = str(value or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return [text]
    if isinstance(parsed, list):
        return [clean(item) for item in parsed if clean(item)]
    if isinstance(parsed, str):
        return [parsed] if parsed.strip() else []
    return []


#: A run of capitalised words inside one sentence — a name, a body, a titled thing. A handful of
#: lowercase connectives may sit inside the run, because the real name of a thing is often
#: "Arbitration and Conciliation Act" or "Union of India", and cutting at the "and" yields the
#: fragment "Conciliation Act", which is not what anyone searches for. A connective is only consumed
#: when another capitalised word follows it, so "…Committee and the State Law Commission" still
#: reports two phrases rather than one fused run.
_PHRASE = re.compile(
    r"\b([A-Z][\w'’&-]*(?:(?:[ .-]|\s+(?:and|of|for|the|vs\.?)\s+)[A-Z][\w'’&-]*)*)\b"
)
#: An all-caps short token: SEBI, RBI, SCR.
_INITIALISM = re.compile(r"\b[A-Z]{2,6}\b")


def _phrases(text: str) -> list[str]:
    """Every named-entity-ish phrase occurrence, in document order, repeats included.

    The caller counts, so this must not deduplicate: "High-Level Committee" four times is the
    signal, and a de-duplicated list would report everything as a single mention.

    Extraction is *per line, per sentence* for one specific reason: a run of capitals that crosses
    a period — or across the gap between two brief columns — produces nonsense like "Union-State
    Relations The Tamil Nadu", which is exactly the kind of confident garbage this platform exists
    to catch elsewhere. Sentence splitting is crude (an abbreviation with a full stop will split
    early) and that costs a phrase at worst; crossing a boundary costs a lie.

    A leading or trailing stopword is trimmed, so "The High-Level Committee" is reported as
    "High-Level Committee" — the article is not part of the name anyone would search for.
    """
    found: list[str] = []
    for line in (text or "").splitlines():
        for chunk in sentences(line):
            for raw in [m.group(1) for m in _PHRASE.finditer(chunk)] + [
                m.group(0) for m in _INITIALISM.finditer(chunk)
            ]:
                phrase = _trim_phrase(raw)
                if len(phrase) < 4 or len(phrase.split()) > MAX_PHRASE_WORDS:
                    continue
                if " " not in phrase and not _INITIALISM.fullmatch(phrase):
                    continue
                found.append(phrase)
    return found


def _trim_phrase(raw: str) -> str:
    words = []
    for word in clean(raw).split():
        word = word.strip(".,;:!?\"'()[]")
        # "MMT India's" and "MMT India" are the same subject; the apostrophe is grammar, not name.
        for clitic in ("'s", "’s", "'"):
            if word.casefold().endswith(clitic.casefold()):
                word = word[: -len(clitic)]
                break
        if word:
            words.append(word)
    while words and words[0].casefold() in _skipper():
        words.pop(0)
    while words and words[-1].casefold() in _skipper():
        words.pop()
    return " ".join(words)


def focus_terms(
    brief: Mapping[str, Any],
    *,
    limit: int = FOCUS_TERMS_MAX,
) -> list[dict[str, Any]]:
    """What this page is about, counted in this page.

    Two kinds, phrases first, because that is what a reader of a news page is actually searching
    for: ``Justice Kurian Joseph`` or ``SEBI approval`` says something a single word does not, and
    an entity name is the one thing a language model reliably gets right about its own draft.
    Phrases come from capitalised runs and lettered initialisms; single words come from the
    stop-word-filtered token stream. Ranking inside each kind is
    ``(occurrences, earliest appearance, alphabetical)``, so the same brief always yields the same
    list.

    ``occurrences`` counts appearances in this text and nothing else. It is **not** search volume,
    and the record it lands in stores ``keyword_data = 'not_connected'`` beside it.
    """
    text = body_of(brief)
    headline = text_heading(brief)
    counts: dict[tuple[str, str], int] = {}
    order: dict[tuple[str, str], int] = {}

    for index, phrase in enumerate(_phrases(body_of(brief, include_headline=False))):
        key = ("phrase", phrase)
        counts[key] = counts.get(key, 0) + 1
        order.setdefault(key, index)

    covered = {
        _singular(fold(part).strip(".,;:"))
        for kind, phrase in counts
        for part in phrase.split()
        if kind == "phrase"
    }
    stream = tokens(fold(text))
    for index, token in enumerate(stream):
        term = _singular(token)
        if len(term) < MIN_TERM_LEN or term in _skipper() or term in covered:
            continue
        key = ("term", term)
        counts[key] = counts.get(key, 0) + 1
        order.setdefault(key, index)

    ranked = sorted(
        counts,
        key=lambda key: (
            0 if key[0] == "phrase" else 1,
            -counts[key],
            order[key],
            key[1],
        ),
    )
    out: list[dict[str, Any]] = []
    folded_headline = _fold_phrase(headline)
    for kind, term in ranked[:limit]:
        out.append(
            {
                "term": term,
                "kind": kind,
                "occurrences": counts[(kind, term)],
                "in_headline": _fold_phrase(term) in folded_headline,
                "measured_on": "this page",
            }
        )
    return out


def text_heading(brief: Mapping[str, Any]) -> str:
    return clean(brief.get("headline")) or clean(brief.get("title"))


def _fold_phrase(value: object) -> str:
    return " ".join(fold(value).split())


def rows_for_urls(sources: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The source rows that carry a usable http(s) URL, in the order given, deduplicated.

    Order is preserved because it is the order the export's Sources list will show, and a reader
    comparing the two should be able to count down the same list.
    """
    out: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for row in sources:
        url = clean(row.get("url"))
        if url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            out.append(row)
    return out


def _source_urls(sources: Sequence[Mapping[str, Any]]) -> list[str]:
    return [str(row.get("url") or "") for row in rows_for_urls(sources)]


_STOP_EXTRA = {
    "said",
    "says",
    "according",
    "reported",
    "reportedly",
    "statement",
    "also",
    "than",
    "then",
    "them",
    "they",
    "their",
    "there",
    "here",
    "what",
    "when",
    "which",
    "while",
    "would",
    "could",
    "should",
    "have",
    "from",
    "with",
    "that",
    "this",
    "been",
    "were",
    "because",
    "about",
    "after",
    "before",
    "between",
    "under",
    "over",
    "into",
    "only",
    "more",
    "most",
    "other",
    "others",
    "such",
    "same",
    "years",
    "year",
    "week",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
}

_STOP_CACHE: frozenset[str] | None = None


def _skipper() -> frozenset[str]:
    """The evidence stopwords plus the connective words that dominate news prose.

    Cached in a module constant so the audit over 36 pieces does not rebuild a set per call —
    and so a test can assert the base list never drifts from the one the validator uses.
    """
    global _STOP_CACHE
    if _STOP_CACHE is None:
        from lexbrief.evidence.text import STOPWORDS

        _STOP_CACHE = frozenset(set(STOPWORDS) | _STOP_EXTRA)
    return _STOP_CACHE


def _singular(token: str) -> str:
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


# -- headings and links ------------------------------------------------------


def extract_headings(markdown: str) -> list[dict[str, Any]]:
    """ATX headings in document order, fenced code skipped.

    Setext underlines (``===``) are deliberately not parsed: LexBrief's own exports use ATX
    throughout, and guessing at a second syntax is how an audit starts reporting structure that
    isn't there.
    """
    found: list[dict[str, Any]] = []
    in_fence = False
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if not match:
            continue
        found.append({"level": len(match.group(1)), "text": clean(match.group(2))})
    return found


_LINK = re.compile(r"!?\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")


def extract_links(markdown: str) -> list[dict[str, Any]]:
    """Every inline link, tagged internal / external, with the alt text when it is an image.

    Reference-style links (``[text][ref]``) are not followed. This repo's exports never use
    them; silently treating an unresolvable reference as "no link" would hide a real one.
    """
    out: list[dict[str, Any]] = []
    for match in _LINK.finditer(markdown or ""):
        target = match.group(2).strip("<>")
        out.append(
            {
                "text": clean(match.group(1)),
                "url": target,
                "kind": link_kind(target),
                "is_image": match.group(0).startswith("!"),
                "line": markdown[: match.start()].count("\n") + 1,
            }
        )
    return out


def link_kind(url: str) -> str:
    text = (url or "").strip()
    if re.match(r"^[a-z][a-z0-9+.-]*:", text, re.I):
        return "external" if not text.lower().startswith("mailto:") else "mailto"
    if text.startswith("#"):
        return "fragment"
    return "internal"


def images_without_alt(markdown: str) -> list[dict[str, Any]]:
    return [
        {"url": match.group(2), "line": (markdown or "")[: match.start()].count("\n") + 1}
        for match in _IMAGE.finditer(markdown or "")
        if not clean(match.group(1))
    ]


def canonical_url(base_url: str, filename: str) -> str:
    """The URL this export is reachable at, in the same form the RSS feed already uses."""
    from urllib.parse import quote

    base = str(base_url or "").rstrip("/")
    if not base:
        return ""
    return f"{base}/brief/{quote(str(filename))}"


# -- the record ------------------------------------------------------------


def build(
    *,
    item_id: str = "",
    brief_id: str = "",
    brief: Mapping[str, Any],
    base_url: str = "",
    sources: Sequence[Mapping[str, Any]] = (),
    markdown: str = "",
    filename: str = "",
    now: str = "",
) -> dict[str, Any]:
    """One deterministic SEO record for one piece. Pure: it reads nothing from a database.

    ``markdown`` is optional because the record is often built straight from a brief row, before
    anything is exported. When it is present the heading, link and alt-text fields describe the
    file a crawler will receive, and ``file_read`` is set — which is also what tells
    :func:`audit_of` that those fields are evidence rather than an empty list it should not
    judge. A record built without the file says so instead of reporting "no links".
    """
    slug_source = clean(brief.get("slug")) or clean(brief.get("headline")) or brief_id or "brief"
    slug = slugify(slug_source, limit=SLUG_BUDGET_CHARS) or "brief"
    title = title_tag(brief)
    description, description_from, description_how = meta_description(brief)
    links = extract_links(markdown) if markdown else []
    # An image reference is not a link a reader follows. Counting ``award-chart.png`` as an internal
    # link would inflate the number that ``internal_links_present`` judges and hide the fact that the
    # page links to no other article, so assets get their own list here and their own check there.
    anchors = [link for link in links if not link["is_image"]]
    images = [link for link in links if link["is_image"]]
    outbound = [link for link in anchors if link["kind"] == "external"]
    internal = [link for link in anchors if link["kind"] == "internal"]
    if not outbound:
        # Before an export exists, the sources the synthesis read are the outbound links the page
        # will carry. They are tagged so a reader can tell them apart from links parsed out of a
        # file — one is a plan, the other is what shipped.
        outbound = [
            {
                "text": clean(row.get("title")) or clean(row.get("source"))
                or str(row.get("url") or ""),
                "url": str(row.get("url") or ""),
                "kind": "external",
                "is_image": False,
                "line": 0,
                "from": "source record",
            }
            for row in rows_for_urls(sources)
        ]
    record: dict[str, Any] = {
        "item_id": item_id,
        "brief_id": brief_id,
        "slug": slug,
        "slug_chars": len(slug),
        "canonical_url": canonical_url(base_url, filename) if filename else "",
        "filename": filename,
        "file_read": bool(markdown),
        "title_tag": title,
        "meta_description": {
            "text": description,
            "chars": len(description),
            "bytes": byte_len(description),
            "budget_chars": DESCRIPTION_BUDGET_CHARS,
            "within_budget": len(description) <= DESCRIPTION_BUDGET_CHARS,
            "basis": _BUDGET_BASIS,
            "from": description_from,
            "how": description_how,
        },
        "focus_terms": focus_terms(brief),
        "headings": extract_headings(markdown) if markdown else [],
        "internal_links": internal,
        "outbound_links": outbound,
        "image_links": images,
        "images_missing_alt": images_without_alt(markdown) if markdown else [],
        "word_count": len(tokens(body_of(brief))),
        "keyword_data": "not_connected",
        "ranking_data": "not_connected",
        "measured_with": "local-deterministic",
        "updated_at": now,
    }
    record["checks"] = audit_of(record)
    record["score"] = score_of(record["checks"])
    record["counts"] = {
        "blockers": sum(1 for f in record["checks"] if f["severity"] == SEVERITY_BLOCKER),
        "warnings": sum(1 for f in record["checks"] if f["severity"] == SEVERITY_WARNING),
        "info": sum(1 for f in record["checks"] if f["severity"] == SEVERITY_INFO),
        "by_code": findings_by_code(record["checks"]),
    }
    return record


# -- the checks ------------------------------------------------------------

SEVERITY_BLOCKER = "blocker"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"

#: Every check has a stable code so a finding can be counted across runs without string
#: matching, and so a future dashboard can link straight to what it means.
CHECK_TITLE_BUDGET = "title_tag_budget"
CHECK_DESCRIPTION_BUDGET = "meta_description_budget"
CHECK_DESCRIPTION_SOURCE = "meta_description_from_lead"
CHECK_DESCRIPTION_TRUNCATED = "meta_description_truncated"
CHECK_HEADING_SINGLE = "single_h1"
CHECK_HEADING_ORDER = "heading_order"
CHECK_FOCUS_TERMS = "focus_terms_present"
CHECK_HEADLINE_ECHO = "description_echoes_headline"
CHECK_IMAGE_ALT = "images_have_alt"
CHECK_INTERNAL_LINKS = "internal_links_present"
CHECK_OUTBOUND_SOURCES = "sources_linked"
CHECK_SLUG_BUDGET = "slug_budget"
CHECK_CANONICAL = "canonical_present"
CHECK_THIN = "not_thin"


def audit_of(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Findings on one record, from the fields alone.

    Order is the order a reviewer fixes things: metadata first, because it is editable from the
    record alone; then the checks that need the exported file. A finding names the field it judged
    and the value it saw, so an owner can act on it without opening anything.
    """
    findings: list[dict[str, Any]] = []
    add = findings.append

    title = record.get("title_tag") or {}
    if title.get("how") == "missing":
        add(
            _finding(
                CHECK_TITLE_BUDGET,
                SEVERITY_BLOCKER,
                "No headline, so there is nothing to put in a title tag.",
                field="title_tag",
            )
        )
    elif not title.get("within_budget", True):
        add(
            _finding(
                CHECK_TITLE_BUDGET,
                SEVERITY_WARNING,
                f"Title tag is {title.get('chars')} characters, over the {TITLE_BUDGET_CHARS}"
                " character budget. It ships whole rather than clipped: search results will"
                " shorten it themselves, which is a better cut than this module can make.",
                field="title_tag",
                value=title.get("text"),
            )
        )

    description = record.get("meta_description") or {}
    if not description.get("text"):
        add(
            _finding(
                CHECK_DESCRIPTION_BUDGET,
                SEVERITY_BLOCKER,
                "No meta description could be built: the brief has no lead, no body and no"
                " headline.",
            )
        )
    elif not description.get("within_budget", True):
        add(
            _finding(
                CHECK_DESCRIPTION_BUDGET,
                SEVERITY_WARNING,
                f"Meta description is {description.get('chars')} characters, over the"
                f" {DESCRIPTION_BUDGET_CHARS} character budget.",
            )
        )
    if description.get("from") not in (None, "", "lead", "none"):
        # `what_happened` is a factual field and usually reads fine; a description assembled from the
        # body, or that just repeats the headline, is the case an owner should look at. Both are
        # reported, because the record should say which field it used rather than imply it was the lead.
        came_from = description.get("from")
        add(
            _finding(
                CHECK_DESCRIPTION_SOURCE,
                SEVERITY_WARNING if came_from in ("body", "headline") else SEVERITY_INFO,
                f"Meta description came from `{came_from}`, not the lead.",
                field="meta_description",
            )
        )
    if description.get("how") == "truncated":
        add(
            _finding(
                CHECK_DESCRIPTION_TRUNCATED,
                SEVERITY_WARNING,
                "The description fits only by cutting at a word boundary, so it ends mid-sentence."
                " A shorter sentence beats a shorter string.",
                field="meta_description",
            )
        )
    if description.get("from") == "headline":
        add(
            _finding(
                CHECK_HEADLINE_ECHO,
                SEVERITY_INFO,
                "The description repeats the headline, so the snippet says nothing the title"
                " does not.",
            )
        )

    if not record.get("focus_terms"):
        add(
            _finding(
                CHECK_FOCUS_TERMS,
                SEVERITY_INFO,
                "No term reaches the length and stop-word filter this module counts on. Nothing"
                " is claimed about search volume either way.",
            )
        )

    slug = str(record.get("slug") or "")
    if len(slug) > SLUG_BUDGET_CHARS or not slug:
        add(_finding(CHECK_SLUG_BUDGET, SEVERITY_WARNING, f"Slug is {len(slug)} characters."))

    url = str(record.get("canonical_url") or "")
    if url and not url.startswith(("http://", "https://")):
        add(
            _finding(
                CHECK_CANONICAL,
                SEVERITY_BLOCKER,
                f"Canonical URL is not absolute: {url}",
            )
        )

    if int(record.get("word_count") or 0) < 60:
        add(
            _finding(
                CHECK_THIN,
                SEVERITY_WARNING,
                f"{record.get('word_count')} words — too short to carry the story it claims.",
            )
        )

    if not record.get("file_read"):
        # Everything above judges the row, which exists whether or not the piece has been exported.
        # What follows judges the *file*: an absent link list from a record built off a row is an
        # unknown, not a finding, and calling it a finding would make every pre-export record look
        # broken and teach the owner to ignore the report.
        return findings

    headings = list(record.get("headings") or [])
    if headings:
        h1s = [h for h in headings if h.get("level") == 1]
        if len(h1s) != 1:
            add(
                _finding(
                    CHECK_HEADING_SINGLE,
                    SEVERITY_BLOCKER if not h1s else SEVERITY_WARNING,
                    f"{len(h1s)} H1 heading(s); a page should carry exactly one.",
                )
            )
        previous = 0
        for heading in headings:
            level = int(heading.get("level") or 0)
            if previous and level > previous + 1:
                add(
                    _finding(
                        CHECK_HEADING_ORDER,
                        SEVERITY_WARNING,
                        f"Heading jumps from H{previous} to H{level} at “{heading.get('text')}”.",
                    )
                )
                break
            previous = level

    missing_alt = list(record.get("images_missing_alt") or [])
    if missing_alt:
        add(
            _finding(
                CHECK_IMAGE_ALT,
                SEVERITY_WARNING,
                f"{len(missing_alt)} image(s) without alt text.",
                value="; ".join(f"line {row.get('line')}" for row in missing_alt[:5]),
            )
        )

    if not record.get("internal_links"):
        add(
            _finding(
                CHECK_INTERNAL_LINKS,
                SEVERITY_INFO,
                "No internal link on this page. Suggestions come from `seo links`.",
            )
        )

    if not record.get("outbound_links"):
        add(
            _finding(
                CHECK_OUTBOUND_SOURCES,
                SEVERITY_WARNING,
                "The page links to no source. LexBrief exports always do, so an empty list means"
                " the brief lost its sources rather than that it needs none.",
            )
        )

    return findings


def score_of(findings: Iterable[dict[str, Any]]) -> int:
    """0–100, and only ever a review queue ordering.

    It is *not* a SEO grade, and the CLI says so next to the number. Blockers cost 20 because a
    page with a blocker is not finished; warnings cost 5; info costs nothing.
    """
    lost = 0
    for finding in findings:
        if finding.get("severity") == SEVERITY_BLOCKER:
            lost += 20
        elif finding.get("severity") == SEVERITY_WARNING:
            lost += 5
    return max(0, 100 - lost)


def _finding(
    code: str, severity: str, message: str, *, field: str = "", value: object = ""
) -> dict[str, Any]:
    out: dict[str, Any] = {"code": code, "severity": severity, "message": message}
    if field:
        out["field"] = field
    if value:
        out["value"] = str(value)
    return out


def findings_by_code(findings: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for finding in findings:
        code = str(finding.get("code") or "unknown")
        counts[code] = counts.get(code, 0) + 1
    return dict(sorted(counts.items()))
