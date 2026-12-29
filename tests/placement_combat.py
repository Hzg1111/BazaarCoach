"""Independently enumerate full-board single moves and play every merged member."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
from math import lcm
from pathlib import Path
import sys
from unittest.mock import patch


def check(game, app, worker):
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root/"src/engine"), str(root/"tests/engine")]
    import battle_engine as be
    import card_stats
    import placement_effects
    import simulation
    from test_tempo_search import oracle

    card_stats._ARCHIVE = game/"TheBazaar_Data/StreamingAssets/GameData.db.zip"
    be.MANAGED = game/"TheBazaar_Data/Managed"
    be.PWSH = app/"runtime/pwsh/pwsh.exe"
    be.HOME, be.WORKER = worker.parent, worker
    be.dependencies()
    db = card_stats._database()

    def template(name):
        key, = db.execute("""SELECT Id FROM cards WHERE json_extract(Data,'$.Type') = 'Item'
                             AND json_extract(Data,'$.InternalName')=?""", (name,)).fetchone()
        return card_stats._record(key)

    def scenario(source, count, expected):
        cards, widths, initial = [], {}, []
        names = ["Narwhal", "Hatchet", "Old Sword", "Chopsticks", source,
                 "Fang", "Haladie", "Rune Axe", "Laser Pistol", "Shard of Obsidian"][:count]
        left = 0
        for i, name in enumerate(names):
            spec = template(name)
            key = f"item{i}"
            widths[key] = {"Small": 1, "Medium": 2}[spec["Size"]]
            initial.append((key, left))
            cards.append(dict(name=name, id=key, type="Item", owner="player", template=spec["Id"],
                              tier=spec["StartingTier"], section="Hand", size=spec["Size"],
                              tags=spec["Tags"], socket=f"Socket_{left}",
                              attributes={} if name == source else dict(DamageAmount=12+i*3)))
            left += widths[key]
        assert left == 10
        cards.append(dict(id="choice", name="Target", type="CombatEncounter"))
        state = dict(run=dict(day=6, hour=3), state=dict(name="Choice", selection=["choice"]),
                     player=dict(hero="Vanessa", attributes=dict(HealthMax=3000, Level=7)), cards=cards)
        foe = dict(index=1, name="Target", hp=500, hero="Common", attrs={}, monster=False,
                   cards=[], unknown=False)
        pool = dict(mode="pve", enemies=[foe], warnings=[])
        # Enumerate *before* using the production key. Replay all raw
        # variants, not just the representatives picked by the search.
        moves = sorted(oracle([k for k, _ in initial], widths))
        assert len(moves) == expected
        raw = [tuple(initial), *moves]
        key_for = placement_effects.make_key(state, widths, [foe])
        keys = {key_for(b) for b in moves} - {key_for(initial)}
        assert 0 < len(keys) < expected, (source, len(keys))
        calls = defaultdict(set)
        launch = be.worker

        @contextmanager
        def trace(packet, warnings, **kw):
            with launch(packet, warnings, **kw) as send:
                def record(batch):
                    rows = send(batch)
                    for row in rows:
                        assert not row["unsupported"] and not row["errors"]
                        layout = packet["layouts"][row["layout"]]
                        calls[batch["samples"]].add(key_for(sorted(layout.items(), key=lambda p:p[1])))
                    return rows
                yield record

        with patch.object(simulation.opponents, "choose", return_value=pool), patch.object(be,"worker",trace):
            report = simulation.simulate(state, limit=512, samples=16, seed=41813, full_probe=True)
        assert not report["warnings"], report["warnings"]
        assert report["microTotal"] == report["microTested"] == len(keys)
        assert keys <= calls[2]
        assert keys & calls[16] and calls[16] <= calls[2]

        notes = []
        packet = be.request(state, raw, [foe], notes)
        hits = {c["id"]:c["attributes"]["DamageAmount"] for c in cards
                if c["name"] not in (source, "Target")}

        def neighbors(board):
            pos = [k for k,_ in board].index("item4")
            assert 0 < pos < len(board)-1
            return board[pos-1], board[pos+1]

        def prove_roll_order(first, board, a, b, opening):
            # Only the two adjacent weapons can crit here. If they fire on
            # the same tick and switch order, one successful draw may land on
            # the other weapon. Their probability law and hit times are equal.
            (x,p), (y,q) = neighbors(first)
            assert [k for k,_ in neighbors(board)] == [y,x]
            # The raw cooldown truncates a percentage (e.g. 2699 ms). Only
            # frame boundaries are observable by the combat loop.
            together = 50 * lcm((opening[p]+49)//50, (opening[q]+49)//50)
            assert together > 0 and a[0] == b[0]
            changes = 0
            for left, right in zip(a[3], b[3], strict=True):
                assert left[::2] == right[::2]
                previous = 0
                for t, u, v in zip(left[::2], left[1::2], right[1::2], strict=True):
                    delta = u-v-previous
                    if delta:
                        assert t % together == 0 and abs(delta)==abs(hits[x]-hits[y]), (t,x,y,delta)
                        changes += 1
                    previous = u-v
            assert changes

        fights = reordered = 0
        for control in (["natural", "guaranteed", "equal"] if source=="Star Chart" else ["natural"]):
            test = deepcopy(packet)
            for item in test["player"]["cards"]:
                if item["id"] not in hits:
                    continue
                if control=="guaranteed":
                    item["overrides"]={"CritChance":100}
                elif control=="equal":
                    item["observed"]["DamageAmount"]=20
            with launch(test, notes, timeout=45) as play:
                rows = play(dict(pairs=[[k,0] for k in range(len(raw))],samples=16,
                                 seed=337452761,benchmark=True,timeline=True))
                opening = play(dict(inspect=list(range(len(raw)))))
            assert not notes and len(rows) == len(raw) == len(opening), notes
            fights += 16*len(rows)
            groups = {}
            for i, (board, row) in enumerate(zip(raw, rows, strict=True)):
                assert row["layout"] == i and not row["errors"] and not row["unsupported"]
                assert opening[i]["layout"] == i and not opening[i]["unsupported"]
                stats = {v["slot"]:v for v in opening[i]["stats"]}
                by_id = {k:(stats[p]["cd"],stats[p]["damage"]) for k,p in board}
                metrics = tuple(row[k] for k in ("outcomes","times","hits","timelines"))
                first, reference, prior = groups.setdefault(key_for(board), (board,metrics,by_id))
                assert by_id == prior, (source,first,board,"opening attributes differ")
                if reference != metrics:
                    assert source=="Star Chart" and control=="natural", (control,first,board)
                    prove_roll_order(first,board,reference,metrics,{p:prior[k][0] for k,p in first})
                    reordered += 1
            assert len(groups) == len(keys)+1
        print(f"PASS {source}: raw={expected}, groups={len(keys)}, "
              f"screened={len(keys & calls[2])}, finalists={len(keys & calls[16])}, "
              f"swapped crit draws={reordered}, independent fights={fights}")

    try:
        scenario("Star Chart", 9, 92)
        scenario("Honing Steel", 10, 117)
    finally:
        be.close_idle_worker()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    game = args.game.resolve()
    app = args.app.resolve() if args.app else game/"BepInEx/BazaarCoach"
    check(game, app, args.worker.resolve() if args.worker else app/"engine/battle/CoachBattle.dll")
