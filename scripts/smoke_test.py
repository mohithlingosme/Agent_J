#!/usr/bin/env python3
"""Two offline full-loop smoke tests for the LexBrief daily workflow.

**Pass 1 — ``run_synthetic``** runs the REAL orchestrator, admin panel, publishing, deploy and social
code in a throwaway sandbox database that did not exist when the command started. The test needs no
Ollama, internet or image site:

* scraping is replaced by a fixed local corpus and source report;
* model responses are fixed brief/caption/review/script JSON fixtures;
* the card renders are two tiny PNG fixtures, so the run does not depend on how much
  RAM the host has free (the real engine is covered by tests/test_creative_studio.py);
* Explorer launches are captured, not actually opened;
* deployment executes a real custom command that writes a local marker only.

Production code handles clustering, brief storage, reports, notifications,
locks, Flask login + CSRF, the pre-approval verification gate, approve, background social jobs,
choose/ready/posted, YouTube packaging and reject cleanup, the content lifecycle mirror that
turns each brief into an item with a version and a state history, and the SEO bundle an exported
page carries — front matter, JSON-LD, the sitemap entry — driven through ``scripts/seo.py`` against
the same sandbox, so the owner-facing command is proven on rows the panel actually wrote.
No public site or social account is used. This verifies workflow plumbing, not model quality or live
integrations.

**Pass 2 — ``run_live_copy``** is the harsher half. It snapshots this machine's real ``data\\lexbrief.db``
with sqlite's backup API, copies the media, social, export, report, log and raw trees beside it, points every
``LEXBRIEF_*`` root at that copy, and then drives the same surfaces over the install's own row shapes — real
briefs with citations of their own, an SEO record per published piece, media assets with bytes on disk, a jobs
table full of deferrals, the publish controls as they stand today. It presses the panel's own controls (pause,
packages, ship, SEO build/ready, media select/recheck, analytics approve/reverse, restore ensure/drill), writes
owner rewrites onto real items so the learning gate has something to measure, files a report, damages the copy
and restores it. Two things are non-negotiable:

* **the live install is measured before and after and must come out identical** — the database by md5 and
  sha256, every other file under ``data\\`` by size, mtime and (below 8 MB) a digest;
* **nothing may leave the machine** — ``urlopen``, both ``http.client`` connection classes, ``Popen``, both
  model-client factories and ``os.startfile`` are armed to raise and to be counted, and the card renderer is
  faked at the ``render.render_svg`` seam, so a regression that starts a browser, an upload or an inference
  arrives here as a named failure rather than as a slow afternoon.

Run it with::

    .venv\\Scripts\\python.exe scripts\\smoke_test.py

Exit code 0 means every check passed; 1 means at least one failed. Every file the run writes goes with it,
and the run fails if a byte of the live copy survives. An empty directory that Windows will not hand back —
another process holds a freshly written tree for minutes after the pass ends — is reported by name and swept
by the next pass before it starts. Pass 2 wants the install idle: a scheduled pass that owns
the WAL when the snapshot is taken, or that writes ``data\\`` while the after-measurement runs, fails the run
on purpose rather than racing it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Check labels carry "→" and "—", and this file is meant to be run with a plain
# ``python scripts\\smoke_test.py`` whose stdout is the console codepage. On a cp1252 console that makes
# the *reporting* of a result crash the run — the transcript died 10 checks into pass 1 that way, with
# every check so far passing. Reconfigure the streams instead of asking the operator to remember a flag.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):  # already binary, closed, or replaced by a test harness
        pass

from lexbrief import notifications, orchestrator  # noqa: E402
from lexbrief.actionlog import read_actions  # noqa: E402
from lexbrief.admin import auth  # noqa: E402
from lexbrief.admin.panel import create_app  # noqa: E402
from lexbrief.ai.client import ModelResult  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.evidence.ledger import backfill_claims_from_briefs  # noqa: E402
from lexbrief.seo import audit as seo_audit  # noqa: E402
from lexbrief.social import instagram, youtube  # noqa: E402
from lexbrief.storage.repo import Repository, connect  # noqa: E402

PASSWORD = "smoke test password"
NOW = "2026-11-08T08:00:00+00:00"
# The sandbox site's public origin. Set through the environment instead of leaving the localhost
# viewer default in place, so a canonical URL that merely equals a hardcoded default cannot pass.
SITE = "https://smoke.mohitsbrief.test"
# Findings that mean "a file and a database row disagree". A reject deletes the brief row and its
# page together, so none of these may survive the loop: each one is the shape of a cleanup that
# half-happened, which is exactly what the owner cannot see by eye in a directory of dated files.
ORPHAN_CODES = frozenset(
    {"stale_export", "export_missing", "sitemap_dead_entry", "feed_dead_item"}
)
# A cause title and reporter citation that appear in no file in the sandbox corpus. The gate's whole
# job is to refuse a brief that contains one, so the smoke loop needs a sentence that is definitely
# invented rather than merely unsourced.
INVENTED_LEAD = (
    "The Delhi High Court in Vodafone Satellite Ltd v. Indian Railways Finance Corp (2031) 9 SCR"
    " 999 read Section 99 of the Arbitration and Conciliation Act, 1996 and set the award aside."
)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z0ZkAAAAASUVORK5CYII="
)

CONTEXT = {
    "summary": "Crude oil fell after the US midterm elections.",
    "facts": ["Brent fell below $94 a barrel."],
    "numbers": ["$94 a barrel", "8.7%"],
    "dates": [],
    "quotes": [],
    "parties": ["Brent", "US"],
    "legal_or_policy_points": [],
    "uncertainties": [],
}
BRIEF = {
    "headline": "Oil falls as US midterms shift the war outlook",
    "lead": "Crude prices fell after the US midterm elections.",
    "what_happened": " ".join(f"detail{i}" for i in range(295)),
    "why_it_matters": "Lower crude prices could ease fuel costs for consumers.",
    "key_points": ["Brent below $94", "Markets price de-escalation"],
    "caveats": ["The political effect is unconfirmed."],
    "source_article_ids": ["mint1", "mint2"],
}
CAPTION = {
    "caption": (
        "A court held a founder liable for fraudulent trading, ending a long dispute "
        "over how the business was run and how its debts were recorded. The judgment "
        "sets out what the bench found, why the conduct mattered and what happens to "
        "the group as it is wound up. For creditors, the ruling clarifies who can be "
        "pursued and on what basis. For founders, it is a reminder that control "
        "carries duties that survive insolvency. LexBrief explains the facts, the "
        "reasoning and the practical next steps in plain language, with the caveats "
        "that remain open on appeal."
    ),
    "hashtags": ["law", "#India", "insolvency"],
    "image_prompt": "A square editorial photograph of a closed ledger on a courtroom desk, no text.",
    "alt_text": "A closed ledger on a wooden desk",
}
REVIEW = {
    "relevance": 8,
    "quality": 9,
    "instagram_suitability": 7,
    "problems": [],
    "verdict": "publish",
}
YOUTUBE = {
    "title_options": ["The ruling that changes insolvency", "Founder liability explained", "What the court held"],
    "hook": "A founder is now personally liable. Here is why it matters.",
    "chapters": [
        {"title": "The judgment", "talking_points": ["The court held the founder liable", "The investigation took years"]},
        {"title": "What changes", "talking_points": ["Winding up rules shift"]},
    ],
    "outro": "Watch this space for the final award.",
    "description": "A short explainer on the founder-liability ruling and what it changes.",
    "tags": ["law", "insolvency", "india"],
    "thumbnail_idea": "A closed ledger beside a court seal.",
}


class FakeBriefModel:
    """Stands in for the model gateway in the orchestrator brief stage."""

    def ensure_ready(self):
        return {"base_url": "http://localhost:11434", "version": "smoke", "model": "deepseek-r1:latest"}

    def check_memory(self):
        return 6000.0

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        payload = CONTEXT if "fact extractor" in system else BRIEF
        return ModelResult(payload=payload, raw=json.dumps(payload), thinking="", metrics={}, attempts=1)


class FakeSocialModel:
    """Stands in for the model gateway in the social caption/review/script calls."""

    def ensure_ready(self):
        return {"reachable": True}

    def generate_json(self, prompt, *, system, num_predict, attempts=2, **labels):
        if "quality reviewer" in system:
            payload = REVIEW
        elif "video editor" in system:
            payload = YOUTUBE
        else:
            payload = CAPTION
        return ModelResult(payload=payload, raw=json.dumps(payload), thinking="", metrics={}, attempts=1)


def fake_images(_conn, out_dir, *, count=4, **kwargs):
    """The card engine, stand-in. The smoke box has no browser launch of its own."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for index in range(1, 3):
        path = out_dir / f"{index:02d}.png"
        path.write_bytes(PNG)
        saved.append(
            {
                "name": path.name,
                "path": str(path),
                "index": index,
                "width": 1024,
                "height": 1024,
                "expected": [1024, 1024],
                "template": "square" if index == 1 else "wide",
                "role": "square" if index == 1 else "featured",
                "source": "local-graphics",
            }
        )
    return saved


def fake_scrape(*_args, **_kwargs):
    return {
        "run_id": "smoke-scrape",
        "report_file": "reports/scraper/smoke-scrape.json",
        "report_error": "",
        "sources": [
            {"name": "mint", "domain": "business", "status": "ok", "discovered": 2, "stored": 2, "failures": []},
            {"name": "barandbench", "domain": "law", "status": "ok", "discovered": 2, "stored": 2, "failures": []},
        ],
    }


class Report:
    def __init__(self):
        self.rows: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append((name, bool(ok), detail))
        mark = "PASS" if ok else "FAIL"
        line = f"[{mark}] {name}"
        if detail:
            line += f" — {detail}"
        print(line, flush=True)
        return bool(ok)

    @property
    def failed(self) -> int:
        return sum(1 for _, ok, _ in self.rows if not ok)


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    if not match:
        raise AssertionError("csrf token missing from page")
    return match.group(1)


def flash_from(html: str) -> str:
    """The panel's flash line as plain prose.

    Checks compare what the owner reads, not markup: ``base.html`` renders one
    ``<div class="flash ok|error|warn|info">`` per message, and the first is the newest.
    """
    match = re.search(r'<div class="flash [^"]*">(.*?)</div>', html, re.S)
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(1)).strip()


def write_corpus(settings: Settings) -> None:
    mint = settings.raw_root / "mint"
    mint.mkdir(parents=True)
    (mint / "articles.json").write_text(json.dumps([
        {
            "article_id": "mint1", "source": "mint", "domain": "business",
            "url": "https://x/1", "canonical_url": "https://x/1",
            "title": "US midterm election results: Impact on crude oil prices",
            "author": "Livemint", "published_at": NOW, "summary": "Crude fell below $94.",
            "content": "Brent crude fell below $94 a barrel after the midterm elections. "
                       "Markets weighed an end to the war and its effect on oil supplies. " * 3,
            "fetched_at": NOW,
        },
        {
            "article_id": "mint2", "source": "mint", "domain": "business",
            "url": "https://x/2", "canonical_url": "https://x/2",
            "title": "Can the midterm setback ease gasoline prices as oil markets bet on de-escalation?",
            "author": "Livemint", "published_at": NOW, "summary": "Gasoline may ease.",
            "content": "US motorists could get relief as crude oil declined after the midterm elections. "
                       "The prospect of lower fuel costs follows the party's losses. " * 3,
            "fetched_at": NOW,
        },
    ]), encoding="utf-8")
    bar = settings.raw_root / "barandbench"
    bar.mkdir(parents=True)
    (bar / "articles.json").write_text(json.dumps([
        {
            "article_id": "bar1", "source": "barandbench", "domain": "law",
            "url": "https://x/3", "canonical_url": "https://x/3",
            "title": "Court holds founder liable for fraudulent trading in insolvency proceedings",
            "author": "Bar and Bench", "published_at": NOW, "summary": "Founder personally liable.",
            "content": "The tribunal held the founder personally liable for fraudulent trading during "
                       "the winding up of the company. The bench examined the ledger and the debts. " * 3,
            "fetched_at": NOW,
        },
        {
            "article_id": "bar2", "source": "barandbench", "domain": "law",
            "url": "https://x/4", "canonical_url": "https://x/4",
            "title": "Insolvency ruling pierces the corporate veil against the founder",
            "author": "Bar and Bench", "published_at": NOW, "summary": "Corporate veil pierced.",
            "content": "In a significant insolvency ruling the court pierced the corporate veil and "
                       "found the founder liable for the debts recorded during fraudulent trading. " * 3,
            "fetched_at": NOW,
        },
    ]), encoding="utf-8")


def seed_extra_pending(settings: Settings) -> str:
    """Fallback second brief if clustering produced only one event."""
    repo = Repository(connect(settings.database_file))
    try:
        article = {
            "article_id": "extra1", "source": "barandbench", "domain": "law",
            "url": "https://x/extra", "canonical_url": "https://x/extra",
            "title": "Separate ruling on arbitration", "author": "", "published_at": NOW,
            "summary": "", "cleaned_text": "A separate court ruled on arbitration.",
            "content_hash": "hash-extra", "content_chars": 40,
            "fetched_at": NOW, "ingested_at": NOW, "raw_json": "{}",
        }
        repo.insert_article(article)
        repo.create_event(event_id="evt_extra", domain="law", title="Arbitration", event_date=NOW, now=NOW)
        repo.attach_article(event_id="evt_extra", article=article, similarity=1.0, now=NOW)
        repo.upsert_brief({
            "brief_id": "brf_evt_extra", "event_id": "evt_extra", "model": "deepseek-r1:latest",
            "prompt_version": "v3", "status": "ok", "headline": "Separate ruling on arbitration",
            "lead": "A court ruled on arbitration.", "what_happened": "A hearing concluded.",
            "body": "A court ruled on arbitration.", "why_it_matters": "It clarifies procedure.",
            "key_points": ["Procedure clarified"], "caveats": [], "word_count": 20,
            "source_count": 1, "context": {}, "raw_output": "{}", "error": "",
            "created_at": NOW, "updated_at": NOW,
        })
    finally:
        repo.conn.close()
    return "brf_evt_extra"


def wait_job(app, job_id: str, timeout: float = 30.0):
    jobs = app.extensions["lexbrief"]["jobs"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = jobs.get(job_id)
        if job is not None and not job.running:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


def job_id_from(response) -> str:
    location = response.headers.get("Location", "")
    return location.rstrip("/").rsplit("/", 1)[-1]


SEO_MODULE = None


def run_seo(argv: list[str]) -> tuple[int, str]:
    """Run ``scripts/seo.py`` in this process against the sandbox, and keep what it printed.

    Loading it by path is the point: the check then covers the file the owner's ``seo.cmd``
    actually executes, not a copy of its logic. ``main`` reads ``Settings.from_env()`` when it is
    called, so it picks up this sandbox's database, export and backup roots.
    """
    import importlib.util
    import io
    from contextlib import redirect_stdout

    global SEO_MODULE
    if SEO_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "lexbrief_smoke_seo", PROJECT_ROOT / "scripts" / "seo.py"
        )
        SEO_MODULE = importlib.util.module_from_spec(spec)
        sys.modules["lexbrief_smoke_seo"] = SEO_MODULE
        spec.loader.exec_module(SEO_MODULE)
    captured = io.StringIO()
    with redirect_stdout(captured):
        code = SEO_MODULE.main(argv)
    return code, captured.getvalue()


def run_synthetic(report: Report) -> None:
    print(
        "Pass 1 — an install built from nothing (isolated sandbox; scrape/model/images/Explorer "
        "simulated; local marker deploy)\n",
        flush=True,
    )
    tmp = Path(tempfile.mkdtemp(prefix="lexbrief-smoke-"))
    opened: list[str] = []
    saved = {
        "orch_client": orchestrator.model_client,
        "ai_client": None,
        "images": instagram.generate_images,
        "scrape": orchestrator.scraper_controller.run_selection,
        "startfile": getattr(os, "startfile", None),
    }
    import lexbrief.ai.gateway as gateway_module
    saved["ai_client"] = gateway_module.model_client

    env = {
        "LEXBRIEF_DATA_ROOT": str(tmp),
        "LEXBRIEF_DB_FILE": str(tmp / "smoke.db"),
        "LEXBRIEF_RAW_ROOT": str(tmp / "raw"),
        "LEXBRIEF_REPORTS_ROOT": str(tmp / "reports"),
        "LEXBRIEF_LOGS_ROOT": str(tmp / "logs"),
        "LEXBRIEF_EXPORTS_ROOT": str(tmp / "exports"),
        "LEXBRIEF_SOCIAL_ROOT": str(tmp / "social"),
        "LEXBRIEF_BACKUPS_ROOT": str(tmp / "backups"),
        "LEXBRIEF_ADMIN_ROOT": str(tmp / "admin"),
        "LEXBRIEF_DEPLOY_MODE": "custom",
        "LEXBRIEF_DEPLOY_COMMAND": 'echo deployed {brief_id} > "{exports}\\deploy-marker.txt"',
        "LEXBRIEF_ADMIN_PORT": "8790",
        "LEXBRIEF_FEED_URL": SITE,
        "LEXBRIEF_DESKTOP_NOTIFY": "",
    }
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        settings = Settings.from_env()
        orchestrator.model_client = lambda _settings, **_: FakeBriefModel()
        gateway_module.model_client = lambda _settings, **_: FakeSocialModel()
        instagram.generate_images = fake_images
        orchestrator.scraper_controller.run_selection = fake_scrape
        os.startfile = lambda path: opened.append(str(path))  # type: ignore[attr-defined]

        # 1. Daily run -------------------------------------------------
        write_corpus(settings)
        run_report = orchestrator.run_journalist(
            settings, orchestrator.RunOptions(limit=2, keep_awake=False)
        )
        report.check("journalist run status ok", run_report["status"] == "ok",
                     f"status={run_report['status']} exit={run_report['exit_code']}")
        report.check("run report written", (settings.reports_root / "journalist" / "latest.json").is_file())
        repo = Repository(connect(settings.database_file))
        pending = [row["brief_id"] for row in repo.list_pending(limit=100)]
        unmirrored = int(repo.conn.execute(
            """
            SELECT COUNT(*) FROM briefs b
             WHERE b.status = 'ok' AND NOT EXISTS
                 (SELECT 1 FROM content_items c WHERE c.brief_id = b.brief_id)
            """
        ).fetchone()[0])
        repo.conn.close()
        report.check("run produced a pending brief", len(pending) >= 1, f"pending={pending}")
        report.check(
            "every generated brief mirrored as a content item",
            unmirrored == 0,
            f"{unmirrored} brief(s) have no item",
        )
        if len(pending) < 2:
            pending.append(seed_extra_pending(settings))
            print("       (second brief seeded directly; clustering gave one event)", flush=True)
        brief_a, brief_b = pending[0], pending[1]
        initial_count = len(pending)
        report.check("notification file written", notifications.pending_path(settings).is_file())
        locks = list(settings.logs_root.rglob("*.lock"))
        report.check("journalist lock released after run", not locks, f"locks={[p.name for p in locks]}")

        # 2. Panel login ----------------------------------------------
        auth.create_admin(settings, "smoke-admin", PASSWORD, totp_secret="")
        app = create_app(settings)
        app.testing = True
        client = app.test_client()
        client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
        login_page = client.get("/login")
        login = client.post("/login", data={
            "csrf": csrf_from(login_page.text), "admin_id": "smoke-admin", "password": PASSWORD,
        })
        report.check("panel login", login.status_code == 302)
        token = csrf_from(client.get("/cms").text)

        # 3. Approve A + deploy ---------------------------------------
        approve = client.post(f"/cms/{brief_a}/approve", data={"csrf": token})
        report.check("approve A redirects", approve.status_code == 302)
        repo = Repository(connect(settings.database_file))
        try:
            row_a = repo.get_brief(brief_a)
            report.check("A is published", row_a["publish_status"] == "published")
            item_a = repo.conn.execute(
                "SELECT * FROM content_items WHERE brief_id = ?", (brief_a,)
            ).fetchone()
            report.check(
                "A's item followed it to published",
                item_a is not None and item_a["state"] == "published",
                f"state={item_a['state'] if item_a else 'no item'}",
            )
            states = [
                str(r[0])
                for r in repo.conn.execute(
                    "SELECT to_state FROM content_states WHERE item_id = ?"
                    " ORDER BY rowid",
                    (item_a["item_id"],),
                ).fetchall()
            ] if item_a else []
            report.check(
                "A's history passes through the owner gate",
                "approval" in states and states[-1:] == ["published"],
                " → ".join(states) or "no history",
            )
            report.check(
                "approving wrote no second version of A",
                item_a is not None and int(item_a["current_version"] or 0) == 1,
                f"v{item_a['current_version'] if item_a else '?'}",
            )
        finally:
            repo.conn.close()
        briefs_dir = settings.exports_root / "briefs"
        exported = list(briefs_dir.glob(f"*-{brief_a}.md"))
        report.check("A exported to site", bool(exported), exported[0].name if exported else "missing")
        report.check("index + feed rebuilt", (briefs_dir / "index.md").is_file() and (briefs_dir / "feed.xml").is_file())
        marker = briefs_dir / "deploy-marker.txt"
        report.check("custom deploy ran", marker.is_file() and brief_a in marker.read_text(encoding="utf-8"))
        actions = read_actions(settings, limit=200)
        report.check("approve logged", any(a["action"] == "publish" and a["brief_id"] == brief_a for a in actions))
        note = notifications.pending_path(settings)
        note_text = note.read_text(encoding="utf-8") if note.exists() else ""
        expected = f"Pending briefs: {initial_count - 1}"
        report.check("notification refreshed after approve", expected in note_text,
                     next((ln for ln in note_text.splitlines() if ln.startswith("Pending")), "removed"))

        # 4. Instagram from A -----------------------------------------
        token = csrf_from(client.get("/instagram").text)
        gen = client.post("/instagram/generate", data={"csrf": token, "brief_id": brief_a})
        job = wait_job(app, job_id_from(gen))
        report.check("Instagram job finished", job.status == "ok", job.error or job.result.get("pack_id", ""))
        ig_id = job.result["pack_id"]
        ig_brief, ig_stamp = ig_id.split("/")
        choose = client.post(f"/instagram/{ig_id}/choose", data={"csrf": token, "image": "01.png"})
        report.check("choose image", choose.status_code == 302)
        ready = client.post(f"/instagram/{ig_id}/ready", data={"csrf": token})
        ig_dir = settings.social_root / "instagram" / ig_brief / ig_stamp
        report.check("Instagram ready folder built",
                     ready.status_code == 302 and (ig_dir / "ready" / "caption.txt").is_file()
                     and (ig_dir / "ready" / "post.png").is_file())
        openf = client.post(f"/instagram/{ig_id}/open-folder", data={"csrf": token})
        report.check("Instagram open-folder", openf.status_code == 302 and any(p.endswith("ready") for p in opened))
        posted = client.post(f"/instagram/{ig_id}/posted", data={"csrf": token})
        report.check("mark as posted", posted.status_code == 302 and (ig_dir / "posted.json").is_file())
        actions = read_actions(settings, limit=200)
        report.check("mark-posted logged", any(a["action"] == "instagram_posted" for a in actions))

        # 5. YouTube from A -------------------------------------------
        token = csrf_from(client.get("/youtube").text)
        yt_gen = client.post("/youtube/generate", data={"csrf": token, "brief_id": brief_a, "label": "smoke-a"})
        yt_job = wait_job(app, job_id_from(yt_gen))
        report.check("YouTube job finished", yt_job.status == "ok", yt_job.error or yt_job.result.get("pack_name", ""))
        yt_name = yt_job.result["pack_name"]
        yt_dir = settings.social_root / "youtube" / yt_name
        report.check("YouTube ready folder built",
                     (yt_dir / "ready" / "script.md").is_file() and (yt_dir / "ready" / "titles.txt").is_file())
        yt_ready = client.post(f"/youtube/{yt_name}/ready", data={"csrf": token})
        report.check("YouTube ready rebuild + log", yt_ready.status_code == 302)
        actions = read_actions(settings, limit=200)
        report.check("youtube_ready logged", any(a["action"] == "youtube_ready" for a in actions))

        # 6. The evidence gate, then approve B / reject B ---------------
        #
        # The gate is the newest thing standing in the publish path, so it is proven on a real
        # database here rather than only in unit tests: A cleared an empty ledger (a brief written
        # before the tables existed must not be held hostage by them), an invented case name stops
        # B cold, and B only publishes when the owner writes down that they are overriding.
        token = csrf_from(client.get("/cms").text)
        conn = connect(settings.database_file)
        try:
            row_a_report = conn.execute(
                "SELECT ready_for_approval, reason, cost_inr FROM verification_reports"
                " WHERE brief_id = ? ORDER BY created_at", (brief_a,)
            ).fetchone()
            report.check("A's approval stored its report before the brief changed",
                         row_a_report is not None and int(row_a_report[0]) == 1,
                         "no report row" if row_a_report is None else f"ready={row_a_report[0]}")
            report.check("an empty ledger does not stand between the owner and a publish",
                         row_a_report is not None and "no claim is recorded" in str(row_a_report[1]),
                         str(row_a_report[1] if row_a_report is None else "")[:90])
            report.check("the gate is free",
                         row_a_report is not None and float(row_a_report[2]) == 0.0)
            # Lift the briefs' own extraction context into the ledger, so B is judged against
            # claims the pipeline actually recorded rather than a hand-seeded list.
            seeded = backfill_claims_from_briefs(conn)
            report.check("backfill lifted stored context into the ledger",
                         seeded["claims_created"] >= 1,
                         f"claims={seeded['claims_created']} links={seeded['links_created']}"
                         f" notes={len(seeded['notes'])}")
            report.check("backfill matches the rows the database holds",
                         seeded["totals"]["claims"] == conn.execute(
                             "SELECT COUNT(*) FROM evidence_claims").fetchone()[0])
            conn.execute("UPDATE briefs SET lead = ? WHERE brief_id = ?",
                         (INVENTED_LEAD, brief_b))
            conn.commit()
        finally:
            conn.close()

        refused = client.post(f"/cms/{brief_b}/approve", data={"csrf": token})
        flash = flash_from(client.get(refused.headers["Location"]).text)
        report.check("an invented case name refuses the approval",
                     "Cannot publish: verification blocks this approval" in flash, flash[:150])
        conn = connect(settings.database_file)
        try:
            row_b = conn.execute(
                "SELECT publish_status FROM briefs WHERE brief_id = ?", (brief_b,)
            ).fetchone()
            row_b_report = conn.execute(
                "SELECT verdict, override_for FROM verification_reports WHERE brief_id = ?"
                " ORDER BY created_at DESC", (brief_b,)
            ).fetchone()
        finally:
            conn.close()
        report.check("a refused approval leaves the brief pending",
                     row_b is not None and row_b[0] == "pending",
                     str(tuple(row_b)) if row_b else "no brief row")
        report.check("the blocked report names the fabrication category",
                     row_b_report is not None and row_b_report[0] == "blocked"
                     and row_b_report[1] == "fabrication_risk",
                     str(tuple(row_b_report)) if row_b_report else "no report row")
        report.check("nothing was exported for a brief the gate refused",
                     not list((settings.exports_root / "briefs").glob(f"*-{brief_b}.md")))
        actions = read_actions(settings, limit=300)
        report.check("the refusal is in the action log",
                     any(a["action"] == "publish" and a["status"] == "verification_blocked"
                         and a["brief_id"] == brief_b for a in actions))
        report.check("a refusal is logged once, and not as a breakdown",
                     not [a for a in actions if a["action"] == "publish"
                          and a["status"] == "failed" and a["brief_id"] == brief_b],
                     "the panel must not repeat the gate's own entry as 'failed'")

        overridden = client.post(f"/cms/{brief_b}/approve", data={
            "csrf": token, "override_reason": "checked against the certified copy",
        })
        flash = flash_from(client.get(overridden.headers["Location"]).text)
        report.check("an override reason publishes and says so",
                     "Verification said no (fabrication_risk)" in flash, flash[:150])
        actions = read_actions(settings, limit=300)
        logged = [a for a in actions if a["status"] == "verification_overridden"
                  and a["brief_id"] == brief_b]
        report.check("the override is logged with the reason it was given",
                     bool(logged) and logged[0]["detail"] == "checked against the certified copy",
                     f"{len(logged)} entry(ies) detail={logged[0]['detail']!r}" if logged else "none")

        # ``event_b`` and the item id are read here rather than after the reject:
        # ``content_items.brief_id`` is ON DELETE SET NULL, so once B's brief row goes the only
        # way back to its content item is the id itself.
        repo = Repository(connect(settings.database_file))
        try:
            event_b = str(repo.get_brief(brief_b)["event_id"])
            row_item_b = repo.conn.execute(
                "SELECT item_id FROM content_items WHERE brief_id = ?", (brief_b,)
            ).fetchone()
            item_b_id = str(row_item_b["item_id"]) if row_item_b else ""
        finally:
            repo.conn.close()
        token = csrf_from(client.get("/instagram").text)
        gen_b = client.post("/instagram/generate", data={"csrf": token, "brief_id": brief_b})
        job_b = wait_job(app, job_id_from(gen_b))
        ig_b_id = job_b.result["pack_id"]
        client.post(f"/instagram/{ig_b_id}/choose", data={"csrf": token, "image": "01.png"})
        token = csrf_from(client.get("/youtube").text)
        yt_gen_b = client.post("/youtube/generate", data={"csrf": token, "brief_id": brief_b, "label": "smoke-b"})
        yt_job_b = wait_job(app, job_id_from(yt_gen_b))
        yt_b_name = yt_job_b.result["pack_name"]
        b_export = list((settings.exports_root / "briefs").glob(f"*-{brief_b}.md"))
        report.check("B published with export + packs before reject",
                     bool(b_export) and (settings.social_root / "instagram" / ig_b_id.split("/")[0] / ig_b_id.split("/")[1]).is_dir()
                     and (settings.social_root / "youtube" / yt_b_name).is_dir())

        token = csrf_from(client.get("/cms").text)
        reject = client.post(f"/cms/{brief_b}/reject", data={"csrf": token, "reason": "smoke reject"})
        report.check("reject B redirects", reject.status_code == 302)
        repo = Repository(connect(settings.database_file))
        try:
            report.check("B brief row deleted", repo.get_brief(brief_b) is None)
            retired_b = repo.conn.execute(
                "SELECT state FROM content_items WHERE item_id = ?", (item_b_id,)
            ).fetchone() if item_b_id else None
            report.check(
                "B's content item survived the deletion",
                retired_b is not None,
                f"item={item_b_id or 'never mirrored'}",
            )
            # B was approved and deployed before it was rejected, so the lifecycle will not
            # record it as "the owner said no". It went out. The honest end state is archived,
            # and this is the asymmetry the machine exists to keep: rejecting cannot unsay a
            # publication. (Rejection before approval → rejected, covered in
            # tests/test_content_sync.py.)
            report.check(
                "a published story is archived, never retroactively rejected",
                retired_b is not None and retired_b[0] == "archived",
                f"state={retired_b[0] if retired_b else 'gone'}",
            )
            retire_note = repo.conn.execute(
                "SELECT reason FROM content_states WHERE item_id = ?"
                " ORDER BY rowid DESC LIMIT 1",
                (item_b_id,),
            ).fetchone() if item_b_id else None
            report.check(
                "B's retirement explains itself in the history",
                retire_note is not None and "already been published" in retire_note[0],
                retire_note[0][:70] if retire_note else "no state row",
            )
            report.check(
                "B's versions survived so the record is not a blank",
                bool(item_b_id)
                and int(repo.conn.execute(
                    "SELECT COUNT(*) FROM content_versions WHERE item_id = ?", (item_b_id,)
                ).fetchone()[0]) >= 1,
            )
            report.check(
                "no brief is left without a content item",
                int(repo.conn.execute(
                    """
                    SELECT COUNT(*) FROM briefs b WHERE NOT EXISTS
                        (SELECT 1 FROM content_items c
                          WHERE c.brief_id = b.brief_id OR c.event_id = b.event_id)
                    """
                ).fetchone()[0]) == 0,
            )
            tomb = repo.conn.execute(
                "SELECT status FROM events WHERE event_id=?", (event_b,)
            ).fetchone()
            report.check("B event tombstoned", tomb is not None and tomb[0] == "rejected",
                         tomb[0] if tomb else "event row missing")
        finally:
            repo.conn.close()
        report.check("B export removed", not list((settings.exports_root / "briefs").glob(f"*-{brief_b}.md")))
        report.check("B Instagram pack removed", not (settings.social_root / "instagram" / ig_b_id.split("/")[0]).exists())
        report.check("YouTube pack referencing B removed", not (settings.social_root / "youtube" / yt_b_name).exists())
        report.check("YouTube pack from A survives", (settings.social_root / "youtube" / yt_name / "ready" / "script.md").is_file())
        orphans = [
            str(p) for root in (settings.exports_root, settings.social_root)
            for p in root.rglob("*") if brief_b in p.name
        ]
        report.check("no orphan files for B", not orphans, f"{len(orphans)} orphan(s)")
        # Also inspect content: stale index/feed or manifest references need not
        # contain the rejected brief id in their filenames.
        references = [
            str(p.relative_to(root))
            for root in (settings.exports_root, settings.social_root)
            for p in root.rglob("*")
            if p.is_file() and p.suffix in {".md", ".xml", ".json", ".txt"}
            and p.name != "deploy-marker.txt"
            and brief_b in p.read_text(encoding="utf-8")
        ]
        report.check("no rejected references in exports or social files", not references, str(references))
        report.check("surviving brief remains in index and feed", all(
            brief_a in (briefs_dir / name).read_text(encoding="utf-8")
            for name in ("index.md", "feed.xml")
        ))

        # 6c. SEO in the shipped page -----------------------------------
        #
        # The unit suites prove the metadata bundle is built correctly. Only a full loop proves the
        # seam: that the approve path the owner actually uses writes it, that the canonical URL comes
        # from the configured site rather than a literal, that a reject pulls the page out of the
        # sitemap with it, that ``scripts/seo.py`` runs over the same sandbox the panel used, and
        # that the result passes the module's own audit with nothing left to fix.
        pages = list(briefs_dir.glob(f"*-{brief_a}.md"))
        page_text = pages[0].read_text(encoding="utf-8") if pages else ""
        seo_fields = {
            line.split(":", 1)[0][4:].strip(): line.split(":", 1)[1].strip().strip('"')
            for line in page_text.splitlines()
            if line.startswith("seo_") and ":" in line
        }
        report.check(
            "approved page ships its SEO front matter",
            {"slug", "canonical", "title", "description", "score", "focus_terms"}
            <= set(seo_fields),
            " ".join(sorted(seo_fields)) or "no seo_ lines on the page",
        )
        canonical = f"{SITE}/brief/{quote(pages[0].name)}" if pages else ""
        report.check("the canonical URL is the configured site plus this file",
                     seo_fields.get("canonical") == canonical,
                     f"page={seo_fields.get('canonical', '')!r} expected={canonical!r}")
        blocks = re.findall(
            r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page_text, re.S | re.I
        )
        block = seo_audit.jsonld_from_script(page_text)
        report.check(
            "one readable JSON-LD NewsArticle, describing this page and no other",
            len(blocks) == 1 and block is not None and block.get("@type") == "NewsArticle"
            and block.get("url") == seo_fields.get("canonical"),
            f"{len(blocks)} block(s), "
            + ("unreadable JSON" if block is None else f"url={block.get('url')!r}"),
        )
        # The honesty rule, on a page nobody hand-wrote: this build has no keyword tool, so no part
        # of its output may imply that it knows a volume, a difficulty or a ranking position.
        report.check(
            "the page says what it did not measure",
            seo_fields.get("keyword_data") == "not_connected"
            and seo_fields.get("ranking_data") == "not_connected"
            and seo_fields.get("measured_with") == "local-deterministic",
            f"keyword_data={seo_fields.get('keyword_data')!r}"
            f" ranking_data={seo_fields.get('ranking_data')!r}"
            f" measured_with={seo_fields.get('measured_with')!r}",
        )
        report.check(
            "the score is a score out of 100, not a volume wearing a label",
            re.fullmatch(r"\d{1,3}", seo_fields.get("score", "")) is not None
            and int(seo_fields["score"]) <= 100,
            f"seo_score={seo_fields.get('score')!r}",
        )
        sitemapped = re.findall(
            r"<loc>(.*?)</loc>", (briefs_dir / "sitemap.xml").read_text(encoding="utf-8")
        )
        on_disk = {
            f"{SITE}/brief/{quote(p.name)}"
            for p in briefs_dir.glob("*.md") if not p.name.startswith("index")
        }
        report.check(
            "the sitemap lists every exported page and no deleted one",
            set(sitemapped) == on_disk and brief_b not in "".join(sitemapped),
            f"{len(sitemapped)} loc(s) vs {len(on_disk)} page(s): {sorted(set(sitemapped) ^ on_disk)}",
        )
        repo = Repository(connect(settings.database_file))
        try:
            published = repo.list_published(limit=100000)
        finally:
            repo.conn.close()
        verdict = seo_audit.audit_exports(briefs_dir, base_url=SITE, briefs=published)
        report.check(
            "the shipped export passes the SEO audit with nothing to fix",
            verdict["ok"] and verdict["files_checked"] == len(on_disk),
            f"blockers={verdict['summary']['blockers']}"
            f" files={verdict['files_checked']}"
            f" codes={sorted({f['code'] for f in verdict['findings']})}",
        )
        report.check(
            "a rejection leaves no orphan page and no false alarm behind",
            not [f for f in verdict["findings"] if f["code"] in ORPHAN_CODES],
            str([f["code"] for f in verdict["findings"] if f["code"] in ORPHAN_CODES]),
        )
        built, built_out = run_seo(["build", "--write"])
        ledger = settings.backups_root / "last_backup.txt"
        backups = sorted(p.name for p in settings.backups_root.glob("lexbrief-*.db"))
        report.check(
            "seo build --write stores a record per piece, behind a verified backup",
            built == 0 and bool(backups) and ledger.is_file()
            and ledger.read_text(encoding="utf-8").splitlines()[1:2] == ["before-seo-build"],
            f"exit={built} backups={len(backups)} reason="
            f"{ledger.read_text(encoding='utf-8').splitlines()[1] if ledger.is_file() else 'none'}"
            f" | {built_out.strip().splitlines()[-1] if built_out.strip() else ''}"[:150],
        )
        conn = connect(settings.database_file)
        try:
            stored = [dict(r) for r in conn.execute(
                "SELECT item_id, score, keyword_data, ranking_data, measured_with FROM seo_records"
            ).fetchall()]
            item_a_id = str(conn.execute(
                "SELECT item_id FROM content_items WHERE brief_id = ?", (brief_a,)
            ).fetchone()[0])
        finally:
            conn.close()
        report.check(
            "no stored record claims demand data this build does not have",
            bool(stored) and all(
                r["keyword_data"] == "not_connected" and r["ranking_data"] == "not_connected"
                and r["measured_with"] == "local-deterministic" and 0 <= int(r["score"]) <= 100
                for r in stored
            ),
            f"{len(stored)} record(s): "
            + str(sorted({(r["keyword_data"], r["ranking_data"]) for r in stored})),
        )
        # A published piece has already gone out. Walking it back to ``seo_ready`` would rewrite
        # history to make a command look productive, so the lifecycle refuses and the row is left
        # exactly where it was — which is what the owner needs to be able to trust about ``ready``.
        ready_code, ready_out = run_seo(["ready", "--item", item_a_id, "--reason", "smoke"])
        conn = connect(settings.database_file)
        try:
            state_after = str(conn.execute(
                "SELECT state FROM content_items WHERE item_id = ?", (item_a_id,)
            ).fetchone()[0])
            states_after = [
                str(r[0]) for r in conn.execute(
                    "SELECT to_state FROM content_states WHERE item_id = ? ORDER BY rowid",
                    (item_a_id,),
                ).fetchall()
            ]
        finally:
            conn.close()
        report.check(
            "seo ready refuses to move a published piece and records no state change",
            ready_code == 1 and state_after == "published" and "seo_ready" not in states_after,
            f"exit={ready_code} state={state_after} history={' → '.join(states_after)}"
            f" | {ready_out.strip().splitlines()[0] if ready_out.strip() else ''}"[:170],
        )
        audit_code, audit_out = run_seo(["audit"])
        report.check(
            "seo audit exits clean over the sandbox exports",
            audit_code == 0,
            f"exit={audit_code} | {audit_out.strip().splitlines()[-1] if audit_out.strip() else ''}"[:150],
        )
        actions = read_actions(settings, limit=300)
        report.check("reject logged", any(a["action"] == "reject" and a["brief_id"] == brief_b for a in actions))
        errors = [a for a in actions if a.get("status") in {"failed", "index_failed", "deploy_failed"}]
        report.check("no failed audit actions in happy path", not errors, str(errors))

        # 7. Final cleanliness ----------------------------------------
        note = notifications.pending_path(settings)
        report.check("notification removed when queue empty", not note.exists())
        locks = list(settings.logs_root.rglob("*.lock"))
        report.check("no stale locks after full loop", not locks, f"locks={[str(p) for p in locks]}")
        report.check("run report still present", (settings.reports_root / "journalist" / "latest.json").is_file())

    finally:
        os.environ.update({k: v for k, v in previous.items() if v is not None})
        for key in env:
            if previous[key] is None:
                os.environ.pop(key, None)
        orchestrator.model_client = saved["orch_client"]
        gateway_module.model_client = saved["ai_client"]
        instagram.generate_images = saved["images"]
        orchestrator.scraper_controller.run_selection = saved["scrape"]
        if saved["startfile"] is None:
            try:
                del os.startfile  # type: ignore[attr-defined]
            except AttributeError:
                pass
        else:
            os.startfile = saved["startfile"]  # type: ignore[attr-defined]
        remove_tree(tmp)


# --------------------------------------------------------------------------
# Pass 2 — the same code over a copy of the live install
# --------------------------------------------------------------------------
#
# Pass 1 proves the workflow on rows this script wrote itself, in a database that never existed before the
# command started. That is the right first half and the wrong second one: a synthetic brief is two paragraphs
# long, its event has one article, and nothing in it can collide with a stored decision. So pass 2 copies the
# real ``data\lexbrief.db`` (sqlite's backup API, because a scheduled pass owns that file every two hours and
# a plain file copy would miss whatever sits in the ``-wal``) and runs the Phase 8 flows over the install's own
# rows — the real events, briefs, versions, SEO records, media assets and packs, whatever counts they hold on
# the day the command runs. The pass prints those counts, so nothing below has to claim a number it did not
# measure.
#
# Three rules make that safe enough to run.
#
# * **The live tree is measured twice.** md5 and sha256 of ``data\lexbrief.db`` before and after, plus size,
#   mtime and (for anything under 8 MB) a digest of every file under ``data\``. A single changed byte fails
#   the run. One file is excepted, and named where the rule is applied: ``lexbrief.db-shm`` is sqlite's
#   write-ahead-log *index*, which opening the database rewrites while leaving the ``.db`` bytes alone —
#   those are proven identical by the md5 and sha256 above. A ``-wal`` difference, or any other file that
#   moved, means a scheduled pass wrote the live tree underneath this one, and shows up as a named failure
#   rather than a silent overwrite.
# * **Nothing may reach out.** ``urllib.request.urlopen``, ``http.client.HTTPConnection``,
#   ``subprocess.Popen`` and both model-client factories are replaced by tripwires that raise and are counted,
#   so a regression that quietly starts a Chromium, an upload or an inference shows up as a failure here
#   rather than as a slow afternoon. The card engine is faked the same way pass 1 fakes it, at the
#   ``render.render_svg`` seam — that is what lets a package build on a machine that may be mid-pass.
# * **The sandbox is deleted with its connections closed.** #129's lesson: ``create_app`` takes a long-lived
#   job connection that only ``atexit`` releases, so a naive ``rmtree`` leaves a full copy of the live
#   database behind in the tree. Every connection and every file handle the garbage collector can reach is
#   closed, removal is retried for up to twenty seconds, and a surviving **file** is named and fails the
#   run. What can still survive that is a skeleton of empty directories — another process holds those for
#   minutes after the pass ends, which #105 measured rather than guessed — so the next pass sweeps them
#   before it starts, and says how many files it found in them while doing so.

LIVE_ROOT = PROJECT_ROOT / "data"
LIVE_DB = LIVE_ROOT / "lexbrief.db"
LIVE_MEDIA = LIVE_ROOT / "media"
LIVE_SOCIAL = LIVE_ROOT / "social"
LIVE_LOG = LIVE_ROOT / "logs" / "actions.jsonl"
COPY_PASSWORD = "smoke test copy password"


def digest(path: Path, *, algorithm: str = "md5") -> str:
    hasher = hashlib.md5() if algorithm == "md5" else hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def free_ram_gb() -> float:
    """Physical memory free right now, in gigabytes — printed so the transcript carries the box's state."""
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = Status()
    status.dwLength = ctypes.sizeof(status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.ullAvailPhys / 2**30


def tree_facts(root: Path, *, digest_limit: int = 8 << 20) -> dict[str, tuple]:
    """Every file under ``root`` as ``(bytes, mtime_ns, digest_or_blank)``.

    A whole-tree sha256 of this install's ``data\\`` costs tens of seconds and reads most of the tree,
    because ``data\\backups`` alone is far larger than everything else in it combined. Size plus mtime
    proves a large file was not rewritten by a test — any write moves the mtime — so the digest is spent
    only where it is cheap, and the live database itself gets a full md5 and sha256 separately in
    :func:`guard_snapshot`.
    """
    if not root.is_dir():
        return {}
    facts: dict[str, tuple] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        stat = path.stat()
        try:
            stamp = digest(path, algorithm="sha256") if stat.st_size <= digest_limit else ""
        except OSError as exc:
            stamp = f"unreadable: {type(exc).__name__}"
        facts[str(path.relative_to(root))] = (stat.st_size, stat.st_mtime_ns, stamp)
    return facts


def guard_snapshot() -> dict[str, object]:
    """The live install, as measured before the pass touches anything."""
    return {
        "db_md5": digest(LIVE_DB),
        "db_sha256": digest(LIVE_DB, algorithm="sha256"),
        "db_bytes": LIVE_DB.stat().st_size,
        "tree": tree_facts(LIVE_ROOT),
    }


def png_bytes(width: int, height: int) -> bytes:
    """A real PNG of exactly this size, built with zlib and struct.

    The renderer refuses an image whose measured size is not what the template declared, so a one-pixel
    placeholder fails the check it is supposed to stand in for. This is the same helper
    ``tests/test_creative_studio.py`` uses.
    """
    import struct
    import zlib

    raw = b"".join(b"\x00" + b"\xf0\xf0\xf0" * width for _ in range(height))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def fake_shot(document: str, width: int, height: int, scale: float, timeout_ms: int) -> bytes:
    """The Chromium seam: return PNG bytes at the size the declared ratio asks for."""
    return png_bytes(round(width * (scale or 1.0)), round(height * (scale or 1.0)))


def close_every_connection() -> int:
    import gc
    import sqlite3 as _sqlite3

    closed = 0
    gc.collect()
    for obj in gc.get_objects():
        if isinstance(obj, _sqlite3.Connection):
            try:
                obj.close()
                closed += 1
            except Exception:  # noqa: BLE001 - already closed is the normal case here
                pass
    return closed


def close_sandbox_handles(root: Path) -> int:
    """Close every file this process still holds open under ``root``, and say how many.

    :func:`close_every_connection` covers the database handles, and that is not enough: Windows deletes a
    file's *name* the moment it is unlinked but keeps the file itself alive until the last handle closes,
    so a directory whose file is still open reads as empty and refuses to be removed. That is exactly the
    residue pass 2 was reporting. The sweep is confined to ``root`` on purpose — this script's own stdout,
    its transcript and the live database are none of its business.
    """
    import gc
    import io

    prefix = str(Path(root).absolute()).lower().rstrip("\\/") + os.sep
    closed = 0
    gc.collect()
    for obj in gc.get_objects():
        try:
            name = getattr(obj, "name", None)
            if not isinstance(name, str) or not name.lower().startswith(prefix):
                continue
            if isinstance(obj, io.IOBase) and not obj.closed:
                obj.close()
                closed += 1
        except Exception:  # noqa: BLE001 - an object that will not say, or will not close, is not worth it
            continue
    return closed


def remove_tree(path: Path) -> list[str]:
    """Delete ``path`` through a handle that has not been released yet, and name whatever survived.

    Windows refuses to unlink a file an open handle still names, and this script cannot guarantee every
    handle is gone by the time it cleans up: :func:`lexbrief.admin.panel.create_app` releases its job
    connection at interpreter exit, and a pass that raises leaves the propagating traceback holding the
    frame that opened one. So close what the garbage collector can reach — connections and files inside
    the tree — retry with a growing pause (about twenty seconds worst case), and return the surviving
    names rather than a bare boolean: a residue report that says only "still there" is what #129 had to
    go and debug by hand.

    What the retries cannot beat is a handle held by *another* process. Measured on this machine after a
    pass finished: an empty directory under the sandbox refuses ``os.rmdir`` from a brand-new process with
    ``OSError`` winerror 5 ("Access is denied"), while ``icacls`` on that same directory shows the owner
    holding inherited ``F`` — so it is not the ACL and not this script's handle; some system service still
    has the tree open, and it lets go minutes later. That is why the caller distinguishes a surviving
    **file** (a real copy of the live database, a hard failure) from a surviving **directory** (nothing in
    it, and :func:`sweep_stale_sandboxes` takes it at the start of the next pass).
    """
    close_every_connection()
    close_sandbox_handles(path)
    for attempt in range(12):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return []
        # A handle that opened after the last sweep is the usual reason for this, so sweep again before
        # the next walk rather than only sleeping on it.
        close_every_connection()
        close_sandbox_handles(path)
        # Every file can be gone while the directory outlives them: Windows keeps a deleted file in a
        # delete-pending state until the last handle closes, and a directory cannot be unlinked while it
        # still names one. Clear what can be cleared bottom-up, then wait and go round again.
        for directory in sorted(
            (item for item in path.rglob("*") if item.is_dir()),
            key=lambda item: len(str(item)),
            reverse=True,
        ):
            try:
                directory.rmdir()
            except OSError:
                pass
        try:
            path.rmdir()
        except OSError:
            pass
        time.sleep(0.25 * (attempt + 1))
    try:
        return sorted(str(item.relative_to(path)) for item in path.rglob("*") if item.is_file())
    except OSError as exc:
        return [f"<unreadable: {type(exc).__name__}>"]


#: Prefix of every throwaway tree pass 2 builds in the temp directory.
SANDBOX_PREFIX = "lexbrief-livecopy-"


def sweep_stale_sandboxes() -> tuple[int, int, int]:
    """Clear the trees earlier copy passes could not unlink; return ``(removed, held, files_found)``.

    A pass ends in about a minute while a system handle on its freshly written tree lasts minutes longer,
    so an empty skeleton of the sandbox outlives the run that made it. Nothing in the skeleton is the
    install's data — the files went when the pass removed them — but skeletons must not accumulate, so
    every pass clears its predecessors' before it starts. Only :data:`SANDBOX_PREFIX` trees directly under
    the temp root are touched, and any file found inside one is counted and returned rather than quietly
    ignored, because a stale sandbox that still holds a copy of the live database is a finding worth the
    transcript.
    """
    temp = Path(tempfile.gettempdir())
    removed = held = files = 0
    for stale in sorted(temp.glob(SANDBOX_PREFIX + "*")):
        if not stale.is_dir():
            continue
        try:
            files += sum(1 for item in stale.rglob("*") if item.is_file())
        except OSError:
            files += 1  # unreadable counts as "something is in there", which is the loud direction
        shutil.rmtree(stale, ignore_errors=True)
        if stale.exists():
            held += 1
        else:
            removed += 1
    return removed, held, files


class Tripwires:
    """Replaces every way this codebase can leave the machine, and counts the attempts.

    One exception is made, and it is deliberately narrow. :mod:`lexbrief.privatefile` protects a
    credential file by running ``whoami`` and ``icacls`` on it — a real process, on a real file, that
    cannot put a byte on another machine. The guard is about egress, so those two programs are allowed
    while *every path in their command line must sit inside the sandbox*; anything else — ``curl``,
    ``cmd /c``, a python subprocess, an icacls pointed at the live tree — is counted as a finding and
    refused, and the refused command line is kept so the transcript names it.
    """

    #: The only executables a live-copy pass may start, and only against sandbox paths.
    LOCAL_COMMANDS = ("whoami", "whoami.exe", "icacls", "icacls.exe")

    def __init__(self, sandbox: Path | None = None) -> None:
        self.calls: list[str] = []
        self.allowed: list[str] = []
        self.refused: list[str] = []
        self.saved: dict[str, object] = {}
        self.sandbox = Path(sandbox) if sandbox is not None else None

    def _command_tokens(self, args, kwargs) -> list[str]:
        command = args[0] if args else kwargs.get("args")
        if isinstance(command, (list, tuple)):
            return [str(token) for token in command]
        return str(command or "").split()

    def _guard_popen(self, *args, **kwargs):
        tokens = self._command_tokens(args, kwargs)
        program = Path(tokens[0]).name.lower() if tokens else ""
        paths = [
            token for token in tokens[1:] if not token.startswith(("/", "-")) and ("\\" in token or "/" in token)
        ]
        inside = self.sandbox is not None and all(
            str(Path(token).absolute()).lower().startswith(str(self.sandbox).lower())
            for token in paths
        )
        if program in self.LOCAL_COMMANDS and (not paths or inside):
            self.allowed.append(" ".join(tokens)[:140])
            return self.saved["popen"](*args, **kwargs)
        self.refused.append(" ".join(tokens)[:200])
        self.calls.append("start a process")
        raise AssertionError("the live-copy pass may not start a process")

    def _raiser(self, name: str):
        def trip(*_args, **_kwargs):
            self.calls.append(name)
            raise AssertionError(f"the live-copy pass may not {name}")

        return trip

    def __enter__(self) -> "Tripwires":
        import http.client
        import subprocess
        import urllib.request

        from lexbrief import orchestrator as orch
        from lexbrief.admin import jobs as panel_jobs
        from lexbrief.ai import gateway as gateway_module
        from lexbrief.creative import render as rendering
        from lexbrief.social import instagram as ig

        self.saved = {
            "urlopen": urllib.request.urlopen,
            "httpconn": http.client.HTTPConnection,
            "httpsconn": http.client.HTTPSConnection,
            "popen": subprocess.Popen,
            "orch": orch.model_client,
            "gateway": gateway_module.model_client,
            "images": ig.generate_images,
            "render_svg": rendering.render_svg,
            "render_card": rendering.render_card,
            "startfile": getattr(os, "startfile", None),
        }
        urllib.request.urlopen = self._raiser("open a URL")  # type: ignore[assignment]
        http.client.HTTPConnection = self._raiser("open a socket")  # type: ignore[misc]
        http.client.HTTPSConnection = self._raiser("open a secure socket")  # type: ignore[misc]
        subprocess.Popen = self._guard_popen  # type: ignore[misc]
        orch.model_client = self._raiser("call the brief model")
        gateway_module.model_client = self._raiser("call the social model")
        # ``fake_images`` rather than a raiser: an Instagram pack legitimately needs images, and faking
        # them at the same seam pass 1 fakes them is what lets a real pack build on a machine that may be
        # mid-pass. The browser itself stays unreachable, because ``render.render_svg`` below is faked and
        # ``ig.generate_images`` is the only thing that would have launched one.
        ig.generate_images = fake_images
        rendering.render_svg = self._fake_render
        rendering.render_card = self._fake_render_card
        os.startfile = lambda path: self.calls.append(f"startfile {path}")  # type: ignore[attr-defined]
        # ``panel_jobs`` is imported for the assertion below rather than patched: the panel's job runner
        # reaches the model only through ``gateway.model_client``, which is already a tripwire here, so a
        # queued press that tried inference fails loudly instead of loading a 5 GB model.
        assert panel_jobs.JobManager is not None
        return self

    def __exit__(self, *_exc) -> bool:
        import http.client
        import subprocess
        import urllib.request

        from lexbrief import orchestrator as orch
        from lexbrief.ai import gateway as gateway_module
        from lexbrief.creative import render as rendering
        from lexbrief.social import instagram as ig

        urllib.request.urlopen = self.saved["urlopen"]  # type: ignore[assignment]
        http.client.HTTPConnection = self.saved["httpconn"]  # type: ignore[misc]
        http.client.HTTPSConnection = self.saved["httpsconn"]  # type: ignore[misc]
        subprocess.Popen = self.saved["popen"]  # type: ignore[misc]
        orch.model_client = self.saved["orch"]
        gateway_module.model_client = self.saved["gateway"]
        ig.generate_images = self.saved["images"]
        rendering.render_svg = self.saved["render_svg"]
        rendering.render_card = self.saved["render_card"]
        if self.saved["startfile"] is None:
            try:
                del os.startfile  # type: ignore[attr-defined]
            except AttributeError:
                pass
        else:
            os.startfile = self.saved["startfile"]  # type: ignore[attr-defined]
        return False

    def _fake_render(self, svg, destination, *, width, height, scale=1.0, **_kwargs):
        from lexbrief.creative import render as rendering

        target = Path(destination)
        payload = png_bytes(round(int(width) * (scale or 1.0)), round(int(height) * (scale or 1.0)))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return rendering.RenderResult(
            rendering.STATUS_READY,
            path=str(target),
            bytes=len(payload),
            width=round(int(width) * (scale or 1.0)),
            height=round(int(height) * (scale or 1.0)),
            engine="smoke-injected",
            seconds=0.0,
            detail="rendered by the smoke test's injected card engine",
            attempts=["injected"],
        )

    def _fake_render_card(self, card, destination, **kwargs):
        from lexbrief.creative import render as rendering

        return self._fake_render(
            card.svg,
            destination,
            width=int(card.width),
            height=int(card.height),
            **kwargs,
        )


SNAPSHOT_DIRS = ("media", "social", "exports", "reports", "logs", "raw", "notifications")

#: The row shapes pass 2 drives. Counted out of both the live file and the copy and printed, so the
#: transcript always carries this machine's real numbers instead of a figure copied from a note.
TABLE_SHAPES = (
    "events", "articles", "briefs", "content_items", "content_versions", "seo_records",
    "media_assets", "evidence_claims", "publications", "providers", "jobs", "runs",
)


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in TABLE_SHAPES:
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone():
            out[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return out


def snapshot_live(dest_dir: Path) -> dict[str, object]:
    """A checkpointed copy of the live database, plus the files its rows point at.

    The backup API is used rather than a file copy because a scheduled pass owns ``data\\lexbrief.db``
    every two hours: copying the ``.db`` alone would miss whatever sits in the ``-wal`` and the result
    would be a database from mid-transaction. Side files are deliberately not copied — the snapshot is
    already checkpointed, and a stale ``-wal`` beside it is how a torn read starts.

    ``media_assets.path`` holds absolute paths, so every one under ``data\\`` is rewritten into the copy.
    That re-rooting is what makes the live tree's after-the-fact digests meaningful: a page that serves a
    card serves the sandbox's bytes, not the install's.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    db = dest_dir / "lexbrief.db"
    source = sqlite3.connect(f"file:{LIVE_DB}?mode=ro", uri=True)
    try:
        live_counts = table_counts(source)
        live_mode = str(source.execute("PRAGMA journal_mode").fetchone()[0])
        target = sqlite3.connect(db)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    for name in SNAPSHOT_DIRS:
        origin = LIVE_ROOT / name
        if origin.is_dir():
            shutil.copytree(origin, dest_dir / name, dirs_exist_ok=True)
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT asset_id, path FROM media_assets").fetchall()
        prefix = str(LIVE_ROOT).lower()
        rerooted = 0
        for asset_id, path in rows:
            text = str(path or "")
            if not text.lower().startswith(prefix):
                continue
            try:
                tail = Path(text).relative_to(LIVE_ROOT)
            except ValueError:
                continue
            conn.execute(
                "UPDATE media_assets SET path = ? WHERE asset_id = ?",
                (str(dest_dir / tail), asset_id),
            )
            rerooted += 1
        conn.commit()
        stranded = int(
            conn.execute(
                "SELECT COUNT(*) FROM media_assets WHERE LOWER(path) LIKE ?", (prefix + "%",)
            ).fetchone()[0]
        )
        copy_counts = table_counts(conn)
        check_rows = sorted({str(r[0]) for r in conn.execute("PRAGMA quick_check").fetchall()})
    finally:
        conn.close()
    return {
        "db": db,
        "bytes": db.stat().st_size,
        "live_counts": live_counts,
        "copy_counts": copy_counts,
        "journal_mode": live_mode,
        "media_rows": len(rows),
        "rerooted": rerooted,
        "stranded": stranded,
        "quick_check": ",".join(check_rows),
    }


def _clip(text: str, words: int) -> str:
    """The first ``words`` words of ``text``, which is how an owner shortens a sentence."""
    return " ".join(str(text or "").split()[:words])


def _owner_edit(base: dict) -> dict:
    """The rewrite an editor would actually type: shorter headline, one-sentence lead, tighter body.

    Deliberately dramatic and in the same direction on every piece, because the point of the batch is a
    house style the learner can *measure*, and a two-word nudge on one article is a change of mind rather
    than a style.
    """
    key_points = [str(item) for item in json.loads(base.get("key_points_json") or "[]")][:2]
    caveats = [str(item) for item in json.loads(base.get("caveats_json") or "[]")][:2]
    return {
        "headline": _clip(base.get("headline"), 5) or "Brief",
        "lead": _clip(base.get("lead"), 14).rstrip(" ,") + ".",
        "what_happened": _clip(base.get("what_happened"), 40),
        "body": _clip(base.get("body"), 90),
        "why_it_matters": _clip(base.get("why_it_matters"), 18),
        "key_points_json": key_points,
        "caveats_json": caveats,
    }


def _live_copy_checks(report: Report, sandbox: Path, trip: "Tripwires") -> None:
    """Every Phase 8 surface, driven for real against the copy, with the live tree fenced off."""
    from lexbrief import backup as backup_module
    from lexbrief import restore as restore_module
    from lexbrief.admin.auth import create_admin
    from lexbrief.analytics import learning, reports
    from lexbrief.config import Settings
    from lexbrief.content import feedback, profiles
    from lexbrief.content.items import ContentStore
    from lexbrief.distribute import controls, ship
    from lexbrief.storage.repo import connect

    started = time.time()
    settings = Settings.from_env()

    # 1. The copy, and the shapes it carries -----------------------------
    snap = snapshot_live(sandbox / "data")
    live_counts = dict(snap["live_counts"])
    copy_counts = dict(snap["copy_counts"])
    drift = {k: (v, copy_counts.get(k)) for k, v in live_counts.items() if copy_counts.get(k) != v}
    report.check(
        "live database copied with the backup API and checkpointed",
        int(snap["bytes"]) > 1_000_000 and snap["quick_check"] == "ok",
        f"{int(snap['bytes']):,} bytes, journal_mode={snap['journal_mode']}, "
        f"quick_check={snap['quick_check']}",
    )
    report.check(
        "the copy holds every live row",
        not drift,
        f"drift={drift}" if drift else ", ".join(f"{k}={v}" for k, v in sorted(live_counts.items())),
    )
    report.check(
        "no row in the copy points at the live tree",
        int(snap["stranded"]) == 0 and int(snap["rerooted"]) == int(snap["media_rows"]),
        f"{int(snap['rerooted'])}/{int(snap['media_rows'])} asset path(s) re-rooted, "
        f"{int(snap['stranded'])} left behind",
    )
    print(
        "       live shapes: " + ", ".join(f"{k}={v}" for k, v in sorted(live_counts.items())),
        flush=True,
    )

    # 2. The panel over live data ----------------------------------------
    create_admin(settings, "smoke-owner", COPY_PASSWORD, totp_secret="")
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    login = client.post(
        "/login",
        data={
            "csrf": csrf_from(client.get("/login").text),
            "admin_id": "smoke-owner",
            "password": COPY_PASSWORD,
        },
    )
    report.check("panel signs in over the copy", login.status_code == 302, f"login={login.status_code}")
    token = csrf_from(client.get("/cms").text)

    cx = connect(settings.database_file)

    def count(table: str, where: str = "", *args: object) -> int:
        sql = f"SELECT COUNT(*) FROM {table}"
        if where:
            sql += f" WHERE {where}"
        return int(cx.execute(sql, args).fetchone()[0])

    published = [
        dict(row)
        for row in cx.execute(
            "SELECT item_id, brief_id FROM content_items WHERE state = 'published' ORDER BY updated_at"
        ).fetchall()
    ]
    ship_brief = str(published[0]["brief_id"]) if published else ""
    job_row = cx.execute("SELECT job_id FROM jobs ORDER BY created_at DESC LIMIT 1").fetchone()
    ig_brief = ig_stamp = ""
    ig_root = Path(settings.social_root) / "instagram"
    if ig_root.is_dir():
        for folder in sorted(p for p in ig_root.iterdir() if p.is_dir()):
            inner = sorted(p for p in folder.iterdir() if p.is_dir())
            if inner:
                ig_brief, ig_stamp = folder.name, inner[0].name
                break
    yt_pack = ""
    yt_root = Path(settings.social_root) / "youtube"
    if yt_root.is_dir():
        packs = sorted(p for p in yt_root.iterdir() if p.is_dir())
        yt_pack = packs[0].name if packs else ""

    screens = [
        "/", "/cms", "/instagram", "/youtube", "/distribute", "/studio", "/studio/evidence",
        "/studio/seo", "/studio/media", "/studio/video", "/studio/analytics", "/providers",
        "/policy", "/log",
    ]
    if ship_brief:
        screens.append(f"/cms/{ship_brief}/report.md")
    if ig_brief and ig_stamp:
        screens.append(f"/instagram/{ig_brief}/{ig_stamp}")
    if yt_pack:
        screens += [f"/youtube/{yt_pack}", f"/youtube/{yt_pack}/download"]
    if job_row:
        screens.append(f"/jobs/{job_row[0]}")
    slowest = ("", 0.0)
    bad: list[str] = []
    for url in screens:
        began = time.time()
        got = client.get(url)
        took = time.time() - began
        if took > slowest[1]:
            slowest = (url, took)
        if got.status_code != 200:
            bad.append(f"{url}={got.status_code}")
    report.check(
        f"every screen renders over live data ({len(screens)} screens)",
        not bad,
        f"slowest {slowest[0] or '-'} {slowest[1]:.2f}s, bad={bad[:6] or 'none'}",
    )
    report.check(
        "reading the panel reached nothing",
        not trip.calls,
        f"tripwire calls={trip.calls[:4] or 'none'}",
    )

    # 3. The owner's rewrite, and what the learner may say about it ------
    versions_before = count("content_versions")
    feedback_before = count("editorial_feedback")
    pairs_before = len(feedback.measured_versions(cx)["pairs"])
    dry = learning.propose(cx, actor="smoke-owner", apply=False)
    report.check(
        "a dry run of the learner writes neither diffs nor memory",
        not dry["written"]
        and count("editorial_feedback") == feedback_before
        and learning.diffs(cx, batch_id=dry["batch"], limit=learning.ALL_ROWS) == [],
        f"batch={dry['batch']} proposals={len(dry['proposals'])} held={len(dry['held'])} "
        f"pairs={pairs_before}",
    )
    report.check(
        "the learner explains an empty batch in the evidence's own voice",
        bool(dry["proposals"]) or bool(str(dry["empty_reason"]).strip()),
        (str(dry["empty_reason"]) or f"{len(dry['proposals'])} proposed from {pairs_before} pair(s)")[:180],
    )

    picks = [
        dict(row)
        for row in cx.execute(
            "SELECT item_id, state, current_version FROM content_items"
            " WHERE state = 'drafting' AND COALESCE(locked, 0) = 0 ORDER BY created_at LIMIT 6"
        ).fetchall()
    ]
    store = ContentStore(cx)
    rewrote: list[tuple[str, int]] = []
    states_before = {row["item_id"]: row["state"] for row in picks}
    for row in picks:
        base = dict(
            cx.execute(
                "SELECT * FROM content_versions WHERE item_id = ? AND version = ?",
                (row["item_id"], row["current_version"]),
            ).fetchone()
        )
        version = store.add_version(row["item_id"], author="owner", **_owner_edit(base))
        rewrote.append((row["item_id"], version))
    report.check(
        "six owner rewrites land on six real pieces",
        len(rewrote) == 6 and len({item for item, _ in rewrote}) == 6,
        str(rewrote),
    )
    placeholders = ",".join("?" * len(picks))
    states_after = {
        str(row["item_id"]): str(row["state"])
        for row in cx.execute(
            f"SELECT item_id, state FROM content_items WHERE item_id IN ({placeholders})",
            tuple(states_before),
        ).fetchall()
    }
    report.check(
        "an owner rewrite appends a version and moves no state",
        count("content_versions") == versions_before + len(rewrote) and states_after == states_before,
        f"versions {versions_before} -> {count('content_versions')}, states read back "
        f"{sorted(set(states_after.values())) or 'none'}",
    )
    pairs = feedback.measured_versions(cx)
    pieces = len({str(pair["item_id"]) for pair in pairs["pairs"]})
    report.check(
        "the rewrites read back as owner-over-agent pairs",
        len(pairs["pairs"]) >= 6 and pieces >= 2,
        f"pairs={len(pairs['pairs'])} pieces={pieces} owner_versions={pairs['owner_versions']} "
        f"unpaired={len(pairs['unpaired'])}",
    )
    batch = learning.propose(cx, actor="smoke-owner", minimum_n=5, apply=True)
    held_note = ", ".join(
        "{}:{}".format(entry.get("field"), entry.get("status")) for entry in batch["held"]
    )
    report.check(
        "six rewrites across six pieces open the minimum-n gate",
        len(batch["proposals"]) >= 1 and batch["written"] == len(batch["proposals"]),
        "proposed={} held=({})".format(
            [entry.get("field") for entry in batch["proposals"]], held_note
        )[:200],
    )
    report.check(
        "every field that did not propose says why",
        all(str(entry.get("reason") or "").strip() for entry in batch["held"]),
        f"{len(batch['held'])} held/no_change/conflict entry(ies)",
    )
    stored = learning.diffs(cx, batch_id=batch["batch"], limit=learning.ALL_ROWS)
    report.check(
        "the ledger reads back exactly the batch it wrote",
        len(stored) == len(batch["proposals"])
        and all(row["status"] == "proposed" for row in stored),
        f"{len(stored)} row(s) for batch {batch['batch']}",
    )
    if not stored:
        report.check(
            "the panel decides a real diff",
            False,
            "the batch wrote no proposal row, so there was nothing for the approve press to decide: "
            f"held=({', '.join(str(entry.get('status')) for entry in batch['held'])})",
        )
    else:
        target_row = stored[0]
        field = str(target_row["field"])
        band = list(target_row["to"] or [])
        refused_actor = ""
        try:
            learning.decide(cx, str(target_row["proposal_id"]), "approve", actor="learning-agent")
        except learning.LearningError as exc:
            refused_actor = str(exc)
        report.check(
            "the automation cannot decide its own diff",
            bool(refused_actor)
            and str(cx.execute(
                "SELECT status FROM profile_proposals WHERE proposal_id = ?",
                (target_row["proposal_id"],),
            ).fetchone()[0]) == "proposed",
            (refused_actor or "the module accepted an automation actor")[:170],
        )

        was = list(profiles.voice(cx)["fields"].get(field) or [])
        approve = client.post(
            "/studio/analytics/approve",
            data={"csrf": token, "proposal": target_row["proposal_id"], "reason": "smoke pass 2"},
        )
        approved = dict(
            cx.execute(
                "SELECT * FROM profile_proposals WHERE proposal_id = ?", (target_row["proposal_id"],)
            ).fetchone()
        )
        now = list(profiles.voice(cx)["fields"].get(field) or [])
        report.check(
            "the panel's approve makes the house profile say it",
            approve.status_code == 302
            and approved["status"] == "approved"
            and approved["actor"] == "smoke-owner"
            and now == band,
            f"{field} {was} -> {now}, diff asked for {band}",
        )
        reverse = client.post(
            "/studio/analytics/reverse",
            data={"csrf": token, "proposal": target_row["proposal_id"], "reason": "smoke pass 2 unwind"},
        )
        back = list(profiles.voice(cx)["fields"].get(field) or [])
        reversed_row = dict(
            cx.execute(
                "SELECT status FROM profile_proposals WHERE proposal_id = ?",
                (target_row["proposal_id"],),
            ).fetchone()
        )
        report.check(
            "the panel's reverse puts the old band back",
            reverse.status_code == 302 and back == was and str(reversed_row["status"]) == "reversed",
            f"{field} {band} -> {back} (the profile held {was} before)",
        )
        report.check(
            "deciding a diff never touches an article",
            count("content_versions") == versions_before + len(rewrote)
            and count("content_items") == live_counts.get("content_items", 0),
            f"versions={count('content_versions')} items={count('content_items')}",
        )

    # 4. Reports over the analytics tables as they really are -----------
    observations = count("analytics_observations")
    plan = reports.generate(cx, settings, kind="weekly", dry_run=True)
    body = dict(plan["report"])
    sections = dict(body.get("sections") or {})
    shown = sum(len(list((sec or {}).get("entries") or [])) for sec in sections.values())
    withheld = sum(len(list((sec or {}).get("withheld") or [])) for sec in sections.values())
    report.check(
        "a report over no observations shows nothing and writes nothing",
        plan["written"] is False
        and not Path(str(plan["path"])).exists()
        and (observations > 0 or shown == 0)
        and bool(str(body.get("headline") or "").strip()),
        f"observations={observations} sections={len(sections)} shown={shown} withheld={withheld}",
    )
    filed = reports.generate(cx, settings, kind="weekly", actor="smoke-owner")
    target_path = Path(str(filed["path"]))
    report.check(
        "the filed report lands in the sandbox, never the live tree",
        filed["written"] is True
        and target_path.is_file()
        and str(target_path).lower().startswith(str(sandbox).lower()),
        f"{target_path.name} {target_path.stat().st_size if target_path.is_file() else 0} bytes",
    )
    rows_once = count("analytics_reports")
    reports.record(cx, dict(filed["report"]), path=str(target_path), actor="smoke-owner")
    report.check(
        "recording the same window twice files one row",
        rows_once == 1 and count("analytics_reports") == 1,
        f"{count('analytics_reports')} row(s) after two records",
    )

    # 5. Distribution: the pause, the packages, the held sends ----------
    pause = client.post(
        "/distribute/pause",
        data={"csrf": token, "platform": "", "reason": "smoke pass 2 holds every channel"},
    )
    held_state = controls.state(cx)
    report.check(
        "the master pause holds every channel on live shapes",
        pause.status_code == 302
        and held_state["paused"]
        and len(held_state["blocked_platforms"]) == len(held_state["platforms"]),
        f"blocked={held_state['blocked_platforms']}",
    )
    def social_files() -> list[Path]:
        root = Path(settings.social_root)
        return [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else []

    social_before = len(social_files())
    if not ship_brief:
        report.check(
            "packages still build while the master pause holds",
            False,
            "the copy holds no brief whose item reached 'published', so there was nothing to package",
        )
        report.check(
            "a paused run records a held row per channel instead of reaching out",
            False,
            "skipped with no published brief in the copy",
        )
    else:
        packages_press = client.post(
            "/distribute/packages",
            data={
                "csrf": token,
                "brief_id": ship_brief,
                "platform": ["linkedin", "instagram"],
                "deck": "on",
            },
        )
        pack_job = wait_job(app, job_id_from(packages_press), timeout=240.0)
        after = social_files()
        pack_summary = str(dict(pack_job.result or {}).get("summary") or pack_job.error or "")
        report.check(
            "packages still build while the master pause holds",
            pack_job.status == "ok"
            and len(after) > social_before
            and all(str(p).lower().startswith(str(sandbox).lower()) for p in after),
            f"{pack_summary[:150]} — {len(after)} file(s) under the sandbox social root, was {social_before}",
        )
        publications_before = count("publications")
        ship_press = client.post(
            "/distribute/ship",
            data={
                "csrf": token,
                "brief_id": ship_brief,
                "platform": ["website", "instagram", "linkedin", "youtube", "rss"],
                "deck": "on",
            },
        )
        ship_job = wait_job(app, job_id_from(ship_press), timeout=240.0)
        held_rows = [
            dict(row)
            for row in cx.execute(
                "SELECT platform, state, error FROM publications WHERE brief_id = ?", (ship_brief,)
            ).fetchall()
        ]
        ship_summary = str(dict(ship_job.result or {}).get("summary") or ship_job.error or "")
        report.check(
            "a paused run records a held row per channel instead of reaching out",
            ship_job.status in {"ok", "partial"}
            and count("publications") > publications_before
            and all(str(row["state"]) not in {"published", "posted"} for row in held_rows),
            f"{ship_summary[:150]} — {[(row['platform'], row['state']) for row in held_rows][:6]}",
        )
        report.check(
            "the whole distribution run stayed on this machine",
            not trip.calls,
            f"tripwire calls={trip.calls[:4] or 'none'}",
        )
    resume = client.post(
        "/distribute/resume",
        data={"csrf": token, "platform": "", "reason": "smoke pass 2 releases"},
    )
    clear = controls.state(cx)
    decided = (
        {
            name: ship.decide(cx, settings, platform=name, brief_id=ship_brief, automatic=False)
            for name in ("website", "instagram")
        }
        if ship_brief
        else {}
    )
    report.check(
        "resuming clears the hold and a decision then names a reason that is not the pause",
        resume.status_code == 302
        and not clear["paused"]
        and bool(decided)
        and all(not answer["paused"] for answer in decided.values()),
        "; ".join(
            f"{name}: ready={answer['ready']} kind={answer['kind']} "
            f"{str(answer['why'])[:70]}" for name, answer in decided.items()
        )[:240] or "no brief to decide about",
    )

    # 6. SEO and the media library, over the install's own rows ---------
    build_code, build_out = run_seo(["build", "--write"])
    seo_items = count("seo_records")
    report.check(
        f"the SEO sweep runs over {seo_items} stored records",
        build_code == 0 and seo_items >= 1,
        f"exit={build_code} | {build_out.strip().splitlines()[-1] if build_out.strip() else ''}"[:160],
    )
    audit_code, audit_out = run_seo(["audit"])
    report.check(
        "the export tree and the database agree on the live copy",
        audit_code == 0,
        f"exit={audit_code} | {audit_out.strip().splitlines()[-1] if audit_out.strip() else ''}"[:160],
    )
    seo_item = str(picks[0]["item_id"]) if picks else str(published[0]["item_id"] if published else "")
    ready_press = client.post(
        "/studio/seo/ready", data={"csrf": token, "item": seo_item, "reason": "smoke pass 2"}
    )
    ready_state = cx.execute(
        "SELECT state FROM content_items WHERE item_id = ?", (seo_item,)
    ).fetchone()
    report.check(
        "the SEO ready press moves the piece or refuses with a reason",
        ready_press.status_code == 302 and ready_state is not None,
        f"{seo_item} is now {str(ready_state[0]) if ready_state else 'gone'} | "
        f"{flash_from(client.get('/studio/seo').text)[:130]}",
    )
    asset = dict(
        cx.execute(
            "SELECT asset_id, item_id, role, path, status FROM media_assets"
            " WHERE status = 'ready' ORDER BY created_at LIMIT 1"
        ).fetchone()
    ) if count("media_assets", "status = 'ready'") else {}
    if asset:
        # Every live asset in this role group is already chosen, so the press would prove nothing against
        # a copy that agrees with itself. Clearing the group in the sandbox is the damage this pass is
        # allowed to do, and the press has to put the choice back.
        cx.execute(
            "UPDATE media_assets SET selected = 0 WHERE item_id = ? AND COALESCE(role, '') = ?",
            (asset["item_id"], str(asset.get("role") or "")),
        )
        cx.commit()
    select_press = client.post(
        "/studio/media/select",
        data={"csrf": token, "asset": asset.get("asset_id", ""), "reason": "smoke pass 2",
              "item": asset.get("item_id", "")},
    ) if asset else None
    group = [
        dict(row)
        for row in cx.execute(
            "SELECT asset_id, selected, detail_json FROM media_assets"
            " WHERE item_id = ? AND COALESCE(role, '') = ?",
            (asset["item_id"], str(asset.get("role") or "")),
        ).fetchall()
    ] if asset else []
    picked = next((row for row in group if row["asset_id"] == asset.get("asset_id")), {})
    why = json.loads(picked.get("detail_json") or "{}") if picked else {}
    report.check(
        "the media select press marks the chosen card and clears the ones it replaces",
        bool(asset)
        and select_press.status_code == 302
        and int(picked.get("selected") or 0) == 1
        and str(why.get("selection_reason") or "") == "smoke pass 2"
        and sum(1 for row in group if int(row["selected"] or 0) == 1) == 1,
        f"{asset.get('asset_id', '(no ready asset)')} in role {asset.get('role') or '-'}: "
        f"{len(group)} asset(s) in the group, chosen now "
        f"{[row['asset_id'] for row in group if int(row['selected'] or 0) == 1]}",
    )
    served = client.get(f"/studio/media/file/{asset.get('asset_id')}") if asset else None
    on_disk = Path(str(asset.get("path"))) if asset else None
    report.check(
        "the panel serves the card out of the sandbox",
        served is not None
        and served.status_code == 200
        and on_disk is not None
        and on_disk.is_file()
        and served.data == on_disk.read_bytes()
        and str(on_disk).lower().startswith(str(sandbox).lower()),
        f"{served.status_code if served else 'not fetched'}, {len(served.data) if served else 0} bytes from "
        f"{on_disk.name if on_disk else '-'}",
    )
    verify_press = client.post("/studio/media/verify", data={"csrf": token, "item": str(asset.get("item_id") or "")})
    report.check(
        "the media recheck press runs over real files",
        verify_press.status_code == 302,
        flash_from(client.get("/studio/media").text)[:150],
    )

    # 7. Recovery: copy, drill, damage, restore -------------------------
    ensure = client.post("/restore/ensure", data={"csrf": token, "page": "dashboard"})
    copies = sorted(Path(settings.backups_root).glob("*.db"))
    report.check(
        "the ensure press writes a copy that opens",
        ensure.status_code == 302 and bool(copies) and copies[-1].stat().st_size > 1_000_000,
        f"{len(copies)} copy(ies), newest {copies[-1].name if copies else '-'}",
    )
    drill = client.post("/restore/drill", data={"csrf": token, "page": "dashboard"})
    drilled = Path(settings.backups_root) / "last_drill.txt"
    report.check(
        "the drill press proves the restore path on the live shapes",
        drill.status_code == 302 and drilled.is_file(),
        (drilled.read_text(encoding="utf-8").strip().splitlines() or ["no record"])[-1][:160]
        if drilled.is_file()
        else "no drill record written",
    )
    # A plain restore takes the *newest rotating* copy as its source, and nothing above this line had
    # written one since the SEO sweep. Taking a copy here is what makes the recovery check below a fact
    # about the restore rather than about ordering: this copy post-dates every write the pass made and
    # pre-dates the damage, so the deleted rows can only come back if the restore really ran.
    rotating = backup_module.backup_database(settings, reason="smoke pass 2 before the damage")
    seo_before = count("seo_records")
    cx.execute(
        "DELETE FROM seo_records WHERE item_id IN"
        " (SELECT item_id FROM seo_records ORDER BY item_id LIMIT 3)"
    )
    cx.commit()
    report.check(
        "the copy is deliberately damaged",
        count("seo_records") == seo_before - 3,
        f"seo_records {seo_before} -> {count('seo_records')}, restore source {Path(rotating).name}",
    )
    cx.close()
    # Windows will not let sqlite replace a database file that another handle names, so the restore needs
    # every connection gone first — including the one ``create_app`` keeps open for its job store. That is
    # the reason the page check below boots a *second* app instead of reusing ``client``: the sweep makes
    # the first one unusable, and "the panel comes up over a file that was just overwritten" is the claim
    # worth making here anyway.
    close_every_connection()
    outcome = restore_module.restore(settings, apply=True, reason="smoke pass 2 restore")
    cx = connect(settings.database_file)
    recovered = int(cx.execute("SELECT COUNT(*) FROM seo_records").fetchone()[0])
    reboot = create_app(settings)
    reboot.testing = True
    fresh = reboot.test_client()
    fresh.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    fresh.post(
        "/login",
        data={
            "csrf": csrf_from(fresh.get("/login").text),
            "admin_id": "smoke-owner",
            "password": COPY_PASSWORD,
        },
        follow_redirects=True,
    )
    seo_page = fresh.get("/studio/seo")
    report.check(
        "the restore brings the damaged rows back and a panel boots over the restored file",
        bool(outcome.get("ok"))
        and recovered == seo_before
        and str(cx.execute("PRAGMA quick_check").fetchone()[0]) == "ok"
        and seo_page.status_code == 200,
        f"action={outcome.get('action')} ok={outcome.get('ok')} "
        f"{str(outcome.get('note') or outcome.get('reason') or '')[:120]} — seo_records back to {recovered}, "
        f"/studio/seo over the restored file: {seo_page.status_code}",
    )
    print(f"       live copy took {time.time() - started:.1f}s", flush=True)
    cx.close()


def run_live_copy(report: Report) -> None:
    """Pass 2: the same code over a copy of the live install, with the live tree fenced off."""
    print(
        "\nPass 2 — a copy of the live install (live tree measured before and after; "
        "network, process and model seams armed)\n",
        flush=True,
    )
    if not LIVE_DB.is_file():
        report.check(
            "live database present for the copy pass",
            False,
            f"{LIVE_DB} is not a file, so pass 2 has nothing to copy",
        )
        return

    # Trees earlier passes could not unlink are cleared before this one adds another, so the temp
    # directory cannot accumulate a sandbox per run.
    swept, still_held, stale_files = sweep_stale_sandboxes()
    report.check(
        "an earlier copy pass left no file of the install in the temp tree",
        stale_files == 0,
        f"{swept} predecessor tree(s) removed, {still_held} still held open by a process outside this "
        f"one, {stale_files} file(s) found in them",
    )

    sandbox = Path(tempfile.mkdtemp(prefix=SANDBOX_PREFIX))
    data_root = sandbox / "data"
    env = {
        "LEXBRIEF_DATA_ROOT": str(data_root),
        "LEXBRIEF_DB_FILE": str(data_root / "lexbrief.db"),
        "LEXBRIEF_RAW_ROOT": str(data_root / "raw"),
        "LEXBRIEF_REPORTS_ROOT": str(data_root / "reports"),
        "LEXBRIEF_LOGS_ROOT": str(data_root / "logs"),
        "LEXBRIEF_EXPORTS_ROOT": str(data_root / "exports"),
        "LEXBRIEF_SOCIAL_ROOT": str(data_root / "social"),
        "LEXBRIEF_MEDIA_ROOT": str(data_root / "media"),
        "LEXBRIEF_BACKUPS_ROOT": str(data_root / "backups"),
        "LEXBRIEF_ADMIN_ROOT": str(data_root / "admin"),
        # ``none`` rather than pass 1's marker command: the deploy seam is exercised there, and a
        # subprocess here would be a process the tripwire counts as a finding.
        "LEXBRIEF_DEPLOY_MODE": "none",
        "LEXBRIEF_ADMIN_PORT": "8791",
        "LEXBRIEF_FEED_URL": SITE,
        "LEXBRIEF_DESKTOP_NOTIFY": "",
    }
    previous = {key: os.environ.get(key) for key in env}
    began = time.time()
    guard = guard_snapshot()
    print(
        f"       live before: {int(guard['db_bytes']):,} byte database, {len(guard['tree'])} file(s) "
        f"under data\\, measured in {time.time() - began:.1f}s, {free_ram_gb():.2f} GB RAM free",
        flush=True,
    )
    trip = Tripwires(sandbox)
    try:
        os.environ.update(env)
        with trip:
            _live_copy_checks(report, sandbox, trip)
    except sqlite3.Error as exc:
        report.check(
            "the live database could be read for the copy pass",
            False,
            f"{type(exc).__name__}: {exc}. Either a scheduled pass owns the WAL right now — run this once "
            "the idle window opens — or the pass reached for a connection it had already closed.",
        )
    except Exception as exc:  # noqa: BLE001 - a pass that dies must still say where, and still clean up
        import traceback

        tail = traceback.format_exc().strip().splitlines()[-2:]
        report.check(
            "the live copy pass ran to the end",
            False,
            f"{type(exc).__name__}: {exc} | {' / '.join(tail)}"[:400],
        )
    finally:
        os.environ.update({key: value for key, value in previous.items() if value is not None})
        for key in env:
            if previous[key] is None:
                os.environ.pop(key, None)
        closed = close_every_connection()
        after = guard_snapshot()
        print(
            f"       live after: {int(after['db_bytes']):,} byte database, {len(after['tree'])} file(s) "
            f"under data\\, {free_ram_gb():.2f} GB RAM free",
            flush=True,
        )
        changed = {
            key: (guard["tree"].get(key), value)
            for key, value in after["tree"].items()
            if guard["tree"].get(key) != value
        }
        gone = sorted(set(guard["tree"]) - set(after["tree"]))
        # One file in the live tree is allowed to differ, and it is allowed for a reason that has nothing
        # to do with this pass. ``lexbrief.db-shm`` is sqlite's write-ahead-log *index* — a table of page
        # ranges that sqlite spills to disk and rebuilds when a connection opens. Reading the database to
        # take the before-snapshot rewrites it even through a ``mode=ro`` connection, while the database
        # itself is untouched, which the check immediately above proves by md5 and sha256. Everything else
        # stays a failure: a ``-wal`` difference means an uncommitted transaction was written or
        # checkpointed under the pass, and any other moved file means something wrote the live tree.
        sidecar = "lexbrief.db-shm"
        moved = sorted(key for key in changed if key != sidecar)
        report.check(
            "the live database is byte-identical afterwards",
            guard["db_md5"] == after["db_md5"] and guard["db_sha256"] == after["db_sha256"],
            f"{guard['db_bytes']:,} bytes md5={guard['db_md5'][:16]}... vs "
            f"{after['db_bytes']:,} md5={after['db_md5'][:16]}...",
        )
        report.check(
            "no file under data\\ changed while the copy pass ran",
            not moved and not gone,
            f"changed={moved[:4] or 'none'} removed={gone[:4] or 'none'} "
            f"({len(after['tree'])} files measured; {sidecar} "
            f"{'rewritten by the read-only snapshot' if sidecar in changed else 'unchanged'} "
            "and excluded as a WAL index, not content)",
        )
        report.check(
            "nothing reached a network, a process, a browser or the model",
            not trip.calls,
            f"tripwire calls={trip.calls[:4] or 'none'}",
        )
        # A live handle is the only thing that can keep this tree on the disk past the end of the pass,
        # and the pass does not own every handle it opens — so removal retries, and a residue is named.
        closed += close_every_connection()
        residue = remove_tree(sandbox)
        if residue:
            outcome = f"still holds {len(residue)} file(s) of the live database: {residue[:6]}"
            if len(residue) > 6:
                outcome += f" (+{len(residue) - 6} more)"
        elif sandbox.exists():
            import threading

            outcome = (
                "holds no file; its empty directories are held by a handle outside this process "
                f"(threads alive here: {[t.name for t in threading.enumerate()]}), so the next pass 2 "
                "sweeps them"
            )
        else:
            outcome = "removed"
        report.check(
            "no copy of the live database survives the sandbox",
            not residue,
            f"{closed} sqlite connection(s) closed, file handles swept, removal retried to ~20 s; "
            f"{sandbox} {outcome}",
        )


def run() -> int:
    report = Report()
    run_synthetic(report)
    run_live_copy(report)
    total = len(report.rows)
    failed = report.failed
    print(f"\n{total - failed}/{total} checks passed, {failed} failed.", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run())
