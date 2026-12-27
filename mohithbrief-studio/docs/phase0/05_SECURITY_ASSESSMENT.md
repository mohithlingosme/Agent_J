# 05 — Security assessment

**Phase 0 deliverable 5 of 13.** Compares existing LexBrief security controls with
spec §9 (security/compliance) and the standing constraints (Windows Credential
Manager or DPAPI for secrets; no secrets in UI source, logs, git or unprotected
DB fields; least privilege; confirmation before irreversible actions).

Verified read-only on 2026-12-16 from source (`lexbrief/admin/auth.py`,
`lexbrief/privatefile.py`, `lexbrief/distribute/credentials.py`,
`lexbrief/actionlog.py`, `lexbrief/policy.py`, module inventory) and README/RUNBOOK.
Where something was **not** found in the inspected files, it is marked "not found
in audit" rather than claimed absent everywhere.

## 1. Controls that exist and were confirmed

| Control | State | Evidence |
| --- | --- | --- |
| Localhost-only binding | Working | Panel binds `127.0.0.1:8790`; README/RUNBOOK |
| Password hashing | Working | PBKDF2-HMAC-SHA256, 600,000 iterations, per-password salt (`auth.py`) |
| MFA | Working | Optional TOTP RFC 6238, 6 digits / 30 s, ±1 step window; login page shows machine UTC clock when refused |
| Brute-force lockout | Working | 5 failed logins → 15-minute lock persisted across restarts; stored locks longer than 2× the lock are treated as clock-jump residue and ignored |
| Session handling | Working | Server-side in-memory sessions, bound to client address, 30-min idle / 8-h absolute expiry; sessions die with the panel process |
| CSRF | Working | README + confirmed in `admin/panel.py` (every POST checks the per-session CSRF token against the form field `csrf` or header `X-CSRF-Token`; mismatch aborts 400) |
| Credential file protection | Working | `privatefile.py` applies and verifies a Windows ACL (`icacls`) to owner-only for `data/admin/admin.json` and credentials; rolls back on failure; refuses to overwrite unreadable admin file |
| Audit trail | Working | `actionlog.py` appends JSON events (logins, approvals, rejections, backups, status overrides) to `data/logs/actions.jsonl`; ownership recorded for owner decisions |
| Publishing kill switch | Working | Master pause in `publish_controls` stops every outbound send; per-channel unattended publishing is off by default and requires a written reason; ships are transactional ledger rows |
| Policy engine | Working | `policy.py` — zero-cost policy as code; provider loopback rule enforced in code, not config |
| Evidence gate before approval | Working | Verification report stored at approval; blocking on unverified material claims and unmatched identifiers; override requires a written reason recorded in the action log |
| Backup / restore | Working | Verified backup before write commands; restore drill rebuilds and opens a copy; off-disk snapshot of admin secret |
| Secret scanning | Present | `scripts/secret_scan.py` exists (used by CI per git log) |
| Input validation | Partial | Pydantic 2.12.5 installed; CLI/panel validate arguments; not uniform across every route |

## 2. Gaps against spec §9 and the standing constraints

| # | Requirement | Status | Risk | Proposed phase |
| --- | --- | --- | --- | --- |
| S-01 | External provider credentials encrypted at rest (DPAPI / Windows Credential Manager), never in unprotected DB fields | **Partial / gap** — `distribute/credentials.py` reads env vars, client files and an ACL-protected token file (`token_file`/`save_tokens`); not DPAPI-encrypted and not in DB | Token file readable by anything running as this Windows user; no encryption at rest | Phase 1: `lexbrief/studio/secrets.py` DPAPI vault + masked UI + tests |
| S-02 | No server env vars exposed to frontend JS | **Assumed OK / verify** — panel is server-rendered; no env dump found in inventory; needs a test asserting no `os.environ` reaches templates | Would leak keys if regressed | Phase 1: add regression test |
| S-03 | Settings UI: server-side `.env` import (validate recognised keys, masked values, test connections, export safe `.env.example`, never overwrite unknown vars) | **Missing** | Owner edits env by hand; error-prone | Phase 1/9 |
| S-04 | Roles / permission checks (multi-user path) | **Missing** — single super-admin only | Acceptable for single owner; blocks SaaS path | Phase 8 (defer until multi-user is real) |
| S-05 | General rate limiting | **Not found in audit** — login lockout exists; no per-address throttling for other routes | Low on loopback | Phase 1 security pass |
| S-06 | SSRF protections for URL fetching | **Partial** — scrapers only fetch an allow-list of registered source domains (mitigation by construction); no general URL fetcher; platform adapters talk to fixed endpoints through policy-guarded HTTP. No DNS-rebinding/private-IP block helper found | Risk rises if "add any source URL" is exposed in the Research UI | Phase 2: URL guard (scheme allow-list, resolve-and-reject loopback/link-local/private ranges, redirect re-check, size/time caps) before user-supplied source URLs are fetched |
| S-07 | Prompt-injection defences for retrieved pages/documents | **Not found in audit** — prompts live in `ai/prompts.py`; no explicit untrusted-content policy module was found | A malicious source page could try to instruct the model | Phase 2/4: wrap external text as untrusted data, strip instruction-like directives from extracted facts path, state the rule in prompts, add adversarial fixtures to tests |
| S-08 | Secret rotation / revocation workflow | **Missing** | Old tokens remain valid until manually replaced | Phase 6/9 |
| S-09 | Log redaction | **Partial** — action log records events, not secrets (not exhaustively verified) | Low | Add redaction test for known secret shapes |
| S-10 | Audit trail tamper-evidence | **Partial** — JSONL append-only file, not hash-chained; DB has no unified `audit_logs` table | Edit of the log file is not detectable | Phase 1: mirror to `audit_logs` table with hash chain, keep JSONL |
| S-11 | File/input validation for uploads (if any) | **N/A today** (no upload surface found) | — | Phase 5 when asset upload arrives |
| S-12 | Content-version freeze hash on approval | **Partial** — full verification report stored; no explicit content hash/snapshot reference on the approval record | Spec §7 requires material change to invalidate approval | Phase 1/3: add `campaign_approvals` (or extend approval record) with content hash of all frozen versions + media refs + targets + disclosures + schedule |
| S-13 | Legal/copyright disclosure checks | **Partial** — media licence records and provenance exist in creative library; no legal-content classifier or enhanced-review hold for legal/financial/allegation/breaking/synthetic media | Spec §7 enhanced review not enforced | Phase 3/4: risk flags on campaign → `AWAITING_CAMPAIGN_APPROVAL` stays blocked until enhanced checklist is completed |
| S-14 | Snapshot of secret off-disk and restore path for secrets | Working (`restore.cmd snapshot/verify`) | — | — |

## 3. Standing constraints re-affirmed for the build

- No API credentials in UI source, logs, git, or unprotected SQLite fields.
- No automatic recharge/purchase, no provider switch to paid fallback, no
  auto-upgrade; budget envelope ₹1,000/month AI with ₹640 warning, ₹800 hard stop,
  ₹200 protected reserve, ₹500 hosting — already represented in `budget.py`/v6.
- Confirm before publishing/sending or irreversible changes; never tour live data
  during tests — test against copies.
- Do not inspect browser profiles/cookies/session stores (the workspace
  `.edge-perchance-profile` was deliberately not opened).
- Never print secrets; never modify git config; no commits unless asked; do not
  touch `scripts\work.cmd tick` backlog state.

## 4. Assessment

The security posture is **good for a single-owner localhost tool** and already
exceeds what most prototypes have (TOTP, lockout, CSRF, ACL-protected credential
files, recorded evidence overrides, master pause, verified backups). The material
gaps for Studio are exactly the ones the spec calls out: encrypted secret storage
with masked settings UI, untrusted-content (prompt-injection) handling, URL/SSRF
guard when arbitrary research sources become configurable, content-hash approval
freeze, and the enhanced-review hold for high-risk material. None requires
abandoning the existing stack.
