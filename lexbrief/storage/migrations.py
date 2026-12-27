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
* **Zero cost was enforced by the v5 schema.** ``provider_calls`` and ``agent_runs``
  both carried ``CHECK (cost_inr = 0)``, so a paid call could not be recorded even if
  a future adapter tried to report one. Schema v6, below, rebuilds those seven tables
  with ``CHECK (cost_inr >= 0)`` so the budget ledger has somewhere to put a metered
  amount; the policy module still refuses a non-zero cost until the owner enables the
  paid path.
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

``initialize_schema`` calls :func:`migrate_v5`, then :func:`migrate_v6`, then
:func:`migrate_v7`; nothing else needs to.

Schema v7 (below) is the Studio foundation: additive tables for brand profiles,
research sources/topics, ideas, campaigns, campaign approvals, workflow runs and
stages, agents, goals and measurements, social accounts, secret references,
audit logs and the knowledge base. It creates no rows and alters no earlier table.
"""

from __future__ import annotations

import hashlib
import json
import re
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
    # Never write the version downwards: once v6 is recorded, an ordinary connect() runs
    # this v5 function first, and stamping 5 here would make the database claim a version
    # it has outgrown — and would make migrate_v6 think it had work to do on every open.
    stored = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    if stored is None:
        connection.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?)",
            (SCHEMA_VERSION_V5,),
        )
    else:
        try:
            older = int(str(stored[0])) < int(SCHEMA_VERSION_V5)
        except ValueError:
            older = True
        if older:
            connection.execute(
                "UPDATE meta SET value = ? WHERE key = 'schema_version'",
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


# ---------------------------------------------------------------------------
# Schema v6: the budget spine
# ---------------------------------------------------------------------------
#
# v6 exists for one reason: the owner has authorised a paid cloud model inside a
# fixed INR 1,000/month envelope, so the schema can no longer pretend that every
# cost is zero. Three things change together, because the first without the others
# would leave the platform unable to record what it spent:
#
# 1. The seven tables that carry ``CHECK (cost_inr = 0)`` are rebuilt with
#    ``CHECK (cost_inr >= 0)``. A negative cost is still refused — that is a bug,
#    not a value — but a real, metered amount is now storable.
# 2. ``model_prices`` and ``budget_ledger`` are added: the price registry and the
#    per-call ledger the budget guard reads before it allows a paid request.
# 3. ``schema_migrations`` is added, so "which version is this database" stops
#    being answerable only from a single ``meta`` row and a set of table names.
#
# The rebuild is driven from ``sqlite_master`` rather than from a second copy of
# each table's DDL. Two copies drift; the live table cannot. The replacement is
# textual and checked: after the swap the new DDL must contain ``cost_inr >= 0``
# and must not contain ``cost_inr = 0``, or the migration raises.

SCHEMA_VERSION_V6 = "6"

#: The tables whose DDL refuses a non-zero cost in v5. Order matters only for the
#: report; each rebuild is independent.
COST_CONSTRAINED_TABLES: tuple[str, ...] = (
    "verification_reports",
    "provider_calls",
    "agent_runs",
    "publications",
    "analytics_observations",
    "analytics_reports",
    "profile_proposals",
)

_COST_ZERO_CHECK = re.compile(r"CHECK\s*\(\s*cost_inr\s*=\s*0\s*\)", re.IGNORECASE)

MIGRATION_V6_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     TEXT PRIMARY KEY,
    applied_at  TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS model_prices (
    price_id                TEXT PRIMARY KEY,
    provider                TEXT NOT NULL,
    model                   TEXT NOT NULL,
    input_usd_per_m         REAL NOT NULL CHECK (input_usd_per_m >= 0),
    output_usd_per_m        REAL NOT NULL CHECK (output_usd_per_m >= 0),
    cached_input_usd_per_m  REAL NOT NULL DEFAULT 0 CHECK (cached_input_usd_per_m >= 0),
    batch_discount          REAL NOT NULL DEFAULT 0 CHECK (batch_discount >= 0 AND batch_discount < 1),
    effective_from          TEXT NOT NULL,
    source_url              TEXT NOT NULL DEFAULT '',
    retrieved_on            TEXT NOT NULL,
    notes                   TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL,
    UNIQUE (provider, model, effective_from)
);

CREATE INDEX IF NOT EXISTS idx_prices_lookup
    ON model_prices(provider, model, effective_from);

CREATE TABLE IF NOT EXISTS budget_ledger (
    entry_id      TEXT PRIMARY KEY,
    month         TEXT NOT NULL,
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    endpoint      TEXT NOT NULL DEFAULT '',
    workflow      TEXT NOT NULL DEFAULT '',
    parent_id     TEXT NOT NULL DEFAULT '',
    input_tokens  INTEGER NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    cached_tokens INTEGER NOT NULL DEFAULT 0 CHECK (cached_tokens >= 0),
    usd           REAL NOT NULL DEFAULT 0 CHECK (usd >= 0),
    fx_rate       REAL NOT NULL DEFAULT 0 CHECK (fx_rate >= 0),
    inr           REAL NOT NULL DEFAULT 0 CHECK (inr >= 0),
    price_id      TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    detail_json   TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_budget_month
    ON budget_ledger(month);
CREATE INDEX IF NOT EXISTS idx_budget_provider
    ON budget_ledger(provider, created_at);
"""

#: The three candidates the migration report shortlists, at the prices verified on
#: 2026-12-15. They are reference rows, not a provider decision: the golden-set gate
#: decides which model production uses, and the owner can add or re-price a row
#: without a code change. USD per 1M tokens; ``batch_discount`` is a fraction
#: (0.5 = the 50% batch discount all three vendors publish).
MODEL_PRICE_SEEDS: tuple[dict[str, Any], ...] = (
    {
        "provider": "anthropic",
        "model": "claude-haiku-5.5",
        "input_usd_per_m": 0.10,
        "output_usd_per_m": 0.50,
        "cached_input_usd_per_m": 0.01,
        "batch_discount": 0.5,
        "source_url": "https://platform.claude.com/docs/en/about-claude/pricing",
        "notes": "Read from the vendor pricing page on 2026-12-15; prompts <=100K tokens.",
    },
    {
        "provider": "openai",
        "model": "gpt-6-luna",
        "input_usd_per_m": 0.10,
        "output_usd_per_m": 0.50,
        "cached_input_usd_per_m": 0.01,
        "batch_discount": 0.5,
        "source_url": "https://developers.openai.com/api/docs/pricing",
        "notes": "Read from the vendor pricing page on 2026-12-15.",
    },
    {
        "provider": "google",
        "model": "gemini-3.5-flash-lite",
        "input_usd_per_m": 0.30,
        "output_usd_per_m": 2.50,
        "cached_input_usd_per_m": 0.03,
        "batch_discount": 0.5,
        "source_url": "https://aistudio.google.com/docs/pricing",
        "notes": "Read from the vendor pricing page on 2026-12-15.",
    },
)

_PRICE_RETRIEVED_ON = "2026-12-15"
_PRICE_EFFECTIVE_FROM = "2026-12-15"


def has_v6(connection: sqlite3.Connection) -> bool:
    """Whether the budget spine is already in place on this connection."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return {"budget_ledger", "model_prices", "schema_migrations"} <= names


def _zero_cost_tables(connection: sqlite3.Connection) -> list[str]:
    """The cost-constrained tables that still carry ``CHECK (cost_inr = 0)``."""
    pending: list[str] = []
    for table in COST_CONSTRAINED_TABLES:
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        if row is None or not row[0]:
            continue
        if _COST_ZERO_CHECK.search(str(row[0])):
            pending.append(table)
    return pending


def _rebuild_cost_table(connection: sqlite3.Connection, table: str) -> str:
    """Rebuild one table with ``CHECK (cost_inr >= 0)``, keeping every row and index.

    Returns the table name when it was rebuilt, ``""`` when there was nothing to do.
    Raises when the swap would not have produced the intended constraint, because a
    silent no-op here is exactly the failure mode this migration must not have.
    """
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    if row is None or not row[0]:
        return ""
    sql = str(row[0])
    if not _COST_ZERO_CHECK.search(sql):
        return ""

    columns = [
        str(item[1])
        for item in connection.execute(f"PRAGMA table_info({table})").fetchall()
    ]
    if "cost_inr" not in columns:
        return ""
    # An AUTOINCREMENT table keeps its high-water mark in sqlite_sequence; dropping the
    # original row would let a rebuilt table reuse ids of deleted rows, so the value is
    # read here and merged back after the rename.
    sequence = 0
    try:
        seq_row = connection.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)
        ).fetchone()
        if seq_row is not None:
            sequence = int(seq_row[0] or 0)
    except sqlite3.OperationalError:
        sequence = 0
    index_sql = [
        str(item[0])
        for item in connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ?"
            " AND sql IS NOT NULL",
            (table,),
        ).fetchall()
    ]
    trigger_sql = [
        str(item[0])
        for item in connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?"
            " AND sql IS NOT NULL",
            (table,),
        ).fetchall()
    ]

    new_sql = _COST_ZERO_CHECK.sub("CHECK (cost_inr >= 0)", sql)
    new_sql = re.sub(
        r"(CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)['\"`]?"
        + re.escape(table)
        + r"['\"`]?",
        lambda match: match.group(1) + f"{table}__v6",
        new_sql,
        count=1,
        flags=re.IGNORECASE,
    )
    if table not in new_sql or f"{table}__v6" not in new_sql:
        raise sqlite3.OperationalError(
            f"v6: could not rename the rebuilt DDL for {table}; refusing to continue"
        )
    if "cost_inr >= 0" not in new_sql or _COST_ZERO_CHECK.search(new_sql):
        raise sqlite3.OperationalError(
            f"v6: the rebuilt DDL for {table} did not take the new cost check"
        )

    connection.execute(f"DROP TABLE IF EXISTS {table}__v6")
    connection.execute(new_sql)
    named = ", ".join(f'"{name}"' for name in columns)
    connection.execute(
        f'INSERT INTO "{table}__v6" ({named}) SELECT {named} FROM "{table}"'
    )
    connection.execute(f'DROP TABLE "{table}"')
    connection.execute(f'ALTER TABLE "{table}__v6" RENAME TO "{table}"')
    if sequence:
        current = connection.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)
        ).fetchone()
        keep = max(sequence, int(current[0] or 0) if current is not None else 0)
        if current is None:
            connection.execute(
                "INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)", (table, keep)
            )
        else:
            connection.execute(
                "UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (keep, table)
            )
    for statement in index_sql + trigger_sql:
        connection.execute(statement)

    check = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    if check is None or "cost_inr >= 0" not in str(check[0]):
        raise sqlite3.OperationalError(f"v6: {table} did not keep the new cost check")
    return table


def seed_model_prices(connection: sqlite3.Connection) -> int:
    """Insert the reference price rows where they are absent; return how many were added."""
    added = 0
    for seed in MODEL_PRICE_SEEDS:
        price_id = deterministic_id(
            "prc", seed["provider"], seed["model"], _PRICE_EFFECTIVE_FROM
        )
        before = connection.execute(
            "SELECT 1 FROM model_prices WHERE price_id = ?", (price_id,)
        ).fetchone()
        if before is not None:
            continue
        connection.execute(
            """
            INSERT INTO model_prices (
                price_id, provider, model, input_usd_per_m, output_usd_per_m,
                cached_input_usd_per_m, batch_discount, effective_from,
                source_url, retrieved_on, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                price_id,
                seed["provider"],
                seed["model"],
                seed["input_usd_per_m"],
                seed["output_usd_per_m"],
                seed["cached_input_usd_per_m"],
                seed["batch_discount"],
                _PRICE_EFFECTIVE_FROM,
                seed["source_url"],
                _PRICE_RETRIEVED_ON,
                seed["notes"],
                utc_now(),
            ),
        )
        added += 1
    return added


def migrate_v6(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the budget spine. Safe to call on every connect.

    The seven rebuilds run inside one transaction with foreign-key enforcement
    suspended (``PRAGMA foreign_keys`` is a no-op inside a transaction, so it is set
    before ``BEGIN``). No other table references these seven, which is why dropping
    and renaming them cannot orphan a row; the foreign keys they themselves carry
    point at ``briefs`` and ``content_items``, and those parents are never touched.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing = [
        name
        for name in ("schema_migrations", "model_prices", "budget_ledger")
        if name not in existing
    ]
    pending = _zero_cost_tables(connection)
    if (
        not missing
        and not pending
        and _version_number(before) >= int(SCHEMA_VERSION_V6)
    ):
        # Nothing to do, and nothing may be written: an ordinary connect() on an already
        # migrated database must leave every byte of it alone, which is what lets callers
        # compare the file before and after a dry run. A version newer than 6 (v7 and on)
        # counts as "already current" here too: v6 must not stamp 6 over a 7 on every open.
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V6,
            "created_tables": [],
            "rebuilt": [],
            "seeded_prices": 0,
            "applied": False,
        }
    connection.executescript(MIGRATION_V6_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    rebuilt: list[str] = []
    seeded = 0
    try:
        connection.execute("BEGIN IMMEDIATE")
        seeded = seed_model_prices(connection)
        for table in pending:
            done = _rebuild_cost_table(connection, table)
            if done:
                rebuilt.append(done)
        detail = {
            "rebuilt": rebuilt,
            "seeded_prices": seeded,
            "previous_version": before,
        }
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V6, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V6,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V6,
        "created_tables": missing,
        "rebuilt": rebuilt,
        "seeded_prices": seeded,
        "applied": bool(missing or rebuilt or seeded or before != SCHEMA_VERSION_V6),
    }


# ---------------------------------------------------------------------------
# Schema v7: the Studio foundation
# ---------------------------------------------------------------------------
#
# Additive only. Every table here is new; no v1-v6 table is altered, renamed or
# dropped, and no editorial row is written by the migration itself. Brand, source,
# agent and goal seeds are the caller's job (lexbrief.studio.*), so an ordinary
# connect() on a v6 database creates empty structures and stops.
#
# Conventions kept from earlier versions:
#   * TEXT primary keys with a short prefix (``brand_``, ``camp_``, ...). They stay
#     TEXT so a UUID can be stored where the brief asks for one.
#   * Timestamps are UTC ISO-8601 strings written by ``utc_now()``.
#   * Nullable foreign keys default to NULL, never '', so ON DELETE SET NULL and
#     foreign_key_check both behave.
#   * Soft quotas are data (``allocation_soft``), never CHECK-enforced ceilings.
#   * ``secret_refs`` carries references and metadata only. There is no column a
#     plaintext secret could be written into.
#
# The knowledge base full-text index is FTS5 when the SQLite build has it. It is
# created conditionally and the result is recorded in schema_migrations.detail_json;
# without FTS5 the table and its triggers are simply absent and nothing fails.

SCHEMA_VERSION_V7 = "7"

V7_TABLES: tuple[str, ...] = (
    "brand_profiles",
    "brand_pillars",
    "editorial_series",
    "editorial_rules",
    "audience_segments",
    "brand_templates",
    "research_sources",
    "discovered_topics",
    "topic_entities",
    "topic_scores",
    "ideas",
    "campaigns",
    "campaign_approvals",
    "workflow_runs",
    "workflow_stages",
    "agents",
    "goals",
    "goal_measurements",
    "social_accounts",
    "secret_refs",
    "audit_logs",
    "knowledge_entries",
)

MIGRATION_V7_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     TEXT PRIMARY KEY,
    applied_at  TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS brand_profiles (
    profile_id      TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    tagline         TEXT NOT NULL DEFAULT '',
    positioning     TEXT NOT NULL DEFAULT '',
    mission         TEXT NOT NULL DEFAULT '',
    voice_json      TEXT NOT NULL DEFAULT '{}',
    visual_json     TEXT NOT NULL DEFAULT '{}',
    is_default      INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_brand_profiles_default
    ON brand_profiles(is_default) WHERE is_default = 1;

CREATE TABLE IF NOT EXISTS brand_pillars (
    pillar_id       TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL
                    REFERENCES brand_profiles(profile_id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    slug            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    allocation_pct  REAL NOT NULL DEFAULT 0
                    CHECK (allocation_pct >= 0 AND allocation_pct <= 100),
    allocation_soft INTEGER NOT NULL DEFAULT 1
                    CHECK (allocation_soft IN (0, 1)),
    sort_order      INTEGER NOT NULL DEFAULT 0,
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (profile_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_brand_pillars_profile
    ON brand_pillars(profile_id, sort_order);

CREATE TABLE IF NOT EXISTS editorial_series (
    series_id       TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL
                    REFERENCES brand_profiles(profile_id) ON DELETE CASCADE,
    pillar_id       TEXT REFERENCES brand_pillars(pillar_id) ON DELETE SET NULL,
    name            TEXT NOT NULL,
    slug            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    cadence         TEXT NOT NULL DEFAULT '',
    format_json     TEXT NOT NULL DEFAULT '[]',
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (profile_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_editorial_series_profile
    ON editorial_series(profile_id);

CREATE TABLE IF NOT EXISTS editorial_rules (
    rule_id         TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL
                    REFERENCES brand_profiles(profile_id) ON DELETE CASCADE,
    kind            TEXT NOT NULL DEFAULT 'voice',
    title           TEXT NOT NULL,
    body            TEXT NOT NULL DEFAULT '',
    mandatory       INTEGER NOT NULL DEFAULT 0 CHECK (mandatory IN (0, 1)),
    sort_order      INTEGER NOT NULL DEFAULT 0,
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_editorial_rules_profile
    ON editorial_rules(profile_id, kind);

CREATE TABLE IF NOT EXISTS audience_segments (
    segment_id      TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL
                    REFERENCES brand_profiles(profile_id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    slug            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    needs           TEXT NOT NULL DEFAULT '',
    platforms_json  TEXT NOT NULL DEFAULT '[]',
    sort_order      INTEGER NOT NULL DEFAULT 0,
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (profile_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_audience_segments_profile
    ON audience_segments(profile_id, sort_order);

CREATE TABLE IF NOT EXISTS brand_templates (
    template_id     TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL
                    REFERENCES brand_profiles(profile_id) ON DELETE CASCADE,
    kind            TEXT NOT NULL DEFAULT 'thumbnail',
    name            TEXT NOT NULL,
    format          TEXT NOT NULL DEFAULT '',
    spec_json       TEXT NOT NULL DEFAULT '{}',
    is_builtin      INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0, 1)),
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (profile_id, kind, name)
);

CREATE INDEX IF NOT EXISTS idx_brand_templates_profile
    ON brand_templates(profile_id, kind);

CREATE TABLE IF NOT EXISTS research_sources (
    source_id       TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    url             TEXT NOT NULL DEFAULT '',
    kind            TEXT NOT NULL DEFAULT 'rss',
    category        TEXT NOT NULL DEFAULT '',
    pillar_slug     TEXT NOT NULL DEFAULT '',
    reliability     TEXT NOT NULL DEFAULT 'unrated',
    reliability_note TEXT NOT NULL DEFAULT '',
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    is_default      INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    last_fetched_at TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_research_sources_url
    ON research_sources(url) WHERE url <> '';
CREATE INDEX IF NOT EXISTS idx_research_sources_active
    ON research_sources(active, category);

CREATE TABLE IF NOT EXISTS discovered_topics (
    topic_id        TEXT PRIMARY KEY,
    source_id       TEXT REFERENCES research_sources(source_id) ON DELETE SET NULL,
    title           TEXT NOT NULL,
    url             TEXT NOT NULL DEFAULT '',
    canonical_url   TEXT NOT NULL DEFAULT '',
    url_hash        TEXT NOT NULL DEFAULT '',
    content_hash    TEXT NOT NULL DEFAULT '',
    publisher       TEXT NOT NULL DEFAULT '',
    summary         TEXT NOT NULL DEFAULT '',
    pillar_slug     TEXT NOT NULL DEFAULT '',
    published_at    TEXT NOT NULL DEFAULT '',
    event_date      TEXT NOT NULL DEFAULT '',
    retrieved_at    TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'discovered',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_topics_url_hash
    ON discovered_topics(url_hash) WHERE url_hash <> '';
CREATE INDEX IF NOT EXISTS idx_topics_content_hash
    ON discovered_topics(content_hash);
CREATE INDEX IF NOT EXISTS idx_topics_status
    ON discovered_topics(status, retrieved_at);
CREATE INDEX IF NOT EXISTS idx_topics_pillar
    ON discovered_topics(pillar_slug, published_at);
CREATE INDEX IF NOT EXISTS idx_topics_source
    ON discovered_topics(source_id);

CREATE TABLE IF NOT EXISTS topic_entities (
    entity_id       TEXT PRIMARY KEY,
    topic_id        TEXT NOT NULL
                    REFERENCES discovered_topics(topic_id) ON DELETE CASCADE,
    entity_type     TEXT NOT NULL DEFAULT 'other',
    name            TEXT NOT NULL,
    canonical_name  TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    UNIQUE (topic_id, entity_type, name)
);

CREATE INDEX IF NOT EXISTS idx_topic_entities_name
    ON topic_entities(entity_type, name);
CREATE INDEX IF NOT EXISTS idx_topic_entities_topic
    ON topic_entities(topic_id);

CREATE TABLE IF NOT EXISTS topic_scores (
    score_id                TEXT PRIMARY KEY,
    topic_id                TEXT NOT NULL UNIQUE
                            REFERENCES discovered_topics(topic_id) ON DELETE CASCADE,
    brand_fit               REAL NOT NULL DEFAULT 0,
    source_quality          REAL NOT NULL DEFAULT 0,
    timeliness              REAL NOT NULL DEFAULT 0,
    audience_interest       REAL NOT NULL DEFAULT 0,
    originality             REAL NOT NULL DEFAULT 0,
    platform_suitability    REAL NOT NULL DEFAULT 0,
    production_feasibility  REAL NOT NULL DEFAULT 0,
    total                   REAL NOT NULL DEFAULT 0,
    weights_version         TEXT NOT NULL DEFAULT 'v1',
    components_json         TEXT NOT NULL DEFAULT '{}',
    editorial_risk          TEXT NOT NULL DEFAULT 'unrated',
    risk_notes              TEXT NOT NULL DEFAULT '',
    scored_at               TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_topic_scores_total
    ON topic_scores(total, scored_at);

CREATE TABLE IF NOT EXISTS ideas (
    idea_id                 TEXT PRIMARY KEY,
    topic_id                TEXT REFERENCES discovered_topics(topic_id) ON DELETE SET NULL,
    working_title           TEXT NOT NULL DEFAULT '',
    central_question        TEXT NOT NULL DEFAULT '',
    audience                TEXT NOT NULL DEFAULT '',
    thesis                  TEXT NOT NULL DEFAULT '',
    why_now                 TEXT NOT NULL DEFAULT '',
    narrative_structure_json TEXT NOT NULL DEFAULT '[]',
    counterarguments_json   TEXT NOT NULL DEFAULT '[]',
    evidence_required_json  TEXT NOT NULL DEFAULT '[]',
    platforms_json          TEXT NOT NULL DEFAULT '[]',
    formats_json            TEXT NOT NULL DEFAULT '[]',
    differentiation         TEXT NOT NULL DEFAULT '',
    risk_rating             TEXT NOT NULL DEFAULT 'unrated',
    next_action             TEXT NOT NULL DEFAULT '',
    status                  TEXT NOT NULL DEFAULT 'proposed',
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ideas_topic
    ON ideas(topic_id);
CREATE INDEX IF NOT EXISTS idx_ideas_status
    ON ideas(status, updated_at);

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id     TEXT PRIMARY KEY,
    idea_id         TEXT REFERENCES ideas(idea_id) ON DELETE SET NULL,
    topic_id        TEXT REFERENCES discovered_topics(topic_id) ON DELETE SET NULL,
    profile_id      TEXT REFERENCES brand_profiles(profile_id) ON DELETE SET NULL,
    title           TEXT NOT NULL DEFAULT '',
    pillar_slug     TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL DEFAULT 'DISCOVERED',
    risk_flags_json TEXT NOT NULL DEFAULT '[]',
    on_hold_reason  TEXT NOT NULL DEFAULT '',
    approval_id     TEXT NOT NULL DEFAULT '',
    frozen_hash     TEXT NOT NULL DEFAULT '',
    state_changed_at TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_campaigns_state
    ON campaigns(state, updated_at);
CREATE INDEX IF NOT EXISTS idx_campaigns_idea
    ON campaigns(idea_id);

CREATE TABLE IF NOT EXISTS campaign_approvals (
    approval_id     TEXT PRIMARY KEY,
    campaign_id     TEXT NOT NULL
                    REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
    approver        TEXT NOT NULL DEFAULT 'owner',
    approved_at     TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    frozen_json     TEXT NOT NULL DEFAULT '{}',
    schedule_at     TEXT NOT NULL DEFAULT '',
    schedule_tz     TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'active',
    invalidated_at  TEXT NOT NULL DEFAULT '',
    invalidated_reason TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_campaign_approvals_campaign
    ON campaign_approvals(campaign_id, approved_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_campaign_approvals_active
    ON campaign_approvals(campaign_id) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id          TEXT PRIMARY KEY,
    kind            TEXT NOT NULL DEFAULT 'newsroom_run',
    trigger         TEXT NOT NULL DEFAULT 'manual',
    actor           TEXT NOT NULL DEFAULT 'owner',
    status          TEXT NOT NULL DEFAULT 'queued',
    started_at      TEXT NOT NULL DEFAULT '',
    finished_at     TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_status
    ON workflow_runs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_kind
    ON workflow_runs(kind, created_at);

CREATE TABLE IF NOT EXISTS workflow_stages (
    stage_id        TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL
                    REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
    stage           TEXT NOT NULL,
    sequence        INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'pending',
    attempts        INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    started_at      TEXT NOT NULL DEFAULT '',
    finished_at     TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    output_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (run_id, stage)
);

CREATE INDEX IF NOT EXISTS idx_workflow_stages_run
    ON workflow_stages(run_id, sequence);

CREATE TABLE IF NOT EXISTS agents (
    agent_id        TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    role            TEXT NOT NULL DEFAULT '',
    description     TEXT NOT NULL DEFAULT '',
    enabled         INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    provider        TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    prompt_version  TEXT NOT NULL DEFAULT '',
    tools_json      TEXT NOT NULL DEFAULT '[]',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    evaluation_json TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS goals (
    goal_id         TEXT PRIMARY KEY,
    profile_id      TEXT REFERENCES brand_profiles(profile_id) ON DELETE SET NULL,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    goal_type       TEXT NOT NULL DEFAULT 'operational',
    scope           TEXT NOT NULL DEFAULT 'brand',
    owner           TEXT NOT NULL DEFAULT 'owner',
    metric          TEXT NOT NULL DEFAULT '',
    unit            TEXT NOT NULL DEFAULT '',
    baseline_value  REAL,
    target_value    REAL,
    deadline        TEXT NOT NULL DEFAULT '',
    measurement_source TEXT NOT NULL DEFAULT '',
    source_status   TEXT NOT NULL DEFAULT 'unset',
    current_value   REAL,
    status          TEXT NOT NULL DEFAULT 'unset',
    is_demo         INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_goals_status
    ON goals(status, deadline);

CREATE TABLE IF NOT EXISTS goal_measurements (
    measurement_id  TEXT PRIMARY KEY,
    goal_id         TEXT NOT NULL REFERENCES goals(goal_id) ON DELETE CASCADE,
    value           REAL NOT NULL,
    method          TEXT NOT NULL DEFAULT 'manual',
    period_start    TEXT NOT NULL DEFAULT '',
    period_end      TEXT NOT NULL DEFAULT '',
    formula         TEXT NOT NULL DEFAULT '',
    source_ref      TEXT NOT NULL DEFAULT '',
    retrieved_at    TEXT NOT NULL,
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_goal_measurements_goal
    ON goal_measurements(goal_id, retrieved_at);

CREATE TABLE IF NOT EXISTS social_accounts (
    account_id          TEXT PRIMARY KEY,
    platform            TEXT NOT NULL,
    account_name        TEXT NOT NULL DEFAULT '',
    external_account_id TEXT NOT NULL DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'not_configured'
                        CHECK (status IN (
                            'not_configured', 'connected', 'permission_missing',
                            'publishing_unavailable', 'error', 'disabled'
                        )),
    secret_ref          TEXT NOT NULL DEFAULT '',
    scopes_json         TEXT NOT NULL DEFAULT '[]',
    detail_json         TEXT NOT NULL DEFAULT '{}',
    last_checked_at     TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_accounts_platform
    ON social_accounts(platform, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_social_accounts_external
    ON social_accounts(platform, external_account_id) WHERE external_account_id <> '';

CREATE TABLE IF NOT EXISTS secret_refs (
    ref_id          TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    provider        TEXT NOT NULL DEFAULT '',
    purpose         TEXT NOT NULL DEFAULT '',
    storage         TEXT NOT NULL DEFAULT 'dpapi_file',
    file_name       TEXT NOT NULL DEFAULT '',
    fingerprint     TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'active',
    rotated_at      TEXT NOT NULL DEFAULT '',
    revoked_at      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id        TEXT NOT NULL UNIQUE,
    created_at      TEXT NOT NULL,
    actor           TEXT NOT NULL DEFAULT '',
    action          TEXT NOT NULL,
    entity_type     TEXT NOT NULL DEFAULT '',
    entity_id       TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL DEFAULT '',
    entry_hash      TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'studio'
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_created
    ON audit_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_logs_entity
    ON audit_logs(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_action
    ON audit_logs(action, created_at);

CREATE TABLE IF NOT EXISTS knowledge_entries (
    entry_id        TEXT PRIMARY KEY,
    kind            TEXT NOT NULL DEFAULT 'note',
    title           TEXT NOT NULL,
    body            TEXT NOT NULL DEFAULT '',
    campaign_id     TEXT NOT NULL DEFAULT '',
    topic_id        TEXT NOT NULL DEFAULT '',
    source_ref      TEXT NOT NULL DEFAULT '',
    evidence_ref    TEXT NOT NULL DEFAULT '',
    tags_json       TEXT NOT NULL DEFAULT '[]',
    classification  TEXT NOT NULL DEFAULT 'internal',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_knowledge_kind
    ON knowledge_entries(kind, updated_at);
"""

_KNOWLEDGE_FTS_TRIGGERS: tuple[str, ...] = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_knowledge_ai AFTER INSERT ON knowledge_entries BEGIN
        INSERT INTO knowledge_fts(rowid, entry_id, title, body)
        VALUES (new.rowid, new.entry_id, new.title, new.body);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_knowledge_ad AFTER DELETE ON knowledge_entries BEGIN
        DELETE FROM knowledge_fts WHERE rowid = old.rowid;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_knowledge_au AFTER UPDATE ON knowledge_entries BEGIN
        DELETE FROM knowledge_fts WHERE rowid = old.rowid;
        INSERT INTO knowledge_fts(rowid, entry_id, title, body)
        VALUES (new.rowid, new.entry_id, new.title, new.body);
    END
    """,
)


def _version_number(value: object) -> int:
    """The numeric part of a recorded schema version; 0 when absent or not a number."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _has_knowledge_fts(connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'knowledge_fts'"
    ).fetchone()
    return row is not None


def has_v7(connection: sqlite3.Connection) -> bool:
    """Whether every Studio-foundation table is present on this connection."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return set(V7_TABLES) <= names


def _ensure_knowledge_fts(connection: sqlite3.Connection) -> bool:
    """Create the FTS5 index and its sync triggers; return False when FTS5 is absent."""
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts"
            " USING fts5(entry_id UNINDEXED, title, body)"
        )
    except sqlite3.OperationalError:
        return False
    for statement in _KNOWLEDGE_FTS_TRIGGERS:
        connection.execute(statement)
    return True


def migrate_v7(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the Studio foundation tables. Safe to call on every connect.

    Like :func:`migrate_v6`, a database that already records v7 with every table
    present is left byte-for-byte alone. The DDL uses ``CREATE ... IF NOT EXISTS``
    throughout, so a partial earlier attempt is completed rather than repeated.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing = [name for name in V7_TABLES if name not in existing]
    if not missing and _version_number(before) >= int(SCHEMA_VERSION_V7):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V7,
            "created_tables": [],
            "fts5": _has_knowledge_fts(connection),
            "applied": False,
        }

    connection.executescript(MIGRATION_V7_SQL)
    fts5 = _ensure_knowledge_fts(connection)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        detail = {
            "created_tables": missing,
            "fts5": fts5,
            "previous_version": before,
        }
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V7, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V7,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V7,
        "created_tables": missing,
        "fts5": fts5,
        "applied": bool(missing or _version_number(before) < int(SCHEMA_VERSION_V7)),
    }


# ---------------------------------------------------------------------------
# Schema v8 — Phase 6 publishing records
# ---------------------------------------------------------------------------

SCHEMA_VERSION_V8 = "8"

V8_TABLES: tuple[str, ...] = ("publication_records",)

#: One row per (campaign, platform, content item) publication. This is the Studio
#: record; the legacy ``publications`` table stays untouched for the older
#: ``lexbrief.distribute`` pipeline so neither build can corrupt the other's rows.
#:
#: * ``idempotency_key`` is UNIQUE: planning the same package twice returns the
#:   existing row instead of creating a second one, and a timed-out send is always
#:   reconciled against this key before anything is retried.
#: * ``external_id`` is only ever written from a platform's own answer. A partial
#:   unique index refuses the same platform identifier on two rows so a duplicate
#:   post cannot be recorded as two publications.
#: * ``approval_hash`` pins the exact frozen content hash the publication was
#:   planned against; dispatch re-verifies it before sending anything.
MIGRATION_V8_SQL = """
CREATE TABLE IF NOT EXISTS publication_records (
    publication_id   TEXT PRIMARY KEY,
    campaign_id      TEXT NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
    platform         TEXT NOT NULL,
    account_id       TEXT NOT NULL DEFAULT '',
    content_item_id  TEXT NOT NULL DEFAULT '',
    content_version  INTEGER NOT NULL DEFAULT 0,
    title            TEXT NOT NULL DEFAULT '',
    schedule_at      TEXT NOT NULL DEFAULT '',
    schedule_tz      TEXT NOT NULL DEFAULT '',
    schedule_local   TEXT NOT NULL DEFAULT '',
    disclosures_json TEXT NOT NULL DEFAULT '[]',
    media_refs_json  TEXT NOT NULL DEFAULT '[]',
    approval_id      TEXT NOT NULL DEFAULT '',
    approval_hash    TEXT NOT NULL DEFAULT '',
    validation_json  TEXT NOT NULL DEFAULT '{}',
    state            TEXT NOT NULL DEFAULT 'ready'
        CHECK (state IN (
            'ready', 'scheduled', 'publishing', 'published', 'failed',
            'needs_correction', 'cancelled'
        )),
    idempotency_key  TEXT NOT NULL UNIQUE,
    external_id      TEXT NOT NULL DEFAULT '',
    url              TEXT NOT NULL DEFAULT '',
    attempts         INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_attempt_at  TEXT NOT NULL DEFAULT '',
    error            TEXT NOT NULL DEFAULT '',
    recovery         TEXT NOT NULL DEFAULT '',
    verified         INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
    verify_detail    TEXT NOT NULL DEFAULT '',
    published_at     TEXT NOT NULL DEFAULT '',
    detail_json      TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_publication_records_campaign
    ON publication_records(campaign_id);
CREATE INDEX IF NOT EXISTS idx_publication_records_platform
    ON publication_records(platform, state);
CREATE INDEX IF NOT EXISTS idx_publication_records_schedule
    ON publication_records(state, schedule_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_publication_records_external
    ON publication_records(platform, external_id) WHERE external_id <> '';
"""


def has_v8(connection: sqlite3.Connection) -> bool:
    """Whether the publishing-record table is present on this connection."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return set(V8_TABLES) <= names


def migrate_v8(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the Phase 6 publishing table. Safe to call on every connect.

    Additive like v7: a database already recording v8 with the table present is
    left untouched, and ``CREATE ... IF NOT EXISTS`` completes a partial attempt.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing = [name for name in V8_TABLES if name not in existing]
    if not missing and _version_number(before) >= int(SCHEMA_VERSION_V8):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V8,
            "created_tables": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V8_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        detail = {"created_tables": missing, "previous_version": before}
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V8, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V8,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V8,
        "created_tables": missing,
        "applied": bool(missing or _version_number(before) < int(SCHEMA_VERSION_V8)),
    }


# ---------------------------------------------------------------------------
# Schema v9 — Phase 7 experiment registry
# ---------------------------------------------------------------------------

SCHEMA_VERSION_V9 = "9"

V9_TABLES: tuple[str, ...] = ("experiments",)

#: One row per planned or run editorial experiment (MB7-04). An experiment records the
#: question (hypothesis), what is varied (format, pillar, platform or a free-text variant),
#: the metric it will be judged on, and the minimum sample it wants before any conclusion
#: is drawn. Optional start/end dates are ISO dates; ``outcome`` and ``conclusion`` are
#: written by the owner when the experiment closes. Nothing here computes a winner on
#: its own — the performance module does that from stored observations and refuses
#: below ``minimum_n``.
MIGRATION_V9_SQL = """
CREATE TABLE IF NOT EXISTS experiments (
    experiment_id   TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    hypothesis      TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'planned'
        CHECK (status IN ('planned', 'running', 'completed', 'abandoned')),
    pillar_slug     TEXT NOT NULL DEFAULT '',
    format          TEXT NOT NULL DEFAULT '',
    platform        TEXT NOT NULL DEFAULT '',
    metric          TEXT NOT NULL DEFAULT '',
    minimum_n       INTEGER NOT NULL DEFAULT 5 CHECK (minimum_n >= 1),
    variant_a       TEXT NOT NULL DEFAULT '',
    variant_b       TEXT NOT NULL DEFAULT '',
    started_at      TEXT NOT NULL DEFAULT '',
    ended_at        TEXT NOT NULL DEFAULT '',
    outcome         TEXT NOT NULL DEFAULT '',
    conclusion      TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_experiments_status
    ON experiments(status, created_at);
CREATE INDEX IF NOT EXISTS idx_experiments_metric
    ON experiments(metric, platform);
"""


def has_v9(connection: sqlite3.Connection) -> bool:
    """Whether the experiment registry table is present on this connection."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return set(V9_TABLES) <= names


def migrate_v9(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the Phase 7 experiment registry table. Safe to call on every connect.

    Additive like v8: a database already recording v9 with the table present is left
    untouched, and ``CREATE ... IF NOT EXISTS`` completes a partial attempt.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing = [name for name in V9_TABLES if name not in existing]
    if not missing and _version_number(before) >= int(SCHEMA_VERSION_V9):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V9,
            "created_tables": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V9_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        detail = {"created_tables": missing, "previous_version": before}
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V9, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V9,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V9,
        "created_tables": missing,
        "applied": bool(missing or _version_number(before) < int(SCHEMA_VERSION_V9)),
    }


# ---------------------------------------------------------------------------
# Schema v10 — durable execution: leases, idempotency, workers, hosting costs
# ---------------------------------------------------------------------------

SCHEMA_VERSION_V10 = "10"

#: New tables introduced by v10. ``hosting_costs`` is the separate hosting ledger the
#: budget policy keeps beside the AI ledger (FR-070); ``workers`` records live workers so
#: the operator can see which process claims work and when it was last seen.
V10_TABLES: tuple[str, ...] = ("hosting_costs", "workers")

#: Columns added to the pre-existing ``jobs`` table. SQLite has no
#: ``ADD COLUMN IF NOT EXISTS``, so :func:`migrate_v10` adds only the ones whose names are
#: absent from ``PRAGMA table_info(jobs)``. Defaults keep every v9 row valid and mean "no
#: lease", "idempotency key = job_id" (after the backfill) and "no retry/timeout bound".
V10_JOB_COLUMNS: tuple[tuple[str, str], ...] = (
    ("lease_owner", "TEXT NOT NULL DEFAULT ''"),
    ("lease_expires_at", "TEXT NOT NULL DEFAULT ''"),
    ("heartbeat_at", "TEXT NOT NULL DEFAULT ''"),
    ("idempotency_key", "TEXT NOT NULL DEFAULT ''"),
    ("max_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("timeout_seconds", "REAL NOT NULL DEFAULT 0"),
)
V10_JOB_COLUMN_NAMES: tuple[str, ...] = tuple(name for name, _ in V10_JOB_COLUMNS)

MIGRATION_V10_SQL = """
CREATE TABLE IF NOT EXISTS hosting_costs (
    entry_id       TEXT PRIMARY KEY,
    month          TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT 'other'
        CHECK (category IN ('compute', 'storage', 'egress', 'domain', 'backup', 'addon', 'other')),
    vendor         TEXT NOT NULL DEFAULT '',
    description    TEXT NOT NULL DEFAULT '',
    amount_inr     REAL NOT NULL CHECK (amount_inr >= 0),
    billing_period TEXT NOT NULL DEFAULT '',
    incurred_on    TEXT NOT NULL DEFAULT '',
    source_url     TEXT NOT NULL DEFAULT '',
    is_estimate    INTEGER NOT NULL DEFAULT 0 CHECK (is_estimate IN (0, 1)),
    detail_json    TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hosting_costs_month
    ON hosting_costs(month, category);

CREATE TABLE IF NOT EXISTS workers (
    worker_id     TEXT PRIMARY KEY,
    hostname      TEXT NOT NULL DEFAULT '',
    pid           INTEGER NOT NULL DEFAULT 0,
    started_at    TEXT NOT NULL,
    heartbeat_at  TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'idle', 'stopping', 'stopped')),
    detail_json   TEXT NOT NULL DEFAULT '{}',
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workers_status
    ON workers(status, heartbeat_at);
"""


def has_v10(connection: sqlite3.Connection) -> bool:
    """Whether the v10 tables and every new ``jobs`` column are present."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V10_TABLES) <= names:
        return False
    columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(jobs)").fetchall()
    }
    return set(V10_JOB_COLUMN_NAMES) <= columns


def migrate_v10(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the durable-execution schema: job lease/idempotency columns, workers, hosting costs.

    Additive and re-runnable like v9. Tables and the partial unique index use
    ``IF NOT EXISTS``; each missing ``jobs`` column is added by name so a partially applied
    migration completes on the next connect. Existing job rows keep every value and get
    ``idempotency_key = job_id`` (``job_id`` is the primary key, so the unique index over
    non-empty keys cannot collide). Nothing is written when the database is already at v10
    with the full shape.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing_tables = [name for name in V10_TABLES if name not in existing]
    job_columns = {
        str(item[1])
        for item in connection.execute("PRAGMA table_info(jobs)").fetchall()
    }
    missing_columns = [
        name for name in V10_JOB_COLUMN_NAMES if name not in job_columns
    ]
    index_present = (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'idx_jobs_idempotency'"
        ).fetchone()
        is not None
    )
    if (
        not missing_tables
        and not missing_columns
        and index_present
        and _version_number(before) >= int(SCHEMA_VERSION_V10)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V10,
            "created_tables": [],
            "added_columns": [],
            "applied": False,
        }

    # Tables and the index are IF NOT EXISTS and may run before the explicit transaction;
    # executescript commits any open transaction, so it must come first.
    connection.executescript(MIGRATION_V10_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        for name, ddl in V10_JOB_COLUMNS:
            if name not in job_columns:
                connection.execute(f"ALTER TABLE jobs ADD COLUMN {name} {ddl}")
        connection.execute(
            "UPDATE jobs SET idempotency_key = job_id WHERE idempotency_key = ''"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_idempotency"
            " ON jobs(idempotency_key) WHERE idempotency_key <> ''"
        )
        detail = {
            "created_tables": missing_tables,
            "added_columns": missing_columns,
            "previous_version": before,
        }
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V10, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V10,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V10,
        "created_tables": missing_tables,
        "added_columns": missing_columns,
        "applied": bool(
            missing_tables
            or missing_columns
            or not index_present
            or _version_number(before) < int(SCHEMA_VERSION_V10)
        ),
    }


# ---------------------------------------------------------------------------
# Schema v11 — shared source registry, immutable documents, passages, retrieval
# ---------------------------------------------------------------------------

SCHEMA_VERSION_V11 = "11"

#: New tables introduced by v11. ``source_registry`` holds the tier/rights/health
#: metadata from spec §7.2; ``documents``/``document_versions`` keep every fetched raw
#: version immutable (spec §6.2); ``passages`` stores extracted text with exact
#: character offsets (spec §6.3); ``fetch_state`` records ETag/Last-Modified for
#: conditional requests (spec §7.4); ``retrieval_traces`` records what retrieval
#: returned so a claim can be traced back to the evidence bundle (spec §6.4).
V11_TABLES: tuple[str, ...] = (
    "source_registry",
    "documents",
    "document_versions",
    "passages",
    "fetch_state",
    "retrieval_traces",
)

#: Indexes created by v11; checked for presence so a partially applied migration completes.
V11_INDEXES: tuple[str, ...] = (
    "idx_source_registry_active",
    "idx_documents_source",
    "idx_document_versions_document",
    "idx_passages_document",
    "idx_fetch_state_next",
    "idx_retrieval_traces_created",
)

MIGRATION_V11_SQL = """
CREATE TABLE IF NOT EXISTS source_registry (
    source_id        TEXT PRIMARY KEY,
    name             TEXT NOT NULL DEFAULT '',
    publisher        TEXT NOT NULL DEFAULT '',
    category         TEXT NOT NULL DEFAULT '',
    base_url         TEXT NOT NULL DEFAULT '',
    feed_url         TEXT NOT NULL DEFAULT '',
    streams          TEXT NOT NULL DEFAULT '',
    authority_tier   TEXT NOT NULL DEFAULT 'C'
        CHECK (authority_tier IN ('A', 'B', 'C')),
    retrieval_method TEXT NOT NULL DEFAULT 'manual'
        CHECK (retrieval_method IN ('api', 'rss', 'sitemap', 'html', 'document', 'manual')),
    primary_evidence INTEGER NOT NULL DEFAULT 0 CHECK (primary_evidence IN (0, 1)),
    rights_status    TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (rights_status IN ('unreviewed', 'permitted', 'restricted', 'manual_only')),
    robots_status    TEXT NOT NULL DEFAULT 'unknown'
        CHECK (robots_status IN ('unknown', 'allowed', 'disallowed')),
    licence_note     TEXT NOT NULL DEFAULT '',
    terms_url        TEXT NOT NULL DEFAULT '',
    language         TEXT NOT NULL DEFAULT '',
    geography        TEXT NOT NULL DEFAULT '',
    polling_seconds  INTEGER NOT NULL DEFAULT 3600 CHECK (polling_seconds >= 0),
    timeout_seconds  REAL NOT NULL DEFAULT 20,
    parser_version   TEXT NOT NULL DEFAULT '',
    rate_limit       TEXT NOT NULL DEFAULT '',
    active           INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    notes            TEXT NOT NULL DEFAULT '',
    detail_json      TEXT NOT NULL DEFAULT '{}',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_source_registry_active
    ON source_registry(active, authority_tier);

CREATE TABLE IF NOT EXISTS documents (
    document_id        TEXT PRIMARY KEY,
    source_id          TEXT NOT NULL,
    stream             TEXT NOT NULL DEFAULT 'T'
        CHECK (stream IN ('T', 'C', 'L', 'W')),
    canonical_url      TEXT NOT NULL,
    title              TEXT NOT NULL DEFAULT '',
    doc_type           TEXT NOT NULL DEFAULT '',
    issuer             TEXT NOT NULL DEFAULT '',
    jurisdiction       TEXT NOT NULL DEFAULT '',
    language           TEXT NOT NULL DEFAULT '',
    mime_type          TEXT NOT NULL DEFAULT '',
    status             TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'superseded', 'withdrawn', 'corrected',
                          'inaccessible', 'archived')),
    current_version_id TEXT NOT NULL DEFAULT '',
    version_count      INTEGER NOT NULL DEFAULT 0,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    UNIQUE(source_id, canonical_url)
);
CREATE INDEX IF NOT EXISTS idx_documents_source
    ON documents(source_id, status);

CREATE TABLE IF NOT EXISTS document_versions (
    version_id            TEXT PRIMARY KEY,
    document_id           TEXT NOT NULL,
    version_number        INTEGER NOT NULL,
    canonical_url         TEXT NOT NULL DEFAULT '',
    retrieval_url         TEXT NOT NULL DEFAULT '',
    sha256                TEXT NOT NULL,
    raw_key               TEXT NOT NULL DEFAULT '',
    byte_size             INTEGER NOT NULL DEFAULT 0,
    mime_type             TEXT NOT NULL DEFAULT '',
    title                 TEXT NOT NULL DEFAULT '',
    published_at          TEXT NOT NULL DEFAULT '',
    effective_from        TEXT NOT NULL DEFAULT '',
    effective_to          TEXT NOT NULL DEFAULT '',
    retrieved_at          TEXT NOT NULL DEFAULT '',
    extraction_method     TEXT NOT NULL DEFAULT '',
    extraction_confidence REAL NOT NULL DEFAULT 0,
    char_count            INTEGER NOT NULL DEFAULT 0,
    passage_count         INTEGER NOT NULL DEFAULT 0,
    etag                  TEXT NOT NULL DEFAULT '',
    last_modified         TEXT NOT NULL DEFAULT '',
    change_reason         TEXT NOT NULL DEFAULT 'new',
    status                TEXT NOT NULL DEFAULT 'active',
    created_at            TEXT NOT NULL,
    UNIQUE(document_id, version_number),
    UNIQUE(document_id, sha256)
);
CREATE INDEX IF NOT EXISTS idx_document_versions_document
    ON document_versions(document_id, version_number);

CREATE TABLE IF NOT EXISTS passages (
    passage_id   TEXT PRIMARY KEY,
    document_id  TEXT NOT NULL,
    version_id   TEXT NOT NULL,
    ordinal      INTEGER NOT NULL,
    kind         TEXT NOT NULL DEFAULT 'paragraph',
    section_ref  TEXT NOT NULL DEFAULT '',
    page_no      INTEGER NOT NULL DEFAULT 0,
    paragraph_no INTEGER NOT NULL DEFAULT 0,
    char_start   INTEGER NOT NULL,
    char_end     INTEGER NOT NULL,
    char_count   INTEGER NOT NULL,
    text         TEXT NOT NULL,
    text_sha256  TEXT NOT NULL DEFAULT '',
    token_count  INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    UNIQUE(version_id, ordinal)
);
CREATE INDEX IF NOT EXISTS idx_passages_document
    ON passages(document_id, version_id);

CREATE TABLE IF NOT EXISTS fetch_state (
    source_id            TEXT NOT NULL,
    url                  TEXT NOT NULL,
    etag                 TEXT NOT NULL DEFAULT '',
    last_modified        TEXT NOT NULL DEFAULT '',
    content_sha256       TEXT NOT NULL DEFAULT '',
    document_id          TEXT NOT NULL DEFAULT '',
    last_status          TEXT NOT NULL DEFAULT 'never'
        CHECK (last_status IN ('never', 'new', 'changed', 'unchanged',
                               'inaccessible', 'blocked', 'manual_required')),
    last_http_status     INTEGER NOT NULL DEFAULT 0,
    last_error           TEXT NOT NULL DEFAULT '',
    last_checked_at      TEXT NOT NULL DEFAULT '',
    next_check_at        TEXT NOT NULL DEFAULT '',
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    request_count        INTEGER NOT NULL DEFAULT 0,
    detail_json          TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    PRIMARY KEY (source_id, url)
);
CREATE INDEX IF NOT EXISTS idx_fetch_state_next
    ON fetch_state(next_check_at);

CREATE TABLE IF NOT EXISTS retrieval_traces (
    trace_id         TEXT PRIMARY KEY,
    query            TEXT NOT NULL DEFAULT '',
    filters_json     TEXT NOT NULL DEFAULT '{}',
    result_ids_json  TEXT NOT NULL DEFAULT '[]',
    result_count     INTEGER NOT NULL DEFAULT 0,
    lexical_count    INTEGER NOT NULL DEFAULT 0,
    semantic         INTEGER NOT NULL DEFAULT 0 CHECK (semantic IN (0, 1)),
    duration_ms      REAL NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_retrieval_traces_created
    ON retrieval_traces(created_at);
"""


def has_v11(connection: sqlite3.Connection) -> bool:
    """Whether every v11 table and index is present."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V11_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    return set(V11_INDEXES) <= indexes


def migrate_v11(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the shared source/evidence/RAG schema (spec §6, §7.2).

    Additive and re-runnable like v10: every table and index uses ``IF NOT EXISTS``, so a
    partially applied migration completes on the next connect. Nothing is written when the
    database is already at v11 with the full shape. No existing table is altered.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing_tables = [name for name in V11_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V11_INDEXES if name not in indexes]
    if (
        not missing_tables
        and not missing_indexes
        and _version_number(before) >= int(SCHEMA_VERSION_V11)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V11,
            "created_tables": [],
            "created_indexes": [],
            "applied": False,
        }

    # Tables and indexes are IF NOT EXISTS; executescript commits any open transaction,
    # so it must come first.
    connection.executescript(MIGRATION_V11_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        detail = {
            "created_tables": missing_tables,
            "created_indexes": missing_indexes,
            "previous_version": before,
        }
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V11, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V11,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V11,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "applied": bool(
            missing_tables
            or missing_indexes
            or _version_number(before) < int(SCHEMA_VERSION_V11)
        ),
    }


# ---------------------------------------------------------------------------
# Schema v12 — legal intelligence (defined in migrations_v12.py, re-exported)
# ---------------------------------------------------------------------------

from lexbrief.storage.migrations_v12 import (  # noqa: E402
    MIGRATION_V12_SQL,
    SCHEMA_VERSION_V12,
    V12_INDEXES,
    V12_TABLES,
    has_v12,
    migrate_v12,
)


# ---------------------------------------------------------------------------
# Schema v13 — expert and editorial engine (defined in migrations_v13.py)
# ---------------------------------------------------------------------------

from lexbrief.storage.migrations_v13 import (  # noqa: E402
    MIGRATION_V13_SQL,
    SCHEMA_VERSION_V13,
    V13_INDEXES,
    V13_TABLES,
    has_v13,
    migrate_v13,
)

# ---------------------------------------------------------------------------
# Schema v14 — QC, risk routing, human review queue and incident cases
# ---------------------------------------------------------------------------

from lexbrief.storage.migrations_v14 import (  # noqa: E402
    MIGRATION_V14_SQL,
    SCHEMA_VERSION_V14,
    V14_INDEXES,
    V14_TABLES,
    V14_TRIGGERS,
    has_v14,
    migrate_v14,
)


# ---------------------------------------------------------------------------
# Schema v15 — website pages, revisions, deploys, newsletter and DNS gate
# ---------------------------------------------------------------------------

from lexbrief.storage.migrations_v15 import (  # noqa: E402
    MIGRATION_V15_SQL,
    SCHEMA_VERSION_V15,
    V15_INDEXES,
    V15_TABLES,
    has_v15,
    migrate_v15,
)


# ---------------------------------------------------------------------------
# Schema v16 — distribution connector configuration and health history (R8)
# ---------------------------------------------------------------------------

from lexbrief.storage.migrations_v16 import (  # noqa: E402
    MIGRATION_V16_SQL,
    SCHEMA_VERSION_V16,
    V16_INDEXES,
    V16_TABLES,
    has_v16,
    migrate_v16,
)


# ---------------------------------------------------------------------------
# Schema v17 — analytics events, content features, ML registry and AI visibility (R9)
# ---------------------------------------------------------------------------

from lexbrief.storage.migrations_v17 import (  # noqa: E402
    MIGRATION_V17_SQL,
    SCHEMA_VERSION_V17,
    V17_INDEXES,
    V17_TABLES,
    V17_TRIGGERS,
    has_v17,
    migrate_v17,
)
