from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
from damage_timeline import curve, profile, project, reproject, validate
from lineup_compare import _profiles, compare, reliable_gain, speed_key


def comparison(samples=16, comparisons=3):
    def measured(index, times, wins):
        traces = [times[:] for _ in range(samples)]
        return dict(id=index, board=f"board {index}", wins=wins, stable=True,
                    seconds=23, kills=0, damage=10, per_enemy=[wins],
                    timelines=traces, cached_curve=curve(traces))
    base = measured(0, [1000, 100, 2000, 300], samples)
    burst = measured(1, [500, 120, 3000, 400], samples)
    risky = measured(2, [50, 500], samples - 1)
    return dict(base=base, groups=[dict(name="仅换位", fast=burst, best=burst),
                                   dict(name="仓库换阵", fast=risky, best=burst)],
                comparisons=comparisons, samples=samples, n=samples, formation_review=True)


class DamageTimeline(unittest.TestCase):
    def test_validate_exact_samples_and_monotonic_changes(self):
        self.assertTrue(validate([[], [0, 5, 50, 10, 29950, 100]], 2))
        self.assertFalse(validate([[]], 2))
        self.assertFalse(validate([], 0))
        self.assertFalse(validate([[]], True))
        for trial in (None, {}, "x", [0], [-50, 1], [25, 1], [30000, 1],
                      [True, 10], [0, True], [0, 0], [0, -1], [50.0, 1], [50, 1.0],
                      [50, 1, 50, 2], [50, 1, 0, 2], [0, 3, 100, 3], [0, 3, 100, 2]):
            with self.subTest(trial=trial):
                self.assertFalse(validate([trial], 1))

    def test_curve_is_inclusive_and_averages_after_summing(self):
        points = curve([[0, 3, 50, 6, 250, 8, 300, 15, 29950, 31], [250, 3], []])
        self.assertEqual(len(points), 121)
        self.assertEqual(points[:3], [1, 3, 6])
        self.assertEqual(points[-2:], [6, 11])
        self.assertEqual(curve([[], []]), [0] * 121)

    def test_project_uses_exact_first_crossings_and_no_later_hits(self):
        traces = [[0, 105, 50, 900], [0, 10, 350, 100, 400, 120], [], [29950, 99]]
        row = project(traces, 100)
        self.assertEqual(row["outcomes"], "WWDD")
        self.assertEqual(row["times"], [0, 350, 30000, 30000])
        self.assertEqual(row["hits"], [105, 100, 0, 99])
        self.assertEqual(row["offense"], 76)
        self.assertEqual(row["killMs"], 175)
        self.assertEqual(speed_key(row), (-2, 175))
        self.assertEqual(project(traces, 99)["times"][-1], 29950)

    def test_timeout_damage_preserves_seed_pairs(self):
        a = project([[500, 89]] * 16, 200)
        b = project([[100, 97]] * 16, 200)
        self.assertIsNone(a["killMs"])
        self.assertEqual(speed_key(a), (0, -89))
        self.assertTrue(reliable_gain(a, b, 3))
        for hp in (0, -1, True, 1.2):
            with self.assertRaises(ValueError):
                project([[]], hp)
        for malformed in ([], None, [[50]]):
            with self.assertRaises(ValueError):
                curve(malformed)
            with self.assertRaises(ValueError):
                project(malformed, 100)

    def test_profile_first_crossings_per_seed_and_timeout(self):
        # 101, 127, 152, 177, 202. One hit can cross several lines.
        traces = [[100, 126, 200, 201, 350, 202], [50, 101], []]
        self.assertEqual(profile(traces, 3, 101), [210, 24010, 30000])
        for bad in (traces[:2], [None] * 3, [[10, 100]] * 3):
            self.assertIsNone(profile(bad, 3, 101))

    def test_profile_respects_primary_target_and_seed_count(self):
        def trial(start, finish, n=16):
            traces = [[start, 1100, finish, 2000] for _ in range(n)]
            return dict(project(traces, 1000), timelines=traces)
        base, sustained, slow = trial(6500, 10000), trial(6550, 9200), trial(6900, 8000)
        _profiles([base, sustained, slow], 1000, 16)
        self.assertLess(speed_key(sustained), speed_key(base))
        self.assertTrue(reliable_gain(base, sustained, 6))
        self.assertFalse(reliable_gain(base, slow, 6))
        self.assertFalse(reliable_gain(base, dict(sustained, outcomes="W"*15+"D"), 1))
        a, b = trial(6500, 10000, 4), trial(6500, 9000, 4)
        _profiles([a, b], 1000, 4)
        self.assertFalse(reliable_gain(a, b, 1))  # 4 pairs, not 20.
        b["timelines"][0] = None
        fresh = trial(6500, 10000, 4)
        _profiles([fresh, b], 1000, 4)
        self.assertNotIn("profile_ms", fresh)

    def test_short_probe_shared_validation_and_identical_moves(self):
        # Two moves have identical average kills. Only one is genuinely
        # identical, the other defends better against the reference enemy.
        boards = [[("a", 0), ("b", 1)], [("b", 0), ("a", 1)],
                  [("a", 0), ("b", 3)], [("c", 0), ("b", 1)]]
        requests = []

        def run(batch):
            requests.append(batch)
            rows = []
            n = batch["samples"]
            for i, enemy in batch["pairs"]:
                if enemy:
                    traces = [[6500, 1000, 9000 if i == 3 else 10000, 2000] for _ in range(n)]
                    row = dict(project(traces, 1000), timelines=traces)
                else:
                    row = dict(hp=90 if i == 2 else 80, enemy_hp=0, ms=7500, outcomes="W"*n,
                               errors=[], unsupported=[], storm=0)
                rows.append(dict(row, layout=i, enemy=enemy))
            return rows

        preview = run(dict(pairs=[[i, 0] for i in range(4)], samples=8))
        result = compare(run, ["base", "same", "defense", "swap"], [{}], 64, 8,
                         123, preview, None, boards, dict(a="A", b="B", c="C"),
                         timeline=True, profile_hp=1000)
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests[1]["previewHp"], 2000)
        self.assertEqual(requests[1]["samples"], 6)
        self.assertNotIn("previewHp", requests[2])
        self.assertEqual(requests[2]["seed"], requests[3]["seed"])
        self.assertNotEqual(requests[1]["seed"], requests[2]["seed"])
        self.assertEqual(result["groups"][0]["fast"]["board"], "defense")
        self.assertTrue(result["groups"][1]["fast"]["stable"])
        self.assertEqual(result["comparisons"], 3)

    def test_reproject_keeps_boards_and_reference_wins(self):
        source = comparison()
        source["base"]["profile_ms"] = 1200
        source["groups"][0]["fast"]["profile_ms"] = 3000
        before = deepcopy(source)
        low = reproject(source, 100)
        high = reproject(low, 250)
        self.assertEqual(source, before)
        self.assertFalse(low["base"]["stable"])
        self.assertEqual(low["base"]["seconds"], 1)
        self.assertEqual(high["base"]["seconds"], 2)
        fast = low["groups"][0]["fast"]
        self.assertNotIn("profile_ms", fast)
        self.assertNotIn("profile_ms", low["base"])
        self.assertTrue(fast["stable"])
        self.assertEqual((fast["seconds"], fast["kills"], fast["damage"]), (.5, 16, 120))
        self.assertIs(fast["timelines"], source["groups"][0]["fast"]["timelines"])
        self.assertIs(fast["cached_curve"], source["groups"][0]["fast"]["cached_curve"])
        self.assertFalse(high["groups"][0]["fast"]["stable"])
        self.assertFalse(low["groups"][1]["fast"]["stable"])
        self.assertEqual(high["groups"][1]["fast"]["per_enemy"], [15])
        self.assertEqual(high["groups"][1]["best"]["board"], fast["board"])
        self.assertNotIn("times", fast)
        self.assertNotIn("hits", fast)

    def test_reproject_uses_original_comparison_count_and_rejects_incomplete_data(self):
        source = comparison(samples=5, comparisons=1)
        self.assertTrue(reproject(source, 100)["groups"][0]["fast"]["stable"])
        source["comparisons"] = 2
        self.assertFalse(reproject(source, 100)["groups"][0]["fast"]["stable"])
        source["groups"][0]["fast"]["timelines"].pop()
        with self.assertRaises(ValueError):
            reproject(source, 100)

    def test_external_curve_or_replaced_traces_cannot_bypass_validation(self):
        source = comparison()
        external = json.loads(json.dumps(source))
        self.assertEqual(external["base"]["cached_curve"], source["base"]["cached_curve"])
        external["base"]["timelines"][0] = [25, 100]
        with self.assertRaises(ValueError):
            reproject(external, 100)
        source["base"]["timelines"] = [[25, 100]] * source["samples"]
        with self.assertRaises(ValueError):
            reproject(source, 100)
