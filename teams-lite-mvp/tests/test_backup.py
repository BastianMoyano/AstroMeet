import os
from contextlib import closing
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from teams_lite.backup import (
    BackupError,
    BackupSettings,
    backup_due,
    default_backup_folder,
    load_backup_settings,
    restore_backup,
    run_backup,
    save_backup_settings,
)
from teams_lite.storage import Storage


class BackupTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.data, self.target = base / "data", base / "OneDrive" / "AstroMeet" / "Respaldo"
        self.store = Storage(self.data)
        zenith = self.store.create_organization("Zenith")
        self.meeting = self.store.create_meeting("Daily", organization_id=zenith)
        stream = self.store.create_stream(self.meeting, "microphone", 48000, 1)
        segment = self.store.begin_segment(stream, 0, 0.0, "2026-12-01T15:00:00+00:00")
        Path(segment["path"]).write_bytes(b"RIFF" + b"\0" * 1000)
        with self.store._connect() as db:
            db.execute("UPDATE segments SET status='finalized' WHERE id=?", (segment["id"],))
        self.store.finish_meeting(self.meeting)
        folder = self.data / self.meeting
        (folder / "minutes.md").write_text("# Minuta", encoding="utf-8")
        (folder / "transcript.json").write_text("[]", encoding="utf-8")
        (folder / "moments").mkdir()
        (folder / "moments" / "teams-1.jpg").write_bytes(b"jpg")
        (self.data / "people.json").write_text('{"people": []}', encoding="utf-8")
        (self.data / ".chat").mkdir()
        (self.data / ".chat" / "copy.md").write_text("derived", encoding="utf-8")
        (self.data / ".updates").mkdir()
        (self.data / ".updates" / "TeamsLite-Setup-9.9.9.exe").write_bytes(b"x")

    def tearDown(self):
        self._tmp.cleanup()

    def _files(self, root):
        return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())

    def test_copies_everything_but_the_audio_with_a_consistent_database(self):
        result = run_backup(self.data, self.target)
        self.assertEqual(["meetings.sqlite3", f"{self.meeting}/minutes.md", f"{self.meeting}/moments/teams-1.jpg",
                          f"{self.meeting}/transcript.json", "people.json"],
                         sorted(self._files(self.target), key=lambda name: (name != "meetings.sqlite3", name)))
        with closing(sqlite3.connect(self.target / "meetings.sqlite3")) as db, db:
            self.assertEqual([("Daily",)], db.execute("SELECT title FROM meetings").fetchall())
        self.assertEqual(5, result.copied)

        self.assertEqual(1, run_backup(self.data, self.target).copied)  # only the database snapshot again
        time.sleep(0.01)
        (self.data / self.meeting / "minutes.md").write_text("# Minuta nueva", encoding="utf-8")
        self.assertEqual(2, run_backup(self.data, self.target).copied)
        self.assertEqual("# Minuta nueva", (self.target / self.meeting / "minutes.md").read_text(encoding="utf-8"))

    def test_the_backup_never_goes_inside_the_data_or_the_other_way_round(self):
        for folder in (self.data / "respaldo", self.data.parent):
            with self.subTest(folder=folder), self.assertRaises(BackupError):
                run_backup(self.data, folder)

    def test_restore_brings_back_every_meeting_without_audio(self):
        run_backup(self.data, self.target)
        with closing(sqlite3.connect(self.target / "meetings.sqlite3")) as db, db:  # a backup taken while recording
            db.execute("UPDATE meetings SET status='recording', ended_utc=NULL")
        new_pc = Path(self._tmp.name) / "new-pc"
        Storage(new_pc)  # a fresh install: an empty database
        self.assertEqual(1, restore_backup(self.target, new_pc))
        store = Storage(new_pc)
        [meeting] = store.list_meetings()
        self.assertEqual(("Daily", "interrupted"), (meeting["title"], meeting["status"]))
        self.assertEqual("# Minuta", (new_pc / self.meeting / "minutes.md").read_text(encoding="utf-8"))
        with closing(sqlite3.connect(new_pc / "meetings.sqlite3")) as db, db:
            self.assertEqual([("released",)], db.execute("SELECT status FROM segments").fetchall())

    def test_restore_never_overwrites_meetings_already_there(self):
        run_backup(self.data, self.target)
        with self.assertRaises(BackupError):
            restore_backup(self.target, self.data)
        with self.assertRaises(BackupError):
            restore_backup(Path(self._tmp.name) / "nothing", Path(self._tmp.name) / "empty")


class BackupOwnershipTests(BackupTests):
    def _meetings_in_backup(self):
        with closing(sqlite3.connect(self.target / "meetings.sqlite3")) as db:
            return db.execute("SELECT COUNT(*) FROM meetings").fetchone()[0]

    def test_a_new_empty_install_never_replaces_a_backup_with_meetings(self):
        run_backup(self.data, self.target, install_id="old-pc")
        new_pc = Path(self._tmp.name) / "new-pc"
        Storage(new_pc)
        with self.assertRaises(BackupError):  # its first daily backup, before restoring
            run_backup(new_pc, self.target, install_id="new-pc")
        self.assertEqual(1, self._meetings_in_backup())
        self.assertEqual(1, restore_backup(self.target, new_pc, install_id="new-pc"))
        run_backup(new_pc, self.target, install_id="new-pc")  # the restore made this backup its own
        self.assertEqual(1, self._meetings_in_backup())

    def test_two_pcs_never_overwrite_each_other(self):
        run_backup(self.data, self.target, install_id="laptop")
        desktop = Path(self._tmp.name) / "desktop"
        other = Storage(desktop)
        other.finish_meeting(other.create_meeting("Otra"))
        with self.assertRaises(BackupError):
            run_backup(desktop, self.target, install_id="desktop")
        self.assertEqual(1, self._meetings_in_backup())

    def test_restore_keeps_this_pc_backup_settings(self):
        save_backup_settings(self.data, BackupSettings(True, "C:/old/Respaldo", "2026-11-30T10:00:00+00:00", "old"))
        run_backup(self.data, self.target)
        self.assertFalse((self.target / "backup.json").exists())
        new_pc = Path(self._tmp.name) / "new-pc"
        Storage(new_pc)
        mine = BackupSettings(True, str(self.target), None, "new")
        save_backup_settings(new_pc, mine)
        restore_backup(self.target, new_pc, install_id="new")
        self.assertEqual(mine, load_backup_settings(new_pc, env={}))

    def test_a_failed_restore_leaves_the_new_install_untouched_and_can_be_retried(self):
        run_backup(self.data, self.target)
        new_pc = Path(self._tmp.name) / "new-pc"
        Storage(new_pc)
        before = (new_pc / "meetings.sqlite3").read_bytes()
        import teams_lite.backup as backup
        real, calls = backup._copy, []

        def flaky(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("disco lleno")
            real(source, target)

        with mock.patch.object(backup, "_copy", flaky), self.assertRaises(BackupError):
            restore_backup(self.target, new_pc)
        self.assertEqual(before, (new_pc / "meetings.sqlite3").read_bytes())
        self.assertEqual([], [p.name for p in new_pc.rglob("*.part")])
        self.assertEqual(1, restore_backup(self.target, new_pc))

    def test_an_install_with_organizations_is_not_restored_over(self):
        run_backup(self.data, self.target)
        new_pc = Path(self._tmp.name) / "new-pc"
        Storage(new_pc).create_organization("Cliente Nuevo")  # created before restoring
        with self.assertRaises(BackupError):
            restore_backup(self.target, new_pc)


class BackupSettingsTests(unittest.TestCase):
    def test_defaults_to_the_work_onedrive_and_survives_a_save(self):
        self.assertEqual(Path("C:/OD Zenith/AstroMeet/Respaldo"),
                         default_backup_folder({"OneDriveCommercial": "C:/OD Zenith", "OneDrive": "C:/OD"}))
        self.assertEqual(Path("C:/OD/AstroMeet/Respaldo"), default_backup_folder({"OneDrive": "C:/OD"}))
        self.assertIsNone(default_backup_folder({}))
        with tempfile.TemporaryDirectory() as tmp:
            settings = load_backup_settings(tmp, env={"OneDrive": "C:/OD"})
            self.assertEqual(BackupSettings(True, "C:\\OD\\AstroMeet\\Respaldo" if os.name == "nt"
                                            else "C:/OD/AstroMeet/Respaldo", None), settings)
            saved = BackupSettings(False, "D:/Respaldo", "2026-12-01T15:00:00+00:00")
            save_backup_settings(tmp, saved)
            self.assertEqual(saved, load_backup_settings(tmp, env={}))

    def test_once_a_day(self):
        now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(backup_due(BackupSettings(True, "D:/R", None), now))
        self.assertTrue(backup_due(BackupSettings(True, "D:/R", "2026-12-01T12:00:00+00:00"), now))
        self.assertFalse(backup_due(BackupSettings(True, "D:/R", "2026-12-02T11:00:00+00:00"), now))
        self.assertFalse(backup_due(BackupSettings(False, "D:/R", None), now))
        self.assertFalse(backup_due(BackupSettings(True, None, None), now))


if __name__ == "__main__":
    unittest.main()
