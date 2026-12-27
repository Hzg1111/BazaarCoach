"""Check item-count thresholds before and after moving cards, using live client templates."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys

import timing_combat


def search_cases(placements, template):
    """Require each working roster in the quick search, before a combat is scored."""
    checked = 0

    def expect(hand, stash, accept, *, skill=None, enchant=None):
        nonlocal checked
        cards = []
        for section, names in (("Hand", hand), ("Stash", stash), ("", [skill] if skill else [])):
            slot = 0
            for i, name in enumerate(names):
                data = template(name)
                cards.append(dict(id=section + str(i), name=name, type=data["Type"],
                                  owner="player", template=data["Id"], tier=data["StartingTier"],
                                  section=section, size=data["Size"], socket=f"Socket_{slot}",
                                  tags=data["Tags"], attributes={},
                                  enchant=enchant if name == "Showcase" else None))
                slot += {"Small":1, "Medium":2, "Large":3}[data["Size"]]
            if slot > 10:
                raise AssertionError(("oversized fixture", names))
        state = dict(cards=cards, state=dict(selection=[]), player=dict(attributes=dict(Level=6)))
        by_id = {card["id"]:card["name"] for card in cards}
        layouts = placements.generate(state, limit=24)["layouts"]
        orders = [[by_id[k] for k, _ in board] for board in layouts]
        if accept(orders[0]) or not any(map(accept, orders[1:])):
            raise AssertionError((skill, enchant, orders))
        checked += 1

    bench = ["Cinders"] * 8
    for skill in ("Heavy Firepower", "Long Strides", "Artillery Spotter", "Large Appetites"):
        expect(["Katana"] * 4 + ["Cinders"] * 2, ["Oxygen Mask", *bench],
               lambda b: len(b) <= 5 and b.count("Katana") == 4, skill=skill)
    for skill in ("Tiny Dancer", "Noisy Cricket"):
        expect(["Katana"] * 5, bench, lambda b: len(b) >= 7, skill=skill)
    expect(["Katana"] * 4 + ["Cinders"] * 2, bench, lambda b: b.count("Katana") == 2, skill="Dual Wield")
    expect(["Katana", *bench], ["Oxygen Mask"], lambda b: "Katana" in b and "Oxygen Mask" in b,
           skill="Balanced Specialist")
    expect(["Piggles", "Sharkclaws", "Ulu Knife", "Cutlass", "Burnacuda", "Shuriken", "Cinders", "Dinosawer"],
           [*bench, "Signet Ring"], lambda b: b[0] == "Piggles" and "Ulu Knife" in b and
           "Signet Ring" in b and "Dinosawer" in b, skill="Pack Infiltrator (Skill)")
    for neighbor in ("Cinders", "Katana", "Railgun"):
        expect(["Kitchen Scale", neighbor, neighbor], [],
               lambda b: b == [neighbor, "Kitchen Scale", neighbor])
    for enchant, card in ((None,"Fang"), (None,"Bandages"), ("Toxic","Hemlock"),
                          ("Mossy","Black Rose"), ("Restorative","Myrrh"), ("Fiery","Lighter")):
        expect(["Showcase", card] + ["Cinders"] * 7, [*bench, card],
               lambda b: "Showcase" in b and b.count(card) == 2, enchant=enchant)
    expect(["Maracas"] * 5 + ["Cinders"] * 5, ["Copper Ed"] * 5,
           lambda b: b.count("Maracas") >= 2 and b.count("Copper Ed") >= 2, skill="Band's All Here")
    print(f"Passed {checked} quick search cases with client templates")


def check(game, app, worker):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/engine"))
    import battle_engine as engine
    import card_stats as cs
    import placements

    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.PWSH = app / "runtime/pwsh/pwsh.exe"
    engine.HOME, engine.WORKER = worker.parent, worker
    engine.dependencies()
    db = cs._database()

    @lru_cache(None)
    def template(name):
        row = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
            AND json_extract(CAST(Data AS TEXT),'$.Type') IN ('Item','Skill')""", (name,)).fetchone()
        if not row:
            raise ValueError(f"Missing client template: {name}")
        return cs._record(row[0])

    search_cases(placements, template)
    packets, checks = [], []

    def case(label, names, orders, *, skill=None, observed=None, limit=450, enchant=None,
             seek=None, **expected):
        # Orders are sequences of item indices. Only the first layout supplies
        # observations. The other layouts must re-evaluate their own auras.
        cards, widths = [], {}
        for i, spec in enumerate(names + ([skill] if skill else [])):
            name, tier = spec if isinstance(spec, tuple) else (spec, None)
            data = template(name)
            if data["Type"] == "Item":
                widths[i] = {"Small": 1, "Medium": 2, "Large": 3}[data["Size"]]
            cards.append(dict(id=str(i), name=name, type=data["Type"], template=data["Id"],
                              tags=data["Tags"], owner="player", tier=tier or data["StartingTier"],
                              enchant=(enchant or {}).get(i), attributes=(observed or {}).get(i, {})))

        def layout(order):
            result, slot = {}, 0
            for i in order:
                result[str(i)] = slot
                slot += widths[i]
            if slot > 10 or len(result) != len(order):
                raise AssertionError((label, order))
            return result

        layouts = [layout(order) for order in orders]
        stored = layout([i for i in widths if str(i) not in layouts[0]])
        for key, slot in {**layouts[0], **stored}.items():
            cards[int(key)].update(section="Hand" if key in layouts[0] else "Stash",
                                   socket=f"Socket_{slot}")
        state = dict(run=dict(day=5, hour=1), state=dict(selection=[]), cards=cards,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=1000, Level=6)))
        if seek is not None:
            proposals = placements.generate(state, limit=24)["layouts"]
            if not any(dict(b).keys() == layouts[seek].keys() for b in proposals):
                raise AssertionError((label, "missing roster", layouts[seek], proposals))
        dummy = dict(name="Target", hp=100000, hero="Common", attrs={}, monster=False, cards=[])
        packet = engine.request(state, layouts, [dummy], [])
        fields = [key for key in expected if key not in ("uses", "healthMax")] or ["CooldownMax"]
        for i, board in enumerate(layouts):
            packets.append(dict(packet, limit=limit, layoutIndex=i, inspectInventory=fields))
            checks.append((label, orders[i], f"Hand-{board['0']}", cards[0]["name"],
                           {field: values[i] for field, values in expected.items()}))

    # Silver saw, two Tools and a third qualifying item initially in storage.
    # Also calibrate from the opposite direction with the reduction already visible.
    saw = [("Dinosawer", "Silver"), "Ulu Knife", "Knife Sharpener", "Signet Ring", "Piggles"]
    plain, active = (4, 1, 2, 0), (3, 1, 2, 0)
    for first, second, flat, casts in ((plain, active, 0, [0, 1]), (active, plain, 3000, [1, 0])):
        case("Dinosawer", saw, [first, second], skill="Right-Handed", limit=3100,
             observed={0: dict(CooldownMax=6000 - flat, FlatCooldownReduction=flat, DamageAmount=30)},
             FlatCooldownReduction=[flat, 3000 - flat], uses=casts)
    # Thurible is both Tool and Relic, but still contributes only one other item.
    case("Distinct items", ["Dinosawer", "Thurible", "Ulu Knife", "Powder Horn"],
         [(0, 1, 2), (0, 1, 2, 3)], FlatCooldownReduction=[0, 3000])

    case("Dual Wield", ["Katana", "Fang", "Shuriken"], [(0,), (0, 1), (0, 1, 2)],
         skill="Dual Wield", CritChance=[0, 50, 0])
    case("Pacifist", ["Bandages", "Fang"], [(0, 1), (0,)],
         skill="Pacifist", PercentCooldownReduction=[0, 5])
    case("Hyper Focus", ["Katana", "Oxygen Mask"], [(0, 1), (0,)],
         skill="Hyper Focus", PercentCooldownReduction=[0, 25])
    case("Balanced Specialist", ["Katana", "Oxygen Mask"], [(0,), (0, 1)],
         skill="Balanced Specialist", CritChance=[0, 5])
    case("Captain's Wheel", ["Captain's Wheel", "Cinders", "Steam Washer", "Railgun"],
         [(0, 1), (0, 2), (0, 3)], PercentCooldownReduction=[0, 50, 50])
    case("Showcase weapons", ["Katana", "Showcase", "Fang"], [(0, 1), (0, 1, 2)],
         limit=3200, DamageAmount=[15, 20])
    case("Showcase shields", ["Bandages", "Showcase", "Oxygen Mask"], [(0, 1), (0, 1, 2)],
         limit=3200, ShieldApplyAmount=[10, 15])
    for enchantment, item, field, values in (
        ("Fiery", "Lighter", "BurnApplyAmount", [3, 4]),
        ("Restorative", "Myrrh", "HealAmount", [20, 25]),
        ("Toxic", "Hemlock", "PoisonApplyAmount", [3, 4]),
        ("Mossy", "Black Rose", "RegenApplyAmount", [2, 3]),
    ):
        case("Showcase " + enchantment, [item, "Showcase", item], [(0, 1), (0, 1, 2)],
             limit=3200, enchant={1: enchantment}, seek=1, **{field: values})

    # Five, six and seven items with the same weapon, counting duplicate copies once each.
    pool = ["Katana"] + ["Cinders"] * 6
    sizes = [range(n) for n in (5, 6, 7)]
    for skill, values in (("Heavy Firepower", [40, 15, 15]), ("Noisy Cricket", [15, 15, 35])):
        case(skill, pool, sizes, skill=skill, DamageAmount=values)
    for skill, values in (("Long Strides", [5, 0, 0]), ("Tiny Dancer", [0, 0, 5])):
        case(skill, pool, sizes, skill=skill, PercentCooldownReduction=values)
    case("Artillery Spotter", pool, sizes, skill="Artillery Spotter", CritChance=[10, 0, 0])
    case("Large Appetites", pool, sizes, skill="Large Appetites", healthMax=[1000, 500, 500])

    case("Kitchen Scale", ["Kitchen Scale", "Katana", "Oxygen Mask", "Cinders"],
         [(0, 1, 2, 3), (1, 0, 3, 2), (1, 0, 2, 3)], PercentCooldownReduction=[0, 0, 50])
    case("Cybersecurity", ["Cybersecurity", "Copper Ed"], [(0, 1), (0,)],
         DamageAmount=[50, 150])
    case("Pulse Rifle", ["Pulse Rifle", "Copper Ed", "Cinders", "Pet Rock"],
         [(0, 2, 1), (0, 1, 3), (0, 1, 2)], Multicast=[1, 2, 3])

    results = timing_combat.run(engine, packets)
    for (label, order, slot, source, expected), row in zip(checks, results, strict=True):
        card = row["inventory"][slot]
        if card["name"] != source:
            raise AssertionError((label, order, slot, source, card))
        for field, value in expected.items():
            actual = row.get(field) if field == "healthMax" else card.get(field)
            if actual != value:
                raise AssertionError((label, order, slot, field, value, actual, card))
    print(f"Passed {len(checks)} count scenarios: thresholds, exact counts, tags, sizes and adjacency")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    game = args.game.resolve()
    app = args.app.resolve() if args.app else game / "BepInEx/BazaarCoach"
    check(game, app, args.worker.resolve() if args.worker else app / "engine/battle/CoachBattle.dll")
