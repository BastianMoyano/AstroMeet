"""Follow-up meetings: earlier meetings with the same title, found across every organization and the Cofre."""
from __future__ import annotations

from .search import normalize
from .storage import Storage


def same_title(title: str) -> str:
    """Titles match ignoring case, accents and spacing: "Daily  zenith" is "Daily Zenith"."""
    return " ".join(normalize(title).split())


def earlier_meetings(store: Storage, title: str, *, exclude: str | None = None) -> list[dict]:
    """Meetings with this title, newest first, without `exclude` (the recording in progress)."""
    wanted = same_title(title)
    if not wanted:
        return []
    return [meeting for meeting in store.list_meetings()
            if meeting["id"] != exclude and same_title(str(meeting["title"])) == wanted]


def previous_filing(store: Storage, title: str, *, exclude: str | None = None) -> tuple[str, str | None, str] | None:
    """(organization, project, "Zenith › CRM") of the newest earlier meeting with this title filed somewhere.

    Earlier ones left in the Cofre do not count: they are quick captures nobody filed yet.
    """
    filed = next((meeting for meeting in earlier_meetings(store, title, exclude=exclude)
                  if meeting["organization_id"]), None)
    if filed is None:
        return None
    organization_id, project_id = filed["organization_id"], filed["project_id"]
    names = [next((row["name"] for row in store.list_organizations() if row["id"] == organization_id), "")]
    if project_id:
        names.append(next((row["name"] for row in store.list_projects(organization_id) if row["id"] == project_id), ""))
    return organization_id, project_id, " › ".join(name for name in names if name)
