"""Remotion adapter decision (MB5-06): recorded, honest, and not installed automatically.

The handoff (§4.6, MB5-06) allows a Remotion adapter only if Node is installed and the owner confirms
Free License eligibility. Neither is true by default, so this module reports the decision and the
evidence instead of pretending an adapter exists. No binary, package or licence is fetched here.
"""

from __future__ import annotations

from typing import Any

from lexbrief.sysinfo import utc_now
from lexbrief.video import tools

TOOL = "remotion"
STATE_NOT_INSTALLED = "unavailable"
STATE_AWAITING_OWNER = "owner_confirmation_required"

DECISION = (
    "Remotion is not adopted. Rendering stays on the existing route: Chromium-headless graphics for "
    "cards and frames, and FFmpeg (when the owner installs it) for assembly. A Remotion adapter is "
    "added only after Node is present on this machine and the owner confirms Remotion Free License "
    "eligibility in writing; this platform never installs Node or Remotion by itself."
)

#: A plain reading of Remotion's licence, recorded so the owner can check it before deciding.
#: It is not legal advice and not a licence grant.
LICENCE_NOTE = (
    "Remotion is published under the Remotion License: free for individuals and companies of up to "
    "three employees, with a paid company licence required above that. The terms can change; confirm "
    "the current text at remotion.dev/license before confirming eligibility. This repository states "
    "the note only and grants nothing."
)

REQUIRED_CONFIRMATION = (
    "Owner confirms: (1) Node.js is installed locally; (2) the owner is eligible under the Remotion "
    "Free License; (3) the owner accepts the licence note recorded here. Until all three are recorded, "
    "the adapter stays off."
)

INSTALL_POLICY = (
    "never installed automatically: Node or Remotion packages are an owner decision, and the platform "
    "must keep working with FFmpeg alone"
)


def remotion_decision(settings: Any = None, *, env: tools.ToolEnvironment | None = None) -> dict[str, Any]:
    """Whether a Remotion adapter could be considered here, with the evidence behind the answer."""
    environment = env or tools.ToolEnvironment.for_settings(settings)
    node = environment.which("node")
    npx = environment.which("npx")
    evidence = [
        f"which node -> {node or 'not found'}",
        f"which npx -> {npx or 'not found'}",
    ]
    if not node:
        state = STATE_NOT_INSTALLED
        reason = "Node.js is not on PATH on this machine, so Remotion cannot run here"
        setup_hint = (
            "Nothing to do unless the owner wants the Remotion route: install Node.js, confirm Free "
            "License eligibility, then ask for the adapter."
        )
    else:
        state = STATE_AWAITING_OWNER
        reason = (
            "Node.js is on PATH, but Remotion has not been adopted: the owner has not confirmed Free "
            "License eligibility"
        )
        setup_hint = REQUIRED_CONFIRMATION
    return {
        "tool": TOOL,
        "engine": TOOL,
        "adopted": False,
        "available": False,
        "state": state,
        "node_installed": bool(node),
        "node_path": str(node or ""),
        "npx_path": str(npx or ""),
        "reason": reason,
        "decision": DECISION,
        "licence_note": LICENCE_NOTE,
        "owner_confirmation_required": True,
        "required_confirmation": REQUIRED_CONFIRMATION,
        "install_policy": INSTALL_POLICY,
        "renderer_in_use": "chromium-headless (cards, frames) + ffmpeg (assembly, when installed)",
        "setup_hint": setup_hint,
        "evidence": evidence,
        "cost_inr": 0.0,
        "checked_at": environment.clock() or utc_now(),
    }
