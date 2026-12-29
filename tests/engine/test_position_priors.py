"""Offline tests of sparse community nominations, held pairs and wave identity."""
from itertools import islice, permutations
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/engine"))
import board_rules
import experience
import position_priors


def pack(order):
    return tuple((card, i) for i, card in enumerate(order))


class PositionPriors(unittest.TestCase):
    def test_only_signalled_owned_instances_and_never_self_pairs(self):
        templates = dict(a="3191df3b-7e7d-4df9-9395-6fffd4207f6d",
                         b="aca8450d-9f03-44bd-87b8-28f412b1bf56",
                         x="unseen", y=None)
        templates["copy"] = templates["a"]
        edges = position_priors.edges(templates)
        self.assertEqual(edges, position_priors.edges(dict(reversed(list(templates.items())))))
        adjacent, before, left, right = edges
        self.assertGreater(adjacent["a", "b"], adjacent["b", "a"])
        self.assertEqual(adjacent["copy", "b"], adjacent["a", "b"])
        for bank in (adjacent, before):
            self.assertTrue(all(templates[a] != templates[b] and
                                {a, b}.isdisjoint(("x", "y")) for a, b in bank))
        self.assertTrue(all(0 < w <= 1 for bank in edges for w in bank.values()))
        self.assertEqual(position_priors.edges({"a": None, "b": "unknown"}), ({}, {}, {}, {}))
        self.assertTrue((left.keys() | right.keys()).isdisjoint(("x", "y")))

    def make_plan(self, priors):
        # Same pair of instances, but one is two cells wide and a gap can
        # break physical adjacency without changing left-to-right order.
        cards = [dict(id=k, template=k.upper(), type="Item", tier="Bronze",
                      owner="player", section="Hand", socket=f"Socket_{pos}",
                      size=size, attributes={})
                 for k,pos,size in (("a", 2, "Medium"), ("b", 5, "Small"),
                                    ("c", 6, "Small"), ("d", 7, "Small"))]
        state = dict(cards=cards, player=dict(attributes=dict(Level=2)), state=dict(selection=[]))
        inv = board_rules.Inventory(state, check_locks=False)
        links = SimpleNamespace(targets={c["id"]: (set(), {}, False, set()) for c in cards})
        plan = experience.Plan()
        with patch.object(position_priors, "edges", return_value=priors) as lookup:
            plan.start(state, inv, links, lambda board: board)
        lookup.assert_called_once_with({k:k for k in "abcd"})
        self.assertFalse(plan.rules.active)
        return plan, tuple(inv.original)

    def test_contact_and_precedence_have_different_gap_semantics(self):
        plan, b = self.make_plan(({("a", "b"): .6}, {("a", "b"): .4}, {}, {}))
        touching = (("a", 2), ("b", 4), ("c", 6), ("d", 7))
        reversed_pair = (("b", 2), ("a", 3), ("c", 6), ("d", 7))
        self.assertGreater(plan.preference(b), plan.preference(reversed_pair))
        self.assertGreater(plan.preference(touching), plan.preference(b))
        for other in plan._prior_moves(b):
            self.assertTrue(plan.inv.legal(other))
            self.assertEqual(set(dict(other)), set(dict(b)))
            self.assertEqual(len(other), len(b))

    def test_prior_only_can_pair_two_existing_orders_without_replacing_seed(self):
        plan, b = self.make_plan(({}, {}, {"d":.5}, {"a":.7}))
        self.assertTrue(plan.active)
        best, reason, learned = next(iter(plan._ranked(b)))
        self.assertTrue(learned)
        self.assertEqual(reason, "pattern")
        self.assertGreater(plan.preference(best), plan.preference(b))
        self.assertTrue(plan.inv.legal(best))
        self.assertEqual(best[-1][0], "a")
        other = (("c", 2), ("b", 3), ("a", 4), ("d", 7))
        candidates = dict.fromkeys([b, best, other])
        output = list(plan.waves(candidates, ()))
        self.assertEqual(output, list(candidates))
        self.assertIn((0, 1, "pattern"), plan.pairs)
        self.assertTrue({0, 1} <= plan.required())
        self.assertGreaterEqual(plan.report()["community"], 1)

    def test_no_signal_no_extra_work(self):
        plan, b = self.make_plan(({}, {}, {}, {}))
        self.assertFalse(plan.active)
        self.assertEqual(plan.preference(b), 0.)
        self.assertEqual(list(plan._prior_moves(b)), [])
        self.assertEqual(list(plan._ranked(b)), [])
        self.assertEqual(plan.required(), set())

    def test_restored_parked_board_cannot_renumber_later_probes(self):
        # Two insertions reuse future layouts. A third re-introduces the
        # previously displaced layout at 63. Both future collisions must
        # recover distinct replacements, never the now-active board at 63.
        raw = [pack("abcdef"), *map(pack, islice(permutations("abcdex"), 140))]
        raw[128] = pack("bcdefa")
        plan = experience.Plan()
        plan.active = True
        plan.inv = SimpleNamespace(original=raw[0])
        plan.key_for = lambda b:b
        proposals = {raw[0]:[raw[128]], raw[1]:[raw[129], raw[63]]}
        plan._ranked = lambda b: iter((x, "pattern", True) for x in proposals.get(b, ()))
        history = {}
        def probe(boards, ids):
            for i in ids:
                self.assertNotIn(i, history)
                history[i] = boards[i]
            return [1]
        result = list(plan.waves(dict.fromkeys(raw), (), probe))
        self.assertEqual(len(result), len(raw))
        self.assertEqual(set(result), set(raw))
        for i, board in history.items():
            self.assertEqual(result[i], board)
        for a, b, _ in plan.pairs:
            self.assertIn(result[b], proposals[result[a]])
