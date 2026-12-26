"""Prevent unverified results and pre-aura health from reaching the PvE HUD."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/engine"))
import pve_bridge
import simulation


def row(hp=5760, layout=0, enemy=0, unsupported=()):
    return dict(layout=layout, enemy=enemy, outcomes="WWLL", opening_hp=hp, ms=1000,
                hp=350, enemy_hp=25, shield=0, crits=0, storm=0, unsupported=list(unsupported), errors=[])


def report(raw):
    data = simulation._report(dict(index=1, name="enemy", hp=2550), [raw], ["board"])
    info = dict(mode="pve", rows=[dict(index=1, preset_hp=2550, hp=0, win=-1)])
    return pve_bridge._summary(info, dict(mode="pve", samples=4, tested=1, reports=[data]))["rows"][0]


class EncounterIntegrity(unittest.TestCase):
    def test_opening_hp_from_engine_not_preset(self):
        self.assertEqual(report(row())["hp"], 5760)
        self.assertEqual(report(row(hp=2550))["hp"], 2550)
        self.assertEqual(report(row(hp=0))["win"], -1)

    def test_coverage_cannot_disappear_on_fresh_seeds(self):
        seen = {}
        simulation._track_coverage([row(unsupported=["transform"])], seen)
        original, moved, other = simulation._track_coverage([row(), row(layout=1), row(enemy=1)], seen)
        self.assertEqual(report(original)["win"], -1)
        self.assertEqual(report(other)["win"], 50)
        self.assertFalse(moved["unsupported"])
        self.assertFalse(other["unsupported"])
        self.assertFalse(simulation._track_coverage([row()], seen, benchmark=True)[0]["unsupported"])

    def test_failed_probe_is_not_a_loss(self):
        seen = {}
        simulation._track_coverage([dict(row(), outcomes="LX")], seen)
        checked, = simulation._track_coverage([row()], seen)
        self.assertEqual(report(checked)["win"], -1)
