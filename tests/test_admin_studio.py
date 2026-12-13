"""The Studio pages: five views over four studios, the dashboard's restore card, #69b–#69f's presses.

Four rules hold this surface together, and each is tested below rather than assumed:

1. *A page load writes nothing of its own.* The evidence page reads back a stored verdict instead of
   recomputing one, because a verdict written by a GET would make the audit trail a lie. The test
   counts every row of every table before and after, so "read-only" is a measured claim with no
   permitted exception -- which is only true since #122 took the one real write out of the read path
   (``publish_controls``, which the shared header used to seed to its defaults on a GET). #69b added
   presses to two of these pages and #69c five more, and the sweep still has no exception: the rule was
   that a page load stays clean, not that the page stays button-free.
2. *An empty or failing reading is named, not hidden.* These pages are the screen an owner reads
   before deciding, so a block that could not be read prints its own error instead of a blank, and
   an unmeasurable age prints ``unknown`` rather than a green zero.
3. *The media route takes a key, not a path.* A row in ``media_assets`` says where a file is, and
   the library's two rules -- inside ``media_root``, an image suffix -- decide whether it can be
   shown. A row that points at the database must never serve the database.
4. *A press borrows its authority, never invents one.* The move card offers what
   :func:`lexbrief.content.lifecycle.allowed_next` returns and the refusal comes from the module; the
   claim form offers what ``CLAIM_STATUSES`` holds and the blank-reason refusal is the ledger's own
   sentence. So each test below checks the *state of the row* after a press, not the wording on the
   screen -- a page that printed the wrong word while writing the right state would be a cosmetic bug,
   and a page that printed the right word while writing the wrong state would be the real one.

:func:`test_the_next_column_is_the_button_for_the_stage_it_names` and its neighbours are #69d's three
presses, which differ from those eight in one way that changes the tests: ``run`` is queued. So its
assertions are read off the job -- its ``result``, the row its worker wrote, the copy its worker took --
and one of them runs with every route shut to prove the refusal happens *before* a job exists.

#69e's three presses answer the learner's queue, and they differ in the opposite way: the command already
refuses a made-up diff id and a machine's actor name *before* it copies, so this page is neither cheaper
nor more permissive than ``scripts\\analytics.cmd approve``. The tests therefore assert the parity rather
than a saving -- a refused reversal still spends a copy, because :func:`lexbrief.backup.backup_database`
runs before :func:`lexbrief.analytics.learning.decide_many` gets the row -- and they are the only presses
on these pages that check the *live voice* as well as the ledger, since an approval is the one decision on
this panel that changes what the next brief is asked for.

#69f's two presses sit on the recovery card of both the hub and the morning screen, and they invert #69e's
rule instead of repeating it: :func:`lexbrief.restore.rehearse` writes no row and
:func:`lexbrief.backup.backup_if_stale` *is* the copy, so neither press takes a backup of the thing it is
about to make, and neither is queued -- a drill measured 0.94 s on this install's database, 1.16 s with a
296,672-byte ``-wal`` beside the live file. What those tests therefore hold is the *absence*: no row moves,
no rotation slot is spent, the drill's record survives a refusal that could not write one, and the card
reads back exactly what the press wrote. Widening :data:`STUDIO_PAGES` to ``/providers`` and ``/policy`` is
part of the same change -- the hub now links both, so the four sweeps below cover them too.
"""

from __future__ import annotations

import json
import os
import re
import struct
import time
import zlib
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from lexbrief.actionlog import read_actions
from lexbrief.admin import auth
from lexbrief.admin import panel as panel_module
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.analytics import learning
from lexbrief.backup import backup_database
from lexbrief.config import Settings
from lexbrief.content import lifecycle
from lexbrief.content import profiles
from lexbrief.content.items import ContentStore
from lexbrief.creative import library as media_library
from lexbrief.creative import render as media_render
from lexbrief.distribute import controls as publish_controls
from lexbrief.evidence import report as evidence_report
from lexbrief.evidence.ledger import OWNER_PREFIX, CLAIM_STATUSES, EvidenceLedger
from lexbrief.seo import studio as seo_studio
from lexbrief.storage.repo import Repository, connect
from lexbrief.video import frames as video_frames
from lexbrief.video import storyboard as video_storyboard
from lexbrief.video import studio as video_studio
from lexbrief.video import tools as video_tools

NOW = "2026-12-11T09:00:00+00:00"
PASSWORD = "correct horse battery"

#: Every page the hub links, in the order it lists them: the six studio views, plus the two engine
#: screens #69f wired into the hub and the navigation. The sweeps below iterate the whole tuple rather
#: than the studio six, because what they promise -- a session, a 200, no write, no inline style, no
#: unrunnable command -- is a promise about the pages an owner reaches from this hub, and #124 built
#: ``/providers`` and ``/policy`` as exactly that.
STUDIO_PAGES = (
    "/studio",
    "/studio/evidence",
    "/studio/seo",
    "/studio/media",
    "/studio/video",
    "/studio/analytics",
    "/providers",
    "/policy",
)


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
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, password: str = PASSWORD) -> None:
    page = client.get("/login")
    assert page.status_code == 200
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": password},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _png(size: int = 6) -> bytes:
    """A real PNG, written here so the media route has bytes to serve and bytes can be checked.

    The assertion that matters is about the response, not about a row: a placeholder would pass a
    status-code check and fail the one that counts.
    """

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    rows = b"".join(b"\x00" + bytes((198, 40, 120)) * size for _ in range(size))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def _article(article_id: str, url: str, title: str, body: str) -> dict:
    return {
        "article_id": article_id,
        "source": "example",
        "domain": "courts",
        "url": url,
        "canonical_url": url,
        "title": title,
        "author": "",
        "published_at": "2026-12-11T08:00:00+00:00",
        "summary": "",
        "cleaned_text": body,
        "content_hash": f"hash-{article_id}",
        "content_chars": len(body),
        "fetched_at": NOW,
        "ingested_at": NOW,
        "raw_json": "{}",
    }


BODY_A = (
    "NEW DELHI: A bench of the Delhi High Court on Tuesday, in Rural Machinery Ltd v. Kiran "
    "Steels Pvt Ltd (2024) 3 SCR 456, read Section 37 of the Arbitration Act, 1996 and ordered "
    "a refund of 8.7 per cent, saying: “The creditor cannot be made to wait.” The order is at "
    "https://example.test/orders/rural-machinery."
)
BODY_B = (
    "MUMBAI: A two-judge bench reserved the winding-up appeal in Kiran Steels Ltd to a larger "
    "bench, listing it for hearing after the Section 37 question is settled."
)


def _seed_studio(settings: Settings) -> dict[str, str]:
    """Two events with a stored article and brief each, then the rows the five studios read.

    Everything is written through the platforms' own APIs, so the pages are tested against rows the
    system really produces rather than hand-made ones that could flatter a template. The last two
    media rows are deliberate: one points outside the media root, one whose file is gone.
    """
    repo = Repository(connect(settings.database_file))
    conn = repo.conn
    ids: dict[str, str] = {}
    try:
        for tag, url, title, body in (
            (
                "a",
                "https://example.test/orders/rural-machinery",
                "High Court orders a refund in the Rural Machinery case",
                BODY_A,
            ),
            (
                "b",
                "https://example.test/winding-up",
                "Bench reserves the winding-up appeal",
                BODY_B,
            ),
        ):
            record = _article(f"art_{tag}", url, title, body)
            repo.insert_article(record)
            repo.create_event(
                event_id=f"evt_{tag}",
                domain="courts",
                title=title,
                event_date="2026-12-11",
                now=NOW,
            )
            repo.attach_article(
                event_id=f"evt_{tag}", article=record, similarity=1.0, now=NOW
            )
            repo.upsert_brief(
                {
                    "brief_id": f"brf_evt_{tag}",
                    "event_id": f"evt_{tag}",
                    "model": "deepseek-r1:latest",
                    "prompt_version": "v3",
                    "status": "ok",
                    "headline": title,
                    "lead": body[:90],
                    "what_happened": body[90:180],
                    "body": f"{body}\n\n{'The registry lists no appeal against the order.' if tag == 'a' else 'No date has been fixed for the larger bench.'}",
                    "why_it_matters": "It decides how a refund is paid in a winding-up.",
                    "key_points": ["Refund ordered", "Section 37 read"],
                    "caveats": [],
                    "word_count": 40,
                    "source_count": 1,
                    "context": {},
                    "raw_output": "{}",
                    "error": "",
                    "created_at": NOW,
                    "updated_at": NOW,
                }
            )

        store = ContentStore(conn)
        first = store.create(
            kind="brief",
            domain="courts",
            title="High Court orders a refund in the Rural Machinery case",
            event_id="evt_a",
            brief_id="brf_evt_a",
            state="drafting",
            created_at=NOW,
        )
        second = store.create(
            kind="brief",
            domain="courts",
            title="Bench reserves the winding-up appeal",
            event_id="evt_b",
            brief_id="brf_evt_b",
            state="drafting",
            created_at=NOW,
        )
        ids["first"] = str(first["item_id"])
        ids["second"] = str(second["item_id"])
        store.add_version(
            ids["first"],
            author="agent",
            model="deepseek-r1:latest",
            prompt_version="v3",
            headline="High Court orders a refund",
            body=(
                "A bench ordered a refund of 8.7 per cent in Rural Machinery Ltd v. Kiran Steels.\n\n"
                "The court read Section 37 of the Arbitration Act, 1996 before ordering it."
            ),
            reason="seeded for the studio pages",
        )
        store.add_version(
            ids["second"],
            author="agent",
            model="deepseek-r1:latest",
            prompt_version="v3",
            headline="Bench reserves the winding-up appeal",
            body="A two-judge bench reserved the appeal to a larger bench.",
            reason="seeded for the studio pages",
        )

        ledger = EvidenceLedger(conn, now=NOW)
        claim = str(
            ledger.add_claim(
                item_id=ids["first"],
                text="The bench ordered a refund of 8.7 per cent.",
                kind="factual",
            )["claim_id"]
        )
        citation = str(
            ledger.add_citation(
                "https://example.test/orders/rural-machinery",
                title="Order in Rural Machinery Ltd v. Kiran Steels",
                source="example",
                domain="courts",
                article_id="art_a",
                quote="The creditor cannot be made to wait.",
            )["citation_id"]
        )
        ledger.link(claim_id=claim, citation_id=citation)
        ledger.add_claim(
            item_id=ids["first"],
            text="The appeal is likely to be heard after the monsoon break.",
            kind="analysis",
        )
        ledger.add_claim(
            item_id=ids["first"],
            text="It is not yet clear whether either side will appeal.",
            kind="uncertain",
        )
        ledger.recompute(item_id=ids["first"])

        report = evidence_report.build_report(conn, item_id=ids["first"], ledger=ledger)
        ids["report"] = str(evidence_report.store_report(conn, report)["report_id"])

        #: The panel only reads SEO records back, so the seed has to store them the way the CLI does:
        #: build, then hand the record to the writer.
        for item in (ids["first"], ids["second"]):
            seo_studio.store(
                conn,
                seo_studio.build_for_item(
                    conn, item, base_url="https://lexbrief.test", now=NOW
                ),
                now=NOW,
            )

        directory = media_library.item_directory(ids["first"], settings)
        directory.mkdir(parents=True, exist_ok=True)
        card = directory / "seeded-card.png"
        card.write_bytes(_png())
        ids["asset"] = str(
            media_library.register_asset(
                conn,
                card,
                item_id=ids["first"],
                role="featured",
                provider="local-graphics",
                asset_id="ast_seeded_card",
                settings=settings,
                now=NOW,
            )["asset_id"]
        )
        media_library.register_asset(
            conn,
            settings.database_file,
            item_id=ids["first"],
            role="other",
            provider="local",
            asset_id="ast_outside_root",
            allow_missing=True,
            settings=settings,
            now=NOW,
        )
        media_library.register_asset(
            conn,
            directory / "gone.png",
            item_id=ids["first"],
            role="story",
            provider="local",
            asset_id="ast_missing_file",
            status="unavailable",
            error="the render did not finish",
            allow_missing=True,
            settings=settings,
            now=NOW,
        )
        conn.commit()
    finally:
        conn.close()
    return ids


def _table_counts(settings: Settings) -> dict[str, int]:
    """Row counts for every table in the database -- the only fair test of "this page reads"."""
    conn = connect(settings.database_file)
    try:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }
    finally:
        conn.close()


def _ready(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    return settings, _client(settings)


# -- access, emptiness, and the read-only promise --------------------------------


def test_studio_pages_need_a_session(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    for path in STUDIO_PAGES:
        response = client.get(path)
        assert response.status_code == 302, f"{path} answered without a session"
        assert "/login" in response.headers.get("Location", "")


def test_studio_pages_render_on_a_database_with_nothing_recorded(monkeypatch, tmp_path):
    """Every page answers 200 and names its own emptiness.

    This is the state a fresh install is in, and the state in which a page that raised, or rendered
    a silent zero, would mislead most.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    for path in STUDIO_PAGES:
        page = client.get(path)
        assert page.status_code == 200, f"{path}: {page.status_code}"
        assert "Traceback" not in page.text
    assert "No content items yet" in client.get("/studio").text
    assert "No content items, so no ledger rows" in client.get("/studio/evidence").text
    assert "Nothing scored yet" in client.get("/studio/seo").text
    assert "No assets in the library yet" in client.get("/studio/media").text
    assert "No video projects stored" in client.get("/studio/video").text
    analytics = client.get("/studio/analytics").text
    assert "No observations stored" in analytics
    assert "No source has been checked" in analytics
    assert "No report has been filed" in analytics


def test_the_hub_links_to_every_studio_and_they_are_reachable(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    ids = _seed_studio(settings)
    hub = client.get("/studio").text
    for path in STUDIO_PAGES:
        assert f'href="{path}"' in hub, f"the hub does not link {path}"
        assert client.get(path).status_code == 200
    # The strip still counts states rather than listing pieces, but #69b put a move picker on the
    # same hub, so the item id now appears on the page -- below the strip, in its own card.
    assert "No content items yet" not in hub
    assert "Drafting" in hub, "the strip should name the state the seeded pieces are in"
    assert "<strong>2</strong>" in hub, "the strip should count the seeded pieces"
    assert ids["first"] in hub, "the move card has to name the piece it can move"


def test_reading_every_studio_page_changes_no_row_anywhere(monkeypatch, tmp_path):
    """Five studios' worth of screens, zero writes of their own.

    Counting every table -- not only the five the pages read -- is what makes the claim worth
    printing: a page that stored a verdict, an SEO record or a probe file shows up here.

    This test used to allow one exception, and the exception was not a studio's doing. Every panel
    route puts the distribution summary in its header, and :func:`lexbrief.distribute.controls.state`
    seeded a default row per platform (plus the master) the first time it was asked -- an INSERT and
    a COMMIT inside a function documented as reading, which turned ``publish_controls`` from 0 to 6 on
    the first page load of a fresh database. The test pinned that rather than looking away from it,
    and named it as an exception in the hub's own sentence. #122 removed the write: ``state`` now
    describes an absent row from the defaults it would have inserted, so the table stays at zero
    until a person pauses or opts in, and the sweep has no permitted table left.

    The second sweep is what proves the studio pages add no writes of their own: if any of them
    stored as it read, the counts would move the second time even though the first sweep is clean.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    assert before["content_items"] == 2, "the seed did not land"
    assert before["verification_reports"] == 1
    assert before.get("publish_controls", 0) == 0, "the seed should not touch the publish controls"

    paths = list(STUDIO_PAGES) + [
        # ``?move=`` is the hub's move card. It reads the lifecycle and the state history, and a
        # query argument that renders a form is exactly the kind of thing that used to be able to
        # write, so it belongs in this sweep rather than only in the press tests below.
        f"/studio?move={ids['first']}",
        f"/studio?move={ids['second']}",
        "/studio?move=itm_never_written",
        f"/studio/evidence?item={ids['first']}",
        f"/studio/evidence?item={ids['second']}",
        f"/studio/seo?item={ids['first']}",
        f"/studio/media?item={ids['first']}",
        f"/studio/media/file/{ids['asset']}",
    ]
    for path in paths:
        assert client.get(path).status_code == 200, path
    first_sweep = _table_counts(settings)
    changed = {
        table: (before[table], count)
        for table, count in first_sweep.items()
        if count != before.get(table, 0)
    }
    assert not changed, f"a studio page wrote {changed}"
    assert first_sweep.get("publish_controls", 0) == 0, (
        "the panel header seeded the publish controls on a read: controls.state() has to describe"
        " an absent row from its defaults instead of inserting one (#122)"
    )
    # Not seeding is only correct if an absent row still *reads* as the default it replaced, so the
    # same call the header makes is asked again here, on a fresh connection, and has to answer for
    # every channel -- and leave the table exactly as empty as it found it.
    conn = connect(settings.database_file)
    try:
        values = publish_controls.state(conn)
    finally:
        conn.close()
    assert values["paused"] is False
    assert set(values["platforms"]) == set(publish_controls.PLATFORMS)
    assert not values["blocked_platforms"] and not values["automatic_platforms"]
    assert "every channel may send" in values["summary"]
    assert _table_counts(settings).get("publish_controls", 0) == 0, "asking again wrote a row"

    for path in paths:
        assert client.get(path).status_code == 200, path
    assert _table_counts(settings) == first_sweep, "a second read changed a row"


# -- evidence -------------------------------------------------------------------


def test_the_evidence_page_shows_the_stored_verdict_instead_of_a_new_one(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    listing = client.get("/studio/evidence").text
    assert "Pieces with claims" in listing
    assert "High Court orders a refund in the Rural Machinery case" in listing

    page = client.get(f"/studio/evidence?item={ids['first']}").text
    assert "Stored verdict" in page
    assert ids["report"] in page, "the page must name the report row it read back"
    assert "Claims that need standing behind" in page
    assert "Citations these claims point at" in page
    assert "8.7 per cent" in page
    assert "example.test/orders/rural-machinery" in page
    # A piece with no report says so, in the words that explain how one gets made.
    assert "No verification report stored" in client.get(
        f"/studio/evidence?item={ids['second']}"
    ).text


def test_an_unknown_piece_on_the_evidence_page_is_answered_not_an_error(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    page = client.get("/studio/evidence?item=itm_never_written")
    assert page.status_code == 200
    assert "itm_never_written" in page.text


# -- seo ------------------------------------------------------------------------


def test_the_seo_page_reports_scores_and_names_the_services_it_cannot_measure(
    monkeypatch, tmp_path
):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    listing = client.get("/studio/seo").text
    assert "Records" in listing
    assert "Lowest scores" in listing
    assert "Duplicate slugs" in listing
    assert "Near-duplicate pieces" in listing

    record = client.get(f"/studio/seo?item={ids['first']}").text
    assert "not_connected" in record, "the demand and rank columns must say they are not connected"
    assert "Findings" in record
    assert ids["first"] in record, "a stored record must name the piece it was read for"
    assert "score" in record
    # A page load must not build a record, and the page says so where a record is missing: that is
    # the branch an owner sees before the CLI has ever been run for this piece.
    missing = client.get("/studio/seo?item=itm_never_scored").text
    assert "has no stored SEO record" in missing
    assert "never a page load" in missing
    assert "seo.cmd show --item itm_never_scored --write" in missing
    assert client.get("/studio/seo?item=itm_nope").status_code == 200


# -- media ----------------------------------------------------------------------


def test_the_media_file_route_serves_the_image_a_key_names(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    served = client.get(f"/studio/media/file/{ids['asset']}")
    assert served.status_code == 200
    assert served.mimetype == "image/png"
    assert served.data[:8] == b"\x89PNG\r\n\x1a\n"
    page = client.get(f"/studio/media?item={ids['first']}")
    assert f'src="/studio/media/file/{ids["asset"]}"' in page.text


def test_the_media_file_route_refuses_rows_and_keys_it_should_not_serve(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    for probe in (
        "/studio/media/file/ast_outside_root",  # a row that points at the database itself
        "/studio/media/file/ast_missing_file",  # a row whose file was never written
        "/studio/media/file/ast_not_a_row",
        "/studio/media/file/not-an-id!",
        "/studio/media/file/..%2F..%2F..%2Ftest.db",
        "/studio/media/file/%2e%2e%2fmedia",
        f"/studio/media/file/{ids['asset']}%2F..%2F..%2Ftest.db",
    ):
        page = client.get(probe)
        assert page.status_code == 404, f"{probe} answered {page.status_code}"
        assert b"SQLite format 3" not in page.data


def test_the_media_folder_button_needs_csrf_and_opens_the_folder_the_library_owns(
    monkeypatch, tmp_path
):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(str(path)))
    token = _token(client.get(f"/studio/media?item={ids['first']}").text)

    refused = client.post("/studio/media/open-folder", data={"item": ids["first"]})
    assert refused.status_code == 400, "the control accepted a POST with no token"
    assert opened == []

    allowed = client.post(
        "/studio/media/open-folder", data={"csrf": token, "item": ids["first"]}
    )
    assert allowed.status_code == 302
    assert opened == [str(media_library.item_directory(ids["first"], settings))]
    assert "Opened" in allowed.headers.get("Location", "")
    rows = [
        row for row in read_actions(settings, limit=50)
        if row["action"] == "studio" and row.get("item_id") == ids["first"]
    ]
    assert rows and rows[0]["status"] == "opened", rows[:3]
    assert Path(rows[0]["detail"]).resolve() == Path(
        str(media_library.item_directory(ids["first"], settings))
    ).resolve(), rows[0]["detail"]

    empty = client.post("/studio/media/open-folder", data={"csrf": token, "item": ""})
    assert empty.status_code == 302
    assert "No%20piece%20named" in empty.headers.get("Location", "")
    assert len(opened) == 1, "a POST naming no piece still reached Explorer"

    # A piece with no folder yet, which is what a fresh row looks like before anything has been drawn for
    # it. The record used to be written before the path was examined, so this press was logged as a window
    # that never appeared; #69g moved the line inside ``open_folder``, which knows the difference.
    ghost = client.post(
        "/studio/media/open-folder", data={"csrf": token, "item": "itm_never_written"}
    )
    message, level = _flash(ghost)
    assert level == "error" and "Folder not found" in message, message
    assert len(opened) == 1, "a press on a folder that does not exist reached Explorer"
    held = [
        row for row in read_actions(settings, limit=50)
        if row["action"] == "studio" and row.get("item_id") == "itm_never_written"
    ]
    assert len(held) == 1 and held[0]["status"] == "open-refused", held


# -- video ----------------------------------------------------------------------


def _fake_capabilities() -> dict:
    """One probe report in the shape :func:`lexbrief.video.tools.capabilities` really returns.

    ``tools`` is not only tools: the same dict carries ``routes``, ``missing``, ``registry`` and
    several scalars. Reading every key as a tool made the page raise, so the shape is pinned here --
    ``list_entry`` is the non-mapping value that produced the crash.
    """
    return {
        "kind": "status",
        "count": 1,
        "made_at": NOW,
        "cost_inr": 0.0,
        "routes": {"storyboard": True, "draw": True, "captions": True, "narrate": False},
        "projects": [
            {
                "project_id": "vid_1",
                "item_id": "itm_a",
                "title": "Reserved appeal",
                "template": "stack",
                "aspect": "9:16",
                "scene_count": 3,
                "frames_ready": 2,
                "frames_on_disk": 2,
                "scene_seconds": 18.0,
                "status": "storyboarded",
                "render_state": "not_rendered",
                "output_path": "",
                "error": "",
                #: The stage the sentence belongs to, from the same branch -- see
                #: :func:`lexbrief.video.studio._next_action`. This row is mid-pipeline: three scenes, two
                #: drawn, so the page must build a frames press rather than print the command as text.
                "next": "video.py frames --project vid_1 --apply",
                "next_stage": "frames",
            }
        ],
        "tools": {
            "ffmpeg": {
                "tool": "ffmpeg",
                "provider_id": "ffmpeg",
                "available": False,
                "reason": "ffmpeg is not on PATH on this machine",
                "path": "",
                "version": "",
                "encoders": [],
                "encoder": "",
                "hardware_encoder": False,
                "software_encoder": "libx264",
                "ffprobe": False,
                "evidence": ["PATH walked: no ffmpeg.exe"],
                "setup_hint": "Install a static build; this platform never downloads one.",
                "cost_inr": 0.0,
                "checked_at": NOW,
            },
            "piper": {
                "tool": "piper",
                "provider_id": "piper",
                "available": False,
                "reason": "piper is not on PATH on this machine",
                "path": "",
                "version": "",
                "voices": [],
                "voice_dir": "C:\\voices",
                "evidence": [],
                "setup_hint": "Put a Piper build on PATH and drop its voices beside it.",
                "cost_inr": 0.0,
                "checked_at": NOW,
            },
            "whisper": {
                "tool": "whisper-cpp",
                "provider_id": "whisper-cpp",
                "available": False,
                "reason": "whisper-cli is not on PATH on this machine",
                "path": "",
                "models": [],
                "model_dir": "C:\\models",
                "evidence": [],
                "setup_hint": "A whisper.cpp build plus a ggml model.",
                "cost_inr": 0.0,
                "checked_at": NOW,
            },
            "graphics": {
                "engine": "chromium-headless",
                "renderer": "local",
                "available": True,
                "playwright": True,
                "browser_exe": "C:\\ms-playwright\\chrome.exe",
                "reason": "",
                "detail": "found",
                "free_mb": 3000.0,
                "min_free_mb": 1500,
                "cost_inr": 0.0,
                "checked_at": NOW,
            },
            "routes": {"storyboard": True, "narrate": False},
            "missing": [
                {
                    "tool": "piper",
                    "route": "narrate",
                    "reason": "piper is not on PATH on this machine",
                    "setup_hint": "Put a Piper build on PATH and drop its voices beside it.",
                }
            ],
            "can_render": False,
            "encoder": "",
            "hardware_encode": False,
            "installed_by_this_platform": False,
            "checked_at": NOW,
            "cost_inr": 0.0,
            "registry": {
                "ffmpeg": {
                    "provider_id": "ffmpeg",
                    "label": "FFmpeg",
                    "state": "unchecked",
                    "licence": "GPL-3.0",
                    "quota_documented": False,
                    "manual_only": False,
                    "declared_source": "catalogue",
                    "checked_at": NOW,
                }
            },
            "list_entry": ["not", "a", "tool"],
        },
    }


def test_the_video_page_reads_tools_routes_and_the_probe_reasons(monkeypatch, tmp_path):
    from lexbrief.admin import panel

    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    monkeypatch.setattr(
        panel.video_studio,
        "status",
        lambda *args, **kwargs: _fake_capabilities(),
    )
    text = client.get("/studio/video").text
    assert "ffmpeg" in text and "whisper-cpp" in text
    assert "not on PATH" in text, "the probe's own reason belongs on the page"
    assert "Put a Piper build on PATH" in text, "a shut route carries its measured install hint"
    assert "needs a tool this machine has not found" not in text, "a route fell back to guessing"
    assert "registry says" in text and "GPL-3.0" in text
    assert "Reserved appeal" in text, "the stored project should be listed"
    assert "list_entry" not in text, "a non-tool key was rendered as a tool"
    assert "installs nothing" in text
    assert "storyboard" in text and "narrate" in text


def test_the_video_page_survives_a_probe_that_raises(monkeypatch, tmp_path):
    from lexbrief.admin import panel

    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)

    def explode(*args, **kwargs):
        raise RuntimeError("PATH walk refused")

    monkeypatch.setattr(panel.video_studio, "status", explode)
    page = client.get("/studio/video")
    assert page.status_code == 200
    assert "RuntimeError: PATH walk refused" in page.text


# -- analytics ------------------------------------------------------------------


def test_the_analytics_page_shows_what_a_fresh_install_actually_has(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    text = client.get("/studio/analytics").text
    assert "not_connected" in text, "Search Console must say it is not connected"
    assert "No observations stored" in text
    assert "No report has been filed" in text
    # The learner is the block that waits for the owner: it must name what it is waiting for.
    assert "approved" in text or "edited" in text


# -- failures are named ---------------------------------------------------------


def test_a_studio_reading_that_fails_is_printed_instead_of_blanking_the_page(
    monkeypatch, tmp_path
):
    from lexbrief.admin import panel

    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)

    def explode(*args, **kwargs):
        raise ValueError("summary refused")

    monkeypatch.setattr(panel.media_library, "summary", explode)
    page = client.get("/studio/media")
    assert page.status_code == 200
    assert "media summary" in page.text
    assert "ValueError: summary refused" in page.text


def test_a_studio_reading_that_fails_does_not_take_the_hub_down_with_it(
    monkeypatch, tmp_path
):
    from lexbrief.admin import panel

    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)

    def explode(*args, **kwargs):
        raise ValueError("ledger unreadable")

    monkeypatch.setattr(panel.EvidenceLedger, "counts", explode)
    page = client.get("/studio")
    assert page.status_code == 200
    assert "evidence ledger" in page.text
    assert "ValueError: ledger unreadable" in page.text
    # The other cards still render, because one broken reading is not a reason to lose the screen.
    assert "Video" in page.text


def test_no_studio_page_relies_on_an_inline_style_attribute(monkeypatch, tmp_path):
    """The panel's CSP is ``style-src 'self'``: an inline ``style=`` would silently do nothing."""
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    for path in list(STUDIO_PAGES) + [
        f"/studio/evidence?item={ids['first']}",
        f"/studio/seo?item={ids['first']}",
        f"/studio/media?item={ids['first']}",
    ]:
        html = client.get(path).text
        assert not re.search(r'\sstyle="', html), f"{path} asked for an inline style"


def _script_parsers() -> dict[str, tuple[dict[str, set[str]], set[str]]]:
    """``{script: ({verb: {flags}}, flags on the top-level parser)}``, read out of its own source.

    ``scripts\\x.cmd`` runs ``scripts\\x.py``, and a few of those put their parser in
    ``lexbrief/x_cli.py`` instead (analytics, restore), so both files are unioned. A verb's flags are
    the ``add_argument`` calls between its ``add_parser`` and the next one -- cut short at the next
    top-level ``def``, so a helper written after the last subcommand is not mistaken for it -- plus
    whatever the helpers that block calls add, since ``_target(parser)`` is how ``seo show`` gets its
    ``--item``. This is a structural read of the checkout, not a subprocess: no command runs and
    nothing is written.
    """
    root = Path(__file__).resolve().parents[1]
    add_parser = re.compile(r'add_parser\(\s*"([a-z][a-z-]*)"')
    add_argument = re.compile(r'add_argument\(\s*"(-{1,2}[a-z][a-z-]*)"')
    helper_def = re.compile(
        r"^def\s+(\w+)\((?:[^()]*)\)\s*(?:->.*?)?:",
        re.M | re.S,  # a signature that wraps over lines, as video's _project_args does
    )
    table: dict[str, tuple[dict[str, set[str]], set[str]]] = {}

    for wrapper in sorted((root / "scripts").glob("*.py")):
        per_verb: dict[str, set[str]] = {}
        top: set[str] = set()
        for source in (wrapper, root / "lexbrief" / f"{wrapper.stem}_cli.py"):
            if not source.exists():
                continue
            text = source.read_text(encoding="utf-8")
            helpers: dict[str, set[str]] = {}
            definitions = list(helper_def.finditer(text))
            for index, definition in enumerate(definitions):
                start = definition.end()
                end = definitions[index + 1].start() if index + 1 < len(definitions) else len(text)
                flags = set(add_argument.findall(text[start:end]))
                if flags:
                    helpers[definition.group(1)] = flags
            starts = [d.start() for d in definitions]
            hits = list(add_parser.finditer(text))
            for index, hit in enumerate(hits):
                block_start = hit.end()
                ends = [h.start() for h in hits[index + 1:]]
                ends += [d for d in starts if d > block_start]
                block = text[block_start : min(ends) if ends else len(text)]
                flags = set(add_argument.findall(block))
                flags |= {
                    flag
                    for name, helper_flags in helpers.items()
                    if re.search(rf"\b{name}\(", block)
                    for flag in helper_flags
                }
                per_verb.setdefault(hit.group(1), set()).update(flags)
            # Options written before the first subcommand sit on the top-level parser itself, so
            # argparse accepts them whatever the verb.
            top.update(add_argument.findall(text[: hits[0].start()] if hits else text))
        table[wrapper.stem] = (per_verb, top)
    return table


#: ``scripts\seo.cmd show`` -- the shape every page uses when it points at a write it will not do.
COMMAND = re.compile(r"scripts\\([a-z]+)\.cmd\s+([a-z][a-z-]*)")
SCRIPT = re.compile(r"scripts\\([a-z]+)\.cmd")
CODE_SPAN = re.compile(r"<code>([^<]*)</code>")
FLAG = re.compile(r"--[a-z][a-z-]*")
#: A hint lives in one sentence, so that sentence is the scope in which a flag has to be legal.
HINT = re.compile(r"<(?:p|li|dd)\b[^>]*>.*?</(?:p|li|dd)>", re.S)


def _check_one_hint(path: str, block: str, table: dict) -> list[str]:
    """The problems with one printed hint: a verb no parser has, a flag that verb does not take."""
    scripts = set(SCRIPT.findall(block))
    verbs = {verb for _, verb in COMMAND.findall(block)}
    # A hint names the command once and the later steps bare -- <code>storyboard</code>,
    # <code>frames</code> -- so a bare verb of a script this block already mentions counts too.
    for snippet in CODE_SPAN.findall(block):
        word = snippet.strip()
        if re.fullmatch(r"[a-z][a-z-]*", word):
            verbs |= {word for s in scripts if word in table.get(s, ({}, set()))[0]}

    problems: list[str] = []
    for name, verb in COMMAND.findall(block):
        if name in table and verb not in table[name][0]:
            problems.append(f"{path}: scripts\\{name}.cmd {verb} is not a verb it has")
    allowed: set[str] = set()
    for script in scripts:
        per_verb, top = table.get(script, ({}, set()))
        allowed.update(top)
        for verb in verbs:
            allowed.update(per_verb.get(verb, set()))
    for flag in sorted(set(FLAG.findall(block))):
        if flag not in allowed:
            owners = sorted(
                f"{script} {verb}"
                for script in scripts
                for verb, flags in table.get(script, ({}, set()))[0].items()
                if flag in flags
            )
            problems.append(
                f"{path}: scripts\\{sorted(scripts)} {flag} is not a flag of {sorted(verbs)}"
                + (f" -- it belongs to {owners}" if owners else " -- no verb of that script has it")
            )
    return problems


# -- the commands the pages print, against the parsers that exist ------------------


def test_the_commands_the_pages_point_at_exist(monkeypatch, tmp_path):
    """A hint that runs a verb nobody wrote, or a flag that verb does not take, is worse than none.

    These pages refuse to write, so each one hands the owner a command instead. Four of them used to
    hand out ``python -m lexbrief.cli …`` and ``python -m lexbrief.creative.cli …`` -- an entry point
    that takes ``--version`` and ``--show-config`` and nothing else, and a module that does not exist
    -- and one named a ``draw`` verb the creative studio calls ``make``. Fixing those left a fifth of
    the same class naming a real verb with a flag only its neighbours take: the hub said
    ``scripts\\restore.cmd drill --apply``, and ``drill`` needs no ``--apply`` because it never touches
    the live database, while ``ensure --apply`` and ``restore --from … --apply`` are the ones that do.
    So both halves are checked against the parsers the checkout registers, sentence by sentence, on
    each page in the state where it actually prints the hint -- and on the morning screen too, which
    points at the same recovery commands.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    table = _script_parsers()
    assert table.get("seo", ({}, set()))[0].get("show"), "the scan found no command lines at all"

    quoted: list[tuple[str, str]] = []
    problems: list[str] = []
    for path in ["/"] + list(STUDIO_PAGES) + [
        f"/studio/evidence?item={ids['second']}",  # no stored report: this is where the verb is printed
        f"/studio/seo?item=itm_never_scored",  # no stored record: same, for SEO
        f"/studio/media?item={ids['first']}",
        "/studio/media",
    ]:
        html = (
            client.get(path)
            .text.replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", '"')
            .replace("&#39;", "'")
        )
        quoted += COMMAND.findall(html)
        for block in HINT.findall(html):
            if SCRIPT.search(block):
                problems += _check_one_hint(path, block, table)
        # No console scripts are installed in this venv, so a bare ``lexbrief-foo`` is not a command
        # anyone can type, and neither is the inspection-only entry point these pages used to print.
        assert not re.search(r"\blexbrief-[a-z]+\b", html), f"{path} named an uninstalled console script"
        assert "python -m lexbrief.cli " not in html, f"{path} named the wrong entry point"

    assert len(quoted) >= 4, f"the pages stopped pointing at the CLI at all: {quoted}"
    assert not problems, "a page printed a command that cannot be run:\n" + "\n".join(problems)


def test_the_hint_guard_notices_a_command_that_was_never_written():
    """The guard has to fail on the bug it was written for, not only pass on the fix.

    Both sentences below read fine and neither runs: ``drill --apply`` names a real verb with a flag
    only its neighbours take, and ``creative.cmd draw`` names a verb that does not exist. Without this
    case the test above could be silently vacuous -- a regex that matched nothing would pass it too.
    """
    table = _script_parsers()
    assert "drill" in table["restore"][0] and "--apply" not in table["restore"][0]["drill"]
    assert "make" in table["creative"][0] and "draw" not in table["creative"][0]

    bad_flag = _check_one_hint(
        "studio.html",
        "<p><code>scripts"
        + chr(92)
        + "restore.cmd status</code>, then <code>scripts"
        + chr(92)
        + "restore.cmd drill --apply</code></p>",
        table,
    )
    assert any("--apply" in problem for problem in bad_flag), bad_flag

    bad_verb = _check_one_hint(
        "studio_media.html",
        f"<p><code>scripts{chr(92)}creative.cmd draw --item itm_x</code></p>",
        table,
    )
    assert any("draw" in problem for problem in bad_verb), bad_verb

    good = _check_one_hint(
        "studio_seo.html",
        f"<p><code>scripts{chr(92)}seo.cmd show --item itm_x --write</code> or "
        f"<code>scripts{chr(92)}seo.cmd build --write</code></p>",
        table,
    )
    assert good == [], good



# -- the morning screen ---------------------------------------------------------


def test_the_dashboard_restore_card_counts_copies_and_a_recorded_drill(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    first = client.get("/").text
    assert "Can this be restored?" in first
    assert "behind live" in first
    assert "never drilled" in first, "a folder nobody has restored from is not a restore path"
    assert "unknown" in first, "a gap that cannot be measured must not read as a good number"

    backup_database(settings, reason="studio panel test")
    (settings.backups_root / "last_drill.txt").write_text(
        "ok: yes\n"
        "drilled_at: 2026-12-11T09:30:00+00:00\n"
        "source: lexbrief-20261211T090000000000Z.db\n"
        "quick_check: ok\n"
        "tables: 26\n"
        "rows: content_items=2\n",
        encoding="utf-8",
    )
    again = client.get("/").text
    assert "1 in <code>data\\backups</code>" in again
    assert "never drilled" not in again
    assert "lexbrief-202611T" not in again  # the card names the copy a restore would actually pick
    assert "restore.cmd snapshot" in again, "the credential line must say how to make its copy"

    broken = settings.backups_root / "last_drill.txt"
    broken.write_text("ok: no\nreason: quick_check reported corruption\n", encoding="utf-8")
    assert "clean" not in client.get("/").text.split("Can this be restored?")[1][:2000]


# -- #69b: the presses on the studio pages ---------------------------------------


def _flash(reply) -> tuple[str, str]:
    """``(message, level)`` out of the redirect a press answers with.

    Every press on this panel redirects with its sentence in the query, so the message is read off the
    Location rather than by following it: following would render the page again, and a test that
    re-reads a screen cannot tell which press wrote what.
    """
    query = parse_qs(urlparse(reply.headers["Location"]).query)
    return unquote((query.get("msg") or [""])[0]), (query.get("level") or [""])[0]


def _press(client, path: str, form: dict, page: str = "/studio") -> object:
    """POST one of the studio forms with a token, the way the page's own form does."""
    return client.post(path, data={"csrf": _token(client.get(page).text), **form})


def _backup_copies(settings: Settings) -> list[str]:
    return sorted(p.name for p in settings.backups_root.glob("lexbrief-*.db"))


def _state_rows(settings: Settings, item_id: str) -> list[tuple[str, str, str, str]]:
    """``content_states`` for one piece, oldest first, as the four columns a press can change.

    Read with SQL rather than :meth:`ContentStore.history` because these tests compare the whole
    history before and after: a store method that returns dicts with timestamps in them would make
    ``==`` a joke about clock resolution.

    Note that the seed itself leaves a row -- ``create(state="drafting")`` records ``"" → drafting``
    -- so "wrote nothing" means this list is unchanged, never that it is empty.
    """
    conn = connect(settings.database_file)
    try:
        rows = conn.execute(
            "SELECT from_state, to_state, reason, actor FROM content_states WHERE item_id = ?"
            " ORDER BY state_id",
            (item_id,),
        ).fetchall()
    finally:
        conn.close()
    return [tuple(str(part or "") for part in row) for row in rows]


def test_the_move_card_offers_only_the_states_the_lifecycle_allows(monkeypatch, tmp_path):
    """The card is :func:`allowed_next` rendered. Both directions are asserted: it prints what is
    legal, and it does not print a state that is not. A page that offered ``published`` from
    ``drafting`` would be advertising a move the module refuses, which is worse than offering nothing.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    hub = client.get(f"/studio?move={ids['first']}").text
    legal = lifecycle.allowed_next("drafting")
    assert legal, "drafting should have somewhere to go"
    for state in legal:
        assert f'name="to_state" value="{state}"' in hub, f"{state} is legal and has no form"
    for state in lifecycle.STATES:
        if state in legal or state == "drafting":
            continue
        assert f'name="to_state" value="{state}"' not in hub, f"{state} is illegal and offered anyway"
    assert hub.count('name="to_state"') == len(legal), "one form per legal move, no more"
    assert "Editing" in hub
    assert 'name="reason"' in hub
    assert "data-confirm" in hub, "a move into a protected state has to be pressed twice"
    # The empty case on the same route: no ``move`` argument means no card, and no crash.
    plain = client.get("/studio").text
    assert "Move a piece" in plain and 'name="to_state"' not in plain


def test_a_press_moves_a_piece_and_the_history_says_who(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    seeded = _state_rows(settings, ids["first"])
    reply = _press(
        client,
        "/studio/move",
        {"item": ids["first"], "to_state": "editing", "reason": "took the edit myself"},
    )
    assert reply.status_code == 302, reply.status_code
    message, level = _flash(reply)
    assert level == "ok", message
    assert "Editing" in message and ids["first"] in message, message
    assert f"move={ids['first']}" in reply.headers["Location"], "the card should stay on the piece"
    conn = connect(settings.database_file)
    try:
        state = str(ContentStore(conn).get(ids["first"])["state"])
    finally:
        conn.close()
    assert state == "editing"
    assert _state_rows(settings, ids["first"])[-1] == (
        "drafting",
        "editing",
        "took the edit myself",
        "editor",
    ), "a press is attributed to the session, not to 'owner'"
    assert len(_state_rows(settings, ids["first"])) == len(seeded) + 1
    entry = next(
        record for record in read_actions(settings) if record.get("action") == "content-move"
    )
    assert entry["status"] == "moved"
    assert entry["from_state"] == "drafting" and entry["to_state"] == "editing"
    # The move is reversible from the same card, because the lifecycle allows editing -> drafting.
    back = _press(client, "/studio/move", {"item": ids["first"], "to_state": "drafting"})
    assert _flash(back)[1] == "ok"
    conn = connect(settings.database_file)
    try:
        assert ContentStore(conn).get(ids["first"])["state"] == "drafting"
    finally:
        conn.close()
    assert _state_rows(settings, ids["first"])[-1] == ("editing", "drafting", "", "editor")


def test_an_illegal_press_is_refused_by_the_module_and_writes_nothing(monkeypatch, tmp_path):
    """A hand-made POST for a state off the card's list is the attack this route exists to lose well.

    The refusal is :class:`~lexbrief.content.lifecycle.IllegalTransition`'s own sentence -- the one
    that spells the states the piece may actually reach -- and every table keeps its old count.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    seeded = _state_rows(settings, ids["first"])
    reply = _press(client, "/studio/move", {"item": ids["first"], "to_state": "published"})
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "error", message
    assert "not an allowed move" in message, message
    assert "drafting" in message and "published" in message, "the refusal names the edge"
    assert _table_counts(settings) == before, "a refused move wrote a row"
    conn = connect(settings.database_file)
    try:
        assert ContentStore(conn).get(ids["first"])["state"] == "drafting"
    finally:
        conn.close()
    assert _state_rows(settings, ids["first"]) == seeded, "a refused move left the history alone"
    assert seeded[-1][3] != "editor", "nothing in this history came from the panel"
    entry = next(
        record for record in read_actions(settings) if record.get("action") == "content-move"
    )
    assert entry["status"] == "refused" and entry["target"] == "published"


def test_a_press_into_a_reason_state_without_a_reason_is_refused(monkeypatch, tmp_path):
    """``approval`` is the owner's gate, and the rule that entering it carries a reason is the
    lifecycle's, not the form's: ``required`` on the input is courtesy, the refusal is the check."""
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    assert lifecycle.requires_reason("approval")
    seeded = _state_rows(settings, ids["first"])
    reply = _press(client, "/studio/move", {"item": ids["first"], "to_state": "approval"})
    message, level = _flash(reply)
    assert level == "error", message
    assert "reason" in message.lower(), message
    assert "not an allowed move" not in message, (
        f"drafting → approval is an allowed move; the refusal said {message}"
    )
    conn = connect(settings.database_file)
    try:
        assert ContentStore(conn).get(ids["first"])["state"] == "drafting"
    finally:
        conn.close()
    assert _state_rows(settings, ids["first"]) == seeded, "a reason-less move wrote a row"
    # With the reason the same press succeeds, which is what makes the refusal a rule and not a bug.
    again = _press(
        client,
        "/studio/move",
        {"item": ids["first"], "to_state": "approval", "reason": "ready to publish"},
    )
    assert _flash(again)[1] == "ok"
    assert _state_rows(settings, ids["first"])[-1] == (
        "drafting",
        "approval",
        "ready to publish",
        "editor",
    )


def test_a_locked_piece_cannot_be_moved_from_the_page(monkeypatch, tmp_path):
    """``force`` bypasses a lock and only a lock. The panel never passes it: lifting a lock is not
    something a button on a page opened to look should be able to do, and the CLI says so too."""
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    conn = connect(settings.database_file)
    try:
        ContentStore(conn).set_lock(ids["first"], True, actor="editor", reason="under edit")
    finally:
        conn.close()
    _login(client)
    reply = _press(
        client,
        "/studio/move",
        {"item": ids["first"], "to_state": "editing", "reason": "trying anyway"},
    )
    message, level = _flash(reply)
    assert level == "error", message
    assert "locked" in message, message
    conn = connect(settings.database_file)
    try:
        assert ContentStore(conn).get(ids["first"])["state"] == "drafting"
    finally:
        conn.close()


def test_moving_the_piece_that_is_already_there_writes_no_row(monkeypatch, tmp_path):
    """Same-state is the retry-loop case: the store answers ``changed: False`` without writing, and the
    panel says so at warn level rather than logging a move that did not happen."""
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    seeded = _state_rows(settings, ids["first"])
    reply = _press(
        client,
        "/studio/move",
        {"item": ids["first"], "to_state": "drafting", "reason": "again"},
    )
    message, level = _flash(reply)
    assert level == "warn", message
    assert "nothing was written" in message, message
    assert _state_rows(settings, ids["first"]) == seeded
    assert not [
        record for record in read_actions(settings) if record.get("action") == "content-move"
    ], "a move that did not happen must not be logged as one"


def test_a_move_for_a_piece_that_does_not_exist_names_the_piece(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    reply = _press(client, "/studio/move", {"item": "itm_never_written", "to_state": "editing"})
    message, level = _flash(reply)
    assert level == "error" and "itm_never_written" in message, message
    assert _table_counts(settings) == before


def test_the_new_presses_are_post_only_and_need_a_token(monkeypatch, tmp_path):
    """Three things a control must not be: reachable by GET, callable cross-site, or anonymous.

    The answers are the ones #124 measured on the providers page: a tokenless POST gets 400, because
    ``guard`` speaks before the router can say the method is wrong, and a GET on a POST-only route
    reaches the router and gets 405.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    presses = (
        "/studio/move",
        "/studio/evidence/verify",
        "/studio/evidence/claim",
        "/studio/seo/build",
        "/studio/seo/ready",
        "/studio/media/select",
        "/studio/media/licence",
        "/studio/media/verify",
        "/studio/video/open",
        "/studio/video/storyboard",
        "/studio/video/run",
        "/studio/analytics/approve",
        "/studio/analytics/reject",
        "/studio/analytics/reverse",
        "/restore/drill",
        "/restore/ensure",
    )
    for path in presses:
        assert client.get(path).status_code == 405, f"{path} answers GET"
        anonymous = client.post(
            path,
            data={"item": ids["first"], "to_state": "editing", "claim": "clm_x", "status": "verified"},
        )
        assert anonymous.status_code == 400, f"{path} accepted a POST with no token"
    assert _table_counts(settings) == before, "a refused POST wrote a row"


def test_a_press_without_a_session_is_redirected_like_every_other_route(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    for path in (
        "/studio/move",
        "/studio/evidence/verify",
        "/studio/evidence/claim",
        "/studio/seo/build",
        "/studio/seo/ready",
        "/studio/media/select",
        "/studio/media/licence",
        "/studio/media/verify",
        "/studio/video/open",
        "/studio/video/storyboard",
        "/studio/video/run",
        "/studio/analytics/approve",
        "/studio/analytics/reject",
        "/studio/analytics/reverse",
        "/restore/drill",
        "/restore/ensure",
    ):
        response = client.post(path, data={"item": "itm_x", "to_state": "editing"})
        assert response.status_code == 302, path
        assert "/login" in response.headers.get("Location", ""), path


def test_a_verify_press_appends_a_report_row_and_names_it(monkeypatch, tmp_path):
    """The press is ``evidence.cmd report --item``: build, store, say what it found.

    One report row before, two after, and the newer one is the row the flash names -- which is the
    whole reason this press takes no backup. An append cannot destroy an earlier verdict.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    copies = _backup_copies(settings)
    assert before["verification_reports"] == 1
    reply = _press(
        client, "/studio/evidence/verify", {"item": ids["first"]}, page="/studio/evidence"
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level in {"ok", "error"}, message
    assert "Report " in message and "blocker(s)" in message, message
    assert f"item={ids['first']}" in reply.headers["Location"], "stay on the piece that was checked"
    after = _table_counts(settings)
    assert after["verification_reports"] == before["verification_reports"] + 1
    # Nothing else moved: a report reads the ledger, it does not rewrite it.
    for table in (
        "evidence_claims",
        "evidence_links",
        "citations",
        "content_items",
        "content_states",
        "content_versions",
    ):
        assert after[table] == before[table], f"{table} changed on a verify press"
    assert _backup_copies(settings) == copies, "report takes no backup, and neither does the press"
    conn = connect(settings.database_file)
    try:
        newest = evidence_report.latest_report(conn, item_id=ids["first"])
    finally:
        conn.close()
    assert newest["report_id"] in message
    page = client.get(f"/studio/evidence?item={ids['first']}").text
    assert newest["report_id"] in page, "the page has to show the row the press wrote"


def test_a_verify_press_on_an_unknown_piece_writes_no_row(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    reply = _press(client, "/studio/evidence/verify", {"item": "itm_never_written"})
    message, level = _flash(reply)
    assert level == "error" and "itm_never_written" in message, message
    assert "no report was written" in message, message
    assert _table_counts(settings) == before


def _seeded_claim(settings: Settings, item_id: str) -> dict:
    conn = connect(settings.database_file)
    try:
        return dict(EvidenceLedger(conn).claims_for(item_id)[0])
    finally:
        conn.close()


def test_a_claim_press_records_the_owner_s_word_behind_a_backup(monkeypatch, tmp_path):
    """The one press on these pages that takes a verified backup first, because it overwrites.

    The ledger's rule -- and the reason for the copy -- is that a rationale beginning ``owner:`` stops
    a recompute re-deriving the claim. So the assertions are the row's own two columns, a copy in
    ``backups`` that was not there before, and a recompute that reports it left the claim alone.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    claim = _seeded_claim(settings, ids["first"])
    claim_id = str(claim["claim_id"])
    _login(client)
    copies = _backup_copies(settings)
    reply = _press(
        client,
        "/studio/evidence/claim",
        {
            "claim": claim_id,
            "item": ids["first"],
            "status": "verified",
            "reason": "read the order myself",
        },
        page="/studio/evidence",
    )
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "ok", message
    assert claim_id in message and "verified" in message, message
    conn = connect(settings.database_file)
    try:
        row = EvidenceLedger(conn).claim(claim_id)
    finally:
        conn.close()
    assert row["status"] == "verified"
    assert str(row["rationale"]).startswith(OWNER_PREFIX), row["rationale"]
    assert "read the order myself" in str(row["rationale"])
    assert "editor" in str(row["rationale"]), "the rationale has to say whose word it is"
    assert _backup_copies(settings) != copies, "a manual status change is backed up first"
    entry = next(
        record for record in read_actions(settings) if record.get("status") == "claim-status"
    )
    assert entry["claim_id"] == claim_id and entry["item_id"] == ids["first"]
    assert entry["backup"] in _backup_copies(settings)

    conn = connect(settings.database_file)
    try:
        outcome = EvidenceLedger(conn, now=NOW).verify_claim(claim_id)
    finally:
        conn.close()
    assert outcome["status"] == "verified"
    assert "owner decision" in str(outcome.get("skipped", "")), outcome


def test_a_claim_press_refuses_before_it_writes(monkeypatch, tmp_path):
    """Three refusals, each checked against the row staying where it was and no copy appearing.

    The order is the route's: an unknown claim, then a status the ledger does not know, then a blank
    reason -- and only then the backup. A press that took a copy before deciding would spend the
    fourteen-deep rotation on typos.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    claim = _seeded_claim(settings, ids["first"])
    claim_id = str(claim["claim_id"])
    _login(client)
    copies = _backup_copies(settings)
    attempts = (
        (
            {"claim": "clm_never_written", "item": ids["first"], "status": "verified", "reason": "x"},
            "nothing was recorded",
        ),
        (
            {"claim": claim_id, "item": ids["first"], "status": "definitely_true", "reason": "x"},
            "is not a status the ledger knows",
        ),
        (
            {"claim": claim_id, "item": ids["first"], "status": "verified", "reason": "   "},
            "needs a reason",
        ),
    )
    for form, needle in attempts:
        message, level = _flash(_press(client, "/studio/evidence/claim", form, page="/studio/evidence"))
        assert needle in message, f"{form}: {message}"
        assert level in {"error", "warn"}, message
    assert str(_seeded_claim(settings, ids["first"])["status"]) == str(claim["status"])
    assert _backup_copies(settings) == copies, "a refused press must not spend a backup slot"


def test_the_evidence_page_prints_the_vocabulary_it_will_accept(monkeypatch, tmp_path):
    """A decision made from a dropdown should say what each choice means, in the ledger's words.

    ``status_guide`` is keyed off ``CLAIM_STATUSES`` and the panel asserts at import that the two sets
    agree; this reads the same fact from the other side -- every status the ledger accepts is an option
    on the page, with the sentence beside it.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    page = client.get(f"/studio/evidence?item={ids['first']}").text
    for status in CLAIM_STATUSES:
        assert f'<option value="{status}"' in page, f"{status} cannot be recorded from the page"
    assert "What each status means" in page
    assert "verbatim in a stored source" in page
    assert "re-verify this piece" in page
    # One console press per piece the table lists, plus the block under the chosen one's verdict.
    assert page.count(">re-verify</button>") == 2, "one row press per listed piece"


def test_a_press_leaves_the_hub_and_ledger_pages_reading_cleanly(monkeypatch, tmp_path):
    """After the writes, the reads. The card the hub redraws has to show the state the press produced
    and the ledger page has to show the status it recorded -- otherwise the panel tells two stories
    about one row, which is the failure this whole surface is built to avoid."""
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    _press(client, "/studio/move", {"item": ids["second"], "to_state": "editing"})
    hub = client.get(f"/studio?move={ids['second']}").text
    assert 'name="to_state" value="drafting"' in hub, "the card must offer the way back"
    assert 'name="to_state" value="seo_ready"' in hub
    assert "State history" in hub and "editor" in hub
    claim = _seeded_claim(settings, ids["first"])
    _press(
        client,
        "/studio/evidence/claim",
        {
            "claim": claim["claim_id"],
            "item": ids["first"],
            "status": "outdated",
            "reason": "the order was stayed",
        },
        page="/studio/evidence",
    )
    page = client.get(f"/studio/evidence?item={ids['first']}").text
    assert "outdated" in page and "the order was stayed" in page
    assert "your word" in page, "a claim held for the owner has to read as held"


def test_the_weak_figure_and_the_weak_table_count_the_same_claims(monkeypatch, tmp_path):
    """One number, one list, one set of claims -- checked against the module rather than a copy.

    The pieces table prints a "weak" tally and the block under the chosen piece prints the claims
    themselves. They were built from two different spellings of the same idea: ``LEDGER_WEAK`` listed
    ``outdated`` and :meth:`EvidenceLedger.weak_claims` filtered it out, so a piece whose only
    unsettled claim had gone stale announced one and showed none -- the screen an owner trusts to
    find the work hid the work. The panel imports the ledger's set now, so both figures on the page
    are asserted against what the module answers, not against a third spelling of the constant.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    conn = connect(settings.database_file)
    try:
        ledger = EvidenceLedger(conn)
        claim_id = str(_seeded_claim(settings, ids["first"])["claim_id"])
        ledger.set_status(claim_id, "outdated", reason="the filing has since been amended")
        # Every non-verified claim on the piece, from the module the page is supposed to be reading.
        want = len(ledger.weak_claims(ids["first"]))
        assert want >= 1, "an outdated claim is a claim someone has to look at"
    finally:
        conn.close()
    page = client.get(f"/studio/evidence?item={ids['first']}").text
    # The row of this piece inside the pieces table -- the id is printed in its first cell, so the
    # text up to the end of that row is the row.
    row = page.split(f">{ids['first']}<", 1)[1].split("</tr>", 1)[0]
    assert f'<span class="badge warn">{want}</span>' in row, (
        f"the ledger lists {want} weak claims for this piece; the pieces row prints another number"
    )
    listed = page.split("Claims that need standing behind", 1)[1].split("<h3>All ", 1)[0]
    assert listed.count('<td class="detail">') == want, "the table must hold every claim counted"
    assert "outdated" in listed, "the stale claim is the one that used to disappear"


# -- #69c: the SEO and media presses ----------------------------------------------


def _bare_piece(settings: Settings) -> str:
    """A piece with nothing written on it -- the one build that carries a blocker.

    Measured, not assumed. The seeded pieces build to 100 with no findings, because their briefs have
    a headline and a lead, and :func:`lexbrief.seo.studio.mark_ready` judges a *fresh* build rather
    than the stored row. Writing a version does not change that build either: the title tag follows
    ``briefs.headline``, not ``content_items.title`` or the newest version. So the only honest way to
    reach a blocker is a piece with no text at all -- which is what an idea row looks like before
    anything has been drafted on it.
    """
    conn = connect(settings.database_file)
    try:
        store = ContentStore(conn)
        item = store.create(
            kind="brief", domain="courts", title="", state="drafting", created_at=NOW
        )
        item_id = str(item["item_id"])
        store.add_version(
            item_id, author="agent", headline="", body="", reason="nothing written yet"
        )
    finally:
        conn.close()
    return item_id


def _seo_row(settings: Settings, item_id: str) -> dict:
    """The stored ``seo_records`` row, read with SQL so a test can compare whole rows."""
    conn = connect(settings.database_file)
    try:
        row = conn.execute(
            "SELECT slug, title_tag, meta_description, score, checks_json, updated_at"
            " FROM seo_records WHERE item_id = ?",
            (item_id,),
        ).fetchone()
    finally:
        conn.close()
    return {} if row is None else {key: str(row[key]) for key in row.keys()}


def _media_row(settings: Settings, asset_id: str) -> dict:
    conn = connect(settings.database_file)
    try:
        row = conn.execute(
            "SELECT asset_id, item_id, role, status, selected, rights_reviewed, licence, licence_url,"
            " attribution, sha256, created_at, updated_at, detail_json"
            " FROM media_assets WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return {}
    out = {key: row[key] for key in row.keys()}
    out["detail"] = json.loads(str(out.pop("detail_json") or "{}"))
    return out


def _register_card(
    settings: Settings,
    *,
    item_id: str,
    role: str = "featured",
    name: str = "card",
    asset_id: str = "",
    status: str = "ready",
    size: int = 6,
) -> tuple[str, Path]:
    """A real card row, written through the library rather than inserted by hand.

    ``asset_id`` is left empty by default, which is the case that matters: the studio files a rendered
    card under :func:`lexbrief.creative.library.card_identity`, so a test that always passed its own id
    would never notice a repair that derived a different one.
    """
    directory = media_library.item_directory(item_id, settings)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.png"
    path.write_bytes(_png(size))
    conn = connect(settings.database_file)
    try:
        row = media_library.register_asset(
            conn,
            path,
            item_id=item_id,
            role=role,
            provider="local-graphics",
            asset_id=asset_id,
            status=status,
            settings=settings,
            now=NOW,
        )
    finally:
        conn.close()
    return str(row["asset_id"]), path


# -- the two SEO presses ----------------------------------------------------------


def test_the_seo_page_offers_the_presses_only_where_the_module_would_obey(monkeypatch, tmp_path):
    """A button is a prediction about what the module will do, so the prediction is tested both ways.

    ``ready_route`` is :func:`lexbrief.content.lifecycle.route` read on the page, which means a piece
    with a forward run shows the press and names the states it will write through, while a piece
    already at or past the gate shows the module's own reason instead of a button that would fail.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    page = client.get(f"/studio/seo?item={ids['first']}").text
    assert 'action="/studio/seo/build"' in page and "build this record" in page
    assert 'action="/studio/seo/ready"' in page and "mark SEO ready" in page
    assert "2 state rows" in page, "drafting writes through editing; the card should say so first"
    assert "drafting → editing → seo_ready" in page

    conn = connect(settings.database_file)
    try:
        store = ContentStore(conn)
        # Two hops, because ``transition`` walks one edge at a time and drafting → seo_ready is not
        # one of them -- the same two edges the press above says it will write.
        store.transition(ids["first"], "editing", reason="edited", actor="editor")
        store.transition(ids["first"], "seo_ready", reason="walked there", actor="editor")
        store.transition(ids["second"], "editing", reason="edited", actor="editor")
        store.transition(ids["second"], "seo_ready", reason="then further", actor="editor")
        store.transition(ids["second"], "creative_ready", reason="art is in", actor="editor")
    finally:
        conn.close()
    ready = client.get(f"/studio/seo?item={ids['first']}").text
    assert 'action="/studio/seo/ready"' not in ready, "the module answers already seo_ready"
    assert "Already SEO-ready" in ready
    assert 'action="/studio/seo/build"' in ready, "a record can always be rebuilt"
    past = client.get(f"/studio/seo?item={ids['second']}").text
    assert 'action="/studio/seo/ready"' not in past
    assert "no strictly-forward run" in past, "a piece past the gate is not walked backwards"
    assert "scripts\\seo.cmd ready" in past, "the refusal points at the command that says the same"
    # The third case: a piece that is not in the table at all.
    unknown = client.get("/studio/seo?item=itm_never_written").text
    assert "no such piece" in unknown and 'action="/studio/seo/ready"' not in unknown


def test_a_build_press_stores_the_record_the_command_would_print(monkeypatch, tmp_path):
    """``seo.cmd show --item X --write`` as a button: the module's numbers, in the table, behind a copy.

    The assertions are the row's own columns and the audit entry, not the page's layout -- and the
    score and blocker counts are the ones :func:`lexbrief.seo.studio.build_for_item` measures for this
    fixture (55, two blockers), which is why the flash goes out at warn rather than ok.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    piece = _bare_piece(settings)
    _login(client)
    before = _table_counts(settings)
    copies = _backup_copies(settings)
    assert _seo_row(settings, piece) == {}, "a bare piece has no record until it is built"
    reply = _press(client, "/studio/seo/build", {"item": piece}, page="/studio/seo")
    assert reply.status_code == 302
    message, level = _flash(reply)
    assert level == "warn", message
    assert "record created" in message and "score 55" in message, message
    assert "2 blocker(s)" in message and "1 warning(s)" in message, message
    assert f"item={piece}" in reply.headers["Location"], "stay on the piece that was built"
    row = _seo_row(settings, piece)
    assert row["score"] == "55" and "title_tag_budget" in row["checks_json"], row
    assert json.loads(row["checks_json"])[0]["severity"] == "blocker"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", row["updated_at"]), (
        f"a record created by a press says when: {row['updated_at']!r}"
    )
    after = _table_counts(settings)
    assert after["seo_records"] == before["seo_records"] + 1
    for table in ("content_items", "content_states", "briefs", "media_assets"):
        assert after[table] == before[table], f"{table} moved on a build press"
    assert len(_backup_copies(settings)) == len(copies) + 1, "a write takes a verified copy first"
    entry = next(
        record for record in read_actions(settings)
        if record.get("action") == "seo" and record.get("status") == "created"
    )
    assert entry["item_id"] == piece and entry["backup"] in _backup_copies(settings)
    assert entry["blockers"] == 2 and entry["score"] == 55
    page = client.get(f"/studio/seo?item={piece}").text
    assert "55" in page and "title_tag_budget" in page, "the page has to show the row it wrote"


def test_a_second_build_press_reports_unchanged_and_leaves_the_stamp_alone(monkeypatch, tmp_path):
    """The retry case, and the reason ``store`` compares before it writes.

    :func:`lexbrief.seo.studio.store` judges only the columns a finding can change, so a second press
    on an unchanged piece answers ``unchanged`` without re-stamping ``updated_at`` -- "I looked again"
    is not "the record moved". The backup is still taken, because the command decides before it
    measures, and the flash says that rather than hiding it.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    first = _press(client, "/studio/seo/build", {"item": ids["first"]}, page="/studio/seo")
    assert "record unchanged" in _flash(first)[0], _flash(first)
    stored = _seo_row(settings, ids["first"])
    assert stored["updated_at"] == NOW, "the seed stamped this row; a press must not move it"
    copies = _backup_copies(settings)
    again = _press(client, "/studio/seo/build", {"item": ids["first"]}, page="/studio/seo")
    message, level = _flash(again)
    assert level == "ok", message
    assert "record unchanged" in message and "Nothing was written" in message, message
    assert "updated_at" in message, "the sentence has to explain the stamp, not just the outcome"
    assert _seo_row(settings, ids["first"]) == stored, "an unchanged press rewrote the row"
    assert len(_backup_copies(settings)) == len(copies) + 1, "the copy goes first, as in the CLI"


def test_a_build_press_rewrites_only_a_record_whose_brief_changed(monkeypatch, tmp_path):
    """``updated`` is the outcome a re-press exists for, and it needs a real change to show.

    The row's title tag comes off ``briefs.headline``, so that is what moves it -- the same lever the
    agent's own brief write uses. Both halves are asserted: the column follows the brief, and the
    pieces that did not change keep their stamps.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    untouched = _seo_row(settings, ids["second"])
    conn = connect(settings.database_file)
    try:
        conn.execute(
            "UPDATE briefs SET headline = ? WHERE brief_id = ?",
            ("Refund order upheld on review by the division bench", "brf_evt_a"),
        )
        conn.commit()
    finally:
        conn.close()
    message, level = _flash(
        _press(client, "/studio/seo/build", {"item": ids["first"]}, page="/studio/seo")
    )
    assert level == "ok" and "record updated" in message, message
    row = _seo_row(settings, ids["first"])
    assert row["title_tag"] == "Refund order upheld on review by the division bench", row
    # Not merely "different from the seed": the live run found this column going blank, because
    # ``store`` writes ``record["updated_at"] or now`` and a press that passed neither stamped nothing.
    # The page prints the value as "stored …", so an empty one is a record that no longer says when it
    # was recomputed -- which is the fact ``seo.cmd build`` keeps.
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00", row["updated_at"]), (
        f"an updated record is re-stamped with a real instant, not blanked: {row['updated_at']!r}"
    )
    assert _seo_row(settings, ids["second"]) == untouched, "a press on one piece rewrote another"


def test_a_build_press_for_a_piece_that_does_not_exist_writes_no_row_and_no_backup(
    monkeypatch, tmp_path
):
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(client, "/studio/seo/build", {"item": "itm_never_written"}, page="/studio/seo")
    )
    assert level == "error" and "itm_never_written" in message, message
    assert "no record was built" in message, message
    assert _table_counts(settings) == before
    assert _backup_copies(settings) == copies, "a nonsense id cannot spend a backup slot"


def test_a_build_press_the_builder_refuses_is_named_and_writes_no_row(monkeypatch, tmp_path):
    """Where the module says no, the panel prints the module's sentence and the table stays as it was.

    The refusal is injected because the honest way to make ``build_for_item`` raise -- a piece whose
    brief row has gone -- is a state the seed cannot reach without forging a foreign-key break.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    stored = _seo_row(settings, ids["first"])
    copies = _backup_copies(settings)

    def refuse(*args, **kwargs):
        raise seo_studio.SeoError("no brief row for this piece")

    monkeypatch.setattr(seo_studio, "build_for_item", refuse)
    message, level = _flash(
        _press(client, "/studio/seo/build", {"item": ids["first"]}, page="/studio/seo")
    )
    assert level == "error" and "The builder refused" in message, message
    assert "no brief row for this piece" in message, "the module's words, not a paraphrase"
    assert _seo_row(settings, ids["first"]) == stored, "a refused build rewrote the record"
    assert len(_backup_copies(settings)) == len(copies) + 1, (
        "the command takes its copy before it measures, so the press does too"
    )
    entry = next(
        record for record in read_actions(settings) if record.get("status") == "build-refused"
    )
    assert entry["item_id"] == ids["first"] and "no brief row" in entry["detail"]


def test_a_press_that_cannot_back_up_writes_no_record(monkeypatch, tmp_path):
    """The shared guard, on the route that replaced its inline copy.

    A panel that wrote when the copy failed would make ``data\\backups`` a formality, so the refusal
    is asserted against the table as well as the flash.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)

    def refuse(*args, **kwargs):
        raise OSError("the disk refuses")

    monkeypatch.setattr(panel_module, "backup_database", refuse)
    before = _table_counts(settings)
    stored = _seo_row(settings, ids["first"])
    message, level = _flash(
        _press(client, "/studio/seo/build", {"item": ids["first"]}, page="/studio/seo")
    )
    assert level == "error" and "Backup failed, so nothing was written" in message, message
    assert "the disk refuses" in message, "the reason has to reach the owner, not just the log"
    assert _table_counts(settings) == before and _seo_row(settings, ids["first"]) == stored
    assert _backup_copies(settings) == [], "no copy, no write"


def test_a_ready_press_walks_the_lifecycle_and_names_the_owner_on_every_hop(
    monkeypatch, tmp_path
):
    """The one studio press that writes state, so the history is what gets checked.

    Two edges, two rows, one name: ``mark_ready`` walks the route :func:`lifecycle.route` returns and
    each hop is a real :meth:`ContentStore.transition`. The panel's addition over the console is the
    session's name instead of the command's default ``owner``, and the flash says the piece is
    SEO-ready rather than approved, because the gate two states further on is still closed.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    seeded = _state_rows(settings, ids["first"])
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(
            client,
            "/studio/seo/ready",
            {"item": ids["first"], "reason": "metadata is right"},
            page="/studio/seo",
        )
    )
    assert level == "ok", message
    assert "drafting → editing → seo_ready" in message, message
    assert "scored 100" in message and "by editor" in message, message
    assert "not approved" in message, "the flash must not read like the approval gate moved"
    rows = _state_rows(settings, ids["first"])
    assert len(rows) == len(seeded) + 2, "one row per hop, not one per press"
    assert rows[-2:] == [
        ("drafting", "editing", "metadata is right", "editor"),
        ("editing", "seo_ready", "metadata is right", "editor"),
    ], rows
    conn = connect(settings.database_file)
    try:
        assert ContentStore(conn).get(ids["first"])["state"] == "seo_ready"
    finally:
        conn.close()
    assert len(_backup_copies(settings)) == len(copies) + 1
    entry = next(
        record for record in read_actions(settings) if record.get("status") == "seo-ready"
    )
    assert entry["item_id"] == ids["first"] and entry["backup"] in _backup_copies(settings)
    page = client.get(f"/studio/seo?item={ids['first']}").text
    assert "Already SEO-ready" in page and 'action="/studio/seo/ready"' not in page


def test_a_ready_press_refuses_while_a_blocker_stands(monkeypatch, tmp_path):
    """The gate is the record's findings, and the page has to say *which* one.

    :func:`mark_ready` rebuilds before it moves, so a piece whose build has blockers does not become
    SEO-ready however many times the button is pressed. The blocking codes are the module's own list,
    flashed rather than summarised: an owner needs to know what to fix.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    piece = _bare_piece(settings)
    _login(client)
    _press(client, "/studio/seo/build", {"item": piece}, page="/studio/seo")
    seeded = _state_rows(settings, piece)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(client, "/studio/seo/ready", {"item": piece}, page="/studio/seo")
    )
    assert level == "warn", message
    assert "not moved" in message and "blocker" in message, message
    assert "title_tag_budget" in message and "meta_description_budget" in message, message
    assert "Nothing was written" in message, message
    assert _state_rows(settings, piece) == seeded, "a blocked ready press wrote a state row"
    conn = connect(settings.database_file)
    try:
        assert ContentStore(conn).get(piece)["state"] == "drafting"
    finally:
        conn.close()
    assert len(_backup_copies(settings)) == len(copies) + 1, (
        "the copy is taken before the module decides, exactly as ``seo.cmd ready`` does"
    )
    assert any(
        record.get("status") == "ready-held" for record in read_actions(settings)
    ), "a held move is still a press someone made"


def test_a_ready_press_on_a_piece_past_the_gate_writes_no_state_row(monkeypatch, tmp_path):
    """Two refusals the module answers with ``moved: False`` rather than an exception.

    Already there, and no forward route: both write nothing, and both are reachable by a hand-made
    POST even though the page hides the button -- which is the point of checking the row and not only
    the sentence.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    conn = connect(settings.database_file)
    try:
        store = ContentStore(conn)
        store.transition(ids["first"], "editing", reason="edited", actor="editor")
        store.transition(ids["first"], "seo_ready", reason="there already", actor="editor")
        for state, why in (
            ("editing", "edited"),
            ("seo_ready", "seo done"),
            ("creative_ready", "art is in"),
            ("approval", "approved for publishing"),
        ):
            store.transition(ids["second"], state, reason=why, actor="editor")
    finally:
        conn.close()
    _login(client)
    for item, needle in ((ids["first"], "already seo_ready"), (ids["second"], "no forward route")):
        seeded = _state_rows(settings, item)
        message, level = _flash(
            _press(client, "/studio/seo/ready", {"item": item}, page="/studio/seo")
        )
        assert level == "warn", f"{item}: {message}"
        assert needle in message, f"{item}: {message}"
        assert _state_rows(settings, item) == seeded, f"{item}: the history was rewritten"


def test_a_ready_press_for_a_piece_that_does_not_exist_spends_no_backup(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(client, "/studio/seo/ready", {"item": "itm_never_written"}, page="/studio/seo")
    )
    assert level == "error" and "nothing was moved" in message, message
    assert _table_counts(settings) == before and _backup_copies(settings) == copies


# -- the three media presses ------------------------------------------------------


def test_the_media_page_offers_select_only_where_a_selection_is_possible(monkeypatch, tmp_path):
    """The seed puts three rows on this piece, and only two of them can be chosen.

    ``select_asset`` refuses a row that is not ``ready`` or whose file has gone, so the page renders a
    press for the two it can honour and the refusal's reason in the cell for the one it cannot --
    rather than a button that would only produce an error.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    page = client.get(f"/studio/media?item={ids['first']}").text
    assert page.count('action="/studio/media/select"') == 2, page.count(
        'action="/studio/media/select"'
    )
    assert "not selectable while unavailable" in page, "the vanished file is explained, not blank"
    assert 'name="asset" value="ast_missing_file"' not in page
    assert 'action="/studio/media/verify"' in page and "re-check the rows" in page
    # Press one, and its own row stops offering it while the slot reads as taken.
    _press(
        client,
        "/studio/media/select",
        {"asset": "ast_seeded_card", "item": ids["first"]},
        page="/studio/media",
    )
    after = client.get(f"/studio/media?item={ids['first']}").text
    assert after.count('action="/studio/media/select"') == 1
    assert "chosen" in after, "the slot the press filled reads as empty"
    assert f"Select ast_seeded_card as the" not in after, "a chosen card offers no second press"
    assert "Select ast_outside_root as the" in after, "the other slot is still open"


def test_a_select_press_takes_the_slot_and_reports_what_it_deselected(monkeypatch, tmp_path):
    """One asset per (piece, slot) is the library's rule, and the press reports the casualty.

    ``cleared`` is the id that lost the slot -- the fact an owner needs in order to put it back -- and
    the reason goes into the row's detail, which is why a re-render can explain the choice later.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    first, path = _register_card(settings, item_id=ids["first"], role="featured")
    second, _ = _register_card(
        settings, item_id=ids["first"], role="featured", name="other-card", size=9
    )
    _login(client)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(
            client,
            "/studio/media/select",
            {"asset": first, "item": ids["first"], "reason": "it reads at thumbnail size"},
            page="/studio/media",
        )
    )
    assert level == "ok", message
    assert f"is now the featured asset for {ids['first']}" in message, message
    assert "Chosen for: it reads at thumbnail size" in message, message
    assert "nothing was published or uploaded" in message, "a choice is not a publication"
    assert _media_row(settings, first)["selected"] == 1
    entry = next(
        record for record in read_actions(settings) if record.get("status") == "selected"
    )
    assert entry["asset_id"] == first and entry["backup"] in _backup_copies(settings)
    assert len(_backup_copies(settings)) == len(copies) + 1
    # The second press takes the same slot and has to name the row it cleared.
    again = _press(
        client, "/studio/media/select", {"asset": second, "item": ids["first"]}, page="/studio/media"
    )
    message, level = _flash(again)
    assert level == "ok", message
    assert f"Deselected {first}." in message, message
    assert _media_row(settings, first)["selected"] == 0
    assert _media_row(settings, second)["selected"] == 1
    assert _media_row(settings, first)["detail"]["selection_reason"] == "it reads at thumbnail size"
    assert "selection_reason" not in _media_row(settings, second)["detail"], (
        "no reason was given for this press, so none is written"
    )
    conn = connect(settings.database_file)
    try:
        chosen = [
            str(row[0])
            for row in conn.execute(
                "SELECT asset_id FROM media_assets WHERE item_id = ? AND role = 'featured'"
                " AND selected = 1",
                (ids["first"],),
            )
        ]
    finally:
        conn.close()
    assert chosen == [second], "the slot holds exactly one card"


def test_a_select_press_on_a_row_that_cannot_be_chosen_is_refused_behind_a_backup(
    monkeypatch, tmp_path
):
    """The unavailable row is pressable by hand, and the library's refusal is what reaches the owner.

    The copy is taken before the refusal, which is the command's order rather than the panel's
    preference -- so the flash names the wasted backup instead of pretending it was part of a write.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _media_row(settings, "ast_missing_file")
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(
            client,
            "/studio/media/select",
            {"asset": "ast_missing_file", "item": ids["first"]},
            page="/studio/media",
        )
    )
    assert level == "error", message
    assert "Not selected:" in message and "unavailable" in message, message
    assert "Fix the asset or choose another one" in message, "the library's own sentence"
    assert _media_row(settings, "ast_missing_file") == before, "a refused selection wrote a column"
    assert len(_backup_copies(settings)) == len(copies) + 1
    assert any(
        record.get("status") == "select-refused" for record in read_actions(settings)
    ), "a refusal is still a press"


def test_a_select_press_for_an_asset_that_was_never_registered_spends_no_backup(monkeypatch, tmp_path):
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(
            client,
            "/studio/media/select",
            {"asset": "ast_never_written", "item": ids["first"]},
            page="/studio/media",
        )
    )
    assert level == "error" and "ast_never_written" in message, message
    assert "nothing was selected" in message, message
    assert _table_counts(settings) == before and _backup_copies(settings) == copies


def test_a_licence_press_writes_only_the_boxes_that_were_filled(monkeypatch, tmp_path):
    """The three fields are three decisions, and a blank box is not one of them.

    :func:`mark_reviewed` reads ``None`` as *leave that column alone* and ``""`` as *the source never
    said* -- a form that blank-padded the unused boxes would erase the difference the whole design
    rests on, so each untouched column is asserted to still be empty and the stated one to be stored.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(
            client,
            "/studio/media/licence",
            {"asset": "ast_seeded_card", "item": ids["first"], "licence": "drawn here"},
            page="/studio/media",
        )
    )
    assert level == "ok", message
    assert "review recorded" in message and "drawn here" in message, message
    assert "ast_seeded_card" in message and "featured" in message, "the flash says which slot it means"
    row = _media_row(settings, "ast_seeded_card")
    assert int(row["rights_reviewed"]) == 1 and row["licence"] == "drawn here"
    assert row["attribution"] in ("", None), "an empty box must not write a credit line"
    assert row["licence_url"] in ("", None)
    assert row["updated_at"] != NOW and row["created_at"] == NOW, "the decision moves the stamp only"
    assert len(_backup_copies(settings)) == len(copies) + 1
    entry = next(
        record for record in read_actions(settings) if record.get("status") == "reviewed"
    )
    assert entry["asset_id"] == "ast_seeded_card", "the name is in the log, not the row"
    # Second press: the third column, with the first one left out of the form entirely.
    _press(
        client,
        "/studio/media/licence",
        {"asset": "ast_seeded_card", "item": ids["first"], "attribution": "LexBrief graphics"},
        page="/studio/media",
    )
    again = _media_row(settings, "ast_seeded_card")
    assert again["licence"] == "drawn here" and again["attribution"] == "LexBrief graphics"
    # And the reviewed row leaves the list of work waiting on a decision.
    page = client.get("/studio/media").text
    assert "ast_outside_root" in page
    rights = page.split("Waiting on a rights decision", 1)[1]
    assert "ast_seeded_card" not in rights, "a settled row is still listed as work"


def test_a_review_that_states_nothing_still_settles_the_flag(monkeypatch, tmp_path):
    """The empty case, because *the source never said* is an answer and not a gap.

    A review with all three boxes blank records the decision and leaves the licence column empty,
    which the flash then says out loud rather than reporting an invented licence.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    message, level = _flash(
        _press(
            client,
            "/studio/media/licence",
            {"asset": "ast_outside_root", "item": ids["first"], "licence": "  "},
            page="/studio/media",
        )
    )
    assert level == "ok", message
    assert "No licence text was given" in message and "the source never said" in message, message
    row = _media_row(settings, "ast_outside_root")
    assert int(row["rights_reviewed"]) == 1 and row["licence"] == ""


def test_withdrawing_a_review_moves_the_flag_and_keeps_the_licence(monkeypatch, tmp_path):
    """``--unmark`` as a press: the flag is the owner's word, and so is taking it back.

    The licence text survives on purpose -- withdrawing a review is not a statement that the file
    never had a licence, it is a statement that this one still needs looking at.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    _press(
        client,
        "/studio/media/licence",
        {"asset": "ast_seeded_card", "item": ids["first"], "licence": "drawn here"},
        page="/studio/media",
    )
    message, level = _flash(
        _press(
            client,
            "/studio/media/licence",
            {"asset": "ast_seeded_card", "item": ids["first"], "unmark": "1"},
            page="/studio/media",
        )
    )
    assert level == "ok", message
    assert "review withdrawn" in message, message
    row = _media_row(settings, "ast_seeded_card")
    assert int(row["rights_reviewed"]) == 0 and row["licence"] == "drawn here"
    assert any(
        record.get("status") == "review-withdrawn" for record in read_actions(settings)
    ), "a withdrawal is a decision worth finding later"
    page = client.get("/studio/media").text
    assert "ast_seeded_card" in page.split("Waiting on a rights decision", 1)[1]


def test_a_rights_decision_survives_a_re_render_behind_the_press_that_made_it(
    monkeypatch, tmp_path
):
    """The page tells owners a re-render keeps their decision. That sentence is tested, not trusted.

    Review through the press, then re-register the same path the way a re-draw of the card does:
    measurements follow the bytes, decisions stay with the row.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    asset, path = _register_card(
        settings, item_id=ids["first"], name="re-rendered", role="story", size=5
    )
    _login(client)
    _press(
        client,
        "/studio/media/licence",
        {
            "asset": asset,
            "item": ids["first"],
            "licence": "owner-supplied photo",
            "attribution": "Kiran Steels",
        },
        page="/studio/media",
    )
    before = _media_row(settings, asset)
    path.write_bytes(_png(7))
    conn = connect(settings.database_file)
    try:
        media_library.register_asset(
            conn,
            path,
            item_id=ids["first"],
            role="story",
            asset_id=asset,
            provider="local-graphics",
            settings=settings,
        )
    finally:
        conn.close()
    after = _media_row(settings, asset)
    assert after["licence"] == before["licence"] == "owner-supplied photo"
    assert after["attribution"] == "Kiran Steels" and int(after["rights_reviewed"]) == 1
    assert after["sha256"] != before["sha256"], "the bytes did change, so the measurement must too"


def test_a_recheck_press_corrects_a_drifted_row_without_moving_or_duplicating_it(
    monkeypatch, tmp_path
):
    """``creative.cmd verify --repair`` as a button, and the two ways it could be wrong.

    A row whose file drifted is re-measured with the old hash kept in its detail, so "the featured
    card changed under us" stays a recoverable fact. It has to stay *the same row* -- a repair that
    derived a new id would collide with the UNIQUE index over ``(item_id, role, path)`` and raise
    rather than report, which is what the library was doing until this press made it reachable from
    a click. And a file that has gone is reported, never deleted: a moved folder is not a vanished
    asset.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    asset, path = _register_card(
        settings,
        item_id=ids["first"],
        name="template-card",
        role="story",
        asset_id=media_library.card_identity(
            item_id=ids["first"], role="story", template_name="headline-square"
        ),
        size=6,
    )
    assert asset != media_library.asset_id_for(
        item_id=ids["first"], role="story", path=str(path)
    ), "the premise: this row is not filed under its path"
    _login(client)
    _press(client, "/studio/media/select", {"asset": asset, "item": ids["first"]}, page="/studio/media")
    before = _media_row(settings, asset)
    counts = _table_counts(settings)
    path.write_bytes(_png(11))
    message, level = _flash(
        _press(
            client, "/studio/media/verify", {"item": ids["first"]}, page="/studio/media"
        )
    )
    assert level == "warn", "findings are outstanding work, not a green tick"
    assert "Re-measured" in message and "1 corrected" in message, message
    assert "file_changed" in message and "nothing was deleted" in message, message
    assert "Backup first:" in message and str(settings.media_root) in message, message
    after = _media_row(settings, asset)
    assert after["sha256"] != before["sha256"], "the row still describes bytes that are gone"
    assert after["detail"]["previous_sha256"] == before["sha256"], "the old hash was not kept"
    assert int(after["selected"]) == 1, "a repair that opened a new row would lose the choice"
    assert after["asset_id"] == asset and after["created_at"] == before["created_at"]
    assert _table_counts(settings)["media_assets"] == counts["media_assets"], (
        "the repair added a twin instead of correcting the row it measured"
    )
    gone = _media_row(settings, "ast_missing_file")
    assert gone, "a vanished file is a finding, not a row to delete"
    assert gone["status"] == "unavailable"
    conn = connect(settings.database_file)
    try:
        listed = [str(row[0]) for row in conn.execute("SELECT asset_id FROM media_assets")]
    finally:
        conn.close()
    assert listed.count(asset) == 1, listed


def test_the_media_presses_leave_their_own_rows_on_the_page(monkeypatch, tmp_path):
    """After the writes, the reads: the screen an owner returns to has to show what they decided.

    A press that wrote the row while the page kept showing the old one would be the failure this whole
    surface exists to avoid, so the selection badge, the reviewed tick and the emptied rights list are
    read back from the rendered page.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    asset, _ = _register_card(settings, item_id=ids["first"], role="square", name="square-card")
    _login(client)
    _press(client, "/studio/media/select", {"asset": asset, "item": ids["first"]}, page="/studio/media")
    _press(
        client,
        "/studio/media/licence",
        {"asset": asset, "item": ids["first"], "licence": "drawn here"},
        page="/studio/media",
    )
    page = client.get(f"/studio/media?item={ids['first']}").text
    # The row is the slice from this asset's own thumbnail to the end of that ``<tr>``: the table's
    # first cell is the only place the id reaches the markup as a URL.
    assert f"/studio/media/file/{asset}" in page, "the row is not on the page at all"
    row = page.split(f"/studio/media/file/{asset}", 1)[1].split("</tr>", 1)[0]
    assert "chosen" in row and "selected" in row, "the slot the press filled reads as empty"
    assert "reviewed" in row and "drawn here" in row
    assert f"Select {asset} as the" not in row, "a chosen card offers no second press"
    assert asset not in page.split("Waiting on a rights decision", 1)[1]


# -- #69d: the video presses ------------------------------------------------------


#: Two sentences a real probe prints on this machine. They are quoted here rather than read from it so
#: the assertions below are about the panel repeating the probe, not about what this laptop has installed.
FFMPEG_ABSENT = "ffmpeg is not on PATH on this machine"
RENDERER_ABSENT = "no local renderer answered: headless Chromium was not found"


def _video_probe(*, ffmpeg: bool = False, renderer: bool = True) -> dict:
    """A tool report in the shape :func:`lexbrief.video.tools.capabilities` returns.

    The run press asks :func:`lexbrief.video.studio.plan_run` what the machine can finish, and that
    function asks the machine -- so a test that let the real probe answer would be testing this laptop's
    PATH instead of the refusal. Only the keys the plan and the page read are carried.
    """
    return {
        "routes": {
            "storyboard": True,
            "draw": renderer,
            "captions": True,
            "narrate": False,
            "assemble": ffmpeg,
            "transcribe": False,
        },
        "missing": []
        if ffmpeg
        else [
            {
                "tool": "ffmpeg",
                "route": "assemble",
                "reason": FFMPEG_ABSENT,
                "setup_hint": "Approve and install a static FFmpeg build, then put its directory on PATH.",
            }
        ],
        "can_render": bool(ffmpeg and renderer),
        "encoder": "libx264" if ffmpeg else "",
        "hardware_encode": False,
        "installed_by_this_platform": False,
        "checked_at": NOW,
        "cost_inr": 0.0,
        "registry": {},
        "ffmpeg": {
            "tool": "ffmpeg",
            "provider_id": "ffmpeg",
            "available": ffmpeg,
            "reason": "" if ffmpeg else FFMPEG_ABSENT,
            "path": r"C:\tools\ffmpeg\bin\ffmpeg.exe" if ffmpeg else "",
            "version": "ffmpeg version 7.1" if ffmpeg else "",
            "encoders": ["libx264", "aac"] if ffmpeg else [],
            "encoder": "libx264" if ffmpeg else "",
            "hardware_encoder": False,
            "evidence": [],
            "setup_hint": ""
            if ffmpeg
            else "Approve and install a static FFmpeg build, then put its directory on PATH.",
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
        "piper": {
            "tool": "piper",
            "provider_id": "piper",
            "available": False,
            "reason": "piper is not on PATH on this machine",
            "voices": [],
            "evidence": [],
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
        "whisper": {
            "tool": "whisper-cpp",
            "provider_id": "whisper-cpp",
            "available": False,
            "reason": "whisper-cli is not on PATH on this machine",
            "models": [],
            "evidence": [],
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
        "graphics": {
            "tool": "graphics",
            "provider_id": "local-graphics",
            "available": renderer,
            "renderer": "local",
            "engine": "chromium-headless",
            "playwright": renderer,
            "browser_exe": r"C:\ms-playwright\chrome.exe" if renderer else "",
            "reason": "" if renderer else RENDERER_ABSENT,
            "free_mb": 4000.0,
            "min_free_mb": 1500,
            "evidence": [],
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
    }


def _video_ready(monkeypatch, tmp_path, *, ffmpeg: bool = False, renderer: bool = True):
    """The video page with its two probes answered by the test, and the app that owns the job queue.

    ``render.probe`` is patched as well as ``tools.capabilities`` because the frames stage and the plan
    read the renderer, not the ffmpeg entry, and the real one walks PATH and measures free RAM. The app is
    returned rather than the bare client of :func:`_ready` because one of these presses is queued: the job
    lives on the app, and a test of a queued write has to read the job the worker finished.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    ids = _seed_studio(settings)
    monkeypatch.setattr(
        video_tools,
        "capabilities",
        lambda *args, **kwargs: _video_probe(ffmpeg=ffmpeg, renderer=renderer),
    )
    monkeypatch.setattr(
        media_render,
        "probe",
        lambda *args, **kwargs: {
            "engine": "chromium-headless",
            "renderer": "local",
            "available": renderer,
            "playwright": renderer,
            "reason": "" if renderer else RENDERER_ABSENT,
            "free_mb": 4000.0,
            "min_free_mb": 1500,
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
    )
    app = create_app(settings)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    _login(client)
    return settings, app, client, ids


def _video_row(settings: Settings, project_id: str) -> dict:
    conn = connect(settings.database_file)
    try:
        row = conn.execute(
            "SELECT * FROM video_projects WHERE project_id = ?", (project_id,)
        ).fetchone()
    finally:
        conn.close()
    return {} if row is None else {key: row[key] for key in row.keys()}


def _video_scene_rows(settings: Settings, project_id: str) -> list[dict]:
    conn = connect(settings.database_file)
    try:
        rows = conn.execute(
            "SELECT * FROM video_scenes WHERE project_id = ? ORDER BY position", (project_id,)
        ).fetchall()
    finally:
        conn.close()
    return [{key: row[key] for key in row.keys()} for row in rows]


def _project_cell(html: str, project_id: str) -> str:
    """One projects-table row, from the id printed under its title to the end of its ``<tr>``.

    The Next cell is what these tests are about, and it is the last one in the row, so slicing this way
    means an assertion cannot be satisfied by the same words appearing in another project's row.
    """
    assert f">{project_id}<" in html, "the project is not in the table at all"
    return html.split(f">{project_id}<", 1)[1].split("</tr>", 1)[0]


def _finished(app, location: str, *, limit: int = 900):
    """Follow a queued job to its end: the work runs on the queue's thread, not this one."""
    queue = app.extensions["lexbrief"]["jobs"]
    job = queue.get(location.split("/jobs/")[-1])
    assert job is not None, "the panel redirected to a job that does not exist"
    for _ in range(limit):
        if not job.running:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job.id} never finished ({job.error or job.message})")


def _opened(client, item_id: str, fmt: str = "") -> tuple[str, str]:
    """Press open once and hand back ``(project_id, flash)``.

    The id is derived, not guessed -- :func:`lexbrief.video.studio.project_identity` is the same function
    the route calls, so a test cannot pass by inventing an id the panel would never write.
    """
    message, level = _flash(
        _press(
            client, "/studio/video/open", {"item": item_id, "format": fmt}, page="/studio/video"
        )
    )
    assert level == "ok", message
    expected = video_studio.project_identity(
        item_id=item_id, template=fmt or video_storyboard.DEFAULT_FORMAT
    )
    assert expected in message, message
    return expected, message


def test_the_open_press_files_the_row_the_command_would_write(monkeypatch, tmp_path):
    """``video.cmd open --item … --apply`` as a button: one derived row, a copy first, and no film.

    The two presses are the two branches the module has. A first one creates; a second re-stamps the same
    row -- ``open_project`` has no unchanged branch to skip, unlike the SEO record above it -- so the copy
    is spent again and the flash says the row was already exactly this rather than claiming new work.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    before = _table_counts(settings)
    copies = _backup_copies(settings)
    pid, message = _opened(client, ids["first"])
    assert "project created" in message, message
    assert "16:9" in message and "90s target" in message, message
    assert "Nothing to draw yet" in message, message
    assert "Backup first:" in message and _backup_copies(settings)[-1] in message, message
    row = _video_row(settings, pid)
    assert row["item_id"] == ids["first"]
    assert row["template"] == video_storyboard.DEFAULT_FORMAT
    assert (row["status"], row["render_state"]) == ("planned", "not_attempted")
    assert row["aspect"] == "16:9" and float(row["target_seconds"]) == 90.0
    assert row["title"] == "High Court orders a refund in the Rural Machinery case", (
        "the project is named after the stored article, not after a timestamp"
    )
    after = _table_counts(settings)
    assert after["video_projects"] == before["video_projects"] + 1
    for table in ("content_items", "content_states", "seo_records", "media_assets", "video_scenes"):
        assert after[table] == before[table], f"{table} moved on an open press"
    assert len(copies) + 1 == len(_backup_copies(settings)), "a write takes a verified copy first"
    entry = next(
        record
        for record in read_actions(settings)
        if record.get("action") == "video" and record.get("status") == "project-created"
    )
    assert entry["project_id"] == pid and entry["backup"] in _backup_copies(settings)
    assert app.extensions["lexbrief"]["jobs"].active() is None, "opening a row is not queued work"

    again, level = _flash(
        _press(client, "/studio/video/open", {"item": ids["first"]}, page="/studio/video")
    )
    assert level == "ok", again
    assert "project existing" in again and "already exactly this" in again, again
    assert _table_counts(settings)["video_projects"] == after["video_projects"], (
        "a second press re-reads the row; it does not open a twin"
    )
    assert len(_backup_copies(settings)) == len(copies) + 2, (
        "the row is re-stamped on every press, so every press is behind a copy"
    )

    # The one way this route reaches ``updated`` without a --title/--seconds box: the article the row was
    # named after changes underneath it, which is what the command's own flags can also do.
    conn = connect(settings.database_file)
    try:
        conn.execute(
            "UPDATE content_items SET title = ? WHERE item_id = ?",
            ("Renamed after the project opened", ids["first"]),
        )
        conn.commit()
    finally:
        conn.close()
    moved, level = _flash(
        _press(client, "/studio/video/open", {"item": ids["first"]}, page="/studio/video")
    )
    assert level == "ok", moved
    assert "project updated" in moved and "title" in moved, moved
    assert _video_row(settings, pid)["title"] == "Renamed after the project opened", (
        "the press takes the title from the stored article, which is the whole reason it has one"
    )
    assert len(_backup_copies(settings)) == len(copies) + 3


def test_an_open_press_refuses_from_the_module_and_spends_nothing_on_no_piece(monkeypatch, tmp_path):
    """Both refusals, and the one place the press is deliberately cheaper than the command.

    An unknown shape is refused with :mod:`lexbrief.video.storyboard`'s own sentence -- the panel does not
    default it quietly, because a vertical short filed as a landscape explainer is a project to throw
    away -- and the copy it already took stays spent, since that is the order the command runs in. A piece
    that was never written is checked *before* the copy: the row cannot exist whatever the probe says, so
    a press on it spends no backup slot, no project row and no log entry beyond the refusal.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    copies = _backup_copies(settings)
    counts = _table_counts(settings)
    message, level = _flash(
        _press(
            client,
            "/studio/video/open",
            {"item": ids["first"], "format": "landscape-tv"},
            page="/studio/video",
        )
    )
    assert level == "error", message
    assert "unknown video format" in message and "landscape-tv" in message, message
    assert "explainer-90s" in message, "the refusal names the shapes this platform really builds"
    assert len(_backup_copies(settings)) == len(copies) + 1, "the copy precedes the module's answer"
    after_format = _backup_copies(settings)
    assert _table_counts(settings)["video_projects"] == counts["video_projects"]
    assert any(
        record.get("status") == "open-refused" for record in read_actions(settings)
    ), "a refused press belongs in the audit trail with its reason"

    gone, level = _flash(
        _press(client, "/studio/video/open", {"item": "itm_never_written"}, page="/studio/video")
    )
    assert level == "error", gone
    assert "itm_never_written" in gone and "no project was opened" in gone, gone
    assert _backup_copies(settings) == after_format, (
        "the shape refusal spent a copy and the nonexistent-piece refusal spent none: that difference is"
        " the one place this press is cheaper than scripts\\video.cmd open, so it has to be measured"
    )
    assert _table_counts(settings) == counts
    assert app.extensions["lexbrief"]["jobs"].active() is None


def test_the_next_column_is_the_button_for_the_stage_it_names(monkeypatch, tmp_path):
    """The change #69d was asked for, read off the page rather than off a fixture.

    Three states of the same row, reached by pressing the page's own controls: an opened project asks for
    its storyboard, a cut one asks for its frames through the *queued* route with the stage as a hidden
    field, and a row whose next step is a read gets no form at all. ``next_stage`` is the branch
    :func:`lexbrief.video.studio._next_action` took when it wrote the sentence, so the button and the
    command underneath it cannot disagree -- and the command is still printed, because the button is that
    command and an owner reading a screenshot should be able to type it.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    piece = ids["first"]
    empty = client.get(f"/studio/video?item={piece}").text
    assert "No video project stored for this piece" in empty
    assert 'action="/studio/video/open"' in empty and "open a project" in empty
    for spec in video_storyboard.formats():
        assert f'<option value="{spec["id"]}"' in empty, f"{spec['id']} is not on the form it names"
    assert 'name="title"' not in empty and 'name="seconds"' not in empty, (
        "the module takes the title from the article and the length from the shape; a box for either "
        "would put the panel's opinion into the project that records it"
    )

    pid, _ = _opened(client, piece)
    cell = _project_cell(client.get(f"/studio/video?item={piece}").text, pid)
    assert 'action="/studio/video/storyboard"' in cell and "cut the storyboard" in cell
    assert f'name="project" value="{pid}"' in cell
    assert "video.py storyboard --project" in cell, "the button has to stay readable as its own command"
    assert 'action="/studio/video/run"' not in cell, "nothing is cut yet, so no stage may be queued"

    _flash(_press(client, "/studio/video/storyboard", {"project": pid}, page="/studio/video"))
    cell = _project_cell(client.get(f"/studio/video?item={piece}").text, pid)
    assert 'action="/studio/video/run"' in cell and "draw the frames" in cell
    assert 'name="stages" value="frames"' in cell, "the press sends the stage, not a second opinion"
    assert "video.py frames --project" in cell
    assert 'action="/studio/video/storyboard"' not in cell, "a cut board is not cut again by the page"

    # The third state: the film is filed, so the next step is a read and the cell is text.
    def finished(conn, *args, **kwargs):
        return {
            "kind": "video-status",
            "count": 1,
            "made_at": NOW,
            "cost_inr": 0.0,
            "routes": dict(_video_probe()["routes"]),
            "tools": _video_probe(),
            "projects": [
                {
                    "project_id": pid,
                    "item_id": piece,
                    "title": "Reserved appeal",
                    "template": video_storyboard.DEFAULT_FORMAT,
                    "aspect": "16:9",
                    "status": "assembled",
                    "render_state": "ready",
                    "engine": "ffmpeg/libx264",
                    "error": "",
                    "output_path": r"C:\media\film.mp4",
                    "scene_count": 4,
                    "frames_ready": 4,
                    "frames_on_disk": 4,
                    "scene_seconds": 88.0,
                    "next": "nothing pending: the film is filed and verified",
                    "next_stage": "",
                }
            ],
        }

    monkeypatch.setattr(panel_module.video_studio, "status", finished)
    cell = _project_cell(client.get(f"/studio/video?item={piece}").text, pid)
    assert "nothing pending" in cell
    assert "<form" not in cell, "a read is not a stage, so the column stays text"


def test_a_storyboard_press_files_the_scenes_the_cut_produced(monkeypatch, tmp_path):
    """The press is ``video.cmd storyboard --project … --apply``, and the rows are the proof.

    Scene count, the stored status, the manifest beside the rows, one copy spent, and the warning the cut
    itself raised -- all of it the module's, because the panel calls the stage and prints its report.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    piece = ids["first"]
    pid, _ = _opened(client, piece)
    copies = _backup_copies(settings)
    counts = _table_counts(settings)
    message, level = _flash(
        _press(client, "/studio/video/storyboard", {"project": pid}, page="/studio/video")
    )
    assert level == "ok", message
    scenes = _video_scene_rows(settings, pid)
    assert scenes, f"the flash promised a cut and the table is empty: {message}"
    assert f"{len(scenes)} scene(s) totalling" in message, message
    assert pid in message and "Backup first:" in message, message
    row = _video_row(settings, pid)
    assert (row["status"], row["render_state"]) == ("storyboarded", "planned")
    assert json.loads(str(row["manifest_json"] or "{}")).get("scenes"), "no manifest filed with the rows"
    assert [int(scene["position"]) for scene in scenes] == list(range(1, len(scenes) + 1))
    assert all(scene["text"] for scene in scenes), "a scene row with no words is a card with nothing on it"
    after = _table_counts(settings)
    assert after["video_scenes"] == counts["video_scenes"] + len(scenes)
    for table in ("content_items", "content_states", "seo_records", "media_assets"):
        assert after[table] == counts[table], f"{table} moved on a storyboard press"
    assert len(_backup_copies(settings)) == len(copies) + 1
    entry = next(
        record for record in read_actions(settings) if record.get("status") == "storyboarded"
    )
    assert entry["project_id"] == pid and entry["item_id"] == piece
    assert entry["backup"] in _backup_copies(settings) and entry["scenes"] == len(scenes)
    cell = _project_cell(client.get(f"/studio/video?item={piece}").text, pid)
    assert f"0/{len(scenes)} drawn" in cell, (
        "the row counts its own frames: a board that was just cut has scenes and no pictures yet"
    )


def test_a_storyboard_press_reports_a_blocked_board_and_keeps_the_copy_it_spent(monkeypatch, tmp_path):
    """A piece with nothing written on it cannot be cut, and the press says so in the module's words.

    The copy is not refunded: :func:`lexbrief.video.studio.storyboard_stage` still writes the project row,
    and the row it writes is the reason the board is blocked -- so the copy protects a real change, which
    is exactly what it was taken for.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    piece = _bare_piece(settings)
    pid, _ = _opened(client, piece)
    copies = _backup_copies(settings)
    message, level = _flash(
        _press(client, "/studio/video/storyboard", {"project": pid}, page="/studio/video")
    )
    assert level == "warn", message
    assert "the board is blocked" in message and "nothing to storyboard" in message, message
    fresh = [name for name in _backup_copies(settings) if name not in copies]
    assert len(fresh) == 1 and fresh[0] in message, (
        "a blocked board is still a write -- the project row now carries the reason -- so the press keeps"
        f" its copy and names it: {fresh}"
    )
    assert _video_scene_rows(settings, pid) == [], "a blocked board files no scenes"
    row = _video_row(settings, pid)
    assert row["status"] == "blocked" and "nothing to storyboard" in str(row["error"]), row
    assert any(
        record.get("status") == "storyboard-blocked" for record in read_actions(settings)
    ), "the refusal is an outcome, so it is logged as one"
    cell = _project_cell(client.get(f"/studio/video?item={piece}").text, pid)
    assert "nothing to storyboard" in cell, "the page prints the stored reason, not a generic one"


def test_a_storyboard_press_for_a_project_that_was_never_opened_spends_no_backup(monkeypatch, tmp_path):
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    _opened(client, ids["first"])
    copies = _backup_copies(settings)
    counts = _table_counts(settings)
    message, level = _flash(
        _press(client, "/studio/video/storyboard", {"project": "vid_never"}, page="/studio/video")
    )
    assert level == "error", message
    assert "vid_never" in message and "nothing was cut" in message, message
    assert "Open a project for the piece first" in message, message
    assert _backup_copies(settings) == copies, "the CLI looks the row up before it copies, and so does this"
    assert _table_counts(settings) == counts


def test_a_run_press_refuses_from_the_plan_before_the_queue_exists(monkeypatch, tmp_path):
    """The honest refusal #69d was written to ask for, tested with both local tools reported absent.

    Every stage answers with the plan's own ``reason`` -- the panel quotes it rather than inventing a
    stage-to-route table of its own -- and the press spends nothing at all: no job, no backup, no scene
    row, no media row, no process. That ordering is the whole point of gating on ``plan_run``: a job that
    starts and stops itself is an owner watching a spinner to learn their machine has no FFmpeg.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path, renderer=False)
    piece = ids["first"]
    pid, _ = _opened(client, piece)
    _flash(_press(client, "/studio/video/storyboard", {"project": pid}, page="/studio/video"))
    copies = _backup_copies(settings)
    counts = _table_counts(settings)
    conn = connect(settings.database_file)
    try:
        plan = {
            str(step["stage"]): step
            for step in video_studio.plan_run(
                conn, pid, settings=settings, stages=["frames", "assemble"]
            )["stages"]
        }
    finally:
        conn.close()
    assert plan["frames"]["can"] is False and plan["assemble"]["can"] is False
    assert plan["frames"]["reason"] == RENDERER_ABSENT, plan["frames"]

    for stage in ("frames", "assemble"):
        reply = _press(
            client, "/studio/video/run", {"project": pid, "stages": stage}, page="/studio/video"
        )
        assert "/jobs/" not in reply.headers["Location"], "a shut route queued a job anyway"
        message, level = _flash(reply)
        assert level == "warn", message
        assert "not queued, because this machine cannot finish the job" in message, message
        assert f"{stage} —" in message, message
        assert plan[stage]["reason"] in message, "the refusal is the probe's sentence, not the panel's"
        assert "Nothing was spent: no job, no backup, no frame drawn, no process started." in message
    assert _backup_copies(settings) == copies, "a refusal spends a backup slot"
    assert _table_counts(settings) == counts, "a refused run wrote a row"
    assert app.extensions["lexbrief"]["jobs"].active() is None
    refused = [
        record for record in read_actions(settings) if record.get("status") == "run-refused"
    ]
    assert len(refused) == 2, refused
    # ``read_actions`` answers newest-first, so the two refusals cannot be zipped onto the two presses.
    # What has to hold is that each shut stage left its own line naming this project and itself.
    for stage in ("frames", "assemble"):
        assert any(
            pid in str(record["detail"])
            and f"{stage}:" in str(record["detail"])
            and plan[stage]["reason"] in str(record["detail"])
            for record in refused
        ), f"the log did not say {stage} was shut for {pid}: {refused}"


def test_a_run_press_queues_the_plan_and_the_job_reports_its_own_rows(monkeypatch, tmp_path):
    """The queued half: one job at a time, its own copy, its own report, its own page.

    ``preview`` is the stage pressed here because it is the one that always answers *can* -- it writes one
    HTML file and reaches no browser and no encoder, so the test proves the queue, the backup and the
    report without depending on what this laptop has installed. The stages that do need a tool are refused
    above, which is the other half of the same route.
    """
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path, ffmpeg=True)
    piece = ids["first"]
    pid, _ = _opened(client, piece)
    _flash(_press(client, "/studio/video/storyboard", {"project": pid}, page="/studio/video"))
    copies = _backup_copies(settings)
    reply = _press(
        client, "/studio/video/run", {"project": pid, "stages": "preview"}, page="/studio/video"
    )
    assert reply.status_code == 302 and "/jobs/" in reply.headers["Location"], _flash(reply)[0]
    job = _finished(app, reply.headers["Location"])
    assert job.status == "ok", job.error
    assert job.kind == "video-run"
    assert job.title == f"Run the preview stage(s) of {pid}", job.title
    result = dict(job.result or {})
    assert result["project_id"] == pid and result["item_id"] == piece
    assert result["backup"] in _backup_copies(settings), "the copy is taken inside the job, before stages"
    assert len(_backup_copies(settings)) == len(copies) + 1
    assert result["back"] == "studio_video" and result["stopped_at"] == ""
    assert "preview" in result["summary"], result
    lines = "\n".join(str(line) for line in list(result["lines"] or []))
    assert pid in lines and "stage" in lines.lower(), "the job page repeats the CLI's own report"
    path = Path(str(result.get("preview_path") or video_frames.default_preview_path(pid, settings=settings)))
    assert path.is_file(), f"the job claimed a preview the disk does not have: {path}"
    screen = client.get(f"/jobs/{job.id}").text
    assert "Back to the video engine" in screen and pid in screen
    entry = next(record for record in read_actions(settings) if record.get("status") == "run")
    assert entry["project_id"] == pid and entry["backup"] == result["backup"]
    assert "preview" in str(entry["detail"])
    assert app.extensions["lexbrief"]["jobs"].active() is None, "a finished job leaves the queue open"
    cell = _project_cell(client.get(f"/studio/video?item={piece}").text, pid)
    assert "draw the frames" in cell, "the next step moved on, as the module's own branch says it should"


def test_a_run_press_for_a_project_that_was_never_opened_answers_a_flash_not_a_job(
    monkeypatch, tmp_path
):
    """Two ways this press has nothing to plan over, and neither of them reaches the queue."""
    settings, app, client, ids = _video_ready(monkeypatch, tmp_path)
    copies = _backup_copies(settings)
    counts = _table_counts(settings)
    reply = _press(
        client, "/studio/video/run", {"project": "vid_never", "stages": "frames"}, page="/studio/video"
    )
    assert "/jobs/" not in reply.headers["Location"]
    message, level = _flash(reply)
    assert level == "error" and "vid_never" in message, message
    assert "nothing was queued" in message, message
    assert app.extensions["lexbrief"]["jobs"].active() is None

    blank = _press(client, "/studio/video/run", {"stages": "frames"}, page="/studio/video")
    assert "/jobs/" not in blank.headers["Location"]
    assert "(none chosen)" in _flash(blank)[0], _flash(blank)[0]
    assert _backup_copies(settings) == copies and _table_counts(settings) == counts


# -- the learner's queue, and the three answers an owner may give it (#69e) -----------------


def _words(count: int, *, start: int = 1) -> str:
    return " ".join(f"word{start + index}" for index in range(count))


def _draft(
    *,
    headline: int,
    lead: int,
    what: int,
    why: int,
    paragraphs: int,
    sentences: int,
    points: int,
    caveats: int,
) -> dict[str, str]:
    """Version fields whose *measured* numbers come out as the counts asked for.

    The builder is the shape ``tests/test_analytics_learning.py`` seeds with, for the same reason: the
    learner measures stored text, so a fixture that wrote measured counts straight into
    ``content_versions`` would test these pages against a row no production path can produce.
    """
    per_sentence = max(1, lead // max(1, sentences))
    lead_text = "".join(
        _words(per_sentence, start=700 + index) + ". " for index in range(sentences)
    ).strip()
    blocks = [
        _words(max(10, what // paragraphs), start=1000 + index * 60) for index in range(paragraphs)
    ]
    return {
        "headline": _words(headline, start=20),
        "lead": lead_text,
        "what_happened": "\n\n".join(blocks),
        "body": lead_text + "\n\n" + "\n\n".join(blocks),
        "why_it_matters": _words(why, start=400),
        "key_points_json": json.dumps([_words(9, start=500 + index) for index in range(points)]),
        "caveats_json": json.dumps([_words(8, start=600 + index) for index in range(caveats)]),
        "source_article_ids_json": "[]",
    }


#: Two owner rewrites of the seeded agent drafts -- ``MINIMUM_PIECES`` is two, so this is the smallest
#: sample the learner will build a batch on, and the numbers are nothing like the drafts on purpose.
FIRST_EDITS = (
    _draft(headline=11, lead=52, what=240, why=95, paragraphs=4, sentences=2, points=5, caveats=3),
    _draft(headline=12, lead=51, what=239, why=96, paragraphs=5, sentences=2, points=6, caveats=3),
)

#: A second pass over the same two pieces, long enough again to move every field a second time.
SECOND_EDITS = (
    _draft(headline=19, lead=92, what=420, why=170, paragraphs=7, sentences=4, points=8, caveats=5),
    _draft(headline=20, lead=95, what=430, why=175, paragraphs=8, sentences=4, points=9, caveats=5),
)


def _owner_writes(
    settings: Settings, ids: dict[str, str], drafts: tuple[dict[str, str], ...], reason: str
) -> None:
    """Append one owner version to each seeded piece, which is the only evidence the learner reads."""
    conn = connect(settings.database_file)
    try:
        store = ContentStore(conn)
        for item_id, draft in zip((ids["first"], ids["second"]), drafts):
            store.add_version(
                item_id, author="owner", model="", prompt_version="", reason=reason, **draft
            )
        conn.commit()
    finally:
        conn.close()


def _filed(settings: Settings, *, field: str = "", batch: str = "") -> list[dict]:
    """The ledger as the page reads it, through the learner's own query rather than a copy of it."""
    conn = connect(settings.database_file)
    try:
        rows = [dict(row) for row in learning.diffs(conn, limit=learning.ALL_ROWS)]
    finally:
        conn.close()
    return [
        row
        for row in rows
        if (not field or row["field"] == field) and (not batch or row["batch"] == batch)
    ]


def _one(settings: Settings, field: str, *, batch: str = "") -> dict:
    """One field's diff, and a loud failure if the seed did not produce exactly one."""
    rows = _filed(settings, field=field, batch=batch)
    assert len(rows) == 1, [
        (row["proposal_id"], row["batch"], row["status"]) for row in rows
    ]
    return rows[0]


def _ledger_row(settings: Settings, proposal_id: str) -> dict:
    conn = connect(settings.database_file)
    try:
        found = conn.execute(
            "SELECT * FROM profile_proposals WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
    finally:
        conn.close()
    assert found is not None, f"{proposal_id} left the ledger"
    return dict(found)


def _live_voice(settings: Settings) -> dict[str, list[int]]:
    """The bands the generator is actually asked for, which is what an approval is a claim about."""
    conn = connect(settings.database_file)
    try:
        return {key: list(value) for key, value in profiles.voice(conn)["fields"].items()}
    finally:
        conn.close()


def _memory(settings: Settings) -> dict[str, int]:
    conn = connect(settings.database_file)
    try:
        return dict(learning.summary(conn)["memory"])
    finally:
        conn.close()


def _diffs_ready(monkeypatch, tmp_path, *, admin: str = "editor"):
    """The analytics page over a ledger the learner filed itself, with a signed-in name to answer it.

    Nothing is hand-inserted. ``minimum_n=1`` is the one liberty the fixture takes, and it is the flag
    ``scripts\\analytics.cmd propose`` exposes for exactly this situation; ``propose`` is the verb the
    automation may run unattended, which is why the three presses below are the ones under test.
    """
    settings = _settings(monkeypatch, tmp_path)
    auth.create_admin(settings, admin, PASSWORD, totp_secret="")
    ids = _seed_studio(settings)
    _owner_writes(settings, ids, FIRST_EDITS, "the owner rewrote it in the review queue")
    conn = connect(settings.database_file)
    try:
        filed = learning.propose(conn, minimum_n=1, apply=True, batch_id="bat_seeded")
    finally:
        conn.close()
    assert filed["written"], [entry["field"] for entry in filed["held"]]
    client = _client(settings)
    _login_as(client, admin)
    return settings, client, ids


def _login_as(client, admin_id: str) -> None:
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": admin_id, "password": PASSWORD},
    )
    assert response.status_code == 302, f"{admin_id} could not sign in"


def _answered(client, verdict: str, proposal_id: str, reason: str = "") -> tuple[str, str]:
    """Press one verdict and hand back ``(flash, level)``, asserting nothing about either."""
    reply = _press(
        client,
        f"/studio/analytics/{verdict}",
        {"proposal": proposal_id, "reason": reason},
        page="/studio/analytics",
    )
    return _flash(reply)


def _approved(client, proposal_id: str, reason: str = "the desk settled on this") -> str:
    message, level = _answered(client, "approve", proposal_id, reason)
    assert level == "ok", message
    return message


def _diff_cell(html: str, proposal_id: str) -> str:
    """One diff's row on the page, from its anchor to the next row's or the list's end.

    Every row prints the same three routes, so an assertion against the whole page can only prove the
    page contains a word somewhere. These tests are about *this* diff's buttons.

    ``split`` hands back the text that follows each anchor, so ``parts[i]`` is row ``i`` itself -- up to
    the ``<li`` that opens the next one, which is why the cut is taken before ``</ul>`` rather than
    after it.
    """
    parts = html.split('id="diff-')
    index = next(
        (step for step, part in enumerate(parts) if part.startswith(f"{proposal_id}\"")), None
    )
    assert index is not None, "the diff is not on the page at all"
    return parts[index].split("<li", 1)[0]


def test_the_diffs_card_prints_the_queue_the_command_reads(monkeypatch, tmp_path):
    """The card is ``diff_lines`` rendered, with two answers for every row that is still waiting.

    The buttons are counted rather than searched for: nine diffs, each offering approve and reject, is a
    number the template can only reach by printing both forms once per proposed row.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    rows = _filed(settings)
    assert len(rows) >= 2, [row["field"] for row in rows]
    assert {row["status"] for row in rows} == {"proposed"}
    page = client.get("/studio/analytics").text
    assert f"{len(rows)} of {len(rows)} filed diff(s) shown" in page
    head = _one(settings, "headline_words")
    printed = learning.diff_lines(head)
    for anchor in ("id=" + '"diff-' + head["proposal_id"], printed[0].lstrip()):
        assert anchor in page, anchor
    assert "measured by: words in content_versions.headline" in page, "the module's own lines are not on the page"
    assert "headline length:" in page and head["proposal_id"] in page
    forms = page.count('<input type="hidden" name="proposal" value=')
    assert forms == 2 * len(rows), f"{forms} forms for {len(rows)} waiting diffs"
    assert page.count('action="/studio/analytics/approve"') == len(rows)
    assert page.count('action="/studio/analytics/reject"') == len(rows)
    assert "/studio/analytics/reverse" not in page, (
        "nothing has been approved, so the page is offering a button the module refuses"
    )
    assert 'name="reason"' in page, "an owner may say why without leaving the page"


def test_reading_a_filled_ledger_changes_no_row_anywhere(monkeypatch, tmp_path):
    """The read-only promise, re-measured where the first sweep could not see it.

    ``test_reading_every_studio_page_changes_no_row_anywhere`` runs on a database with no diffs, which is
    precisely the state that hides a write inside a query over ``profile_proposals`` and
    ``editorial_profiles`` -- the same class of defect #122 found in ``controls.state()``, one table away
    from this one. Twice, because a first read that seeds leaves a second read clean.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    before = _table_counts(settings)
    assert before["profile_proposals"] >= 2
    assert before["editorial_profiles"] == 0, "propose files diffs; only an approval writes a profile"
    for _ in range(2):
        assert client.get("/studio/analytics").status_code == 200
        assert client.get("/studio/analytics?proposal=prp_never_written").status_code == 200
    assert _table_counts(settings) == before, "the diffs card wrote while it read"


def test_the_approve_press_makes_the_number_live_and_touches_nothing_else(monkeypatch, tmp_path):
    """``analytics.cmd approve prp_… --actor NAME --apply`` as a button, with the module's own writes.

    The row, the live voice, the audit line and the copy are four separate records of one decision, and
    all four have to agree: ``applied_json`` is what :func:`set_fields` returned rather than what the
    panel hoped, and no content row moves because a style was approved.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    head = _one(settings, "headline_words")
    counts = _table_counts(settings)
    assert _live_voice(settings)["headline_words"] == head["from"], "the diff is against what is live"
    copies = _backup_copies(settings)
    reply = _press(
        client,
        "/studio/analytics/approve",
        {"proposal": head["proposal_id"], "reason": "longer headlines, as the edits showed"},
        page="/studio/analytics",
    )
    message, level = _flash(reply)
    assert level == "ok", message
    assert head["proposal_id"] in message and "approve by editor" in message, message
    assert "headline length is now" in message, message
    assert "Backup first:" in message and _backup_copies(settings)[-1] in message, message
    assert f"proposal={head['proposal_id']}" in reply.headers["Location"]
    assert len(_backup_copies(settings)) == len(copies) + 1

    row = _ledger_row(settings, head["proposal_id"])
    assert row["status"] == "approved" and row["actor"] == "editor"
    decision = json.loads(row["detail_json"])["decision"]
    assert decision["verdict"] == "approve" and decision["was_status"] == "proposed"
    assert decision["reason"] == "longer headlines, as the edits showed"
    applied = json.loads(row["applied_json"])
    assert applied["changed"] == ["headline_words"], applied
    assert applied["before"]["headline_words"] == head["from"]
    assert applied["after"]["headline_words"] == head["to"]
    assert applied["actor"] == "editor" and applied["batch"] == "bat_seeded"
    assert _live_voice(settings)["headline_words"] == head["to"]

    after = _table_counts(settings)
    assert after["editorial_profiles"] == 1, "an approval is the only thing here that makes a profile row"
    assert after["profile_proposals"] == counts["profile_proposals"], (
        "deciding a diff updates its row; it does not add one"
    )
    for table in ("content_items", "content_versions", "content_states", "seo_records",
                  "media_assets", "video_projects", "evidence_claims"):
        assert after[table] == counts[table], f"{table} moved because a house style was approved"

    entry = next(
        record for record in read_actions(settings) if record.get("status") == "approve"
    )
    assert entry["action"] == "analytics" and entry["actor"] == "editor"
    assert entry["proposal_id"] == head["proposal_id"] and entry["field"] == "headline_words"
    assert entry["batch_id"] == "bat_seeded" and entry["backup"] == _backup_copies(settings)[-1]
    assert "longer headlines" in entry["detail"], entry

    screen = client.get(f"/studio/analytics?proposal={head['proposal_id']}").text
    cell = _diff_cell(screen, head["proposal_id"])
    assert "approved" in cell and "/studio/analytics/reverse" in cell, cell[:200]
    assert "That decision wrote headline_words to the profile" in cell, cell
    assert "/studio/analytics/approve" not in cell and "/studio/analytics/reject" not in cell, (
        "a decided diff still offered an answer"
    )
    assert screen.count("todo-row diff-row decided") == 1, "only the row just answered is marked"


def test_the_reject_press_writes_the_status_and_leaves_the_voice_alone(monkeypatch, tmp_path):
    """A refusal is a smaller write than an approval, and the page says which one it just did."""
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    head = _one(settings, "headline_words")
    counts = _table_counts(settings)
    before = _live_voice(settings)
    memory = _memory(settings)
    copies = _backup_copies(settings)
    message, level = _answered(
        client, "reject", head["proposal_id"], "too long for the feed"
    )
    assert level == "ok", message
    assert "reject by editor" in message and "stays exactly as the profile has it" in message, message
    assert "Backup first:" in message, message
    assert len(_backup_copies(settings)) == len(copies) + 1

    row = _ledger_row(settings, head["proposal_id"])
    assert row["status"] == "rejected" and row["actor"] == "editor"
    assert json.loads(row["applied_json"]) == {}, "a rejection wrote a profile"
    assert json.loads(row["detail_json"])["decision"]["reason"] == "too long for the feed"
    assert _live_voice(settings) == before, "refusing a diff changed the house style"
    after = _table_counts(settings)
    assert after.get("editorial_profiles", 0) == 0, "no profile row exists on a machine that has approved nothing"
    assert _memory(settings) == memory, (
        "rejecting a diff marked the owner edits it rested on; they are still unread"
    )
    cell = _diff_cell(client.get("/studio/analytics").text, head["proposal_id"])
    assert "rejected" in cell and "no answer left to give" in cell, cell
    for verdict in ("approve", "reject", "reverse"):
        assert f"/studio/analytics/{verdict}" not in cell, f"a decided diff offered {verdict} again"


def test_a_second_answer_to_a_decided_diff_is_the_module_s_refusal(monkeypatch, tmp_path):
    """The page does not hide a second press and does not soften what the module says about one.

    The copy is spent, because the console spends it too: ``_cmd_decide`` tests the name and the ledger
    before it backs up, and only then asks ``decide`` -- so an id that is real but already decided has
    already cost a copy by the time it is refused. Claiming otherwise would be the panel writing checks
    the command does not cash.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    head = _one(settings, "headline_words")
    _approved(client, head["proposal_id"])
    voice = _live_voice(settings)
    copies = _backup_copies(settings)
    message, level = _answered(
        client, "approve", head["proposal_id"], "again"
    )
    assert level == "warn", message
    assert "is already approved" in message, message
    assert "cannot be approved again" in message, message
    assert "run propose again to ask about this field" in message, "the module's own way forward"
    assert _backup_copies(settings)[-1] in message, "the copy the press spent is named in the refusal"
    assert len(_backup_copies(settings)) == len(copies) + 1
    assert _ledger_row(settings, head["proposal_id"])["status"] == "approved"
    assert _live_voice(settings) == voice

    again, refused = _answered(client, "reject", head["proposal_id"])
    assert refused == "warn" and "is already approved" in again, again
    assert _table_counts(settings)["profile_proposals"] == len(_filed(settings))


def test_the_reverse_press_puts_back_the_number_the_row_recorded(monkeypatch, tmp_path):
    """Reversal reads ``from_value`` off the row, so the page can undo an approval months late.

    The band that comes back is the one in the ledger rather than the registry's default, which is the
    distinction the column exists for -- so the test asserts the stored ``from_value`` rather than
    ``profiles.defaults()``.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    head = _one(settings, "headline_words")
    was = list(head["from"])
    _approved(client, head["proposal_id"])
    assert _live_voice(settings)["headline_words"] == head["to"]
    counts = _table_counts(settings)
    copies = _backup_copies(settings)
    message, level = _answered(
        client, "reverse", head["proposal_id"], "the desk changed its mind"
    )
    assert level == "ok", message
    assert "reverse by editor" in message and "went back from" in message, message
    assert "read off this row" in message.replace("’s", "'s"), message
    assert len(_backup_copies(settings)) == len(copies) + 1

    row = _ledger_row(settings, head["proposal_id"])
    assert row["status"] == "reversed" and row["actor"] == "editor"
    applied = json.loads(row["applied_json"])
    assert applied["after"]["headline_words"] == was, "the number that came back was not the row's own"
    assert applied["changed"] == ["headline_words"], applied
    assert _live_voice(settings)["headline_words"] == was

    after = _table_counts(settings)
    assert after["profile_proposals"] == counts["profile_proposals"]
    for table in ("content_items", "content_versions", "content_states", "seo_records"):
        assert after[table] == counts[table]
    cell = _diff_cell(client.get("/studio/analytics").text, head["proposal_id"])
    assert "reversed" in cell and "/studio/analytics/reverse" not in cell, cell


def test_an_approval_a_later_approval_overtook_offers_no_reverse_button(monkeypatch, tmp_path):
    """``applied_since`` decides the button, so the page cannot offer what the command refuses.

    The second batch is real evidence -- another owner version on each piece, filed under its own batch
    id -- because the only way to hold a superseded approval is to approve the same field twice. The
    clock is then waited out: ``decided_at`` is second-resolution and the module's comparison is
    inclusive on purpose, so two approvals in the same second refuse each other both ways and prove
    nothing about ordering.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    first = _one(settings, "headline_words")
    _approved(client, first["proposal_id"])
    _owner_writes(settings, ids, SECOND_EDITS, "the owner went over the headlines again")
    conn = connect(settings.database_file)
    try:
        again = learning.propose(conn, minimum_n=1, apply=True, batch_id="bat_second")
    finally:
        conn.close()
    later = _one(settings, "headline_words", batch="bat_second")
    assert again["written"], [entry["field"] for entry in again["held"]]
    assert later["from"] == first["to"], "the second diff starts where the approval left the profile"
    time.sleep(1.1)
    _approved(client, later["proposal_id"], "longer still, after the second pass")

    screen = client.get("/studio/analytics").text
    superseded = _diff_cell(screen, first["proposal_id"])
    assert "Superseded:" in superseded and later["proposal_id"] in superseded, superseded
    assert "/studio/analytics/reverse" not in superseded, (
        "the page offered a reversal the module refuses for a superseded diff"
    )
    assert "/studio/analytics/reverse" in _diff_cell(screen, later["proposal_id"])
    assert _ledger_row(settings, first["proposal_id"])["status"] == "approved"

    voice = _live_voice(settings)
    counts = _table_counts(settings)
    copies = _backup_copies(settings)
    message, level = _answered(client, "reverse", first["proposal_id"])
    assert level == "warn", message
    assert "was approved again after this diff" in message, message
    assert later["proposal_id"] in message, "the refusal does not name the decision it would overwrite"
    assert _live_voice(settings) == voice, "a refused reversal moved the house style"
    assert _table_counts(settings) == counts
    assert len(_backup_copies(settings)) == len(copies) + 1, (
        "the console copies before it asks the module, so this page does too"
    )


def test_an_id_that_is_not_in_the_ledger_is_refused_before_anything_is_spent(monkeypatch, tmp_path):
    """The two refusals the command already makes before it spends, kept exactly as they are.

    ``/studio/seo`` and ``/studio/media`` each hold one deliberate difference from their console -- a
    nonexistent id refused before the copy, where the command finds out the expensive way. This page has
    none to keep, because ``analytics.cmd`` already looks the id up first: a made-up diff and a press
    with no diff named cost no backup slot and no row here either.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    counts = _table_counts(settings)
    copies = _backup_copies(settings)
    voice = _live_voice(settings)

    for verdict in ("approve", "reject", "reverse"):
        blank, level = _answered(client, verdict, "")
        assert level == "error", (verdict, blank)
        assert "No diff named" in blank and "no backup was taken" in blank, (verdict, blank)
        unknown, level = _answered(client, verdict, "prp_never_filed")
        assert level == "error", (verdict, unknown)
        assert "prp_never_filed" in unknown and "no backup was taken" in unknown, (verdict, unknown)
        assert "analytics.cmd diffs lists the ids that are" in unknown, unknown

    assert _backup_copies(settings) == copies, "a press that named no real diff spent a backup slot"
    assert _table_counts(settings) == counts
    assert _live_voice(settings) == voice
    refused = [
        record
        for record in read_actions(settings)
        if record.get("action") == "analytics" and str(record.get("status", "")).endswith("-refused")
    ]
    assert len(refused) == 3, [(record["status"], record["detail"]) for record in refused]
    assert all("no such diff in the ledger" in str(record["detail"]) for record in refused), refused
    assert {record["status"] for record in refused} == {
        "approve-refused", "reject-refused", "reverse-refused"
    }, refused
    # A press with nothing named leaves no line, which is the parity this page claims: at a console the
    # same omission is an argparse error, before the script's own logging can run. The unknown id is
    # logged because it names a diff someone believed was there; the blank form named nothing at all.
    assert all("backup" not in record for record in refused), (
        "a refusal that spent no copy logged one anyway"
    )


def test_a_signed_in_machine_name_is_refused_by_the_learner_not_by_the_page(monkeypatch, tmp_path):
    """The panel's only authority for a decision is the name in its session, and the module reads it.

    Nothing here tests ``AUTOMATION_ACTORS`` by name, because the refusal has to keep working when that
    set grows: the sentence below is :func:`lexbrief.content.profiles.require_actor`'s, reached through
    :func:`lexbrief.analytics.learning.require_human`. The point of the test is the ordering -- the name
    is tested before the ledger is read, so an unsigned press costs no copy and no lookup either.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path, admin="learning-agent")
    head = _one(settings, "headline_words")
    counts = _table_counts(settings)
    copies = _backup_copies(settings)
    voice = _live_voice(settings)
    message, level = _answered(client, "approve", head["proposal_id"])
    assert level == "error", message
    assert "approve refused" in message, message
    assert "is a program" in message and "needs the owner" in message, message
    assert _backup_copies(settings) == copies, "an unsigned press spent a backup slot"
    assert _table_counts(settings) == counts
    assert _ledger_row(settings, head["proposal_id"])["status"] == "proposed"
    assert _live_voice(settings) == voice, "a refused approval changed the house style anyway"
    entry = next(
        record
        for record in read_actions(settings)
        if record.get("status") == "approve-refused"
    )
    assert entry["actor"] == "learning-agent" and entry["proposal_id"] == head["proposal_id"]
    assert "actor:" in entry["detail"], entry


def test_the_memory_a_diff_rests_on_is_marked_only_when_nothing_else_cites_it(
    monkeypatch, tmp_path
):
    """Nine approvals, and the marking rule the module owns stays the only thing that moved.

    An owner rewrite is evidence in *every* field's diff, so :func:`learning._mark_feedback` marks it
    only once no still-``proposed`` diff cites it -- otherwise approving the headline would claim the
    same edit had been dealt with while the lead proposal resting on it is still open. The panel prints
    the count ``decide`` returned; it does not compute one.
    """
    settings, client, ids = _diffs_ready(monkeypatch, tmp_path)
    waiting = [row["proposal_id"] for row in _filed(settings)]
    assert len(waiting) >= 3, waiting
    memory = _memory(settings)
    assert memory["total"] and memory["unapplied"] == memory["total"], memory
    for proposal_id in waiting[:-1]:
        _approved(client, proposal_id)
        assert _memory(settings) == memory, (
            "an approval marked a memory row while another open diff still cited the same rewrite"
        )
    message = _approved(client, waiting[-1])
    assert "memory row(s) marked as acted on" in message, message
    settled = _memory(settings)
    assert settled["unapplied"] == 0 and settled["total"] == memory["total"], settled
    assert all(
        _ledger_row(settings, proposal_id)["status"] == "approved" for proposal_id in waiting
    )
    assert set(profiles.FIELDS) <= set(_live_voice(settings)), (
        "the profile stopped answering for a field it owns"
    )
    assert profiles.DERIVED_FIELD in _live_voice(settings), (
        "the ceiling derived from body length has to stay in the voice"
    )


def test_an_empty_ledger_says_what_would_fill_it(monkeypatch, tmp_path):
    """A fresh install reads zero, and the page has to explain the zero rather than dress it up."""
    settings, client = _ready(monkeypatch, tmp_path)
    ids = _seed_studio(settings)
    _login(client)
    page = client.get("/studio/analytics").text
    assert "No diff has been filed for the house profile" in page, "the empty state is missing"
    assert "analytics.cmd propose --apply" in page, "the page names its own way in"
    # The gate is quoted rather than its numbers: the seed stores agent versions only, so the pair
    # count is zero here, but the sentence that explains what would raise it is the point of the card.
    assert "edit pair(s) across" in page, "the empty state does not say what it is measured against"
    assert "An edit an owner makes in the review queue is the only thing" in page, page
    _owner_writes(settings, ids, FIRST_EDITS, "the owner rewrote it in the review queue")
    conn = connect(settings.database_file)
    try:
        learning.propose(conn, minimum_n=1, apply=True, batch_id="bat_seeded")
    finally:
        conn.close()
    rows = _filed(settings)
    filled = client.get("/studio/analytics").text
    assert f"{len(rows)} of {len(rows)} filed diff(s) shown" in filled, filled
    assert "No diff has been filed for the house profile" not in filled, (
        "the empty sentence outlived the rows"
    )
    assert "0 edit pair(s) across" not in filled, "the gate sentence belongs to the empty card only"


# -- #69f: the two presses on the recovery card ---------------------------------------


def _drill_record(settings: Settings) -> str:
    """``data\\backups\\last_drill.txt``, or ``""`` where nothing has written one.

    Read as text rather than through :func:`lexbrief.restore.last_drill` because these tests need to
    distinguish *absent* from *present and empty*, and the reader folds both into ``None``.
    """
    path = Path(settings.backups_root) / "last_drill.txt"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _restore_lines(settings: Settings, status: str) -> list[dict]:
    return [
        record
        for record in read_actions(settings)
        if record.get("action") == "restore" and record.get("status") == status
    ]


def test_the_recovery_card_prints_the_due_verdict_and_offers_both_presses(monkeypatch, tmp_path):
    """The card that named the two commands now carries the two buttons, on both screens.

    ``a copy is due`` is :func:`lexbrief.backup.backup_if_stale` asked as a dry run -- the same call the
    ``ensure`` press makes with ``apply`` left off -- so the verdict an owner reads and the decision the
    button takes come from one place. An empty folder is due; a folder with a copy made a second ago is
    not, and both screens say so because both cards come from :func:`_restore_card`.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    for path, page in (("/", "dashboard"), ("/studio", "studio")):
        html = client.get(path).text
        assert 'action="/restore/drill"' in html, f"{path} has no drill press"
        assert 'action="/restore/ensure"' in html, f"{path} has no ensure press"
        assert f'name="page" value="{page}"' in html, f"{path} does not say where its answer goes"
        assert ">due now<" in html, f"{path} reads an empty folder as nothing owed"
        assert "20 h" in html, f"{path} invented its own allowance instead of printing the module's"
    backup_database(settings, reason="the due check")
    for path in ("/", "/studio"):
        assert ">not yet<" in client.get(path).text, f"{path} still owes a copy it has"


def test_a_drill_press_walks_the_path_and_changes_no_live_row(monkeypatch, tmp_path):
    """The press is ``scripts\\restore.cmd drill``: rebuild a copy, open it, read it, prove nothing else.

    Three claims, each measured rather than argued: no row of the live database moves (every table is
    counted before and after, ``jobs`` among them -- this press answers with a flash, so a job row would
    be the bug); no rotation slot is spent (the copy list is compared by name, #69c's rule); and the
    card's own record is rewritten, which is what makes the flash's "the card re-reads this drill from
    its own record" checkable on the next load instead of a promise.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    backup_database(settings, reason="the copy to drill")
    copies = _backup_copies(settings)
    assert copies, "the seed backup did not land"
    before = _table_counts(settings)

    reply = _press(client, "/restore/drill", {"page": "studio"}, page="/studio")
    message, level = _flash(reply)
    assert level == "ok", message
    assert message.startswith(f"Drilled {copies[-1]}: "), message
    assert "The live database was untouched" in message, message
    assert urlparse(reply.headers["Location"]).path == "/studio", reply.headers["Location"]
    after = _table_counts(settings)
    assert after == before, {
        table: (before.get(table, 0), count) for table, count in after.items() if before.get(table, 0) != count
    }
    assert _backup_copies(settings) == copies, "a drill spent a rotation slot"
    assert "behind live" in message, "the flash owes the owner the gap it measured"

    record = _drill_record(settings)
    assert "ok: yes" in record, record
    assert copies[-1] in record, "the record does not name the copy that was walked"
    assert "pending events" in record, record
    logged = _restore_lines(settings, "drill")
    assert logged and copies[-1] in str(logged[0].get("detail")), logged

    # A clean record prints no caveat: ``none`` is the file's word for nothing, and the card guards on
    # the value. This rendered "missing tables this build later added: none" until #69f's ``_drill_field``.
    page = client.get("/studio").text
    assert "it read" in page and "copy vs live" in page, "the card stopped reading its own record"
    assert "missing tables this build later added" not in page, page
    assert "never drilled" not in page, "the press left the card saying nothing had ever been drilled"

    # And the press cannot be aimed: ``drill --from`` stays a typed console argument, so a ``source``
    # smuggled into the form is a field nobody reads rather than a path the panel composes.
    again = _press(
        client,
        "/restore/drill",
        {"page": "studio", "source": str(settings.database_file)},
        page="/studio",
    )
    assert _flash(again)[0].startswith(f"Drilled {copies[-1]}: "), _flash(again)[0]


def test_a_drill_with_no_copy_refuses_and_leaves_the_old_record_standing(monkeypatch, tmp_path):
    """A refusal is not a drill, and it must not be allowed to erase the memory of one.

    :func:`lexbrief.restore.rehearse` returns before the ``finally`` that writes the record, so an empty
    folder leaves ``last_drill.txt`` exactly as it found it. On a fresh install that means the card keeps
    saying ``never drilled`` rather than trading a true emptiness for a false line; the flash carries the
    module's own sentence, and the audit line is the one that names the refusal.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    before = _table_counts(settings)
    reply = _press(client, "/restore/drill", {"page": "dashboard"}, page="/")
    message, level = _flash(reply)
    assert level == "warn", message
    assert "nothing is proven restorable" in message, message
    assert "holds no restorable copy" in message, "the module's reason never reached the owner"
    assert urlparse(reply.headers["Location"]).path == "/", reply.headers["Location"]
    assert _drill_record(settings) == "", "a refused drill rewrote the record"
    assert _table_counts(settings) == before, "a drill that did not run wrote to the live database"
    assert "never drilled" in client.get("/").text
    assert _restore_lines(settings, "drill-refused"), "the refusal left no audit line"


def test_a_clean_drill_record_writes_no_caveat_and_a_refused_one_does(monkeypatch, tmp_path):
    """The record has two ways of saying nothing, and only one of them is a warning.

    ``missing_tables: none`` and ``refusals: none`` are what a healthy drill writes, so the card has to
    treat the word as the absence it means; a record that names a missing table or a refusal has to print
    it, or the screen hides the one fact that changes what an owner does next. Both halves run on both
    screens because the two cards are built by the same reader.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    settings.backups_root.mkdir(parents=True, exist_ok=True)
    clean = (
        "drilled_at: 2026-12-12T13:12:25+00:00\n"
        "ok: yes\n"
        "source: lexbrief-20261211T231959694289Z.db\n"
        "quick_check: ok\n"
        "tables: 26\n"
        "missing_tables: none\n"
        "deltas_vs_live: events=-117, briefs=0, runs=-17\n"
        "app_reads: pending events=2392, pending publications=28\n"
        "refusals: none\n"
    )
    (settings.backups_root / "last_drill.txt").write_text(clean, encoding="utf-8")
    for path in ("/", "/studio"):
        html = client.get(path).text
        assert "pending events=2392" in html, f"{path} lost the drill's own reading"
        assert "events=-117" in html, f"{path} lost the copy-vs-live line"
        assert "missing tables this build later added" not in html, f"{path} read none as a caveat"
        assert ">it refused<" not in html, f"{path} read none as a refusal"
    (settings.backups_root / "last_drill.txt").write_text(
        "ok: no\n"
        "drilled_at: 2026-12-12T13:12:25+00:00\n"
        "source: lexbrief-20261211T231959694289Z.db\n"
        "tables: 24\n"
        "missing_tables: publications, analytics_observations\n"
        "refusals: quick_check reported corruption\n",
        encoding="utf-8",
    )
    for path in ("/", "/studio"):
        html = client.get(path).text
        assert "publications, analytics_observations" in html, f"{path} hid a real caveat"
        assert "quick_check reported corruption" in html, f"{path} hid a real refusal"


def test_an_ensure_press_spends_a_copy_only_when_the_module_says_one_is_due(monkeypatch, tmp_path):
    """``ensure --apply``, pressed: the module decides, the press obeys, and the folder says who asked.

    The first press has nothing to compare against, so the flash names that as the reason rather than a
    duration -- ``age_seconds`` is ``-1`` for a folder with no copy, and a card that printed "unknown old
    against the 20 h allowance" would be the panel lying about its own arithmetic. The second press finds
    a copy seconds old and writes nothing, which is the half worth testing: a button that always took a
    copy would burn the rotation on every morning visit.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _seed_studio(settings)
    _login(client)
    before = _table_counts(settings)

    first = _press(client, "/restore/ensure", {"page": "dashboard"}, page="/")
    message, level = _flash(first)
    assert level == "ok", message
    assert urlparse(first.headers["Location"]).path == "/", first.headers["Location"]
    assert "held no copy of this database at all" in message, message
    assert "opens (ok)" in message, "the press did not verify the copy it took"
    copies = _backup_copies(settings)
    assert len(copies) == 1, copies
    stamp = (settings.backups_root / "last_backup.txt").read_text(encoding="utf-8").splitlines()
    assert stamp[:2] == [copies[0], "panel editor"], stamp
    assert _restore_lines(settings, "ensure"), "the copy was taken without an audit line"

    second = _press(client, "/restore/ensure", {"page": "dashboard"}, page="/")
    message, level = _flash(second)
    assert level == "ok", message
    assert "Nothing was due" in message, message
    assert _backup_copies(settings) == copies, "a press that said nothing was due took a copy anyway"
    assert _table_counts(settings) == before, "the recovery presses wrote to the live database"
    assert ">not yet<" in client.get("/").text
    assert _restore_lines(settings, "ensure-none-due"), "the no-op left no audit line"


def test_a_recovery_press_goes_back_only_to_a_screen_that_carries_the_card(monkeypatch, tmp_path):
    """``page`` arrives on the form, so it chooses out of a table instead of naming a destination.

    An owner's browser sends the two real values. A hand in a form field can send anything, and the two
    junk values below are what a redirected press must never become: an absolute URL, and a screen with
    no card on it to explain the answer. Every press here is a drill against an empty folder, so it
    refuses at once and the test costs four redirects rather than four rebuilds.
    """
    settings, client = _ready(monkeypatch, tmp_path)
    _login(client)
    for value, home in (
        ("studio", "/studio"),
        ("dashboard", "/"),
        ("https://example.com/", "/"),
        ("Studio", "/"),
    ):
        reply = _press(client, "/restore/drill", {"page": value}, page="/")
        assert reply.status_code == 302, value
        assert urlparse(reply.headers["Location"]).path == home, (value, reply.headers["Location"])
    assert panel_module.RESTORE_PAGES == {"dashboard": "dashboard", "studio": "studio"}, (
        "a new screen with the card has to be added here as well as in the template"
    )

