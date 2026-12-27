"""Check shop calibration and paired target-HP trials against live card templates."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def check(game, app, worker=None):
    source = Path(__file__).resolve().parents[1] / "src/engine" if worker else app / "engine"
    sys.path.insert(0, str(source))
    import battle_engine as engine
    import card_stats as cs

    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    if worker:
        engine.PWSH = app / "runtime/pwsh/pwsh.exe"
        engine.HOME, engine.WORKER = worker.parent, worker
    engine.dependencies()
    db = cs._database()

    @lru_cache(maxsize=None)
    def template(name):
        row = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
              AND json_extract(CAST(Data AS TEXT),'$.Type')='Item'""", (name,)).fetchone()
        require(row, f"Missing item: {name}")
        return cs._record(row[0])

    def item(name, slot=0, stash=False, **stats):
        data = template(name)
        return dict(id=name, name=name, owner="player", type="Item", template=data["Id"],
                    tier=data["StartingTier"], section="Stash" if stash else "Hand",
                    socket=f"Socket_{slot}", tags=data.get("Tags") or [], attributes=stats)

    def measure(cards, basis, extra):
        final = {c["id"]: int(c["socket"].split("_")[-1]) for c in cards}
        original = {c["id"]: final[c["id"]] for c in cards if c["section"] == "Hand"}
        state = dict(run=dict(day=9, hour=3), state=dict(selection=[]), cards=cards,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=3540, Level=10)))
        warnings = []
        packet = engine.request(state, [original, final], [], warnings)
        engine.add_training_target(packet, dict(level=10, hp=basis))
        batch = dict(samples=16, seed=12, pairs=[[1, 0]], benchmark=True)
        with engine.worker(packet, warnings) as send:
            base = send(dict(batch, timeline=True))[0]
            alt = send(dict(batch, targetHp=extra))[0]
            require(send(dict(batch, timeline=True))[0] == base, "Changed basis HP or random seeds")
        require(not warnings, warnings)
        for hp, row in ((basis, base), (extra, alt)):
            require(row["opening_hp"] == hp and not row["errors"] and not row["unsupported"], row)
        return base, alt

    try:
        for name, hit, kill in (("Scythe", 1180, 21000), ("Anchor", 1062, None),
                                ("Banannimaw", 1180, 24000)):
            hand = measure([item(name, DamageAmount=0)], 3540, 7080)
            stash = measure([item(name, stash=True, DamageAmount=0)], 3540, 7080)
            require(hand == stash, f"{name} kept a temporary bonus after moving")
            base, alt = hand
            require(all(t[1] == hit for t in base["timelines"]), (name, base))
            require(base["killMs"] == alt["killMs"] == kill, (name, hand))
            require(alt["hits"] == [2 * x for x in base["hits"]], (name, hand))
            if kill is not None:
                require(alt["outcomes"] == base["outcomes"] == "W" * 16, (name, hand))

        # A real additive buff survives the swap, separately from the percentage.
        buffed = measure([item("Scythe", DamageAmount=17)], 3540, 7080)
        require(buffed == measure([item("Scythe", stash=True, DamageAmount=17)], 3540, 7080),
                "Permanent damage changed between the hand and the stash")
        require(buffed[0]["timelines"][0][1] == 1197 and buffed[1]["hits"][0] == 3 * 2377, buffed)

        # The damage ledger reaches only 360. The full fight knows the potion
        # reduced maximum HP and distinguishes the two sides of this breakpoint.
        small, larger = measure([item("Langxian", DamageAmount=120), item("Shrinking Potion", 2)], 400, 401)
        require(small["hits"] == [360] * 16 and small["times"] == [24000] * 16
                and small["outcomes"] == "W" * 16 and "W" not in larger["outcomes"], (small, larger))

        # An HP override must be identical to a fresh, independent batch,
        # including crit rolls in the same order on both worker lanes.
        random = [item("Scythe", DamageAmount=0, CritChance=50)]
        _, override = measure(random, 3540, 7080)
        fresh, _ = measure(random, 7080, 3540)
        del fresh["timelines"]
        require(override == fresh and len(set(fresh["times"])) > 1, (override, fresh))
        print("Passed shop calibration, permanent gains, enemy scaling, max-HP reduction and paired target trials")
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
