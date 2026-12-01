"""Notice when a call starts, so AstroMeet can ask whether to record it.

Windows records, per app, when it last started and stopped using the microphone (Settings > Privacy >
Microphone shows the same data). An app is using it right now when its stop time is 0. Only call apps
count: Teams, Zoom, Webex, Slack, Discord, and browsers for web meetings such as Google Meet.
"""
from __future__ import annotations

from collections.abc import Iterable

MICROPHONE_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

# Most specific first: during a Teams call a browser tab may also hold the microphone.
CALL_APPS = ("Teams", "Zoom", "Webex", "Slack", "Discord", "Chrome", "Edge", "Firefox", "Brave", "Opera")
BROWSERS = {"Chrome", "Edge", "Firefox", "Brave", "Opera"}
_EXECUTABLES = {
    "teams.exe": "Teams", "ms-teams.exe": "Teams",
    "zoom.exe": "Zoom",
    "webex.exe": "Webex", "ciscocollabhost.exe": "Webex", "atmgr.exe": "Webex",
    "slack.exe": "Slack",
    "discord.exe": "Discord",
    "chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "brave.exe": "Brave", "opera.exe": "Opera",
}
_PACKAGES = {"msteams": "Teams", "microsoftteams": "Teams", "91750d7e.slack": "Slack"}  # Store app families


def _call_app(app_id: str) -> str | None:
    """The call app a microphone entry belongs to: a desktop app's path uses # for \\, a Store app is
    its package family name."""
    name = app_id.rsplit("#", 1)[-1].casefold()
    return _EXECUTABLES.get(name) or _PACKAGES.get(name.split("_", 1)[0])


def active_call_apps(entries: Iterable[tuple[str, int, int]]) -> list[str]:
    """Call apps holding the microphone now, most specific first, from (app id, start, stop) entries."""
    active = {_call_app(app_id) for app_id, start, stop in entries if start and not stop}
    return [app for app in CALL_APPS if app in active]


def microphone_users() -> list[tuple[str, int, int]]:
    """(app id, last start, last stop) of every app Windows saw using the microphone; [] off Windows."""
    try:
        import winreg
    except ImportError:
        return []
    entries: list[tuple[str, int, int]] = []

    def visit(path: str, depth: int) -> None:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        with key:
            try:
                stop = int(winreg.QueryValueEx(key, "LastUsedTimeStop")[0])
                start = int(winreg.QueryValueEx(key, "LastUsedTimeStart")[0])
                entries.append((path.rsplit("\\", 1)[-1], start, stop))
            except (OSError, TypeError, ValueError):
                pass
            if not depth:
                return
            index = 0
            while True:
                try:
                    child = winreg.EnumKey(key, index)
                except OSError:
                    break
                visit(f"{path}\\{child}", depth - 1)
                index += 1

    visit(MICROPHONE_KEY, 2)  # Store apps sit right below the key, desktop apps below NonPackaged
    return entries


def call_prompt(app: str) -> str:
    where = f"en {app}" if app in BROWSERS else f"de {app}"
    return f"Parece que estás en una llamada {where}. ¿Quieres grabar?"


class CallWatcher:
    """Decides when to ask: once per call, after the microphone has been in use for a while.

    A short use (a device test, a voice message) never asks; while AstroMeet records, it never asks,
    nor later in that same call.
    """

    def __init__(self, confirm_seconds: float = 6.0):
        self.confirm_seconds = confirm_seconds
        self._since: float | None = None
        self._asked = False

    def update(self, active: Iterable[str], now: float, *, recording: bool) -> str | None:
        """The call app to ask about now, or None."""
        apps = [app for app in CALL_APPS if app in set(active)]
        if not apps:
            self._since, self._asked = None, False
            return None
        if recording:
            self._asked = True
        if self._asked:
            return None
        if self._since is None:
            self._since = now
        if now - self._since < self.confirm_seconds:
            return None
        self._asked = True
        return apps[0]
