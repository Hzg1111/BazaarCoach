"""Publish the latest GitHub Windows ZIP, then switch the public CNB pointer."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile


CONFIG = Path(__file__).resolve().parents[1] / "src/engine/cnb_repo.txt"
GITHUB = "Hzg1111/BazaarCoach"
LATEST = f"https://api.github.com/repos/{GITHUB}/releases/latest"
CNB = "https://api.cnb.cool"
MAX_ZIP = 256 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Unexpected redirect")


class Downloads(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        hosts = ({"cnb.cool", "asset.cnb.cool"} if urlsplit(req.full_url).netloc.endswith("cnb.cool")
                 else {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"})
        if target.scheme != "https" or target.netloc not in hosts:
            raise ValueError("Unexpected download host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, *, form=None, token=None, upload=None, limit=4 * 1024 * 1024):
    if urlsplit(url).scheme != "https":
        raise ValueError("Expected HTTPS")
    if upload is not None:
        req = Request(url, data=upload, method="PUT", headers={"Content-Type": "application/octet-stream"})
    elif form is not None:
        req = Request(url, data=json.dumps(form).encode(), headers={"Content-Type": "application/json"})
    else:
        req = Request(url)
    req.add_header("User-Agent", "BazaarCoach-Release-Mirror")
    if token:
        if urlsplit(url).netloc != "api.cnb.cool" or upload is not None:
            raise ValueError("Invalid CNB API address")
        req.add_header("Accept", "application/vnd.cnb.api+json")
        req.add_unredirected_header("Authorization", "Bearer " + token)
    handler = NoRedirect() if token or req.get_method() != "GET" else Downloads()
    with build_opener(handler).open(req, timeout=120) as response:
        data = response.read(limit + 1)
        if len(data) > limit or response.status not in (200, 201, 204):
            raise ValueError("Unexpected response")
        return data


def version(text):
    if not re.fullmatch(r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}", text, re.ASCII):
        raise ValueError("Expected stable version")
    return tuple(map(int, text.split(".")))


def latest():
    data = json.loads(request(LATEST))
    tag = data["tag_name"]
    if data["draft"] is not False or data["prerelease"] is not False or not tag.startswith("v"):
        raise ValueError("Expected stable release")
    version(tag[1:])
    name = f"BazaarCoach-{tag[1:]}-win-x64.zip"
    url = f"https://github.com/{GITHUB}/releases/download/{tag}/{name}"
    asset, = [a for a in data["assets"] if a["name"] == name]
    if (asset["browser_download_url"] != url or asset["state"] != "uploaded"
            or type(asset["size"]) is not int or not 0 < asset["size"] <= MAX_ZIP
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or "")):
        raise ValueError("Invalid release asset")
    return name, url, dict(version=tag[1:], size=asset["size"], sha=asset["digest"][7:])


def verify(payload, info):
    if len(payload) != info["size"] or sha256(payload).hexdigest() != info["sha"]:
        raise ValueError("Package verification failed")
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        marker = archive.getinfo("payload/BepInEx/BazaarCoach/VERSION")
        if ("setup.ps1" not in archive.namelist() or marker.file_size > 32
                or archive.read(marker).decode("ascii").strip() != info["version"]):
            raise ValueError("Package version mismatch")


def stable(api, token, branch):
    try:
        data = json.loads(request(api + "/tags/stable", token=token))
    except HTTPError as exc:
        if exc.code != 404:
            raise
        print("Creating CNB stable release", flush=True)
        data = json.loads(request(api, token=token, form=dict(
            tag_name="stable", target_commitish=branch, draft=False, prerelease=False,
            make_latest="false", name="BazaarCoach · Windows")))
    if (data["tag_name"] != "stable" or data["draft"] or data["prerelease"]
            or not re.fullmatch(r"[A-Za-z0-9_-]+", str(data["id"]))):
        raise ValueError("Invalid stable release")
    return data


def upload(api, token, name, payload):
    print("Requesting CNB upload for", name, flush=True)
    form = dict(asset_name=name, size=len(payload), overwrite=name == "latest.json", ttl=0)
    ticket = json.loads(request(api + "/asset-upload-url", token=token, form=form))
    confirm = urljoin(CNB, ticket["verify_url"])
    if (urlsplit(confirm).netloc != "api.cnb.cool" or
            not unquote(confirm).lower().startswith(api.lower() + "/asset-upload-confirmation/")):
        raise ValueError("Unexpected confirmation URL")
    # The signed PUT and the authenticated confirmation are separate requests.
    print("Sending asset to storage", flush=True)
    request(ticket["upload_url"], upload=payload)
    print("Confirming CNB upload", flush=True)
    request(confirm, token=token, form={})


def sync(repo, token, branch):
    if not token:
        raise ValueError("Missing GitHub Actions secret CNB_TOKEN")
    if (not re.fullmatch(r"(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)+[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo)
            or repo.lower().endswith(".git")):
        raise ValueError("Invalid CNB repository")
    api = f"{CNB}/{repo}/-/releases"
    public = f"https://cnb.cool/{repo}/-/releases/download/stable/"
    name, url, info = latest()
    print("Looking up CNB stable release", flush=True)
    release = stable(api, token, branch)
    target = api + "/" + str(release["id"])
    names = {asset["name"] for asset in release.get("assets") or []}
    previous = None
    if "latest.json" in names:
        previous = json.loads(request(public + "latest.json", limit=4096))
        if version(previous["version"]) > version(info["version"]):
            raise ValueError("Refusing a downgrade")
        if previous["version"] == info["version"] and previous != info:
            raise ValueError("A published version changed")

    if name not in names:
        print("Uploading verified Windows package to CNB:", name, flush=True)
        payload = request(url, limit=info["size"])
        verify(payload, info)
        upload(target, token, name, payload)
        del payload
    # Also covers retries after a previous job stopped between the two uploads.
    print("Checking anonymous package download", flush=True)
    verify(request(public + name, limit=info["size"]), info)
    if previous != info:
        if latest()[2] != info:
            raise ValueError("GitHub release changed during upload")
        upload(target, token, "latest.json", json.dumps(info).encode())
    if json.loads(request(public + "latest.json", limit=4096)) != info:
        raise ValueError("Public manifest mismatch")
    print("Verified CNB mirror", name, info["sha"])


if __name__ == "__main__":
    repo = CONFIG.read_text("utf-8-sig").strip()
    if not repo:
        print("CNB mirror disabled")
    elif not os.getenv("CNB_TOKEN"):
        sys.exit("Set the CNB_TOKEN secret to mirror releases")
    else:
        try:
            sync(repo, os.environ["CNB_TOKEN"], os.getenv("CNB_BRANCH") or "main")
        except Exception as exc:
            # Do not expose signed URL parameters, upload tokens or error bodies.
            error = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            sys.exit(f"CNB mirror failed ({error})")
