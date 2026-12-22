"""Versioned system prompt templates for the four agent roles.

Templates live as independent Markdown files (one per role and version) and
are rendered with ``{{placeholder}}`` substitution. Bumping a prompt means
adding a new ``<role>.vN.md`` file and updating ``ACTIVE_VERSIONS``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")

ACTIVE_VERSIONS: dict[str, str] = {
    "strategist": "v5",
    "operator": "v4",
    "verifier": "v2",
    "compactor": "v1",
    "side_question": "v1",
    "planning_intake": "v1",
}


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    """One versioned role template."""

    role: str
    version: str
    template: str

    def render(self, values: dict[str, Any]) -> str:
        def _replace(match: re.Match[str]) -> str:
            key = match.group(1)
            if key not in values:
                return match.group(0)
            return str(values[key])

        return _PLACEHOLDER_RE.sub(_replace, self.template)


@lru_cache(maxsize=16)
def get_prompt(role: str, version: str | None = None) -> PromptTemplate:
    """Load the active (or requested) prompt template for a role."""
    normalized = role.strip().lower()
    resolved_version = version or ACTIVE_VERSIONS.get(normalized)
    if not resolved_version:
        raise KeyError(f"unknown prompt role {role!r}")
    path = _TEMPLATES_DIR / f"{normalized}.{resolved_version}.md"
    if not path.exists():
        raise FileNotFoundError(f"prompt template missing: {path.name}")
    return PromptTemplate(
        role=normalized,
        version=resolved_version,
        template=path.read_text(encoding="utf-8"),
    )


def list_prompt_versions() -> dict[str, str]:
    """Return the active template version per role."""
    return dict(ACTIVE_VERSIONS)
