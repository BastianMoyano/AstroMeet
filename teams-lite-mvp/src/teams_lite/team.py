"""Team tasks: colleagues who also use Zenith Meet see and mark the tasks they own, through a shared folder.

Each install writes only its own file, `<folder>/astromeet-equipo/<member id>.json`, and reads everyone
else's. A file holds the person's name, the tasks of the organizations they share and the changes they made
to colleagues' tasks. The owner's Zenith Meet applies those changes to its own tasks; the latest change wins.

Only a task's owner can change it, and only its column and solution: a change counts when the file it comes
from belongs to the person the task names, matched like people are (`person_key`).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .people import load_people, people_lookup, person_key
from .storage import Storage
from .tasks import BOARD_STATES, MeetingTask, list_tasks, set_solution, set_state

TEAM_FILE = "team.json"  # in the data folder: this install's team settings
TEAM_DIR = "astromeet-equipo"  # inside the shared folder: one file per member
VERSION = 1
TEAM_MEETING = "equipo:"  # a team task's meeting_id starts with it, so it never names a local meeting
WRITE_ATTEMPTS = 3  # OneDrive may hold the file for a moment while it uploads it
RETRY_SECONDS = 0.2


@dataclass
class TeamSettings:
    folder: str = ""  # the shared, synced folder; empty means no team
    organizations: list[str] = field(default_factory=list)  # ids of the organizations whose tasks are shared
    member_id: str = ""  # names this install's file in the shared folder
    changes: dict[str, dict] = field(default_factory=dict)  # task id -> {"state", "solution", "at"}: mine
    applied: dict[str, dict] = field(default_factory=dict)  # task id -> the colleague's change applied last
    # task id -> {"state", "solution", "at"}: each shared task as this install last saw it, and since when. Kept
    # here, not read back from the shared folder, which may be missing, half synced or not downloaded yet.
    published: dict[str, dict] = field(default_factory=dict)


def load_team_settings(data_root: str | Path) -> TeamSettings:
    """This install's team settings; a missing or damaged file starts over, with a new member id saved."""
    try:
        data = json.loads((Path(data_root) / TEAM_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("member_id"), str) or not data["member_id"]:
        settings = TeamSettings(member_id=uuid.uuid4().hex)
        save_team_settings(data_root, settings)
        return settings
    organizations = data.get("organizations")
    return TeamSettings(
        folder=shared_folder(data["folder"]) if isinstance(data.get("folder"), str) else "",
        organizations=[item for item in organizations if isinstance(item, str)]
        if isinstance(organizations, list) else [],
        member_id=data["member_id"],
        changes=_changes(data.get("changes")),
        applied=_changes(data.get("applied")),
        published=_changes(data.get("published")),
    )


def save_team_settings(data_root: str | Path, settings: TeamSettings) -> None:
    data = {"folder": settings.folder, "organizations": settings.organizations, "member_id": settings.member_id,
            "changes": settings.changes, "applied": settings.applied, "published": settings.published}
    _write_json(Path(data_root) / TEAM_FILE, data)


def _temporary(path: Path) -> Path:
    return path.with_name(path.name + ".tmp")


def _write_json(path: Path, data: dict) -> None:
    """Replace a file atomically, so a reader or a sync never sees half of it.

    A file held by OneDrive while it uploads is retried; if it stays held, the error is raised and the
    temporary file is removed, so no copy of the tasks is left behind in the shared folder.
    """
    temporary = _temporary(path)
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for attempt in range(WRITE_ATTEMPTS):
            try:
                os.replace(temporary, path)
                return
            except PermissionError:
                if attempt == WRITE_ATTEMPTS - 1:
                    raise
                time.sleep(RETRY_SECONDS)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _moment(value) -> datetime | None:
    """An ISO time with its zone that can be shown in local time; anything else is unreadable."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
        if moment is None or moment.tzinfo is None:
            return None
        moment.astimezone()  # e.g. year 1 at +14:00 has no local time
    except (ValueError, OverflowError, OSError):
        return None
    return moment


def _stamp(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


def _change(raw) -> dict | None:
    if not (isinstance(raw, dict) and raw.get("state") in BOARD_STATES and isinstance(raw.get("solution"), str)
            and _moment(raw.get("at"))):
        return None
    return {"state": raw["state"], "solution": raw["solution"], "at": raw["at"]}


def _changes(raw) -> dict[str, dict]:
    if not isinstance(raw, dict):
        return {}
    return {key: change for key, value in raw.items()
            if isinstance(key, str) and (change := _change(value)) is not None}


def shared_folder(folder: str) -> str:
    """The folder the team shares. A pick of its `astromeet-equipo` folder, or of one inside it, means the folder
    above: whoever opens one level too far still meets the team instead of nesting another `astromeet-equipo`."""
    parts = Path(folder).parts
    for index, part in enumerate(parts):
        if index and part.casefold() == TEAM_DIR:
            return str(Path(*parts[:index]))
    return folder


def _has_colleagues(folder: Path, member_id: str) -> bool:
    """Whether `folder` holds the team: someone else's file in its `astromeet-equipo`."""
    try:
        return any(path.stem != member_id for path in (folder / TEAM_DIR).glob("*.json"))
    except OSError:
        return False


def find_shared_folder(folder: str, member_id: str) -> str:
    """The folder the team shares, looked for one level around the pick when the team is not in it.

    A colleague who picks the synced root above the shared folder, or a folder inside it, still meets the team:
    the pick itself wins when someone else's file is there; otherwise the folder above it, then the only folder
    below it, where someone else's file is. With no colleague's file near it, the pick is kept as chosen.
    """
    picked = shared_folder(folder)
    if not picked:
        return picked
    base = Path(picked)
    if _has_colleagues(base, member_id):
        return picked
    if base.parent != base and _has_colleagues(base.parent, member_id):
        return str(base.parent)
    try:
        below = [child for child in base.iterdir()
                 if child.is_dir() and child.name.casefold() != TEAM_DIR and _has_colleagues(child, member_id)]
    except OSError:
        below = []
    return str(below[0]) if len(below) == 1 else picked


def _team_folder(settings: TeamSettings) -> Path | None:
    """The shared folder's member files; None when no folder was chosen or it is not there."""
    folder = shared_folder(settings.folder)
    if not folder or not Path(folder).is_dir():
        return None
    return Path(folder) / TEAM_DIR


def watched_paths(settings: TeamSettings) -> list[Path]:
    """What to watch for a colleague's change: the team files' folder (a file added, renamed or removed) and each
    colleague's file (rewritten in place). This install's own file is left out: it writes that one itself."""
    folder = _team_folder(settings)
    if folder is None or not folder.is_dir():
        return []
    return [folder, *(path for path in sorted(folder.glob("*.json")) if path.stem != settings.member_id)]


def _own_file(settings: TeamSettings) -> Path | None:
    folder = _team_folder(settings)
    return folder / f"{settings.member_id}.json" if folder else None


def task_id(member_id: str, task: MeetingTask) -> str:
    return f"{member_id}/{task.meeting_id}/{task.key}"


def _snapshots(store: Storage, settings: TeamSettings, now: datetime) -> list[dict]:
    """The shared organizations' tasks, each with when it last changed, as this install sees them now.

    A task keeps that time until its column or solution change. When they changed because a colleague's change
    was applied, it is the time of the colleague's change, so a newer one they made meanwhile still wins;
    otherwise it is when this install first saw the change (`now`, checked every minute while Zenith Meet is
    open). `settings.published` keeps the result.
    """
    names = {organization["id"]: organization["name"] for organization in store.list_organizations()}
    tasks, published = [], {}
    for organization in settings.organizations:
        if organization not in names:
            continue  # deleted since it was shared
        projects = {project["id"]: project["name"] for project in store.list_projects(organization)}
        meeting_projects = {meeting["id"]: meeting.get("project_id")
                            for meeting in store.list_meetings(organization_id=organization)}
        for task in list_tasks(store, organization_id=organization):
            project = task.project_id if task.manual else meeting_projects.get(task.meeting_id)
            place = names[organization] + (f" › {projects[project]}" if project in projects else "")
            identity = task_id(settings.member_id, task)
            current = (task.column, task.solution)
            before = settings.published.get(identity)
            applied = settings.applied.get(identity)
            if before and (before["state"], before["solution"]) == current:
                changed = before["at"]
            elif applied and (applied["state"], applied["solution"]) == current \
                    and (before is None or _moment(applied["at"]) > _moment(before["at"])):
                changed = applied["at"]  # just applied; once the owner moved it since, his own move counts
            else:
                changed = _stamp(now)
            published[identity] = {"state": task.column, "solution": task.solution, "at": changed}
            tasks.append({"id": identity, "text": task.text, "owner": task.owner, "due": task.due_date.isoformat(),
                          "due_estimated": task.due_estimated, "priority": task.priority, "state": task.column,
                          "solution": task.solution, "description": task.description, "meeting": task.title,
                          "meeting_day": task.meeting_day.isoformat() if task.meeting_day else "",
                          "place": place, "changed": changed})
    if published != settings.published:
        settings.published = published
        save_team_settings(store.root, settings)
    return tasks


def publish(store: Storage, settings: TeamSettings, name: str, now: datetime) -> Path | None:
    """Write this install's file: its name, the shared organizations' tasks and its changes to colleagues' ones.

    Returns the file; None when no folder was chosen, or when it is not there right now (not synced): then
    only what changed is noted, with its time, for the next time it is.
    """
    if not settings.folder:
        return None
    tasks = _snapshots(store, settings, now)
    folder = _team_folder(settings)
    if folder is None:
        return None
    folder.mkdir(exist_ok=True)
    path = folder / f"{settings.member_id}.json"
    data = {"version": VERSION, "member": settings.member_id, "name": name, "updated": _stamp(now),
            "tasks": tasks, "changes": settings.changes}
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        old = None
    if isinstance(old, dict) and {**old, "updated": data["updated"]} == data:
        return path  # nothing new: the sync has nothing to upload
    _write_json(path, data)
    return path


def _read_task(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    texts = ("id", "text", "owner", "due", "priority", "solution", "description", "meeting", "meeting_day", "place")
    if not all(isinstance(raw.get(name), str) for name in texts) or raw["id"].count("/") < 2:
        return None
    if raw.get("state") not in BOARD_STATES or not _moment(raw.get("changed")):
        return None
    try:
        date.fromisoformat(raw["due"])
    except ValueError:
        return None
    return raw


def _read_member(path: Path) -> dict | None:
    """One member's file; None when it is unreadable, half synced, damaged or from another version."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not (isinstance(data, dict) and data.get("version") == VERSION and isinstance(data.get("member"), str)
            and isinstance(data.get("name"), str) and isinstance(data.get("tasks"), list)):
        return None
    tasks = [task for raw in data["tasks"] if (task := _read_task(raw)) is not None]
    return {"member": data["member"], "name": data["name"], "tasks": tasks, "changes": _changes(data.get("changes")),
            "updated": data.get("updated") if _moment(data.get("updated")) else ""}


def read_members(settings: TeamSettings) -> list[dict]:
    """Everyone else's files in the shared folder, by name; this install's own file is never one of them.

    A member with two files, such as an OneDrive conflict copy (`<id>-PC.json`), counts once: the newest.
    """
    folder = _team_folder(settings)
    if folder is None or not folder.is_dir():
        return []
    members: dict[str, dict] = {}
    for path in sorted(folder.glob("*.json")):
        member = _read_member(path)
        if not member or settings.member_id in (member["member"], path.stem):
            continue
        known = members.get(member["member"])
        if known is None or _newer(member["updated"], known["updated"]):
            members[member["member"]] = member
    return sorted(members.values(), key=lambda member: person_key(member["name"]))


def _newer(stamp: str, than: str) -> bool:
    moment, other = _moment(stamp), _moment(than)
    return moment is not None and (other is None or moment > other)


def _latest(snapshots: list[dict]) -> dict:
    return max(snapshots, key=lambda snapshot: _moment(snapshot["at"]))


def _local_day(stamp: str) -> date:
    return _moment(stamp).astimezone().date()


def team_tasks(members: list[dict], settings: TeamSettings, name: str) -> list[MeetingTask]:
    """Colleagues' shared tasks whose owner is `name`, as they are after the latest change; none without a name.

    The changes that count are the owner's, this install's and those of other files with the same name (the
    same person on another PC).
    """
    me = person_key(name)
    if not me:
        return []
    mine = [member for member in members if person_key(member["name"]) == me]
    result = []
    for member in members:
        for task in member["tasks"]:
            if person_key(task["owner"]) != me:
                continue
            snapshots = [{"state": task["state"], "solution": task["solution"], "at": task["changed"]}]
            snapshots += [other["changes"][task["id"]] for other in mine if task["id"] in other["changes"]]
            if task["id"] in settings.changes:
                snapshots.append(settings.changes[task["id"]])
            latest = _latest(snapshots)
            done = latest["state"] == "done"
            _owner, meeting, key = task["id"].split("/", 2)
            try:
                day = date.fromisoformat(task["meeting_day"])
            except ValueError:
                day = None
            result.append(MeetingTask(
                f"{TEAM_MEETING}{member['member']}/{meeting}", task["meeting"], task["text"], task["owner"], "",
                key, done, date.fromisoformat(task["due"]), bool(task.get("due_estimated")), owner_said=task["owner"],
                meeting_day=day, state="pending" if done else latest["state"], solution=latest["solution"],
                priority=task["priority"] if task["priority"] in ("high", "normal", "low") else "normal",
                description=task["description"], done_on=_local_day(latest["at"]) if done else None,
                team_id=task["id"], team_from=member["name"], team_place=task["place"]))
    return result


def record_change(data_root: str | Path, settings: TeamSettings, task: MeetingTask, *, state: str, solution: str,
                  now: datetime) -> None:
    """Keep this person's change to a colleague's task; it reaches the owner when this install publishes."""
    if state not in BOARD_STATES:
        raise ValueError(f"Unknown board column: {state}")
    settings.changes[task.team_id] = {"state": state, "solution": solution.strip(), "at": _stamp(now)}
    save_team_settings(data_root, settings)


def apply_changes(store: Storage, settings: TeamSettings, members: list[dict]) -> list[tuple[str, str, str]]:
    """Apply colleagues' changes to this install's shared tasks: each change once, and only when it is newer
    than what was published. Returns (who, task, column) for each task changed."""
    lookup = people_lookup(load_people(store.root))
    published = settings.published
    result = []
    for organization in settings.organizations:
        for task in list_tasks(store, organization_id=organization):
            identity = task_id(settings.member_id, task)
            owner = person_key(task.owner)
            candidates = [(member["name"], member["changes"][identity]) for member in members
                          if identity in member["changes"]
                          and person_key(lookup.get(person_key(member["name"]), member["name"])) == owner]
            if not candidates:
                continue
            who, change = max(candidates, key=lambda candidate: _moment(candidate[1]["at"]))
            moment = _moment(change["at"])
            newer_than = [settings.applied.get(identity, {}).get("at"), published.get(identity, {}).get("at")]
            if any(stamp and _moment(stamp) and moment <= _moment(stamp) for stamp in newer_than):
                continue
            meeting_dir = store.root / task.meeting_id
            set_state(meeting_dir, task.key, change["state"], on=_local_day(change["at"]))
            set_solution(meeting_dir, task.key, change["solution"])
            settings.applied[identity] = dict(change)
            result.append((who, task.text, change["state"]))
    if result:
        save_team_settings(store.root, settings)
    return result


def leave(data_root: str | Path, settings: TeamSettings) -> None:
    """Stop sharing: remove this install's file (never anyone else's) and forget the folder."""
    path = _own_file(settings)
    if path is not None:
        path.unlink(missing_ok=True)
        _temporary(path).unlink(missing_ok=True)  # left by a write OneDrive kept locked
    settings.folder = ""
    save_team_settings(data_root, settings)


def sync(store: Storage, settings: TeamSettings, name: str, now: datetime) -> tuple[list[dict], list]:
    """Publish, apply colleagues' changes, and publish again what was applied. Returns (members, applied).

    Raises OSError when the chosen folder is not there or cannot be written; what changed is still noted.
    """
    if not settings.folder:
        return [], []
    found = find_shared_folder(settings.folder, settings.member_id)
    if found != settings.folder:  # picked one level off: from now on, the folder where the team is
        settings.folder = found
        save_team_settings(store.root, settings)
    if publish(store, settings, name, now) is None:
        raise FileNotFoundError(f"No se encuentra la carpeta del equipo: {settings.folder}")
    members = read_members(settings)
    applied = apply_changes(store, settings, members)
    if applied:
        publish(store, settings, name, now)
    return members, applied
