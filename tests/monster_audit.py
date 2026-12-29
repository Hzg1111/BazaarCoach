"""Read-only encounter audit, using the local client and an installed or extracted package.

The fixtures are synthetic, with extra health and elemental effects to expose late
and conditional triggers. Results exercise mechanics, not an estimate for a player.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys
import time


def require(flag, reason):
    if not flag:
        raise ValueError(reason)


def catalog(db, opponents):
    # Enumerate encounters independently of _pool so an omitted preset fails the audit.
    data = [json.loads(x[0]) for x in db.execute(
        "SELECT Data FROM cards WHERE json_extract(CAST(Data AS TEXT),'$.Type')='CombatEncounter'")]
    playable, excluded = {}, Counter()
    for obj in data:
        enemy = obj.get("CombatantType") or {}
        if enemy.get("$type") != "TCombatantMonster" or enemy.get("Level", 0) <= 0:
            excluded["pvp_or_nonmonster"] += 1
        elif obj.get("SpawningEligibility") == "Never":
            excluded["disabled"] += 1
        else:
            playable[obj["Id"]] = obj
    schedule, = db.execute("""SELECT SetId FROM day_hours WHERE Day > 0
        GROUP BY SetId ORDER BY MAX(Day) DESC, COUNT(*) DESC, SetId LIMIT 1""").fetchone()
    by_day = defaultdict(set)
    for day, key in db.execute("""SELECT DISTINCT Day, j.value FROM day_hours h,
            json_each(h.CardIds) j WHERE h.SetId = ? AND Day > 0""", (schedule,)):
        if key in playable and playable[key].get("SpawningEligibility") == "Always":
            by_day[day].add(key)
    require(by_day, "Empty standard schedule")
    for day, keys in by_day.items():
        require(set(opponents._pool(db, day)[1]) == keys, f"Day {day} pool mismatch")
    scheduled = set.union(*by_day.values())
    extra = set(playable) - scheduled
    rows = [("standard", day, key) for day in sorted(by_day) for key in sorted(by_day[day])]
    rows += [("other", min(max(by_day), playable[key]["CombatantType"]["Level"]), key)
             for key in sorted(extra)]
    return playable, rows, dict(scheduled=len(scheduled), scheduled_days=len(rows) - len(extra),
                                extra=len(extra), excluded=dict(excluded))


def verify_preset(cs, encounter, enemy, counts):
    src = cs._record(encounter["CombatantType"]["MonsterTemplateId"], monster=True)["Player"]
    require(not enemy["unknown"] and enemy["hp"] == src["Attributes"]["HealthMax"] and
            enemy["attrs"] == src["Attributes"], "Missing monster or player attributes")
    raw = []
    for kind, group in (("Item", src["Hand"]["Items"]), ("Skill", src.get("Skills")),
                        ("SocketEffect", (src.get("Socket") or {}).get("Effects"))):
        raw.extend((kind, card) for card in group or [])
    require(len(raw) == len(enemy["cards"]), "Incomplete monster board")
    for (kind, original), actual in zip(raw, enemy["cards"]):
        tier = original["Tier"]
        spec = cs._record(original["TemplateId"])
        table = spec["Tiers"]
        if tier not in table:
            tier = next(t for t in cs._TIERS if t in table)
            require(enemy.get("estimate"), "Missing tier correction warning")
            counts["tier_floor"] += 1
        floor = spec.get("StartingTier")
        if floor in table and cs._TIERS.index(tier) < cs._TIERS.index(floor):
            tier = floor
            counts["tier_floor"] += 1
        raw_attributes = original.get("Attributes") or {}
        direct = {k:v for k,v in raw_attributes.items() if k in ("Tiny", "SellPrice") or kind!="Item"}
        bonus = {k:v for k,v in raw_attributes.items() if k not in direct}
        expected = (original["TemplateId"], tier, original.get("EnchantmentType"),
                    direct, bonus, int(original.get("SocketId", "Socket_0").split("_")[-1]))
        require(actual["type"] == kind and expected == tuple(actual[k] for k in
                ("template", "tier", "enchant", "overrides", "gains", "slot")), f"Review {kind} attributes")
        counts[kind] += 1
        counts["enchanted"] += bool(actual["enchant"])
        counts["overrides"] += bool(actual["overrides"])
        counts["bonuses"] += bool(actual["gains"])


def profile(db, kind, day):
    # A quiet survival board, finite shots with adjacent weapons, and a
    # separate status board. No monster templates or game assets in this test.
    parts = {
        "survival": [("Sea Shell", None), ("Coconut", None)],
        "weapons": [("Rifle", None), ("Katana", "Heavy"), ("Shuriken", None),
                    ("Cutlass", "Shielded"), ("Throwing Knives", None)],
        "status": [("Clamera", "Icy"), ("Blowgun", "Toxic"), ("Lighter", "Fiery"),
                   ("Seaweed", None), ("Pufferfish", "Turbo"), ("Coral Armor", None)],
    }[kind]
    cards, slot, positions = [], 1, {}
    for i, (name, enchant) in enumerate(parts):
        row = db.execute("""SELECT Data FROM cards
              WHERE json_extract(CAST(Data AS TEXT),'$.Type')='Item'
              AND json_extract(CAST(Data AS TEXT),'$.InternalName')=?
              ORDER BY Id LIMIT 1""", (name,)).fetchone()
        require(row is not None, "Update audit fixture " + name)
        item = json.loads(row[0])
        key = f"p{i}"
        cards.append(dict(id=key, name=name, type="Item", tier=item["StartingTier"], template=item["Id"],
                          section="Hand", owner="player", socket="Socket_"+str(slot), enchant=enchant))
        positions[key] = slot
        slot += {"Small": 1, "Medium": 2, "Large": 3}[item["Size"]]
    require(slot <= 10, "Fixture wider than arena")
    hp = 9000 if kind == "survival" else 1200 + 250 * day
    return dict(cards=cards, player=dict(hero="Vanessa", attributes=dict(
        HealthMax=hp, Health=hp, Level=day, Custom_3=0, Custom_4=0, Custom_9=0)),
        state=dict(selection=[]), run=dict(day=day, hour=3)), [list(positions.items())]


def progress_controls(engine, state, layouts, thug, qomatz):
    """Replay each seed in isolation. Derive both extrema without reading a per-trial minimum."""
    results = {}
    seed, samples = 41813, 8
    # A single shot either crits or hits normally. Qomatz heals to full.
    # Thug opens at 5760, has 5880 for the delayed shot and later grows beyond that.
    for label, target, damage, cooldown, maximum, outcomes, peaks in (
        ("healing", qomatz, 221, 3000, 2750, "L", {221, 442}),
        ("growing_hp", thug, 1200, 5500, 5880, "L", {1200, 2400}),
        ("zero", thug, 0, 3000, 5760, "L", {0}),
        ("mixed", thug, 3000, 3000, 5760, "LW", {3000}),
        ("timeout", thug, 3000, 3000, 5760, "DW", {3000}),
    ):
        shot = deepcopy(state)
        rifle, = shot["cards"]
        rifle["attributes"] = dict(DamageAmount=damage, CooldownMax=cooldown, CritChance=50)
        if label == "timeout":
            # Let the nonlethal shot draw instead of losing. Keep the monster intact.
            shot["player"]["attributes"].update(Health=100000, HealthMax=100000)
        packet = engine.request(shot, layouts, [deepcopy(target)], [])
        if label == "timeout":
            packet["mode"] = deepcopy(packet["mode"])
            packet["mode"]["Sandstorm"]["CountdownStartTime"] = 1000000
        with engine.worker(packet, []) as call:
            def replay(start, count):
                row, = call(dict(pairs=[[0, 0]], samples=count, seed=start, pveStats=True))
                require(not row["errors"] and not row["unsupported"] and len(row["outcomes"]) == count,
                        (label, row))
                return row

            batch = replay(seed, samples)
            trials = [replay(seed + i*7919, 1) for i in range(samples)]
        require(batch["outcomes"] == "".join(t["outcomes"] for t in trials) and
                set(batch["outcomes"]) == set(outcomes), (label, batch))
        failed = [t for t in trials if t["outcomes"] != "W"]
        require({t["offense"] for t in failed} == peaks, (label, failed))
        if label == "healing":
            require(all(t["enemy_hp"] == maximum for t in failed), "Qomatz did not recover")
        if label == "growing_hp":
            require(all(t["opening_hp"] < maximum < t["enemy_hp"] + t["offense"]
                        for t in failed), "Thug's HP must change before and after the shot")
        earned = []
        won_ms = 0
        for t in trials:
            won = t["outcomes"] == "W"
            peak = 0 if won else t["offense"]
            fraction = peak / maximum
            earned.append(1 if won else fraction)
            duration = t["ms"] + 50 if won else 0
            won_ms += duration
            require(t["pve"] == dict(wonMs=duration, peak=peak, fraction=fraction,
                                     minFraction=earned[-1]), (label, t))
        expected = dict(wonMs=won_ms, peak=max(peaks), fraction=max(peaks)/maximum,
                        minFraction=min(earned))
        require(batch["pve"] == expected, (label, expected, batch))
        results[label] = dict(outcomes=batch["outcomes"], **expected)
    return results


def controls(db, cs, engine, opponents, encounters):
    """Counterfactual tests. Within a pair the target, slot index, board and seed stay fixed."""
    by_name = {c["InternalName"]: key for key, c in encounters.items()}
    changes = {}
    from timing_combat import run
    # Opening values recorded independently of the monster template loader.
    expected = {
        "[Jungle Expedition] Qomatz": {"Philosopher's Stone": {"RegenApplyAmount":53, "PoisonApplyAmount":53}},
        "Eight Arm Davvy (Monster)": {"Octopus":{"DamageAmount":98}},
        "Lord Arken": {"Vitality Potion":{"AmmoMax":3,"Ammo":3}},
        "Trashtown Mayor": {"Temporary Shelter":{"ShieldApplyAmount":441}, "Dog":{"DamageAmount":351}},
        "Loan Shark": {"Cash Cannon":{"DamageAmount":62}},
        "Thug": {"Pawn Shop":{"SellPrice":138}, "Thieves Guild Medallion":{"SellPrice":12}},
    }
    state, layouts = profile(db, "survival", 9)
    packets = []
    for name in expected:
        monster = opponents._monster(by_name[name], 1, [])
        packets.append(dict(engine.request(state,layouts,[monster],[]),limit=50,layoutIndex=0,
                            inspectEnemy=["RegenApplyAmount","PoisonApplyAmount","DamageAmount",
                                          "ShieldApplyAmount","AmmoMax","SellPrice"]))
    for (name, items), result in zip(expected.items(), run(engine,packets), strict=True):
        actual = {c["name"]:c for c in result["inventory"].values()}
        for card, attrs in items.items():
            for attr, amount in attrs.items():
                require(actual[card][attr]==amount, (name,card,attr,amount,actual[card]))
    print("Opening card bonuses, ammo refill, poison enchant and sale price passed")

    def compare(name, day, variants):
        state, layouts = profile(db, "weapons", day)
        source = opponents._monster(by_name[name], 1, [])
        observed = {}
        for label, remove in [("base", None), *variants]:
            foe = deepcopy(source)
            if remove is not None:
                cards = {cs._record(c["template"])["InternalName"]: c for c in foe["cards"]}
                remove(foe, cards)
            packet = engine.request(state, layouts, [foe], [])
            with engine.worker(packet, []) as call:
                row, = call(dict(pairs=[[0, 0]], samples=16, seed=41813 + day * 65537))
            require(not row["errors"] and not row["unsupported"], (name, label, row))
            observed[label] = [row["outcomes"].count("W"), row["enemy_hp"], row["ms"]]
            if remove is not None:
                require(observed[label] != observed["base"], (name, label, "No observable effect"))
        changes[name] = observed

    compare("Giant Mosquito", 3, [
        ("no_lifesteal", lambda f, c: c["Stinger"]["overrides"].update(Lifesteal=0))])
    compare("Byg", 7, [
        ("no_gold", lambda f, c: f["attrs"].update(Custom_3=0)),
        ("no_weapons", lambda f, c: f["attrs"].update(Custom_4=0)),
        ("no_shiny", lambda f, c: c["Weights"].update(enchant=None)),
        ("no_skill", lambda f, c: f["cards"].remove(c["Workout Routine"]))])
    compare("Loan Shark", 6, [
        ("no_bonus", lambda f, c: c["Cash Cannon"]["gains"].pop("DamageAmount"))])

    # A cosmetic HP correction would not satisfy this one-shot threshold.
    # Use a single noncritical, one-ammo weapon before Thug gains more health.
    thug = opponents._monster(by_name["Thug"], 1, [])
    require(thug["hp"] == 2550, "Review Thug preset and the one-shot fixture")
    state, layouts = profile(db, "weapons", 10)
    rifle, = [c for c in state["cards"] if c["name"] == "Rifle"]
    state["cards"] = [rifle]
    layouts = [[(key, pos) for key, pos in layouts[0] if key == rifle["id"]]]
    changes["thug_one_shot"] = {}
    for damage, outcome in ((5759, "L"), (5760, "W")):
        rifle["attributes"] = dict(DamageAmount=damage)
        packet = engine.request(state, layouts, [thug], [])
        with engine.worker(packet, []) as call:
            row, = call(dict(pairs=[[0, 0]], samples=16, seed=41813+10*65537,pveStats=True))
        progress=row["pve"]
        if outcome=="L":
            require(progress["wonMs"]==0 and progress["peak"]==5759 and
                    abs(progress["fraction"]-5759/5760)<1e-7 and
                    progress["minFraction"]==5759/5760,("Peak loss before recovery",progress))
        else:
            require(progress["wonMs"]==(row["ms"]+50)*16 and progress["peak"]==0 and
                    progress["fraction"]==0 and progress["minFraction"]==1,
                    ("Win timing",progress))
        require(not row["unsupported"] and not row["errors"] and row["opening_hp"] == 5760
                and row["outcomes"] == outcome * 16, ("Thug HP threshold", damage, row))
        changes["thug_one_shot"][str(damage)] = dict(opening_hp=row["opening_hp"],
                                                      wins=row["outcomes"].count("W"), samples=16)
    qomatz = opponents._monster(by_name["[Jungle Expedition] Qomatz"], 1, [])
    changes["pve_progress"] = progress_controls(engine, state, layouts, thug, qomatz)

    # Swap the aura recipient. Damage must not stick to the initial leftmost weapon.
    owned = []
    for item, kind, tier, key, slot, damage in [
        ("Rifle", "Item", "Bronze", "a", 0, 40), ("Katana", "Item", "Bronze", "b", 2, 15),
        ("Iron Sharpens Iron", "Skill", "Silver", "s", 0, 0)]:
        uid, = db.execute("""SELECT Id FROM cards WHERE json_extract(CAST(Data AS TEXT),'$.Type')=?
            AND json_extract(CAST(Data AS TEXT),'$.InternalName')=?""", (kind, item)).fetchone()
        owned.append(dict(id=key, name=item, type=kind, owner="player", section="Hand", tier=tier,
                          template=uid, tags=cs._record(uid).get("Tags"), socket="Socket_"+str(slot),
                          attributes=dict(DamageAmount=damage) if damage else {}))
    state = dict(cards=owned, run=dict(day=6, hour=3), state=dict(selection=[]),
                 player=dict(hero="Pygmalien", attributes=dict(Level=6, HealthMax=1650, Custom_4=10)))
    dummy = dict(name="dummy", hp=1650, attrs={}, hero="Common", monster=False, cards=[])
    packet = engine.request(state, [dict(a=0, b=2), dict(a=2, b=0)], [dummy], [])
    with engine.worker(packet, []) as call:
        base, swap = call(dict(pairs=[[0, 0], [1, 0]], samples=16, seed=1234, benchmark=True))
    require(all(not r["errors"] and not r["unsupported"] for r in (base, swap))
            and swap["offense"] > base["offense"], "Weapon-counter regression")
    changes["player_swap_damage"] = [base["offense"], swap["offense"]]
    return changes


def stress_cases(db, engine, opponents, encounters):
    """Exercise the rare transform, reward and HP branches with eight independent seeds."""
    by_name = {c["InternalName"]: key for key, c in encounters.items()}
    names = ["Surly Mechanic", "Fairy Circle", "Thug"]
    enemies = [opponents._monster(by_name[name], i+1, []) for i, name in enumerate(names)]
    counts = {}
    for kind in ("weapons", "status", "survival"):
        state, layouts = profile(db, kind, 9)
        packet = engine.request(state, layouts, enemies, [])
        counts[kind] = Counter()
        with engine.worker(packet, [], timeout=120) as call:
            for trial in range(8):
                seed = 10051830 + trial * 119789
                rows = call(dict(pairs=[[0, i] for i in range(len(names))], seed=seed, samples=64))
                require(len(rows) == len(names), "Missing stress results")
                for i, (name, row) in enumerate(zip(names, rows)):
                    require(row["enemy"] == i and len(row["outcomes"]) == 64
                            and not set(row["outcomes"]) - set("WLD")
                            and not row["unsupported"] and not row["errors"]
                            and (name != "Thug" or row["opening_hp"] == 5760),
                            (name, kind, seed, row))
                    counts[kind][name] += len(row["outcomes"])
        print("Stress", kind, dict(counts[kind]), flush=True)
    return counts


def audit(game, app, samples, stress=False):
    sys.path.insert(0, str(app / "engine"))
    import card_stats as cs
    import battle_engine as engine
    import opponents
    # Only the game assets live outside an unpacked package.
    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.dependencies()
    db = cs._database()
    require(db is not None, "Client database unavailable")
    all_cards, rows, stats = catalog(db, opponents)
    counted = {"standard": Counter(), "other": Counter()}
    groups = defaultdict(list)
    warnings = set()
    names = {}
    for category, day, key in rows:
        status = []
        side = opponents._monster(key, 1, status)
        name = all_cards[key]["InternalName"]
        if side.get("estimate"):
            status.append(side["estimate"])
        if key not in names:
            verify_preset(cs, all_cards[key], side, counted[category])
            names[key] = name
        warnings.update((name, w) for w in status)
        groups[category, day].append((key, side))
    stats.update(fields=counted, warnings=sorted(warnings), samples=samples)
    print(json.dumps(stats, ensure_ascii=False), flush=True)
    errors = []
    hp_changes = {}
    stats["profiles"] = {}
    for kind in ("survival", "weapons", "status"):
        count = 0
        start = time.perf_counter()
        for (category, day), pairs in groups.items():
            state, layouts = profile(db, kind, day)
            warnings = []
            packet = engine.request(state, layouts, [p[1] for p in pairs], warnings)
            with engine.worker(packet, warnings, timeout=120) as call:
                result = call(dict(pairs=[[0, i] for i in range(len(pairs))], samples=samples,
                                   seed=41813+day*65537))
            require(len(result) == len(pairs), "Missing results")
            for i, battle in enumerate(result):
                require(battle["enemy"] == i and len(battle["outcomes"]) == samples, "Batch order or length")
                key, foe = pairs[i]
                if not battle["errors"]:
                    require(battle.get("opening_hp", 0) > 0, f"Missing opening HP for {names[key]}")
                    if battle["opening_hp"] != foe["hp"]:
                        hp_changes[names[key]] = [foe["hp"], battle["opening_hp"]]
                if battle["unsupported"] or battle["errors"] or set(battle["outcomes"]) - set("WLD"):
                    failure = (kind, day, names[pairs[i][0]], battle["unsupported"], battle["errors"])
                    print("Unverified", failure, flush=True)
                    errors.append(failure)
                count += samples
        print(kind, count, "battles", round(time.perf_counter()-start, 2), "s", flush=True)
        stats["profiles"][kind] = count
    comparisons = controls(db, cs, engine, opponents, all_cards)
    if stress:
        stats["stress"] = stress_cases(db, engine, opponents, all_cards)
    engine.close_idle_worker()
    print("Opening HP vs preset", hp_changes)
    print("Seeded comparisons", comparisons)
    stats.update(unverified=errors, opening_hp_changes=hp_changes, controls=comparisons)
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path, help="Extracted BepInEx/BazaarCoach directory")
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--stress", action="store_true",
                        help="Add 4608 battles against Surly Mechanic, Fairy Circle and Thug")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if not 1 <= args.samples <= 64:
        parser.error("Use 1–64 trials")
    app = args.app or args.game/"BepInEx/BazaarCoach"
    result = audit(args.game.resolve(), app.resolve(), args.samples, args.stress)
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print("Unverified:", len(result["unverified"]), flush=True)
    sys.exit(1 if result["unverified"] else 0)
