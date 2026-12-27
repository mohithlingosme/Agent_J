# 11 — Qoder extension inventory

**Phase 0 deliverable 11 of 13.** Required by brief §13: inspect the Qoder
marketplace and local project configuration, record what is installed and what is
available, decide relevance, and install nothing without explicit owner selection.

Collected 2026-12-16 from:
- local user config: `C:\Users\mohit\.qoder\settings.json`,
  `installed_plugins_v2.json`, `C:\Users\mohit\.qoder\skills\`;
- the live session's tool catalog (skills and MCP servers listed at session start);
- `mcp__qoder-settings__search_extensions` (official marketplace source only),
  queries across the 10 categories in brief §13. The market call returns only
  `official` source; no enterprise source was available in this session.

No extension was installed. Therefore **no candidate has a test result**; the
"test" column says so rather than claiming a trial.

## 1. Already present locally (no action)

| Name | Type | Publisher/origin | Version | Where | Relevance to Studio |
| --- | --- | --- | --- | --- | --- |
| qoder-context | plugin | Qoder app bundler | 1.0.97.fb328997 | enabled | Editor/context plumbing |
| Presentations (PPT) | plugin | qoder-marketplace | 0.1.4 | enabled | Not relevant (slides only) |
| office-excel | plugin | qoder-marketplace | 0.1.2 | enabled | Not relevant |
| office-docx | plugin | qoder-marketplace | 0.4.0 | enabled | Not relevant |
| product-management | plugin | qoder-marketplace | 1.1.1 | enabled | Not relevant to implementation |
| content-research-writer | user skill | local `~/.qoder/skills` | not versioned | installed | Useful when drafting docs/reports; does not replace our evidence-integrity rules |
| deep-research | user skill | local | not versioned | installed | Useful for the ADR research; heavy multi-step workflow — use selectively |
| p8-full-stack | user skill | local | not versioned | installed | Reference discipline for full-stack phases |
| ui-designer | user skill | local | not versioned | installed | Useful for the dark/violet Studio shell |
| skill-creator / plugin-creator | built-in skills | Qoder | session-provided | available | To author the 12 project skills and the toolkit plugin |

Session MCP servers (from the catalog, not installed by us): `browser-use` (17
tools), `builtin` (13), `node-repl` (5), `plugin:knowledge-center:repowiki` (15),
`plugin:office-docx` (9), `plugin:office-excel` (15),
`plugin:Presentations` (11), `plugin:qoder-qmind` (18),
`plugin:sites:qoder_sites` (36), `qoder-settings` (5).

Project config: no `.qoder` directory exists in the workspace or in `C:\LexBrief`
(no project rules/skills yet).

## 2. Marketplace search results by brief §13 category

Versions are recorded where the search response included them; "(v. n/c)" means
the query returned the item earlier in the session but its version was not kept
in this Phase 0 record — re-query before selecting. `source` was `official` for
all rows unless stated.

| # | Category (§13) | Query | Notable available items (kind, publisher, version) | Assessment |
| --- | --- | --- | --- | --- |
| 1 | Coding & repo assistance | "code review"; "github" (earlier) | plugin **Open Code Review** — Alibaba, 0.1.0, 1 skill (CLI review of commits/branches); plugin **Code Review Officer** — 深圳市芭比酷科技有限公司, 1.0.0, 7 skills; plugin **Kitta Code Review** — Alibaba Cloud, 0.14.4, 2 MCP servers + 1 command; MCP **GitHub** (v. n/c); MCP **CodeRabbit**, **Codacy**, **Semgrep** (v. n/c) | Optional. Our own `release-gate` / `publishing-safety-review` skills cover the process need. GitHub MCP would need an OAuth token — do not install without owner choosing read-only scope |
| 2 | Database & schema management | "database" (earlier) | PostgreSQL/SQLite database skills (v. n/c, community-authored listings); MCP **Supabase**, **Neon** (v. n/c) | Not now — we stay on SQLite with existing migrations; no cloud DB account exists |
| 3 | Workflow / task orchestration | "workflow orchestration" (2026-12-16) | **No results** (0 MCP, 0 plugins in official source) | Nothing to choose |
| 4 | DevOps, GitHub & deployment | "deployment" (2026-12-16) | MCP **Qoder Cloud Agents** — Qoder, 1.6.0; MCP **Qoder Cloud Agents (Managed)** — Qoder, 1.0.1; MCP **Netlify** — Netlify, 1.0.1 (tag `qoder-pro`); MCP **Doppler** — Doppler, 1.0.0; MCP **AppVeyor** — AppVeyor, 1.0.0; (earlier) MCP **Cloudflare** (v. n/c) | Not needed: site deploy is already wired via Cloudflare Direct Upload inside the app; Doppler would duplicate our DPAPI vault and add a third-party secret dependency — reject |
| 5 | Product design & UI | "frontend design" (earlier) | plugin **Frontend Design** — Anthropic, 1 skill (v. 1 skill; version n/c); skill frontend-designer-engineer (v. n/c) | **Candidate** for the Studio UI shell; plus the already-installed local `ui-designer` skill |
| 6 | Debugging & automated testing | "testing"; "playwright" (earlier) | plugin **Playwright** — Microsoft, 1 MCP server; skills testing-strategy-builder, playwright-visual-testing (v. n/c); plugin **嵌入式测试专家** (v. n/c) | **Optional candidate.** Our tests already use pytest + pip Playwright for offline rendering; a Playwright MCP server would let the agent drive a browser for UI checks, but it runs a browser on this 8 GB box — owner decision |
| 7 | Browser / E2E automation | covered by `browser-use` MCP already present in the session | browser-use (17 tools, present) | Already available; no new install needed |
| 8 | Docs & knowledge retrieval | "documentation" (earlier) | MCP **Context7**, **Notion** (v. n/c) | Optional read-only docs lookup (Context7); Notion not used by this owner |
| 9 | Security & code review | "security" (earlier); "code review" (2026-12-16) | skills security-review, agent-security-audit, qoder-security-scan, frontend-security-coder (v. n/c); MCP **Semgrep** (v. n/c); plugins Open Code Review / Code Review Officer / Kitta (above) | Optional. Our `security-review`-equivalent is planned as project skill `publishing-safety-review` / `secure-configuration`; external scanners would need review of their scripts before install |
| 10 | Observability & monitoring | "monitoring observability" (2026-12-16); "monitoring" | **No results** for the first query; MCP **Sentry** appeared under an earlier query (v. n/c) | Not now — no external service, local logs/action trail suffice |

## 3. Recommended position

1. **Install nothing in Phase 0.** The existing local skills plus the 12 project
   skills to be authored cover the need.
2. **Ask the owner to choose (later, optional):**
   - *Frontend Design* (Anthropic, plugin, 1 skill) — design guidance for the
     Studio shell; no credentials needed; low risk; appears to be prompt/skill
     content only.
   - *Playwright* (Microsoft, plugin, 1 MCP server) — browser-driven UI checks;
     needs a browser process on 8 GB; no account if local-only (verify the
     manifest before enabling).
   - *Context7* or *GitHub* MCP — read-only docs / repo metadata; requires an
     account/token; restrict to read-only and never grant write to
     `C:\LexBrief` or production data.
3. **Reject for this project:** Doppler (duplicates DPAPI vault, third-party
   secret custody), Netlify / AppVeyor / Cloudflare connectors (wrong provider or
   already handled), Qoder Cloud Agents (would move work off the local machine),
   Notion, office/Presentation/Qmind/Sites plugins (unrelated), any Chinese
   third-party multi-skill bundle without a line-by-line review.

## 4. Security review rules for any future install

- Inspect `SKILL.md`, scripts, hooks, commands and MCP endpoints before enabling;
  record permissions requested; prefer prompt-only skills over executable hooks.
- Never put real API keys in skill/plugin files, sample env files or repo history.
- OAuth/token config stays in user-level config; separate dev/prod credentials.
- Treat connector output as untrusted data (same rule as fetched web pages).
- Destructive operations require explicit approval; test the extension on a copy
  before letting it near `C:\LexBrief` or `data\lexbrief.db`.
