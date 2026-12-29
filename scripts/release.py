"""Build an offline Windows release from the pinned runtimes and a local client."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text("utf8").strip()
LOCK = json.loads((ROOT / "scripts/runtimes.lock.json").read_text("utf8"))
STEM = f"BazaarCoach-{VERSION}"
APP = Path("payload/BepInEx/BazaarCoach")
USER_FILES = ("Install.cmd", "Uninstall.cmd", "Check.cmd", "setup.ps1")
DOCUMENTS = ("README.md", "CHANGELOG.md", "LICENSE", "THIRD-PARTY.md", "VERSION")
# No recursive copy of the checkout, game folder, or user profile.
SOURCE = (*DOCUMENTS, ".gitignore", ".gitattributes", "docs/*.md",
          "scripts/release.py", "scripts/acceptance.py", "scripts/mirror_cnb.py", "scripts/build.ps1", "scripts/runtimes.lock.json",
          *("scripts/installer/" + name for name in USER_FILES),
          "src/plugin/*.cs", "src/engine/*.py", "src/engine/cnb_repo.txt",
          "src/engine/install_update.ps1", "src/engine/battle/*.cs",
          "vendor/AlphaBazaar/LICENSE", "vendor/AlphaBazaar/bridge/sandbox/*/*.cs",
          "tests/engine/*.py", "tests/plugin/*.ps1", "tests/plugin/*.cs", "tests/*.py", "tests/lab_clocks.ps1",
          "tests/acceptance/*.py", "tests/acceptance/cases.json",
          ".github/workflows/*.yml", ".github/ISSUE_TEMPLATE/*.yml")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest(files):
    return "".join(f"{digest(p)}  {name}\n" for name, p in sorted(files)).encode("utf8")


def fetch(cache, download):
    for name, entry in LOCK.items():
        file = cache / name
        if not file.exists() and download:
            cache.mkdir(exist_ok=True, parents=True)
            print(f"Downloading {name}…", flush=True)
            with urlopen(entry["url"], timeout=120) as response, tempfile.TemporaryDirectory(dir=cache) as tmp:
                partial = Path(tmp) / name
                with partial.open("wb") as out:
                    shutil.copyfileobj(response, out)
                if digest(partial) != entry["sha256"]:
                    raise ValueError(f"Downloaded archive failed SHA-256 verification: {name}")
                partial.replace(file)
        if not file.is_file() or digest(file) != entry["sha256"]:
            raise ValueError(f"Missing or invalid {file}. See scripts/runtimes.lock.json and --download.")


def member(name):
    # Check Windows path components *before* writing any archive entry.
    if not name or "\\" in name or ":" in name or any(
        part in ("", ".", "..") or part.endswith((" ", ".")) for part in name.split("/")
    ):
        raise ValueError(f"Unexpected archive path: {name}")
    return PurePosixPath(name)


def runtimes(cache, dest):
    def unpack(root, name, src):
        path = root / member(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with src, path.open("xb") as out:
            shutil.copyfileobj(src, out)

    with tarfile.open(cache / "python.tar.gz") as archive:
        for item in archive:
            if item.isdir():
                continue
            if not item.isfile() or not item.name.startswith("python/"):
                raise ValueError(f"Unexpected runtime entry {item.name}")
            if "/__pycache__/" not in item.name and not item.name.endswith((".pdb", ".pyc")):
                unpack(dest, item.name, archive.extractfile(item))
    with zipfile.ZipFile(cache / "powershell.zip") as archive:
        for item in archive.infolist():
            if not item.is_dir():
                unpack(dest / "pwsh", item.filename, archive.open(item))
    for file in ("python/python.exe", "python/LICENSE.txt", "pwsh/pwsh.exe",
                 "pwsh/LICENSE.txt", "pwsh/ThirdPartyNotices.txt"):
        if not (dest / file).is_file():
            raise ValueError(f"Runtime missing {file}")


def checked_text(path):
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
        raise ValueError(f"Unsafe input {path}")
    data = path.read_bytes().decode("utf-8-sig")
    if "\0" in data or re.search(r"(?i)[A-Z]:[\\/]users[\\/]|codex[-]runtimes|\.codex[\\/]|"
                                r"[a-z]:\\steam\\|[a-z]:\\program files\\bazaar|sk-[\w-]{35,}", data):
        raise ValueError(f"Review private path or credential in {path}")
    return path


def sources():
    files = {}
    for pattern in SOURCE:
        matches = list(ROOT.glob(pattern))
        if not matches:
            raise ValueError(f"Missing source pattern {pattern}")
        for path in matches:
            files[path.relative_to(ROOT).as_posix()] = checked_text(path)
    return sorted(files.items())


def copy(path, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, dest)


def publish(path, dist):
    # A Windows rename preserves the private build directory's ACL. Create
    # the file in dist so it inherits the same access as the release folder.
    with tempfile.NamedTemporaryFile(dir=dist, prefix=".publish-", delete=False) as staged:
        pending = Path(staged.name)
    try:
        shutil.copyfile(path, pending)
        pending.replace(dist / path.name)
    finally:
        pending.unlink(missing_ok=True)


def stage(game, cache, tmp, source):
    stage_dir = tmp / "stage"
    app = stage_dir / APP
    runtime = app / "runtime"
    runtimes(cache, runtime)
    # Roslyn and the battle runtime must target the exact same .NET version.
    subprocess.run([runtime / "pwsh/pwsh.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                    "-File", source / "scripts/build.ps1", "-Game", game, "-OutDir", tmp / "bin"],
                   check=True, cwd=source)
    copy(tmp / "bin/BazaarCoach.dll", stage_dir / "payload/BepInEx/plugins/BazaarCoach.dll")
    copy(tmp / "bin/CoachBattle.dll", app / "engine/battle/CoachBattle.dll")
    for path in sorted((source / "src/engine").glob("*.py")):
        copy(checked_text(path), app / "engine" / path.name)
    copy(checked_text(source / "src/engine/cnb_repo.txt"), app / "engine/cnb_repo.txt")
    helper = checked_text(source / "src/engine/install_update.ps1")
    (app / "engine" / helper.name).write_text(helper.read_text("utf-8-sig"), encoding="utf-8-sig", newline="\r\n")
    for name in USER_FILES:
        script = checked_text(source / "scripts/installer" / name)
        # .cmd and PowerShell 5.1 must also work after a Linux git checkout.
        text = script.read_text(encoding="utf-8-sig")
        (stage_dir / name).write_text(text, encoding="utf-8-sig" if name.endswith(".ps1") else "ascii",
                                     newline="\r\n")
    for name in DOCUMENTS:
        copy(source / name, stage_dir / name)
    for path in (source / "docs").glob("*.md"):
        copy(path, stage_dir / "docs" / path.name)
    for name in ("VERSION", "THIRD-PARTY.md", "LICENSE"):
        copy(source / name, app / name)
    copy(source / "vendor/AlphaBazaar/LICENSE", app / "licenses/AlphaBazaar.txt")
    copy(source / "scripts/runtimes.lock.json", app / "licenses/runtimes.lock.json")
    files = [(p.relative_to(stage_dir).as_posix(), p) for p in stage_dir.rglob("*") if p.is_file()]
    (stage_dir / "SHA256SUMS").write_bytes(manifest([(n, p) for n, p in files if n.startswith("payload/")]))
    return sorted(files + [("SHA256SUMS", stage_dir / "SHA256SUMS")])


def pack(out, files):
    # Fixed paths, ordering, timestamps and permissions. No symlinks or absolute names.
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        seen = set()
        for name, path in files:
            member(name)
            if name.lower() in seen or path.is_symlink():
                raise ValueError(f"Duplicate or linked file {name}")
            seen.add(name.lower())
            data = path.read_bytes()
            if name.endswith(".cmd"):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 0
            entry.external_attr = 0x20
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=5)


def main():
    sys.path.insert(0, str(ROOT / "scripts"))
    import acceptance
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "dist",
                        help="Destination for the archives and their checksum file")
    parser.add_argument("--cache", type=Path, default=ROOT / ".cache")
    parser.add_argument("--download", action="store_true", help="Download missing pinned runtime packages")
    parser.add_argument("--source-only", action="store_true", help="No game or runtime downloads required")
    parser.add_argument("--check-only", action="store_true", help="Check a temporary candidate without exporting it")
    parser.add_argument("--upgrade-from", type=Path, help="Also exercise an isolated upgrade from a trusted Windows ZIP")
    parser.add_argument("--compare-worker", type=Path, help="Additionally require parity with this trusted baseline DLL")
    args = parser.parse_args()
    if args.source_only and (args.upgrade_from or args.compare_worker):
        parser.error("Upgrade and worker comparisons require a full Windows build")
    if not re.fullmatch(r"\d+\.\d+\.\d+", VERSION):
        parser.error("Invalid VERSION")
    src = sources()
    if not args.source_only:
        if sys.platform != "win32" or not args.game or not (args.game / "TheBazaar.exe").is_file():
            parser.error("Specify --game with the Windows client directory")
        fetch(args.cache, args.download)
    build, dist = ROOT / "build", args.output
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pkg-", dir=build) as tmp:
        tmp = Path(tmp)
        source_zip = tmp / (STEM + "-source.zip")
        pack(source_zip, [("BazaarCoach/" + name, path) for name, path in src])
        # Build and test one frozen snapshot, even if the checkout is being edited.
        with zipfile.ZipFile(source_zip) as z:
            z.extractall(tmp / "verification")
        source = tmp / "verification/BazaarCoach"
        outputs = [source_zip]
        if not args.source_only:
            binary = tmp / (STEM + "-win-x64.zip")
            pack(binary, stage(args.game.resolve(), args.cache, tmp, source))
            outputs.append(binary)
            sums = tmp / "SHA256SUMS.txt"
            sums.write_bytes(manifest([(p.name, p) for p in outputs]))
            outputs.append(sums)
        # Only a complete check of these exact bytes may reach the output directory.
        passed = acceptance.verify(tmp, outputs, VERSION, None if args.source_only else args.game.resolve(),
                                   upgrade=args.upgrade_from, reference=args.compare_worker)
        if not passed:
            raise SystemExit("Acceptance failed. Candidate was not exported.")
        if args.check_only:
            return
        dist.mkdir(parents=True, exist_ok=True)
        for path in outputs:
            print(path.name, path.stat().st_size, digest(path), flush=True)
            publish(path, dist)
        # Source-only mode must not be used for publishing a new release.
        if args.source_only and (dist / "SHA256SUMS.txt").exists():
            print("Source-only build. Rebuild both archives before publishing new checksums.")


if __name__ == "__main__":
    main()
