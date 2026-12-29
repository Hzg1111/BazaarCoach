"""Run with python -B -m unittest discover -s tests/engine. No game required."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "engine"))

import battle_engine
import card_stats
import placements
import pve_bridge as bridge
import simulation


SESSION = "e" * 32


def stock():
    def item(key, slot=3, section="Hand"):
        return dict(id=key, name=key, type="Item", size="Small", owner="player",
                    tier="Bronze", section=section, socket=f"Socket_{slot}")

    return dict(source="coach_snapshot", seq=1, session=SESSION,
                run=dict(day=2, hour=3), state=dict(name="Choice", selection=["offer"]),
                player=dict(hero="Common", attributes=dict(Level=1, Gold=5, HealthMax=300)),
                cards=[item("a"), item("b", 0, "Stash"), item("offer")])


def formation_report(wins=3):
    base = dict(id=0, board="3·a", kills=4, seconds=15, wins=3, damage=550)
    swap = dict(id=1, board="3·b", kills=4, seconds=12, wins=wins, damage=570, stable=True,
                on=["b"], off=["a"])
    comparison = dict(base=base, samples=4, n=4, formation_review=True,
                      groups=[dict(name="仓库换阵", fast=swap, best=swap)])
    return dict(mode="stress", samples=4, tested=2, comparison=comparison, damage=dict(hp=550))


def simulated_formation(state, *, limit, samples, target_hp, **kwargs):
    result = formation_report()
    result.update(limit=limit, tested=5, rosters=2, samples=samples, damage=dict(hp=target_hp))
    comparison = result["comparison"]
    comparison.update(samples=samples, n=samples, comparisons=1)
    comparison["base"]["timelines"] = [[15000, target_hp, 20000, target_hp + 100]] * samples
    comparison["groups"][0]["fast"]["timelines"] = [[12000, target_hp, 19000, target_hp + 100]] * samples
    return result


class BridgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "测试 snapshot.json"
        self.state = stock()
        self.publish()
        self.client = bridge.Bridge(self.path, SESSION)
        self.addCleanup(self.client.close)
        no_db = patch.object(card_stats, "_database", return_value=None)
        no_db.start()
        self.addCleanup(no_db.stop)

    def publish(self, age=0):
        self.state["seq"] += 1
        self.state["t"] = int((time.time() - age) * 1000)
        self.path.write_text(json.dumps(self.state), encoding="utf-8")
        if hasattr(self, "client"):
            self.client.stamp = None  # independent of filesystem timestamp precision

    def test_old_and_wrong_session_ignored(self):
        self.publish(age=20)
        self.assertEqual(self.client.poll()["status"], "idle")
        self.state["session"] = "a" * 32
        self.publish()
        self.assertEqual(self.client.poll()["status"], "idle")

    def test_brief_rename_gap_preserves_the_page_but_missing_snapshot_expires(self):
        key = self.client.poll()["key"]
        self.publish()
        stamp = self.path.stat()
        data = self.path.read_text("utf8")
        with patch.object(Path, "stat", side_effect=[FileNotFoundError(), stamp]), \
             patch.object(Path, "read_text", side_effect=[FileNotFoundError(), data]):
            self.assertEqual(self.client.poll()["key"], key)
        self.path.unlink()
        self.assertEqual(self.client.poll()["status"], "idle")

    def test_only_manual_requests_compute_and_refinement_is_explicit(self):
        with patch.object(simulation, "simulate", return_value=formation_report()) as run:
            packet = self.client.poll()
            self.assertEqual(packet["mode"], "formation")
            self.client.poll("refresh wrong-event")
            run.assert_not_called()
            for count, limit in ((16, 32), (64, 64)):
                self.client.poll("refresh " + packet["key"])
                self.client.task[1].result(timeout=2)
                result = self.client.poll()
                self.assertEqual(result["status"], "ready")
                self.assertEqual(run.call_args.kwargs["samples"], count)
                self.assertEqual((run.call_args.kwargs["limit"], result["limit"]), (limit, limit))
                self.assertTrue(result["rows"][2]["recommended"])
                self.assertIn("上 b", result["rows"][2]["moves"])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_explicit_search_cap_is_independent_of_samples_and_legal_boards(self):
        request = "refresh " + self.client.poll()["key"]
        with patch.object(simulation, "simulate", side_effect=simulated_formation) as run:
            for arg in ("limit=", "limit=024", "limit=33", "limit=128.0", "limit=1024", "limit=24 ",
                        "limit=64 5", "limit=128 limit=256", "limit=５１２", "  limit=64", "LIMIT=24"):
                self.client.poll(request + " " + arg)
            self.client.poll("refresh wrong-event limit=256")
            run.assert_not_called()
            previous = None
            for limit in (24, 32, 64, 128, 256, 512):
                command = f"{request} limit={limit}"
                for n in (16, 64):
                    running = self.client.poll(command)
                    self.assertEqual(running["status"], "running")
                    if previous:
                        self.assertEqual(running["rows"], previous["rows"])
                        self.assertEqual(running["limit"], previous["limit"])
                    self.client.task[1].result(timeout=2)
                    previous = self.client.poll()
                    self.assertEqual((previous["limit"], previous["tested"], previous["rosters"],
                                      previous["samples"]), (limit, 5, 2, n))
                    args = run.call_args.kwargs
                    self.assertEqual((args["limit"], args["samples"]), (limit, n))
                self.assertEqual(self.client.poll(command), previous)
                self.assertIsNone(self.client.task)
            self.assertEqual(run.call_count, 12)

    def test_cap_and_cached_hp_survive_failure_and_sale_until_next_event(self):
        request = "refresh " + self.client.poll()["key"]
        with patch.object(simulation, "simulate", side_effect=simulated_formation) as run:
            command = request + " limit=256"
            self.client.poll(command)
            self.client.task[1].result(timeout=2)
            ready = self.client.poll()
            for hp in (128, 256):
                projected = self.client.poll(f"{request} {hp} 77")
                self.assertEqual((projected["targetHp"], projected["targetRequest"]), (hp, 77))
                self.assertEqual((projected["limit"], projected["rosters"]), (256, 2))
                self.assertEqual(projected["rows"][0]["curve"], ready["rows"][0]["curve"])
                self.assertIsNone(self.client.task)
                self.client.poll(command)
                self.client.task[1].result(timeout=2)
                ready = self.client.poll()
                self.assertEqual((ready["basisHp"], ready["limit"], ready["samples"]), (hp, 256, 64))
            run.side_effect = ValueError("测试失败")
            self.client.poll(request + " limit=512")
            self.assertIsInstance(self.client.task[1].exception(timeout=2), ValueError)
            retained = self.client.poll()
            self.assertEqual((retained["status"], retained["limit"], retained["rows"]),
                             ("ready", 256, ready["rows"]))
            self.assertFalse(retained["stale"])
            del self.state["cards"][1]
            self.publish()
            self.assertTrue(self.client.poll(request + " 600")["stale"])
            self.assertEqual(run.call_count, 4)
            self.client.poll(command)
            self.assertIsInstance(self.client.task[1].exception(timeout=2), ValueError)
            self.assertTrue(self.client.poll()["stale"])
            run.side_effect = simulated_formation
            self.client.poll(command)
            self.client.task[1].result(timeout=2)
            refreshed = self.client.poll()
            self.assertEqual((refreshed["limit"], refreshed["basisHp"], refreshed["samples"]), (256, 600, 16))
            self.assertFalse(refreshed["stale"])
            self.client.poll(request + " limit=512")
            self.client.task[1].result(timeout=2)
            self.state["cards"][0]["socket"] = ""
            self.publish()
            moving = self.client.poll(request + " limit=24")
            self.assertEqual((moving["status"], moving["limit"], moving["stale"]), ("running", 256, True))
            self.state["cards"][0]["socket"] = "Socket_4"
            self.state["run"]["hour"] += 1
            self.publish()
            new = self.client.poll(command)
            self.assertEqual((new["status"], new["limit"], new["rosters"]), ("info", 0, 0))
            self.assertIsNone(self.client.cached)
            self.assertIsNone(self.client.task)

    def test_pve_uses_selected_cap_without_hp_projection(self):
        self.state["cards"][-1]["type"] = "CombatEncounter"
        self.publish()
        with patch.object(bridge, "_record", side_effect=[
            {"CombatantType": {"$type": "TCombatantMonster", "Level": 1, "MonsterTemplateId": "m"}},
            {"Player": {"Attributes": {"HealthMax": 200}}}
        ]):
            info = self.client.poll()
        self.assertEqual(info["mode"], "pve")
        request = "refresh " + info["key"]
        with patch.object(simulation, "simulate") as run:
            for limit, samples in ((128, 16), (128, 64), (512, 16)):
                run.return_value = dict(mode="pve", samples=samples, tested=6, rosters=2, reports=[])
                self.client.poll(f"{request} limit={limit}")
                self.client.task[1].result(timeout=2)
                ready = self.client.poll()
                self.assertEqual((ready["status"], ready["limit"], ready["rosters"]), ("ready", limit, 2))
                args = run.call_args.kwargs
                self.assertEqual((args["limit"], args["samples"], args["target_hp"]), (limit, samples, None))
            self.client.poll(request + " 128")
            self.assertIsNone(self.client.task)
            self.assertEqual(run.call_count, 3)

    def test_threshold_reuses_samples_until_explicit_refine(self):
        self.state["run"]["day"] = 8
        self.publish()
        info = self.client.poll()
        request = "refresh " + info["key"]
        self.assertEqual((info["targetHp"], info["autoHp"]), (2760, 2760))
        with patch.object(simulation, "simulate") as run:
            for invalid in (" 0", " -10", " 100001", " 300.0", " 2300 extra"):
                self.client.poll(request + invalid)
            run.assert_not_called()
            for call, hp, n in ((1,2760,16), (2,3250,64), (3,5000,64)):
                result = formation_report()
                result["damage"]["hp"] = hp
                result["samples"] = result["comparison"]["samples"] = n
                comparison = result["comparison"]
                comparison["comparisons"] = 1
                comparison["base"]["timelines"] = [[4000,2700,8750,3300]] * n
                comparison["groups"][0]["fast"]["timelines"] = [[3050,3000,6050,4200]] * n
                run.return_value = result
                running = self.client.poll(request)
                self.assertEqual((running["status"],running["targetHp"]), ("running",hp))
                self.client.task[1].result(timeout=2)
                ready = self.client.poll()
                self.assertEqual((ready["status"],ready["samples"],ready["autoHp"]), ("ready",n,2760))
                self.assertTrue(all(row["hp"] == hp for row in ready["rows"]))
                self.assertEqual(run.call_args.kwargs["target_hp"], hp)
                self.assertEqual(run.call_args.kwargs["samples"], n)
                curve = ready["rows"][0]["curve"]
                self.assertEqual((len(curve),curve[16],curve[-1]),(121,2700,3300))
                self.assertNotIn("timelines", json.dumps(ready))
                for threshold in (3000,5000,hp,3250 if call == 1 else 5000):
                    cached = self.client.poll(request + " " + str(threshold))
                    self.assertIsNone(self.client.task)
                    self.assertEqual(run.call_count,call)
                    self.assertEqual((cached["targetHp"],cached["basisHp"],cached["samples"]),(threshold,hp,n))
                    self.assertEqual(cached["rows"][0]["curve"],curve)
                    if threshold == hp:
                        self.assertEqual(cached["rows"], ready["rows"])
                    elif threshold == 3000:
                        self.assertEqual(cached["rows"][0]["seconds"],8.75)
                        self.assertEqual(cached["rows"][2]["seconds"],3.05)
                    elif threshold == 5000:
                        self.assertEqual(cached["rows"][0]["kills"],0)
            self.state["cards"][0]["socket"] = "Socket_4"
            self.publish()
            self.assertTrue(self.client.poll(request+" 2800")["stale"])
            self.state["run"]["day"] = 9
            self.publish()
            self.assertEqual(self.client.poll()["targetHp"], 3540)
            self.client.poll(request + " 3000")
            self.assertEqual(run.call_count, 3)
            self.assertIsNone(self.client.cached)

    def test_store_survives_hp_projection_and_returns_only_on_home_threshold(self):
        self.state["state"]["name"]="Encounter"
        self.publish()
        info=self.client.poll()
        command="refresh "+info["key"]
        hp=info["autoHp"]
        with patch.object(simulation,"simulate") as simulate:
            out=simulated_formation(self.state,limit=24,samples=16,target_hp=hp)
            shop=dict(offers=[{"name":"offer"}],rows=[{"name":"baseline"},{"name":"trial"}])
            simulate.return_value=dict(out,shop=shop)
            self.client.poll(command)
            self.client.task[1].result(timeout=2)
            self.assertEqual(self.client.poll()["shop"],shop)
            self.assertNotIn("shop",self.client.poll(f"{command} {hp+100}"))
            self.assertEqual(self.client.poll(f"{command} {hp}")["shop"],shop)
            self.assertEqual(simulate.call_count,1)
        self.state["run"]["hour"]+=1
        self.publish()
        self.assertNotIn("shop",self.client.poll())

    def test_seeking_on_the_held_tab_rebuilds_shop_with_the_new_trial_count(self):
        from threading import Event
        self.state["state"]["name"]="Encounter"
        self.state["cards"][-1].update(section="Shop",owner=None,attributes={})
        self.state["player"]["attributes"]["Gold"]=0
        self.publish()
        info=self.client.poll()
        hp=info["autoHp"]
        search=bridge.review_trials.Request(1,(("a",3),),hp,75613,False)
        with patch.object(simulation,"simulate",side_effect=simulated_formation), \
                patch.object(bridge.shop_compare,"compare",wraps=bridge.shop_compare.compare) as comparison:
            result=self.client._run(self.state,self.client.event,Event(),True,hp,32,None,search)
            self.assertEqual(comparison.call_count,1)
            self.assertTrue(result["_seeking"])
            self.assertEqual(result["shop"]["samples"],64)
            self.assertEqual(result["shop"]["offers"][0]["name"],"offer")

    def test_pve_cannot_override_enemy_health(self):
        with self.assertRaises(ValueError):
            simulation.simulate({}, target_hp=3000)
        info = self.client.poll()
        self.client.info = dict(info, mode="pve", targetHp=0)
        with patch.object(simulation, "simulate") as run:
            self.client.poll("refresh " + info["key"] + " 5000")
            run.assert_not_called()

    def test_movement_and_sale_retain_report_without_new_job(self):
        with patch.object(simulation, "simulate", return_value=formation_report()) as run:
            key = self.client.poll()["key"]
            self.client.poll("refresh " + key)
            self.client.task[1].result(timeout=2)
            original = self.client.poll()
            for socket in ("", "Socket_4"):
                self.state["cards"][0]["socket"] = socket
                self.publish()
                report = self.client.poll()
                self.assertTrue(report["stale"])
                self.assertEqual(report["rows"], original["rows"])
            del self.state["cards"][1]
            self.state["player"]["attributes"]["Gold"] += 1
            self.publish()
            self.assertEqual(self.client.poll()["rows"], original["rows"])
            self.state["run"]["hour"] += 1
            self.publish()
            self.assertEqual(self.client.poll("refresh " + key)["status"], "info")
            run.assert_called_once()

    def test_restoring_the_exact_board_keeps_full_report(self):
        key = self.client.poll()["key"]
        request = "refresh " + key + " limit=24"
        with patch.object(simulation, "simulate", side_effect=simulated_formation) as run:
            for samples in (16,64):
                self.client.poll(request)
                self.client.task[1].result(timeout=2)
                original = self.client.poll()
                self.assertEqual(original["samples"], samples)
            self.state["cards"][0]["socket"] = "Socket_1"
            self.publish()
            self.assertTrue(self.client.poll()["stale"])
            self.state["cards"][0]["socket"] = "Socket_3"
            self.publish()
            restored = self.client.poll(request)
            self.assertFalse(restored["stale"])
            self.assertEqual((restored["samples"], restored["rows"]), (64, original["rows"]))
            self.assertEqual(run.call_count, 2)
            self.state["cards"][0]["enchant"] = "Fiery"
            self.publish()
            self.assertTrue(self.client.poll()["stale"])

    def test_health_target_runs_in_background_once_then_restores(self):
        from threading import Event
        key = self.client.poll()["key"]
        request = "refresh " + key
        with patch.object(simulation, "simulate", side_effect=simulated_formation):
            self.client.poll(request)
            self.client.task[1].result(timeout=2)
            original = self.client.poll()
        cached = self.client.cached["comparison"]
        cached["base"]["health_dependent"] = True
        gate = Event()
        def measure(*args):
            self.assertTrue(gate.wait(2))
            return cached
        with patch.object(self.client, "_project", side_effect=measure) as work:
            pending = self.client.poll(request+" 1100 1")
            self.assertTrue(pending["targetPending"])
            self.assertEqual(pending["status"], "running")
            gate.set()
            self.client.projecting[0].result(timeout=2)
            self.assertEqual(self.client.poll()["targetHp"], 1100)
            self.assertEqual(self.client.poll(request+" 550 2")["rows"], original["rows"])
            self.assertEqual(self.client.poll(request+" 1100 3")["targetRequest"], 3)
            self.assertEqual(work.call_count, 1)
            self.state["run"]["hour"] += 1
            self.publish()
            self.client.poll()
            self.assertEqual(self.client.projections, {})
            self.assertIsNone(self.client.references)

    def test_incomplete_presets_do_not_get_invented_odds(self):
        self.state["cards"][-1]["type"] = "CombatEncounter"
        self.publish()
        packet = self.client.poll()
        self.assertEqual(packet["status"], "error")
        self.assertEqual(packet["rows"][0]["win"], -1)

    def test_faster_but_weaker_board_not_recommended(self):
        info = self.client.poll()
        report = bridge._summary(info, formation_report(wins=2))
        self.assertTrue(report["rows"][0]["recommended"])
        self.assertFalse(report["rows"][2]["recommended"])

    def test_profile_winner_survives_hud_ranking_and_empty_moves(self):
        info = self.client.poll()
        result = formation_report(wins=3)
        data = result["comparison"]
        data["review_counts"] = {"仅换位": 0, "仓库换阵": 2}
        data["base"]["profile_ms"] = 18000
        group = data["groups"][0]
        group["fast"].update(seconds=15.05, profile_ms=17000)
        group["best"] = dict(group["fast"], seconds=14, profile_ms=17500, board="other")
        rows = bridge._summary(info, result)["rows"]
        self.assertEqual(rows[1]["metric"], "无需换位")
        self.assertTrue(rows[2]["recommended"])
        self.assertEqual(rows[2]["board"], "3·b")
        self.assertEqual(rows[2]["gain"], "五档平均快 1.00 秒")
        for row in (group["fast"], group["best"]):
            row["wins"] = 2
        self.assertTrue(bridge._summary(info, result)["rows"][0]["recommended"])

    def test_unstable_swap_can_be_inspected_without_recommending_it(self):
        info = self.client.poll()
        unstable = formation_report()
        for k in ("fast", "best"):
            unstable["comparison"]["groups"][0][k]["stable"] = False
        report = bridge._summary(info, unstable)
        self.assertTrue(report["rows"][0]["recommended"])
        self.assertFalse(report["rows"][2]["recommended"])
        self.assertIn("提升不够稳定", report["rows"][2]["reason"])
        self.assertIn("上 b", report["rows"][2]["moves"])

    def test_only_owned_equipment_is_considered(self):
        layouts = placements.generate(self.state, limit=24)
        used = {key for board in layouts["layouts"] for key, _ in board}
        self.assertEqual(used, {"a", "b"})
        self.assertEqual(dict(layouts["layouts"][0]), {"a": 3})

    def test_pve_incomplete_effects_never_recommended(self):
        monster = dict(index=3, name="enemy", hp=300)
        base = dict(layout=0, outcomes="L"*16, ms=9000, hp=0, enemy_hp=300,
                    shield=0, crits=0, storm=0, unsupported=[], errors=[])
        candidate = deepcopy(base)
        candidate.update(layout=1, outcomes="W"*16, unsupported=["unknown"])
        self.assertEqual(simulation._report(monster, [base, candidate], ["a", "b"])["recommended"], 0)
        candidate["unsupported"] = []
        self.assertEqual(simulation._report(monster, [base, candidate], ["a", "b"])["recommended"], 1)

    def test_portable_paths_and_missing_runtime(self):
        self.assertEqual(card_stats._ROOT, ROOT / "src")
        self.assertEqual(battle_engine.PWSH, ROOT / "src" / "runtime" / "pwsh" / "pwsh.exe")
        with patch.object(battle_engine, "PWSH", self.path.parent / "missing.exe"):
            with self.assertRaisesRegex(ValueError, "missing.exe"):
                battle_engine.dependencies()


if __name__ == "__main__":
    unittest.main()
