# Phase 4 report — Writing and content packages (Script Studio)

Date: 2026-12-16. Status: implemented and tested on temporary databases; live database not touched; no commits made (owner commits).

## What was implemented

- **MB4-01 Format contracts and generation** (`lexbrief/studio/formats.py`, 997 lines):
  - Eleven Pydantic draft contracts (`extra="forbid"`): `WebsiteArticle`, `YouTubeDocumentaryScript`, `YouTubeShortsScript`, `LinkedInPost`, `LinkedInCarouselOutline`, `InstagramReelScript`, `InstagramCarouselOutline`, `FacebookAdaptation`, `XThread`, `ThreadsPost`, `NewsletterDraft`; registered in `FORMATS` with `FORMAT_LABELS` and `PLATFORM_FOR_FORMAT` (8 distinct platforms). `FORMATS` has 11 entries.
  - `validate_draft(fmt, data)` returns the normalised dict or raises `FormatError(message, errors=[{loc, msg, type}])`; `generate_draft(fmt, brief, dossier=None)` is deterministic, offline and reads only the brief and dossier; `render_draft(fmt, payload)` renders stored draft payloads to plain text. Nothing is invented beyond the supplied brief/dossier text; empty or too-thin briefs raise `FormatError` (for example an empty brief: "the editorial brief has no content to generate from"; an X thread needs two posts minimum; a Shorts script needs 2 scenes minimum).
- **MB4-02 Version history, side-by-side diff and claim coverage** (`lexbrief/studio/scripts.py`, 881 lines):
  - Scripts are stored on the existing `content_items` / `content_versions` tables (no schema change; schema stays v7). Item id is deterministic `deterministic_id("itm", "script", brief_item_id, format)`; kind maps each format to an existing content kind (`explainer`, `video_script`, `social_thread`, `newsletter`). `prompt_version` is `formats-v1:<format>`; `body` holds the rendered plain text; `what_happened` holds a JSON envelope `{format, payload, generated_from{brief_item_id, brief_version, brief_brief_id, topic_id, campaign_id}, origin: "generated"|"editor_edit", generator: "formats-v1", edit: {base_version, note, edited_at}|null}`.
  - `generate_script(conn, brief_item_id, format, *, brief_version=None, topic_id="", campaign_id="", actor)` reads the brief version (pinned or current), builds the dossier when a topic is linked, best-effort backfills brief claims into the evidence ledger, generates and appends a new version (never overwrites an existing version), audits `editorial.script.generated`. Regenerating creates version N+1. Re-running with a campaign id pins `{item_id, version}` into the campaign `content_refs` via `campaigns.update_campaign_detail` (audit `editorial.campaign.script_linked`), which invalidates an active campaign approval and moves an `APPROVED` campaign back to `AWAITING_CAMPAIGN_APPROVAL` while a frozen approval keeps pointing at the earlier version.
  - `edit_script(conn, item_id, text, *, note="", actor)` appends an editor edit as a new version with `origin: "editor_edit"`, `base_version`, note and timestamp; refuses empty text, text over 60,000 chars, notes over 500 chars, and a no-op edit identical to the current version ("the edit is identical to version N; nothing was saved"); audits `editorial.script.edited`. `list_scripts` ordering is deterministic (ordered by the most recently written version's monotonic `version_id`, then item id, so second-resolution timestamps cannot shuffle results).
  - `diff_versions(conn, item_id, from_version, to_version)` returns side-by-side rows `{kind: same|changed|added|removed, left_no, right_no, left, right}`, stats, `identical` flag and a unified diff string; missing versions raise `ScriptError` code `not_found`.
  - `claim_coverage(conn, item_id, *, version=None)` reads the evidence ledger claims attached to the source brief item and buckets them against the rendered script text: `supported` (used and verified), `requires_review` (used but not verified), `omitted` (not used and not verified), `verified_not_used` (not used but verified, kept so the total equals the ledger count). Returns `counts`, `total`, `ledger_total`, `labels` and `matches_ledger`. Coverage is computed live from the ledger, never stored separately.
- **MB4-03 Script Studio page and editor actions** (`lexbrief/studio/web.py`, `lexbrief/admin/templates/studio_scripts.html` 250 lines, `base.html`, `panel.css`):
  - New nav item "Scripts" and `GET /studio/scripts` (read-only GET; writes nothing): brief/topic/campaign pickers, format cards for all 11 formats with generate / regenerate-as-new-version forms, script list, selected script with version history table, GET side-by-side comparison form (`from_version`/`to_version`), claim coverage section (bucket counts with "matches ledger" indicator and per-bucket claim lists with status badges), rendered current text and an edit form.
  - `POST /studio/scripts/generate` and `POST /studio/scripts/edit` call the service with the session admin as actor, mirror to the audit log, and flash the saved version number; errors flash as error messages without writing.
  - `POST` handlers are CSRF-protected like the rest of the Studio panel; all visible controls are labelled; no inline style or script; no positive tabindex.
  - JSON API (`lexbrief/studio/api.py`): `GET /studio/api/scripts/briefs`, `GET /studio/api/scripts`, `POST /studio/api/scripts/generate` (201 for a first version, 200 for a new version), `POST /studio/api/scripts/<item_id>/edit`, `GET /studio/api/scripts/<item_id>`, `GET /studio/api/scripts/<item_id>/diff`, `GET /studio/api/scripts/<item_id>/coverage`; request models `ScriptGenerateRequest`, `ScriptEditRequest` (`extra="forbid"`, format validator); `ScriptError` maps to 404/409/400 with details.

## Files and database changes

- New: `lexbrief/studio/formats.py`, `lexbrief/studio/scripts.py`, `lexbrief/admin/templates/studio_scripts.html`, `tests/test_studio_scripts.py` (822 lines, 12 test functions).
- Edited: `lexbrief/studio/web.py` (Script Studio GET/POST routes, imports), `lexbrief/admin/templates/base.html` (Scripts nav link), `lexbrief/admin/static/panel.css` (script text, diff row highlight classes), `lexbrief/studio/api.py` (script request models and six routes), `lexbrief/studio/__init__.py` (docstring), `tests/test_studio_panel.py` (`/studio/scripts` added to the accessible-controls audit).
- Database: no schema change in Phase 4 (`SCHEMA_VERSION` remains 7, verified by import). Script versions use existing `content_items` / `content_versions`, the JSON envelope lives in the existing `what_happened` column, audit rows use existing `audit_logs`. Live database not touched.

## Tests executed and results

- `tests/test_studio_scripts.py` alone after fixes → **12 passed** in 12.85s (first run: 10 passed, 2 failed; both were test/ordering defects — `list_scripts` tied on second-resolution `updated_at` was made deterministic by ordering on the newest `version_id`, and the no-op edit test now passes the current version's text).
- `tests/test_studio_scripts.py tests/test_studio_panel.py` → **28 passed** in 49.42s.
- Regression batch A (`tests/test_studio_audit.py tests/test_studio_brand.py tests/test_studio_editorial.py tests/test_studio_envsettings.py tests/test_studio_netguard.py tests/test_studio_research.py tests/test_studio_secrets.py tests/test_studio_workflow.py tests/test_migrations_v5.py tests/test_migrations_v6.py tests/test_migrations_v7.py tests/test_evidence_ledger.py tests/test_admin_panel.py tests/test_admin_studio.py`) → **332 passed, 1 skipped** in 344.56s.
- Regression batch B (`tests/test_content_lifecycle.py tests/test_content_sync.py tests/test_content_cli.py tests/test_evidence_cli.py tests/test_evidence_gate.py tests/test_evidence_identifiers.py tests/test_evidence_report.py tests/test_evidence_text.py tests/test_admin_auth.py tests/test_admin_providers.py tests/test_admin_distribute.py tests/test_creative_studio.py tests/test_seo_studio.py tests/test_video_studio.py`) → **477 passed** in 235.73s.
- Coverage highlights in `tests/test_studio_scripts.py`: all 11 format contracts accept a valid draft and refuse bad shapes; generation is deterministic and reads only brief and dossier; empty and insufficient briefs refused; scripts stored as append-only versions with deterministic ids and audit rows; editor edit appends a new version, refuses no-op/empty/missing; diff is side-by-side and reports identical versions; coverage buckets match the ledger and totals; protected (`approval`) script refuses a new version without force (`ScriptError` code `conflict`); regenerate invalidates a campaign approval and keeps the frozen version; Script Studio page requires login, GET writes nothing, and the generate/regenerate/edit/diff flow works; API CRUD, validation and CSRF.

## Integrations actually connected and verified

- None external. Formats and scripts are deterministic and offline: no model calls, no network calls, no paid provider. No TTS, publishing, social or analytics provider was connected. All tests ran on temporary SQLite databases.

## Known limitations

- Generation is deterministic template rendering from the brief and dossier text, not model-written prose; it is honest, reproducible and cannot invent facts, but wording is formulaic. A model-assisted draft can be layered on later without changing the storage or contracts.
- The draft payload plus metadata is serialised into the existing `what_happened` text column rather than a dedicated column or table (no schema change was allowed; v7 is pinned by tests).
- Claim coverage matches ledger claim text to the rendered text by normalised substring (curly quotes straightened, whitespace collapsed, case-insensitive); paraphrased claims in an editor rewrite can drop out of "used" and appear in `omitted`/`verified_not_used`. `verified_not_used` is an extra bucket beyond the three named in the backlog so the bucket total always equals the ledger count.
- The script item stays in `drafting`; campaign transitions do not yet drive script lifecycle states automatically (same gap as `CONTENT_LIFECYCLE_MAP` in Phase 3).
- `source_article_ids` on script versions is empty; source links live on the brief item.
- No screenshot/visual verification of the Script Studio page; checks are HTML-level (render, labelled controls, no inline style/script, no positive tabindex, GET writes nothing).

## Security and operational concerns

- Script routes require the authenticated panel session and CSRF token; GET routes perform no writes (verified by table-count comparison). API POSTs require the CSRF header like the rest of the Studio API.
- Regenerating or editing never modifies an existing version; a script item in a protected lifecycle state (approval and later) refuses new versions through `ContentStore` with a conflict error, so frozen material cannot be overwritten through this path.
- Linking a regenerated script version to a campaign invalidates an active approval and sends an `APPROVED` campaign back to approval, so a changed script cannot stay approved silently.
- Inputs are length-limited (edit text 60,000 chars, note 500 chars); HTML is escaped by Jinja; claim matching is read-only against the ledger.
- Live database untouched; it will auto-migrate v6 → v7 on the next live entry, so a verified backup should be taken first. No commits made.

## Remaining tasks for the next phase (Phase 5 — Media production)

- MB5-01 TTS provider abstraction with honest states (no provider → `unconfigured`, never fake audio), local voice option documented.
- MB5-02 Asset provenance completion (source, licence basis, restrictions, acquisition date, permitted uses) + new asset types (voice-over, captions, video export) + campaign association + search/filter/preview.
- MB5-03 Dedicated render worker path through the `jobs` queue (render job leased, attempts, idempotency, never inside a web request); QC report (duration, loudness target, caption sync, missing assets) stored.
- MB5-04 Export profiles 16:9 / 9:16 with configurable resolution/bitrate/fps/audio level/caption style; thumbnail generation via the existing renderer.
- MB5-05 FFmpeg integration check + honest refusal; a rendered file is probed and reported; without FFmpeg stays `unavailable`.
- MB5-06 Remotion adapter only if Node is installed and the owner confirms Free License eligibility (documented decision, licence note, render test).
