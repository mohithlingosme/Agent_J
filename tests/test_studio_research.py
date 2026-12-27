"""Phase 2: research sources, discovery/dedupe/entities, explainable scoring, decisions."""

from __future__ import annotations

import json
from datetime import date

import pytest

from lexbrief.scraper.registry import SOURCES
from lexbrief.storage.repo import connect
from lexbrief.studio import research, scoring

TODAY = date(2026, 12, 16)


@pytest.fixture()
def db(tmp_path):
    connection = connect(tmp_path / "research.db")
    try:
        yield connection
    finally:
        connection.close()


ARTICLE = (
    "The Supreme Court of India heard Privacy First Foundation v Union of India on the "
    "Digital Personal Data Protection Act. Justice A Sharma noted that Section 12 of the "
    "Act applies in Mumbai and New Delhi. MeitY said the Rules will follow."
)


def _discover(db, **overrides):
    payload = {
        "title": "Supreme Court hears data protection challenge",
        "url": "https://example.org/story-1?utm_source=x&id=7#top",
        "publisher": "Example Wire",
        "summary": "The Supreme Court of India heard a challenge to the Digital Personal Data Protection Act.",
        "content": ARTICLE,
        "published_at": "2026-12-10T09:30:00Z",
        "pillar_slug": "law-public-policy",
        "today": TODAY,
    }
    payload.update(overrides)
    return research.record_discovered(db, **payload)


# -- sources (MB2-01) ---------------------------------------------------------

def test_seed_sources_copies_all_thirteen_defaults_once(db):
    first = research.seed_sources(db)
    assert first == {"created": 13, "changed": True, "total": len(SOURCES)}
    sources = research.list_sources(db)
    assert len(sources) == 13
    assert {s["name"] for s in sources} == set(SOURCES)
    assert all(s["is_default"] and s["active"] and s["reliability"] == "unrated" for s in sources)
    by_name = {s["name"]: s for s in sources}
    assert by_name["livelaw"]["pillar_slug"] == "law-public-policy"
    assert by_name["livelaw"]["kind"] == "html"
    assert by_name["mint"]["kind"] == "rss"
    assert by_name["rbi"]["pillar_slug"] == "business-finance"
    assert by_name["openai"]["pillar_slug"] == "ai-technology"
    assert by_name["livelaw"]["url"].startswith("https://")
    audits = [r[0] for r in db.execute("SELECT action FROM audit_logs")]
    assert audits.count("research.sources.seeded") == 1
    # edits survive a second seed
    research.set_source_active(db, by_name["mint"]["source_id"], False)
    research.save_source(db, source_id=by_name["livelaw"]["source_id"], name="Live Law",
                         url=by_name["livelaw"]["url"], kind="html", category="law",
                         pillar_slug="law-public-policy", reliability="high",
                         reliability_note="primary court reporting", active=True)
    second = research.seed_sources(db)
    assert second["changed"] is False and second["created"] == 0
    again = {s["name"]: s for s in research.list_sources(db)}
    assert again["mint"]["active"] is False
    assert again["Live Law"]["reliability"] == "high"
    assert len(again) == 13


def test_source_crud_validation_and_audit(db):
    created = research.save_source(
        db, name="Example Feed", url="https://example.org/feed?utm_source=x",
        kind="rss", category="Tech", pillar_slug="ai-technology",
        reliability="medium", reliability_note="editor-reviewed", active=True,
    )
    assert created["url"] == "https://example.org/feed"
    assert created["category"] == "tech" and created["active"] is True
    assert created["is_default"] is False
    updated = research.save_source(
        db, source_id=created["source_id"], name="Example Feed 2", url="https://example.org/feed2",
        kind="html", category="policy", pillar_slug="law-public-policy", reliability="high",
    )
    assert updated["name"] == "Example Feed 2" and updated["reliability"] == "high"
    disabled = research.set_source_active(db, created["source_id"], False)
    assert disabled["active"] is False
    assert research.list_sources(db, active_only=True) == []
    actions = [r[0] for r in db.execute("SELECT action FROM audit_logs ORDER BY seq")]
    assert actions == [
        "research.source.created", "research.source.updated", "research.source.disabled",
    ]
    with pytest.raises(ValueError):
        research.save_source(db, name="Dup", url="https://example.org/feed2")
    with pytest.raises(ValueError):
        research.save_source(db, name="No Url", kind="rss")
    with pytest.raises(ValueError):
        research.save_source(db, name="Bad", url="http://127.0.0.1/feed")
    with pytest.raises(ValueError):
        research.save_source(db, name="Bad", url="ftp://example.org/x")
    with pytest.raises(ValueError):
        research.save_source(db, name="Bad", url="https://example.org/x", kind="gopher")
    with pytest.raises(ValueError):
        research.save_source(db, name="Bad", url="https://example.org/x", reliability="excellent")
    with pytest.raises(ValueError):
        research.save_source(db, name="Bad", url="https://example.org/x", pillar_slug="Not A Slug")
    with pytest.raises(ValueError):
        research.set_source_active(db, "src_missing", True)
    manual = research.save_source(db, name="Field Notes", kind="manual", category="law")
    assert manual["url"] == "" and manual["kind"] == "manual"


# -- discovery, dates, dedupe, entities (MB2-03) -----------------------------

def test_discovery_keeps_publication_and_event_dates_separate(db):
    result = _discover(db, published_at="2026-12-10T09:30:00Z", event_date="")
    assert result["created"] is True
    topic = result["topic"]
    assert topic["canonical_url"] == "https://example.org/story-1?id=7"
    assert topic["published_at"].startswith("2026-12-10")
    assert topic["event_date"] == ""  # never copied from the publication date
    assert topic["retrieved_at"]
    assert topic["status"] == "discovered"
    assert len(topic["url_hash"]) == 64 and len(topic["content_hash"]) == 64
    with_event = research.record_discovered(
        db, title="Parliament passes a bill", url="https://example.org/story-2",
        published_at="2026-12-11", event_date="2026-12-09", publisher="Example Wire",
        summary="Parliament passed a bill on 9 December.", auto_score=False,
    )
    assert with_event["topic"]["published_at"].startswith("2026-12-11")
    assert with_event["topic"]["event_date"].startswith("2026-12-09")
    assert with_event["score"] is None


def test_duplicate_url_and_content_are_refused(db):
    first = _discover(db)
    assert first["created"] is True
    # same URL with different tracking params / fragment / case
    again = _discover(db, url="https://EXAMPLE.org/story-1?id=7&utm_medium=y#other")
    assert again["created"] is False and again["reason"] == "duplicate_url"
    # same story text at a different URL, different title whitespace/case
    similar = _discover(
        db, title="  supreme court HEARS data protection challenge ",
        url="https://other.example.org/copy",
    )
    assert similar["created"] is False and similar["reason"] == "duplicate_content"
    # a genuinely different story is stored
    fresh = _discover(
        db, title="SEBI issues new disclosure norms", url="https://example.org/story-3",
        summary="SEBI issued circular on disclosure norms for listed companies.",
        content="SEBI issued a circular in Mumbai under the SEBI Act.",
        pillar_slug="business-finance",
    )
    assert fresh["created"] is True
    assert db.execute("SELECT COUNT(*) FROM discovered_topics").fetchone()[0] == 2


def test_discovery_takes_source_publisher_and_pillar_and_rejects_unknown_source(db):
    research.seed_sources(db)
    source = next(s for s in research.list_sources(db) if s["name"] == "livelaw")
    result = research.record_discovered(
        db, source_id=source["source_id"], title="Court dismisses plea", url="https://example.org/s4",
        summary="The High Court dismissed the plea.", publisher="", pillar_slug="",
        auto_score=False, today=TODAY,
    )
    topic = result["topic"]
    assert topic["publisher"] == "livelaw"
    assert topic["pillar_slug"] == "law-public-policy"
    with pytest.raises(ValueError):
        research.record_discovered(db, source_id="src_nope", title="X", url="https://example.org/x")


def test_entity_extraction_finds_cases_statutes_people_orgs_and_places():
    entities = research.extract_entities(ARTICLE)
    by_type: dict[str, set[str]] = {}
    for entity in entities:
        by_type.setdefault(entity["entity_type"], set()).add(entity["name"])
    assert "organization" in by_type
    assert any("Supreme Court" in name for name in by_type["organization"])
    assert any("MeitY" in name for name in by_type["organization"])
    assert "Privacy First Foundation v Union of India" in by_type["case"]
    assert any("Digital Personal Data Protection Act" in name for name in by_type["statute"])
    assert any(name.startswith("A Sharma") for name in by_type["person"])
    assert any("Section 12" in name for name in by_type["statute"])
    assert {"Mumbai", "New Delhi"} <= by_type["location"]
    # every entity carries a canonical form and unique (type, canonical) pairs
    keys = [(e["entity_type"], e["canonical_name"]) for e in entities]
    assert len(keys) == len(set(keys))
    assert all(e["canonical_name"] == research.canonical_entity(e["name"]) for e in entities)
    assert research.extract_entities("") == []


def test_recorded_topic_stores_entities(db):
    result = _discover(db)
    kinds = {e["entity_type"] for e in result["entities"]}
    assert {"organization", "case", "statute", "person", "location"} <= kinds
    stored = research.get_topic(db, result["topic"]["topic_id"])
    assert len(stored["entities"]) == len(result["entities"])
    assert stored["score"]["total"] == result["score"]["total"]


# -- scoring (MB2-04) -----------------------------------------------------------

def test_weights_match_the_brief_and_sum_to_one():
    assert scoring.WEIGHTS == {
        "brand_fit": 0.20, "source_quality": 0.20, "timeliness": 0.15,
        "audience_interest": 0.15, "originality": 0.15,
        "platform_suitability": 0.10, "production_feasibility": 0.05,
    }
    assert sum(scoring.WEIGHTS.values()) == pytest.approx(1.0)


def test_score_arithmetic_and_explanations(db):
    research.seed_sources(db)
    source = next(s for s in research.list_sources(db) if s["name"] == "livelaw")
    db.execute("UPDATE research_sources SET reliability = 'high' WHERE source_id = ?", (source["source_id"],))
    result = _discover(db, source_id=source["source_id"], pillar_slug="")
    score = result["score"]
    components = score["components"]
    assert set(components) == set(scoring.COMPONENTS)
    total = 0.0
    for key, part in components.items():
        assert part["weight"] == scoring.WEIGHTS[key]
        assert 0 <= part["value"] <= 100
        assert part["weighted"] == round(part["value"] * scoring.WEIGHTS[key], 4)
        assert part["explanation"]
        assert part["basis"] == "heuristic"
        total += part["weighted"]
    assert score["total"] == round(total, 2)
    assert components["source_quality"]["value"] == scoring.RELIABILITY_QUALITY["high"]
    assert score["editorial_risk"] == "unrated"
    assert score["weights_version"] == "v1"
    assert "stored separately" in score["explanation"]


def test_overrides_rescore_and_risk_is_independent(db):
    result = _discover(db)
    topic_id = result["topic"]["topic_id"]
    overridden = scoring.score_topic(
        db, topic_id, overrides={"brand_fit": 100, "production_feasibility": 0},
        editorial_risk="low", risk_notes="no allegation", actor="tester", today=TODAY,
    )
    assert overridden["components"]["brand_fit"]["basis"] == "owner_override"
    assert overridden["components"]["brand_fit"]["value"] == 100
    assert overridden["editorial_risk"] == "low"
    assert overridden["risk_notes"] == "no allegation"
    high = scoring.score_topic(
        db, topic_id, overrides={"brand_fit": 100}, editorial_risk="high",
        risk_notes="criminal allegation", today=TODAY,
    )
    low = scoring.score_topic(
        db, topic_id, overrides={"brand_fit": 100}, editorial_risk="low", today=TODAY,
    )
    assert high["editorial_risk"] == "high" and high["risk_notes"] == "criminal allegation"
    assert high["total"] == low["total"]  # risk never changes the total
    assert high["components"]["brand_fit"]["value"] == 100
    assert low["components"]["brand_fit"]["value"] == 100
    # unknown / out-of-range / bad risk are refused
    with pytest.raises(ValueError):
        scoring.score_topic(db, topic_id, overrides={"vibes": 50})
    with pytest.raises(ValueError):
        scoring.score_topic(db, topic_id, overrides={"brand_fit": 150})
    with pytest.raises(ValueError):
        scoring.score_topic(db, topic_id, editorial_risk="extreme")
    with pytest.raises(ValueError):
        scoring.score_topic(db, "top_missing")
    actions = [r[0] for r in db.execute("SELECT action FROM audit_logs ORDER BY seq")]
    assert "research.topic.scored" in actions and actions.count("research.topic.rescored") >= 2


def test_timeliness_uses_publication_date_never_event_date(db):
    old = _discover(
        db, title="Old story", url="https://example.org/old", summary="Old story summary.",
        content="old content", published_at="2020-01-01", event_date="2026-12-15",
    )
    score = old["score"]["components"]["timeliness"]
    assert score["value"] == 15
    assert "days ago" in score["explanation"]
    unknown = research.record_discovered(
        db, title="Undated story", url="https://example.org/undated", summary="No date here.",
        published_at="", event_date="2026-12-15", today=TODAY, auto_score=False,
    )
    rescored = scoring.score_topic(db, unknown["topic"]["topic_id"], today=TODAY)
    assert rescored["components"]["timeliness"]["value"] == 40
    assert "no usable publication date" in rescored["components"]["timeliness"]["explanation"]


# -- listing, filters, decisions (MB2-05 backend) ----------------------------

def test_list_topics_filters_and_decisions(db):
    research.seed_sources(db)
    source = next(s for s in research.list_sources(db) if s["name"] == "livelaw")
    db.execute("UPDATE research_sources SET reliability = 'high' WHERE source_id = ?", (source["source_id"],))
    a = _discover(db, url="https://example.org/a", title="Supreme Court hears plea on privacy law",
                  summary="The Supreme Court of India heard a plea on the privacy law.", today=TODAY)
    b = _discover(db, url="https://example.org/b", title="RBI keeps repo rate unchanged",
                  summary="The Reserve Bank of India kept the repo rate unchanged in Mumbai.",
                  content="", pillar_slug="business-finance", published_at="2026-12-15", today=TODAY)
    assert a["topic"]["pillar_slug"] == "law-public-policy"
    scoring.score_topic(
        db, b["topic"]["topic_id"], overrides={key: 0 for key in scoring.COMPONENTS}, today=TODAY
    )

    # filters
    assert [t["topic_id"] for t in research.list_topics(db, pillar="business-finance")] == [b["topic"]["topic_id"]]
    assert len(research.list_topics(db, pillar="law-public-policy")) == 1
    law_total = a["score"]["total"]
    assert [t["topic_id"] for t in research.list_topics(db, min_relevance=law_total)] == [a["topic"]["topic_id"]]
    assert research.list_topics(db, min_relevance=100) == []
    assert research.list_topics(db, source_quality="high") == []  # neither topic has a source attached
    assert len(research.list_topics(db, date_from="2026-12-12")) == 1
    assert len(research.list_topics(db, date_to="2026-12-11")) == 1
    assert research.list_topics(db, date_from="2026-12-12")[0]["topic_id"] == b["topic"]["topic_id"]
    listed = research.list_topics(db, pillar="law-public-policy")[0]
    assert listed["score"]["total"] == law_total and listed["entities"]
    with pytest.raises(ValueError):
        research.list_topics(db, status="nonsense")
    with pytest.raises(ValueError):
        research.list_topics(db, source_quality="great")

    # decisions
    topic_id = a["topic"]["topic_id"]
    with pytest.raises(ValueError):
        research.decide_topic(db, topic_id, "reject")  # reason required
    with pytest.raises(ValueError):
        research.decide_topic(db, topic_id, "hold", reason="  ")
    with pytest.raises(ValueError):
        research.decide_topic(db, topic_id, "publish")
    with pytest.raises(ValueError):
        research.decide_topic(db, "top_missing", "save")
    saved = research.decide_topic(db, topic_id, "save", actor="editor")
    assert saved["status"] == "saved"
    held = research.decide_topic(db, topic_id, "hold", reason="needs second source", actor="editor")
    assert held["status"] == "on_hold"
    assert held["detail"]["decisions"][-1] == {
        "action": "hold", "status": "on_hold", "actor": "editor",
        "reason": "needs second source", "at": held["detail"]["decisions"][-1]["at"],
    }
    sent = research.decide_topic(db, topic_id, "send_to_research", reason="assign to desk", actor="owner")
    assert sent["status"] == "researching"
    rejected = research.decide_topic(db, topic_id, "reject", reason="out of scope")
    assert rejected["status"] == "rejected"
    assert [d["action"] for d in rejected["detail"]["decisions"]] == [
        "save", "hold", "send_to_research", "reject",
    ]
    actions = [r[0] for r in db.execute("SELECT action FROM audit_logs ORDER BY seq")]
    for expected in ("research.topic.save", "research.topic.hold",
                     "research.topic.send_to_research", "research.topic.reject"):
        assert expected in actions
    assert research.list_topics(db, status="rejected")[0]["topic_id"] == topic_id


# -- RSS/Atom collection through the SSRF guard -------------------------------

RSS = """<?xml version="1.0"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Example</title>
<item><title>RBI holds repo rate</title><link>https://example.org/rbi-1</link>
<description>The Reserve Bank of India held the repo rate in Mumbai.</description>
<pubDate>Mon, 15 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title>Supreme Court hears plea on privacy law</title><link>https://example.org/sc-1</link>
<description>The Supreme Court of India heard a plea on the privacy law.</description>
<content:encoded>Justice A Sharma noted the Digital Personal Data Protection Act applies.</content:encoded>
<pubDate>Sun, 14 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title></title><link>https://example.org/no-title</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Example</title>
<entry><title>SEBI circular on disclosures</title>
<link rel="alternate" href="https://example.org/sebi-1"/>
<summary>SEBI issued a circular on disclosure norms.</summary>
<published>2026-12-13T08:00:00Z</published></entry>
</feed>"""


def test_parse_feed_reads_rss_and_atom_fields():
    items = research.parse_feed(RSS)
    assert [i["title"] for i in items][:2] == ["RBI holds repo rate", "Supreme Court hears plea on privacy law"]
    assert items[0]["url"] == "https://example.org/rbi-1"
    assert items[0]["published_at"].startswith("2026-12-15")
    assert "Digital Personal Data Protection Act" in items[1]["content"]
    atom = research.parse_feed(ATOM)
    assert atom[0]["title"] == "SEBI circular on disclosures"
    assert atom[0]["url"] == "https://example.org/sebi-1"
    assert atom[0]["published_at"].startswith("2026-12-13")
    with pytest.raises(ValueError):
        research.parse_feed("<rss><broken>")


def test_collect_from_source_fetches_scores_dedupes_and_honours_state(db):
    source = research.save_source(
        db, name="Example RSS", url="https://example.org/feed.xml", kind="rss",
        category="business", pillar_slug="business-finance", reliability="medium",
    )
    calls = []

    def fake_fetcher(url):
        calls.append(url)
        return RSS

    first = research.collect_from_source(db, source["source_id"], fetcher=fake_fetcher, today=TODAY)
    assert calls == ["https://example.org/feed.xml"]
    assert first["items"] == 3 and first["created"] == 2 and first["skipped"] == 1
    assert first["duplicates"] == 0 and first["fetched_at"]
    stored = research.get_source(db, source["source_id"])
    assert stored["last_fetched_at"] == first["fetched_at"]
    topics = research.list_topics(db)
    assert {t["title"] for t in topics} == {"RBI holds repo rate", "Supreme Court hears plea on privacy law"}
    assert all(t["publisher"] == "Example RSS" for t in topics)
    assert all(t["pillar_slug"] == "business-finance" for t in topics)
    assert all(t["score"] and 0 <= t["score"]["total"] <= 100 for t in topics)
    assert all(t["event_date"] == "" for t in topics)  # feed dates are publication dates only
    assert any(e["entity_type"] == "organization" for t in topics for e in t["entities"])

    # the same feed fetched again creates nothing new
    second = research.collect_from_source(db, source["source_id"], fetcher=fake_fetcher, today=TODAY)
    assert second["created"] == 0 and second["duplicates"] == 2
    assert db.execute("SELECT COUNT(*) FROM discovered_topics").fetchone()[0] == 2

    # atom works too
    atom_source = research.save_source(
        db, name="Atom Feed", url="https://example.org/atom.xml", kind="rss", category="business"
    )
    atom_result = research.collect_from_source(
        db, atom_source["source_id"], fetcher=lambda url: ATOM, today=TODAY
    )
    assert atom_result["created"] == 1

    # disabled or non-rss sources refuse before any fetch, and a failed fetch writes nothing
    research.set_source_active(db, source["source_id"], False)
    with pytest.raises(ValueError):
        research.collect_from_source(db, source["source_id"], fetcher=fake_fetcher)
    html_source = research.save_source(
        db, name="Html Listing", url="https://example.org/list", kind="html", category="law"
    )
    with pytest.raises(ValueError):
        research.collect_from_source(db, html_source["source_id"], fetcher=fake_fetcher)

    def failing(url):
        raise OSError("offline")

    atom_before = research.get_source(db, atom_source["source_id"])["last_fetched_at"]
    with pytest.raises(ValueError) as info:
        research.collect_from_source(db, atom_source["source_id"], fetcher=failing)
    assert "could not reach" in str(info.value)
    assert research.get_source(db, atom_source["source_id"])["last_fetched_at"] == atom_before
    actions = [r[0] for r in db.execute("SELECT action FROM audit_logs")]
    assert actions.count("research.source.fetched") == 3
