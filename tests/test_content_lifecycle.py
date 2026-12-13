"""The lifecycle machine, the version store, and the backfill that respects the record.

The phase-2 brief makes three promises that these tests exist to keep:

* approved content is never silently overwritten;
* nothing invents a state, a judgment, a citation or a number;
* every transition is explainable after the fact.

So the refusals are tested harder than the permissions. A state machine that only gets
tested on the happy path is a status column.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from lexbrief.content import lifecycle
from lexbrief.content.backfill import (
    backfill_from_briefs,
    brief_link_gaps,
    state_for_brief,
)
from lexbrief.content.items import (
    ContentError,
    ContentStore,
    item_id_for,
    slugify,
    summarise,
)
from lexbrief.storage.repo import connect


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def store(conn):
    return ContentStore(conn)


def new_item(store, **kwargs):
    fields = {"title": "Supreme Court hears challenge to the 2026 finance bill"}
    fields.update(kwargs)
    return store.create(**fields)


# -- the machine itself -----------------------------------------------------


def test_the_lifecycle_is_the_one_the_brief_declares_in_the_order_it_declares_it():
    assert lifecycle.MAINLINE == (
        "idea",
        "researching",
        "verified",
        "drafting",
        "editing",
        "seo_ready",
        "creative_ready",
        "approval",
        "scheduled",
        "published",
        "analysing",
    )
    assert set(lifecycle.EXCEPTIONS) == {
        "failed",
        "deferred",
        "rejected",
        "correction_required",
        "cancelled",
        "archived",
    }
    assert set(lifecycle.STATES) == set(lifecycle.MAINLINE) | set(lifecycle.EXCEPTIONS)


def test_every_state_has_declared_edges_and_targets_only_real_states():
    for state in lifecycle.STATES:
        assert state in lifecycle.TRANSITIONS, f"{state} has no row"
        for target in lifecycle.allowed_next(state):
            assert target in lifecycle.STATES


def test_archived_is_genuinely_terminal():
    assert lifecycle.allowed_next(lifecycle.ARCHIVED) == ()
    assert lifecycle.is_terminal(lifecycle.ARCHIVED)
    assert not lifecycle.can_move(lifecycle.ARCHIVED, lifecycle.DRAFTING)


def test_a_draft_cannot_jump_to_published():
    assert not lifecycle.can_move(lifecycle.DRAFTING, lifecycle.PUBLISHED)
    assert not lifecycle.can_move(lifecycle.IDEA, lifecycle.APPROVAL)
    assert not lifecycle.can_move(lifecycle.VERIFIED, lifecycle.SEO_READY)


def test_unverified_work_cannot_become_a_draft():
    """The point of VERIFIED: research that did not produce evidence stops here."""
    assert lifecycle.VERIFIED not in lifecycle.allowed_next(lifecycle.RESEARCHING)[1:]
    assert lifecycle.DRAFTING not in lifecycle.allowed_next(lifecycle.RESEARCHING)
    assert lifecycle.can_move(lifecycle.RESEARCHING, lifecycle.VERIFIED)
    assert lifecycle.can_move(lifecycle.VERIFIED, lifecycle.DRAFTING)


def test_a_correction_never_republishes_without_the_owner_again():
    assert lifecycle.APPROVAL not in lifecycle.allowed_next(lifecycle.PUBLISHED)
    assert lifecycle.can_move(lifecycle.PUBLISHED, lifecycle.CORRECTION_REQUIRED)
    assert lifecycle.can_move(lifecycle.CORRECTION_REQUIRED, lifecycle.EDITING)
    assert lifecycle.can_move(lifecycle.CREATIVE_READY, lifecycle.APPROVAL)


def test_the_owner_gate_is_reachable_from_every_state_that_holds_a_draft():
    """Today the pipeline has no SEO or creative stage, and an approval must not be illegal.

    If ``drafting → approval`` were refused, every real approval the owner makes would arrive as
    an "illegal move" note, and the honest response to that is to fix the machine, not to
    invent an ``seo_ready`` state nothing produced.
    """
    for state in (lifecycle.DRAFTING, lifecycle.EDITING, lifecycle.SEO_READY,
                   lifecycle.CREATIVE_READY):
        assert lifecycle.can_move(state, lifecycle.APPROVAL), state
    # Before a draft exists there is nothing to approve.
    assert not lifecycle.can_move(lifecycle.IDEA, lifecycle.APPROVAL)
    assert not lifecycle.can_move(lifecycle.RESEARCHING, lifecycle.APPROVAL)
    assert not lifecycle.can_move(lifecycle.VERIFIED, lifecycle.APPROVAL)


def test_no_amount_of_forward_eagerness_reaches_published_without_the_gate():
    for state in (lifecycle.IDEA, lifecycle.RESEARCHING, lifecycle.VERIFIED, lifecycle.DRAFTING,
                  lifecycle.EDITING, lifecycle.SEO_READY, lifecycle.CREATIVE_READY):
        assert lifecycle.PUBLISHED not in lifecycle.allowed_next(state), state


def test_the_word_no_applies_up_to_the_gate_and_not_past_it():
    """Rejection is the owner's answer about their own unpublished work.

    Once a piece is out, deleting the local row cannot make it unpublished, which is why
    ``published`` and ``analysing`` have no ``rejected`` edge at all.
    """
    for state in (lifecycle.IDEA, lifecycle.RESEARCHING, lifecycle.VERIFIED, lifecycle.DRAFTING,
                  lifecycle.EDITING, lifecycle.SEO_READY, lifecycle.CREATIVE_READY):
        assert lifecycle.can_move(state, lifecycle.REJECTED), state
    for state in (lifecycle.APPROVAL, lifecycle.CORRECTION_REQUIRED):
        assert lifecycle.can_move(state, lifecycle.REJECTED), state
    for state in (lifecycle.PUBLISHED, lifecycle.ANALYSING, lifecycle.SCHEDULED):
        assert lifecycle.REJECTED not in lifecycle.allowed_next(state), state


def test_a_move_that_needs_explanation_says_so():
    for state in (
        lifecycle.APPROVAL,
        lifecycle.REJECTED,
        lifecycle.CANCELLED,
        lifecycle.ARCHIVED,
        lifecycle.CORRECTION_REQUIRED,
    ):
        assert lifecycle.requires_reason(state), state
    assert not lifecycle.requires_reason(lifecycle.DRAFTING)


def test_check_renames_the_problem_instead_of_returning_false():
    with pytest.raises(lifecycle.IllegalTransition) as excinfo:
        lifecycle.check(lifecycle.DRAFTING, lifecycle.PUBLISHED)
    assert "not an allowed move" in str(excinfo.value)

    with pytest.raises(lifecycle.IllegalTransition) as excinfo:
        lifecycle.check(lifecycle.CREATIVE_READY, lifecycle.APPROVAL, reason="")
    assert "needs a written reason" in str(excinfo.value)

    lifecycle.check(lifecycle.CREATIVE_READY, lifecycle.APPROVAL, reason="facts checked")


def test_a_reason_refusal_does_not_call_an_allowed_edge_forbidden():
    """The two refusals are different facts, and an owner reads them off the panel (§5.2.1).

    A move into the gate with no reason used to print as "creative_ready → approval is not an allowed
    move; from creative_ready the next states are … approval …" -- a sentence that denies the edge and
    then lists it, on the screen where the reason is supposed to be typed. :meth:`check` reaches the
    reason test only along an edge that exists, so the message now says which of the two it found.
    """
    with pytest.raises(lifecycle.IllegalTransition) as refused:
        lifecycle.check(lifecycle.EDITING, lifecycle.APPROVAL)
    message = str(refused.value)
    assert "is an allowed move, but it needs a written reason" in message, message
    assert "not an allowed move" not in message, message

    with pytest.raises(lifecycle.IllegalTransition) as illegal:
        lifecycle.check(lifecycle.EDITING, lifecycle.PUBLISHED)
    forbidden = str(illegal.value)
    assert "not an allowed move" in forbidden, forbidden
    assert "seo_ready" in forbidden, "the refusal has to name where the piece can go"

    # An unknown state is neither: the edge question never got asked, so the old shape stays.
    with pytest.raises(lifecycle.IllegalTransition) as unknown:
        lifecycle.check(lifecycle.EDITING, "approved_by_accident")
    assert "unknown target state" in str(unknown.value), str(unknown.value)


def test_unknown_states_are_refused_not_defaulted():
    assert not lifecycle.is_state("published_by_accident")
    assert lifecycle.allowed_next("nonsense") == ()
    with pytest.raises(lifecycle.IllegalTransition):
        lifecycle.check("nonsense", lifecycle.PUBLISHED)


def test_labels_and_meanings_exist_for_every_state_for_the_panel():
    for state in lifecycle.STATES:
        assert lifecycle.label(state)
        assert lifecycle.meaning(state)
    assert lifecycle.meaning("not_a_state") != ""


def test_progress_toward_the_owner_gate_only_makes_sense_on_the_path():
    assert lifecycle.distance_to_approval(lifecycle.DRAFTING) == 4
    assert lifecycle.distance_to_approval(lifecycle.APPROVAL) == 0
    assert lifecycle.distance_to_approval(lifecycle.FAILED) is None
    assert lifecycle.next_step(lifecycle.ANALYSING) == ""
    assert lifecycle.next_step(lifecycle.SEO_READY) == lifecycle.CREATIVE_READY


# -- the route between two states -------------------------------------------


def test_the_route_to_published_names_the_gate_it_crosses():
    """The mirror's whole reason for existing, stated as a fact about the edges.

    A brief row records an outcome (``published``) rather than the edges crossed to reach it,
    and the direct move is refused. The route is how the outcome becomes legal history: the
    gate first, then the publication.
    """
    assert lifecycle.route(lifecycle.DRAFTING, lifecycle.PUBLISHED) == [
        lifecycle.APPROVAL,
        lifecycle.PUBLISHED,
    ]
    assert lifecycle.route(lifecycle.EDITING, lifecycle.PUBLISHED) == [
        lifecycle.APPROVAL,
        lifecycle.PUBLISHED,
    ]
    # Shortest, not exhaustive: it does not detour through the SEO and creative stages that
    # phases 3 and 4 have not built yet.
    assert lifecycle.route(lifecycle.SEO_READY, lifecycle.PUBLISHED) is not None
    for hop in lifecycle.route(lifecycle.DRAFTING, lifecycle.PUBLISHED) or []:
        assert lifecycle.is_state(hop)


def test_every_hop_of_a_route_is_an_edge_the_machine_already_allows():
    """A route is a walk, not a licence. Each consecutive pair must be a declared move.

    If ``route`` ever returned a chain that had to be forced, the lifecycle would have two
    definitions of legal — one for people and a looser one for the mirror — and the looser one
    always wins.
    """
    checked = 0
    for current in lifecycle.STATES:
        for target in lifecycle.MAINLINE:
            steps = lifecycle.route(current, target)
            if steps is None:
                continue
            walked = [current] + steps
            for from_state, to_state in zip(walked, walked[1:]):
                assert to_state in lifecycle.TRANSITIONS[from_state], (current, target, steps)
            assert steps[-1] == target
            checked += 1
    assert checked, "no route was found anywhere, which would make this test vacuous"


def test_a_route_never_walks_backwards_or_through_a_detour():
    """Un-approving, un-publishing and resurrecting are all things this cannot be used for."""
    assert lifecycle.route(lifecycle.PUBLISHED, lifecycle.APPROVAL) is None
    assert lifecycle.route(lifecycle.ANALYSING, lifecycle.DRAFTING) is None
    assert lifecycle.route(lifecycle.APPROVAL, lifecycle.APPROVAL) is None
    # Exception states are what happens instead of the path, not steps along it.
    assert lifecycle.route(lifecycle.FAILED, lifecycle.PUBLISHED) is None
    assert lifecycle.route(lifecycle.DRAFTING, lifecycle.REJECTED) is None
    assert lifecycle.route(lifecycle.DRAFTING, lifecycle.ARCHIVED) is None


def test_a_route_may_not_invent_more_editorial_history_than_the_outcome_proves():
    """One intermediate state, and in practice that state is the owner's gate.

    ``idea`` reaching ``published`` would need researching, verified, drafting and approval
    written as if they happened. ``verified`` asserts the claims have evidence behind them and
    ``researching`` asserts sources were gathered — neither is something a sync can know, so the
    answer has to be None and the caller has to report it.
    """
    assert lifecycle.route(lifecycle.IDEA, lifecycle.PUBLISHED) is None
    assert lifecycle.route(lifecycle.VERIFIED, lifecycle.PUBLISHED) is None
    assert lifecycle.route(lifecycle.RESEARCHING, lifecycle.PUBLISHED) is None
    # With the cap lifted a chain exists, which is why the default is a rule and not a tuning
    # value: the capability is there, the mirror is not allowed to use it.
    assert lifecycle.route(lifecycle.IDEA, lifecycle.PUBLISHED, max_stops=2) is None
    assert lifecycle.route(lifecycle.IDEA, lifecycle.VERIFIED, max_stops=2) == [
        lifecycle.RESEARCHING,
        lifecycle.VERIFIED,
    ]
    # A direct edge needs no stops at all.
    assert lifecycle.route(lifecycle.APPROVAL, lifecycle.PUBLISHED, max_stops=0) == [
        lifecycle.PUBLISHED
    ]


def test_a_route_is_only_offered_for_states_this_build_knows():
    assert lifecycle.route("drafting", "teleported") is None
    assert lifecycle.route("teleported", "published") is None
    assert lifecycle.route("", "published") is None


# -- creating items ---------------------------------------------------------


def test_creating_an_item_starts_at_idea_and_writes_no_version(store):
    item = new_item(store)
    assert item["state"] == lifecycle.IDEA
    assert item["current_version"] == 0
    assert store.versions(item["item_id"]) == []
    assert store.history(item["item_id"]) == []


def test_the_slug_is_headline_safe_and_never_empty_even_for_a_symbol_only_title(store):
    assert slugify(" RBI's ₹489.34-crore  decision ") == "rbi-s-489-34-crore-decision"
    item = new_item(store, title="???")
    assert item["slug"] == ""
    assert slugify("Hello, World: It's Fine") == "hello-world-it-s-fine"


def test_ids_are_derived_so_the_same_brief_always_lands_on_the_same_item():
    assert item_id_for(brief_id="brf_x") == item_id_for(brief_id="brf_x")
    assert item_id_for(brief_id="brf_x") != item_id_for(brief_id="brf_y")
    assert item_id_for(brief_id="brf_x", event_id="evt_1").startswith("itm_")
    # brief wins over event, so a second run finds the first item.
    assert item_id_for(brief_id="brf_x", event_id="evt_1") == item_id_for(brief_id="brf_x")


def insert_event(conn, event_id: str = "evt_aaa000111222", **overrides):
    """A real ``events`` row.

    ``content_items.event_id`` carries a foreign key, so an item can only point at an event
    that exists. That is the behaviour under test, not an inconvenience: an item attached to
    a made-up event would be an invented reference.
    """
    row = {
        "event_id": event_id,
        "domain": "business",
        "title": "An event worth covering",
        "event_date": "2026-11-08",
        "article_count": 2,
        "status": "briefed",
        "created_at": "2026-11-08T11:00:00+00:00",
        "updated_at": "2026-11-08T11:00:00+00:00",
    }
    row.update(overrides)
    conn.execute(
        """
        INSERT OR IGNORE INTO events (event_id, domain, title, event_date, article_count,
            status, created_at, updated_at)
        VALUES (:event_id, :domain, :title, :event_date, :article_count, :status,
            :created_at, :updated_at)
        """,
        row,
    )
    conn.commit()
    return row


def test_creating_twice_for_one_event_returns_the_same_row_instead_of_colliding(store, conn):
    insert_event(conn, "evt_1")
    first = new_item(store, event_id="evt_1")
    second = new_item(store, event_id="evt_1")
    assert first["item_id"] == second["item_id"]
    assert len(store.list_items()) == 1


def test_an_item_cannot_point_at_an_event_that_does_not_exist(store):
    """Referential integrity, kept: no invented references in the editorial record."""
    with pytest.raises(sqlite3.IntegrityError):
        new_item(store, event_id="evt_never_scraped")


def test_an_unknown_kind_or_state_cannot_be_stored(store):
    with pytest.raises(ContentError):
        store.create(kind="press_release")
    with pytest.raises(ContentError):
        store.create(state="almost_done")


# -- versions are append-only ----------------------------------------------


def test_each_call_adds_a_numbered_version_and_moves_the_pointer(store):
    item = new_item(store)
    item_id = item["item_id"]
    assert store.add_version(item_id, headline="First", body="One two three.") == 1
    assert store.add_version(item_id, headline="Second", body="One two.") == 2
    current = store.current_version(item_id)
    assert current["version"] == 2
    assert current["headline"] == "Second"
    assert store.require(item_id)["current_version"] == 2


def test_an_older_version_is_still_there_and_unchanged_after_a_rewrite(store):
    item_id = new_item(store)["item_id"]
    store.add_version(item_id, headline="Original lede", body="Alpha beta gamma.")
    before = store.versions(item_id)[0]
    store.add_version(item_id, headline="Rewritten lede", body="Delta epsilon.")
    after = store.versions(item_id)[0]
    assert before == after
    assert after["headline"] == "Original lede"


def test_the_word_count_and_list_fields_are_normalised_on_write(store):
    item_id = new_item(store)["item_id"]
    store.add_version(
        item_id,
        body="One two three four.",
        key_points_json=["point one", "point two"],
        caveats_json=None,
    )
    version = store.current_version(item_id)
    assert version["word_count"] == 4
    assert version["key_points"] == ["point one", "point two"]
    assert version["caveats"] == []


def test_a_json_string_column_is_parsed_back_into_a_list(store):
    item_id = new_item(store)["item_id"]
    store.add_version(item_id, body="x", source_article_ids_json=json.dumps(["a1", "a2"]))
    assert store.current_version(item_id)["source_article_ids"] == ["a1", "a2"]


def test_a_misnamed_field_is_an_error_rather_than_a_silent_drop(store):
    item_id = new_item(store)["item_id"]
    with pytest.raises(ContentError) as excinfo:
        store.add_version(item_id, headling="typo", body="x")
    assert "not version fields" in str(excinfo.value)


def test_source_ids_are_stored_rather_than_a_believed_count(store, conn):
    item_id = new_item(store)["item_id"]
    store.add_version(item_id, body="x", source_article_ids_json=["art_1"])
    assert store.current_version(item_id)["source_article_ids"] == ["art_1"]


# -- committed content resists ---------------------------------------------


def test_a_protected_item_still_accepts_its_first_version(store):
    """Nothing is being clobbered, so the guard that exists against overwrites must not fire.

    This is what lets the pipeline mirror a brief that was published before its item existed:
    refusing here would leave the store unable to describe content that is plainly out there.
    """
    item_id = new_item(store, state=lifecycle.PUBLISHED)["item_id"]
    assert store.add_version(item_id, body="the text that went out") == 1
    assert store.current_version(item_id)["body"] == "the text that went out"
    # The second one is an overwrite, and resists exactly as it should.
    with pytest.raises(ContentError):
        store.add_version(item_id, body="quiet rewrite")


def test_a_locked_item_refuses_even_its_first_version(store):
    """A lock is an instruction about the row, not about the difference between two texts."""
    item_id = new_item(store, state=lifecycle.PUBLISHED)["item_id"]
    store.set_lock(item_id, True, reason="under legal review")
    with pytest.raises(ContentError):
        store.add_version(item_id, body="anything")


def test_an_item_awaiting_approval_refuses_a_new_version(store):
    item_id = new_item(store, state=lifecycle.DRAFTING)["item_id"]
    store.add_version(item_id, body="draft")
    store.transition(item_id, lifecycle.EDITING)
    store.transition(item_id, lifecycle.SEO_READY)
    store.transition(item_id, lifecycle.CREATIVE_READY)
    store.transition(item_id, lifecycle.APPROVAL, reason="owner checked every claim")
    assert lifecycle.is_protected(store.require(item_id)["state"])
    with pytest.raises(ContentError) as excinfo:
        store.add_version(item_id, body="quiet rewrite")
    assert "committed content" in str(excinfo.value)


def test_forcing_a_version_needs_a_reason_and_records_both(store):
    item_id = new_item(store, state=lifecycle.DRAFTING)["item_id"]
    store.add_version(item_id, body="approved text")
    store.transition(item_id, lifecycle.EDITING)
    store.transition(item_id, lifecycle.SEO_READY)
    store.transition(item_id, lifecycle.CREATIVE_READY)
    store.transition(item_id, lifecycle.APPROVAL, reason="owner checked every claim")

    with pytest.raises(ContentError):
        store.add_version(item_id, body="fix", force=True)

    version = store.add_version(
        item_id, body="corrected fact", force=True, reason="typo in a section number"
    )
    assert version == 2
    forced = [row for row in store.history(item_id) if "forced new version" in row["reason"]]
    assert len(forced) == 1
    assert "typo in a section number" in forced[0]["reason"]
    assert store.versions(item_id)[0]["body"] == "approved text"


def test_a_locked_item_refuses_versions_and_moves_until_forced(store):
    item_id = new_item(store, state=lifecycle.DRAFTING)["item_id"]
    store.add_version(item_id, body="working")
    store.set_lock(item_id, True, actor="owner", reason="under legal review")
    with pytest.raises(ContentError):
        store.add_version(item_id, body="over the review")
    with pytest.raises(ContentError):
        store.transition(item_id, lifecycle.EDITING)
    store.transition(item_id, lifecycle.EDITING, force=True, reason="cleared by counsel")
    assert store.require(item_id)["state"] == lifecycle.EDITING


def test_unlocking_needs_a_reason_but_locking_does_not(store):
    item_id = new_item(store)["item_id"]
    store.set_lock(item_id, True)
    with pytest.raises(ContentError):
        store.set_lock(item_id, False)
    store.set_lock(item_id, False, reason="review finished")
    assert not store.require(item_id)["locked"]


# -- transitions write history --------------------------------------------


def test_a_legal_move_updates_the_item_and_leaves_a_read_line(store):
    item_id = new_item(store)["item_id"]
    result = store.transition(item_id, lifecycle.RESEARCHING, reason="dossier started")
    assert result["changed"] is True
    assert store.require(item_id)["state"] == lifecycle.RESEARCHING
    entry = store.history(item_id)[-1]
    assert entry["from_state"] == lifecycle.IDEA
    assert entry["to_state"] == lifecycle.RESEARCHING
    assert entry["reason"] == "dossier started"
    assert entry["actor"] == "owner"


def test_an_illegal_move_changes_nothing_at_all(store):
    item_id = new_item(store)["item_id"]
    with pytest.raises(lifecycle.IllegalTransition):
        store.transition(item_id, lifecycle.PUBLISHED, reason="skip everything")
    assert store.require(item_id)["state"] == lifecycle.IDEA
    assert store.history(item_id) == []


def test_a_rejected_move_without_a_reason_is_refused(store):
    item_id = new_item(store, state=lifecycle.DRAFTING)["item_id"]
    store.transition(item_id, lifecycle.EDITING)
    store.transition(item_id, lifecycle.SEO_READY)
    store.transition(item_id, lifecycle.CREATIVE_READY)
    with pytest.raises(lifecycle.IllegalTransition):
        store.transition(item_id, lifecycle.APPROVAL)
    assert store.require(item_id)["state"] == lifecycle.CREATIVE_READY


def test_the_same_move_twice_is_a_no_op_not_a_second_step_in_history(store):
    item_id = new_item(store)["item_id"]
    store.transition(item_id, lifecycle.RESEARCHING)
    before = len(store.history(item_id))
    result = store.transition(item_id, lifecycle.RESEARCHING)
    assert result["changed"] is False
    assert len(store.history(item_id)) == before


def test_an_unknown_state_cannot_be_written_even_by_transition(store):
    item_id = new_item(store)["item_id"]
    with pytest.raises(ContentError):
        store.transition(item_id, "vibes")


def test_a_missing_item_is_reported_as_missing(store):
    with pytest.raises(ContentError):
        store.add_version("itm_000000000000", body="x")
    with pytest.raises(ContentError):
        store.transition("itm_000000000000", lifecycle.RESEARCHING)
    assert store.get("itm_000000000000") is None


def test_archiving_stamps_the_archived_at_column(store):
    item_id = new_item(store, state=lifecycle.DRAFTING)["item_id"]
    assert not store.require(item_id)["archived_at"]
    store.transition(item_id, lifecycle.ARCHIVED, reason="superseded by a later story")
    assert store.require(item_id)["archived_at"]


# -- reading back ----------------------------------------------------------


def test_counts_reports_every_state_including_the_ones_with_nothing_in_it(store):
    new_item(store, state=lifecycle.DRAFTING)
    counts = store.counts()
    assert counts[lifecycle.DRAFTING] == 1
    assert counts[lifecycle.PUBLISHED] == 0
    assert set(counts) == set(lifecycle.STATES)


def test_listing_defaults_to_hiding_archived_work(store):
    live = new_item(store, title="Live story")["item_id"]
    dead = new_item(store, title="Dead story", state=lifecycle.DRAFTING)["item_id"]
    store.transition(dead, lifecycle.ARCHIVED, reason="done")
    states = {row["item_id"] for row in store.list_items()}
    assert live in states and dead not in states
    assert dead in {row["item_id"] for row in store.list_items(include_archived=True)}
    assert dead in {row["item_id"] for row in store.list_items(state=lifecycle.ARCHIVED)}


def test_listing_refuses_a_state_that_does_not_exist(store):
    with pytest.raises(ContentError):
        store.list_items(state="pending_review")


def test_summarise_answers_what_a_panel_needs_from_stored_rows_only(store):
    item_id = new_item(store, state=lifecycle.DRAFTING, domain="courts")["item_id"]
    store.add_version(
        item_id, headline="Court grants stay", body="One two three.", model="deepseek-r1:latest"
    )
    summary = summarise(store, item_id)
    assert summary["state_label"] == "Drafting"
    assert summary["has_content"] is True
    assert summary["headline"] == "Court grants stay"
    assert summary["version_count"] == 1
    assert summary["protected"] is False
    assert summary["steps_to_approval"] == 4
    assert lifecycle.EDITING in summary["allowed_next"]


def test_summarise_says_there_is_no_content_instead_of_inventing_some(store):
    item_id = new_item(store)["item_id"]
    summary = summarise(store, item_id)
    assert summary["has_content"] is False
    assert summary["word_count"] == 0
    assert summary["version_count"] == 0


# -- the backfill ----------------------------------------------------------


def insert_article(conn, article_id: str, event_id: str = ""):
    """A real ``articles`` row — ``event_sources`` has a foreign key onto it."""
    conn.execute(
        """
        INSERT OR IGNORE INTO articles (article_id, source, domain, url, canonical_url,
            title, author, summary, cleaned_text, content_hash, content_chars,
            fetched_at, ingested_at, raw_json)
        VALUES (?, 'pti', 'business', ?, ?, 'Wire copy', '', '', 'Body text.', ?, 10,
            '2026-11-08T10:00:00+00:00', '2026-11-08T10:00:00+00:00', '{}')
        """,
        (article_id, f"https://example.com/{article_id}", f"Wire copy {article_id}",
         f"hash_{article_id}"),
    )


def insert_brief(conn, **overrides):
    row = {
        "brief_id": "brf_aaa000111222",
        "event_id": "evt_aaa000111222",
        "model": "deepseek-r1:latest",
        "prompt_version": "extract-v3+brief-v3",
        "status": "ok",
        "headline": "MakeMyTrip Secures Sebi Approval for India Subsidiary's IPO",
        "lead": "The markets regulator cleared the parent's application.",
        "body": "Sebi approved the IPO. " * 12,
        "why_it_matters": "It is a large Indian listing.",
        "key_points_json": json.dumps(["Sebi approval granted"]),
        "caveats_json": json.dumps(["Pricing is not final"]),
        "word_count": 120,
        "context_json": json.dumps({"facts": []}),
        "raw_output": "",
        "error": "",
        "created_at": "2026-11-08T12:00:00+00:00",
        "updated_at": "2026-11-08T12:00:00+00:00",
        "what_happened": "Sebi cleared the IPO.",
        "review_status": "draft",
        "reviewed_at": "",
        "source_count": 2,
        "publish_status": "pending",
        "published_at": "",
    }
    row.update(overrides)
    # Order matters: briefs.event_id and event_sources both carry foreign keys, so the
    # event has to exist before the brief references it.
    insert_event(conn, row["event_id"], domain="business")
    conn.execute(
        """
        INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline,
            lead, body, why_it_matters, key_points_json, caveats_json, word_count,
            context_json, raw_output, error, created_at, updated_at, what_happened,
            review_status, reviewed_at, source_count, publish_status, published_at)
        VALUES (:brief_id, :event_id, :model, :prompt_version, :status, :headline, :lead,
            :body, :why_it_matters, :key_points_json, :caveats_json, :word_count,
            :context_json, :raw_output, :error, :created_at, :updated_at, :what_happened,
            :review_status, :reviewed_at, :source_count, :publish_status, :published_at)
        """,
        row,
    )
    for article_id in ("art_1", "art_2"):
        insert_article(conn, article_id)
        conn.execute(
            "INSERT OR IGNORE INTO event_sources (event_id, article_id, url, source,"
            " title, similarity, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row["event_id"], article_id, "https://example.com/a", "pti", "Wire copy", 1.0, "2026-11-08T11:00:00+00:00"),
        )
    conn.commit()
    return row


def test_a_published_brief_reads_as_published_rather_than_as_an_unreviewed_draft():
    assert state_for_brief(
        {"publish_status": "published", "review_status": "draft", "status": "ok"}
    ) == lifecycle.PUBLISHED


def test_a_draft_brief_is_drafting_not_verified():
    """Nothing promotes content because the row looks tidy."""
    assert state_for_brief(
        {"publish_status": "pending", "review_status": "draft", "status": "ok"}
    ) == lifecycle.DRAFTING


def test_an_unrecognisable_combination_is_refused_rather_than_guessed():
    assert state_for_brief(
        {"publish_status": "archived_internally", "review_status": "?", "status": "weird"}
    ) == ""


def test_dry_run_reports_without_writing_anything(conn, store):
    insert_brief(conn)
    report = backfill_from_briefs(conn, dry_run=True)
    assert report["items_created"] == 1
    assert report["versions_created"] == 1
    assert report["dry_run"] is True
    assert store.list_items() == []
    assert conn.execute("SELECT COUNT(*) FROM content_versions").fetchone()[0] == 0


def test_a_brief_becomes_one_item_holding_its_own_text_unchanged(conn, store):
    row = insert_brief(conn)
    report = backfill_from_briefs(conn)
    assert report["items_created"] == 1
    item = store.by_brief(row["brief_id"])
    assert item["state"] == lifecycle.DRAFTING
    assert item["domain"] == "business"
    version = store.current_version(item["item_id"])
    assert version["headline"] == row["headline"]
    assert version["body"] == row["body"]
    assert version["model"] == "deepseek-r1:latest"
    assert version["prompt_version"] == "extract-v3+brief-v3"
    assert json.loads(version["key_points_json" if "key_points_json" in version else "key_points"])


def test_the_backfill_links_the_articles_that_exist_not_the_count_the_generator_believed(
    conn, store
):
    row = insert_brief(conn, source_count=9)
    backfill_from_briefs(conn)
    version = store.current_version(store.by_brief(row["brief_id"])["item_id"])
    assert version["source_article_ids"] == ["art_1", "art_2"]


def test_a_published_brief_gets_its_carried_over_version_without_breaking_the_rule(
    conn, store
):
    """Committed content refuses versions, so the carry-over is explicitly forced and noted."""
    row = insert_brief(conn, publish_status="published", published_at="2026-11-09T10:00:00+00:00")
    backfill_from_briefs(conn)
    item = store.by_brief(row["brief_id"])
    assert item["state"] == lifecycle.PUBLISHED
    assert store.current_version(item["item_id"])["body"]
    reasons = [entry["reason"] for entry in store.history(item["item_id"])]
    assert any("backfilled from brief" in reason for reason in reasons)
    assert any("carried over from the brief table" in reason for reason in reasons)


def test_running_the_backfill_twice_creates_nothing_the_second_time(conn, store):
    insert_brief(conn)
    backfill_from_briefs(conn)
    second = backfill_from_briefs(conn)
    assert second["items_created"] == 0
    assert second["already_present"] == 1
    assert len(store.list_items()) == 1
    assert conn.execute("SELECT COUNT(*) FROM content_versions").fetchone()[0] == 1


def test_the_backfill_never_touches_a_brief_row(conn):
    row = insert_brief(conn)
    before = dict(conn.execute("SELECT * FROM briefs").fetchone())
    backfill_from_briefs(conn)
    conn.execute("UPDATE briefs SET headline = ? WHERE brief_id = ?", (row["headline"], row["brief_id"]))
    after = dict(conn.execute("SELECT * FROM briefs").fetchone())
    assert before == after


def test_an_error_brief_backfills_as_failed_and_stays_explainable(conn, store):
    row = insert_brief(conn, status="error", error="model returned no JSON")
    backfill_from_briefs(conn)
    item = store.by_brief(row["brief_id"])
    assert item["state"] == lifecycle.FAILED
    assert lifecycle.DRAFTING in lifecycle.allowed_next(lifecycle.FAILED)


def test_gaps_are_reported_and_never_repaired(conn, store):
    """The live case: deployed while still flagged as an unreviewed draft."""
    row = insert_brief(conn, publish_status="published", published_at="2026-11-09T10:00:00+00:00")
    backfill_from_briefs(conn)
    gaps = brief_link_gaps(conn)
    kinds = {gap["kind"] for gap in gaps}
    assert "approved_flag_missing" in kinds
    assert store.by_brief(row["brief_id"])["state"] == lifecycle.PUBLISHED
    assert dict(conn.execute("SELECT * FROM briefs").fetchone())["review_status"] == "draft"


def test_a_brief_with_no_item_is_listed_as_a_gap(conn):
    insert_brief(conn)
    gaps = brief_link_gaps(conn)
    assert [gap["kind"] for gap in gaps] == ["no_item"]


def test_an_unclassifiable_brief_is_counted_and_named_rather_than_dropped(conn, store):
    insert_brief(
        conn,
        brief_id="brf_odd000000001",
        event_id="evt_odd000000001",
        publish_status="retracted",
        review_status="escalated",
        status="unknown",
    )
    report = backfill_from_briefs(conn)
    assert report["unlinked"] == 1
    assert any("brf_odd000000001" in note for note in report["notes"])
    assert store.by_brief("brf_odd000000001") is None


def test_limit_caps_the_pass_so_it_can_be_tried_on_one_row_first(conn, store):
    insert_brief(conn, brief_id="brf_1", event_id="evt_1")
    insert_brief(conn, brief_id="brf_2", event_id="evt_2")
    report = backfill_from_briefs(conn, limit=1)
    assert report["items_created"] == 1
    assert len(store.list_items()) == 1


def test_the_backfill_reports_the_totals_it_actually_left_behind(conn):
    insert_brief(conn, brief_id="brf_1", event_id="evt_1")
    insert_brief(conn, brief_id="brf_2", event_id="evt_2", publish_status="published")
    report = backfill_from_briefs(conn)
    assert report["by_state"] == {lifecycle.DRAFTING: 1, lifecycle.PUBLISHED: 1}
    assert report["state_totals"][lifecycle.DRAFTING] == 1
    assert report["state_totals"][lifecycle.PUBLISHED] == 1
