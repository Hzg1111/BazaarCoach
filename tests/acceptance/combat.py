"""P0 integration contracts. Load templates locally and run only the supplied worker."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

import battle_engine as engine
import card_stats
import shop_compare
import timing_combat


def configure(game, app):
    if Path(engine.__file__).resolve().parent != app / "engine":
        raise RuntimeError("Imported a different engine")
    card_stats._DATA = game / "TheBazaar_Data"
    card_stats._ARCHIVE = card_stats._DATA / "StreamingAssets/GameData.db.zip"
    engine.MANAGED = card_stats._DATA / "Managed"
    engine.dependencies()


@lru_cache(None)
def template(name, kind="Item"):
    db = card_stats._database()
    rows = db.execute("""SELECT Id FROM cards
        WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
        AND json_extract(CAST(Data AS TEXT),'$.Type')=?""", (name, kind)).fetchall()
    if len(rows) != 1:
        raise ValueError(f"Review fixture: expected one {kind} named {name}, found {len(rows)}")
    return card_stats._record(rows[0][0])


def card(key, name, slot=0, *, kind="Item", tier=None, enchant=None, **attributes):
    spec = template(name, kind)
    offered = "BuyPrice" in attributes
    return dict(id=key, name=name, template=spec["Id"], type=kind, tier=tier or spec["StartingTier"],
                size=spec["Size"], tags=list(spec.get("Tags") or []), attributes=attributes,
                enchant=enchant, owner=None if offered else "player",
                section="" if offered or kind == "Skill" else "Hand",
                socket="" if offered or kind == "Skill" else f"Socket_{slot}")


def state(*cards):
    selection = [c["id"] for c in cards if c["owner"] is None]
    return dict(cards=list(cards), run=dict(day=5, hour=3),
                state=dict(name="Encounter", selection=selection),
                player=dict(hero="Vanessa", attributes=dict(Level=6, Gold=60, HealthMax=1000)))


def enemy(cards=()):
    return dict(name="Target", hp=50000, attrs={}, hero="Common", monster=False, cards=list(cards))


def packet(frame, limit, attrs, *, layout=None, foe=()):
    original = {c["id"]: int(c["socket"][-1]) for c in frame["cards"] if c["section"] == "Hand"}
    notes = []
    layouts = [original] if layout is None else [original, layout]
    request = engine.request(frame, layouts, [enemy(foe)], notes)
    if notes:
        raise RuntimeError(notes)
    # Tests may change a trigger in this one request. Never mutate cached definitions.
    return dict(deepcopy(request), limit=limit, layoutIndex=len(layouts)-1, inspectInventory=attrs)


def buy(frame, n):
    prices = engine.game_mode()["StandardPrices"]["ItemSellPrices"]
    cart = shop_compare.offers(frame)[:n]
    result = shop_compare.purchase(frame, cart, prices)
    if len(cart) != n or result is None:
        raise RuntimeError("The purchase fixture did not reach calibration")
    return result


def shop_growth(check):
    # No attacks from the gumballs. The first point measures the real weapon
    # after calibration, including any negative adjustment glued to it.
    if template("Junkyard Lance")["Tiers"]["Bronze"]["Attributes"]["Custom_0"] != 25:
        raise ValueError("Review Bronze Junkyard Lance scaling against current game data")
    for bonus in (0, 10):
        source = state(card("L", "Junkyard Lance", DamageAmount=25+bonus),
                       card("R", "Red Gumball", 3), card("B", "Blue Gumball", BuyPrice=3),
                       card("G", "Green Gumball", BuyPrice=3))
        initial = deepcopy(source)
        original = [("L", 0), ("R", 3)]
        for n in (0, 1, 2):
            current = buy(source, n) if n else source
            incoming = [("B", 4), ("G", 5)][:n]
            boards = [original]
            if n:
                boards.extend([original+incoming, [("L", 0), *incoming]])
            rows = shop_compare.evaluate(current, boards, [enemy()], 10000, 2, 42, None, buying=bool(n))
            if sorted(r["layout"] for r in rows) != ([1, 2] if n else [0]) or any(r["uncertain"] for r in rows):
                raise RuntimeError("Missing or uncertain shopping trials")
            for row in rows:
                label = "stored" if row["layout"] == 2 else ("baseline", "single", "double")[n]
                first = [trace[1] if trace else None for trace in row["timelines"]]
                check.equal(label, first, [25*(1+n)+bonus]*2, purchases=n, permanent=bonus,
                            baseSeed=42, validationSeed=42+1013904223)
        check.equal("unchanged", source == initial, True, permanent=bonus)

    rifle = card("R", "Rifle", DamageAmount=40, AmmoMax=1, Ammo=1)
    shop = state(rifle, card("S", "Iron Sharpens Iron", kind="Skill", tier="Silver"),
                 card("K", "Katana", BuyPrice=3))
    shop["player"]["attributes"]["Custom_4"] = 10
    after = buy(shop, 1)
    rows = timing_combat.run(engine, [
        packet(shop, 50, ["DamageAmount"]),
        packet(after, 50, ["DamageAmount"], layout={"R": 0, "K": 2}),
        packet(after, 50, ["DamageAmount"], layout={"K": 0, "R": 2})])
    check.equal("counter", [r["inventory"]["Hand-0"]["DamageAmount"] for r in rows[:2]],
                [40, 42], weaponCount=[10, 11])
    check.equal("transfer", [rows[-1]["inventory"][k]["DamageAmount"] for k in ("Hand-0", "Hand-2")],
                [37, 20], left="Katana", right="Rifle")


def shop_price(check):
    # Independent expectations from the tier definitions, not from the price
    # the shopping code inserted in the hypothetical snapshot.
    table = engine.game_mode()["StandardPrices"]["ItemSellPrices"]
    zero = template("Safe")["Tiers"]["Bronze"]["Attributes"]["SellPrice"]
    if zero != 0 or "SellPrice" in template("Safe")["Tiers"]["Silver"]["Attributes"]:
        raise ValueError("Review Safe's base and inherited sell price")
    cases = [("zero", "Safe", "Bronze", False, 0), ("inherited", "Safe", "Silver", False, 0),
             ("ordinary", "Katana", "Bronze", False, table["Medium"]["Bronze"]),
             ("tiny", "Katana", "Bronze", True, table["Medium"]["Bronze"])]
    requests = []
    for _, name, tier, tiny, _ in cases:
        offered = card("B", name, tier=tier, BuyPrice=5)
        if tiny:
            offered["size"] = "Small"
            offered["attributes"]["Tiny"] = 1
        after = buy(state(card("A", "Red Gumball", SellPrice=1), offered), 1)
        requests.append(packet(after, 50, ["SellPrice"], layout={"A": 0, "B": 1}))
    for (label, name, tier, tiny, expected), row in zip(cases, timing_combat.run(engine, requests), strict=True):
        bought = row["inventory"]["Hand-1"]
        check.equal("width", bought["width"], 1 if tiny else 2, item=name, tiny=tiny)
        check.equal(label, bought["SellPrice"], expected, item=name, tier=tier, tiny=tiny)

    shields = []
    for enchant in (None, "Golden"):
        store = state(card("A", "Red Gumball", SellPrice=1), card("B", "Heirlooms", enchant=enchant, BuyPrice=5))
        shields.append(packet(buy(store, 1), 4100, [], layout={"A": 0, "B": 1}))
    for expected, row in zip((2, 4), timing_combat.run(engine, shields), strict=True):
        check.equal("shield", [e["Amount"] for e in row["edges"] if e["Kind"] == "shield"],
                    [expected], golden=expected == 4)


def persistent_tags(check):
    requests, cases = [], []
    for phase in ("before", "enchant", "before-remove", "remove"):
        for friend in (False, True):
            dart = card("dart", "Shuriken", DamageAmount=20 if friend else 15,
                        enchant="Turbo" if phase.endswith("remove") else None)
            if friend:
                dart["tags"].append("Friend")
            tool = card("tool", "Bedazzler", 1, tier="Diamond", CooldownMax=6000)
            beam = card("skill", "Beautiful Friendship", kind="Skill", tier="Silver")
            p = packet(state(dart, tool, beam), 50 if phase.startswith("before") else 6100,
                       ["DamageAmount", "HasteAmount", "Ammo"])
            ability = p["templates"][tool["template"]]["Abilities"]["0"]
            action = ability["Action"]
            if action["$type"] != "TActionCardEnchantRandom":
                raise ValueError("Review Bedazzler trigger")
            if phase == "remove":
                # Same timing, but remove an existing enchantment from the only
                # enchanted target. Use the client's own action and filter type.
                remove = deepcopy(template("[DEBUG] Disenchant")["Abilities"]["0"]["Action"])
                remove["Target"]["TargetSection"] = "SelfHand"
                ability["Action"] = remove
            else:
                action["Enchantments"] = [x for x in action["Enchantments"] if x["Enchantment"] == "Turbo"]
            cases.append((phase, friend))
            requests.append(p)
    for (phase, friend), row in zip(cases, timing_combat.run(engine, requests), strict=True):
        dart = row["inventory"]["Hand-0"]
        check.equal("changed", (dart["HasteAmount"] or 0) > 0, phase in ("enchant", "before-remove"), phase=phase)
        check.equal("ammo", dart["Ammo"], 3, phase=phase, friend=friend)
        check.equal(phase, dart["DamageAmount"], 20 if friend else 15, friend=friend, seed=42)


def death_edges(check):
    requests, cases = [], [("once", 50, False), ("adjacent", 50, True), ("spaced", 100, True)]
    for _, gap, repeat in cases:
        life = card("life", "Life Preserver", HealAmount=250)
        blades = [dict(id=f"enemy{i}", type="Item", template=template("Katana")["Id"],
                       tier="Bronze", slot=2*i, overrides=dict(DamageAmount=1200, CooldownMax=cd))
                  for i, cd in enumerate((1000, 1000+gap))]
        p = packet(state(life), 1200, [], foe=blades)
        revive = p["templates"][life["template"]]["Abilities"]["1"]
        if revive["Action"]["$type"] != "TActionPlayerReviveHeal" or not revive["Prerequisites"]:
            raise ValueError("Review Life Preserver gate")
        if repeat:
            # A repeatable listener distinguishes the dispatcher's edge detection
            # from the once-per-fight wording of the original card.
            revive["Prerequisites"] = None
        requests.append(p)
    for (label, gap, repeat), row in zip(cases, timing_combat.run(engine, requests), strict=True):
        hits = [e["Ms"] for e in row["events"] if e["Kind"] == "damage" and e["Side"] == 0]
        revives = [e["Ms"] for e in row["events"] if e["Kind"] == "heal" and e["Detail"] == "revive"]
        check.equal("hits", hits, [1000, 1000+gap], case=label)
        check.equal(label, (revives, row["winner"]),
                    ([1000, 1000+gap], "draw") if repeat else ([1000], "enemy"), gapMs=gap, seed=42)

    # The enemy's death response kills the side checked first. The winner flag
    # alone cannot detect a missed revive because a mutual knockout favors self.
    life = card("L", "Life Preserver", HealAmount=250)
    knife = card("K", "Katana", 2, DamageAmount=1200, CooldownMax=1000)
    retaliator = dict(id="foe", slot=0, type="Item", template=template("Red Gumball")["Id"],
                      tier="Bronze", overrides=dict(DamageAmount=1200))
    p = packet(state(life, knife), 1100, [], foe=[retaliator])
    p["enemies"][0]["hp"] = 1000
    reaction = deepcopy(p["templates"][life["template"]]["Abilities"]["1"])
    reaction.update(Id="0", Prerequisites=None, Action=p["templates"][knife["template"]]["Abilities"]["0"]["Action"])
    p["templates"][retaliator["template"]]["Abilities"]["0"] = reaction
    row, = timing_combat.run(engine, [p])
    check.equal("counterattack", [e["Side"] for e in row["events"] if e["Kind"] == "damage"], [1, 0])
    check.equal("response", [e["Side"] for e in row["events"] if e["Detail"] == "revive"], [0],
                frameMs=1000, seed=42)


def destroyed_aura(check):
    requests = []
    cases = [(fixed, label) for fixed in (False, True) for label in ("active", "disabled", "destroyed")]
    for fixed, label in cases:
        window = card("W", "Stained Glass Window", tier="Gold")
        blade = card("K", "Katana", 2, DamageAmount=15)
        p = packet(state(window, blade), 2100, ["CooldownMax", "PercentCooldownReduction"])
        spec = p["templates"][window["template"]]
        ability = spec["Abilities"]["1"]
        if fixed:
            # A reference back to a destroyed source may return zero even if
            # the engine is still applying that aura. Isolate eligibility.
            spec["Auras"]["2"]["Action"]["Value"] = {"$type": "TFixedValue", "Value": 5.0}
        if ability["Action"]["$type"] != "TActionCardDestroy":
            raise ValueError("Review Stained Glass Window destruction")
        if label != "active":
            # Permanent destruction normally runs outside this forecast.
            # Move the action to opening solely to exercise the state transition.
            ability["Trigger"] = {"$type": "TTriggerOnFightStarted", "CombatType": None}
            ability["Prerequisites"] = None
            if label == "disabled":
                ability["Action"] = deepcopy(template("Ice Bomb")["Abilities"]["1"]["Action"])
        requests.append(p)
    for (fixed, label), row in zip(cases, timing_combat.run(engine, requests), strict=True):
        blade = row["inventory"]["Hand-2"]
        destroyed = [e["Slot"] for e in row["events"] if e["Kind"] == "destroy"]
        disabled = [e for e in row["edges"] if e["Kind"] == "disable"]
        check.equal("event", (destroyed, len(disabled)), ([0] if label == "destroyed" else [],
                    int(label == "disabled")), case=label)
        check.equal(("fixed-" if fixed else "")+label, (blade["PercentCooldownReduction"] or 0,
                    blade["CooldownMax"] < 2000), (5, True) if label == "active" else (0, False), seed=42)
        shots = [e["Ms"] for e in row["events"] if e["Kind"] == "use" and e["Slot"] == 2]
        check.equal("timing", shots, [1900] if label == "active" else [2000], fixed=fixed, case=label)
