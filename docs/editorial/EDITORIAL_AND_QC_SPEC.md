# Editorial and QC Specification — LexBrief

Status: R0 baseline, updated at R6 (2026-12-18). Source: spec §9, §10, §13, §23.7, §24 FR-032…FR-043, §25.

## 1. Brand and configuration (§9.1, FR-032/033/034)

Brand identity and facts are versioned and owner-controlled (`studio/brand.py`, `brand_profiles`, `test_studio_brand.py`). Seeded content pillars 35/30/20/15; audiences, series, voice and editorial rules are configurable. **Unverified personal facts cannot be used in first-person content (FR-033)** — a missing fact blocks generation of first-person claims; a fact needs provenance and owner confirmation.

## 2. Topic-to-content workflow (§9.3, FR-035)

Topic signal → rank (`studio/scoring.py`, explainable components, active weight version; risk kept separate) → research dossier (`studio/research.py`, `dossier.py`, evidence ledger) → editorial brief from EIC → channel-native drafts → QC gates → owner approval → distribution. In R0 the pipeline is deterministic (`studio/ideation.py`, `dossier.py`, `claims_auto.py`, `campaigns` 24-state machine, `studio/newsroom.py` 12 stages). R5 adds the expert and editorial engine (schema v13, `lexbrief/experts.py`, `lexbrief/eic.py`, `lexbrief/expert_eval.py`, `docs/evidence/r5/expert_eval.json`): seven versioned domain expert profiles with relevance selection (`select_experts` — never all experts), parallel structured expert reports over a dossier under the §5.4 job envelope and response contract, conflict reconciliation (authority-tier precedence; unresolved disagreements stay visible as conflicts and disputed claims), an EIC structured brief (`synthesize_brief`, stored as a `content_item` kind `brief` with versions and `supersedes`) and channel-native adaptations (`generate_adaptations` — default `website_article`, `linkedin_post`, `x_thread` — sharing one parent content item, validated against `studio/formats.py`). R5 synthesis is deterministic and offline (`model_calls=0`); a model-backed EIC call behind the gateway is not yet wired, and the existing deterministic paths stay as the offline path.

## 3. Content schema and derivatives (§9.4–9.5, FR-036/037, §13, FR-038)

One parent content item (`content_items`, stable `content_id`) generates channel-native derivatives (`studio/formats.py`, 11 formats; `scripts.py`) with `content_refs`. Every regeneration preserves prior `content_versions` and evidence links (`evidence_claims`, `citations`, `claims_auto.py`). Approval freezes `content_hash` (`studio/approval.py`). Media assets carry provenance, sha256, licence (`media/assets.py`, `media/profiles.py`, `creative/*`, `video/*`; FR-038).

## 4. Independent QC gates (§10.1, FR-039)

QC is a pipeline of independent checks — not a single AI self-approval.

- **Factual and evidence QC:** every material claim has source references; dates, names, figures, citations and quotations match source; no unsupported inference presented as fact; conflicting sources surfaced; legal propositions use correct jurisdiction, version, date; a citation must actually support the attached proposition; claims requiring primary-source evidence cannot pass on commentary alone.
- **Editorial QC:** correct audience/angle; no misleading or sensational headline; no unsupported certainty; fact/analysis/opinion distinction; grammar and readability; originality and repetition; platform-native structure; brand voice.
- **Technical QC:** character limits and format constraints; image/video size, aspect ratio, integrity, codec; links and canonical URL; valid metadata/structured output; subtitle/caption integrity; no missing media; valid provider payload.
- **Rights and risk QC:** defamation/unverified allegations; copyright and substantial reproduction; trademark misuse; privacy/personal data; IP; legal and financial claim risk; platform rules and disclosures.

R0 had pieces: `studio/review.py` (risk flags, checklist), evidence gate, format contracts, `claims_auto.py`, `studio/scoring.py` (7 weighted components, versioned), `seo/structured.py`. **R6 implements the five named gates** in `lexbrief/qc.py` (schema v14, `qc_runs` + `qc_gates` + `qc_scores` + `qc_policies`, `lexbrief/qc_eval.py`, `docs/evidence/r6/qc_eval.json`): `run_qc` runs the factual, citation, editorial, technical and rights gates as five independent result rows per run, each with its own named checks and hard failures, records the eight independent scores against versioned thresholds and writes one deterministic run id per (item, version, content digest, format, platform, policy version, risk-flag set).

## 5. Risk classes and approval (§10.2, FR-041)

| Risk | Example | Route |
|---|---|---|
| Low | routine public-source explainer, verified sources, no personal allegation | eligible for owner-configured autopilot after QC + channel policy checks |
| Medium | business interpretation, disputed topic, uncertain secondary reporting | owner review by default until category explicitly authorised |
| High | criminal allegation, active litigation, sensitive politics, unsettled legal interpretation, consequential financial claim, personal biography claim | **mandatory human review; no autopublish** |
| Blocked | unsupported allegation, private data misuse, rights violation, prohibited content, policy failure | block; provide remediation/escalation |

Owner approval is the default. Autopilot only for explicitly defined categories and instantly revocable. Implemented today: `studio/approval.py` freeze + protected approve, `studio/review.py` flags, publication gates; tests in `test_studio_publishing.py`, `test_studio_workflow.py`. **R6 adds the risk routing**: `qc.classify_risk` derives low/medium/high/blocked from the run's risk flags and gate outcome, `run_qc` routes each draft (`pass` / `human_review` / `blocked`) and queues review items with priority (blocked 100, high 80, medium 50, low 30), `review_queue`/`resolve_review` record the owner decision, and `publish_precheck` / `require_publishable` refuse any version without a covering QC run (`qc_required`), a blocked run (`qc_blocked`), a high-risk draft without an approved review (`high_risk_review_required`) or an unapproved human-review route (`review_required`). A high-risk or blocked class can never pass on the numeric score alone.

## 6. Quality decision algorithm (§10.3, FR-040)

**Hard failures override any numeric score.** If any mandatory source, rights, policy or risk gate fails, content is blocked or routed for human review. For non-blocked drafts record independent scores: factual support, citation accuracy/completeness, relevance, clarity, originality, brand fit, format compliance, risk. A single average must never hide a failed legal citation or unsupported claim. Thresholds are calibrated against reviewed samples and versioned.

R6 implements this in `qc.run_qc`: any gate hard failure or a blocked risk class decides `blocked` before any score is read; any gate failure, a medium/high risk class or a score below its threshold routes `human_review`; `pass` requires all five gates clean, all scores at or above threshold and a low risk class (`autopilot_eligible` only then). The eight scores (`SCORE_METRICS`: factual_support, citation_accuracy, relevance, clarity, originality, brand_fit, format_compliance, risk) are stored per run as `qc_scores` with the threshold that applied; `qc.register_policy` versions threshold sets with a reviewed-sample basis and deactivates the previous active policy.

## 7. Publication dispatch preconditions (§23.7, FR-056)

`dispatch_publication`: require `qc_passed`; approval state allowed for channel policy; not global pause and not channel pause; `policy.can_publish(channel, risk_class)`; budget can cover estimated API cost; stable delivery key; existing ledger entry → reconcile; else create queued attempt → connector prepare/validate/send → record provider response → ambiguous timeout → reconcile before retry → accepted → verify → state.

## 8. Incident response (§10.4, FR-042, FR-073)

Categories: copyright claim; defamation complaint; privacy complaint; trademark/IP dispute; platform warning or takedown; factual correction; incorrect legal citation or legal-status report; security/credential incident; unauthorised publication; brand/reputation concern.

Process: (1) create incident ID and classify severity; (2) preserve original content, versions, permitted prompt/model traces, source documents, approvals, publication ID and timestamps; (3) identify affected channel and response deadline if verified; (4) pause/restrict only the affected item/channel where appropriate; (5) notify owner with evidence dossier; (6) route legal responses/appeals/admissions to owner and qualified counsel; (7) record decision and resolution. **The system must not automatically admit liability, contact complainants, file legal replies, submit appeals or destroy evidence (FR-043).**

**R6 implements the incident case module** (`lexbrief/incidents.py`, schema v14: `incident_cases`, `incident_evidence` with append-only triggers, `incident_actions`): `create_case` (10 categories, severity by category), `preserve_evidence`/`preserve_item` (sha256 digest of the canonical JSON, idempotent, append-only), `identify_channel`, `pause_affected` (pauses only the affected channel when it is a known platform, locks the item, and reports `master_pause_untouched`), `notify_owner`, `prepare_dossier` (`lexbrief-incident-dossier-v1`), `escalate`, `route_to_counsel`, `record_decision`, `resolve_case`. **No agent action may admit liability, contact a complainant, file a legal reply, submit an appeal or destroy evidence**: `check_agent_action` / `require_agent_action` refuse the seven `FORBIDDEN_AGENT_ACTIONS` for every agent (no scope is granted) and record the refusal as `incident.agent_action_refused`. Global and per-channel pause exist (FR-007).

## 9. Creative (§13)

Asset workflow, images/carousels, video storyboard/render with honest tool detection and refusal when FFmpeg/TTS/whisper are absent — implemented in `creative/*`, `media/*`, `video/*` with provenance (FR-038). Paid image/video/TTS providers stay blocked by `policy.FLAGS`.

## 10. R0 gap

Implemented: FR-032, 033, 034, 035 (R5), 036, 037, 038, 041, and — at R6 — FR-039 (five independent gates with separate result rows), FR-040 (hard-fail override and versioned thresholds), FR-042 (incident case module with evidence preservation, scoped pause, dossier, escalation and resolution), FR-043 (explicit forbidden-agent-action guard), and the incident escalation part of FR-073. Remaining: an incident UI surface, model-backed QC opinions (the five gates are deterministic and offline today), and the spec §10.5/§10.6 items tracked in the traceability matrix.
