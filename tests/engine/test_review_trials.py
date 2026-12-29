"""Repeatable candidate and manual verification scenarios; no game data needed."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import lineup_compare
import placements
import review_trials as rev
import simulation


def fish(uid, tier, socket, zone="Stash", enchant="", **stats):
    return dict(id=uid, name="Piranha", template="piranha", type="Item", owner="player",
                size="Small", tier=tier, enchant=enchant, attributes=stats,
                tags=["Weapon", "Friend", "Aquatic"], socket=f"Socket_{socket}", section=zone)


class Copies(unittest.TestCase):
    def setUp(self):
        self.bronze = fish("A", "Bronze", 0, CooldownMax=7000, DamageAmount=15)
        self.silver = fish("Z", "Silver", 1, CooldownMax=6000, DamageAmount=15)
        front = dict(fish("B", "Bronze", 4, "Hand"), template="blade", name="Blade")
        self.state = dict(cards=[front, self.bronze, self.silver],
                          state=dict(selection=[]), player=dict(attributes=dict(Level=1)))

    def test_tier_difference_enters_before_shortlist_even_at_low_budget(self):
        with patch("client_text.record", return_value={}):
            for reverse in [False, True]:
                if reverse:
                    self.state["cards"].reverse()
                search = placements.generate(self.state, limit=2)
                self.assertEqual(search["layouts"][0], [["B", 4]])
                self.assertIn("Z", dict(search["layouts"][1]))
                full = placements.generate(self.state, limit=24)
                self.assertEqual(full["layouts"][:2], search["layouts"])
                silver = full["layouts"][1]
                self.assertTrue(any(dict(full["layouts"][i]).get("A") == dict(silver)["Z"]
                                    for i in full["peers"][1]))
                for layout in full["layouts"]:
                    self.assertEqual(len(layout), len(dict(layout)))
                self.assertTrue(any({"A", "Z"} <= dict(b).keys() for b in full["layouts"]))

    def test_variant_identity_includes_effects_without_using_socket_or_id(self):
        for change in [dict(tier="Silver"), dict(enchant="Icy"), dict(tags=["Weapon"]),
                       dict(attributes=dict(CooldownMax=6000, DamageAmount=15)),
                       dict(attributes=dict(CooldownMax=7000, DamageAmount=15, CritChance=10)), {}]:
            with self.subTest(change=change):
                card = dict(deepcopy(self.bronze), id="Z", socket="Socket_3", **change)
                families = simulation._families(dict(cards=[self.bronze, card]),
                                                 [[("A", 2)], [("Z", 2)]], {"A", "Z"})
                self.assertEqual(families[0] != families[1], bool(change))
                self.assertEqual(len(lineup_compare.diverse([0, 1], families, 2)), 2 if change else 1)

    def test_both_copies_reach_paired_evaluation_in_either_order(self):
        for first, other in [(1, 2), (2, 1)]:
            selected = lineup_compare.include_copies([0, first], {first: [other, other]})
            self.assertEqual(selected, [0, first, other])


def raw(layout, wins, samples=16, failed=False):
    return dict(layout=layout, enemy=0, outcomes="W"*wins+"L"*(samples-wins),
                opening_hp=650, hp=40, enemy_hp=50, ms=16000, shield=0, crits=0,
                storm=0, errors=[], unsupported=["unknown"] if failed else [])


class Review(unittest.TestCase):
    def setUp(self):
        self.tracker = rev.Reviews()
        self.report = dict(mode="pve", rows=[dict(index=3, bestWins=16, samples=16, _layoutId=1)])
        self.current = [("original", 3)]
        self.chosen = [("reserve", 6)]
        self.tracker.bind(self.report, [self.current, self.chosen])
        self.state = dict(state=dict(selection=[]), cards=[fish("original", "Bronze", 3, "Hand"),
                                                           fish("reserve", "Silver", 0)])
        self.batches = []

    def verify(self, request, fail=False, corrupt=False):
        @contextmanager
        def worker(packet, warnings, timeout):
            self.assertEqual(packet["layouts"], [self.current, tuple(self.chosen)])
            def run(batch):
                self.batches.append(batch)
                self.assertEqual(batch["pairs"], [[1, 0], [0, 0]])
                n = batch["samples"]
                row = raw(1, n, n, failed=corrupt)
                if fail and len(self.batches) == 1:
                    row["outcomes"] = "LD" + "W"*(n-2)
                return [row,raw(0,n-3,n)]
            yield run
        pool = dict(mode="pve", enemies=[dict(index=2, unknown=False), dict(index=3, unknown=False)])
        with patch("opponents.choose", return_value=pool), \
             patch("battle_engine.request", side_effect=lambda s, b, e, w: dict(layouts=b)), \
             patch("battle_engine.worker", worker):
            return rev.verify(self.state, request, lambda: True)

    def test_lock_pairs_only_selected_copy_and_original_with_fresh_seeds(self):
        for count in (256, 512):
            req = self.tracker.request(self.report, 3)
            self.assertTrue(req.verify)
            self.assertEqual(req.board, tuple(self.chosen))
            self.tracker.apply(self.report, req, self.verify(req))
            self.assertEqual(self.report["rows"][0]["audit"]["wins"], count)
            self.assertEqual(self.report["rows"][0]["originalAudit"]["samples"],count)
        seeds = [b["seed"] + i*7919 for b in self.batches for i in range(b["samples"])]
        self.assertEqual(len(set(seeds)), 512)
        self.assertIsNone(self.tracker.request(self.report, 1))

    def test_one_loss_and_one_draw_trigger_search_and_are_not_erased(self):
        req = self.tracker.request(self.report, 3)
        self.tracker.apply(self.report, req, self.verify(req, fail=True))
        self.assertEqual(self.report["rows"][0]["audit"], dict(wins=254, losses=1, draws=1, samples=256))
        self.assertFalse(self.tracker.request(self.report, 3).verify)
        again = dict(mode="pve", rows=[dict(index=3, bestWins=64, samples=64, _layoutId=0)])
        self.tracker.bind(again, [self.chosen])
        self.assertFalse(self.tracker.request(again, 3).verify)
        self.assertEqual(again["rows"][0]["audit"]["losses"], 1)

    def test_known_loss_cannot_be_hidden_by_a_later_lucky_search(self):
        args = dict(enemy=dict(name="monster", index=3, hp=650),
                    rows=[raw(0, 16), raw(1, 16)], labels=["current", "new"])
        self.assertEqual(simulation._report(**args, seeking=True, missed={0})["recommended"], 1)
        self.assertEqual(simulation._report(**args, seeking=True, missed={0, 1})["recommended"], 0)

    def test_partial_read_or_unknown_mechanic_is_not_a_win(self):
        with self.assertRaises(ValueError):
            self.verify(self.tracker.request(self.report, 3), corrupt=True)
        self.assertFalse(self.tracker.tallies)
        self.assertNotIn("audit", self.report["rows"][0])

    def test_small_gain_can_be_shown_as_perfect_candidate_only_on_request(self):
        args = dict(enemy=dict(name="monster", index=3, hp=650), rows=[raw(0, 15), raw(1, 16)],
                    labels=["current", "new"])
        self.assertEqual(simulation._report(**args)["recommended"], 0)
        candidate = simulation._report(**args, seeking=True)
        self.assertEqual((candidate["recommended"], candidate["reasonCode"]), (1, "uncertain"))
        args["rows"][1]["unsupported"] = ["bad"]
        self.assertEqual(simulation._report(**args, seeking=True)["recommended"], 0)

    def test_training_kill_count_does_not_use_reference_monster_wins(self):
        report = dict(mode="formation", targetHp=750, rows=[
            dict(index=1, samples=16, kills=16, wins=0, _layoutId=0),
            dict(index=2, samples=16, kills=15, wins=16, _layoutId=1)])
        self.tracker.bind(report, [self.current, self.chosen])
        self.assertTrue(self.tracker.request(report, 1).verify)
        self.assertFalse(self.tracker.request(report, 2).verify)
        self.assertEqual(self.tracker.request(report, 1).target, 750)

    def test_controls_are_paired_per_challenger_but_original_keeps_its_losses(self):
        def apply(challenger, wins, prior):
            row = dict(index=3, wins=16, samples=16, bestWins=16, _layoutId=1,
                       best=100, win=100, board="plan", layout=[{}], combatXp=3)
            report = dict(mode="pve", rows=[row])
            self.tracker.bind(report, [self.current, [(challenger, 6)]])
            request = self.tracker.request(report, 3)
            def record(w):
                return dict(samples=256, wins=w, draws=0, losses=256-w,
                            pve=dict(wonMs=w*2000, peak=100, fraction=.5))
            self.tracker.apply(report, request, dict(record(wins), original=record(prior)))
            return row

        first = apply("B", 256, 80)
        self.assertEqual(first["originalAudit"]["wins"], 80)
        # Judging C against the two controls combined would keep it in error.
        second = apply("C", 256, 256)
        self.assertEqual(second["board"], "")
        self.assertEqual(second["layout"], [])
        self.assertNotIn("originalAudit", second)
        self.assertEqual((second["audit"]["wins"], second["audit"]["samples"]), (336, 512))
        self.assertEqual(second["review"], "seek")
        self.assertEqual(second["pve"]["wonMs"], 336*2000)
        third = apply("B", 256, 200)
        self.assertEqual(third["originalAudit"]["wins"], 280)
        self.assertEqual(third["originalAudit"]["samples"], 512)
        self.assertEqual(third["audit"]["wins"], 512)

    def test_mismatched_and_superseded_pairs_never_enter_audit(self):
        req = self.tracker.request(self.report, 3)
        result = self.verify(req)
        result["original"]["samples"] -= 1
        with self.assertRaisesRegex(ValueError, "同批"):
            self.tracker.apply(self.report, req, result)
        self.tracker.plans[3] = tuple(self.current)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.tracker.apply(self.report, req, result)
        self.assertEqual((self.tracker.tallies, self.tracker.controls), ({}, {}))
