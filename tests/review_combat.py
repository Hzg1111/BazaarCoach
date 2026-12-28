"""Synthetic day-three acceptance boards. Run with the release and client databases.
python -B tests/review_combat.py --game <steam game> [--app <extracted BepInEx/BazaarCoach>]
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time


def run(game, app):
    sys.path.insert(0, str(app / "engine"))
    import battle_engine as be
    import card_stats
    import pve_bridge
    import placements
    import simulation
    from release_smoke import need

    card_stats._DATA = game / "TheBazaar_Data"
    card_stats._ARCHIVE = card_stats._DATA / "StreamingAssets/GameData.db.zip"
    be.MANAGED = card_stats._DATA / "Managed"
    db = card_stats._database()
    index = {(kind, name): uid for uid, kind, name, size in db.execute(
        "SELECT Id,json_extract(Data,'$.Type'),json_extract(Data,'$.InternalName'),"
        "json_extract(Data,'$.Size') FROM cards")
        if name != "Aila's Package" or size == "Medium"}

    def fixture(formation):
        cards, offers = [], []
        # The deterministic sampler sorts inventory keys. Preserve the relative
        # order within each fixture without retaining any real instance IDs.
        order = ([0, 2, 9, 11, 3, 12, 4, 8, 10, 13, 5, 6, 1, 7] if formation else
                 [15, 17, 16, 5, 14, 0, 2, 12, 3, 10, 6, 11, 1, 4, 7, 8, 13, 9])
        def add(name, grade="Bronze", slot=None, stash=False, kind="Item", **stats):
            uid = index[kind, name]
            data = card_stats._record(uid)
            key = f"test{order.index(len(cards)):02}"
            offered = kind.endswith("Encounter")
            if offered:
                offers.append(key)
            card = dict(id=key, name=name, template=uid, type=kind, tier=grade,
                        owner=None if offered else "player", size=data.get("Size") or "Medium",
                        tags=data.get("Tags") or [], attributes=stats,
                        socket="" if slot is None else f"Socket_{slot}",
                        section="" if slot is None else "Stash" if stash else "Hand")
            cards.append(card)
            return key
        hp = 750 if formation else 550
        if formation:
            bronze = add("Piranha", slot=2, CooldownMax=7000, DamageAmount=15, CritChance=4)
            add("Second Wind", "Silver", kind="Skill", HealAmount=150)
            add("Aila's Package", "Silver", 6, True)
            add("Double Barrel", "Silver", 0, DamageAmount=70, AmmoMax=2, Ammo=0, CritChance=4)
            add("Shovel", "Silver", 0, True, DamageAmount=100)
            add("Happy Camper", "Silver", kind="Skill")
            add("The Best Defense", "Silver", kind="Skill")
            add("Keen Eye", kind="Skill")
            add("Lockbox", "Silver", 8, True, SellPrice=8)
            silver = add("Piranha", "Silver", 3, CooldownMax=6000, DamageAmount=15, CritChance=14)
            add("Katana", "Silver", 6, DamageAmount=30, CritChance=4)
            add("Cutlass", slot=4, DamageAmount=10, CritChance=14)
            add("Bayonet", slot=8, DamageAmount=15)
            add("Colt", kind="EventEncounter")
        else:
            silver = add("Piranha", "Silver", 1, CooldownMax=6000, DamageAmount=15, CritChance=4)
            add("Katana", slot=6, DamageAmount=15, CritChance=4)
            add("Cutlass", slot=4, DamageAmount=10, CritChance=4)
            add("Bayonet", slot=8, DamageAmount=15)
            add("Ambergris", slot=0, stash=True)
            bronze = add("Piranha", slot=2, stash=True, CooldownMax=7000, DamageAmount=15)
            add("Super Syrup", slot=2)
            add("Happy Camper", "Silver", kind="Skill")
            add("The Best Defense", "Silver", kind="Skill")
            add("Keen Eye", kind="Skill")
            add("Ramrod", slot=3, stash=True)
            add("Lockbox", "Silver", 8, True, SellPrice=8)
            add("Coral", slot=1, stash=True)
            add("Second Wind", "Silver", kind="Skill", HealAmount=110)
            add("Aila's Package", "Silver", 6, True)
            for name, grade in zip(("Overwhelmed Student", "Product Demonstrator", "Hoverbike Hooligan"),
                                   ("Bronze", "Silver", "Gold")):
                add(name, grade, kind="CombatEncounter")
        return dict(source="coach_snapshot", run=dict(day=3, hour=5 if formation else 2),
                    player=dict(hero="Vanessa", attributes=dict(Level=4 if formation else 3,
                                Gold=1 if formation else 11, Income=5, HealthMax=hp, Health=hp, Prestige=20)),
                    state=dict(name="Choice", selection=offers), cards=cards,
                    seq=1, session="a"*32), bronze, silver

    state, bronze, silver = fixture(True)
    search = placements.generate(state, limit=512)
    candidates = search["layouts"]
    pairs = [(i, j) for i, items in enumerate(candidates) if bronze in dict(items) and silver not in dict(items)
             for j in search.get("peers", {}).get(i, ()) if silver in dict(candidates[j])]
    need(pairs, "Missing same-slot bronze/silver challengers")
    families = simulation._families(state, candidates)
    need(all(families[i] != families[j] for i, j in pairs), "Merged different tiers")
    print("Different Piranha copies in first pass", len(pairs))

    for formation in (True, False):
        state, bronze, silver = fixture(formation)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.json"
            client = pve_bridge.Bridge(path, state["session"])
            def publish():
                state["seq"] += 1
                state["t"] = int(time.time()*1000)
                path.write_text(json.dumps(state), encoding="utf8")
                client.stamp = None
            try:
                publish()
                key = client.poll()["key"]
                def request(arg):
                    publish()
                    pending = client.poll(f"refresh {key} {arg}")
                    need(pending["status"] == "running" and client.task, arg)
                    client.task[1].result(timeout=120)
                    ready = client.poll()
                    need(ready["status"] == "ready" and not ready.get("reviewError"), ready["message"])
                    return ready
                report = request("limit=512")
                client.reviews.seed = 133000001
                def row(n):
                    return next(r for r in report["rows"] if r["index"] == n)
                if formation:
                    layout = dict(client.reviews.plans[3])
                    need(layout.get(silver) == 2 and bronze not in layout,
                         "Expected silver Piranha in socket 2 on the 750 HP fixture")
                    print("Piranha selected", "Silver", row(3)["seconds"], row(3)["gain"])
                else:
                    need(row(3)["hp"] == 650 and row(3)["wins"] < 16 and row(3)["bestWins"] == 16,
                         "Original and proposed wins must differ on the Hooligan fixture")
                    need(row(2)["review"] == "seek", "Missing search action")
                    third = dict(row(3))
                    report = request(f"review={report['reportId']}:2")
                    need(row(2)["searched"] and row(2)["bestWins"] == 64 and row(3) == third,
                         "Seeking a new board must affect only the selected enemy")
                    print("Second enemy", row(2)["bestWins"], "wins. Hooligan original vs proposed",
                          row(3)["wins"], row(3)["bestWins"])
                original = client.reviews.plans[3]
                for expected in (256, 512):
                    report = request(f"review={report['reportId']}:3")
                    a = row(3)["audit"]
                    need(client.reviews.plans[3] == original and a["samples"] == expected
                         and a["wins"] + a["draws"] + a["losses"] == expected,
                         "Trial counts or board identity changed")
                state["player"]["attributes"]["Gold"] += 1
                publish()
                changed = client.poll(f"refresh {key} review={report['reportId']}:3")
                need(changed["stale"] and not client.task, "Stale score verified against a different board")
                print("PASS", report["mode"], "locked trials", a)
            finally:
                client.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", required=True, type=Path)
    ap.add_argument("--app", type=Path)
    args = ap.parse_args()
    run(args.game.resolve(), (args.app or args.game/"BepInEx/BazaarCoach").resolve())
