"""Offline destruction, reactive repairs and freeze tests using client templates."""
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

    def cards(names, side):
        slot = 0
        out = []
        for i, name in enumerate(names):
            enchant = None
            if name == "Radiant Shuriken":
                name, enchant = "Shuriken", "Radiant"
            t = template(name)
            card = dict(id=side + str(i), name=name, template=t["Id"], tier=t["StartingTier"],
                        type=t["Type"], slot=slot, enchant=enchant, tags=t.get("Tags") or [],
                        owner=side, section="Hand", socket=f"Socket_{slot}", attributes={})
            out.append(card)
            if t["Type"] == "Item":
                slot += {"Small": 1, "Medium": 2, "Large": 3}[t["Size"]]
        return out

    plain = ("Shuriken",)
    immune = ("Radiant Shuriken",)
    two = ("Shuriken", "Shuriken")
    repaired = ("Shuriken", "It Still Works")

    def expect(mine, opponents, field, expected, long_freeze=False):
        hand = cards(mine, "player")
        if long_freeze:
            # The previous freeze is still running when the next one lands.
            next(c for c in hand if c["name"] == "Snow Wisp")["attributes"]["FreezeAmount"] = 6000
        state = dict(run=dict(day=6, hour=1), state=dict(selection=[]), cards=hand,
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=9000, Level=8)))
        layout = {c["id"]: c["slot"] for c in hand if c["type"] == "Item"}
        enemies = [dict(name="Target", hp=100000, hero="Common", attrs={}, monster=False,
                        cards=cards(names, "enemy")) for names in opponents]
        warnings = []
        packet = engine.request(state, [layout], enemies, warnings)
        with engine.worker(packet, warnings) as send:
            rows = send(dict(pairs=[[0, i] for i in range(len(enemies))],
                             samples=4, seed=42, benchmark=True))
        if len(rows) != len(expected) or any(r["errors"] or r["unsupported"] for r in rows):
            raise AssertionError((mine, rows))
        for row, value in zip(rows, expected):
            if row[field] != value or (field == "offense" and row["hits"] != [value] * 4):
                raise AssertionError((mine, opponents[row["enemy"]], field, value, row))

    try:
        # Ice Bomb disables itself at 4s. Lightning Rod deals 25 per
        # performed freeze, including a cast resisted by a Radiant target.
        # The two skills must restore the triggering item exactly twice / once.
        bomb = ("Ice Bomb", "Lightning Rod")
        for skill, hits in [((), 1), (("Master Mechanic",), 3), (("It Still Works",), 2)]:
            expect(bomb + skill, [plain, immune, ()], "offense", [25 * hits, 25 * hits, 0])
        # Salvage Yard repairs every 6s. Five self-destructions in 30s, even
        # against a Radiant enemy. Each should generate 75 shield.
        yard = bomb + ("Salvage Yard",)
        expect(yard, [plain, immune], "defense", [375, 375])
        # The opponent's repair skill can bring its own item back for a second
        # Harpoon hit. A repair skill on the attacking side must not do so.
        expect(("Harpoon", "Salvage Yard", "Master Mechanic"),
               [plain, immune, two, repaired], "defense", [75, 0, 150, 150])
        # Harpoon removes a plain target at 6s. Radiant survives all seven casts.
        expect(("Harpoon", "Snow Wisp", "Lightning Rod"),
               [plain, immune, two, repaired], "offense", [25, 175, 50, 50])
        expect(("Snow Wisp", "Lightning Rod"), [plain, immune], "offense", [175, 175],
               long_freeze=True)
        print("Destruction, repair ownership, last target, Radiant and repeated freeze passed")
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
