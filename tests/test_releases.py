import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from missionchief import activity, releases, updater

SETUP = b"setup file"
URL = releases.DOWNLOAD_PREFIX + "v2.10.0/Leitstelle-Autopilot-Setup-2.10.0.exe"


def release(tag="v2.10.0", url=URL, digest=None, name="Leitstelle-Autopilot-Setup-2.10.0.exe"):
    return {"tag_name": tag, "body": "- Neues Fenster\n\n- Schneller", "assets": [
        {"name": name, "browser_download_url": url, "digest": digest or "sha256:" + hashlib.sha256(SETUP).hexdigest()}]}


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patcher in (mock.patch.object(releases, "VERSION", "2.9.0"),
                        mock.patch.object(releases, "DOWNLOAD_DIR", Path(folder.name))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def latest(self, answer):
        with mock.patch.object(releases, "_open", return_value=io.BytesIO(json.dumps(answer).encode())):
            return releases.latest()

    def test_newer_release(self):
        found = self.latest(release())  # 2.10 is newer than 2.9
        self.assertEqual((found["version"], found["changes"]), ("2.10.0", ["Neues Fenster", "Schneller"]))

    def test_nothing_new_or_not_usable(self):
        for answer in (release("v2.9.0"), release("v2.8.9"), release("test"), {"tag_name": "v3.0.0", "assets": []},
                       release(url="https://evil.example/Setup.exe"), release(name="other.exe"), release(digest="md5:1")):
            self.assertIsNone(self.latest(answer))

    def test_nothing_published_yet_and_no_connection(self):
        with mock.patch.object(releases, "_open", side_effect=urllib.error.HTTPError(URL, 404, "", {}, None)):
            self.assertIsNone(releases.latest())
        with mock.patch.object(releases, "_open", side_effect=OSError), self.assertRaises(releases.ReleaseError):
            releases.latest()

    def test_download_only_with_matching_checksum(self):
        found = self.latest(release())
        with mock.patch.object(releases, "_open", return_value=io.BytesIO(SETUP)):
            self.assertEqual(releases.download(found).read_bytes(), SETUP)
        with mock.patch.object(releases, "_open", return_value=io.BytesIO(b"changed")), \
                self.assertRaises(releases.ReleaseError):
            releases.download(found)
        self.assertEqual(list(releases.DOWNLOAD_DIR.iterdir()), [])


class InstalledUpdateTest(unittest.TestCase):
    def test_check_install_and_setup_start(self):
        found = {"version": "9.0.0", "changes": ["Neu"], "url": URL, "sha256": "x"}
        self.addCleanup(updater.restart_requested.clear)
        with mock.patch.multiple(updater, INSTALLED=True, _status=dict(updater._status), _release=None, _setup=None,
                                 _announce=mock.DEFAULT) as patched, \
                mock.patch.object(releases, "latest", return_value=found), mock.patch.object(activity, "log"), \
                mock.patch.object(releases, "download", return_value=Path("setup.exe")), \
                mock.patch.object(releases, "run_setup") as run_setup:
            self.assertFalse(updater.finish())
            status = updater.check()
            self.assertEqual((status["available"], status["new_version"], status["target"]), (True, "9.0.0", "9.0.0"))
            patched["_announce"].assert_called_once_with("9.0.0", None)
            with self.assertRaises(updater.UpdateError):
                updater.install("8.0.0")
            self.assertTrue(updater.install("9.0.0")["restarting"])
            self.assertTrue(updater.finish())
            run_setup.assert_called_once_with(Path("setup.exe"))


if __name__ == "__main__":
    unittest.main()
