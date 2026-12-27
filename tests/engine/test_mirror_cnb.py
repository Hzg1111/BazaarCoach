"""Offline GitHub -> CNB handoff. All calls use a fake HTTP transport."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import mirror_cnb as mirror


REPO = "organization/team/coach"
API = f"https://api.cnb.cool/{REPO}/-/releases"
PUBLIC = f"https://cnb.cool/{REPO}/-/releases/download/stable/"
NAME = "BazaarCoach-2.2.0-win-x64.zip"
URL = f"https://github.com/{mirror.GITHUB}/releases/download/v2.2.0/{NAME}"
TOKEN = "test-token"
PUT = "https://store.invalid/upload?signature=test"
CONFIRM = API + "/7/asset-upload-confirmation/ticket/file"


class MirrorTests(unittest.TestCase):
    def setUp(self):
        stream = BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("setup.ps1", b"")
            archive.writestr("payload/BepInEx/BazaarCoach/VERSION", "2.2.0")
        self.payload = stream.getvalue()
        self.info = dict(version="2.2.0", size=len(self.payload), sha=sha256(self.payload).hexdigest())
        self.asset = dict(name=NAME, browser_download_url=URL, state="uploaded",
                          size=len(self.payload), digest="sha256:" + self.info["sha"])
        self.release = dict(tag_name="v2.2.0", draft=False, prerelease=False, assets=[self.asset])
        self.cnb = dict(id="7", draft=False, prerelease=False, tag_name="stable")
        self.files = {}
        self.events = []
        self.confirm = CONFIRM
        self.created = False
        self.replace = False
        opener = patch.object(mirror, "build_opener", return_value=self)
        opener.start()
        self.addCleanup(opener.stop)

    def open(self, req, timeout):
        url = req.full_url
        self.assertEqual(req.get_header("Authorization"),
                         "Bearer " + TOKEN if url.startswith(API) else None)
        self.assertEqual(req.get_header("Accept"),
                         "application/vnd.cnb.api+json" if url.startswith(API) else None)
        self.events.append(url)
        status = 200
        if url == mirror.LATEST:
            body = self.release
        elif url == URL:
            body = self.payload
        elif url == API + "/tags/stable":
            if not self.created:
                raise mirror.HTTPError(url, 404, "Not Found", {}, None)
            body = dict(self.cnb, assets=[dict(name=k) for k in self.files])
        elif url == API:
            self.assertEqual(json.loads(req.data)["target_commitish"], "main")
            self.created = True
            body = dict(self.cnb)  # A newly created, empty release can omit assets.
            status = 201
        elif url == API + "/7/asset-upload-url":
            form = json.loads(req.data)
            self.name = form["asset_name"]
            self.assertEqual(form["overwrite"], self.name == "latest.json")
            body = dict(upload_url=PUT, verify_url=self.confirm)
            status = 201
        elif url == PUT:
            self.assertEqual(req.get_method(), "PUT")
            self.pending = req.data
            body = b""
        elif url == CONFIRM:
            self.assertEqual(req.get_method(), "POST")
            self.files[self.name] = self.pending
            body = b""
        elif url.startswith(PUBLIC):
            body = self.files[url[len(PUBLIC):]]
            if self.replace and url == PUBLIC + NAME:
                body = b"!" + body[1:]
        else:
            self.fail("Unexpected URL")
        response = BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        response.status = status
        return response

    def sync(self):
        mirror.sync(REPO, TOKEN, "main")

    def test_publish_installer_then_manifest_and_retry(self):
        self.sync()
        self.assertEqual(list(self.files), [NAME, "latest.json"])
        self.assertEqual(self.files[NAME], self.payload)
        self.assertEqual(json.loads(self.files["latest.json"]), self.info)
        self.events.clear()
        self.sync()
        self.assertNotIn(PUT, self.events)
        self.assertNotIn(URL, self.events)

    def test_do_not_switch_on_failed_public_download(self):
        self.replace = True
        with self.assertRaises(ValueError):
            self.sync()
        self.assertNotIn("latest.json", self.files)
        self.replace = False
        self.sync()
        self.assertEqual(self.events.count(URL), 1)
        self.assertEqual(json.loads(self.files["latest.json"]), self.info)

    def test_reject_downgrade_and_replacement(self):
        self.created = True
        for old in (dict(self.info, version="2.10.0"), dict(self.info, sha="0"*64)):
            self.files["latest.json"] = json.dumps(old).encode()
            with self.assertRaises(ValueError):
                self.sync()
        self.assertNotIn(PUT, self.events)

    def test_reject_bad_source_upload(self):
        for obj, delta in ((self.asset, dict(size=mirror.MAX_ZIP+1)),
                           (self.asset, dict(digest="sha256:" + "a"*64)),
                           (self.asset, dict(browser_download_url=URL.replace("github.com", "fake.invalid"))),
                           (self.release, dict(prerelease=True)), (self.release, dict(draft=True)),
                           (self.release, dict(tag_name="v2.2.0-beta"))):
            with patch.dict(obj, delta), self.assertRaises(ValueError):
                self.sync()
        with self.assertRaises(ValueError):
            mirror.verify(self.payload, dict(self.info, version="2.2.1"))
        self.assertNotIn(PUT, self.events)

    def test_stale_release_cannot_publish_manifest(self):
        with patch.object(mirror, "latest", side_effect=[
                (NAME, URL, self.info), (NAME, URL, dict(self.info, version="2.3.0"))]):
            with self.assertRaises(ValueError):
                self.sync()
        self.assertNotIn("latest.json", self.files)

    def test_no_secret_on_untrusted_calls(self):
        for repo, token in (("team/../repo", TOKEN), ("a/b?param", TOKEN), (REPO, "")):
            with self.assertRaises(ValueError):
                mirror.sync(repo, token, "main")
        with self.assertRaises(ValueError):
            mirror.request(PUT, token=TOKEN)
        with self.assertRaises(ValueError):
            mirror.NoRedirect().redirect_request(None, None, 302, "", {}, PUT)
        self.assertEqual(self.events, [])
        self.confirm = "https://api.cnb.cool.example.org" + CONFIRM.split(".cool")[1]
        with self.assertRaises(ValueError):
            self.sync()
        self.assertNotIn(PUT, self.events)
