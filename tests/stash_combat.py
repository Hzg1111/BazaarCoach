"""Exercise stash queries and passive effects with installed client templates."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys

import timing_combat


def check(game, app, worker):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/engine"))
    import battle_engine as engine
    import card_stats as cs

    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.PWSH = app / "runtime/pwsh/pwsh.exe"
    engine.HOME, engine.WORKER = worker.parent, worker
    engine.dependencies()
    db = cs._database()

    @lru_cache(None)
    def template(name):
        key, = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
            AND json_extract(CAST(Data AS TEXT),'$.Type') IN ('Item','Skill')""", (name,)).fetchone()
        return cs._record(key)

    packets = {}

    def case(label, hand, stash, *, observed=None, swap=None, hp=1000, income=None, limit=450):
        cards, layout = [], {}
        for section, entries in (("Hand", hand), ("Stash", stash)):
            slot = 0
            for i, spec in enumerate(entries):
                name, tier = spec if isinstance(spec, tuple) else (spec, None)
                data = template(name)
                key = section[0] + str(i)
                cards.append(dict(id=key, name=name, owner="player", type=data["Type"],
                                  template=data["Id"], tier=tier or data["StartingTier"],
                                  section=section, socket=f"Socket_{slot}", tags=data["Tags"],
                                  attributes=(observed or {}).get(key, {})))
                if data["Type"] == "Item":
                    if section == "Hand":
                        layout[key] = slot
                    slot += {"Small": 1, "Medium": 2, "Large": 3}[data["Size"]]
            if slot > 10:
                raise AssertionError((label, slot))
        attrs = dict(HealthMax=hp, Gold=15, Level=8)
        if income is not None:
            attrs["Income"] = income
        state = dict(run=dict(day=5, hour=3), state=dict(selection=[]), cards=cards,
                     player=dict(hero="Vanessa", attributes=attrs))
        target = dict(name="Target", hero="Common", hp=100000, attrs={}, monster=False, cards=[])
        layouts = [layout] if swap is None else [layout, swap]
        packet = engine.request(state, layouts, [target], [])
        packets[label] = dict(packet, limit=limit, layoutIndex=len(layouts)-1, inspectInventory=[
            "DamageAmount", "CritChance", "Multicast", "BurnApplyAmount", "ShieldApplyAmount",
            "AmmoMax", "Custom_1", "Custom_2", "Custom_3", "SellPrice", "PercentCooldownReduction"])

    # Real day 2 count: 3 small items in hand and 7 in storage, plus 10 permanent damage.
    case("lance", ["Junkyard Lance"] + ["Red Gumball"] * 3, ["Shuriken"] * 7,
         observed={"H0": dict(DamageAmount=260)}, limit=10100)
    case("no stash", ["Junkyard Lance", "Red Gumball"], [])
    case("idle", ["Gumball Machine"], ["Shuriken", "Ice Bomb", "Lightning Rod"], limit=12100)
    # Same slots in different containers. Right after a swap the Lance still
    # counts all small items; the Machine counts just those left in storage.
    common = ["Junkyard Lance", "Gumball Machine", "Shuriken"]
    for label, board in (("original", None), ("all small stored", {"H0": 0, "H1": 3}),
                         ("one stored", {"H0": 0, "H1": 3, "H2": 5, "S0": 6})):
        case(label, common, ["Red Gumball", "Blue Gumball"], swap=board,
             observed={"H0": dict(DamageAmount=75), "H1": dict(ShieldApplyAmount=20)})
    # Pantry counts each distinct food within a tier once. Machine counts copies.
    case("food", ["Pantry", "Gumball Machine"],
         ["Red Gumball", "Red Gumball", ("Blue Gumball", "Gold")])
    donors = ["Red Gumball", "Blue Gumball", "Junkyard Lance"]
    case("van", ["Equipment Van"], donors)
    case("beast", ["Beast of Burden"], donors)
    case("pack", ["Hunter's Pack", "Junkyard Lance"], donors, hp=1060)
    case("move pack", ["Hunter's Pack", "Junkyard Lance"], donors, hp=1060,
         swap={"H1": 0}, observed={"H1": dict(CritChance=6)})
    case("piano", ["Equipment Van"], ["Piano", "Red Gumball"])
    case("piano next to van", ["Equipment Van"], ["Piano", "Red Gumball"],
         swap={"H0": 0, "S0": 3}, observed={"H0": dict(BurnApplyAmount=40, ShieldApplyAmount=200)})
    case("move piano", ["Equipment Van"], ["Piano", "Red Gumball"],
         swap={"H0": 0, "S0": 6}, observed={"H0": dict(BurnApplyAmount=40, ShieldApplyAmount=200)})
    case("counters", ["Pitchfork", "Cloche Hat"], ["Pantry", "Signet Ring", "Blender"])
    case("opening", ["Dragon Tooth"], ["Junkyard Lance"])
    case("income", ["Open for Business", "Ring King Gauntlets"], ["Pantry"], income=7)
    case("income from scratch", ["Open for Business", "Ring King Gauntlets"], ["Pantry"])
    case("ring", ["Ring King Gauntlets"], ["Signet Ring"])
    case("price", ["Heirlooms"], ["Loupe"])
    case("price after use", ["Heirlooms"], ["Loupe"], limit=4200)
    case("repeat", ["Gunner", "Shuriken"], ["Shuriken"], limit=6500)
    case("tome", ["Blender", "Hemlock"], ["The Tome of Yyahan"], limit=6500)
    case("tome in hand", ["Blender", "Hemlock", "The Tome of Yyahan"], [], limit=6500)

    results = dict(zip(packets, timing_combat.run(engine, packets.values()), strict=True))

    def expect(label, key="Hand-0", **wanted):
        row = results[label]
        actual = row["inventory"][key] if key else row
        for field, value in wanted.items():
            if actual.get(field) != value:
                raise AssertionError((label, key, field, value, actual.get(field), row["inventory"]))

    expect("lance", DamageAmount=260)
    expect("lance", None, hp=99740)
    expect("no stash", DamageAmount=25)
    expect("idle", None, hp=100000)
    for label, count in (("original", 2), ("all small stored", 3), ("one stored", 1)):
        expect(label, DamageAmount=75)
        expect(label, "Hand-3", ShieldApplyAmount=10 * count)
    expect("food", Custom_3=4)
    expect("food", "Hand-3", ShieldApplyAmount=50)
    expect("van", BurnApplyAmount=30, ShieldApplyAmount=150)
    expect("beast", Multicast=5)
    expect("pack", None, healthMax=1060)
    expect("pack", "Hand-2", CritChance=6)
    expect("move pack", None, healthMax=1000)
    expect("move pack", CritChance=0)
    expect("piano", BurnApplyAmount=40, ShieldApplyAmount=200)
    expect("piano next to van", BurnApplyAmount=30, ShieldApplyAmount=150)
    expect("move piano", BurnApplyAmount=20, ShieldApplyAmount=100)
    expect("counters", Custom_1=3)
    expect("counters", "Hand-2", Custom_1=2)
    expect("opening", DamageAmount=13, Custom_2=6)
    for label, value in (("income", 7), ("income from scratch", 2), ("ring", 2)):
        expect(label, None, income=value)
        expect(label, DamageAmount=value)
    expect("price", SellPrice=2, ShieldApplyAmount=4)
    expect("price after use", SellPrice=7, ShieldApplyAmount=14)
    expect("repeat", AmmoMax=4)
    expect("repeat", "Stash-0", AmmoMax=4)
    expect("tome", None, regen=3)
    expect("tome in hand", None, regen=3)
    for label, row in results.items():
        for key, card in row["inventory"].items():
            if key.startswith("Stash-") and card["uses"]:
                raise AssertionError((label, key, card))
    print(f"Passed {len(results)} stash scenarios: layout changes, counts, types, income, passive effects and transforms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    game = args.game.resolve()
    app = args.app.resolve() if args.app else game / "BepInEx/BazaarCoach"
    check(game, app, args.worker.resolve() if args.worker else app / "engine/battle/CoachBattle.dll")
