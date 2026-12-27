"""Separate a performed freeze from a gain of Freeze using real card templates."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys

import timing_combat


def check(game, app, worker):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/engine"))
    import battle_engine as engine
    import card_stats

    card_stats._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.PWSH = app / "runtime/pwsh/pwsh.exe"
    engine.HOME, engine.WORKER = worker.parent, worker
    engine.dependencies()
    db = card_stats._database()

    @lru_cache(maxsize=None)
    def template(name):
        key, = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
              AND json_extract(CAST(Data AS TEXT),'$.Type') IN ('Item','Skill')""", (name,)).fetchone()
        return card_stats._record(key)

    def packet(allies, enemies, limit=4050, duration=1000):
        templates = {}

        def side(entries):
            cards, slot = [], 0
            for i, entry in enumerate(entries):
                label, attrs = entry if isinstance(entry, tuple) else (entry, {})
                enchant, _, name = label.rpartition(":")
                data = template(name)
                templates[data["Id"]] = data
                tier = "Gold" if name == "Ice Pick" else data["StartingTier"]
                cards.append(dict(id=str(i), template=data["Id"], slot=slot, type=data["Type"],
                                  tier=tier, enchant=enchant or None, overrides=attrs))
                if data["Type"] == "Item":
                    slot += {"Small": 1, "Medium": 2, "Large": 3}[data["Size"]]
            if slot > 10:
                raise AssertionError("Board exceeds 10 slots")
            return dict(hp=10000, hero="Vanessa", cards=cards)

        wisp = ("Snow Wisp", dict(CooldownMax=3000, FreezeTargets=2, FreezeAmount=duration))
        player = side([wisp, *allies])
        layout = {c["id"]: c["slot"] for c in player["cards"] if c["type"] == "Item"}
        return dict(day=7, hour=3, mode=engine.game_mode(), templates=templates, player=player,
                    layouts=[layout], enemies=[side(enemies)], limit=limit)

    def expect(row, name, detail, wanted):
        actual = [(e["Ms"], e["Amount"]) for e in row["edges"]
                  if e["Source"]["Name"] == name and e["Detail"] == detail]
        if actual != wanted:
            raise AssertionError((name, detail, wanted, actual))

    # Wisp acts first. The pick's own freeze comes after its first damage.
    listeners = ["Ice Pick", "Igloo", ("Cryosleeve", dict(CooldownMax=12000))]
    immune = ("Katana", dict(PercentFreezeReduction=100))
    half = ("Katana", dict(PercentFreezeReduction=50))
    cases = [([immune], 1000, 55, []), ([half], 1000, 55, [500]),
             ([immune, half], 1000, 85, [500]), ([immune, immune], 1000, 85, []),
             ([], 1000, 25, []), (["Katana"], 0, 25, [])]
    packets = [packet(listeners, targets, duration=amount) for targets, amount, _, _ in cases]
    packets.extend([
        packet(["GRN-W4SP", "Ice Pick", ("Blank Slate", dict(Quest_5=9)),
                "Fiery:Lightning Rod", "Snowstorm"], [immune], limit=3600),
        packet(["Ice Pick", "GRN-W4SP"], [immune], limit=3600),
        packet([], [("Icebreaker", dict(CooldownMax=2000, ChargeAmount=0)),
                    ("Katana", dict(CooldownMax=4000))], limit=5500),
    ])
    # All four templates that watch Freeze gains, including a matching enchant.
    gains = {"Fiery:Cryosleeve": 2, "Icebreaker": 2, "Security Blanket": 1, "Whistling Glaive": 1}
    gain_cases = [(name, reduction) for name in gains for reduction in (0, 100)]
    for name, reduction in gain_cases:
        target = (name, dict(CooldownMax=12000, PercentFreezeReduction=reduction))
        packets.append(packet([], [target], limit=3500))
    # Both sides act at 2s. The opponent goes first. A charge that lands
    # later in this same frame must not fire through a new freeze.
    for reduction in (0, 100):
        blade = ("Katana", dict(Flying=1, CooldownMax=8000, PercentFreezeReduction=reduction))
        drone = ("Delivery Drone", dict(CooldownMax=2000, ChargeAmount=10000))
        frost = ("Snow Wisp", dict(CooldownMax=2000, FreezeTargets=3, FreezeAmount=1000))
        packets.append(packet([blade, drone], [frost], limit=2900))
    rows = timing_combat.run(engine, packets)
    for row, (targets, duration, damage, applied) in zip(rows, cases):
        expect(row, "Ice Pick", "damage", [(4000, damage)])
        expect(row, "Snow Wisp", "Freeze", [(3000, ms) for ms in applied])
        expect(row, "Cryosleeve", "shield", [(3050, 50)] if applied else [])
        count = len(targets) if duration else 0
        expect(row, "Igloo", "shield", [(3050 + i * 250, 50) for i in range(count)])

    adjacent, separated, cleanse, *status_rows, frozen_charge, immune_charge = rows[len(cases):]
    expect(adjacent, "GRN-W4SP", "cooldown-progress", [(3050, 1000)])
    expect(separated, "GRN-W4SP", "cooldown-progress", [])
    expect(adjacent, "Blank Slate", "Quest_5", [(3000, 1)])
    expect(adjacent, "Lightning Rod", "damage", [(3050, 25)])
    expect(adjacent, "Lightning Rod", "Burn", [(3050, 3)])
    expect(adjacent, "Snowstorm", "DamageAmount", [(3050, 10)])

    # Icebreaker clears an empty board at 2 s. The next freeze must still
    # pause Katana for a full second. Icebreaker clears only its own remainder.
    expect(cleanse, "Icebreaker", "Freeze", [(3050, -950)])
    expect(cleanse, "Katana", "damage", [(5000, 15)])
    for row, time in ((frozen_charge, 2600), (immune_charge, 2050)):
        expect(row, "Delivery Drone", "cooldown-progress", [(2000, 5950)])
        expect(row, "Katana", "damage", [(time, 15)])
    for row, (name, reduction) in zip(status_rows, gain_cases):
        heard = [e["Target"]["Name"] for e in row["edges"] if e["Detail"] == "TTriggerOnCardAttributeChanged"]
        expected = [] if reduction else [name.rpartition(":")[2]] * gains[name]
        if heard != expected:
            raise AssertionError((name, reduction, expected, heard))
    print("Passed freeze immunity, mixed targets, skill, enchantment, quest, adjacency and cleanse")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    game = args.game.resolve()
    app = args.app.resolve() if args.app else game / "BepInEx/BazaarCoach"
    check(game, app, args.worker.resolve() if args.worker else app / "engine/battle/CoachBattle.dll")
