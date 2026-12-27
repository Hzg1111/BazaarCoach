"""Opt-in release checks and verified downloads. No player data or login required."""
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile


REPO = "Hzg1111/BazaarCoach"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ENGINE = Path(__file__).resolve().parent
MAX_ZIP = 256 * 1024 * 1024
PROBE_BYTES = 64 * 1024


def mirror_root():
    config = ENGINE / "cnb_repo.txt"
    if not config.is_file():
        return None
    repo = config.read_text("utf-8-sig").strip()
    if not repo:
        return None
    if (not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+", repo)
            or repo.lower().endswith(".git")):
        raise ValueError("Invalid CNB repository")
    return f"https://cnb.cool/{repo}/-/releases/download/stable"


class GitHubRedirect(HTTPRedirectHandler):
    hosts = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc not in self.hosts:
            raise ValueError("Unexpected redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class CNBRedirect(GitHubRedirect):
    hosts = {"cnb.cool", "asset.cnb.cool"}


def fetch(url, timeout, *, sample=False):
    headers = {"User-Agent": "BazaarCoach-Updater", "Accept":
               "application/vnd.github+json" if url == LATEST else "application/octet-stream"}
    if sample:
        headers["Range"] = f"bytes=0-{PROBE_BYTES-1}"
    handler = CNBRedirect if url.startswith("https://cnb.cool/") else GitHubRedirect
    return build_opener(handler()).open(Request(url, headers=headers), timeout=timeout)


def numbers(version):
    if not re.fullmatch(r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}", version, re.ASCII):
        raise ValueError("Expected stable version")
    return tuple(map(int, version.split(".")))


def github_latest(current):
    with fetch(LATEST, 10) as response:
        data = json.loads(response.read(1024 * 1024))
    tag = data["tag_name"]
    if data["draft"] is not False or data["prerelease"] is not False or not tag.startswith("v"):
        raise ValueError("Not a stable release")
    version = tag[1:]
    if numbers(version) <= numbers(current):
        return None
    name = f"BazaarCoach-{version}-win-x64.zip"
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    asset, = [a for a in data["assets"] if a["name"] == name and a["state"] == "uploaded"]
    if (asset["browser_download_url"] != url or type(asset["size"]) is not int or not 0 < asset["size"] <= MAX_ZIP
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or "")):
        raise ValueError("Invalid release asset")
    return dict(version=version, sha=asset["digest"][7:], size=asset["size"], url=url, source="github")


def mirror_latest(root, current):
    # The public asset URL works without a CNB access token. The manifest
    # cannot supply URLs, commands, redirects or repository names.
    with fetch(root + "/latest.json", 8) as response:
        raw = response.read(4097)
    if len(raw) > 4096:
        raise ValueError("Oversized release manifest")
    data = json.loads(raw)
    version, sha, size = data["version"], data["sha"], data["size"]
    if type(size) is not int or not 0 < size <= MAX_ZIP or not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("Invalid CNB release")
    if numbers(version) <= numbers(current):
        return None
    return dict(version=version, sha=sha, size=size, source="cnb",
                url=f"{root}/BazaarCoach-{version}-win-x64.zip")


def race(jobs, timeout, grace=None):
    """Yield completed requests until the deadline. A stuck DNS lookup must not block exit."""
    results = Queue()
    def execute(key, job):
        try:
            results.put((key, job(), None))
        except Exception as exc:
            results.put((key, None, exc))
    end = time.monotonic() + timeout
    for key, job in jobs.items():
        Thread(target=execute, args=(key, job), daemon=True).start()
    for _ in jobs:
        try:
            result = results.get(timeout=max(0, end - time.monotonic()))
        except Empty:
            return
        yield result
        if grace is not None and result[1] is not None:
            end = min(end, time.monotonic() + grace)


def latest(current):
    root = mirror_root()
    if not root:
        return github_latest(current)
    # Prefer GitHub's release digest. A reachable but stale mirror must not
    # hide a newer release while the publishing job is still uploading it.
    jobs = {"github": lambda: github_latest(current), "cnb": lambda: mirror_latest(root, current)}
    failure = TimeoutError("Release check timed out")
    mirror_ok = False
    mirror = None
    for source, info, error in race(jobs, 10, grace=1.5):
        if error:
            if source == "github":
                failure = error
            continue
        if source == "github":
            return info
        mirror_ok, mirror = True, info
    if mirror_ok:
        return mirror
    raise failure


def sources(info):
    root = mirror_root()
    if not root:
        return {"github": info["url"]}
    version = info["version"]
    name = f"BazaarCoach-{version}-win-x64.zip"
    return {"github": f"https://github.com/{REPO}/releases/download/v{version}/{name}",
            "cnb": f"{root}/{name}"}


def probe(url, size):
    # Read a bounded prefix even if the server ignores Range.
    length = min(size, PROBE_BYTES)
    with fetch(url, 5, sample=True) as stream:
        prefix = stream.read(length)
    return len(prefix) == length and prefix.startswith(b"PK\x03\x04")


def progress(phase, source, received, size):
    if __name__ == "__main__":
        print(json.dumps(dict(status="progress", phase=phase, source=source,
                              received=received, size=size)), flush=True)


def transfer(info, source, url, out):
    total = info["size"]
    digest = hashlib.sha256()
    size = 0
    previous = 0
    progress("connecting", source, 0, total)
    with fetch(url, 12) as src:
        while chunk := src.read(256 * 1024):
            size += len(chunk)
            if size > total:
                raise ValueError("Oversized download")
            digest.update(chunk)
            out.write(chunk)
            now = time.monotonic()
            if size == total or now - previous >= .25:
                progress("downloading", source, size, total)
                previous = now
    if size != total:
        raise ValueError("Truncated download")
    progress("verifying", source, size, total)
    if digest.hexdigest() != info["sha"]:
        raise ValueError("Download failed verification")


def download(info, path):
    urls = sources(info)
    order = list(urls)
    if len(order) > 1:
        jobs = {k: lambda u=u: probe(u, info["size"]) for k, u in urls.items()}
        for key, good, _ in race(jobs, 6):
            if good:
                order.sort(key=lambda k: k != key)
                break
        else:
            order.sort(key=lambda k: k != info["source"])
    with path.open("xb") as out:
        for i, source in enumerate(order):
            try:
                transfer(info, source, urls[source], out)
                break
            except (OSError, HTTPException, ValueError):
                if i + 1 == len(order):
                    raise
                # Never concatenate bytes from two servers. The confirmed
                # version, length and digest remain fixed across retries.
                out.seek(0)
                out.truncate()
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 20000 or sum(e.file_size for e in entries) > 1024 ** 3:
            raise ValueError("Oversized archive")
        names = set()
        for entry in entries:
            name = entry.filename
            if ("\\" in name or ":" in name or name.casefold() in names or
                    any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in name.split("/"))):
                raise ValueError("Invalid path")
            names.add(name.casefold())
        version = archive.getinfo("payload/BepInEx/BazaarCoach/VERSION")
        if ("setup.ps1" not in names or version.file_size > 32 or
                archive.read(version).decode("ascii").strip() != info["version"]):
            raise ValueError("Wrong package")


def queue_install(current, info, owner, root):
    # The installer must outlive Unity and its embedded Python installation.
    root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=root, prefix="v-"))
    helper = stage / "install_update.ps1"
    try:
        download(info, stage / "package.zip")
        shutil.copyfile(ENGINE / helper.name, helper)
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        child = subprocess.Popen([
            shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", helper, "-Game", ENGINE.parents[2], "-OwnerId", str(int(owner)),
            "-CurrentVersion", current, "-TargetVersion", info["version"], "-Sha256", info["sha"]],
            cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    for _ in range(150):
        if (stage / "ready").is_file():
            return stage.name
        if child.poll() is not None:
            break
        time.sleep(.1)
    raise OSError("Installer not ready")


def run(current, *args):
    if (ENGINE.parent / "VERSION").read_text("ascii").strip() != current:
        raise ValueError("Version mismatch")
    info = latest(current)
    if not args:
        return dict(status="available", **info) if info else dict(status="current")
    target, sha, owner = args
    if not info or info["version"] != target or info["sha"] != sha:
        return dict(status="changed")
    stage = queue_install(current, info, owner, Path(os.environ["LOCALAPPDATA"]) / "BazaarCoach/updates")
    return dict(status="queued", stage=stage)


if __name__ == "__main__":
    try:
        result = run(*sys.argv[1:])
    except HTTPError as exc:
        result = dict(status="limited" if exc.code in (403, 429) else "offline")
    except (OSError, HTTPException):
        result = dict(status="offline" if len(sys.argv) == 2 else "download_error")
    except Exception:
        result = dict(status="invalid")
    print(json.dumps(result))
