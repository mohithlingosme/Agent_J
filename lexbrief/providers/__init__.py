"""The provider layer: what this machine may reach, and what it costs.

Four small modules, in the order the rest of the platform uses them:

* :mod:`lexbrief.providers.catalogue` — the declared list of providers, each with
  the source of the claim about it. Nothing here is a guess dressed up as a fact.
* :mod:`lexbrief.providers.checks` — probes that turn a declaration into an
  *observed* state. Every probe returns how it knows, so the panel can say so too.
* :mod:`lexbrief.providers.registry` — the SQLite side: ``providers`` rows, the
  ``provider_calls`` ledger, and :meth:`ProviderRegistry.require`, which is what an
  adapter asks before it is allowed to do anything.
* :mod:`lexbrief.providers.flux` — the one remote generation adapter, written against
  what the Hugging Face Space says about itself rather than against a hoped-for API.

The rule the whole package exists to enforce: a provider is only ever as
available as a real check or a real call says it is.
"""

from __future__ import annotations

from lexbrief.providers.catalogue import (
    AUTOMATIC_STATES,
    CATALOGUE,
    NOT_EXPOSED,
    QUEUED_STATES,
    STATES,
    UNCHECKED,
    UNSUPPORTED_STATES,
    ProviderSpec,
    by_capability,
    spec_for,
)
from lexbrief.providers.checks import (
    ProbeEnvironment,
    RemoteProbe,
    check_all,
    check_provider,
)
from lexbrief.providers.flux import FluxResult, generate, read_shape, token_present
from lexbrief.providers.registry import (
    CallOutcome,
    ProviderDeferred,
    ProviderManual,
    ProviderRegistry,
    ProviderUnsupported,
    preview_rows,
    structural_state,
    unusable,
)

__all__ = (
    "AUTOMATIC_STATES",
    "CATALOGUE",
    "CallOutcome",
    "FluxResult",
    "NOT_EXPOSED",
    "ProbeEnvironment",
    "ProviderDeferred",
    "ProviderManual",
    "ProviderRegistry",
    "ProviderSpec",
    "ProviderUnsupported",
    "QUEUED_STATES",
    "RemoteProbe",
    "STATES",
    "UNCHECKED",
    "UNSUPPORTED_STATES",
    "by_capability",
    "check_all",
    "check_provider",
    "generate",
    "preview_rows",
    "read_shape",
    "spec_for",
    "structural_state",
    "token_present",
    "unusable",
)
