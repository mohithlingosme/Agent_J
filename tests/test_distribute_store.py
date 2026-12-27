"""The promises :mod:`lexbrief.distribute.store` and :mod:`lexbrief.distribute.controls` make.

Nine things are tested here, in two halves, because these two modules are the only reason
"did it go out?" has an answer instead of a memory.

**The ledger** (:mod:`store`)

1. **One row per piece per channel, forever.** :func:`store.publication_identity` derives the primary
   key from the natural key, so a retry after a refused upload *updates* the row. A fresh row per
   attempt would hide the attempt count, which is the one number that says a channel is broken.
2. **``None`` and ``""`` mean different things, and that is the whole sentinel design.** Leaving a
   field unnamed keeps what the platform already said; naming it empty clears it. A failed retry must
   not erase the URL of a piece that is still live, and a withdrawal must not leave an old link
   looking current.
3. **An attempt is only an attempt when something was reached for.** ``attempt=True`` bumps the
   counter and stamps the time; recording a decision does not.
4. **The row defaults to a zero cost and refuses a negative one.** ``created_at`` is write-once and
   ``cost_inr`` starts at 0; since schema v6 the zero pin is lifted so a metered amount is storable,
   but a negative value is still refused by the schema's ``CHECK`` and asserted here.
5. **Unknown words are refused at the door**, and a rejection deletes the rows with the brief.

**The owner's controls** (:mod:`controls`)

6. **Every default is the safe one:** not paused, not automatic. A brand-new database behaves exactly
   like an initialised one, because absence reads as "manual".
7. **The master pause stops all five channels and cannot be walked past**, while a per-platform hold
   stays independent of it — and lifting one never touches the other.
8. **Automatic publishing needs three things at once** — an actor, an explicit confirmation and a
   written reason — because it is the one switch that lets the platform act without a person.
9. **What the CLI prints is what the code enforces:** :data:`store.STATES`,
    :data:`store.STATE_MEANING` and :func:`controls.render_markdown` describe one row the same way.

Nothing here touches a network, a platform, or an owner's real ``data/`` directory: the ledger is an
in-memory database and every secret in the file is a fake.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.distribute import controls, store
from lexbrief.storage.repo import connect

NOW = "2026-12-12T09:00:00+00:00"
LATER = "2026-12-12T11:30:00+00:00"
BRIEF = "brf_ledger01"
EVENT = "evt_ledger01"


@pytest.fixture()
def conn():
    """The real v5 schema, empty. :func:`repo.connect` runs ``initialize_schema`` on open."""
    connection = connect(":memory:")
    yield connection
    connection.close()


def write(conn, **kwargs):
    """``store.record`` with the identity every caller repeats, for the terse cases below."""
    values = {
        "platform": "website",
        "brief_id": BRIEF,
        "state": "planned",
        "event_id": EVENT,
        "at": NOW,
    }
    values.update(kwargs)
    return store.record(conn, **values)


# --------------------------------------------------------------------------- the ledger


def test_the_natural_key_is_the_identity(conn):
    """A retry updates one row instead of adding a second one.

    The id is derived, so it is stable across processes and identical for two callers who never
    spoke to each other — which is what lets a scheduled run and a panel button share a row.
    """
    first = store.record(conn, platform="website", brief_id=BRIEF, state="uploading", at=NOW)
    second = store.record(conn, platform="website", brief_id=BRIEF, state="failed", at=LATER)
    assert first["created"] is True
    assert second["created"] is False
    assert first["row"]["publication_id"] == second["row"]["publication_id"]
    assert store.publication_identity("website", BRIEF) == first["row"]["publication_id"]
    assert len(store.for_brief(conn, BRIEF)) == 1
    # Different channel, same piece: a separate row is the point of the key.
    other = store.record(conn, platform="youtube", brief_id=BRIEF, state="planned", at=NOW)
    assert other["row"]["publication_id"] != first["row"]["publication_id"]


def test_an_unnamed_field_keeps_what_the_platform_said(conn):
    """``None`` means "leave it", and that is what saves a live URL from a failed retry."""
    store.record(
        conn,
        platform="website",
        brief_id=BRIEF,
        state="published",
        url="https://mohiths-brief.pages.dev/brief/x.md",
        external_id="ext-1",
        verified=True,
        verify_detail="read back, headline present",
        at=NOW,
    )
    again = store.record(
        conn, platform="website", brief_id=BRIEF, state="failed", error="the deploy exited 1"
    )
    row = again["row"]
    assert row["url"] == "https://mohiths-brief.pages.dev/brief/x.md"
    assert row["external_id"] == "ext-1"
    assert row["verified"] == 1, "a later failure is not evidence that the page went away"
    assert row["state"] == "failed"
    assert row["error"] == "the deploy exited 1"


def test_naming_a_field_empty_clears_it(conn):
    """A withdrawal has to be able to say "there is no link", which ``None`` cannot."""
    write(conn, state="published", url="https://mohiths-brief.pages.dev/brief/x.md", at=NOW)
    row = write(conn, state="cancelled", url="", at=LATER)["row"]
    assert row["url"] == ""
    assert row["state"] == "cancelled"


def test_the_sentinel_cannot_be_confused_with_a_value(conn):
    """The two ways to say "nothing" are different and both are reachable."""
    store.record(
        conn, platform="instagram", brief_id=BRIEF, state="published",
        url="https://instagram.com/p/live/", at=NOW,
    )
    cleared = store.record(
        conn, platform="instagram", brief_id=BRIEF, state="cancelled",
        url="", error="", verified=False, at=LATER,
    )["row"]
    assert cleared["url"] == ""
    assert cleared["error"] == ""
    assert cleared["verified"] == 0
    kept = store.record(
        conn, platform="instagram", brief_id=BRIEF, state="published", at=LATER
    )["row"]
    assert kept["state"] == "published"
    assert kept["verified"] == 0, "verified was explicitly cleared earlier and stays cleared"


def test_an_attempt_is_only_counted_when_something_was_reached_for(conn):
    """Recording a decision is bookkeeping; contacting a platform is an attempt."""
    store.record(conn, platform="youtube", brief_id=BRIEF, state="planned", at=NOW)
    row = store.record(
        conn, platform="youtube", brief_id=BRIEF, state="package_ready", at=NOW
    )["row"]
    assert (row["attempts"], row["last_attempt_at"]) == (0, "")
    row = store.record(
        conn, platform="youtube", brief_id=BRIEF, state="deferred", attempt=True, at=LATER
    )["row"]
    assert (row["attempts"], row["last_attempt_at"]) == (1, LATER)
    row = store.record(
        conn, platform="youtube", brief_id=BRIEF, state="deferred", attempt=True, at=LATER
    )["row"]
    assert row["attempts"] == 2, "the count is how an owner sees a channel that keeps failing"


def test_a_row_keeps_its_created_at_and_refuses_a_negative_cost(conn):
    """``created_at`` is write-once; the cost defaults to zero and a negative one is refused."""
    created = store.record(conn, platform="rss", brief_id=BRIEF, state="planned", at=NOW)
    assert created["row"]["cost_inr"] == 0
    for state in ("deferred", "uploading", "published"):
        row = store.record(
            conn, platform="rss", brief_id=BRIEF, state=state, at=LATER, attempt=True
        )["row"]
        assert row["created_at"] == NOW, f"{state} must not rewrite when the channel began"
        assert row["cost_inr"] == 0
    # The database agrees, independently of the code path: the CHECK constraint is real.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE publications SET cost_inr = -1 WHERE brief_id = ?", (BRIEF,))


def test_cost_defaults_to_zero_on_the_first_write_too(conn):
    """The INSERT path starts at zero as firmly as the UPDATE path keeps it there."""
    row = store.record(conn, platform="linkedin", brief_id=BRIEF, state="package_ready")["row"]
    assert row["cost_inr"] == 0
    assert row["created_at"] == row["updated_at"]


def test_words_the_build_does_not_know_are_refused(conn):
    """A typo in a platform or a state is an error, not a silently unrelated row."""
    for kwargs, kind in (
        ({"platform": "tiktok", "brief_id": BRIEF, "state": "planned"}, "unknown_platform"),
        ({"platform": "website", "brief_id": BRIEF, "state": "posted"}, "unknown_state"),
        ({"platform": "website", "brief_id": "  ", "state": "planned"}, "missing_brief"),
    ):
        with pytest.raises(store.DistributionError) as caught:
            store.record(conn, **kwargs)
        assert caught.value.kind == kind
    assert store.list_rows(conn) == []


def test_the_platforms_have_declared_providers(conn):
    """Every channel maps to a catalogue row, so an adapter cannot invent a provider id."""
    from lexbrief.providers.catalogue import spec_for

    for platform, provider in store.PLATFORM_PROVIDERS.items():
        assert provider
        spec = spec_for(provider)
        assert spec.provider_id == provider
    assert set(store.PLATFORM_PROVIDERS) == set(store.PLATFORMS)


def test_counts_see_the_states_an_owner_asks_about(conn):
    """``out`` counts both ways a piece gets out; ``held`` counts the deliberate stoppages."""
    store.record(conn, platform="website", brief_id=BRIEF, state="published", at=NOW)
    store.record(conn, platform="linkedin", brief_id=BRIEF, state="marked_posted", at=NOW)
    store.record(conn, platform="instagram", brief_id=BRIEF, state="held", at=NOW)
    store.record(conn, platform="youtube", brief_id=BRIEF, state="deferred", at=NOW)
    store.record(conn, platform="rss", brief_id=BRIEF, state="failed", at=NOW)
    numbers = store.counts(conn)
    assert numbers["total"] == 5
    assert numbers["out"] == 2
    assert numbers["held"] == 2
    assert numbers["failed"] == 1
    assert numbers["verified"] == 0
    assert numbers["by_platform"] == {
        "website": 1, "linkedin": 1, "instagram": 1, "youtube": 1, "rss": 1
    }


def test_filtering_and_the_monthly_counter_read_the_same_rows(conn):
    """``monthly_outbound`` counts this build's own actions, from ``published_at``."""
    store.record(
        conn, platform="website", brief_id=BRIEF, state="published",
        published_at=NOW, at=NOW,
    )
    store.record(
        conn, platform="website", brief_id="brf_other001", state="deferred",
        published_at="", at=NOW,
    )
    assert store.monthly_outbound(conn, "website") == 1
    assert store.monthly_outbound(conn) == 1
    assert store.monthly_outbound(conn, "youtube") == 0
    assert [row["brief_id"] for row in store.list_rows(conn, state="published")] == [BRIEF]
    assert [row["brief_id"] for row in store.list_rows(conn, out_only=True)] == [BRIEF]
    with pytest.raises(store.DistributionError):
        store.list_rows(conn, state="sent")


def test_a_rejected_brief_takes_its_rows_with_it(conn):
    """Rejection is permanent here, so a row naming a deleted piece would count towards nothing."""
    for platform in ("website", "instagram", "linkedin"):
        store.record(conn, platform=platform, brief_id=BRIEF, state="planned", at=NOW)
    store.record(conn, platform="website", brief_id="brf_stay0001", state="planned", at=NOW)
    assert store.remove_for_brief(conn, BRIEF) == ["instagram", "linkedin", "website"]
    assert store.remove_for_brief(conn, BRIEF) == []
    assert [row["brief_id"] for row in store.list_rows(conn)] == ["brf_stay0001"]


def test_a_hydration_explains_itself(conn):
    """The read-only views are derived once, so a panel and a CLI cannot drift apart."""
    store.record(
        conn, platform="website", brief_id=BRIEF, state="deferred", automatic=True,
        detail={"route": "cloudflare", "checks": [{"detail": "no origin"}]}, at=NOW,
    )
    row = store.get(conn, "website", BRIEF)
    assert row["is_held"] is True and row["is_out"] is False
    assert row["automatic_flag"] is True
    assert row["state_meaning"] == store.STATE_MEANING["deferred"]
    assert row["detail"]["route"] == "cloudflare"
    assert store.history(conn, BRIEF)[0]["detail"]["route"] == "cloudflare"
    table = store.render_rows(store.for_brief(conn, BRIEF))
    assert table[0].startswith("platform")
    assert "website" in table[1] and "deferred" in table[1]
    assert store.render_rows([]) == ["no publication rows"]


def test_every_state_the_code_can_write_is_explained():
    """A state with no meaning would print as a blank in the panel, which is worse than a crash."""
    assert set(store.STATES) == set(store.STATE_MEANING)
    assert store.WRITABLE_STATES == frozenset(store.STATES)
    assert store.OUT_STATES | store.HELD_STATES == frozenset(
        {"published", "marked_posted", "held", "deferred", "cancelled"}
    )


# --------------------------------------------------------------------------- the controls


def test_the_defaults_are_the_safe_way_round(conn):
    """Nothing is paused and nothing is automatic until a person says so."""
    values = controls.state(conn)
    assert values["paused"] is False
    assert values["automatic_platforms"] == []
    assert values["blocked_platforms"] == []
    assert values["summary"] == "no pause: every channel may send when asked"
    assert "every send is an owner action" in values["automatic_note"]
    for name in store.PLATFORMS:
        entry = values["platforms"][name]
        assert entry["paused"] is False and entry["automatic"] is False
        assert controls.check(conn, name)["allowed"] is True


def test_initializing_twice_creates_each_row_once(conn):
    """A scheduled run may call this every morning without growing a table."""
    first = controls.initialize(conn)
    second = controls.initialize(conn)
    assert sorted(first["created"]) == sorted(["*", *store.PLATFORMS])
    assert second["created"] == []
    assert int(conn.execute("SELECT COUNT(*) FROM publish_controls").fetchone()[0]) == 6


def test_reading_the_controls_does_not_seed_them(conn):
    """Asking what the pause state is must not be an action (#122).

    :func:`controls.state` used to answer by calling :func:`controls.initialize` and
    :func:`controls._ensure`, so the first panel page load of a fresh database committed six rows --
    an INSERT inside a function documented as reading, which is also the one thing that kept the
    studio's table-count test from being able to say "read-only" without an asterisk. The defaults
    :func:`_ensure` inserts *are* what an absent row means (promise 6 above), so the answer needs no
    write to be the same answer.

    The second half of this test is the reason the write paths keep :func:`_ensure`: a pause has to
    find the row it is about to ``UPDATE``, or the owner presses a button and nothing is remembered.
    """
    assert int(conn.execute("SELECT COUNT(*) FROM publish_controls").fetchone()[0]) == 0
    values = controls.state(conn)
    assert sorted(values["platforms"]) == sorted(store.PLATFORMS)
    assert values["paused"] is False
    assert values["summary"] == "no pause: every channel may send when asked"
    for name in store.PLATFORMS:
        assert controls.check(conn, name)["allowed"] is True
    assert controls.is_paused(conn) is False
    assert controls.wants_automatic(conn, "website") is False
    assert int(conn.execute("SELECT COUNT(*) FROM publish_controls").fetchone()[0]) == 0, (
        "a read seeded the publish controls"
    )
    controls.pause(conn, actor="owner", reason="weekend")
    rows = conn.execute("SELECT platform, paused, actor FROM publish_controls").fetchall()
    assert [(str(r[0]), int(r[1]), str(r[2])) for r in rows] == [("*", 1, "owner")], (
        "a pause is expected to create only the row it writes"
    )
    values = controls.state(conn)
    assert values["paused"] is True
    assert values["blocked_platforms"] == list(store.PLATFORMS)


def test_the_master_pause_reaches_every_channel(conn):
    """A pause is not a scheduler setting: an adapter asking for permission gets told no."""
    controls.pause(conn, actor="owner", reason="weekend")
    assert controls.is_paused(conn) is True
    for name in store.PLATFORMS:
        answer = controls.check(conn, name)
        assert answer["allowed"] is False
        assert answer["kind"] == "paused"
        assert answer["why"] == controls.PAUSE_MESSAGE
        with pytest.raises(store.DistributionError) as caught:
            controls.gate(conn, name)
        assert caught.value.kind == "paused"
    assert controls.is_paused(conn, "website") is True


def test_a_per_platform_hold_is_independent_of_the_master_pause(conn):
    """One channel can be stopped without stopping the rest — and vice versa."""
    controls.pause(conn, actor="owner", reason="instagram only", platform="instagram")
    values = controls.state(conn)
    assert values["paused"] is False, "the master switch was never touched"
    assert values["blocked_platforms"] == ["instagram"]
    assert values["platforms"]["instagram"]["blocked"] is True
    assert values["platforms"]["website"]["blocked"] is False
    assert "instagram is held on its own" in controls.check(conn, "instagram")["why"]
    assert controls.check(conn, "website")["allowed"] is True


def test_resuming_lifts_the_pause_and_leaves_the_opt_in_alone(conn):
    """An owner who pauses over the weekend expects the timer they set to still be there."""
    controls.set_automatic(
        conn, "website", enabled=True, actor="owner", confirm=True, reason="site is stable"
    )
    controls.pause(conn, actor="owner", reason="away")
    values = controls.resume(conn, actor="owner", reason="back to normal")
    assert values["paused"] is False
    assert values["automatic_platforms"] == ["website"]
    assert controls.check(conn, "website")["automatic"] is True


def test_an_automatic_opt_in_needs_an_actor_a_confirmation_and_a_reason(conn):
    """Three separate refusals, because this is the switch that removes the person from the loop."""
    for kwargs, kind in (
        ({"actor": ""}, "missing_actor"),
        ({"actor": "owner"}, "needs_confirmation"),
        ({"actor": "owner", "confirm": True, "reason": ""}, "needs_reason"),
    ):
        with pytest.raises(store.DistributionError) as caught:
            controls.set_automatic(conn, "website", enabled=True, **kwargs)
        assert caught.value.kind == kind
        assert controls.wants_automatic(conn, "website") is False
    controls.set_automatic(
        conn, "website", enabled=True, actor="owner", confirm=True, reason="stable for a month"
    )
    assert controls.wants_automatic(conn, "website") is True
    # Turning it off is never the dangerous direction.
    controls.set_automatic(conn, "website", enabled=False, actor="owner")
    assert controls.wants_automatic(conn, "website") is False


def test_a_pause_needs_somebody_behind_it(conn):
    """The actor column is the audit trail; an anonymous pause explains nothing later."""
    for action in (controls.pause, controls.resume):
        with pytest.raises(store.DistributionError) as caught:
            action(conn, actor="   ")
        assert caught.value.kind == "missing_actor"
    with pytest.raises(store.DistributionError) as caught:
        controls.pause(conn, actor="owner", platform="tiktok")
    assert caught.value.kind == "unknown_platform"


def test_the_printed_view_is_the_stored_one(conn):
    """The CLI and the panel read the same words out of the same structure."""
    controls.pause(conn, actor="mohit", reason="holiday")
    controls.set_automatic(
        conn, "rss", enabled=True, actor="mohit", confirm=True, reason="feed is automatic"
    )
    lines = "\n".join(controls.render_markdown(controls.state(conn)))
    assert "master pause: ON" in lines
    assert controls.PAUSE_MESSAGE[:40] in lines
    assert "by: mohit" in lines
    assert "holiday" in lines
    assert "automatic publishing is on for: rss" in lines
    for name in store.PLATFORMS:
        assert name in lines
    steps = controls.setup_steps(controls.state(conn))
    assert any(step.startswith("Resume when ready") for step in steps)
    # The master pause is what stopped everything, so the master command is the only resume offered:
    # five per-platform lines under one master hold would bury the answer in noise.
    assert not any("resume --platform" in step for step in steps), (
        "a channel held only by the master pause is resumed by resuming the master"
    )
    # A channel with its own row paused does get its own line, because that hold survives a master resume.
    controls.pause(conn, actor="mohit", platform="youtube", reason="codec trouble")
    held = controls.setup_steps(controls.state(conn))
    assert any("resume --platform youtube" in step for step in held)
    assert not any("resume --platform rss" in step for step in held)
    # One channel is opted in here, so the "how to opt in" instruction must not be printed.
    assert not any("--i-understand" in step for step in steps)
    # Nothing is held once the pause lifts, so the resume instruction goes away with the pause.
    controls.resume(conn, actor="mohit", reason="back")
    assert not any(step.startswith("Resume when ready") for step in controls.setup_steps(
        controls.state(conn)
    ))
    # With nothing opted in again, the opt-in route is offered.
    controls.set_automatic(conn, "rss", enabled=False, actor="mohit")
    assert any("--i-understand" in step for step in controls.setup_steps(controls.state(conn)))
