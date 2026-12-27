# 12 — Project skills and toolkit plugin plan

**Phase 0 deliverable 12 of 13.** Plans the 12 project-specific Qoder Skills and
the `mohithbrief-engineering-toolkit` plugin required by brief §13. Nothing has
been created yet; Phase 0 only fixes the design and the verified packaging
format. Creation happens after the owner confirms Phase 1 and follows the
built-in `skill-creator` and `plugin-creator` skills.

## 1. Packaging facts verified 2026-12-16 (`docs.qoder.com/cli/plugins-reference`)

- Manifest path is `.qoder-plugin/plugin.json` (optional, but recommended).
  Required field: `name` (unique, no spaces). Optional: `version`,
  `displayName`, `description`, `author {name,email,url}`, `homepage`,
  `repository`, `license`, `keywords`, `dependencies`.
- Component fields (paths or inline): `commands`, `agents`, `skills`,
  `outputStyles`, `workflowsPath`/`workflowsPaths`, `hooks`, `mcpServers`,
  `settings` (only `agent` key currently supported).
- Conventional directories: `commands/*.md`, `agents/*.md`,
  `skills/<name>/SKILL.md`, `hooks/hooks.json`, `output-styles/`, `workflows/`,
  `bin/`, `.mcp.json` (fallback `mcp.json`).
- A `validate` subcommand exists; run it on the plugin directory before delivery.
- Marketplace manifest (`marketplace.json`) requires `name`, `owner`, `plugins[]`
  entries with matching `name` + `source`; not needed for a local personal
  toolkit.

## 2. Proposed location and layout (in the workspace, not the live repo)

```
mohithbrief-studio/
  qoder-toolkit/
    mohithbrief-engineering-toolkit/
      .qoder-plugin/plugin.json
      README.md
      skills/<12 skills below>/SKILL.md  (+ references/, scripts/)
      commands/{audit-repo,review-migration,test-adapter,check-publishing-safety,release-gate}.md
      agents/{frontend-engineer,backend-engineer,database-engineer,test-engineer,security-reviewer,media-pipeline-engineer}.md
      hooks/hooks.json            (optional; proposed minimal guard)
```

No `.mcp.json` initially — the toolkit uses deterministic Python scripts already
in the repo (stdlib only) instead of adding MCP servers that would widen the
attack surface. No secrets of any kind live in this package.

## 3. The 12 skills

Each skill gets a precise description (what it does *and* when to trigger), a
short `SKILL.md` body, and puts long standards in `references/`. Deterministic
checks are small Python scripts (stdlib only) so a reviewer can run them without
a model.

| Skill | Purpose / trigger | References | Deterministic script(s) |
| --- | --- | --- | --- |
| `repository-audit` | Produce an evidence-based repository map, feature and defect inventory before any work; trigger on "audit", "Phase 0", "what exists" | checklist of files/sections to read; output template | `scripts/inventory.py` (file counts, packages, tests, git state, table list read-only) |
| `architecture-compliance` | Check a proposed change against ADR-001…012 and the triggers table; trigger on "architecture review", new dependency | `references/adr-digest.md`, deferral triggers | `scripts/forbidden_deps.py` (flags new imports outside approved set) |
| `database-migration-review` | Review a migration for: backup-before-write, idempotency, additive tables, tests on a copy, rollback | migration rules from `lexbrief/storage/migrations.py`; v6/v7 notes | `scripts/check_migration.py` (no destructive DDL without test, schema version bump, foreign_key_check) |
| `api-contract-review` | Verify every Studio JSON endpoint has Pydantic request/response schema, auth, CSRF for writes, error envelope, typed client | envelope spec; status codes | `scripts/check_routes.py` (scan blueprint routes for schema + csrf decorators) |
| `secure-configuration` | Secrets and config hygiene: DPAPI vault use, masked display, no env in templates, `.env` import rules, secret scan | standing security constraints; §9 checklist | `scripts/secret_patterns.py` (wraps repo `secret_scan.py` + template env check) |
| `research-evidence-integrity` | Enforce evidence-before-assertion: claims traceable to sources, no manufactured citations/sections/quotes/URLs, untrusted-source handling | evidence ledger & identifier rules | runs `scripts\evidence.py report --no-store` / `identifiers`; checks claim coverage JSON |
| `legal-content-quality` | Flag law/fact vs editorial interpretation, no unsupported allegations, no personal legal/financial advice, primary-source preference for Indian legal material | legal content rules; enhanced-review checklist | `scripts/lint_legal.py` (forbidden certainty phrases, missing source markers) |
| `media-rights-provenance` | Every external asset has source, licence basis, restrictions, acquisition date, permitted uses; synthetic media labelled; no fake footage/voice clone | provenance schema; Remotion/FFmpeg licence notes | `scripts/check_assets.py` (query media_assets read-only for missing provenance) |
| `platform-adapter-testing` | Test an adapter against the mock adapter: capability states, idempotency, accepted-then-timeout must check before retry, no success without external id | adapter contract; §4.8 | `scripts/run_adapter_tests.py` (invokes pytest markers `adapter`) |
| `publishing-safety-review` | Gate before any publish/ship: approval hash valid, master pause state, unattended opt-in, disclosures, validation, manual fallback | §7/§8/§9 checklist | `scripts/check_publish_readiness.py` (read-only DB queries) |
| `frontend-quality` | Studio UI states (empty/loading/error/disabled/success), accessibility (labels, focus, keyboard), responsive, dark/violet tokens | design tokens; a11y checklist | `scripts/check_templates.py` (label/focus/button-with-action static scan) |
| `end-to-end-release-gate` | Final gate: full suite, secret scan, E2E matrix 13, diff scope review, docs updated, no secrets in diff | release checklist | `scripts/release_gate.py` (runs the above, writes evidence file) |

## 4. Commands (`.qoder-plugin/plugin.json` → `commands/*.md`)

| Command | Delegates to |
| --- | --- |
| `/audit-repo` | `repository-audit` + `architecture-compliance` |
| `/review-migration` | `database-migration-review` |
| `/test-adapter` | `platform-adapter-testing` |
| `/check-publishing-safety` | `publishing-safety-review` |
| `/release-gate` | `end-to-end-release-gate` |

## 5. Specialist agents (`agents/*.md`)

`frontend-engineer`, `backend-engineer`, `database-engineer`, `test-engineer`,
`security-reviewer`, `media-pipeline-engineer`. Each agent file states scope of
files it may edit, required skills (above), and hard prohibitions (no secrets,
no direct writes to `data/lexbrief.db` during tests, no shipping without
approval, no bypassing official APIs).

## 6. Hooks (proposed, optional)

`hooks/hooks.json` with one narrow guard: block file edits whose path matches
`.env`, `data/admin/admin.json`, `data/**/tokens*.json`, or the live
`data/lexbrief.db`, and print the reason. No network hooks. The owner can drop
hooks without losing the skills.

## 7. Creation order (Phase 1, after go-ahead)

1. Use `skill-creator` to scaffold the 12 `SKILL.md` files + references; run
   each script against `C:\LexBrief` read-only and record outputs.
2. Use `plugin-creator` to build the plugin folder and validate with the
   documented `validate` subcommand.
3. Add the 5 commands, 6 agent files and the optional hook.
4. Test on a copy: run `/audit-repo`, `/release-gate` (dry), verify no secret
   appears in any package file with `secret_scan.py`.
5. Present the package path and validation output to the owner; do not install
   anything from the marketplace.

## 8. Security checklist for the package

- No real API keys, tokens, passwords, TOTP secrets, DB dumps or private paths.
- Scripts read-only against `C:\LexBrief`; no script writes to the live DB.
- No `os.environ` dumps, no shell-outs to untrusted input, stdlib only.
- SPDX licence on the plugin manifest; author fields left generic unless the
  owner wants their name.
