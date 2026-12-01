import hashlib
import http.client
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from teams_lite import __version__
from teams_lite.updates import (
    INSTALL_GRACE_SECONDS,
    UpdateError,
    UpdateInfo,
    check_for_update,
    download_update,
    installer_command,
    installer_matches,
    mark_installing,
    parse_version,
    start_installer,
    take_whats_new,
)

ROOT = Path(__file__).resolve().parents[1]


def release(tag, assets=("TeamsLite-Setup-0.2.0.exe",)):
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/example/releases/tag/{tag}",
        "assets": [{"name": name, "browser_download_url": f"https://github.com/example/download/{name}"}
                   for name in assets],
    }


class UpdateCheckTests(unittest.TestCase):
    def test_newer_release_is_offered_with_its_installer(self):
        info = check_for_update("0.1.0", fetch=lambda: release("v0.2.0"))
        self.assertEqual(
            info,
            UpdateInfo(
                version="0.2.0",
                page_url="https://github.com/example/releases/tag/v0.2.0",
                installer_url="https://github.com/example/download/TeamsLite-Setup-0.2.0.exe",
            ),
        )

    def test_same_or_older_release_is_not_offered(self):
        self.assertIsNone(check_for_update("0.2.0", fetch=lambda: release("v0.2.0")))
        self.assertIsNone(check_for_update("0.10.0", fetch=lambda: release("v0.9.9")))

    def test_versions_compare_as_numbers_not_text(self):
        self.assertIsNotNone(check_for_update("0.9.0", fetch=lambda: release("v0.10.0")))

    def test_release_without_installer_points_to_the_release_page(self):
        info = check_for_update("0.1.0", fetch=lambda: release("v0.2.0", assets=("notes.txt",)))
        self.assertIsNone(info.installer_url)
        self.assertEqual("https://github.com/example/releases/tag/v0.2.0", info.page_url)

    def test_offline_or_unexpected_answers_never_raise(self):
        def offline():
            raise OSError("sin conexión")

        def bad_json():
            raise json.JSONDecodeError("bad", "", 0)

        def cut_short():
            raise http.client.IncompleteRead(b"{")

        for fetch in (offline, bad_json, cut_short, lambda: {}, lambda: release("nightly"),
                      lambda: release("v0.2.0-rc1")):
            with self.subTest(fetch=fetch):
                self.assertIsNone(check_for_update("0.1.0", fetch=fetch))

    def test_parse_version(self):
        self.assertEqual((1, 2, 3), parse_version("v1.2.3"))
        self.assertEqual((1, 2, 3), parse_version("1.2.3"))
        self.assertIsNone(parse_version("1.2"))

    def test_app_version_matches_the_packaged_version(self):
        # build_windows.ps1 names the installer after pyproject.toml; the app compares __version__.
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'version = "{__version__}"', pyproject)

    def test_the_release_gives_the_installer_digest_and_the_notes(self):
        data = release("v0.2.0")
        data["assets"][0]["digest"] = "sha256:" + "ab" * 32
        data["body"] = "## Novedades\n- Repaso antes de la reunión"
        info = check_for_update("0.1.0", fetch=lambda: data)
        self.assertEqual("ab" * 32, info.installer_sha256)
        self.assertEqual("## Novedades\n- Repaso antes de la reunión", info.notes)


PAYLOAD = b"MZ installer bytes " * 5000
INSTALLER_URL = "https://github.com/BastianMoyano/Trans-lite-team/releases/download/v0.2.0/TeamsLite-Setup-0.2.0.exe"


class _Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


class DownloadUpdateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name) / ".updates"
        self.opened = []

    def tearDown(self):
        self._tmp.cleanup()

    def _info(self, digest=hashlib.sha256(PAYLOAD).hexdigest(), url=INSTALLER_URL):
        return UpdateInfo("0.2.0", "https://github.com/x/releases/tag/v0.2.0", url, digest, "## Novedades\n- Algo")

    def _opener(self, data=PAYLOAD):
        def opener(request, timeout):
            self.opened.append(request.full_url)
            return _Response(data)
        return opener

    def test_downloads_and_verifies_the_installer_and_keeps_the_notes(self):
        progress = []
        path = download_update(self._info(), self.folder, opener=self._opener(),
                               progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(self.folder / "TeamsLite-Setup-0.2.0.exe", path)
        self.assertEqual(PAYLOAD, path.read_bytes())
        self.assertEqual((len(PAYLOAD), len(PAYLOAD)), progress[-1])
        self.assertEqual("## Novedades\n- Algo", (self.folder / "novedades-0.2.0.md").read_text(encoding="utf-8"))
        self.assertEqual([path.name, "novedades-0.2.0.md"], sorted(p.name for p in self.folder.iterdir()))

        self.assertEqual(path, download_update(self._info(), self.folder, opener=self._opener()))
        self.assertEqual([INSTALLER_URL], self.opened)  # already downloaded and verified: not fetched again

    def test_a_file_that_does_not_match_its_digest_is_never_kept(self):
        with self.assertRaises(UpdateError):
            download_update(self._info(), self.folder, opener=self._opener(PAYLOAD + b"tampered"))
        self.assertEqual([], [p.name for p in self.folder.iterdir() if p.suffix != ".md"])

    def test_only_this_repository_and_a_known_digest_are_accepted(self):
        for info in (self._info(url="https://evil.example/TeamsLite-Setup-0.2.0.exe"),
                     self._info(url=INSTALLER_URL.replace("BastianMoyano", "someone")),
                     self._info(url=INSTALLER_URL.replace("https://", "http://")),
                     self._info(digest=None), self._info(digest="not-a-digest"),
                     UpdateInfo("0.2.0", "https://page", None, "ab" * 32)):
            with self.subTest(info=info), self.assertRaises(UpdateError):
                download_update(info, self.folder, opener=self._opener())
        self.assertEqual([], self.opened)


class InstallTests(unittest.TestCase):
    def test_the_installer_runs_without_windows_and_reopens_the_app_only_when_asked(self):
        path, log = Path("C:/u/TeamsLite-Setup-0.2.0.exe"), Path("C:/u/install.log")
        quiet = [str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                 "/MERGETASKS=!tesseract", f"/LOG={log}"]
        self.assertEqual(quiet + ["/RELAUNCH=1"], installer_command(path, log, relaunch=True))
        self.assertEqual(quiet, installer_command(path, log, relaunch=False))

    def test_the_installer_outlives_the_app(self):
        calls = []
        start_installer(["setup.exe", "/VERYSILENT"], popen=lambda command, **kwargs: calls.append((command, kwargs)))
        [(command, kwargs)] = calls
        self.assertEqual(["setup.exe", "/VERYSILENT"], command)
        if sys.platform == "win32":
            import subprocess
            self.assertTrue(kwargs["creationflags"] & subprocess.DETACHED_PROCESS)

    def test_whats_new_is_shown_once_after_the_update_installs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "TeamsLite-Setup-0.2.0.exe").write_bytes(b"x")
            (folder / "novedades-0.2.0.md").write_text("## Novedades", encoding="utf-8")
            mark_installing(folder, "0.2.0")
            later = time.time() + INSTALL_GRACE_SECONDS + 1
            self.assertIsNone(take_whats_new(folder, "0.1.0", now=later))  # the install did not happen
            self.assertFalse((folder / "installing.json").exists())
            self.assertTrue((folder / "TeamsLite-Setup-0.2.0.exe").exists())  # kept, to be offered again

            mark_installing(folder, "0.2.0")
            self.assertEqual(("0.2.0", "## Novedades"), take_whats_new(folder, "0.2.0"))
            self.assertEqual([], list(folder.iterdir()))  # marker, installer and notes are cleaned up
            self.assertIsNone(take_whats_new(folder, "0.2.0"))  # only once

    def test_whats_new_survives_a_locked_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "TeamsLite-Setup-0.2.0.exe").write_bytes(b"x")
            (folder / "novedades-0.2.0.md").write_text("N", encoding="utf-8")
            mark_installing(folder, "0.2.0")
            real = Path.unlink

            def locked(self, missing_ok=False):
                if self.suffix == ".exe":
                    raise PermissionError(32, "in use")  # the installer that started the app is still running
                return real(self, missing_ok=missing_ok)

            with mock.patch.object(Path, "unlink", locked):
                self.assertEqual(("0.2.0", "N"), take_whats_new(folder, "0.2.0"))

    def test_an_install_still_running_keeps_its_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            mark_installing(folder, "0.2.0")
            # Reopened by hand while the silent installer works: still the old version.
            self.assertIsNone(take_whats_new(folder, "0.1.0"))
            self.assertTrue((folder / "installing.json").exists())
            later = time.time() + INSTALL_GRACE_SECONDS + 1
            self.assertIsNone(take_whats_new(folder, "0.1.0", now=later))  # long after: the install failed
            self.assertFalse((folder / "installing.json").exists())

    def test_only_an_installer_that_still_matches_is_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "TeamsLite-Setup-0.2.0.exe"
            path.write_bytes(PAYLOAD)
            self.assertTrue(installer_matches(path, hashlib.sha256(PAYLOAD).hexdigest()))
            path.write_bytes(PAYLOAD + b"changed after the download")
            self.assertFalse(installer_matches(path, hashlib.sha256(PAYLOAD).hexdigest()))
            self.assertFalse(installer_matches(Path(tmp) / "missing.exe", hashlib.sha256(PAYLOAD).hexdigest()))


class DownloadEdgeTests(DownloadUpdateTests):
    def test_stale_part_and_tampered_target_are_never_used(self):
        self.folder.mkdir(parents=True)
        (self.folder / "TeamsLite-Setup-0.2.0.exe.part").write_bytes(b"evil")
        (self.folder / "TeamsLite-Setup-0.2.0.exe").write_bytes(b"evil")
        path = download_update(self._info(), self.folder, opener=self._opener())
        self.assertEqual(PAYLOAD, path.read_bytes())
        self.assertFalse((self.folder / "TeamsLite-Setup-0.2.0.exe.part").exists())

    def test_a_cut_download_keeps_nothing(self):
        class Cut(_Response):
            def read(self, n=-1):
                raise http.client.IncompleteRead(b"")

        with self.assertRaises(UpdateError):
            download_update(self._info(), self.folder, opener=lambda request, timeout: Cut(PAYLOAD))
        self.assertEqual([], [p.name for p in self.folder.iterdir() if p.suffix != ".md"])


if __name__ == "__main__":
    unittest.main()
