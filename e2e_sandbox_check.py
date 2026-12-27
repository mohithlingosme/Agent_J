"""Isolated end-to-end approve/reject verification for LexBrief.

Run from C:\\LexBrief with its venv. Touches only data/_e2e_sandbox.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

PROJECT = Path(r"C:\LexBrief")
sys.path.insert(0, str(PROJECT))

root = PROJECT / "data" / "_e2e_sandbox"
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)

os.environ.update(
    {
        "LEXBRIEF_DATA_ROOT": str(root),
        "LEXBRIEF_DB_FILE": str(root / "test.db"),
        "LEXBRIEF_LOGS_ROOT": str(root / "logs"),
        "LEXBRIEF_REPORTS_ROOT": str(root / "reports"),
        "LEXBRIEF_EXPORTS_ROOT": str(root / "exports"),
        "LEXBRIEF_SOCIAL_ROOT": str(root / "social"),
        "LEXBRIEF_BACKUPS_ROOT": str(root / "backups"),
        "LEXBRIEF_ADMIN_ROOT": str(root / "admin"),
        "LEXBRIEF_DEPLOY_MODE": "custom",
        "LEXBRIEF_DEPLOY_COMMAND": "echo deployed {brief_id} >> " + str(root / "deploy.log"),
        "LEXBRIEF_FEED_URL": "https://example.test",
    }
)

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.storage.repo import Repository, connect

settings = Settings.from_env()
assert settings.deploy_mode == "custom"

NOW = "2026-11-08T10:00:00+00:00"
PASSWORD = "correct horse battery"


def record(article_id: str) -> dict:
    return {
        "article_id": article_id,
        "source": "barandbench",
        "domain": "law",
        "url": f"https://example.test/{article_id}",
        "canonical_url": f"https://example.test/{article_id}",
        "title": f"Story {article_id}",
        "author": "",
        "published_at": NOW,
        "summary": "",
        "cleaned_text": "The court held the founder liable for fraudulent trading.",
        "content_hash": f"hash-{article_id}",
        "content_chars": 60,
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


def seed(suffix: str, headline: str) -> tuple[str, str]:
    repo = Repository(connect(settings.database_file))
    try:
        event_id = f"evt_{suffix}"
        brief_id = f"brf_{suffix}"
        article_id = f"a_{suffix}"
        repo.insert_article(record(article_id))
        repo.create_event(
            event_id=event_id, domain="law", title=headline, event_date=NOW, now=NOW
        )
        repo.attach_article(
            event_id=event_id, article=record(article_id), similarity=1.0, now=NOW
        )
        repo.upsert_brief(
            {
                "brief_id": brief_id,
                "event_id": event_id,
                "model": "deepseek-r1:latest",
                "prompt_version": "v3",
                "status": "ok",
                "headline": headline,
                "lead": f"{headline} lead.",
                "what_happened": "The judgment followed an investigation.",
                "body": f"{headline} lead.\n\nThe judgment followed an investigation.",
                "why_it_matters": "The ruling changes the winding up.",
                "key_points": ["Liability established"],
                "caveats": [],
                "word_count": 20,
                "source_count": 0,
                "context": {},
                "raw_output": "{}",
                "error": "",
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
        return brief_id, event_id
    finally:
        repo.conn.close()


seed_a, event_a = seed("a", "Court holds founder A liable")
seed_b, event_b = seed("b", "Court holds founder B liable")
seed_c, event_c = seed("c", "Court holds founder C liable")

auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
app = create_app(settings)
app.testing = True
client = app.test_client()
client.environ_base["REMOTE_ADDR"] = "127.0.0.1"


def token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


page = client.get("/login")
assert page.status_code == 200
response = client.post(
    "/login",
    data={"csrf": token(page.text), "admin_id": "editor", "password": PASSWORD},
)
assert response.status_code == 302, response.status_code
assert client.get_cookie(SESSION_COOKIE) is not None
print("PASS login via panel")


def cms_page() -> str:
    response = client.get("/cms")
    assert response.status_code == 200
    return response.text


html = cms_page()
assert "Court holds founder A liable" in html
assert "Court holds founder B liable" in html

# Approve A through the panel.
response = client.post(
    f"/cms/{seed_a}/approve", data={"csrf": token(html)}, follow_redirects=True
)
assert response.status_code == 200
assert f"Published {seed_a}" in response.text, response.text[:800]
assert "ran deploy (custom)" in response.text
print("PASS approve A through panel (flash confirms custom deploy)")

# Approve B through the panel.
html = cms_page()
response = client.post(
    f"/cms/{seed_b}/approve", data={"csrf": token(html)}, follow_redirects=True
)
assert f"Published {seed_b}" in response.text
print("PASS approve B through panel")

# A second approve is refused.
html = cms_page()
response = client.post(
    f"/cms/{seed_a}/approve", data={"csrf": token(html)}, follow_redirects=True
)
assert "Cannot publish" in response.text and "already published" in response.text
print("PASS second approve of A refused")

# Export, index, feed and deploy checks.
briefs_dir = settings.exports_root / "briefs"
files = sorted(path.name for path in briefs_dir.iterdir())
print("exports:", files)
assert any(name.endswith(f"-{seed_a}.md") for name in files)
assert any(name.endswith(f"-{seed_b}.md") for name in files)
assert "index.md" in files and "feed.xml" in files
assert any(name.startswith("index-2026-11-08") for name in files)
index = (briefs_dir / "index.md").read_text(encoding="utf-8")
assert "Court holds founder A liable" in index
assert "Court holds founder B liable" in index
feed = (briefs_dir / "feed.xml").read_text(encoding="utf-8")
assert "<rss" in feed and seed_a in feed and seed_b in feed
assert "https://example.test/brief/" in feed
marker = (root / "deploy.log").read_text(encoding="utf-8")
assert f"deployed {seed_a}" in marker and f"deployed {seed_b}" in marker
print("PASS exports + daily index + index.md + feed.xml + deploy marker")

# Social packs that must disappear when B is rejected.
ig_dir = settings.social_root / "instagram" / seed_b / "20261108T120000Z"
ig_dir.mkdir(parents=True)
(ig_dir / "pack.json").write_text(
    json.dumps({"brief_id": seed_b, "images": [], "caption": "x"}), encoding="utf-8"
)
yt_dir = settings.social_root / "youtube" / "week-e2e"
yt_dir.mkdir(parents=True)
(yt_dir / "pack.json").write_text(
    json.dumps({"source_brief_ids": [seed_b], "titles": []}), encoding="utf-8"
)

# Reject B through the panel.
html = cms_page()
response = client.post(
    f"/cms/{seed_b}/reject",
    data={"csrf": token(html), "reason": "e2e reject"},
    follow_redirects=True,
)
assert "Rejected and deleted" in response.text, response.text[:800]
assert "3 file(s) removed" in response.text, response.text[:800]
print("PASS reject B through panel (3 files removed)")

conn = connect(settings.database_file)
try:
    event_row = conn.execute(
        "SELECT status FROM events WHERE event_id=?", (event_b,)
    ).fetchone()
    brief_row = conn.execute(
        "SELECT 1 FROM briefs WHERE brief_id=?", (seed_b,)
    ).fetchone()
finally:
    conn.close()
assert event_row and event_row[0] == "rejected", event_row
assert brief_row is None
print("PASS B brief deleted, event tombstoned (status=rejected)")
assert not ig_dir.exists() and not yt_dir.exists()
print("PASS B instagram + youtube packs deleted")
assert not any(
    name.endswith(f"-{seed_b}.md")
    for name in sorted(path.name for path in briefs_dir.iterdir())
)
index = (briefs_dir / "index.md").read_text(encoding="utf-8")
feed = (briefs_dir / "feed.xml").read_text(encoding="utf-8")
assert "Court holds founder B" not in index and seed_b not in feed
assert "Court holds founder A liable" in index
print("PASS B export removed, index/feed rebuilt with A only")

# Deploy failure rolls C back through the panel.
failing = Settings.from_env()
failing = failing.__class__(**{**failing.__dict__, "deploy_command": "exit 3"})
app2 = create_app(failing)
app2.testing = True
client2 = app2.test_client()
client2.environ_base["REMOTE_ADDR"] = "127.0.0.1"
page = client2.get("/login")
response = client2.post(
    "/login",
    data={"csrf": token(page.text), "admin_id": "editor", "password": PASSWORD},
)
assert response.status_code == 302
html = client2.get("/cms").text
response = client2.post(
    f"/cms/{seed_c}/approve", data={"csrf": token(html)}, follow_redirects=True
)
assert "Deploy failed" in response.text and "pending again" in response.text
conn = connect(settings.database_file)
try:
    publish_status = conn.execute(
        "SELECT publish_status FROM briefs WHERE brief_id=?", (seed_c,)
    ).fetchone()[0]
finally:
    conn.close()
assert publish_status == "pending", publish_status
assert not any(
    name.endswith(f"-{seed_c}.md")
    for name in sorted(path.name for path in briefs_dir.iterdir())
)
print("PASS deploy failure rolled C back to pending and removed its export")

# Action log.
lines = (settings.logs_root / "actions.jsonl").read_text(encoding="utf-8").splitlines()
records = [json.loads(line) for line in lines]
statuses = [(item["action"], item.get("brief_id"), item["status"]) for item in records]
print("actions:", statuses)
assert ("publish", seed_a, "published") in statuses
assert ("publish", seed_b, "published") in statuses
assert ("reject", seed_b, "deleted") in statuses
assert ("publish", seed_c, "deploy_failed") in statuses
assert all(
    item.get("actor") == "editor"
    for item in records
    if item["action"] in {"publish", "reject"}
)
assert all(
    item.get("remote_addr") == "127.0.0.1"
    for item in records
    if item["action"] in {"publish", "reject"}
)
print("PASS action log records actor, remote address and every outcome")

# Local site index lists the published brief.
from lexbrief.viewer import load_entries, render_index

site = render_index(load_entries(briefs_dir))
assert "Court holds founder A liable" in site
assert "Court holds founder B" not in site
print("PASS local site index lists only the published brief")

print("\nE2E SANDBOX: ALL CHECKS PASSED")
