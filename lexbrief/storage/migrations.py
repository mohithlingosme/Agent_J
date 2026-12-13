"""Schema v5: the additive tables behind the editorial platform.

Rules this module is written to, all of them load-bearing:

* **Additive only.** No v4 table is altered, renamed or dropped. A v5 database
  opened by an older build still reads every v4 table.
* **Idempotent.** Every statement is ``CREATE ... IF NOT EXISTS`` and the whole
  migration is safe to re-run on a database that already has it.
* **Reversible by restore, not by downgrade.** :mod:`lexbrief.backup` takes a
  verified copy before anything runs against the live database; restoring that
  copy is the rollback path.
* **Nothing editorial is written here.** Backfills are separate functions that a
  caller invokes explicitly, so an ordinary ``connect()`` never rewrites a brief.
* **Zero cost is enforced by the schema.** ``provider_calls`` and ``agent_runs``
  both carry ``CHECK (cost_inr = 0)``, so a paid call cannot be recorded even if
  a future adapter tried to report one.
* **Late additions stay additive too.** ``agent_runs.attempts`` and
  ``agent_runs.repairs`` were added to this version on 2026-12-11, when the model
  gateway needed a counted repair to be a stored fact rather than a log line, and the
  ``media_assets`` provenance columns were added on 2026-12-12 for the Phase 4 media
  library. They are applied by :func:`ensure_ledger_columns`, which
  ``ALTER TABLE ... ADD COLUMN`` only when the column is absent, so a database that
  already ran v5 gains them without any row being rewritten. The recorded version
  stays ``5``.
* **Whole tables join the same way.** ``video_projects`` / ``video_scenes`` (Phase 5)
  and ``publications`` / ``publish_controls`` (Phase 6) were appended to this DDL rather
  than starting a version 6, because a new table asks nothing of an older build: it reads
  every table it knows and ignores the rest. Phase 7 adds ``analytics_observations``,
  ``analytics_reports`` and ``profile_proposals`` on the same basis. A column added to a
  table that already exists is the case that needs ``ensure_ledger_columns``, which is why
  that list exists.

``initialize_schema`` calls :func:`migrate_v5`; nothing else needs to.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V5 = "5"

MIGRATION_V5_SQL = """
CREATE TABLE IF NOT EXISTS content_items (
    item_id         TEXT PRIMARY KEY,
    kind            TEXT NOT NULL DEFAULT 'brief',
    domain          TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    slug            TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL DEFAULT 'idea',
    event_id        TEXT REFERENCES events(event_id) ON DELETE SET NULL,
    brief_id        TEXT REFERENCES briefs(brief_id) ON DELETE SET NULL,
    current_version INTEGER NOT NULL DEFAULT 0,
    locked          INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    archived_at     TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_items_event ON content_items(event_id)
    WHERE event_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_items_state ON content_items(state, updated_at);
CREATE INDEX IF NOT EXISTS idx_items_domain ON content_items(domain, updated_at);

CREATE TABLE IF NOT EXISTS content_versions (
    version_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id                TEXT NOT NULL
                           REFERENCES content_items(item_id) ON DELETE CASCADE,
    version                INTEGER NOT NULL,
    state                  TEXT NOT NULL DEFAULT 'drafting',
    headline               TEXT NOT NULL DEFAULT '',
    lead                   TEXT NOT NULL DEFAULT '',
    what_happened          TEXT NOT NULL DEFAULT '',
    body                   TEXT NOT NULL DEFAULT '',
    why_it_matters         TEXT NOT NULL DEFAULT '',
    key_points_json        TEXT NOT NULL DEFAULT '[]',
    caveats_json           TEXT NOT NULL DEFAULT '[]',
    source_article_ids_json TEXT NOT NULL DEFAULT '[]',
    word_count             INTEGER NOT NULL DEFAULT 0,
    author                 TEXT NOT NULL DEFAULT 'agent',
    model                  TEXT NOT NULL DEFAULT '',
    prompt_version         TEXT NOT NULL DEFAULT '',
    created_at             TEXT NOT NULL,
    UNIQUE (item_id, version)
);
CREATE INDEX IF NOT EXISTS idx_versions_item ON content_versions(item_id, version);

CREATE TABLE IF NOT EXISTS content_states (
    state_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id    TEXT NOT NULL
               REFERENCES content_items(item_id) ON DELETE CASCADE,
    from_state TEXT NOT NULL DEFAULT '',
    to_state   TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    actor      TEXT NOT NULL DEFAULT 'owner',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_states_item ON content_states(item_id, state_id);

CREATE TABLE IF NOT EXISTS dossiers (
    dossier_id     TEXT PRIMARY KEY,
    item_id        TEXT REFERENCES content_items(item_id) ON DELETE SET NULL,
    topic          TEXT NOT NULL,
    domain         TEXT NOT NULL DEFAULT '',
    question       TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'open',
    summary        TEXT NOT NULL DEFAULT '',
    sources_json   TEXT NOT NULL DEFAULT '[]',
    gaps_json      TEXT NOT NULL DEFAULT '[]',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dossiers_topic ON dossiers(topic);

CREATE TABLE IF NOT EXISTS citations (
    citation_id         TEXT PRIMARY KEY,
    url                 TEXT NOT NULL UNIQUE,
    source              TEXT NOT NULL DEFAULT '',
    domain              TEXT NOT NULL DEFAULT '',
    title               TEXT NOT NULL DEFAULT '',
    publisher           TEXT NOT NULL DEFAULT '',
    published_at        TEXT NOT NULL DEFAULT '',
    article_id          TEXT REFERENCES articles(article_id) ON DELETE SET NULL,
    locator             TEXT NOT NULL DEFAULT '',
    quote               TEXT NOT NULL DEFAULT '',
    retrieved_at        TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    notes               TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_citations_article ON citations(article_id);

CREATE TABLE IF NOT EXISTS evidence_claims (
    claim_id   TEXT PRIMARY KEY,
    item_id    TEXT REFERENCES content_items(item_id) ON DELETE CASCADE,
    dossier_id TEXT REFERENCES dossiers(dossier_id) ON DELETE SET NULL,
    text       TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'factual',
    status     TEXT NOT NULL DEFAULT 'unverified',
    confidence REAL NOT NULL DEFAULT 0,
    rationale  TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (item_id, claim_id)
);
CREATE INDEX IF NOT EXISTS idx_claims_item ON evidence_claims(item_id, status);
CREATE INDEX IF NOT EXISTS idx_claims_status ON evidence_claims(status);

CREATE TABLE IF NOT EXISTS evidence_links (
    link_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id    TEXT NOT NULL
                REFERENCES evidence_claims(claim_id) ON DELETE CASCADE,
    citation_id TEXT NOT NULL
                REFERENCES citations(citation_id) ON DELETE CASCADE,
    support     TEXT NOT NULL DEFAULT 'supports',
    quote       TEXT NOT NULL DEFAULT '',
    locator     TEXT NOT NULL DEFAULT '',
    method      TEXT NOT NULL DEFAULT 'exact-text-match',
    created_at  TEXT NOT NULL,
    UNIQUE (claim_id, citation_id, locator)
);
CREATE INDEX IF NOT EXISTS idx_links_citation ON evidence_links(citation_id);

CREATE TABLE IF NOT EXISTS verification_reports (
    report_id         TEXT PRIMARY KEY,
    item_id           TEXT REFERENCES content_items(item_id) ON DELETE SET NULL,
    brief_id          TEXT REFERENCES briefs(brief_id) ON DELETE SET NULL,
    verdict           TEXT NOT NULL DEFAULT 'review',
    ready_for_approval INTEGER NOT NULL DEFAULT 1,
    reason            TEXT NOT NULL DEFAULT '',
    override_for      TEXT NOT NULL DEFAULT '',
    blockers_json     TEXT NOT NULL DEFAULT '[]',
    warnings_json     TEXT NOT NULL DEFAULT '[]',
    ledger_json       TEXT NOT NULL DEFAULT '{}',
    identifiers_json  TEXT NOT NULL DEFAULT '{}',
    corpus_json       TEXT NOT NULL DEFAULT '{}',
    summary           TEXT NOT NULL DEFAULT '',
    cost_inr          REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_item
    ON verification_reports(item_id, created_at);
CREATE INDEX IF NOT EXISTS idx_reports_brief
    ON verification_reports(brief_id, created_at);

CREATE TABLE IF NOT EXISTS editorial_feedback (
    feedback_id TEXT PRIMARY KEY,
    item_id     TEXT REFERENCES content_items(item_id) ON DELETE CASCADE,
    version     INTEGER NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL DEFAULT 'note',
    text        TEXT NOT NULL,
    actor       TEXT NOT NULL DEFAULT 'owner',
    applied     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_item ON editorial_feedback(item_id, applied);

CREATE TABLE IF NOT EXISTS editorial_profiles (
    profile_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    voice_json  TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'proposed',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    approved_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS seo_records (
    item_id            TEXT PRIMARY KEY
                       REFERENCES content_items(item_id) ON DELETE CASCADE,
    slug               TEXT NOT NULL DEFAULT '',
    title_tag          TEXT NOT NULL DEFAULT '',
    meta_description   TEXT NOT NULL DEFAULT '',
    focus_terms_json   TEXT NOT NULL DEFAULT '[]',
    headings_json      TEXT NOT NULL DEFAULT '[]',
    internal_links_json TEXT NOT NULL DEFAULT '[]',
    outbound_links_json TEXT NOT NULL DEFAULT '[]',
    score              INTEGER NOT NULL DEFAULT 0,
    checks_json        TEXT NOT NULL DEFAULT '{}',
    measured_with      TEXT NOT NULL DEFAULT 'local-deterministic',
    keyword_data       TEXT NOT NULL DEFAULT 'not_connected',
    ranking_data       TEXT NOT NULL DEFAULT 'not_connected',
    updated_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_assets (
    asset_id       TEXT PRIMARY KEY,
    item_id        TEXT REFERENCES content_items(item_id) ON DELETE CASCADE,
    role           TEXT NOT NULL DEFAULT 'image',
    kind           TEXT NOT NULL DEFAULT 'png',
    path           TEXT NOT NULL,
    width          INTEGER NOT NULL DEFAULT 0,
    height         INTEGER NOT NULL DEFAULT 0,
    bytes          INTEGER NOT NULL DEFAULT 0,
    prompt         TEXT NOT NULL DEFAULT '',
    provider       TEXT NOT NULL DEFAULT 'local',
    provider_state TEXT NOT NULL DEFAULT '',
    licence        TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'ready',
    selected       INTEGER NOT NULL DEFAULT 0,
    error          TEXT NOT NULL DEFAULT '',
    sha256         TEXT NOT NULL DEFAULT '',
    mime           TEXT NOT NULL DEFAULT '',
    model          TEXT NOT NULL DEFAULT '',
    duration_seconds REAL NOT NULL DEFAULT 0,
    licence_url    TEXT NOT NULL DEFAULT '',
    attribution    TEXT NOT NULL DEFAULT '',
    rights_reviewed INTEGER NOT NULL DEFAULT 0,
    detail_json    TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    UNIQUE (item_id, role, path)
);
CREATE INDEX IF NOT EXISTS idx_assets_item ON media_assets(item_id, role);

CREATE TABLE IF NOT EXISTS video_projects (
    project_id     TEXT PRIMARY KEY,
    item_id        TEXT REFERENCES content_items(item_id) ON DELETE CASCADE,
    title          TEXT NOT NULL DEFAULT '',
    template       TEXT NOT NULL DEFAULT 'cards-60s',
    aspect         TEXT NOT NULL DEFAULT '16:9',
    target_seconds REAL NOT NULL DEFAULT 60,
    status         TEXT NOT NULL DEFAULT 'planned',
    render_state   TEXT NOT NULL DEFAULT 'not_attempted',
    engine         TEXT NOT NULL DEFAULT '',
    error          TEXT NOT NULL DEFAULT '',
    output_path    TEXT NOT NULL DEFAULT '',
    manifest_json  TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    UNIQUE (item_id, template)
);
CREATE INDEX IF NOT EXISTS idx_video_item ON video_projects(item_id);

CREATE TABLE IF NOT EXISTS video_scenes (
    scene_id         TEXT PRIMARY KEY,
    project_id       TEXT NOT NULL
                     REFERENCES video_projects(project_id) ON DELETE CASCADE,
    position         INTEGER NOT NULL,
    kind             TEXT NOT NULL DEFAULT 'card',
    text             TEXT NOT NULL DEFAULT '',
    asset_id         TEXT REFERENCES media_assets(asset_id) ON DELETE SET NULL,
    start_seconds    REAL NOT NULL DEFAULT 0,
    duration_seconds REAL NOT NULL DEFAULT 0,
    narration        TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'planned',
    UNIQUE (project_id, position)
);

CREATE TABLE IF NOT EXISTS providers (
    provider_id    TEXT PRIMARY KEY,
    label          TEXT NOT NULL,
    capability     TEXT NOT NULL,
    cost_model     TEXT NOT NULL DEFAULT 'free',
    state          TEXT NOT NULL DEFAULT 'unchecked',
    detail         TEXT NOT NULL DEFAULT '',
    quota_reported TEXT NOT NULL DEFAULT '',
    manual_only    INTEGER NOT NULL DEFAULT 0,
    setup_hint     TEXT NOT NULL DEFAULT '',
    checked_at     TEXT NOT NULL DEFAULT '',
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_providers_capability ON providers(capability, state);

CREATE TABLE IF NOT EXISTS provider_calls (
    call_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id      TEXT NOT NULL,
    capability       TEXT NOT NULL DEFAULT '',
    item_id          TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL,
    requested_at     TEXT NOT NULL,
    duration_seconds REAL NOT NULL DEFAULT 0,
    cost_inr         REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    detail           TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_calls_provider ON provider_calls(provider_id, requested_at);

CREATE TABLE IF NOT EXISTS jobs (
    job_id       TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    title        TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'queued',
    message      TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_json  TEXT NOT NULL DEFAULT '',
    error        TEXT NOT NULL DEFAULT '',
    priority     INTEGER NOT NULL DEFAULT 100,
    attempts     INTEGER NOT NULL DEFAULT 0,
    run_after    TEXT NOT NULL DEFAULT '',
    claimed_by   TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    started_at   TEXT NOT NULL DEFAULT '',
    finished_at  TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, priority, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_kind ON jobs(kind, status);

CREATE TABLE IF NOT EXISTS agent_runs (
    agent_run_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id        TEXT NOT NULL DEFAULT '',
    stage          TEXT NOT NULL,
    agent          TEXT NOT NULL,
    model          TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL,
    attempts       INTEGER NOT NULL DEFAULT 1,
    repairs        INTEGER NOT NULL DEFAULT 0,
    tokens_in      INTEGER NOT NULL DEFAULT 0,
    tokens_out     INTEGER NOT NULL DEFAULT 0,
    seconds        REAL NOT NULL DEFAULT 0,
    cost_inr       REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    error          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_item ON agent_runs(item_id, stage);

CREATE TABLE IF NOT EXISTS source_health (
    source      TEXT NOT NULL,
    checked_at  TEXT NOT NULL,
    status      TEXT NOT NULL,
    http_status INTEGER NOT NULL DEFAULT 0,
    items       INTEGER NOT NULL DEFAULT 0,
    new_items   INTEGER NOT NULL DEFAULT 0,
    failures    INTEGER NOT NULL DEFAULT 0,
    detail      TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (source, checked_at)
);
CREATE INDEX IF NOT EXISTS idx_source_health_recent ON source_health(checked_at);

CREATE TABLE IF NOT EXISTS analytics_snapshots (
    snapshot_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    day          TEXT NOT NULL,
    scope        TEXT NOT NULL DEFAULT 'site',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    source       TEXT NOT NULL DEFAULT 'local-db',
    created_at   TEXT NOT NULL,
    UNIQUE (day, scope)
);

-- Phase 6: what left this machine, where it went and whether it was checked.
--
-- One row per (platform, brief), keyed deterministically, so a retry after a failed
-- upload updates the same publication instead of hiding the failure behind a fresh row.
-- ``external_id`` and ``url`` are only ever written from a platform's own answer — a
-- placeholder there would be a claim that something was published when it was not.
-- ``verified`` means this build checked the fact (a file measured on disk, or a read
-- back from the platform), not that an attempt was made. ``cost_inr`` carries the same
-- CHECK as every other ledger: a publish that cost money cannot be recorded, let alone
-- silently allowed.
CREATE TABLE IF NOT EXISTS publications (
    publication_id  TEXT PRIMARY KEY,
    platform        TEXT NOT NULL,
    brief_id        TEXT NOT NULL DEFAULT '',
    event_id        TEXT NOT NULL DEFAULT '',
    item_id         TEXT NOT NULL DEFAULT '',
    provider_id     TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL,
    url             TEXT NOT NULL DEFAULT '',
    external_id     TEXT NOT NULL DEFAULT '',
    package_path    TEXT NOT NULL DEFAULT '',
    scheduled_at    TEXT NOT NULL DEFAULT '',
    published_at    TEXT NOT NULL DEFAULT '',
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT NOT NULL DEFAULT '',
    verified        INTEGER NOT NULL DEFAULT 0,
    verify_detail   TEXT NOT NULL DEFAULT '',
    automatic       INTEGER NOT NULL DEFAULT 0,
    cost_inr        REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    error           TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (platform, brief_id)
);
CREATE INDEX IF NOT EXISTS idx_publications_state ON publications(state, updated_at);
CREATE INDEX IF NOT EXISTS idx_publications_brief ON publications(brief_id, platform);

-- The owner's controls, one row per platform plus one '*' row holding the master pause.
-- Both defaults are the safe way round: not paused, and automatic publishing switched off,
-- so turning a channel loose is something a person did on purpose and can point at.
CREATE TABLE IF NOT EXISTS publish_controls (
    platform   TEXT NOT NULL PRIMARY KEY,
    paused     INTEGER NOT NULL DEFAULT 0,
    automatic  INTEGER NOT NULL DEFAULT 0,
    reason     TEXT NOT NULL DEFAULT '',
    actor      TEXT NOT NULL DEFAULT '',
    changed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_controls_platform ON publish_controls(platform);

-- Phase 7: what a platform said about a piece, kept as an observation rather than a summary.
--
-- ``docs/DATABASE_MIGRATION_PLAN.md`` §Analytics specifies this long shape on purpose: one row
-- per (day, piece, platform, metric) with the number, its unit and *how it got here*. The
-- ``analytics_snapshots`` table above (day, scope, metrics_json) was already in v5 when this
-- landed and the additive-only rule forbids reshaping a table that exists, so the rollup keeps
-- that name and the per-metric facts — the rows a report actually reads — live here.
--
-- ``source`` is the load-bearing column. ``api`` means a platform answered with the number,
-- ``manual`` means a person typed it, ``imported`` means it came out of a file the owner
-- exported. A CHECK, not a convention, because the claim this whole feature rests on is that a
-- hand-typed figure can never be presented as a platform's report — and a rule that can be
-- broken by a typo is not a rule.
--
-- ``term`` is the search query a Search Console row is about, and it is part of the key for one
-- reason: a page that got 400 impressions from "bail in india" and 60 from "anticipatory bail"
-- needs two rows to say so. Without it the UNIQUE below collapses them and the first number silently
-- becomes the second. An empty ``term`` means "the platform's total for this piece", which is why
-- :func:`lexbrief.analytics.store.aggregate` refuses to add the two together without being told to.
-- A database created before this column existed is rebuilt by :func:`ensure_observation_key`.
--
-- ``page`` is the address the platform's row was about, and it joins the key for the same reason in
-- the other direction: an export contains URLs this database has never seen — a tag page, an old
-- brief, a path that predates ``content_items`` — and with no item to file them under, two such URLs
-- share (day, '', '', term, platform, metric, source) and the first number silently becomes the
-- second. Refusing the row would be the honest alternative only if the owner could not otherwise
-- learn anything from the file; keeping it means an unmatched URL keeps its numbers and says it is
-- unmatched. Empty ``page`` means "this number was never about one URL", which is what a manually
-- typed platform total is.
CREATE TABLE IF NOT EXISTS analytics_observations (
    observation_id TEXT PRIMARY KEY,
    day           TEXT NOT NULL,
    item_id       TEXT NOT NULL DEFAULT '',
    brief_id      TEXT NOT NULL DEFAULT '',
    term          TEXT NOT NULL DEFAULT '',
    page          TEXT NOT NULL DEFAULT '',
    platform      TEXT NOT NULL DEFAULT 'website',
    metric        TEXT NOT NULL,
    value         REAL NOT NULL DEFAULT 0,
    unit          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL CHECK (source IN ('api', 'manual', 'imported')),
    collected_at  TEXT NOT NULL,
    observed_at   TEXT NOT NULL DEFAULT '',
    provider_id   TEXT NOT NULL DEFAULT '',
    origin        TEXT NOT NULL DEFAULT '',
    detail_json   TEXT NOT NULL DEFAULT '{}',
    cost_inr      REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    UNIQUE (day, item_id, brief_id, term, page, platform, metric, source)
);
CREATE INDEX IF NOT EXISTS idx_observations_item
    ON analytics_observations(item_id, platform, observed_at);
CREATE INDEX IF NOT EXISTS idx_observations_day ON analytics_observations(day, metric);

-- A report is a fact worth keeping: which window it covered, how many rows it had to work with,
-- and what it refused to recommend because the sample was too small. Without this, "did the
-- weekly report say that?" has to be answered from a Markdown file nobody versioned.
CREATE TABLE IF NOT EXISTS analytics_reports (
    report_id     TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('daily', 'weekly', 'window')),
    window_start  TEXT NOT NULL DEFAULT '',
    window_end    TEXT NOT NULL DEFAULT '',
    minimum_n     INTEGER NOT NULL DEFAULT 0,
    sample_json   TEXT NOT NULL DEFAULT '{}',
    withheld_json TEXT NOT NULL DEFAULT '[]',
    path          TEXT NOT NULL DEFAULT '',
    summary       TEXT NOT NULL DEFAULT '',
    actor         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    cost_inr      REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0)
);
CREATE INDEX IF NOT EXISTS idx_reports_kind ON analytics_reports(kind, created_at);

-- What the Editorial Learning Agent proposes, and what happened to it. One row per *field*, so
-- an owner can accept a tighter title rule and refuse a shorter lead in the same batch, and so
-- reversing one change cannot quietly undo its neighbour. ``from_value`` is what the profile
-- said before: the reverse path reads it back rather than trusting a re-computation.
CREATE TABLE IF NOT EXISTS profile_proposals (
    proposal_id   TEXT PRIMARY KEY,
    profile_id    TEXT NOT NULL,
    batch         TEXT NOT NULL DEFAULT '',
    field         TEXT NOT NULL,
    from_value    TEXT NOT NULL DEFAULT '',
    to_value      TEXT NOT NULL DEFAULT '',
    reason        TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    sample_size   INTEGER NOT NULL DEFAULT 0,
    minimum_n     INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'proposed'
                  CHECK (status IN ('proposed', 'approved', 'rejected', 'reversed')),
    actor         TEXT NOT NULL DEFAULT '',
    decided_at    TEXT NOT NULL DEFAULT '',
    applied_json  TEXT NOT NULL DEFAULT '{}',
    detail_json   TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    cost_inr      REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    UNIQUE (profile_id, batch, field)
);
CREATE INDEX IF NOT EXISTS idx_proposals_status
    ON profile_proposals(status, created_at);
"""

V5_TABLES = (
    "content_items",
    "content_versions",
    "content_states",
    "dossiers",
    "citations",
    "evidence_claims",
    "evidence_links",
    "verification_reports",
    "editorial_feedback",
    "editorial_profiles",
    "seo_records",
    "media_assets",
    "video_projects",
    "video_scenes",
    "providers",
    "provider_calls",
    "jobs",
    "agent_runs",
    "source_health",
    "analytics_snapshots",
    "publications",
    "publish_controls",
    "analytics_observations",
    "analytics_reports",
    "profile_proposals",
)


def deterministic_id(prefix: str, *parts: object) -> str:
    """A stable id for a natural key, so a re-run cannot create a duplicate row."""
    digest = hashlib.sha256(
        "|".join(str(part or "") for part in parts).encode("utf-8")
    ).hexdigest()
    return f"{prefix}_{digest[:16]}"


def has_v5(connection: sqlite3.Connection) -> bool:
    """Whether the migration has already been applied to this connection."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return "content_items" in names and "jobs" in names


def migrate_v5(connection: sqlite3.Connection) -> dict[str, Any]:
    """Create the v5 tables. Safe to call on every connect.

    Returns a small record of what was missing beforehand, which is what the
    panel and the CLI report as "applied" versus "already current".
    """
    before = set()
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    if row is not None:
        before.add(str(row[0]))
    missing = _missing_tables(connection)
    connection.executescript(MIGRATION_V5_SQL)
    added = ensure_ledger_columns(connection)
    connection.execute(
        """
        INSERT INTO meta(key, value) VALUES('schema_version', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (SCHEMA_VERSION_V5,),
    )
    connection.commit()
    return {
        "previous_version": before.pop() if before else "",
        "version": SCHEMA_VERSION_V5,
        "created_tables": missing,
        "added_columns": added,
        "applied": bool(missing or added),
    }


#: Additive columns the model gateway needs, for a database that already has v5.
#:
#: ``attempts`` and ``repairs`` exist because "the model failed twice then answered"
#: is a fact about the run that the brief requires recording; without them the
#: repair count would live only in a log line nobody re-reads. They are added with
#: ``ALTER TABLE ... ADD COLUMN``, which writes no existing row and drops nothing,
#: and only when absent, so this is safe to call on every connect.
#:
#: ``verification_reports.override_for`` joined the list rather than only the DDL above,
#: because a database created earlier today already has the table without it, and
#: ``CREATE TABLE IF NOT EXISTS`` will not reach inside a table that exists.
#:
#: The ``media_assets`` additions are the same case, from Phase 4 on 2026-12-12: the media
#: library cannot do its job from ``bytes`` alone. ``sha256`` is what makes "this file changed
#: since it was registered" and "these two assets are the same image" answerable facts;
#: ``rights_reviewed``, ``licence_url`` and ``attribution`` are what §21 asks for before an
#: outside image is ever placed on the site; ``detail_json`` keeps the template's own report of
#: what it shortened or omitted, so a card's provenance survives the render. Existing rows gain
#: them as defaults and are not rewritten.
LEDGER_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("agent_runs", "attempts", "INTEGER NOT NULL DEFAULT 1"),
    ("agent_runs", "repairs", "INTEGER NOT NULL DEFAULT 0"),
    ("verification_reports", "override_for", "TEXT NOT NULL DEFAULT ''"),
    ("media_assets", "sha256", "TEXT NOT NULL DEFAULT ''"),
    ("media_assets", "mime", "TEXT NOT NULL DEFAULT ''"),
    ("media_assets", "model", "TEXT NOT NULL DEFAULT ''"),
    ("media_assets", "duration_seconds", "REAL NOT NULL DEFAULT 0"),
    ("media_assets", "licence_url", "TEXT NOT NULL DEFAULT ''"),
    ("media_assets", "attribution", "TEXT NOT NULL DEFAULT ''"),
    ("media_assets", "rights_reviewed", "INTEGER NOT NULL DEFAULT 0"),
    ("media_assets", "detail_json", "TEXT NOT NULL DEFAULT '{}'"),
    # Phase 7, on the same 2026-12-12: ``analytics_observations`` first shipped without ``term``,
    # which made two Search Console queries on one page collide on the same UNIQUE key. The column
    # is additive; the constraint that has to change is not, so :func:`ensure_observation_key`
    # handles the shape and this line only guarantees the column is there for it to copy into.
    ("analytics_observations", "term", "TEXT NOT NULL DEFAULT ''"),
    # The same problem one level up, found by writing the importer's tests: two URLs this database
    # cannot name collapsed into one row and overwrote each other. Both columns are added by the
    # ALTERs above before the single rebuild below copies them, so the key widens once, not twice.
    ("analytics_observations", "page", "TEXT NOT NULL DEFAULT ''"),
)


def has_column(
    connection: sqlite3.Connection, table: str, column: str
) -> bool:
    return any(
        str(row[1]) == column
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    )


def ensure_ledger_columns(connection: sqlite3.Connection) -> list[str]:
    """Add the gateway counters where they are missing; return what was added."""
    added: list[str] = []
    for table, column, definition in LEDGER_COLUMNS:
        if has_column(connection, table, column):
            continue
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        added.append(f"{table}.{column}")
    # The duplicate-lookup index is made here and not in the DDL above, and the difference
    # matters: ``CREATE INDEX`` is evaluated when the script runs, so on a database whose
    # ``media_assets`` predates ``sha256`` an index in the script names a column that does not
    # exist yet and the whole migration fails. After these ALTERs it always exists.
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_assets_sha ON media_assets(sha256)"
    )
    rebuilt = ensure_observation_key(connection)
    return added + ([rebuilt] if rebuilt else [])


#: The six columns the first ``analytics_observations`` keyed a row on, before ``term`` and ``page``
#: joined them. Matched as a set, and only against a UNIQUE index, so the rebuild below can never fire
#: on a database that already carries a wider key.
_OBSERVATION_KEY_V1 = ("day", "item_id", "brief_id", "platform", "metric", "source")

#: The key columns added since that shape, in the order they were introduced. A database whose key is
#: missing any of them is rebuilt towards :data:`_OBSERVATION_TABLE_SQL` once, and the names it was
#: widened by are reported so the changelog does not have to guess what happened to a machine.
_OBSERVATION_WIDENINGS = ("term", "page")

#: The shape :func:`ensure_observation_key` rebuilds towards. It has to agree with the table inside
#: :data:`MIGRATION_V5_SQL`, and a test reads both against a fresh database to prove they do; a
#: comment is not a guarantee, but a second copy of DDL that nobody checks is worse than one with a
#: check attached.
_OBSERVATION_TABLE_SQL = """
CREATE TABLE {name} (
    observation_id TEXT PRIMARY KEY,
    day           TEXT NOT NULL,
    item_id       TEXT NOT NULL DEFAULT '',
    brief_id      TEXT NOT NULL DEFAULT '',
    term          TEXT NOT NULL DEFAULT '',
    page          TEXT NOT NULL DEFAULT '',
    platform      TEXT NOT NULL DEFAULT 'website',
    metric        TEXT NOT NULL,
    value         REAL NOT NULL DEFAULT 0,
    unit          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL CHECK (source IN ('api', 'manual', 'imported')),
    collected_at  TEXT NOT NULL,
    observed_at   TEXT NOT NULL DEFAULT '',
    provider_id   TEXT NOT NULL DEFAULT '',
    origin        TEXT NOT NULL DEFAULT '',
    detail_json   TEXT NOT NULL DEFAULT '{{}}',
    cost_inr      REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    UNIQUE (day, item_id, brief_id, term, page, platform, metric, source)
)
"""

_OBSERVATION_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_observations_item"
    " ON analytics_observations(item_id, platform, observed_at)",
    "CREATE INDEX IF NOT EXISTS idx_observations_day ON analytics_observations(day, metric)",
)


def unique_key_columns(connection: sqlite3.Connection, table: str) -> tuple[str, ...]:
    """The columns of ``table``'s UNIQUE key, ignoring the primary key and any plain index."""
    for row in connection.execute(f"PRAGMA index_list({table})").fetchall():
        name, is_unique = str(row[1]), int(row[2] if len(row) > 2 else 0)
        origin = str(row[3]) if len(row) > 3 else ""
        if not is_unique or origin == "pk":
            continue
        columns = tuple(
            # ``PRAGMA index_info`` answers (seqno, cid, name), so the column name is the third
            # field. Reading the second one returns a cid that looks like a short string and never
            # matches a key, which would leave this function reporting "no UNIQUE" on a table that
            # has one — and a rebuild that silently does nothing is worse than one that fails.
            str(item[2]) for item in connection.execute(f"PRAGMA index_info('{name}')").fetchall()
        )
        if set(columns) >= set(_OBSERVATION_KEY_V1):
            return columns
    return ()


def ensure_observation_key(connection: sqlite3.Connection) -> str:
    """Widen ``analytics_observations``' natural key, keeping every row it already holds.

    Returns ``""`` when there was nothing to do. A UNIQUE constraint cannot be altered, so the only
    way to widen the key is to rebuild the table — which is why this function is written to be
    unable to lose data: the column list is read from the live table, not assumed, and the copy
    happens before the old table is dropped. Nothing references this table with a foreign key, so
    the swap needs no ``PRAGMA`` relaxation and cannot orphan a row elsewhere.

    A row written before the widening keeps its own ``observation_id`` and gets an empty value for
    the new column, which is the truthful answer: the older collection never said which URL its
    number belonged to, and inventing one would make a guessed row look like a reported one. The
    consequence is stated rather than hidden — on a database that held per-page rows beforehand, the
    next collection files the same fact under its now-named URL and leaves the older page-less row
    beside it, so a window that straddles this change reports both.
    """
    live_columns = [
        str(row[1])
        for row in connection.execute("PRAGMA table_info(analytics_observations)").fetchall()
    ]
    if not live_columns:
        return ""
    key = unique_key_columns(connection, "analytics_observations")
    if not key:
        return ""
    missing = [name for name in _OBSERVATION_WIDENINGS if name not in key]
    if not missing:
        return ""
    # Only columns the live table really has are copied, so a database that predates one of them
    # cannot make the INSERT name something that does not exist; the new table fills it from its
    # DEFAULT, which is what an unrecorded value should be.
    named = ", ".join(live_columns)
    connection.execute("DROP TABLE IF EXISTS analytics_observations__rebuild")
    connection.execute(_OBSERVATION_TABLE_SQL.format(name="analytics_observations__rebuild"))
    connection.execute(
        f"INSERT INTO analytics_observations__rebuild ({named}) SELECT {named}"
        " FROM analytics_observations"
    )
    connection.execute("DROP TABLE analytics_observations")
    connection.execute("ALTER TABLE analytics_observations__rebuild RENAME TO analytics_observations")
    for statement in _OBSERVATION_INDEXES:
        connection.execute(statement)
    connection.commit()
    return "analytics_observations.rebuilt_for_" + "_and_".join(missing)


def _missing_tables(connection: sqlite3.Connection) -> list[str]:
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return [table for table in V5_TABLES if table not in names]


def backfill_items(connection: sqlite3.Connection, *, apply: bool = True) -> dict[str, Any]:
    """Give every brief that has no content item one item and one first version.

    Kept as the name the v5 migration plan and the runbook already use. The work is done by
    :func:`lexbrief.content.backfill.backfill_from_briefs`, which is where the rules live now:
    the state is derived from the columns that actually record a decision rather than hardcoded
    to ``approval``, and the version's source ids come from ``event_sources`` rows instead of
    from the ``source_count`` the generator believed. Having a second implementation here would
    mean two definitions of "backfilled", which is how records start disagreeing with themselves.

    Returns both the legacy keys (``briefs``, ``items_created``, ``skipped``) and the fuller
    report from the real function, so an existing caller keeps working.
    """
    # Imported here rather than at module level: this module is loaded by ``connect()``, and the
    # content package is a consumer of the storage layer. The deferred import keeps that edge one
    # way and the schema initialisable without it.
    from lexbrief.content.backfill import backfill_from_briefs

    report = backfill_from_briefs(connection, dry_run=not apply)
    return {
        "briefs": report["briefs_seen"],
        "items_created": report["items_created"],
        "skipped": report["already_present"] + report["unlinked"],
        **report,
    }


def backfill_claims(
    connection: sqlite3.Connection,
    *,
    items: Iterable[dict[str, Any]] | None = None,
    apply: bool = True,
) -> dict[str, Any]:
    """Seed the evidence ledger from stored extraction context.

    Kept as the name the v5 migration plan already uses; the work belongs to
    :func:`lexbrief.evidence.ledger.backfill_claims_from_briefs`. This used to be a second
    implementation that inserted claims as ``partially_verified`` on the strength of having
    been lifted out of ``context_json`` — a status the citation-level check had never earned,
    which is the same mistake :func:`backfill_items` made with ``approval``. One definition of
    "verified" now lives in the ledger, so the two cannot disagree.

    ``items`` is still accepted: an explicit list of ``{item_id, context_json}`` rows is
    treated as the caller's own seed data and written through the ledger, which derives each
    claim's status from the sources that item actually has.
    """
    # Deferred import: this module is loaded by ``connect()``, and the evidence package reads
    # the storage layer. Importing it at module level would make schema initialisation depend on
    # a consumer of it.
    from lexbrief.evidence.ledger import backfill_claims_from_briefs

    if items is not None:
        return _backfill_explicit_items(connection, list(items), apply=apply)
    report = backfill_claims_from_briefs(connection, dry_run=not apply)
    return {
        "claims_created": report["claims_created"],
        "items": report["briefs_with_claims"],
        **report,
    }


def _backfill_explicit_items(
    connection: sqlite3.Connection, items: list[dict[str, Any]], *, apply: bool
) -> dict[str, Any]:
    """The ``items=`` path: seed claims for rows handed in by the caller.

    Delegates rather than repeating the loop. Two copies of "how a context entry becomes a
    claim" is how the ledger and the migration drifted apart in the first place.
    """
    from lexbrief.evidence.ledger import backfill_claims_from_context

    report = backfill_claims_from_context(
        connection,
        [
            {
                "item_id": item.get("item_id"),
                "context_json": item.get("context_json"),
                "created_at": item.get("created_at"),
                "label": f"item {item.get('item_id')}",
            }
            for item in items
        ],
        dry_run=not apply,
    )
    return {
        "claims_created": report["claims_created"],
        "items": report["items_with_claims"],
        **report,
    }


def table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """Row counts for every v5 table, for the migration report."""
    counts: dict[str, int] = {}
    for table in V5_TABLES:
        try:
            counts[table] = int(
                connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
        except sqlite3.Error:
            counts[table] = -1
    return counts
