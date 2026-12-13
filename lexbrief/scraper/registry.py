"""The single list of available publishers.

Adding a source means writing one module under ``sources/`` and appending it to
``_MODULES``; the controller, the CLI and the tests all read this registry, so
there is no second place to register it.
"""

from __future__ import annotations

from typing import Iterable

from lexbrief.scraper.base import SourceSpec
from lexbrief.scraper.sources import (
    barandbench,
    businessstandard,
    googleai,
    huggingface,
    inc42,
    indiankanoon,
    livelaw,
    mint,
    openai,
    rbi,
    sebi,
    techcrunch,
    yourstory,
)

_MODULES = (
    livelaw,
    barandbench,
    indiankanoon,
    mint,
    businessstandard,
    rbi,
    sebi,
    inc42,
    yourstory,
    techcrunch,
    huggingface,
    openai,
    googleai,
)

SOURCES: dict[str, SourceSpec] = {module.SOURCE.name: module.SOURCE for module in _MODULES}
DOMAIN_SOURCES: dict[str, tuple[str, ...]] = {}
for _module in _MODULES:
    DOMAIN_SOURCES.setdefault(_module.SOURCE.domain, ())
    DOMAIN_SOURCES[_module.SOURCE.domain] += (_module.SOURCE.name,)

DOMAINS: tuple[str, ...] = tuple(DOMAIN_SOURCES)


def source_names() -> tuple[str, ...]:
    """Registry order, which keeps reports and ``--all`` deterministic."""
    return tuple(SOURCES)


def names_for_domain(domain: str) -> tuple[str, ...]:
    return DOMAIN_SOURCES.get(domain, ())


def resolve_selection(
    sources: Iterable[str] = (),
    domains: Iterable[str] = (),
    *,
    select_all: bool = False,
) -> list[SourceSpec]:
    """Turn CLI selections into specs, raising ``ValueError`` on a typo."""
    if select_all:
        return [SOURCES[name] for name in source_names()]

    wanted: set[str] = set()
    for raw in sources:
        for name in str(raw).split(","):
            name = name.strip().lower()
            if not name:
                continue
            if name not in SOURCES:
                raise ValueError(
                    f"unknown source {name!r}; known: {', '.join(source_names())}"
                )
            wanted.add(name)

    for raw in domains:
        for domain in str(raw).split(","):
            domain = domain.strip().lower()
            if not domain:
                continue
            if domain not in DOMAIN_SOURCES:
                raise ValueError(
                    f"unknown domain {domain!r}; known: {', '.join(DOMAINS)}"
                )
            wanted.update(DOMAIN_SOURCES[domain])

    if not wanted:
        raise ValueError("select at least one --source, --domain or --all")

    return [SOURCES[name] for name in source_names() if name in wanted]
