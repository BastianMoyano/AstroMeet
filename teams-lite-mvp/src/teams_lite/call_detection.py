"""Notice when a call starts, so Zenith Meet can ask whether to record it.

Windows records, per app, when it last started and stopped using the microphone (Settings > Privacy >
Microphone shows the same data). An app is using it right now when its stop time is 0. Recent Windows 11
builds stopped updating those times (they keep them where only the system can read), so the audio sessions
of every microphone are read as well, and an open Teams meeting window counts as a Teams call. Only call
apps count: Teams, Zoom, Webex, Slack, Discord, and browsers for web meetings such as Google Meet.
"""
from __future__ import annotations

from collections.abc import Iterable
import ctypes
from ctypes import wintypes
import os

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


def active_call_apps(entries: Iterable[tuple[str, int, int]], *, teams_meeting: bool = False) -> list[str]:
    """Call apps holding the microphone now, most specific first, from (app id, start, stop) entries.

    `teams_meeting`: a Teams meeting window is open, which is a Teams call whatever the microphone says.
    """
    active = {_call_app(app_id) for app_id, start, stop in entries if start and not stop}
    if teams_meeting:
        active.add("Teams")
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


# Windows Core Audio, called through its COM interfaces with ctypes (no extra dependency).
_CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_IID_IAUDIO_SESSION_MANAGER2 = "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"
_IID_IAUDIO_SESSION_CONTROL2 = "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"
_E_CAPTURE, _DEVICE_STATE_ACTIVE, _CLSCTX_ALL, _SESSION_ACTIVE = 1, 1, 0x17, 1
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _GUID(ctypes.Structure):
    _fields_ = [("data1", wintypes.DWORD), ("data2", wintypes.WORD), ("data3", wintypes.WORD),
                ("data4", ctypes.c_ubyte * 8)]


def _guid(text: str) -> _GUID:
    guid = _GUID()
    ctypes.oledll.ole32.CLSIDFromString(text, ctypes.byref(guid))
    return guid


def _call(obj: ctypes.c_void_p, index: int, *args) -> None:
    """Call method `index` of a COM interface; a failing HRESULT raises OSError."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    method = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *(type(arg) for arg in args))(vtable[index])
    method(obj, *args)


def _release(obj: ctypes.c_void_p) -> None:
    if obj:
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])(obj)


def _out(value) -> ctypes.c_void_p:
    """The address of `value`, for a pointer argument; the caller keeps `value` alive."""
    return ctypes.c_void_p(ctypes.addressof(value))


def _capturing_process_ids() -> set[int]:
    """Processes with an active audio session on any enabled microphone (raises OSError on failure)."""
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    initialized = ole32.CoInitializeEx(None, 2) >= 0  # already initialized by Qt: just balanced below
    held: list[ctypes.c_void_p] = []

    def new() -> ctypes.c_void_p:
        held.append(ctypes.c_void_p())
        return held[-1]

    try:
        enumerator_id, manager_id = _guid(_IID_IMM_DEVICE_ENUMERATOR), _guid(_IID_IAUDIO_SESSION_MANAGER2)
        control2_id = _guid(_IID_IAUDIO_SESSION_CONTROL2)
        enumerator, devices, count = new(), new(), wintypes.UINT()
        ctypes.oledll.ole32.CoCreateInstance(ctypes.byref(_guid(_CLSID_MM_DEVICE_ENUMERATOR)), None, _CLSCTX_ALL,
                                             ctypes.byref(enumerator_id), ctypes.byref(enumerator))
        _call(enumerator, 3, ctypes.c_int(_E_CAPTURE), wintypes.DWORD(_DEVICE_STATE_ACTIVE), _out(devices))
        _call(devices, 3, _out(count))  # IMMDeviceCollection::GetCount
        found: set[int] = set()
        # A failing microphone (a broken virtual driver, a headset unplugged mid-scan) or session is skipped:
        # it never hides the call on another microphone.
        for index in range(count.value):
            device, manager, sessions, total = new(), new(), new(), ctypes.c_int()
            try:
                _call(devices, 4, wintypes.UINT(index), _out(device))  # Item
                _call(device, 3, _out(manager_id), wintypes.DWORD(_CLSCTX_ALL), ctypes.c_void_p(),
                      _out(manager))  # Activate
                _call(manager, 5, _out(sessions))  # IAudioSessionManager2::GetSessionEnumerator
                _call(sessions, 3, _out(total))  # GetCount
            except OSError:
                continue
            for number in range(total.value):
                control, control2, state, pid = new(), new(), ctypes.c_int(), wintypes.DWORD()
                try:
                    _call(sessions, 4, ctypes.c_int(number), _out(control))  # GetSession
                    _call(control, 3, _out(state))  # IAudioSessionControl::GetState
                    if state.value != _SESSION_ACTIVE:
                        continue
                    _call(control, 0, _out(control2_id), _out(control2))  # QueryInterface
                    _call(control2, 14, _out(pid))  # IAudioSessionControl2::GetProcessId
                except OSError:
                    continue
                if pid.value:
                    found.add(pid.value)
        return found
    finally:
        for obj in reversed(held):
            _release(obj)
        if initialized:
            ole32.CoUninitialize()


def _process_app_ids(pid: int) -> list[str]:
    """A process's app ids as the registry writes them: its path with # for each backslash,
    and its Store package family."""
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return []
    ids: list[str] = []
    try:
        size = wintypes.DWORD(32768)
        path = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, path, ctypes.byref(size)):
            ids.append(path.value.replace("\\", "#"))
        length = ctypes.c_uint32(256)
        family = ctypes.create_unicode_buffer(length.value)
        if kernel32.GetPackageFamilyName(wintypes.HANDLE(handle), ctypes.byref(length), family) == 0:
            ids.append(family.value)
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))
    return ids


def microphone_sessions() -> list[tuple[str, int, int]]:
    """(app id, 1, 0) for every app capturing from a microphone right now; [] off Windows or on failure.

    The same shape as microphone_users, so active_call_apps reads both.
    """
    if os.name != "nt":
        return []
    try:
        return [(app_id, 1, 0) for pid in _capturing_process_ids() for app_id in _process_app_ids(pid)]
    except (OSError, AttributeError):  # AttributeError: an API this Windows lacks
        return []


def call_prompt(app: str) -> str:
    where = f"en {app}" if app in BROWSERS else f"de {app}"
    return f"Parece que estás en una llamada {where}. ¿Quieres grabar?"


class CallWatcher:
    """Decides when to ask: once per call, after the microphone has been in use for a while.

    A short use (a device test, a voice message) never asks; while Zenith Meet records, it never asks,
    nor later in that same call.
    """

    def __init__(self, confirm_seconds: float = 6.0):
        self.confirm_seconds = confirm_seconds
        self._since: float | None = None
        self._asked = False

    @property
    def asked(self) -> bool:
        """Whether this call was already asked about, or recorded."""
        return self._asked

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


def call_end_prompt(app: str) -> str:
    where = f"en {app}" if app in BROWSERS else f"de {app}"
    return f"Parece que terminó la llamada {where}. ¿Termino la grabación?"


class CallEndWatcher:
    """Decides when to offer stopping: once, after the call being recorded let go of the microphone.

    A recording during which no call app used the microphone (an in-person meeting) never asks,
    and a brief release (switching headsets) does not count as the end of the call.
    """

    def __init__(self, confirm_seconds: float = 6.0):
        self.confirm_seconds = confirm_seconds
        self._app: str | None = None  # the call seen during this recording, until asked about
        self._since: float | None = None

    def update(self, active: Iterable[str], now: float, *, recording: bool) -> str | None:
        """The call app whose call has just ended, or None."""
        if not recording:
            self._app = self._since = None
            return None
        apps = [app for app in CALL_APPS if app in set(active)]
        if apps:
            self._app, self._since = apps[0], None
            return None
        if self._app is None:
            return None
        if self._since is None:
            self._since = now
        if now - self._since < self.confirm_seconds:
            return None
        app, self._app, self._since = self._app, None, None
        return app
