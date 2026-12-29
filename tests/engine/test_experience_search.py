"""Integration invariants of breadth, mechanic proposals and paired confirmation."""
from collections import Counter
from itertools import islice, permutations
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "src" / "engine"), str(HERE)]
import experience
import lineup_compare
import placement_effects
import placements
import reference_probe
from test_tempo_search import oracle


def packed(order, widths=None):
    widths = widths or {}
    result, pos = [], 0
    for k in order:
        if k != "-":
            result.append((k, pos))
        pos += widths.get(k, 1)
    return tuple(result)


class PoolTests(unittest.TestCase):
    def setUp(self):
        self.records = {}
        self.enterContext(patch.object(placements.client_text, "record", lambda c:self.records[c["id"]]))
        self.enterContext(patch.object(experience.position_priors, "edges", return_value=({}, {}, {}, {})))

    def state_for(self, hand="ahbcd", stash="efxy", widths=None):
        cards = []
        for area, order in (("Hand", hand), ("Stash", stash)):
            for k, pos in packed(order, widths):
                w = (widths or {}).get(k, 1)
                attrs = dict(CooldownMax=0 if k=="x" else 3000, DamageAmount=10)
                template = dict(Tiers={"Gold": {}}, Tags=["Weapon"])
                if k == "h":
                    attrs["HasteTargets"] = 1
                    condition = {"$type":"TCardConditionalAttribute", "Attribute":"CooldownMax",
                                 "ComparisonOperator":"GreaterThan", "ComparisonValue":{"$type":"TFixedValue","Value":0}}
                    target = {"$type":"TTargetCardRandom","TargetSection":"SelfNeighbors","Conditions":condition}
                    template["Abilities"] = {"a":{"Action":{"$type":"TActionCardHaste","Target":target}}}
                self.records[k] = template
                cards.append(dict(id=k, name=k, template=k, type="Item", owner="player", tier="Gold",
                                  section=area, socket=f"Socket_{pos}", attributes=attrs,
                                  size=("", "Small", "Medium", "Large")[w]))
        self.state = dict(cards=cards, player=dict(attributes={"Level":5}), state=dict(selection=[]))
        self.inv = placements.Inventory(self.state)
        self.orig = tuple(self.inv.original)
        self.plan = experience.Plan()
        ids = list(dict(self.orig))
        links = placements._links(self.state, ids + self.inv.stash, ids, self.inv.widths)
        self.plan.start(self.state, self.inv, links, lambda b:b)
        self.assertTrue(self.plan.active)
        return self.plan

    def test_guarded_prefix_and_measured_expansions_have_priority(self):
        self.state_for("ahbcdsg", "ifklej")
        import tempo_search
        def probe(boards,indices=None):
            seen = {}
            for i,b in enumerate(boards[:64]):
                seen.setdefault(experience.members(b),i)
            return list(seen.values())[:6]
        with patch.object(placement_effects,"make_key",return_value=lambda b:tuple(map(tuple,b))):
            raw = placements.generate(self.state,512,probe_leaders=probe)
            plan = experience.Plan()
            result = placements.generate(self.state,512,plan=plan,probe_leaders=probe)
        old = list(map(lambda b:tuple(map(tuple,b)),raw["layouts"]))
        latest = list(map(lambda b:tuple(map(tuple,b)),result["layouts"]))
        self.assertEqual(len(latest),512)
        self.assertEqual(old[:64],latest[:64])
        self.assertGreater(raw["expanded"],0)
        for i,b in enumerate(old):
            if tempo_search._replaceable(i,b,dict(old[0])) or experience.members(b)==experience.members(old[0]):
                self.assertIn(b, latest)
        self.assertLessEqual(len(plan.pairs),6)
        self.assertLessEqual(max(Counter(a for a,_,_ in plan.pairs).values(),default=0),2)
        self.assertTrue(all(j!=0 for i,j,_ in plan.pairs))
        self.assertTrue(plan.locked.isdisjoint(plan.changed))

    def test_guard_only_uses_unmeasured_seats_and_reuses_existing_pair(self):
        plan = self.state_for()
        # No expansion seats at the first two depths. A second order of the
        # same cards can still be guaranteed fresh paired measurements.
        parent = self.orig
        child = next(plan._ranked(parent))[0]
        self.assertNotEqual(child,parent)
        pool = dict.fromkeys([parent,child,packed("ahbcf")])
        plan.guard(0, None)
        actual = plan.waves(pool,(),None)
        self.assertEqual(list(actual),list(pool))
        self.assertTrue({0,1}<=plan.required())
        self.assertEqual(plan.changed,set())

    def test_weak_unprobed_roster_can_receive_its_own_original_neighbor(self):
        plan=self.state_for()
        trial=packed("ehbcd")
        best=plan._isolate(trial)
        self.assertIsNotNone(best)
        self.assertEqual(set(dict(best)),set(dict(trial)))
        self.assertIn(plan.rules.targeted(best)["h"],[("e",),("b",)])
        self.assertGreater(plan.rules.score(best),plan.rules.score(trial))

    def test_guarded_breadth_restores_future_duplicate(self):
        p=self.state_for("ahbcd","efxy")
        raw=[self.orig,*map(packed,islice(permutations("ebhcd"),120)),
             *map(packed,islice(permutations("aehcd"),16))]
        fresh=packed("yaxhd")
        raw[131]=fresh
        direct=packed("ahbcf")
        p.guard(64,iter([direct,packed("aabbf"),fresh]))
        p.rules.single={}
        with patch.object(p,"_ranked",side_effect=lambda _:iter(())):
            result=list(p.waves(dict.fromkeys(raw),[direct],None))
        self.assertEqual(result[:64],raw[:64])
        self.assertEqual(len(raw),len(result))
        self.assertEqual(set(raw),set(result))
        self.assertGreaterEqual(p.restored,1)
        self.assertNotIn(direct,result)

    def test_quick_count_includes_newly_paired_one_step(self):
        self.state_for("abchdefsgi", "jklmno")
        hand = list(dict(self.orig))
        moves = oracle(hand, self.inv.widths, 0)
        with patch.object(placement_effects, "make_key", return_value=lambda b:tuple(map(tuple,b))):
            for size in (24,32,64,128,256,512):
                plan = experience.Plan()
                d = placements.generate(self.state, size, plan=plan)
                found = {tuple(map(tuple,b)) for b in d["layouts"]}
                self.assertEqual(d["microTested"], len(moves & found))
                self.assertTrue(plan.pairs)

    def test_explicit_left_right_and_gap_are_not_merged(self):
        p = self.state_for("ahb-xcd", "efg", {"a":2, "c":2, "f":2})
        self.assertEqual(p.rules.targeted(self.orig), {"h":("a","b")})
        raw = [self.orig,*map(lambda seq:packed(seq,self.inv.widths),
                             islice(permutations("ehb-xcd"),23))]
        p.reserve(raw, set(), 0, 3)
        self.assertGreaterEqual(len(p.seats),2)
        parked = {}
        out = p.deepen(raw, [0], parked)
        self.assertEqual(len(set(out)), len(raw))
        self.assertEqual(out[0],self.orig)
        self.assertEqual(p.depth, len(parked))
        self.assertTrue(all(self.inv.legal(b) for b in out))
        self.assertTrue(all(a==0 and experience.members(out[a])==experience.members(out[b])
                            for a,b,_ in p.pairs))
        aim = {p.rules.targeted(out[j])["h"] for _,j,_ in p.pairs}
        self.assertTrue({("a",),("b",)} <= aim)
        self.assertEqual(p.required(),{0,*(j for _,j,_ in p.pairs)})
        self.assertEqual(p.rules.targeted(packed("a-hbxcd",self.inv.widths)), {"h":("b",)})

    def test_waves_freeze_probe_slots_and_keep_all_one_step_moves(self):
        tokens = "ahb-cdef"
        self.state_for(tokens, "ijklmnox", {"a":2,"f":2,"j":2,"o":2})
        expected = oracle([None if k=="-" else k for k in tokens], self.inv.widths)
        previous = []
        for limit in (24,32,64,128,256,512):
            with self.subTest(limit=limit):
                p = experience.Plan(quick=limit == 32)
                observed = {}
                def probe(boards, ids=None):
                    for i in range(len(boards)) if ids is None else ids:
                        self.assertNotIn(i,observed)
                        observed[i]=boards[i]
                    # Only return actually probed leaders, never a free seat.
                    return [0,*list(observed)[1:5]]
                with patch.object(placement_effects, "make_key", return_value=lambda b:tuple(map(tuple,b))):
                    x=placements.generate(self.state,limit,probe_leaders=probe,plan=p)
                boards=[tuple(map(tuple,b)) for b in x["layouts"]]
                self.assertEqual(len(boards),limit)
                self.assertEqual(len(set(boards)),limit)
                self.assertTrue(all(self.inv.legal(b) for b in boards))
                self.assertEqual(boards[:len(previous)],previous)
                if limit == 32:
                    self.assertLessEqual(len(p.pairs), 1)
                    self.assertEqual(p.first_wave, 32)
                self.assertEqual(boards[0],self.orig)
                self.assertTrue(all(boards[i]==board for i,board in observed.items()))
                self.assertTrue(all(i!=j and experience.members(boards[i]) == experience.members(boards[j])
                                    for i,j,_ in p.pairs))
                if limit>=128:
                    self.assertTrue(p.pairs)
                previous=boards
        self.assertTrue(expected<=set(previous))
        self.assertEqual(x["microTested"],x["microTotal"])
        self.assertEqual(x["microTested"],len(expected))
        for direct in placements._direct_swaps(self.orig, self.inv.stash, self.inv.widths):
            if self.inv.legal(direct):
                self.assertIn(direct,previous)

    def test_learned_neighbor_requires_contact_and_moves_only_owned_instances(self):
        p = self.state_for("ab-hc", "d")
        p.adj, p.before = {("a","h"):1.}, {("a","h"):.6}
        p.left, p.right, p.learned = {}, {}, True
        gapped = packed("a-hbc")
        self.assertAlmostEqual(p.preference(gapped),.3)
        moves=list(p._prior_moves(gapped))
        self.assertTrue(moves)
        for layout in moves:
            self.assertTrue(self.inv.legal(layout))
            self.assertEqual(experience.members(layout),experience.members(gapped))
            self.assertAlmostEqual(p.preference(layout),1.3)


class PairValidation(unittest.TestCase):
    def test_health_bound_does_not_screen_a_protected_roster(self):
        boards = [packed(("a","b","c")), *[packed(("r"+str(i),"x","y")) for i in range(8)]]
        keys = [(experience.members(b), experience.members(b)) for b in boards]
        leaders = [dict(layout=i, outcomes="WW") for i in range(4)]
        costs = {i:[1000+i]*2 for i in range(4)}
        def references(ids):
            return [dict(layout=i, outcomes="WW", errors=[], unsupported=[]) for i in ids]
        dominated = reference_probe.profile_bound(references, leaders, costs, boards, keys,
            None, 2, protected=[6,7])
        self.assertTrue(dominated(dict(layout=5,outcomes="WW"),10000))
        for i in (6,7):
            self.assertFalse(dominated(dict(layout=i,outcomes="WW"),10000))

    def test_slow_challenger_and_parent_both_get_fresh_rolls(self):
        # Fill enough unrelated equipment sets to evict both layouts under
        # ordinary shortlist selection. Each pair also needs both references.
        boards = [packed("abc"), packed("bac")] + [
            packed(("d"+str(i),"e","f")) for i in range(40)]
        boards.append(packed(("e","d39","f")))
        parent, child = len(boards)-2,len(boards)-1
        self.assertEqual(experience.members(boards[parent]),experience.members(boards[child]))
        required={parent,child}
        families=[(experience.members(b),experience.members(b)) for b in boards]
        count = len(boards)
        targets = 2
        calls = Counter()
        def run(batch):
            n=batch["samples"]
            rows=[]
            for board,enemy in batch["pairs"]:
                calls[batch["seed"],board,enemy,n]+=1
                # The slowest discovery row becomes the best confirmed choice.
                ms=1000 if board==child and n==16 else 4000+board*100
                rows.append(dict(layout=board, enemy=enemy, outcomes="W"*n, ms=ms, killMs=ms,
                                 times=[ms]*n, hp=500, enemy_hp=0, offense=500,
                                 storm=0, errors=[],unsupported=[]))
            return rows

        def references(ids):
            return run(dict(pairs=[[i,j] for i in ids for j in range(targets)],samples=2,seed=777))
        def preview(rows,forms):
            return reference_probe.screen(references,rows,forms,boards,families,None,2,protected=required)

        prefix=run(dict(pairs=[[child,targets],[0,targets],[parent,targets]],samples=2,seed=777))
        out=lineup_compare.compare(run,[str(i) for i in range(count)],[{},{}],16,2,777,
            preview,None,boards,{},families=families,prefix=prefix,duels=[(parent,child,"rule")])
        for i in range(count):
            self.assertEqual(calls[777,i,targets,2],1)
        for i in required:
            for enemy in range(targets+1):
                self.assertEqual(calls[777,i,enemy,2],1)
                self.assertEqual(calls[777+1013904223,i,enemy,16],1)
        self.assertFalse(any(key[1]==parent-1 and key[0]==777+1013904223 for key in calls))
        winner=next(g for g in out["groups"] if g["name"]=="仓库换阵")["fast"]
        self.assertEqual(winner["id"],child)
        self.assertTrue(winner["stable"])
