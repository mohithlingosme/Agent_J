"""Local DeepSeek-R1 agent layer: prompts, transport and brief generation."""

from __future__ import annotations

from lexbrief.ai.client import (
    InsufficientMemory,
    InvalidModelOutput,
    ModelResult,
    OllamaClient,
    OllamaError,
    OllamaModelMissing,
    OllamaUnavailable,
    parse_json_object,
    server_status,
)
from lexbrief.ai.prompts import BRIEF_PROMPT_VERSION, EXTRACTION_PROMPT_VERSION

__all__ = [
    "BRIEF_PROMPT_VERSION",
    "EXTRACTION_PROMPT_VERSION",
    "InsufficientMemory",
    "InvalidModelOutput",
    "ModelResult",
    "OllamaClient",
    "OllamaError",
    "OllamaModelMissing",
    "OllamaUnavailable",
    "parse_json_object",
    "server_status",
]
