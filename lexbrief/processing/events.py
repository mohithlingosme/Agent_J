"""Basic event clustering: title similarity, date proximity, shared keywords.

An event is a group of articles that describe the same happening, so the pipeline
writes one brief per event instead of one per URL. Matching is greedy and
deterministic: articles are processed oldest-first, each joins the best qualifying
event in the same domain or starts a new one. No model is involved.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher

from lexbrief.processing.text import title_tokens

EVENT_WINDOW_DAYS = 3
MIN_SHARED_TOKENS = 4
MIN_SEQUENCE_RATIO = 0.40
MIN_OVERLAP = 0.50
MIN_JACCARD = 0.30
MIN_JACCARD_RATIO = 0.55

_PUNCTUATION = re.compile(r"[^a-z0-9]+")


def parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"):
            try:
                parsed = datetime.strptime(text[:20], fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def to_iso(value: object) -> str | None:
    parsed = parse_datetime(value)
    return parsed.isoformat(timespec="seconds") if parsed else None


def _normalized_title(title: str) -> str:
    return _PUNCTUATION.sub(" ", (title or "").lower()).strip()


def title_similarity(first: str, second: str) -> tuple[float, float, int]:
    """Return ``(jaccard, sequence_ratio, shared_token_count)`` for two titles."""
    first_tokens = title_tokens(first)
    second_tokens = title_tokens(second)
    if not first_tokens or not second_tokens:
        return 0.0, 0.0, 0
    shared = len(first_tokens & second_tokens)
    union = len(first_tokens | second_tokens)
    jaccard = shared / union if union else 0.0
    ratio = SequenceMatcher(
        None, _normalized_title(first), _normalized_title(second)
    ).ratio()
    return jaccard, ratio, shared


@dataclass(frozen=True)
class ArticleRef:
    article_id: str
    title: str
    domain: str
    published_at: str | None = None
    url: str = ""


@dataclass
class EventRef:
    event_id: str
    domain: str
    event_date: str | None
    event_title: str
    titles: list[str] = field(default_factory=list)

    @classmethod
    def from_candidate(cls, candidate: dict) -> "EventRef":
        titles = [str(title) for title in candidate.get("titles") or [] if title]
        event_title = str(candidate.get("event_title") or "")
        if event_title and event_title not in titles:
            titles.append(event_title)
        return cls(
            event_id=str(candidate["event_id"]),
            domain=str(candidate["domain"]),
            event_date=candidate.get("event_date"),
            event_title=event_title,
            titles=titles,
        )

    def add(self, article: ArticleRef) -> None:
        self.titles.append(article.title)
        published = to_iso(article.published_at)
        if published and (self.event_date is None or published > self.event_date):
            self.event_date = published


def event_score(article: ArticleRef, candidate: EventRef) -> float | None:
    """Score one article against one event; ``None`` means not the same event."""
    if article.domain != candidate.domain:
        return None

    article_dt = parse_datetime(article.published_at)
    event_dt = parse_datetime(candidate.event_date)
    if article_dt and event_dt:
        if abs((article_dt - event_dt).total_seconds()) > EVENT_WINDOW_DAYS * 86400:
            return None

    article_tokens = title_tokens(article.title)
    if not article_tokens:
        return None

    best: tuple[float, float, int, float] | None = None
    for title in candidate.titles:
        jaccard, ratio, shared = title_similarity(article.title, title)
        other_tokens = title_tokens(title)
        overlap = (
            shared / min(len(article_tokens), len(other_tokens))
            if other_tokens
            else 0.0
        )
        if best is None or (jaccard, ratio) > (best[0], best[1]):
            best = (jaccard, ratio, shared, overlap)
    if best is None:
        return None
    jaccard, ratio, shared, overlap = best

    # Two different Supreme Court stories share "supreme court plea" but not the
    # parties or relief; a high overlap coefficient separates them from real pairs.
    qualifies = (
        jaccard >= MIN_JACCARD and ratio >= MIN_JACCARD_RATIO
    ) or (
        shared >= MIN_SHARED_TOKENS
        and overlap >= MIN_OVERLAP
        and ratio >= MIN_SEQUENCE_RATIO
    )
    if not qualifies:
        return None
    return 0.5 * jaccard + 0.35 * ratio + 0.03 * min(shared, 5)


def best_event(
    article: ArticleRef, candidates: list[EventRef]
) -> tuple[EventRef, float] | None:
    scored = [
        (candidate, score)
        for candidate in candidates
        if (score := event_score(article, candidate)) is not None
    ]
    if not scored:
        return None
    return max(scored, key=lambda pair: pair[1])


def new_event_id(article: ArticleRef) -> str:
    identity = article.url or article.article_id
    digest = hashlib.sha1(f"{article.domain}|{identity}".encode("utf-8")).hexdigest()
    return f"evt_{digest[:12]}"


def cluster_new_articles(
    articles: list[ArticleRef], candidates: list[EventRef]
) -> list[dict[str, object]]:
    """Assign each new article to an event; return one decision per article.

    Decisions are returned in input order and contain ``article_id``,
    ``event_id``, ``created`` and ``similarity``. The caller persists them.
    """
    ordered = sorted(
        articles,
        key=lambda article: (parse_datetime(article.published_at) is None, article.published_at or "", article.article_id),
    )
    decisions: list[dict[str, object]] = []
    for article in ordered:
        match = best_event(article, candidates)
        if match is None:
            candidate = EventRef(
                event_id=new_event_id(article),
                domain=article.domain,
                event_date=to_iso(article.published_at),
                event_title=article.title,
            )
            candidates.append(candidate)
            candidate.add(article)
            decisions.append(
                {
                    "article_id": article.article_id,
                    "event_id": candidate.event_id,
                    "created": True,
                    "similarity": 1.0,
                }
            )
            continue
        candidate, score = match
        candidate.add(article)
        decisions.append(
            {
                "article_id": article.article_id,
                "event_id": candidate.event_id,
                "created": False,
                "similarity": round(score, 4),
            }
        )
    return decisions
