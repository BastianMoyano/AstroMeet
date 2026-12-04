"""Follow-up meetings: earlier meetings with the same title, found across every organization and the Cofre."""
from __future__ import annotations

import re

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
    return organization_id, project_id, place_label(store, organization_id, project_id)


def place_label(store: Storage, organization_id: str, project_id: str | None) -> str:
    """ "Zenith › CRM", or "Zenith" for the organization itself."""
    names = [next((row["name"] for row in store.list_organizations() if row["id"] == organization_id), "")]
    if project_id:
        names.append(next((row["name"] for row in store.list_projects(organization_id) if row["id"] == project_id), ""))
    return " › ".join(name for name in names if name)


def _words(text: str) -> str:
    """Normalized words between spaces, so a name is found only as whole words: " calidad de agua "."""
    return " " + " ".join(re.findall(r"\w+", normalize(text))) + " "


def guess_placement(store: Storage, title: str, *, exclude: str | None = None) -> tuple[str, str | None, str] | None:
    """Where a meeting with this title most likely belongs: (organization, project, "Cermaq › Agua") or None.

    The newest earlier meeting with the same title filed somewhere decides first. Otherwise the title is read
    for names, as whole words ignoring case and accents: a project named in it, better along with its
    organization, or else an organization alone. Two places that fit equally well are no guess.
    """
    filed = previous_filing(store, title, exclude=exclude)
    if filed is not None:
        return filed
    said = _words(title)
    if not said.strip():
        return None
    candidates = []  # ((score, length of the name found), organization, project)
    for organization in store.list_organizations():
        name = _words(organization["name"])
        named = bool(name.strip()) and name in said
        if named:
            candidates.append(((1, 0), organization["id"], None))
        for project in store.list_projects(organization["id"]):
            words = _words(project["name"])
            if words.strip() and words in said:
                candidates.append(((2 + named, len(words)), organization["id"], project["id"]))
    if not candidates:
        return None
    best = max(key for key, _organization, _project in candidates)
    top = [(organization, project) for key, organization, project in candidates if key == best]
    if len(top) > 1:
        return None
    organization_id, project_id = top[0]
    return organization_id, project_id, place_label(store, organization_id, project_id)
