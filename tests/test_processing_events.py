"""Event clustering: title similarity, date window, deterministic ids."""

from __future__ import annotations

from lexbrief.processing.events import (
    ArticleRef,
    EventRef,
    cluster_new_articles,
    event_score,
    new_event_id,
    parse_datetime,
    title_similarity,
    to_iso,
)

MINT_PRICE = (
    "US midterm election results: Impact on crude oil prices - what's happening "
    "after Trump's loss?"
)
MINT_GASOLINE = (
    "US midterm election results: Can Trump's setback ease gasoline prices as oil "
    "markets bet on Iran war de-escalation?"
)
TECH_STORY = "Apple is reportedly cutting budgets for its internal AI usage"


def test_parse_datetime_accepts_iso_z_and_date_only():
    assert to_iso("2026-11-05T06:41:21Z") == "2026-11-05T06:41:21+00:00"
    assert to_iso("2026-11-05") == "2026-11-05T00:00:00+00:00"
    assert parse_datetime("not a date") is None


def test_identical_titles_have_full_similarity():
    jaccard, ratio, shared = title_similarity(TECH_STORY, TECH_STORY)
    assert jaccard == 1.0
    assert ratio == 1.0
    assert shared >= 4


def test_same_event_titles_match_despite_different_wording():
    jaccard, ratio, shared = title_similarity(MINT_PRICE, MINT_GASOLINE)
    assert jaccard > 0.25
    assert ratio > 0.40
    assert shared >= 3


def test_same_domain_and_date_range_matches():
    article = ArticleRef(
        "a2", MINT_GASOLINE, "business", "2026-11-05T06:41:21+00:00", "https://x/2"
    )
    candidate = EventRef(
        "evt_1", "business", "2026-11-05T05:20:12+00:00", MINT_PRICE, [MINT_PRICE]
    )
    assert event_score(article, candidate) is not None


def test_two_different_supreme_court_stories_do_not_merge():
    first = "Supreme Court asks Allahabad High Court to hear Azam Khan's plea against ED arrest on November 16"
    second = "Supreme Court asks Calcutta HC to urgently decide plea on disqualification of rebel TMC MLAs"
    article = ArticleRef(
        "a2", second, "law", "2026-11-05T07:22:31+00:00", "https://x/2"
    )
    candidate = EventRef(
        "evt_1", "law", "2026-11-05T07:08:27+00:00", first, [first]
    )
    assert event_score(article, candidate) is None


def test_different_domain_never_matches():
    article = ArticleRef(
        "a2", MINT_GASOLINE, "finance", "2026-11-05T06:41:21+00:00", "https://x/2"
    )
    candidate = EventRef(
        "evt_1", "business", "2026-11-05T05:20:12+00:00", MINT_PRICE, [MINT_PRICE]
    )
    assert event_score(article, candidate) is None


def test_date_more_than_three_days_apart_does_not_match():
    article = ArticleRef(
        "a2", MINT_GASOLINE, "business", "2026-11-10T06:41:21+00:00", "https://x/2"
    )
    candidate = EventRef(
        "evt_1", "business", "2026-11-05T05:20:12+00:00", MINT_PRICE, [MINT_PRICE]
    )
    assert event_score(article, candidate) is None


def test_event_id_is_deterministic_per_url():
    article = ArticleRef("a1", "Title", "law", "2026-11-05", "https://x/1")
    assert new_event_id(article) == new_event_id(article)
    other = ArticleRef("a2", "Title", "law", "2026-11-05", "https://x/2")
    assert new_event_id(article) != new_event_id(other)


def test_cluster_groups_similar_articles_and_creates_separate_events():
    articles = [
        ArticleRef(
            "a1", MINT_PRICE, "business", "2026-11-05T05:20:12+00:00", "https://x/1"
        ),
        ArticleRef(
            "a2", MINT_GASOLINE, "business", "2026-11-05T06:41:21+00:00", "https://x/2"
        ),
        ArticleRef(
            "a3", TECH_STORY, "technology", "2026-11-05T01:26:22+00:00", "https://x/3"
        ),
    ]
    decisions = cluster_new_articles(articles, [])
    by_article = {decision["article_id"]: decision for decision in decisions}
    assert by_article["a1"]["event_id"] == by_article["a2"]["event_id"]
    assert by_article["a3"]["event_id"] != by_article["a1"]["event_id"]
    assert by_article["a1"]["created"] is True
    assert by_article["a2"]["created"] is False
    assert by_article["a2"]["similarity"] > 0


def test_new_article_can_join_an_existing_candidate():
    candidate = EventRef.from_candidate(
        {
            "event_id": "evt_existing",
            "domain": "business",
            "event_date": "2026-11-05T05:20:12+00:00",
            "event_title": MINT_PRICE,
            "titles": [MINT_PRICE],
        }
    )
    article = ArticleRef(
        "a2", MINT_GASOLINE, "business", "2026-11-05T06:41:21+00:00", "https://x/2"
    )
    decisions = cluster_new_articles([article], [candidate])
    assert decisions[0]["event_id"] == "evt_existing"
    assert decisions[0]["created"] is False
