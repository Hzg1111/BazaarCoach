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
            for count in (16, 64):
                self.client.poll("refresh " + packet["key"])
                self.client.task[1].result(timeout=2)
                result = self.client.poll()
                self.assertEqual(result["status"], "ready")
                self.assertEqual(run.call_args.kwargs["samples"], count)
                self.assertTrue(result["rows"][2]["recommended"])
                self.assertIn("上 b", result["rows"][2]["moves"])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])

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
