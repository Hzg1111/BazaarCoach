"""Two public sources, no real network or installer required."""
from io import BytesIO
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/engine"))
import release_update as updater


class DownloadSources(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.config = self.path / "cnb_repo.txt"
        self.config.write_text("org/team/coach\n", encoding="utf8")
        self.enterContext(patch.object(updater, "ENGINE", self.path))
        self.dest = self.path / "package.zip"
        self.root = "https://cnb.cool/org/team/coach/-/releases/download/stable/"
        self.name = "BazaarCoach-2.2.0-win-x64.zip"
        self.url = f"https://github.com/{updater.REPO}/releases/download/v2.2.0/{self.name}"
        stream = BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("payload/BepInEx/BazaarCoach/VERSION", "2.2.0")
            archive.writestr("setup.ps1", b"")
            archive.writestr("data", b"." * 600000)
        self.payload = stream.getvalue()
        self.sha = hashlib.sha256(self.payload).hexdigest()
        self.info = dict(version="2.2.0", size=len(self.payload), sha=self.sha)
        self.asset = dict(name=self.name, state="uploaded", browser_download_url=self.url,
                          size=len(self.payload), digest="sha256:" + self.sha)
        self.github = dict(tag_name="v2.2.0", draft=False, prerelease=False, assets=[self.asset])

    def test_broken_github_can_check_and_download_from_cnb_alone(self):
        def offline(url, timeout, sample=False):
            if url == self.root + "latest.json":
                return BytesIO(json.dumps(dict(self.info, url="https://invalid.test/a")).encode())
            if url == self.root + self.name:
                return BytesIO(self.payload)
            raise TimeoutError()
        with patch.object(updater, "fetch", side_effect=offline):
            release = updater.latest("2.1.4")
            self.assertEqual(release["source"], "cnb")
            self.assertEqual(release["url"], self.root + self.name)
            self.assertIsNone(updater.latest("2.2.0"))
            updater.download(release, self.dest)
            self.assertEqual(self.payload, self.dest.read_bytes())

    def test_mirror_sync_lag_cannot_hide_new_github_release(self):
        mirror = Event()
        def delayed(url, timeout):
            if url == updater.LATEST:
                self.assertTrue(mirror.wait(2))
                return BytesIO(json.dumps(self.github).encode())
            mirror.set()
            return BytesIO(json.dumps(dict(self.info, version="2.1.4")).encode())
        with patch.object(updater, "fetch", side_effect=delayed):
            info = updater.latest("2.1.4")
        self.assertEqual((info["source"], info["sha"]), ("github", self.sha))

    def test_faster_valid_prefix_wins_even_if_github_api_was_reachable(self):
        slow = Event()
        self.addCleanup(slow.set)
        calls = []
        def network(url, timeout, sample=False):
            if sample:
                if url == self.url:
                    slow.wait(3)
                return BytesIO(self.payload[:updater.PROBE_BYTES])
            calls.append(url)
            return BytesIO(self.payload)
        with patch.object(updater, "fetch", side_effect=network):
            updater.download(dict(self.info, source="github", url=self.url), self.dest)
        self.assertEqual(calls, [self.root + self.name])

    def test_failover_restarts_and_uses_the_original_digest(self):
        for i, first in enumerate((self.payload[:300000], self.payload[:-1] + b"!", TimeoutError())):
            events = []
            def network(url, timeout, sample=False):
                if sample:
                    return BytesIO(self.payload if url == self.url else b"<html>")
                if url != self.url:
                    return BytesIO(self.payload)
                if isinstance(first, Exception):
                    raise first
                return BytesIO(first)
            dest = self.path / str(i)
            with self.subTest(i=i), patch.object(updater, "fetch", side_effect=network), \
                    patch.object(updater, "progress", side_effect=lambda *a: events.append(a)):
                updater.download(dict(self.info, source="github", url=self.url), dest)
                self.assertEqual(dest.read_bytes(), self.payload)
                self.assertEqual([e[1:3] for e in events if e[0]=="connecting"], [("github", 0), ("cnb", 0)])
                received = [e[2] for e in events if e[0:2]==("downloading","cnb")]
                self.assertEqual(sorted(received), received)
                self.assertEqual(received[-1], len(self.payload))
                self.assertEqual(events[-1], ("verifying", "cnb", len(self.payload), len(self.payload)))

    def test_corrupt_sources_block_install(self):
        with patch.object(updater, "fetch", side_effect=lambda *a,**kw: BytesIO(self.payload[:-1] + b"!")), \
                patch.object(updater.subprocess, "Popen") as launch:
            with self.assertRaises(ValueError):
                updater.queue_install("2.1.4", dict(self.info, source="github", url=self.url), 123, self.path/"work")
            launch.assert_not_called()
            self.assertEqual(list((self.path/"work").iterdir()), [])

    def test_manifest_policy_and_trusted_redirects(self):
        for edit in (dict(version="2.2.0-beta"), dict(size=True), dict(size=updater.MAX_ZIP+1),
                     dict(sha="0"*63), dict(blob="x"*4500)):
            with self.subTest(edit=list(edit)), patch.object(updater,"fetch",return_value=BytesIO(
                    json.dumps(dict(self.info, **edit)).encode())), self.assertRaises(ValueError):
                updater.mirror_latest(self.root, "2.1.4")
        req = updater.Request(self.root + "latest.json")
        redirect = updater.CNBRedirect().redirect_request
        url = "https://asset.cnb.cool/path"
        self.assertEqual(redirect(req, None, 302, "", {}, url).full_url, url)
        for target in ("http://asset.cnb.cool/path","https://cnb.cool.bad.test/", "https://github.com/"):
            with self.assertRaises(ValueError):
                redirect(req, None, 302, "", {}, target)
        for invalid in ("a//b", "../b", "a/b.git", "https://bad.test/path", "a/b?x=1"):
            self.config.write_text(invalid, encoding="utf8")
            with self.assertRaises(ValueError):
                updater.mirror_root()

    def test_without_config_only_github_is_contacted(self):
        self.config.write_text("\n", encoding="utf8")
        with patch.object(updater, "fetch", return_value=BytesIO(json.dumps(self.github).encode())) as request:
            self.assertEqual(updater.latest("2.1.4")["url"], self.url)
            request.assert_called_once_with(updater.LATEST,10)
