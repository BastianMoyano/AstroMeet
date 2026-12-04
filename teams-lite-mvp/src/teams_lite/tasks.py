"""Tasks from the meetings' minutes, and which of them are done.

The minutes ask the AI for a "Tareas" table with the columns Tarea, Responsable and Fecha (see minutes.py).
What changes by hand (done or not, board column, a new owner, its solution and the day it was finished) is
kept in each meeting's folder, so it travels with the meeting.
A task without a readable date is due DEFAULT_BUSINESS_DAYS after its meeting, as follow-ups usually are.
Tasks added by hand live in MANUAL_DIR in the data folder (so backups carry them): MANUAL_FILE lists them and
their own tasks.json keeps their status, as a meeting's does.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .followup import earlier_meetings
from .minutes import load_minutes
from .people import load_people, people_lookup, person_key
from .search import normalize
from .storage import ANY, Storage

TASKS_FILE = "tasks.json"
# The Kanban columns of Tareas, in order. A task's own column (`state` in tasks.json) only holds while it is
# not done: checking it moves it to Hechas, and unchecking brings it back to the column it was in.
BOARD_STATES = ("pending", "progress", "blocked", "done")
# Most urgent first: each column lists Alta, then Media (the default, never written down), then Baja.
PRIORITIES = ("high", "normal", "low")
PRIORITY_NAMES = {"high": "Alta", "normal": "Media", "low": "Baja"}
DEFAULT_BUSINESS_DAYS = 5
MANUAL_DIR = "manual-tasks"  # meeting folders always start with their date, so it never names a meeting
MANUAL_FILE = "added.json"
MANUAL_TITLE = "Agregada a mano"  # where a task added by hand says it comes from, instead of a meeting
_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")
_WEEKDAYS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_NUMERIC_DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2}|\d{4}))?\b")
_WORDED_DATE = re.compile(r"\b(\d{1,2}) de (" + "|".join(_MONTHS) + r"|setiembre)(?: (?:de|del) (\d{4}))?\b")
_RELATIVE_DAYS = (("pasado manana", 2), ("manana", 1), ("hoy", 0))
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
    due_date: date
    due_estimated: bool  # the minutes gave no readable date: DEFAULT_BUSINESS_DAYS after the meeting
    completed_in_meeting: bool = False  # the minutes' Fecha says "Realizado": done unless reopened by hand
    owner_said: str = ""  # the owner as the minutes wrote it; `owner` is their person's name (people.json)
    meeting_day: date | None = None  # the local day its meeting started
    state: str = "pending"  # its board column while not done: pending, progress or blocked
    solution: str = ""  # how it was solved, written by hand
    priority: str = "normal"  # one of PRIORITIES
    description: str = ""  # more detail than the one-line task, written by hand
    done_on: date | None = None  # the day it was finished (its meeting's day when that was not kept); None if not done
    manual: bool = False  # added by hand: meeting_id is MANUAL_DIR, meeting_day the day it was added
    organization_id: str | None = None  # a task added by hand is filed here; a meeting's task, with its meeting
    project_id: str | None = None
    team_id: str = ""  # a colleague's shared task (team.py): its id in their file; empty for this PC's tasks
    team_from: str = ""  # who shared it
    team_place: str = ""  # its Organización › Proyecto on their PC

    @property
    def place_key(self) -> str:
        """What its place (Organización › Proyecto) is looked up by: its meeting, or itself when added by hand."""
        return f"{MANUAL_DIR}/{self.key}" if self.manual else self.meeting_id

    @property
    def column(self) -> str:
        """Its Kanban column: one of BOARD_STATES."""
        return "done" if self.done else self.state

    def is_overdue(self, today: date) -> bool:
        return not self.done and self.due_date < today


def task_key(text: str, owner: str) -> str:
    """Identifies a task across regenerated minutes: same wording and owner, ignoring case and accents."""
    normalized = " ".join(normalize(text).split()) + "\x1f" + " ".join(normalize(owner).split())
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def add_business_days(start: date, days: int) -> date:
    """`days` working days (Monday to Friday) after `start`; holidays are not known."""
    day = start
    while days > 0:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days -= 1
    return day


def _date_or_none(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _read_date(text: str, meeting_day: date) -> date | None:
    """The date a task's "Fecha" cell names, read from the meeting's day; None when it names none."""
    words = " ".join(normalize(text).split())
    if match := _ISO_DATE.search(words):
        return _date_or_none(*(int(part) for part in match.groups()))
    found = None
    if match := _NUMERIC_DATE.search(words):
        day, month, year = match.groups()
        found = (int(day), int(month), year)
    elif match := _WORDED_DATE.search(words):
        day, month, year = match.groups()
        found = (int(day), 9 if month == "setiembre" else _MONTHS.index(month) + 1, year)
    if found is not None:
        day, month, year = found
        if year is not None:
            return _date_or_none(int(year) + (2000 if len(year) == 2 else 0), month, day)
        result = _date_or_none(meeting_day.year, month, day)
        if result is not None and result < meeting_day:  # "5/1" said in December is next January
            result = _date_or_none(meeting_day.year + 1, month, day)
        return result
    for phrase, offset in _RELATIVE_DAYS:
        if re.search(rf"\b{phrase}\b", words):
            return meeting_day + timedelta(days=offset)
    for index, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", words):
            return meeting_day + timedelta(days=(index - meeting_day.weekday() - 1) % 7 + 1)  # the next one
    return None


def due_date(text: str, meeting_day: date) -> tuple[date, bool]:
    """When a task is due, and whether that date was estimated because the minutes gave none."""
    found = _read_date(text, meeting_day)
    if found is not None:
        return found, False
    return add_business_days(meeting_day, DEFAULT_BUSINESS_DAYS), True


def meeting_day(started_utc) -> date:
    """The local calendar day a meeting started on."""
    try:
        return datetime.fromisoformat(str(started_utc)).astimezone().date()
    except ValueError:
        return date.today()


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


@dataclass
class _Status:
    """A meeting's tasks.json: everything about its tasks that was changed by hand, by task key."""

    done: set[str] = field(default_factory=set)
    reopened: set[str] = field(default_factory=set)  # the minutes call them done ("Realizado"), unchecked by hand
    state: dict[str, str] = field(default_factory=dict)  # En progreso or Bloqueadas; missing means Pendientes
    owner: dict[str, str] = field(default_factory=dict)  # a new owner; missing means the minutes' one
    solution: dict[str, str] = field(default_factory=dict)
    done_on: dict[str, str] = field(default_factory=dict)  # ISO day it was checked
    priority: dict[str, str] = field(default_factory=dict)  # Alta or Baja; missing means Media
    description: dict[str, str] = field(default_factory=dict)


def _texts(raw) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {key: value for key, value in raw.items() if isinstance(key, str) and isinstance(value, str) and value}


def _load_status(meeting_dir: str | Path) -> _Status:
    """A missing or damaged file means nothing was changed; each damaged field is ignored on its own."""
    try:
        data = json.loads((Path(meeting_dir) / TASKS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return _Status()

    def keys(name: str) -> set[str]:
        raw = data.get(name)
        return {key for key in raw if isinstance(key, str)} if isinstance(raw, list) else set()

    states = {key: state for key, state in _texts(data.get("state")).items() if state in ("progress", "blocked")}
    priorities = {key: value for key, value in _texts(data.get("priority")).items() if value in ("high", "low")}
    return _Status(keys("done"), keys("reopened"), states, _texts(data.get("owner")), _texts(data.get("solution")),
                   _texts(data.get("done_on")), priorities, _texts(data.get("description")))


def _save(meeting_dir: str | Path, status: _Status) -> None:
    """Replace the status file atomically; empty fields are left out."""
    data: dict[str, object] = {"done": sorted(status.done)}
    if status.reopened:
        data["reopened"] = sorted(status.reopened)
    for name in ("state", "owner", "solution", "done_on", "priority", "description"):
        values = getattr(status, name)
        if values:
            data[name] = dict(sorted(values.items()))
    path = Path(meeting_dir) / TASKS_FILE
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def load_done(meeting_dir: str | Path) -> set[str]:
    """Keys of the meeting's tasks marked done; a missing or damaged file means none."""
    return _load_status(meeting_dir).done


def load_reopened(meeting_dir: str | Path) -> set[str]:
    """Keys of tasks the minutes call done ("Realizado") but that were unchecked by hand."""
    return _load_status(meeting_dir).reopened


def load_states(meeting_dir: str | Path) -> dict[str, str]:
    """The board column of tasks moved to En progreso or Bloqueadas; anything unreadable means Pendientes."""
    return _load_status(meeting_dir).state


def _mark_done(status: _Status, key: str, done: bool, on: date | None) -> None:
    if done:
        status.done.add(key)
        status.reopened.discard(key)
        status.done_on[key] = (on or date.today()).isoformat()
    else:
        status.done.discard(key)
        status.reopened.add(key)
        status.done_on.pop(key, None)


def set_done(meeting_dir: str | Path, key: str, done: bool, *, on: date | None = None) -> None:
    """Mark one task done (on `on`, today by default) or not.

    Unchecking also records the task as reopened, so a task the minutes call done stays pending. Its board
    column is kept, so it goes back to where it was.
    """
    status = _load_status(meeting_dir)
    _mark_done(status, key, done, on)
    _save(meeting_dir, status)


def set_state(meeting_dir: str | Path, key: str, state: str, *, on: date | None = None) -> None:
    """Move one task to a board column (BOARD_STATES); "done" is the same as checking it (on `on`)."""
    if state not in BOARD_STATES:
        raise ValueError(f"Unknown board column: {state}")
    status = _load_status(meeting_dir)
    if state == "done":
        _mark_done(status, key, True, on)
    else:
        _mark_done(status, key, False, on)  # a task the minutes call done is not done any more
        if state == "pending":
            status.state.pop(key, None)
        else:
            status.state[key] = state
    _save(meeting_dir, status)


def _forget(status: _Status, key: str) -> None:
    status.done.discard(key)
    status.reopened.discard(key)
    for values in (status.state, status.owner, status.solution, status.done_on, status.priority, status.description):
        values.pop(key, None)


def _set_text(meeting_dir: str | Path, name: str, key: str, text: str) -> None:
    status = _load_status(meeting_dir)
    values = getattr(status, name)
    if text.strip():
        values[key] = text.strip()
    else:
        values.pop(key, None)
    _save(meeting_dir, status)


def set_owner(meeting_dir: str | Path, key: str, owner: str) -> None:
    """Give one task a new owner; a blank one goes back to the owner the minutes name."""
    _set_text(meeting_dir, "owner", key, " ".join(owner.split()))


def set_solution(meeting_dir: str | Path, key: str, solution: str) -> None:
    """Keep how one task was solved; a blank one removes it."""
    _set_text(meeting_dir, "solution", key, solution)


def set_description(meeting_dir: str | Path, key: str, description: str) -> None:
    """Keep more detail about one task; a blank one removes it."""
    _set_text(meeting_dir, "description", key, description)


def set_priority(meeting_dir: str | Path, key: str, priority: str) -> None:
    """Set one task's priority (PRIORITIES); Media is the default, so it removes the saved one."""
    if priority not in PRIORITIES:
        raise ValueError(f"Unknown priority: {priority}")
    _set_text(meeting_dir, "priority", key, "" if priority == "normal" else priority)


_DONE_WORDS = {"realizado", "realizada", "hecho", "hecha", "completado", "completada", "terminado", "terminada"}


def completed_in_minutes(due_text: str) -> bool:
    """Whether the minutes' Fecha says the task was already done during the meeting ("Realizado")."""
    words = normalize(due_text).replace(".", " ").split()
    return bool(words) and words[0] in _DONE_WORDS


def _load_added(data_root: Path) -> list[dict]:
    """The tasks added by hand, in the order they were added; a missing or damaged file means none."""
    try:
        data = json.loads((data_root / MANUAL_DIR / MANUAL_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = data.get("tasks") if isinstance(data, dict) else None
    added = []
    for entry in entries if isinstance(entries, list) else []:
        if not (isinstance(entry, dict) and all(isinstance(entry.get(name), str) and entry[name]
                                                for name in ("id", "text", "due", "created"))):
            continue
        try:
            date.fromisoformat(entry["due"]), date.fromisoformat(entry["created"])
        except ValueError:
            continue
        added.append(entry)
    return added


def _save_added(data_root: Path, entries: list[dict]) -> None:
    folder = data_root / MANUAL_DIR
    folder.mkdir(exist_ok=True)
    temp = folder / (MANUAL_FILE + ".tmp")
    temp.write_text(json.dumps({"tasks": entries}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, folder / MANUAL_FILE)


def add_manual_task(store: Storage, text: str, owner: str, due: date, *, organization_id: str | None = None,
                    project_id: str | None = None, today: date | None = None) -> str:
    """Add a task that came up outside a meeting; returns its key. A project needs its organization."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("A task needs its text")
    if project_id is not None and organization_id is None:
        raise ValueError("A project belongs to an organization")
    key = "m-" + uuid.uuid4().hex[:12]
    entries = _load_added(store.root)
    entries.append({"id": key, "text": text, "owner": " ".join(owner.split()), "due": due.isoformat(),
                    "organization_id": organization_id, "project_id": project_id,
                    "created": (today or date.today()).isoformat()})
    _save_added(store.root, entries)
    return key


def delete_manual_task(store: Storage, key: str) -> None:
    """Remove a task added by hand, with everything kept about it."""
    _save_added(store.root, [entry for entry in _load_added(store.root) if entry["id"] != key])
    folder = store.root / MANUAL_DIR
    status = _load_status(folder)
    _forget(status, key)
    _save(folder, status)


def _placed(value, wanted) -> bool:
    return wanted is ANY or value == wanted


def _manual_tasks(store: Storage, lookup: dict[str, str], organization_id, project_id) -> list[MeetingTask]:
    """The tasks added by hand filed in a place (ANY ignores a filter, None is the Cofre or no project)."""
    folder = store.root / MANUAL_DIR
    status = _load_status(folder)
    tasks = []
    for entry in reversed(_load_added(store.root)):  # newest added first
        organization, project = entry.get("organization_id"), entry.get("project_id")
        if not (_placed(organization, organization_id) and _placed(project, project_id)):
            continue
        key, owner, created = entry["id"], str(entry.get("owner") or ""), date.fromisoformat(entry["created"])
        done = key in status.done
        said = status.owner.get(key, owner)
        tasks.append(MeetingTask(MANUAL_DIR, MANUAL_TITLE, entry["text"], lookup.get(person_key(said), said), "",
                                 key, done, date.fromisoformat(entry["due"]), False, owner_said=owner,
                                 meeting_day=created, state=status.state.get(key, "pending"),
                                 solution=status.solution.get(key, ""), priority=status.priority.get(key, "normal"),
                                 description=status.description.get(key, ""),
                                 done_on=_finished_on(status.done_on.get(key), created) if done else None,
                                 manual=True, organization_id=organization, project_id=project))
    return tasks


def list_tasks(store: Storage, *, organization_id=ANY, project_id=ANY) -> list[MeetingTask]:
    """Tasks of a place (ANY ignores a filter): those added by hand, newest first, then the meetings' ones,
    newest meeting first."""
    lookup = people_lookup(load_people(store.root))
    result = _manual_tasks(store, lookup, organization_id, project_id)
    for meeting in store.list_meetings(organization_id=organization_id, project_id=project_id):
        result.extend(_meeting_tasks(store, meeting, lookup) or [])
    return result


def _meeting_tasks(store: Storage, meeting: dict, lookup: dict[str, str] | None = None) -> list[MeetingTask] | None:
    """The tasks of one meeting's minutes, owners shown as their person; None when it has no minutes."""
    if lookup is None:
        lookup = people_lookup(load_people(store.root))
    folder = store.root / meeting["id"]
    try:
        minutes = load_minutes(folder)
    except (OSError, UnicodeDecodeError):
        minutes = None
    if not minutes:
        return None
    status = _load_status(folder)
    day = meeting_day(meeting["started_utc"])
    tasks = []
    for task in parse_tasks(minutes):
        key = task_key(task.text, task.owner)  # the minutes' owner: a new one keeps it the same task
        completed = completed_in_minutes(task.due)
        done = key in status.done or (completed and key not in status.reopened)
        said = status.owner.get(key, task.owner)
        tasks.append(MeetingTask(meeting["id"], str(meeting["title"]), task.text, lookup.get(person_key(said), said),
                                 task.due, key, done, *due_date(task.due, day), completed_in_meeting=completed,
                                 owner_said=task.owner, meeting_day=day, state=status.state.get(key, "pending"),
                                 solution=status.solution.get(key, ""),
                                 priority=status.priority.get(key, "normal"),
                                 description=status.description.get(key, ""),
                                 done_on=_finished_on(status.done_on.get(key), day) if done else None))
    return tasks


def _finished_on(saved: str | None, meeting: date) -> date:
    """The day a done task was checked; its meeting's day when it was done there or the day was not kept."""
    try:
        return date.fromisoformat(saved) if saved else meeting
    except ValueError:
        return meeting


def meeting_recap(store: Storage, title: str, today: date, *, exclude: str | None = None) -> str | None:
    """What the last meeting with this title left pending, said before a follow-up starts.

    None when no earlier meeting has that title (ignoring case, accents and spacing); `exclude` is
    the recording in progress, which may already carry the same title.
    """
    last = next(iter(earlier_meetings(store, title, exclude=exclude)), None)
    if last is None:
        return None
    name = str(last["title"])
    tasks = _meeting_tasks(store, last)
    if tasks is None:
        return f"La última {name} todavía no tiene minuta."
    pending = [task for task in tasks if not task.done]
    if not pending:
        said = f"La última {name} no dejó tareas pendientes."
    else:
        said = f"La última {name} dejó {_count(len(pending), 'tarea pendiente', 'tareas pendientes')}"
        overdue = sum(task.is_overdue(today) for task in pending)
        if overdue:
            said += ", " + _count(overdue, "vencida", "vencidas")
        said += "."
    return said + _decisions_said(store, last)


RECAP_DECISIONS = 3  # the bubble stays readable: the rest are in Tareas > Decisiones


def _decisions_said(store: Storage, meeting: dict) -> str:
    """ " Últimas decisiones: A; B; C y 2 más." from the meeting's minutes, or "" when it has none."""
    from .decisions import parse_decisions  # decisions.py imports this module

    try:
        decisions = parse_decisions(load_minutes(store.root / meeting["id"]) or "")
    except (OSError, UnicodeDecodeError):
        return ""
    return _decisions_text(decisions)


def _decisions_text(decisions: list[str]) -> str:
    if not decisions:
        return ""
    said = " Últimas decisiones: " + "; ".join(decision.rstrip(" .") for decision in decisions[:RECAP_DECISIONS])
    if len(decisions) > RECAP_DECISIONS:
        said += f" y {len(decisions) - RECAP_DECISIONS} más"
    return said + "."


def place_recap(store: Storage, organization_id: str, project_id: str | None, label: str, today: date) -> str:
    """What an organization, or one of its projects, has pending, said before a meeting of it starts: its open
    tasks, how many are overdue, and its latest decisions, newest meeting first."""
    from .decisions import list_decisions  # decisions.py imports this module

    project = ANY if project_id is None else project_id  # the organization itself: all of its projects too
    pending = [task for task in list_tasks(store, organization_id=organization_id, project_id=project)
               if not task.done]
    if not pending:
        said = f"En {label} no hay tareas pendientes."
    else:
        said = f"En {label} hay {_count(len(pending), 'tarea pendiente', 'tareas pendientes')}"
        overdue = sum(task.is_overdue(today) for task in pending)
        if overdue:
            said += ", " + _count(overdue, "vencida", "vencidas")
        said += "."
    decisions = list_decisions(store, organization_id=organization_id, project_id=project)
    return said + _decisions_text([decision.text for decision in decisions])


_SHORT_WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def task_context(task: MeetingTask, tasks: list[MeetingTask], today: date) -> list[str]:
    """What Astro says about a task, worked out here from `tasks` (no AI): how soon it is due or how late,
    how much else its owner and its meeting have pending, and what is missing (an owner, a solution)."""
    if task.done:
        if task.completed_in_meeting:
            said = ["Se hizo en la reunión."]
        else:
            day = task.done_on or today
            said = [f"Terminada el {_SHORT_WEEKDAYS[day.weekday()]} {day:%d/%m}"
                    + (f"/{day:%Y}" if day.year != today.year else "") + "."]
        if not task.solution:
            said.append("Falta anotar cómo se resolvió.")
        return said
    days = (task.due_date - today).days
    if days < 0:
        when = "Venció ayer." if days == -1 else f"Venció hace {-days} días."
    elif days == 0:
        when = "Vence hoy."
    elif days == 1:
        when = "Vence mañana."
    else:
        when = f"Vence en {days} días."
    if task.due_estimated:
        when = when[:-1] + " (fecha estimada)."
    said = [when]
    others = [other for other in tasks
              if not other.done and (other.meeting_id, other.key) != (task.meeting_id, task.key)]
    if not task.owner:
        said.append("No tiene responsable: elige uno arriba.")
    else:
        mine = [other for other in others if person_key(other.owner) == person_key(task.owner)]
        late = sum(other.is_overdue(today) for other in mine)
        if mine:
            said.append(f"{task.owner} tiene {_count(len(mine), 'pendiente más', 'pendientes más')}"
                        + (f", {_count(late, 'vencida', 'vencidas')}" if late else "") + ".")
        else:
            said.append(f"Es la única pendiente de {task.owner}.")
    if not task.manual:
        meeting = sum(other.meeting_id == task.meeting_id and not other.manual for other in others)
        said.append(f"Su reunión dejó {_count(meeting, 'pendiente más', 'pendientes más')}." if meeting
                    else "Es lo único que su reunión dejó pendiente.")
    if task.state == "blocked" and not task.description:
        said.append("Está bloqueada: anota en la descripción qué la frena.")
    return said


NOTICE_OWNERS = 3  # Astro's bubble stays readable: the rest are counted


def owners_due(tasks: list[MeetingTask], today: date) -> str:
    """Whose tasks are due today or overdue, as "Luis tiene 1 para hoy y 2 vencidas; Ana, 1 vencida.".

    Most tasks first, then by name, at most NOTICE_OWNERS of them ("y 2 personas más"); a task without an
    owner last. Owners are matched like people (case, accents, spacing). Empty when nothing is due.
    """
    counts: dict[str, list] = {}  # owner key: [name as first written, due today, overdue]
    for task in tasks:
        due, late = not task.done and task.due_date == today, task.is_overdue(today)
        if due or late:
            entry = counts.setdefault(person_key(task.owner), [task.owner or "Sin responsable", 0, 0])
            entry[1] += due
            entry[2] += late
    ranked = sorted(counts.items(), key=lambda item: (-(item[1][1] + item[1][2]), item[0] == "", item[0]))
    parts = []
    for index, (_key, (name, due, late)) in enumerate(ranked[:NOTICE_OWNERS]):
        said = " y ".join(part for part in (f"{due} para hoy" if due else "",
                                             _count(late, "vencida", "vencidas") if late else "") if part)
        parts.append(f"{name} tiene {said}" if index == 0 else f"{name}, {said}")
    if len(ranked) > NOTICE_OWNERS:
        parts.append("y " + _count(len(ranked) - NOTICE_OWNERS, "persona más", "personas más"))
    return "; ".join(parts) + "." if parts else ""


def _count(number: int, singular: str, plural: str) -> str:
    return f"{number} {singular if number == 1 else plural}"


def overdue_tasks(store: Storage, today: date) -> list[MeetingTask]:
    """Tasks not done whose due date is before today, newest meeting first."""
    return [task for task in list_tasks(store) if task.is_overdue(today)]
