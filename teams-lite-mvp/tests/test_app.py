import json
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QBoxLayout, QLabel, QTextBrowser

from teams_lite.app import APP_STYLESHEET, COLORS, _MEETING_ROLE, MainWindow
from teams_lite.config import AppConfig
from teams_lite.library_ui import ADMIN_LIST_MIN_HEIGHT, THUMBNAIL_ROLE, ExportOptionsDialog, MoveMeetingDialog
from teams_lite.chat import conversation_path
from teams_lite.sharing import export_meeting, read_package
from teams_lite.moments import load_moments
from teams_lite.ocr import load_participants, merge_participants
from teams_lite.storage import Storage
from teams_lite.updates import UpdateInfo
from teams_lite.window_capture import TeamsWindowMinimized

_TEAMS_TITLE = mock.patch('teams_lite.app.teams_meeting_title', return_value=None)
_MICROPHONE_SESSIONS = mock.patch('teams_lite.app.microphone_sessions', return_value=[])


def setUpModule():
    # A Teams meeting open on the machine running the tests must never rename their recordings,
    # and a call in progress there must never make Zenith Meet ask about it.
    _TEAMS_TITLE.start()
    _MICROPHONE_SESSIONS.start()


def tearDownModule():
    _MICROPHONE_SESSIONS.stop()
    _TEAMS_TITLE.stop()


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_shell_has_distinct_identity_and_discoverable_navigation(self):
        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.show()
                self.application.processEvents()
                self.assertEqual(COLORS['accent'], '#249FF1')  # Zenith Meet's blue accent
                self.assertIn(COLORS['accent'], APP_STYLESHEET)
                self.assertEqual(window.windowTitle(), 'Zenith Meet')
                self.assertFalse(window.windowIcon().isNull())
                self.assertEqual(window.brand_title.text(), 'Zenith Meet')
                self.assertEqual(window.brand_tagline.text(), 'Tu compañero inteligente de reuniones')
                self.assertEqual(window.mascot.windowTitle(), 'Zenith Meet · Geko')
                self.assertIn('abrir Zenith Meet', window.mascot.sprite.toolTip())
                self.assertTrue(window.mascot.sprite.toolTip().startswith('Geko'))
                self.assertEqual(
                    [window.side_nav.item(index).text() for index in range(window.side_nav.count())],
                    ['Grabar', 'Biblioteca', 'Tareas', 'Configuración'],
                )
                self.assertTrue(all(not window.side_nav.item(index).icon().isNull()
                                    for index in range(window.side_nav.count())))
                self.assertEqual(window.move_button.text(), 'Mover')
                self.assertEqual(window.export_button.text(), 'Exportar')
                self.assertEqual(window.view_transcript_button.text(), 'Transcripción')
                self.assertEqual(window.view_minutes_button.text(), 'Minuta')
                self.assertEqual(window.view_chat_button.text(), 'Chat con IA')
                window.resize(1010, 600)
                self.application.processEvents()
                self.assertEqual(window.overview_columns.direction(), QBoxLayout.Direction.TopToBottom)
                window.resize(1190, 780)
                self.application.processEvents()
                self.assertEqual(window.overview_columns.direction(), QBoxLayout.Direction.LeftToRight)
            finally:
                window.close()

    def test_selected_meeting_shows_transcript_and_can_be_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Reunión de prueba')
            storage.finish_meeting(meeting_id)
            transcript = Path(d) / meeting_id / 'transcript.txt'
            transcript.write_text('[00:00:00.000] Local: Hola\n', encoding='utf-8')

            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                row = next(
                    index for index in range(window.table.rowCount())
                    if window.table.item(index, 0).data(Qt.ItemDataRole.UserRole) == meeting_id
                )
                window.table.selectRow(row)
                self.application.processEvents()

                self.assertEqual(window.transcript_text(), '[00:00:00.000] Local: Hola')
                self.assertIs(window.transcript_stack.currentWidget(), window.transcript_table)
                self.assertEqual(window.transcript_table.rowCount(), 1)
                self.assertEqual(window.transcript_table.item(0, 0).text(), '00:00.000')
                self.assertEqual(window.transcript_table.item(0, 1).text(), 'Local')
                self.assertEqual(window.transcript_table.item(0, 2).text(), 'Hola')
                self.assertTrue(window.copy_button.isEnabled())
                self.assertTrue(window.delete_button.isEnabled())
                self.assertEqual(window.start_button.text(), 'Iniciar grabación')
                self.assertEqual(window.delete_button.text(), 'Eliminar reunión')

                window._confirm_delete = lambda _title: True
                window.delete_selected_meeting()

                self.assertNotIn(meeting_id, {row['id'] for row in storage.list_meetings()})
                self.assertFalse((Path(d) / meeting_id).exists())
                self.assertEqual(window.status_label.text(), 'Reunión eliminada.')
            finally:
                window.close()

    def test_recording_controls_show_only_the_available_action(self):
        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                self.assertFalse(window.start_button.isHidden())
                self.assertTrue(window.stop_button.isHidden())

                window._set_recording_controls(recording=True)
                self.assertTrue(window.start_button.isHidden())
                self.assertFalse(window.stop_button.isHidden())
                self.assertTrue(window.stop_button.isEnabled())

                window._set_recording_controls(recording=True, finalizing=True)
                self.assertFalse(window.stop_button.isEnabled())

                window._set_recording_controls(recording=False)
                self.assertFalse(window.start_button.isHidden())
                self.assertTrue(window.stop_button.isHidden())
            finally:
                window.close()

    def test_selected_meeting_without_transcript_shows_pending_state(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Sin transcripción')
            storage.finish_meeting(meeting_id)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.table.selectRow(0)
                self.application.processEvents()
                self.assertEqual(window.transcript_text(), '')
                self.assertIs(window.transcript_stack.currentWidget(), window.transcript_placeholder)
                self.assertIn('todavía no está disponible', window.transcript_placeholder.text())
                self.assertFalse(window.copy_button.isEnabled())
            finally:
                window.close()

    def test_transcript_json_renders_time_ranges_and_summary(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Con turnos')
            storage.finish_meeting(meeting_id)
            meeting_dir = Path(d) / meeting_id
            (meeting_dir / 'transcript.txt').write_text(
                '[00:00:00.356 - 00:00:20.390] Local: Hola\n'
                '[00:00:21.000 - 00:00:29.200] Ana: Buen día\n',
                encoding='utf-8',
            )
            (meeting_dir / 'transcript.json').write_text(
                '[{"start": 0.356, "end": 20.39, "source": "local", "speaker": "Local", "text": "Hola"},'
                ' {"start": 21.0, "end": 29.2, "source": "remote", "speaker": "Ana", "text": "Buen día"}]',
                encoding='utf-8',
            )
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.table.selectRow(0)
                self.application.processEvents()
                self.assertEqual(window.transcript_table.rowCount(), 2)
                self.assertEqual(window.transcript_table.item(0, 0).text(), '00:00.356 –\n00:20.390')
                self.assertEqual(window.transcript_table.item(1, 1).text(), 'Ana')
                self.assertEqual(window.transcript_meta.text(), f'2 turnos · 29 s · reunión {meeting_id[:8]}…')
                self.assertEqual(window.history_count.text(), '1')
            finally:
                window.close()

    def test_visual_speaker_control_uses_configured_state(self):
        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(
                data_dir=d,
                auto_transcribe=False,
                visual_speaker_enabled=True,
            ))
            window.timer.stop()
            try:
                self.assertTrue(window.visual_speaker_checkbox.isChecked())
                self.assertIn("hablante activo", window.visual_speaker_checkbox.text().casefold())
            finally:
                window.close()

    def test_visual_tracking_follows_recording_lifecycle(self):
        class FakeRecorder:
            def __init__(self, store, meeting_id, **kwargs):
                self.store = store
                self.meeting_id = meeting_id
                self.errors = []

            def start(self):
                pass

            def stop(self):
                self.store.finish_meeting(self.meeting_id)

        class FakeSampler:
            instances = []

            def __init__(self, capture, on_frame, **kwargs):
                self.started = False
                self.stopped = False
                self.errors = []
                self.instances.append(self)

            def start(self):
                self.started = True

            def stop(self):
                self.stopped = True

        with tempfile.TemporaryDirectory() as d, \
             mock.patch("teams_lite.app.Recorder", FakeRecorder), \
             mock.patch("teams_lite.app.FrameSampler", FakeSampler), \
             mock.patch("teams_lite.app.visual_model_problem", return_value=None):
            window = MainWindow(AppConfig(
                data_dir=d,
                auto_transcribe=False,
                visual_speaker_enabled=True,
            ))
            window.timer.stop()
            try:
                window.start_recording()
                sampler = FakeSampler.instances[-1]
                self.assertTrue(sampler.started)
                window.stop_recording()
                deadline = time.monotonic() + 2
                while window.recorder is not None and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.01)
                self.assertTrue(sampler.stopped)
                self.assertIsNone(window.recorder)
            finally:
                window.close()

    def test_missing_visual_model_warns_and_still_records_audio(self):
        class FakeRecorder:
            def __init__(self, store, meeting_id, **kwargs):
                self.store = store
                self.meeting_id = meeting_id
                self.errors = []

            def start(self):
                pass

            def stop(self):
                self.store.finish_meeting(self.meeting_id)

        sampler_factory = mock.Mock()
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as model_dir, \
             mock.patch("teams_lite.app.Recorder", FakeRecorder), \
             mock.patch("teams_lite.app.FrameSampler", sampler_factory), \
             mock.patch("teams_lite.app.QMessageBox.warning") as modal_warning:
            (Path(model_dir) / "config.json").write_text("{}", encoding="utf-8")
            window = MainWindow(AppConfig(
                data_dir=d,
                auto_transcribe=False,
                visual_speaker_enabled=True,
                wevisone_model_dir=model_dir,
            ))
            window.timer.stop()
            try:
                window.start_recording()
                self.assertIsNotNone(window.recorder)
                sampler_factory.assert_not_called()
                self.assertIn("model.safetensors", window.status_label.text())
                events = Storage(d).list_events(window.meeting_id)
                self.assertIn("visual_tracking_disabled", [event["kind"] for event in events])
                window.stop_recording()
                deadline = time.monotonic() + 2
                while window.recorder is not None and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.01)
                modal_warning.assert_not_called()
            finally:
                window.close()


class _FakeRecorder:
    def __init__(self, store, meeting_id, **kwargs):
        self.store = store
        self.meeting_id = meeting_id
        self.errors = []

    def start(self):
        pass

    def stop(self):
        self.store.finish_meeting(self.meeting_id)


class QuickStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    _close = lambda self, window: MomentHotkeyTests._close(self, window)

    def _window(self, d):
        window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
        window.timer.stop()
        window._show_error = mock.Mock(side_effect=AssertionError('no dialog expected'))
        return window

    def test_quick_start_records_at_once_with_the_defaults(self):
        from teams_lite.mascot import MascotSettings, save_mascot_settings
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder):
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            save_mascot_settings(d, MascotSettings(title='Daily ventas', organization_id=zenith, project_id=crm))
            window = self._window(d)
            try:
                window.title_input.setText('Título escrito a mano')
                window.quick_start_recording()

                self.assertIsNotNone(window.recorder)
                meeting = storage.get_meeting(window.meeting_id)
                self.assertEqual((meeting['title'], meeting['organization_id'], meeting['project_id']),
                                 ('Daily ventas', zenith, crm))
                self.assertEqual(window.title_input.text(), 'Título escrito a mano')  # the form is untouched
                self.assertEqual(window.history_scope.text(), 'Zenith › CRM')  # recent list shows it
                window.quick_start_recording()  # already recording: nothing new starts
                self.assertEqual(len(storage.list_meetings()), 1)
            finally:
                self._close(window)

    def test_a_recording_takes_its_name_from_the_teams_meeting_window(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
                mock.patch('teams_lite.app.teams_meeting_title', return_value='Daily Zenith') as title:
            storage = Storage(d)
            window = self._window(d)
            try:
                window.quick_start_recording()
                self.assertEqual('Daily Zenith', storage.get_meeting(window.meeting_id)['title'])
                title.assert_called_with('Microsoft Teams')  # the configured window title
                self.assertIn('title_from_teams', [event['kind'] for event in storage.list_events(window.meeting_id)])
            finally:
                self._close(window)

            window = self._window(d)
            try:
                window.start_recording()  # an empty title field: the app names it
                self.assertEqual('Daily Zenith', storage.get_meeting(window.meeting_id)['title'])
            finally:
                self._close(window)

    def _previous_daily(self, storage):
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        earlier = storage.create_meeting('Daily Zenith', organization_id=zenith, project_id=crm)
        storage.finish_meeting(earlier)
        return zenith, crm

    def test_a_follow_up_is_filed_where_the_previous_meeting_is(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
                mock.patch('teams_lite.app.teams_meeting_title', return_value='Daily Zenith'):
            storage = Storage(d)
            zenith, crm = self._previous_daily(storage)
            window = self._window(d)
            try:
                window.quick_start_recording()  # Astro's quick capture lands in the Cofre
                meeting = storage.get_meeting(window.meeting_id)
                self.assertEqual((zenith, crm), (meeting['organization_id'], meeting['project_id']))
                self.assertEqual('Archivada en Zenith › CRM, como la Daily Zenith anterior.',
                                 window.status_label.text())
            finally:
                self._close(window)

            window = self._window(d)
            try:
                window.title_input.setText('Daily Zenith')  # typed, recorded in the Cofre
                window.start_recording()
                meeting = storage.get_meeting(window.meeting_id)
                self.assertEqual((zenith, crm), (meeting['organization_id'], meeting['project_id']))
            finally:
                self._close(window)

    def test_a_place_chosen_in_the_calls_question_is_never_filed_by_title(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder),                 mock.patch('teams_lite.app.teams_meeting_title', return_value='Daily Zenith'):
            storage = Storage(d)
            self._previous_daily(storage)
            window = self._window(d)
            try:
                window._start_recording('Reunión rápida', None, None, name_from_teams=True, keep_place=True)
                meeting = storage.get_meeting(window.meeting_id)
                self.assertEqual('Daily Zenith', meeting['title'])  # still named from Teams
                self.assertIsNone(meeting['organization_id'])  # but left in the Cofre she chose
            finally:
                self._close(window)

    def test_a_place_chosen_by_hand_or_a_placeholder_title_is_never_filed(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder):
            storage = Storage(d)
            self._previous_daily(storage)
            other = storage.create_organization('Otra')
            window = self._window(d)
            try:
                window.title_input.setText('Daily Zenith')
                window.placement_picker.set_placement(other, None)
                window.start_recording()
                self.assertEqual(other, storage.get_meeting(window.meeting_id)['organization_id'])
            finally:
                self._close(window)

            placeholder = storage.create_meeting('Reunión rápida', organization_id=other)
            storage.finish_meeting(placeholder)
            window = self._window(d)
            try:
                window.quick_start_recording()  # no Teams title: "Reunión rápida" matches nothing
                self.assertIsNone(storage.get_meeting(window.meeting_id)['organization_id'])
            finally:
                self._close(window)

    def test_a_title_you_wrote_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
                mock.patch('teams_lite.app.teams_meeting_title', return_value='Daily Zenith'):
            storage = Storage(d)
            window = self._window(d)
            try:
                window.title_input.setText('Comité de cambios')
                window.start_recording()
                window._check_for_call()
                self.assertEqual('Comité de cambios', storage.get_meeting(window.meeting_id)['title'])
            finally:
                self._close(window)

    def test_the_name_arrives_when_the_meeting_window_opens_after_recording_starts(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
                mock.patch('teams_lite.app.microphone_users', return_value=[]), \
                mock.patch('teams_lite.app.teams_meeting_title', return_value=None) as title:
            storage = Storage(d)
            window = self._window(d)
            try:
                window._call_timer.stop()
                window.quick_start_recording()  # still in the lobby: no meeting window yet
                self.assertEqual('Reunión rápida', storage.get_meeting(window.meeting_id)['title'])
                title.return_value = 'Kickoff CRM'
                window._check_for_call()  # every few seconds while recording
                self.assertEqual('Kickoff CRM', storage.get_meeting(window.meeting_id)['title'])
                title.return_value = 'Otra reunión'
                window._check_for_call()
                self.assertEqual('Kickoff CRM', storage.get_meeting(window.meeting_id)['title'])  # named once
            finally:
                self._close(window)

            window = self._window(d)
            try:
                window._call_timer.stop()
                title.return_value = None
                window.quick_start_recording()
                storage.rename_meeting(window.meeting_id, 'Mi nombre')  # renamed by hand meanwhile
                title.return_value = 'Kickoff CRM'
                window._check_for_call()
                self.assertEqual('Mi nombre', storage.get_meeting(window.meeting_id)['title'])
            finally:
                self._close(window)

    def test_missing_default_organization_records_in_the_vault_and_says_so(self):
        from teams_lite.mascot import MascotSettings, save_mascot_settings
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder):
            Storage(d)
            save_mascot_settings(d, MascotSettings(organization_id='deleted-org'))
            window = self._window(d)
            try:
                window.quick_start_recording()
                meeting = window.store.get_meeting(window.meeting_id)
                self.assertEqual((meeting['organization_id'], meeting['project_id']), (None, None))
                self.assertIn('Cofre de reuniones', window.status_label.text())
            finally:
                self._close(window)


def _mouse(kind, widget, x, y):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent
    local = QPointF(x, y)
    return QMouseEvent(kind, local, widget.mapToGlobal(local), Qt.MouseButton.LeftButton,
                       Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier)


def _sprite_strip(data_dir, character, size, *, frames=2, state='idle'):
    """A character's strip in the user's data/mascots folder: tests never depend on the shipped pixels."""
    from PySide6.QtGui import QColor
    strip = QImage(size * frames, size, QImage.Format.Format_ARGB32)
    strip.fill(0)
    for frame in range(frames):
        strip.setPixelColor(frame * size + frame, 1, QColor(200, 60, 60))  # a different pixel per frame
    folder = Path(data_dir) / 'mascots' / character
    folder.mkdir(parents=True, exist_ok=True)
    strip.save(str(folder / f'{character}_{state}.png'))


class MascotUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    _close = lambda self, window: MomentHotkeyTests._close(self, window)

    def _window(self, d):
        window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
        window.timer.stop()
        window._show_error = mock.Mock(side_effect=AssertionError('no dialog expected'))
        return window

    def _wait_for(self, condition, seconds=2.0):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)

    def test_geko_floats_and_runs_the_quick_actions_from_its_menu(self):
        from teams_lite.astro import AstroState
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder):
            _sprite_strip(d, 'geko', 64)
            window = self._window(d)
            try:
                mascot = window.mascot
                self.assertFalse(mascot.isHidden())
                self.assertTrue(mascot.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
                self.assertTrue(mascot.windowFlags() & Qt.WindowType.FramelessWindowHint)
                self.assertTrue(mascot.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
                self.assertEqual(mascot.sprite.pixmap().width(), 64 * 3)  # 64 px Geko frames at the default size
                self.assertFalse(hasattr(mascot, 'menu'))  # settings live in the Mascota section only
                for button in (mascot.record_button, mascot.capture_button, mascot.ocr_button):
                    self.assertTrue(button.isHidden())  # folded until Geko is clicked

                sprite_before = mascot.sprite.mapToGlobal(mascot.sprite.rect().topLeft())
                mascot.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, mascot, 10, 10))
                mascot.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, mascot, 10, 10))
                self._wait_for(lambda: not mascot.record_button.isHidden())
                self.application.processEvents()
                self.assertEqual(mascot.sprite.mapToGlobal(mascot.sprite.rect().topLeft()), sprite_before)
                sprite = mascot.sprite.geometry()
                self.assertLess(mascot.record_button.geometry().right(), sprite.left())  # left
                self.assertGreater(mascot.capture_button.geometry().left(), sprite.right())  # right
                self.assertGreater(mascot.ocr_button.geometry().top(), sprite.bottom())  # below
                self.assertEqual(mascot.record_button.text(), 'Grabar')
                self.assertFalse(mascot.capture_button.isEnabled())
                self.assertFalse(mascot.ocr_button.isEnabled())

                mascot.record_button.click()  # starts at once with the defaults
                self.assertIsNotNone(window.recorder)
                self.assertEqual(window.store.get_meeting(window.meeting_id)['title'], 'Reunión rápida')
                self.assertIs(window.astro.state, AstroState.RECORDING)
                self.assertEqual(mascot.bubble.text(), 'Grabando reunión')
                self.assertTrue(mascot.record_button.isHidden())  # an action folds the buttons again
                self.assertEqual(mascot.record_button.text(), 'Detener')
                self.assertTrue(mascot.capture_button.isEnabled())
                self.assertTrue(mascot.ocr_button.isEnabled())
                self.assertFalse(mascot.timer_label.isHidden())

                with mock.patch.object(window, 'mark_moment') as mark, mock.patch.object(window, 'capture_ocr') as ocr:
                    mascot.capture_button.click()
                    mascot.ocr_button.click()
                mark.assert_called_once_with(from_hotkey=True)
                ocr.assert_called_once_with()

                mascot.record_button.click()  # stops
                OcrAttendeeTests._wait_until_stopped(self, window)
                self.assertIsNone(window.recorder)
                self.assertIs(window.astro.state, AstroState.SUCCESS)  # stored, no transcription configured
                self.assertEqual(mascot.bubble.text(), '¡Reunión guardada!')
                self.assertEqual(mascot.record_button.text(), 'Grabar')

                window.showMinimized()
                mascot.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, mascot, 10, 10))
                mascot.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, mascot, 10, 10))
                mascot.mouseDoubleClickEvent(_mouse(QEvent.Type.MouseButtonDblClick, mascot, 10, 10))
                self.assertFalse(window.isMinimized())  # a double click opens Teams Lite
                self._wait_for(lambda: False, seconds=0.6)  # longer than the double-click interval
                self.assertTrue(mascot.record_button.isHidden())  # ...and does not unfold the buttons
            finally:
                self._close(window)
            self.assertTrue(mascot.isHidden())  # closing Teams Lite closes its mascot

    def test_geko_bubble_shows_the_whole_message(self):
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                bubble = window.mascot.bubble
                for message in ('Listo para comenzar',
                                'Teams está minimizado: restaura su ventana (puede quedar en otro monitor '
                                'o detrás de otras).'):
                    with self.subTest(message=message):
                        window.astro.error(message)
                        self.application.processEvents()
                        self.assertEqual(bubble.text(), message)
                        self.assertGreaterEqual(bubble.height(), bubble.heightForWidth(bubble.width()))
                        self.assertLessEqual(bubble.width(), 240)
                        self.assertGreaterEqual(bubble.width(), min(240, bubble.fontMetrics()
                                                                    .horizontalAdvance('Listo para comenzar')))
                        self.assertGreaterEqual(window.mascot.width(), bubble.width())  # never clipped by the window
            finally:
                window.close()

    def test_geko_mirrors_real_events(self):
        from teams_lite.astro import AstroState
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app.QMessageBox.warning'):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
            window.timer.stop()
            try:
                window.quick_start_recording()
                meeting_id = window.meeting_id
                window.signals.moment_marked.emit({'offset_seconds': 3.0, 'image': 'moments/a.jpg', 'source': 'teams'})
                self.application.processEvents()
                self.assertIs(window.astro.state, AstroState.CAPTURING)
                window.signals.moment_marked.emit({'offset_seconds': 4.0, 'image': None,
                                                   'problem': 'Teams está minimizado.'})
                self.application.processEvents()
                self.assertIs(window.astro.state, AstroState.ERROR)
                self.assertEqual(window.mascot.bubble.text(), 'Teams está minimizado.')
                window.signals.ocr_ready.emit('OCR: 3 nombres en pantalla · 3 asistentes en total.')
                self.application.processEvents()
                self.assertIs(window.astro.state, AstroState.CAPTURING)
                window._show_error('No se pudo leer la ventana de Teams.')
                self.assertEqual(window.astro.message, 'No se pudo leer la ventana de Teams.')
                window.stop_recording()
                OcrAttendeeTests._wait_until_stopped(self, window)

                window.astro.recording_started()
                window.astro.stop_requested()
                window.astro.recording_stopped(processing=True)
                window.signals.transcription_progress.emit(meeting_id, 0.5)
                self.application.processEvents()
                self.assertEqual(window.astro.message, 'Procesando grabación · 50 %')
                window.signals.transcript_ready.emit(str(window.store.root / meeting_id / 'transcript.txt'))
                window.signals.transcription_finished.emit(meeting_id)
                self.application.processEvents()
                self.assertIs(window.astro.state, AstroState.SUCCESS)

                window.astro.recording_stopped(processing=True)  # a transcription that fails
                window.signals.transcription_finished.emit(meeting_id)
                self.application.processEvents()
                self.assertIs(window.astro.state, AstroState.ERROR)
            finally:
                window.close()

    def test_recording_never_depends_on_geko(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.Recorder', _FakeRecorder):
            window = self._window(d)
            try:
                with mock.patch.object(window.astro, 'recording_started', side_effect=RuntimeError('sprite failure')), \
                     mock.patch.object(window.mascot, 'set_recording', side_effect=RuntimeError('paint failure')):
                    window.quick_start_recording()
                self.assertIsNotNone(window.recorder)
                self.assertTrue(window.store.get_meeting(window.meeting_id)['status'] == 'recording')
            finally:
                self._close(window)

    def test_sound_motion_size_and_character_options_apply_at_once(self):
        from teams_lite.mascot import load_mascot_settings
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app._confirmation_beep') as beep, \
             mock.patch('teams_lite.app.capture_moment', return_value={'offset_seconds': 1.0, 'image': None}):
            _sprite_strip(d, 'geko', 64)
            _sprite_strip(d, 'nube', 16)  # a character the user drew
            window = self._window(d)
            try:
                page, mascot = window.mascot_page, window.mascot
                self.assertTrue(mascot.frame_timer.isActive())
                page.motion_checkbox.setChecked(False)
                self.assertFalse(mascot.frame_timer.isActive())  # a still frame: no animation work
                self.assertFalse(load_mascot_settings(d).motion)
                page.motion_checkbox.setChecked(True)
                self.assertTrue(mascot.frame_timer.isActive())

                self.assertEqual([page.size_combo.itemText(i) for i in range(page.size_combo.count())],
                                 ['Pequeña', 'Mediana', 'Grande', 'Muy grande'])
                page.size_combo.setCurrentIndex(page.size_combo.findData(4))
                self.assertEqual(mascot.sprite.pixmap().width(), 64 * 4)
                self.assertFalse(page.character_combo.isHidden())  # there is someone else to choose
                self.assertEqual(page.character_combo.currentData(), 'geko')
                self.assertEqual([page.character_combo.itemData(i) for i in range(page.character_combo.count())],
                                 ['geko', 'nube'])
                page.character_combo.setCurrentIndex(page.character_combo.findData('nube'))
                self.assertEqual(mascot.sprite.pixmap().width(), 16 * 4)  # the user's 16 px frames
                self.assertEqual(load_mascot_settings(d).character, 'nube')

                page.sound_checkbox.setChecked(False)
                window.quick_start_recording()
                mascot.capture_button.click()
                beep.assert_not_called()  # effects muted
            finally:
                self._close(window)

    def test_with_only_geko_there_is_no_character_to_pick(self):
        from teams_lite.mascot import load_mascot_settings
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'mascot.json').write_text(json.dumps({'character': 'brasa', 'scale': 2}), encoding='utf-8')
            window = self._window(d)  # settings saved while Brasa shipped with the app
            try:
                page = window.mascot_page
                self.assertTrue(page.character_combo.isHidden())
                self.assertTrue(page.character_hint.isHidden())
                self.assertEqual(page.preview.name.text(), 'Geko')
                self.assertEqual(page.settings().character, 'geko')
                self.assertEqual(page.size_combo.currentData(), 2)
                self.assertEqual(page.open_folder_button.text(), 'Abrir carpeta de personajes')
                self.assertIn('docs/geko-sprites.md', page.open_folder_button.toolTip())
                page.motion_checkbox.setChecked(False)
                self.assertEqual(load_mascot_settings(d).character, 'geko')

                _sprite_strip(d, 'nube', 16)  # a character added while the app runs
                window.show()
                window.show_settings('Mascota')
                self.assertFalse(page.character_combo.isHidden())  # listed when the section opens
                self.assertEqual([page.character_combo.itemData(i) for i in range(page.character_combo.count())],
                                 ['geko', 'nube'])
            finally:
                self._close(window)

    def test_mascot_section_previews_the_selected_character_pixel_art(self):
        from PySide6.QtGui import QPixmap
        from teams_lite.astro import AstroState
        from teams_lite.astro_sprites import load_animations, scale_pixels
        with tempfile.TemporaryDirectory() as d:
            _sprite_strip(d, 'geko', 64)
            _sprite_strip(d, 'nube', 32, frames=3)
            window = self._window(d)
            try:
                page = window.mascot_page

                def previewed():
                    return page.preview.sprite.pixmap().toImage()

                def idle_frames(character):
                    frames = load_animations(d, character)[0][AstroState.IDLE].frames
                    scale = page.preview.sprite.pixmap().width() // frames[0].width()
                    return [QPixmap.fromImage(scale_pixels(frame, scale)).toImage() for frame in frames]

                self.assertEqual(page.preview.sprite.pixmap().width(), page.preview.sprite.pixmap().height())
                self.assertGreaterEqual(page.preview.sprite.pixmap().width(), 128)  # big enough to see the pixels
                self.assertIn(previewed(), idle_frames('geko'))
                self.assertEqual(page.preview.name.text(), 'Geko')

                page.character_combo.setCurrentIndex(page.character_combo.findData('nube'))
                self.assertIn(previewed(), idle_frames('nube'))
                self.assertNotIn(previewed(), idle_frames('geko'))
                self.assertEqual(page.preview.name.text(), 'Nube')

                self.assertFalse(page.preview.frame_timer.isActive())  # the section is not on screen yet
                window.show()
                window.show_settings('Mascota')
                self.assertTrue(page.preview.frame_timer.isActive())
                page.motion_checkbox.setChecked(False)
                self.assertFalse(page.preview.frame_timer.isActive())  # a still image, like Geko itself
                page.motion_checkbox.setChecked(True)
                window.side_nav.setCurrentRow(0)
                self.assertFalse(page.preview.frame_timer.isActive())  # no animation work for a hidden section

                page.character_combo.setCurrentIndex(page.character_combo.findData('geko'))
                self.assertIn(previewed(), idle_frames('geko'))
            finally:
                self._close(window)

    def test_mascot_section_sets_the_defaults_and_visibility(self):
        from teams_lite.mascot import load_mascot_settings
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            window = self._window(d)
            try:
                page = window.mascot_page
                window.show_settings('Mascota')
                self.assertIs(window.pages.currentWidget(), window.settings_page)
                self.assertIs(window.settings_stack.currentWidget(), page)
                self.assertEqual(page.title_input.text(), 'Reunión rápida')

                page.title_input.setText('Daily ventas')
                page.title_input.editingFinished.emit()
                picker = page.placement_picker
                picker.organization_combo.setCurrentIndex(picker.organization_combo.findData(zenith))
                picker.project_combo.setCurrentIndex(picker.project_combo.findData(crm))
                saved = load_mascot_settings(d)
                self.assertEqual((saved.title, saved.organization_id, saved.project_id), ('Daily ventas', zenith, crm))

                page.show_checkbox.setChecked(False)
                self.assertTrue(window.mascot.isHidden())
                self.assertFalse(load_mascot_settings(d).enabled)
            finally:
                window.close()

            reopened = self._window(d)
            try:
                self.assertTrue(reopened.mascot.isHidden())
                self.assertFalse(reopened.mascot_page.show_checkbox.isChecked())
                self.assertEqual(reopened.mascot_page.title_input.text(), 'Daily ventas')
            finally:
                reopened.close()

    def test_deleting_the_default_organization_moves_the_default_to_the_vault(self):
        from teams_lite.mascot import MascotSettings, load_mascot_settings, save_mascot_settings
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            save_mascot_settings(d, MascotSettings(title='Daily', organization_id=zenith))
            window = self._window(d)
            try:
                admin = window.admin_page
                admin.confirm = lambda *_args: True
                admin.organization_list.setCurrentRow(0)
                admin.delete_organization_button.click()

                saved = load_mascot_settings(d)
                self.assertEqual((saved.title, saved.organization_id), ('Daily', None))
                self.assertEqual(window.mascot_page.placement_picker.organization_combo.currentText(),
                                 'Cofre de reuniones')
            finally:
                window.close()

    def test_mascot_remembers_where_it_was_dropped(self):
        from teams_lite.mascot import load_mascot_settings
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                window.mascot.move(140, 260)
                window.mascot.moved.emit(140, 260)  # end of a drag
                self.assertEqual(load_mascot_settings(d).position, (140, 260))
            finally:
                window.close()
            reopened = self._window(d)
            try:
                self.assertEqual((reopened.mascot.x(), reopened.mascot.y()), (140, 260))
            finally:
                reopened.close()


class MomentHotkeyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _close(self, window):
        if window.recorder is not None:  # never leave a recording open: closing would ask to confirm
            window.stop_recording()
            OcrAttendeeTests._wait_until_stopped(self, window)
        window.close()

    @staticmethod
    def _kinds(window):
        return [event['kind'] for event in window.store.list_events(window.meeting_id)]

    def test_unavailable_hotkey_is_retried_while_recording_and_logged(self):
        attempts = iter([False, False, True])
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app.register_moment_hotkey', side_effect=lambda _handle: next(attempts)), \
             mock.patch('teams_lite.app.unregister_moment_hotkey') as unregister:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
            window.timer.stop()
            try:
                window.start_recording()
                self.assertFalse(window._hotkey_registered)
                self.assertTrue(window._hotkey_retry_timer.isActive())
                self.assertIn('reintentando', window.moment_hint.text())
                self.assertEqual(self._kinds(window).count('moment_hotkey_unavailable'), 1)

                window._hotkey_retry_timer.timeout.emit()  # still taken: logged only once
                self.assertFalse(window._hotkey_registered)
                self.assertEqual(self._kinds(window).count('moment_hotkey_unavailable'), 1)
                window._hotkey_retry_timer.timeout.emit()  # released by the other app
                self.assertTrue(window._hotkey_registered)
                self.assertFalse(window._hotkey_retry_timer.isActive())
                self.assertIn('Atajo global activo', window.moment_hint.text())
                self.assertIn('moment_hotkey_ready', self._kinds(window))

                window.stop_recording()
                OcrAttendeeTests._wait_until_stopped(self, window)
                unregister.assert_called_once()
            finally:
                self._close(window)

    @unittest.skipUnless(sys.platform == 'win32', 'WM_HOTKEY is a Windows message')
    def test_hotkey_press_is_logged_and_marks_a_moment(self):
        import ctypes
        from ctypes import wintypes
        from PySide6.QtCore import QByteArray
        from teams_lite.hotkey import MOMENT_HOTKEY_ID, WM_HOTKEY
        fake_moment = {'offset_seconds': 1.0, 'image': None, 'source': None, 'problem': None, 'note': ''}
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app.register_moment_hotkey', return_value=True), \
             mock.patch('teams_lite.app.unregister_moment_hotkey'), \
             mock.patch('teams_lite.app._confirmation_beep'), \
             mock.patch('teams_lite.app.capture_moment', return_value=fake_moment) as capture:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
            window.timer.stop()
            try:
                window.start_recording()
                self.assertIn('moment_hotkey_ready', self._kinds(window))
                message = wintypes.MSG()
                message.message, message.wParam = WM_HOTKEY, MOMENT_HOTKEY_ID
                handled = window.nativeEvent(QByteArray(b'windows_generic_MSG'), ctypes.addressof(message))
                self.assertEqual(handled, (True, 0))
                self.assertIn('moment_hotkey_pressed', self._kinds(window))
                deadline = time.monotonic() + 2
                while not capture.called and time.monotonic() < deadline:
                    time.sleep(0.01)
                capture.assert_called_once()
                window.stop_recording()
                OcrAttendeeTests._wait_until_stopped(self, window)
            finally:
                self._close(window)


class OcrAttendeeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _wait_until_stopped(self, window):
        deadline = time.monotonic() + 2
        while window.recorder is not None and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)

    def test_ocr_samples_teams_attendees_during_recording(self):
        samplers = []

        class FakeSampler:
            def __init__(self, capture, on_frame, *, interval_seconds):
                self.capture, self.on_frame, self.interval_seconds = capture, on_frame, interval_seconds
                self.started = self.stopped = False
                self.errors = []
                samplers.append(self)

            def start(self):
                self.started = True

            def stop(self):
                self.stopped = True

        with tempfile.TemporaryDirectory() as d, \
             mock.patch("teams_lite.app.Recorder", _FakeRecorder), \
             mock.patch("teams_lite.app.FrameSampler", FakeSampler):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=True))
            window.timer.stop()
            try:
                window.start_recording()
                meeting_id = window.meeting_id
                self.assertEqual(1, len(samplers))
                sampler = samplers[0]
                self.assertTrue(sampler.started)
                self.assertEqual(60, sampler.interval_seconds)

                sampler.on_frame({"names": ["Ana Pérez", "Rodrigo Díaz"]})
                sampler.on_frame({"names": ["ana pérez", "Lucia Gomez"]})
                self.application.processEvents()
                self.assertEqual(
                    ["Ana Pérez", "Rodrigo Díaz", "Lucia Gomez"],
                    load_participants(Path(d) / meeting_id),
                )
                self.assertIn("3 asistentes", window.status_label.text())

                window.stop_recording()
                self._wait_until_stopped(window)
                self.assertTrue(sampler.stopped)
            finally:
                window.close()

    def test_ocr_disabled_starts_no_sampler(self):
        sampler_factory = mock.Mock()
        with tempfile.TemporaryDirectory() as d, \
             mock.patch("teams_lite.app.Recorder", _FakeRecorder), \
             mock.patch("teams_lite.app.FrameSampler", sampler_factory):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
            window.timer.stop()
            try:
                window.start_recording()
                sampler_factory.assert_not_called()
                window.stop_recording()
                self._wait_until_stopped(window)
            finally:
                window.close()

    def test_attendees_are_shown_and_copied_with_the_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Con asistentes')
            storage.finish_meeting(meeting_id)
            meeting_dir = Path(d) / meeting_id
            (meeting_dir / 'transcript.txt').write_text('[00:00:01.000] Local: Hola\n', encoding='utf-8')
            merge_participants(meeting_dir, ['Ana Pérez', 'Rodrigo Díaz'])
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.table.selectRow(0)
                self.application.processEvents()
                self.assertIn('Ana Pérez, Rodrigo Díaz', window.transcript_attendees.text())
                self.assertFalse(window.transcript_attendees.isHidden())

                window.copy_transcript()
                self.assertEqual(
                    'Asistentes (detectados por OCR): Ana Pérez, Rodrigo Díaz\n\n[00:00:01.000] Local: Hola',
                    QApplication.clipboard().text(),
                )
            finally:
                window.close()

    def test_meeting_without_attendees_copies_only_the_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Sin asistentes')
            storage.finish_meeting(meeting_id)
            (Path(d) / meeting_id / 'transcript.txt').write_text('[00:00:01.000] Local: Hola\n', encoding='utf-8')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.table.selectRow(0)
                self.application.processEvents()
                self.assertTrue(window.transcript_attendees.isHidden())
                window.copy_transcript()
                self.assertEqual('[00:00:01.000] Local: Hola', QApplication.clipboard().text())
            finally:
                window.close()


class MinutesUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _meeting_with_transcript(self, d, *, minutes=None):
        storage = Storage(d)
        meeting_id = storage.create_meeting('Comité CRM')
        storage.finish_meeting(meeting_id)
        meeting_dir = Path(d) / meeting_id
        (meeting_dir / 'transcript.txt').write_text('[00:00:01.000] Local: Migramos antes del 30\n', encoding='utf-8')
        merge_participants(meeting_dir, ['Ana Pérez'])
        if minutes is not None:
            (meeting_dir / 'minutes.md').write_text(minutes, encoding='utf-8')
        return meeting_id, meeting_dir

    def _open(self, d, **config):
        window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, **config))
        window.timer.stop()
        window.table.selectRow(0)
        self.application.processEvents()
        return window

    def _wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)

    def test_generate_minutes_uses_selected_cli_and_shows_the_result(self):
        calls = []

        def fake_generate(transcript, meeting_dir, *, cli, meeting_day, people, recorder, sections):
            self.assertEqual([], sections)  # a meeting in the Cofre: the usual sections
            self.assertEqual('', recorder)  # no name set: the transcript says "Local"
            calls.append((transcript, Path(meeting_dir), cli, meeting_day))
            self.assertEqual([], people)  # nobody gathered in Personas yet
            (Path(meeting_dir) / 'minutes.md').write_text('# Minuta\n\n## Decisiones\n- Migrar antes del 30\n', encoding='utf-8')
            return Path(meeting_dir) / 'minutes.md'

        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.generate_minutes', side_effect=fake_generate):
            meeting_id, meeting_dir = self._meeting_with_transcript(d)
            window = self._open(d, minutes_cli='codex')
            try:
                self.assertEqual('codex', window.minutes_cli_combo.currentData())
                self.assertEqual('Generar minuta', window.generate_minutes_button.text())
                window.generate_minutes_button.click()
                self._wait(lambda: window.view_minutes_button.isChecked())

                transcript, called_dir, cli, day = calls[0]
                self.assertEqual('codex', cli)
                from teams_lite.tasks import meeting_day
                # The AI gets the meeting's local day to turn "el viernes" into a date.
                self.assertEqual(meeting_day(Storage(d).get_meeting(meeting_id)['started_utc']), day)
                self.assertEqual(meeting_dir.resolve(), called_dir.resolve())
                self.assertTrue(transcript.startswith('Asistentes (detectados por OCR): Ana Pérez'))
                self.assertIs(window.transcript_stack.currentWidget(), window.minutes_view)
                self.assertIn('Migrar antes del 30', window.minutes_view.toPlainText())
                self.assertIn('Minuta lista', window.status_label.text())
                self.assertEqual('Regenerar minuta', window.generate_minutes_button.text())
                self.assertTrue(window.generate_minutes_button.isEnabled())
            finally:
                window.close()

    def test_an_organization_sets_the_sections_of_its_minutes(self):
        from teams_lite.minutes_templates import load_sections
        received = []
        usual = 'Objetivo\nAsistentes\nTemas tratados\nDecisiones\nTareas\nPendientes'

        def fake_generate(transcript, meeting_dir, *, sections, **_ignored):
            received.append(sections)
            (Path(meeting_dir) / 'minutes.md').write_text('# Minuta\n', encoding='utf-8')
            return Path(meeting_dir) / 'minutes.md'

        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.generate_minutes', side_effect=fake_generate):
            meeting_id, _meeting_dir = self._meeting_with_transcript(d)
            storage = Storage(d)
            acme = storage.create_organization('Acme')
            storage.create_organization('Beta')
            storage.move_meeting(meeting_id, acme, None)
            window = self._open(d)
            try:
                card = window.minutes_template_card
                admin = window.admin_page
                self.assertTrue(admin.isAncestorOf(card))
                self.assertFalse(card.editor.isEnabled())  # nothing to edit until an organization is chosen

                def pick(name):
                    item = admin.organization_list.findItems(name, Qt.MatchFlag.MatchStartsWith)[0]
                    admin.organization_list.setCurrentItem(item)
                    self.application.processEvents()

                pick('Acme')
                self.assertTrue(card.editor.isEnabled())
                self.assertIn('Acme', card.hint.text())
                self.assertEqual(usual, card.editor.toPlainText())  # starts from the usual sections
                card.editor.setPlainText('Objetivo\nRiesgos: riesgos y su mitigación\nPróxima reunión')
                card.save_button.click()
                saved = ['Objetivo', 'Riesgos: riesgos y su mitigación', 'Próxima reunión', 'Decisiones', 'Tareas']
                self.assertEqual(saved, load_sections(d, acme))
                self.assertEqual('\n'.join(saved), card.editor.toPlainText())  # shows what was kept
                self.assertIn('Decisiones y Tareas', window.status_label.text())

                pick('Beta')
                self.assertEqual(usual, card.editor.toPlainText())
                pick('Acme')
                self.assertEqual('\n'.join(saved), card.editor.toPlainText())

                window.side_nav.setCurrentRow(0)
                window.placement_picker.set_placement(acme, None)  # Grabar lists the meetings of Acme
                self.application.processEvents()
                window.table.selectRow(0)
                self.application.processEvents()
                window.generate_minutes_button.click()
                self._wait(lambda: window.view_minutes_button.isChecked())
                self.assertEqual([saved], received)  # the minutes of an Acme meeting use Acme's sections

                pick('Acme')
                card.reset_button.click()
                self.assertEqual([], load_sections(d, acme))
                self.assertEqual(usual, card.editor.toPlainText())
            finally:
                window.close()

    def test_failed_generation_reports_the_error_without_a_modal(self):
        from teams_lite.minutes import MinutesError

        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.generate_minutes', side_effect=MinutesError('claude terminó con error (código 1): not logged in')), \
             mock.patch('teams_lite.app.QMessageBox.warning') as modal:
            self._meeting_with_transcript(d)
            window = self._open(d)
            try:
                window.generate_minutes_button.click()
                self._wait(lambda: window.generate_minutes_button.isEnabled())
                self.assertIn('not logged in', window.status_label.text())
                self.assertIs(window.transcript_stack.currentWidget(), window.transcript_table)
                modal.assert_not_called()
            finally:
                window.close()

    def test_minutes_view_shows_saved_minutes_and_copies_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_transcript(d, minutes='# Minuta guardada\n')
            window = self._open(d)
            try:
                self.assertIs(window.transcript_stack.currentWidget(), window.transcript_table)
                window.view_minutes_button.click()
                self.application.processEvents()
                self.assertIs(window.transcript_stack.currentWidget(), window.minutes_view)
                window.copy_transcript()
                self.assertEqual('# Minuta guardada\n', QApplication.clipboard().text())

                window.view_transcript_button.click()
                self.application.processEvents()
                window.copy_transcript()
                self.assertTrue(QApplication.clipboard().text().endswith('Local: Migramos antes del 30'))
            finally:
                window.close()

    def test_minutes_view_without_minutes_explains_how_to_create_them(self):
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_transcript(d)
            window = self._open(d)
            try:
                window.view_minutes_button.click()
                self.application.processEvents()
                self.assertIs(window.transcript_stack.currentWidget(), window.transcript_placeholder)
                self.assertIn('Generar minuta', window.transcript_placeholder.text())
                self.assertFalse(window.copy_button.isEnabled())
            finally:
                window.close()

    def test_generate_is_disabled_without_a_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.finish_meeting(storage.create_meeting('Sin transcripción'))
            window = self._open(d)
            try:
                self.assertFalse(window.generate_minutes_button.isEnabled())
            finally:
                window.close()


class FakeChatSession:
    """Stands in for the CLI: answers instantly, fails for the question 'falla'.

    A question starting with 'lento' streams like the real CLI: it reports progress, waits for
    `step`, reports more, and answers once `done` is set.
    """

    sessions = []
    step = done = None

    def __init__(self, workspace, cli, *, session=None, **_kwargs):
        self.workspace, self.cli, self.questions = workspace, cli, []
        self.resumed, self.session_id = session, session
        self.restarted = False
        FakeChatSession.sessions.append(self)

    def ask(self, question, on_progress=None):
        from teams_lite.chat import ChatError
        if question == 'falla':
            raise ChatError("No se encontró la CLI 'claude' en el PATH; instálala e inicia sesión.")
        if question.startswith('lento'):
            on_progress('status', 'Leyendo minutes.md…')
            on_progress('text', 'Se acordó')
            on_progress('text', 'Se acordó migrar')
            FakeChatSession.step.wait(5)
            on_progress('status', 'Buscando en los archivos…')
            on_progress('text', 'Se acordó migrar en enero')
            FakeChatSession.done.wait(5)
        if question == 'sesión perdida' and self.resumed:  # the saved session no longer exists
            self.restarted, self.session_id = True, None
        self.questions.append(question)
        self.session_id = self.session_id or f'fake-session-{len(FakeChatSession.sessions):04d}'
        return f'Respuesta {len(self.questions)} a {question}'


class ChatUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    _meeting_with_transcript = MinutesUiTests._meeting_with_transcript
    _open = MinutesUiTests._open
    _click_card = staticmethod(lambda page, label: LibraryUiTests._click_card(page, label))

    _wait = MinutesUiTests._wait

    def setUp(self):
        FakeChatSession.sessions = []
        patcher = mock.patch('teams_lite.chat_ui.ChatSession', FakeChatSession)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _ask(self, panel, question):
        panel.input.setText(question)
        panel.send_button.click()
        self._wait(lambda: not panel.busy)

    def test_meeting_chat_tab_answers_inside_the_app_and_keeps_the_conversation(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('subprocess.Popen') as popen:
            meeting_id, _ = self._meeting_with_transcript(d, minutes='# Minuta\nMigrar antes del 30\n')
            window = self._open(d, minutes_cli='codex')
            try:
                panel = window.chat_panel
                self.assertEqual(window.view_chat_button.text(), 'Chat con IA')
                window.view_chat_button.click()
                self.assertIs(window.transcript_stack.currentWidget(), panel)
                self.assertTrue(window.recording_page.isAncestorOf(panel))  # part of the app window

                self._ask(panel, '¿Qué se acordó?')
                self._ask(panel, '¿Cuándo?')

                [session] = FakeChatSession.sessions
                self.assertEqual(session.cli, 'codex')
                self.assertEqual(Path(session.workspace), Path(d).resolve() / '.chat' / f'meeting-{meeting_id}')
                copied = Path(session.workspace) / 'meetings' / meeting_id / 'minutes.md'
                self.assertIn('Migrar antes del 30', copied.read_text(encoding='utf-8'))
                self.assertEqual(session.questions, ['¿Qué se acordó?', '¿Cuándo?'])
                history = panel.history.toPlainText()
                self.assertIn('¿Qué se acordó?', history)
                self.assertIn('Respuesta 2 a ¿Cuándo?', history)
                self.assertEqual(panel.input.text(), '')
                popen.assert_not_called()  # no terminal or other window is opened
                self.assertTrue(window.copy_button.isEnabled())
                self.assertIn('Respuesta 1', window._current_export())
            finally:
                window.close()

    def test_conversation_survives_a_restart_and_resumes_the_same_session(self):
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_transcript(d, minutes='# Minuta' + chr(10))
            window = self._open(d, minutes_cli='codex')
            try:
                window.view_chat_button.click()
                self._ask(window.chat_panel, 'Pregunta A')
            finally:
                window.close()

            window = self._open(d)  # restarted, with Claude selected this time
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self.assertIn('Respuesta 1 a Pregunta A', panel.history.toPlainText())
                self.assertIn('Codex', panel.scope_label.text())
                self.assertTrue(panel.new_button.isEnabled())
                self._ask(panel, 'Pregunta B')

                first, second = FakeChatSession.sessions
                self.assertEqual((second.cli, second.resumed), ('codex', first.session_id))
                self.assertEqual(second.questions, ['Pregunta B'])
                self.assertIn('Respuesta 1 a Pregunta B', panel.history.toPlainText())

                panel.new_button.click()  # starts over and forgets the saved conversation
            finally:
                window.close()

            window = self._open(d)
            try:
                window.view_chat_button.click()
                self.assertNotIn('Pregunta', window.chat_panel.history.toPlainText())
            finally:
                window.close()

    def test_suggested_questions_are_asked_with_one_click(self):
        from teams_lite.chat_ui import SUGGESTED_QUESTIONS
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_transcript(d)
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                labels = [button.text() for button in panel.suggestion_buttons]
                self.assertEqual(labels, ['Tareas por persona', 'Decisiones tomadas', 'Pendientes sin dueño'])
                self.assertTrue(all(button.isEnabled() for button in panel.suggestion_buttons))

                panel.suggestion_buttons[1].click()
                self._wait(lambda: not panel.busy)

                [session] = FakeChatSession.sessions
                self.assertEqual(session.questions, [SUGGESTED_QUESTIONS[1][1]])
                self.assertIn('Respuesta 1', panel.history.toPlainText())
            finally:
                window.close()

    def test_suggested_questions_are_off_when_there_is_nothing_to_ask_about(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.finish_meeting(storage.create_meeting('Vacía'))
            window = self._open(d)
            try:
                window.view_chat_button.click()
                self.assertFalse(any(button.isEnabled() for button in window.chat_panel.suggestion_buttons))
            finally:
                window.close()

    def test_deleting_a_meeting_while_its_chat_answers_never_saves_that_conversation_again(self):
        FakeChatSession.step, FakeChatSession.done = threading.Event(), threading.Event()
        with tempfile.TemporaryDirectory() as d:
            meeting_id, _ = self._meeting_with_transcript(d, minutes='# Minuta')
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                panel.input.setText('lento')
                panel.send_button.click()
                self._wait(lambda: panel._conversations[f'meeting-{meeting_id}'].partial)

                window._confirm_delete = lambda _title: True
                window.delete_button.click()
                FakeChatSession.step.set()
                FakeChatSession.done.set()
                self._wait(lambda: f'meeting-{meeting_id}' not in panel._busy)

                self.assertFalse((Path(d) / '.chat' / f'meeting-{meeting_id}').exists())
                self.assertFalse(conversation_path(d, f'meeting-{meeting_id}').exists())
                self.assertNotIn(f'meeting-{meeting_id}', panel._conversations)
            finally:
                FakeChatSession.step.set()
                FakeChatSession.done.set()
                window.close()

    def test_a_lost_saved_session_is_replaced_and_the_user_is_told(self):
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_transcript(d, minutes='# Minuta')
            window = self._open(d)
            try:
                window.view_chat_button.click()
                self._ask(window.chat_panel, 'Pregunta A')
            finally:
                window.close()

            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'sesión perdida')
                self.assertIn('Respuesta 1 a sesión perdida', panel.history.toPlainText())
                self.assertIn('no recuerda', panel.notice.text())
                self.assertIn('Pregunta A', panel.history.toPlainText())  # the history on screen stays
                self._ask(panel, 'Otra')
                self.assertNotIn('no recuerda', panel.notice.text())  # told once
            finally:
                window.close()

    def test_deleting_a_meeting_removes_its_chat_copies_and_conversation(self):
        with tempfile.TemporaryDirectory() as d:
            meeting_id, _ = self._meeting_with_transcript(d, minutes='# Minuta\nSecreto\n')
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, '¿Qué se acordó?')
                workspace = Path(d).resolve() / '.chat' / f'meeting-{meeting_id}'
                self.assertTrue((workspace / 'meetings' / meeting_id / 'minutes.md').is_file())

                window._confirm_delete = lambda _title: True
                window.delete_button.click()

                self.assertFalse(workspace.exists())
                self.assertFalse(any(Path(d, '.chat').rglob('minutes.md')))
                self.assertFalse(conversation_path(d, f'meeting-{meeting_id}').exists())
            finally:
                window.close()

    def test_meeting_without_minutes_or_transcript_explains_it_in_the_chat_tab(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.finish_meeting(storage.create_meeting('Vacía'))
            window = self._open(d)
            try:
                window.view_chat_button.click()
                panel = window.chat_panel
                self.assertFalse(panel.input.isEnabled())
                self.assertFalse(panel.send_button.isEnabled())
                self.assertIn('transcripciones ni minutas', panel.notice.text())
            finally:
                window.close()

    def test_meeting_with_only_a_transcript_can_be_asked_about(self):
        with tempfile.TemporaryDirectory() as d:
            meeting_id, _ = self._meeting_with_transcript(d)
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self.assertTrue(panel.input.isEnabled())
                self._ask(panel, '¿Qué se dijo?')
                [session] = FakeChatSession.sessions
                copied = Path(session.workspace) / 'meetings' / meeting_id / 'transcript.txt'
                self.assertIn('Migramos antes del 30', copied.read_text(encoding='utf-8'))
            finally:
                window.close()

    def test_minutes_generated_mid_conversation_reach_the_next_question(self):
        with tempfile.TemporaryDirectory() as d:
            meeting_id, meeting_dir = self._meeting_with_transcript(d)
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'Primera')
                (meeting_dir / 'minutes.md').write_text('# Minuta' + chr(10) + 'Nueva decisión' + chr(10), encoding='utf-8')
                self._ask(panel, 'Segunda')

                [session] = FakeChatSession.sessions  # same conversation, same CLI session
                self.assertEqual(session.questions, ['Primera', 'Segunda'])
                copied = Path(session.workspace) / 'meetings' / meeting_id / 'minutes.md'
                self.assertIn('Nueva decisión', copied.read_text(encoding='utf-8'))
            finally:
                window.close()

    def test_each_meeting_keeps_its_own_conversation_and_new_conversation_starts_over(self):
        with tempfile.TemporaryDirectory() as d:
            first, _ = self._meeting_with_transcript(d, minutes='# Minuta A\n')
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'Pregunta A')
                panel.new_button.click()
                self.assertNotIn('Pregunta A', panel.history.toPlainText())
                self._ask(panel, 'Pregunta B')

                self.assertEqual(len(FakeChatSession.sessions), 2)
                self.assertEqual(FakeChatSession.sessions[1].questions, ['Pregunta B'])
            finally:
                window.close()

    def test_failed_answer_is_shown_in_the_panel_without_a_dialog(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.app.QMessageBox.warning') as modal:
            self._meeting_with_transcript(d, minutes='# Minuta\n')
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'falla')
                self.assertIn('No se encontró la CLI', panel.notice.text())
                self.assertTrue(panel.input.isEnabled())
                modal.assert_not_called()
            finally:
                window.close()

    def _stream(self):
        FakeChatSession.step, FakeChatSession.done = threading.Event(), threading.Event()
        self.addCleanup(FakeChatSession.done.set)  # never leave a worker waiting
        self.addCleanup(FakeChatSession.step.set)

    def test_answer_appears_while_it_is_written_with_elapsed_time_and_activity(self):
        self._stream()
        with tempfile.TemporaryDirectory() as d:
            meeting_id, _ = self._meeting_with_transcript(d, minutes='# Minuta\n')
            window = self._open(d, minutes_cli='claude')
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                now = [100.0]
                panel._clock = lambda: now[0]
                panel.input.setText('lento')
                panel.send_button.click()

                self._wait(lambda: 'Se acordó migrar' in panel.history.toPlainText())
                self.assertIn('Se acordó migrar', panel.history.toPlainText())
                self.assertEqual(panel.notice.text(), 'Claude está respondiendo… 0 s · Leyendo minutes.md…')
                now[0] = 107.4
                self._wait(lambda: '7 s' in panel.notice.text())  # updated every second
                self.assertEqual(panel.notice.text(), 'Claude está respondiendo… 7 s · Leyendo minutes.md…')
                FakeChatSession.step.set()
                self._wait(lambda: 'Buscando' in panel.notice.text())
                self.assertIn('Claude está respondiendo… 7 s · Buscando en los archivos…', panel.notice.text())
                self._wait(lambda: 'en enero' in panel.history.toPlainText())
                self.assertNotIn('Se acordó', window._current_export())  # provisional: not exported
                saved = conversation_path(d, f'meeting-{meeting_id}')
                self.assertFalse(saved.exists())  # nor saved

                FakeChatSession.done.set()
                self._wait(lambda: not panel.busy)
                history = panel.history.toPlainText()
                self.assertIn('Respuesta 1 a lento', history)
                self.assertNotIn('Se acordó', history)  # the final answer replaced the provisional one
                self.assertNotIn('respondiendo', panel.notice.text())
                self.assertFalse(panel._ticker.isActive())
                self.assertIn('Respuesta 1 a lento', saved.read_text(encoding='utf-8'))
                self.assertNotIn('Se acordó', saved.read_text(encoding='utf-8'))
            finally:
                window.close()

    def test_progress_of_another_meeting_does_not_disturb_the_visible_one(self):
        self._stream()
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_transcript(d, minutes='# Minuta A\n')
            self._meeting_with_transcript(d, minutes='# Minuta B\n')
            window = self._open(d, minutes_cli='claude')
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                streaming = panel._scope
                panel.input.setText('lento')
                panel.send_button.click()
                self._wait(lambda: 'Se acordó migrar' in panel.history.toPlainText())

                window.table.selectRow(1)
                self._wait(lambda: panel._scope != streaming)
                self.assertNotEqual(panel._scope, streaming)
                FakeChatSession.step.set()
                self._wait(lambda: panel._conversations[streaming].partial == 'Se acordó migrar en enero')
                self.application.processEvents()
                self.assertNotIn('Se acordó', panel.history.toPlainText())
                self.assertNotIn('respondiendo', panel.notice.text())
                self.assertTrue(panel.input.isEnabled())  # only the streaming conversation waits

                window.table.selectRow(0)
                self._wait(lambda: panel._scope == streaming)
                self.assertIn('Se acordó migrar en enero', panel.history.toPlainText())
                self.assertIn('Buscando en los archivos…', panel.notice.text())
                FakeChatSession.done.set()
                self._wait(lambda: not panel.busy)
                self.assertIn('Respuesta 1 a lento', panel.history.toPlainText())
            finally:
                window.close()

    def test_project_chat_panel_opens_next_to_the_meetings_in_vista_previa(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            with_minutes = storage.create_meeting('Kickoff', organization_id=zenith, project_id=crm)
            storage.create_meeting('Daily', organization_id=zenith, project_id=crm)
            other = storage.create_meeting('Suelta')
            for meeting_id in (with_minutes, other):
                (Path(d) / meeting_id / 'minutes.md').write_text('# Minuta\n', encoding='utf-8')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                page = window.preview_page
                window.side_nav.setCurrentRow(1)
                self.assertTrue(page.chat_button.isHidden())
                self._click_card(page, 'Zenith')
                self.assertTrue(page.chat_button.isHidden())
                self._click_card(page, 'CRM')
                self.assertFalse(page.chat_button.isHidden())
                self.assertTrue(page.chat_panel.isHidden())

                page.chat_button.click()
                self.assertFalse(page.chat_panel.isHidden())
                self.assertTrue(page.isAncestorOf(page.chat_panel))
                page.chat_panel.cli_combo.setCurrentIndex(page.chat_panel.cli_combo.findData('claude'))
                self._ask(page.chat_panel, '¿Qué pasó en el proyecto?')

                [session] = FakeChatSession.sessions
                self.assertEqual(session.cli, 'claude')
                self.assertEqual(Path(session.workspace).parent, Path(d).resolve() / '.chat')
                self.assertEqual([p.name for p in (Path(session.workspace) / 'meetings').iterdir()], [with_minutes])
                self.assertIn('Zenith › CRM', (Path(session.workspace) / 'CLAUDE.md').read_text(encoding='utf-8'))

                page.go_to_level(0)
                self.assertTrue(page.chat_panel.isHidden())
            finally:
                window.close()

    def test_project_chat_without_minutes_explains_why(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.create_meeting('Suelta')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                page = window.preview_page
                self._click_card(page, 'Cofre de reuniones')
                page.chat_button.click()
                self.assertIn('minuta', page.chat_panel.notice.text())
                self.assertFalse(page.chat_panel.send_button.isEnabled())
                self.assertEqual(FakeChatSession.sessions, [])
            finally:
                window.close()

    def _meeting_with_lines(self, d):
        meeting_id, meeting_dir = self._meeting_with_transcript(d, minutes='# Minuta\n')
        (meeting_dir / 'transcript.txt').write_text(
            '[00:00:01.000] Local: Hola\n[00:12:30.000] Remoto: Migramos en enero\n[00:20:00.000] Local: Cierre\n',
            encoding='utf-8')
        return meeting_id, meeting_dir

    def _selected_transcript_text(self, window):
        rows = window.transcript_table.selectionModel().selectedRows()
        self.assertEqual(len(rows), 1)
        return window.transcript_table.item(rows[0].row(), 2).text()

    def test_answer_timestamps_jump_to_the_transcript_line(self):
        with tempfile.TemporaryDirectory() as d:
            self._meeting_with_lines(d)
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'cita [00:12:34]')

                html = panel.history.toHtml()
                self.assertEqual(html.count('href="ts:754"'), 1)  # the answer, never the question
                self.assertIn('Respuesta 1 a cita [00:12:34]', panel.history.toPlainText())
                self.assertIn('Respuesta 1 a cita [00:12:34]', window._current_export())
                self.assertNotIn('ts:', window._current_export())  # Copiar/Descargar keep the plain text

                panel.history.anchorClicked.emit(QUrl('ts:754'))
                self.assertTrue(window.view_transcript_button.isChecked())
                self.assertIs(window.transcript_stack.currentWidget(), window.transcript_table)
                self.assertEqual(self._selected_transcript_text(window), 'Migramos en enero')

                window.view_chat_button.click()
                panel.history.anchorClicked.emit(QUrl('ts:0'))  # before the first line: the first line
                self.assertTrue(window.view_transcript_button.isChecked())
                self.assertEqual(self._selected_transcript_text(window), 'Hola')
            finally:
                window.close()

    def test_other_links_in_the_chat_do_nothing(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('PySide6.QtGui.QDesktopServices.openUrl') as open_url:
            self._meeting_with_lines(d)
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'cita [00:12:34]')
                self.assertFalse(panel.history.openLinks())  # a click never navigates the history itself

                panel.history.anchorClicked.emit(QUrl('https://example.com'))
                panel.history.anchorClicked.emit(QUrl('file:///C:/Windows'))

                self.assertTrue(window.view_chat_button.isChecked())
                self.assertIn('Respuesta 1', panel.history.toPlainText())  # the history was not navigated away
                open_url.assert_not_called()
            finally:
                window.close()

    def test_timestamp_without_a_transcript_only_explains(self):
        with tempfile.TemporaryDirectory() as d:
            _, meeting_dir = self._meeting_with_transcript(d, minutes='# Minuta\n')
            (meeting_dir / 'transcript.txt').unlink()
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                self._ask(panel, 'cita [00:12:34]')

                panel.history.anchorClicked.emit(QUrl('ts:754'))

                self.assertTrue(window.view_chat_button.isChecked())
                self.assertIn('transcripción', window.status_label.text())
            finally:
                window.close()

    def test_provisional_answer_links_its_timestamps_too(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class Streaming(FakeChatSession):
            def ask(self, question, on_progress=None):
                on_progress('text', 'Se dijo en [00:12:34]')
                release.wait(5)
                return 'Se dijo en [00:12:34].'

        with tempfile.TemporaryDirectory() as d, mock.patch('teams_lite.chat_ui.ChatSession', Streaming):
            self._meeting_with_lines(d)
            window = self._open(d)
            try:
                panel = window.chat_panel
                window.view_chat_button.click()
                panel.input.setText('¿Cuándo?')
                panel.send_button.click()
                self._wait(lambda: 'href="ts:754"' in panel.history.toHtml())
                self.assertIn('href="ts:754"', panel.history.toHtml())
                release.set()
                self._wait(lambda: not panel.busy)
            finally:
                release.set()
                window.close()

    def test_project_chat_leaves_timestamps_as_plain_text(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            meeting_id = storage.create_meeting('Kickoff', organization_id=zenith, project_id=crm)
            (Path(d) / meeting_id / 'minutes.md').write_text('# Minuta\n', encoding='utf-8')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                page = window.preview_page
                window.side_nav.setCurrentRow(1)
                self._click_card(page, 'Zenith')
                self._click_card(page, 'CRM')
                page.chat_button.click()
                self._ask(page.chat_panel, 'cita [00:12:34]')

                self.assertIn('Respuesta 1 a cita [00:12:34]', page.chat_panel.history.toPlainText())
                self.assertNotIn('ts:', page.chat_panel.history.toHtml())
            finally:
                window.close()


class UiPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_stylesheet_never_declares_font_fallback_lists(self):
        # 'font-family: "Cascadia Mono", "Consolas"' made Qt load its whole font database:
        # +230 MB of RAM when the window was shown, versus +14 MB with a single installed family.
        import re
        from PySide6.QtGui import QFontDatabase

        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                stylesheet = window.styleSheet()
                families = re.findall(r'font-family:\s*([^;]+);', stylesheet)
                self.assertTrue(families)
                platform_has_fonts = bool(QFontDatabase.families())
                for declaration in families:
                    self.assertNotIn(',', declaration, f'fallback list in stylesheet: {declaration}')
                    if platform_has_fonts:  # the offscreen test platform ships almost no fonts
                        self.assertTrue(QFontDatabase.hasFamily(declaration.strip().strip('"')), declaration)
            finally:
                window.close()

    def test_meeting_list_is_painted_not_built_from_widgets(self):
        # One widget per meeting (4 styled labels each) took ~13 ms per row: 300 meetings = 4 s at startup.
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            for index in range(5):
                storage.finish_meeting(storage.create_meeting(f'Reunión {index}'))
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                self.assertEqual(5, window.table.rowCount())
                self.assertTrue(all(window.table.cellWidget(row, 0) is None for row in range(5)))
                meeting = window.table.item(0, 0).data(Qt.ItemDataRole.UserRole + 1)
                self.assertEqual('completed', meeting['status'])
                self.assertTrue(meeting['title'].startswith('Reunión'))
                self.assertIsNotNone(window.table.itemDelegateForColumn(0))
                pixmap = window.table.viewport().grab()  # painting must not raise
                self.assertFalse(pixmap.isNull())
            finally:
                window.close()

    def test_transcript_rows_fit_their_text_without_per_cell_measuring(self):
        from PySide6.QtWidgets import QHeaderView

        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Larga')
            storage.finish_meeting(meeting_id)
            long_text = 'palabra ' * 120
            (Path(d) / meeting_id / 'transcript.txt').write_text(
                f'[00:00:01.000 - 00:00:02.000] Local: Hola\n[00:00:03.000 - 00:00:30.000] Local: {long_text}\n',
                encoding='utf-8',
            )
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.resize(1200, 900)  # two-column layout: the transcript takes the right half
            window.show()
            try:
                window.table.selectRow(0)
                settle = time.monotonic() + 0.4  # first layout gives the text column its real width
                while time.monotonic() < settle:
                    self.application.processEvents()
                    time.sleep(0.02)
                header = window.transcript_table.verticalHeader()
                self.assertNotEqual(QHeaderView.ResizeMode.ResizeToContents, header.sectionResizeMode(0))
                short, long = window.transcript_table.rowHeight(0), window.transcript_table.rowHeight(1)
                self.assertGreater(long, short * 2)  # the long turn wraps onto several lines

                # Wider window: the long turn wraps onto fewer lines once resizing stops. (Widening,
                # because the offscreen test platform measures fonts wider than Windows and its
                # minimum content width exceeds small windows.)
                window.resize(1800, 900)
                deadline = time.monotonic() + 2
                while window.transcript_table.rowHeight(1) >= long and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.02)
                self.assertLess(window.transcript_table.rowHeight(1), long)
            finally:
                window.close()


class TranscriptionSpeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_app_transcribes_only_the_speech(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.transcribe_recordings', return_value=[]) as transcribe:
            meeting_id = Storage(d).create_meeting('Velocidad')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.store.list_segments = lambda _id: [
                {'path': 'mic.wav', 'kind': 'microphone', 'started_monotonic': 1.0, 'status': 'finalized'},
            ]
            try:
                window._transcribe_meeting(meeting_id)
                self.assertTrue(transcribe.call_args.kwargs['skip_silence'])
            finally:
                window.close()


    def test_the_microphone_is_labelled_with_the_name_set_in_grabar(self):
        from teams_lite.speakers import load_local_name
        with tempfile.TemporaryDirectory() as d,              mock.patch('teams_lite.app.transcribe_recordings', return_value=[]) as transcribe:
            meeting_id = Storage(d).create_meeting('Nombre')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.store.list_segments = lambda _id: [
                {'path': 'mic.wav', 'kind': 'microphone', 'started_monotonic': 1.0, 'status': 'finalized'},
            ]
            try:
                self.assertEqual('', window.local_name_input.text())
                self.assertEqual('Local', window.local_name_input.placeholderText())
                window._transcribe_meeting(meeting_id)
                self.assertEqual({}, transcribe.call_args.kwargs['speaker_mapping'])  # "Local" until set
                window.local_name_input.setText('  Bastián ')
                window.local_name_input.editingFinished.emit()
                self.assertEqual('Bastián', load_local_name(d))
                window._transcribe_meeting(meeting_id)
                self.assertEqual({'local': 'Bastián'}, transcribe.call_args.kwargs['speaker_mapping'])
            finally:
                window.close()
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                self.assertEqual('Bastián', window.local_name_input.text())  # kept for the next session
            finally:
                window.close()


class TranscriptionProgressUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _card(self, window, meeting_id):
        for row in range(window.table.rowCount()):
            item = window.table.item(row, 0)
            if item.data(Qt.ItemDataRole.UserRole) == meeting_id:
                return item.data(_MEETING_ROLE)
        raise AssertionError(f"no card for {meeting_id}")

    def test_card_shows_transcription_progress_until_it_finishes(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Progreso')
            storage.finish_meeting(meeting_id)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.store.list_segments = lambda _id: [
                {'path': 'mic.wav', 'kind': 'microphone', 'started_monotonic': 1.0, 'status': 'finalized'},
            ]
            seen = []

            def transcribe(sources, **kwargs):
                kwargs['progress'](0.25)
                kwargs['progress'](0.251)  # same whole percent: no extra repaint
                kwargs['progress'](0.5)
                seen.append(self._card(window, meeting_id)['transcription_progress'])
                return []

            try:
                with mock.patch('teams_lite.app.transcribe_recordings', side_effect=transcribe), \
                        mock.patch('teams_lite.app.export_transcript'):
                    window._transcribe_meeting(meeting_id)
                self.assertEqual([0.5], seen)
                self.assertIsNone(self._card(window, meeting_id).get('transcription_progress'))
            finally:
                window.close()

    def test_failed_transcription_clears_the_progress(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Falla')
            storage.finish_meeting(meeting_id)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.store.list_segments = lambda _id: [
                {'path': 'mic.wav', 'kind': 'microphone', 'started_monotonic': 1.0, 'status': 'finalized'},
            ]

            def transcribe(sources, **kwargs):
                kwargs['progress'](0.3)
                raise RuntimeError('modelo roto')

            try:
                with mock.patch('teams_lite.app.transcribe_recordings', side_effect=transcribe), \
                        mock.patch.object(window, '_show_error'):
                    window._transcribe_meeting(meeting_id)
                self.assertIsNone(self._card(window, meeting_id).get('transcription_progress'))
            finally:
                window.close()


class UpdateBannerUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_banner_offers_the_new_version_and_downloads_the_installer(self):
        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                self.assertTrue(window.update_banner.isHidden())
                window.show_update(UpdateInfo('0.2.0', 'https://example/page', 'https://example/setup.exe'))
                self.assertFalse(window.update_banner.isHidden())
                self.assertIn('0.2.0', window.update_text.text())
                with mock.patch('teams_lite.app.QDesktopServices.openUrl') as open_url:
                    window.update_button.click()
                self.assertEqual('https://example/setup.exe', open_url.call_args.args[0].toString())
                window.update_dismiss_button.click()
                self.assertTrue(window.update_banner.isHidden())
            finally:
                window.close()

    VERIFIED = UpdateInfo('0.2.0', 'https://example/page', 'https://example/setup.exe',
                          __import__('hashlib').sha256(b'x').hexdigest(),  # what the fake download writes
                          '## Novedades\n- Repaso antes de la reunión')

    def _window(self, d):
        window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
        window.timer.stop()
        return window

    def _wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def _downloaded(self, d):
        def fake_download(info, folder, *, progress):
            progress(50, 100)
            path = Path(folder) / 'TeamsLite-Setup-0.2.0.exe'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'x')
            (Path(folder) / 'novedades-0.2.0.md').write_text(info.notes, encoding='utf-8')
            return path
        return fake_download

    def test_a_verified_update_downloads_in_the_background_and_restarts_into_it(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('teams_lite.app.download_update', side_effect=self._downloaded(d)) as download, \
                mock.patch('teams_lite.app.start_installer') as start:
            window = self._window(d)
            try:
                window.show_update(self.VERIFIED)
                self.assertIn('Descargando', window.update_text.text())
                self.assertTrue(window.update_button.isHidden())  # nothing to click while it downloads
                self._wait(lambda: not window.update_button.isHidden())
                self.assertEqual((Path(d) / '.updates').resolve(), Path(download.call_args.args[1]).resolve())
                self.assertEqual('Reiniciar y actualizar', window.update_button.text())
                self.assertIn('se instala sola al cerrar', window.update_text.text())

                window.update_notes_button.click()
                self.assertIn('Repaso antes de la reunión', window._notes_dialog.findChild(QTextBrowser).toPlainText())
                window._notes_dialog.close()

                window.recorder = mock.Mock()
                window.update_button.click()
                start.assert_not_called()  # never while recording
                self.assertIn('Detén la grabación', window.status_label.text())
                window.recorder = None
                window._busy = True
                window.update_button.click()
                start.assert_not_called()  # nor while a transcription runs
                self.assertIn('termine la transcripción', window.status_label.text())
                window._busy = False

                window.update_button.click()
                command = start.call_args.args[0]
                self.assertEqual((Path(d) / '.updates' / 'TeamsLite-Setup-0.2.0.exe').resolve(), Path(command[0]).resolve())
                self.assertIn('/VERYSILENT', command)
                self.assertIn('/RELAUNCH=1', command)
                self.assertFalse(window.isVisible())
                start.assert_called_once()  # closing after it does not start a second install
            finally:
                window.close()
            self.assertTrue((Path(d) / '.updates' / 'installing.json').is_file())

    def test_closing_installs_a_ready_update_without_reopening(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('teams_lite.app.download_update', side_effect=self._downloaded(d)), \
                mock.patch('teams_lite.app.start_installer') as start:
            window = self._window(d)
            window.show_update(self.VERIFIED)
            self._wait(lambda: not window.update_button.isHidden())
            window.close()
            command = start.call_args.args[0]
            self.assertIn('/VERYSILENT', command)
            self.assertNotIn('/RELAUNCH=1', command)

    def test_an_installer_changed_after_its_download_is_never_run(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('teams_lite.app.download_update', side_effect=self._downloaded(d)), \
                mock.patch('teams_lite.app.start_installer') as start:
            window = self._window(d)
            try:
                window.show_update(self.VERIFIED)
                self._wait(lambda: not window.update_button.isHidden())
                (Path(d) / '.updates' / 'TeamsLite-Setup-0.2.0.exe').write_bytes(b'swapped')
                window.update_button.click()
                start.assert_not_called()
                self.assertIn('cambió', window.status_label.text())
            finally:
                window.close()
            start.assert_not_called()  # closing does not run it either

    def test_a_failed_download_falls_back_to_the_browser(self):
        from teams_lite.updates import UpdateError
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('teams_lite.app.download_update', side_effect=UpdateError('El instalador no coincide.')), \
                mock.patch('teams_lite.app.start_installer') as start:
            window = self._window(d)
            try:
                window.show_update(self.VERIFIED)
                self._wait(lambda: not window.update_button.isHidden())
                self.assertIn('El instalador no coincide.', window.update_text.text())
                self.assertEqual('Descargar actualización', window.update_button.text())
                with mock.patch('teams_lite.app.QDesktopServices.openUrl') as open_url:
                    window.update_button.click()
                self.assertEqual('https://example/setup.exe', open_url.call_args.args[0].toString())
            finally:
                window.close()
            start.assert_not_called()

    def test_the_first_launch_of_the_new_version_shows_whats_new_once(self):
        from teams_lite import __version__
        from teams_lite.updates import mark_installing
        with tempfile.TemporaryDirectory() as d:
            updates = Path(d) / '.updates'
            updates.mkdir()
            (updates / f'novedades-{__version__}.md').write_text('## Novedades\n- Tareas por responsable',
                                                                 encoding='utf-8')
            mark_installing(updates, __version__)
            window = self._window(d)
            try:
                window.show_whats_new_if_updated()
                dialog = window._notes_dialog
                self.assertEqual(f'Novedades de Zenith Meet {__version__}', dialog.windowTitle())
                self.assertIn('Tareas por responsable', dialog.findChild(QTextBrowser).toPlainText())
                dialog.close()
                window._notes_dialog = None
                window.show_whats_new_if_updated()
                self.assertIsNone(window._notes_dialog)
            finally:
                window.close()

    def test_creating_the_window_never_checks_for_updates(self):
        # Only main() checks, so tests and other embedders never reach the network.
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('teams_lite.app.check_for_update') as check:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.close()
        check.assert_not_called()


class AudioWarningUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_recovered_audio_problems_are_shown_while_recording(self):
        class WarningRecorder(_FakeRecorder):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.warnings = []

        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', WarningRecorder), \
             mock.patch('teams_lite.app.QMessageBox.warning'):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.start_recording()
                window._refresh()
                self.assertIn('Grabando', window.status_label.text())

                window.recorder.warnings.append('loopback: cambió el dispositivo predeterminado; se sigue grabando en el nuevo.')
                window._refresh()
                self.assertIn('cambió el dispositivo', window.status_label.text())

                window._set_status('Otro mensaje')
                window._refresh()  # the same warning is not repeated on every tick
                self.assertEqual('Otro mensaje', window.status_label.text())

                window.stop_recording()
                deadline = time.monotonic() + 2
                while window.recorder is not None and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.01)
            finally:
                window.close()


class MomentUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        # A failing assertion mid-recording must fail the test, not block on a modal dialog offscreen.
        patcher = mock.patch('teams_lite.app.QMessageBox.warning')
        patcher.start()
        self.addCleanup(patcher.stop)

    def _wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)

    def _fake_capture_moment(self, calls):
        from teams_lite.moments import capture_moment

        def fake(meeting_dir, recording_origin, *, note, title_hint):
            calls.append({"note": note, "title_hint": title_hint})
            return capture_moment(
                meeting_dir,
                recording_origin,
                note=note,
                capture=lambda *args, **kwargs: (_ for _ in ()).throw(TeamsWindowMinimized("Teams está minimizado")),
                screen_capture=None,  # never screenshot the real desktop from a test
            )

        return fake

    def test_mark_moment_button_records_note_while_recording(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app.capture_moment', side_effect=self._fake_capture_moment(calls)):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                self.assertFalse(window.mark_moment_button.isEnabled())
                window.start_recording()
                self.assertTrue(window.mark_moment_button.isEnabled())
                window.moment_note_input.setText('Presupuesto aprobado')
                window.mark_moment_button.click()
                self._wait(lambda: 'Momento 1' in window.status_label.text())

                self.assertEqual([{'note': 'Presupuesto aprobado', 'title_hint': 'Microsoft Teams'}], calls)
                self.assertEqual('', window.moment_note_input.text())
                self.assertIn('minimizado', window.status_label.text())
                self.assertEqual(['Presupuesto aprobado'], [m['note'] for m in load_moments(Path(d) / window.meeting_id)])

                window.stop_recording()
                deadline = time.monotonic() + 2
                while window.recorder is not None and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.01)
                self.assertFalse(window.mark_moment_button.isEnabled())
            finally:
                window.close()

    @unittest.skipUnless(sys.platform == 'win32', 'global hotkeys are Windows specific')
    def test_global_hotkey_message_marks_a_moment_without_note(self):
        import ctypes
        from ctypes import wintypes
        from teams_lite.hotkey import MOMENT_HOTKEY_ID, WM_HOTKEY

        calls = []
        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app.capture_moment', side_effect=self._fake_capture_moment(calls)):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                msg = wintypes.MSG()
                msg.message, msg.wParam = WM_HOTKEY, MOMENT_HOTKEY_ID
                handled, _ = window.nativeEvent(b'windows_generic_MSG', ctypes.addressof(msg))
                self.assertFalse(handled)  # not recording: the hotkey does nothing
                self.assertEqual([], calls)

                window.start_recording()
                window.moment_note_input.setText('no se usa con el atajo')
                handled, _ = window.nativeEvent(b'windows_generic_MSG', ctypes.addressof(msg))
                self.assertTrue(handled)
                self._wait(lambda: bool(calls) and 'Momento 1' in window.status_label.text())
                self.assertEqual('', calls[0]['note'])
                window.stop_recording()
                deadline = time.monotonic() + 2
                while window.recorder is not None and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.01)
            finally:
                window.close()

    def test_moments_appear_in_the_transcript_and_reach_the_minutes(self):
        from teams_lite.moments import MOMENTS_FILE

        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting_id = storage.create_meeting('Con momentos')
            storage.finish_meeting(meeting_id)
            meeting_dir = Path(d) / meeting_id
            (meeting_dir / 'transcript.txt').write_text(
                '[00:00:01.000 - 00:00:05.000] Local: Hola\n[00:00:20.000 - 00:00:25.000] Local: Chao\n',
                encoding='utf-8',
            )
            (meeting_dir / MOMENTS_FILE).write_text(
                '{"offset_seconds": 12.0, "note": "Diagrama de arquitectura", "image": "moments/a.jpg", "problem": null}\n',
                encoding='utf-8',
            )
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.table.selectRow(0)
                self.application.processEvents()
                rows = [
                    (window.transcript_table.item(row, 1).text(), window.transcript_table.item(row, 2).text())
                    for row in range(window.transcript_table.rowCount())
                ]
                self.assertEqual(3, len(rows))
                self.assertEqual('Momento', rows[1][0].lstrip('📌 ').strip())
                self.assertIn('Diagrama de arquitectura', rows[1][1])
                self.assertIn('1 momento', window.transcript_meta.text())
                self.assertIn(
                    'Momentos marcados como importantes por quien grabó:\n- [00:00:12] Diagrama de arquitectura',
                    window.export_text(),
                )
                self.assertTrue(window.export_text().endswith('Local: Chao'))
            finally:
                window.close()

    def test_attendee_ocr_warns_when_teams_is_minimized(self):
        samplers = []

        class FakeSampler:
            def __init__(self, capture, on_frame, *, interval_seconds):
                self.capture = capture
                self.errors = []
                samplers.append(self)

            def start(self):
                pass

            def stop(self):
                pass

        def minimized(*args, **kwargs):
            raise TeamsWindowMinimized('Teams está minimizado: restaura su ventana.')

        with tempfile.TemporaryDirectory() as d, \
             mock.patch('teams_lite.app.Recorder', _FakeRecorder), \
             mock.patch('teams_lite.app.FrameSampler', FakeSampler), \
             mock.patch('teams_lite.app.read_teams_names', side_effect=minimized):
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=True))
            window.timer.stop()
            try:
                window.start_recording()
                self.assertEqual({'names': []}, samplers[0].capture())
                self.application.processEvents()
                self.assertIn('minimizado', window.status_label.text())
                window.stop_recording()
                deadline = time.monotonic() + 2
                while window.recorder is not None and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.01)
            finally:
                window.close()


class VisualFailureDuringRecordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_model_failure_mid_recording_stops_sampling_and_warns(self):
        from teams_lite.wevisone import VisualModelUnavailable

        class BrokenDetector:
            def __init__(self, **kwargs):
                pass

            def detect(self, frame):
                raise VisualModelUnavailable("pesos dañados")

        sampler = mock.Mock()
        captured = {}

        def sampler_factory(capture, on_frame, **kwargs):
            captured["on_frame"] = on_frame
            return sampler

        with tempfile.TemporaryDirectory() as d, \
             mock.patch("teams_lite.app.WeVisOneDetector", BrokenDetector), \
             mock.patch("teams_lite.app.FrameSampler", side_effect=sampler_factory):
            meeting_id = Storage(d).create_meeting('Visual roto')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window._start_visual_tracking(meeting_id, time.monotonic())
                sampler.start.assert_called_once()
                captured["on_frame"](object())
                self.application.processEvents()

                sampler.stop.assert_called_once()
                kinds = [event["kind"] for event in Storage(d).list_events(meeting_id)]
                self.assertIn("visual_tracking_disabled", kinds)
                self.assertIn("pesos dañados", window.status_label.text())
                self.assertIn("audio sigue grabando", window.status_label.text())
            finally:
                window.close()


class LibraryUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    _wait_until_stopped = OcrAttendeeTests._wait_until_stopped

    def test_side_menu_switches_between_sections(self):
        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                labels = [window.side_nav.item(row).text() for row in range(window.side_nav.count())]
                self.assertEqual(labels, ['Grabar', 'Biblioteca', 'Tareas', 'Configuración'])
                self.assertIs(window.pages.currentWidget(), window.recording_page)
                self.assertTrue(window.recording_page.isAncestorOf(window.start_button))

                window.side_nav.setCurrentRow(1)
                self.assertIs(window.pages.currentWidget(), window.preview_page)
                window.show_settings('Organización')
                self.assertIs(window.settings_stack.currentWidget(), window.admin_page)
                window.side_nav.setCurrentRow(2)
                self.assertIs(window.pages.currentWidget(), window.tasks_page)
                window.side_nav.setCurrentRow(0)
                self.assertIs(window.pages.currentWidget(), window.recording_page)
            finally:
                window.close()

    def test_recording_without_a_choice_goes_to_the_meeting_vault(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("teams_lite.app.Recorder", _FakeRecorder):
            storage = Storage(d)
            storage.create_project(storage.create_organization('Zenith'), 'CRM')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
            window.timer.stop()
            try:
                picker = window.placement_picker
                self.assertEqual(picker.organization_combo.currentText(), 'Cofre de reuniones')
                self.assertEqual(picker.organization_combo.itemText(1), 'Zenith')
                self.assertFalse(picker.project_combo.isEnabled())

                window.start_recording()
                [meeting] = storage.list_meetings()
                self.assertEqual((meeting['organization_id'], meeting['project_id']), (None, None))
                window.stop_recording()
                self._wait_until_stopped(window)
            finally:
                window.close()

    def test_recording_is_filed_in_the_chosen_organization_and_project(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("teams_lite.app.Recorder", _FakeRecorder):
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
            window.timer.stop()
            try:
                picker = window.placement_picker
                picker.organization_combo.setCurrentIndex(picker.organization_combo.findData(zenith))
                self.assertTrue(picker.project_combo.isEnabled())
                self.assertEqual([picker.project_combo.itemText(i) for i in range(picker.project_combo.count())],
                                 ['Sin proyecto', 'CRM'])
                picker.project_combo.setCurrentIndex(picker.project_combo.findData(crm))

                window.start_recording()
                [meeting] = storage.list_meetings()
                self.assertEqual((meeting['organization_id'], meeting['project_id']), (zenith, crm))
                window.stop_recording()
                self._wait_until_stopped(window)
            finally:
                window.close()

    @staticmethod
    def _add_moment_screenshot(meeting_dir):
        from PIL import Image
        (meeting_dir / 'moments').mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (320, 180), (40, 90, 160)).save(meeting_dir / 'moments' / 'teams-1.jpg')
        (meeting_dir / 'moments.jsonl').write_text(
            '{"offset_seconds": 3.0, "image": "moments/teams-1.jpg"}\n', encoding='utf-8')

    @staticmethod
    def _grid_texts(page):
        return [page.grid.item(row).text().split('\n')[0] for row in range(page.grid.count())]

    @staticmethod
    def _click_card(page, label):
        item = next(page.grid.item(row) for row in range(page.grid.count())
                    if page.grid.item(row).text().split('\n')[0] == label)
        page.grid.itemClicked.emit(item)

    def test_preview_drills_from_organizations_to_projects_to_meetings_newest_first(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            storage.create_project(zenith, 'Web')
            times = iter(['2026-11-01T10:00:00+00:00', '2026-11-03T10:00:00+00:00', '2026-11-02T10:00:00+00:00'])
            with mock.patch('teams_lite.storage.utc_now', side_effect=lambda: next(times)):
                oldest = storage.create_meeting('Kickoff', organization_id=zenith, project_id=crm)
                newest = storage.create_meeting('Demo', organization_id=zenith, project_id=crm)
                storage.create_meeting('Suelta')
            for meeting in (oldest, newest):
                storage.finish_meeting(meeting)
            self._add_moment_screenshot(Path(d) / newest)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                page = window.preview_page
                window.side_nav.setCurrentRow(1)
                self.assertEqual(self._grid_texts(page), ['Cofre de reuniones', 'Zenith'])
                self.assertIn('2 reuniones', page.grid.item(1).text())
                self.assertEqual(page.breadcrumb_labels(), ['Organizaciones'])

                self._click_card(page, 'Zenith')
                self.assertEqual(self._grid_texts(page), ['CRM', 'Web', 'Sin proyecto'])
                self.assertEqual(page.breadcrumb_labels(), ['Organizaciones', 'Zenith'])

                self._click_card(page, 'CRM')
                self.assertEqual(page.breadcrumb_labels(), ['Organizaciones', 'Zenith', 'CRM'])
                self.assertIs(page.stack.currentWidget(), page.meeting_list)
                rows = [page.meeting_list.item(row) for row in range(page.meeting_list.count())]
                self.assertEqual([item.data(Qt.ItemDataRole.UserRole) for item in rows], [newest, oldest])
                self.assertTrue(rows[0].text().startswith('Demo\n'))
                self.assertEqual(rows[0].data(THUMBNAIL_ROLE), str(storage.root / newest / 'moments' / 'teams-1.jpg'))
                self.assertIsNone(rows[1].data(THUMBNAIL_ROLE))
                self.assertFalse(rows[0].icon().isNull())

                page.go_to_level(0)
                self.assertEqual(self._grid_texts(page), ['Cofre de reuniones', 'Zenith'])
            finally:
                window.close()

    def test_vault_card_lists_unfiled_meetings_directly(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.create_organization('Zenith')
            loose = storage.create_meeting('Suelta')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                page = window.preview_page
                self._click_card(page, 'Cofre de reuniones')
                self.assertEqual(page.breadcrumb_labels(), ['Organizaciones', 'Cofre de reuniones'])
                self.assertEqual(
                    [page.meeting_list.item(row).data(Qt.ItemDataRole.UserRole)
                     for row in range(page.meeting_list.count())],
                    [loose],
                )
            finally:
                window.close()

    def test_opening_a_meeting_from_preview_shows_it_in_teams_lite(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            first = storage.create_meeting('Primera')
            storage.finish_meeting(first)
            second = storage.create_meeting('Segunda')
            storage.finish_meeting(second)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                page = window.preview_page
                window.side_nav.setCurrentRow(1)
                self._click_card(page, 'Cofre de reuniones')
                item = next(page.meeting_list.item(row) for row in range(page.meeting_list.count())
                            if page.meeting_list.item(row).data(Qt.ItemDataRole.UserRole) == first)
                page.meeting_list.itemActivated.emit(item)
                self.application.processEvents()

                self.assertIs(window.pages.currentWidget(), window.recording_page)
                self.assertEqual(window.side_nav.currentRow(), 0)
                self.assertEqual(window._selected_meeting_id(), first)
            finally:
                window.close()

    @staticmethod
    def _list_texts(widget):
        return [widget.item(row).text() for row in range(widget.count())]

    def test_admin_manages_organizations_and_projects(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                admin = window.admin_page
                errors = []
                answers = iter(['Zenith', 'CRM', 'Portal', 'portal', 'Zenith Consulting'])
                admin.ask_name = lambda *_args: next(answers)
                admin.confirm = lambda *_args: True
                admin.show_error = errors.append

                admin.new_organization_button.click()
                self.assertEqual(self._list_texts(admin.organization_list), ['Zenith'])
                self.assertEqual(window.placement_picker.organization_combo.itemText(1), 'Zenith')
                admin.organization_list.setCurrentRow(0)
                self.assertTrue(admin.new_project_button.isEnabled())

                admin.new_project_button.click()
                admin.project_list.setCurrentRow(0)
                admin.rename_project_button.click()
                self.assertEqual(self._list_texts(admin.project_list), ['Portal'])
                admin.new_project_button.click()  # "portal" already exists in this organization
                self.assertEqual(len(errors), 1)
                self.assertIn('Ya existe', errors[0])
                self.assertEqual(self._list_texts(admin.project_list), ['Portal'])

                admin.rename_organization_button.click()
                self.assertEqual(self._list_texts(admin.organization_list), ['Zenith Consulting'])

                [organization] = storage.list_organizations()
                [project] = storage.list_projects(organization['id'])
                meeting = storage.create_meeting('m', organization_id=organization['id'], project_id=project['id'])
                admin.project_list.setCurrentRow(0)
                admin.delete_project_button.click()
                self.assertEqual(self._list_texts(admin.project_list), [])
                admin.delete_organization_button.click()
                self.assertEqual(self._list_texts(admin.organization_list), [])
                self.assertEqual([row['id'] for row in storage.list_meetings(organization_id=None)], [meeting])
                self.assertEqual(window.placement_picker.organization_combo.count(), 1)
            finally:
                window.close()

    def test_admin_delete_asks_first_and_keeps_everything_when_cancelled(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                admin = window.admin_page
                questions = []
                admin.confirm = lambda title, text: questions.append(text) or False
                admin.organization_list.setCurrentRow(0)
                admin.delete_organization_button.click()

                self.assertIn('Cofre de reuniones', questions[0])
                self.assertEqual([org['id'] for org in storage.list_organizations()], [zenith])
            finally:
                window.close()

    def test_move_dialog_starts_from_the_current_placement(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            dialog = MoveMeetingDialog(storage, zenith, crm)
            try:
                self.assertEqual(dialog.placement(), (zenith, crm))
                dialog.picker.organization_combo.setCurrentIndex(0)
                self.assertEqual(dialog.placement(), (None, None))
            finally:
                dialog.close()

    def test_moving_a_meeting_from_preview_and_teams_lite(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            crm = storage.create_project(zenith, 'CRM')
            meeting = storage.create_meeting('m')
            storage.finish_meeting(meeting)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                offered = []
                window._choose_placement = lambda meeting_row: offered.append(meeting_row['id']) or (zenith, crm)
                page = window.preview_page
                window.side_nav.setCurrentRow(1)
                self._click_card(page, 'Cofre de reuniones')
                page.meeting_list.setCurrentRow(0)
                self.assertTrue(page.move_button.isEnabled())
                page.move_button.click()

                self.assertEqual(offered, [meeting])
                [moved] = storage.list_meetings()
                self.assertEqual((moved['organization_id'], moved['project_id']), (zenith, crm))
                self.assertIs(page.stack.currentWidget(), page.empty_label)  # the vault is now empty

                window._choose_placement = lambda _meeting: (None, None)
                window.open_meeting(meeting)
                self.assertTrue(window.move_button.isEnabled())
                window.move_button.click()
                self.assertEqual([row['id'] for row in storage.list_meetings(organization_id=None)], [meeting])
                self.assertEqual(window._selected_meeting_id(), meeting)

                window._choose_placement = lambda _meeting: None  # cancelled dialog changes nothing
                window.move_button.click()
                self.assertEqual([row['id'] for row in storage.list_meetings(organization_id=None)], [meeting])
            finally:
                window.close()


class WorkspaceLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _settle(self):
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.02)

    def test_recording_and_recent_on_the_left_transcript_on_the_right(self):
        with tempfile.TemporaryDirectory() as d:
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window.resize(1800, 1000)
            window.show()
            try:
                self._settle()
                recording, recent, transcript = window.recording_card, window.history_card, window.transcript_card
                origin = window.recording_page.widget()

                def box(widget):
                    top_left = widget.mapTo(origin, widget.rect().topLeft())
                    return top_left.x(), top_left.y(), widget.width(), widget.height()

                rx, ry, rw, rh = box(recording)
                hx, hy, hw, hh = box(recent)
                tx, ty, tw, th = box(transcript)
                self.assertEqual(rx, hx)  # one left column
                self.assertGreater(hy, ry + rh - 1)  # recent recordings below the recording card
                self.assertGreater(tx, rx + rw)  # transcript on the right
                self.assertEqual(ty, ry)  # the right half starts at the top
                self.assertGreaterEqual(th, (hy + hh) - ry - 2)  # and spans the left column's height
                self.assertLess(abs(tw - rw), 40)  # two halves

                window.resize(1010, 700)
                self._settle()
                self.assertEqual(window.overview_columns.direction(), QBoxLayout.Direction.TopToBottom)
                self.assertGreater(box(transcript)[1], box(recent)[1])  # narrow: transcript goes below
            finally:
                window.close()


class RoomRedesignTests(unittest.TestCase):
    """The blue glass redesign: drawn backgrounds, line-icon headers and empty states, Geko in the corners."""

    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _window(self, d):
        window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False, ocr_enabled=False))
        window.timer.stop()
        window._show_error = mock.Mock(side_effect=AssertionError('no dialog expected'))
        return window

    def test_configuracion_gathers_organizacion_respaldos_and_mascota(self):
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                window.side_nav.setCurrentRow(3)
                self.assertEqual('Configuración', window.side_nav.item(3).text())
                self.assertFalse(window.side_nav.item(3).icon().isNull())
                self.assertIs(window.pages.currentWidget(), window.settings_page)
                self.assertEqual(['Organización', 'Equipo', 'Respaldos', 'Mascota'], list(window.settings_tabs))
                self.assertEqual(['Organización', 'Equipo', 'Respaldos', 'Mascota'],
                                 [button.text() for button in window.settings_tabs.values()])
                self.assertTrue(window.settings_tabs['Organización'].isChecked())  # opens on the first one
                self.assertIs(window.settings_stack.currentWidget(), window.admin_page)
                for name, page in (('Respaldos', window.backups_page), ('Mascota', window.mascot_page),
                                   ('Equipo', window.team_page), ('Organización', window.admin_page)):
                    window.settings_tabs[name].click()
                    self.assertIs(window.settings_stack.currentWidget(), page, name)
                    self.assertTrue(window.settings_tabs[name].isChecked())
                window.settings_tabs['Mascota'].click()
                window.side_nav.setCurrentRow(0)
                window.side_nav.setCurrentRow(3)
                self.assertIs(window.settings_stack.currentWidget(), window.mascot_page)  # where it was left
                window.side_nav.setCurrentRow(0)
                window.show_settings('Respaldos')  # what other sections use to open one of its tabs
                self.assertEqual(3, window.side_nav.currentRow())
                self.assertIs(window.settings_stack.currentWidget(), window.backups_page)
            finally:
                window.close()

    def test_every_section_opens_with_its_header(self):
        expected = {
            'Grabar': 'Captura, transcribe y convierte tus reuniones en conocimiento.',
            'Biblioteca': 'Explora reuniones, revisa sus momentos y conversa con la IA desde un mismo lugar.',
            'Tareas': 'Las tareas que dejaron tus reuniones, en un solo lugar para marcarlas como hechas.',
            'Organización': 'Organiza tus reuniones por organización y proyecto, y mantén todo en orden.',
            'Equipo': 'Comparte tareas con tus compañeros que también usan Zenith Meet, en una carpeta sincronizada.',
            'Respaldos': 'Copia tus reuniones cada día a otra carpeta y recupéralas en un PC nuevo.',
            'Mascota': 'Configura cómo te acompaña Geko durante tus reuniones.',
        }
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                self.assertEqual(sorted(window.section_headers), sorted(expected))
                shown = []
                for row in range(window.side_nav.count()):
                    window.side_nav.setCurrentRow(row)
                    names = [window.side_nav.item(row).text()]
                    if names == ['Configuración']:
                        names = list(window.settings_tabs)
                    for name in names:
                        if name in window.settings_tabs:
                            window.settings_tabs[name].click()
                        header = window.section_headers[name]  # on screen: the current page, its tab shown
                        shown.append((name, window.pages.currentWidget().isAncestorOf(header)
                                      and header.isVisibleTo(window)))
                self.assertEqual([(name, True) for name in expected], shown)
                for name, description in expected.items():
                    header = window.section_headers[name]
                    self.assertEqual(header.title.text(), name)
                    self.assertEqual(header.description.text(), description)
                    self.assertFalse(header.icon.pixmap().isNull(), name)  # its line icon in a glass tile
                    texts = [label.text() for label in header.findChildren(QLabel)]
                    self.assertFalse([text for text in texts if 'Astro' in text or '✦' in text], name)
                    # Geko only greets in Grabar and Biblioteca, as in the references.
                    self.assertEqual(not header.art.isNull(), name in ('Grabar', 'Biblioteca'), name)
            finally:
                window.close()

    def test_background_and_sidebar_are_drawn_in_blue_with_geko(self):
        from teams_lite import __version__
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                window.resize(1280, 800)
                window.show()
                QApplication.processEvents()
                self.assertFalse(window.side_rail.geko.isNull())  # Geko sits at the foot of the menu
                self.assertEqual(window.side_footer.text(), f'v{__version__} · Zenith Meet')
                image = window.pages.grab().toImage()
                for x, y in ((image.width() // 2, 4), (6, image.height() - 6),
                             (image.width() - 6, image.height() - 6)):
                    color = image.pixelColor(x, y)  # deep blue, waves included: never the old green room
                    self.assertGreater(color.blue(), color.green(), (x, y))
                    self.assertGreater(color.blue(), color.red(), (x, y))
                rail = window.side_rail.grab().toImage().pixelColor(4, 300)
                self.assertGreater(rail.blue(), rail.green())
            finally:
                window.close()

    def test_missing_geko_art_never_breaks_a_section(self):
        from teams_lite import room
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as empty, \
             mock.patch.object(room, 'GEKO_DIR', Path(empty)):
            room.geko_pixmap.cache_clear()
            try:
                window = self._window(d)
                try:
                    header = window.section_headers['Grabar']
                    self.assertTrue(header.art.isNull())
                    self.assertTrue(window.side_rail.geko.isNull())
                    self.assertEqual(header.title.text(), 'Grabar')
                    self.assertFalse(window.grab().isNull())
                finally:
                    window.close()
            finally:
                room.geko_pixmap.cache_clear()

    def test_recording_room_empty_states_and_see_all(self):
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                self.assertEqual(window.history_empty.text(), 'Todavía no hay grabaciones en este proyecto.')
                self.assertEqual(window.history_empty.hint.text(), 'Inicia una grabación para que aparezca aquí.')
                self.assertFalse(window.history_empty.art.pixmap().isNull())
                self.assertEqual(window.transcript_placeholder.text(), 'Selecciona una reunión para ver su transcripción.')
                self.assertFalse(window.transcript_placeholder.art.pixmap().isNull())
                self.assertEqual(window.see_all_button.text(), 'Ver todas →')
                window.see_all_button.click()
                self.assertIs(window.pages.currentWidget(), window.preview_page)
                self.assertEqual(window.side_nav.currentRow(), 1)
            finally:
                window.close()

    def test_library_room_shows_organization_tiles_and_its_hint(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            zenith = storage.create_organization('Zenith')
            storage.create_meeting('Kickoff', organization_id=zenith)
            window = self._window(d)
            try:
                page = window.preview_page
                page.refresh()
                self.assertEqual(page.grid_title.text(), 'Organizaciones')
                self.assertEqual(page.top_hint.text(), 'Explora y gestiona tus reuniones por organización.')
                self.assertFalse(page.top_hint.isHidden())
                self.assertFalse(page.top_hint.art.pixmap().isNull())
                tiles = [page.grid.item(row) for row in range(page.grid.count())]
                self.assertEqual([tile.text() for tile in tiles], ['Cofre de reuniones\n0 reuniones', 'Zenith\n1 reunión'])
                self.assertTrue(all(not tile.icon().isNull() for tile in tiles))
                page.grid.itemClicked.emit(tiles[1])
                self.assertTrue(page.top_hint.isHidden())  # inside an organization the hint gives way to its projects
            finally:
                window.close()

    def test_organization_room_shows_a_stats_bar(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.create_meeting('Suelta')
            window = self._window(d)
            try:
                admin = window.admin_page
                self.assertEqual([label.text() for label in admin.stat_labels],
                                 ['0 organizaciones', '0 proyectos', '0 reuniones en organizaciones',
                                  '1 en el Cofre de reuniones'])
                self.assertTrue(all(not icon.pixmap().isNull() for icon in admin.stat_icons))
                self.assertFalse(admin.project_empty.isHidden())
                self.assertEqual(admin.project_empty.text(), 'Elige una organización para ver y crear sus proyectos.')
                self.assertFalse(admin.project_empty.art.pixmap().isNull())
            finally:
                window.close()

    def test_mascot_room_explains_and_gives_the_tip(self):
        with tempfile.TemporaryDirectory() as d:
            window = self._window(d)
            try:
                page = window.mascot_page
                self.assertEqual(page.explanation.text(),
                                 'Geko flota sobre Teams y muestra lo que pasa: grabando, capturando, procesando '
                                 'o si algo falló.')
                self.assertEqual(page.tip_text.text(),
                                 'Tip: haz clic en Geko para desplegar sus acciones: Grabar, Detener, Capturar y OCR.')
                self.assertFalse(page.tip_icon.pixmap().isNull())  # a line icon, no bitmap bulb
                self.assertEqual(page.look_title.text(), 'Geko')
                self.assertEqual(page.show_checkbox.text(), 'Mostrar a Geko sobre las demás ventanas')
                widgets = [w for w in page.findChildren(QLabel) + page.findChildren(QAbstractButton)
                           if not page.header.isAncestorOf(w)]  # the header is the theme's
                visible = [w.text() for w in widgets] + [w.toolTip() for w in widgets]
                self.assertFalse([text for text in visible if 'Astro' in text])
            finally:
                window.close()


class OrganizationSectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_organization_section_guides_and_shows_counts(self):
        from teams_lite.library_ui import COUNT_ROLE
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.create_meeting('Suelta')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                admin = window.admin_page
                self.assertFalse(admin.organization_empty.isHidden())
                self.assertIn('Crea la primera', admin.organization_empty.text())
                self.assertFalse(admin.project_empty.isHidden())
                self.assertIn('Elige una organización', admin.project_empty.text())
                self.assertEqual(admin.project_title.text(), 'Proyectos')
                self.assertEqual([label.text() for label in admin.stat_labels],
                                 ['0 organizaciones', '0 proyectos', '0 reuniones en organizaciones',
                                  '1 en el Cofre de reuniones'])
                for button in (admin.new_organization_button, admin.rename_organization_button,
                               admin.delete_organization_button, admin.new_project_button,
                               admin.rename_project_button, admin.delete_project_button):
                    self.assertFalse(button.icon().isNull())

                zenith = storage.create_organization('Zenith')
                crm = storage.create_project(zenith, 'CRM')
                storage.create_meeting('Kickoff', organization_id=zenith, project_id=crm)
                storage.create_meeting('General', organization_id=zenith)
                storage.create_organization('Acme')
                admin.reload()

                self.assertTrue(admin.organization_empty.isHidden())
                names = [admin.organization_list.item(row).text() for row in range(admin.organization_list.count())]
                self.assertEqual(names, ['Acme', 'Zenith'])
                self.assertEqual(admin.organization_list.item(1).data(COUNT_ROLE), 2)
                self.assertFalse(admin.organization_list.item(1).icon().isNull())
                self.assertEqual([label.text() for label in admin.stat_labels],
                                 ['2 organizaciones', '1 proyecto', '2 reuniones en organizaciones',
                                  '1 en el Cofre de reuniones'])

                admin.organization_list.setCurrentRow(1)
                self.assertEqual(admin.project_title.text(), 'Proyectos de Zenith')
                self.assertTrue(admin.project_empty.isHidden())
                self.assertEqual(admin.project_list.item(0).text(), 'CRM')
                self.assertEqual(admin.project_list.item(0).data(COUNT_ROLE), 1)

                admin.organization_list.setCurrentRow(0)
                self.assertEqual(admin.project_title.text(), 'Proyectos de Acme')
                self.assertFalse(admin.project_empty.isHidden())
                self.assertIn('Acme todavía no tiene proyectos', admin.project_empty.text())
            finally:
                window.close()


class ScreenshotGalleryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def _wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)

    def test_capturas_tab_shows_every_screenshot_and_opens_it(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting = storage.create_meeting('Con capturas')
            storage.finish_meeting(meeting)
            folder = Path(d) / meeting
            (folder / 'moments').mkdir()
            Image.new('RGB', (320, 180), (40, 90, 160)).save(folder / 'moments' / 'a.jpg')
            (folder / 'moments.jsonl').write_text(
                '{"offset_seconds": 3.0, "image": "moments/a.jpg", "note": "Demo"}\n', encoding='utf-8')
            (folder / 'visual-frames').mkdir()
            Image.new('RGB', (320, 180), (10, 10, 10)).save(folder / 'visual-frames' / 'teams-20261117T100000000000Z.png')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.open_meeting(meeting)
                self.assertEqual(window.view_gallery_button.text(), 'Capturas')
                window.view_gallery_button.click()
                gallery = window.gallery
                self.assertIs(window.transcript_stack.currentWidget(), window.gallery_page)
                self.assertTrue(window.gallery_page.isAncestorOf(gallery))
                self._wait(lambda: gallery.count() == 2 and not gallery.item(1).icon().isNull())

                self.assertEqual([gallery.item(row).text() for row in range(gallery.count())],
                                 ['00:00:03 · Demo', 'Hablante activo · 10:00:00 UTC'])
                self.assertTrue(all(not gallery.item(row).icon().isNull() for row in range(gallery.count())))
                self.assertIn('2 capturas', window.gallery_summary.text())
                self.assertFalse(window.copy_button.isEnabled())

                with mock.patch('teams_lite.app.QDesktopServices.openUrl') as open_url:
                    gallery.itemActivated.emit(gallery.item(0))
                opened = Path(open_url.call_args.args[0].toLocalFile())
                self.assertEqual(opened.resolve(), (folder / 'moments' / 'a.jpg').resolve())
            finally:
                window.close()

    def test_meeting_without_screenshots_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting = storage.create_meeting('Sin capturas')
            storage.finish_meeting(meeting)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.open_meeting(meeting)
                window.view_gallery_button.click()
                self.assertEqual(window.gallery.count(), 0)
                self.assertIn('no tiene capturas', window.gallery_summary.text())
            finally:
                window.close()


class RecentRecordingsScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    @staticmethod
    def _listed(window):
        return [window.table.item(row, 1).text() for row in range(window.table.rowCount())]

    def _library(self, d):
        storage = Storage(d)
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        ids = {
            'Suelta': storage.create_meeting('Suelta'),
            'Kickoff': storage.create_meeting('Kickoff', organization_id=zenith, project_id=crm),
            'General': storage.create_meeting('General', organization_id=zenith),
        }
        for meeting in ids.values():
            storage.finish_meeting(meeting)
        return storage, zenith, crm, ids

    def test_recent_recordings_follow_the_project_chosen_for_recording(self):
        with tempfile.TemporaryDirectory() as d:
            storage, zenith, crm, _ = self._library(d)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                picker = window.placement_picker
                self.assertEqual(self._listed(window), ['Suelta'])
                self.assertEqual(window.history_scope.text(), 'Cofre de reuniones')
                self.assertEqual(window.history_count.text(), '1')

                picker.organization_combo.setCurrentIndex(picker.organization_combo.findData(zenith))
                self.assertEqual(self._listed(window), ['General'])
                self.assertEqual(window.history_scope.text(), 'Zenith › Sin proyecto')

                picker.project_combo.setCurrentIndex(picker.project_combo.findData(crm))
                self.assertEqual(self._listed(window), ['Kickoff'])
                self.assertEqual(window.history_scope.text(), 'Zenith › CRM')
            finally:
                window.close()

    def test_empty_project_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            storage.create_meeting('Suelta')
            empty = storage.create_organization('Vacía')
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                picker = window.placement_picker
                picker.organization_combo.setCurrentIndex(picker.organization_combo.findData(empty))
                self.assertTrue(window.table.isHidden())
                self.assertFalse(window.history_empty.isHidden())
                self.assertIn('este proyecto', window.history_empty.text())
            finally:
                window.close()

    def test_opening_or_moving_a_meeting_shows_it_in_its_project(self):
        with tempfile.TemporaryDirectory() as d:
            storage, zenith, crm, ids = self._library(d)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            try:
                window.open_meeting(ids['Kickoff'])
                self.assertEqual(window.history_scope.text(), 'Zenith › CRM')
                self.assertEqual(window._selected_meeting_id(), ids['Kickoff'])

                window._choose_placement = lambda _meeting: (None, None)
                window.move_meeting()
                self.assertEqual(window.history_scope.text(), 'Cofre de reuniones')
                self.assertEqual(sorted(self._listed(window)), ['Kickoff', 'Suelta'])
                self.assertEqual(window._selected_meeting_id(), ids['Kickoff'])
            finally:
                window.close()


class RenameMeetingUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_rename_from_grabar_and_from_biblioteca(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            meeting = storage.create_meeting('Reunión de Teams')
            storage.finish_meeting(meeting)
            window = MainWindow(AppConfig(data_dir=d, auto_transcribe=False))
            window.timer.stop()
            window._show_error = mock.Mock()
            try:
                self.assertFalse(window.rename_button.isEnabled())
                window.open_meeting(meeting)
                self.assertTrue(window.rename_button.isEnabled())
                asked = []
                window._ask_meeting_title = lambda current: asked.append(current) or 'Kickoff CRM'
                window.rename_button.click()

                self.assertEqual(asked, ['Reunión de Teams'])
                self.assertEqual(storage.get_meeting(meeting)['title'], 'Kickoff CRM')
                self.assertEqual(window.table.item(window.table.currentRow(), 1).text(), 'Kickoff CRM')
                self.assertEqual(window._selected_meeting_id(), meeting)
                self.assertEqual(window.status_label.text(), 'Reunión renombrada.')

                window._ask_meeting_title = lambda current: None  # cancelled
                window.rename_button.click()
                window._ask_meeting_title = lambda current: '   '  # rejected by storage
                window.rename_button.click()
                self.assertEqual(storage.get_meeting(meeting)['title'], 'Kickoff CRM')
                window._show_error.assert_called_once()

                window._ask_meeting_title = lambda current: 'Demo final'
                window.preview_page.rename_meeting.emit(meeting)
                self.assertEqual(storage.get_meeting(meeting)['title'], 'Demo final')
            finally:
                window.close()


class _DataDirUiCase(unittest.TestCase):
    """A window over a throwaway data folder, plus two spare folders (other PC, output)."""

    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self._dirs = [tempfile.TemporaryDirectory() for _ in range(3)]
        self.data, self.other, self.out = (Path(directory.name) for directory in self._dirs)

    def tearDown(self):
        for directory in self._dirs:
            directory.cleanup()

    def _wait_for(self, condition, seconds=5):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def _window(self):
        window = MainWindow(AppConfig(data_dir=self.data, auto_transcribe=False))
        window.timer.stop()
        window._show_error = mock.Mock()
        return window


class SharingUiTests(_DataDirUiCase):
    def _package_from_other_pc(self, organization=None, project=None):
        source = Storage(self.other)
        placement = {}
        if organization:
            placement['organization_id'] = source.create_organization(organization)
            if project:
                placement['project_id'] = source.create_project(placement['organization_id'], project)
        meeting = source.create_meeting('Compartida', **placement)
        (source.root / meeting / 'transcript.txt').write_text('[00:00:01.000] Local: Hola\n', encoding='utf-8')
        source.finish_meeting(meeting)
        return export_meeting(source, meeting, self.out / 'compartida.zip')

    def test_export_options_leave_audio_off_by_default(self):
        dialog = ExportOptionsDialog()
        try:
            self.assertFalse(dialog.include_audio_checkbox.isChecked())
            self.assertFalse(dialog.include_audio())
            dialog.include_audio_checkbox.setChecked(True)
            self.assertTrue(dialog.include_audio())
        finally:
            dialog.close()

    def test_exporting_from_teams_lite_and_from_preview(self):
        storage = Storage(self.data)
        meeting = storage.create_meeting('Demo')
        storage.finish_meeting(meeting)
        window = self._window()
        try:
            asked = []
            window._choose_export = lambda row: asked.append(row['id']) or (self.out / 'demo.zip', False)
            window.open_meeting(meeting)
            self.assertTrue(window.export_button.isEnabled())
            window.export_button.click()
            self._wait_for(lambda: (self.out / 'demo.zip').is_file() and 'Exportada' in window.status_label.text())
            self.assertEqual(asked, [meeting])
            self.assertEqual(read_package(self.out / 'demo.zip')['meeting']['title'], 'Demo')

            window._choose_export = lambda _row: (self.out / 'preview.zip', True)
            window.preview_page.export_meeting.emit(meeting)
            self._wait_for(lambda: 'preview.zip' in window.status_label.text())
            self.assertTrue(read_package(self.out / 'preview.zip')['includes_audio'])

            window._choose_export = lambda _row: None  # cancelled
            window.export_button.click()
            self.assertEqual(sorted(path.name for path in self.out.iterdir()), ['demo.zip', 'preview.zip'])
            window._show_error.assert_not_called()
        finally:
            window.close()


    def test_import_lands_in_the_project_being_browsed(self):
        package = self._package_from_other_pc('Otra empresa', 'Otro proyecto')
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        window = self._window()
        try:
            offered = []
            window._choose_import_file = lambda: package
            window._choose_import_placement = lambda org, proj, manifest: offered.append((org, proj)) or (org, proj)
            page = window.preview_page
            window.side_nav.setCurrentRow(1)
            LibraryUiTests._click_card(page, 'Zenith')
            LibraryUiTests._click_card(page, 'CRM')
            page.import_button.click()

            self._wait_for(lambda: len(storage.list_meetings(project_id=crm)) == 1)
            self.assertEqual(offered, [(zenith, crm)])
            [meeting] = storage.list_meetings(project_id=crm)
            self.assertEqual(meeting['title'], 'Compartida')
            self._wait_for(lambda: page.meeting_list.count() == 1)
            self.assertIn('importada', window.status_label.text())
        finally:
            window.close()

    def test_import_suggests_the_original_organization_and_project_by_name(self):
        package = self._package_from_other_pc('Zenith', 'CRM')
        storage = Storage(self.data)
        zenith = storage.create_organization('zenith')
        crm = storage.create_project(zenith, 'crm')
        window = self._window()
        try:
            offered = []
            window._choose_import_file = lambda: package
            window._choose_import_placement = lambda org, proj, manifest: offered.append((org, proj, manifest['project'])) or None
            window.preview_page.import_button.click()

            self.assertEqual(offered, [(zenith, crm, 'CRM')])
            self.assertEqual(storage.list_meetings(), [])  # cancelled at the placement step
        finally:
            window.close()

    def test_invalid_package_is_reported_and_imports_nothing(self):
        not_a_package = self.out / 'fake.zip'
        not_a_package.write_text('hola', encoding='utf-8')
        storage = Storage(self.data)
        window = self._window()
        try:
            window._choose_import_file = lambda: not_a_package
            window._choose_import_placement = mock.Mock()
            window.preview_page.import_button.click()

            window._show_error.assert_called_once()
            self.assertIn('paquete', window._show_error.call_args[0][0])
            window._choose_import_placement.assert_not_called()
            self.assertEqual(storage.list_meetings(), [])
        finally:
            window.close()


class FreeSpaceUiTests(_DataDirUiCase):
    def _meeting_with_audio(self, transcript=True):
        storage = Storage(self.data)
        meeting = storage.create_meeting('Con audio')
        stream = storage.create_stream(meeting, 'microphone', 8000, 1)
        segment = storage.begin_segment(stream, 0, 1.0, '2026-01-01T00:00:00+00:00')
        Path(segment['temp_path']).write_bytes(b'\x01\x00' * 8000)
        storage.finalize_segment(segment['id'])
        folder = storage.root / meeting
        if transcript:
            (folder / 'transcript.txt').write_text('[00:00:01.000] Local: Hola\n', encoding='utf-8')
        (folder / 'minutes.md').write_text('# Minuta', encoding='utf-8')
        storage.finish_meeting(meeting)
        return storage, meeting, Path(segment['path'])

    def test_free_space_removes_only_the_audio_after_confirming(self):
        storage, meeting, audio = self._meeting_with_audio()
        window = self._window()
        try:
            asked = []
            window._confirm_release_audio = lambda title, size: asked.append((title, size)) or False
            window.open_meeting(meeting)
            self.assertTrue(window.release_audio_button.isEnabled())
            window.release_audio_button.click()
            self.assertEqual(asked, [('Con audio', audio.stat().st_size)])
            self.assertTrue(audio.is_file())  # cancelled: nothing removed

            window._confirm_release_audio = lambda _title, _size: True
            window.release_audio_button.click()

            self.assertFalse(audio.exists())
            self.assertTrue((storage.root / meeting / 'transcript.txt').is_file())
            self.assertTrue((storage.root / meeting / 'minutes.md').is_file())
            self.assertIn('Espacio liberado', window.status_label.text())
            self.assertIn(meeting, {row['id'] for row in storage.list_meetings()})

            window._confirm_release_audio = mock.Mock(return_value=True)
            window.release_audio_button.click()  # nothing left: says so, never asks
            window._confirm_release_audio.assert_not_called()
            self.assertIn('no tiene audio', window.status_label.text())
            window._show_error.assert_not_called()
        finally:
            window.close()

    def test_free_space_refuses_a_meeting_without_transcript(self):
        _storage, meeting, audio = self._meeting_with_audio(transcript=False)
        window = self._window()
        try:
            window._confirm_release_audio = mock.Mock(return_value=True)
            window.open_meeting(meeting)
            window.release_audio_button.click()
            window._confirm_release_audio.assert_not_called()
            window._show_error.assert_called_once()
            self.assertIn('transcripción', window._show_error.call_args.args[0])
            self.assertTrue(audio.is_file())
        finally:
            window.close()


class GalleryShareUiTests(_DataDirUiCase):
    def _meeting_with_captures(self):
        storage = Storage(self.data)
        meeting = storage.create_meeting('Capturas')
        frames = storage.root / meeting / 'visual-frames'
        frames.mkdir()
        image = QImage(4, 4, QImage.Format.Format_RGB32)
        image.fill(0)
        for stamp in ('20261117T100000000000Z', '20261117T100500000000Z'):
            image.save(str(frames / f'teams-{stamp}.png'))
        storage.finish_meeting(meeting)
        return meeting, sorted(frames.iterdir())

    def test_gallery_copies_and_exports_every_capture(self):
        meeting, shots = self._meeting_with_captures()
        window = self._window()
        try:
            window.open_meeting(meeting)
            window._set_view('gallery')
            self.assertTrue(window.gallery_copy_button.isEnabled())
            self.assertTrue(window.gallery_export_button.isEnabled())

            window.gallery_copy_button.click()
            urls = QApplication.clipboard().mimeData().urls()
            self.assertEqual([Path(url.toLocalFile()) for url in urls], shots)
            self.assertIn('2 capturas copiadas', window.status_label.text())

            window._choose_screenshots_export = lambda meeting_id: self.out / f'{meeting_id}.zip'
            window.gallery_export_button.click()
            target = self.out / f'{meeting}.zip'
            self._wait_for(lambda: target.is_file() and 'Capturas exportadas' in window.status_label.text())
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(len(archive.namelist()), 2)

            window._choose_screenshots_export = lambda _meeting_id: None  # cancelled
            window.gallery_export_button.click()
            self.assertEqual([path.name for path in self.out.iterdir()], [target.name])
            window._show_error.assert_not_called()
        finally:
            window.close()

    def test_gallery_share_buttons_are_off_without_captures(self):
        storage = Storage(self.data)
        meeting = storage.create_meeting('Sin capturas')
        storage.finish_meeting(meeting)
        window = self._window()
        try:
            window.open_meeting(meeting)
            window._set_view('gallery')
            self.assertFalse(window.gallery_copy_button.isEnabled())
            self.assertFalse(window.gallery_export_button.isEnabled())
        finally:
            window.close()


class CallPromptUiTests(_DataDirUiCase):
    TEAMS_IN_CALL = [('MSTeams_8wekyb3d8bbwe', 100, 0)]

    def _window_in_call(self, entries):
        from teams_lite.call_detection import CallWatcher
        window = self._window()
        window._call_timer.stop()
        window._call_watcher = CallWatcher(confirm_seconds=0)
        patcher = mock.patch('teams_lite.app.microphone_users', return_value=entries)
        patcher.start()
        self.addCleanup(patcher.stop)
        return window

    def test_geko_asks_whether_to_record_once_per_call_and_records_on_grabar(self):
        window = self._window_in_call(self.TEAMS_IN_CALL)
        try:
            self.assertTrue(window._call_timer.interval() > 0)
            window.quick_start_recording = mock.Mock()
            window._check_for_call()
            window._check_for_call()  # the microphone stayed in use: now it asks
            self.assertEqual('Parece que estás en una llamada de Teams. ¿Quieres grabar?', window.mascot.bubble.text())
            self.assertFalse(window.mascot.bubble.isHidden())
            self.assertTrue(window.mascot.actions_open())
            self.assertEqual('Grabar', window.mascot.record_button.text())

            window.mascot.bubble.hide()
            window._check_for_call()
            self.assertTrue(window.mascot.bubble.isHidden())  # asked once for this call

            window._start_recording = mock.Mock(return_value=True)
            window.mascot.record_button.click()
            window.quick_start_recording.assert_not_called()  # first, where to record it
            prompt = window._place_prompt
            self.assertTrue(prompt.isVisible())
            self.assertEqual('¿Dónde grabo la reunión?', prompt.windowTitle())
            self.assertEqual((None, None), prompt.placement())  # no guess: Astro's place, the Cofre
            prompt.accept()
            window._start_recording.assert_called_once_with('Reunión rápida', None, None, name_from_teams=True,
                                                            keep_place=True)

            window._call_question_until = 0  # the question is over: Grabar records at once, as always
            window.mascot.record_button.click()
            window.quick_start_recording.assert_called_once_with()
        finally:
            window.close()

    def test_asks_when_only_windows_audio_sessions_see_the_call(self):
        # Recent Windows builds no longer update the registry: Teams there looks idle.
        window = self._window_in_call([('MSTeams_8wekyb3d8bbwe', 100, 200)])
        teams = ('C:#Program Files#WindowsApps#MSTeams_8wekyb3d8bbwe#ms-teams.exe', 1, 0)
        try:
            with mock.patch('teams_lite.app.microphone_sessions', return_value=[teams]):
                window._check_for_call()
                window._check_for_call()
            self.assertEqual('Parece que estás en una llamada de Teams. ¿Quieres grabar?', window.mascot.bubble.text())
        finally:
            window.close()

    def test_asks_when_a_teams_meeting_window_is_open(self):
        window = self._window_in_call([])
        try:
            with mock.patch('teams_lite.app.teams_meeting_title', return_value='Daily Zenith'):
                window._check_for_call()
                window._check_for_call()
            self.assertEqual('Parece que estás en una llamada de Teams. ¿Quieres grabar?', window.mascot.bubble.text())
        finally:
            window.close()

    def test_with_geko_hidden_a_window_asks_instead(self):
        window = self._window_in_call(self.TEAMS_IN_CALL)
        try:
            window.mascot_page.show_checkbox.setChecked(False)
            window.quick_start_recording = mock.Mock()
            window._check_for_call()
            window._check_for_call()
            prompt = window._call_prompt
            self.assertTrue(prompt.isVisible())
            self.assertEqual('Parece que estás en una llamada de Teams. ¿Quieres grabar?', prompt.text())
            [record] = [button for button in prompt.buttons() if button.text() == 'Grabar']
            window._start_recording = mock.Mock(return_value=True)
            record.click()
            window.quick_start_recording.assert_not_called()  # first, where to record it
            self.assertTrue(window._place_prompt.isVisible())
            window._place_prompt.accept()
            window._start_recording.assert_called_once_with('Reunión rápida', None, None, name_from_teams=True,
                                                            keep_place=True)
        finally:
            window._call_prompt.close()
            window.close()

    def test_turning_the_option_off_or_using_other_apps_never_asks(self):
        window = self._window_in_call([('C:#obs-studio#obs64.exe', 100, 0)])
        try:
            window._check_for_call()
            window._check_for_call()
            self.assertNotIn('¿Quieres grabar?', window.mascot.bubble.text())  # Astro may still greet
            self.assertFalse(window.mascot.actions_open())
            self.assertIsNone(window._call_prompt)
        finally:
            window.close()
        window = self._window_in_call(self.TEAMS_IN_CALL)
        try:
            page = window.mascot_page
            self.assertTrue(page.ask_on_call_checkbox.isChecked())
            page.ask_on_call_checkbox.setChecked(False)
            from teams_lite.mascot import load_mascot_settings
            self.assertFalse(load_mascot_settings(self.data).ask_on_call)
            window._check_for_call()
            window._check_for_call()
            self.assertNotIn('¿Quieres grabar?', window.mascot.bubble.text())
            self.assertFalse(window.mascot.actions_open())
        finally:
            window.close()


class HoursCardUiTests(_DataDirUiCase):
    def test_hours_by_client_and_project_and_their_export(self):
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        meeting = storage.create_meeting('Daily', organization_id=zenith, project_id=crm)
        with storage._connect() as db:
            db.execute("UPDATE meetings SET started_utc='2026-12-01T13:00:00+00:00', "
                       "ended_utc='2026-12-01T14:30:00+00:00', status='completed' WHERE id=?", (meeting,))
        window = self._window()
        try:
            card = window.hours_card
            self.assertTrue(window.admin_page.isAncestorOf(card))  # under Organización
            card.today = lambda: date(2026, 12, 4)
            card.period_combo.setCurrentIndex(card.period_combo.findData('semana'))
            self.assertEqual([('Zenith', 'CRM', '1', '1 h 30 min')],
                             [tuple(card.table.item(row, column).text() for column in range(4))
                              for row in range(card.table.rowCount())])
            self.assertEqual('Total: 1 reunión · 1 h 30 min', card.total_label.text())
            card.period_combo.setCurrentIndex(card.period_combo.findData('mes_anterior'))
            self.assertEqual(0, card.table.rowCount())
            self.assertEqual('Sin reuniones en este período.', card.total_label.text())
            self.assertFalse(card.export_button.isEnabled())

            card.period_combo.setCurrentIndex(card.period_combo.findData('todo'))
            target = self.out / 'horas.csv'
            card.choose_export_path = lambda suggested: str(target)
            card.export_button.click()
            lines = target.read_bytes().decode('utf-8').lstrip('﻿').splitlines()
            self.assertEqual(['Organización;Proyecto;Reuniones;Horas;Duración', 'Zenith;CRM;1;1,50;1:30',
                              'Total;;1;1,50;1:30'], lines)
            self.assertEqual('Se exportaron las horas a horas.csv.', window.status_label.text())
        finally:
            window.close()


    def test_hours_never_squeeze_the_organizations_and_projects(self):
        window = self._window()
        try:
            window.resize(1280, 680)
            window.show()
            window.show_settings('Organización')
            QApplication.processEvents()
            admin = window.admin_page
            for card in (admin.organization_list.parentWidget(), admin.project_list.parentWidget()):
                self.assertGreaterEqual(card.height(), ADMIN_LIST_MIN_HEIGHT)
            self.assertTrue(admin.isAncestorOf(window.hours_card))  # below them: the section scrolls
            self.assertGreater(window.hours_card.height(), 0)
        finally:
            window.close()

class BackupCardUiTests(_DataDirUiCase):
    def _card(self, window, folder):
        card = window.backup_card
        card.choose_folder = lambda: str(folder)
        card.change_button.click()
        return card

    def test_back_up_now_and_change_the_options(self):
        from teams_lite.backup import load_backup_settings
        storage = Storage(self.data)
        meeting = storage.create_meeting('Daily')
        storage.finish_meeting(meeting)
        (self.data / meeting / 'minutes.md').write_text('# Minuta', encoding='utf-8')
        window = self._window()
        try:
            self.assertFalse(window.admin_page.isAncestorOf(window.backup_card))  # its own section now
            self.assertTrue(window.backups_page.isAncestorOf(window.backup_card))
            card = self._card(window, self.out)
            self.assertEqual(str(self.out), load_backup_settings(self.data).folder)
            self.assertIn(str(self.out), card.folder_label.text())
            card.now_button.click()
            self._wait_for(lambda: 'Último respaldo' in card.status_label.text())
            self.assertTrue((self.out / meeting / 'minutes.md').is_file())
            self.assertIn('Respaldo listo', window.status_label.text())
            self.assertIsNotNone(load_backup_settings(self.data).last_utc)
            self.assertFalse(card.restore_button.isEnabled())  # meetings are here: nothing to restore over

            card.enabled_checkbox.setChecked(False)
            self.assertFalse(load_backup_settings(self.data).enabled)
        finally:
            window.close()

    def test_restore_on_a_new_pc(self):
        from teams_lite.backup import run_backup
        storage = Storage(self.other)  # the old PC
        meeting = storage.create_meeting('Daily')
        storage.finish_meeting(meeting)
        run_backup(self.other, self.out)
        window = self._window()  # a new, empty Zenith Meet
        try:
            card = self._card(window, self.out)
            self.assertTrue(card.restore_button.isEnabled())
            card.confirm = mock.Mock(return_value=False)
            card.restore_button.click()
            self.assertEqual([], Storage(self.data).list_meetings())  # nothing happens without confirming
            card.confirm = mock.Mock(return_value=True)
            card.restore_button.click()
            self.assertEqual(['Daily'], [row['title'] for row in Storage(self.data).list_meetings()])
            self.assertIn('Se restauró 1 reunión', window.status_label.text())
            self.assertFalse(card.restore_button.isEnabled())
        finally:
            window.close()

    def test_the_daily_backup_runs_only_when_due(self):
        from teams_lite.backup import BackupSettings, load_backup_settings, save_backup_settings
        window = self._window()
        try:
            self.assertTrue(load_backup_settings(self.data).install_id)  # this install is named on first open
            with mock.patch.object(window.backup_card, 'run_now') as run_now:
                window.backup_card.run_if_due()
                run_now.assert_not_called()  # no meetings yet: a new PC is offered Restaurar instead
            storage = Storage(self.data)
            storage.finish_meeting(storage.create_meeting('Daily'))
            save_backup_settings(self.data, BackupSettings(True, str(self.out), None))
            window.backup_card.reload()
            with mock.patch.object(window.backup_card, 'run_now') as run_now:
                window.backup_card.run_if_due()
                run_now.assert_called_once_with()
            save_backup_settings(self.data, BackupSettings(False, str(self.out), None))
            window.backup_card.reload()
            with mock.patch.object(window.backup_card, 'run_now') as run_now:
                window.backup_card.run_if_due()
                run_now.assert_not_called()
        finally:
            window.close()


class CallRecapUiTests(_DataDirUiCase):
    TEAMS_IN_CALL = [('MSTeams_8wekyb3d8bbwe', 100, 0)]
    PROMPT = 'Parece que estás en una llamada de Teams. ¿Quieres grabar?'

    def _last_daily(self):
        storage = Storage(self.data)
        meeting = storage.create_meeting('Daily Zenith')
        storage.finish_meeting(meeting)
        (self.data / meeting / 'minutes.md').write_text(
            '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n| Migrar el CRM | Luis | 01/01/2020 |\n',
            encoding='utf-8')
        return storage

    def _window_in_daily(self):
        from teams_lite.call_detection import CallWatcher
        window = self._window()
        window._call_timer.stop()
        window._call_watcher = CallWatcher(confirm_seconds=0)
        # Stop only these patches: stopall would also lift the module-wide guard against real Teams windows.
        for patcher in (mock.patch('teams_lite.app.microphone_users', return_value=self.TEAMS_IN_CALL),
                        mock.patch('teams_lite.app.teams_meeting_title', return_value='Daily Zenith')):
            started = patcher.start()
            self.addCleanup(patcher.stop)
        self.title = started
        return window

    RECAP = 'La última Daily Zenith dejó 1 tarea pendiente, 1 vencida.'

    def test_the_recap_comes_with_the_question_to_record(self):
        self._last_daily()
        window = self._window_in_daily()
        try:
            window._check_for_call()
            window._check_for_call()
            self.assertEqual(f'{self.RECAP} {self.PROMPT}', window.mascot.bubble.text())
            window.mascot.bubble.hide()
            window._check_for_call()
            self.assertTrue(window.mascot.bubble.isHidden())  # once per call
        finally:
            window.close()

    def test_the_project_named_in_the_title_gives_the_recap_and_the_place_to_record(self):
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        daily = storage.create_project(zenith, 'Daily')
        kickoff = storage.create_meeting('Kickoff', organization_id=zenith, project_id=daily)
        storage.finish_meeting(kickoff)
        (self.data / kickoff / 'minutes.md').write_text(
            '## Decisiones\n- Migrar en enero\n## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
            '| Migrar el CRM | Luis | 01/01/2020 |\n', encoding='utf-8')
        window = self._window_in_daily()  # the Teams meeting is "Daily Zenith"
        try:
            window._check_for_call()
            window._check_for_call()
            self.assertEqual('En Zenith › Daily hay 1 tarea pendiente, 1 vencida. Últimas decisiones: Migrar en enero. '
                             + self.PROMPT, window.mascot.bubble.text())
            window._start_recording = mock.Mock(return_value=True)
            window.mascot.record_button.click()
            prompt = window._place_prompt
            self.assertEqual((zenith, daily), prompt.placement())  # one click when the guess is right
            self.assertIn('Geko sugiere Zenith › Daily', prompt.findChild(QLabel, 'fieldHint').text())
            prompt.picker.set_placement(None, None)  # she picks the Cofre instead
            prompt.accept()
            window._start_recording.assert_called_once_with('Reunión rápida', None, None, name_from_teams=True,
                                                            keep_place=True)
        finally:
            window.close()

    def test_while_recording_geko_or_the_status_line_says_it_alone(self):
        self._last_daily()
        window = self._window_in_daily()
        try:
            window.recorder = mock.Mock()
            window.meeting_id = 'otra'
            window._check_for_call()
            self.assertEqual(self.RECAP, window.mascot.bubble.text())
            self.assertEqual(self.RECAP, window.status_label.text())
        finally:
            window.recorder = None
            window.close()

    def test_the_title_may_arrive_later_and_the_option_turns_it_off(self):
        self._last_daily()
        window = self._window_in_daily()
        try:
            window.recorder = mock.Mock()
            self.title.return_value = None  # still in the lobby
            window._check_for_call()
            self.assertNotEqual(self.RECAP, window.status_label.text())
            self.title.return_value = 'Daily Zenith'
            window._check_for_call()
            self.assertEqual(self.RECAP, window.status_label.text())
        finally:
            window.recorder = None
            window.close()
        window = self._window_in_daily()
        try:
            page = window.mascot_page
            self.assertTrue(page.recap_on_call_checkbox.isChecked())
            page.recap_on_call_checkbox.setChecked(False)
            from teams_lite.mascot import load_mascot_settings
            self.assertFalse(load_mascot_settings(self.data).recap_on_call)
            window._check_for_call()
            window._check_for_call()
            self.assertEqual(self.PROMPT, window.mascot.bubble.text())
        finally:
            window.close()


class CallEndPromptUiTests(_DataDirUiCase):
    TEAMS_IN_CALL = [('MSTeams_8wekyb3d8bbwe', 100, 0)]
    TEAMS_HUNG_UP = [('MSTeams_8wekyb3d8bbwe', 100, 200)]

    def _recording_window(self):
        from teams_lite.call_detection import CallEndWatcher
        window = self._window()
        window._call_timer.stop()
        window._call_end_watcher = CallEndWatcher(confirm_seconds=0)
        window.recorder = mock.Mock()  # recording, without opening real audio devices
        window.mascot.set_recording(True)
        window.stop_recording = mock.Mock()
        patcher = mock.patch('teams_lite.app.microphone_users', return_value=self.TEAMS_IN_CALL)
        self.users = patcher.start()
        self.addCleanup(patcher.stop)  # not stopall: it would lift the module-wide Teams window guard
        return window

    def _hang_up(self, window):
        window._check_for_call()  # in the call
        self.users.return_value = self.TEAMS_HUNG_UP
        window._check_for_call()  # Teams let go of the microphone

    def test_geko_offers_to_stop_once_when_the_call_ends(self):
        window = self._recording_window()
        try:
            self._hang_up(window)
            self.assertEqual('Parece que terminó la llamada de Teams. ¿Termino la grabación?',
                             window.mascot.bubble.text())
            self.assertTrue(window.mascot.actions_open())
            self.assertEqual('Detener', window.mascot.record_button.text())

            window.mascot.bubble.hide()
            window._check_for_call()
            self.assertTrue(window.mascot.bubble.isHidden())  # asked once

            window.mascot.record_button.click()
            window.stop_recording.assert_called_once_with()
        finally:
            window.recorder = None
            window.close()

    def test_with_geko_hidden_a_window_offers_to_stop(self):
        window = self._recording_window()
        try:
            window.mascot_page.show_checkbox.setChecked(False)
            self._hang_up(window)
            prompt = window._call_prompt
            self.assertTrue(prompt.isVisible())
            self.assertEqual('Parece que terminó la llamada de Teams. ¿Termino la grabación?', prompt.text())
            [stop] = [button for button in prompt.buttons() if button.text() == 'Terminar']
            stop.click()
            window.stop_recording.assert_called_once_with()
        finally:
            window._call_prompt.close()
            window.recorder = None
            window.close()

    def test_turning_the_option_off_never_offers_to_stop(self):
        window = self._recording_window()
        try:
            page = window.mascot_page
            self.assertTrue(page.ask_on_call_end_checkbox.isChecked())
            page.ask_on_call_end_checkbox.setChecked(False)
            from teams_lite.mascot import load_mascot_settings
            self.assertFalse(load_mascot_settings(self.data).ask_on_call_end)
            self._hang_up(window)
            self.assertNotIn('¿Termino la grabación?', window.mascot.bubble.text())
            self.assertIsNone(window._call_prompt)
        finally:
            window.recorder = None
            window.close()


class LibrarySearchUiTests(_DataDirUiCase):
    def _meeting(self, storage, title, turns=(), minutes=None, **placement):
        from teams_lite.transcription import TranscriptSegment, export_transcript
        meeting = storage.create_meeting(title, **placement)
        storage.finish_meeting(meeting)
        folder = self.data / meeting
        if turns:
            export_transcript([TranscriptSegment(start, start + 4, 'remote', speaker, text)
                               for start, speaker, text in turns],
                              folder / 'transcript.json', folder / 'transcript.txt')
        if minutes is not None:
            (folder / 'minutes.md').write_text(minutes, encoding='utf-8')
        return meeting

    def test_search_lists_matching_lines_and_opens_the_transcript_line(self):
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        target = self._meeting(storage, 'Daily CRM',
                               [(0, 'Ana', 'Hola'), (30, 'Luis', 'La migración del CRM'), (60, 'Ana', 'Chau')],
                               organization_id=zenith, project_id=crm)
        self._meeting(storage, 'Otra', [(0, 'Ana', 'nada que ver')])
        window = self._window()
        try:
            page = window.preview_page
            window.side_nav.setCurrentRow(1)
            page.search_box.setText('MIGRACION')
            page.run_search()
            self.assertIs(page.stack.currentWidget(), page.search_results)
            self.assertEqual(1, page.search_results.count())
            row = page.search_results.item(0).text()
            self.assertIn('Daily CRM · Zenith › CRM', row)
            self.assertIn('[00:30] Luis: La migración del CRM', row)

            page.search_results.itemActivated.emit(page.search_results.item(0))
            self.assertEqual(0, window.side_nav.currentRow())
            self.assertEqual(target, window._selected_meeting_id())
            self.assertIs(window.transcript_stack.currentWidget(), window.transcript_table)
            self.assertEqual([1], [index.row() for index in window.transcript_table.selectionModel().selectedRows()])
        finally:
            window.close()

    def test_a_minutes_hit_opens_the_minutes_and_clearing_restores_browsing(self):
        storage = Storage(self.data)
        meeting = self._meeting(storage, 'Kickoff', minutes='# Minuta\n\n## Decisiones\n- Usar Azure\n')
        window = self._window()
        try:
            page = window.preview_page
            window.side_nav.setCurrentRow(1)
            browsing = page.stack.currentWidget()
            page.search_box.setText('azure')  # typing searches by itself after a short pause
            self._wait_for(lambda: page.stack.currentWidget() is page.search_results)
            self.assertEqual(['Kickoff · Cofre de reuniones\nMinuta: Usar Azure'],
                             [page.search_results.item(row).text() for row in range(page.search_results.count())])

            page.search_box.setText('zzz-no-existe')
            page.run_search()
            self.assertIs(page.stack.currentWidget(), page.empty_label)
            self.assertIn('zzz-no-existe', page.empty_label.text())

            page.search_box.clear()
            page.run_search()
            self.assertIs(page.stack.currentWidget(), browsing)

            page.search_box.setText('azure')
            page.run_search()
            page.search_results.itemActivated.emit(page.search_results.item(0))
            self.assertEqual(meeting, window._selected_meeting_id())
            self.assertIs(window.transcript_stack.currentWidget(), window.minutes_view)
        finally:
            window.close()

    def test_a_breadcrumb_click_leaves_the_search(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Atlas')
        window = self._window()
        try:
            page = window.preview_page
            window.side_nav.setCurrentRow(1)
            page.search_box.setText('atlas')
            page.run_search()
            self.assertEqual(1, page.search_results.count())
            page.go_to_level(0)
            self.assertEqual('', page.search_box.text())
            self.assertIs(page.stack.currentWidget(), page.grid)
        finally:
            window.close()


class TasksSectionUiTests(_DataDirUiCase):
    TABLE = '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
    TUESDAY = '2026-12-01T15:00:00+00:00'  # Tuesday 1 December 2026, midday in Chile

    def _meeting(self, storage, title, rows, started=TUESDAY, **placement):
        meeting = storage.create_meeting(title, **placement)
        storage.finish_meeting(meeting)
        with storage._connect() as db:
            db.execute('UPDATE meetings SET started_utc=? WHERE id=?', (started, meeting))
        if rows is not None:
            (self.data / meeting / 'minutes.md').write_text(self.TABLE + rows, encoding='utf-8')
        return meeting

    def _tasks_window(self, today):
        window = self._window()
        window.tasks_page.today = lambda: today
        return window

    @staticmethod
    def _rows(page, state='pending'):
        """The cards of one board column, top to bottom: (task, owner, date, meeting)."""
        return [(card.task.text, card.owner_label.text(), card.due_label.text(), card.meeting_label.text())
                for card in page.columns[state].cards]

    @staticmethod
    def _card(page, text):
        return next(card for column in page.columns.values() for card in column.cards if card.task.text == text)

    def test_the_tasks_toolbar_fits_its_texts_in_a_normal_window(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Daily', '| Llamar al cliente | Bea | ayer |\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            # 1400 px with Segoe UI; the offscreen test font is about a seventh wider.
            window.resize(1600, 860)
            window.show()
            window.side_nav.setCurrentRow(2)
            for _ in range(5):  # the counts change the chips, then the layout settles
                self.application.processEvents()
            page = window.tasks_page
            for widget in (page.pending_chip, page.overdue_chip, page.done_chip, page.decisions_chip,
                           page.tasks_button, page.week_button, page.decisions_button):
                if widget.isVisible():  # «0 vencidas» hides
                    self.assertGreaterEqual(widget.width(), widget.sizeHint().width(), widget.text())
            for button in (page.export_button, page.copy_button, page.copy_solved_button):
                self.assertEqual(button.text(), '')  # an icon, explained by its tooltip
                self.assertTrue(button.toolTip())
                self.assertTrue(button.accessibleName())
                self.assertGreaterEqual(button.width(), button.sizeHint().width(), button.accessibleName())
        finally:
            window.close()

    def test_tasks_section_is_a_kanban_board_that_filters_and_marks_tasks_done(self):
        from teams_lite.tasks import load_done
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        filed = self._meeting(storage, 'Daily CRM',
                              '| Migrar el CRM | Luis | viernes |\n| Enviar la propuesta | Ana | No indicado |\n',
                              organization_id=zenith, project_id=crm)
        self._meeting(storage, 'Suelta', '| Llamar al cliente | Bea | hoy |\n', started='2026-12-01T16:00:00+00:00')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            page = window.tasks_page
            self.assertEqual(['Grabar', 'Biblioteca', 'Tareas', 'Configuración'],
                             [window.side_nav.item(row).text() for row in range(window.side_nav.count())])
            window.side_nav.setCurrentRow(2)
            self.assertIs(window.pages.currentWidget(), page)
            self.assertIs(page.stack.currentWidget(), page.board)
            self.assertEqual(['Pendientes', 'En progreso', 'Bloqueadas', 'Hechas'],
                             [column.title.text() for column in page.columns.values()])
            self.assertEqual([('Llamar al cliente', 'Bea', 'mar 01/12', 'Suelta'),
                              ('Migrar el CRM', 'Luis', 'vie 04/12', 'Daily CRM'),
                              ('Enviar la propuesta', 'Ana', 'mar 08/12 (estimada)', 'Daily CRM')], self._rows(page))
            self.assertEqual(['3', '0', '0', '0'], [column.count_label.text() for column in page.columns.values()])
            self.assertEqual('3 pendientes · 0 hechas · 0 decisiones', page.summary())

            self.assertFalse(page.project_combo.isEnabled())  # a project belongs to an organization
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Zenith'))
            page.project_combo.setCurrentIndex(page.project_combo.findText('CRM'))
            self.assertEqual(['Migrar el CRM', 'Enviar la propuesta'], [row[0] for row in self._rows(page)])

            self._card(page, 'Migrar el CRM').check.setChecked(True)  # checking a card finishes it
            self.assertEqual(['Enviar la propuesta'], [row[0] for row in self._rows(page)])
            self.assertEqual(['Migrar el CRM'], [row[0] for row in self._rows(page, 'done')])
            self.assertTrue(self._card(page, 'Migrar el CRM').check.isChecked())
            self.assertEqual('1 pendiente · 1 hecha · 0 decisiones', page.summary())
            self.assertEqual(1, len(load_done(self.data / filed)))
        finally:
            window.close()

        window = self._tasks_window(date(2026, 12, 1))  # the board survives a restart (same day: Hechas shows recent ones)
        try:
            window.side_nav.setCurrentRow(2)
            self.assertEqual(['Llamar al cliente', 'Enviar la propuesta'],
                             [row[0] for row in self._rows(window.tasks_page)])
            self.assertEqual(['Migrar el CRM'], [row[0] for row in self._rows(window.tasks_page, 'done')])
        finally:
            window.close()

    def test_tasks_move_between_columns_with_the_menu_or_by_dragging(self):
        from PySide6.QtCore import QMimeData, QPointF
        from PySide6.QtGui import QDropEvent
        from teams_lite.tasks import load_states
        from teams_lite.tasks_ui import TASK_MIME
        storage = Storage(self.data)
        meeting = self._meeting(storage, 'Daily', '| Migrar el CRM | Luis | viernes |\n'
                                '| Enviar la propuesta | Ana | viernes |\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            card = self._card(page, 'Migrar el CRM')
            actions = {action.text(): action for action in card.menu.actions() if action.text()}
            self.assertEqual(['Mover a Pendientes', 'Mover a En progreso', 'Mover a Bloqueadas', 'Mover a Hechas',
                              'Ver minuta'], list(actions))
            self.assertFalse(actions['Mover a Pendientes'].isEnabled())  # it is already there
            actions['Mover a En progreso'].trigger()
            self.assertEqual(['Migrar el CRM'], [row[0] for row in self._rows(page, 'progress')])
            self.assertEqual(['1', '1', '0', '0'], [column.count_label.text() for column in page.columns.values()])

            dragged = self._card(page, 'Enviar la propuesta').task
            mime = QMimeData()
            mime.setData(TASK_MIME, f'{dragged.meeting_id}\x1f{dragged.key}'.encode('utf-8'))
            page.columns['blocked'].dropEvent(QDropEvent(QPointF(10, 10), Qt.DropAction.MoveAction, mime,
                                                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            self.assertEqual(['Enviar la propuesta'], [row[0] for row in self._rows(page, 'blocked')])
            self.assertEqual({'progress', 'blocked'}, set(load_states(self.data / meeting).values()))

            self._card(page, 'Enviar la propuesta').check.setChecked(True)
            self._card(page, 'Enviar la propuesta').check.setChecked(False)  # back to the column it was in
            self.assertEqual(['Enviar la propuesta'], [row[0] for row in self._rows(page, 'blocked')])
            self.assertEqual('2 pendientes · 0 hechas · 0 decisiones', page.summary())  # in progress counts too
        finally:
            window.close()

    def test_a_task_opens_its_detail_in_a_side_panel(self):
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        meeting = self._meeting(storage, 'Kickoff', '| Revisar el contrato | Ana | No indicado |\n'
                                '| Migrar el CRM | Luis | viernes |\n', organization_id=zenith)
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertTrue(page.detail.isHidden())
            QTest.mouseClick(self._card(page, 'Revisar el contrato').title, Qt.MouseButton.LeftButton)
            detail = page.detail
            self.assertFalse(detail.isHidden())
            self.assertIs(window.pages.currentWidget(), page)  # without leaving Tareas
            self.assertTrue(self._card(page, 'Revisar el contrato').property('selected'))
            self.assertEqual(('Detalle de tarea', 'Revisar el contrato', 'Pendiente', 'Ana', 'mar 08/12 (estimada)',
                              'Kickoff · mar 01/12', 'Zenith'),
                             (detail.heading.text(), detail.title.text(), detail.state_pill.text(),
                              detail.owner_combo.currentText(), detail.due_value.text(), detail.meeting_value.text(),
                              detail.place_value.text()))
            self.assertIn('5 días hábiles', detail.due_value.toolTip())

            detail.state_combo.setCurrentIndex(detail.state_combo.findData('blocked'))
            detail.state_combo.activated.emit(detail.state_combo.currentIndex())
            self.assertEqual(['Revisar el contrato'], [row[0] for row in self._rows(page, 'blocked')])
            self.assertEqual('Bloqueada', detail.state_pill.text())  # the panel follows the task
            self.assertTrue(self._card(page, 'Revisar el contrato').property('selected'))

            detail.close_button.click()
            self.assertTrue(detail.isHidden())
            self.assertFalse(self._card(page, 'Revisar el contrato').property('selected'))

            self._card(page, 'Migrar el CRM').clicked.emit()
            detail.open_button.click()  # Ver minuta
            self.assertEqual(0, window.side_nav.currentRow())
            self.assertEqual(meeting, window._selected_meeting_id())
            self.assertIs(window.transcript_stack.currentWidget(), window.minutes_view)
        finally:
            window.close()

    def test_a_tasks_owner_and_solution_are_changed_in_its_detail_panel(self):
        storage = Storage(self.data)
        meeting = self._meeting(storage, 'Kickoff', '| Revisar el contrato | Ana | lunes |\n'
                                '| Migrar el CRM | Luis | viernes |\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self._card(page, 'Revisar el contrato').clicked.emit()
            detail = page.detail
            combo = detail.owner_combo
            self.assertTrue(combo.isEditable())  # pick someone or type a new name
            self.assertEqual(['Ana', 'Luis'], [combo.itemText(index) for index in range(combo.count())])
            self.assertEqual(('Ana', ''), (combo.currentText(), detail.solution_input.toPlainText()))
            self.assertFalse(detail.save_button.isEnabled())  # nothing to save yet

            combo.setEditText('Bea')
            detail.solution_input.setPlainText('Firmado por el cliente.')
            self.assertTrue(detail.save_button.isEnabled())
            self._card(page, 'Migrar el CRM').check.setChecked(True)  # the board changes: the edits stay
            self.assertEqual(('Bea', 'Firmado por el cliente.'), (combo.currentText(), detail.solution_input.toPlainText()))
            detail.save_button.click()

            card = self._card(page, 'Revisar el contrato')
            self.assertEqual('Bea', card.owner_label.text())
            self.assertTrue(card.property('selected'))
            self.assertFalse(detail.save_button.isEnabled())
            self.assertIn('Bea', [page.owner_combo.itemText(index) for index in range(page.owner_combo.count())])
            self.assertIn('Ana', combo.toolTip())  # who the minutes named
        finally:
            window.close()

        window = self._window()  # saved with the meeting
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self._card(page, 'Revisar el contrato').clicked.emit()
            self.assertEqual(('Bea', 'Firmado por el cliente.'),
                             (page.detail.owner_combo.currentText(), page.detail.solution_input.toPlainText()))
            page.detail.owner_combo.setEditText('')  # blank: back to the minutes' owner
            page.detail.save_button.click()
            self.assertEqual('Ana', self._card(page, 'Revisar el contrato').owner_label.text())
            self.assertTrue((self.data / meeting / 'tasks.json').exists())
        finally:
            window.close()

    def test_a_tasks_priority_orders_its_column_and_its_description_is_saved(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Kickoff', '| Revisar el contrato | Ana | lunes |\n| Migrar el CRM | Luis | viernes |\n'
                      '| Llamar al cliente | Bea | hoy |\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual(['Revisar el contrato', 'Migrar el CRM', 'Llamar al cliente'],
                             [row[0] for row in self._rows(page)])
            self.assertEqual('Prioridad media', self._card(page, 'Migrar el CRM').priority_label.text())

            self._card(page, 'Llamar al cliente').clicked.emit()
            detail = page.detail
            combo = detail.priority_combo
            self.assertEqual(['Alta', 'Media', 'Baja'], [combo.itemText(index) for index in range(combo.count())])
            self.assertEqual('Media', combo.currentText())
            combo.setCurrentIndex(combo.findText('Alta'))
            combo.activated.emit(combo.currentIndex())  # saved at once, like the column
            self._card(page, 'Revisar el contrato').clicked.emit()
            detail.priority_combo.setCurrentIndex(detail.priority_combo.findText('Baja'))
            detail.priority_combo.activated.emit(detail.priority_combo.currentIndex())
            self.assertEqual(['Llamar al cliente', 'Migrar el CRM', 'Revisar el contrato'],
                             [row[0] for row in self._rows(page)])  # Alta first, Baja last
            self.assertEqual('Prioridad alta', self._card(page, 'Llamar al cliente').priority_label.text())

            self.assertEqual('', detail.description_input.toPlainText())
            detail.description_input.setPlainText('Pedir la versión firmada.')
            self.assertTrue(detail.save_button.isEnabled())
            detail.save_button.click()
            self.assertFalse(detail.save_button.isEnabled())
        finally:
            window.close()

        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self._card(page, 'Revisar el contrato').clicked.emit()
            self.assertEqual(('Baja', 'Pedir la versión firmada.'),
                             (page.detail.priority_combo.currentText(), page.detail.description_input.toPlainText()))
        finally:
            window.close()

    def test_tasks_can_be_added_by_hand_and_deleted(self):
        from PySide6.QtCore import QDate
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        storage.create_project(zenith, 'CRM')
        self._meeting(storage, 'Kickoff', '| Revisar el contrato | Ana | lunes |\n', organization_id=zenith)
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Zenith'))
            page.add_button.click()
            dialog = page.add_dialog
            self.assertFalse(dialog.isHidden())
            self.assertFalse(dialog.add_button.isEnabled())  # a task needs its text
            self.assertEqual(date(2026, 12, 8), dialog.due_input.date().toPython())  # 5 business days, as usual
            self.assertEqual(('Zenith', 'Sin proyecto'),  # where the filters point
                             (dialog.organization_combo.currentText(), dialog.project_combo.currentText()))
            self.assertIn('Ana', [dialog.owner_combo.itemText(index) for index in range(dialog.owner_combo.count())])
            dialog.text_input.setText('Renovar el dominio')
            self.assertTrue(dialog.add_button.isEnabled())
            dialog.owner_combo.setEditText('Bea')
            dialog.due_input.setDate(QDate(2026, 12, 4))
            dialog.priority_combo.setCurrentIndex(dialog.priority_combo.findText('Alta'))
            dialog.description_input.setPlainText('Vence el 5.')
            dialog.add_button.click()
            self.assertTrue(dialog.isHidden())

            card = self._card(page, 'Renovar el dominio')
            self.assertEqual(('Bea', 'vie 04/12', 'Agregada a mano', 'Prioridad alta'),
                             (card.owner_label.text(), card.due_label.text(), card.meeting_label.text(),
                              card.priority_label.text()))
            actions = {action.text(): action for action in card.menu.actions() if action.text()}
            self.assertNotIn('Ver minuta', actions)  # it has no minutes
            card.clicked.emit()
            detail = page.detail
            self.assertTrue(detail.open_button.isHidden())
            self.assertEqual(('Agregada a mano · mar 01/12', 'Zenith', 'Vence el 5.'),
                             (detail.meeting_value.text(), detail.place_value.text(),
                              detail.description_input.toPlainText()))
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Todas las organizaciones'))
            self.assertIn('Renovar el dominio', [row[0] for row in self._rows(page)])
            page.organization_combo.setCurrentIndex(page.organization_combo.findData('__none__'))  # the Cofre
            self.assertNotIn('Renovar el dominio', [row[0] for row in self._rows(page)])
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Zenith'))

            asked = []
            page.confirm_delete = lambda text: asked.append(text) or False
            self._card(page, 'Renovar el dominio').menu.actions()[-1].trigger()  # Eliminar tarea, last
            self.assertEqual(['Renovar el dominio'], asked)
            self.assertIn('Renovar el dominio', [row[0] for row in self._rows(page)])
            page.confirm_delete = lambda text: True
            self._card(page, 'Renovar el dominio').menu.actions()[-1].trigger()
            self.assertNotIn('Renovar el dominio', [row[0] for row in self._rows(page)])
            self.assertTrue(detail.isHidden())
            self.assertEqual(['Ver minuta'], [action.text() for action in self._card(page, 'Revisar el contrato')
                                              .menu.actions() if action.text() in ('Ver minuta', 'Eliminar tarea')])
        finally:
            window.close()

    def test_geko_sums_up_the_task_in_its_panel_and_can_say_it(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Kickoff', '| Revisar el contrato | Ana | lunes |\n| Migrar el CRM | Ana | viernes |\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self._card(page, 'Migrar el CRM').clicked.emit()
            said = 'Vence en 3 días. Ana tiene 1 pendiente más. Su reunión dejó 1 pendiente más.'
            self.assertEqual(said, page.detail.context_value.text())
            self.assertEqual('Que lo diga Geko', page.detail.astro_button.text())
            self.assertIn('Geko dice', [label.text() for label in page.detail.context_row.findChildren(QLabel)])
            self.assertTrue(page.detail.astro_button.toolTip().startswith('Geko lo dice'))
            page.detail.astro_button.click()
            self.assertEqual(said, window.mascot.bubble.text())

            window.mascot_page.show_checkbox.setChecked(False)  # Geko hidden: the status line says it
            page.detail.astro_button.click()
            self.assertEqual(said, window.status_label.text())
        finally:
            window.close()

    def test_the_done_column_shows_recently_finished_tasks_unless_all_are_asked_for(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Antigua', '| Enviar el acta | Bea | Realizado |\n',
                      started='2026-10-20T15:00:00+00:00')
        self._meeting(storage, 'Daily', '| Migrar el CRM | Luis | viernes |\n| Revisar el contrato | Ana | lunes |\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            done = page.columns['done']
            self._card(page, 'Migrar el CRM').check.setChecked(True)  # finished today
            self.assertEqual(['Últimos 7 días', 'Últimos 30 días', 'Todas'],
                             [done.range_combo.itemText(index) for index in range(done.range_combo.count())])
            self.assertEqual(['Migrar el CRM'], [row[0] for row in self._rows(page, 'done')])
            self.assertEqual('1', done.count_label.text())
            self.assertFalse(done.hidden_label.isHidden())
            self.assertEqual('1 más antigua oculta', done.hidden_label.text())
            self.assertEqual('1 pendiente · 2 hechas · 0 decisiones', page.summary())  # still counted
            self.assertFalse(any(column.range_combo for state, column in page.columns.items() if state != 'done'))

            done.range_combo.setCurrentIndex(done.range_combo.findText('Últimos 30 días'))
            self.assertEqual(['Migrar el CRM'], [row[0] for row in self._rows(page, 'done')])
            done.range_combo.setCurrentIndex(done.range_combo.findText('Todas'))
            self.assertEqual(['Migrar el CRM', 'Enviar el acta'], [row[0] for row in self._rows(page, 'done')])
            self.assertEqual('2', done.count_label.text())
            self.assertTrue(done.hidden_label.isHidden())
        finally:
            window.close()

    def test_double_clicking_a_task_opens_its_meeting_minutes(self):
        storage = Storage(self.data)
        meeting = self._meeting(storage, 'Kickoff', '| Revisar el contrato | Ana | lunes |\n')
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            QTest.mouseDClick(self._card(window.tasks_page, 'Revisar el contrato'), Qt.MouseButton.LeftButton)
            self.assertEqual(0, window.side_nav.currentRow())
            self.assertEqual(meeting, window._selected_meeting_id())
            self.assertIs(window.transcript_stack.currentWidget(), window.minutes_view)
        finally:
            window.close()

    def test_without_tasks_the_section_says_where_they_come_from(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Sin minuta', None)
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertIs(page.stack.currentWidget(), page.empty_state)
            self.assertIn('minuta', page.empty_state.text())
        finally:
            window.close()

    def test_overdue_tasks_are_marked_and_counted(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Seguimiento', '| Llamar al cliente | Bea | hoy |\n'
                      '| Migrar el CRM | Luis | 15/12/2026 |\n| Enviar la propuesta | Ana | No indicado |\n')
        window = self._tasks_window(date(2026, 12, 9))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual(['Vencida · mar 01/12', 'mar 15/12', 'Vencida · mar 08/12 (estimada)'],
                             [row[2] for row in self._rows(page)])
            self.assertEqual('3 pendientes · 2 vencidas · 0 hechas · 0 decisiones', page.summary())
            self.assertEqual('En la minuta: «No indicado». Sin fecha: 5 días hábiles después de la reunión.',
                             self._card(page, 'Enviar la propuesta').due_label.toolTip())
            self.assertEqual('En la minuta: «hoy».', self._card(page, 'Llamar al cliente').due_label.toolTip())
            self.assertEqual(['cardMetaOverdue', 'cardMeta', 'cardMetaOverdue'],
                             [card.due_label.objectName() for card in page.columns['pending'].cards])

            self._card(page, 'Llamar al cliente').check.setChecked(True)  # a done task is never overdue
            self.assertEqual('2 pendientes · 1 vencida · 1 hecha · 0 decisiones', page.summary())
        finally:
            window.close()

    def test_filter_by_owner_and_copy_the_pending_tasks_for_teams(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Daily CRM', '| Migrar el CRM | Luis | viernes |\n| Enviar la propuesta | ana | No indicado |\n'
                      '| Llamar al cliente | Ana | hoy |\n| Enviar el acta | Bea | Realizado |\n')
        window = self._tasks_window(date(2026, 12, 3))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual(['Todos los responsables', 'ana', 'Bea', 'Luis'],
                             [page.owner_combo.itemText(index) for index in range(page.owner_combo.count())])

            page.copy_button.click()
            self.assertEqual('Tareas pendientes:\n'
                             'ana: Llamar al cliente (mar 01/12, vencida)\n'
                             'ana: Enviar la propuesta (mar 08/12, estimada)\n'
                             'Luis: Migrar el CRM (vie 04/12)\n',
                             QApplication.clipboard().text())  # done tasks stay out; owners ignore case
            self.assertEqual('3 tareas copiadas. Pégalas en el chat de Teams.', window.status_label.text())

            page.owner_combo.setCurrentIndex(page.owner_combo.findText('Luis'))
            self.assertEqual(['Migrar el CRM'], [row[0] for row in self._rows(page)])
            self.assertEqual('1 pendiente · 0 hechas · 0 decisiones', page.summary())
            page.copy_button.click()
            self.assertEqual('Tareas pendientes:\nLuis: Migrar el CRM (vie 04/12)\n', QApplication.clipboard().text())

            page.owner_combo.setCurrentIndex(page.owner_combo.findText('Bea'))
            self.assertFalse(page.copy_button.isEnabled())  # nothing pending to send
            page.refresh()
            self.assertEqual('Bea', page.owner_combo.currentText())  # the choice survives a refresh
        finally:
            window.close()

    @staticmethod
    def _table(html_text):
        """The cells of a copied HTML table, row by row."""
        import html
        import re
        return [[html.unescape(re.sub(r'<[^>]+>', '', cell)).strip()
                 for cell in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', row, re.S)]
                for row in re.findall(r'<tr[^>]*>(.*?)</tr>', html_text, re.S)]

    def test_copy_for_teams_is_a_table_of_every_pending_task_or_of_the_selected_one(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Daily CRM', '| Migrar el CRM | Luis | viernes |\n| Llamar al cliente | Ana | hoy |\n'
                      '| Enviar el acta | Bea | Realizado |\n| Revisar <b>&</b> firmar | ana | No indicado |\n')
        window = self._tasks_window(date(2026, 12, 3))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            header = ['Tarea', 'Responsable', 'Fecha', 'Prioridad', 'Estado', 'Reunión']
            self._card(page, 'Migrar el CRM').move_requested.emit('progress')

            page.copy_button.click()  # every pending task of the filters
            mime = QApplication.clipboard().mimeData()
            self.assertEqual([header,
                              ['Llamar al cliente', 'Ana', 'mar 01/12 (vencida)', 'Media', 'Pendiente', 'Daily CRM'],
                              ['Revisar <b>&</b> firmar', 'Ana', 'mar 08/12 (estimada)', 'Media', 'Pendiente',
                               'Daily CRM'],
                              ['Migrar el CRM', 'Luis', 'vie 04/12', 'Media', 'En progreso', 'Daily CRM']],
                             self._table(mime.html()))  # by owner, then date; done ones left out
            self.assertNotIn('<b>&</b>', mime.html())  # the task's text is never read as HTML
            # Chromium (Teams) drops clipboard HTML without an <html> tag and pastes the plain lines instead
            self.assertRegex(mime.html(), r'^<html><body><!--StartFragment--><table .*</table><!--EndFragment-->'
                                          r'</body></html>$')
            self.assertTrue(mime.text().startswith('Tareas pendientes:\nAna: Llamar al cliente'))  # plain too
            self.assertEqual('3 tareas copiadas. Pégalas en el chat de Teams.', window.status_label.text())

            self._card(page, 'Enviar el acta').clicked.emit()  # only the selected one, done or not
            page.detail.copy_button.click()
            mime = QApplication.clipboard().mimeData()
            self.assertEqual([header, ['Enviar el acta', 'Bea', 'Hecha en la reunión', 'Media', 'Hecha', 'Daily CRM']],
                             self._table(mime.html()))
            self.assertEqual('Tarea:\nBea: Enviar el acta (hecha)\n', mime.text())
            self.assertEqual('Tarea copiada como tabla. Pégala en el chat de Teams.', window.status_label.text())
        finally:
            window.close()

    def test_week_view_shows_the_tasks_by_day_from_monday_to_friday(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Daily CRM',
                      '| Migrar el CRM | Luis | 04/12/2026 |\n| Llamar al cliente | Ana | 01/12/2026 |\n'
                      '| Revisar el contrato | Ana | 25/11/2026 |\n| Enviar el acta | Bea | 08/12/2026 |\n'
                      '| Cerrar el mes | Luis | 05/12/2026 |\n')
        window = self._tasks_window(date(2026, 12, 3))  # a Thursday
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page

            def days():
                return [(column.title.text(), [card.task.text for card in column.cards])
                        for column in page.day_columns if not column.isHidden()]

            self.assertEqual('Semana', page.week_button.text())
            page.week_button.click()
            self.assertIs(page.stack.currentWidget(), page.week_view)
            self.assertEqual('Semana del lun 30/11 al vie 04/12', page.week_label.text())
            self.assertEqual([('Atrasadas', ['Revisar el contrato']),  # pending from before this Monday
                              ('lun 30/11', []), ('mar 01/12', ['Llamar al cliente']), ('mié 02/12', []),
                              ('jue 03/12', []),
                              ('vie 04/12', ['Migrar el CRM', 'Cerrar el mes'])],  # Saturday's goes on Friday
                             days())
            self.assertEqual([False, False, False, False, True, False],
                             [bool(column.property('today')) for column in page.day_columns if not column.isHidden()])

            page.owner_combo.setCurrentIndex(page.owner_combo.findText('Ana'))  # one person's week
            self.assertEqual([('Atrasadas', ['Revisar el contrato']), ('lun 30/11', []),
                              ('mar 01/12', ['Llamar al cliente']), ('mié 02/12', []), ('jue 03/12', []),
                              ('vie 04/12', [])], days())
            page.owner_combo.setCurrentIndex(0)

            page.next_week_button.click()
            self.assertEqual('Semana del lun 07/12 al vie 11/12', page.week_label.text())
            self.assertEqual([('lun 07/12', []), ('mar 08/12', ['Enviar el acta']), ('mié 09/12', []),
                              ('jue 10/12', []), ('vie 11/12', [])], days())  # no Atrasadas outside this week
            page.previous_week_button.click()
            page.previous_week_button.click()
            self.assertEqual('Semana del lun 23/11 al vie 27/11', page.week_label.text())
            self.assertEqual(['Revisar el contrato'], dict(days())['mié 25/11'])
            page.this_week_button.click()
            self.assertEqual('Semana del lun 30/11 al vie 04/12', page.week_label.text())

            card = next(card for column in page.day_columns for card in column.cards
                        if card.task.text == 'Migrar el CRM')
            card.clicked.emit()  # the same detail panel as on the board
            self.assertFalse(page.detail.isHidden())
            self.assertEqual('Migrar el CRM', page.detail.title.text())
            self.assertTrue(card.property('selected'))
            card.done_toggled.emit(True)  # and the same actions
            self.assertTrue(next(task for task in page._tasks if task.text == 'Migrar el CRM').done)

            page.tasks_button.click()
            self.assertIs(page.stack.currentWidget(), page.board)
        finally:
            window.close()

    def test_copy_what_was_solved_for_teams(self):
        from teams_lite.tasks import set_done, set_solution, task_key
        storage = Storage(self.data)
        meeting = self._meeting(storage, 'Daily CRM', '| Migrar el CRM | Luis | viernes |\n'
                                '| Enviar la propuesta | Ana | lunes |\n| Llamar al cliente | Ana | hoy |\n'
                                '| Revisar el contrato | Bea | hoy |\n')
        folder = self.data / meeting
        set_done(folder, task_key('Migrar el CRM', 'Luis'), True, on=date(2026, 12, 7))
        set_solution(folder, task_key('Migrar el CRM', 'Luis'), 'Migrado con el script.')
        set_done(folder, task_key('Enviar la propuesta', 'Ana'), True, on=date(2026, 12, 4))
        set_done(folder, task_key('Llamar al cliente', 'Ana'), True, on=date(2026, 11, 2))  # long ago
        window = self._tasks_window(date(2026, 12, 9))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            page.copy_solved_button.click()  # what Hechas shows: the last 7 days
            self.assertEqual('Tareas resueltas (últimos 7 días):\n'
                             'Ana: Enviar la propuesta (vie 04/12)\n'
                             'Luis: Migrar el CRM (lun 07/12). Solución: Migrado con el script.\n',
                             QApplication.clipboard().text())
            self.assertEqual('2 tareas resueltas copiadas. Pégalas en el chat de Teams.', window.status_label.text())

            done = page.columns['done'].range_combo
            done.setCurrentIndex(done.findText('Todas'))
            page.copy_solved_button.click()
            self.assertEqual('Tareas resueltas:\n'
                             'Ana: Llamar al cliente (lun 02/11)\n'
                             'Ana: Enviar la propuesta (vie 04/12)\n'
                             'Luis: Migrar el CRM (lun 07/12). Solución: Migrado con el script.\n',
                             QApplication.clipboard().text())

            page.owner_combo.setCurrentIndex(page.owner_combo.findText('Bea'))
            self.assertFalse(page.copy_solved_button.isEnabled())  # nothing solved to send
        finally:
            window.close()

    def test_decisions_are_context_cards_with_their_own_panel_and_the_section_exports(self):
        from PySide6.QtWidgets import QCheckBox
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        crm = storage.create_project(zenith, 'CRM')
        meeting = self._meeting(storage, 'Daily CRM', '| Migrar el CRM | Luis | viernes |\n'
                                '| Enviar el acta | Ana | Realizado |\n', organization_id=zenith, project_id=crm)
        with (self.data / meeting / 'minutes.md').open('a', encoding='utf-8') as minutes:
            minutes.write('\n## Decisiones\n- Usar **Azure**\n- Publicar en App Service\n')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Zenith'))
            page.project_combo.setCurrentIndex(page.project_combo.findText('CRM'))
            self.assertEqual('1 pendiente · 1 hecha · 2 decisiones', page.summary())

            page.decisions_button.click()
            self.assertIs(page.stack.currentWidget(), page.decisions_view)
            self.assertEqual([('Usar Azure', 'Daily CRM · mar 01/12 · Zenith › CRM'),
                              ('Publicar en App Service', 'Daily CRM · mar 01/12 · Zenith › CRM')],
                             [(card.text.text(), card.context()) for card in page.decision_cards])
            self.assertEqual([], page.decisions_view.findChildren(QCheckBox))  # a record, not a to-do
            self.assertFalse(page.owner_combo.isEnabled())  # decisions have no owner

            page.decision_cards[0].clicked.emit()
            detail = page.detail
            self.assertFalse(detail.isHidden())
            self.assertEqual(('Detalle de decisión', 'Usar Azure', 'Acuerdo', 'Daily CRM · mar 01/12', 'Zenith › CRM',
                              '• Publicar en App Service'),
                             (detail.heading.text(), detail.title.text(), detail.state_pill.text(),
                              detail.meeting_value.text(), detail.place_value.text(), detail.others_value.text()))
            self.assertTrue(detail.owner_row.isHidden() and detail.state_row.isHidden())
            self.assertTrue(page.decision_cards[0].property('selected'))
            page.tasks_button.click()
            self.assertTrue(detail.isHidden())  # the board shows no decision
            page.decisions_button.click()
            self.assertFalse(detail.isHidden())  # back to it

            QTest.mouseDClick(page.decision_cards[1], Qt.MouseButton.LeftButton)
            self.assertEqual(meeting, window._selected_meeting_id())  # opens the meeting's minutes
            window.side_nav.setCurrentRow(2)

            target = self.out / 'seccion.csv'
            page.choose_export_path = lambda suggested: str(target)
            page.export_button.click()
            text = target.read_bytes().decode('utf-8')
            self.assertTrue(text.startswith('﻿'))  # the BOM tells Excel it is UTF-8
            lines = text.lstrip('﻿').splitlines()
            self.assertEqual(5, len(lines))  # header, 2 tasks (done ones too), 2 decisions
            self.assertTrue(lines[3].startswith('Decisión;Usar Azure;'))
            self.assertIn('Zenith › CRM', lines[1])
            self.assertEqual(f'Se exportaron 2 tareas y 2 decisiones a {target.name}.', window.status_label.text())

            page.tasks_button.click()
            self.assertIs(page.stack.currentWidget(), page.board)
            self.assertTrue(page.owner_combo.isEnabled())
        finally:
            window.close()

    def test_the_people_dialog_is_dark_like_the_app(self):
        from PySide6.QtGui import QColor
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            window.tasks_page.people_button.click()
            dialog = window.tasks_page.people_dialog
            self.application.processEvents()
            image = dialog.grab().toImage()
            # Its light labels need a dark background, and so do its lists (they were white).
            corner = QColor(image.pixel(4, image.height() - 4))
            lists = dialog.spelling_list.mapTo(dialog, dialog.spelling_list.rect().center())
            inside = QColor(image.pixel(lists.x(), lists.y()))
            self.assertLess(corner.lightness(), 60, corner.name())
            self.assertLess(inside.lightness(), 60, inside.name())
            dialog.close()
        finally:
            window.close()

    def test_people_gather_spellings_under_one_name(self):
        import json
        from teams_lite.people import load_people
        storage = Storage(self.data)
        meeting = self._meeting(storage, 'Daily CRM', '| Migrar el CRM | luis | viernes |\n'
                                '| Enviar la propuesta | Luis P. | viernes |\n| Llamar al cliente | Ana | hoy |\n')
        (self.data / meeting / 'participants.json').write_text(json.dumps({'participants': ['Luis Pérez Soto']}),
                                                               encoding='utf-8')
        window = self._tasks_window(date(2026, 12, 1))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            page.people_button.click()
            dialog = page.people_dialog
            spellings = dialog.spelling_list
            self.assertEqual(['Ana (1)', 'luis (1)', 'Luis P. (1)'],
                             [spellings.item(row).text() for row in range(spellings.count())])
            for row in (1, 2):
                spellings.item(row).setSelected(True)
            self.assertEqual('Luis Pérez Soto', dialog.name_combo.currentText())  # suggested by the OCR attendees
            dialog.merge_button.click()

            self.assertEqual(['luis', 'Luis P.'], list(load_people(self.data)[0].aliases))
            self.assertEqual(['Todos los responsables', 'Ana', 'Luis Pérez Soto'],
                             [page.owner_combo.itemText(index) for index in range(page.owner_combo.count())])
            self.assertEqual('luis → Luis Pérez Soto (1)', spellings.item(1).text())
            self.assertEqual(['Luis Pérez Soto ← luis, Luis P.'],
                             [dialog.people_list.item(row).text() for row in range(dialog.people_list.count())])

            dialog.people_list.item(0).setSelected(True)
            dialog.separate_button.click()
            self.assertEqual([], load_people(self.data))
            self.assertEqual(['Todos los responsables', 'Ana', 'luis', 'Luis P.'],
                             [page.owner_combo.itemText(index) for index in range(page.owner_combo.count())])
            dialog.close()
        finally:
            window.close()

    def test_a_task_done_in_the_meeting_says_so_until_reopened(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Seguimiento', '| Enviar el acta | Ana | Realizado |\n')
        window = self._tasks_window(date(2026, 12, 9))
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            done = page.columns['done'].range_combo
            done.setCurrentIndex(done.findText('Todas'))  # it was finished at the meeting, eight days ago
            self.assertEqual([('Enviar el acta', 'Ana', 'Hecha en la reunión', 'Seguimiento')], self._rows(page, 'done'))
            self.assertTrue(self._card(page, 'Enviar el acta').check.isChecked())
            self.assertEqual('0 pendientes · 1 hecha · 0 decisiones', page.summary())

            self._card(page, 'Enviar el acta').check.setChecked(False)  # it was not really finished
            self.assertEqual('Vencida · mar 08/12 (estimada)', self._rows(page)[0][2])
            self.assertEqual('1 pendiente · 1 vencida · 0 hechas · 0 decisiones', page.summary())
        finally:
            window.close()

    def test_geko_says_which_tasks_are_due_today_every_morning(self):
        from datetime import datetime
        storage = Storage(self.data)
        self._meeting(storage, 'Seguimiento', '| Llamar al cliente | Bea | hoy |\n| Migrar el CRM | Luis | viernes |\n'
                      '| Revisar el contrato | Ana | viernes |\n')
        both = ('Hoy vencen 2 tareas y hay 1 vencida. Ana tiene 1 para hoy; Bea, 1 vencida; Luis, 1 para hoy. '
                'Están en Tareas.')
        window = self._window()
        try:
            window._warn_overdue_tasks(date(2026, 12, 4))  # Friday: two due today, one overdue
            self.assertEqual(both, window.status_label.text())
            # Geko's bubble is a one-line notice, like "Grabando reunión"; the details stay in the status line.
            self.assertEqual('2 tareas para hoy · 1 vencida', window.mascot.bubble.text())
            window._warn_overdue_tasks(date(2026, 12, 1))
            self.assertEqual('Hoy vence 1 tarea. Bea tiene 1 para hoy. Está en Tareas.', window.status_label.text())
            self.assertEqual('1 tarea para hoy', window.mascot.bubble.text())

            # Left open overnight: the notice comes again the next morning, once, from 8:00.
            window.status_label.setText('')
            window._morning_task_notice(datetime(2026, 12, 4, 7, 30))
            self.assertEqual('', window.status_label.text())  # too early
            window._morning_task_notice(datetime(2026, 12, 4, 8, 5))
            self.assertEqual(both, window.status_label.text())
            window.status_label.setText('')
            window._morning_task_notice(datetime(2026, 12, 4, 11, 0))
            self.assertEqual('', window.status_label.text())  # once per day
            self.assertTrue(window._morning_timer.isActive())
        finally:
            window.close()

    def test_on_start_geko_warns_about_overdue_tasks(self):
        storage = Storage(self.data)
        self._meeting(storage, 'Seguimiento', '| Llamar al cliente | Bea | hoy |\n| Migrar el CRM | Luis | viernes |\n')
        window = self._window()
        try:
            self.assertTrue(window._overdue_timer.isActive())  # shortly after opening, not while it starts
            window._warn_overdue_tasks(date(2026, 12, 2))
            self.assertEqual('1 tarea vencida', window.mascot.bubble.text())
            self.assertFalse(window.mascot.bubble.isHidden())
            self.assertEqual('Tienes 1 tarea vencida. Bea tiene 1 vencida. Está en Tareas.', window.status_label.text())

            window.mascot_page.show_checkbox.setChecked(False)
            window._warn_overdue_tasks(date(2026, 12, 7))
            self.assertEqual('Tienes 2 tareas vencidas. Bea tiene 1 vencida; Luis, 1 vencida. Están en Tareas.',
                             window.status_label.text())

            window.status_label.setText('')
            window._warn_overdue_tasks(date(2026, 11, 30))  # nothing due nor overdue: nothing to say
            self.assertEqual('', window.status_label.text())
        finally:
            window.close()



class TeamTasksUiTests(_DataDirUiCase):
    """Bastián's Zenith Meet (self.other) shares Zenith through a folder (self.out); this window is Ana's."""

    def setUp(self):
        super().setUp()
        from datetime import datetime, timezone
        from teams_lite.speakers import save_local_name
        from teams_lite.team import load_team_settings, publish, save_team_settings
        self.at = lambda hour, minute=0: datetime(2026, 12, 3, hour, minute, tzinfo=timezone.utc)
        self.owner = Storage(self.other)
        zenith = self.owner.create_organization('Zenith')
        self.owner_meeting = self.owner.create_meeting('Daily CRM', organization_id=zenith)
        self.owner.finish_meeting(self.owner_meeting)
        self._minutes('| Migrar el CRM | Ana | 04/12/2026 |\n| Llamar al cliente | Luis | 04/12/2026 |\n')
        self.owner_team = load_team_settings(self.other)
        self.owner_team.folder, self.owner_team.organizations = str(self.out), [zenith]
        save_team_settings(self.other, self.owner_team)
        publish(self.owner, self.owner_team, 'Bastián', self.at(10))
        save_local_name(self.data, 'Ana')
        mine = load_team_settings(self.data)
        mine.folder = str(self.out)
        save_team_settings(self.data, mine)

    def _minutes(self, rows):
        (self.other / self.owner_meeting / 'minutes.md').write_text(TasksSectionUiTests.TABLE + rows, encoding='utf-8')

    def _window(self):
        window = super()._window()
        window.tasks_page.today = lambda: date(2026, 12, 3)
        window.tasks_page.now = lambda: self.at(11)
        return window

    @staticmethod
    def _texts(page, state='pending'):
        return [card.task.text for card in page.columns[state].cards]

    def test_a_colleagues_shared_task_shows_as_hers_and_she_can_mark_it(self):
        from teams_lite.tasks import list_tasks
        from teams_lite.team import apply_changes, load_team_settings, read_members
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual(['Migrar el CRM'], self._texts(page))
            card = TasksSectionUiTests._card(page, 'Migrar el CRM')
            self.assertEqual('Del equipo · de Bastián · Zenith', card.team_label.text())  # where it is on his PC
            self.assertEqual([], [action.text() for action in card.menu.actions()
                                  if action.text() in ('Ver minuta', 'Eliminar tarea')])  # minutes are on his PC

            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Del equipo'))
            self.assertEqual(['Migrar el CRM'], self._texts(page))

            TasksSectionUiTests._card(page, 'Migrar el CRM').check.setChecked(True)
            self.assertEqual(['Migrar el CRM'], self._texts(page, 'done'))
            TasksSectionUiTests._card(page, 'Migrar el CRM').clicked.emit()
            detail = page.detail
            self.assertEqual('Del equipo · de Bastián', detail.heading.text())
            self.assertEqual('Zenith', detail.place_value.text())
            self.assertFalse(detail.owner_combo.isEnabled())  # owner, priority and description stay his
            self.assertFalse(detail.priority_combo.isEnabled())
            self.assertTrue(detail.description_input.isReadOnly())
            self.assertTrue(detail.open_button.isHidden())
            detail.solution_input.setPlainText('Migrado con el script')
            detail.save_button.click()
            self.assertEqual([{'state': 'done', 'solution': 'Migrado con el script',
                               'at': '2026-12-03T11:00:00+00:00'}],
                             list(load_team_settings(self.data).changes.values()))
        finally:
            window.close()

        self.assertEqual([('Ana', 'Migrar el CRM', 'done')],
                         apply_changes(self.owner, self.owner_team, read_members(self.owner_team)))
        task = next(task for task in list_tasks(self.owner) if task.text == 'Migrar el CRM')
        self.assertEqual((True, 'Migrado con el script'), (task.done, task.solution))

    def test_her_organization_filter_also_shows_the_teams_tasks_of_the_same_name(self):
        from teams_lite.library_ui import NO_PROJECT_LABEL
        from teams_lite.team import publish
        crm = self.owner.create_project(self.owner_team.organizations[0], 'CRM')
        filed = self.owner.create_meeting('Daily CRM', organization_id=self.owner_team.organizations[0],
                                          project_id=crm)
        self.owner.finish_meeting(filed)
        (self.other / filed / 'minutes.md').write_text(
            TasksSectionUiTests.TABLE + '| Enviar el acta | Ana | 07/12/2026 |\n', encoding='utf-8')
        publish(self.owner, self.owner_team, 'Bastián', self.at(10, 30))
        mine = Storage(self.data)
        zenith = mine.create_organization('zenith')  # her own organizations, named alike: case and accents aside
        mine.create_project(zenith, 'crm')
        mine.create_organization('Otra')
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual('Del equipo · de Bastián · Zenith › CRM',
                             TasksSectionUiTests._card(page, 'Enviar el acta').team_label.text())
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('zenith'))
            self.assertEqual(['Enviar el acta', 'Migrar el CRM'], sorted(self._texts(page)))
            page.project_combo.setCurrentIndex(page.project_combo.findText('crm'))
            self.assertEqual(['Enviar el acta'], self._texts(page))
            page.project_combo.setCurrentIndex(page.project_combo.findText(NO_PROJECT_LABEL))
            self.assertEqual(['Migrar el CRM'], self._texts(page))
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Otra'))
            self.assertEqual([], self._texts(page))
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Cofre de reuniones'))
            self.assertEqual([], self._texts(page))  # the Cofre is never shared
        finally:
            window.close()

    def test_a_colleagues_new_file_is_synced_as_soon_as_it_arrives(self):
        from teams_lite.team import publish
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            team = self.out / 'astromeet-equipo'
            colleague = team / f'{self.owner_team.member_id}.json'
            watched = {Path(path) for path in page._team_watcher.directories() + page._team_watcher.files()}
            self.assertEqual({team, colleague}, watched)  # her own file is not watched: she writes it herself
            self._minutes('| Migrar el CRM | Ana | 04/12/2026 |\n| Enviar el acta | Ana | 07/12/2026 |\n')
            publish(self.owner, self.owner_team, 'Bastián', self.at(12))  # OneDrive brings his new file
            deadline = time.monotonic() + 10
            while 'Enviar el acta' not in self._texts(page) and time.monotonic() < deadline:
                QTest.qWait(50)  # no timer fires meanwhile: only the folder watcher can bring it
            self.assertIn('Enviar el acta', self._texts(page))
            self.assertIn(colleague, {Path(path) for path in page._team_watcher.files()})  # still watched after
            synced = []
            page.team_synced.connect(lambda when, error: synced.append(error))
            QTest.qWait(4_000)
            self.assertLessEqual(len(synced), 1)  # her own file, rewritten by a sync, never starts another loop
            self.assertFalse(page._team_soon.isActive())
        finally:
            window.close()

    def test_a_burst_of_folder_changes_syncs_once_a_moment_later(self):
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            synced = []
            page.team_synced.connect(lambda when, error: synced.append(error))
            for _ in range(3):  # OneDrive writes a file in steps
                page._team_watcher.directoryChanged.emit(str(self.out / 'astromeet-equipo'))
            self.assertEqual([], synced)
            self.assertTrue(page._team_soon.isActive())
            self.assertEqual(1_500, page._team_soon.interval())
            page._team_soon.timeout.emit()
            self.assertEqual([''], synced)
        finally:
            window.close()

    def test_the_team_syncs_every_20_seconds_without_losing_her_edits(self):
        from teams_lite.team import publish
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual(20_000, window.team_timer.interval())
            self.assertTrue(window.team_timer.isActive())
            self._minutes('| Migrar el CRM | Ana | 04/12/2026 |\n| Enviar el acta | Ana | 07/12/2026 |\n')
            publish(self.owner, self.owner_team, 'Bastián', self.at(12))
            TasksSectionUiTests._card(page, 'Migrar el CRM').clicked.emit()
            page.detail.solution_input.setPlainText('a medias')
            window.team_timer.timeout.emit()
            self.assertEqual(['Migrar el CRM'], self._texts(page))  # not while she edits
            self.assertEqual('a medias', page.detail.solution_input.toPlainText())
            page.detail.drop_edits()
            page.close_detail()
            window.team_timer.timeout.emit()
            self.assertEqual(['Migrar el CRM', 'Enviar el acta'], self._texts(page))
        finally:
            window.close()

    def test_a_damaged_team_file_never_keeps_the_app_from_opening(self):
        (self.out / 'astromeet-equipo' / 'anidado.json').write_text('[' * 100000, encoding='utf-8')
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            self.assertEqual(['Migrar el CRM'], self._texts(window.tasks_page))
        finally:
            window.close()

    def test_without_her_name_the_section_says_why_nothing_comes_from_the_team(self):
        from teams_lite.speakers import save_local_name
        save_local_name(self.data, '')
        window = self._window()
        try:
            window.side_nav.setCurrentRow(2)
            page = window.tasks_page
            self.assertEqual([], [card.task.text for column in page.columns.values() for card in column.cards])
            page.organization_combo.setCurrentIndex(page.organization_combo.findText('Del equipo'))
            self.assertIs(page.stack.currentWidget(), page.empty_state)
            self.assertIn('Tu nombre en la transcripción', page.empty_state.text())
        finally:
            window.close()



class TeamSettingsUiTests(_DataDirUiCase):
    def test_the_team_tab_chooses_the_folder_and_what_is_shared(self):
        from datetime import datetime, timezone
        from teams_lite.speakers import save_local_name
        from teams_lite.team import TEAM_DIR, TEAM_FILE, load_team_settings, publish, save_team_settings
        storage = Storage(self.data)
        zenith = storage.create_organization('Zenith')
        storage.create_organization('Privada')
        meeting = storage.create_meeting('Daily', organization_id=zenith)
        storage.finish_meeting(meeting)
        (self.data / meeting / 'minutes.md').write_text(
            TasksSectionUiTests.TABLE + '| Migrar el CRM | Ana | 04/12/2026 |\n', encoding='utf-8')
        colleague = load_team_settings(self.other)
        colleague.folder = str(self.out)
        save_team_settings(self.other, colleague)
        publish(Storage(self.other), colleague, 'Ana', datetime(2026, 12, 3, 10, tzinfo=timezone.utc))

        window = self._window()
        try:
            window.show_settings('Equipo')
            card = window.team_card
            self.assertTrue(card.isVisibleTo(window))
            self.assertEqual('Sin carpeta: elige una para compartir tareas con tu equipo.', card.folder_label.text())
            self.assertFalse(card.organization_list.isEnabled())
            self.assertIn('Elige primero la carpeta', card.organizations_caption.text())  # why they can't be ticked
            self.assertEqual('primaryButton', card.change_button.objectName())  # the next step stands out
            self.assertIn('QListWidget#adminList::item:disabled', window.styleSheet())  # and the list looks off
            self.assertFalse(card.leave_button.isEnabled())
            self.assertIn('Tu nombre en la transcripción', card.name_label.text())
            self.assertFalse((self.data / TEAM_FILE).exists())  # nothing is kept until a folder is chosen

            card.choose_folder = lambda: str(self.out / TEAM_DIR)  # one level too far: the shared folder is above
            card.change_button.click()
            self.assertEqual(f'Carpeta: {self.out}', card.folder_label.text())
            (self.out / 'Actas').mkdir()
            card.choose_folder = lambda: str(self.out / 'Actas')  # a folder inside it: the team is one level up
            card.change_button.click()
            self.assertEqual(f'Carpeta: {self.out}', card.folder_label.text())
            card.choose_folder = lambda: str(self.out)
            card.change_button.click()
            self.assertEqual(f'Carpeta: {self.out}', card.folder_label.text())
            self.assertNotIn('Elige primero', card.organizations_caption.text())
            self.assertEqual('ghostButton', card.change_button.objectName())
            self.assertRegex(card.members_label.text(), r'^También en la carpeta: Ana \(\d\d/\d\d \d\d:\d\d\)\.$')
            self.assertIn('Mantener siempre en este dispositivo', card.hint.text())  # OneDrive Files On-Demand
            window.tasks_page.refresh()
            self.assertRegex(card.sync_label.text(), r'^Última sincronización: \d\d/\d\d \d\d:\d\d$')
            window.team_card.settings.folder = ''  # what the card shows when the folder goes away
            window.tasks_page.team_synced.emit(datetime(2026, 12, 3, 12, tzinfo=timezone.utc), 'No se encuentra')
            self.assertIn('No se encuentra', card.sync_label.text())
            items = [card.organization_list.item(row) for row in range(card.organization_list.count())]
            self.assertEqual([('Privada', False), ('Zenith', False)],
                             [(item.text(), item.checkState() == Qt.CheckState.Checked) for item in items])
            self.assertEqual(['Del equipo'], [window.tasks_page.organization_combo.itemText(row)
                                              for row in range(window.tasks_page.organization_combo.count())
                                              if window.tasks_page.organization_combo.itemText(row) == 'Del equipo'])

            items[1].setCheckState(Qt.CheckState.Checked)
            settings = load_team_settings(self.data)
            self.assertEqual([zenith], settings.organizations)
            mine = self.out / TEAM_DIR / f'{settings.member_id}.json'
            self.assertEqual(['Migrar el CRM'],
                             [task['text'] for task in json.loads(mine.read_text(encoding='utf-8'))['tasks']])

            save_local_name(self.data, 'Bastián')
            window.show_settings('Respaldos')
            window.show_settings('Equipo')  # coming back reads the name again
            self.assertIn('«Bastián»', card.name_label.text())

            card.leave_button.click()
            self.assertFalse(mine.exists())  # colleagues stop seeing this PC's tasks
            self.assertEqual('', load_team_settings(self.data).folder)
            self.assertEqual(-1, window.tasks_page.organization_combo.findText('Del equipo'))
        finally:
            window.close()


if __name__ == '__main__':
    unittest.main()
