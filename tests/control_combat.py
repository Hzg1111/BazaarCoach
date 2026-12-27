"""Offline control and training-target regression tests using client templates."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys


def check(game, app, worker=None):
    source = Path(__file__).resolve().parents[1] / "src/engine" if worker else app / "engine"
    sys.path.insert(0, str(source))
    import battle_engine as engine
    import card_stats as cs
    import hero_hp

    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    if worker:
        engine.PWSH = app / "runtime/pwsh/pwsh.exe"
        engine.HOME = worker.parent
        engine.WORKER = worker
    engine.dependencies()
    db = cs._database()

    @lru_cache(maxsize=None)
    def template(name):
        row = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
              AND json_extract(CAST(Data AS TEXT),'$.Type') IN ('Item','Skill')""", (name,)).fetchone()
        if not row:
            raise ValueError("Missing card: " + name)
        return cs._record(row[0])

    widths = {"Small": 1, "Medium": 2, "Large": 3}

    def expect(*mine, field="offense", day=4, long_slow=False, **expected):
        hand, layout = [], {}
        slot = 0
        for i, label in enumerate(mine):
            enchant, _, name = label.rpartition(":")
            t = template(name)
            card = dict(id=f"p{i}", name=name, template=t["Id"], tier=t["StartingTier"],
                        type=t["Type"], enchant=enchant or None, tags=t.get("Tags") or [],
                        owner="player", section="Hand", socket=f"Socket_{slot}", attributes={})
            if long_slow and name == "Grappling Hook":
                card["attributes"]["SlowAmount"] = 9000
            hand.append(card)
            if t["Type"] == "Item":
                layout[card["id"]] = slot
                slot += widths[t["Size"]]
        state = dict(run=dict(day=day, hour=1), state=dict(selection=[]), cards=hand,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=9000, Level=day + 1)))
        warnings = []
        enemies = [dict(name="Empty", hp=100000, hero="Common", attrs={}, monster=False, cards=[])]
        packet = engine.request(state, [layout], enemies, warnings)
        # Use the production profile, with enough HP to observe the entire 30s.
        estimate = dict(hero_hp.estimate(day), hp=100000)
        engine.add_training_target(packet, estimate)
        if len(enemies) != 1 or len(packet["enemies"]) != 2:
            raise AssertionError("Training target must be appended without mutating the real enemy list")
        full = packet["enemies"][1]
        items = full["cards"]
        # Check the centered 6/8/10-slot profiles, including the passive slot.
        start = max(0, 3 - day)
        slot = start
        for card in items:
            if card["slot"] != slot:
                raise AssertionError((day, slot, items))
            slot += widths[packet["templates"][card["template"]]["Size"]]
        if slot != 10 - start or len(items) != min(6, day + 3):
            raise AssertionError((day, items))

        # Isolate real training cards without supplying a second target builder.
        weapon, medium, passive = items[:3]
        immune = dict(weapon, overrides=dict(PercentSlowReduction=100, PercentFreezeReduction=100,
                                             DestroyImmunity=1))
        partial = dict(weapon, overrides=dict(PercentSlowReduction=50, PercentFreezeReduction=50))
        cases = dict(empty=enemies[0], full=full)
        for key, cards in dict(single=[weapon], medium=[medium], passive=[passive], pair=[weapon, medium],
                               immune=[immune], partial=[partial], mixed=[immune, medium]).items():
            cases[key] = dict(full, name=key, cards=cards)
        packet["enemies"] = [cases[key] for key in expected]
        with engine.worker(packet, warnings) as send:
            rows = send(dict(pairs=[[0, i] for i in range(len(expected))],
                             samples=4, seed=42, benchmark=True))
        if len(rows) != len(expected):
            raise AssertionError((mine, expected, rows))
        for index, ((key, value), row) in enumerate(zip(expected.items(), rows)):
            if (row["enemy"] != index or row["errors"] or row["unsupported"] or row["hp"] != 9000
                    or row[field] != value or (field == "offense" and row["hits"] != [value] * 4)):
                raise AssertionError((mine, day, key, field, value, row))

    try:
        # Four 20-damage casts, silver Proboscis adds 8 for each successful slow.
        expect("Grappling Hook", "Proboscis", empty=80, passive=80, immune=80,
               single=112, partial=112, mixed=112, pair=144, full=144)
        # Caltrops counts uses. A 9s slow overlaps the next hook and cuts uses
        # from 6 to 4, while all four applications still trigger Proboscis.
        expect("Grappling Hook", "Proboscis", "Caltrops", single=112 + 6)
        expect("Grappling Hook", "Proboscis", "Caltrops", long_slow=True, single=112 + 4)
        # One Friend gives both the hook and the passive weapon +5 damage.
        expect("Grappling Hook", "Proboscis", "Snow Wisp", "Beautiful Friendship",
               empty=4 * 25, full=4 * 25 + 8 * 13)

        # The faster, smaller target is immune. Only the larger one can be slowed.
        expect("Jammer", "Proboscis", pair=56, mixed=0)
        expect("Rope", "Proboscis", pair=56, mixed=56)
        # Heavy Gavel slows friendly Proboscis too, plus each enemy weapon.
        expect("Heavy:Gavel", "Proboscis", empty=324, medium=324, single=348, full=396)
        # Both casts of a multicast weapon carry its enchantment.
        expect("Heavy:Cutlass", "Proboscis", empty=140, immune=140, full=14 * (10 + 8))
        # PerformedFreeze fires even when the target resists the whole duration.
        expect("Icy:Cutlass", "Lightning Rod", empty=140, immune=14 * (10 + 25), full=14 * (10 + 25))
        # Each slow also causes a freeze via Icy Proboscis. Rod sees both.
        expect("Grappling Hook", "Icy:Proboscis", "Lightning Rod",
               empty=80, single=80 + 4 * (8 + 50), full=80 + 8 * (8 + 50))

        # A passive small item can be destroyed but not randomly frozen.
        expect("Harpoon", "Salvage Yard", field="defense",
               single=75, passive=75, medium=0, immune=0, full=150)
        expect("Snow Wisp", "Lightning Rod", passive=0, immune=175, partial=175, single=175)
        # The single target takes one freeze at 4s before Harpoon removes it at 6s.
        expect("Harpoon", "Snow Wisp", "Lightning Rod", single=25, medium=175, full=175)

        # Training items use their cooldowns but do not deal damage. A single
        # 4s target acts seven times, or six with a 1s slow or freeze per use.
        for day, uses in ((1, 16), (2, 23), (3, 28)):
            expect("Caltrops", day=day, empty=0, passive=0, single=7, full=uses)
        expect("Tripwire", "Proboscis", empty=0, passive=0, immune=0,
               single=6 * 8, partial=7 * 8, full=26 * 8)
        expect("Iceberg", "Lightning Rod", empty=0, passive=0, immune=7 * 25,
               single=6 * 25, full=24 * 25)
        print("Training targets, slow/freeze events, immunity, destruction and passive weapons passed")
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
