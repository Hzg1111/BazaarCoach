"""F9 publishes its original result before the independent 256-fight check."""
from contextlib import contextmanager
from pathlib import Path
from threading import Event
import json
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import pve_bridge as bridge
import review_trials as review


def result(wins):
    return dict(samples=256, wins=wins, draws=0, losses=256-wins)


class TestAutomatic(unittest.TestCase):
    def test_combat_reward_thresholds_and_recovery(self):
        self.assertEqual([review.xp_steps(3,v) for v in (0,.099,.10,.49,.5,.899,.9,1)],
                         [0,0,1,1,2,2,3,3])
        self.assertEqual([review.xp_steps(4,v) for v in (.1,.366,.367,.633,.634,.9)],[1,1,2,2,3,4])
        self.assertEqual(review.xp_steps(2,.5),1)
        self.assertIsNone(review.xp_steps(None,.5))
        self.assertEqual(review.xp_steps(0,.9),0)
        aggregate=review.merge_progress([dict(wonMs=8050,peak=2532,fraction=2532/2750),
                                         dict(wonMs=12000,peak=100,fraction=.25)])
        self.assertEqual(review.progress_info(aggregate,3),dict(wonMs=20050,peak=2532,maxXp=3))

    def test_sample_range_includes_wins_and_zero_progress(self):
        # All-win batches have no non-win peak. They add a full award to
        # the observed range without resetting its lower end to zero.
        won = dict(wonMs=9500, peak=0, fraction=0, minFraction=1)
        lost = dict(wonMs=0, peak=350, fraction=.5, minFraction=.099)
        self.assertEqual(review.progress_info(won, 3, 1),
                         dict(wonMs=9500, peak=0, minXp=3, maxXp=3))
        self.assertEqual(review.progress_info(lost, 3, 0),
                         dict(wonMs=0, peak=350, minXp=0, maxXp=2))
        for chunks in ([won,lost], [lost,won]):
            merged = review.merge_progress(chunks)
            self.assertEqual(review.progress_info(merged, 3, 1),
                             dict(wonMs=9500, peak=350, minXp=0, maxXp=3))
        for total in (0, None, -1):
            self.assertEqual(review.progress_info(lost, total, 0),dict(wonMs=0,peak=350))

    def test_progress_tracks_damage_at_the_time_not_final_or_opening_health(self):
        # The largest absolute loss can be smaller as a fraction of a
        # temporarily higher maximum. Later healing cannot undo either mark.
        a = dict(wonMs=0, peak=1800, fraction=1800/5000, minFraction=1800/5000)
        b = dict(wonMs=0, peak=950, fraction=950/1000, minFraction=950/1000)
        self.assertEqual(review.progress_info(review.merge_progress([a,b]),4,0),
                         dict(wonMs=0,peak=1800,minXp=1,maxXp=4))
        for hp,expected in [(0,0),(.1,1),(.5,2),(.9,3)]:
            packet=review.progress_info(dict(a, fraction=hp, minFraction=hp),3,0)
            self.assertEqual((packet["minXp"],packet["maxXp"]),(expected,expected))

    def test_missing_or_invalid_progress_is_not_a_floor(self):
        full = dict(wonMs=0, peak=200, fraction=.5, minFraction=.1)
        for value in (None, -1, 1.1, float("nan"), "0", False):
            incomplete = review.merge_progress([full, dict(full,minFraction=value)])
            merged = review.merge_progress([incomplete,full])
            self.assertNotIn("minXp",review.progress_info(merged,3,0))
        self.assertNotIn("minXp",review.progress_info(dict(full,minFraction=.9),3,0))
        self.assertIsNone(review.progress_info({},3))
        self.assertEqual(review.progress_info(dict(wonMs=0,peak=200),3,0),dict(wonMs=0,peak=200))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"input.json"
        self.c = bridge.Bridge(self.path,"test")
        self.addCleanup(self.c.close)
        self.state = dict(seq=1,session="test",source="coach_snapshot",run=dict(day=9,hour=3),
                          state=dict(name="Choice",selection=["m1","m2","m3"]),
                          player=dict(hero="Vanessa",attributes=dict(Level=9,HealthMax=4010,Gold=35)),
                          cards=[dict(id="a",type="Item",section="Hand",owner="player",name="x",
                                      size="Small",tier="Gold",socket="Socket_3")]+
                                [dict(id="m"+str(i),name="m",template="t",type="CombatEncounter")
                                 for i in (1,2,3)])
        self.publish()
        def info(state,key):
            return dict(status="info",mode="pve",key=key,rows=[])
        with patch.object(bridge,"_information",info):
            self.c.poll()
        self.c.requested=self.c.token
        self.c.output=dict(self.c.info,status="ready",limit=512,samples=16,reportId=7,
                           rows=[dict(index=i,wins=n,bestWins=n,samples=16,_layoutId=0)
                                 for i,n in [(1,16),(2,15),(3,16)]])
        self.c.report_id=7
        self.c.reviews.bind(self.c.output,[[("a",3)]])
        self.calls=[]
        self.signaled=Event()
        self.hold=Event()
        self.addCleanup(self.hold.set)
        def run(state,req,current,*,progress):
            self.calls.append(req.index)
            self.assertTrue(current())
            progress(64)
            self.signaled.set()
            self.hold.wait(3)
            if not current():
                raise bridge.battle_engine.Superseded("superseded")
            return result(222 if req.index==3 else 256)
        self.fake=patch.object(review,"verify",side_effect=run)
        self.fake.start()
        self.addCleanup(self.fake.stop)

    def publish(self):
        self.state["t"]=int(time.time()*1000)
        self.path.write_text(json.dumps(self.state),"utf8")
        self.c.stamp=None

    def test_immediate_results_serial_priority_and_no_repeat(self):
        first=self.c.poll()
        self.assertEqual(first["status"],"ready")
        self.assertTrue(self.signaled.wait(2))
        self.assertEqual(self.calls,[3])
        self.assertEqual(self.c.poll()["rows"][2]["verifying"],64)
        self.assertEqual(first["rows"][0]["verifying"],-1)
        self.assertNotIn("verifying",first["rows"][1])
        self.hold.set()
        self.c.validation[3].result(2)
        next_view=self.c.poll()
        self.assertEqual(next_view["rows"][2]["audit"],result(222))
        self.assertNotIn("audit",first["rows"][2])
        self.assertEqual(next_view["rows"][2]["review"],"seek")
        self.c.validation[3].result(2)
        final=self.c.poll()
        self.assertIsNone(self.c.validation)
        self.assertEqual(final["rows"][0]["review"],"verify")
        self.assertEqual(final["reportId"],7)
        self.assertEqual(self.calls,[3,1])
        self.c.poll()
        self.assertIsNone(self.c.validation)

    def test_change_during_check_discards_even_completed_result(self):
        self.c.poll()
        self.hold.set()
        self.c.validation[3].result(2)
        self.state["player"]["attributes"]["Gold"]-=1
        self.publish()
        out=self.c.poll()
        self.assertTrue(out["stale"])
        self.assertIsNone(self.c.validation)
        self.assertFalse(self.c.reviews.tallies)
        self.assertNotIn("audit",out["rows"][2])

    def test_formation_and_refinement_are_not_automatically_repeated(self):
        self.c.output["mode"]="formation"
        self.c.poll()
        self.c.output["mode"]="pve"
        for row in self.c.output["rows"]:
            row.update(samples=64,wins=64,bestWins=64)
        self.c.poll()
        self.assertIsNone(self.c.validation)
        self.assertFalse(self.calls)

    def test_foreground_cancels_before_more_work_is_queued(self):
        first=self.c.poll()
        self.assertTrue(self.signaled.wait(2))
        old=self.c.validation
        with patch.object(self.c,"_run",return_value={"mode":"pve","tested":1,"reports":[],"samples":16}):
            pending=self.c.poll("refresh "+first["key"]+" limit=24")
            self.assertEqual(pending["status"],"running")
            self.assertTrue(old[1].is_set())
            self.hold.set()
            self.c.task[1].result(2)
            self.assertIsInstance(old[3].exception(),bridge.battle_engine.Superseded)
        self.assertFalse(self.c.reviews.tallies)

    def test_unsupported_mechanism_leaves_retryable_initial_score(self):
        self.fake.stop()
        self.c.output["rows"]=self.c.output["rows"][2:]
        with patch.object(review,"verify",side_effect=ValueError("unsupported")):
            self.c.poll()
            self.assertIsInstance(self.c.validation[3].exception(timeout=2),ValueError)
            out=self.c.poll()
        self.assertTrue(out["rows"][0]["auditFailed"])
        self.assertNotIn("audit",out["rows"][0])
        self.assertIsNone(self.c.validation)
        self.assertEqual(out["rows"][0]["review"],"verify")

    def test_paired_review_can_withdraw_lucky_challenger(self):
        report=dict(mode="pve",rows=[dict(index=3,samples=16,wins=8,win=50,best=100,
                           bestWins=16,board="new",_layoutId=1)])
        self.c.reviews.bind(report,[[("a",3)],[("b",4)]])
        req=self.c.reviews.request(report,3)
        self.c.reviews.apply(report,req,dict(result(180),original=result(204)))
        row=report["rows"][0]
        self.assertEqual(row["audit"],result(204))
        self.assertEqual(row["review"],"seek")
        self.assertFalse(row["board"])
        self.assertEqual(self.c.reviews.plans[3],(("a",3),))

    def test_confirmation_batches_match_reference_and_respect_budget(self):
        self.fake.stop()
        batches=[]
        @contextmanager
        def worker(packet,warnings,timeout):
            def run(batch):
                batches.append(batch)
                self.assertTrue(batch["background"])
                self.assertLessEqual(batch["samples"],32)
                self.assertEqual(batch["pairs"],[[1,0],[0,0]])
                return [dict(layout=i,enemy=0,errors=[],unsupported=[],
                             outcomes=k*batch["samples"])for i,k in ((1,"W"),(0,"L"))]
            yield run
        self.state["cards"].append(dict(self.state["cards"][0],id="b",section="Stash",socket="Socket_0"))
        req=review.Request(3,(("b",4),),None,42521,True)
        pool=dict(mode="pve",enemies=[dict(unknown=False,index=3)])
        ticks=[]
        with patch("opponents.choose",return_value=pool),patch("battle_engine.request",return_value={}), \
             patch("battle_engine.worker",worker):
            got=review.verify(self.state,req,lambda:True,progress=ticks.append)
        self.assertEqual(got,dict(result(256),original=result(0)))
        self.assertEqual(ticks,[64,128,192])
        self.assertEqual([b["seed"] for b in batches],[42521+i*7919 for i in range(0,256,32)])
