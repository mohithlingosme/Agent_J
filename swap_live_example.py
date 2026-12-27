"""Reject the flawed example and approve a source-matched replacement."""

from __future__ import annotations

import json
import re
import secrets
import shutil
import sys
from pathlib import Path

PROJECT = Path(r"C:\LexBrief")
sys.path.insert(0, str(PROJECT))

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.storage.repo import connect

OLD = "brf_b8f9b669e4b6"  # Maharashtra, GR date off by one day
NEW = "brf_2d98b705f17c"  # Tamil Nadu committee, matches livelaw source

settings = Settings.from_env()
admin_root = Path(settings.admin_root)
pre_existing = admin_root.exists()
password = secrets.token_urlsafe(24)
auth.create_admin(settings, "owner", password, totp_secret="")
app = create_app(settings)
app.testing = True
client = app.test_client()
client.environ_base["REMOTE_ADDR"] = "127.0.0.1"


def token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


page = client.get("/login")
response = client.post(
    "/login",
    data={"csrf": token(page.text), "admin_id": "owner", "password": password},
)
assert response.status_code == 302

conn = connect(settings.database_file)
try:
    old_event = conn.execute(
        "SELECT event_id FROM briefs WHERE brief_id=?", (OLD,)
    ).fetchone()["event_id"]
finally:
    conn.close()

html = client.get("/cms").text
response = client.post(
    f"/cms/{OLD}/reject",
    data={"csrf": token(html), "reason": "source check: GR issued 6 Nov, brief says 7 Nov"},
    follow_redirects=True,
)
assert "Rejected and deleted" in response.text, response.text[:800]
print("PASS live reject of", OLD)

conn = connect(settings.database_file)
try:
    old = conn.execute("SELECT 1 FROM briefs WHERE brief_id=?", (OLD,)).fetchone()
    event = conn.execute(
        "SELECT status FROM events WHERE event_id=?", (old_event,)
    ).fetchone()
    new = conn.execute(
        "SELECT headline,status,publish_status FROM briefs WHERE brief_id=?", (NEW,)
    ).fetchone()
finally:
    conn.close()
assert old is None
assert event is not None and event["status"] == "rejected", event
assert new is not None and new["status"] == "ok" and new["publish_status"] == "pending"
print("PASS brief deleted; replacement still pending:", new["headline"])

social = Path(settings.social_root)
assert not (social / "instagram" / OLD).exists()
assert not list((social / "youtube").glob("*/pack.json")) if (social / "youtube").exists() else True
print("PASS old Instagram and YouTube packs removed")

html = client.get("/cms").text
assert new["headline"] in html
response = client.post(
    f"/cms/{NEW}/approve", data={"csrf": token(html)}, follow_redirects=True
)
assert f"Published {NEW}" in response.text, response.text[:800]
print("PASS live approve of", NEW)

briefs_dir = settings.exports_root / "briefs"
files = sorted(path.name for path in briefs_dir.iterdir())
print("exports:", files)
assert any(name.endswith(f"-{NEW}.md") for name in files)
assert not any(name.endswith(f"-{OLD}.md") for name in files)
index = (briefs_dir / "index.md").read_text(encoding="utf-8")
feed = (briefs_dir / "feed.xml").read_text(encoding="utf-8")
assert "Tamil Nadu" in index and OLD not in index
assert NEW in feed and "Tamil Nadu" in feed
print("PASS site index and feed now carry the replacement only")

conn = connect(settings.database_file)
try:
    count = conn.execute("SELECT COUNT(*) FROM briefs").fetchone()[0]
    published = conn.execute(
        "SELECT brief_id,headline,published_at FROM briefs WHERE publish_status='published'"
    ).fetchall()
finally:
    conn.close()
print("briefs:", count, "published:", [dict(row) for row in published])
assert count == 12 and len(published) == 1 and published[0]["brief_id"] == NEW

if not pre_existing:
    shutil.rmtree(admin_root, ignore_errors=True)
print("\nLIVE SWAP COMPLETE")
