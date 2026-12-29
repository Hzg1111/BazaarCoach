"""Repeatable candidate and manual verification scenarios; no game data needed."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import lineup_compare
import placements
import pve_bridge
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

    def test_displaced_same_slot_trials_only_fill_spare_capacity(self):
        base = (("B", 4),)
        silver = (("B", 4), ("Z", 5))
        bronze = (("B", 4), ("A", 5))
        alternate = (("B", 4), ("Z", 5), ("A", 6))
        prior = dict.fromkeys([base, silver, bronze])
        variants = placements._copies(self.state, dict(A=1, Z=1, B=1))
        pairs = placements._comparable_variants(self.state, variants)
        for limit, expected in [(2, []), (3, []), (4, [silver, bronze]), (5, [silver, bronze])]:
            with self.subTest(limit=limit):
                candidate = dict.fromkeys([base, alternate])
                placements._restore_pairs(prior, candidate, pairs, lambda b:b, limit)
                self.assertEqual(list(candidate), [base, alternate, *expected])
                self.assertLessEqual(len(candidate), limit)
        self.assertEqual(list(prior), [base, silver, bronze])
        for kept, missing in [(silver, bronze), (bronze, silver)]:
            chosen = dict.fromkeys([base, alternate, kept])
            placements._restore_pairs(prior, chosen, pairs, lambda b:b, 4)
            self.assertEqual(list(chosen), [base, alternate, kept, missing])
        # Never synthesize a candidate that failed the initial legality check.
        chosen = dict.fromkeys([base, alternate, silver])
        placements._restore_pairs({silver:None}, chosen, pairs, lambda b:b, 5)
        self.assertNotIn(bronze, chosen)

    def test_restoration_respects_effect_equivalence_and_distinct_copy_stats(self):
        variants = {"A": (("Z",), True), "Z": (("A",), False)}
        def compare(left, right):
            state = dict(cards=[left, right])
            return placements._comparable_variants(state, variants)
        left = fish("A", "Bronze", 0, BuyPrice=2, CooldownMax=5000, Ammo=0, DamageAmount=16)
        right = fish("Z", "Bronze", 1, BuyPrice=4, CooldownMax=5000, Ammo=0, DamageAmount=16,
                     PercentChargeReduction=0)
        self.assertEqual(compare(left, right), {})
        for key, value in (("DamageAmount", 30), ("Ammo", 1), ("CooldownMax", 3000)):
            alternative = dict(right, attributes=dict(right["attributes"], **{key:value}))
            self.assertEqual(set(compare(left, alternative)), {"A", "Z"})
        self.assertTrue(compare(dict(left, enchant="Fiery"), dict(right, enchant="Icy")))
        silver = (("B", 3), ("Z", 4))
        moved = (("B", 5), ("Z", 6))
        bronze = (("B", 3), ("A", 4))
        chosen = dict.fromkeys([moved])
        placements._restore_pairs(dict.fromkeys([silver, bronze]), chosen, variants,
                                  lambda board:tuple(k for k, _ in board), 4)
        self.assertEqual(list(chosen), [moved, bronze])


def raw(layout, wins, samples=16, failed=False):
    return dict(layout=layout, enemy=0, outcomes="W"*wins+"L"*(samples-wins),
                opening_hp=650, hp=40, enemy_hp=50, ms=16000, shield=0, crits=0,
                storm=0, errors=[], unsupported=["unknown"] if failed else [])


def tally(wins, minimum, fraction):
    """One complete follow-up group against a 650 HP target."""
    return dict(samples=256, wins=wins, draws=0, losses=256-wins,
                pve=dict(wonMs=wins*2000, peak=round(650*fraction),
                         fraction=fraction, minFraction=minimum))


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

    def verify(self, request, fail=False, corrupt=False, *, batch_rows=None, progress=None):
        @contextmanager
        def worker(packet, warnings, timeout):
            self.assertEqual(packet["layouts"], [self.current, tuple(self.chosen)])
            def run(batch):
                self.batches.append(batch)
                self.assertEqual(batch["pairs"], [[1, 0], [0, 0]])
                n = batch["samples"]
                if batch_rows is not None:
                    self.assertTrue(batch["pveStats"])
                    self.assertEqual(batch["background"], progress is not None)
                    start = (batch["seed"] - request.seed) // 7919
                    return batch_rows(start + n, n)
                row = raw(1, n, n, failed=corrupt)
                if fail and len(self.batches) == 1:
                    row["outcomes"] = "LD" + "W"*(n-2)
                return [row,raw(0,n-3,n)]
            yield run
        pool = dict(mode="pve", enemies=[dict(index=2, unknown=False), dict(index=3, unknown=False)])
        with patch("opponents.choose", return_value=pool), \
             patch("battle_engine.request", side_effect=lambda s, b, e, w: dict(layouts=b)), \
             patch("battle_engine.worker", worker):
            return rev.verify(self.state, request, lambda: True, progress=progress)

    def test_xp_range_uses_wins_even_at_zero_ms_and_never_invents_missing_marks(self):
        stats = dict(wonMs=0, peak=325, fraction=.5, minFraction=.1)
        self.assertEqual(rev.progress_info(stats, 3, 0), dict(wonMs=0, peak=325, minXp=1, maxXp=2))
        self.assertEqual(rev.progress_info(stats, 3, 1), dict(wonMs=0, peak=325, minXp=1, maxXp=3))
        for bad in (None, False, -.01, 1.01, float("nan"), .8):
            with self.subTest(minimum=bad):
                info = rev.progress_info(dict(stats, minFraction=bad), 3, 0)
                self.assertEqual(info, dict(wonMs=0, peak=325, maxXp=2))
        self.assertEqual(rev.progress_info(stats, None, 0), dict(wonMs=0, peak=325))
        self.assertIsNone(rev.progress_info(None, 3, 1))

    def test_manual_and_background_xp_match_including_one_zero_mark_draw(self):
        # The same seeds draw at trial 64 and lose at trial 192. All other
        # candidate fights win. The original never wins, dealing 239–412 HP.
        def pairs(end, n):
            outcome = {64: "D", 192: "L"}.get(end, "W")
            candidate = raw(1, n, n)
            candidate["outcomes"] = "W"*(n-1) + outcome
            candidate["pve"] = dict(wonMs=candidate["outcomes"].count("W")*2000,
                                    peak=325 if outcome == "L" else 0,
                                    fraction=.5 if outcome == "L" else 0,
                                    minFraction={"D": 0, "L": .5, "W": 1}[outcome])
            peak = 412 if end == 128 else 239
            original = raw(0, 0, n)
            original["pve"] = dict(wonMs=0, peak=peak, fraction=peak/650, minFraction=239/650)
            return [candidate, original]

        row = self.report["rows"][0]
        row.update(combatXp=4, pve=dict(wonMs=16000, peak=0, minXp=4, maxXp=4),
                   originalPve=dict(wonMs=0, peak=0, minXp=0, maxXp=0))
        request = self.tracker.request(self.report, 3)
        manual = self.verify(request, batch_rows=pairs)
        ticks = []
        background = self.verify(request, batch_rows=pairs, progress=ticks.append)
        self.assertEqual([b["samples"] for b in self.batches], [64]*4 + [32]*8)
        self.assertEqual(ticks, [64, 128, 192])
        self.assertEqual(manual, background)
        self.assertEqual(background["pve"], dict(wonMs=254*2000, peak=325, fraction=.5, minFraction=0))
        self.assertEqual((background["wins"], background["draws"], background["losses"]), (254, 1, 1))
        self.assertEqual(row["pve"]["minXp"], 4)
        self.tracker.apply(self.report, request, background)
        self.assertEqual(row["audit"]["samples"], 256)
        self.assertEqual(row["pve"], dict(wonMs=254*2000, peak=325, minXp=0, maxXp=4))
        self.assertEqual(row["originalPve"], dict(wonMs=0, peak=412, minXp=2, maxXp=3))

    def test_later_round_extends_only_the_follow_up_sample_range(self):
        row = self.report["rows"][0]
        row.update(combatXp=3, originalPve=dict(wonMs=0, peak=0, minXp=0, maxXp=0))
        first = dict(tally(256, 1, 0), original=tally(0, .5, .6))
        self.tracker.apply(self.report, self.tracker.request(self.report, 3), first)
        self.assertEqual(row["pve"], dict(wonMs=256*2000, peak=0, minXp=3, maxXp=3))
        self.assertEqual(row["originalPve"], dict(wonMs=0, peak=390, minXp=2, maxXp=2))
        second = dict(tally(255, .5, .5), original=tally(0, .2, .9))
        self.tracker.apply(self.report, self.tracker.request(self.report, 3), second)
        self.assertEqual((row["samples"], row["audit"]["samples"], row["originalAudit"]["samples"]),
                         (16, 512, 512))
        self.assertEqual(row["pve"], dict(wonMs=511*2000, peak=325, minXp=2, maxXp=3))
        self.assertEqual(row["originalPve"], dict(wonMs=0, peak=585, minXp=1, maxXp=3))

    def test_missing_batch_floor_stays_unknown_after_more_clicks(self):
        new = dict(wonMs=0, peak=325, fraction=.5, minFraction=.1)
        old = dict(wonMs=0, peak=585, fraction=.9)
        mixed = rev.merge_progress([new, old, new])
        self.assertEqual(mixed, old)
        row = self.report["rows"][0]
        row["combatXp"] = 3
        for number in range(3):
            group = dict(tally(256, 1, 0), original=tally(0, .1, .5))
            if number == 1:
                group["original"]["pve"] = mixed
            self.tracker.apply(self.report, self.tracker.request(self.report, 3), group)
            self.assertEqual(row["pve"]["minXp"], 3)
            if number:
                self.assertNotIn("minFraction", row["originalAudit"]["pve"])
                self.assertEqual(row["originalPve"], dict(wonMs=0, peak=585, maxXp=3))
        self.assertEqual(row["originalAudit"]["samples"], 768)

    def test_missing_telemetry_does_not_resurface_as_a_partial_range(self):
        row = self.report["rows"][0]
        row["combatXp"] = 3
        for number in range(2):
            result = dict(tally(256, 1, 0), original=tally(0, .1, .5))
            if number == 0:
                result.pop("pve")
            self.tracker.apply(self.report, self.tracker.request(self.report, 3), result)
            self.assertIsNone(row["pve"])
            self.assertEqual(row["originalPve"], dict(wonMs=0, peak=325, minXp=1, maxXp=2))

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
                return tally(w, 1, 0) if w == 256 else tally(w, .1, .5)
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
        self.assertEqual((second["pve"]["minXp"], second["pve"]["maxXp"]), (1, 3))
        third = apply("B", 256, 200)
        self.assertEqual(third["originalAudit"]["wins"], 280)
        self.assertEqual(third["originalAudit"]["samples"], 512)
        self.assertEqual(third["audit"]["wins"], 512)
        self.assertEqual(third["pve"]["minXp"], 3)

    def test_next_event_cannot_reuse_xp_from_the_same_slot_and_board(self):
        self.report["rows"][0]["combatXp"] = 3
        self.tracker.apply(self.report, self.tracker.request(self.report, 3),
                           dict(tally(256, 1, 0), original=tally(0, .1, .5)))
        client = pve_bridge.Bridge(Path(__file__), "test")
        self.addCleanup(client.close)
        monsters = [dict(id=f"m{i}", type="CombatEncounter", name="same") for i in range(3)]
        state = dict(source="coach_snapshot", session="test", seq=2, t=int(time.time()*1000),
                     state=dict(name="Choice", selection=[c["id"] for c in monsters]),
                     cards=self.state["cards"] + monsters, run=dict(day=1, hour=3),
                     player=dict(hero="Vanessa", attributes=dict(Level=1, HealthMax=650)))
        client.event = pve_bridge._event(dict(state, run=dict(day=1, hour=2)))
        self.assertIsNotNone(client.event)
        client.reviews = self.tracker
        with patch.object(pve_bridge, "_snapshot", return_value=state), \
             patch.object(pve_bridge, "_information", return_value={}):
            client._observe()
        self.assertEqual(client.event, pve_bridge._event(state))
        row = dict(index=3, samples=16, bestWins=16, _layoutId=1, combatXp=4,
                   pve=dict(wonMs=32000, peak=0, minXp=4, maxXp=4))
        report = dict(mode="pve", rows=[row])
        client.reviews.bind(report, [self.current, self.chosen])
        self.assertNotIn("audit", row)
        self.assertNotIn("originalAudit", row)
        self.assertEqual(row["pve"]["wonMs"], 32000)
        client.reviews.apply(report, client.reviews.request(report, 3),
                             dict(tally(255, .2, .2), original=tally(0, 0, 0)))
        self.assertEqual(row["pve"], dict(wonMs=255*2000, peak=130, minXp=1, maxXp=4))
        self.assertEqual(row["originalPve"], dict(wonMs=0, peak=0, minXp=0, maxXp=0))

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
