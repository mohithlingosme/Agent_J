"""A number about a piece, kept with the only question that makes it mean anything: where did it come from?

Performance data is the easiest place in this platform to tell a lie by accident. "CTR 3.4%" is
worthless information unless a reader knows whether Google returned it, whether somebody typed it
from a dashboard screenshot, or whether it was computed by dividing two counts this database already
had. ``docs/DATABASE_MIGRATION_PLAN.md`` §Analytics puts a ``source`` column on the table for exactly
that reason, and says what the failure mode is: *"a hand-typed number presented as if the platform
reported it."*

So this module is built around four refusals.

* **A source is one of three words, enforced in the schema.** ``api`` means a platform answered with
  the number; ``manual`` means a person wrote it down; ``imported`` means it came out of a file the
  owner exported. ``analytics_observations`` carries ``CHECK (source IN (...))``, so the distinction
  cannot be broken by a caller who forgot, and a rollup of our own row counts is stored in the
  separate ``analytics_snapshots`` table as ``local-db`` rather than dressed up as an observation.
* **A metric has to exist in :data:`METRICS`.** Every allowed field declares its unit, whether
  higher is better, which platforms can legitimately report it, and — where a bound is a matter of
  definition rather than judgement — the range a value may fall in. A report that ranks on a name
  nobody defined is a report that can silently rank on nothing.
* **Aggregation says what it mixed.** Summing an ``api`` impression count with an ``imported`` one
  produces a number that is true of neither source. :func:`aggregate` will do it when asked and
  labels the result, but it never does it quietly. The same applies to a row that carries a search
  query: a page's own total and one query's slice of that total are different facts, and a sum over
  both is the total plus a piece of itself, so :data:`TERM_MEANING` is printed alongside the number.
* **A row says what it is about.** ``item_id`` and ``brief_id`` name a piece this platform knows;
  ``page`` holds the address a platform gave when nothing here could be matched to it, and ``term``
  holds the search query when the row is one query's slice rather than a total. Without ``page`` two
  URLs this database has never seen would share one key and the first number would silently become
  the second, so an unmatched URL is kept and labelled rather than dropped or merged.

Nothing here reaches the network. The platform adapters that *do* call an API live beside this
module and hand their results to :func:`record`; the point of keeping the write path separate is
that the write path is the part an audit reads.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from typing import Any, Iterable, Mapping, Sequence

from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import utc_now

#: The three honest answers to "where did this number come from". Mirrors the schema CHECK.
SOURCES: tuple[str, ...] = ("api", "manual", "imported")

#: What the rollup table may say instead. ``local-db`` is this platform's own counted rows, which is
#: a fact about this machine and never a platform's opinion of a piece.
ROLLUP_SOURCES: tuple[str, ...] = ("local-db",) + SOURCES

#: The labels ``platform`` may hold. ``search`` is Search Console — the API that reports *about* the
#: website, which is why it is not folded into ``website`` — and the rest match
#: :data:`lexbrief.distribute.store.PLATFORMS` so the same word means the same channel everywhere.
PLATFORMS: tuple[str, ...] = (
    "search",
    "website",
    "youtube",
    "instagram",
    "linkedin",
    "rss",
)

#: Every metric this build can store, with what it is. ``better`` matters as much as ``unit``: a
#: report that calls a high average position a win has ranked on a field it never read the
#: definition of. ``bounds`` is only set where a limit follows from the definition (a ratio is 0..1,
#: a rank starts at 1), never where it would be a taste dressed as arithmetic.
Metric = dict[str, Any]
METRICS: dict[str, Metric] = {
    "impressions": Metric(
        unit="count",
        better="higher",
        platforms=("search", "website", "youtube", "instagram", "linkedin"),
        bounds=(0.0, None),
        meaning="times the listing or the post was shown",
    ),
    "clicks": Metric(
        unit="count",
        better="higher",
        platforms=("search", "website", "linkedin"),
        bounds=(0.0, None),
        meaning="times somebody followed the listing or the link",
    ),
    "ctr": Metric(
        unit="ratio",
        better="higher",
        platforms=("search", "youtube", "linkedin"),
        bounds=(0.0, 1.0),
        meaning="clicks divided by impressions, as a fraction, not a percentage",
    ),
    "position": Metric(
        unit="rank",
        better="lower",
        platforms=("search",),
        bounds=(1.0, 1000.0),
        meaning="average ranking of the listing — lower is better, and only Search Console has it",
    ),
    "reach": Metric(
        unit="count",
        better="higher",
        platforms=("instagram",),
        bounds=(0.0, None),
        meaning="unique accounts that saw the post",
    ),
    "saves": Metric(
        unit="count",
        better="higher",
        platforms=("instagram",),
        bounds=(0.0, None),
        meaning="times the post was saved",
    ),
    "shares": Metric(
        unit="count",
        better="higher",
        platforms=("instagram", "linkedin"),
        bounds=(0.0, None),
        meaning="times the post was shared",
    ),
    "likes": Metric(
        unit="count",
        better="higher",
        platforms=("instagram", "linkedin"),
        bounds=(0.0, None),
        meaning="reactions on the post",
    ),
    "comments": Metric(
        unit="count",
        better="higher",
        platforms=("instagram", "linkedin"),
        bounds=(0.0, None),
        meaning="comments left on the post",
    ),
    "views": Metric(
        unit="count",
        better="higher",
        platforms=("youtube",),
        bounds=(0.0, None),
        meaning="times the video was watched long enough to count",
    ),
    "minutes_watched": Metric(
        unit="minutes",
        better="higher",
        platforms=("youtube",),
        bounds=(0.0, None),
        meaning="total watch time, as the platform's own minutes",
    ),
    "average_view_duration_seconds": Metric(
        unit="seconds",
        better="higher",
        platforms=("youtube",),
        bounds=(0.0, None),
        meaning="mean seconds watched per view",
    ),
    "subscribers_gained": Metric(
        unit="count",
        better="higher",
        platforms=("youtube",),
        bounds=(0.0, None),
        meaning="subscriptions attributed to the video",
    ),
}

#: Printed wherever a source is named, so a screen never paraphrases the schema.
SOURCE_MEANING: dict[str, str] = {
    "api": "the platform answered with this number",
    "manual": "a person wrote this down; nobody checked it against a dashboard",
    "imported": "read out of a file the owner exported",
    "local-db": "counted from this database, not from any platform",
}

#: Printed with every metric name, in the same spirit.
BETTER_MEANING: dict[str, str] = {"higher": "up is good", "lower": "down is good"}

#: What the two kinds of row a ``term`` separates are, printed beside any number that mixes them.
#: A page that got 400 impressions and a query that got 60 of them are not two measurements of the
#: same thing, and an addition across both says 460 about a page that saw 400.
TERM_MEANING: dict[str, str] = {
    "total": "the platform's own total for the piece — no search query attached",
    "slice": "one search query's share of the piece, not the piece's traffic",
}

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AnalyticsError(RuntimeError):
    """An analytics action that cannot be carried out as asked.

    ``kind`` separates a bad word (``unknown_metric``) from a bad number (``bad_value``) from a
    route that simply is not connected yet (``not_connected``), so the CLI can exit 2 on the first
    and 1 on the last without reading its own prose.
    """

    kind = "analytics_failed"

    def __init__(self, message: str, *, kind: str = "") -> None:
        super().__init__(message)
        if kind:
            self.kind = kind


# -------------------------------------------------------------------------------------------- names


def metric_names() -> tuple[str, ...]:
    return tuple(sorted(METRICS))


def require_metric(metric: str) -> str:
    name = str(metric or "").strip().lower()
    if name not in METRICS:
        raise AnalyticsError(
            f"unknown metric {metric!r}; this build stores {', '.join(metric_names())}",
            kind="unknown_metric",
        )
    return name


def require_platform(platform: str) -> str:
    name = str(platform or "").strip().lower() or "website"
    if name not in PLATFORMS:
        raise AnalyticsError(
            f"unknown platform {platform!r}; analytics knows {', '.join(PLATFORMS)}",
            kind="unknown_platform",
        )
    return name


def require_source(source: str) -> str:
    name = str(source or "").strip().lower()
    if name not in SOURCES:
        raise AnalyticsError(
            f"analytics observations come from {', '.join(SOURCES)}; "
            f"{source!r} is not one of them. A count of this database's own rows is a rollup "
            "(record_rollup), not an observation.",
            kind="unknown_source",
        )
    return name


def require_day(day: str) -> str:
    text = str(day or "").strip()[:10]
    if not _DAY.match(text):
        raise AnalyticsError(
            f"day {day!r} is not YYYY-MM-DD; an observation without a day cannot be put in a range",
            kind="bad_day",
        )
    return text


def metric_for(metric: str) -> Metric:
    """The declared shape of one metric, as a copy nobody can edit into the constant."""
    return dict(METRICS[require_metric(metric)])


def check_value(metric: str, value: object, *, platform: str = "") -> float:
    """The float this metric accepts, or a refusal that says what it expected.

    A NaN or an infinity is refused rather than coerced: a spreadsheet that divides by a zero
    impression count produces exactly that, and storing it would poison every mean downstream while
    looking like a number in every listing.
    """
    name = require_metric(metric)
    spec = METRICS[name]
    if value is None or isinstance(value, bool) or isinstance(value, str) and not value.strip():
        raise AnalyticsError(
            f"{name}: needs a number, got {value!r}", kind="bad_value"
        )
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise AnalyticsError(f"{name}: {value!r} is not a number", kind="bad_value") from exc
    if math.isnan(number) or math.isinf(number):
        raise AnalyticsError(
            f"{name}: {value!r} is not a finite number; a divided-by-zero result is not a measurement",
            kind="bad_value",
        )
    low, high = spec.get("bounds") or (None, None)
    if low is not None and number < low:
        raise AnalyticsError(
            f"{name}: {number} is below {low}, which the definition of {spec['unit']} rules out",
            kind="bad_value",
        )
    if high is not None and number > high:
        hint = (
            " — store the fraction, not the percentage: 3.4% is 0.034"
            if spec["unit"] == "ratio"
            else ""
        )
        raise AnalyticsError(
            f"{name}: {number} is above {high}, which the definition of {spec['unit']} rules out"
            f"{hint}",
            kind="bad_value",
        )
    allowed = spec.get("platforms") or ()
    label = str(platform or "").strip().lower()
    if label and allowed and label not in allowed:
        raise AnalyticsError(
            f"{name} is not reported by {label}; {', '.join(allowed)} is what offers it. "
            "A number for a channel that has no such field is an invented number.",
            kind="metric_not_for_platform",
        )
    return number


# ------------------------------------------------------------------------------------------ identity


def observation_identity(
    *,
    day: str,
    metric: str,
    platform: str = "",
    item_id: str = "",
    brief_id: str = "",
    term: str = "",
    page: str = "",
    source: str = "",
) -> str:
    """One id per (day, piece, channel, query, URL, metric, source), so a re-collection updates a row.

    The source is part of the key on purpose. A value a person typed and a value the API later
    returned are two records of two different events, and collapsing them would delete the trail
    that shows whether the typed one was wrong.

    ``term`` is a Search Console query, and it is in the key because two queries that both brought
    traffic to one page are two facts. The empty string is not "no information" but a positive claim
    — *this number is the platform's total for the piece* — which is why :func:`aggregate` counts the
    rows that carry one separately and refuses to add the two kinds together unasked.

    ``page`` is in the key for the mirror-image reason: a platform's export is full of URLs this
    database cannot match to a piece, and a page's row is a different fact from any other page's. An
    empty ``page`` again claims something — *this number is not about one address*, which is true of
    a hand-typed channel total and false of every Search Console row.
    """
    return deterministic_id(
        "obs",
        require_day(day),
        str(item_id or ""),
        str(brief_id or ""),
        _term(term),
        _page(page),
        require_platform(platform),
        require_metric(metric),
        require_source(source),
    )


_COLUMNS = (
    "observation_id",
    "day",
    "item_id",
    "brief_id",
    "term",
    "page",
    "platform",
    "metric",
    "value",
    "unit",
    "source",
    "collected_at",
    "observed_at",
    "provider_id",
    "origin",
    "detail_json",
    "cost_inr",
)

_ROLLUP_COLUMNS = (
    "snapshot_id",
    "day",
    "scope",
    "metrics_json",
    "source",
    "created_at",
)


def _text(value: object, limit: int = 400) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _term(value: object) -> str:
    """A search query, trimmed to the form that both identifies a row and survives printing.

    The pipe is removed because :func:`lexbrief.storage.migrations.deterministic_id` joins the key
    parts with one: a query typed ``a|b`` would otherwise hash to the same id as two separate parts
    and quietly overwrite an unrelated row. Whitespace is collapsed so the same query exported twice
    with different padding stays one record. Case is kept, because that is what the platform answered
    with and lowering it would merge "SEO" and "seo" into a number neither row claimed.
    """
    return " ".join(str(value if value is not None else "").split()).replace("|", " ").strip()[:200]


def _page(value: object) -> str:
    """A page address, in the one form a row is identified by.

    Whitespace and length are the only things touched. The scheme, the host and the trailing slash are
    kept exactly as the platform wrote them, because Google treats ``http://`` and ``https://`` as two
    listings and a normaliser that merged them would be adding two numbers nobody ever saw added. The
    pipe goes for the same reason it goes out of :func:`_term`: :func:`deterministic_id` joins the key
    on one, so a URL containing it could hash onto an unrelated row.
    """
    return " ".join(str(value if value is not None else "").split()).replace("|", " ").strip()[:600]


def _dumps(value: Any) -> str:
    try:
        return json.dumps(value if value is not None else {}, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


def _loads(text: object, fallback: Any) -> Any:
    try:
        payload = json.loads(str(text or ""))
    except (TypeError, ValueError):
        return fallback
    return payload


def _hydrate(row: dict[str, Any]) -> dict[str, Any]:
    """Add the read-only views every renderer wants, so no caller re-derives them."""
    metric = str(row.get("metric") or "")
    spec = METRICS.get(metric) or {}
    source = str(row.get("source") or "")
    row["unit"] = row.get("unit") or str(spec.get("unit") or "")
    row["better"] = str(spec.get("better") or "")
    row["better_meaning"] = BETTER_MEANING.get(str(spec.get("better") or ""), "")
    row["metric_meaning"] = str(spec.get("meaning") or "")
    row["source_meaning"] = SOURCE_MEANING.get(source, "")
    row["is_reported"] = source == "api"
    row["detail"] = _loads(row.get("detail_json"), {})
    return row


# ------------------------------------------------------------------------------------------- writes


def record(
    conn: sqlite3.Connection,
    *,
    day: str,
    metric: str,
    value: object,
    source: str,
    platform: str = "website",
    item_id: str = "",
    brief_id: str = "",
    term: str = "",
    page: str = "",
    unit: str = "",
    observed_at: str = "",
    provider_id: str = "",
    origin: str = "",
    collected_at: str = "",
    detail: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Store one number, validated against the metric's own definition.

    Returns the row plus ``created``, so an import can say how much of a file was new. Re-recording
    the same (day, piece, channel, query, URL, metric, source) overwrites the value — that is what a
    corrected export means — and keeps ``collected_at`` moving forward so the freshest write is
    visible.
    """
    name = require_metric(metric)
    place = require_platform(platform)
    whence = require_source(source)
    stamp = require_day(day)
    number = check_value(name, value, platform=place)
    spec = METRICS[name]
    query = _term(term)
    address = _page(page)
    identity = observation_identity(
        day=stamp,
        metric=name,
        platform=place,
        item_id=item_id,
        brief_id=brief_id,
        term=query,
        page=address,
        source=whence,
    )
    existing = conn.execute(
        "SELECT observation_id FROM analytics_observations WHERE observation_id = ?",
        (identity,),
    ).fetchone()
    params = (
        identity,
        stamp,
        _text(item_id, 64),
        _text(brief_id, 64),
        query,
        address,
        place,
        name,
        number,
        _text(unit or spec.get("unit"), 40),
        whence,
        _text(collected_at or utc_now(), 40),
        _text(observed_at, 40),
        _text(
            provider_id or provider_for(place),
            64,
        ),
        _text(origin, 500),
        _dumps(detail) if detail is not None else "{}",
        0,
    )
    conn.execute(
        f"""
        INSERT INTO analytics_observations ({', '.join(_COLUMNS)})
        VALUES ({', '.join('?' for _ in _COLUMNS)})
        ON CONFLICT(observation_id) DO UPDATE SET
            value = excluded.value,
            unit = excluded.unit,
            collected_at = excluded.collected_at,
            observed_at = excluded.observed_at,
            provider_id = excluded.provider_id,
            origin = excluded.origin,
            detail_json = excluded.detail_json
        """,
        params,
    )
    conn.commit()
    row = get(conn, identity)
    return {"created": existing is None, "row": row}


def record_many(
    conn: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """Store a batch, keeping every refusal as its own named line rather than losing the file.

    A 500-row export with one bad line should land 499 numbers and say which line it rejected and
    why. Silently skipping is the worse alternative, and aborting the whole batch is the third.
    """
    created = updated = 0
    refused: list[dict[str, Any]] = []
    for position, payload in enumerate(rows, start=1):
        try:
            outcome = record(conn, **dict(payload))
        except AnalyticsError as exc:
            refused.append({"row": position, "kind": exc.kind, "detail": str(exc)})
            continue
        created += 1 if outcome["created"] else 0
        updated += 0 if outcome["created"] else 1
    return {
        "created": created,
        "updated": updated,
        "refused": refused,
        "refused_count": len(refused),
        "attempted": created + updated + len(refused),
    }


def provider_for(platform: str) -> str:
    """The declared provider row a platform's numbers belong to, or ``''`` for a local channel."""
    return {
        "search": "search-console",
        "youtube": "youtube-upload",
        "instagram": "instagram-graph",
        "linkedin": "",
        "website": "",
        "rss": "",
    }.get(str(platform or "").strip().lower(), "")


# ------------------------------------------------------------------------------ reads and aggregates


def get(conn: sqlite3.Connection, observation_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM analytics_observations WHERE observation_id = ?",
        (str(observation_id or ""),),
    ).fetchone()
    return _hydrate(dict(row)) if row is not None else None


def list_rows(
    conn: sqlite3.Connection,
    *,
    platform: str = "",
    metric: str = "",
    item_id: str = "",
    brief_id: str = "",
    term: str = "",
    page: str = "",
    source: str = "",
    day_from: str = "",
    day_to: str = "",
    totals_only: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Newest day first, with the same filters the CLI exposes.

    ``term`` matches one search query exactly as it was stored, and ``totals_only`` drops every row
    that carries one — so a caller who wants the platform's own per-piece totals cannot accidentally
    add them to the per-query slices and report double. ``page`` matches one address as stored, which
    is the only way to ask about a URL this database has no item for.
    """
    clauses: list[str] = []
    params: list[Any] = []
    if platform:
        clauses.append("platform = ?")
        params.append(require_platform(platform))
    if metric:
        clauses.append("metric = ?")
        params.append(require_metric(metric))
    if item_id:
        clauses.append("item_id = ?")
        params.append(str(item_id))
    if brief_id:
        clauses.append("brief_id = ?")
        params.append(str(brief_id))
    if page:
        clauses.append("page = ?")
        params.append(_page(page))
    clause, extra = _term_clauses(term, totals_only)
    if clause:
        clauses.append(clause)
        params.extend(extra)
    if source:
        clauses.append("source = ?")
        params.append(require_source(source))
    if day_from:
        clauses.append("day >= ?")
        params.append(require_day(day_from))
    if day_to:
        clauses.append("day <= ?")
        params.append(require_day(day_to))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    cap = max(1, int(limit)) if limit else 100000
    rows = conn.execute(
        f"SELECT * FROM analytics_observations {where}"
        " ORDER BY day DESC, platform, metric, item_id LIMIT ?",
        (*params, cap),
    ).fetchall()
    return [_hydrate(dict(row)) for row in rows]


def for_item(conn: sqlite3.Connection, item_id: str, *, platform: str = "") -> list[dict[str, Any]]:
    """Everything said about one piece, oldest day first, so a trend reads in order."""
    clauses = ["item_id = ?"]
    params: list[Any] = [str(item_id or "")]
    if platform:
        clauses.append("platform = ?")
        params.append(require_platform(platform))
    rows = conn.execute(
        f"SELECT * FROM analytics_observations WHERE {' AND '.join(clauses)}"
        " ORDER BY day, platform, metric",
        tuple(params),
    ).fetchall()
    return [_hydrate(dict(row)) for row in rows]


def _term_clauses(
    term: str = "", totals_only: bool = False, terms_only: bool = False
) -> tuple[str, list[Any]]:
    """One SQL clause about which kind of row a caller means, or ``''`` for "whatever is there".

    Three arguments can be asked for at once only by accident, and an accident here is a doubled
    number, so the contradictory combinations raise rather than silently picking one.
    """
    asked = [bool(term), bool(totals_only), bool(terms_only)]
    if sum(1 for hit in asked if hit) > 1:
        raise AnalyticsError(
            "pick one of term, totals_only, terms_only: asking for a query and the platform's total"
            " at once is how a sum of both gets printed as one number",
            kind="bad_term_filter",
        )
    if term:
        return "term = ?", [_term(term)]
    if totals_only:
        return "term = ''", []
    if terms_only:
        return "term <> ''", []
    return "", []


def values_for(
    conn: sqlite3.Connection,
    metric: str,
    *,
    platform: str = "",
    source: str = "",
    day_from: str = "",
    day_to: str = "",
    item_only: bool = True,
    term: str = "",
    page: str = "",
    totals_only: bool = False,
    terms_only: bool = False,
) -> list[dict[str, Any]]:
    """The individual observations behind a statistic — because a mean without its rows is a claim.

    ``item_only`` drops rows that name no piece — a site total and, unlike it, a single address the
    database could not match — so a per-piece average is not diluted by a day's total, and
    :func:`_term_clauses` keeps per-query rows out of a page total unless the caller asks for them.
    Ask for one address with ``page`` instead: it is the only way to read the numbers of a URL that has
    no row in ``content_items``, which is what an import of an old part of the site produces.
    """
    name = require_metric(metric)
    clauses = ["metric = ?"]
    params: list[Any] = [name]
    if platform:
        clauses.append("platform = ?")
        params.append(require_platform(platform))
    if source:
        clauses.append("source = ?")
        params.append(require_source(source))
    if day_from:
        clauses.append("day >= ?")
        params.append(require_day(day_from))
    if day_to:
        clauses.append("day <= ?")
        params.append(require_day(day_to))
    if item_only:
        clauses.append("(item_id <> '' OR brief_id <> '')")
    if page:
        clauses.append("page = ?")
        params.append(_page(page))
    clause, extra = _term_clauses(term, totals_only, terms_only)
    if clause:
        clauses.append(clause)
        params.extend(extra)
    rows = conn.execute(
        f"SELECT * FROM analytics_observations WHERE {' AND '.join(clauses)} ORDER BY day",
        tuple(params),
    ).fetchall()
    return [_hydrate(dict(row)) for row in rows]


def aggregate(
    conn: sqlite3.Connection,
    metric: str,
    *,
    platform: str = "",
    source: str = "",
    day_from: str = "",
    day_to: str = "",
    group_by: str = "",
    item_only: bool = True,
    term: str = "",
    page: str = "",
    totals_only: bool = False,
    terms_only: bool = False,
) -> dict[str, Any]:
    """Sum, mean and — always — the sample size, with the sources it was drawn from.

    ``group_by`` is restricted to the columns that name a thing rather than a number, because a
    caller who could write any expression here would eventually write one that averages a
    ``position`` with a ``ctr`` and calls the result a score.

    Every group also reports how many of its rows carried a search query (:data:`TERM_MEANING` says
    what the two kinds are). A sum over both kinds is the platform's total plus a slice of itself, so
    the answer says which mix it is rather than presenting one number as if the question had been
    unambiguous.
    """
    name = require_metric(metric)
    spec = METRICS[name]
    grouped = ""
    if group_by:
        grouped = str(group_by).strip().lower()
        if grouped not in ("platform", "source", "day", "item_id", "brief_id", "term", "page"):
            raise AnalyticsError(
                f"group_by {group_by!r}; this build groups by platform, source, day, item_id,"
                " brief_id, term or page",
                kind="bad_group",
            )

    clauses: list[str] = ["metric = ?"]
    values: list[Any] = [name]
    if platform:
        clauses.append("platform = ?")
        values.append(require_platform(platform))
    if source:
        clauses.append("source = ?")
        values.append(require_source(source))
    if day_from:
        clauses.append("day >= ?")
        values.append(require_day(day_from))
    if day_to:
        clauses.append("day <= ?")
        values.append(require_day(day_to))
    if item_only:
        clauses.append("(item_id <> '' OR brief_id <> '')")
    if page:
        clauses.append("page = ?")
        values.append(_page(page))
    clause, extra = _term_clauses(term, totals_only, terms_only)
    if clause:
        clauses.append(clause)
        values.extend(extra)
    where = " AND ".join(clauses)

    def run() -> list[dict[str, Any]]:
        sql = (
            "SELECT COUNT(*) AS n, SUM(value) AS total, AVG(value) AS mean,"
            " MIN(value) AS low, MAX(value) AS high, MIN(day) AS first_day,"
            " MAX(day) AS last_day, GROUP_CONCAT(DISTINCT source) AS sources,"
            " COUNT(DISTINCT day) AS days,"
            " SUM(CASE WHEN term <> '' THEN 1 ELSE 0 END) AS term_rows,"
            " COUNT(DISTINCT CASE WHEN term <> '' THEN term END) AS terms,"
            # Rows that name an address, and the subset of those this database cannot attach to a
            # piece. An import that lands 200 rows and attributes 5 of them is a different fact from
            # one that attributes 200, and a report that printed only the number would hide it.
            " SUM(CASE WHEN page <> '' THEN 1 ELSE 0 END) AS page_rows,"
            " SUM(CASE WHEN page <> '' AND item_id = '' AND brief_id = ''"
            "     THEN 1 ELSE 0 END) AS unattributed"
            f"{', ' + grouped + ' AS grouped' if grouped else ''}"
            f" FROM analytics_observations WHERE {where}"
            f"{'' if not grouped else ' GROUP BY ' + grouped} ORDER BY n DESC"
        )
        return [dict(row) for row in conn.execute(sql, tuple(values)).fetchall()]

    rows = run()
    out = [
        {
            "grouped": row.get("grouped", ""),
            "metric": name,
            "unit": spec["unit"],
            "better": spec["better"],
            "n": int(row.get("n") or 0),
            "sum": float(row.get("total") or 0.0),
            "mean": float(row.get("mean") or 0.0),
            "low": float(row["low"]) if row.get("low") is not None else 0.0,
            "high": float(row["high"]) if row.get("high") is not None else 0.0,
            "days": int(row.get("days") or 0),
            "first_day": str(row.get("first_day") or ""),
            "last_day": str(row.get("last_day") or ""),
            "sources": sorted(str(row.get("sources") or "").split(",")) if row.get("sources") else [],
            "term_rows": int(row.get("term_rows") or 0),
            "total_rows": int(row.get("n") or 0) - int(row.get("term_rows") or 0),
            "terms": int(row.get("terms") or 0),
            "page_rows": int(row.get("page_rows") or 0),
            "unattributed": int(row.get("unattributed") or 0),
        }
        for row in rows
    ]
    for entry in out:
        entry["mixed_sources"] = len(entry["sources"]) > 1
        # A group with both kinds of row is not wrong; it is a number that needs its sentence
        # finished, which is what ``mixed_terms`` tells the caller to do.
        entry["mixed_terms"] = bool(entry["term_rows"]) and bool(entry["total_rows"])
        entry["terms_note"] = (
            "per-query rows and the platform's own totals for the same piece, added together"
            if entry["mixed_terms"]
            else (TERM_MEANING["slice"] if entry["term_rows"] else TERM_MEANING["total"])
        )
    if grouped:
        return {
            "metric": name,
            "unit": spec["unit"],
            "better": spec["better"],
            "group_by": grouped,
            "groups": out,
            "n": sum(int(entry["n"]) for entry in out),
            "sources": sorted({source_name for entry in out for source_name in entry["sources"]}),
            "term_rows": sum(int(entry["term_rows"]) for entry in out),
            "total_rows": sum(int(entry["total_rows"]) for entry in out),
            "mixed_terms": any(entry["mixed_terms"] for entry in out),
            "page_rows": sum(int(entry["page_rows"]) for entry in out),
            "unattributed": sum(int(entry["unattributed"]) for entry in out),
        }
    single = out[0] if out else {}
    return {
        "metric": name,
        "unit": spec["unit"],
        "better": spec["better"],
        "group_by": "",
        "n": int(single.get("n") or 0),
        "sum": float(single.get("sum") or 0.0),
        "mean": float(single.get("mean") or 0.0),
        "low": float(single.get("low") or 0.0),
        "high": float(single.get("high") or 0.0),
        "days": int(single.get("days") or 0),
        "first_day": str(single.get("first_day") or ""),
        "last_day": str(single.get("last_day") or ""),
        "sources": list(single.get("sources") or []),
        "mixed_sources": bool(single.get("mixed_sources")),
        "term_rows": int(single.get("term_rows") or 0),
        "total_rows": int(single.get("total_rows") or 0),
        "terms": int(single.get("terms") or 0),
        "page_rows": int(single.get("page_rows") or 0),
        "unattributed": int(single.get("unattributed") or 0),
        "mixed_terms": bool(single.get("mixed_terms")),
        "terms_note": str(single.get("terms_note") or ""),
    }


def remove_for_item(conn: sqlite3.Connection, item_id: str) -> int:
    """Drop every observation about a piece the owner deleted. Returns how many went.

    Rejection is permanent in this platform, so a performance row left behind would point at an
    article nobody can open and still count towards a report's sample size.
    """
    rows = conn.execute(
        "SELECT observation_id FROM analytics_observations WHERE item_id = ? OR brief_id = ?",
        (str(item_id or ""), str(item_id or "")),
    ).fetchall()
    if not rows:
        return 0
    conn.execute(
        "DELETE FROM analytics_observations WHERE item_id = ? OR brief_id = ?",
        (str(item_id or ""), str(item_id or "")),
    )
    conn.commit()
    return len(rows)


# ------------------------------------------------------------------------------------- the rollup


def record_rollup(
    conn: sqlite3.Connection,
    *,
    day: str,
    scope: str = "site",
    metrics: Mapping[str, Any],
    source: str = "local-db",
    created_at: str = "",
) -> dict[str, Any]:
    """Store a day's own counted totals in ``analytics_snapshots``.

    These are the numbers this machine can always produce — briefs written, approvals, packs,
    publications — and they are kept apart from :func:`record` precisely because they are *not*
    platform data. ``source`` defaults to ``local-db`` and :func:`record_rollup` accepts no other
    word than the three an observation may use, so a rollup cannot invent a softer kind of authority
    than the observation table already checks.
    """
    stamp = require_day(day)
    whence = str(source or "local-db").strip().lower()
    if whence not in ROLLUP_SOURCES:
        raise AnalyticsError(
            f"rollup source {source!r}; this build writes {', '.join(ROLLUP_SOURCES)}",
            kind="unknown_source",
        )
    payload = {
        str(key): value
        for key, value in dict(metrics or {}).items()
        if isinstance(value, (int, float, str, bool, list))
    }
    existing = conn.execute(
        "SELECT snapshot_id FROM analytics_snapshots WHERE day = ? AND scope = ?",
        (stamp, _text(scope, 40) or "site"),
    ).fetchone()
    conn.execute(
        """
        INSERT INTO analytics_snapshots (day, scope, metrics_json, source, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(day, scope) DO UPDATE SET
            metrics_json = excluded.metrics_json,
            source = excluded.source,
            created_at = excluded.created_at
        """,
        (stamp, _text(scope, 40) or "site", _dumps(payload), whence, created_at or utc_now()),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM analytics_snapshots WHERE day = ? AND scope = ?",
        (stamp, _text(scope, 40) or "site"),
    ).fetchone()
    return {"created": existing is None, "row": _hydrate_rollup(dict(row)) if row else {}}


def list_rollups(
    conn: sqlite3.Connection, *, scope: str = "", limit: int = 30
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if scope:
        clauses.append("scope = ?")
        params.append(_text(scope, 40))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM analytics_snapshots {where} ORDER BY day DESC LIMIT ?",
        (*params, max(1, int(limit)) if limit else 100000),
    ).fetchall()
    return [_hydrate_rollup(dict(row)) for row in rows]


def _hydrate_rollup(row: dict[str, Any]) -> dict[str, Any]:
    row["metrics"] = _loads(row.get("metrics_json"), {})
    row["source_meaning"] = SOURCE_MEANING.get(str(row.get("source") or ""), "")
    row["is_reported"] = str(row.get("source") or "") == "api"
    return row


# --------------------------------------------------------------------------------------- what we know


def counts(conn: sqlite3.Connection) -> dict[str, Any]:
    """Totals by source, platform and metric, plus the window the data actually covers."""
    def grouped(sql: str) -> dict[str, int]:
        return {
            str(row[0]): int(row[1])
            for row in conn.execute(sql).fetchall()
            if row and row[0] is not None
        }

    total = int(conn.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] or 0)
    span = conn.execute(
        "SELECT MIN(day), MAX(day), COUNT(DISTINCT day) FROM analytics_observations"
    ).fetchone()
    return {
        "total": total,
        "by_source": grouped("SELECT source, COUNT(*) FROM analytics_observations GROUP BY source"),
        "by_platform": grouped(
            "SELECT platform, COUNT(*) FROM analytics_observations GROUP BY platform"
        ),
        "by_metric": grouped(
            "SELECT metric, COUNT(*) FROM analytics_observations GROUP BY metric"
        ),
        "items": int(
            conn.execute(
                "SELECT COUNT(DISTINCT item_id) FROM analytics_observations WHERE item_id <> ''"
            ).fetchone()[0]
            or 0
        ),
        # Distinct addresses, which is not the same set as ``items``: an import of a page nobody
        # mapped is a real number about a real URL with no piece to point at, and a reader of this
        # table needs to see that the second count is bigger than the first.
        "pages": int(
            conn.execute(
                "SELECT COUNT(DISTINCT page) FROM analytics_observations WHERE page <> ''"
            ).fetchone()[0]
            or 0
        ),
        "days": int((span[2] if span else 0) or 0),
        "first_day": str((span[0] if span else "") or ""),
        "last_day": str((span[1] if span else "") or ""),
        "rollups": int(conn.execute("SELECT COUNT(*) FROM analytics_snapshots").fetchone()[0] or 0),
        "reported": sum(
            count for source, count in grouped(
                "SELECT source, COUNT(*) FROM analytics_observations GROUP BY source"
            ).items()
            if source == "api"
        ),
    }


def coverage(conn: sqlite3.Connection) -> dict[str, Any]:
    """Per platform: whether any number is a platform's own, and when the newest arrived.

    This is the answer to "can I trust a recommendation on this channel yet?", so it is computed
    from the rows rather than from a config file that might say otherwise.
    """
    out: dict[str, Any] = {}
    for platform in PLATFORMS:
        row = conn.execute(
            """
            SELECT COUNT(*) AS n,
                   SUM(CASE WHEN source = 'api' THEN 1 ELSE 0 END) AS api,
                   SUM(CASE WHEN term <> '' THEN 1 ELSE 0 END) AS query_rows,
                   COUNT(DISTINCT NULLIF(page, '')) AS urls,
                   SUM(CASE WHEN page <> '' AND item_id = '' AND brief_id = ''
                        THEN 1 ELSE 0 END) AS unattributed,
                   MAX(day) AS last_day
              FROM analytics_observations WHERE platform = ?
            """,
            (platform,),
        ).fetchone()
        total = int((row[0] if row else 0) or 0)
        api = int((row[1] if row else 0) or 0)
        out[platform] = {
            "rows": total,
            "reported": api,
            # Per-query rows are the ones only a connected Search Console can produce, so their
            # presence is the difference between "someone typed a total" and "the platform answered".
            "query_rows": int((row[2] if row else 0) or 0),
            "urls": int((row[3] if row else 0) or 0),
            "unattributed": int((row[4] if row else 0) or 0),
            "last_day": str((row[5] if row else "") or ""),
            "state": (
                "no data" if not total else ("api" if api else "owner-supplied only")
            ),
        }
    return out


# ----------------------------------------------------------------------------------------- rendering


def _url_label(value: object, limit: int) -> str:
    """The end of an address, which is the part that tells two pages apart.

    A row with no piece is either the whole property or one URL this database never matched, and
    printing an em dash for both would let an unmatched page read as a site total. The scheme and the
    host come off because every row of one import shares them; the last path segment is what differs.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    tail = text.split("://", 1)[-1]
    tail = tail.rstrip("/").rsplit("/", 1)[-1] or tail
    return ("…" + tail)[-limit:] if len(tail) > limit else tail


def render_rows(rows: Sequence[Mapping[str, Any]], *, limit_width: int = 34) -> list[str]:
    """A compact table of observations for a terminal, with the source always printed."""
    if not rows:
        return ["no analytics observations"]
    lines = [
        f"{'day':<11} {'platform':<10} {'metric':<28} {'value':>12}  {'unit':<8} {'source':<9} "
        "piece · query"
    ]
    for row in rows:
        piece = _text(row.get("item_id") or row.get("brief_id") or "", limit_width)
        if not piece:
            piece = _url_label(row.get("page"), limit_width) or "—"
        if row.get("term"):
            # A per-query row is a different fact about the same page, so the table says so rather
            # than printing two identical "piece" cells with different numbers and no explanation.
            piece = f"{piece} · {_text(row.get('term'), 24)!r}"
        lines.append(
            f"{_text(row.get('day'), 11):<11} {_text(row.get('platform'), 10):<10} "
            f"{_text(row.get('metric'), 28):<28} {float(row.get('value') or 0):>12.4g}  "
            f"{_text(row.get('unit'), 8):<8} {_text(row.get('source'), 9):<9} {piece}"
        )
    return lines


def render_metrics() -> list[str]:
    """The allow-list itself, printed so an owner can see the rules a report is bound by."""
    lines = [
        f"{'metric':<28} {'unit':<9} {'direction':<18} reported by",
    ]
    for name in metric_names():
        spec = METRICS[name]
        bounds = spec.get("bounds") or (None, None)
        span = ""
        if bounds[0] is not None or bounds[1] is not None:
            span = f" [{bounds[0] if bounds[0] is not None else ''},"
            span += f" {bounds[1] if bounds[1] is not None else ''}]"
        lines.append(
            f"{name:<28} {str(spec['unit']):<9} "
            f"{BETTER_MEANING[spec['better']]:<18} {', '.join(spec['platforms'])}{span}"
        )
    return lines
