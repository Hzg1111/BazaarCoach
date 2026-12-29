"""A larger budget should buy new rosters, not minor repeats of one lineup."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import lineup_compare
import simulation


class ShortlistTests(unittest.TestCase):
    def setUp(self):
        # x and y are different copies of one support. They should not
        # occupy two roster slots even if both are strong in the probe.
        self.state = dict(cards=[dict(type="Item", id=k, template=template)
                                 for k, template in zip("abcdefxy", "abcdefxx")])
        self.boards = [list(zip(order, range(len(order)))) for order in
                       ("abc", "bac", "abx", "aby", "abf", "dbe", "fec", "acb")]
        self.families = simulation._families(self.state, self.boards, "adf")

    def test_two_different_weapon_sets_before_another_same_core(self):
        self.assertEqual(len({r for r, _ in self.families}), 5)
        ranked = [2, 3, 4, 5, 6]
        self.assertEqual(lineup_compare.diverse(ranked, self.families, 3), [2, 4, 5])
        chosen = lineup_compare.diverse(ranked, self.families, 5, priority=[3, 6])
        self.assertEqual(chosen, [2, 6, 4, 5])
        self.assertEqual(len({self.families[i][0] for i in chosen}), len(chosen))

    def test_pve_keeps_real_move_and_new_cores(self):
        results = [dict(layout=i, outcomes="WW", errors=[], unsupported=[], hp=50-i, enemy_hp=0, ms=4000)
                   for i in range(len(self.boards))]
        results[4]["unsupported"] = ["unknown"]
        self.assertEqual(simulation._finalists(results, self.boards, self.families), [0, 1, 2, 5])
        self.assertEqual(simulation._finalists(results[:1], self.boards[:1], self.families[:1]), [0])

    def test_more_distinct_cores_before_a_better_ranked_support_variant(self):
        families = [("sword+wheel", "sword"), ("sword+scope", "sword"), ("cannon", "cannon")]
        self.assertEqual(lineup_compare.diverse([0, 1, 2], families, 2), [0, 2])
        self.assertEqual(lineup_compare.diverse([0, 1, 2], families, 3), [0, 2, 1])
        self.assertEqual([lineup_compare.extra_slots(n) for n in (24, 32, 64, 128, 256, 512)], [0, 0, 0, 1, 2, 3])
