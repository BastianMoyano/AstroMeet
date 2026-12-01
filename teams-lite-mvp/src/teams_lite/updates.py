"""Check GitHub Releases for a newer Teams Lite version, download it and install it in the background.

Checking is best effort: offline, rate-limited or unexpected answers simply mean "no update offered".
Downloading is strict: only an installer from this repository's releases whose SHA-256 matches the
digest GitHub publishes for it is ever kept, and only that file is run.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

RELEASES_API = "https://api.github.com/repos/BastianMoyano/Trans-lite-team/releases/latest"
DOWNLOAD_PREFIX = "https://github.com/BastianMoyano/Trans-lite-team/releases/download/"
INSTALLER_PREFIX = "TeamsLite-Setup-"
INSTALLING_FILE = "installing.json"
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1 << 20


class UpdateError(RuntimeError):
    """The update could not be downloaded or verified; the message is shown to the user."""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    page_url: str
    installer_url: str | None
    installer_sha256: str | None = None  # from the asset's "digest"; without it nothing is downloaded
    notes: str = ""  # the release notes, shown as "Novedades"


def parse_version(text: str) -> tuple[int, int, int] | None:
    """'v1.2.3' or '1.2.3' as numbers; pre-releases and other tags are not offered."""
    match = _VERSION.fullmatch(str(text).strip())
    return tuple(int(part) for part in match.groups()) if match else None


def fetch_latest_release(url: str = RELEASES_API, timeout: float = 5) -> dict:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "TeamsLite-update-check"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _digest(asset: dict) -> str | None:
    digest = str(asset.get("digest") or "")
    return digest.removeprefix("sha256:").lower() if digest.startswith("sha256:") else None


def check_for_update(current: str, fetch: Callable[[], dict] = fetch_latest_release) -> UpdateInfo | None:
    try:
        release = fetch()
        latest = parse_version(release.get("tag_name", ""))
        installed = parse_version(current)
        if latest is None or installed is None or latest <= installed:
            return None
        installer = next(
            (
                asset
                for asset in release.get("assets", [])
                if str(asset.get("name", "")).startswith(INSTALLER_PREFIX) and str(asset["name"]).endswith(".exe")
            ),
            None,
        )
        return UpdateInfo(
            ".".join(map(str, latest)),
            str(release.get("html_url", "")),
            installer.get("browser_download_url") if installer else None,
            _digest(installer) if installer else None,
            str(release.get("body") or ""),
        )
    except (OSError, http.client.HTTPException, ValueError, AttributeError, KeyError, TypeError):
        # HTTPException covers answers cut short (IncompleteRead), which are not OSError.
        return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def notes_path(folder: str | Path, version: str) -> Path:
    return Path(folder) / f"novedades-{version}.md"


def download_update(
    info: UpdateInfo,
    folder: str | Path,
    *,
    opener: Callable[..., object] = urllib.request.urlopen,
    progress: Callable[[int, int], None] | None = None,
    timeout: float = 30,
) -> Path:
    """Download the release's installer into `folder` and return it, once its SHA-256 matches.

    An installer already downloaded and verified is reused. A file that does not match is deleted.
    """
    url, expected = info.installer_url or "", (info.installer_sha256 or "").lower()
    if not url.startswith(DOWNLOAD_PREFIX) or "/../" in url:
        raise UpdateError("La actualización no viene del repositorio de AstroMeet; descárgala desde la página.")
    if not _SHA256.fullmatch(expected):
        raise UpdateError("GitHub no publicó la huella del instalador; descárgalo desde la página.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if info.notes:
        notes_path(folder, info.version).write_text(info.notes, encoding="utf-8")
    target = folder / f"{INSTALLER_PREFIX}{info.version}.exe"
    if target.is_file() and _sha256(target) == expected:
        return target
    partial = target.with_name(target.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "TeamsLite-update"})
    try:
        digest = hashlib.sha256()
        with opener(request, timeout=timeout) as response, partial.open("wb") as handle:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            for chunk in iter(lambda: response.read(_CHUNK), b""):
                handle.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if digest.hexdigest() != expected:
            raise UpdateError("El instalador descargado no coincide con el publicado; no se usará.")
        os.replace(partial, target)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise UpdateError(f"No se pudo descargar la actualización: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return target


def installer_command(installer: Path, log: Path, *, relaunch: bool) -> list[str]:
    """Run the installer with no windows. Tesseract needs an administrator prompt, so it is never added here."""
    command = [str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
               "/MERGETASKS=!tesseract", f"/LOG={log}"]
    if relaunch:
        command.append("/RELAUNCH=1")  # read by the installer's [Run] entry to open AstroMeet again
    return command


def start_installer(command: list[str], *, popen: Callable[..., object] = subprocess.Popen) -> None:
    """Start the installer on its own, so it keeps running after AstroMeet closes."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    popen(command, creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def mark_installing(folder: str | Path, version: str) -> None:
    """Remember the version being installed, to show its notes once it runs."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / INSTALLING_FILE).write_text(json.dumps({"version": version}), encoding="utf-8")


def take_whats_new(folder: str | Path, current: str) -> tuple[str, str] | None:
    """(version, notes) the first time the installed update runs; then its files are cleaned up.

    When the running version is not the one being installed, the install did not happen: the
    marker is dropped and the downloaded installer stays, to be offered again.
    """
    folder = Path(folder)
    marker = folder / INSTALLING_FILE
    try:
        version = str(json.loads(marker.read_text(encoding="utf-8")).get("version", ""))
    except (OSError, ValueError, AttributeError):
        return None
    marker.unlink(missing_ok=True)
    if version != current:
        return None
    notes_file = notes_path(folder, version)
    try:
        notes = notes_file.read_text(encoding="utf-8")
    except OSError:
        notes = ""
    for stale in folder.glob(f"{INSTALLER_PREFIX}*.exe"):
        stale.unlink(missing_ok=True)
    for stale in folder.glob("novedades-*.md"):
        stale.unlink(missing_ok=True)
    return version, notes
