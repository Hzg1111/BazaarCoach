"""End-to-end test in an isolated Steam-shaped directory. No game launch or live data."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile


def need(condition, message):
    if not condition:
        raise AssertionError(message)


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def board(game, mode, session):
    # Construct a synthetic board from names only. Exact IDs and templates stay local.
    with closing(sqlite3.connect(":memory:")) as db:
        with zipfile.ZipFile(game / "TheBazaar_Data/StreamingAssets/GameData.db.zip") as archive:
            db.deserialize(archive.read("GameData.db"))
        ids = {(kind, name): uid for uid, kind, name in db.execute(
            "SELECT Id,json_extract(Data,'$.Type'),json_extract(Data,'$.InternalName') FROM cards")}

    def card(key, kind, name, **extra):
        return dict(id=key, name=name, type=kind, template=ids[kind, name], **extra)
    options = ([card(str(i), "CombatEncounter", name) for i, name in enumerate(
                ("Thug", "Grandfather Klok", "Fairy Circle"))] if mode == "pve" else
               [card("event", "EventEncounter", "Colt", tier="Silver")])
    items = [card("item"+str(i), "Item", name, owner="player", tier=tier, socket="Socket_"+str(slot),
                  section=section, enchant=enchant)
             for i, (name, tier, slot, section, enchant) in enumerate((
                ("Submarine", "Silver", 2, "Hand", "Fiery"), ("Suppressor", "Gold", 5, "Hand", "Turbo"),
                ("Rifle", "Silver", 0, "Hand", None), ("Swash Buckle", "Gold", 0, "Stash", None),
                ("Clamera", "Silver", 2, "Stash", None), ("Ramrod", "Silver", 3, "Stash", None)))]
    return dict(source="coach_snapshot", seq=1, session=session, run=dict(day=6, hour=3),
                state=dict(name="Choice", selection=[it["id"] for it in options]), cards=options+items,
                player=dict(hero="Vanessa", attributes=dict(HealthMax=950, Health=950, Level=6,
                                                            Gold=11, Prestige=12, Income=5)))


def simulate(game, tmp, mode):
    session = uuid.uuid4().hex
    data = board(game, mode, session)
    owned = {card["template"].lower() for card in data["cards"] if card["type"] == "Item"}
    snapshot = tmp / "synthetic.json"
    base = game / "BepInEx/BazaarCoach"
    env = dict(os.environ, BAZAARCOACH_SNAPSHOT=str(snapshot), PATH=os.environ["SystemRoot"] + r"\System32")

    def write():
        data["t"] = round(time.time() * 1000)
        scratch = snapshot.with_suffix(".tmp")
        scratch.write_text(json.dumps(data), encoding="utf8")
        scratch.replace(snapshot)

    write()
    command = [base/"runtime/python/python.exe", "-E", "-s", "-B", "-u", "-X", "utf8",
               base/"engine/pve_bridge.py", "--stdio", "--session", session]
    with subprocess.Popen(command, cwd=base/"engine", env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf8") as proc:
        result = Queue()

        def reader():
            for line in proc.stdout:
                result.put(json.loads(line))
            result.put({"status": "error", "message": "Unexpected EOF"})

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        try:
            info = result.get(timeout=20)
            need(info["status"] == "info" and info["mode"] == mode, info)
            if mode == "pve":
                need(all(r["hp"] == 0 for r in info["rows"]), "Base HP leaked during loading")
            for limit, samples in ((24, 16), (64, 16), (64, 64)):
                write()
                proc.stdin.write(f"refresh {info['key']} limit={limit}\n")
                proc.stdin.flush()
                start = time.monotonic()
                while True:
                    msg = result.get(timeout=100)
                    # A just-finished background chunk can still be in the
                    # pipe when the next foreground request is submitted.
                    if (msg["status"] != "running" and
                            (msg["status"] != "ready" or (msg["limit"],msg["samples"])==(limit,samples))):
                        break
                need(msg["status"] == "ready" and msg["samples"] == samples and len(msg["rows"]) == 3, msg)
                need(msg["limit"] == limit and 0 < msg["rosters"] <= msg["tested"] <= limit, msg)
                for row in msg["rows"]:
                    for card in row.get("layout", []):
                        need(card.get("template") in owned, "Card art key missing or not owned")
                if mode == "pve":
                    need(all("curve" not in r for r in msg["rows"]), "Chart on a monster report")
                    need(all(r.get("hp") and r["win"] >= 0 for r in msg["rows"]), msg)
                    rows = {r["index"]: r for r in msg["rows"]}
                    need(rows[1]["hp"] == 5760 and rows[1]["preset_hp"] == 2550, "Thug aura mismatch")
                    need("银级估算" in rows[2]["estimate"], "Missing tier correction for Grandfather Klok")
                    need(rows[3]["wins"] >= 0 and rows[3]["samples"] == samples, "Fairy Circle missing")
                    print("Thug HP", rows[1]["hp"], "Klok", rows[2]["estimate"], "Fairy Circle",
                          rows[3]["wins"], "/", samples, flush=True)
                else:
                    need(any(r["recommended"] and r["board"] for r in msg["rows"]) and
                         all(r["win"] < 0 and r["damage"] >= 0 for r in msg["rows"]), msg)
                    need(0 <= msg["boardStart"] <= msg["boardEnd"] <= 9, "Missing board bounds")
                    for row in msg["rows"]:
                        if row["board"]:
                            need(row.get("layout") and all(c["short"] and 1 <= c["width"] <= 3
                                 for c in row["layout"]), "Missing layout in installed plugin")
                    curves = [r["curve"] for r in msg["rows"]]
                    need(all(len(c) == 121 and c == sorted(c) and c[-1] > 0 for c in curves), "Incomplete chart")
                    targets = [3000, msg["basisHp"], 3000, 3250, 5000, msg["basisHp"]]
                    for ticket, hp in enumerate(targets,1):
                        proc.stdin.write(f"refresh {info['key']} {hp} {ticket}\n")
                    proc.stdin.flush()
                    for ticket, hp in enumerate(targets,1):
                        cached = result.get(timeout=5)
                        need(cached["status"] == "ready" and cached["targetHp"] == hp and cached["targetRequest"] == ticket
                             and cached["basisHp"] == msg["basisHp"] and cached["samples"] == samples
                             and all(cached[k] == msg[k] for k in ("limit", "rosters", "tested"))
                             and [r["curve"] for r in cached["rows"]] == curves, "Threshold reran the fight")
                    need(cached["rows"] == msg["rows"], "Lost original score or selected boards")
                print(f"{mode}, {samples} trials, {len(msg['rows'])} rows, {time.monotonic()-start:.2f}s", flush=True)
            # Exercise the real pipe with a tagged report, after the legacy
            # refinement already reached 64 samples.
            row = next(r for r in msg["rows"] if r.get("review"))
            tag = msg["reportId"]
            write()
            proc.stdin.write(f"refresh {info['key']} review={tag}:{row['index']}\n")
            proc.stdin.flush()
            while True:
                msg = result.get(timeout=100)
                if msg["status"] != "running" and (msg["status"]!="ready" or msg["reportId"]>tag):
                    break
            need(msg["status"] == "ready" and msg["reportId"] > tag, "Blocked review")
            selected = next(r for r in msg["rows"] if r["index"] == msg["focus"])
            if row["review"] == "verify":
                need(selected["layout"] == row["layout"] and selected["audit"]["samples"] == 256,
                     "Verification changed the selected layout")
            else:
                need(selected["searched"], "Expected a search for an undefeated candidate")
            # A sale on this page marks the report stale without starting a new simulation.
            data["cards"].pop()
            data["seq"] += 1
            write()
            stale = result.get(timeout=8)
            need(stale.get("stale") and stale["rows"] == msg["rows"] and stale["status"] == "ready", stale)
            proc.stdin.write("stop\n")
            proc.stdin.flush()
            need(proc.wait(10) == 0, "Unexpected exit code")
        finally:
            if proc.poll() is None:
                proc.kill()
            thread.join(timeout=3)


def run(client, package, tmp, previous=None):
    game, release = tmp / ("g" if previous else "测试 The Bazaar"), tmp / "解压 Release"
    game.mkdir()
    (game / "TheBazaar.exe").touch()
    bep = game / "BepInEx"
    plugins = bep / "plugins"
    plugins.mkdir(parents=True)
    src = client / "BepInEx"
    shutil.copytree(src/"core", bep/"core")
    streaming = Path("TheBazaar_Data/StreamingAssets")
    (game / streaming / "translations").mkdir(parents=True)
    for name in ("GameData.db.zip", "translations/zh-CN.bytes"):
        shutil.copyfile(client / streaming / name, game / streaming / name)
    shutil.copytree(client/"TheBazaar_Data/Managed", game/"TheBazaar_Data/Managed")
    with zipfile.ZipFile(package) as z:
        need(all(not p.startswith(("/", "\\")) and not set(p.split("/")) & {"..", "."}
                 and ":" not in p and "\\" not in p for p in z.namelist()), "Unexpected ZIP paths")
        z.extractall(release)

    def setup(action, ok=True, folder=release):
        exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        rc = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                             folder/"setup.ps1", "-Game", game, "-Action", action, "-NonInteractive"],
                            timeout=240, cwd=folder).returncode
        need((rc == 0) == ok, f"Unexpected {action} result {rc}")

    target = plugins / "BazaarCoach.dll"
    setup("Install", ok=False)  # missing hard dependency
    need(not target.exists(), "Installed without BPP")
    bpp = plugins / "BazaarPlusPlus.dll"
    shutil.copyfile(next((src/"plugins").rglob(bpp.name)), bpp)
    original = digest(bpp)
    if previous:
        old = tmp / "old"
        with zipfile.ZipFile(previous) as z:
            need(all(not p.startswith(("/", "\\")) and not set(p.split("/")) & {"..", "."}
                     and ":" not in p and "\\" not in p for p in z.namelist()), "Unexpected prior ZIP paths")
            z.extractall(old)
        setup("Install", folder=old)
        setup("Check", folder=old)
        old_hash = digest(target)
        old_version = (bep/"BazaarCoach/VERSION").read_bytes()
    # zipfile.extractall writes the current time. Reproduce a Windows
    # extractor that preserves the same timestamp across releases instead.
    packaged = release / "payload/BepInEx/plugins/BazaarCoach.dll"
    old_stamp = int(time.time()) - 86400
    os.utime(packaged, (old_stamp, old_stamp))
    archive_time = packaged.stat().st_mtime_ns
    started = time.time()
    setup("Install")
    need(started - 2 <= target.stat().st_mtime <= time.time() + 2,
         "Installed DLL kept the archive timestamp used by BepInEx's metadata cache")
    need(packaged.stat().st_mtime_ns == archive_time and digest(target) == digest(packaged),
         "Installer changed the source DLL or installed different bytes")
    setup("Check")
    if previous:
        backups=list((bep/"BazaarCoach-backups").glob("*/BazaarCoach.dll"))
        need(len(backups)==1 and digest(backups[0])==old_hash and
             (backups[0].parent/"BazaarCoach/VERSION").read_bytes()==old_version,
             "Previous version not backed up")
        need((bep/"BazaarCoach/VERSION").read_bytes()==(release/"VERSION").read_bytes()
             and digest(target)!=old_hash and digest(bpp)==original, "Incorrect in-place upgrade")
        print("PASS: previous build upgraded, backup matched, BPP preserved")
    repo = (bep/"BazaarCoach/engine/cnb_repo.txt").read_text("utf-8-sig").strip()
    need(repo == (Path(__file__).resolve().parents[1]/"src/engine/cnb_repo.txt").read_text("utf-8-sig").strip(),
         "Packaged update mirror does not match the build")
    for mode in ("pve", "formation"):
        simulate(game, tmp, mode)
    setup("Uninstall")
    need(not target.exists() and not (bep/"BazaarCoach").exists() and digest(bpp) == original, "Uninstall failed")
    print("PASS: separate client, both modes, offline install, BPP preserved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--upgrade-from", type=Path)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bc-",dir=args.scratch) as temp:
        run(args.game.resolve(), args.zip.resolve(), Path(temp).resolve(),args.upgrade_from)
