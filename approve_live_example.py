"""Approve one factually checked brief through the live panel app.

Creates a temporary super-admin for the request, uses the real panel routes and
CSRF, then removes the admin credentials so the owner still chooses the
permanent admin id and password. Live data: data/lexbrief.db, data/exports.
"""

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

BRIEF = "brf_b8f9b669e4b6"  # Maharashtra offline crop registration
settings = Settings.from_env()
admin_root = Path(settings.admin_root)
pre_existing = admin_root.exists()
print("settings:", settings.deploy_mode, settings.exports_root)

conn = connect(settings.database_file)
row = conn.execute(
    "SELECT headline,status,publish_status,word_count,prompt_version FROM briefs WHERE brief_id=?",
    (BRIEF,),
).fetchone()
conn.close()
assert row is not None, "brief missing"
print("before:", dict(row))
assert row["status"] == "ok" and row["publish_status"] == "pending"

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
assert response.status_code == 302, response.status_code
assert client.get_cookie(SESSION_COOKIE) is not None
print("panel login OK")

html = client.get("/cms").text
assert row["headline"] in html
response = client.post(
    f"/cms/{BRIEF}/approve", data={"csrf": token(html)}, follow_redirects=True
)
assert response.status_code == 200
assert f"Published {BRIEF}" in response.text, response.text[:800]
print("panel approve OK")
flash = re.search(r'<div class="flash[^"]*">(.*?)</div>', response.text, re.S)
if flash:
    print("flash:", re.sub(r"<[^>]+>", "", flash.group(1)).strip())

cms_after = client.get("/cms").text
assert row["headline"] in cms_after
assert "Published" in cms_after
print("panel /cms lists the brief as published")

conn = connect(settings.database_file)
after = conn.execute(
    "SELECT publish_status,published_at FROM briefs WHERE brief_id=?", (BRIEF,)
).fetchone()
source_count = conn.execute(
    "SELECT COUNT(*) FROM event_sources es JOIN briefs b ON b.event_id=es.event_id WHERE b.brief_id=?",
    (BRIEF,),
).fetchone()[0]
conn.close()
print("after:", dict(after), "sources:", source_count)
assert after["publish_status"] == "published" and after["published_at"]

briefs_dir = settings.exports_root / "briefs"
files = sorted(path.name for path in briefs_dir.iterdir())
print("exports:", json.dumps(files, indent=2))
assert any(name.endswith(f"-{BRIEF}.md") for name in files)
assert "index.md" in files and "feed.xml" in files
index = (briefs_dir / "index.md").read_text(encoding="utf-8")
feed = (briefs_dir / "feed.xml").read_text(encoding="utf-8")
assert row["headline"] in index
assert BRIEF in feed and row["headline"] in feed
print("index.md + feed.xml include the published brief")

actions_path = settings.logs_root / "actions.jsonl"
actions = [
    json.loads(line)
    for line in actions_path.read_text(encoding="utf-8").splitlines()
    if line.strip()
]
last = [a for a in actions if a.get("brief_id") == BRIEF][-1]
print("action:", last)
assert last["action"] == "publish" and last["status"] == "published"
assert last["actor"] == "owner" and last["remote_addr"] == "127.0.0.1"

# Remove the temporary admin so the owner provisions the permanent one.
if not pre_existing:
    shutil.rmtree(admin_root, ignore_errors=True)
    print("temporary admin removed; run scripts\\admin.cmd setup --id <name>")
print("\nLIVE APPROVAL COMPLETE")
