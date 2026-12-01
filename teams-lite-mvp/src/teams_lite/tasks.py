"""Tasks from the meetings' minutes, and which of them are done.

The minutes ask the AI for a "Tareas" table with the columns Tarea, Responsable and Fecha (see minutes.py).
Which tasks are done is kept in each meeting's folder, so it travels with the meeting.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .minutes import load_minutes
from .search import normalize
from .storage import ANY, Storage

TASKS_FILE = "tasks.json"
_HEADING = re.compile(r"^(?:#{1,6}\s*(?P<hash>.+?)\s*#*|\*\*(?P<bold>.+?)\*\*:?)$")
_TABLE_RULE = re.compile(r"^\|?[\s:|-]+\|?$")


@dataclass(frozen=True)
class Task:
    text: str
    owner: str
    due: str


@dataclass(frozen=True)
class MeetingTask:
    meeting_id: str
    title: str
    text: str
    owner: str
    due: str
    key: str
    done: bool


def task_key(text: str, owner: str) -> str:
    """Identifies a task across regenerated minutes: same wording and owner, ignoring case and accents."""
    normalized = " ".join(normalize(text).split()) + "\x1f" + " ".join(normalize(owner).split())
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def _cell(text: str) -> str:
    return text.replace("**", "").replace("__", "").strip()


def parse_tasks(minutes: str) -> list[Task]:
    """The rows of the first table under the minutes' "Tareas" heading; none when there is no such table."""
    in_section = False
    columns: tuple[int, int, int] | None = None
    tasks: list[Task] = []
    for raw in minutes.splitlines():
        line = raw.strip()
        heading = _HEADING.match(line)
        if heading:
            if columns is not None:
                break  # the next section ends the table
            in_section = "tareas" in normalize(heading.group("hash") or heading.group("bold"))
            continue
        if not in_section:
            continue
        if not line.startswith("|"):
            if columns is not None:
                break
            continue
        if columns is not None and _TABLE_RULE.match(line):
            continue
        cells = [_cell(cell) for cell in line.strip("|").split("|")]
        if columns is None:
            names = [normalize(cell) for cell in cells]

            def find(word: str, fallback: int) -> int:
                return next((index for index, name in enumerate(names) if word in name), fallback)

            columns = (find("tarea", 0), find("responsable", 1), find("fecha", 2))
            continue
        text, owner, due = (cells[index] if index < len(cells) else "" for index in columns)
        if text:
            tasks.append(Task(text, owner, due))
    return tasks


def load_done(meeting_dir: str | Path) -> set[str]:
    """Keys of the meeting's tasks marked done; a missing or damaged file means none."""
    try:
        data = json.loads((Path(meeting_dir) / TASKS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    done = data.get("done") if isinstance(data, dict) else None
    return {key for key in done if isinstance(key, str)} if isinstance(done, list) else set()


def set_done(meeting_dir: str | Path, key: str, done: bool) -> None:
    """Mark one task done or not, replacing the status file atomically."""
    keys = load_done(meeting_dir)
    if done:
        keys.add(key)
    else:
        keys.discard(key)
    path = Path(meeting_dir) / TASKS_FILE
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps({"done": sorted(keys)}, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def list_tasks(store: Storage, *, organization_id=ANY, project_id=ANY) -> list[MeetingTask]:
    """Tasks of the meetings filed in a place (ANY ignores a filter), newest meeting first."""
    result: list[MeetingTask] = []
    for meeting in store.list_meetings(organization_id=organization_id, project_id=project_id):
        folder = store.root / meeting["id"]
        try:
            minutes = load_minutes(folder)
        except (OSError, UnicodeDecodeError):
            minutes = None
        if not minutes:
            continue
        done = load_done(folder)
        for task in parse_tasks(minutes):
            key = task_key(task.text, task.owner)
            result.append(MeetingTask(meeting["id"], str(meeting["title"]), task.text, task.owner, task.due,
                                      key, key in done))
    return result
