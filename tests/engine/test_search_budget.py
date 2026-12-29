"""Exercise both search paths without game data or a real combat worker."""
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import pve_bridge
import simulation as sim
from reference_probe import ReferenceCache


PROBE = 75613
SEED = 41813
CHECK = SEED + 1013904223


class SearchBudget(unittest.TestCase):
    def setUp(self):
        self.calls, self.sessions = [], []
        self.confirm = False
        self.cards = [
            dict(id=k, template=k, name=k, owner="player", type="Item", tier="Gold",
                 section="Hand" if i < 10 else "Stash", socket=f"Socket_{i % 10}",
                 size="Small", tags=["Weapon"], attributes=dict(CooldownMax=3000, DamageAmount=i+1))
            for i, k in enumerate("abcdefghijklmnop")
        ]
        self.enterContext(patch.object(sim.client_text, "record", self.record))
        self.enterContext(patch.object(sim.client_text, "lookup", lambda c: c))
        self.enterContext(patch.object(sim.hero_hp, "_growth", return_value=[100] * 30))
        self.enterContext(patch.object(sim.battle_engine, "game_mode", return_value={}))
        self.enterContext(patch.object(sim.battle_engine, "worker", self.worker))

    @staticmethod
    def record(card):
        # Only boards fielding "a" need five actual fights per seed.
        right = {"$type": "TTargetCardPositional", "Origin": "Self", "TargetMode": "RightCard"}
        effects = dict(cd=dict(Action=dict(AttributeType="PercentCooldownReduction", Target=right)))
        if card["template"] == "a":
            effects["damage"] = dict(Action={"$type": "TReferenceValuePlayerAttribute",
                                              "AttributeType": "HealthMax", "Target": {"TargetMode": "Opponent"}})
        return dict(Type=card["type"], Tiers={"Gold": {}}, Tags=["Weapon"], Auras=effects)

    @contextmanager
    def worker(self, packet, warnings, **kwargs):
        self.sessions.append(packet["layouts"])
        training = len(packet["enemies"]) == 3

        def execute(batch):
            rows = []
            seed, n = batch["seed"], batch["samples"]
            self.assertIn((seed, n), ((PROBE, 2), (CHECK, 16)))
            for i, enemy in batch["pairs"]:
                self.calls.append((seed, i, enemy, batch.get("targetHp")))
                # Candidate 1 always wins discovery. Only the fresh trials
                # determine whether the displayed recommendation should change.
                better = i == 1 and (seed == PROBE or self.confirm)
                win = training or better
                ms = 1000 if better else 3000 if i == 0 else 4000
                row = dict(layout=i, enemy=enemy, outcomes=("W" if win else "L") * n,
                           ms=ms, killMs=ms if win else None, times=[ms]*n, hits=[5000]*n,
                           offense=5000, hp=int(win), enemy_hp=int(not win), shield=0,
                           crits=0, errors=[], unsupported=[], storm=0)
                if batch.get("timeline"):
                    row["timelines"] = [[ms, 5000] for _ in range(n)]
                rows.append(row)
            return rows

        yield execute

    def search(self, training, **options):
        self.calls.clear()
        self.sessions.clear()
        enemies = [dict(index=i+1, name=f"e{i}", unknown=False, hp=500, cards=[]) for i in range(2)]
        offers = [] if training else [dict(id=e["name"], name=e["name"], type="CombatEncounter") for e in enemies]
        state = dict(run=dict(day=4), player=dict(hero="Vanessa", attributes=dict(Level=5, HealthMax=1000)),
                     cards=self.cards+offers, state=dict(selection=[c["id"] for c in offers]))
        pool = dict(mode="stress" if training else "pve", enemies=enemies, warnings=[])
        with patch.object(sim.opponents, "choose", return_value=pool):
            result = sim.simulate(state, limit=128, seed=SEED, probe_seed=PROBE, retain_packet=True,
                                  formation_review=training, timeline=training, **options)
        self.assertEqual(result["tested"], 128)
        self.assertGreater(result["expanded"], 0)
        self.assertEqual(self.sessions[0], self.sessions[-1][:64])
        self.assertEqual(len(set(self.calls)), len(self.calls), "duplicate worker evaluations")
        return result

    def test_pve_shared_prefix_and_fresh_confirmation_even_on_cache_hit(self):
        cache = ReferenceCache()
        for confirmed in (False, True):
            self.confirm = confirmed
            out = self.search(False, cache=cache)
            probes = {(i, e) for seed, i, e, _ in self.calls if seed == PROBE}
            expected = {(i, e) for i in range(128) for e in range(2)}
            self.assertEqual(probes, set() if self.confirm else expected)
            for e, report in enumerate(out["reports"]):
                self.assertIn((CHECK, 1, e, None), self.calls)
                self.assertEqual(report["recommended"], int(self.confirm))

    def test_formation_mixed_hp_profiles_and_reference_battles(self):
        hp = sim.hero_hp.training_hp(4)
        for confirmed in (False, True):
            self.confirm = confirmed
            out = self.search(True, full_probe=True)
            boards = self.sessions[-1]
            for part in (boards[:64], boards[64:]):
                self.assertEqual({"a" in b for b in part}, {False, True})
            for seed in (PROBE, CHECK):
                ids = {i for s, i, _, _ in self.calls if s == seed}
                if seed == PROBE:
                    self.assertEqual(ids, set(range(128)))
                else:
                    self.assertTrue({0, 1} <= ids < set(range(128)))
                expected = [(i, e, None) for i in ids for e in range(3)]
                expected.extend((i, 2, (hp * m + 3) // 4)
                                for i in ids if "a" in boards[i] for m in (5, 6, 7, 8))
                actual = [(i, e, h) for s, i, e, h in self.calls if s == seed]
                self.assertEqual(Counter(actual), Counter(expected))
            info = pve_bridge._formation_info(dict(pve_bridge._idle(), day=4))
            rows = pve_bridge._formation_summary(info, out)["rows"]
            self.assertEqual([r["_layoutId"] for r in rows if r["recommended"]], [int(self.confirm)])

    def test_warm_formation_cache_reuses_only_the_eligible_discovery_rows(self):
        cache = ReferenceCache()
        cold = self.search(True, cache=cache)
        checks = {call for call in self.calls if call[0] == CHECK}
        warm = self.search(True, cache=cache)
        self.assertEqual(cold["_boards"], warm["_boards"])
        self.assertEqual(cold["comparison"], warm["comparison"])
        self.assertTrue(checks)
        self.assertEqual(checks, {call for call in self.calls if call[0] == CHECK})
        # Ordinary timelines are not cached. Reference battles and exact
        # HP-dependent probes (including secondary HP levels) must be reused.
        regular = {i for i, board in enumerate(self.sessions[-1]) if "a" not in board}
        self.assertEqual({call for call in self.calls if call[0] == PROBE},
                         {(PROBE, i, 2, None) for i in regular})

    def test_starting_points_exclude_bad_rows_and_repeat_rosters(self):
        boards = [list(zip(order, range(len(order)))) for order in
                  ("ab", "ba", "bc", "cd", "de", "ef", "fg", "gh", "")]
        rows = [dict(layout=i, enemy=0, outcomes="WW", killMs=100+i,
                     errors=[], unsupported=[], storm=0) for i in range(len(boards))]
        rows[2]["errors"] = ["failed"]
        rows[3]["unsupported"] = ["unknown"]
        rows[4]["outcomes"] = "XX"
        rows[5]["storm"] = 1
        rows[6]["screened"] = True
        self.assertEqual(sim._starts(rows, boards, True), [0, 7])
