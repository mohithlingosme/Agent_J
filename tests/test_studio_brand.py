"""Brand Studio seeds and CRUD: soft quotas, idempotent seeding, edits preserved."""

from __future__ import annotations

import pytest

from lexbrief.storage.repo import connect
from lexbrief.studio import brand


def _db(tmp_path):
    return connect(tmp_path / "brand.db")


def test_seed_brand_creates_the_initial_mohithbrief_configuration(tmp_path):
    connection = _db(tmp_path)
    result = brand.seed_brand(connection)
    assert result["changed"] is True
    assert result["created"] == {"profile": True, "pillars": 4, "rules": 8, "audiences": 6, "templates": 5}
    data = brand.get_brand(connection)
    profile = data["profile"]
    assert profile["profile_id"] == brand.DEFAULT_PROFILE_ID
    assert profile["name"] == "MohithBrief"
    assert profile["tagline"] == "Law. Technology. Business. Explained."
    assert profile["positioning"] == (
        "Research-led explanations and perspectives on the laws, technologies, "
        "businesses and systems shaping society."
    )
    assert profile["is_default"] is True
    by_slug = {p["slug"]: p for p in data["pillars"]}
    assert by_slug["law-public-policy"]["allocation_pct"] == 35.0
    assert by_slug["ai-technology"]["allocation_pct"] == 30.0
    assert by_slug["business-finance"]["allocation_pct"] == 20.0
    assert by_slug["automobiles-mobility"]["allocation_pct"] == 15.0
    assert all(p["allocation_soft"] in (True, 1) for p in data["pillars"])
    assert data["allocation"]["total_pct"] == 100.0
    assert data["allocation"]["balanced"] is True
    assert data["allocation"]["soft"] is True
    assert len(data["audiences"]) == 6
    assert len(data["rules"]) == 8
    assert len(data["templates"]) == 5
    # voice must never advise inventing credentials/experience
    titles = {r["title"] for r in data["rules"]}
    assert "No invented credentials or experience" in titles
    assert "No fabricated citations, achievements or analytics" in titles


def test_second_seed_changes_nothing_and_keeps_edits(tmp_path):
    connection = _db(tmp_path)
    brand.seed_brand(connection)
    brand.seed_brand(connection)  # idempotent: the second seed inserts nothing
    second = brand.seed_brand(connection)
    assert second["changed"] is False
    assert second["created"] == {"profile": False, "pillars": 0, "rules": 0, "audiences": 0, "templates": 0}
    # an owner edit survives a re-seed
    brand.update_profile(connection, brand.DEFAULT_PROFILE_ID, positioning="An edited positioning.")
    pillar = next(p for p in brand.list_pillars(connection, brand.DEFAULT_PROFILE_ID) if p["slug"] == "ai-technology")
    brand.save_pillar(
        connection,
        brand.DEFAULT_PROFILE_ID,
        pillar_id=pillar["pillar_id"],
        name="AI, software and digital policy",
        slug="ai-technology",
        allocation_pct=45.0,
    )
    brand.seed_brand(connection)
    assert brand.get_profile(connection, brand.DEFAULT_PROFILE_ID)["positioning"] == "An edited positioning."
    updated = next(p for p in brand.list_pillars(connection, brand.DEFAULT_PROFILE_ID) if p["slug"] == "ai-technology")
    assert updated["name"] == "AI, software and digital policy"
    assert updated["allocation_pct"] == 45.0
    assert len(brand.list_pillars(connection, brand.DEFAULT_PROFILE_ID)) == 4
    counts = connection.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'brand.seed'").fetchone()[0]
    assert counts == 1


def test_autorisation_is_soft_no_story_rejected_by_quota(tmp_path):
    connection = _db(tmp_path)
    brand.seed_brand(connection)
    # push one pillar far over its share and add a new one: nothing refuses it
    pillar = next(p for p in brand.list_pillars(connection, brand.DEFAULT_PROFILE_ID) if p["slug"] == "law-public-policy")
    brand.save_pillar(
        connection,
        brand.DEFAULT_PROFILE_ID,
        pillar_id=pillar["pillar_id"],
        name=pillar["name"],
        slug="law-public-policy",
        allocation_pct=60.0,
    )
    extra = brand.save_pillar(
        connection,
        brand.DEFAULT_PROFILE_ID,
        name="Science and research",
        slug="science-research",
        allocation_pct=100.0,
        allocation_soft=True,
    )
    assert extra["slug"] == "science-research"
    summary = brand.allocation_summary(brand.list_pillars(connection, brand.DEFAULT_PROFILE_ID))
    assert summary["total_pct"] == 225.0
    assert summary["balanced"] is False
    assert summary["soft"] is True
    assert "No story is rejected" in summary["note"]


def test_pillar_validation_and_updates(tmp_path):
    connection = _db(tmp_path)
    brand.seed_brand(connection)
    pid = brand.DEFAULT_PROFILE_ID
    with pytest.raises(ValueError):
        brand.save_pillar(connection, pid, name="Bad", slug="Not A Slug")
    with pytest.raises(ValueError):
        brand.save_pillar(connection, pid, name="Too much", slug="too-much", allocation_pct=150)
    with pytest.raises(ValueError):
        brand.save_pillar(connection, pid, name="Neg", slug="neg", allocation_pct=-1)
    with pytest.raises(ValueError):
        brand.save_pillar(connection, "brand_missing", name="X", slug="x")
    created = brand.save_pillar(connection, pid, name="Culture", slug="culture", allocation_pct=5.0)
    with pytest.raises(ValueError):
        brand.save_pillar(connection, pid, name="Culture again", slug="culture")
    with pytest.raises(ValueError):
        brand.save_pillar(connection, pid, pillar_id=created["pillar_id"], name="X", slug="law-public-policy")
    changed = brand.save_pillar(
        connection, pid, pillar_id=created["pillar_id"], name="Culture and society", slug="culture", allocation_pct=10.0
    )
    assert changed["name"] == "Culture and society"
    assert changed["allocation_pct"] == 10.0
    deactivated = brand.set_active(connection, "brand_pillars", "pillar_id", created["pillar_id"], False)
    assert deactivated["active"] is False
    assert not deactivated["active"]
    actions = [r[0] for r in connection.execute("SELECT action FROM audit_logs ORDER BY seq").fetchall()]
    assert "brand.pillar.created" in actions
    assert "brand.pillar.updated" in actions


def test_profile_update_and_unknown_field(tmp_path):
    connection = _db(tmp_path)
    brand.seed_brand(connection)
    pid = brand.DEFAULT_PROFILE_ID
    updated = brand.update_profile(connection, pid, tagline="New tagline", voice={"attributes": ["clear"]})
    assert updated["tagline"] == "New tagline"
    assert updated["voice"] == {"attributes": ["clear"]}
    with pytest.raises(ValueError):
        brand.update_profile(connection, pid, not_a_field="x")
    with pytest.raises(ValueError):
        brand.update_profile(connection, pid, name="   ")
    with pytest.raises(ValueError):
        brand.update_profile(connection, "brand_missing", name="X")


def test_rules_audiences_series_templates_crud(tmp_path):
    connection = _db(tmp_path)
    brand.seed_brand(connection)
    pid = brand.DEFAULT_PROFILE_ID

    rule = brand.save_rule(connection, pid, kind="legal", title="Name the statute", body="Always cite the section.", mandatory=True)
    assert rule["mandatory"] is True
    edited = brand.save_rule(connection, pid, rule_id=rule["rule_id"], kind="legal", title="Name the statute and section", body="Always cite it.")
    assert edited["title"] == "Name the statute and section"
    assert not brand.set_active(connection, "editorial_rules", "rule_id", rule["rule_id"], False)["active"]

    audience = brand.save_audience(connection, pid, name="Policy researchers", slug="policy-researchers", platforms=["linkedin", "x"])
    assert audience["slug"] == "policy-researchers"
    assert audience["platforms"] == ["linkedin", "x"]
    with pytest.raises(ValueError):
        brand.save_audience(connection, pid, name="Policy researchers", slug="policy-researchers")

    pillar = next(p for p in brand.list_pillars(connection, pid) if p["slug"] == "ai-technology")
    series = brand.save_series(connection, pid, name="Explained", slug="explained", cadence="weekly", formats=["video"], pillar_id=pillar["pillar_id"])
    assert series["pillar_id"] == pillar["pillar_id"]
    assert series["formats"] == ["video"]

    template = brand.save_template(connection, pid, kind="carousel", name="Data explainer", format="1080x1350", spec={"slides": 6})
    assert template["kind"] == "carousel"
    assert template["spec"] == {"slides": 6}
    assert not brand.set_active(connection, "brand_templates", "template_id", template["template_id"], False)["active"]
    with pytest.raises(ValueError):
        brand.set_active(connection, "brand_profiles", "profile_id", pid, False)


def test_seed_does_not_steal_default_from_an_existing_profile(tmp_path):
    connection = _db(tmp_path)
    connection.execute(
        "INSERT INTO brand_profiles (profile_id, name, is_default, status, created_at, updated_at)"
        " VALUES ('brand_other', 'Other', 1, 'active', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
    )
    result = brand.seed_brand(connection)
    assert result["created"]["profile"] is True
    seeded = brand.get_profile(connection, brand.DEFAULT_PROFILE_ID)
    assert seeded["is_default"] in (False, 0)
    assert brand.get_profile(connection)["profile_id"] == "brand_other"
