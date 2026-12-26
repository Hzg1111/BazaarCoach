"""Offline checks for release selection, consent and package validation."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import release_update as update


CURRENT, NEW = "2.1.9", "2.1.10"
NAME = f"BazaarCoach-{NEW}-win-x64.zip"
URL = f"https://github.com/Hzg1111/BazaarCoach/releases/download/v{NEW}/{NAME}"


def package(extra=None, version=NEW):
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("setup.ps1", b"")
        archive.writestr("payload/BepInEx/BazaarCoach/VERSION", version)
        if extra:
            archive.writestr(extra, b"")
    return stream.getvalue()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "VERSION").write_text(CURRENT, encoding="ascii")
        engine = patch.object(update, "ENGINE", self.root / "engine")
        engine.start()
        self.addCleanup(engine.stop)
        self.data = package()
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.asset = dict(name=NAME, browser_download_url=URL, state="uploaded",
                          size=len(self.data), digest="sha256:" + self.sha)
        self.release = dict(tag_name="v" + NEW, draft=False, prerelease=False, assets=[self.asset])
        network = patch.object(update, "fetch", side_effect=self.response)
        network.start()
        self.addCleanup(network.stop)

    def response(self, url, timeout):
        self.assertIn(url, (update.LATEST, URL))
        return BytesIO(json.dumps(self.release).encode() if url == update.LATEST else self.data)

    def test_stable_versions_are_compared_numerically(self):
        self.assertEqual(update.run(CURRENT)["version"], NEW)
        for version in (CURRENT, "2.0.99"):
            self.release["tag_name"] = "v" + version
            self.assertEqual(update.run(CURRENT), {"status": "current"})

    def test_reject_unstable_or_substituted_assets(self):
        for field, value in (("draft", True), ("prerelease", True), ("tag_name", "v2.1.10-rc1")):
            with patch.dict(self.release, {field: value}), self.assertRaises(ValueError):
                update.latest(CURRENT)
        for field, value in (("browser_download_url", URL.replace("Hzg1111", "fake")),
                             ("digest", None), ("digest", "sha256:bad"), ("name", "source.zip"),
                             ("size", update.MAX_ZIP + 1), ("state", "open")):
            with patch.dict(self.asset, {field: value}), self.assertRaises(ValueError):
                update.latest(CURRENT)

    @patch.object(update, "queue_install")
    def test_changed_release_requires_new_confirmation(self, install):
        for version, sha in ((NEW, "0" * 64), ("2.1.8", self.sha)):
            self.assertEqual(update.run(CURRENT, version, sha, "123"), {"status": "changed"})
        install.assert_not_called()
        install.return_value = "v-test"
        with patch.dict(update.os.environ, LOCALAPPDATA=str(self.root)):
            self.assertEqual(update.run(CURRENT, NEW, self.sha, "123")["status"], "queued")
        install.assert_called_once()

    def test_download_checks_size_and_digest(self):
        info = update.latest(CURRENT)
        path = self.root / NAME
        update.download(info, path)
        self.assertEqual(path.read_bytes(), self.data)
        for i, payload in enumerate((self.data[:-1], self.data + b"!", b"!" + self.data[1:])):
            self.data = payload
            with self.assertRaises(ValueError):
                update.download(info, self.root / str(i))

    def test_even_matching_digest_cannot_authorize_bad_paths_or_wrong_version(self):
        invalid = ("../escape", "/root", "a/../b", "C:/bad", "file:stream", "..\\escape",
                   "trailing./file", "SETUP.PS1", None)
        for i, name in enumerate(invalid):
            self.data = package(name) if name else package(version=CURRENT)
            self.asset.update(size=len(self.data), digest="sha256:" + hashlib.sha256(self.data).hexdigest())
            with self.subTest(name=name), self.assertRaises(ValueError):
                update.download(update.latest(CURRENT), self.root / str(i))

    def test_redirect_restricted_to_https_github_hosts(self):
        redirect = update.GitHubRedirect().redirect_request
        req = update.Request(URL)
        allowed = "https://release-assets.githubusercontent.com/download"
        self.assertEqual(redirect(req, None, 302, "", {}, allowed).full_url, allowed)
        for url in ("http://github.com/a", "https://github.com.invalid/a", "https://github.com@fake.org/"):
            with self.assertRaises(ValueError):
                redirect(req, None, 302, "", {}, url)
