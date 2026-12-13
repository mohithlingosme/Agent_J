"""The Editorial Learning Agent: it proposes profile diffs from measured edits, and stops there.

:mod:`lexbrief.analytics.learning` is the second half of the plan's Phase 7 sentence — "the Editorial
Learning Agent proposes profile diffs; you approve or reverse them; approved articles are never
rewritten". What it is allowed to claim is what these tests hold it to:

1. **Nothing lives without a person.** A proposal may be written by any name, because proposing is what
   the automation is for; an approval may only be signed by a name that is not on the automation list,
   and every name this build writes with is on it.
2. **A number comes from measured rows or not at all.** The band is the owner's own middle range widened
   and clipped, and ``n`` counts measurements rather than movements — a rewrite that left a field alone
   is still a measurement of it.
3. **§19 is enforced before a recommendation appears.** A thin sample, or a sample from one article, is
   reported and withheld; an empty database says so plainly instead of proposing zeros.
4. **The owner's sentences corroborate or veto, never create.** A contradiction is printed as a
   contradiction rather than averaged, a machine's own summary cannot veto a number, and the same
   sentence said four times reads as one sentence said four times.
5. **A decided field is not nagged about**, a reversal restores the number that was actually live, and a
   reversal that would overwrite a later approval is refused.
6. **The cycle never touches the articles.** ``content_items``, ``content_versions`` and
   ``content_states`` are byte-identical across propose → approve → reject → reverse, which is the
   difference between learning a house style and rewriting somebody's published work.
7. **A dry run answers the same question the real run will**, down to which sentences it can read.
8. **No model call, no socket, no cost.** Every row is written with ``cost_inr = 0``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import urllib.parse
import urllib.request

import pytest

from lexbrief import evaluation
from lexbrief.ai import prompts
from lexbrief.analytics import learning, reports
from lexbrief.content import feedback, items, lifecycle, profiles
from lexbrief.distribute import http
from lexbrief.storage.repo import connect

LOOPS = {"127.0.0.1", "localhost", "::1"}
OWNER_NAME = "Mohit"
NOVEMBER = ("2026-11-01T09:00:00+00:00", "2026-11-02T09:00:00+00:00")
DECEMBER = ("2026-12-01T09:00:00+00:00", "2026-12-02T09:00:00+00:00")

#: Content tables: the learner reads them and must never write them.
CONTENT_TABLES = ("content_items", "content_versions", "content_states")
#: Ledger tables: the learner writes these, so a dry run has to leave them untouched.
LEDGER_TABLES = ("editorial_feedback", "editorial_profiles", "profile_proposals")

#: The agent's own shape, and the shape the owner keeps overwriting it with. Every number here is the
#: measured value, because :func:`brief` builds text to match rather than describing an intention.
AGENT_BRIEF = {
    "headline": 12,
    "lead": 40,
    "what": 200,
    "why": 80,
    "points": 4,
    "caveats": 2,
    "paragraphs": 4,
    "sentences": 2,
}
OWNER_BRIEF = {
    "headline": 6,
    "lead": 30,
    "what": 150,
    "why": 70,
    "points": 3,
    "caveats": 1,
    "paragraphs": 3,
    "sentences": 2,
}

PROMPT_CONTEXT = {"event": "the regulator opened a consultation on data retention"}
PROMPT_IDS = ["art_seeder_1", "art_seeder_2"]


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch):
    """Learning runs between briefs on an 8 GB laptop, so a request here is a bug, not a feature."""
    real = urllib.request.urlopen

    def guarded_transport(*args, **kwargs):  # noqa: ANN001, ARG001
        raise AssertionError("the learning agent opened a real socket")

    def guarded_urlopen(url, *args, **kwargs):  # noqa: ANN001
        host = urllib.parse.urlsplit(str(getattr(url, "full_url", url))).hostname or ""
        if host in LOOPS:
            return real(url, *args, **kwargs)
        raise AssertionError(f"the learning agent tried to fetch {host!r}")

    monkeypatch.setattr(http, "_urlopen", guarded_transport)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def store(conn):
    return items.ContentStore(conn)


# -- seeding -----------------------------------------------------------------------------------------


def words(count: int, *, start: int = 1) -> str:
    return " ".join(f"word{start + index}" for index in range(count))


def brief(
    *,
    headline: int = 12,
    lead: int = 40,
    what: int = 200,
    why: int = 80,
    points: int = 4,
    caveats: int = 2,
    paragraphs: int = 4,
    sentences: int = 2,
) -> dict[str, object]:
    """Text whose measured counts are exactly the numbers asked for."""
    per_sentence = max(1, lead // max(1, sentences))
    lead_text = "".join(
        words(per_sentence, start=700 + index) + ". " for index in range(sentences)
    ).strip()
    blocks = [
        words(max(10, what // paragraphs), start=1000 + index * 60) for index in range(paragraphs)
    ]
    return {
        "headline": words(headline, start=20),
        "lead": lead_text,
        "what_happened": "\n\n".join(blocks),
        "body": lead_text + "\n\n" + "\n\n".join(blocks),
        "why_it_matters": words(why, start=400),
        "key_points_json": json.dumps([words(9, start=500 + index) for index in range(points)]),
        "caveats_json": json.dumps([words(8, start=600 + index) for index in range(caveats)]),
        "source_article_ids_json": "[]",
    }


def _stamp(conn: sqlite3.Connection, item_id: str, version: int, moment: str) -> None:
    """Set a version's date, which :meth:`add_version` always stamps as now.

    The window a batch reads is a date question, so a fixture needs stored dates rather than only
    "today", and an ``UPDATE`` on a version row is the one place a test may write directly.
    """
    conn.execute(
        "UPDATE content_versions SET created_at = ? WHERE item_id = ? AND version = ?",
        (moment, item_id, version),
    )
    conn.commit()


def owner_version(
    store: items.ContentStore, conn: sqlite3.Connection, item_id: str, version: int, **changes
) -> None:
    """Another owner rewrite, stamped in the past, on top of whatever the item already holds."""
    numbers = {**OWNER_BRIEF, **changes}
    store.add_version(item_id, author="owner", model="", prompt_version="", **brief(**numbers))
    _stamp(conn, item_id, version, NOVEMBER[1])


def rewrite(
    store: items.ContentStore,
    conn: sqlite3.Connection,
    *,
    index: int,
    owner: dict[str, int] | None = None,
    when: tuple[str, str] = NOVEMBER,
    reject: str = "",
) -> str:
    """One item the agent drafted and — when asked — the owner overwrote, which is the evidence.

    With ``owner=None`` the item holds only the agent's version, and the learner has to treat it as
    unmeasured rather than as a rewrite that changed nothing.
    """
    item_id = str(
        store.create(
            title=f"Regulator weighs the retention rule {index}",
            domain="courts",
            state=lifecycle.DRAFTING,
            actor="pipeline",
            reason="the nightly run drafted this item",
        )["item_id"]
    )
    store.add_version(
        item_id, author="agent", model="deepseek-r1", prompt_version="brief-v3", **brief(**AGENT_BRIEF)
    )
    _stamp(conn, item_id, 1, when[0])
    if owner is None:
        return item_id
    numbers = {**OWNER_BRIEF, **owner}
    store.add_version(item_id, author="owner", model="", prompt_version="", **brief(**numbers))
    _stamp(conn, item_id, 2, when[1])
    store.transition(item_id, lifecycle.EDITING, actor=OWNER_NAME, reason="opened it in the panel")
    if reject:
        store.transition(item_id, lifecycle.REJECTED, actor=OWNER_NAME, reason=reject)
    return item_id


def seed(conn: sqlite3.Connection, store: items.ContentStore, count: int, **kwargs) -> list[str]:
    """``count`` rewrites in a row, optionally starting from a given index."""
    first = int(kwargs.pop("index", 0))
    kwargs.setdefault("owner", {})
    return [
        rewrite(store, conn, index=first + step, **kwargs) for step in range(max(0, count))
    ]


def snapshot(conn: sqlite3.Connection, tables: tuple[str, ...]) -> dict[str, str]:
    out: dict[str, str] = {}
    for table in tables:
        rows = [dict(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()]  # noqa: S608
        out[table] = hashlib.sha256(
            json.dumps(rows, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
    return out


def proposals_by_field(result: dict) -> dict[str, dict]:  # noqa: ANN001, ANN201
    """The diffs a run is asking about, by field, because a test reads one field at a time."""
    return {entry["field"]: entry for entry in result["proposals"]}


def held_by_field(result: dict) -> dict[str, dict]:  # noqa: ANN001, ANN201
    """The fields a run measured and withheld, with the reason it says why."""
    return {entry["field"]: entry for entry in result["held"]}


# -- the contract --------------------------------------------------------------------------------


def test_the_ledger_agrees_with_the_registry_the_prompt_and_the_rubric():
    """A profile field the prompt cannot render, or a rubric number that disagrees, is a drift bug."""
    assert learning.check_contract() == []
    assert profiles.check_registry(rubric_defaults=evaluation.DEFAULT_THRESHOLDS) == []
    assert set(learning.UNITS) == set(profiles.FIELDS)
    for field, pair in prompts.VOICE_DEFAULTS.items():
        assert list(pair) == profiles.FIELDS[field]["default"], field
    base = profiles.defaults()
    for field, pair in evaluation.DEFAULT_THRESHOLDS.items():
        if isinstance(pair, list) and field in base:
            assert base[field] == list(pair), field
    # The derived repair band is the one number two modules read without being asked for it.
    assert base["acceptable_words"] == evaluation.DEFAULT_THRESHOLDS["acceptable_words"]
    assert learning.DEFAULT_MINIMUM_N == reports.DEFAULT_MINIMUM_N
    assert learning.MINIMUM_PIECES == reports.MINIMUM_UNITS
    assert learning.DEFAULT_ACTOR in profiles.AUTOMATION_ACTORS


# -- measuring --------------------------------------------------------------------------------


def test_a_band_is_the_owner_s_middle_range_widened_and_clipped():
    assert learning.band_for("headline_words", 6, 6) == [4, 7]
    assert learning.band_for("headline_words", 6, 12) == [6, 12]
    # Widening happens around the middle, so a cluster at one end does not slide the band sideways.
    assert learning.band_for("lead_sentences", 2, 2) == [1, 2]
    # The hard span is a wall rather than a suggestion: no proposal is printed outside it.
    assert learning.band_for("caveats", 0, 0) == [0, 1]
    assert learning.band_for("lead_words", 11, 12) == [10, 25]
    assert learning.band_for("headline_words", 2, 2) == [2, 5]
    assert learning.min_span("headline_words") == 3
    assert learning.min_span("key_points") == 1


def test_n_counts_measurements_and_the_movements_add_up(conn, store):
    seed(conn, store, 3)
    data = learning.sample(conn)
    assert data["pairs"] == 3 and data["pieces"] == 3
    for field, stats in data["measured"].items():
        assert stats["n"] == 3, field
        assert stats["trims"] + stats["expands"] + stats["unchanged"] == stats["n"], field
    headline = data["measured"]["headline_words"]
    assert headline["trims"] == 3 and headline["expands"] == 0
    # The agent's numbers are context: they cannot drag the band toward what the model was handed.
    assert headline["owner_values"] == [6, 6, 6]
    assert headline["agent_values"] == [12, 12, 12]
    assert headline["low"] == headline["high"] == 6


def test_an_agent_version_under_an_agent_version_is_not_a_rewrite(conn, store):
    item_id = rewrite(store, conn, index=0, owner=None)
    store.add_version(
        item_id, author="agent", model="deepseek-r1", prompt_version="brief-v3", **brief(**OWNER_BRIEF)
    )
    _stamp(conn, item_id, 2, NOVEMBER[1])
    data = learning.sample(conn)
    assert data["pairs"] == 0
    assert data["owner_versions"] == 0


def test_an_owner_version_with_nothing_under_it_is_reported_as_unpaired(conn, store):
    item_id = str(store.create(title="A brief the owner wrote from scratch", domain="courts")["item_id"])
    store.add_version(item_id, author="owner", model="", prompt_version="", **brief(**OWNER_BRIEF))
    data = learning.sample(conn)
    assert data["pairs"] == 0
    assert data["unpaired"] == 1


# -- the gates --------------------------------------------------------------------------------


def test_fewer_measurements_than_the_threshold_recommend_nothing(conn, store):
    """§19, as the plan words it: a single post proves nothing, so the number has to wait."""
    seed(conn, store, 4)
    result = learning.propose(conn, apply=False)
    assert result["proposals"] == []
    assert {entry["status"] for entry in result["held"]} == {"held"}
    assert "fewer than 5 owner rewrite(s)" in result["empty_reason"]
    assert "§19" in result["empty_reason"]
    assert learning.summary(conn)["waiting"] == 0

    seed(conn, store, 1, index=9)
    again = learning.propose(conn, apply=True)
    assert again["proposals"], "five measurements across five pieces is enough to ask a question"
    assert all(entry["minimum_n"] == learning.DEFAULT_MINIMUM_N for entry in again["proposals"])


def test_five_measurements_from_one_article_are_not_a_house_style(conn, store):
    item_id = seed(conn, store, 1)[0]
    for version in range(3, 7):
        owner_version(store, conn, item_id, version)
    result = learning.propose(conn, apply=False)
    assert result["proposals"] == []
    entry = held_by_field(result)["headline_words"]
    assert entry["status"] == "held"
    assert entry["n"] == 5 and entry["pieces"] == 1
    assert "one piece" in entry["reason"]


def test_an_empty_database_says_there_is_nothing_to_learn_from(conn):
    result = learning.propose(conn, apply=True)
    assert result["proposals"] == [] and result["written"] == 0
    assert "no owner rewrite" in result["empty_reason"]
    assert learning.summary(conn)["pairs"] == 0
    assert "no diff is waiting" in "\n".join(learning.explain(conn))


# -- proposing --------------------------------------------------------------------------------


def test_a_dry_run_writes_nothing_anywhere(conn, store):
    seed(conn, store, 4, reject="the lead was still too long for a brief")
    before = snapshot(conn, CONTENT_TABLES + LEDGER_TABLES)
    result = learning.propose(conn, minimum_n=3, apply=False)
    assert result["apply"] is False
    assert result["written"] == 0
    assert result["capture"]["apply"] is False
    assert result["capture"]["edits"]["would_record"]
    assert snapshot(conn, CONTENT_TABLES + LEDGER_TABLES) == before
    # A dry run still returns the diffs it would have written, or it cannot be reviewed before running.
    assert proposals_by_field(result)["headline_words"]["to"] == [4, 7]


def test_a_run_proposes_one_row_per_field_and_makes_nothing_live(conn, store):
    seed(conn, store, 4)
    content = snapshot(conn, CONTENT_TABLES)
    profile = snapshot(conn, ("editorial_profiles",))
    result = learning.propose(conn, minimum_n=3, apply=True)
    fields = proposals_by_field(result)
    assert fields["headline_words"]["to"] == [4, 7]
    assert fields["lead_words"]["to"] == [22, 37]
    assert fields["caveats"]["to"] == [0, 1]
    assert set(fields) == set(profiles.FIELDS) - {"lead_sentences"}
    assert held_by_field(result)["lead_sentences"]["status"] == "no_change"

    rows = learning.diffs(conn, batch_id=result["batch"], status="proposed")
    assert {row["field"] for row in rows} == set(fields)
    assert all(row["actor"] == learning.DEFAULT_ACTOR for row in rows)
    assert all(row["status"] == "proposed" for row in rows)
    assert all(row["cost_inr"] == 0 for row in rows)
    # Nothing is live: proposing writes the ledger, and only an approval writes a profile.
    assert profiles.is_default(conn)
    assert result["profile_row_exists"] is False
    assert snapshot(conn, CONTENT_TABLES) == content
    assert snapshot(conn, ("editorial_profiles",)) == profile


def test_the_evidence_of_a_diff_is_the_rows_it_was_measured_from(conn, store):
    made = seed(conn, store, 4)
    result = learning.propose(conn, minimum_n=3, apply=True)
    entry = proposals_by_field(result)["headline_words"]
    edits = [item for item in entry["evidence"] if item["kind"] == "edit"]
    assert [item["item_id"] for item in edits] == sorted(made)
    for item in edits:
        assert (item["from_version"], item["to_version"]) == (1, 2)
        assert (item["agent"], item["owner"], item["moved"]) == (12, 6, -6)
        assert item["feedback_id"]
        assert item["at"].startswith("2026-11-02")
    # The same pair count the header prints, so a diff's numbers and its evidence cannot drift apart.
    assert len(edits) == entry["sample_size"] == result["sample"]["pairs"]


def test_a_batch_with_nothing_to_propose_stores_no_rows(conn, store):
    seed(conn, store, 4)
    first = learning.propose(conn, minimum_n=3, apply=True)
    for entry in first["proposals"]:
        learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
    stored = len(learning.diffs(conn, limit=0))
    again = learning.propose(conn, minimum_n=3, apply=True)
    assert again["proposals"] == []
    assert again["empty_reason"]
    assert len(learning.diffs(conn, limit=0)) == stored
    assert {entry["status"] for entry in again["held"]} == {"no_change"}
    assert learning.summary(conn)["waiting"] == 0


def test_proposing_twice_over_the_same_window_restates_rather_than_duplicates(conn, store):
    seed(conn, store, 4)
    first = learning.propose(conn, minimum_n=3, apply=True)
    ids = {entry["proposal_id"] for entry in first["proposals"]}
    second = learning.propose(conn, minimum_n=3, apply=True)
    assert second["batch"] == first["batch"]
    assert {entry["proposal_id"] for entry in second["proposals"]} == ids
    assert len(learning.diffs(conn, limit=0)) == len(ids)

    # A decided row is the owner's answer, so a restatement has to leave it alone.
    headline = proposals_by_field(first)["headline_words"]["proposal_id"]
    learning.decide(conn, headline, "reject", actor=OWNER_NAME, reason="not that tight")
    learning.propose(conn, minimum_n=3, apply=True)
    row = dict(
        conn.execute(
            "SELECT status, reason, detail_json FROM profile_proposals WHERE proposal_id = ?",
            (headline,),
        ).fetchone()
    )
    assert row["status"] == "rejected"
    assert json.loads(dict(row)["detail_json"])["decision"]["reason"] == "not that tight"
    assert "4-16 → 4-7 words" in row["reason"], "the restatement overwrote a decided diff's evidence"


def test_the_prompt_only_moves_when_a_person_says_so(conn, store):
    def prompt() -> str:
        return prompts.brief_prompt(
            context=PROMPT_CONTEXT, article_ids=PROMPT_IDS, voice=profiles.voice(conn)["live"]
        )

    seed(conn, store, 4)
    untouched = prompt()
    assert "4-16 words" in untouched

    learning.propose(conn, minimum_n=3, apply=True)
    assert prompt() == untouched, "a proposed diff must not change what the generator is asked for"
    assert profiles.prompt_suffix(conn) == ""

    entry = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))["headline_words"]
    learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
    moved = prompt()
    assert moved != untouched
    assert "4-7 words" in moved
    assert "4-16 words" not in moved
    assert profiles.prompt_suffix(conn) == "+voice:house-style"


# -- the owner's words -----------------------------------------------------------------------------


def test_a_sentence_that_asks_for_the_opposite_is_reported_not_resolved(conn, store):
    seed(conn, store, 4)
    feedback.record(
        conn, kind="note", text="add more caveats, this brief has too few of them", actor=OWNER_NAME
    )
    result = learning.propose(conn, minimum_n=3, apply=False)
    entry = held_by_field(result)["caveats"]
    assert entry["status"] == "conflict"
    assert "the numbers point one way and the owner's words the other" in entry["reason"]
    assert "asks for more" in entry["reason"]
    assert "0-1 caveats" in entry["reason"]
    assert any("add more caveats" in quote for quote in entry["quotes"])
    assert "caveats" not in proposals_by_field(result)
    # The numbers still get to speak for the fields nobody has contradicted.
    assert "headline_words" in proposals_by_field(result)


def test_the_same_sentence_said_four_times_prints_once_with_a_count(conn, store):
    seed(conn, store, 4, reject="the lead was still too long for a brief")
    result = learning.propose(conn, minimum_n=3, apply=True)
    assert result["capture"]["verdicts"]["recorded"] == 4
    notes = learning.word_notes(
        conn, "body_words", rows=learning.memory_rows(conn, result["capture"])
    )
    assert len(notes["hits"]) == 4
    assert notes["direction"] == -1
    assert notes["quotes"] == [
        f'{OWNER_NAME}: "rejected: the lead was still too long for a brief" ×4'
    ]
    # A captured verdict is credited to the person who typed the reason, not to the pass that copied it.
    assert feedback.counts(conn)["by_actor"][OWNER_NAME] == 4
    assert feedback.counts(conn)["by_actor"]["owner"] == 4


def test_a_machines_own_summary_of_the_numbers_cannot_veto_a_number(conn, store):
    """An ``edit`` row names every field that moved, so reading it as an opinion would be circular."""
    seed(conn, store, 4)
    captured = feedback.capture(conn, apply=True)
    assert captured["edits"]["recorded"] == 4
    rows = learning.memory_rows(conn, captured)
    for field in profiles.FIELDS:
        notes = learning.word_notes(conn, field, rows=rows)
        assert [hit for hit in notes["hits"] if hit["kind"] == "edit"] == []
        assert notes["direction"] == 0 and notes["conflict"] is False
    assert learning.propose(conn, minimum_n=3, apply=False)["proposals"], "the edits still count as data"

    # The same guard covers a sentence stored under an automation name: the pipeline describing its own
    # error is a log line, not an owner asking for shorter paragraphs.
    feedback.record(
        conn,
        kind="verdict",
        text="rejected: the paragraphs are far too long, cut them",
        actor="learning-agent",
    )
    notes = learning.word_notes(conn, "what_happened_paragraphs", rows=learning.memory_rows(conn))
    assert notes["hits"] == []


def test_a_dry_run_reads_the_memory_the_real_run_will_have(conn, store):
    """A contradiction that only becomes a row during the run has to be visible before it."""
    seed(conn, store, 4, reject="the caveats are thin, go longer and add more of them")
    dry = learning.propose(conn, minimum_n=3, apply=False)
    statuses = {entry["field"]: entry["status"] for entry in dry["held"]}
    assert statuses.get("caveats") == "conflict", "a fresh verdict was invisible to the dry run"
    wet = learning.propose(conn, minimum_n=3, apply=True)
    assert {entry["field"]: entry["status"] for entry in wet["held"]} == statuses
    assert [entry["quotes"] for entry in wet["held"] if entry["field"] == "caveats"] == [
        entry["quotes"] for entry in dry["held"] if entry["field"] == "caveats"
    ]


# -- deciding --------------------------------------------------------------------------------


def test_only_a_person_may_make_a_number_live(conn, store):
    seed(conn, store, 4)
    entry = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))["headline_words"]
    before = snapshot(conn, CONTENT_TABLES + LEDGER_TABLES)
    refused: list[str] = []
    for actor in sorted(profiles.AUTOMATION_ACTORS):
        with pytest.raises(learning.LearningError) as error:
            learning.decide(conn, entry["proposal_id"], "approve", actor=actor)
        assert error.value.kind == "not_the_owner", actor
        refused.append(actor)
    assert "learning-agent" in refused and len(refused) == len(profiles.AUTOMATION_ACTORS)
    with pytest.raises(learning.LearningError) as blank:
        learning.decide(conn, entry["proposal_id"], "approve", actor="   ")
    assert blank.value.kind == "not_the_owner"

    assert snapshot(conn, CONTENT_TABLES + LEDGER_TABLES) == before
    assert profiles.is_default(conn)

    decided = learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
    assert decided["status"] == "approved"
    assert profiles.voice(conn)["live"]["headline_words"] == [4, 7]


def test_approving_writes_the_house_style_and_rewrites_no_article(conn, store):
    seed(conn, store, 4)
    content = snapshot(conn, CONTENT_TABLES)
    result = learning.propose(conn, minimum_n=3, apply=True)
    entry = proposals_by_field(result)["headline_words"]
    decided = learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)

    live = profiles.voice(conn)
    assert live["approved"] is True
    assert live["changed"] == ["headline_words"]
    assert "approved profile" in live["source"]
    assert decided["applied"]["before"]["headline_words"] == [4, 16]
    assert decided["applied"]["after"]["headline_words"] == [4, 7]
    assert decided["applied"]["actor"] == OWNER_NAME
    assert decided["applied"]["batch"] == result["batch"]
    assert snapshot(conn, CONTENT_TABLES) == content, "approved articles are never rewritten"

    history = profiles.history(conn, name=profiles.DEFAULT_PROFILE)
    assert len(history) == len(result["proposals"])
    row = [item for item in history if item["field"] == "headline_words"][0]
    assert row["status"] == "approved"
    assert row["detail"]["decision"]["actor"] == OWNER_NAME


def test_rejecting_a_diff_changes_its_status_and_the_ledger_only(conn, store):
    seed(conn, store, 4)
    result = learning.propose(conn, minimum_n=3, apply=True)
    content = snapshot(conn, CONTENT_TABLES + ("editorial_profiles",))
    entry = proposals_by_field(result)["lead_words"]
    decided = learning.decide(
        conn, entry["proposal_id"], "reject", actor=OWNER_NAME, reason="the lead can stay longer"
    )
    assert decided["status"] == "rejected"
    assert decided["applied"] == {}
    assert profiles.is_default(conn)
    assert conn.execute("SELECT COUNT(*) AS n FROM editorial_profiles").fetchone()["n"] == 0
    stored = [row for row in learning.diffs(conn, limit=0) if row["field"] == "lead_words"]
    assert stored[0]["detail"]["decision"]["reason"] == "the lead can stay longer"
    # The reason the diff was *proposed* stays as it was measured: a decision is appended to the detail
    # rather than overwriting the arithmetic that produced the number.
    assert "lead length: 35-60 → 22-37 words" in stored[0]["reason"]
    # The memory a rejected diff read stays unmarked: it is still evidence nobody has acted on.
    assert feedback.counts(conn)["unapplied"] == 4
    assert snapshot(conn, CONTENT_TABLES + ("editorial_profiles",)) == content


def test_reversing_puts_back_the_number_that_was_live_before(conn, store):
    seed(conn, store, 4)
    entry = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))["headline_words"]
    learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
    assert profiles.voice(conn)["live"]["headline_words"] == [4, 7]

    # A reversal reads ``from_value`` off the row instead of recomputing anything, so the number it
    # restores is the one the profile held when the diff was written — even if this build's default has
    # since changed. Editing the column is the only way to show which of the two is read.
    conn.execute(
        "UPDATE profile_proposals SET from_value = ? WHERE proposal_id = ?",
        (json.dumps([3, 9]), entry["proposal_id"]),
    )
    conn.commit()
    back = learning.decide(conn, entry["proposal_id"], "reverse", actor=OWNER_NAME)
    assert back["status"] == "reversed"
    assert back["applied"]["after"]["headline_words"] == [3, 9]
    assert profiles.voice(conn)["live"]["headline_words"] == [3, 9]

    with pytest.raises(learning.LearningError) as twice:
        learning.decide(conn, entry["proposal_id"], "reverse", actor=OWNER_NAME)
    assert twice.value.kind == "nothing_to_reverse"


def test_a_decided_field_is_not_asked_again_in_the_same_terms(conn, store):
    seed(conn, store, 4)
    entry = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))["headline_words"]
    learning.decide(conn, entry["proposal_id"], "reject", actor=OWNER_NAME, reason="no")

    again = learning.propose(conn, minimum_n=3, apply=True)
    held = held_by_field(again)["headline_words"]
    assert held["status"] == "suppressed"
    assert "already rejected" in held["reason"]
    assert entry["proposal_id"] in held["reason"]
    assert "headline_words" not in proposals_by_field(again)
    assert all(row["field"] != "headline_words" for row in learning.diffs(conn, status="proposed"))


def test_reversing_a_superseded_approval_is_refused(conn, store):
    seed(conn, store, 4)
    autumn = learning.propose(conn, minimum_n=3, until="2026-11-30", apply=True)
    first = proposals_by_field(autumn)["headline_words"]
    learning.decide(conn, first["proposal_id"], "approve", actor=OWNER_NAME)

    seed(conn, store, 3, index=20, owner={"headline": 9}, when=DECEMBER)
    winter = learning.propose(conn, minimum_n=3, apply=True)
    second = proposals_by_field(winter)["headline_words"]
    assert second["to"] == [6, 9], "a wider window has to reach a different number"
    learning.decide(conn, second["proposal_id"], "approve", actor=OWNER_NAME)
    assert profiles.voice(conn)["live"]["headline_words"] == [6, 9]

    with pytest.raises(learning.LearningError) as refused:
        learning.decide(conn, first["proposal_id"], "reverse", actor=OWNER_NAME)
    assert refused.value.kind == "superseded"
    assert second["proposal_id"] in str(refused.value)
    assert profiles.voice(conn)["live"]["headline_words"] == [6, 9]


def test_bad_words_unknown_ids_and_an_unowned_field_are_refused(conn, store):
    seed(conn, store, 4)
    entry = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))["headline_words"]
    with pytest.raises(learning.LearningError) as verdict:
        learning.decide(conn, entry["proposal_id"], "shelve", actor=OWNER_NAME)
    assert verdict.value.kind == "bad_verdict"
    with pytest.raises(learning.LearningError) as missing:
        learning.decide(conn, "prp_nonexistent", "approve", actor=OWNER_NAME)
    assert missing.value.kind == "unknown_id"
    with pytest.raises(learning.LearningError) as nobody:
        learning.propose(conn, actor="", apply=True)
    assert nobody.value.kind == "no_actor"
    with pytest.raises(learning.LearningError) as status:
        learning.diffs(conn, status="pending")
    assert status.value.kind == "bad_status"

    learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
    with pytest.raises(learning.LearningError) as second_time:
        learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
    assert second_time.value.kind == "already_decided"
    assert "cannot be approved again" in str(second_time.value)

    # A proposal about a field this build no longer owns is unreadable rather than silently approvable.
    conn.execute(
        "INSERT INTO profile_proposals (proposal_id, profile_id, batch, field, from_value, to_value,"
        " reason, evidence_json, sample_size, minimum_n, status, actor, created_at, updated_at,"
        " cost_inr) VALUES ('prp_orphan', 'prf_x', 'bat_x', 'emoji_budget', '[1, 2]', '[3, 4]',"
        " 'a diff from an older build', '[]', 5, 5, 'proposed', 'learning-agent',"
        " '2026-11-09T09:00:00+00:00', '2026-11-09T09:00:00+00:00', 0)"
    )
    conn.commit()
    assert learning.diffs(conn, batch_id="bat_x")[0]["label"] == "emoji_budget"
    with pytest.raises(learning.LearningError) as orphan:
        learning.decide(conn, "prp_orphan", "approve", actor=OWNER_NAME)
    assert orphan.value.kind == "unknown_field"


def test_a_batch_is_decided_one_diff_at_a_time_and_stops_at_a_refusal(conn, store):
    seed(conn, store, 4)
    fields = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))
    ids = [fields["headline_words"]["proposal_id"], fields["lead_words"]["proposal_id"]]
    outcome = learning.decide_many(conn, ids, "approve", actor=OWNER_NAME)
    assert outcome["decided"] == 2
    assert [done["field"] for done in outcome["results"]] == ["headline_words", "lead_words"]
    assert profiles.voice(conn)["live"]["headline_words"] == [4, 7]
    assert profiles.voice(conn)["live"]["lead_words"] == [22, 37]

    # Re-running the batch cannot half-apply it quietly: the first refusal stops the loop and is named.
    again = learning.decide_many(conn, ids, "approve", actor=OWNER_NAME)
    assert again["decided"] == 0
    assert again["stopped_early"] is True
    assert again["failed"][0]["kind"] == "already_decided"
    assert again["failed"][0]["proposal_id"] == ids[0]


def test_approval_marks_the_memory_once_no_open_diff_still_needs_it(conn, store):
    seed(conn, store, 4)
    fields = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))
    assert feedback.counts(conn)["by_kind"] == {"edit": 4}

    # One rewrite is evidence for every field, so approving the headline must not claim the lead edit
    # has been dealt with while the lead diff is still open.
    first = learning.decide(conn, fields["headline_words"]["proposal_id"], "approve", actor=OWNER_NAME)
    assert first["feedback_marked"] == 0
    assert feedback.counts(conn)["unapplied"] == 4

    for field, entry in fields.items():
        if field in ("headline_words", "lead_words"):
            continue
        learning.decide(conn, entry["proposal_id"], "approve", actor=OWNER_NAME)
        assert feedback.counts(conn)["unapplied"] == 4, field

    last = learning.decide(conn, fields["lead_words"]["proposal_id"], "approve", actor=OWNER_NAME)
    assert last["feedback_marked"] == 4
    assert feedback.counts(conn)["unapplied"] == 0


# -- reading it back ----------------------------------------------------------------------------


def test_a_stored_batch_reads_back_as_the_batch_that_was_proposed(conn, store):
    seed(conn, store, 4, reject="the lead was still too long for a brief")
    result = learning.propose(conn, minimum_n=3, apply=True)
    held = {entry["field"]: entry["status"] for entry in result["held"]}
    batch = learning.batch(conn, result["batch"])

    assert {entry["field"]: entry["status"] for entry in batch["held"]} == held
    assert batch["minimum_n"] == 3
    assert batch["window"] == result["window"]
    assert batch["sample"]["pairs"] == result["sample"]["pairs"]
    assert batch["sample"]["pieces"] == result["sample"]["pieces"]
    assert batch["name"] == profiles.DEFAULT_PROFILE
    assert learning.latest_batch(conn) == result["batch"]
    assert batch["side_effects"], "a diff that moves the prompt should say which other knob it turns"
    assert len(batch["proposals"]) + len(batch["decided"]) == len(batch["rows"])
    assert batch["empty_reason"] == ""
    assert learning.batch(conn, "bat_missing")["empty_reason"] == "this batch id has no stored diffs"

    text = learning.markdown(result)
    assert result["batch"] in text
    assert "headline length" in text
    assert all(isinstance(line, str) for line in learning.render(result))


def test_summary_and_explain_answer_has_it_learned_anything(conn, store):
    seed(conn, store, 4)
    result = learning.propose(conn, minimum_n=3, apply=True)
    fields = proposals_by_field(result)
    learning.decide(conn, fields["headline_words"]["proposal_id"], "approve", actor=OWNER_NAME)
    learning.decide(
        conn, fields["lead_words"]["proposal_id"], "reject", actor=OWNER_NAME, reason="later"
    )

    data = learning.summary(conn)
    assert data["pairs"] == 4 and data["pieces"] == 4
    assert data["proposals"] == len(result["proposals"])
    assert data["by_status"] == {
        "proposed": len(result["proposals"]) - 2,
        "approved": 1,
        "rejected": 1,
    }
    assert data["waiting"] == len(result["proposals"]) - 2
    assert data["profile_changed"] == ["headline_words"]
    assert "approved profile" in data["profile_source"]
    assert data["cost_inr"] == 0
    assert data["minimum_pieces"] == learning.MINIMUM_PIECES
    # Four measurements is below the threshold the summary reports readiness against (§19).
    assert data["fields_ready"] == []

    lines = "\n".join(learning.explain(conn))
    assert "4 owner rewrite(s) across 4 piece(s)" in lines
    assert "approved profile house-style" in lines
    assert "diff(s) waiting for a decision" in lines
    assert "memory: 4 feedback row(s)" in lines

    seed(conn, store, 1, index=9)
    assert "headline_words" in learning.summary(conn)["fields_ready"]


def test_nothing_the_cycle_touches_rewrites_an_approved_article(conn, store):
    seed(conn, store, 4, reject="the lead was still too long for a brief")
    content = snapshot(conn, CONTENT_TABLES)
    fields = proposals_by_field(learning.propose(conn, minimum_n=3, apply=True))
    for field in ("headline_words", "lead_words", "caveats"):
        learning.decide(conn, fields[field]["proposal_id"], "approve", actor=OWNER_NAME)
    for field, entry in fields.items():
        if field not in ("headline_words", "lead_words", "caveats"):
            learning.decide(conn, entry["proposal_id"], "reject", actor=OWNER_NAME, reason="not yet")
    for field in ("headline_words", "caveats"):
        learning.decide(conn, fields[field]["proposal_id"], "reverse", actor=OWNER_NAME)

    assert snapshot(conn, CONTENT_TABLES) == content
    live = profiles.voice(conn)
    assert live["changed"] == ["lead_words"]
    assert live["fields"]["headline_words"] == [4, 16]
    assert live["fields"]["caveats"] == [1, 4]
    assert learning.summary(conn)["by_status"] == {"approved": 1, "rejected": 5, "reversed": 2}
