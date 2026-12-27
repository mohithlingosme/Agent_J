# Untracked Work Scan - pre-publish review for C:\LexBrief (P0-04)

Generated 2026-12-27T21:35:36 +0530 by `docs/reconciliation/_generate_p04.py`. Read from `git ls-files --others --exclude-standard`, so gitignored paths are excluded by definition. This scan never records a matched value - only the file, the line and the length of the match.

## Shape of the uncommitted work

| Measure | Value |
| --- | --- |
| Untracked entries in `git status --porcelain` (directories collapsed) | 1 |
| All `git status --porcelain` entries | 12 = 1 untracked + 10 modified + 1 deleted |
| Expanded untracked files | 1 |
| Total bytes | 6209280 (5.92 MB) |
| Not valid UTF-8 (binary) | 1 |
| Over 1 MB | 1: `docs/onboarding/LexBrief-Onboarding-Brochure.pdf` (6209280 B) |

By area: docs = 1.

| Largest untracked files | `LexBrief-Onboarding-Brochure.pdf` 6063 KB |

## Credential-shaped strings

None found by the rules listed below.

## Personal data in untracked non-source files

Email addresses whose domain is not an RFC 2606 reserved fixture domain (`example.com`, `example.org`, `example.net`, `.test`, `.invalid`): **0**. Every address in the untracked set is on a reserved fixture domain, which is what a synthetic test address should look like.

Ten-digit Indian-mobile-shaped digit runs: **0**.

## What this means for the publish step

- The untracked set is now one non-source path: 1 under `docs/` and nothing under `lexbrief/`, `tests/` or `scripts/`. The product work was committed in the owner-authorised series recorded in `REPOSITORY_BASELINE.md`.
- 1 large binary file(s) above would enter git history permanently; the owner should decide whether the onboarding brochure belongs in the repository or in releases.
- `docs/evidence/` holds 0 untracked files of the 1 under `docs/`, mostly run logs. They are the evidence base for the phase reports, so they are publishable, but they are append-only history and will grow the repository faster than source does.
- Commits exist locally at the owner's instruction; nothing was pushed and no remote is configured, so this scan remains the input to that separate authorisation.

Rules with **zero** hits across the untracked set: `github_token_shape`, `openai_key_shape`, `aws_access_key`, `google_api_key`, `private_key_block`, `password_hash`, `bearer_token`, `url_credentials`. Files under `docs/reconciliation/` (this audit's own output) were counted in the totals but skipped in content scanning so the report cannot quote itself.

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
