"""Editorial memory: the owner's rewrites and verdicts, measured and stored without inventing any.

:mod:`lexbrief.content.feedback` is the reading half of the plan's "editorial memory:
``editorial_feedback`` capture from your edits and verdicts". What it is allowed to claim is what these
tests hold it to:

1. **A number comes from a stored row or not at all.** Every measurement is plain arithmetic over
   ``content_versions`` columns; nothing here calls a model, and nothing here opens a socket.
2. **The measurement agrees with the score.** ``what_happened`` is derived from ``body`` when it was
   never stored separately, exactly as the evaluator derives it, and body words are the three parts the
   prompt asks for rather than the ``word_count`` column. A drift test pins that against
   :func:`lexbrief.evaluation.brief_from_row`.
3. **A pair is an owner version sitting on somebody else's.** An owner version with nothing under it is
   reported as unpaired instead of being compared to thin air.
4. **Capture is derived, idempotent, and dry unless told otherwise.** :func:`feedback.capture` with
   ``apply=False`` writes nothing anywhere; twice with ``apply=True`` records the row once.
5. **A note needs a human name.** An automation may record what the owner changed; it may not put
   words in the owner's mouth.
6. **Reading the owner's words is literal.** :func:`names_fields` matches the printed phrase list and
   :func:`direction` returns a sign only when the sentence uses one of the printed words; a sentence
   asking for both is reported as a conflict rather than averaged.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
import urllib.request

import pytest

from lexbrief import evaluation
from lexbrief.content import feedback, items, profiles
from lexbrief.distribute import http
from lexbrief.storage.repo import connect

LOOPS = {"127.0.0.1", "localhost", "::1"}
AGENT = "2026-11-01T09:00:00+00:00"
OWNER = "2026-11-02T09:00:00+00:00"


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch):
    """Memory is read from rows this machine already holds, so a request here is a bug."""
    real = urllib.request.urlopen

    def guarded_transport(*args, **kwargs):  # noqa: ANN001, ARG001
        raise AssertionError("editorial memory opened a real socket")

    def guarded_urlopen(url, *args, **kwargs):  # noqa: ANN001
        host = urllib.parse.urlsplit(str(getattr(url, "full_url", url))).hostname or ""
        if host in LOOPS:
            return real(url, *args, **kwargs)
        raise AssertionError(f"editorial memory tried to fetch {host!r}")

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


def words(count: int, *, start: int = 1) -> str:
    """``count`` ordinary words, distinct enough that a word counter cannot collapse them."""
    return " ".join(f"word{index}" for index in range(start, start + count))


def brief(
    *,
    headline: int = 12,
    lead: int = 48,
    what: int = 220,
    why: int = 95,
    points: int = 4,
    caveats: int = 2,
    paragraphs: int = 4,
    sentences: int = 2,
):
    """A version with a chosen word count in each part the profile owns."""
    per_sentence = max(1, lead // max(1, sentences))
    lead_text = "".join(words(per_sentence) + ". " for _ in range(sentences)).strip()
    blocks = [words(max(10, what // paragraphs), start=100 + index) for index in range(paragraphs)]
    return {
        "headline": words(headline),
        "lead": lead_text,
        "what_happened": "\n\n".join(blocks),
        "why_it_matters": words(why, start=900),
        "key_points_json": [words(9, start=2000 + index) for index in range(points)],
        "caveats_json": [words(7, start=3000 + index) for index in range(caveats)],
    }


def add_item(store, conn, *, title, domain="courts", agent=None, owner=None):  # noqa: ANN001, ANN201
    """An item with the agent's version and, when asked, the owner's rewrite on top of it."""
    item = store.create(title=title, domain=domain, state="drafting")
    item_id = str(item["item_id"])
    if agent is not None:
        store.add_version(item_id, author="agent", **agent)
        _stamp(conn, item_id, 1, AGENT)
    if owner is not None:
        store.add_version(item_id, author="owner", **owner)
        _stamp(conn, item_id, 2, OWNER)
    return item_id


def _stamp(conn: sqlite3.Connection, item_id: str, version: int, moment: str) -> None:
    """Set a version's date, which :meth:`add_version` always stamps as now.

    Windows are a real part of this module's API, so the fixtures need stored dates rather than only
    "today", and an ``UPDATE`` on a version row is the one place a test may write directly.
    """
    conn.execute(
        "UPDATE content_versions SET created_at = ? WHERE item_id = ? AND version = ?",
        (moment, item_id, version),
    )
    conn.commit()


# -- the vocabulary ----------------------------------------------------------------------------


def test_the_kinds_are_the_three_the_database_can_actually_support():
    assert feedback.KINDS == ("edit", "note", "verdict")
    assert set(feedback.KIND_MEANINGS) == set(feedback.KINDS)
    assert set(feedback.VERDICT_STATES) <= {
        "approval",
        "scheduled",
        "published",
        "analysing",
        "failed",
        "deferred",
        "rejected",
        "correction_required",
        "cancelled",
        "archived",
    }
    # A pipeline error and a backfill note are not editorial opinions about the writing.
    assert "failed" not in feedback.VERDICT_STATES
    assert "drafting" not in feedback.VERDICT_STATES
    assert feedback.check_measures() == []


def test_every_owned_field_has_a_counter_and_a_phrase_table():
    assert set(feedback.MEASURES) == set(profiles.FIELDS)
    assert set(feedback.FIELD_PHRASES) == set(profiles.FIELDS)
    for field, phrases in feedback.FIELD_PHRASES.items():
        assert phrases, f"{field} can never be matched"
        assert all(phrase == phrase.casefold() for phrase in phrases), field


# -- measuring a stored version -----------------------------------------------------------------


def test_a_version_is_measured_on_every_field_the_profile_owns(conn, store):
    add_item(store, conn, title="Court strikes back at the retention rule", agent=brief())
    rows = feedback.versions(conn)
    got = rows[0]["measured"]
    assert set(got) == set(profiles.FIELDS)
    assert got["headline_words"] == 12
    assert got["key_points"] == 4
    assert got["caveats"] == 2
    assert got["what_happened_paragraphs"] == 4
    assert got["lead_sentences"] == 2
    # The prompt's body budget is the three parts, not the stored word_count column.
    assert got["body_words"] == got["lead_words"] + got["what_happened_words"] + got["why_it_matters_words"]


def test_the_measurement_is_the_number_the_evaluator_would_score(conn):
    """The profile and the rubric have to be reading the same paragraph.

    :func:`lexbrief.evaluation.brief_from_row` reconstructs ``what_happened`` from ``body`` when the
    column is empty and counts words with the same counter the scorer uses; a measurement that drifted
    from it would let the learning agent propose a change the evaluator would flag as its own error.
    """
    row = {
        "headline": words(11),
        "lead": "The court sat on Monday. It reserved judgment.",
        "what_happened": "",
        "body": "",
        "why_it_matters": words(80, start=500),
        "key_points_json": json.dumps([words(8, start=700), words(8, start=720)]),
        "caveats_json": "[]",
        "word_count": 0,
    }
    row["body"] = "\n\n".join(
        [row["lead"], " ".join(words(150, start=200 + index) for index in range(3)), row["why_it_matters"]]
    )
    measured = feedback.measure(row)
    rebuilt = evaluation.brief_from_row(row)
    assert measured["what_happened_words"] == evaluation.word_count(rebuilt["what_happened"])
    assert measured["lead_words"] == evaluation.word_count(rebuilt["lead"])
    assert measured["body_words"] == evaluation.word_count(
        "\n\n".join([rebuilt["lead"], rebuilt["what_happened"], rebuilt["why_it_matters"]])
    )
    assert measured["key_points"] == len(rebuilt["key_points"])
    assert measured["caveats"] == len(rebuilt["caveats"])
    # The sentence counter is the evaluator's rule, including "a lead with no final stop is still one".
    for lead in ("The court sat. It ruled.", "One sentence only", "No trailing mark", ""):
        assert feedback._count_sentences(lead) == (
            evaluation._sentence_count(lead) if lead else 0
        )


def test_a_malformed_json_list_measures_as_zero_instead_of_raising(conn, store):
    item_id = add_item(store, conn, title="Tribunal adjourns the data hearing", agent=brief())
    conn.execute(
        "UPDATE content_versions SET key_points_json = 'not json', caveats_json = '{\"a\": 1}'"
        " WHERE item_id = ?",
        (item_id,),
    )
    conn.commit()
    got = feedback.versions(conn)[0]["measured"]
    assert got["key_points"] == 0
    assert got["caveats"] == 0


# -- pairing an edit against what it replaced ----------------------------------------------------


def test_an_owner_version_is_paired_with_the_highest_earlier_one(conn, store):
    item_id = add_item(
        store,
        conn,
        title="Central bank holds the rate as inflation cools",
        agent=brief(headline=14, lead=62),
    )
    store.add_version(item_id, author="agent", **brief(headline=13, lead=58))
    store.add_version(item_id, author="owner", **brief(headline=9, lead=44))
    conn.commit()
    data = feedback.measured_versions(conn)
    assert data["owner_versions"] == 1
    assert len(data["pairs"]) == 1
    pair = data["pairs"][0]
    assert pair["from_version"] == 2 and pair["to_version"] == 3
    assert pair["deltas"]["headline_words"] == 9 - 13
    assert pair["deltas"]["lead_words"] == 44 - 58
    assert pair["owner"]["headline_words"] == 9


def test_an_owner_version_with_nothing_under_it_is_reported_rather_than_compared_to_nothing(conn, store):
    item_id = add_item(store, conn, title="Regulator opens a market inquiry", owner=brief())
    data = feedback.measured_versions(conn)
    assert data["pairs"] == []
    assert data["unpaired"] == [
        {
            "item_id": item_id,
            "version": 1,
            "reason": "no earlier version of this item to compare it against",
        }
    ]


def test_a_window_excludes_versions_outside_it_by_date(conn, store):
    add_item(
        store, conn, title="Court strikes back at the retention rule", agent=brief(), owner=brief(headline=8)
    )
    inside = feedback.measured_versions(conn, since="2026-11-01", until="2026-11-03")
    outside = feedback.measured_versions(conn, since="2026-12-01")
    assert len(inside["pairs"]) == 1
    assert outside["pairs"] == []


def test_an_edit_summary_names_only_the_fields_that_moved(conn, store):
    item_id = add_item(
        store,
        conn,
        title="Airline group disputes the refund order",
        agent=brief(headline=14, lead=62),
    )
    store.add_version(item_id, author="owner", **brief(headline=9, lead=62))
    conn.commit()
    pair = feedback.measured_versions(conn)["pairs"][0]
    text = feedback.edit_summary(pair)
    assert text.startswith("owner edit: headline length 14 to 9")
    assert "lead length" not in text
    quiet = feedback.edit_summary({"agent": {"headline_words": 9}, "owner": {"headline_words": 9}})
    assert quiet == "rewritten with no change to any measured length"


# -- recording memory ---------------------------------------------------------------------------


def test_a_note_refuses_an_automation_signature(conn):
    with pytest.raises(feedback.FeedbackError) as refused:
        feedback.record(conn, kind="note", text="the lead runs on", actor="orchestrator")
    assert refused.value.kind == "not_the_owner"
    assert "may record what the owner changed" in str(refused.value)
    # The same name may record a fact the database already holds.
    written = feedback.record(
        conn, kind="edit", text="owner edit: headline length 14 to 9", actor="orchestrator"
    )
    assert written["created"] is True


def test_a_note_needs_text_an_item_and_a_name(conn, store):
    item_id = add_item(store, conn, title="Insurer appeals the claims ruling")
    with pytest.raises(feedback.FeedbackError):
        feedback.record(conn, kind="note", text="   ", actor="Mohit")
    with pytest.raises(feedback.FeedbackError) as unknown:
        feedback.record(conn, kind="note", text="too wordy", actor="Mohit", item_id="itm_nope")
    assert unknown.value.kind == "unknown_item"
    with pytest.raises(feedback.FeedbackError) as bad_kind:
        feedback.record(conn, kind="vibes", text="too wordy", actor="Mohit")
    assert bad_kind.value.kind == "bad_kind"
    assert feedback.record(conn, kind="note", text="too wordy", actor="Mohit", item_id=item_id)["created"]


def test_the_same_note_recorded_twice_is_one_row(conn, store):
    item_id = add_item(store, conn, title="Insurer appeals the claims ruling")
    said = "the lead buries the ruling"
    first = feedback.record(conn, kind="note", text=said, actor="Mohit", item_id=item_id)
    second = feedback.record(conn, kind="note", text=said, actor="Mohit", item_id=item_id)
    assert first["feedback_id"] == second["feedback_id"]
    assert second["created"] is False
    assert feedback.counts(conn)["total"] == 1


def test_capture_is_dry_by_default_and_idempotent_once_applied(conn, store):
    for index in range(3):
        add_item(
            store,
            conn,
            title=f"Utility raises tariffs in {index} districts",
            agent=brief(headline=15),
            owner=brief(headline=8),
        )
    dry = feedback.capture(conn)
    assert dry["apply"] is False
    assert dry["edits"]["pairs"] == 3
    assert feedback.counts(conn)["total"] == 0
    assert dry["edits"]["would_record"] and dry["verdicts"]["would_record"] == []

    first = feedback.capture(conn, apply=True)
    assert first["recorded"] == 3
    again = feedback.capture(conn, apply=True)
    assert again["recorded"] == 0
    assert feedback.counts(conn)["total"] == 3
    assert feedback.counts(conn)["by_kind"] == {"edit": 3}


def test_only_a_verdict_with_a_reason_on_a_judging_state_becomes_memory(conn, store):
    judged = add_item(store, conn, title="Competition panel blocks the merger", agent=brief())
    broke = add_item(store, conn, title="Fund files the amended prospectus", agent=brief())
    process = add_item(store, conn, title="Port authority delays the tariff filing", agent=brief())
    silent = add_item(store, conn, title="Agency reopens the consultation window", agent=brief())
    store.transition(judged, "rejected", actor="Mohit", reason="the lead is too long for a first read")
    store.transition(broke, "failed", actor="pipeline", reason="model ran out of context")
    store.transition(process, "editing", actor="agent", reason="structural pass on the middle section")
    # A rejection the owner said nothing about. The reason column is the only thing separating this
    # from a verdict worth remembering, so the capture reads it rather than the state alone.
    conn.execute(
        "INSERT INTO content_states (item_id, from_state, to_state, reason, actor, created_at)"
        " VALUES (?, 'drafting', 'rejected', '', 'Mohit', '2026-11-03T09:00:00+00:00')",
        (silent,),
    )
    conn.commit()
    captured = feedback.from_verdicts(conn, apply=True)
    assert captured["verdicts"] == 1
    assert captured["recorded"] == 1
    row = feedback.list_rows(conn, kind="verdict")[0]
    assert row["text"].startswith("rejected: the lead is too long")
    assert row["item_id"] == judged
    assert feedback.from_verdicts(conn, apply=True)["recorded"] == 0


def test_captured_edit_rows_carry_the_numbers_behind_them(conn, store):
    add_item(
        store,
        conn,
        title="Airport expands the night curfew",
        agent=brief(headline=15, lead=60),
        owner=brief(headline=7, lead=45),
    )
    feedback.capture(conn, apply=True)
    row = feedback.list_rows(conn, kind="edit")[0]
    assert "headline length 15 to 7" in row["text"]
    assert row["applied"] == 0
    assert row["fields"]  # "headline" is in the text, so the field vocabulary finds it
    assert "headline_words" in row["fields"]


def test_listing_reads_back_the_item_the_memory_belongs_to(conn, store):
    first = add_item(
        store, conn, title="Court strikes back at the retention rule", agent=brief(), owner=brief(headline=6)
    )
    second = add_item(store, conn, title="Tribunal adjourns the data hearing")
    feedback.record(conn, kind="note", text="keep the lead under fifty words", actor="Mohit", item_id=second)
    feedback.capture(conn, apply=True)
    assert [row["item_id"] for row in feedback.list_rows(conn, item_id=second)] == [second]
    assert feedback.list_rows(conn, kind="edit")[0]["item_id"] == first
    assert feedback.list_rows(conn, limit=1) and len(feedback.list_rows(conn, limit=1)) == 1
    assert feedback.get(conn, feedback.list_rows(conn)[0]["feedback_id"])["kind"]


def test_mark_applied_moves_only_the_one_row(conn, store):
    item_id = add_item(store, conn, title="Regulator fines the lender")
    one = feedback.record(
        conn, kind="note", text="headline reads like a press release", actor="Mohit", item_id=item_id
    )
    feedback.record(conn, kind="note", text="two caveats is enough", actor="Mohit", item_id=item_id)
    feedback.mark_applied(conn, one["feedback_id"], actor="Mohit")
    assert feedback.counts(conn)["unapplied"] == 1
    assert feedback.list_rows(conn, applied=1)[0]["feedback_id"] == one["feedback_id"]
    with pytest.raises(feedback.FeedbackError) as missing:
        feedback.mark_applied(conn, "fdb_nope")
    assert missing.value.kind == "unknown_id"


# -- reading the owner's words -------------------------------------------------------------------


def test_a_sentence_names_a_field_only_when_it_says_so():
    assert feedback.names_fields("The LEAD is too long again") == {
        "lead_words": ["lead"],
        "body_words": ["too long"],
    }
    assert feedback.names_fields("the middle section needs another paragraph") == {
        "what_happened_words": ["middle section"],
        "what_happened_paragraphs": ["paragraph"],
    }
    assert feedback.names_fields("the numbers check out") == {}
    assert feedback.names_fields("") == {}


def test_direction_is_a_sign_from_printed_words_not_a_mood():
    assert feedback.direction("trim the lead")["value"] == -1
    assert feedback.direction("give it more room")["value"] == 1
    both = feedback.direction("the lead is too long but add more numbers")
    assert both["conflict"] is True and both["value"] == 0
    assert feedback.direction("fine") == {"value": 0, "trim": [], "expand": [], "conflict": False}
    # The phrases that decided it are listed, so an owner can see the reading rather than trust it.
    assert "trim" in feedback.direction("trim the lead")["trim"]


def test_evidence_text_quotes_the_owner_and_stops(conn):
    rows = [
        {"text": f"note number {index}", "actor": "Mohit"} for index in range(6)
    ]
    quoted = feedback.evidence_text(rows, limit=3)
    assert len(quoted) == 3
    assert quoted[0] == 'Mohit: "note number 0"'


def test_rendering_and_explaining_work_on_an_empty_table(conn):
    assert feedback.render([]) == ["no editorial feedback stored yet"]
    lines = feedback.explain(conn)
    assert lines[0].startswith("0 feedback row(s) across 0 item(s)")
    assert any("nothing captured yet" in line for line in lines)
    assert "content_versions" in "\n".join(lines)


def test_the_memory_table_is_only_touched_by_the_functions_that_own_it(conn, store):
    add_item(
        store, conn, title="Court strikes back at the retention rule", agent=brief(), owner=brief(headline=6)
    )
    before = _snapshot(conn)
    feedback.capture(conn, apply=True)
    after = _snapshot(conn)
    assert before["content_items"] == after["content_items"]
    assert before["content_versions"] == after["content_versions"]
    assert before["content_states"] == after["content_states"]
    assert before["editorial_profiles"] == after["editorial_profiles"]
    assert after["editorial_feedback"] != before["editorial_feedback"]


def _snapshot(conn: sqlite3.Connection) -> dict[str, list[dict[str, object]]]:
    """Every row of every table these modules could conceivably reach, for a before/after compare."""
    out: dict[str, list[dict[str, object]]] = {}
    for table in (
        "content_items",
        "content_versions",
        "content_states",
        "editorial_profiles",
        "editorial_feedback",
        "profile_proposals",
    ):
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        out[table] = [dict(row) for row in rows]
    return out
