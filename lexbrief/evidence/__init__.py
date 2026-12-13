"""The claim-level evidence ledger and the identifier validator.

Phase 2's research spine. Three modules and one rule: **a claim may only be as strong as the
check that supports it.**

* :mod:`lexbrief.evidence.identifiers` — pure, deterministic extraction of the legal
  identifiers a piece of writing claims (case citations, reported citations, sections,
  statute names, URLs, quotations) and grounding of each against stored sources. It reports
  ``unmatched`` — *not present in the material this machine holds* — and never ``false``.
* :mod:`lexbrief.evidence.ledger` — :class:`~lexbrief.evidence.ledger.EvidenceLedger`, the
  writer for ``evidence_claims``, ``citations`` and ``evidence_links``. Claim status only
  moves up when a citation-level check supports it, and only the owner moves it past
  ``requires_human_review``.
* :mod:`lexbrief.evidence.report` — the verification report the owner sees **before**
  approving, stored so the decision can be read back later.

No module here calls a model, opens a socket, or publishes anything. Verification is free and
deterministic precisely so that it can run on every brief, every time, at ₹0.
"""

from __future__ import annotations

from lexbrief.evidence.identifiers import (
    HARD_KINDS,
    KINDS,
    STATUS_GROUNDED,
    STATUS_UNCHECKED,
    STATUS_UNMATCHED,
    STATUS_WEAK,
    VERDICT_BLOCKED,
    VERDICT_CLEAN,
    VERDICT_REVIEW,
    build_corpus,
    check_fields,
    extract,
    ground,
)
from lexbrief.evidence.ledger import (
    CLAIM_STATUSES,
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_REQUIRES_HUMAN_REVIEW,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    EvidenceLedger,
    backfill_claims_from_briefs,
    backfill_claims_from_context,
    derive_status,
    verify_quote,
)
from lexbrief.evidence.report import (
    approval_gate,
    build_report,
    latest_report,
    render_markdown,
    report_for_brief,
    report_for_item,
    store_report,
)

__all__ = [
    "CLAIM_STATUSES",
    "EvidenceLedger",
    "HARD_KINDS",
    "KINDS",
    "STATUS_CONFLICTING",
    "STATUS_GROUNDED",
    "STATUS_OUTDATED",
    "STATUS_PARTIALLY_VERIFIED",
    "STATUS_REQUIRES_HUMAN_REVIEW",
    "STATUS_UNCHECKED",
    "STATUS_UNMATCHED",
    "STATUS_UNVERIFIED",
    "STATUS_VERIFIED",
    "STATUS_WEAK",
    "VERDICT_BLOCKED",
    "VERDICT_CLEAN",
    "VERDICT_REVIEW",
    "approval_gate",
    "backfill_claims_from_briefs",
    "backfill_claims_from_context",
    "build_corpus",
    "build_report",
    "check_fields",
    "derive_status",
    "extract",
    "ground",
    "latest_report",
    "render_markdown",
    "report_for_brief",
    "report_for_item",
    "store_report",
    "verify_quote",
]
