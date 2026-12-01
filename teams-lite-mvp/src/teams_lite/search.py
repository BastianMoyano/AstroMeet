"""Find meetings by what was said or written: their title, transcript and minutes.

A plain scan of each meeting's files, cached by modification time. A local library holds at most a few
hundred meetings, and a scan has no index to keep in sync with transcripts and minutes rewritten later.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .minutes import MINUTES_FILE, load_minutes
from .storage import Storage

LINES_PER_MEETING = 3
MAX_MEETINGS = 100
_MARKDOWN_PREFIX = re.compile(r"^(?:#{1,6}\s+|>\s*|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)")
_TABLE_RULE = re.compile(r"^\|?[\s:|-]+\|?$")


def normalize(text: str) -> str:
    """Casefolded text without accents, so "Reunión" and "reunion" compare equal."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


@dataclass(frozen=True)
class SearchHit:
    meeting_id: str
    title: str
    organization_id: str | None
    project_id: str | None
    source: str  # "transcript", "minutes" or "title"
    text: str
    seconds: float | None = None
    speaker: str = ""


@dataclass(frozen=True)
class _Line:
    source: str
    text: str
    seconds: float | None
    speaker: str
    normalized: str


def _minutes_line(raw: str) -> str:
    """A minutes line as plain text: no heading, list or quote marker, table cells joined."""
    line = raw.strip()
    if line.startswith("|"):
        if _TABLE_RULE.match(line):
            return ""
        line = " · ".join(cell.strip() for cell in line.strip("|").split("|") if cell.strip())
    line = _MARKDOWN_PREFIX.sub("", line)
    return line.replace("**", "").replace("__", "").strip()


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


class MeetingSearch:
    """Searches every meeting of a store, re-reading a meeting's files only when they change."""

    def __init__(self, store: Storage):
        self.store = store
        self._cache: dict[str, tuple[tuple, list[_Line]]] = {}

    def search(self, query: str, *, limit: int = MAX_MEETINGS) -> list[SearchHit]:
        """Meetings where every word of the query appears, newest first, with their best lines."""
        terms = normalize(query).split()
        if not terms or max(len(term) for term in terms) < 2:
            return []
        hits: list[SearchHit] = []
        found = 0
        for meeting in self.store.list_meetings():
            lines = self._lines(meeting["id"])
            title = str(meeting["title"])
            searchable = "\n".join([normalize(title), *(line.normalized for line in lines)])
            if not all(term in searchable for term in terms):
                continue
            scored = [(sum(term in line.normalized for term in terms), index, line)
                      for index, line in enumerate(lines)]
            best = sorted((entry for entry in scored if entry[0]), key=lambda entry: (-entry[0], entry[1]))
            matches = [(line.source, line.text, line.seconds, line.speaker)
                       for _, _, line in best[:LINES_PER_MEETING]] or [("title", title, None, "")]
            for source, text, seconds, speaker in matches:
                hits.append(SearchHit(meeting["id"], title, meeting["organization_id"], meeting["project_id"],
                                      source, text, seconds, speaker))
            found += 1
            if found >= limit:
                break
        return hits

    def _lines(self, meeting_id: str) -> list[_Line]:
        folder = self.store.root / meeting_id
        paths = (folder / "transcript.json", folder / "transcript.txt", folder / MINUTES_FILE)
        stamps = tuple(_stamp(path) for path in paths)
        cached = self._cache.get(meeting_id)
        if cached is not None and cached[0] == stamps:
            return cached[1]
        lines = self._read_transcript(folder) if stamps[0] or stamps[1] else []
        if stamps[2]:
            try:
                minutes = load_minutes(folder) or ""
            except (OSError, UnicodeDecodeError):
                minutes = ""
            for raw in minutes.splitlines():
                text = _minutes_line(raw)
                if text:
                    lines.append(_Line("minutes", text, None, "", normalize(text)))
        self._cache[meeting_id] = (stamps, lines)
        return lines

    @staticmethod
    def _read_transcript(folder: Path) -> list[_Line]:
        from .app import load_transcript_turns  # late: app imports the library, which imports this module
        try:
            turns = load_transcript_turns(folder)
        except (OSError, UnicodeDecodeError, ValueError):
            return []
        return [_Line("transcript", turn["text"].strip(), turn["start"], turn["speaker"], normalize(turn["text"]))
                for turn in turns if turn["text"].strip()]
