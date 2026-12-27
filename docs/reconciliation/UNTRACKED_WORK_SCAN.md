# Untracked Work Scan - pre-publish review for C:\LexBrief (P0-04)

Generated 2026-12-27T18:54:33 +0530 by `docs/reconciliation/_generate_p04.py`. Read from `git ls-files --others --exclude-standard`, so gitignored paths are excluded by definition. This scan never records a matched value - only the file, the line and the length of the match.

## Shape of the uncommitted work

| Measure | Value |
| --- | --- |
| Untracked entries in `git status --porcelain` (directories collapsed) | 149 |
| All `git status --porcelain` entries | 186 = 149 untracked + 36 modified + 1 deleted |
| Expanded untracked files | 332 |
| Total bytes | 12743202 (12.15 MB) |
| Not valid UTF-8 (binary) | 1 |
| Over 1 MB | 1: `docs/onboarding/LexBrief-Onboarding-Brochure.pdf` (6209280 B) |

By area: docs = 165, lexbrief = 91, tests = 66, scripts = 8, (root) = 2.

| Largest untracked files | `LexBrief-Onboarding-Brochure.pdf` 6063 KB, `collected_order.txt` 294 KB, `SOURCE_RECONCILIATION_REGISTER.md` 215 KB, `TASK_TRACEABILITY_MATRIX.md` 187 KB, `controllers.py` 135 KB |

## Credential-shaped strings

| Rule | Hits | Where |
| --- | --- | --- |
| `github_token_shape` | 1 | `tests/test_studio_secrets.py:18` (len 37) |
| `url_credentials` | 2 | `docs/evidence/r7/gate_attempt_20261218T0339_timeout_fail/collected_order.txt:2921` (len 17), `tests/test_studio_netguard.py:53` (len 17) |

Every hit above was opened and read in context during this audit. `github_token_shape` matched in `tests/test_studio_secrets.py`; `url_credentials` matched in `docs/evidence/r7/gate_attempt_20261218T0339_timeout_fail/collected_order.txt`, `tests/test_studio_netguard.py`.

They are **test fixtures**, not live credentials: the token-shaped string is in the secrets vault's own test, and the `url_credentials` hits are parameters of `tests/test_studio_netguard.py::test_unsafe_urls_are_refused` - deliberately malformed URLs the code is expected to reject. The same check was run over the whole untracked set, so no live credential was found in it.

One publishing consequence: GitHub secret scanning does not know a token is synthetic. Pushing `tests/test_studio_secrets.py` as it stands raises a secret-scanning alert against the owner's account. Before the public commit the fixture should be reshaped so it cannot match a token pattern (for example replacing the random segment with the literal word `INVALID`), which keeps the test's intent and removes the alert.

## Personal data in untracked non-source files

Email addresses whose domain is not an RFC 2606 reserved fixture domain (`example.com`, `example.org`, `example.net`, `.test`, `.invalid`): **0**. Every address in the untracked set is on a reserved fixture domain, which is what a synthetic test address should look like.

Ten-digit Indian-mobile-shaped digit runs: **1**, classified as `docs/evidence/r3/retrieval_eval.json` (inside-an-identifier). Every one is preceded by identifier characters, i.e. it is a run of hex inside a generated id, not a phone number.

## What this means for the publish step

- The untracked set is source, tests and evidence: 91 files under `lexbrief/`, 66 under `tests/`, 165 under `docs/`, 8 under `scripts/` - it contains the majority of the capability, so committing it is required before any honest public claim.
- 1 large binary file(s) above would enter git history permanently; the owner should decide whether the onboarding brochure belongs in the repository or in releases.
- `docs/evidence/` holds 104 untracked files of the 165 under `docs/`, mostly run logs. They are the evidence base for the phase reports, so they are publishable, but they are append-only history and will grow the repository faster than source does.
- Nothing here was staged, committed or pushed. This scan is the input to that authorisation decision, not a substitute for it.

Rules with **zero** hits across the untracked set: `openai_key_shape`, `aws_access_key`, `google_api_key`, `private_key_block`, `password_hash`, `bearer_token`. Files under `docs/reconciliation/` (this audit's own output) were counted in the totals but skipped in content scanning so the report cannot quote itself.

## Rules run

- `github_token_shape`
- `openai_key_shape`
- `aws_access_key`
- `google_api_key`
- `private_key_block`
- `password_hash`
- `bearer_token`
- `url_credentials`
- `email` (fixture namespaces excluded)

## No-touch declaration

`git ls-files`, `git status`, `git rev-parse` and `git log` only - all read-only. No file in the untracked set was modified, moved or deleted. No database was opened for this section. No network call.
