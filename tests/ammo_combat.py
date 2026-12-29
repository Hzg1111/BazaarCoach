"""Regression checks for opening ammo, mid-fight enchantments, reload and auras."""
import argparse
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import sys
from timing_combat import run

def check(game, app, worker):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/engine"))
    import battle_engine as engine
    import card_stats

    card_stats._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.PWSH = app / "runtime/pwsh/pwsh.exe"
    engine.WORKER = worker
    engine.HOME = worker.parent
    engine.dependencies()
    db = card_stats._database()

    @lru_cache(None)
    def template(name, kind):
        key, = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
            AND json_extract(CAST(Data AS TEXT),'$.Type')=?""", (name, kind)).fetchone()
        return card_stats._record(key)

    def card(name, slot, kind="Item", **attributes):
        data = template(name, kind)
        return dict(id=name, name=name, owner="player", type=kind, section="Hand" if kind=="Item" else "",
                    tier=data["StartingTier"], template=data["Id"], socket=f"Socket_{slot}",
                    tags=data.get("Tags", []), attributes=attributes)

    def packet(items, layout=None):
        original = {c['id']: int(c['socket'][-1]) for c in items if c['type']=='Item'}
        state = dict(run=dict(day=7, hour=5), state=dict(selection=[]), cards=items,
                     player=dict(hero='Vanessa', attributes=dict(HealthMax=2000, Level=8)))
        w = []
        p = engine.request(state, [original, layout or original], [], w)
        engine.add_training_target(p, dict(level=3, hp=90000))
        assert not w, w
        return p

    # A 3-round permanent upgrade, a leftmost skill, and a real permanent
    # shield gain must all survive a move. The shop can show an empty doll.
    def doll(remaining, extra=0):
        attrs = dict(AmmoMax=11, ShieldApplyAmount=20 + extra + 5 * (remaining or 0))
        if remaining is not None:
            attrs['Ammo'] = remaining
        item = card('Nesting Doll', 0, **attrs)
        skill = card('Frontal Shielding', 0, 'Skill')
        skill['tier'] = 'Silver'
        return dict(packet([item, skill]), limit=6050)

    dolls = run(engine, [doll(0), doll(5), doll(11), doll(None), doll(0, 17)])
    for i, trial in enumerate(dolls):
        shields = [e['Amount'] for e in trial['edges'] if e['Kind']=='shield']
        expected = [70, 65, 60] if i != 4 else [87, 82, 77]
        assert shields == expected, (i, shields, trial['events'][:12])

    def heirlooms(value, doubled):
        # Trader is already included in the visible SellPrice. Master
        # Salesman applies its multiplier only when the fight begins.
        items = [card("Heirlooms", 0, SellPrice=value, ShieldApplyAmount=2*value),
                 card("Trader", 0, "Skill")]
        if doubled:
            items.append(card("Master Salesman", 0, "Skill"))
        return dict(packet(items), limit=4100)

    prices = run(engine, [heirlooms(2, False), heirlooms(2, True), heirlooms(8, True)])
    for trial, expected in zip(prices, [4, 8, 32]):
        shields = [e['Amount'] for e in trial['edges'] if e['Kind']=='shield']
        assert shields == [expected], (expected, shields)

    def combat(p):
        warnings = []
        with engine.worker(p, warnings) as send:
            result = send(dict(pairs=[[0,0],[1,0]], samples=3, seed=987, benchmark=True, timeline=True))
        assert not warnings and all(not x['errors'] and not x['unsupported'] for x in result), (warnings, result)
        return [row['timelines'] for row in result]

    def damage(remaining, extra=0):
        # Loaded Fury grants +2 per current ammo across the hand.
        # Tommoo Gun also reads its own ammo. Remove the second ammo item.
        n=remaining + 1
        a=card('Tommoo Gun',0, Ammo=remaining, AmmoMax=50, DamageAmount=remaining + 2*n + extra)
        b=card('Rifle',1, Ammo=1, AmmoMax=1, DamageAmount=20 + 2*n)
        p=packet([a,b,card('Loaded Fury',0,'Skill')], {'Tommoo Gun':0})
        with engine.worker(p,[]) as send:
            preview=send(dict(inspect=[0,1]))
        assert all(not r["unsupported"] for r in preview)
        totals=[next(c["damage"] for c in r["stats"] if c["slot"]==0) for r in preview]
        assert totals==[152+extra,150+extra],("Opening ammo preview",remaining,totals)
        return combat(p)

    def multishot(remaining):
        a = card('Shuriken',0, Ammo=remaining, AmmoMax=4, Multicast=remaining)
        b = card('Dive Weights',1, Ammo=remaining, AmmoMax=5, Multicast=remaining+1)
        c = card('Cannonball',2)
        return combat(packet([a,b,c], {'Shuriken':0,'Dive Weights':1}))

    # Exercise the actual TActionCardEnchantRandom path. Use two targets so
    # the enchanter cannot miss the weapon, and fix only the random draw.
    # In a recorded fight Sparkler emptied at 8 s, gained Turbo at 12 s and
    # never fired again through 24.5 s. An enchant is not a reload.
    def bedazzled(name, tier, delay, limit, extra=False, **attrs):
        weapon = dict(card(name, 0, Ammo=0, **attrs), tier=tier)
        tool = dict(card('Bedazzler', 3, CooldownMax=delay), tier='Diamond')
        items = [weapon, tool]
        if extra:
            # A real reload should still make the newly enchanted card usable.
            items.append(card('Ramrod', 1, CooldownMax=14000))
        p = deepcopy(packet(items))
        action = p['templates'][tool['template']]['Abilities']['0']['Action']
        assert action['$type'] == 'TActionCardEnchantRandom'
        action['Enchantments'] = [opt for opt in action['Enchantments'] if opt['Enchantment']=='Turbo']
        assert action['Enchantments']
        return dict(p, limit=limit, inspectInventory=['Ammo','AmmoMax','HasteAmount'])

    def enchant_cases():
        results = run(engine, [
            bedazzled('Sparkler','Bronze',12000,24550),
            bedazzled('Sparkler','Bronze',6000,7000),
            bedazzled('Shuriken','Gold',12000,22000),
            bedazzled('Torpedo','Gold',12000,22000),
            bedazzled('Dive Weights','Silver',12000,24000,CooldownMax=4000),
            bedazzled('Sparkler','Bronze',12000,16000,extra=True),
        ])
        for test, (label, expected, capacity, left) in zip(results, [
                ('empty Sparkler',6,2,0), ('partial Sparkler',3,2,1),
                ('Shuriken',5,5,0), ('Torpedo',1,1,0), ('Dive Weights',14,4,0),
                ('actual reload',9,2,1)
        ], strict=True):
            c = test['inventory']['Hand-0']
            assert (c['HasteAmount'] or 0)>0, (label, 'Turbo never applied', c)
            uses = [e['Ms'] for e in test['events'] if e['Kind']=='use' and
                    e['Side']==0 and e['Slot']==0]
            assert (len(uses),c['AmmoMax'],c['Ammo']) == (expected,capacity,left), (label,uses,c)
        print("Passed Bedazzler: empty and partial ammo, Shuriken, Torpedo, Dive Weights, real Ramrod reload")

    try:
        enchant_cases()
        empty = damage(0)
        assert empty==damage(17)==damage(50), "Ammo persisted as a damage offset"
        assert empty[0]!=empty[1] and empty[1][0][1]==147, empty[1][0]
        assert damage(0, 12)[1][0][1]==159, "Lost permanent damage"
        with_capacity, without_capacity = multishot(0)
        assert [with_capacity,without_capacity]==multishot(3), "Ammo persisted in multicast"
        assert with_capacity != without_capacity, "Capacity remains after removing Cannonball"
        print("Passed empty, partial and full ammo, sell/bench, ammo-scaled shield, damage, multicast and permanent bonuses")
    finally:
        engine.close_idle_worker()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game',type=Path,required=True)
    parser.add_argument('--app',type=Path)
    parser.add_argument('--worker',type=Path)
    args=parser.parse_args()
    game=args.game.resolve()
    app=args.app.resolve() if args.app else game/'BepInEx/BazaarCoach'
    check(game,app,args.worker.resolve() if args.worker else app/'engine/battle/CoachBattle.dll')
