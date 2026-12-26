"""Opt-in GitHub Releases client. No game data, accounts, or third-party updater."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile


REPO = "Hzg1111/BazaarCoach"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ENGINE = Path(__file__).resolve().parent
MAX_ZIP = 256 * 1024 * 1024


class GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc not in {
                "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}:
            raise ValueError("Unexpected redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, timeout):
    return build_opener(GitHubRedirect()).open(
        Request(url, headers={"User-Agent": "BazaarCoach-Updater", "Accept":
                "application/vnd.github+json" if url == LATEST else "application/octet-stream"}),
        timeout=timeout)


def numbers(version):
    if not re.fullmatch(r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}", version, re.ASCII):
        raise ValueError("Expected stable version")
    return tuple(map(int, version.split(".")))


def latest(current):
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
    if (asset["browser_download_url"] != url or not 0 < asset["size"] <= MAX_ZIP
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or "")):
        raise ValueError("Invalid release asset")
    return dict(version=version, sha=asset["digest"][7:], size=asset["size"], url=url)


def download(info, path):
    digest = hashlib.sha256()
    size = 0
    with fetch(info["url"], 30) as src, path.open("xb") as out:
        while chunk := src.read(256 * 1024):
            size += len(chunk)
            if size > info["size"]:
                raise ValueError("Oversized download")
            digest.update(chunk)
            out.write(chunk)
    if size != info["size"] or digest.hexdigest() != info["sha"]:
        raise ValueError("Download failed verification")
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
    except OSError:
        result = dict(status="offline" if len(sys.argv) == 2 else "download_error")
    except Exception:
        result = dict(status="invalid")
    print(json.dumps(result))
