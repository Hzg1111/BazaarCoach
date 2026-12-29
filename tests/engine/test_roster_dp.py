"""Independent checks of the bounded reserve knapsack and packed layouts."""
from itertools import combinations
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import placements
import roster_dp


class RosterSearch(unittest.TestCase):
    def setUp(self):
        self.state = {"cards": []}
        self.original, self.widths, self.templates = [], {}, {}
        records = patch.object(placements.client_text, "record", lambda c: self.templates[c["id"]])
        records.start()
        self.addCleanup(records.stop)

    def add(self, key, slot=None, width=1, *, effects=(), tags=(), **attrs):
        size = {1: "Small", 2: "Medium", 3: "Large"}[width]
        card = dict(id=key, type="Item", owner="player", tier="Gold", size=size,
                    section="Hand" if slot is not None else "Stash",
                    socket=f"Socket_{slot}", attributes=attrs)
        self.state["cards"].append(card)
        self.templates[key] = dict(Size=size, Tiers={"Gold": {}}, HiddenTags=tags,
                                   Abilities=dict(enumerate(effects)))
        self.widths[key] = placements._width(card)
        if slot is not None:
            self.original.append((key, slot))

    def proposals(self, low=0, space=10, limit=96):
        hand = list(dict(self.original))
        links = placements._links(self.state, list(self.widths), hand, self.widths)
        boards = list(roster_dp.propose(self.state, tuple(self.original), self.widths,
                                        low, space, links, limit))
        self.assertLessEqual(len(boards), limit)
        self.assertEqual(len(boards), len({frozenset(dict(b)) for b in boards}))
        for board in boards:
            self.assertEqual(len(board), len(dict(board)))
            cells = [i for k, slot in board for i in range(slot, slot + self.widths[k])]
            self.assertEqual(len(cells), len(set(cells)))
            self.assertTrue(set(cells) <= set(range(low, low + space)))
            self.assertLessEqual(sum(self.widths.values()) - len(cells), 10)
            self.assertTrue(set(dict(board)) - set(hand))
        return boards

    def test_top_masks_match_exhaustive_small_inventory(self):
        keys = list("abcdefgh")
        widths = dict(zip(keys, [1, 2, 3, 1, 1, 2, 1, 2]))
        stash = set("efgh")
        scores = [4, 2, 11, 3, 1, 3, 6, 1]
        actual = roster_dp._knapsack(keys, widths, scores, 7, stash)
        expected = [[[], [], []] for _ in range(8)]
        for n in range(9):
            for chosen in combinations(range(8), n):
                size = sum(widths[keys[i]] for i in chosen)
                if size <= 7:
                    count = min(2, sum(keys[i] in stash for i in chosen))
                    expected[size][count].append((sum(scores[i] for i in chosen),
                                                  sum(1 << i for i in chosen)))
        for size, banks in enumerate(expected):
            for count, rows in enumerate(banks):
                self.assertEqual(actual[size][count], sorted(rows, reverse=True)[:roster_dp._KEEP])

    def test_joint_exchange_selects_two_fast_hits_and_keeps_locked_card(self):
        self.add("locked", 3, tags=["Unstashable"])
        self.add("weak", 4, 3, DamageAmount=1)
        self.add("slow", width=2, CooldownMax=10000, DamageAmount=30)
        self.add("fast", width=2, CooldownMax=1000, DamageAmount=20)
        self.add("tiny", width=2, Tiny=1, CooldownMax=2500, DamageAmount=50)
        self.add("loot", DamageAmount=999, effects=[{"WorksIn": "OutOfCombatOnly"}])
        self.add("bag", DamageAmount=999, effects=[{"ActiveIn": "StashOnly"}])
        self.add("sell", DamageAmount=999, effects=[{"Trigger": {"$type": "TTriggerOnCardSold"}}])
        boards = self.proposals(3, 4)
        self.assertEqual(set(dict(boards[0])), {"locked", "fast", "tiny"})
        for board in boards:
            self.assertIn("locked", dict(board))
            self.assertTrue({"loot", "bag", "sell"}.isdisjoint(dict(board)))

    def test_directed_pair_and_full_stash(self):
        self.add("keep", 2, 3, DamageAmount=100)
        self.add("bench", 5, 3, DamageAmount=1)
        target = {"$type": "TTargetCardPositional", "Origin": "Self", "TargetMode": "RightCard",
                  "Conditions": {"$type": "TCardConditionalTag", "Operator": "Any", "Tags": ["Weapon"]}}
        self.add("linked", width=2, effects=[{"ActiveIn": "HandAndStash", "Action": {"Target": target}}])
        self.add("blade", DamageAmount=30)
        self.templates["blade"]["Tags"] = ["Weapon"]
        self.add("ticket", effects=[{"ActiveIn": "HandAndStash", "Action": {
            "$type": "TAuraActionCardModifyAttribute", "AttributeType": "BuyPrice",
            "Target": {"$type": "TTargetCardSection", "TargetSection": "SelectionSet"}}}])
        self.add("map", effects=[{"ActiveIn": "HandAndStash", "WorksIn": "CombatOnly",
                                  "Trigger": {"$type": "TTriggerOnCardQuestCompleted"}}])
        for i in range(5):
            self.add(f"loot{i}", effects=[{"ActiveIn": "StashOnly"}])
        boards = self.proposals(2, 6)
        self.assertEqual(len(boards), 2)
        for board in boards:
            slots = dict(board)
            self.assertEqual(slots["linked"] + 2, slots["blade"])

    def test_prefix_and_input_order_independence(self):
        for i in range(10):
            self.add(f"h{i}", i, CooldownMax=2000, DamageAmount=8 + i)
        self.assertFalse(self.proposals())
        for i in range(10):
            self.add(f"s{i}", CooldownMax=3100, DamageAmount=8 + i, ShieldApplyAmount=20 - i)
        boards = self.proposals()
        self.assertGreaterEqual(len(boards), 60)
        self.widths = dict(reversed(self.widths.items()))
        self.state["cards"].reverse()
        self.assertEqual(boards, self.proposals())
        for limit in (0, 1, 8, 32):
            self.assertEqual(self.proposals(limit=limit), boards[:limit])


if __name__ == "__main__":
    unittest.main()
