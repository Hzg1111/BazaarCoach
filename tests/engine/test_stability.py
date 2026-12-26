"""Paired checks for side effects of changing the starting board."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
from lineup_compare import reliable_gain, speed_key


def row(time=11000, *, wins=16, damage=2250):
    return dict(outcomes="W"*wins+"L"*(16-wins), errors=[], unsupported=[], storm=0,
                killMs=time if wins else None, offense=damage, times=[time]*16, hits=[damage]*16)


class Stability(unittest.TestCase):
    def test_no_overkill_or_tiny_speed_swap(self):
        self.assertEqual(speed_key(row()), speed_key(row(damage=3100)))
        self.assertFalse(reliable_gain(row(), row(10950, damage=3100), 2))
        self.assertFalse(reliable_gain(row(20000), row(19750), 2))

    def test_noisy_gain_or_missing_observations(self):
        spike = row(10500)
        spike["times"] = [11000]*15+[3000]
        self.assertFalse(reliable_gain(row(), spike, 1))
        spike.pop("times")
        self.assertFalse(reliable_gain(row(), spike, 1))
        self.assertFalse(reliable_gain(row(), row(10000, wins=15), 1))

    def test_consistent_gain_only_one_direction(self):
        a, b = row(11750), row(11250)
        self.assertTrue(reliable_gain(a, b, 10))
        self.assertFalse(reliable_gain(b, a, 10))
        b["unsupported"].append("unknown")
        self.assertFalse(reliable_gain(a, b, 10))

    def test_kill_advantage_needs_evidence(self):
        self.assertTrue(reliable_gain(row(wins=3), row(wins=14), 5))
        self.assertFalse(reliable_gain(row(wins=14), row(wins=15), 5))

    def test_nonlethal_damage(self):
        self.assertTrue(reliable_gain(row(wins=0), row(wins=0, damage=2400), 5))
        self.assertFalse(reliable_gain(row(wins=0), row(wins=0, damage=2251), 5))
