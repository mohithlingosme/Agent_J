# Database migration plan — schema v4 to v5 (Phase 0)

The existing database is `data/lexbrief.db`, SQLite, **schema v4**, version recorded
in the `meta` table (`schema_version`), not `PRAGMA user_version` — that stays the
mechanism. Current live content: 2,491 articles, 2,239 events, 34 briefs, 112 runs.

## 1. Rules this migration obeys

1. **Additive only.** No existing table is dropped, renamed or rebuilt. No existing
   column changes type. `articles`, `events`, `event_sources`, `briefs`, `runs`,
   `meta` keep their definitions and their data.
2. **`CREATE TABLE IF NOT EXISTS` in `SCHEMA_SQL` plus one guarded `_migrate_v5()`,**
   following the exact pattern `_migrate_briefs()` already uses, so opening an old
   database upgrades it in place and opening a new one creates everything at once.
3. **Idempotent.** Running the migration twice changes nothing the second time, and
   every backfill `UPDATE` is conditioned on the target still being empty.
4. **Backup first, always.** `initialize_schema()` is only reached through
   `connect()` + `Repository`, so a v4→v5 step takes a timestamped copy into
   `data/backups/` before the first write and refuses to run if the copy fails.
   This matches §28 rule "before any destructive operation, create a backup".
5. **Reversible by inspection.** Because nothing is removed, "rolling back" means
   restoring the pre-migration copy, which `scripts\publish.cmd backup` already
   produces and a new `restore` command will consume.
6. Existing immutability guard on successful briefs
   (`ON CONFLICT ... WHERE status <> 'ok'`) is untouched. Approved content is never
   silently overwritten (§28 rule 12).

## 2. New tables (schema v5)

Naming follows the existing style: snake_case, `*_id` text primary keys derived from
a stable key rather than a timestamp, `created_at` / `updated_at` ISO-8601 UTC.

### Content lifecycle

| Table | Purpose | Key columns |
| --- | --- | --- |
| `content_items` | one row per article/explainer/video/newsletter — the spine of §23's lifecycle | `item_id` PK, `kind`, `event_id` FK→events, `brief_id` FK→briefs, `title`, `state`, `risk_level`, `needs_human_review`, `parent_item_id`, `created_at`, `updated_at` |
| `content_versions` | every draft, rewrite and correction, so §12's version comparison works | `version_id` PK, `item_id` FK, `number`, `headline`, `body_md`, `model`, `prompt_version`, `origin` (generated/edited), `created_at` |
| `content_states` | append-only state history; the per-platform status §23 requires | `item_id`, `state`, `platform`, `changed_at`, `note` (PK on the three) |

`state` is the brief's lifecycle vocabulary:
`IDEA, RESEARCHING, VERIFIED, DRAFTING, EDITING, SEO_READY, CREATIVE_READY,
APPROVAL, SCHEDULED, PUBLISHED, ANALYSING, FAILED, DEFERRED, REJECTED,
CORRECTION_REQUIRED, CANCELLED, ARCHIVED`, enforced by a `CHECK` constraint so a typo
cannot create a hidden state.

### Research and evidence (§10, §11)

| Table | Purpose | Key columns |
| --- | --- | --- |
| `dossiers` | the research dossier behind every important item | `dossier_id` PK, `item_id`, `question`, `background_md`, `timeline_json`, `conclusions_md`, `status`, timestamps |
| `citations` | one source record, stored separately from prose as required | `citation_id` PK, `item_id`, `url`, `title`, `publisher`, `published_at`, `source_type` (primary/official/secondary), `accessed_at`, `document_ref`, `licence` |
| `evidence_claims` | the claim-level ledger | `claim_id` PK, `item_id`, `claim_text`, `claim_type` (fact/allegation/analysis/opinion), `status` (VERIFIED / PARTIALLY_VERIFIED / CONFLICTING / UNVERIFIED / OUTDATED / REQUIRES_HUMAN_REVIEW), `event_date`, `reviewer_note` |
| `evidence_links` | claim ↔ citation, with the supporting extract | `claim_id`, `citation_id`, `stance` (supports/contradicts), `extract`, PK on the pair |

`briefs.context_json` already carries the extraction; the v5 step **lifts** each
successful brief's facts and caveats into `evidence_claims` rows so the ledger is
queryable instead of buried in one blob, and records the source article URL into
`citations`. This backfill is `WHERE NOT EXISTS`-guarded, so a re-run does nothing.

### Editorial memory (§13)

| Table | Purpose | Key columns |
| --- | --- | --- |
| `editorial_feedback` | owner edits and verdicts, never discarded | `feedback_id` PK, `item_id`, `kind` (edit/approve/reject/rate/note), `text`, `created_at` |
| `editorial_profiles` | **versioned, owner-approved** style profile | `profile_id` PK, `version`, `profile_json`, `state` (proposed/approved/rejected), `based_on_feedback_json`, `created_at`, `approved_at` |

The active profile is the highest `version` with `state='approved'`. An automated
summary may only ever insert `state='proposed'` — that is the code-level guarantee
behind "do not automatically overwrite the editorial profile based on one example".

### SEO (§14)

`seo_records`: `item_id` PK, `slug`, `meta_title`, `meta_description`,
`primary_keyword`, `keywords_json`, `search_intent`, `alt_text_json`,
`internal_links_json`, `schema_type`, `canonical_url`, `checked_at`,
`source` (`computed` / `imported`). **No keyword volume or ranking column is added
until real Search Console data exists.** The brief forbids fabricated volumes, and a
nullable column is how those get invented later — so the table stores only what code
can derive locally or what an import actually returned.

### Media, creative and video (§15, §16, §21)

| Table | Purpose | Key columns |
| --- | --- | --- |
| `media_assets` | every image, graphic, audio track, subtitle and clip | `asset_id` PK, `item_id`, `kind` (image/graphic/chart/thumbnail/video/audio/srt), `path`, `sha256`, `bytes`, `mime`, `width`, `height`, `duration_s`, `provider`, `model`, `prompt`, `licence`, `licence_url`, `attribution`, `rights_reviewed`, `created_at` |
| `video_projects` | one renderable project per video | `project_id` PK, `item_id`, `format`, `aspect`, `state`, `project_dir`, `script_md`, `storyboard_json`, `render_profile` |
| `video_scenes` | scenes kept individually so §6's "change a scene without recreating the video" works | `scene_id` PK, `project_id`, `position`, `kind` (clip/graphic/chart/card/narration), `duration_s`, `asset_id` FK, `text`, `prompt`, `notes` |

One `media_assets` table covers audio and subtitles rather than separate tables —
fewer tables to keep consistent, and the columns that matter (`kind`, `duration_s`,
`path`, `sha256`) are shared. `path` is always under
`data/media/<item_id>/<asset_id><ext>`: files are addressed by content ID exactly as
§21 demands, never by a slug derived from a headline.

### Providers, jobs, cost (§4, §5, §20, §25)

| Table | Purpose | Key columns |
| --- | --- | --- |
| `providers` | the registry §5-C requires | `provider_id` PK, `name`, `task` (image/video/speech/publish), `model`, `url`, `licence`, `free_eligible`, `payment_required`, `api_available`, `state` (`FREE_AND_AVAILABLE` / `FREE_BUT_QUEUED` / `FREE_QUOTA_EXHAUSTED` / `TEMPORARILY_UNAVAILABLE` / `MANUAL_BROWSER_REQUIRED` / `UNSUPPORTED_OR_PAID`), `quota_note`, `last_ok_at`, `last_error`, `updated_at` |
| `provider_calls` | one row per outbound generation attempt | `call_id` PK, `provider_id`, `task`, `item_id`, `state`, `started_at`, `finished_at`, `http_status`, `bytes`, `cost_inr` **`CHECK (cost_inr = 0)`**, `request_json`, `error` |
| `jobs` | persistent queue replacing the in-memory `JobManager` | `job_id` PK, `kind`, `item_id`, `priority`, `state` (queued/running/ok/error/deferred/cancelled), `payload_json`, `run_after`, `attempts`, `max_attempts`, `last_error`, `created_at`, `updated_at` |
| `agent_runs` | observability for each skill stage | `agent_run_id` PK, `skill`, `item_id`, `model`, `prompt_version`, `state`, `duration_s`, `tokens_prompt`, `tokens_eval`, `error`, `started_at` |
| `source_health` | Source Intelligence | `source` PK, `last_ok_at`, `last_error`, `consecutive_failures`, `articles_stored`, `checked_at` |

The `CHECK (cost_inr = 0)` is a real guard, not decoration: any adapter that tries to
record a non-zero spend fails at the database layer. It does **not** replace the code
policy — the policy module must refuse the request before it is ever sent; the
constraint only guarantees we can never *forget* to log a paid call.

### Analytics (§19)

`analytics_snapshots`: `snapshot_id` PK, `item_id`, `platform`, `metric`, `value`,
`unit`, `observed_at`, `source` (`imported` / `manual` / `api`). Metric names are free
text with a small allow-list in code, and `source` makes it impossible to present a
hand-typed number as if the platform reported it. Until a real connection exists the
table is simply empty and the UI says so.

## 3. Backfill map

| Existing | Becomes |
| --- | --- |
| `briefs` with `status='ok'` (29 rows) | one `content_items(kind='brief')` + one `content_versions(number=1, origin='generated')` |
| `briefs.publish_status` | `content_items.state`: `published` → `PUBLISHED`, `pending` → `APPROVAL` |
| `events` with no brief (2,204 pending) | left alone; they remain the discovery queue, not items |
| `briefs.context_json` facts / caveats | `evidence_claims` rows + `citations` from `event_sources` URLs |
| `data/social/instagram/<brief_id>/<stamp>/` | `media_assets` + `content_items(kind='instagram')` with `parent_item_id` of the brief |
| `data/social/youtube/<week>/` | `content_items(kind='youtube')` + one `video_projects` row |
| `runs` rows still `running` (78) | `state` unchanged but annotated `abandoned` in `stats_json` by a one-time reconciliation, since their locks are stale |

Backfill runs only once, guarded by a `meta` key (`v5_backfill_at`). The social
mapping is deliberately conservative: it registers what already exists on disk rather
than regenerating anything, so no model call is spent on the migration.

## 4. Indexing and size expectations

| Index | Reason |
| --- | --- |
| `content_items(state, updated_at)` | Control Room and every list page filters on state |
| `evidence_claims(item_id, status)`, `evidence_claims(status)` | the verification report before approval |
| `media_assets(item_id, kind)`, `media_assets(sha256)` | asset lookup and duplicate prevention |
| `jobs(state, priority, run_after)` | queue drain without a table scan |
| `provider_calls(provider_id, started_at)` | provider health and failure history |
| `analytics_snapshots(item_id, platform, observed_at)` | trend queries |

At current volume every new table starts empty and the whole migration takes well
under a second. Growth is bounded by the queue, not by the corpus: even at 10 items a
day, `content_items` and `evidence_claims` stay in the tens of thousands of rows,
which SQLite on this laptop handles without tuning. `media_assets` stores metadata
only — the files live on disk — so the database does not grow with video.

## 5. Implementation order and tests

1. `docs/DATABASE_MIGRATION_PLAN.md` approved (this file).
2. Add `lexbrief/storage/migrations.py` holding `_migrate_v5()` so `schema.py` keeps
   its single responsibility, plus `SCHEMA_VERSION = "5"`.
3. Unit tests against a **v4 fixture database** built by the current code:
   open → v5 present → row counts of v4 tables identical → backfill counts correct →
   second open is a no-op → `cost_inr = 1` insert raises.
4. A guard test that the v4→v5 step takes a backup before writing, by pointing roots
   at a temp directory and asserting the copy exists after migration.
5. Only then do any of the new tables get a writer.

Nothing in this plan is destructive, so it does not need owner approval to *describe*
— but the migration must not run against the live `data/lexbrief.db` until the Phase 0
defects in §6 of the architecture audit are cleared and a backup is verified.
