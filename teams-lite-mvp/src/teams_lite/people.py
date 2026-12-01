"""People: the spellings the minutes use for one person ("luis", "Luis P.") gathered under one name.

Kept in data/people.json. Task owners show the person's name, while each task's done state stays
keyed by what the minutes said, so merging or separating people never changes which tasks are done.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path

from .ocr import load_participants
from .search import normalize
from .storage import Storage

PEOPLE_FILE = "people.json"


@dataclass(frozen=True)
class Person:
    name: str
    aliases: tuple[str, ...] = ()


def person_key(name: str) -> str:
    """Names match ignoring case, accents and spacing: "Luis  Perez" is "Luis Pérez"."""
    return " ".join(normalize(name).split())


def load_people(data_root: str | Path) -> list[Person]:
    """The saved people; a missing or damaged file means none."""
    try:
        raw = json.loads((Path(data_root) / PEOPLE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    people = []
    for item in raw.get("people", []) if isinstance(raw, dict) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            aliases = tuple(alias for alias in item.get("aliases", []) if isinstance(alias, str) and alias.strip())
            people.append(Person(item["name"].strip(), aliases))
    return people


def save_people(data_root: str | Path, people: list[Person]) -> None:
    path = Path(data_root) / PEOPLE_FILE
    partial = path.with_name(f".{PEOPLE_FILE}.part")
    data = {"people": [{"name": person.name, "aliases": list(person.aliases)} for person in people]}
    partial.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(partial, path)


def people_lookup(people: list[Person]) -> dict[str, str]:
    """Every spelling's key, and each name's, to the person's name."""
    lookup: dict[str, str] = {}
    for person in people:
        for spelling in (person.name, *person.aliases):
            lookup.setdefault(person_key(spelling), person.name)
    return lookup


def canonical_owner(owner: str, people: list[Person]) -> str:
    """The person's name for a spelling, or the spelling itself when it belongs to nobody."""
    return people_lookup(people).get(person_key(owner), owner)


def merge_people(people: list[Person], name: str, spellings: list[str]) -> list[Person]:
    """Gather these spellings under `name`, taking them away from whoever had them before."""
    name_key = person_key(name)
    moving = {person_key(spelling) for spelling in spellings} - {name_key}
    result: list[Person] = []
    target: Person | None = None
    for person in people:
        kept = tuple(alias for alias in person.aliases if person_key(alias) not in moving)
        if person_key(person.name) == name_key:
            target = Person(person.name, kept)  # the existing spelling of the name stays
            result.append(target)
        else:
            result.append(Person(person.name, kept))
    if target is None:
        target = Person(name.strip())
        result.append(target)
    aliases = list(target.aliases)
    seen = {person_key(alias) for alias in aliases} | {name_key}
    for spelling in spellings:
        key = person_key(spelling)
        if key and key not in seen:
            seen.add(key)
            aliases.append(spelling.strip())
    return [Person(person.name, tuple(aliases)) if person is target else person for person in result]


def remove_person(people: list[Person], name: str) -> list[Person]:
    """Separate a person again: their spellings show as written."""
    return [person for person in people if person_key(person.name) != person_key(name)]


def known_attendees(store: Storage) -> list[str]:
    """Everyone the OCR saw in any meeting, newest meeting first, each name once."""
    seen: dict[str, str] = {}
    for meeting in store.list_meetings():
        for name in load_participants(store.root / meeting["id"]):
            seen.setdefault(person_key(name), name)
    return list(seen.values())


def suggest_name(spellings: list[str], attendees: list[str]) -> str:
    """A full name for these spellings: an attendee with the same first name, else the fullest spelling."""
    firsts = {person_key(spelling).split()[0] for spelling in spellings if person_key(spelling)}
    matches = [name for name in attendees if person_key(name) and person_key(name).split()[0] in firsts]
    if matches:
        return max(matches, key=len)
    return max((spelling.strip() for spelling in spellings), key=len, default="")
