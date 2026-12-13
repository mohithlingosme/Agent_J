"""The mirror between the pipeline's brief rows and the content lifecycle.

:mod:`lexbrief.content.lifecycle` on its own is a museum: correct, tested, and describing
nothing that happens tomorrow. These tests are about the wiring that makes it real — a brief
written by ``upsert_brief`` appears as an item, an approval moves it, a rejection retires it —
and about the promise that holds the wiring together:

    **a content-sync failure must never lose or break a brief.**

So several tests below deliberately break the content side and assert that the brief is
still there. A mirror that can damage the thing it reflects is worse than no mirror, because
the brief row is the only copy of work that cost an eight-minute model call.

Everything here goes through :class:`Repository` where production would, rather than through
hand-written INSERTs, so a refactor of the repository's own statements shows up as a failure
instead of a passing test nobody relies on.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from lexbrief.content import lifecycle
from lexbrief.content.items import ContentStore
from lexbrief.content.sync import (
    preview_sync,
    retire_item,
    sync_brief,
    sync_missing_briefs,
    unlinked_brief_ids,
)
from lexbrief.storage.repo import Repository, connect, utc_now

EVENT_ID = "evt_sync00000001"
BRIEF_ID = "brf_sync00000001"


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def repo(conn):
    repository = Repository(connection=conn)
    repository.create_event(
        event_id=EVENT_ID,
        domain="business",
        title="Reliance units refuel",
        event_date="2026-12-11",
        now="2026-12-11T05:00:00+00:00",
    )
    for index in (1, 2):
        article = {
            "article_id": f"art_sync{index}",
            "source": "pti",
            "domain": "business",
            "url": f"https://example.com/sync/{index}",
            "title": f"Wire copy {index}",
            "cleaned_text": "Body text of the wire story." * 10,
            "content_hash": f"hash_sync{index}",
            "ingested_at": "2026-12-11T05:00:00+00:00",
        }
        repository.insert_article(article)
        repository.attach_article(
            event_id=EVENT_ID, article=article, similarity=0.9, now="2026-12-11T05:01:00+00:00"
        )
    return repository


@pytest.fixture()
def store(conn):
    return ContentStore(conn)


def brief_row(**overrides: Any) -> dict[str, Any]:
    """A brief shaped exactly like the generator's output, with the fields the pipeline sets."""
    row: dict[str, Any] = {
        "brief_id": BRIEF_ID,
        "event_id": EVENT_ID,
        "model": "deepseek-r1:latest",
        "prompt_version": "brief-v3",
        "status": "ok",
        "headline": "Reliance units refuel after the regulator clears the merger",
        "lead": "Two units returned to trading once the approval landed.",
        "what_happened": "The regulator approved the merger on 11 December.",
        "body": "Paragraph one.\n\nParagraph two with the figures.",
        "why_it_matters": "It unblocks a stalled transaction worth attention.",
        "key_points": ["Approval landed on 11 December", "Both units reopened"],
        "caveats": ["Only two sources carry the figure"],
        "word_count": 31,
        "source_count": 2,
        "context": {"event_id": EVENT_ID},
        "raw_output": "…",
        "error": "",
        "created_at": "2026-12-11T05:02:00+00:00",
        "updated_at": "2026-12-11T05:10:00+00:00",
    }
    row.update(overrides)
    return row


def write_brief(repo, **overrides):
    """Put a brief through the real entry point and hand back its mirrored item."""
    assert repo.upsert_brief(brief_row(**overrides)) is True
    store = ContentStore(repo.conn)
    item = store.by_brief(overrides.get("brief_id", BRIEF_ID))
    return store, item


def walk_to(store: ContentStore, item_id: str, target: str, *, reason: str) -> None:
    """Move an item to ``target`` along legal edges, so a test never cheats to get there.

    Several cases below need an item that is genuinely in ``approval`` or ``published``. Setting
    the column by hand would make the test pass against a broken machine, because it would stop
    exercising the edges the machine exists to police.
    """
    path = {
        lifecycle.DRAFTING: [lifecycle.DRAFTING],
        lifecycle.APPROVAL: [lifecycle.DRAFTING, lifecycle.EDITING, lifecycle.SEO_READY,
                             lifecycle.CREATIVE_READY, lifecycle.APPROVAL],
        lifecycle.PUBLISHED: [lifecycle.DRAFTING, lifecycle.EDITING, lifecycle.SEO_READY,
                              lifecycle.CREATIVE_READY, lifecycle.APPROVAL, lifecycle.PUBLISHED],
    }[target]
    for state in path[1:]:
        store.transition(item_id, state, reason=reason, actor="owner")


# -- the pipeline writes a brief --------------------------------------------


def test_a_brief_written_by_the_pipeline_appears_as_an_item_with_a_version(repo):
    store, item = write_brief(repo)
    assert item is not None, "upsert_brief left no content item"
    assert item["state"] == lifecycle.DRAFTING
    assert item["event_id"] == EVENT_ID
    assert item["brief_id"] == BRIEF_ID
    version = store.current_version(str(item["item_id"]))
    assert version["headline"] == brief_row()["headline"]
    assert version["version"] == 1
    assert version["model"] == "deepseek-r1:latest"
    assert version["prompt_version"] == "brief-v3"


def test_an_unreviewed_brief_is_drafting_and_never_verified(repo):
    """"The model wrote it" is not "someone checked it"."""
    _, item = write_brief(repo)
    assert item["state"] == lifecycle.DRAFTING
    assert item["state"] != lifecycle.VERIFIED


def test_a_failed_generation_lands_as_failed_not_as_a_draft(repo):
    store, item = write_brief(repo, status="error", error="schema invalid")
    assert item["state"] == lifecycle.FAILED
    assert store.current_version(str(item["item_id"])) is not None, (
        "a failed run still has whatever text it produced, and losing it is how a post-mortem "
        "becomes guesswork"
    )


def test_the_version_points_at_the_articles_that_exist_not_the_count_the_generator_believed(
    repo,
):
    """``source_count`` is a model assertion; ``event_sources`` is a set of rows."""
    store, item = write_brief(repo, source_count=9)
    version = store.current_version(str(item["item_id"]))
    assert version["source_article_ids"] == ["art_sync1", "art_sync2"]
    assert 9 not in version["source_article_ids"], "the number was copied in as an id"


def test_syncing_the_same_brief_twice_writes_no_second_version(repo):
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    before = len(store.versions(item_id))
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["new_version"] == 0, report
    assert report["version"] == 1, "the item still points at the version it had"
    assert report["moved"] is False
    assert len(store.versions(item_id)) == before


def test_a_brief_rewritten_underneath_the_item_appends_a_version_and_keeps_the_old_text(repo):
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    original = store.current_version(item_id)["headline"]
    repo.conn.execute(
        "UPDATE briefs SET headline = ? WHERE brief_id = ?",
        ("Reliance units refuel after a second approval", BRIEF_ID),
    )
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["version"] == 2
    versions = store.versions(item_id)
    assert [row["version"] for row in versions] == [1, 2]
    assert versions[0]["headline"] == original, "an insert-only store must not lose v1"
    assert versions[1]["headline"] == "Reliance units refuel after a second approval"


def test_a_review_never_invents_a_second_version(repo):
    """Reviewing changes where an item stands, not what it says."""
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    repo.set_review_status(BRIEF_ID, "approved", now="2026-12-11T06:00:00+00:00")
    assert len(store.versions(item_id)) == 1


def test_differently_spaced_json_is_not_read_as_a_rewrite(repo):
    """The brief row stores whatever spacing the generator used; versions store normalised text.

    Compared as raw strings these never match, so every sync would append a version and the
    table would fill with duplicates that all say the same thing.
    """
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    repo.conn.execute(
        "UPDATE briefs SET key_points_json = ? WHERE brief_id = ?",
        (json.dumps(brief_row()["key_points"], ensure_ascii=False, separators=(",", ":")), BRIEF_ID),
    )
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["new_version"] == 0, report
    assert len(store.versions(item_id)) == 1


# -- review, publish, reject ------------------------------------------------


def test_approving_a_brief_moves_its_item_to_the_owner_gate(repo):
    store, item = write_brief(repo)
    repo.set_review_status(BRIEF_ID, "approved", now="2026-12-11T06:00:00+00:00")
    refreshed = store.get(str(item["item_id"]))
    assert refreshed["state"] == lifecycle.APPROVAL
    history = store.history(str(item["item_id"]))
    assert history[-1]["to_state"] == lifecycle.APPROVAL
    assert history[-1]["reason"] == "review set to approved"
    assert history[-1]["actor"] == "owner"


def test_publishing_a_brief_moves_its_item_forward_and_the_row_stays_consistent(repo):
    store, item = write_brief(repo)
    repo.set_review_status(BRIEF_ID, "approved", now="2026-12-11T06:00:00+00:00")
    repo.set_publish_status(BRIEF_ID, "published", now="2026-12-11T07:00:00+00:00")
    refreshed = store.get(str(item["item_id"]))
    assert refreshed["state"] == lifecycle.PUBLISHED
    assert repo.get_brief(BRIEF_ID)["publish_status"] == "published"


def test_a_publish_the_machine_cannot_step_to_is_walked_through_the_gate(repo):
    """The live contradiction, and the honest resolution of it.

    Two live briefs are ``publish_status='published'`` while ``review_status`` still says
    ``draft``, because ``approve_brief`` sets one column and not the other. The direct edge
    ``drafting → published`` is refused — correctly, that is the owner's gate — but leaving the
    item in ``drafting`` behind a published brief is not the safe record, it is the wrong one:
    nothing publishes on this machine without the owner saying yes. So the mirror writes the
    gate the publication proves, and the state history says why in so many words.
    """
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    repo.conn.execute(
        "UPDATE briefs SET publish_status = 'published' WHERE brief_id = ?", (BRIEF_ID,)
    )
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["moved"] is True
    assert report["hops"] == [lifecycle.APPROVAL, lifecycle.PUBLISHED]
    assert report["state"] == lifecycle.PUBLISHED
    assert "implies the gate" in report["note"]
    history = store.history(item_id)
    assert [row["to_state"] for row in history[-2:]] == [lifecycle.APPROVAL, lifecycle.PUBLISHED]
    assert "could not have got there without it" in history[-2]["reason"]
    assert len(store.versions(item_id)) == 1, "publishing rewrites nothing"


def test_an_item_too_far_behind_the_brief_is_reported_not_reconstructed(repo):
    """``idea → published`` would need four invented stages, so the mirror refuses and says so.

    The route is capped at one intermediate state for exactly this reason. ``verified`` means
    *the claims have evidence behind them* and ``researching`` means sources were gathered; a
    sync that wrote those rows to make two tables agree would be fabricating editorial history.

    The brief is inserted with raw SQL because ``upsert_brief`` would mirror it — and this test
    is about a brief whose item was made by hand, long before the brief existed.
    """
    store = ContentStore(repo.conn)
    repo.conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_far', 'business', 'A hand-made idea',"
        " '2026-12-11', 0, 'briefed', ?, ?)",
        ("2026-12-11T07:00:00+00:00", "2026-12-11T07:00:00+00:00"),
    )
    repo.conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline,"
        " lead, what_happened, body, why_it_matters, key_points_json, caveats_json,"
        " word_count, source_count, context_json, raw_output, error, review_status,"
        " publish_status, published_at, created_at, updated_at)"
        " VALUES ('brf_far', 'evt_far', 'm', 'p', 'ok', 'H', 'L', 'W', 'B', 'Y', '[]', '[]',"
        " 1, 0, '{}', '', '', 'draft', 'published', '', ?, ?)",
        ("2026-12-11T07:00:00+00:00", "2026-12-11T07:00:00+00:00"),
    )
    created = store.create(
        title="An idea, nothing more", state=lifecycle.IDEA, brief_id="brf_far"
    )
    item_id = str(created["item_id"])
    report = sync_brief(repo.conn, "brf_far")
    assert report["item_id"] == item_id
    assert report["moved"] is False
    assert report["hops"] == []
    assert "not an allowed move" in report["note"]
    assert store.get(item_id)["state"] == lifecycle.IDEA


def test_committed_content_that_really_did_change_is_written_and_says_so(repo):
    """Force is allowed here — but only with a reason that a later reader can find."""
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    walk_to(store, item_id, lifecycle.APPROVAL, reason="owner checked every claim")
    repo.conn.execute(
        "UPDATE briefs SET review_status = 'approved', headline = ? WHERE brief_id = ?",
        ("Corrected headline after the filing changed", BRIEF_ID),
    )
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["version"] == 2
    forced = [row for row in store.history(item_id) if "forced new version" in row["reason"]]
    assert forced, "an overwrite of committed content with no record is the failure mode"
    assert "brief text changed after the item was committed" in forced[-1]["reason"]
    assert store.versions(item_id)[0]["headline"] == brief_row()["headline"]


def test_a_locked_item_takes_neither_a_version_nor_a_move_and_says_both(repo):
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    store.set_lock(item_id, True, reason="owner is rewriting the lede by hand")
    repo.conn.execute("UPDATE briefs SET headline = ? WHERE brief_id = ?", ("New headline", BRIEF_ID,))
    repo.conn.execute(
        "UPDATE briefs SET review_status = 'approved' WHERE brief_id = ?", (BRIEF_ID,)
    )
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["locked"] is True
    assert report["new_version"] == 0, "nothing was appended over the owner's lock"
    assert report["version"] == 1, "and the item still points at the version it had"
    assert report["moved"] is False
    assert store.get(item_id)["state"] == lifecycle.DRAFTING
    assert "locked" in report["note"]
    assert "version" in report["note"] and "state" in report["note"], report["note"]


# -- rejection: the row goes, the record stays ------------------------------


def test_deleting_a_brief_retires_the_item_as_rejected_and_keeps_every_version(repo):
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    repo.delete_brief(BRIEF_ID, reason="numbers could not be confirmed")
    assert repo.get_brief(BRIEF_ID) is None, "the owner's rule is that rejected briefs are deleted"
    refreshed = store.get(item_id)
    assert refreshed is not None, "the item is the only record left that the story ever existed"
    assert refreshed["state"] == lifecycle.REJECTED
    assert refreshed["brief_id"] is None, "the ON DELETE SET NULL cleared the dangling reference"
    assert store.versions(item_id), "a rejection must not erase what was written"
    last = store.history(item_id)[-1]
    assert last["reason"] == "numbers could not be confirmed"


def test_deleting_a_published_brief_row_does_not_claim_the_story_was_never_out(repo):
    """Published means published: the outside world saw it, so no local delete can reject it."""
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    walk_to(store, item_id, lifecycle.PUBLISHED, reason="package delivered")
    repo.delete_brief(BRIEF_ID, reason="housekeeping")
    refreshed = store.get(item_id)
    assert refreshed["state"] == lifecycle.ARCHIVED
    assert "already been published" in store.history(item_id)[-1]["reason"]
    assert not lifecycle.can_move(lifecycle.PUBLISHED, lifecycle.REJECTED)


def test_deleting_a_brief_with_no_item_writes_nothing_and_still_removes_the_row(repo):
    """The pre-mirror briefs: deleting one must not fail because there is nothing to retire."""
    repo.conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, created_at,"
        " updated_at) VALUES ('brf_orphan', ?, 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?)",
        (EVENT_ID, utc_now(), utc_now()),
    )
    assert repo.delete_brief("brf_orphan")["brief_id"] == "brf_orphan"
    assert ContentStore(repo.conn).get("itm_does_not_exist") is None


def test_retiring_an_already_terminal_item_is_a_no_op(repo):
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    store.transition(item_id, lifecycle.REJECTED, reason="said no")
    before = len(store.history(item_id))
    outcome = retire_item(store.conn, item_id, reason="row deleted afterwards")
    assert outcome["moved"] is False
    assert outcome["state"] == lifecycle.REJECTED
    assert len(store.history(item_id)) == before, "history records moves, not repeats"


def test_retiring_something_that_is_not_there_reports_instead_of_raising(store):
    assert retire_item(store.conn, "itm_nope")["note"] == "no such item"


# -- a broken mirror must not break the brief -------------------------------


def test_a_content_failure_leaves_the_brief_saved_and_the_problem_visible(repo, monkeypatch):
    import lexbrief.storage.repo as repo_module

    def explode(*args, **kwargs):
        raise RuntimeError("content table is unhappy")

    monkeypatch.setattr(repo_module, "sync_brief", explode)
    assert repo.upsert_brief(brief_row()) is True
    assert repo.get_brief(BRIEF_ID)["headline"] == brief_row()["headline"]
    assert "content table is unhappy" in repo.content_sync[-1]["error"]


def test_the_sync_history_stays_bounded(repo, monkeypatch):
    """A run writes dozens of briefs; remembering every outcome forever is a leak."""
    import lexbrief.storage.repo as repo_module

    monkeypatch.setattr(repo_module, "CONTENT_SYNC_HISTORY", 3)
    for index in range(6):
        event_id = f"evt_hist{index:06d}"
        repo.create_event(
            event_id=event_id,
            domain="business",
            title=f"Story {index}",
            event_date="2026-12-11",
            now=f"2026-12-11T05:0{index}:00+00:00",
        )
        repo.upsert_brief(brief_row(brief_id=f"brf_hist{index}", event_id=event_id))
    assert len(repo.content_sync) == 3


def test_syncing_a_brief_that_does_not_exist_says_so(repo):
    assert sync_brief(repo.conn, "brf_ghost")["note"] == "no such brief"


# -- an unlinked brief, and what a dry run promises -------------------------


def test_a_brief_written_before_the_mirror_exists_is_listed_as_unlinked(repo):
    repo.conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, created_at,"
        " updated_at) VALUES ('brf_old', ?, 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?)",
        (EVENT_ID, "2026-12-01T05:00:00+00:00", "2026-12-01T05:00:00+00:00"),
    )
    assert unlinked_brief_ids(repo.conn) == ["brf_old"]
    reports = sync_missing_briefs(repo.conn)
    assert [row["brief_id"] for row in reports] == ["brf_old"]
    assert reports[0]["created"] is True
    assert unlinked_brief_ids(repo.conn) == [], "the repair loop has to converge"


def test_an_item_found_through_its_event_gets_the_brief_linked_to_it(repo):
    """Hand-made first, generated later: one story is one item, not two."""
    store = ContentStore(repo.conn)
    item = store.create(
        kind="brief",
        domain="business",
        title="Placeholder written from the wire copy",
        event_id=EVENT_ID,
        state=lifecycle.DRAFTING,
        reason="dossier started by hand",
    )
    repo.conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, created_at,"
        " updated_at) VALUES ('brf_late', ?, 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?)",
        (EVENT_ID, utc_now(), utc_now()),
    )
    report = sync_brief(repo.conn, "brf_late")
    assert report["item_id"] == item["item_id"]
    assert report["created"] is False, "no duplicate item for the same event"
    assert "linked brief brf_late" in report["note"]
    assert report["version"] == 1
    stored = store.get(str(item["item_id"]))
    assert stored["brief_id"] == "brf_late"
    assert stored["event_id"] == EVENT_ID
    assert len(store.versions(str(item["item_id"]))) == 1


def test_the_preview_promises_exactly_what_the_run_does(repo):
    plan = preview_sync(repo.conn, "brf_missing")
    assert plan["found"] is False and plan["note"] == "no such brief"

    repo.upsert_brief(brief_row())
    store = ContentStore(repo.conn)
    item_id = str(store.by_brief(BRIEF_ID)["item_id"])
    repo.conn.execute(
        "UPDATE briefs SET review_status = 'approved' WHERE brief_id = ?", (BRIEF_ID,)
    )
    plan = preview_sync(repo.conn, BRIEF_ID)
    assert plan["actions"] == [f"move {lifecycle.DRAFTING} → {lifecycle.APPROVAL}"]
    assert plan["blocked"] == []
    sync_brief(repo.conn, BRIEF_ID)
    assert store.get(item_id)["state"] == lifecycle.APPROVAL


def test_a_preview_of_a_publish_names_the_gate_it_will_write(repo):
    """A plan a person reads before running it must not hide the row that appears afterwards.

    ``sync --dry-run`` is the check people actually run against a live database, so a plan that
    said "move drafting → published" while the run wrote an ``approval`` row too would make the
    dry run a guess instead of a preview.
    """
    store, item = write_brief(repo)
    repo.conn.execute(
        "UPDATE briefs SET publish_status = 'published' WHERE brief_id = ?", (BRIEF_ID,)
    )
    plan = preview_sync(repo.conn, BRIEF_ID)
    assert len(plan["actions"]) == 1
    assert plan["actions"][0].startswith(f"move {lifecycle.DRAFTING} → approval → published")
    assert "approval" in plan["actions"][0]
    assert plan["blocked"] == []
    sync_brief(repo.conn, BRIEF_ID)
    assert store.get(str(item["item_id"]))["state"] == lifecycle.PUBLISHED


def test_a_preview_that_is_blocked_does_not_claim_it_wrote_anything(repo):
    store, item = write_brief(repo)
    item_id = str(item["item_id"])
    store.set_lock(item_id, True, reason="hand edit in progress")
    repo.conn.execute(
        "UPDATE briefs SET review_status = 'approved', headline = ? WHERE brief_id = ?",
        ("A different headline", BRIEF_ID),
    )
    plan = preview_sync(repo.conn, BRIEF_ID)
    assert plan["actions"] == []
    assert len(plan["blocked"]) == 2, plan
    rows_before = repo.conn.execute(
        "SELECT COUNT(*) FROM content_versions WHERE item_id = ?", (item_id,)
    ).fetchone()[0]
    preview_sync(repo.conn, BRIEF_ID)
    assert repo.conn.execute(
        "SELECT COUNT(*) FROM content_versions WHERE item_id = ?", (item_id,)
    ).fetchone()[0] == rows_before, "a dry run writes nothing"


def test_a_brief_nobody_can_classify_is_reported_rather_than_guessed(repo):
    """A generation status nobody has seen before must not be mapped onto a state anyway.

    ``state_for_brief`` ranks what the outside world knows above what the model reported, so
    ``published`` outranks a stray status. What it will not do is invent a state for a
    combination with no editorial meaning — that would put fiction in the record.
    """
    store, item = write_brief(repo)
    repo.conn.execute(
        "UPDATE briefs SET publish_status = 'pending', review_status = 'draft',"
        " status = 'queued' WHERE brief_id = ?",
        (BRIEF_ID,),
    )
    report = sync_brief(repo.conn, BRIEF_ID)
    assert report["created"] is False
    assert report["state"] == ""
    assert "no lifecycle state" in report["note"]
    assert "status='queued'" in report["note"]
    assert store.get(str(item["item_id"]))["state"] == lifecycle.DRAFTING
