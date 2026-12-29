"""Check aura dependencies via actual client templates and the battle worker's damage timeline."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys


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
              AND json_extract(CAST(Data AS TEXT),'$.Type') IN ('Item','Skill')""", (name,)).fetchone()
        if not row:
            raise ValueError("Missing card: " + name)
        return cs._record(row[0])

    def card(name, tier=None, enchant=None, **observed):
        data = template(name)
        return dict(id=name, name=name, owner="player", type=data["Type"], template=data["Id"],
                    tier=tier or data["StartingTier"], enchant=enchant, section="Hand",
                    tags=list(data.get("Tags") or []), attributes=observed)

    def opening_order():
        from copy import deepcopy
        from unittest.mock import patch
        import timing_combat
        import placements
        import placement_effects
        # Two passive effects on the same priority. Reading the shield before
        # versus after its source fires is observable even without a cooldown.
        cards=[card("Life Preserver"),card("Katana")]
        boards=[[("Life Preserver",0),("Katana",2)],[("Katana",0),("Life Preserver",2)]]
        for c,(_,slot) in zip(cards,boards[0],strict=True):
            c.update(socket=f"Socket_{slot}",size="Medium",attributes={"CooldownMax":0})
        state=dict(run=dict(day=3,hour=3),state=dict(selection=[]),cards=cards,
                   player=dict(hero="Vanessa",attributes=dict(Level=5,HealthMax=500)))
        enemy=dict(name="target",hp=1000,hero="Common",attrs={},monster=False,cards=[])
        p=deepcopy(engine.request(state,boards,[enemy],[]))
        for c in cards:
            rec=p["templates"][c['template']]
            rec["Tiers"]["Bronze"]["Attributes"]["CooldownMax"]=0
            rec["Tiers"]["Bronze"]["AbilityIds"]=["0"]
            effect=rec["Abilities"]["0"]
            effect.update(Priority="Medium",Trigger={"$type":"TTriggerOnFightStarted","CombatType":None})
        effect["Action"]["ReferenceValue"]={"$type":"TReferenceValuePlayerAttribute","AttributeType":"Shield",
            "Target":{"$type":"TTargetPlayerRelative","TargetMode":"Self","Conditions":None},
            "DefaultValue":0.0,"Modifier":None}
        rows=timing_combat.run(engine,[dict(p,limit=150,layoutIndex=i) for i in range(2)])
        assert [r["hp"] for r in rows]==[990,1000]
        with patch("client_text.record",side_effect=lambda c:p["templates"][c["template"]]):
            key=placement_effects.make_key(state,{c["id"]:2 for c in cards})
            assert key(boards[0])!=key(boards[1])
            offered=placements.generate(state,64)["layouts"]
            assert all(list(map(list,b)) in offered for b in boards)
    opening_order()

    def force_use_order():
        # Real Piano grants Friend to Clamera. Frog Hollow should hear the
        # forced use as well as the natural one. Removing Piano is a control.
        import timing_combat
        requests=[]
        for natural,piano in ((True,True),(False,True),(False,False)):
            names=(["Piano"] if piano else [])+["Clamera","Frog Hollow"]
            roster, positions=[],{}
            slot=0
            for name in names:
                entry=card(name)
                entry.update(socket=f"Socket_{slot}",size=template(name)["Size"])
                roster.append(entry)
                positions[name]=slot
                slot+={"Small":1,"Medium":2,"Large":3}[entry["size"]]
            enemy=dict(name="target",hp=10000,hero="Common",attrs={},monster=False,
                       cards=[] if natural else [dict(id="enemy",type="Item",tier="Bronze",
                                                      template=template("Katana")["Id"],slot=0)])
            state=dict(run=dict(day=4,hour=2),state=dict(selection=[]),cards=roster,
                       player=dict(hero="Vanessa",attributes=dict(Level=8,HealthMax=10000)))
            p=engine.request(state,[positions],[enemy],[])
            requests.append(dict(p,limit=7400 if natural else 2600,layoutIndex=0))
        for i,r in enumerate(timing_combat.run(engine,requests)):
            when=7000 if i==0 else 2100
            fires=[e['Ms'] for e in r['events'] if e['Kind']=='use' and e['Detail']=='Clamera']
            edges=[e for e in r['edges'] if e['Source']['Name']=='Frog Hollow']
            poison=[(e['Ms'],e['Amount']) for e in edges if e['Detail']=='Poison']
            heals=[(e['Ms'],e['Amount']) for e in edges if e['Kind']=='heal-requested']
            assert fires==[when] and poison==([(when,2)] if i<2 else []) and heals==(
                [(when,20)] if i<2 else []),(i,fires,poison,heals)
    force_use_order()

    def run(cards, *orders, enemy_cards=(), expect_warning=None):
        layouts = []
        for order in orders or [range(len(cards))]:
            board, slot = {}, 0
            for i in order:
                c = cards[i]
                if c["type"] == "Item":
                    board[c["id"]] = slot
                    slot += {"Small": 1, "Medium": 2, "Large": 3}[template(c["name"])["Size"]]
            layouts.append(board)
        for c in cards:
            c["socket"] = "Socket_" + str(layouts[0].get(c["id"], 0))
        state = dict(run=dict(day=6, hour=1), state=dict(selection=[]), cards=cards,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=10000, Level=8)))
        # Use enemy presets when testing opening health so the player-only
        # snapshot calibration cannot hide an incorrect hero aura.
        slot = 0
        for c in enemy_cards:
            c.update(owner="enemy", slot=slot)
            if c["type"] == "Item":
                slot += {"Small": 1, "Medium": 2, "Large": 3}[template(c["name"])["Size"]]
        target = dict(name="Target", hp=100000, hero="Common", attrs={}, monster=False, cards=enemy_cards)
        warnings = []
        packet = engine.request(state, layouts, [target], warnings)
        with engine.worker(packet, warnings) as send:
            rows = send(dict(pairs=[[i, 0] for i in range(len(layouts))],
                             samples=2, seed=42, benchmark=True, timeline=True))
        if expect_warning and len(warnings) == 1 and expect_warning in warnings[0]:
            warnings.clear()
        elif expect_warning:
            raise AssertionError((expect_warning, warnings))
        if warnings or len(rows) != len(layouts):
            raise AssertionError((warnings, rows))
        for i, row in enumerate(rows):
            if (row["layout"] != i or row["errors"] or row["unsupported"]
                    or len(row["timelines"]) != 2 or not all(row["timelines"])):
                raise AssertionError(row)
        return rows[0] if enemy_cards else [r["timelines"] for r in rows]

    def expect(label, actual, wanted):
        if actual != wanted:
            raise AssertionError((label, actual, wanted))

    try:
        # Master Diver grants Aquatic to the leftmost item. Obsidian makes
        # every cast of Dive Weights visible on the actual damage timeline.
        box = card("Lockbox")
        box["tags"].append("Aquatic")
        weights = card("Dive Weights", enchant="Obsidian", AmmoMax=6, CooldownMax=6300,
                       FlatCooldownReduction=1000, PercentCooldownReduction=10)
        rows = run([box, weights, card("Star Chart"), card("Bladed Hoverboard"),
                    card("Master Diver (Skill)")],
                   [0, 1, 2, 3],  # One granted Aquatic, plus Star Chart.
                   [0, 2, 1],     # No Aquatic, only Star Chart.
                   [0, 1, 3],     # Granted Aquatic on left, native Aquatic on right.
                   [2, 0, 1, 3],  # Lockbox lost Aquatic, only the right still counts.
                   [2, 3, 1, 0])  # Native Aquatic on left only.
        for lines, first in zip(rows, [6300, 7200, 6000, 7000, 7000]):
            for line in lines:
                expect("Dive Weights first use", line[0], first)
        for line in rows[0]:
            expect("six ammo plus one cast", line[:14:2], [6300 + i * 250 for i in range(7)])
            if line[14] <= 8050:
                raise AssertionError(("unexpected eighth cast", line[:16]))

        # The helmet grants Aquatic only in combat. The shop does not yet
        # show the discount, and it must disappear when the helmet leaves.
        rows = run([card("Diving Helmet"), card("Lockbox"),
                    card("Dive Weights", enchant="Obsidian", FlatCooldownReduction=0, CooldownMax=8000)],
                   [0, 1, 2], [1, 2])
        for lines, first in zip(rows, [7000, 8000]):
            for line in lines:
                expect("combat-only neighbor tag", line[0], first)

        # A stale display above the cooldown floor at 100% reduction
        # cannot be explained by a permanent cooldown modifier.
        rows = run([card("Katana", PercentCooldownReduction=100, CooldownMax=4000),
                    card("Star Chart")], [0, 1], [0], expect_warning="冷却与牌面不符")
        expect("no phantom cooldown after removing chart", rows[1][0][0], 1000)
        # A legitimate permanent change (2s -> 3s) does survive the move.
        rows = run([card("Katana", PercentCooldownReduction=10, CooldownMax=2699),
                    card("Star Chart")], [0, 1], [0])
        expect("permanent cooldown after removing chart", rows[1][0][0], 3000)

        # Fire Claw is left of a late-firing dragon. The dragon's burn
        # derives from its 6 damage, and contributes another 3 to the claw.
        rows = run([card("Fire Claw", CritChance=0), card("Dragon Whelp", DamageAmount=6)],
                   [0, 1], [1, 0], [0])
        for lines, burn in zip(rows, [13, 13, 10]):
            for line in lines:
                expect("same-stat aggregate after conversion", line[:2], [6500, burn])

        # The skill that counts Friends is listed before either tag grant.
        rows = run([card("Shuriken", CritChance=0), card("Beautiful Friendship"),
                    card("Friend of the Sea (Skill)"), card("Master Diver (Skill)")])
        for line in rows[0]:
            expect("Aquatic -> Friend -> weapon buff", line[1::2], [20, 40, 60])

        # Thug's weapon deals 80 + 40 and applies 10% of the final hit as poison.
        strength = card("Strength (Skill)", "Diamond")
        rows = run([card("Brass Knuckles", "Gold", "Toxic", CritChance=0), strength])
        for line in rows[0]:
            expect("Strength -> damage -> poison", line[:4], [5000, 120, 6000, 132])

        # Atlatl gets (1 + 40) * 2 damage, reducing 12s by 82% to 2160ms,
        # with the first use on the next 50ms tick.
        rows = run([card("Atlatl", enchant="Obsidian", CritChance=0), strength])
        for line in rows[0]:
            expect("add -> multiply -> cooldown", line[:2], [2200, 82])

        # A later item, then the same item on the left. Both should grant
        # 20 crit before the blade converts crit into damage and damage into poison.
        rows = run([card("Scalpel", enchant="Toxic", CooldownMax=4500),
                    card("Star Chart"), strength], [0, 1], [1, 0])
        expect("left and right Star Chart", rows[0], rows[1])
        for line in rows[0]:
            expect("crit -> damage -> poison", line[:4], [4500, 70, 5000, 77])
        # Hero auras can read a buffed card, and a card can read a hero stat
        # before a second hero aura sums the newly computed damage.
        def enemy(*cards):
            return run([card("Shuriken", "Diamond", CritChance=0)], enemy_cards=cards)

        row = enemy(card("Brass Knuckles", "Gold", "Toxic"), card("Strength (Skill)", "Diamond"), card("Swole"))
        expect("Strength -> damage -> Swole", row["opening_hp"], 100120)
        row = enemy(card("Ring King Gauntlets"), card("Swole"))
        expect("income -> damage -> Swole", row["opening_hp"], 100001)
        row = enemy(card("Pawn Shop", enchant="Golden"))
        expect("golden value -> max health", row["opening_hp"], 100060)

        # Shuriken lands at 8s. Each non-weapon grants 3 regeneration on
        # each of the remaining 21 ticks before the 30s cutoff.
        for count in (1, 2):
            hand = [card("Lockbox"), card("Star Chart")][:count]
            row = enemy(*hand, card("Healthy Lifestyle"))
            expect("non-weapons -> regen -> health", row["enemy_hp"], 100000 - 360 + 21 * 3 * count)
        print("Aura order passed: tags, position, multicast, damage, poison, multipliers, max HP and regen")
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
