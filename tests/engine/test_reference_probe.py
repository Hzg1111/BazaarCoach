"""Optimized screening must return the same paired finalists as a full probe."""
from pathlib import Path
from random import Random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/engine"))
import lineup_compare as lc
import reference_probe as rp
import simulation


def battle(i, e, times, **overrides):
    return dict(dict(layout=i, enemy=e, hp=100, enemy_hp=0, ms=1000, outcomes="W"*len(times),
                     crits=0, shield=0, errors=[], unsupported=[], storm=0,
                     offense=500, hits=[500]*len(times), times=times, killMs=sum(times)/len(times)),
                **overrides)


class ProbeTests(unittest.TestCase):
    def test_pve_noisy_fastest_does_not_hide_a_reliable_tie(self):
        rows = [battle(i, 0, [1000]*16, ms=ms, outcomes=outcomes)
                for i, (ms, outcomes) in enumerate([(8000, "W"*8+"L"*8),
                                                      (7000, "W"*15+"L"), (6000, "L"+"W"*15)])]
        for ms in (6000, 8000):
            rows[2]["ms"] = ms
            report = simulation._report(dict(index=3, hp=300, name="test"), rows, ["orig","a","b"])
            self.assertEqual(report["recommended"], 1)
            self.assertEqual(report["results"][1]["win_pct"], 93.75)

    def test_cache_extends_seeds_and_maps_layout_by_actual_items(self):
        cache = rp.ReferenceCache()
        boards = [[("a", 0)], [("b", 1)]]
        events = []
        def run(batch):
            events.append((batch["samples"], batch["seed"], len(batch["pairs"])))
            return [battle(i, e, [batch["seed"] + 7919*n for n in range(batch["samples"])])
                    for i, e in batch["pairs"]]
        batch = dict(pairs=[(0,2)], seed=100, samples=2, benchmark=True)
        cache.training(batch, boards, 1000, run)
        cache.training(dict(batch, samples=6), boards, 1000, run)
        out = cache.training(dict(batch, samples=6, pairs=[(1,2)]), boards[::-1], 1000, run)
        self.assertEqual(out[0]["layout"], 1)
        self.assertEqual(out[0]["times"], [100+7919*i for i in range(6)])
        self.assertEqual(events, [(2,100,1),(4,15938,1)])
        cache.training(dict(batch, targetHp=1250), boards, 1000, run)
        cache.training(dict(batch, seed=321), boards, 1000, run)
        self.assertEqual(len(events), 4)
        cache.fetch(batch, boards, run)
        cache.fetch(batch, boards, run)
        self.assertEqual(len(events), 5)

    def test_screen_does_not_change_weapon_tie_break_or_selected_boards(self):
        for trial in range(30):
            rng = Random(424+trial)
            count = 80
            boards = [[("a",0),("b",1)], [("b",0),("a",1)], [("a",0),("c",1)]]
            boards.extend([[(str(i),1)] for i in range(3,count)])
            families = [(i, i%9) for i in range(count)]
            speeds = [500 if i<4 else 1000 if i in (4,9) else 2000 if i<22 else 3000 for i in range(count)]
            weapons = [1 if i in (4,9) or i>=22 else 2 for i in range(count)]
            opponents = [0,1,2]
            if trial:
                speeds = [rng.randrange(1,12)*250 for _ in boards]
                weapons = [rng.randrange(4) for _ in boards]
            lost = {rng.randrange(1,count) for _ in range(13)} if trial else set()
            if trial % 4 == 1:
                lost.add(0)
            def compare(fast):
                trace = []
                def run(batch):
                    if batch["seed"]!=1:
                        trace.append(batch["pairs"])
                    n = batch["samples"]
                    return [battle(i,e,[speeds[i]]*n,outcomes=("L" if i in lost and e==0 else "W")*n)
                            for i,e in batch["pairs"]]
                def references(indices):
                    return run(dict(pairs=[(i,e) for i in indices for e in opponents], seed=1, samples=2))
                def preview(rows, groups):
                    return (rp.screen(references, rows, groups, boards, families, weapons, 2)
                            if fast else references(range(count)))
                comparison = lc.compare(run, list(map(str,range(count))), opponents, 16, 2, 1,
                                        preview, weapons, boards, {}, families=families)
                return trace, comparison
            a, b = compare(True), compare(False)
            self.assertEqual(a, b)
            if not trial:
                self.assertIn([4,3], a[0][0])

    def test_partial_profiles_use_a_strict_lower_bound(self):
        boards = [[("base",0),("part",1)]]+[[("x"+str(i),0)] for i in range(1,80)]
        families = [(i,i) for i in range(80)]
        def references(indices):
            return [battle(i,0,[1000]*2) for i in indices]
        def first(rows):
            return rows[:24]
        def proof(rows,costs):
            return rp.profile_bound(references,rows,costs,boards,families,None,2)
        def measure(fast):
            rows = [battle(i,1,[1000 if i<24 else 5000]*2) for i in range(80)]
            calls = []
            def run(batch):
                calls.append(len(batch["pairs"]))
                return [battle(i,e,[0 if i==24 else 1000]*2) for i,e in batch["pairs"]]
            lc._profiles(rows, 1000, 2, dependent=set(range(80)), run=run, seed=7,
                         bound=(first, proof) if fast else None)
            return rows, sum(calls)
        fast, nf = measure(True)
        full, n = measure(False)
        self.assertLess(nf, n)
        self.assertEqual(fast[24]["profile_ms"], 1000)
        for a,b in zip(fast,full):
            if a.get("screened"):
                self.assertGreater(b["profile_ms"], 1000)
            else:
                self.assertEqual(a,b)
