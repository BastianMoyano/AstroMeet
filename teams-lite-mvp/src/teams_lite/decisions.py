"""Decisions from the meetings' minutes, and the Tareas section exported for Excel.

The minutes ask the AI for a "Decisiones" section (see minutes.py); it usually writes a bullet list,
sometimes a table, whose first column is then the decision.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
import io
import re

from .minutes import load_minutes
from .search import normalize
from .storage import ANY, Storage
from .tasks import _HEADING, _TABLE_RULE, PRIORITY_NAMES, MeetingTask, meeting_day

_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+(?P<text>.+)$")
_MARKS = re.compile(r"\*\*|__|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)")


@dataclass(frozen=True)
class MeetingDecision:
    meeting_id: str
    title: str
    text: str
    day: date


def _plain(text: str) -> str:
    return " ".join(_MARKS.sub("", text).split())


def parse_decisions(minutes: str) -> list[str]:
    """The items under the minutes' "Decisiones" heading: bullets, numbered items or a table's first column."""
    in_section = False
    header_seen = False
    decisions: list[str] = []
    for raw in minutes.splitlines():
        line = raw.strip()
        heading = _HEADING.match(line)
        if heading:
            if in_section and decisions:
                break  # the next section ends this one
            in_section = "decision" in normalize(heading.group("hash") or heading.group("bold"))
            header_seen = False
            continue
        if not in_section or not line:
            continue
        if line.startswith("|"):
            if _TABLE_RULE.match(line):
                continue
            if not header_seen:
                header_seen = True  # the table's header row
                continue
            first = _plain(line.strip("|").split("|")[0])
            if first:
                decisions.append(first)
            continue
        item = _ITEM.match(line)
        if item and _plain(item.group("text")):
            decisions.append(_plain(item.group("text")))
    return decisions


def list_decisions(store: Storage, *, organization_id=ANY, project_id=ANY) -> list[MeetingDecision]:
    """Decisions of the meetings filed in a place (ANY ignores a filter), newest meeting first."""
    result: list[MeetingDecision] = []
    for meeting in store.list_meetings(organization_id=organization_id, project_id=project_id):
        try:
            minutes = load_minutes(store.root / meeting["id"])
        except (OSError, UnicodeDecodeError):
            minutes = None
        if not minutes:
            continue
        day = meeting_day(meeting["started_utc"])
        result.extend(MeetingDecision(meeting["id"], str(meeting["title"]), text, day)
                      for text in parse_decisions(minutes))
    return result


def _task_state(task: MeetingTask, today: date) -> str:
    if task.done:
        return "Hecha"
    return "Vencida" if task.is_overdue(today) else "Pendiente"


def _task_due(task: MeetingTask) -> str:
    if task.completed_in_meeting and task.done:
        return ""
    return f"{task.due_date:%d/%m/%Y}" + (" (estimada)" if task.due_estimated else "")


def section_csv(tasks: list[MeetingTask], decisions: list[MeetingDecision], today: date,
                places: dict[str, str]) -> str:
    """Tasks, then decisions, as CSV for Excel in Spanish: ";" between columns (save it with a UTF-8 BOM)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    # Columns added later go last, so a sheet built on the earlier ones keeps working.
    writer.writerow(["Tipo", "Descripción", "Responsable", "Fecha", "Estado", "Reunión", "Fecha de la reunión",
                     "Lugar", "Prioridad", "Detalle", "Solución"])
    for task in tasks:
        day = f"{task.meeting_day:%d/%m/%Y}" if task.meeting_day else ""
        writer.writerow(["Tarea", task.text, task.owner, _task_due(task), _task_state(task, today), task.title, day,
                         places.get(task.place_key, ""), PRIORITY_NAMES[task.priority], task.description,
                         task.solution])
    for decision in decisions:
        day = f"{decision.day:%d/%m/%Y}"
        writer.writerow(["Decisión", decision.text, "", day, "", decision.title, day,
                         places.get(decision.meeting_id, ""), "", "", ""])
    return out.getvalue()
