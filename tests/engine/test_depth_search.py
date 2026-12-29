"""Bounded roster diversity, directed links and nested scan levels."""
from collections import Counter
from itertools import combinations
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import placement_effects
import placements


DEPTHS = (24, 32, 64, 128, 256, 512)
WEAPON = {"$type": "TCardConditionalTag", "Tags": ["Weapon"], "Operator": "Any"}


def target(mode, condition=None):
    return {"$type": "TTargetCardPositional", "Origin": "Self",
            "TargetMode": mode, "Conditions": condition}


class DepthSearch(unittest.TestCase):
    def setUp(self):
        self.state = {"cards": [], "player": {"attributes": {"Level": 6}}, "state": {}}
        self.templates = {}
        self.widths = {}
        records = patch.object(placements.client_text, "record", lambda c: self.templates[c["id"]])
        records.start()
        self.addCleanup(records.stop)

    def add(self, name, slot=None, width=1, *, weapon=False, effect=None, skill=False):
        kind = "Skill" if skill else "Item"
        if not skill:
            self.widths[name] = width
        item = dict(id=name, name=name, tier="Gold", owner="player", type=kind,
                    section="Stash" if slot is None else "Hand", socket=f"Socket_{slot}",
                    size={1: "Small", 2: "Medium", 3: "Large"}[width], attributes={})
        if slot is None and not skill:
            pos = sum(self.widths[c["id"]] for c in self.state["cards"]
                      if c["type"]=="Item" and c["section"]=="Stash")
            item["socket"] = f"Socket_{pos}"
        self.state["cards"].append(item)
        data = self.templates[name] = {"Tiers": {"Gold": {}}, "Tags": ["Weapon"] if weapon else []}
        if effect:
            data["Auras"] = {"0": {"Action": {"Target": effect}}}
        return item

    def levels(self, enemies=()):
        previous = []
        key = placement_effects.make_key(self.state, self.widths, enemies)
        for limit in DEPTHS:
            result = placements.generate(self.state, limit, enemies=enemies)
            boards = result["layouts"]
            self.assertLessEqual(len(boards), limit)
            self.assertEqual(previous, boards[:len(previous)])
            self.assertEqual(len({key(board) for board in boards}), len(boards))
            for board in boards:
                self.assertEqual(len(board), len(dict(board)))
                cells = [i for k, slot in board for i in range(slot, slot + self.widths[k])]
                self.assertEqual(len(cells), len(set(cells)))
                self.assertTrue(all(result["low"] <= i <= result["high"] for i in cells))
                self.assertLessEqual(sum(self.widths.values()) - len(cells), 10)
            previous = boards
            yield limit, result

    def test_full_board_diversity_and_new_rightmost_weapon(self):
        self.add("scope", 0, effect=target("RightCard", WEAPON))
        self.add("sword", 1, 2, weapon=True)
        self.add("haste", 3, weapon=True, effect=target("Neighbor"))
        self.add("weights", 4)
        self.add("spark", 5)
        self.add("cannon", 6, 2, weapon=True)
        self.add("bow", 8, 2, weapon=True)
        self.add("shuriken", weapon=True)
        self.add("astrolabe", width=2)
        self.add("wheel", width=2, effect=target("Neighbor"))
        self.add("siege", width=3, weapon=True)
        self.add("right-eye", skill=True, effect={"$type": "TTargetCardXMost",
                 "TargetMode": "RightMostCard", "TargetSection": "SelfHand", "Conditions": WEAPON})
        self.templates["enemy"] = {"Tiers": {"Gold": {}}, "Abilities": {
            "0": {"Action": {"Target": target("LeftCard")}}}}
        enemies = [{"cards": [{"id": "enemy", "type": "Item", "tier": "Gold"}]}]
        outputs = placements.output_ids(self.state)
        for limit, result in self.levels(enemies):
            boards = result["layouts"]
            self.assertEqual(len(boards), limit)
            self.assertEqual(sorted(outputs), result["outputs"])
            groups = [placements.formation_group(b, outputs) for b in boards]
            members = Counter(m for m, _ in groups)
            original = groups[0][0]
            # The first four tiers keep the old diversity budget here. The
            # deepest tier reserves extra places only for one-step coverage.
            self.assertLessEqual(members[original], 32 if limit==512 else 24)
            quick = Counter(m for m, _ in groups[:24])
            self.assertTrue(all(n <= max(2, quick[m]) for m, n in members.items() if m != original))
            if limit >= 64:
                self.assertGreaterEqual(len(members), min(limit * 0.7, 300))
                self.assertGreaterEqual(len({core for _, core in groups}), 35)
                self.assertTrue(any("scope" not in dict(b) and b[-1][0] == "shuriken" for b in boards))
                self.assertTrue(all(sum(self.widths[k] for k, _ in b) >= 9 for b in boards[24:]))

    def test_twenty_items_no_interaction_no_repeated_rosters(self):
        for i in range(10):
            self.add(f"hand{i}", i)
            self.add(f"reserve{i}")
        for limit, result in self.levels():
            members = {frozenset(dict(board)) for board in result["layouts"]}
            self.assertEqual(len(members), limit)
            self.assertTrue(all(len(group) == 10 for group in members))

    def test_resume_all_pair_swaps_and_direct_substitutions_after_quick_search(self):
        # Ten distinct receivers with directional effects. The linked-order
        # stream alone can fill the old 24-position budget for the original.
        hand = [f"hand{i}" for i in range(10)]
        reserves = [f"reserve{i}" for i in range(10)]
        for i, key in enumerate(hand):
            self.add(key, i, weapon=True, effect=target("LeftCard"))
            self.add(reserves[i], weapon=True)
        moves = set()
        for i, j in combinations(range(10), 2):
            pair = hand.copy()
            pair[i], pair[j] = pair[j], pair[i]
            moves.add(tuple(pair))
        direct = {tuple(hand[:i] + [key] + hand[i + 1:])
                  for i in range(10) for key in reserves}
        for depth, result in self.levels():
            orders = {tuple(dict(b)) for b in result["layouts"]}
            self.assertIn((hand[-1], *hand[1:-1], hand[0]), orders)
            if depth >= 256:
                self.assertTrue(moves <= orders)
                self.assertTrue(direct <= orders)
            if depth == 64:
                self.assertGreaterEqual(len({frozenset(order) for order in orders}), 45)
        for n in (1, 2, 6, 12, 23, 25, 48, 65, 167):
            self.assertEqual(placements.generate(self.state, n)["layouts"], result["layouts"][:n])

    def test_swapping_equal_width_cards_preserves_socket_gaps(self):
        self.add("left", 0, effect=target("RightCard"))
        self.add("middle", 1, 2)
        self.add("right", 8)
        self.add("reserve")
        quick = placements.generate(self.state, 24)["layouts"]
        self.assertIn([["right", 0], ["middle", 1], ["left", 8]], quick)

    def test_pair_swaps_keep_same_tick_order_when_links_do_not_change(self):
        # No adjacency or edge bonuses. A shared cooldown plus an on-use
        # listener still makes all 45 pair exchanges distinguishable.
        for i in range(10):
            self.add(str(i), i)["attributes"]["CooldownMax"] = 3000
        self.templates["0"]["Abilities"] = {"0": {
            "Trigger": {"$type": "TTriggerOnItemUsed"}, "Action": {}}}
        boards = placements.generate(self.state, 128)["layouts"]
        swaps = {tuple(dict(b)) for b in boards if len(b) == 10 and
                 sum(key != str(i) for i, (key, _) in enumerate(b)) == 2}
        self.assertEqual(len(swaps), 45)

    def test_small_pool_becomes_exhaustive_without_replacing_quick_prefix(self):
        self.state["player"]["attributes"]["Level"] = 1
        self.add("a", 3)
        self.add("b", 4)
        self.add("c", effect=target("RightCard"))
        for limit, result in self.levels():
            self.assertEqual(result["total"], 72)
            self.assertEqual(result["exhaustive"], limit >= 72)

    def test_output_ids_include_enchantment_and_non_weapon_sources(self):
        self.add("weapon", 0, weapon=True)
        self.add("burn", 1)["attributes"]["BurnApplyAmount"] = 4
        self.add("shield", 2)["attributes"]["ShieldApplyAmount"] = 80
        self.add("poison")["enchant"] = "Toxic"
        self.templates["poison"]["Enchantments"] = {"Toxic": {"Attributes": {"PoisonApplyAmount": 2}}}
        self.add("offer", weapon=True)
        self.state["state"]["selection"] = ["offer"]
        self.assertEqual(placements.output_ids(self.state), {"weapon", "burn", "poison"})
