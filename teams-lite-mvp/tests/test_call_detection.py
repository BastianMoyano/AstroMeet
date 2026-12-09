import sys
import types
import unittest
from unittest import mock

from teams_lite.call_detection import (
    MICROPHONE_KEY,
    CallEndWatcher,
    CallWatcher,
    active_call_apps,
    call_end_prompt,
    call_prompt,
    microphone_sessions,
    microphone_users,
)

TEAMS = ('MSTeams_8wekyb3d8bbwe', 100, 0)
ZOOM = ('C:#Users#ana#AppData#Roaming#Zoom#bin#Zoom.exe', 100, 0)


class ActiveCallAppsTests(unittest.TestCase):
    def test_only_call_apps_holding_the_microphone_now_count(self):
        entries = [
            ZOOM,
            TEAMS,
            ('C:#Program Files#Google#Chrome#Application#chrome.exe', 100, 200),  # released the microphone
            ('C:#Program Files#obs-studio#bin#64bit#obs64.exe', 100, 0),  # not a call app
            ('C:#Python313#python.exe', 100, 0),  # Zenith Meet itself while it records
            ('C:#Program Files#Microsoft#Edge#Application#msedge.exe', 0, 0),  # never used it
        ]
        self.assertEqual(['Teams', 'Zoom'], active_call_apps(entries))  # apps before browsers, Teams first

    def test_browsers_count_for_web_meetings(self):
        self.assertEqual(['Chrome'], active_call_apps([('C:#Program Files#Google#Chrome#Application#chrome.exe', 5, 0)]))

    def test_an_open_teams_meeting_window_counts_as_a_teams_call(self):
        # Recent Windows builds stopped updating the registry: the meeting window still tells.
        self.assertEqual(['Teams'], active_call_apps([], teams_meeting=True))
        self.assertEqual(['Teams', 'Zoom'], active_call_apps([ZOOM], teams_meeting=True))
        self.assertEqual(['Teams'], active_call_apps([TEAMS], teams_meeting=True))  # once
        self.assertEqual([], active_call_apps([]))

    def test_the_prompt_names_the_app(self):
        self.assertEqual('Parece que estás en una llamada de Teams. ¿Quieres grabar?', call_prompt('Teams'))
        self.assertEqual('Parece que estás en una llamada en Chrome. ¿Quieres grabar?', call_prompt('Chrome'))


class CallWatcherTests(unittest.TestCase):
    def test_asks_once_when_the_call_lasts_and_again_on_the_next_call(self):
        watcher = CallWatcher(confirm_seconds=6)
        self.assertIsNone(watcher.update(['Teams'], 0, recording=False))
        self.assertIsNone(watcher.update(['Teams'], 3, recording=False))  # a microphone test is brief
        self.assertEqual('Teams', watcher.update(['Teams'], 6, recording=False))
        self.assertIsNone(watcher.update(['Teams'], 9, recording=False))  # "no" means no for this call
        self.assertIsNone(watcher.update([], 12, recording=False))  # the call ended
        self.assertIsNone(watcher.update(['Zoom', 'Chrome'], 20, recording=False))
        self.assertEqual('Zoom', watcher.update(['Zoom', 'Chrome'], 26, recording=False))

    def test_a_short_microphone_use_never_asks(self):
        watcher = CallWatcher(confirm_seconds=6)
        watcher.update(['Teams'], 0, recording=False)
        watcher.update([], 4, recording=False)
        self.assertIsNone(watcher.update(['Teams'], 8, recording=False))  # the wait starts over
        self.assertEqual('Teams', watcher.update(['Teams'], 14, recording=False))

    def test_never_asks_while_recording_nor_after_stopping_mid_call(self):
        watcher = CallWatcher(confirm_seconds=6)
        self.assertIsNone(watcher.update(['Teams'], 0, recording=True))
        self.assertIsNone(watcher.update(['Teams'], 10, recording=True))
        self.assertIsNone(watcher.update(['Teams'], 20, recording=False))


class CallEndWatcherTests(unittest.TestCase):
    def test_asks_once_when_the_recorded_call_ends(self):
        watcher = CallEndWatcher(confirm_seconds=6)
        self.assertIsNone(watcher.update(['Teams'], 0, recording=True))
        self.assertIsNone(watcher.update([], 10, recording=True))
        self.assertIsNone(watcher.update([], 13, recording=True))  # switching headsets releases it briefly
        self.assertEqual('Teams', watcher.update([], 16, recording=True))
        self.assertIsNone(watcher.update([], 30, recording=True))  # "no" means keep recording
        self.assertIsNone(watcher.update(['Zoom'], 40, recording=True))  # another call joins the recording
        self.assertIsNone(watcher.update([], 46, recording=True))
        self.assertEqual('Zoom', watcher.update([], 52, recording=True))

    def test_a_brief_release_never_asks(self):
        watcher = CallEndWatcher(confirm_seconds=6)
        watcher.update(['Teams'], 0, recording=True)
        watcher.update([], 10, recording=True)
        watcher.update(['Teams'], 14, recording=True)  # the microphone came back: still in the call
        self.assertIsNone(watcher.update([], 18, recording=True))
        self.assertEqual('Teams', watcher.update([], 24, recording=True))

    def test_never_asks_for_a_recording_without_a_call(self):
        watcher = CallEndWatcher(confirm_seconds=6)
        self.assertIsNone(watcher.update([], 0, recording=True))  # an in-person meeting
        self.assertIsNone(watcher.update([], 60, recording=True))

    def test_stopping_the_recording_forgets_the_call(self):
        watcher = CallEndWatcher(confirm_seconds=6)
        watcher.update(['Teams'], 0, recording=True)
        watcher.update(['Teams'], 5, recording=False)  # stopped by hand during the call
        self.assertIsNone(watcher.update([], 10, recording=True))  # a new recording, no call yet
        self.assertIsNone(watcher.update([], 30, recording=True))

    def test_the_prompt_names_the_app(self):
        self.assertEqual('Parece que terminó la llamada de Teams. ¿Termino la grabación?', call_end_prompt('Teams'))
        self.assertEqual('Parece que terminó la llamada en Chrome. ¿Termino la grabación?', call_end_prompt('Chrome'))


class _FakeKey:
    def __init__(self, node):
        self.node = node

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class MicrophoneUsersTests(unittest.TestCase):
    def _fake_winreg(self, tree):
        def find(path):
            node = tree
            for part in path.split('\\'):
                if part not in node:
                    raise FileNotFoundError(path)
                node = node[part]
            return node

        fake = types.ModuleType('winreg')
        fake.HKEY_CURRENT_USER = object()
        fake.OpenKey = lambda root, path: _FakeKey(find(path))
        children = lambda key: [name for name, value in key.node.items() if isinstance(value, dict)]

        def enum_key(key, index):
            names = children(key)
            if index >= len(names):
                raise OSError('no more keys')
            return names[index]

        def query_value(key, name):
            if name not in key.node or isinstance(key.node[name], dict):
                raise FileNotFoundError(name)
            return key.node[name], 11

        fake.EnumKey = enum_key
        fake.QueryValueEx = query_value
        return fake

    def test_reads_packaged_and_desktop_apps(self):
        microphone = {
            'Value': 'Allow',
            'MSTeams_8wekyb3d8bbwe': {'LastUsedTimeStart': 100, 'LastUsedTimeStop': 0},
            'NonPackaged': {
                'C:#Zoom#Zoom.exe': {'LastUsedTimeStart': 50, 'LastUsedTimeStop': 60},
                'C:#odd#entry.exe': {'Value': 'Allow'},  # no usage recorded
            },
        }
        tree = {}
        node = tree
        for part in MICROPHONE_KEY.split('\\'):
            node = node.setdefault(part, {})
        node.update(microphone)
        with mock.patch.dict(sys.modules, {'winreg': self._fake_winreg(tree)}):
            self.assertEqual(sorted([('MSTeams_8wekyb3d8bbwe', 100, 0), ('C:#Zoom#Zoom.exe', 50, 60)]),
                             sorted(microphone_users()))

    def test_without_the_key_or_off_windows_there_are_no_users(self):
        with mock.patch.dict(sys.modules, {'winreg': self._fake_winreg({})}):
            self.assertEqual([], microphone_users())
        with mock.patch.dict(sys.modules, {'winreg': None}):  # import fails as it does off Windows
            self.assertEqual([], microphone_users())


class MicrophoneSessionsTests(unittest.TestCase):
    def test_processes_capturing_now_become_call_app_entries(self):
        ids = {1: ['C:#Program Files#WindowsApps#MSTeams_25.1_x64__8wekyb3d8bbwe#ms-teams.exe',
                   'MSTeams_8wekyb3d8bbwe'],
               2: ['C:#Program Files#obs-studio#bin#64bit#obs64.exe']}
        with mock.patch('teams_lite.call_detection.os.name', 'nt'),                 mock.patch('teams_lite.call_detection._capturing_process_ids', return_value={1, 2}),                 mock.patch('teams_lite.call_detection._process_app_ids', side_effect=ids.get):
            entries = microphone_sessions()
        self.assertEqual(sorted((app_id, 1, 0) for app_ids in ids.values() for app_id in app_ids), sorted(entries))
        self.assertEqual(['Teams'], active_call_apps(entries))

    def test_off_windows_or_when_windows_audio_fails_there_are_none(self):
        with mock.patch('teams_lite.call_detection.os.name', 'posix'):
            self.assertEqual([], microphone_sessions())
        with mock.patch('teams_lite.call_detection.os.name', 'nt'),                 mock.patch('teams_lite.call_detection._capturing_process_ids', side_effect=OSError('no audio')):
            self.assertEqual([], microphone_sessions())


if __name__ == '__main__':
    unittest.main()
