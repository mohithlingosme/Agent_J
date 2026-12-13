"""Which publishers this machine has actually heard from — read out of the records it left behind.

"is mint broken?" is a question with three possible answers, and only one of them is useful. A probe
fired at the moment of asking tells you about that minute and costs a request the crawl did not
plan; "it looks fine" from a config file tells you nothing at all. What actually happened is already
on disk: every crawl writes a report under ``data/reports/scraper/``, every source leaves
``articles.json`` and ``failed.json`` under ``data/raw/<name>/``, and every article that survived
into the database is a row in ``articles``. This module reads those three and says what they say.

Three rules hold it together, and a fourth keeps the numbers honest about themselves.

* **No socket is opened here.** That is not a style choice: a health check that can fail on the
  network would report its own failure as the source's, and a 2-core laptop with one crawl at a time
  must not have its morning panel load the feeds it is meant to be reporting on. Asking about health
  is a read of history.
* **A source nobody has crawled is *unobserved*, not healthy.** The registry is the list of things
  this build *could* crawl; ``source_health`` rows are the list of things it *did*. Anything in the
  first set and not evidenced in the second is printed as never observed, with the command that
  would change that.
* **Every state names the evidence that decided it.** :data:`STATE_MEANING` gives the words, and
  each row carries the report file, the raw file and the database count it was derived from, so a
  reader who distrusts the verdict can go and look.
* **A count never outruns the window it was read from.** Only :data:`REPORTS_READ` reports are
  parsed, so a failure streak that fills the window is printed as ``12+``: at least that many,
  possibly more, and the reader is told which of those it is being shown.

The stored rows go into ``source_health``, a table the schema has carried since Phase 0 and which
nothing wrote to until now: ``items`` is how many articles that source has on disk, ``new_items``
what the deciding attempt stored, ``failures`` how many URLs it could not fetch, and
``http_status`` the code from the newest failure that had one — ``0`` when none did, because
"unknown" and "answered 0" must not be the same number.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from lexbrief.analytics.store import AnalyticsError
from lexbrief.storage.repo import utc_now

#: The words this module can print. Kept short because they are a column, not a paragraph.
STATES: tuple[str, ...] = (
    "ok",
    "partial",
    "empty",
    "failing",
    "stale",
    "unobserved",
)

#: Printed verbatim wherever a state appears, so the panel and the CLI cannot drift apart.
STATE_MEANING: dict[str, str] = {
    "ok": "the last recorded attempt stored articles and lost no URL it tried",
    "partial": "the last recorded attempt stored some and could not fetch others",
    "empty": "the last recorded attempt finished cleanly and found nothing new",
    "failing": "the last recorded attempt stored nothing and named a reason",
    "stale": "nothing has been recorded about this source for longer than the staleness window",
    "unobserved": "no crawl of this source has left a record on this machine",
}

#: What a reader looking for trouble wants at the top of the list. Not a judgement about the source:
#: an ordering, so ``status`` and the reports print the same table without each deciding its own.
SEVERITY: tuple[str, ...] = ("failing", "partial", "stale", "unobserved", "empty", "ok")

#: How far back "stale" reaches, in days. One crawl cycle a fortnight is the least a source can do
#: and still be called live; past that the honest word is that nobody has looked.
DEFAULT_STALE_DAYS = 14

#: Scraper reports read before deciding. Enough to show a streak, few enough to stay instant.
REPORTS_READ = 12

#: A raw file larger than this is not counted article by article for a status line.
MAX_SCAN_BYTES = 24 * 1024 * 1024

#: The only two shapes a failure reason takes when the transport named a code (see
#: ``lexbrief/scraper/http.py``, which raises ``FetchError(url, f"HTTP {status}")``).
_STATUS_RE = re.compile(r"(?:\bHTTP\b|\bstatus\b|\bcode\b)\D{0,3}(\d{3})", re.IGNORECASE)

_REPORTS_DIRNAME = "scraper"


# ---------------------------------------------------------------------------------- the source list


def registry() -> dict[str, dict[str, Any]]:
    """The sources this build *can* crawl, straight from the registry it crawls with.

    Read as a plain mapping rather than as ``SourceSpec`` objects so a renderer cannot reach into an
    engine's selectors by accident, and so a caller without the scraper installed still gets a
    refusal instead of an empty answer.
    """
    try:
        from lexbrief.scraper import registry as scraper_registry
    except ImportError as exc:  # pragma: no cover - the registry is stdlib-only
        raise AnalyticsError(
            f"the publisher registry is unavailable ({exc}); source health has no list to check",
            kind="no_registry",
        ) from exc
    out: dict[str, dict[str, Any]] = {}
    for name, spec in scraper_registry.SOURCES.items():
        out[str(name)] = {
            "source": str(name),
            "display_name": str(getattr(spec, "display_name", name)),
            "domain": str(getattr(spec, "domain", "")),
            "kind": str(getattr(spec, "kind", "")),
            "base_url": str(getattr(spec, "base_url", "")),
        }
    return out


def source_names() -> tuple[str, ...]:
    return tuple(registry())


# -------------------------------------------------------------------------------------- the evidence


def _stamp(value: object) -> str:
    text = str(value or "").strip().replace("Z", "+00:00")
    return text[:19] if text else ""


def _parse(text: str) -> datetime | None:
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


def _iso(moment: datetime | None) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00") if moment else ""


def _days_between(newer: str, older: str) -> float:
    left, right = _parse(newer), _parse(older)
    if left is None or right is None:
        return -1.0
    return (left - right).total_seconds() / 86400.0


def _status_from_reason(reason: object) -> int:
    """The HTTP code inside a failure reason, or ``0`` when the reason never named one.

    Deliberately narrow: the transport writes ``HTTP 503``, so that is read. Anything else returns
    zero, which the renderers print as ``—`` rather than as a status the platform never sent.
    """
    match = _STATUS_RE.search(str(reason or ""))
    if not match:
        return 0
    try:
        code = int(match.group(1))
    except ValueError:
        return 0
    return code if 100 <= code <= 599 else 0


def _read_json(path: Path) -> Any:
    """Parse one JSON file, or hand back ``None`` for anything that is not readable JSON.

    A crawl report that could not be written completely is a fact about the disk, not a crash: the
    health of a source must not depend on a file being well-formed.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size > MAX_SCAN_BYTES:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _mtime(path: Path) -> str:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return ""
    return _iso(datetime.fromtimestamp(stamp, tz=timezone.utc))


def report_history(reports_root: Path | str, *, limit: int | None = None) -> dict[str, Any]:
    """The last few crawl reports, newest first, keyed by source name.

    Returns ``{"entries": {name: [attempt, ...]}, "files": [...], "unreadable": [...],
    "truncated": bool}``. An attempt is the report's own entry for that source — status, stored
    count, failure list — never something inferred afterwards. ``truncated`` says the directory held
    more reports than the window read, which is what turns a streak that fills the window into a
    minimum rather than a count.
    """
    root = Path(reports_root) / _REPORTS_DIRNAME
    cap = REPORTS_READ if limit is None else max(0, int(limit))
    truncated = False
    try:
        found = sorted(
            (item for item in root.glob("*.json") if item.is_file()),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        truncated = len(found) > cap
        candidates = found[:cap]
    except OSError:
        candidates = []

    entries: dict[str, list[dict[str, Any]]] = {}
    files: list[str] = []
    unreadable: list[str] = []
    for path in candidates:
        payload = _read_json(path)
        if not isinstance(payload, dict) or not isinstance(payload.get("sources"), list):
            unreadable.append(str(path))
            continue
        files.append(str(path))
        finished = _stamp(payload.get("finished_at") or payload.get("started_at"))
        run_id = str(payload.get("run_id") or path.stem)
        for row in payload["sources"]:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "").strip().lower()
            if not name:
                continue
            entries.setdefault(name, []).append(
                {
                    "run_id": run_id,
                    "report_file": str(path),
                    "at": finished or _mtime(path),
                    "status": str(row.get("status") or "").strip().lower(),
                    "engine": str(row.get("engine") or ""),
                    "discovered": int(row.get("discovered") or 0),
                    "attempted": int(row.get("attempted") or 0),
                    "stored": int(row.get("stored") or 0),
                    "merged_total": int(row.get("merged_total") or 0),
                    "failures": len(list(row.get("failures") or [])),
                    "failure_reasons": [
                        str(item.get("reason") or "")
                        for item in list(row.get("failures") or [])[:3]
                        if isinstance(item, dict)
                    ],
                }
            )
    return {"entries": entries, "files": files, "unreadable": unreadable, "truncated": truncated}


def _oversize(path: Path) -> bool:
    """Whether a file is too big to parse for a status line, said as itself rather than as corrupt."""
    try:
        return path.stat().st_size > MAX_SCAN_BYTES
    except OSError:
        return False


def raw_evidence(raw_root: Path | str, source: str) -> dict[str, Any]:
    """What the two files a source leaves behind say, with every gap in reading them named.

    ``articles.json`` is the crawl's own output and may legitimately hold more than the database
    (duplicates, rejects, articles stored before the schema existed), so it is reported as itself
    rather than reconciled against ``articles``.
    """
    from lexbrief.scraper import raw_store

    name = str(source or "").strip().lower()
    articles_path, failed_path = raw_store.source_files(Path(raw_root), name)
    limit = MAX_SCAN_BYTES // 1048576
    out: dict[str, Any] = {
        "articles_file": str(articles_path),
        "failed_file": str(failed_path),
        "articles_on_disk": -1,
        "articles_mtime": _mtime(articles_path),
        "newest_article_date": "",
        "failed_total": -1,
        "failed_mtime": _mtime(failed_path),
        "last_failure": {},
        "gaps": [],
    }
    if _oversize(articles_path):
        out["gaps"].append(f"{articles_path} is past the {limit} MB scan limit")
    elif articles_path.exists():
        payload = _read_json(articles_path)
        if isinstance(payload, list):
            out["articles_on_disk"] = len(payload)
            dates = [
                _stamp(item.get("published_at") or item.get("date"))
                for item in payload
                if isinstance(item, dict)
            ]
            dates = [value for value in dates if value]
            out["newest_article_date"] = max(dates) if dates else ""
        elif isinstance(payload, dict) and isinstance(payload.get("articles"), list):
            out["articles_on_disk"] = len(payload["articles"])
        else:
            out["gaps"].append(f"{articles_path} is not a readable article list")
    if _oversize(failed_path):
        out["gaps"].append(f"{failed_path} is past the {limit} MB scan limit")
    elif failed_path.exists():
        payload = _read_json(failed_path)
        if isinstance(payload, list):
            out["failed_total"] = len(payload)
            if payload and isinstance(payload[-1], dict):
                last = payload[-1]
                reason = str(last.get("reason") or "")
                out["last_failure"] = {
                    "stage": str(last.get("stage") or ""),
                    "url": str(last.get("url") or "")[:300],
                    "reason": reason[:300],
                    "http_status": _status_from_reason(reason),
                }
        else:
            out["gaps"].append(f"{failed_path} is not a readable failure list")
    if not articles_path.exists() and not failed_path.exists():
        out["gaps"].append(f"{articles_path.parent} holds no files for this source")
    return out


def database_evidence(conn: sqlite3.Connection, source: str) -> dict[str, Any]:
    """Rows this database kept from one source, counted rather than estimated.

    ``articles.source`` is what the crawler stamped when it fetched the URL, so this is a record of
    what arrived — not an opinion about whether the feed is up today.
    """
    row = conn.execute(
        """
        SELECT COUNT(*) AS n, MAX(ingested_at) AS last_ingested,
               MAX(published_at) AS last_published
          FROM articles WHERE lower(source) = lower(?)
        """,
        (str(source or ""),),
    ).fetchone()
    total = int((row[0] if row else 0) or 0)
    briefs = conn.execute(
        """
        SELECT COUNT(*) FROM briefs b
          JOIN event_sources es ON es.event_id = b.event_id
         WHERE lower(es.source) = lower(?)
        """,
        (str(source or ""),),
    ).fetchone()
    return {
        "db_rows": total,
        "db_last_ingested": _stamp(row[1] if row else ""),
        "db_last_published": _stamp(row[2] if row else "")[:10],
        "db_briefs": int((briefs[0] if briefs else 0) or 0),
    }


def last_crawl_run(conn: sqlite3.Connection, settings: Any = None) -> dict[str, Any]:
    """The newest recorded run that crawled, for the "when did we last look" line.

    A journalist run's ``stats_json`` holds its stage statuses, and ``scrape`` is one of them; the
    matching report under ``data/reports/journalist/`` holds what that stage counted, including the
    names of the sources that stored nothing. Nothing here invents a crawl that was not recorded, so
    an empty ``runs`` table reads as "no run has been recorded".
    """
    for row in conn.execute(
        "SELECT run_id, command, started_at, finished_at, status, stats_json, error"
        " FROM runs ORDER BY started_at DESC LIMIT 40"
    ).fetchall():
        stats = _loads(row[5]) or {}
        stages = stats.get("stages") if isinstance(stats, dict) else None
        if not isinstance(stages, Mapping):
            continue
        names = [key for key in ("scrape", "crawl", "collect") if key in stages]
        if not names:
            continue
        run_id = str(row[0])
        out = {
            "run_id": run_id,
            "command": str(row[1]),
            "started_at": _stamp(row[2]),
            "finished_at": _stamp(row[3]),
            "status": str(row[4]),
            "crawl_stage": str(names[0]),
            "crawl_status": str(stages.get(names[0]) or ""),
            "error": str(row[6] or "")[:300],
            "sources": 0,
            "stored": 0,
            "failures": 0,
            "failed_sources": [],
            "report_file": "",
        }
        if settings is not None:
            payload = _read_json(Path(settings.reports_root) / "journalist" / f"{run_id}.json")
            stages = payload.get("stages") if isinstance(payload, Mapping) else None
            stage = stages.get(names[0]) if isinstance(stages, Mapping) else None
            if isinstance(stage, Mapping):
                out.update(
                    {
                        "sources": int(stage.get("sources") or 0),
                        "stored": int(stage.get("stored") or 0),
                        "failures": int(stage.get("failures") or 0),
                        "failed_sources": sorted(
                            {str(name).strip().lower() for name in stage.get("failed_sources") or []}
                            - {""}
                        ),
                        "report_file": str(stage.get("report_file") or ""),
                    }
                )
        return out
    return {}


def _loads(text: object) -> Any:
    try:
        return json.loads(str(text or "{}"))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------- the verdict


def _attempts(name: str, history: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = [row for row in list(history.get(name) or []) if isinstance(row, dict)]
    return sorted(rows, key=lambda row: str(row.get("at") or ""), reverse=True)


def _streak(attempts: Iterable[Mapping[str, Any]]) -> int:
    """How many attempts in a row stored nothing and said why.

    Only ``failed`` continues a streak; ``partial`` breaks it, because a source that stored 3 of 12
    URLs is reachable and a report that called that "failing" would hide the one signal that matters.

    A streak can never be longer than the reports that were read, so it is a count of *evidence*,
    not of failures. Callers pass that number through :func:`_streak_text` so a screen says "12+"
    when the window ran out rather than presenting the window as the truth.
    """
    count = 0
    for attempt in attempts:
        if str(attempt.get("status") or "") != "failed":
            break
        count += 1
    return count


def _streak_text(streak: object, capped: object = False) -> str:
    """A streak as an honest number: ``9`` when it is the whole story, ``12+`` when it is a floor."""
    try:
        count = int(streak or 0)
    except (TypeError, ValueError):
        count = 0
    return f"{count}+" if bool(capped) and count else str(count)


def _from_attempt(attempt: Mapping[str, Any]) -> str:
    status = str(attempt.get("status") or "").strip().lower()
    return {
        "ok": "ok",
        "partial": "partial",
        "empty": "empty",
        "failed": "failing",
    }.get(status, "failing" if int(attempt.get("failures") or 0) else "empty")


def _from_files(raw: Mapping[str, Any], db: Mapping[str, Any]) -> str:
    """The state implied by the files alone, for a source crawled before reports existed."""
    failures = int(raw.get("failed_total") or 0)
    stored = int(raw.get("articles_on_disk") or 0)
    if failures < 0:
        failures = 0
    if stored < 0:
        stored = 0
    if stored or int(db.get("db_rows") or 0):
        return "partial" if failures else "ok"
    return "failing" if failures else "unobserved"


def derive(
    conn: sqlite3.Connection,
    settings: Any,
    *,
    stale_days: int = DEFAULT_STALE_DAYS,
    at: str = "",
) -> list[dict[str, Any]]:
    """One health record per registry source, computed from what is already on this machine.

    Read-only: nothing is written, nothing is fetched. ``observe`` is what stores the result.
    """
    moment = _stamp(at) or utc_now()
    window = max(1, int(stale_days))
    sources = registry()
    bundle = report_history(Path(settings.reports_root))
    history_entries = bundle["entries"]
    # A streak is capped by the read window, so say so: 12 failures out of 12 reports read means
    # "at least 12", and a report that printed "12" would be inventing a number it never saw.
    reports_read = len(bundle["files"])
    reports_truncated = bool(bundle["truncated"])
    raw_root = Path(settings.raw_root)
    run = last_crawl_run(conn, settings)
    named_failed = {str(item).strip().lower() for item in run.get("failed_sources") or []}
    out: list[dict[str, Any]] = []

    for name, facts in sources.items():
        attempts = _attempts(name, history_entries)
        latest = attempts[0] if attempts else {}
        streak = _streak(attempts)
        streak_capped = bool(streak) and streak >= reports_read and reports_truncated
        raw = raw_evidence(raw_root, name)
        db = database_evidence(conn, name)
        named_by_run = bool(run) and name in named_failed
        run_stamp = str(run.get("finished_at") or run.get("started_at") or "") if run else ""
        evidence: list[str] = []
        if latest:
            evidence.append(str(latest.get("report_file") or ""))
        if named_by_run:
            target = str(run.get("report_file") or "")
            named = target if target and Path(target).is_file() else f"runs row {run['run_id']}"
            evidence.append(named)
        on_disk = raw.get("articles_on_disk")
        if isinstance(on_disk, int) and on_disk >= 0:
            evidence.append(raw["articles_file"])
        failed_total = raw.get("failed_total")
        if isinstance(failed_total, int) and failed_total >= 0:
            evidence.append(raw["failed_file"])
        if int(db.get("db_rows") or 0):
            evidence.append("articles table")
        evidence = [item for item in evidence if item]

        # A file's mtime is the weakest of the dates: copying a data tree refreshes it. It is used
        # only when nothing the crawler wrote down carries a date, so that a restored backup cannot
        # make a source that stopped answering three months ago read as though it were checked today.
        dated = [
            value
            for value in (
                str(latest.get("at") or ""),
                run_stamp if named_by_run else "",
                str(db.get("db_last_ingested") or ""),
                str(raw.get("newest_article_date") or ""),
            )
            if value
        ]
        if dated:
            newest = max(dated)
        else:
            stamps = [
                str(raw.get("articles_mtime") or ""),
                str(raw.get("failed_mtime") or ""),
            ]
            newest = max([value for value in stamps if value], default="")
        age = max(0.0, _days_between(moment, newest)) if newest else -1.0
        failures = int(latest.get("failures") or raw.get("failed_total") or 0)
        if failures < 0:
            failures = 0
        reason = ""
        status_code = 0
        if latest:
            reason = next(
                (text for text in list(latest.get("failure_reasons") or []) if text), ""
            )
        if not reason and raw.get("last_failure"):
            reason = str(raw["last_failure"].get("reason") or "")
        status_code = _status_from_reason(reason) if reason else 0

        if not evidence:
            state = "unobserved"
            why = "no crawl report, no file under data/raw and no article row names this source"
        elif age < 0:
            state = "unobserved"
            why = "evidence exists but carries no date this build can read"
        elif age > window:
            state = "stale"
            why = f"the newest record is {int(age)} day(s) old, past the {window}-day window"
        elif named_by_run and str(latest.get("at") or "") < run_stamp:
            # The newest thing this machine recorded about the source is a run that says it stored
            # nothing, and no crawler report contradicts it — which is the honest word "failing".
            state = "failing"
            why = (
                f"run {run.get('run_id')} at {run_stamp} names this source among the ones that"
                " stored nothing"
            )
        elif latest:
            state = _from_attempt(latest)
            why = (
                f"report {Path(str(latest.get('report_file') or '?')).name} at "
                f"{latest.get('at') or 'an unrecorded time'}: {latest.get('stored')} stored, "
                f"{latest.get('failures')} failure(s)"
            )
            if state == "failing" and streak >= 2:
                why += (
                    f"; {_streak_text(streak, streak_capped)} attempts in a row"
                    " with nothing stored"
                )
        else:
            state = _from_files(raw, db)
            why = (
                "the files on disk are the only evidence, and they name no fetched article"
                if state == "unobserved"
                else "no crawl report covers this source, so data/raw and the articles table decide"
            )

        if state == "failing" and streak >= 2 and "attempts in a row" not in why:
            # A run that names the source among its failures decides the state, but the streak is
            # still the more useful sentence, and a stored detail has no table footer to add it in.
            why += (
                f"; {_streak_text(streak, streak_capped)} attempts in a row with nothing stored"
            )

        out.append(
            {
                "source": name,
                "display_name": facts["display_name"],
                "domain": facts["domain"],
                "kind": facts["kind"],
                "state": state,
                "state_meaning": STATE_MEANING.get(state, ""),
                "why": why,
                "age_days": int(age) if age >= 0 else -1,
                "newest_evidence": newest,
                "checked_at": moment,
                "attempts": len(attempts),
                "consecutive_failures": streak,
                "streak_capped": streak_capped,
                "streak_text": _streak_text(streak, streak_capped),
                "reports_read": reports_read,
                "attempted_at": str(latest.get("at") or ""),
                "report_run": str(latest.get("run_id") or ""),
                "report_status": str(latest.get("status") or ""),
                "engine": str(latest.get("engine") or ""),
                "discovered": int(latest.get("discovered") or 0),
                "stored": int(latest.get("stored") or 0),
                "failures": failures,
                "failure_reason": reason[:300],
                "http_status": status_code,
                "items": max(0, int(raw.get("articles_on_disk") or 0)),
                "new_items": int(latest.get("stored") or 0),
                "db_rows": int(db.get("db_rows") or 0),
                "db_briefs": int(db.get("db_briefs") or 0),
                "db_last_ingested": db["db_last_ingested"],
                "newest_article_date": raw["newest_article_date"],
                "articles_file": raw["articles_file"],
                "failed_file": raw["failed_file"],
                "gaps": list(raw.get("gaps") or []),
                "evidence": evidence,
                "last_run": run,
            }
        )
    return sorted(out, key=lambda row: (SEVERITY.index(row["state"]), row["source"]))


# ---------------------------------------------------------------------------------------- the ledger


def observe(
    conn: sqlite3.Connection,
    settings: Any,
    *,
    stale_days: int = DEFAULT_STALE_DAYS,
    at: str = "",
) -> dict[str, Any]:
    """Compute the health of every registry source and store one ``source_health`` row each.

    Storing is the point: a table with a row per check is what turns "mint has been failing for a
    fortnight" from a memory into something a report can count. A row that says exactly what the
    previous row said is still written (the check happened, and that is history), but it is not
    counted as a change.
    """
    rows = derive(conn, settings, stale_days=stale_days, at=at)
    moment = rows[0]["checked_at"] if rows else _stamp(at) or utc_now()
    previous = latest(conn)
    changed: list[str] = []
    for row in rows:
        detail = (
            f"{row['why']}; {row['items']} article(s) on disk, {row['db_rows']} in the database"
            + (f"; last failure: {row['failure_reason']}" if row["failure_reason"] else "")
            + (
                f"; the streak reaches back over all {row['reports_read']} report file(s) read, so"
                " it is a minimum"
                if row.get("streak_capped")
                else ""
            )
        )[:2000]
        before = previous.get(row["source"]) or {}
        if str(before.get("status") or "") != row["state"]:
            changed.append(row["source"])
        conn.execute(
            """
            INSERT INTO source_health
                (source, checked_at, status, http_status, items, new_items, failures, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, checked_at) DO UPDATE SET
                status = excluded.status,
                http_status = excluded.http_status,
                items = excluded.items,
                new_items = excluded.new_items,
                failures = excluded.failures,
                detail = excluded.detail
            """,
            (
                row["source"],
                row["checked_at"],
                row["state"],
                row["http_status"],
                row["items"],
                row["new_items"],
                row["failures"],
                detail,
            ),
        )
    conn.commit()
    return {
        "written": len(rows),
        "changed": changed,
        "at": moment,
        "rows": rows,
        "summary": tally(rows),
        "stale_days": max(1, int(stale_days)),
    }


def tally(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts per state, always including the states whose count is zero."""
    out: dict[str, Any] = {state: 0 for state in STATES}
    attempts = 0
    streaks: list[tuple[str, str]] = []
    for row in rows:
        state = str(row.get("state") or "")
        if state in out:
            out[state] += 1
        attempts += int(row.get("attempts") or 0)
        streak = int(row.get("consecutive_failures") or 0)
        if streak:
            named = str(row.get("source") or "")
            streaks.append((named, _streak_text(streak, row.get("streak_capped"))))
    out["sources"] = sum(count for state, count in out.items() if state in STATES)
    out["recorded_attempts"] = attempts
    # Sorted by the digits, not the printed text: "12+" is a longer run than "9", even though "12"
    # reads smaller than "9" to a string comparison.
    out["worst_streak"] = sorted(
        streaks, key=lambda item: (-int(str(item[1]).rstrip("+")), item[0])
    )[:3]
    return out


def history(conn: sqlite3.Connection, source: str = "", *, limit: int = 20) -> list[dict[str, Any]]:
    """Stored checks, newest first — the only place a streak becomes visible without a report."""
    clauses: list[str] = []
    params: list[Any] = []
    if source:
        clauses.append("lower(source) = lower(?)")
        params.append(str(source).strip())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM source_health {where} ORDER BY checked_at DESC, source LIMIT ?",
        (*params, max(1, int(limit))),
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["state_meaning"] = STATE_MEANING.get(str(item.get("status") or ""), "")
        item["checked_at"] = _stamp(item.get("checked_at"))
        out.append(item)
    return out


def latest(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """The newest stored check per source, as a mapping keyed by source name."""
    rows = conn.execute(
        """
        SELECT sh.* FROM source_health sh
          JOIN (SELECT source, MAX(checked_at) AS at FROM source_health GROUP BY source) newest
            ON newest.source = sh.source AND newest.at = sh.checked_at
         ORDER BY sh.source
        """
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = dict(row)
        item["state_meaning"] = STATE_MEANING.get(str(item.get("status") or ""), "")
        item["state"] = str(item.get("status") or "")
        out[str(item.get("source") or "")] = item
    return out


def stored(conn: sqlite3.Connection) -> dict[str, Any]:
    """How much health history exists, so ``status`` can say whether it is looking at anything."""
    row = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT source), MIN(checked_at), MAX(checked_at) FROM source_health"
    ).fetchone()
    return {
        "rows": int((row[0] if row else 0) or 0),
        "sources": int((row[1] if row else 0) or 0),
        "first_check": _stamp(row[2] if row else ""),
        "last_check": _stamp(row[3] if row else ""),
    }


# -------------------------------------------------------------------------------------- for a screen


def _cut(value: object, limit: int = 30) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


def render_rows(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """A compact table of health records for a terminal.

    The state column is the point of the table, so it is the column that is never truncated. The
    evidence column leads with a failure streak when there is one: a streak is the actionable fact,
    and the report file name that follows it is only the receipt.
    """
    rows = list(rows)
    if not rows:
        return ["no sources in the registry"]
    lines = [
        f"{'source':<17} {'state':<11} {'stored':>6} {'fails':>5} {'http':>5} {'age':>5}  evidence"
    ]
    for row in rows:
        state = str(row.get("state") or row.get("status") or "")
        code = int(row.get("http_status") or 0)
        age = int(row.get("age_days") if row.get("age_days") is not None else -1)
        lines.append(
            f"{_cut(row.get('source'), 17):<17} {_cut(state, 11):<11} "
            f"{int(row.get('new_items') or row.get('stored') or 0):>6} "
            f"{int(row.get('failures') or 0):>5} {str(code) if code else '—':>5} "
            f"{(f'{age}d' if age >= 0 else '—'):>5}  {_cut(_evidence_cell(row), 58)}"
        )
    return lines


def _evidence_cell(row: Mapping[str, Any]) -> str:
    """The evidence sentence for a narrow column, with a failure streak moved to the front.

    ``why`` states the streak last because the deciding record comes first; in a cell cut to 58
    characters the tail is what disappears, and the tail is the actionable fact. So the sentence is
    reordered rather than repeated — and a streak that the text does not already carry is added,
    which is what a row read back out of ``source_health.detail`` needs.
    """
    parts = [item for item in str(row.get("why") or row.get("detail") or "").split("; ") if item]
    streak = int(row.get("consecutive_failures") or 0)
    lead = [item for item in parts if "attempts in a row" in item]
    rest = [item for item in parts if "attempts in a row" not in item]
    if not lead and streak >= 2:
        text = _streak_text(streak, row.get("streak_capped"))
        lead = [f"{text} attempts in a row with nothing stored"]
    return "; ".join(lead + rest)


def render_markdown(
    rows: Iterable[Mapping[str, Any]], *, tally_out: Mapping[str, Any] | None = None
) -> str:
    """The same facts as a Markdown table, for a report or the panel."""
    rows = list(rows)
    lines = [
        "| source | state | stored | failures | http | age | what it rests on |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        state = str(row.get("state") or row.get("status") or "")
        code = int(row.get("http_status") or 0)
        age = int(row.get("age_days") if row.get("age_days") is not None else -1)
        count = int(row.get("new_items") or row.get("stored") or 0)
        lines.append(
            f"| {row.get('source') or ''} | {state} | {count} "
            f"| {int(row.get('failures') or 0)} | {code or '—'} | {(f'{age}d' if age >= 0 else '—')} "
            f"| {_cut(_evidence_cell(row) or row.get('state_meaning') or '', 120)} |"
        )
    if tally_out:
        counts = ", ".join(
            f"{state} {tally_out.get(state, 0)}" for state in STATES if tally_out.get(state)
        )
        lines.append("")
        lines.append(f"States: {counts or 'nothing recorded'}.")
        if tally_out.get("worst_streak"):
            pairs = ", ".join(f"{name} ×{count}" for name, count in tally_out["worst_streak"])
            lines.append(f"Longest runs of attempts that stored nothing: {pairs}.")
            if any(str(count).endswith("+") for _, count in tally_out["worst_streak"]):
                lines.append(
                    "A `+` means the run reached as far back as the reports this check read, so the"
                    f" true streak is at least that long and possibly longer ({REPORTS_READ} report"
                    " files are read, newest first)."
                )
    return "\n".join(lines)


def steps(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """What a person could actually do about the sources that are not reading as healthy.

    Only commands this build really has, printed the way the RUNBOOK prints them — a suggestion the
    owner cannot run is worse than no suggestion, because it reads as a finished step.
    """
    out: list[str] = []
    for row in rows:
        state = str(row.get("state") or "")
        name = str(row.get("source") or "")
        run = f"scripts\\scrape.cmd --source {name}"
        if state == "unobserved":
            out.append(f"{run}  # never crawled, so this check would be the first record")
        elif state == "stale":
            out.append(f"{run}  # nothing recorded for {row.get('age_days')} days")
        elif state in ("failing", "partial"):
            reason = str(row.get("failure_reason") or "")[:120]
            streak = int(row.get("consecutive_failures") or 0)
            lead = (
                f"{_streak_text(streak, row.get('streak_capped'))} in a row stored nothing; "
                if streak >= 2
                else ""
            )
            out.append(f"{run} --json  # {state}: {lead}{reason or 'no reason recorded'}")
    return out
