"""Checks of the final risk comparison and its placement after confirmations."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
import unittest
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src/engine"))
import evidence
import lineup_compare


def place(keys):
    return tuple((k,i) for i,k in enumerate(keys))


class Safety(unittest.TestCase):
    def setUp(self):
        self.boards=[place("ahc"),place("ahb"),place("hba")]
        self.rows={i:dict(stable=i!=0,kills=16,per_enemy=[15,5,16]) for i in range(3)}
        self.times={i:dict(killMs=t)for i,t in enumerate([11000,9000,9800])}

    def screen(self,lost=(),recipients=None):
        return evidence.screen(self.rows,self.boards,self.times,lambda i:i in lost, recipients or {})

    def test_control_guard_when_references_are_not_perfect(self):
        self.assertEqual(self.screen([2]),[(2,1,"control")])
        self.rows[2]["per_enemy"]=[16,4,16]
        self.assertEqual(self.screen([2]),[])

    def test_unconfirmed_peer_and_lower_kill_count_do_not_displace(self):
        self.rows[1]["stable"]=False
        self.assertEqual(self.screen([2]),[])
        self.rows[1].update(stable=True,kills=14)
        self.assertEqual(self.screen([2]),[])

    def test_same_roster_guard_for_redirected_control(self):
        self.assertEqual(self.screen(recipients={1:{"h":"a"}}),[(2,1,"tempo")])
        self.times[2]["killMs"]=9200
        self.assertEqual(self.screen(recipients={1:{"h":"a"}}),[])
        self.times[2]["killMs"]=9800
        self.rows[1]["per_enemy"]=[16,4,16]
        self.assertEqual(self.screen(recipients={1:{"h":"a"}}),[])

    def test_no_cross_roster_tempo_veto_and_no_same_target_penalty(self):
        self.assertEqual(self.screen(recipients={1:{"h":"a"},2:{"h":"a"}}),[])
        self.boards[2]=place("hbx")
        self.assertEqual(self.screen(recipients={1:{"h":"a"}}),[])

    def test_contact_requires_only_one_eligible_control_target(self):
        links=evidence.control_links({"a":("c",),"b":("c","x"),"d":("y",),"z":()},
                                    {"冻结":{"c"},"减速":{None},"复活":{"y"}})
        self.assertEqual(links,{"a":"c"})

    def test_only_evaluates_finalists_and_does_not_mutate_them(self):
        original=deepcopy((self.rows,self.boards,self.times))
        rules=SimpleNamespace(single=True,targeted=lambda b:{"h":("a",) if b==self.boards[1] else ("b",)})
        self.assertEqual(evidence.evaluate(self.rows,self.boards,self.times,lambda i:False,
                                           rules,{"冻结":{"a"}}),[(2,1,"tempo")])
        self.assertEqual((self.rows,self.boards,self.times),original)

    def test_control_guard_cannot_remove_the_only_confirmed_move_in_its_group(self):
        self.boards[1]=place("cha")
        self.assertEqual(self.screen([2]),[])
        self.assertEqual(self.screen([1,2]),[])

    def test_the_same_probes_and_confirmations_are_sent_with_or_without_final_filter(self):
        boards=[place("abc"),place("bca"),place("xay"),place("ayx")]
        def evaluate(enabled):
            calls=[]
            def run(batch):
                pairs=tuple(map(tuple,batch["pairs"]))
                n=batch["samples"]
                calls.append((batch["seed"],n,pairs))
                return [dict(layout=i,enemy=e,errors=[],unsupported=[],outcomes="W"*n,
                             killMs=ms,ms=ms,times=[ms]*n,offense=200,hp=100,
                             enemy_hp=0,storm=0) for i,e in pairs
                        for ms in [[11000,10700,9000,7900][i]]]
            def preview(trials,groups):
                return run(dict(samples=2,seed=75613,pairs=[(i,0) for i in range(4)]))
            def post(measured,speed):
                self.assertEqual(calls[-1][1],16)
                self.assertEqual(set(measured),{0,1,2,3})
                return evidence.screen(measured,boards,speed,lambda i:i==3,{})
            out=lineup_compare.compare(run,list("abcd"),[{}],16,2,41813,preview,None,
                    boards,{},probe_seed=75613,duels=[(2,3,"target")],final_filter=post if enabled else None)
            return calls,next(g for g in out["groups"] if g["name"]=="仓库换阵")["fast"]["id"]
        before,raw=evaluate(False)
        after,filtered=evaluate(True)
        self.assertEqual(before,after)
        self.assertEqual((raw,filtered),(3,2))

    def test_no_resurrection_of_a_vetoed_layout_in_fast_or_best(self):
        # A fast firing build gives up the final control source without gaining
        # wins against any reference. The safe one must remain in the HUD.
        def run(batch):
            n=batch["samples"]
            return [dict(layout=i,enemy=e,errors=[],unsupported=[],outcomes="W"*n,
                         killMs=ms,ms=ms,times=[ms]*n,offense=200,hp=100,
                         enemy_hp=0,storm=0) for i,e in batch["pairs"]
                    for ms in [[11000,9000,7800][i]]]
        def preview(trials,groups):
            return run(dict(samples=2,pairs=[(i,0)for i in range(3)]))
        blocked=[]
        def check(measured,speed):
            blocked.extend(evidence.evaluate(measured,self.boards,speed,lambda i:i==2,None,{}))
            return blocked
        result=lineup_compare.compare(run,["a","b","c"],[{}],16,2,41813,preview,None,
            self.boards,{},tradeoff=lambda i:i==2,final_filter=check,duels=[(1,2,"rule")])
        field=next(g for g in result["groups"]if g["name"]=="仓库换阵")
        self.assertEqual(blocked,[(2,1,"control")])
        self.assertEqual((field["fast"]["id"],field["best"]["id"]),(1,1))
