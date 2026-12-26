"""Exercise the real client templates, independently of the current player's run."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def check(game, app, worker=None):
    # Release tests use the installed modules. A local worker override pairs the
    # freshly compiled DLL with the repository's own engine during development.
    source = Path(__file__).resolve().parents[1] / "src/engine" if worker else app / "engine"
    sys.path.insert(0, str(source))
    import battle_engine as engine
    import card_stats as cs
    import opponents
    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    if worker:
        engine.PWSH = app / "runtime/pwsh/pwsh.exe"
        engine.HOME = worker.parent
        engine.WORKER = worker
    engine.dependencies()
    db = cs._database()

    def template(name, kind="Item"):
        key, = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.Type')=?
              AND json_extract(CAST(Data AS TEXT),'$.InternalName')=?""", (kind, name)).fetchone()
        return key

    enemy = opponents._monster(template("Fairy Circle", "CombatEncounter"), 1, [])
    require(not enemy["unknown"], "Missing Fairy Circle")
    dummy = dict(enemy, cards=[])
    statue = template("Fairy Statue")
    potion = template("Potion Potion")
    regen = template("Regeneration Potion")

    def request(name, foe, *, enchant=None, damage=None, tier="Bronze"):
        card = dict(id="p", type="Item", template=template(name), name=name,
                    section="Hand", socket="Socket_4", owner="player", tier=tier,
                    enchant=enchant, attributes={} if damage is None else {"DamageAmount": damage})
        state = dict(run=dict(day=10, hour=3), state=dict(selection=[]), cards=[card],
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=800, Level=8)))
        return engine.request(state, [[("p", 4)]], [foe], [])

    def run(packet, *, unsupported=None, benchmark=False):
        with engine.worker(packet, []) as send:
            job = dict(pairs=[[0, 0]], seed=42, samples=16, benchmark=benchmark)
            row, = send(job)
            require(row == send(job)[0], "Identical seeds must replay identically")
        require(not row["errors"], row)
        if unsupported:
            require(unsupported in row["unsupported"], row)
        else:
            require(not row["unsupported"], row)
        return row

    try:
        # The statue rewards its owner after winning. Removing only that reward
        # must not change combat, including time, HP and the damage ledger.
        for damage, outcome in ((None, "L"), (9999, "W")):
            packet = request("Rifle", enemy, damage=damage)
            original = run(packet)
            check_statue = deepcopy(packet)
            data = check_statue["templates"][statue]
            reward_ids = [key for key, ability in data["Abilities"].items()
                          if ability["Trigger"]["$type"] == "TTriggerOnFightEnded"
                          and ability["Action"]["$type"] == "TActionCardTransform"]
            require(reward_ids, "Fairy Statue's trigger changed, review the combat boundary")
            for key in reward_ids:
                del data["Abilities"][key]
            for tier in data["Tiers"].values():
                if tier.get("AbilityIds"):
                    tier["AbilityIds"] = [k for k in tier["AbilityIds"] if k not in reward_ids]
            require(original == run(check_statue), "Post-fight reward changed combat")
            require(original["outcomes"] == outcome * 16, original)
        print("Fairy Circle passed both outcomes and reward-only ablation")

        # A regeneration potion cannot damage a passive target on its own.
        # Limit the roll to this legal replacement and a single legal enchantment
        # to prove it is applied by the C# simulation, not just present in JSON.
        def isolate(enchant):
            packet = request("Potion Potion", dummy, enchant=enchant)
            for spec in packet["transforms"]:
                if spec["host"] != potion:
                    continue
                require(regen in spec["ids"], "Regeneration Potion missing from pool")
                spec["ids"] = [regen]
                if "enchantments" in spec:
                    require("Fiery" in spec["enchantments"], "Fiery not eligible")
                    spec["enchantments"] = ["Fiery"]
            return packet

        unenchanted = isolate(None)
        fiery = run(unenchanted)
        inherited = run(isolate("Fiery"))
        ice = run(isolate("Icy"))
        require(fiery["offense"] > 0 and inherited["offense"] > 0 and ice["offense"] == 0,
                (fiery, inherited, ice))
        # A Tiny source owns a single socket, so it cannot produce two potions.
        for enchant in (None, "Fiery"):
            tiny = isolate(enchant)
            tiny["player"]["cards"][0]["observed"]["Tiny"] = 1
            small = run(tiny)
            require(0 < small["defense"] < fiery["defense"] and small["offense"] > 0, small)
        # Break a true in-fight transform. Its unsupported marker must survive.
        unenchanted.pop("transforms")
        run(unenchanted, unsupported="TActionCardTransform")
        print("Potion Potion passed random and inherited effects, plus unsupported action detection")

        # Hacksaw can pull Quicksilver into combat. Guarantee exactly one legal
        # source here instead of depending on a particular roll in the 512-item pool.
        def mirror_damage(name=None, donor="Shuriken", *, tiny=False, malformed=False, enchant=None):
            key = template(donor)
            item = cs._record(key)
            slot = {"Small": 2, "Medium": 3}[item["Size"]]
            layout = {"source": 1}
            hand = [dict(id="source", type="Item", name=donor, template=key,
                         tier=item["StartingTier"], owner="player", section="Hand", socket="Socket_1")]
            if name:
                mirror = template(name)
                layout["mirror"] = slot
                hand.append(dict(id="mirror", type="Item", name=name, template=mirror,
                                 tier=cs._record(mirror)["StartingTier"], owner="player", section="Hand",
                                 socket=f"Socket_{slot}", enchant=enchant, attributes={"Tiny": int(tiny)}))
            state = dict(run=dict(day=9, hour=3), state=dict(selection=[]), cards=hand,
                         player=dict(hero="Vanessa", attributes=dict(HealthMax=2000, Level=9)))
            packet = engine.request(state, [layout], [dict(dummy, hp=100000)], [])
            if malformed:
                ability = packet["templates"][mirror]["Abilities"]["0"]
                ability["Action"]["SpawnContext"]["Limit"]["Value"] = 8
            missing = "TActionCardMirrorTransform" if malformed else None
            return run(packet, benchmark=True, unsupported=missing)["offense"]

        basic = mirror_damage()
        require(basic > 0 and mirror_damage("Quicksilver") == basic * 2, "Quicksilver did not copy")
        require(mirror_damage("Quicksilver", enchant="Fiery") > basic * 2, "Mirror enchantment lost")
        require(mirror_damage("Quicksilver", malformed=True) == basic, "Invalid query executed")
        require(mirror_damage("3D Printer") == basic * 4, "Incorrect print count")
        require(mirror_damage("3D Printer", tiny=True) == basic * 3, "Incorrect Tiny print count")
        rifle = mirror_damage(donor="Rifle")
        require(mirror_damage("Quicksilver", "Rifle") == rifle, "Copied an ineligible Medium source")
        for name in ("Green Screen", "Mirror"):
            require(mirror_damage(name, "Rifle") == rifle * 2, name + " did not copy its neighbour")
        print("Mirroring passed size, position, copy count, enchantment and unsupported query checks")

        def grab(donor, count=1, *, tiny=False, double=False, benchmark=True):
            key = template(donor)
            victims = [dict(id=f"e{i}", type="Item", template=key, tier=cs._record(key)["StartingTier"],
                            slot=2 * i, enchant=None, overrides={}, gains={}) for i in range(count)]
            packet = request("Grabinator", dict(dummy, cards=victims, hp=100000), tier="Gold")
            card = packet["player"]["cards"][0]
            packet["player"]["hp"] = 2000 if benchmark else 200
            if tiny:
                card["observed"]["Tiny"] = 1
                card["slot"] = packet["layouts"][0]["p"] = 9  # One socket left.
            if double:
                card["observed"]["Multicast"] = 2
            return run(packet, benchmark=benchmark)

        # A single cast copies the first victim even if other victims remain.
        first = grab("Katana")["offense"]
        require(first > 0 and first == grab("Katana", 2)["offense"], "Grabinator copied too late")
        require(grab("Shuriken", tiny=True)["offense"] == basic, "Tiny Grabinator lost its copy")
        require(grab("Katana", tiny=True)["offense"] == grab("Shuriken")["offense"] == 0,
                "Grabinator copied an item of the wrong size")
        # At 200 HP one surviving Katana kills us before the storm. Two casts
        # can destroy both, then transform on the second destruction.
        one = grab("Katana", 2, benchmark=False)
        both = grab("Katana", 2, double=True, benchmark=False)
        require(one["storm"] == 0 < both["storm"] and both["offense"] > one["offense"] > 0, (one, both))
        print("Grabinator passed single, multiple, Tiny and mismatched-size targets")
    finally:
        engine.close_idle_worker()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path, help="Extracted BepInEx/BazaarCoach directory")
    parser.add_argument("--worker", type=Path, help="Use local engine source and this CoachBattle.dll")
    args = parser.parse_args()
    game = args.game.resolve()
    check(game, args.app.resolve() if args.app else game / "BepInEx/BazaarCoach",
          args.worker.resolve() if args.worker else None)
