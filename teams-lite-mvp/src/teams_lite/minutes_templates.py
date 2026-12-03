"""Each organization's own minutes sections, kept in data/minutes-templates.json by organization id.

A line is a section's title, optionally followed by ": what it should hold". Decisiones and Tareas are
always kept, because the Tareas section reads them. No list means the usual sections.
"""
from __future__ import annotations

import json
from pathlib import Path
from collections.abc import Sequence

TEMPLATES_FILE = "minutes-templates.json"
DEFAULT_SECTIONS = ("Objetivo", "Asistentes", "Temas tratados", "Decisiones", "Tareas", "Pendientes")
REQUIRED_SECTIONS = ("Decisiones", "Tareas")


def _title(line: str) -> str:
    return line.split(":", 1)[0].strip().casefold()


def _clean(lines: Sequence[str]) -> list[str]:
    """Titles without list or heading marks, each once, then the required ones that are missing."""
    sections: list[str] = []
    for line in lines:
        line = " ".join(str(line).split()).lstrip("-•*# ").strip()
        if line and _title(line) and _title(line) not in {_title(kept) for kept in sections}:
            sections.append(line)
    if sections:
        sections += [name for name in REQUIRED_SECTIONS if name.casefold() not in {_title(kept) for kept in sections}]
    return sections


def _read(data_root: str | Path) -> dict[str, list[str]]:
    try:
        data = json.loads((Path(data_root) / TEMPLATES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items()
            if isinstance(key, str) and isinstance(value, list) and all(isinstance(line, str) for line in value)}


def load_sections(data_root: str | Path, organization_id: str | None) -> list[str]:
    """The organization's own sections, or an empty list for the usual ones."""
    if not organization_id:
        return []
    return _clean(_read(data_root).get(organization_id, []))


def save_sections(data_root: str | Path, organization_id: str, lines: Sequence[str]) -> list[str]:
    """Keep the organization's sections and return them as kept; the usual ones, or none, forget its list."""
    sections = _clean(lines)
    if sections == list(DEFAULT_SECTIONS):
        sections = []
    data = _read(data_root)
    if sections:
        data[organization_id] = sections
    else:
        data.pop(organization_id, None)
    path = Path(data_root) / TEMPLATES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return sections
