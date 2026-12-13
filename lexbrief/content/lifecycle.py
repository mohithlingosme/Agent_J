"""The content lifecycle: seventeen states and the edges that are actually allowed.

This module is deliberately pure. It reads nothing, writes nothing, calls no model and
opens no socket — it only answers "may this item move from A to B, and does that move
need a reason?". Everything that mutates the database lives in :mod:`lexbrief.content.items`
and has to go through the checks here, so there is exactly one definition of what the
pipeline is allowed to do to a piece of content.

Why the edges are spelled out instead of derived

    A state machine that permits "any state to any state" is a status column with extra
    steps. The value of this file is the edges it *refuses*: a brief cannot jump from
    ``drafting`` to ``published``, ``approved`` work cannot be quietly pushed back into
    ``drafting`` without someone saying why, and ``archived`` is genuinely terminal.
    Every edge below was written down on purpose, and the refusals are tested as hard as
    the permissions.

Two vocabulary groups

    ``MAINLINE`` is the editorial path an item walks when nothing goes wrong. The other
    six states are not steps along that path: they are what happens to it. That difference
    is why ``MAINLINE.index(...)`` is only ever called on mainline states and why the
    forward rule is written the way it is.

Nothing in here is invented. The state names and their order come from §7 of the platform
brief, which fixes the lifecycle as
``IDEA → RESEARCHING → VERIFIED → DRAFTING → EDITING → SEO_READY → CREATIVE_READY →
APPROVAL → SCHEDULED → PUBLISHED → ANALYSING`` plus ``FAILED``, ``DEFERRED``, ``REJECTED``,
``CORRECTION_REQUIRED``, ``CANCELLED`` and ``ARCHIVED``.
"""

from __future__ import annotations

# -- the mainline -----------------------------------------------------------

IDEA = "idea"
RESEARCHING = "researching"
VERIFIED = "verified"
DRAFTING = "drafting"
EDITING = "editing"
SEO_READY = "seo_ready"
CREATIVE_READY = "creative_ready"
APPROVAL = "approval"
SCHEDULED = "scheduled"
PUBLISHED = "published"
ANALYSING = "analysing"

MAINLINE: tuple[str, ...] = (
    IDEA,
    RESEARCHING,
    VERIFIED,
    DRAFTING,
    EDITING,
    SEO_READY,
    CREATIVE_READY,
    APPROVAL,
    SCHEDULED,
    PUBLISHED,
    ANALYSING,
)

# -- what happens instead ---------------------------------------------------

FAILED = "failed"
DEFERRED = "deferred"
REJECTED = "rejected"
CORRECTION_REQUIRED = "correction_required"
CANCELLED = "cancelled"
ARCHIVED = "archived"

EXCEPTIONS: tuple[str, ...] = (
    FAILED,
    DEFERRED,
    REJECTED,
    CORRECTION_REQUIRED,
    CANCELLED,
    ARCHIVED,
)

STATES: tuple[str, ...] = MAINLINE + EXCEPTIONS

#: States with way out. Recovery from these is always an explicit new item, never a
#: resurrected row, so history stays readable.
TERMINAL: frozenset[str] = frozenset({ARCHIVED, CANCELLED, REJECTED})

#: States whose content is committed to the world, or committed to the owner's word.
#: An item in one of these must not gain a version, lose a version or be moved backwards
#: without an explicit force and a written reason. This is the code form of the standing
#: rule that approved content is never silently overwritten.
PROTECTED: frozenset[str] = frozenset(
    {APPROVAL, SCHEDULED, PUBLISHED, ANALYSING}
)

#: Moves that change the meaning of an item in a way a later reader has to be able to
#: explain. These cannot be recorded with an empty ``reason``.
#:
#: ``APPROVAL`` is in here because entering it is the owner's promise that the facts were
#: checked; leaving the mainline backwards is in here because that is where "why did this
#: go back?" comes from.
REQUIRES_REASON: frozenset[str] = frozenset(
    {
        APPROVAL,
        REJECTED,
        CORRECTION_REQUIRED,
        CANCELLED,
        ARCHIVED,
        FAILED,
        DEFERRED,
    }
)

_LABELS: dict[str, str] = {
    IDEA: "Idea",
    RESEARCHING: "Researching",
    VERIFIED: "Verified",
    DRAFTING: "Drafting",
    EDITING: "Editing",
    SEO_READY: "SEO ready",
    CREATIVE_READY: "Creative ready",
    APPROVAL: "Awaiting approval",
    SCHEDULED: "Scheduled",
    PUBLISHED: "Published",
    ANALYSING: "Analysing",
    FAILED: "Failed",
    DEFERRED: "Deferred",
    REJECTED: "Rejected",
    CORRECTION_REQUIRED: "Correction required",
    CANCELLED: "Cancelled",
    ARCHIVED: "Archived",
}

_MEANINGS: dict[str, str] = {
    IDEA: "An event worth covering, not yet researched.",
    RESEARCHING: "Gathering sources and building the dossier.",
    VERIFIED: "The claims have evidence behind them.",
    DRAFTING: "A model is writing or the draft exists and is unreviewed.",
    EDITING: "Human or structural edit on the existing draft.",
    SEO_READY: "On-page SEO has been produced for this version.",
    CREATIVE_READY: "Graphics and any video assets exist for this version.",
    APPROVAL: "The owner has to say yes before anything leaves this machine.",
    SCHEDULED: "Approved and queued for a stated publication time.",
    PUBLISHED: "A package was delivered, or the owner confirmed it went out.",
    ANALYSING: "Reading back real numbers for this item.",
    FAILED: "A stage errored. The reason is in the state history.",
    DEFERRED: "Could not run now, expected to be retried.",
    REJECTED: "The owner said no.",
    CORRECTION_REQUIRED: "Published, and something in it is wrong.",
    CANCELLED: "Stopped on purpose before publication.",
    ARCHIVED: "Kept for reference, finished.",
}


class IllegalTransition(ValueError):
    """Raised for a move this lifecycle does not permit.

    Subclasses ``ValueError`` because every caller that has to react to one is already
    reacting to bad input, not to a broken machine.
    """

    def __init__(self, current: str, target: str, detail: str = "") -> None:
        self.current = current
        self.target = target
        allowed = ", ".join(allowed_next(current)) or "nothing (terminal)"
        if detail and can_move(current, target):
            # The edge exists; what was supplied did not satisfy it. Saying "is not an allowed move"
            # here made the panel flash a sentence that contradicted itself -- a move to the gate
            # called forbidden and then listed among the reachable states, on the screen where an
            # owner is deciding whether to type a reason.
            message = f"{current} → {target} is an allowed move, but {detail}"
        elif detail:
            message = (
                f"{current} → {target} is not an allowed move; from {current} the next states are "
                f"{allowed}. {detail}"
            )
        else:
            message = (
                f"{current} → {target} is not an allowed move; from {current} the next states are "
                f"{allowed}"
            )
        super().__init__(message)


# -- the edges --------------------------------------------------------------


def _forward(state: str) -> str:
    """The single mainline successor of ``state``. Only called on mainline states."""
    return MAINLINE[MAINLINE.index(state) + 1]


#: Where each state may legitimately go. Read this as the contract of the whole platform:
#: anything not listed here is refused by :func:`can_move`.
#:
#: Two deliberate asymmetries, both of them facts about this pipeline rather than tastes:
#:
#: * ``REJECTED`` appears on every state before the owner's gate and on none after it. This is
#:   "rejected briefs are permanently deleted" turned into edges: the owner can say no at any
#:   point while the piece is still theirs, and once it is out the word is
#:   ``correction_required`` or ``archived`` — never a retrospective "no" that would rewrite a
#:   public record.
#: * ``APPROVAL`` is reachable from every state that has a draft in it, not only from
#:   ``creative_ready``. Today's flow is generation → the owner's button; the SEO and creative
#:   stages that sit in between are phases 3 and 4 of the plan and do not exist yet. Refusing
#:   ``drafting → approval`` would not protect the owner, it would just mean every real approval
#:   is recorded as an illegal move. What stays refused is the dangerous direction: no state
#:   with a draft can reach ``published`` without passing through the gate. :func:`route` is how
#:   a caller gets from a draft to ``published`` legitimately — by naming the gate on the way.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    # An idea is either picked up or set down.
    IDEA: (RESEARCHING, REJECTED, CANCELLED, ARCHIVED),
    # Research either produces evidence or does not. It never jumps to a draft: an
    # unverified draft is exactly what §12 of the brief forbids.
    RESEARCHING: (VERIFIED, DEFERRED, FAILED, REJECTED, CANCELLED, ARCHIVED),
    # Verified work starts writing. A failed verification goes back to researching
    # rather than forward.
    VERIFIED: (DRAFTING, RESEARCHING, DEFERRED, FAILED, REJECTED, CANCELLED, ARCHIVED),
    # A model call is the fragile part, so drafting is allowed to stall and to fail.
    DRAFTING: (EDITING, APPROVAL, DEFERRED, FAILED, REJECTED, CANCELLED, ARCHIVED),
    # Editing can send a piece back to be rewritten, which is a real editorial outcome
    # and not a failure.
    EDITING: (SEO_READY, DRAFTING, APPROVAL, DEFERRED, FAILED, REJECTED, CANCELLED, ARCHIVED),
    # SEO and creative work are deterministic and local; a problem there is an editorial
    # problem, so the way back is editing.
    SEO_READY: (CREATIVE_READY, EDITING, APPROVAL, DEFERRED, FAILED, REJECTED, CANCELLED, ARCHIVED),
    CREATIVE_READY: (APPROVAL, EDITING, DEFERRED, FAILED, REJECTED, CANCELLED, ARCHIVED),
    # The owner's gate. It goes out, or it comes back as a rejection or a rewrite.
    APPROVAL: (SCHEDULED, PUBLISHED, EDITING, REJECTED, CANCELLED, ARCHIVED),
    # Direct publication is allowed because the current flow schedules nothing: approving
    # an item publishes the package, so approval → published has to exist.
    SCHEDULED: (PUBLISHED, APPROVAL, CORRECTION_REQUIRED, CANCELLED, ARCHIVED),
    # Numbers only come back for something already out. A correction goes straight to
    # the correction state, never quietly back to drafting.
    PUBLISHED: (ANALYSING, CORRECTION_REQUIRED, ARCHIVED),
    ANALYSING: (CORRECTION_REQUIRED, ARCHIVED),
    # A failure is recoverable in place: the same item can be retried from the stage that
    # broke. It cannot skip ahead to what it had not finished.
    FAILED: (RESEARCHING, DRAFTING, EDITING, DEFERRED, CANCELLED, ARCHIVED),
    # Deferred remembers nothing about where it came from, so the caller restates it.
    # Allowing any mainline re-entry is honest about that; the reason field carries which
    # stage is being resumed.
    DEFERRED: MAINLINE + (FAILED, CANCELLED, ARCHIVED),
    # A correction goes back through editing and the owner's gate again. It never
    # republishes without approval.
    CORRECTION_REQUIRED: (EDITING, DRAFTING, REJECTED, ARCHIVED),
    CANCELLED: (ARCHIVED,),
    REJECTED: (ARCHIVED,),
    ARCHIVED: (),
}

# Everything declared above must be a real state, and every state must have a row.
assert set(TRANSITIONS) == set(STATES), "TRANSITIONS must cover every declared state"
for _targets in TRANSITIONS.values():
    for _target in _targets:
        assert _target in STATES, f"transition targets unknown state {_target}"


# -- queries ----------------------------------------------------------------


def is_state(value: object) -> bool:
    """True for a state this lifecycle knows. Anything else is a bug or an attack."""
    return isinstance(value, str) and value in TRANSITIONS


def label(state: str) -> str:
    """Display text. Unknown states are shown as-is rather than hidden behind a default."""
    return _LABELS.get(state, state)


def meaning(state: str) -> str:
    """One-sentence description, for the panel and for ``--help`` output."""
    return _MEANINGS.get(state, "Not a state this build knows.")


def is_mainline(state: str) -> bool:
    return state in MAINLINE


def is_terminal(state: str) -> bool:
    """No way out. Recovery means a new item."""
    return state in TERMINAL


def is_protected(state: str) -> bool:
    """Content is committed — to the owner's word or to the world. Edit only when forced."""
    return state in PROTECTED


def requires_reason(target: str) -> bool:
    """Whether a move into ``target`` must carry a written reason."""
    return target in REQUIRES_REASON


def allowed_next(state: str) -> tuple[str, ...]:
    """The states reachable in one move. An unknown state can reach nothing."""
    return TRANSITIONS.get(state, ())


def can_move(current: str, target: str) -> bool:
    """The single question every writer must ask before it touches a row."""
    if not is_state(current) or not is_state(target):
        return False
    return target in TRANSITIONS[current]


def next_step(state: str) -> str:
    """The mainline successor, or ``""`` at the end of the path and for exception states."""
    if state not in MAINLINE or state == ANALYSING:
        return ""
    return _forward(state)


def distance_to_approval(state: str) -> int | None:
    """How many mainline steps remain before the owner's gate. ``None`` if not on the path."""
    if state not in MAINLINE:
        return None
    return max(0, MAINLINE.index(APPROVAL) - MAINLINE.index(state))


def route(current: str, target: str, *, max_stops: int = 1) -> list[str] | None:
    """The shortest strictly-forward run of mainline states from ``current`` to ``target``.

    Returns the states to move through, in order, ending at ``target`` — or ``None`` when no
    such run exists. ``current`` itself is never in the result.

    This exists for one caller and one problem. :mod:`lexbrief.content.sync` is told what a
    brief now *is* (``published``), not which edges it crossed to get there, and
    ``drafting → published`` is refused by design. Refusing is right for a person and wrong for
    a mirror: the brief row records the owner's approve click, so an item left in ``drafting``
    behind a published brief is the false record, not the safe one. Walking the route writes
    ``drafting → approval → published`` — the gate the publication proves, then the publication.

    The constraints are the whole point, so they are not negotiable knobs:

    * **forward only** — both ends must be mainline states and every hop must have a higher
      ``MAINLINE`` index, so this can never rewrite history backwards or un-approve something;
    * **``max_stops`` defaults to 1** — at most one intermediate state, which in practice means
      ``approval``. Reconstructing ``researching → verified → drafting`` for an item that
      jumped to published would assert an editorial history nobody witnessed. ``verified`` in
      particular means *the claims have evidence behind them*, and a mirror cannot know that;
    * **no exception states** — ``failed``, ``deferred`` and the rest describe what happened
      instead of the path, so a route never passes through one to get somewhere.

    A ``None`` answer is the honest outcome and the caller must report it rather than force.
    """
    if not is_state(current) or not is_state(target):
        return None
    if current not in MAINLINE or target not in MAINLINE:
        return None
    if MAINLINE.index(target) <= MAINLINE.index(current):
        return None
    start = MAINLINE.index(current)
    # BFS over the forward-only subgraph. Eleven nodes, so the simplest correct shape wins.
    queue: list[list[str]] = [[current]]
    while queue:
        path = queue.pop(0)
        node = path[-1]
        for nxt in TRANSITIONS[node]:
            if nxt not in MAINLINE or MAINLINE.index(nxt) <= MAINLINE.index(node):
                continue
            if len(path) - 1 > max_stops:
                continue
            if nxt == target:
                return path[1:] + [nxt]
            queue.append(path + [nxt])
    return None


def check(current: str, target: str, *, reason: str = "") -> None:
    """Raise :class:`IllegalTransition` unless the move is allowed and properly explained.

    This is the function writers call. Returning a bool and letting every call site
    remember to raise is how a rule like "a rejection needs a reason" gets missed.
    """
    if not is_state(current):
        raise IllegalTransition(str(current), target, f"unknown current state {current!r}")
    if not is_state(target):
        raise IllegalTransition(current, str(target), f"unknown target state {target!r}")
    if not can_move(current, target):
        raise IllegalTransition(current, target)
    if requires_reason(target) and not reason.strip():
        # No target in the detail: :class:`IllegalTransition` has already named it, and this branch
        # is reached only along an edge that exists -- so "moving to X needs a reason" used to print
        # as "X → Y is not an allowed move … moving to Y needs a written reason".
        raise IllegalTransition(current, target, "it needs a written reason")
