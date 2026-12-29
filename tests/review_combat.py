"""Synthetic day-three acceptance boards. Run with the release and client databases.
python -B tests/review_combat.py --game <steam game> [--app <extracted BepInEx/BazaarCoach>]
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch


def check_same_slot(state, bronze, silver, deployed, candidates):
    """Check the original same-slot contract independently of the full-roster winner."""
    import battle_engine as be
    import health_effects
    import lineup_compare
    import opponents
    import placements
    import pve_bridge
    import simulation
    from release_smoke import need

    ids = {c["name"]: c["id"] for c in state["cards"] if c["type"]=="Item"}
    def anchored(fish):
        return [[ids["Double Barrel"],0],[fish,2],[ids["Cutlass"],3],
                [ids["Bayonet"],5],[ids["Katana"],6],[ids["Shovel"],8]]
    high, low = anchored(silver), anchored(bronze)
    enemies = opponents.choose(state,limit=3)["enemies"]
    found = placements.generate(state, limit=512, enemies=enemies)
    need(all(b in found["layouts"] and b in candidates for b in (high,low)),
         "Missing same-slot layout on the real 512 search path")
    a, b = (found["layouts"].index(l) for l in (high,low))
    need(a in found["peers"][b] and b in found["peers"][a],"Missing bidirectional peer comparison")
    info = pve_bridge._formation_info(dict(pve_bridge._idle(),day=3))
    need(info["targetHp"]==750,"Check the day-three training target")
    for one,two in ((high,low),(low,high)):
        # Restrict only the candidate list. Both orders must select silver
        # using the actual worker, reference battles and HUD recommendation.
        trial = dict(found,layouts=[found["layouts"][0],one,two],peers={1:[2],2:[1]},total=3)
        with patch.object(placements,"generate",return_value=trial):
            report = simulation.simulate(state,limit=512,probe_seed=75613,formation_review=True,
                                         target_hp=750,timeline=True,retain_packet=True)
        chosen = pve_bridge._formation_summary(info,report)["rows"][2]
        need(chosen["recommended"] and report["_boards"][chosen["_layoutId"]]==high,
             "Expected silver Piranha at 2 and bronze in stash in the controlled choice")
    if dict(deployed)==dict(high):
        return
    # An alternative must be a demonstrable improvement over that exact
    # baseline. Do not accept a different board on the initial 16 wins alone.
    notes = []
    layouts = [found["layouts"][0],high,low,sorted(deployed,key=lambda p:p[1])]
    packet = be.request(state,layouts,enemies,notes)
    import hero_hp
    be.add_training_target(packet,hero_hp.estimate(3))
    target = len(enemies)
    count,seed = 512,714007789
    with be.worker(packet,notes,timeout=120) as execute:
        trials = execute(dict(pairs=[[i,target]for i in range(4)],samples=count,seed=seed,
                              benchmark=True,timeline=True,previewHp=1500))
        lineup_compare._profiles(trials,750,count,dependent=health_effects.dependent_layouts(packet),
                                 run=execute,seed=seed)
        refs = execute(dict(pairs=[[i,j] for i in range(4) for j in range(target)],samples=count,seed=seed))
    need(not notes and target==3 and len(refs)==4*target and all(map(lineup_compare.valid,trials+refs)),
         "Incomplete independent comparison for the Piranha fixture")
    wins=[[r["outcomes"].count("W") for r in refs if r["layout"]==i] for i in range(4)]
    need(all(t["outcomes"]=="W"*count and "profile_ms" in t for t in trials), "Not all 750 HP trials won")
    need(trials[1]["profile_ms"]<trials[2]["profile_ms"] and sum(wins[1])>=sum(wins[2]),
         "Silver lost the same-slot comparison on independent seeds")
    need(all(x>=y for x,y in zip(wins[3],wins[1],strict=True)) and
         lineup_compare.reliable_gain(trials[1],trials[3],4),
         "Free-roster choice failed to improve upon the silver baseline")
    print("Independent 512-seed comparison, five levels (ms) and reference wins",
          [(round(t["profile_ms"],2),w) for t,w in zip(trials,wins,strict=True)])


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

    failures = []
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
                    check_same_slot(state,bronze,silver,client.reviews.plans[3],client.cached["_boards"])
                    print("PASS same-slot silver and full formation",row(3)["seconds"],row(3)["gain"])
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
            except AssertionError as exc:
                # A formation regression must not suppress the independent PvE checks.
                failures.append(("formation" if formation else "pve") + " " + str(exc))
                print("FAIL", failures[-1], flush=True)
            finally:
                client.close()
    need(not failures, " | ".join(failures))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", required=True, type=Path)
    ap.add_argument("--app", type=Path)
    args = ap.parse_args()
    run(args.game.resolve(), (args.app or args.game/"BepInEx/BazaarCoach").resolve())
