"""Schema v5 is additive, idempotent, and (on its own) refuses to record a rupee of cost.

One part of it cannot be additive: widening ``analytics_observations``' UNIQUE key to hold a search
query needs the table rebuilt, because SQLite has no ``ALTER`` for a constraint. The last tests here
hold that rebuild to the standard the rest of the file holds everything else to — the rows survive,
the shape ends up identical to a fresh database, and running it twice changes nothing the second time.

Since v6, ``repo.connect`` also runs :func:`migrate_v6`, which lifts the
``cost_inr = 0`` pin so a metered amount is storable. The tests that prove v5's own DDL still pins
zero build their database by calling :func:`migrate_v5` on a raw v1 schema, not through ``connect``.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from lexbrief.storage.migrations import (
    V5_TABLES,
    backfill_claims,
    backfill_items,
    deterministic_id,
    has_column,
    has_v5,
    migrate_v5,
    table_counts,
    unique_key_columns,
)
from lexbrief.storage.repo import Repository, connect
from lexbrief.storage.schema import SCHEMA_VERSION

NOW = "2026-11-05T08:00:00+00:00"


@pytest.fixture()
def repo():
    connection = connect(":memory:")
    yield Repository(connection)
    connection.close()


#: Two articles that really exist for the seeded event. The ids deliberately disagree with
#: ``source_article_ids`` in the brief's ``context_json`` below (which claims ``art_2`` and
#: knows nothing of ``art_3``) because that is the case the code has to get right: a version
#: must point at ``event_sources`` rows, not at whatever the generator believed.
SOURCE_ARTICLE_IDS = ["art_real_1", "art_real_3"]


def _seed_sources(repo: Repository, event_id: str = "evt_1") -> list[str]:
    """Put two real articles and their ``event_sources`` links behind the seed event."""
    for article_id in SOURCE_ARTICLE_IDS:
        article = {
            "article_id": article_id,
            "source": "pti",
            "domain": "business",
            "url": f"https://example.com/migrations/{article_id}",
            "title": f"Wire copy {article_id}",
            "cleaned_text": "Body text of the wire story." * 10,
            "content_hash": f"hash_{article_id}",
            "ingested_at": NOW,
        }
        repo.insert_article(article)
        repo.conn.execute(
            "INSERT OR IGNORE INTO event_sources (event_id, article_id, url, source, title,"
            " similarity, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event_id, article_id, article["url"], "pti", article["title"], 0.9, NOW),
        )
    return list(SOURCE_ARTICLE_IDS)


def _seed_brief(
    repo: Repository,
    *,
    event_id="evt_1",
    brief_id="brf_1",
    status="ok",
    mirrored=True,
) -> None:
    """Seed an event, its real source articles and one brief through the production path.

    ``mirrored=False`` clears the item that :meth:`Repository.upsert_brief` now writes, which
    is exactly the shape of the legacy database the v5 backfill exists for: a brief row with no
    content item standing behind it. Deleting rather than skipping the write keeps the brief
    itself coming from the real insert statement instead of a hand-copied one.
    """
    repo.conn.execute(
        """
        INSERT INTO events (event_id, domain, title, event_date, article_count, status,
                            created_at, updated_at)
        VALUES (?, 'business', 'Oil falls', '2026-11-05', 2, 'briefed', ?, ?)
        ON CONFLICT(event_id) DO NOTHING
        """,
        (event_id, NOW, NOW),
    )
    _seed_sources(repo, event_id)
    repo.upsert_brief(
        {
            "brief_id": brief_id,
            "event_id": event_id,
            "model": "deepseek-r1:latest",
            "prompt_version": "brief-v3",
            "status": status,
            "headline": "Oil falls as midterms shift the outlook",
            "lead": "Crude prices fell after the US midterm elections.",
            "body": " ".join(["sentence"] * 50),
            "what_happened": "Brent dropped below $94.",
            "why_it_matters": "Fuel costs may ease.",
            "key_points": ["Brent below $94"],
            "caveats": ["Effect unconfirmed"],
            "word_count": 50,
            "source_count": 2,
            "context": {
                "facts": ["Brent fell below $94 a barrel."],
                "numbers": ["8.7%"],
                "quotes": ["This is a real quote."],
                "legal_or_policy_points": [],
                "uncertainties": ["The political effect is unconfirmed."],
                "source_article_ids": ["art_1", "art_2"],
            },
            "created_at": NOW,
            "updated_at": NOW,
        }
    )
    if not mirrored:
        # ON DELETE CASCADE takes the versions and the state history with it, which is the
        # point: the brief is left exactly as the pre-v5 pipeline would have left it.
        repo.conn.execute("DELETE FROM content_items WHERE brief_id = ?", (brief_id,))


# -- shape ----------------------------------------------------------------


def test_version_is_current_and_every_v5_table_still_exists(repo: Repository) -> None:
    assert SCHEMA_VERSION == "17", "v6-v12 are applied by connect(); the v5 tables are unchanged"
    assert has_v5(repo.conn)
    assert set(table_counts(repo.conn)) == set(V5_TABLES)
    assert all(count == 0 for count in table_counts(repo.conn).values())


def test_migration_is_idempotent(repo: Repository) -> None:
    first = migrate_v5(repo.conn)
    assert first["applied"] is False, "connect() already applied it"
    _seed_brief(repo)
    second = migrate_v5(repo.conn)
    assert second["created_tables"] == []
    assert repo.brief_count() == 1, "re-running the DDL must not disturb data"


def test_original_v4_tables_are_untouched(repo: Repository) -> None:
    columns = {str(r[1]) for r in repo.conn.execute("PRAGMA table_info(briefs)")}
    assert {"brief_id", "event_id", "review_status", "publish_status"} <= columns
    _seed_brief(repo)
    row = repo.conn.execute("SELECT review_status, publish_status FROM briefs").fetchone()
    assert row["review_status"] == "draft" and row["publish_status"] == "pending"


def test_cost_columns_accept_a_metered_amount_but_never_a_negative_one(repo: Repository) -> None:
    """v6 lifted the zero pin; what survives is the refusal of a nonsensical value.

    A real, metered rupee amount must now be storable or the budget ledger has nowhere to
    put it. A negative cost and a zero default are the two ends that stay fixed.
    """
    repo.conn.execute(
        "INSERT INTO provider_calls (provider_id, capability, status, requested_at,"
        " cost_inr) VALUES ('anthropic', 'draft', 'ok', ?, 4.50)",
        (NOW,),
    )
    repo.conn.execute(
        "INSERT INTO agent_runs (stage, agent, status, created_at, cost_inr)"
        " VALUES ('draft', 'writer', 'ok', ?, 0.01)",
        (NOW,),
    )
    for table, sql in (
        (
            "provider_calls",
            "INSERT INTO provider_calls (provider_id, status, requested_at, cost_inr)"
            " VALUES ('negative', 'ok', ?, -1)",
        ),
        (
            "agent_runs",
            "INSERT INTO agent_runs (stage, agent, status, created_at, cost_inr)"
            " VALUES ('draft', 'writer', 'ok', ?, -0.01)",
        ),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            repo.conn.execute(sql, (NOW,))
    repo.conn.execute(
        "INSERT INTO provider_calls (provider_id, capability, status, requested_at)"
        " VALUES ('local-graphics', 'image', 'ok', ?)",
        (NOW,),
    )
    assert repo.conn.execute(
        "SELECT cost_inr FROM provider_calls WHERE provider_id = 'local-graphics'"
    ).fetchone()[0] == 0


def test_deterministic_id_is_stable() -> None:
    assert deterministic_id("itm", "brief", "brf_1") == deterministic_id("itm", "brief", "brf_1")
    assert deterministic_id("itm", "brief", "brf_1") != deterministic_id("itm", "brief", "brf_2")
    assert deterministic_id("itm", "brief", "brf_1").startswith("itm_")


# -- lifecycle tables -----------------------------------------------------


def test_version_and_state_rows_follow_the_item(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO content_items (item_id, kind, state, created_at, updated_at)"
        " VALUES ('itm_a', 'brief', 'drafting', ?, ?)",
        (NOW, NOW),
    )
    repo.conn.execute(
        "INSERT INTO content_versions (item_id, version, state, body, created_at)"
        " VALUES ('itm_a', 1, 'drafting', 'first', ?)",
        (NOW,),
    )
    repo.conn.execute(
        "INSERT INTO content_versions (item_id, version, state, body, created_at)"
        " VALUES ('itm_a', 2, 'editing', 'second', ?)",
        (NOW,),
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO content_versions (item_id, version, created_at)"
            " VALUES ('itm_a', 2, ?)",
            (NOW,),
        )
    repo.conn.execute(
        "INSERT INTO content_states (item_id, from_state, to_state, created_at)"
        " VALUES ('itm_a', 'drafting', 'editing', ?)",
        (NOW,),
    )
    rows = repo.conn.execute(
        "SELECT v.version, s.to_state FROM content_versions v"
        " JOIN content_states s ON s.item_id = v.item_id WHERE v.item_id='itm_a'"
    ).fetchall()
    assert len(rows) == 2
    repo.conn.execute("DELETE FROM content_items WHERE item_id='itm_a'")
    assert repo.conn.execute("SELECT COUNT(*) FROM content_versions").fetchone()[0] == 0
    assert repo.conn.execute("SELECT COUNT(*) FROM content_states").fetchone()[0] == 0


def test_one_item_per_event_is_enforced(repo: Repository) -> None:
    """The unique partial index holds, and the backfill respects it rather than fighting it."""
    _seed_brief(repo, event_id="evt_x", brief_id="brf_x")
    # ``upsert_brief`` mirrored the brief on the way in, so the backfill's correct answer here
    # is "already present, nothing to make" — a second item for one event is exactly what the
    # partial index exists to prevent.
    result = backfill_items(repo.conn)
    assert result["items_created"] == 0
    assert result["already_present"] == 1
    assert repo.conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO content_items (item_id, kind, event_id, created_at, updated_at)"
            " VALUES ('itm_dup', 'brief', 'evt_x', ?, ?)",
            (NOW, NOW),
        )


def test_items_may_exist_without_an_event(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO content_items (item_id, kind, state, created_at, updated_at)"
        " VALUES ('itm_idea', 'brief', 'idea', ?, ?)",
        (NOW, NOW),
    )
    repo.conn.execute(
        "INSERT INTO content_items (item_id, kind, state, created_at, updated_at)"
        " VALUES ('itm_idea2', 'brief', 'idea', ?, ?)",
        (NOW, NOW),
    )
    assert repo.conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 2


# -- backfill -------------------------------------------------------------


def test_backfill_creates_one_item_and_version_per_ok_brief(repo: Repository) -> None:
    """The legacy case: a brief row with nothing behind it gets an item that says what it is.

    ``drafting`` and not ``approval``. This brief was generated and never looked at, and the
    old second implementation of this function wrote 'approval' for every row it touched —
    which put thirty-four unreviewed drafts into the record as though the owner had approved
    them. Delegating to :mod:`lexbrief.content.backfill` is the fix, and the assertions below
    are the proof, including that the source ids come from the ``event_sources`` rows that
    exist rather than the two the generator claimed in ``context_json``.
    """
    _seed_brief(repo, mirrored=False)
    result = backfill_items(repo.conn)
    assert result["briefs"] == 1
    assert result["items_created"] == 1
    assert result["versions_created"] == 1
    assert result["skipped"] == 0
    assert result["dry_run"] is False, "the legacy keys and the real report travel together"
    item = repo.conn.execute("SELECT * FROM content_items").fetchone()
    assert item["state"] == "drafting"
    assert item["brief_id"] == "brf_1"
    assert item["current_version"] == 1
    version = repo.conn.execute("SELECT * FROM content_versions").fetchone()
    assert version["version"] == 1
    assert json.loads(version["source_article_ids_json"]) == SOURCE_ARTICLE_IDS
    transition = repo.conn.execute("SELECT * FROM content_states").fetchone()
    assert transition["to_state"] == "drafting" and transition["actor"] == "backfill"
    assert "brf_1" in transition["reason"]
    brief = repo.conn.execute("SELECT * FROM briefs").fetchone()
    assert brief["status"] == "ok" and brief["review_status"] == "draft"


def test_backfill_carries_the_real_state_of_each_brief(repo: Repository) -> None:
    """An error brief becomes ``failed``, not a silent skip and not a draft."""
    _seed_brief(repo, mirrored=False)
    _seed_brief(repo, event_id="evt_bad", brief_id="brf_bad", status="error", mirrored=False)
    result = backfill_items(repo.conn)
    assert result["items_created"] == 2
    states = dict(
        repo.conn.execute("SELECT brief_id, state FROM content_items").fetchall()
    )
    assert states == {"brf_1": "drafting", "brf_bad": "failed"}


def test_backfill_is_repeatable_and_leaves_the_second_run_with_nothing_to_do(
    repo: Repository,
) -> None:
    _seed_brief(repo, mirrored=False)
    assert backfill_items(repo.conn)["items_created"] == 1
    again = backfill_items(repo.conn)
    assert again["items_created"] == 0
    assert again["already_present"] == 1
    assert again["skipped"] == 1
    assert repo.conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 1
    assert repo.conn.execute("SELECT COUNT(*) FROM content_versions").fetchone()[0] == 1


def test_backfill_reports_a_brief_it_cannot_classify_instead_of_inventing_a_state(
    repo: Repository,
) -> None:
    """No tuple of brief columns describes it, so nothing is written and the report says why."""
    _seed_brief(repo, status="queued")
    result = backfill_items(repo.conn)
    assert result["items_created"] == 0
    assert result["unlinked"] == 1
    assert result["skipped"] == 1
    assert "status='queued'" in result["notes"][0]
    assert repo.conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 0


def test_backfill_dry_run_writes_nothing(repo: Repository) -> None:
    _seed_brief(repo, mirrored=False)
    result = backfill_items(repo.conn, apply=False)
    assert result["items_created"] == 1
    assert result["dry_run"] is True
    assert repo.conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 0
    assert repo.conn.execute("SELECT COUNT(*) FROM content_versions").fetchone()[0] == 0


def test_backfill_dry_run_counts_what_is_already_there(repo: Repository) -> None:
    """A report whose numbers change depending on whether it is a report is worthless.

    The live check runs ``--dry-run`` first, against a database that has been in use for weeks,
    and reads "would create N" as the size of the job. Counting an already-mirrored brief as a
    creation made that number wrong on every run after the first.
    """
    _seed_brief(repo)
    result = backfill_items(repo.conn, apply=False)
    assert result["items_created"] == 0
    assert result["already_present"] == 1
    assert repo.conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 1


def test_backfill_claims_is_conservative_and_unique(repo: Repository) -> None:
    _seed_brief(repo)
    backfill_items(repo.conn)
    result = backfill_claims(repo.conn)
    # facts(1) + numbers(1) + quotes(1) + uncertainties(1)
    assert result["claims_created"] == 4
    by_kind: dict[str, set[str]] = {}
    for kind, status in repo.conn.execute("SELECT kind, status FROM evidence_claims"):
        by_kind.setdefault(str(kind), set()).add(str(status))
    # Seeding a claim is not verifying it. The wire copy behind this event does not contain any
    # of these sentences, so the ledger has nothing to stand behind them.
    assert by_kind["uncertain"] == {"unverified"}
    assert by_kind["quote"] == {"requires_human_review"}, (
        "a quoted line that no stored source contains is the model's words, not the record's"
    )
    assert result["predicted_status"] == {
        str(row[0]): int(row[1])
        for row in repo.conn.execute(
            "SELECT status, COUNT(*) FROM evidence_claims GROUP BY status"
        )
    }, "the report must describe the rows it actually wrote"
    assert result["links_created"] == 0
    assert backfill_claims(repo.conn)["claims_created"] == 0, "ids are deterministic"


def test_backfill_claims_dry_run_writes_nothing(repo: Repository) -> None:
    _seed_brief(repo)
    backfill_items(repo.conn)
    preview = backfill_claims(repo.conn, apply=False)
    assert preview["claims_created"] == 4
    assert table_counts(repo.conn)["evidence_claims"] == 0
    assert table_counts(repo.conn)["evidence_links"] == 0
    assert "dry run" in preview["note"]
    assert backfill_claims(repo.conn)["claims_created"] == 4, "the preview was not a partial apply"


def test_backfill_claims_survives_broken_context_json(repo: Repository) -> None:
    _seed_brief(repo)
    backfill_items(repo.conn)
    repo.conn.execute("UPDATE briefs SET context_json = 'not json'")
    assert backfill_claims(repo.conn)["claims_created"] == 0


# -- evidence graph -------------------------------------------------------


def test_evidence_links_cascade_with_their_claim(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO content_items (item_id, kind, created_at, updated_at)"
        " VALUES ('itm_e', 'brief', ?, ?)",
        (NOW, NOW),
    )
    repo.conn.execute(
        "INSERT INTO evidence_claims (claim_id, item_id, text, created_at, updated_at)"
        " VALUES ('clm_1', 'itm_e', 'Brent fell below $94.', ?, ?)",
        (NOW, NOW),
    )
    repo.conn.execute(
        "INSERT INTO citations (citation_id, url, article_id, quote, verification_status,"
        " created_at) VALUES ('cit_1', 'https://www.livemint.com/a', NULL,"
        " 'Brent fell below $94', 'verified_multi_source', ?)",
        (NOW,),
    )
    repo.conn.execute(
        "INSERT INTO evidence_links (claim_id, citation_id, quote, created_at)"
        " VALUES ('clm_1', 'cit_1', 'Brent fell below $94', ?)",
        (NOW,),
    )
    row = repo.conn.execute(
        "SELECT c.url, l.quote, l.method FROM evidence_links l"
        " JOIN citations c ON c.citation_id = l.citation_id WHERE l.claim_id='clm_1'"
    ).fetchone()
    assert row["url"].startswith("https://www.livemint.com")
    assert row["method"] == "exact-text-match"
    repo.conn.execute("DELETE FROM evidence_claims WHERE claim_id='clm_1'")
    assert repo.conn.execute("SELECT COUNT(*) FROM evidence_links").fetchone()[0] == 0
    assert repo.conn.execute("SELECT COUNT(*) FROM citations").fetchone()[0] == 1


def test_citation_url_is_a_natural_key(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO citations (citation_id, url, created_at) VALUES ('c1',"
        " 'https://www.sebi.gov.in/x', ?)",
        (NOW,),
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO citations (citation_id, url, created_at) VALUES ('c2',"
            " 'https://www.sebi.gov.in/x', ?)",
            (NOW,),
        )


def test_editorial_profile_defaults_to_proposed(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO editorial_profiles (profile_id, name, created_at, updated_at)"
        " VALUES ('prf_1', 'default', ?, ?)",
        (NOW, NOW),
    )
    row = repo.conn.execute("SELECT status, approved_at FROM editorial_profiles").fetchone()
    assert row["status"] == "proposed" and row["approved_at"] == ""


def test_seo_record_has_no_volume_or_ranking_columns(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO content_items (item_id, kind, created_at, updated_at)"
        " VALUES ('itm_s', 'brief', ?, ?)",
        (NOW, NOW),
    )
    repo.conn.execute(
        "INSERT INTO seo_records (item_id, score, updated_at) VALUES ('itm_s', 72, ?)",
        (NOW,),
    )
    columns = {str(r[1]) for r in repo.conn.execute("PRAGMA table_info(seo_records)")}
    assert not {
        "search_volume",
        "keyword_volume",
        "ranking_position",
        "position",
        "serp_position",
    } & columns
    row = repo.conn.execute(
        "SELECT keyword_data, ranking_data, measured_with FROM seo_records"
    ).fetchone()
    assert (row["keyword_data"], row["ranking_data"]) == ("not_connected", "not_connected")
    assert row["measured_with"] == "local-deterministic"


def test_video_scenes_are_ordered_and_cascade(repo: Repository) -> None:
    repo.conn.execute(
        "INSERT INTO video_projects (project_id, title, created_at, updated_at)"
        " VALUES ('vid_1', 'Weekly', ?, ?)",
        (NOW, NOW),
    )
    for position in (0, 1, 2):
        repo.conn.execute(
            "INSERT INTO video_scenes (scene_id, project_id, position, text)"
            " VALUES (?, 'vid_1', ?, 'card')",
            (f"scn_{position}", position),
        )
    with pytest.raises(sqlite3.IntegrityError):
        repo.conn.execute(
            "INSERT INTO video_scenes (scene_id, project_id, position) VALUES ('scn_x','vid_1',1)"
        )
    repo.conn.execute("DELETE FROM video_projects WHERE project_id='vid_1'")
    assert repo.conn.execute("SELECT COUNT(*) FROM video_scenes").fetchone()[0] == 0


# ------------------------------------------------------- the one non-additive change, and its guard

#: ``analytics_observations`` as it shipped on 2026-12-12, before ``term`` and ``page`` joined the
#: natural key. This is deliberately a second copy of the DDL rather than a call into the migration:
#: the point of the test is that a database which already exists in this shape ends up in the new one
#: intact, and that can only be shown by handing the migration a table that really looks like this.
_OBSERVATIONS_V1_SQL = """
CREATE TABLE analytics_observations (
    observation_id TEXT PRIMARY KEY,
    day           TEXT NOT NULL,
    item_id       TEXT NOT NULL DEFAULT '',
    brief_id      TEXT NOT NULL DEFAULT '',
    platform      TEXT NOT NULL DEFAULT 'website',
    metric        TEXT NOT NULL,
    value         REAL NOT NULL DEFAULT 0,
    unit          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL CHECK (source IN ('api', 'manual', 'imported')),
    collected_at  TEXT NOT NULL,
    observed_at   TEXT NOT NULL DEFAULT '',
    provider_id   TEXT NOT NULL DEFAULT '',
    origin        TEXT NOT NULL DEFAULT '',
    detail_json   TEXT NOT NULL DEFAULT '{}',
    cost_inr      REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    UNIQUE (day, item_id, brief_id, platform, metric, source)
)
"""

_V1_ROW = (
    "obs_v1_1",
    "2026-12-10",
    "art_x",
    "brf_x",
    "search",
    "impressions",
    400.0,
    "count",
    "api",
    "2026-12-10T06:00:00+00:00",
    "2026-12-10T05:00:00+00:00",
    "prov_search_console",
    "data/imports/gsc.csv",
    '{"rows": 2}',
    0,
)


def _as_v1_database() -> sqlite3.Connection:
    """A current-v5 database whose observations table is the shape from earlier the same day."""
    conn = connect(":memory:")
    conn.execute("DROP TABLE analytics_observations")
    conn.execute(_OBSERVATIONS_V1_SQL)
    columns = ", ".join("?" for _ in _V1_ROW)
    conn.execute(f"INSERT INTO analytics_observations VALUES ({columns})", _V1_ROW)
    conn.execute(
        "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
        " collected_at, platform, item_id, brief_id) VALUES"
        " ('obs_v1_2', '2026-12-11', 'ctr', 0.03, 'manual', '2026-12-11T06:00:00+00:00',"
        " 'search', 'art_x', 'brf_x')"
    )
    conn.commit()
    return conn


def test_a_v1_observations_table_gains_the_widening_columns_without_losing_rows() -> None:
    conn = _as_v1_database()
    assert not has_column(conn, "analytics_observations", "term")
    assert unique_key_columns(conn, "analytics_observations") == (
        "day", "item_id", "brief_id", "platform", "metric", "source"
    )
    outcome = migrate_v5(conn)
    assert "analytics_observations.rebuilt_for_term_and_page" in outcome["added_columns"]
    assert outcome["added_columns"].count("analytics_observations.term") == 1
    assert outcome["added_columns"].count("analytics_observations.page") == 1, (
        "both columns are ALTERed before the one rebuild copies them, so a v1 database is widened"
        " once rather than being rewritten twice in the same connect"
    )
    assert has_column(conn, "analytics_observations", "term")
    assert has_column(conn, "analytics_observations", "page")
    assert conn.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] == 2, (
        "the rebuild copies before it drops, so a row cannot be lost on the way"
    )
    row = conn.execute(
        "SELECT * FROM analytics_observations WHERE observation_id = 'obs_v1_1'"
    ).fetchone()
    assert row["term"] == "", "an old row was a total; the rebuild must not invent a query for it"
    assert row["page"] == "", (
        "the older collection never recorded which address its number belonged to, so the rebuild"
        " leaves it unclaimed rather than guessing one — an invented URL would look like a reported"
        " fact, which is the exact mistake this table exists to prevent"
    )
    assert (row["day"], row["item_id"], row["metric"], row["source"]) == (
        "2026-12-10", "art_x", "impressions", "api",
    )
    assert row["value"] == 400.0 and row["unit"] == "count"
    assert row["collected_at"] == "2026-12-10T06:00:00+00:00"
    assert row["provider_id"] == "prov_search_console"
    assert row["origin"] == "data/imports/gsc.csv"
    assert row["detail_json"] == '{"rows": 2}'
    assert conn.execute(
        "SELECT value FROM analytics_observations WHERE observation_id = 'obs_v1_2'"
    ).fetchone()[0] == 0.03


def test_the_rebuilt_key_holds_two_queries_where_the_old_one_held_one() -> None:
    conn = _as_v1_database()
    migrate_v5(conn)
    assert unique_key_columns(conn, "analytics_observations") == (
        "day", "item_id", "brief_id", "term", "page", "platform", "metric", "source"
    ), "a UNIQUE constraint cannot be ALTERed, which is the whole reason this migration rebuilds"
    for observation_id, term in (("obs_q1", "bail in india"), ("obs_q2", "anticipatory bail")):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, item_id, brief_id, term,"
            " platform, metric, value, source, collected_at) VALUES"
            " (?, '2026-12-12', 'art_x', 'brf_x', ?, 'search', 'impressions', 60, 'api',"
            " '2026-12-12T06:00:00+00:00')",
            (observation_id, term),
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] == 4
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, item_id, brief_id, term,"
            " platform, metric, value, source, collected_at) VALUES"
            " ('obs_dup', '2026-12-12', 'art_x', 'brf_x', 'bail in india', 'search',"
            " 'impressions', 70, 'api', '2026-12-12T07:00:00+00:00')"
        ), "widening the key must not have loosened it"


def test_the_rebuilt_key_holds_two_unmatchable_urls_too() -> None:
    """The reason ``page`` joined the key, shown as a constraint rather than as a sentence.

    Two rows with no item and no brief are the ordinary shape of an import that covers a tag page or
    an old article, and under the six-column key the second one replaced the first.
    """
    conn = _as_v1_database()
    migrate_v5(conn)
    for observation_id, page in (
        ("obs_u1", "https://mohiths-brief.example/tag/bail/"),
        ("obs_u2", "https://mohiths-brief.example/2024/05/an-old-piece/"),
    ):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
            " collected_at, platform, item_id, brief_id, page) VALUES"
            " (?, '2026-12-12', 'clicks', 6, 'imported', '2026-12-12T06:00:00+00:00',"
            " 'search', '', '', ?)",
            (observation_id, page),
        )
    conn.commit()
    stored = conn.execute(
        "SELECT page, value FROM analytics_observations WHERE observation_id IN"
        " ('obs_u1', 'obs_u2') ORDER BY page"
    ).fetchall()
    assert [row["value"] for row in stored] == [6.0, 6.0], (
        "both URLs kept their own row; the collision this column exists to end would have left one"
    )
    assert len(stored) == 2
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
            " collected_at, platform, page) VALUES"
            " ('obs_u3', '2026-12-12', 'clicks', 8, 'imported', '2026-12-12T07:00:00+00:00',"
            " 'search', 'https://mohiths-brief.example/tag/bail/')"
        ), "one row per (day, URL, metric, source) still, so a re-collection updates instead of piling up"


def test_the_rebuild_costs_nothing_and_keeps_every_other_rule() -> None:
    conn = _as_v1_database()
    migrate_v5(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
            " collected_at, cost_inr) VALUES ('obs_paid', '2026-12-12', 'clicks', 1, 'api',"
            " '2026-12-12T06:00:00+00:00', 5)"
        ), "cost_inr = 0 is a schema CHECK; a rebuild that dropped it would silently permit a paid call"
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
            " collected_at) VALUES ('obs_lie', '2026-12-12', 'clicks', 1, 'guessed',"
            " '2026-12-12T06:00:00+00:00')"
        ), "the three honest words survive the swap, because the constraint is on the table not the code"
    shapes = [
        tuple(line[2] for line in conn.execute(f"PRAGMA index_info('{row[1]}')").fetchall())
        for row in conn.execute("PRAGMA index_list(analytics_observations)").fetchall()
    ]
    assert ("item_id", "platform", "observed_at") in shapes, "the trend index is recreated, not lost"
    assert ("day", "metric") in shapes


def test_a_database_widened_for_term_only_is_widened_for_page_too() -> None:
    """The intermediate shape, because it is the one a machine built earlier today really holds.

    A database that already went through the ``term`` rebuild has the seven-column key and a ``page``
    column that nothing fills. Only reading the live key can tell those two states apart, so the guard
    is written against the key and this case is what proves it: a rebuild that fired on the column's
    presence would leave such a database unable to hold two unmapped URLs.
    """
    conn = _as_v1_database()
    migrate_v5(conn)
    conn.execute("DROP TABLE analytics_observations")
    conn.execute(
        """
        CREATE TABLE analytics_observations (
            observation_id TEXT PRIMARY KEY,
            day           TEXT NOT NULL,
            item_id       TEXT NOT NULL DEFAULT '',
            brief_id      TEXT NOT NULL DEFAULT '',
            term          TEXT NOT NULL DEFAULT '',
            platform      TEXT NOT NULL DEFAULT 'website',
            metric        TEXT NOT NULL,
            value         REAL NOT NULL DEFAULT 0,
            unit          TEXT NOT NULL DEFAULT '',
            source        TEXT NOT NULL CHECK (source IN ('api', 'manual', 'imported')),
            collected_at  TEXT NOT NULL,
            observed_at   TEXT NOT NULL DEFAULT '',
            provider_id   TEXT NOT NULL DEFAULT '',
            origin        TEXT NOT NULL DEFAULT '',
            detail_json   TEXT NOT NULL DEFAULT '{}',
            cost_inr      REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
            UNIQUE (day, item_id, brief_id, term, platform, metric, source)
        )
        """
    )
    conn.execute(
        "INSERT INTO analytics_observations (observation_id, day, metric, value, source,"
        " collected_at, platform, item_id, brief_id, term) VALUES"
        " ('obs_seven', '2026-12-12', 'impressions', 220, 'api', '2026-12-12T06:00:00+00:00',"
        " 'search', '', '', 'bail in india')"
    )
    conn.commit()
    assert not has_column(conn, "analytics_observations", "page")
    outcome = migrate_v5(conn)
    assert outcome["added_columns"] == [
        "analytics_observations.page",
        "analytics_observations.rebuilt_for_page",
    ], "only the widening that is actually missing is reported as having happened"
    assert unique_key_columns(conn, "analytics_observations") == (
        "day", "item_id", "brief_id", "term", "page", "platform", "metric", "source"
    )
    row = conn.execute(
        "SELECT * FROM analytics_observations WHERE observation_id = 'obs_seven'"
    ).fetchone()
    assert row["term"] == "bail in india" and row["value"] == 220.0, (
        "the second rebuild carries the first one's work across, including the query it was keyed on"
    )


def test_a_rebuilt_table_is_the_shape_a_fresh_one_is() -> None:
    """The migration carries a second copy of this DDL on purpose; this is what keeps them agreeing.

    :func:`ensure_observation_key` cannot reuse ``MIGRATION_V5_SQL`` — that script creates the table
    ``IF NOT EXISTS`` under its own name — so the shape is written twice. Written twice, it can drift
    twice, and drift here means a rebuilt database that quietly differs from a new one. Comparing the
    live columns of both closes the gap without trusting a comment.
    """
    def shape(conn: sqlite3.Connection) -> tuple[Any, ...]:
        columns = tuple(
            (str(r[1]), str(r[2]).upper(), int(r[3]), r[4], int(r[5]))
            for r in conn.execute("PRAGMA table_info(analytics_observations)").fetchall()
        )
        indexes = tuple(
            sorted(
                (
                    int(row[2]),
                    str(row[3]),
                    tuple(
                        str(item[2])
                        for item in conn.execute(f"PRAGMA index_info('{row[1]}')").fetchall()
                    ),
                )
                for row in conn.execute("PRAGMA index_list(analytics_observations)").fetchall()
            )
        )
        return columns, indexes

    fresh = connect(":memory:")
    rebuilt = _as_v1_database()
    migrate_v5(rebuilt)
    assert shape(rebuilt) == shape(fresh), (
        "the rebuilt table must not differ from a fresh one in a column, a type, a default,"
        " a NOT NULL, a CHECK or an index"
    )
    again = _as_v1_database()
    first = migrate_v5(again)
    second = migrate_v5(again)
    assert "analytics_observations.rebuilt_for_term_and_page" in first["added_columns"]
    assert "analytics_observations.rebuilt_for_term_and_page" not in second["added_columns"], (
        "idempotence: a database already on the eight-column key is left alone, so a reconnect on"
        " every CLI call cannot rebuild the table twice a minute"
    )
    assert second["added_columns"] == []
    assert shape(again) == shape(fresh)
    fresh.close()
    rebuilt.close()
    again.close()
