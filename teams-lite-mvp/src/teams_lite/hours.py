"""Time spent in meetings, by organization and project, for a week, a month or everything."""
from __future__ import annotations

import calendar
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import io

from .storage import Storage
from .tasks import meeting_day

VAULT_NAME = "Cofre de reuniones"
NO_PROJECT_NAME = "Sin proyecto"
PERIODS = (("semana", "Esta semana"), ("mes", "Este mes"), ("mes_anterior", "Mes anterior"), ("todo", "Todo"))


@dataclass(frozen=True)
class PlaceHours:
    organization: str
    project: str  # "" for the Cofre, which has no projects
    meetings: int
    seconds: float


def period_range(period: str, today: date) -> tuple[date | None, date | None]:
    """First and last local day of the period that contains `today`; (None, None) for everything."""
    if period == "semana":
        monday = today - timedelta(days=today.weekday())
        return monday, monday + timedelta(days=6)
    if period == "mes":
        return today.replace(day=1), today.replace(day=calendar.monthrange(today.year, today.month)[1])
    if period == "mes_anterior":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    return None, None


def _seconds(meeting: dict) -> float:
    """A finished meeting's length; one still recording does not count yet."""
    if not meeting["ended_utc"]:
        return 0.0
    try:
        started = datetime.fromisoformat(str(meeting["started_utc"]))
        ended = datetime.fromisoformat(str(meeting["ended_utc"]))
    except ValueError:
        return 0.0
    return max(0.0, (ended - started).total_seconds())


def hours_by_place(store: Storage, start: date | None, end: date | None) -> list[PlaceHours]:
    """Finished meetings that started between `start` and `end` (local days), most time first."""
    organizations = {row["id"]: row["name"] for row in store.list_organizations()}
    projects = {row["id"]: row["name"] for organization in organizations for row in store.list_projects(organization)}
    totals: dict[tuple[str, str], list[float]] = {}
    for meeting in store.list_meetings():
        seconds = _seconds(meeting)
        if not seconds:
            continue
        day = meeting_day(meeting["started_utc"])
        if (start and day < start) or (end and day > end):
            continue
        if meeting["organization_id"] in organizations:
            place = (organizations[meeting["organization_id"]], projects.get(meeting["project_id"], NO_PROJECT_NAME))
        else:
            place = (VAULT_NAME, "")
        count_and_seconds = totals.setdefault(place, [0, 0.0])
        count_and_seconds[0] += 1
        count_and_seconds[1] += seconds
    rows = [PlaceHours(organization, project, int(count), seconds)
            for (organization, project), (count, seconds) in totals.items()]
    return sorted(rows, key=lambda row: (-row.seconds, row.organization.casefold(), row.project.casefold()))


def format_duration(seconds: float) -> str:
    """ "1 h 30 min", or "45 min" under an hour."""
    minutes = int(seconds // 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _clock(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def _decimal_hours(seconds: float) -> str:
    return f"{seconds / 3600:.2f}".replace(".", ",")  # Excel in Spanish reads a comma as the decimal mark


def hours_csv(rows: list[PlaceHours]) -> str:
    """The rows and a total as CSV for Excel in Spanish: ";" between columns (save it with a UTF-8 BOM)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(["Organización", "Proyecto", "Reuniones", "Horas", "Duración"])
    for row in rows:
        writer.writerow([row.organization, row.project, row.meetings, _decimal_hours(row.seconds), _clock(row.seconds)])
    total = sum(row.seconds for row in rows)
    writer.writerow(["Total", "", sum(row.meetings for row in rows), _decimal_hours(total), _clock(total)])
    return out.getvalue()
