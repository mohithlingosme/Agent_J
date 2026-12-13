"""Editorial reports over the rows that exist, with a sample size in front of every claim.

``docs/IMPLEMENTATION_PLAN.md`` asks Phase 7 for "daily and weekly editorial reports, best topics,
best formats, underperformers, SEO refresh candidates — each with the sample size shown, and the rule
from §19 that a single post proves nothing enforced by a minimum-n threshold before any recommendation
appears". Writing that as code means most of this module decides when *not* to recommend, because a
report is read as advice whether or not the number behind it supports it. Four refusals:

* **Only a number that can be added is added.** :data:`lexbrief.analytics.store.METRICS` types each
  metric, and the types are not interchangeable: two pages' ``ctr`` summed is not the site's ``ctr``,
  and two positions summed is not a ranking. So the metrics a section may rank on are restricted to
  count- and duration-unit metrics, a rate is **derived** from summed clicks over summed impressions
  and labelled as derived here, and ``position`` is averaged and never summed.
* **A recommendation needs something to recommend over.** An entry is withheld unless its window holds
  at least ``minimum_n`` stored rows for it *and* at least :data:`MINIMUM_UNITS` of the thing being
  compared behind it — pieces for a topic, measured days for a piece — because one article measured
  twice is that article, not a topic. A withheld entry is kept in the report with its numbers and its
  reason rather than deleted, so "there was nothing to say" and "there was not enough to say it"
  remain two different printed lines.
* **A page total and one query's slice of it are not two measurements.** Each section first chooses a
  basis (:func:`_basis`) and then uses only that basis, because adding a page's 400 impressions to the
  60 that came from one search query reports 460 impressions for a page that saw 400. Which basis was
  used, and how many rows of the other kind were left out, is printed with the section.
* **A hand-typed number is a weaker claim than an exported one.** Rows tagged ``manual`` mean exactly
  what :data:`lexbrief.analytics.store.SOURCE_MEANING` says — a person wrote it down and nobody checked
  it against a dashboard — so an entry whose entire evidence is manual is withheld as unverified.
  ``api`` and ``imported`` both count as the platform's own arithmetic, because a downloaded CSV still
  holds Google's numbers; only a figure from memory does not. When no metric in the window has a single
  stated row there is nothing to rank on at all, so the sections print one shared refusal instead of a
  ranking, and the header defines the tag rather than leaving its meaning to be guessed.

Nothing here calls a model, opens a socket or costs money: a report is a pure function of the stored
rows and the window it was asked about, so the same window re-reports identically and :func:`record`
updates its own row instead of littering the history with regenerated copies. That also means this
module never takes the inference lock and can run while a brief is being written.

Rows that name no piece — a site total, or one of the unmatchable URLs that an import of an old part of
a site produces — are counted and named in the sample block and never enter a per-piece section. That is
the ``page`` identity rule read from the other side: a number about an address nobody owns here cannot
become a fact about one of our briefs.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from lexbrief.analytics import store
from lexbrief.content import lifecycle
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import utc_now

# -------------------------------------------------------------------------------------------- names

#: Mirrors the ``kind`` CHECK on ``analytics_reports``, so a report cannot be filed under a word the
#: schema would reject.
KINDS: tuple[str, ...] = ("daily", "weekly", "window")

#: How many days a named kind covers when the caller gives no dates. ``window`` has no default:
#: inventing a span for a report the owner asked to size themselves is the wrong kind of helpful.
KIND_DAYS: dict[str, int] = {"daily": 1, "weekly": 7}

#: §19 as a number. Five rows is roughly where "best" stops meaning "one good day", and it is a
#: threshold the owner may raise, not a fact about the world.
DEFAULT_MINIMUM_N = 5

#: A comparison needs two terms. One piece with forty rows is a careful measurement of one piece, and
#: calling its subject the site's strongest subject is a guess about the subject.
MINIMUM_UNITS = 2

#: Which metric a report ranks on, best first. A click is the nearest thing a platform states to
#: "somebody wanted this"; a view is the same claim on a platform with no clicks. Only metrics whose
#: unit can be added appear here — see the first refusal in the docstring — so ``ctr`` and ``position``
#: are absent by definition and are reached for through :func:`refresh`.
PRIMARY_ORDER: tuple[str, ...] = (
    "clicks",
    "views",
    "impressions",
    "reach",
    "saves",
    "shares",
    "comments",
    "likes",
    "minutes_watched",
    "average_view_duration_seconds",
    "subscribers_gained",
)

#: The sources that carry a platform's own arithmetic, as opposed to a person's recollection of it.
PLATFORM_STATED: tuple[str, ...] = ("api", "imported")

#: The source that does not, and therefore cannot carry a recommendation on its own.
UNVERIFIED_SOURCES: tuple[str, ...] = ("manual",)

#: Units that may be summed across days and pieces. ``ratio`` and ``rank`` are excluded by their own
#: definitions, not by taste.
SUMMABLE_UNITS: frozenset[str] = frozenset({"count", "minutes", "seconds"})

#: Past this average position a page is on the second results page or further, which is where a title
#: rewrite is the cheapest change available. A convention, printed with every use so it can be argued
#: with rather than discovered.
REFRESH_PAST_PAGE = 10.0

#: ``data/reports/analytics`` — the directory this module owns.
REPORTS_DIRNAME = "analytics"

#: The project tree, found from this file's location rather than the working directory, because a
#: report printed by a scheduled task must not depend on where that task happened to start.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: The four sections the plan names, in the order a person reads them.
SECTION_ORDER: tuple[str, ...] = ("topics", "formats", "underperformers", "refresh")

SECTION_TITLES: dict[str, str] = {
    "topics": "Best topics",
    "formats": "Best formats",
    "underperformers": "Underperformers",
    "refresh": "SEO refresh candidates",
}

#: What each section is for, printed with it, because four tables of numbers invite a reader to invent
#: their own meaning for each.
SECTION_MEANINGS: dict[str, str] = {
    "topics": "which subject the numbers like, grouped by the item's own domain field",
    "formats": "which kind of piece the numbers like, grouped by the item's own kind field",
    "underperformers": "which piece is read least, ranked per measured day rather than in total",
    "refresh": "which stored page sits far enough down in search that a title is worth changing",
}

#: States in which a piece has been committed to the world, or close enough that its numbers mean
#: something. An item still drafting is not underperforming; it is unpublished.
GONE_OUT: frozenset[str] = frozenset(
    {lifecycle.APPROVAL, lifecycle.SCHEDULED, lifecycle.PUBLISHED, lifecycle.ANALYSING}
)

#: ``store.list_rows`` reads ``limit=0`` as "every row". A report that quietly worked from the default
#: fifty would print a sample size it had not measured, which is the one thing a minimum-n gate cannot
#: survive.
ALL_ROWS = 0

#: How many examples of unusable rows get named before the line switches to a bare count.
LIST_EXAMPLES = 3


class ReportError(store.AnalyticsError):
    """A report that cannot be built as asked.

    Subclasses the analytics error so an existing ``kind`` handler — exit 2 for a bad word, 1 for a
    route with no data behind it — works on it without new branches in the CLI.
    """


# ------------------------------------------------------------------------------------------ window


def _day_or_empty(value: object) -> str:
    """A date the caller may leave out, validated only when they gave one.

    :func:`lexbrief.analytics.store.require_day` refuses an empty day, which is right for an
    observation and wrong for a window argument that means "work it out".
    """
    text = str(value or "").strip()[:10]
    return store.require_day(text) if text else ""


def _shift(day: str, delta: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=int(delta))).isoformat()


def _through(day: str, other: str) -> int:
    """Whole days from ``day`` to ``other``, newest last; ``0`` when either is unset or backwards."""
    if not day or not other:
        return 0
    try:
        return max(0, (date.fromisoformat(other) - date.fromisoformat(day)).days)
    except ValueError:
        return 0


def window(
    kind: str = "daily",
    *,
    day: str = "",
    day_from: str = "",
    day_to: str = "",
    today: str = "",
) -> dict[str, Any]:
    """The days a report covers, both ends included.

    ``daily`` and ``weekly`` are the two the plan names; ``window`` is what the owner asks for with
    explicit dates and is the only kind that may span anything else. A named kind with no endpoint
    anchors on ``today``, which is a parameter rather than a call to the clock so a test — and a report
    re-run the next morning — can be shown to cover exactly the same days.
    """
    name = str(kind or "daily").strip().lower()
    if name not in KINDS:
        raise ReportError(
            f"unknown report kind {kind!r}; this build writes {' or '.join(KINDS)}",
            kind="bad_kind",
        )
    if name == "window":
        start = _day_or_empty(day_from or day)
        end = _day_or_empty(day_to or day_from or day)
        if not start or not end:
            raise ReportError(
                "a window report needs both ends — --from YYYY-MM-DD and --to YYYY-MM-DD",
                kind="bad_window",
            )
    else:
        end = _day_or_empty(day_to or day) or _day_or_empty(today) or utc_now()[:10]
        start = _day_or_empty(day_from) or _shift(end, -(KIND_DAYS[name] - 1))
    if start > end:
        raise ReportError(f"the window runs backwards: {start} is after {end}", kind="bad_window")
    days = _through(start, end) + 1
    return {
        "kind": name,
        "start": start,
        "end": end,
        "days": days,
        "label": start if days == 1 else f"{start} to {end}",
    }


# --------------------------------------------------------------------------------------- gathering


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (name,),
    ).fetchone()
    return row is not None


def _pieces(conn: sqlite3.Connection) -> tuple[dict[str, dict], dict[str, dict]]:
    """``content_items`` indexed by both ids an observation may carry.

    A row names a piece by ``item_id`` or — for observations written before items existed, and for a
    brief mirrored straight from the pipeline — by ``brief_id`` alone. Matching either is correct;
    matching ``brief_id`` first would let a stale brief id claim a row that belongs to another piece.
    """
    if not _table_exists(conn, "content_items"):
        return {}, {}
    rows = [
        dict(row)
        for row in conn.execute(
            "SELECT item_id, brief_id, kind, domain, title, slug, state, updated_at"
            " FROM content_items"
        ).fetchall()
    ]
    by_item = {str(row["item_id"]): row for row in rows}
    by_brief: dict[str, dict] = {}
    for row in rows:
        brief = str(row.get("brief_id") or "")
        if brief:
            by_brief.setdefault(brief, row)
    return by_item, by_brief


def sample(conn: sqlite3.Connection, win: Mapping[str, Any]) -> dict[str, Any]:
    """What the window held, sorted into the three kinds a report may treat differently.

    *attributed* rows name a piece this database has, and are all a per-piece or per-topic section may
    use. *orphans* name a piece that is not in ``content_items`` — the platform's number is real and
    the article is not, so it is counted and skipped rather than dropped without a word.
    *unattributed* rows carry a platform's numbers about an address nobody owns, or a site-wide total;
    both are true and neither belongs to any piece.
    """
    rows = store.list_rows(
        conn, day_from=str(win["start"]), day_to=str(win["end"]), limit=ALL_ROWS
    )
    by_item, by_brief = _pieces(conn)
    attributed: list[dict[str, Any]] = []
    orphans: list[dict[str, Any]] = []
    unattributed: list[dict[str, Any]] = []
    for row in rows:
        piece = by_item.get(str(row.get("item_id") or "")) or by_brief.get(
            str(row.get("brief_id") or "")
        )
        if piece:
            entry = dict(row)
            entry["piece"] = str(piece["item_id"])
            entry["title"] = str(piece.get("title") or "")
            entry["state"] = str(piece.get("state") or "")
            entry["domain"] = str(piece.get("domain") or "") or "unstated"
            entry["format"] = str(piece.get("kind") or "") or "unstated"
            entry["updated_at"] = str(piece.get("updated_at") or "")
            attributed.append(entry)
        elif str(row.get("item_id") or "") or str(row.get("brief_id") or ""):
            orphans.append(row)
        else:
            unattributed.append(row)

    def spread(key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in rows:
            name = str(row.get(key) or "")
            out[name] = out.get(name, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))

    days = sorted({str(row.get("day") or "") for row in rows if row.get("day")})
    stored: dict[str, set[str]] = {"domain": set(), "kind": set()}
    if _table_exists(conn, "content_items"):
        for row in conn.execute("SELECT DISTINCT domain, kind FROM content_items").fetchall():
            if str(row["domain"] or ""):
                stored["domain"].add(str(row["domain"]))
            if str(row["kind"] or ""):
                stored["kind"].add(str(row["kind"]))
    out: dict[str, Any] = {
        "window": dict(win),
        "rows": len(rows),
        "attributed": len(attributed),
        "orphans": len(orphans),
        "unattributed": len(unattributed),
        "pieces": len({str(entry["piece"]) for entry in attributed}),
        "domains": len({str(entry["domain"]) for entry in attributed}),
        "formats": len({str(entry["format"]) for entry in attributed}),
        "days": len(days),
        "first_day": days[0] if days else "",
        "last_day": days[-1] if days else "",
        "metrics": spread("metric"),
        "platforms": spread("platform"),
        "sources": spread("source"),
        "query_rows": sum(1 for row in rows if str(row.get("term") or "")),
        "total_rows": sum(1 for row in rows if not str(row.get("term") or "")),
        "urls": len({str(row.get("page") or "") for row in rows if str(row.get("page") or "")}),
        "stored_domains": sorted(stored["domain"]),
        "stored_formats": sorted(stored["kind"]),
        "attributed_rows": attributed,
        "orphan_examples": [
            {
                "item_id": str(row.get("item_id") or ""),
                "brief_id": str(row.get("brief_id") or ""),
                "metric": str(row.get("metric") or ""),
                "day": str(row.get("day") or ""),
            }
            for row in orphans[:LIST_EXAMPLES]
        ],
        "unattributed_examples": [
            {
                "page": str(row.get("page") or "")[:70],
                "metric": str(row.get("metric") or ""),
                "day": str(row.get("day") or ""),
                "value": float(row.get("value") or 0.0),
            }
            for row in sorted(
                unattributed,
                key=lambda r: (-float(r.get("value") or 0.0), str(r.get("page") or "")),
            )[:LIST_EXAMPLES]
        ],
    }
    out["empty"] = not rows
    out["nothing_attributed"] = not attributed
    return out


def _basis(
    rows: Sequence[Mapping[str, Any]], metric: str
) -> tuple[str, list[dict[str, Any]], str]:
    """Totals or per-query rows, never both, plus the sentence that says which was chosen.

    A per-query row is one query's slice of a page's traffic; a totals row is the platform's own figure
    for the page. Ranking across both compares a part with a whole, so the basis is picked once per
    metric and every group in that section uses the same one — a topic ranked on totals beating another
    ranked on slices would be a ranking of row kinds, not of topics.
    """
    rows = [dict(row) for row in rows]
    of_metric = [row for row in rows if str(row.get("metric") or "") == metric]
    totals = [row for row in of_metric if not str(row.get("term") or "")]
    if totals:
        kept = [row for row in rows if not str(row.get("term") or "")]
        dropped = len(rows) - len(kept)
        note = "Ranked on the platform's own per-piece totals."
        if dropped:
            note += (
                f" {dropped} per-query row(s) in the window were left out: a total and one query's"
                " slice of it added together overstate the page."
            )
        return "totals", kept, note
    if of_metric:
        kept = [row for row in rows if str(row.get("term") or "")]
        return (
            "queries",
            kept,
            f"No per-piece total for {metric} exists in this window, so every figure below is a share"
            " of a page's real number and the ranking compares shares. A page total would rank"
            " differently.",
        )
    return "none", [], f"The window holds no {metric} row at all, on either basis."


def primary(data: Mapping[str, Any]) -> dict[str, Any]:
    """The one metric this report ranks on, and the reason it is that one.

    Chosen from :data:`PRIMARY_ORDER`, restricted to metrics the window actually holds with a summable
    unit, preferring one that has at least a platform-stated row: a ranking assembled only from
    hand-typed figures is withheld anyway, so picking it first would spend the report on sections that
    are not allowed to speak.
    """
    held: dict[str, int] = {}
    stated: dict[str, int] = {}
    for row in data.get("attributed_rows") or []:
        name = str(row.get("metric") or "")
        if str(row.get("unit") or "") not in SUMMABLE_UNITS:
            continue
        held[name] = held.get(name, 0) + 1
        if str(row.get("source") or "") in PLATFORM_STATED:
            stated[name] = stated.get(name, 0) + 1
    ranked = [name for name in PRIMARY_ORDER if name in held]
    pools = (
        (ranked, "this build's ranking preference"),
        (sorted(held, key=lambda name: -held[name]), "row volume"),
    )
    for pool, order_word in pools:
        for name in pool:
            if not stated.get(name):
                continue
            spec = store.METRICS.get(name) or {}
            better = str(spec.get("better") or "higher")
            return {
                "metric": name,
                "unit": str(spec.get("unit") or ""),
                "better": better,
                "better_meaning": store.BETTER_MEANING.get(better, ""),
                "meaning": str(spec.get("meaning") or ""),
                "rows": held[name],
                "stated_rows": stated[name],
                "held": held,
                "why": (
                    f"{name} is the first metric in {order_word} that the window holds with rows the"
                    f" platform stated: {held[name]} row(s), {stated[name]} of them api or imported"
                ),
                "refusal": "",
            }
    if held:
        best = max(held, key=lambda name: held[name])
        return {
            "metric": "",
            "unit": str((store.METRICS.get(best) or {}).get("unit") or ""),
            "held": held,
            "rows": held[best],
            "stated_rows": 0,
            "why": (
                f"the window holds {held[best]} {best} row(s) and not one of them was stated by a"
                f" platform: every row is tagged manual ({store.SOURCE_MEANING['manual']}), so"
                " ranking on them would recommend from numbers nobody checked — the sections below"
                " are withheld rather than guessed"
            ),
            # Three sections print why they are empty, so they get the short form of the sentence above
            # rather than the whole of it. The header states the full explanation once.
            "refusal": (
                f"all {held[best]} of the window's {best} row(s) are tagged manual, so no platform"
                " stated the number this section would rank on"
            ),
        }
    return {
        "metric": "",
        "unit": "",
        "held": {},
        "rows": 0,
        "stated_rows": 0,
        "why": (
            "the window holds no attributable row of a metric this build can add up, so there is"
            " nothing to rank"
        ),
        "refusal": "the window holds no attributable row of a metric this build can add up",
    }


def _stats(
    rows: Sequence[Mapping[str, Any]], metric: str, *, through: str = ""
) -> dict[str, Any]:
    """Everything a gate or a printed line needs about one group, including what it cannot say.

    ``derived`` is the one rate this module will state: clicks over impressions, both summed from
    stored counts, and therefore a number computed here rather than reported by a platform. It is
    labelled wherever it prints, because a derived rate and a stated one look identical in a table and
    mean different things.
    """
    of = [row for row in rows if str(row.get("metric") or "") == metric]
    values = [float(row.get("value") or 0.0) for row in of]
    days = sorted({str(row.get("day") or "") for row in of if row.get("day")})
    pieces = {str(row.get("piece") or "") for row in of if row.get("piece")}
    # Pieces inside this bucket that have not gone out. A topic's total is not the topic's readership
    # if part of it was tallied against an unpublished item, and the number of contributing pieces
    # alone would hide that.
    unpublished = {
        str(row.get("piece") or "")
        for row in of
        if row.get("piece") and str(row.get("state") or "") not in GONE_OUT
    }
    sources = sorted({str(row.get("source") or "") for row in of})
    clicks = sum(float(r.get("value") or 0.0) for r in rows if str(r.get("metric") or "") == "clicks")
    impressions = sum(
        float(r.get("value") or 0.0) for r in rows if str(r.get("metric") or "") == "impressions"
    )
    positions = [float(r.get("value") or 0.0) for r in rows if str(r.get("metric") or "") == "position"]
    states = sorted({str(row.get("state") or "") for row in of if row.get("state")})
    return {
        "metric": metric,
        "n": len(of),
        "sum": round(sum(values), 4),
        "mean": round(sum(values) / len(values), 4) if values else 0.0,
        "low": min(values) if values else 0.0,
        "high": max(values) if values else 0.0,
        "pieces": len(pieces),
        "unpublished_pieces": len(unpublished),
        "days": len(days),
        "first_day": days[0] if days else "",
        "last_day": days[-1] if days else "",
        "idle_days": _through(days[-1] if days else "", through),
        "sources": sources,
        "stated": sum(1 for row in of if str(row.get("source") or "") in PLATFORM_STATED),
        "mixed_sources": len(sources) > 1,
        "states": states,
        "gone_out": bool(set(states) & set(GONE_OUT)),
        "derived": {
            "clicks": round(clicks, 4),
            "impressions": round(impressions, 4),
            "ctr": round(clicks / impressions, 6) if impressions > 0 else None,
        },
        "position_rows": len(positions),
        "position_mean": round(sum(positions) / len(positions), 4) if positions else None,
        "position_worst": max(positions) if positions else None,
    }


# ------------------------------------------------------------------------------------------ gates


def gate(
    stats: Mapping[str, Any],
    *,
    subject: str,
    metric: str,
    unit_field: str,
    unit_word: str,
    minimum_n: int,
    note: str = "",
) -> str:
    """Why this entry may not become a recommendation, or ``""`` when it may.

    Three checks, in the order a reader would ask them: is there enough data, is there anything to
    compare it against, and is the data the platform's or mine. Each message carries its own number and
    the rule it came from, so a withheld entry can be argued with rather than merely resented.
    ``note`` lets a section state a reason of its own — a draft is not an underperformer — without this
    function needing to know what a draft is.
    """
    if note:
        return str(note)
    n = int(stats.get("n") or 0)
    units = int(stats.get(unit_field) or 0)
    if n == 0:
        return f"the window holds no {metric} row for {subject}"
    if n < minimum_n:
        return (
            f"{n} stored row(s) of {metric} behind it, and this report needs {minimum_n} before it"
            " recommends anything (§19)"
        )
    if units < MINIMUM_UNITS:
        return (
            f"its {n} row(s) come from {units} {unit_word}, so this is a careful measurement of one"
            f" thing rather than a comparison; the gate wants at least {MINIMUM_UNITS}"
        )
    if int(stats.get("stated") or 0) == 0:
        return (
            f"every one of its {n} row(s) is tagged manual, which is {store.SOURCE_MEANING['manual']}"
        )
    return ""


def _blank(name: str, reason: str) -> dict[str, Any]:
    """A section with nothing in it, saying so in one sentence the reader can act on."""
    return {
        "title": SECTION_TITLES.get(name, name),
        "meaning": SECTION_MEANINGS.get(name, ""),
        "metric": "",
        "unit": "",
        "better": "",
        "better_meaning": "",
        "value_field": "sum",
        "worst_first": False,
        "entries": [],
        "withheld": [],
        "considered": 0,
        "how": "",
        "empty_reason": reason,
    }


# ---------------------------------------------------------------------------------------- sections


def _rank(
    groups: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    metric: str,
    unit_field: str,
    unit_word: str,
    minimum_n: int,
    through: str,
    value_field: str = "sum",
    worst_first: bool = False,
    precheck: Callable[[dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    """One entry per bucket, each gated before it is allowed to be an entry.

    A group that fails the gate is not deleted: it goes to ``withheld`` with its numbers still beside
    it. An owner who can see the candidate and the reason can decide to wait for more data, while a
    silent omission is indistinguishable from "nothing in this bucket" — the wrong lesson to teach.
    """
    spec = store.METRICS.get(metric) or {}
    entries: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    for subject, rows in groups.items():
        stats = _stats(rows, metric, through=through)
        stats["subject"] = subject
        stats["label"] = subject
        stats["value"] = stats.get(value_field, 0.0)
        note = str(precheck(stats)) if callable(precheck) else ""
        reason = gate(
            stats,
            subject=stats["label"],
            metric=metric,
            unit_field=unit_field,
            unit_word=unit_word,
            minimum_n=minimum_n,
            note=note,
        )
        if reason:
            stats["reason"] = reason
            withheld.append(stats)
        else:
            entries.append(stats)
    keyed = lambda entry: float(entry.get(value_field) or 0.0)  # noqa: E731 — one-line sort key
    entries.sort(key=keyed, reverse=not worst_first)
    withheld.sort(key=keyed, reverse=not worst_first)
    return {
        "metric": metric,
        "unit": str(spec.get("unit") or ""),
        "better": str(spec.get("better") or "higher"),
        "better_meaning": store.BETTER_MEANING.get(str(spec.get("better") or "higher"), ""),
        "value_field": value_field,
        "worst_first": worst_first,
        "unit_field": unit_field,
        "entries": entries,
        "withheld": withheld,
        "considered": len(groups),
    }


def _renumber(section: dict[str, Any]) -> None:
    for position, entry in enumerate(section.get("entries") or [], start=1):
        entry["rank"] = position


def _groups(rows: Iterable[Mapping[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        out.setdefault(str(row.get(key) or "unstated"), []).append(dict(row))
    return out


def _piece_groups(
    pool: Sequence[Mapping[str, Any]], metric: str
) -> dict[str, list[dict[str, Any]]]:
    """Every row of one piece, for the buckets whose unit of comparison is the piece itself.

    Rows of other metrics join the bucket on purpose: :func:`_stats` filters by metric for the ranking
    number, and it needs the impressions rows sitting beside the clicks rows to derive a rate at all.
    Only pieces with at least one row of the ranking metric form a bucket, so a piece measured on
    nothing relevant does not appear as a withheld entry for every metric in the build.
    """
    wanted = {str(row.get("piece") or "") for row in pool if str(row.get("metric") or "") == metric}
    return {
        key: rows for key, rows in _groups(pool, "piece").items() if key in wanted and key
    }


def _titles(rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    return {
        str(row.get("piece") or ""): str(row.get("title") or row.get("piece") or "")
        for row in rows
        if row.get("piece")
    }


def topics(data: Mapping[str, Any], *, metric: str, minimum_n: int, pool: Sequence[Mapping[str, Any]],
           basis: str, basis_note: str) -> dict[str, Any]:
    """Best topics: rows of the chosen basis, bucketed by the item's own ``domain`` field."""
    through = str((data.get("window") or {}).get("end") or "")
    section = _rank(
        _groups(pool, "domain"),
        metric=metric,
        unit_field="pieces",
        unit_word="piece(s)",
        minimum_n=minimum_n,
        through=through,
        value_field="sum",
    )
    section["title"] = SECTION_TITLES["topics"]
    section["meaning"] = SECTION_MEANINGS["topics"]
    section["how"] = "summed across the window, so a topic measured on more days is not penalised"
    section["basis"] = basis
    section["basis_note"] = basis_note
    section["unmeasured"] = sorted(
        set(data.get("stored_domains") or []) - {str(entry["subject"]) for entry in
                                                 list(section["entries"]) + list(section["withheld"])}
    )
    _renumber(section)
    return section


def formats(data: Mapping[str, Any], *, metric: str, minimum_n: int,
            pool: Sequence[Mapping[str, Any]], basis: str, basis_note: str) -> dict[str, Any]:
    """Best formats, bucketed by ``content_items.kind``.

    A format this site publishes but never measured is listed as unmeasured rather than left out:
    "no newsletter has a single observation" is a fact about the data, while an absent row lets a
    reader conclude newsletters do badly.
    """
    through = str((data.get("window") or {}).get("end") or "")
    section = _rank(
        _groups(pool, "format"),
        metric=metric,
        unit_field="pieces",
        unit_word="piece(s)",
        minimum_n=minimum_n,
        through=through,
        value_field="sum",
    )
    section["title"] = SECTION_TITLES["formats"]
    section["meaning"] = SECTION_MEANINGS["formats"]
    section["how"] = (
        "summed across the window; a format published more often has more rows behind it, which is"
        f" exactly what the {MINIMUM_UNITS}-piece gate below is for"
    )
    section["basis"] = basis
    section["basis_note"] = basis_note
    section["unmeasured"] = sorted(
        set(data.get("stored_formats") or []) - {str(entry["subject"]) for entry in
                                                 list(section["entries"]) + list(section["withheld"])}
    )
    _renumber(section)
    return section


def underperformers(
    data: Mapping[str, Any],
    *,
    metric: str,
    minimum_n: int,
    pool: Sequence[Mapping[str, Any]],
    basis: str,
    basis_note: str,
) -> dict[str, Any]:
    """Which piece is read least, ranked on the **mean** and worst-first.

    Mean rather than total, because a piece measured on ten days would otherwise always beat one
    measured on two, and the two-day piece is the one nobody is reading. ``unit_field="days"`` then
    applies §19 in the direction that matters here: one measured day is a snapshot, and a piece whose
    only measurement is its launch day is new rather than bad.
    """
    through = str((data.get("window") or {}).get("end") or "")
    labels = _titles(pool)

    def not_published(stats: dict[str, Any]) -> str:
        if stats.get("gone_out"):
            return ""
        named = ", ".join(lifecycle.label(str(state)) for state in stats.get("states") or [])
        return (
            f"its lifecycle state is {named or 'unstated'}, so it has not gone out — nobody reading"
            " it is the expected result of that, not a performance finding"
        )

    section = _rank(
        _piece_groups(pool, metric),
        metric=metric,
        unit_field="days",
        unit_word="measured day(s)",
        minimum_n=minimum_n,
        through=through,
        value_field="mean",
        worst_first=True,
        precheck=not_published,
    )
    for entry in list(section["entries"]) + list(section["withheld"]):
        entry["label"] = labels.get(str(entry["subject"]), str(entry["subject"]))
    section["title"] = SECTION_TITLES["underperformers"]
    section["meaning"] = SECTION_MEANINGS["underperformers"]
    section["how"] = (
        f"the mean {metric} per measured day, lowest first, so a piece measured on two days is not"
        " beaten by one measured on ten"
    )
    section["basis"] = basis
    section["basis_note"] = basis_note
    _renumber(section)
    return section


def refresh(
    conn: sqlite3.Connection,
    data: Mapping[str, Any],
    *,
    minimum_n: int,
) -> dict[str, Any]:
    """SEO refresh candidates: stored pages that search has ranked past page one.

    Ranks on the **mean position**, the only arithmetic ``position`` survives, and reports a
    click-through rate derived here from summed clicks over summed impressions — labelled as derived,
    because no platform was asked for it. The stored ``seo_records`` title tag prints beside it when one
    exists, so a candidate is something the owner can act on rather than a number to stare at.

    The basis is chosen for ``position`` on its own, not inherited from the ranking metric: an export
    can carry page-level totals for clicks and only per-query rows for position, and forcing both
    sections onto one basis would silently empty this one.
    """
    through = str((data.get("window") or {}).get("end") or "")
    basis, pool, basis_note = _basis(data.get("attributed_rows") or [], "position")
    if basis == "none":
        section = _blank("refresh", "")
        section.update({
            "basis": basis,
            "basis_note": basis_note,
            "empty_reason": (
                "no stored search ``position`` row exists in this window. Position comes only from"
                " Search Console — an export the owner downloads, or the connected API — and nothing"
                " else in this build can state where a page ranks, so no page can be called a refresh"
                " candidate on this machine."
            ),
        })
        return section
    labels = _titles(pool)
    section = _rank(
        _piece_groups(pool, "position"),
        metric="position",
        unit_field="days",
        unit_word="measured day(s)",
        minimum_n=minimum_n,
        through=through,
        value_field="mean",
        # A position is a rank, so the worst entry is the *largest* number. ``worst_first`` is written
        # for a metric where down is bad, and passing it through here would put the best-ranked page at
        # the top of a list whose whole point is the pages nobody reaches.
        worst_first=False,
    )
    records = _seo_records(conn, list(labels))
    held: list[dict[str, Any]] = []
    for entry in section["entries"]:
        key = str(entry["subject"])
        record = records.get(key) or {}
        entry["title_tag"] = str(record.get("title_tag") or "")
        entry["slug"] = str(record.get("slug") or "")
        entry["seo_score"] = record.get("score")
        mean = float(entry.get("mean") or 0.0)
        if mean <= REFRESH_PAST_PAGE:
            entry["reason"] = (
                f"its mean position is {mean:.1f}, which is still on the first results page — this"
                f" section asks for worse than {REFRESH_PAST_PAGE:g}"
            )
            withheld = True
        else:
            withheld = False
        (section["withheld"] if withheld else held).append(entry)
    section["entries"] = held
    for entry in held + section["withheld"]:
        entry["label"] = labels.get(str(entry["subject"]), str(entry["subject"]))
    section["withheld"].sort(key=lambda entry: -float(entry.get("mean") or 0.0))
    section["title"] = SECTION_TITLES["refresh"]
    section["meaning"] = SECTION_MEANINGS["refresh"]
    section["how"] = (
        f"the mean of the stored ``position`` rows, worst first, kept only past position"
        f" {REFRESH_PAST_PAGE:g}; the click-through rate beside it is derived here from summed clicks"
        " over summed impressions, not stated by a platform"
    )
    section["basis"] = basis
    section["basis_note"] = basis_note
    section["threshold"] = REFRESH_PAST_PAGE
    _renumber(section)
    return section


def _seo_records(conn: sqlite3.Connection, item_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Stored on-page records for the pieces in this window, if the SEO studio has run on them."""
    if not item_ids or not _table_exists(conn, "seo_records"):
        return {}
    wanted = {str(name) for name in item_ids}
    out: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
        "SELECT item_id, slug, title_tag, score, updated_at FROM seo_records"
    ).fetchall():
        record = dict(row)
        if str(record.get("item_id") or "") in wanted:
            out[str(record["item_id"])] = record
    return out


# ------------------------------------------------------------------------------------- assembling


def _recommendations(sections: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The lines that survived their gates, one per ranked entry, in reading order."""
    out: list[dict[str, Any]] = []
    for name in SECTION_ORDER:
        section = sections.get(name) or {}
        field = str(section.get("value_field") or "sum")
        unit_word = "piece(s)" if name in ("topics", "formats") else "measured day(s)"
        for entry in section.get("entries") or []:
            out.append({
                "section": name,
                "subject": entry.get("label") or entry.get("subject"),
                "metric": entry.get("metric"),
                "value": entry.get("value"),
                "unit": section.get("unit", ""),
                "n": int(entry.get("n") or 0),
                "units": int(entry.get(str(section.get("unit_field") or "pieces")) or 0),
                "unit_word": unit_word,
                "sources": entry.get("sources") or [],
                "rank": entry.get("rank"),
            })
    return out


def _withheld(sections: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every refusal, with the number that caused it, so a withheld candidate survives the report."""
    out: list[dict[str, Any]] = []
    for name in SECTION_ORDER:
        section = sections.get(name) or {}
        for entry in section.get("withheld") or []:
            out.append({
                "section": name,
                "subject": entry.get("label") or entry.get("subject"),
                "metric": entry.get("metric"),
                "reason": entry.get("reason"),
                "n": int(entry.get("n") or 0),
                "sum": entry.get("sum"),
                "mean": entry.get("mean"),
                "days": entry.get("days"),
                "pieces": entry.get("pieces"),
            })
    return out


def _notes(data: Mapping[str, Any], pick: Mapping[str, Any], win: Mapping[str, Any]) -> list[str]:
    """What the window did not hold, in the same words every time, so a reader learns to trust it."""
    out: list[str] = []
    if int(data.get("rows") or 0) == 0:
        out.append(
            f"Nothing was measured between {win['start']} and {win['end']}: the observations table"
            " holds no row for those days, so any figure this report could print would have come from"
            " somewhere other than a platform."
        )
        return out
    gap = _through(str(data.get("last_day") or ""), str(win["end"]))
    if gap:
        out.append(
            f"The newest stored row is {data['last_day']}, {gap} day(s) before the end of this window,"
            " so the last stretch of it is unmeasured rather than quiet."
        )
    missing = int(win["days"]) - int(data.get("days") or 0)
    if missing > 0:
        out.append(f"{missing} of the {win['days']} day(s) in the window hold no stored row at all.")
    if int(data.get("orphans") or 0):
        named = "; ".join(
            f"{row['metric']} for {row['item_id'] or row['brief_id']} on {row['day']}"
            for row in data.get("orphan_examples") or []
        )
        more = " and more" if int(data["orphans"]) > LIST_EXAMPLES else ""
        out.append(
            f"{data['orphans']} row(s) name a piece this database does not have, so they are excluded"
            f" from every section: {named}{more}."
        )
    if int(data.get("unattributed") or 0):
        out.append(
            f"{data['unattributed']} row(s) name no piece at all — a site total, or an address this"
            f" database has no article for ({data.get('urls', 0)} distinct address(es) are named in"
            " the window). They are kept and they belong to no section here."
        )
    if not str(pick.get("metric") or ""):
        out.append(str(pick.get("why") or ""))
    return out


def _next_steps(data: Mapping[str, Any], pick: Mapping[str, Any], win: Mapping[str, Any]) -> list[str]:
    """What would make the next report able to say something.

    A command line prints only when the script really exists on this machine, which is the rule
    :mod:`lexbrief.analytics.sources` follows for its own suggestions: a step the owner cannot run is
    worse than no step, because it reads as one already done.
    """
    out: list[str] = []
    runner = _PROJECT_ROOT / "scripts" / "analytics.cmd"
    run = f'"{runner}"' if runner.exists() else ""
    rows = int(data.get("rows") or 0)
    if rows == 0:
        out.append(
            "This window holds no observation, so there is nothing to report on yet."
            + (
                f" Either {run} import --file <export.csv> for a file you downloaded from a"
                " platform, or a platform's own answer through its API. Figures typed from memory are"
                " accepted and stored as unverified, which means they can be listed but never"
                " recommend anything."
                if run
                else " A platform export, or figures written down by hand, are the two ways this"
                " build learns what happened; neither route is installed as a command on this machine"
                " yet, so the report stays silent until one is."
            )
        )
        return out
    if not int(data.get("attributed") or 0):
        out.append(
            f"{rows} row(s) exist and not one of them can be attached to a stored piece, so the"
            " report has nothing to group. A search export is matched by page URL against stored"
            " slugs; the addresses named above are the ones that did not match, and the fix is either"
            " a stored piece for them or a window that contains the ones they belong to."
        )
        return out
    if not str(pick.get("metric") or ""):
        out.append(
            str(pick.get("why") or "")
            + (
                f" — {run} search-console --collect, or {run} import --file <export.csv>, would bring"
                " in rows the platform stated and let these sections rank again."
                if run
                else " — rows stated by a platform are what would let these sections rank."
            )
        )
    if int(data.get("days") or 0) < MINIMUM_UNITS:
        wider = (
            f" reaches more rows: {run} report --kind weekly."
            if run
            else " reaches more rows."
        )
        out.append(
            f"Only {data.get('days')} day(s) are measured inside a {win['days']}-day window, so most"
            " of what follows is a sample-size gate rather than an editorial finding. A wider window"
            + wider
        )
    return out


def headline(report: Mapping[str, Any]) -> str:
    """One line that survives being read out of context, including what it refused."""
    data = report.get("sample") or {}
    win = report.get("window") or {}
    pick = report.get("primary") or {}
    said = len(report.get("recommendations") or [])
    held = len(report.get("withheld") or [])
    line = (
        f"{report.get('kind', '')} {win.get('label', '')}: {data.get('rows', 0)} stored row(s),"
        f" {data.get('attributed', 0)} attachable to {data.get('pieces', 0)} piece(s)"
    )
    if str(pick.get("metric") or ""):
        line += f", ranked on {pick['metric']} ({pick.get('rows', 0)} row(s))"
    else:
        line += ", nothing rankable"
    return line + f"; {said} recommendation(s), {held} withheld with their reasons"


# ---------------------------------------------------------------------------------------- printing


def _num(value: object, unit: str) -> str:
    """A figure with its unit honoured: counts as counts, ratios as percentages, ranks to a decimal."""
    number = float(value or 0.0)
    if unit == "ratio":
        return f"{number * 100:.2f}%"
    if unit == "rank":
        return f"{number:.1f}"
    if unit in ("minutes", "seconds"):
        return f"{number:,.1f} {unit}"
    return f"{number:,.0f}"


def _sources(entry: Mapping[str, Any]) -> str:
    names = [str(name) for name in (entry.get("sources") or [])]
    if not names:
        return "no source recorded"
    text = "/".join(names)
    stated = [name for name in names if name in PLATFORM_STATED]
    if not stated:
        return f"{text} — none of them checked against a dashboard"
    if len(stated) < len(names):
        return f"{text} — some of these rows are hand-typed and unverified"
    return text


def _sentence(text: object) -> str:
    """A stored reason, capitalised, so it can end a sentence as well as follow a colon."""
    body = str(text or "").strip()
    return body[:1].upper() + body[1:] if body else body


def _entry_line(entry: Mapping[str, Any], section: Mapping[str, Any]) -> str:
    """One ranked thing, with the four numbers a reader needs to argue with it: the value, the rows,
    the pieces or days behind it, and where those rows came from.

    The derived rate prints its own numerator and denominator, because "derived here" is only an
    honest label if the reader can redo the division.
    """
    unit = str(section.get("unit") or "")
    metric = str(entry.get("metric") or "")
    bits = [
        f"{_num(entry.get('value'), unit)} {metric}",
        f"{entry.get('n')} row(s) over {entry.get('days')} day(s)",
    ]
    if str(section.get("value_field") or "") == "mean":
        if float(entry.get("low") or 0.0) == float(entry.get("high") or 0.0):
            bits.append(
                f"the same {_num(entry.get('low'), unit)} on every one of those {entry.get('days')}"
                " day(s)"
            )
        else:
            bits.append(
                f"from {_num(entry.get('low'), unit)} on {entry.get('first_day')} to"
                f" {_num(entry.get('high'), unit)} on {entry.get('last_day')}"
            )
    if str(section.get("unit_field") or "") == "pieces":
        pieces = f"{entry.get('pieces')} piece(s)"
        extra = int(entry.get("unpublished_pieces") or 0)
        if extra:
            pieces += f", {extra} of which has not gone out"
        bits.append(pieces)
    else:
        states = [lifecycle.label(str(state)) for state in entry.get("states") or []]
        bits.append(f"stored state: {' or '.join(states) or 'unstated'}")
    if entry.get("title_tag"):
        bits.append(f"stored title tag: “{entry['title_tag']}”")
    if int(entry.get("idle_days") or 0):
        bits.append(
            f"nothing measured for it in the last {entry['idle_days']} day(s) of the window, so this"
            " is its history rather than its present"
        )
    derived = entry.get("derived") or {}
    if derived.get("ctr") is not None and metric != "ctr":
        bits.append(
            f"derived click-through {_num(derived['ctr'], 'ratio')} from"
            f" {derived.get('clicks'):,.0f} clicks over {derived.get('impressions'):,.0f}"
            " impressions — divided here, not stated by a platform"
        )
    bits.append(f"sources: {_sources(entry)}")
    return f"**{entry.get('label')}** — " + "; ".join(bits) + "."


def _lines(report: Mapping[str, Any]) -> list[str]:
    """The section bodies, shared by the Markdown file and the terminal so they cannot drift apart."""
    out: list[str] = []
    for name in SECTION_ORDER:
        section = (report.get("sections") or {}).get(name)
        if not section:
            continue
        out.append("")
        out.append(f"## {section.get('title', name)}")
        out.append("")
        out.append(f"_{section.get('meaning', '')}_")
        out.append("")
        if section.get("empty_reason"):
            out.append(f"Nothing to rank. {_sentence(section['empty_reason'])}")
            continue
        out.append(
            f"Ranked on **{section.get('metric')}** ({section.get('unit')},"
            f" {section.get('better_meaning')}), {section.get('how')}."
        )
        out.append("")
        out.append(
            f"{section.get('considered', 0)} considered,"
            f" {len(section.get('entries') or [])} shown,"
            f" {len(section.get('withheld') or [])} withheld — each one's reason is under the list."
        )
        note = str(section.get("basis_note") or "")
        if str(section.get("basis") or "") == "queries" or "left out" in note:
            out.append("")
            out.append(f"> {note}")
        entries = section.get("entries") or []
        out.append("")
        if not entries:
            out.append(
                "Every candidate here was withheld, so this section makes no recommendation. What it"
                " found and refused is below."
            )
        for entry in entries:
            out.append(f"{entry.get('rank')}. {_entry_line(entry, section)}")
        withheld = section.get("withheld") or []
        if withheld:
            out.append("")
            out.append("Withheld:")
            out.append("")
            field = str(section.get("value_field") or "sum")
            word = "in total" if field == "sum" else "on average"
            unit = str(section.get("unit") or "")
            metric = str(section.get("metric") or "")
            for entry in withheld:
                # The figure printed is the one the section ranks on. Printing a *sum* beside a mean
                # section would add up positions, and a summed rank is not a quantity anything means.
                out.append(
                    f"- **{entry.get('label')}** ({entry.get('n')} row(s),"
                    f" {_num(entry.get(field), unit)} {metric} {word},"
                    f" {entry.get('pieces')} piece(s) on {entry.get('days')} day(s)) —"
                    f" {entry.get('reason')}"
                )
        unmeasured = section.get("unmeasured") or []
        if unmeasured:
            out.append("")
            out.append(
                "Published here but measured not at all in this window, so this section says nothing"
                f" about them either way: {', '.join(str(name) for name in unmeasured)}."
            )
    return out


def render(report: Mapping[str, Any]) -> list[str]:
    """Plain text for a terminal: the same facts as the file, without the Markdown syntax."""
    win = report.get("window") or {}
    out = [
        str(report.get("headline", "")),
        f"Window {win.get('start')} to {win.get('end')} ({win.get('days')} day(s)),"
        f" minimum n = {report.get('minimum_n')}. Built {report.get('generated_at')}.",
    ]
    for name in SECTION_ORDER:
        section = (report.get("sections") or {}).get(name)
        if not section:
            continue
        out.append("")
        out.append(f"{section.get('title', name)}")
        if section.get("empty_reason"):
            out.append(f"  nothing to rank: {section['empty_reason']}")
            continue
        for entry in section.get("entries") or []:
            behind = (
                f"{entry.get('pieces')} piece(s)"
                if str(section.get("unit_field") or "") == "pieces"
                else f"{entry.get('days')} measured day(s)"
            )
            out.append(
                f"  {entry.get('rank')}. {entry.get('label')} —"
                f" {_num(entry.get('value'), section.get('unit', ''))} {entry.get('metric')}"
                f" over n={entry.get('n')} rows, {behind}, {_sources(entry)}"
            )
        for entry in section.get("withheld") or []:
            out.append(
                f"  withheld: {entry.get('label')} (n={entry.get('n')},"
                f" {entry.get('pieces')} piece(s) on {entry.get('days')} day(s)) —"
                f" {entry.get('reason')}"
            )
        for other in section.get("unmeasured") or []:
            out.append(f"  not measured at all: {other}")
    if report.get("notes"):
        out.append("")
        out.append("What this window did not hold")
        out.extend(f"  - {line}" for line in report["notes"])
    if report.get("next_steps"):
        out.append("")
        out.append("To make the next report able to answer")
        out.extend(f"  → {line}" for line in report["next_steps"])
    return out


def markdown(report: Mapping[str, Any]) -> str:
    """The file that goes under ``data/reports/analytics``."""
    win = report.get("window") or {}
    data = report.get("sample") or {}
    pick = report.get("primary") or {}
    metrics = ", ".join(
        f"{name} {count}" for name, count in (data.get("metrics") or {}).items()
    ) or "none"
    provenance = ", ".join(
        f"{name} {count}" for name, count in (data.get("sources") or {}).items()
    ) or "none"
    # "manual" is the tag a reader can mistake for "the platform said so", and it is the one the
    # provenance gate refuses on, so the header defines it rather than leaving the word to be guessed.
    if int((data.get("sources") or {}).get("manual") or 0):
        provenance += f" — manual means {store.SOURCE_MEANING['manual']}"
    out = [
        f"# LexBrief {report.get('kind', '')} report — {win.get('label', '')}",
        "",
        f"Generated {report.get('generated_at')} from stored observations only: no model call, no"
        " request, ₹0.",
        "",
        f"**{report.get('headline', '')}**",
        "",
        f"- Rows in the window: {data.get('rows', 0)} — {data.get('attributed', 0)} attachable to a"
        f" piece, {data.get('orphans', 0)} naming a piece that is gone, {data.get('unattributed', 0)}"
        " naming no piece",
        f"- Pieces measured: {data.get('pieces', 0)} across {data.get('domains', 0)} topic(s) and"
        f" {data.get('formats', 0)} format(s), on {data.get('days', 0)} distinct day(s)"
        f" ({data.get('first_day') or '—'} to {data.get('last_day') or '—'})",
        f"- Metrics present: {metrics}",
        f"- Provenance: {provenance}",
        f"- Ranking metric: **{pick.get('metric') or 'none'}** — {pick.get('why', '')}",
        f"- Gate: an entry needs at least n = {report.get('minimum_n')} stored rows, at least"
        f" {MINIMUM_UNITS} of the thing compared behind it, and at least one row a platform stated.",
    ]
    out.extend(_lines(report))
    if report.get("notes"):
        out.append("")
        out.append("## What this window did not hold")
        out.append("")
        out.extend(f"- {line}" for line in report["notes"])
    if report.get("next_steps"):
        out.append("")
        out.append("## To make the next report able to answer")
        out.append("")
        out.extend(f"- {line}" for line in report["next_steps"])
    out.append("")
    out.append("## How to read this")
    out.append("")
    out.append(
        "A recommendation appears only with its row count beside it, and a withheld candidate prints"
        " with the reason it was withheld. `manual` in a source list means a person wrote the figure"
        " down and nobody checked it against a dashboard, which is why a section built only on manual"
        " rows recommends nothing; `api` and `imported` both mean the platform's own number, one read"
        " live and one read out of a file the owner exported."
    )
    out.append("")
    out.append(
        "Written by `lexbrief.analytics.reports`. Re-running it for the same window replaces this file"
        " and the `analytics_reports` row rather than adding a second copy, so a window has one current"
        " wording and no archive of superseded ones."
    )
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------------------ storing


def report_id(report: Mapping[str, Any]) -> str:
    """Stable per ``(kind, window, gate)``, so a re-run is an update rather than a duplicate."""
    win = report.get("window") or {}
    return deterministic_id(
        "rpt",
        str(report.get("kind") or win.get("kind") or ""),
        str(win.get("start") or ""),
        str(win.get("end") or ""),
        int(report.get("minimum_n") or 0),
    )


def path_for(settings: Any, report: Mapping[str, Any]) -> Path:
    """Where this window's Markdown lives — one path per window, so a re-run replaces it."""
    win = report.get("window") or {}
    root = Path(str(getattr(settings, "reports_root", "") or "data/reports")) / REPORTS_DIRNAME
    start, end = str(win.get("start") or ""), str(win.get("end") or "")
    span = start if start == end else f"{start}_{end}"
    return (root / f"{report.get('kind', 'daily')}-{span}.md").resolve()


def write(settings: Any, report: Mapping[str, Any], *, path: Path | str = "") -> Path:
    """Write the Markdown and return its path, which :func:`record` files with the row."""
    target = Path(str(path)) if path else path_for(settings, report)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(markdown(report), encoding="utf-8")
    return target


def record(
    conn: sqlite3.Connection,
    report: Mapping[str, Any],
    *,
    path: str = "",
    actor: str = "",
) -> dict[str, Any]:
    """File the report in ``analytics_reports``: the window, the sample, and what was withheld.

    The row is the machine-readable half, and it is why :mod:`lexbrief.analytics.learning` can ask
    "what did the last four weekly reports find?" without re-deriving it from Markdown. The file is not
    duplicated as JSON next to it, because two copies of one report drift and the second always loses.
    """
    ident = report_id(report)
    win = report.get("window") or {}
    payload = {
        "headline": str(report.get("headline") or ""),
        "sample": {key: value for key, value in (report.get("sample") or {}).items()},
        "primary": report.get("primary"),
        "basis": report.get("basis"),
        "generated_at": str(report.get("generated_at") or ""),
        "recommendations": report.get("recommendations") or [],
        "counts": {
            name: {
                "considered": int((section or {}).get("considered") or 0),
                "shown": len((section or {}).get("entries") or []),
                "withheld": len((section or {}).get("withheld") or []),
                "metric": str((section or {}).get("metric") or ""),
                "basis": str((section or {}).get("basis") or ""),
            }
            for name, section in (report.get("sections") or {}).items()
        },
    }
    before = conn.execute(
        "SELECT report_id FROM analytics_reports WHERE report_id = ?", (ident,)
    ).fetchone()
    conn.execute(
        """
        INSERT INTO analytics_reports
            (report_id, kind, window_start, window_end, minimum_n, sample_json, withheld_json,
             path, summary, actor, created_at, cost_inr)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        ON CONFLICT(report_id) DO UPDATE SET
            sample_json = excluded.sample_json,
            withheld_json = excluded.withheld_json,
            path = excluded.path,
            summary = excluded.summary,
            actor = CASE WHEN excluded.actor <> '' THEN excluded.actor
                         ELSE analytics_reports.actor END,
            created_at = excluded.created_at
        """,
        (
            ident,
            str(report.get("kind") or win.get("kind") or "daily"),
            str(win.get("start") or ""),
            str(win.get("end") or ""),
            int(report.get("minimum_n") or 0),
            json.dumps(payload, ensure_ascii=False, default=str),
            json.dumps(report.get("withheld") or [], ensure_ascii=False, default=str),
            str(path or ""),
            str(report.get("headline") or "")[:500],
            str(actor or ""),
            str(report.get("generated_at") or utc_now()),
        ),
    )
    conn.commit()
    report["report_id"] = ident
    return {"report_id": ident, "replaced": before is not None}


def generate(
    conn: sqlite3.Connection,
    settings: Any,
    *,
    kind: str = "daily",
    day: str = "",
    day_from: str = "",
    day_to: str = "",
    minimum_n: int = DEFAULT_MINIMUM_N,
    today: str = "",
    sections: Iterable[str] = (),
    actor: str = "",
    path: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Build, write and file one report — the only function here that touches the disk or the database.

    ``dry_run`` builds everything, including the Markdown it would have written, and writes nothing,
    which is how the CLI shows an owner a report before it becomes history.
    """
    report = build(
        conn,
        kind=kind,
        day=day,
        day_from=day_from,
        day_to=day_to,
        minimum_n=minimum_n,
        today=today,
        sections=sections,
    )
    target = Path(str(path)) if path else path_for(settings, report)
    if dry_run:
        return {
            "report": report,
            "path": str(target),
            "written": False,
            "record": None,
            "markdown": markdown(report),
        }
    written = write(settings, report, path=target)
    return {
        "report": report,
        "path": str(written),
        "written": True,
        "record": record(conn, report, path=str(written), actor=actor),
    }


def list_reports(
    conn: sqlite3.Connection,
    *,
    kind: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Filed reports, newest first, with the JSON halves decoded."""
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        if kind not in KINDS:
            raise ReportError(
                f"unknown report kind {kind!r}; this build writes {' or '.join(KINDS)}",
                kind="bad_kind",
            )
        clauses.append("kind = ?")
        params.append(kind)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM analytics_reports {where} ORDER BY created_at DESC, report_id LIMIT ?",
        (*params, max(1, int(limit))),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for key, column, fallback in (
            ("payload", "sample_json", {}),
            ("withheld", "withheld_json", []),
        ):
            text = str(item.get(column) or "")
            try:
                item[key] = json.loads(text) if text else fallback
            except json.JSONDecodeError:
                item[key] = fallback
        if not isinstance(item["payload"], dict):
            item["payload"] = {}
        if not isinstance(item["withheld"], list):
            item["withheld"] = []
        item["rows"] = int((item["payload"].get("sample") or {}).get("rows") or 0)
        item["recommendations"] = len(item["payload"].get("recommendations") or [])
        item["withheld_count"] = len(item["withheld"])
        out.append(item)
    return out


def latest(conn: sqlite3.Connection, *, kind: str = "") -> dict[str, Any]:
    """The newest filed report of a kind, or ``{"found": False}`` saying which kind was asked for."""
    rows = list_reports(conn, kind=kind, limit=1)
    if not rows:
        return {
            "found": False,
            "kind": kind or "any",
            "why": (
                f"no {kind} report has been filed on this machine"
                if kind
                else "no analytics report has been filed on this machine yet"
            ),
        }
    return {"found": True, **rows[0]}


def build(
    conn: sqlite3.Connection,
    *,
    kind: str = "daily",
    day: str = "",
    day_from: str = "",
    day_to: str = "",
    minimum_n: int = DEFAULT_MINIMUM_N,
    today: str = "",
    sections: Iterable[str] = (),
) -> dict[str, Any]:
    """The report for one window: what it holds, what it ranked, and what it refused and why.

    Read-only — it writes nothing — so a report can be built as often as the owner likes, and the panel
    can build one on demand without taking a lock or making a backup.
    """
    win = window(kind, day=day, day_from=day_from, day_to=day_to, today=today)
    wanted = [str(name).strip().lower() for name in sections if str(name).strip()]
    wanted = wanted or list(SECTION_ORDER)
    for name in wanted:
        if name not in SECTION_ORDER:
            raise ReportError(
                f"unknown section {name!r}; this build has {' '.join(SECTION_ORDER)}",
                kind="bad_section",
            )
    data = sample(conn, win)
    pick = primary(data)
    metric = str(pick.get("metric") or "")
    if metric:
        basis, pool, basis_note = _basis(data.get("attributed_rows") or [], metric)
    else:
        basis, pool, basis_note = "none", [], str(pick.get("why") or "")
    arguments = {
        "metric": metric,
        "minimum_n": max(1, int(minimum_n)),
        "pool": pool,
        "basis": basis,
        "basis_note": basis_note,
    }
    built: dict[str, Any] = {}
    if not metric:
        reason = str(pick.get("refusal") or pick.get("why") or "")
        for name in wanted:
            built[name] = _blank(name, reason) if name != "refresh" else refresh(
                conn, data, minimum_n=max(1, int(minimum_n))
            )
    else:
        if "topics" in wanted:
            built["topics"] = topics(data, **arguments)
        if "formats" in wanted:
            built["formats"] = formats(data, **arguments)
        if "underperformers" in wanted:
            built["underperformers"] = underperformers(data, **arguments)
        if "refresh" in wanted:
            built["refresh"] = refresh(conn, data, minimum_n=max(1, int(minimum_n)))
    report: dict[str, Any] = {
        "kind": win["kind"],
        "window": win,
        "minimum_n": max(1, int(minimum_n)),
        "generated_at": utc_now(),
        "sample": {key: value for key, value in data.items() if key != "attributed_rows"},
        "primary": pick,
        "basis": basis,
        "basis_note": basis_note,
        "sections": built,
        "withheld": _withheld(built),
        "notes": _notes(data, pick, win),
        "next_steps": _next_steps(data, pick, win),
    }
    report["recommendations"] = _recommendations(built)
    report["headline"] = headline(report)
    return report
