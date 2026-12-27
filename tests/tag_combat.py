"""Verify that moving a tag-granting item does not change how other layouts are scored."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def check(game, app, worker=None):
    source = Path(__file__).resolve().parents[1] / "src/engine" if worker else app / "engine"
    sys.path.insert(0, str(source))
    import battle_engine as engine
    import card_stats as cs

    cs._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    if worker:
        engine.PWSH = app / "runtime/pwsh/pwsh.exe"
        engine.HOME = worker.parent
        engine.WORKER = worker
    engine.dependencies()
    db = cs._database()
    require(db is not None, "Client database unavailable")

    @lru_cache(maxsize=None)
    def template(name, kind):
        row = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.Type')=?
              AND json_extract(CAST(Data AS TEXT),'$.InternalName')=?""", (kind, name)).fetchone()
        require(row, f"Missing {kind} template: {name}")
        return cs._record(row[0])

    # Same three items in every snapshot. Piano can grant Friend to a neighbour
    # in either inventory. Beautiful Friendship counts only Friends in hand.
    solo = {"rose": 4}
    adjacent = {"rose": 4, "piano": 5}
    stored_pair = {"dart": 0}
    together = {"dart": 0, "rose": 4}
    targets = [solo, adjacent, stored_pair, together]
    dummy = dict(name="Target", hp=100000, hero="Common", attrs={}, monster=False, cards=[])

    def run(baseline, permanent=False):
        def card(key, name, tier, slot, *, damage=None, friend=False, enchant=None, kind="Item"):
            data = template(name, kind)
            tags = list(data.get("Tags") or [])
            if enchant:
                tags.extend(data["Enchantments"][enchant].get("Tags") or [])
            require("Friend" not in tags or kind == "Skill", f"Check native tags for {name}")
            if friend:
                tags.append("Friend")
            section = "Hand" if key in baseline or kind == "Skill" else "Stash"
            return dict(id=key, owner="player", template=data["Id"], name=name, type=kind,
                        section=section, socket=f"Socket_{slot}", tier=tier, tags=tags,
                        enchant=enchant, attributes={} if damage is None else {"DamageAmount": damage})

        # Obsidian grants Weapon and 10 damage to Black Rose. Silver Beautiful
        # Friendship adds 5 to each fielded weapon per fielded Friend. The
        # synthetic permanent Friend on Shuriken has no aura donor in any state.
        cards = [
            card("rose", "Black Rose", "Gold", 4, damage=15 if baseline == adjacent else 10,
                 friend=baseline != solo, enchant="Obsidian"),
            card("piano", "Piano", "Gold", 5),
            card("dart", "Shuriken", "Bronze", 0, friend=permanent,
                 damage=20 if permanent and "dart" in baseline else 15),
            card("skill", "Beautiful Friendship", "Silver", 0, kind="Skill"),
        ]
        state = dict(run=dict(day=6, hour=1), state=dict(selection=[]), cards=cards,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=900, Level=5)))
        warnings = []
        packet = engine.request(state, [baseline, *targets], [dummy], warnings)
        with engine.worker(packet, warnings) as send:
            rows = send(dict(pairs=[[i, 0] for i in range(1, len(targets)+1)],
                             seed=42, samples=4, benchmark=True))
        require(not warnings and len(rows) == len(targets), (warnings, rows))
        for row in rows:
            require(not row["errors"] and not row["unsupported"] and "X" not in row["outcomes"], row)
        return rows

    def crit_from_stash(stack):
        # Same weapon at the same slot, either originally on the board or
        # selected from stash. A carried skill must affect them identically.
        def card(key, name, kind, tier, section, attrs):
            data = template(name, kind)
            return dict(id=key, owner="player", template=data["Id"], name=name, type=kind,
                        section=section, socket="Socket_0", tier=tier,
                        tags=data.get("Tags") or [], attributes=attrs)

        items = [card("a", "Shuriken", "Item", "Bronze", "Hand", dict(CritChance=stack)),
                 card("b", "Shuriken", "Item", "Bronze", "Stash", dict(CritChance=0)),
                 card("c", "Inexorable", "Skill", "Silver", "", dict(Custom_1=stack))]
        state = dict(run=dict(day=6, hour=1), state=dict(selection=[]), cards=items,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=900, Level=5)))
        warnings = []
        packet = engine.request(state, [{"a": 0}, {"b": 0}], [dummy], warnings)
        with engine.worker(packet, warnings) as send:
            rows = send(dict(pairs=[[0, 0], [1, 0]], seed=42, samples=64, benchmark=True))
        require(not warnings and len(rows) == 2 and all(not x["errors"] and not x["unsupported"]
                                                       for x in rows), (warnings, rows))
        require(rows[0]["hits"] == rows[1]["hits"], "Stash weapon lost accumulated crit")
        return sum(rows[0]["hits"])

    def growth_from_stash(skill, item, stat, metric):
        data = template(item, "Item")
        base = data["Tiers"]["Bronze"]["Attributes"][stat]
        def copy(key, section, value):
            return dict(id=key, owner="player", template=data["Id"], name=item, type="Item",
                        section=section, socket="Socket_0", tier="Bronze",
                        tags=data.get("Tags") or [], attributes={stat:value})
        growth = template(skill, "Skill")
        cards = [copy("a","Hand",base+11), copy("b","Stash",base),
                 dict(id="c", owner="player", template=growth["Id"], name=skill, type="Skill",
                      tier="Gold", attributes={"Custom_1":11})]
        state = dict(run=dict(day=6, hour=1), state=dict(selection=[]), cards=cards,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=900, Level=5)))
        warnings = []
        packet = engine.request(state, [{"a":0}, {"b":0}], [dummy], warnings)
        with engine.worker(packet, warnings) as send:
            rows = send(dict(pairs=[[0,0],[1,0]], seed=42, samples=2, benchmark=True))
        require(not warnings and all(not r["errors"] and not r["unsupported"] for r in rows),
                (skill, warnings, rows))
        require(rows[0][metric] == rows[1][metric] > 0, (skill, rows))

    def toxic_blowgun(displayed):
        data = template("Blowgun", "Item")
        attrs = {"DamageAmount": 52}
        if displayed:
            attrs["PoisonApplyAmount"] = 104
        gun = dict(id="gun", owner="player", template=data["Id"], name="Blowgun", type="Item",
                   tier="Gold", section="Hand", socket="Socket_0", tags=data["Tags"],
                   enchant="Toxic", attributes=attrs)
        state = dict(run=dict(day=11, hour=2), state=dict(selection=[]), cards=[gun],
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=5000, Level=13)))
        warnings = []
        packet = engine.request(state, [{"gun": 0}], [dummy], warnings)
        with engine.worker(packet, warnings) as send:
            row = send(dict(pairs=[[0, 0]], seed=42, samples=16, benchmark=True))[0]
        require(not warnings and not row["errors"] and not row["unsupported"], (warnings, row))
        return row["hits"]

    try:
        require(toxic_blowgun(True) == toxic_blowgun(False), "Double poison fitted as permanent gain")
        print("Toxic Blowgun converged with and without the displayed doubled poison")
        require(crit_from_stash(8) > crit_from_stash(2), "Accumulated skill crit did not apply")
        print("Accumulated skill crit matches in hand and stash across 64 paired seeds")
        growth_from_stash("Augmented Weaponry", "Katana", "DamageAmount", "offense")
        growth_from_stash("Augmented Defenses", "Pearl", "ShieldApplyAmount", "shield")
        print("Accumulated skill damage and shield follow replacements from stash")
        reference = run(solo)
        hand = run(adjacent)
        stash = run(stored_pair)
        permanent = run(stored_pair, permanent=True)
        damage = [row["offense"] for row in reference]
        require(0 < damage[0] < damage[1] and damage[3] == damage[0] + damage[2],
                ("Check Piano and Black Rose effects", damage))
        for label, rows in (("hand", hand), ("stash", stash)):
            require(rows == reference, ("Piano Friend persisted from " + label, damage,
                                        [row["offense"] for row in rows]))
        # The extra Friend is still valid after a move and benefits both
        # weapons. A fix that simply drops every observed tag fails here.
        require(permanent[2]["offense"] > damage[2] and
                permanent[3]["offense"] > permanent[2]["offense"] + damage[0],
                "Permanent Friend or Obsidian Weapon tag lost")
        print("Piano, stash, Obsidian and permanent Friend checks passed", damage)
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
