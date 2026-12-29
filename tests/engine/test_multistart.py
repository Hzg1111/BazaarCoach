"""Candidate-budget and identity checks for DP and combat-guided expansion."""
from itertools import combinations, islice
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent / "src" / "engine"), str(HERE)]
import placement_effects
import placements
import lineup_compare
import roster_dp
import simulation
import tempo_search
from test_tempo_search import oracle


def leaders(prefix):
    """Mock only combat results. Exercise selection of distinct starting rosters."""
    rows = [dict(layout=i, enemy=0, outcomes="WW", hp=100, enemy_hp=0,
                 ms=1000 + i, errors=[], unsupported=[]) for i in range(len(prefix))]
    return simulation._starts(rows, prefix, False)


class MultiStart(unittest.TestCase):
    def setUp(self):
        self.templates = {}
        records = patch.object(placements.client_text, "record", lambda c: self.templates[c["id"]])
        records.start()
        self.addCleanup(records.stop)

    def position(self, sizes, reserves, low=0):
        mask = ((1 << sum(w or 1 for w in sizes)) - 1) << low
        self.state = dict(cards=[], state={}, player=dict(attributes=dict(UnlockedSlots=mask)))
        self.widths, self.cells, original = {}, [], []
        for side, group in enumerate((sizes, reserves)):
            slot = 0 if side else low
            for i, w in enumerate(group):
                if not w:
                    self.cells.append(None)
                    slot += 1
                    continue
                k = ("s" if side else "h") + str(i)
                self.widths[k] = w
                if not side:
                    original.append((k, slot))
                    self.cells.append(k)
                self.state["cards"].append(dict(
                    id=k, type="Item", owner="player", section="Stash" if side else "Hand",
                    tier="Gold", socket=f"Socket_{slot}", size=("", "Small", "Medium", "Large")[w],
                    attributes=dict(CooldownMax=3000, DamageAmount=500 if side and i < 2 else 10 + i)))
                target = {"$type": "TTargetCardPositional", "Origin": "Self", "TargetMode": "RightCard"}
                action = dict(AttributeType="PercentCooldownReduction", Target=target)
                self.templates[k] = dict(Tiers={"Gold": {}}, Tags=["Weapon"], Auras={"0": dict(Action=action)})
                slot += w
        self.original = tuple(original)
        self.key = placement_effects.make_key(self.state, self.widths)

    def check_depths(self, sizes, reserves, low=0):
        self.position(sizes, reserves, low)
        previous = []
        for limit in (24, 32, 64, 65, 128, 256, 512):
            with self.subTest(limit=limit):
                with patch.object(simulation, "_starts", wraps=simulation._starts) as select:
                    result = placements.generate(self.state, limit, probe_leaders=leaders)
                boards = [tuple(map(tuple, b)) for b in result["layouts"]]
                self.assertEqual(len(boards), limit)
                self.assertEqual(boards[0], self.original)
                self.assertEqual(boards[:len(previous)], previous)
                previous = boards
                if select.call_count:
                    select.assert_called_once()
                    self.assertEqual(select.call_args.args[1], boards[:tempo_search.PREFIX])
                elif limit == 512:
                    self.fail("no discovery probe on a deep search")
                if limit <= tempo_search.PREFIX+1:
                    select.assert_not_called()
                keys = {self.key(b) for b in boards}
                self.assertEqual(len(keys), len(boards))
                for b in boards:
                    self.assertEqual(len(dict(b)), len(b))
                    cells = [s + offset for k, s in b for offset in range(self.widths[k])]
                    self.assertEqual(len(set(cells)), len(cells))
                    self.assertTrue(all(low <= s <= result["high"] for s in cells))
                    self.assertLessEqual(sum(self.widths.values()) - len(cells), 10)
        self.assertGreater(result["expanded"], 0)
        moves = oracle(self.cells, self.widths, low)
        self.assertFalse({self.key(b) for b in moves} - keys)
        for old, _ in self.original:
            for new in self.widths.keys() - dict(self.original).keys():
                if self.widths[old] == self.widths[new]:
                    swap = tuple((new if k == old else k, pos) for k, pos in self.original)
                    self.assertIn(self.key(swap), keys)

    def test_ten_items_full_stash_protected_moves(self):
        self.check_depths([1]*10, [1]*10)

    def test_mixed_widths_gap_and_partial_unlocks(self):
        self.check_depths([1, 2, 0, 2, 1, 1], [1, 1, 2, 1, 2, 3], low=1)

    def test_joint_exchange_seeds_reach_the_probe_in_full(self):
        self.position([1, 2, 2, 2, 3], [1, 1, 1, 1, 1, 2, 3])
        hand = list(dict(self.original))
        links = placements._links(self.state, list(self.widths), hand, self.widths)
        seeds = list(roster_dp.propose(self.state, self.original, self.widths, 0, 10, links, 3))
        self.assertEqual(len(seeds), 3)
        self.assertTrue(all(len(set(dict(b)) - set(hand)) >= 2 for b in seeds))
        result = placements.generate(self.state, 512, probe_leaders=leaders)
        first = {self.key(b) for b in result["layouts"][:tempo_search.PREFIX]}
        self.assertTrue({self.key(b) for b in seeds} <= first)

    def test_small_exhaustive_pool_does_not_probe(self):
        self.position([1]*4, [1])
        result = placements.generate(self.state, 512, probe_leaders=lambda _: self.fail("extra probe"))
        self.assertTrue(result["exhaustive"])
        self.assertGreater(len(result["layouts"]), tempo_search.PREFIX)

    def test_exhaustion_keeps_previous_gap_moves_before_the_permutation_tail(self):
        self.position([1, 1, 2, 0, 0], [3, 3, 3], low=2)
        with patch.object(placements.client_text, "record", return_value={}):
            shorter = placements.generate(self.state, 128)
            longer = placements.generate(self.state, 512)
        self.assertEqual(longer["total"], 316)
        self.assertTrue(longer["exhaustive"])
        self.assertEqual(shorter["layouts"], longer["layouts"][:len(shorter["layouts"])])

    def test_one_for_two_checks_both_orientations(self):
        self.position([3, 1], [2, 1], low=3)
        links = placements._links(self.state, list(self.widths), ["h0", "h1"], self.widths)
        moves = list(tempo_search._neighbors(self.original, self.widths, 3, 6, links))
        self.assertIn((("s0", 3), ("s1", 5), ("h1", 6)), moves)
        self.assertIn((("s1", 3), ("s0", 4), ("h1", 6)), moves)

    def test_protect_only_enemy_disable_and_self_revive(self):
        self.position([1, 1, 1, 1], [])
        for key, action, target in (("h0", "TActionCardDisable", {"TargetSection":"AllHands"}),
                                     ("h1", "TActionCardDisable", {"TargetSection":"SelfHand"}),
                                     ("h2", "TActionPlayerReviveHeal", {"TargetMode":"Self"}),
                                     ("h3", "TActionPlayerReviveHeal", {"TargetMode":"Opponent"})):
            self.templates[key]["Abilities"] = {"a": {"Action":{"$type":action,"Target":target}}}
        self.assertEqual(tempo_search.control_sources(self.state), {"复活":{"h2"}, "摧毁":{"h0"}})

    def test_disallowed_fastest_cannot_hide_confirmed_runner_up(self):
        # All references saturate. Two swaps are faster and reliable, but
        # the first drops the only revival. Offer the other in the HUD.
        boards = [[("a", 0)], [("b", 0)], [("c", 0)]]
        def run(batch):
            n = batch["samples"]
            rows = []
            for i, e in batch["pairs"]:
                ms = [6000, 2000, 3000][i]
                rows.append(dict(layout=i, enemy=e, kills=n, outcomes="W"*n,
                                 errors=[], unsupported=[], storm=0, hp=100, enemy_hp=0,
                                 ms=ms, killMs=ms, offense=2000, times=[ms]*n))
            return rows
        options = dict(pairs=[(i, 0) for i in range(3)], samples=2)
        comparison = lineup_compare.compare(run, list("abc"), [{}], 16, 2, 41813,
            run(options), None, boards, {k:k for k in "abc"}, tradeoff=lambda i: i == 1)
        self.assertEqual(comparison["groups"][0]["fast"]["id"], 2)
        self.assertTrue(comparison["groups"][0]["fast"]["stable"])

    def test_repeated_past_and_future_effects_restore_the_displaced_candidate(self):
        # All permutations of a roster have identical effects in this fixture.
        # Use distinct orders so a raw tuple comparison cannot pass the test.
        def pack(order):
            return tuple((k, i) for i, k in enumerate(order))

        def key(board):
            return frozenset(dict(board))

        original = pack("abcd")
        stash = "0123456789"
        widths = dict.fromkeys("abcd" + stash, 1)
        pool = [original, *map(pack, islice(combinations(stash, 4), tempo_search.PREFIX + 12))]
        direct = pack("abc0")
        pool.append(direct)
        future = pack("6789")
        before = list(pool)
        pool.append(future)
        same_future = pack("9876")

        def expand(boards):
            duplicate = pack(reversed(dict(pool[1])))
            moves = iter([pool[1], duplicate, pack("0cba"), same_future])
            with patch.object(tempo_search, "_neighbors", return_value=moves):
                result, changed = tempo_search.expand(
                    dict.fromkeys(boards), key, [pool[1]], widths, 0, 3, None)
            return list(result), changed

        partial, count = expand(before)
        self.assertEqual(count, 1)
        self.assertIn(same_future, partial)
        self.assertIn(direct, partial)
        result, count = expand(pool)
        self.assertEqual(count, 0)
        self.assertEqual(result[:-1], partial)
        self.assertEqual(len(result), len(pool))
        self.assertEqual(set(map(key, result)), set(map(key, pool)))


if __name__ == "__main__":
    unittest.main()
