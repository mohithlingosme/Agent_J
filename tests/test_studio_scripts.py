"""Phase 4: Script Studio — format contracts, versions, diffs, claim coverage, page and API.

Covers MB4-01..MB4-03:

* MB4-01: Pydantic format contracts for the eleven formats and deterministic offline
  generation from the brief and dossier only;
* MB4-02: append-only version history, side-by-side diff, and live claim coverage from the
  evidence ledger (supported / requires review / omitted / verified-not-used);
* MB4-03: the Script Studio panel page, editor actions (regenerate = new version, edit =
  new version, locked/protected versions never overwritten) and the JSON API.
"""

from __future__ import annotations

import copy
import re
import sqlite3
from pathlib import Path

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.content.items import ContentStore
from lexbrief.evidence.ledger import EvidenceLedger
from lexbrief.storage.repo import connect
from lexbrief.studio import approval, campaigns, formats, scripts

PASSWORD = "correct horse battery"

BRIEF = {
    "headline": "SEBI tightens intraday leverage rules for retail traders",
    "lead": (
        "The securities regulator published a framework that caps leverage and requires"
        " clearer risk disclosures from brokers."
    ),
    "what_happened": (
        "SEBI issued a circular on Tuesday. The rules take effect from April 1."
        " Brokers must show margin shortfall notices within 24 hours."
    ),
    "body": (
        "The framework applies to equity derivatives. It follows a year of consultation"
        " with exchanges and broker bodies."
    ),
    "why_it_matters": (
        "Retail participation in derivatives has grown sharply, and the regulator wants to"
        " reduce the risk of large losses."
    ),
    "key_points": [
        "Leverage capped for intraday positions",
        "Brokers must disclose risk numbers",
        "Effective April 1",
    ],
    "caveats": ["Implementation dates may be extended"],
}

DOSSIER = {
    "title": "SEBI intraday leverage circular",
    "url": "https://www.sebi.gov.in/x",
    "pillar_slug": "law-public-policy",
    "dates": {"published_at": "2026-12-10", "event_date": "2026-12-09"},
    "legal_provisions": ["SEBI (Stock Brokers) Regulations, 2022"],
    "case_references": [],
    "contradictions": ["Two broker bodies published different effective dates."],
    "unresolved_questions": ["Whether commodity derivatives are covered."],
    "primary_sources": [
        {"name": "SEBI circular", "url": "https://www.sebi.gov.in/x", "reliability": "high"}
    ],
    "priority_order": [
        {"name": "SEBI circular", "url": "https://www.sebi.gov.in/x"}
    ],
}

CLAIM_SUPPORTED = BRIEF["lead"]
CLAIM_REVIEW = "SEBI issued a circular on Tuesday."
CLAIM_OMITTED = "Something that is not mentioned anywhere in the brief at all."
CLAIM_UNUSED_VERIFIED = "Verified but never used text about unrelated widgets."


@pytest.fixture()
def db(tmp_path):
    connection = connect(tmp_path / "scripts.db")
    try:
        yield connection
    finally:
        connection.close()


def _seed_brief(db, *, brief_id: str = "") -> str:
    store = ContentStore(db)
    item = store.create(kind="brief", title=BRIEF["headline"], domain="law", brief_id=brief_id)
    store.add_version(
        item["item_id"],
        headline=BRIEF["headline"],
        lead=BRIEF["lead"],
        what_happened=BRIEF["what_happened"],
        body=BRIEF["body"],
        why_it_matters=BRIEF["why_it_matters"],
        key_points_json=list(BRIEF["key_points"]),
        caveats_json=list(BRIEF["caveats"]),
        author="agent",
    )
    return str(item["item_id"])


def _seed_claims(db, brief_item_id: str) -> dict[str, str]:
    ledger = EvidenceLedger(db)
    ids = {
        "supported": ledger.add_claim(
            item_id=brief_item_id, text=CLAIM_SUPPORTED, kind="factual", status="verified"
        )["claim_id"],
        "review": ledger.add_claim(
            item_id=brief_item_id, text=CLAIM_REVIEW, kind="factual", status="unverified"
        )["claim_id"],
        "omitted": ledger.add_claim(
            item_id=brief_item_id, text=CLAIM_OMITTED, kind="factual", status="unverified"
        )["claim_id"],
        "unused": ledger.add_claim(
            item_id=brief_item_id,
            text=CLAIM_UNUSED_VERIFIED,
            kind="factual",
            status="verified",
        )["claim_id"],
    }
    db.commit()
    return ids


# -- MB4-01: format contracts and generation ---------------------------------


def test_format_contracts_cover_eleven_formats_and_refuse_bad_shapes():
    assert len(formats.FORMATS) == 11
    assert set(formats.FORMATS) == set(formats.DRAFT_MODELS)
    assert set(formats.FORMATS) == set(formats.FORMAT_LABELS)
    assert set(formats.FORMATS) == set(formats.PLATFORM_FOR_FORMAT)
    assert len(set(formats.PLATFORM_FOR_FORMAT.values())) == 8

    for fmt in formats.FORMATS:
        payload = formats.generate_draft(fmt, BRIEF, DOSSIER)
        assert payload["format"] == fmt
        assert formats.validate_draft(fmt, payload) == payload
        text = formats.render_draft(fmt, payload)
        assert text.strip(), fmt

        # Extra fields are refused by every contract.
        bloated = dict(payload)
        bloated["unexpected_field"] = True
        with pytest.raises(formats.FormatError) as refused:
            formats.validate_draft(fmt, bloated)
        assert any(err["type"] == "extra_forbidden" for err in refused.value.errors)

    # A thread post is capped at 280 characters; 2..25 posts.
    thread = formats.generate_draft("x_thread", BRIEF, DOSSIER)
    too_long = copy.deepcopy(thread)
    too_long["posts"][0] = "x" * 281
    with pytest.raises(formats.FormatError):
        formats.validate_draft("x_thread", too_long)
    one_post = copy.deepcopy(thread)
    one_post["posts"] = one_post["posts"][:1]
    with pytest.raises(formats.FormatError):
        formats.validate_draft("x_thread", one_post)

    # Scene and slide numbering must be 1..n with no duplicates or gaps.
    doc = formats.generate_draft("youtube_documentary", BRIEF, DOSSIER)
    bad_scenes = copy.deepcopy(doc)
    bad_scenes["scenes"][1]["scene_number"] = bad_scenes["scenes"][0]["scene_number"]
    with pytest.raises(formats.FormatError):
        formats.validate_draft("youtube_documentary", bad_scenes)
    carousel = formats.generate_draft("linkedin_carousel", BRIEF, DOSSIER)
    bad_slides = copy.deepcopy(carousel)
    bad_slides["slides"] = bad_slides["slides"][:2]
    with pytest.raises(formats.FormatError):
        formats.validate_draft("linkedin_carousel", bad_slides)

    # Hashtags and platforms are bounded; unknown formats are refused outright.
    linkedin = formats.generate_draft("linkedin_post", BRIEF, DOSSIER)
    assert 1 <= len(linkedin["hashtags"]) <= 5
    too_many_tags = copy.deepcopy(linkedin)
    too_many_tags["hashtags"] = [f"#tag{i}" for i in range(6)]
    with pytest.raises(formats.FormatError):
        formats.validate_draft("linkedin_post", too_many_tags)
    with pytest.raises(formats.FormatError) as unknown:
        formats.validate_draft("tiktok_dance", {})
    assert "unknown format" in str(unknown.value)


def test_generation_is_deterministic_and_reads_only_brief_and_dossier():
    for fmt in formats.FORMATS:
        first = formats.generate_draft(fmt, BRIEF, DOSSIER)
        second = formats.generate_draft(fmt, BRIEF, DOSSIER)
        assert first == second, fmt

    website = formats.generate_draft("website_article", BRIEF, DOSSIER)
    rendered = formats.render_draft("website_article", website)
    assert BRIEF["headline"] in website["headline"]
    assert any("SEBI (Stock Brokers) Regulations, 2022" in para for para in [
        p for section in website["sections"] for p in section["paragraphs"]
    ])
    assert "Two broker bodies published different effective dates." in rendered
    assert "Whether commodity derivatives are covered." in rendered
    assert "SEBI circular" in rendered

    # The dossier is optional and never required to invent content: removing it changes
    # only the dossier-derived lines, and a different brief produces different output.
    without = formats.generate_draft("website_article", BRIEF, None)
    assert without != website
    changed = dict(BRIEF, headline="A completely different headline about telecom tariffs")
    other = formats.generate_draft("website_article", changed, DOSSIER)
    assert other["headline"] != website["headline"]
    assert "telecom" in formats.render_draft("website_article", other).lower()


def test_generation_refuses_empty_and_insufficient_briefs():
    with pytest.raises(formats.FormatError) as empty:
        formats.generate_draft("linkedin_post", {}, None)
    assert "no content" in str(empty.value)

    with pytest.raises(formats.FormatError) as thin_thread:
        formats.generate_draft("x_thread", {"headline": "Short", "body": "tiny text here"}, None)
    assert "enough material" in str(thin_thread.value)
    with pytest.raises(formats.FormatError) as thin_shorts:
        formats.generate_draft(
            "youtube_shorts", {"headline": "Short", "body": "One short line."}, None
        )
    assert "enough material" in str(thin_shorts.value)


# -- MB4-02: versions, diff, coverage ----------------------------------------


def test_scripts_are_stored_as_append_only_versions_with_deterministic_ids(db):
    brief_item = _seed_brief(db)
    expected_id = scripts.script_item_id(brief_item, "linkedin_post")
    first = scripts.generate_script(db, brief_item, "linkedin_post", actor="owner")
    assert first["item_id"] == expected_id
    assert first["current_version"] == 1
    assert first["version_count"] == 1
    assert first["format"] == "linkedin_post"
    assert first["kind"] == "social_thread"
    assert first["state"] == "drafting"
    assert first["prompt_version"] == "formats-v1:linkedin_post"
    assert first["brief_item_id"] == brief_item
    assert first["brief_version"] == 1
    assert first["origin"] == "generated"
    assert first["payload"]["format"] == "linkedin_post"
    stored_v1 = ContentStore(db).versions(expected_id)[0]
    assert stored_v1["prompt_version"] == "formats-v1:linkedin_post"
    envelope = first["envelope"]
    assert envelope["generated_from"]["brief_item_id"] == brief_item
    assert envelope["generator"] == "formats-v1"
    assert first["text"] in formats.render_draft("linkedin_post", first["payload"])

    second = scripts.generate_script(db, brief_item, "linkedin_post", actor="owner")
    assert second["item_id"] == expected_id
    assert second["current_version"] == 2
    assert second["version_count"] == 2
    assert [v["version"] for v in second["versions"]] == [1, 2]
    assert second["versions"][0]["origin"] == "generated"
    assert second["versions"][1]["origin"] == "generated"
    stored = ContentStore(db).versions(expected_id)
    assert stored[0]["body"] == first["text"]
    assert stored[1]["body"] == second["text"]
    assert [row["version"] for row in stored] == [1, 2]

    other = scripts.generate_script(db, brief_item, "x_thread", actor="owner")
    assert other["item_id"] == scripts.script_item_id(brief_item, "x_thread")
    assert other["item_id"] != expected_id
    assert other["kind"] == "social_thread"
    assert other["prompt_version"] == "formats-v1:x_thread"

    generated = [
        str(row[0])
        for row in db.execute(
            "SELECT action FROM audit_logs WHERE action = 'editorial.script.generated'"
        )
    ]
    assert len(generated) == 3
    assert [row["format"] for row in scripts.list_scripts(db)] == [
        "x_thread",
        "linkedin_post",
    ]
    assert [row["brief_item_id"] for row in scripts.list_scripts(db, brief_item_id=brief_item)] == [
        brief_item,
        brief_item,
    ]
    assert [row["brief_item_id"] for row in scripts.list_briefs(db)] == [brief_item]


def test_editor_edit_appends_a_new_version_and_refuses_noop(db):
    brief_item = _seed_brief(db)
    script = scripts.generate_script(db, brief_item, "threads_post")
    item_id = script["item_id"]
    before = ContentStore(db).versions(item_id)

    edited = scripts.edit_script(
        db, item_id, script["text"] + "\n\nEditor note: double-check the April 1 date.",
        note="added a checking note", actor="editor",
    )
    assert edited["current_version"] == 2
    assert edited["origin"] == "editor_edit"
    assert edited["versions"][-1]["origin"] == "editor_edit"
    assert edited["versions"][-1]["base_version"] == 1
    assert edited["versions"][-1]["note"] == "added a checking note"
    assert edited["versions"][-1]["author"] == "editor"
    after = ContentStore(db).versions(item_id)
    assert len(after) == 2
    assert after[0]["body"] == before[0]["body"]
    assert after[1]["body"].endswith("double-check the April 1 date.")
    assert after[0]["version"] == 1 and after[1]["version"] == 2
    assert edited["payload"] == script["payload"]

    with pytest.raises(scripts.ScriptError) as same:
        scripts.edit_script(db, item_id, edited["text"], note="no change")
    assert "identical" in str(same.value)
    with pytest.raises(scripts.ScriptError):
        scripts.edit_script(db, item_id, "   ", note="empty")
    with pytest.raises(scripts.ScriptError) as missing:
        scripts.edit_script(db, "itm_missing", "some text")
    assert missing.value.code == "not_found"
    edits = [
        str(row[0])
        for row in db.execute("SELECT action FROM audit_logs WHERE action = 'editorial.script.edited'")
    ]
    assert len(edits) == 1


def test_diff_versions_is_side_by_side_and_reports_identical(db):
    brief_item = _seed_brief(db)
    script = scripts.generate_script(db, brief_item, "linkedin_post")
    item_id = script["item_id"]
    regenerated = scripts.generate_script(db, brief_item, "linkedin_post")
    assert regenerated["text"] == script["text"]

    same = scripts.diff_versions(db, item_id, 1, 2)
    assert same["identical"] is True
    assert same["stats"]["changed"] == 0
    assert same["stats"]["added"] == 0 and same["stats"]["removed"] == 0
    assert all(row["kind"] == "same" for row in same["rows"])
    assert same["stats"]["same"] == len(same["rows"])
    assert same["unified"] == ""

    new_text = script["text"].replace("SEBI issued a circular", "SEBI published a circular")
    new_text += "\n\nFollow MohithBrief for the full explainer."
    edited = scripts.edit_script(db, item_id, new_text, note="wording and footer")
    assert edited["current_version"] == 3

    changed = scripts.diff_versions(db, item_id, 2, 3)
    assert changed["identical"] is False
    kinds = [row["kind"] for row in changed["rows"]]
    assert "changed" in kinds and "added" in kinds
    assert changed["stats"]["changed"] >= 1
    assert changed["stats"]["added"] >= 1
    assert sum(changed["stats"].values()) == len(changed["rows"])
    row_text = "\n".join(f'{r["left"]}|{r["right"]}' for r in changed["rows"])
    assert "SEBI issued a circular" in row_text
    assert "SEBI published a circular" in row_text
    assert "version 2" in changed["unified"] and "version 3" in changed["unified"]

    with pytest.raises(scripts.ScriptError) as missing:
        scripts.diff_versions(db, item_id, 1, 99)
    assert missing.value.code == "not_found"
    with pytest.raises(scripts.ScriptError):
        scripts.diff_versions(db, item_id, "one", 2)  # type: ignore[arg-type]


def test_claim_coverage_matches_the_ledger_buckets(db):
    brief_item = _seed_brief(db)
    script = scripts.generate_script(db, brief_item, "linkedin_post")
    item_id = script["item_id"]

    empty = scripts.claim_coverage(db, item_id)
    assert empty["total"] == 0 and empty["ledger_total"] == 0 and empty["matches_ledger"] is True
    assert empty["counts"] == {bucket: 0 for bucket in scripts.COVERAGE_BUCKETS}

    ids = _seed_claims(db, brief_item)
    coverage = scripts.claim_coverage(db, item_id)
    assert coverage["matches_ledger"] is True
    assert coverage["total"] == coverage["ledger_total"] == 4
    assert sum(coverage["counts"].values()) == coverage["total"]
    assert coverage["counts"] == {
        "supported": 1,
        "requires_review": 1,
        "omitted": 1,
        "verified_not_used": 1,
    }
    assert [c["claim_id"] for c in coverage["buckets"]["supported"]] == [ids["supported"]]
    assert [c["claim_id"] for c in coverage["buckets"]["requires_review"]] == [ids["review"]]
    assert [c["claim_id"] for c in coverage["buckets"]["omitted"]] == [ids["omitted"]]
    assert [c["claim_id"] for c in coverage["buckets"]["verified_not_used"]] == [ids["unused"]]
    assert all(c["status"] == "verified" for c in coverage["buckets"]["supported"])
    assert set(coverage["labels"]) == set(scripts.COVERAGE_BUCKETS)

    # Editing the script so the verified claim is no longer present moves it honestly.
    stripped = script["text"].replace(
        "The securities regulator published a framework that caps leverage and requires"
        " clearer risk disclosures from brokers.",
        "A short summary.",
    )
    script_edit = scripts.edit_script(db, item_id, stripped, note="removed the lead claim")
    moved = scripts.claim_coverage(db, item_id, version=script_edit["current_version"])
    assert moved["matches_ledger"] is True
    assert moved["counts"]["supported"] == 0
    assert moved["counts"]["verified_not_used"] == 2
    assert moved["counts"]["omitted"] == 1
    # Version 1 coverage still reflects version 1's text.
    first = scripts.claim_coverage(db, item_id, version=1)
    assert first["counts"]["supported"] == 1

    with pytest.raises(scripts.ScriptError) as missing:
        scripts.claim_coverage(db, item_id, version=99)
    assert missing.value.code == "not_found"
    with pytest.raises(scripts.ScriptError) as no_script:
        scripts.claim_coverage(db, "itm_missing")
    assert no_script.value.code == "not_found"


def test_protected_script_refuses_a_new_version_without_force(db):
    brief_item = _seed_brief(db)
    script = scripts.generate_script(db, brief_item, "threads_post")
    store = ContentStore(db)
    store.transition(script["item_id"], "approval", reason="ready for the owner", actor="owner")
    with pytest.raises(scripts.ScriptError) as refused:
        scripts.generate_script(db, brief_item, "threads_post")
    assert refused.value.code == "conflict"
    assert len(store.versions(script["item_id"])) == 1
    assert scripts.get_script(db, script["item_id"])["current_version"] == 1
    with pytest.raises(scripts.ScriptError) as edit_refused:
        scripts.edit_script(db, script["item_id"], "rewrite after approval")
    assert edit_refused.value.code == "conflict"
    assert len(store.versions(script["item_id"])) == 1


AWAITING_CHAIN = (
    "SCORED",
    "RESEARCHING",
    "RESEARCH_VERIFIED",
    "EDITORIAL_READY",
    "DRAFTING",
    "CONTENT_GENERATED",
    "MEDIA_PRODUCTION",
    "QUALITY_CHECK",
    "CAMPAIGN_READY",
    "AWAITING_CAMPAIGN_APPROVAL",
)


def test_regenerate_invalidates_campaign_approval_and_keeps_frozen_version(db):
    brief_item = _seed_brief(db)
    campaign = campaigns.create_campaign(db, title="SEBI leverage explainer", topic_id=None)
    campaign_id = campaign["campaign_id"]
    for target in AWAITING_CHAIN:
        campaigns.transition_campaign(db, campaign_id, target)

    script = scripts.generate_script(
        db, brief_item, "linkedin_post", campaign_id=campaign_id, actor="owner"
    )
    item_id = script["item_id"]
    linked = campaigns.get_campaign(db, campaign_id)
    assert linked["detail"]["content_refs"] == [{"item_id": item_id, "version": 1}]

    frozen = approval.freeze_campaign(
        db, campaign_id, content_refs=[{"item_id": item_id, "version": 1}], actor="owner"
    )
    assert frozen["campaign"]["state"] == "APPROVED"
    assert frozen["frozen"]["content"][0]["headline"]
    assert approval.verify_approval(db, campaign_id)["valid"] is True
    frozen_v1_text = ContentStore(db).versions(item_id)[0]["body"]

    regenerated = scripts.generate_script(db, brief_item, "linkedin_post", actor="owner")
    assert regenerated["current_version"] == 2
    assert regenerated["campaign_id"] == campaign_id

    stored = ContentStore(db).versions(item_id)
    assert stored[0]["body"] == frozen_v1_text
    assert len(stored) == 2
    assert approval.verify_approval(db, campaign_id)["valid"] is False

    after = campaigns.get_campaign(db, campaign_id)
    assert after["state"] == "AWAITING_CAMPAIGN_APPROVAL"
    assert after["approval_id"] == "" and after["frozen_hash"] == ""
    assert approval.active_approval(db, campaign_id) is None
    old = approval.get_approval(db, frozen["approval"]["approval_id"])
    assert old["status"] == "invalidated"
    assert "version 2" in old["invalidated_reason"]
    assert after["detail"]["content_refs"] == [{"item_id": item_id, "version": 2}]
    actions = [
        str(row[0])
        for row in db.execute(
            "SELECT action FROM audit_logs WHERE action = 'editorial.campaign.script_linked'"
        )
    ]
    assert len(actions) == 2


# -- MB4-03: panel page and API ----------------------------------------------




def _settings(monkeypatch, tmp_path) -> Settings:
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


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    assert page.status_code == 200
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _logged_in(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    _login(client, settings)
    return settings, client


def _table_counts(settings: Settings) -> dict[str, int]:
    connection = sqlite3.connect(settings.database_file)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()


def _seed_panel_brief(settings: Settings) -> str:
    connection = connect(settings.database_file)
    try:
        brief_item = _seed_brief(connection)
        _seed_claims(connection, brief_item)
        return brief_item
    finally:
        connection.close()


def test_scripts_page_requires_login_and_loads_without_writing(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    anonymous = client.get("/studio/scripts")
    assert anonymous.status_code == 302 and "/login" in anonymous.headers["Location"]

    settings, client = _logged_in(monkeypatch, tmp_path)
    brief_item = _seed_panel_brief(settings)
    before = _table_counts(settings)
    page = client.get("/studio/scripts")
    assert page.status_code == 200
    assert _table_counts(settings) == before
    text = page.text
    assert "Script Studio" in text
    assert "SEBI tightens intraday leverage rules" in text
    for fmt in formats.FORMATS:
        assert formats.FORMAT_LABELS[fmt] in text
    assert "style=" not in text and "<script>" not in text
    assert "Scripts" in text  # nav link

    # Accessibility: every visible control labelled, no positive tabindex.
    from html.parser import HTMLParser

    class Auditor(HTMLParser):
        def __init__(self):
            super().__init__()
            self.label_for = set()
            self.controls = []
            self.stack = []
            self.positive_tabindex = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "label" and values.get("for"):
                self.label_for.add(values["for"])
            if tag in {"input", "select", "textarea"} and values.get("type") not in {
                "hidden", "submit", "button",
            }:
                self.controls.append((
                    tag, values.get("id", ""), values.get("aria-label", ""), "label" in self.stack,
                ))
            if "tabindex" in values and int(values["tabindex"]) > 0:
                self.positive_tabindex.append(tag)
            if tag not in {"input", "br", "img", "hr", "meta", "link"}:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index] == tag:
                    del self.stack[index:]
                    break

    auditor = Auditor()
    auditor.feed(page.text)
    assert auditor.positive_tabindex == []
    unlabeled = [
        control for control in auditor.controls
        if not control[2] and not (control[1] and control[1] in auditor.label_for) and not control[3]
    ]
    assert unlabeled == []

    connection = connect(settings.database_file)
    try:
        assert scripts.list_briefs(connection)[0]["brief_item_id"] == brief_item
    finally:
        connection.close()


def test_scripts_page_generate_regenerate_edit_and_diff_flow(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    brief_item = _seed_panel_brief(settings)
    csrf = _token(client.get("/studio/scripts").text)

    generated = client.post(
        "/studio/scripts/generate",
        data={"csrf": csrf, "brief_item_id": brief_item, "format": "linkedin_post"},
    )
    assert generated.status_code == 302
    assert "level=ok" in generated.headers["Location"]
    item_id = scripts.script_item_id(brief_item, "linkedin_post")
    connection = connect(settings.database_file)
    try:
        script = scripts.get_script(connection, item_id)
        assert script["current_version"] == 1
        page = client.get(
            f"/studio/scripts?brief={brief_item}&item={item_id}"
        )
        assert page.status_code == 200
        assert "Supported by verified evidence" in page.text
        assert "Requires review" in page.text
        assert "Omitted — evidence inadequate" in page.text
        assert "matches ledger" in page.text
        assert "Version history" in page.text

        again = client.post(
            "/studio/scripts/generate",
            data={"csrf": csrf, "brief_item_id": brief_item, "format": "linkedin_post"},
        )
        assert again.status_code == 302
        assert scripts.get_script(connection, item_id)["current_version"] == 2

        edit = client.post(
            "/studio/scripts/edit",
            data={
                "csrf": csrf,
                "item_id": item_id,
                "brief_item_id": brief_item,
                "text": script["text"] + "\n\nEdited on the Script Studio page.",
                "note": "page edit",
            },
        )
        assert edit.status_code == 302
        edited = scripts.get_script(connection, item_id)
        assert edited["current_version"] == 3
        assert edited["versions"][-1]["note"] == "page edit"

        diff_page = client.get(
            f"/studio/scripts?brief={brief_item}&item={item_id}&from_version=2&to_version=3"
        )
        assert diff_page.status_code == 200
        assert "Side-by-side comparison" in diff_page.text
        assert "diff-added" in diff_page.text or "diff-changed" in diff_page.text
        assert "Edited on the Script Studio page." in diff_page.text

        identical_page = client.get(
            f"/studio/scripts?brief={brief_item}&item={item_id}&from_version=1&to_version=2"
        )
        assert identical_page.status_code == 200
        assert "identical text" in identical_page.text

        # Errors flash instead of writing.
        bad_format = client.post(
            "/studio/scripts/generate",
            data={"csrf": csrf, "brief_item_id": brief_item, "format": "carrier_pigeon"},
        )
        assert bad_format.status_code == 302 and "level=error" in bad_format.headers["Location"]
        bad_edit = client.post(
            "/studio/scripts/edit",
            data={
                "csrf": csrf,
                "item_id": item_id,
                "brief_item_id": brief_item,
                "text": edited["text"],
                "note": "no-op",
            },
        )
        assert bad_edit.status_code == 302 and "level=error" in bad_edit.headers["Location"]
        assert scripts.get_script(connection, item_id)["current_version"] == 3
        assert len(scripts.list_scripts(connection, brief_item_id=brief_item)) == 1
    finally:
        connection.close()


def test_scripts_api_crud_validation_and_csrf(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    brief_item = _seed_panel_brief(settings)
    csrf = _token(client.get("/studio/newsroom").text)
    headers = {"X-CSRF-Token": csrf}

    briefs = client.get("/studio/api/scripts/briefs").get_json()
    assert briefs["ok"] is True
    assert briefs["data"]["count"] == 1
    assert briefs["data"]["briefs"][0]["brief_item_id"] == brief_item

    no_csrf = client.post(
        "/studio/api/scripts/generate",
        json={"brief_item_id": brief_item, "format": "linkedin_post"},
    )
    assert no_csrf.status_code == 400

    created = client.post(
        "/studio/api/scripts/generate",
        json={"brief_item_id": brief_item, "format": "linkedin_post"},
        headers=headers,
    )
    assert created.status_code == 201
    body = created.get_json()["data"]
    item_id = body["item_id"]
    assert body["current_version"] == 1 and body["format"] == "linkedin_post"
    assert body["text"]

    regenerated = client.post(
        "/studio/api/scripts/generate",
        json={"brief_item_id": brief_item, "format": "linkedin_post"},
        headers=headers,
    )
    assert regenerated.status_code == 200
    assert regenerated.get_json()["data"]["current_version"] == 2

    for payload in (
        {"brief_item_id": brief_item, "format": "carrier_pigeon"},
        {"brief_item_id": brief_item, "format": "linkedin_post", "extra": 1},
        {"brief_item_id": brief_item},
    ):
        invalid = client.post("/studio/api/scripts/generate", json=payload, headers=headers)
        assert invalid.status_code == 422
        error = invalid.get_json()["error"]
        assert error["code"] == "validation_error" and error["details"]

    missing_brief = client.post(
        "/studio/api/scripts/generate",
        json={"brief_item_id": "itm_missing", "format": "linkedin_post"},
        headers=headers,
    )
    assert missing_brief.status_code == 404
    assert missing_brief.get_json()["error"]["code"] == "not_found"

    listed = client.get(f"/studio/api/scripts?brief_item_id={brief_item}").get_json()
    assert listed["data"]["count"] == 1
    assert listed["data"]["scripts"][0]["item_id"] == item_id

    one = client.get(f"/studio/api/scripts/{item_id}")
    assert one.status_code == 200 and one.get_json()["data"]["item_id"] == item_id
    assert client.get("/studio/api/scripts/itm_missing").status_code == 404

    edited = client.post(
        f"/studio/api/scripts/{item_id}/edit",
        json={"text": body["text"] + "\n\nAPI edit line.", "note": "api edit"},
        headers=headers,
    )
    assert edited.status_code == 200
    assert edited.get_json()["data"]["current_version"] == 3
    empty_edit = client.post(
        f"/studio/api/scripts/{item_id}/edit", json={"text": ""}, headers=headers
    )
    assert empty_edit.status_code == 422

    diff = client.get(f"/studio/api/scripts/{item_id}/diff?from_version=2&to_version=3")
    assert diff.status_code == 200
    diff_data = diff.get_json()["data"]
    assert diff_data["from_version"] == 2 and diff_data["to_version"] == 3
    assert diff_data["identical"] is False
    assert diff_data["stats"]["added"] >= 1
    assert client.get(
        f"/studio/api/scripts/{item_id}/diff?from_version=2&to_version=99"
    ).status_code == 404
    assert client.get(f"/studio/api/scripts/{item_id}/diff?from_version=x").status_code == 400

    coverage = client.get(f"/studio/api/scripts/{item_id}/coverage")
    assert coverage.status_code == 200
    cov_data = coverage.get_json()["data"]
    assert cov_data["matches_ledger"] is True
    assert cov_data["total"] == cov_data["ledger_total"] == 4
    assert cov_data["counts"]["supported"] == 1
    assert client.get(f"/studio/api/scripts/{item_id}/coverage?version=bad").status_code == 400
    assert client.get(f"/studio/api/scripts/{item_id}/coverage?version=99").status_code == 404
