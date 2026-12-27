"""Phase 8 (MB8-03): the knowledge base — FTS over dossiers, claims, articles, scripts,
decisions and lessons, with links back to the evidence each entry was built from.

Covers:

* ``rebuild_index`` projects every source into ``knowledge_entries`` with honest counts and
  syncs ``knowledge_fts``; every kind is searchable and carries ``links`` back to its rows.
* FTS5 operators typed by a person are treated as plain words; queries without searchable
  words return nothing with a note; an empty query lists recent entries.
* Without FTS5 the same search falls back to a ``LIKE`` scan and says so (``fts: False``).
* Access is scoped to the owner: any other actor is refused with ``forbidden_actor``.
* Hand-written notes survive a rebuild; entries whose source row is gone are pruned, and the
  FTS index is resynchronised.
* ``campaign_id`` / ``topic_id`` / ``kinds`` filters narrow the result set.
"""

from __future__ import annotations

import pytest

from lexbrief.config import Settings
from lexbrief.content import feedback as content_feedback
from lexbrief.evidence import identifiers
from lexbrief.evidence.ledger import EvidenceLedger
from lexbrief.storage.repo import connect
from lexbrief.studio import approval, experiments, knowledge, newsroom, publishing

TOPIC_INPUT = {
    "title": "Supreme Court hearing on environmental penalties",
    "url": "https://example.test/news/environmental-penalties-hearing",
    "publisher": "Example Law Reporter",
    "summary": (
        "The Supreme Court heard argument on how environmental penalties are calculated under"
        " the statute. The written order is expected within two weeks."
    ),
    "pillar_slug": "law-public-policy",
    "published_at": "2026-12-15",
}
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."
NOW_START = "2026-12-17T02:00:00+00:00"
CITATION_URL = "https://example.test/judgment/environmental-penalties"
CITATION_ID = "cit_placeholder"


@pytest.fixture(autouse=True)
def _fresh_adapters():
    publishing.reset_adapters()
    try:
        yield
    finally:
        publishing.reset_adapters()


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    return Settings.from_env()


@pytest.fixture()
def db(env):
    connection = connect(env.database_file)
    try:
        yield connection
    finally:
        connection.close()


def _context(run: dict) -> dict:
    return (run.get("detail") or {}).get("context") or {}


def _seed_newsroom(db, env):
    """Run the newsroom to the owner's approval, attach one verified citation, freeze the
    campaign and record an owner verdict and a finished experiment. Returns the facts the
    assertions compare against."""
    ledger = EvidenceLedger(db)
    facts: dict[str, object] = {}

    def attach_evidence(conn, context, stage):
        if stage != "quality_check":
            return
        claim_id = ""
        text = ""
        for candidate in context["claim_ids"]:
            claim = ledger.claim(str(candidate)) or {}
            wording = str(claim.get("text") or "")
            if wording and not identifiers.extract(wording):
                claim_id, text = str(candidate), wording
                break
        assert claim_id and text
        citation = ledger.add_citation(
            CITATION_URL,
            title="Judgment on environmental penalties",
            source="Example Law Reporter",
            quote=text,
            locator="para 4",
            source_text="Court record. " + text + " End of record.",
        )
        ledger.link(
            claim_id=claim_id,
            citation_id=str(citation["citation_id"]),
            support="supports",
            quote=text,
            locator="para 4",
            method="exact-text-match",
        )
        outcome = ledger.verify_claim(claim_id)
        assert outcome["status"] == "verified"
        facts["claim_id"] = claim_id
        facts["citation_id"] = str(citation["citation_id"])

    result = newsroom.start_newsroom_run(
        db, settings=env, input=dict(TOPIC_INPUT), now=NOW_START, before_stage=attach_evidence
    )
    run = result["run"]
    assert run["status"] == "awaiting_approval"
    context = _context(run)
    facts["context"] = context

    refs = [{"item_id": context["brief_item_id"], "version": 1}] + [
        {"item_id": sid, "version": 1} for sid in context["script_item_ids"]
    ]
    approval.freeze_campaign(
        db,
        context["campaign_id"],
        content_refs=refs,
        platform_targets=["mock"],
        disclosures=[DISCLOSURE],
        schedule_at="2026-12-17T09:30",
        schedule_tz="Asia/Kolkata",
        notes="Owner approved after reading the evidence report.",
        actor="owner",
    )
    verdict = content_feedback.record(
        db,
        item_id=context["brief_item_id"],
        kind="verdict",
        text="Keep the headline short and factual on environmental penalties.",
        actor="owner",
    )
    facts["feedback_id"] = str(verdict["feedback_id"])
    experiment = experiments.create_experiment(
        db,
        name="Short LinkedIn headlines test",
        hypothesis="Shorter LinkedIn headlines lift clicks on law posts.",
        status="completed",
        pillar_slug="law-public-policy",
        format="linkedin_post",
        platform="linkedin",
        metric="clicks",
        outcome="variant B won on clicks",
        conclusion="Keep LinkedIn headlines under 60 characters.",
        actor="owner",
        now="2026-12-17T03:00:00+00:00",
    )
    facts["experiment_id"] = str(experiment["experiment_id"])
    return facts


# -- MB8-03: rebuild, search and links ---------------------------------------


def test_rebuild_indexes_every_source_kind_and_links_back_to_evidence(env, db):
    facts = _seed_newsroom(db, env)
    context = facts["context"]

    result = knowledge.rebuild_index(db)
    counts = result["counts"]
    assert counts["dossier"] == 1
    assert counts["claim"] == len(context["claim_ids"])
    # the brief item and the website_article script are articles; the two social formats
    # (linkedin_post, x_thread) are scripts; the dossier content item is covered by the
    # topic dossier entry and is not indexed twice.
    assert counts["article"] == 2
    assert counts["script"] == 2
    assert counts["decision"] == 2  # one approval + one owner verdict
    assert counts["lesson"] == 1
    assert counts["note"] == 0
    assert result["entries"] == sum(counts.values())
    assert result["fts"] is True
    assert all(count == 0 for count in result["removed"].values())

    stats = knowledge.stats(db)
    assert stats["total"] == result["entries"]
    assert stats["fts"] is True
    assert stats["fts_rows"] == result["entries"]
    assert stats["counts"] == counts

    # dossier: found by full text and linked to its topic, source URL and dossier item
    found = knowledge.search(db, "environmental penalties", kinds=["dossier"])
    assert found["fts"] is True and found["count"] == 1
    dossier = found["results"][0]
    assert dossier["kind"] == "dossier"
    assert dossier["topic_id"] == context["topic_id"]
    assert dossier["links"]["route"] == "/studio/research"
    assert dossier["links"]["topic_id"] == context["topic_id"]
    assert dossier["links"]["content_item_id"] == context["dossier_item_id"]
    assert dossier["links"]["source_url"] == TOPIC_INPUT["url"]

    # claim: linked to its claim row and the citation recorded against it
    claims = knowledge.search(db, "environmental", kinds=["claim"], limit=50)
    assert claims["count"] == len(context["claim_ids"])
    linked_claim = next(
        row for row in claims["results"] if row["evidence_ref"] == facts["claim_id"]
    )
    assert linked_claim["links"]["route"] == "/studio/evidence"
    assert linked_claim["links"]["claim_ids"] == [facts["claim_id"]]
    assert linked_claim["links"]["content_item_id"] == context["dossier_item_id"]
    assert [c["citation_id"] for c in linked_claim["links"]["citations"]] == [
        facts["citation_id"]
    ]
    assert linked_claim["links"]["topic_id"] == context["topic_id"]

    # scripts and articles: linked to their content item and campaign
    scripts = knowledge.search(db, "environmental", kinds=["script"])
    assert scripts["count"] == 2
    for row in scripts["results"]:
        assert row["kind"] == "script"
        assert row["links"]["route"] == "/studio/scripts"
        assert row["links"]["content_item_id"] == row["source_ref"]
        assert row["source_ref"] in context["script_item_ids"]
        assert row["campaign_id"] == context["campaign_id"]
        assert row["links"]["content_version"] == 1
    articles = knowledge.search(db, "environmental", kinds=["article"])
    assert articles["count"] == 2
    assert {row["source_ref"] for row in articles["results"]} == {
        context["brief_item_id"],
        context["script_item_ids"][0],
    }

    # decisions: the frozen approval and the owner's verdict
    decisions = knowledge.search(db, "", kinds=["decision"])
    assert decisions["count"] == 2
    by_route = {row["links"]["route"] for row in decisions["results"]}
    assert by_route == {"/studio/newsroom"}
    approval_row = next(row for row in decisions["results"] if row["links"]["approval_id"])
    assert approval_row["links"]["campaign_id"] == context["campaign_id"]
    assert approval_row["campaign_id"] == context["campaign_id"]
    feedback_row = next(row for row in decisions["results"] if row["links"]["feedback_id"])
    assert feedback_row["links"]["feedback_id"] == facts["feedback_id"]
    assert feedback_row["links"]["content_item_id"] == context["brief_item_id"]
    verdict_hit = knowledge.search(db, "headline short", kinds=["decision"])
    assert any(row["links"]["feedback_id"] == facts["feedback_id"] for row in verdict_hit["results"])

    # lessons: the finished experiment, linked back to its row
    lessons = knowledge.search(db, "LinkedIn headlines", kinds=["lesson"])
    assert lessons["count"] == 1
    lesson = lessons["results"][0]
    assert lesson["links"]["route"] == "/studio/performance"
    assert lesson["links"]["experiment_id"] == facts["experiment_id"]
    assert "outcome" in lesson["snippet"].lower() or "LinkedIn" in lesson["title"]

    # a hand-written note is searchable and routes to the knowledge page
    note = knowledge.upsert_entry(
        db,
        kind="note",
        title="House style: quote provisions with section numbers",
        body="Every legal provision carries its section number and the statute year.",
        tags=["style", "law", "style"],
        actor="owner",
    )
    assert note["tags"] == ["law", "style"]
    assert knowledge.search(db, "provisions", kinds=["note"])["count"] == 1
    assert note["entry_id"]
    found_note = knowledge.search(db, "statute year", kinds="note")["results"][0]
    assert found_note["links"]["route"] == "/studio/knowledge"


def test_fts_operators_are_plain_words_and_empty_queries_are_named(env, db):
    _seed_newsroom(db, env)
    knowledge.rebuild_index(db)

    hyphenated = knowledge.search(db, "environmental-penalties", kinds=["dossier"])
    assert hyphenated["terms"] == ["environmental", "penalties"]
    assert hyphenated["fts"] is True and hyphenated["count"] == 1

    prefix = knowledge.search(db, "penalt*", kinds=["dossier"])
    assert prefix["fts"] is True and prefix["count"] == 1

    # FTS5 syntax typed by a person stays words: OR is a token, quotes are stripped by the
    # tokenizer, nothing raises
    operators = knowledge.search(db, 'environmental OR "statute" -penalties', kinds=["dossier"])
    assert operators["fts"] is True
    assert operators["count"] == 1
    assert "or" in operators["terms"]

    missing = knowledge.search(db, "nonexistentwordxyz")
    assert missing["fts"] is True
    assert missing["count"] == 0 and missing["results"] == []

    punctuation = knowledge.search(db, '-- "" : !?')
    assert punctuation["terms"] == []
    assert punctuation["count"] == 0
    assert "no searchable words" in punctuation["note"]

    recent = knowledge.search(db, "")
    assert recent["fts"] is False
    assert recent["count"] == recent["count"] and recent["count"] >= 7
    assert "recent entries" in recent["note"]
    assert [row["updated_at"] for row in recent["results"]] == sorted(
        [row["updated_at"] for row in recent["results"]], reverse=True
    )


def test_search_falls_back_to_like_without_fts(env, db, monkeypatch):
    _seed_newsroom(db, env)
    knowledge.rebuild_index(db)
    monkeypatch.setattr(knowledge, "fts_available", lambda conn: False)

    fallback = knowledge.search(db, "environmental penalties", kinds=["dossier"])
    assert fallback["fts"] is False
    assert fallback["count"] == 1
    assert "LIKE" in fallback["note"]
    assert fallback["results"][0]["kind"] == "dossier"

    rebuilt = knowledge.rebuild_index(db)
    assert rebuilt["fts"] is False
    assert rebuilt["counts"]["dossier"] == 1
    assert knowledge.stats(db)["fts"] is False


def test_knowledge_access_is_scoped_to_the_owner(env, db):
    _seed_newsroom(db, env)
    knowledge.rebuild_index(db)
    entry = knowledge.upsert_entry(db, kind="note", title="Owner note", body="for the owner")
    entry_id = entry["entry_id"]

    for call in (
        lambda: knowledge.search(db, "environmental", actor="agent"),
        lambda: knowledge.search(db, "environmental", actor="system"),
        lambda: knowledge.search(db, "environmental", actor=""),
        lambda: knowledge.rebuild_index(db, actor="writer"),
        lambda: knowledge.get_entry(db, entry_id, actor="editor"),
        lambda: knowledge.list_entries(db, actor="analyst"),
        lambda: knowledge.stats(db, actor="agent"),
        lambda: knowledge.upsert_entry(db, kind="note", title="x", actor="agent"),
    ):
        with pytest.raises(knowledge.KnowledgeError) as excinfo:
            call()
        assert excinfo.value.code == "forbidden_actor"
    # nothing was written by the refused calls
    assert knowledge.get_entry(db, entry_id)["title"] == "Owner note"
    assert knowledge.stats(db)["counts"]["note"] == 1
    # and the owner's own read still works
    assert knowledge.search(db, "environmental", actor="owner")["count"] >= 1


def test_upsert_validates_and_manual_notes_survive_a_rebuild(env, db):
    _seed_newsroom(db, env)
    first = knowledge.upsert_entry(
        db,
        kind="note",
        entry_id="knw_manual_style",
        title="  Court  naming   rule ",
        body="Name courts by their full title on first use.",
        tags=["style", "style", " ", "courts"],
        actor="owner",
        now="2026-12-17T04:00:00+00:00",
    )
    assert first["entry_id"] == "knw_manual_style"
    assert first["title"] == "Court naming rule"
    assert first["tags"] == ["courts", "style"]
    assert first["created_at"] == "2026-12-17T04:00:00+00:00"
    assert knowledge.search(db, "courts full title", kinds=["note"])["count"] == 1

    second = knowledge.upsert_entry(
        db,
        kind="note",
        entry_id="knw_manual_style",
        title="Court naming rule (revised)",
        body="Name courts by their full title on first use, then the short name.",
        tags=["style"],
        actor="owner",
        now="2026-12-17T05:00:00+00:00",
    )
    assert second["title"] == "Court naming rule (revised)"
    assert second["created_at"] == "2026-12-17T04:00:00+00:00"
    assert second["updated_at"] == "2026-12-17T05:00:00+00:00"
    assert len(knowledge.get_entry(db, "knw_manual_style")["title"]) > 0

    with pytest.raises(knowledge.KnowledgeError) as bad_kind:
        knowledge.upsert_entry(db, kind="rumour", title="x", actor="owner")
    assert bad_kind.value.code == "bad_kind"
    with pytest.raises(knowledge.KnowledgeError) as no_title:
        knowledge.upsert_entry(db, kind="note", title="   ", actor="owner")
    assert no_title.value.code == "validation"
    with pytest.raises(knowledge.KnowledgeError) as bad_filter:
        knowledge.search(db, "x", kinds=["rumour"])
    assert bad_filter.value.code == "bad_kind"

    rebuilt = knowledge.rebuild_index(db)
    assert rebuilt["counts"]["note"] == 1
    assert knowledge.get_entry(db, "knw_manual_style")["title"] == "Court naming rule (revised)"
    assert knowledge.search(db, "short name", kinds=["note"])["count"] == 1


def test_rebuild_prunes_entries_whose_source_is_gone_and_resyncs_fts(env, db):
    facts = _seed_newsroom(db, env)
    context = facts["context"]
    knowledge.rebuild_index(db)
    knowledge.upsert_entry(
        db, kind="dossier", entry_id="knw_stale_dossier", title="Stale dossier", body="gone"
    )
    # remove one claim's source row and the experiments row → their entries must be pruned
    unlinked = next(
        claim_id for claim_id in context["claim_ids"] if claim_id != facts["claim_id"]
    )
    db.execute("DELETE FROM evidence_claims WHERE claim_id = ?", (unlinked,))
    db.execute("DELETE FROM experiments WHERE experiment_id = ?", (facts["experiment_id"],))
    db.commit()
    # wipe the FTS rows to prove rebuild resynchronises them from the entries table
    db.execute("DELETE FROM knowledge_fts")
    db.commit()
    assert knowledge.stats(db)["fts_rows"] == 0

    rebuilt = knowledge.rebuild_index(db)
    assert rebuilt["removed"]["dossier"] == 1
    assert rebuilt["removed"]["claim"] == 1
    assert rebuilt["removed"]["lesson"] == 1
    assert rebuilt["counts"]["dossier"] == 1
    assert rebuilt["counts"]["claim"] == len(context["claim_ids"]) - 1
    assert rebuilt["counts"]["lesson"] == 0
    assert knowledge.get_entry(db, "knw_stale_dossier") is None
    assert knowledge.search(db, "Stale dossier")["count"] == 0
    assert knowledge.stats(db)["fts_rows"] == rebuilt["entries"]
    assert knowledge.search(db, "environmental penalties", kinds=["dossier"])["count"] == 1


def test_search_filters_by_campaign_topic_and_kind(env, db):
    facts = _seed_newsroom(db, env)
    context = facts["context"]
    knowledge.rebuild_index(db)

    by_campaign = knowledge.search(db, "environmental", campaign_id=context["campaign_id"], limit=50)
    assert by_campaign["count"] >= 2
    assert all(row["campaign_id"] == context["campaign_id"] for row in by_campaign["results"])
    kinds_seen = {row["kind"] for row in by_campaign["results"]}
    assert {"article", "script", "decision"} <= kinds_seen
    assert kinds_seen <= {"article", "script", "decision"}

    by_topic = knowledge.search(db, "environmental", topic_id=context["topic_id"], limit=50)
    assert by_topic["count"] >= 2
    assert all(row["topic_id"] == context["topic_id"] for row in by_topic["results"])
    assert {row["kind"] for row in by_topic["results"]} == {"dossier", "claim", "article", "script"}
    assert any(row["kind"] == "dossier" for row in by_topic["results"])

    narrow = knowledge.search(
        db, "environmental", topic_id=context["topic_id"], kinds=["claim"], limit=50
    )
    assert narrow["count"] == len(context["claim_ids"])
    assert all(row["kind"] == "claim" for row in narrow["results"])
    assert narrow["kinds"] == ["claim"]

    nothing = knowledge.search(db, "environmental", campaign_id="cmp_missing")
    assert nothing["count"] == 0

    listed = knowledge.list_entries(db, kinds=["script", "lesson"], limit=10)
    assert {row["kind"] for row in listed} == {"script", "lesson"}
    assert knowledge.list_entries(db, campaign_id=context["campaign_id"], limit=50)
    assert {row["campaign_id"] for row in knowledge.list_entries(db, campaign_id=context["campaign_id"], limit=50)} == {
        context["campaign_id"]
    }
