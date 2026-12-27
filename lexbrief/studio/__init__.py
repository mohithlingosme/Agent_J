"""MohithBrief Studio: the owner-facing services and pages added on top of LexBrief.

Nothing in this package replaces the existing editorial pipeline. Each module is a
small, testable service the Studio blueprint and the JSON API both call:

* :mod:`lexbrief.studio.audit` — hash-chained audit log (SQLite) mirrored to JSONL.
* :mod:`lexbrief.studio.secrets` — DPAPI-encrypted secret vault; the database holds
  references and fingerprints only, never a plaintext value.
* :mod:`lexbrief.studio.brand` — Brand Studio seeds and CRUD (profile, pillars with
  soft allocation guidance, voice rules, audiences, series, template registry).
* :mod:`lexbrief.studio.workflow` — newsroom run records and their stages. A run is
  recorded as queued; no stage is ever marked running until a real executor exists.
* :mod:`lexbrief.studio.envsettings` — server-side ``.env`` import/export that
  preserves unknown variables and masks secret values.
* :mod:`lexbrief.studio.web` — the Studio HTML pages (Newsroom, Brand, Settings)
  mounted on the existing admin guard and CSRF protection.
* :mod:`lexbrief.studio.api` — the ``/studio/api`` JSON API with a uniform
  ``{ok, data, error}`` envelope and Pydantic request validation.
* :mod:`lexbrief.studio.netguard` — SSRF-safe URL guard for user-supplied
  research source URLs (scheme allow-list, DNS resolve-reject, redirect recheck).
* :mod:`lexbrief.studio.research` — DB-backed research sources, RSS/Atom
  collection, dedupe, entity extraction and topic decisions.
* :mod:`lexbrief.studio.scoring` — explainable seven-component topic scoring
  with editorial risk kept as an independent field.
* :mod:`lexbrief.studio.untrusted` — treats fetched source text as data: detects
  instruction-like sentences, strips them before any model sees the text, and wraps
  text in untrusted-data delimiters.
* :mod:`lexbrief.studio.claims_auto` — lifts a brief's stored context into the
  evidence ledger right after generation and again inside the publishing gate.
* :mod:`lexbrief.studio.dossier` — read-only research dossier per topic (dates,
  entities, legal provisions, gaps, primary-source priority) plus an owner-edited
  section stored in ``detail_json``.
* :mod:`lexbrief.studio.campaigns` — the brief §7 campaign state machine: explicit
  edges, reason-required exceptions, approval-gated publishing steps, audited moves.
* :mod:`lexbrief.studio.review` — enhanced-review risk flags and per-risk checklists
  that must be complete before an approval can be frozen.
* :mod:`lexbrief.studio.approval` — approval freeze with a SHA-256 content hash over
  the exact frozen versions and campaign details, plus live re-verification.
* :mod:`lexbrief.studio.ideation` — validated twelve-field editorial angles (>= 3 per
  topic), idempotent save, and select → campaign creation.
* :mod:`lexbrief.studio.formats` — Pydantic contracts and deterministic offline generation
  for the eleven Script Studio formats from a brief and dossier only.
* :mod:`lexbrief.studio.scripts` — Script Studio service: immutable script versions stored
  on content items, editor edits appended as new versions, side-by-side diffs, live claim
  coverage from the evidence ledger, and optional campaign pinning.
"""
