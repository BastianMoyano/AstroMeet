"""Daily backup of the meetings, without their audio, to a folder such as OneDrive; and restoring it.

The backup holds a consistent snapshot of the database and every file of the data folder except
audio, derived chat copies and downloaded updates: about the size of the minutes, transcripts,
tasks and screenshots. Restoring is only offered to an Zenith Meet without meetings (a new PC), so it
never overwrites anything; restored meetings have no audio, as after "Liberar espacio".
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3

from .storage import Storage

BACKUP_SETTINGS_FILE = "backup.json"  # this install's settings: never backed up nor restored
BACKUP_OWNER_FILE = "astromeet-backup.json"  # in the backup folder: which install it belongs to
DATABASE = "meetings.sqlite3"
_SKIPPED_DIRS = {".chat", ".updates"}  # derived copies for the AI, downloaded installers
_SKIPPED_SUFFIXES = {".wav", ".part", ".tmp", ".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm"}


class BackupError(RuntimeError):
    """The backup or the restore could not run; the message is shown to the user."""


@dataclass(frozen=True)
class BackupSettings:
    enabled: bool = True
    folder: str | None = None
    last_utc: str | None = None
    install_id: str | None = None  # this install; a backup folder is never shared between installs


@dataclass(frozen=True)
class BackupResult:
    copied: int
    files: int


def default_backup_folder(env: Mapping[str, str] = os.environ) -> Path | None:
    """AstroMeet\\Respaldo in the work OneDrive, else the personal one; None without OneDrive."""
    base = env.get("OneDriveCommercial") or env.get("OneDrive")
    return Path(base) / "AstroMeet" / "Respaldo" if base else None


def load_backup_settings(data_root: str | Path, env: Mapping[str, str] = os.environ) -> BackupSettings:
    try:
        raw = json.loads((Path(data_root) / BACKUP_SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, dict):
        folder = default_backup_folder(env)
        return BackupSettings(True, str(folder) if folder else None, None)
    folder, last, install = raw.get("folder"), raw.get("last_utc"), raw.get("install_id")
    return BackupSettings(
        raw.get("enabled") if isinstance(raw.get("enabled"), bool) else True,
        folder if isinstance(folder, str) and folder.strip() else None,
        last if isinstance(last, str) else None,
        install if isinstance(install, str) and install else None,
    )


def save_backup_settings(data_root: str | Path, settings: BackupSettings) -> None:
    path = Path(data_root) / BACKUP_SETTINGS_FILE
    partial = path.with_name(f".{BACKUP_SETTINGS_FILE}.part")
    partial.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(partial, path)


def backup_due(settings: BackupSettings, now: datetime) -> bool:
    """Once per local day, when it is on and has a folder."""
    if not settings.enabled or not settings.folder:
        return False
    if not settings.last_utc:
        return True
    try:
        last = datetime.fromisoformat(settings.last_utc)
    except ValueError:
        return True
    return last.astimezone().date() < now.astimezone().date()


def _apart(data_root: Path, folder: Path) -> None:
    data_root, folder = data_root.resolve(), folder.resolve()
    if folder == data_root or folder.is_relative_to(data_root) or data_root.is_relative_to(folder):
        raise BackupError("La carpeta del respaldo no puede estar dentro de los datos de Zenith Meet, ni contenerlos.")


def _backed_up(relative: Path) -> bool:
    if relative.parts and relative.parts[0] in _SKIPPED_DIRS:
        return False
    name = relative.name.lower()
    if relative.as_posix() in (DATABASE, BACKUP_SETTINGS_FILE, BACKUP_OWNER_FILE):
        return False
    return not any(name.endswith(suffix) for suffix in _SKIPPED_SUFFIXES)


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        shutil.copy2(source, partial)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def _meeting_count(database: Path) -> int:
    with closing(sqlite3.connect(database)) as db:
        return db.execute("SELECT COUNT(*) FROM meetings").fetchone()[0]


def _owner(folder: Path) -> str | None:
    try:
        owner = json.loads((folder / BACKUP_OWNER_FILE).read_text(encoding="utf-8")).get("install_id")
    except (OSError, ValueError, AttributeError):
        return None
    return owner if isinstance(owner, str) and owner else None


def _claim(folder: Path, install_id: str | None) -> None:
    if install_id:
        (folder / BACKUP_OWNER_FILE).write_text(json.dumps({"install_id": install_id}), encoding="utf-8")


def _check_not_replacing(data_root: Path, folder: Path, install_id: str | None) -> None:
    """Never let this install replace a backup with meetings that is not its own, nor with an empty database."""
    if not (folder / DATABASE).is_file() or not _meeting_count(folder / DATABASE):
        return
    if not _meeting_count(data_root / DATABASE):
        raise BackupError("Este Zenith Meet todavía no tiene reuniones y esa carpeta tiene un respaldo: "
                          "restáuralo primero, o elige otra carpeta.")
    owner = _owner(folder)
    if install_id and owner and owner != install_id:
        raise BackupError("Esa carpeta tiene el respaldo de otro Zenith Meet; elige otra carpeta para no reemplazarlo.")


def run_backup(data_root: str | Path, folder: str | Path, *, install_id: str | None = None) -> BackupResult:
    """Copy what changed since the last backup, and a fresh snapshot of the database.

    The folder then belongs to `install_id`: another install with meetings, or any install
    without meetings yet, is refused instead of replacing it.
    """
    data_root, folder = Path(data_root), Path(folder)
    _apart(data_root, folder)
    try:
        _check_not_replacing(data_root, folder, install_id)
        folder.mkdir(parents=True, exist_ok=True)
        snapshot = folder / (DATABASE + ".part")
        # closing(): a sqlite3 "with" only commits; Windows keeps an open file locked.
        with closing(sqlite3.connect(data_root / DATABASE)) as source, closing(sqlite3.connect(snapshot)) as copy:
            source.backup(copy)  # consistent even while Zenith Meet writes to it
        os.replace(snapshot, folder / DATABASE)
        copied, files = 1, 1
        for path in sorted(data_root.rglob("*")):
            relative = path.relative_to(data_root)
            if not path.is_file() or not _backed_up(relative):
                continue
            files += 1
            destination = folder / relative
            stat = path.stat()
            if destination.is_file():
                existing = destination.stat()
                if existing.st_size == stat.st_size and int(existing.st_mtime) == int(stat.st_mtime):
                    continue
            _copy(path, destination)
            copied += 1
        _claim(folder, install_id)
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(f"No se pudo respaldar: {exc}") from exc
    return BackupResult(copied, files)


def restore_backup(folder: str | Path, data_root: str | Path, *, install_id: str | None = None) -> int:
    """Bring a backup into an Zenith Meet without meetings; returns how many meetings came back.

    This install's own settings (backup.json) are kept, and the folder becomes its backup.
    """
    folder, data_root = Path(folder), Path(data_root)
    if not (folder / DATABASE).is_file():
        raise BackupError("Esa carpeta no tiene un respaldo de Zenith Meet.")
    _apart(data_root, folder)
    store = Storage(data_root)
    if store.list_meetings() or store.list_organizations():
        raise BackupError("Solo se restaura en un Zenith Meet sin reuniones ni organizaciones, para no reemplazar nada.")
    try:
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            if path.is_file() and relative.as_posix() != DATABASE and _backed_up(relative):
                _copy(path, data_root / relative)
        _copy(folder / DATABASE, data_root / DATABASE)
        with closing(sqlite3.connect(data_root / DATABASE)) as db, db:
            # The audio stayed on the old PC: like after "Liberar espacio", only the transcript remains.
            # Paths are absolute: one pointing at the old data folder must not reach into it.
            root = data_root.resolve()
            for segment_id, path in db.execute("SELECT id, path FROM segments WHERE status != 'released'").fetchall():
                audio = Path(path)
                if not (audio.is_file() and audio.resolve().is_relative_to(root)):
                    db.execute("UPDATE segments SET status='released' WHERE id=?", (segment_id,))
            db.execute("UPDATE meetings SET status='interrupted', ended_utc=COALESCE(ended_utc, started_utc) "
                       "WHERE status='recording'")
            restored = db.execute("SELECT COUNT(*) FROM meetings").fetchone()[0]
        _claim(folder, install_id)
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(f"No se pudo restaurar: {exc}") from exc
    return restored


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()
