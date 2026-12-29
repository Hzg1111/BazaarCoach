"""Regression tests for equivalent-layout filtering, using offline templates."""
from itertools import permutations
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import placement_effects as fx
from placements import _pack


def relative(mode, **kwargs):
    return {"$type": "TTargetCardPositional", "TargetMode": mode, "Origin": "Self", **kwargs}


def edge(mode, tag=None):
    cond = {"$type": "TCardConditionalTag", "Tags": [tag], "Operator": "Any"} if tag else None
    return {"$type": "TTargetCardXMost", "TargetSection": "SelfHand",
            "TargetMode": mode, "Conditions": cond}


class PlacementEffects(unittest.TestCase):
    def setUp(self):
        self.state, self.widths, self.templates = {"cards": []}, {}, {}
        records = patch.object(fx.client_text, "record", lambda c: self.templates.get(c["id"], {}))
        records.start()
        self.addCleanup(records.stop)

    def add(self, name, target=None, *, width=1, cooldown=0, kind="Item", tags=(), **fields):
        if kind == "Item":
            self.widths[name] = width
        self.state["cards"].append(dict(id=name, owner="player", type=kind, tier="Bronze",
                                        attributes={"CooldownMax": cooldown}, **fields))
        data = self.templates[name] = {"Tiers": {"Bronze": {}}, "Tags": list(tags)}
        if target:
            data["Abilities"] = {"0": {"Action": {"Target": target}}}
        return data

    def compile(self, enemies=()):
        key = fx.make_key(self.state, self.widths, enemies)
        return lambda order: key(_pack(order, self.widths, 0))

    def test_opening_and_reactive_effect_order_without_cooldowns(self):
        for n in "abc":
            self.add(n)
        for kind in ("TTriggerOnFightStarted","TTriggerOnItemUsed"):
            for n,action in (("a","TActionPlayerShieldApply"),("b","TActionPlayerDamage")):
                self.templates[n]["Abilities"] = {"0":{"Priority":"Medium","Trigger":{"$type":kind},
                    "Action":{"$type":action}}}
            key = self.compile()
            self.assertNotEqual(key("abc"),key("bac"))
            self.assertEqual(key("abc"),key("acb"))

    def test_shrimp_board_random_whole_hand_and_order_sensitive_haste(self):
        # Langxian, Zoarcid, Cannon, Astrolabe, Pop Snappers, Mantis Shrimp, Flint Stones.
        self.add("l", width=2, cooldown=8000)
        self.add("z", relative("Neighbor"), cooldown=8000)
        self.add("c", width=2, cooldown=4000)
        self.add("a", {"$type": "TTargetCardRandom", "TargetSection": "SelfHand"},
                 width=2, cooldown=5000)
        self.add("p", cooldown=3000)
        self.add("s", cooldown=9000)
        self.add("f", cooldown=6000)
        key = self.compile()
        self.assertEqual(key("lzcapsf"), key("lzcfpsa"))
        self.assertEqual(key("lzcapsf"), key("lzcapfs"))
        self.assertNotEqual(key("lzcapsf"), key("lzacpsf"))
        self.assertNotEqual(key("lzcapsf"), key("czlapsf"))
        self.assertEqual(len({key(order) for order in permutations(self.widths)}), 42)

    def test_relative_direction_trigger_and_enchanted_prerequisite(self):
        for name in "abcd":
            self.add(name)
        self.add("x", enchant="Fire")["Enchantments"] = {"Fire": {"Auras": {
            "0": {"Prerequisites": [{"Subject": relative("LeftCard")}]},
            "1": {"Trigger": {"Subject": relative("RightCard")}}}}}
        key = self.compile()
        self.assertEqual(key("axbcd"), key("axbdc"))
        self.assertNotEqual(key("axbcd"), key("bxacd"))
        self.assertNotEqual(key("axbcd"), key("axcbd"))
        self.assertNotEqual(key("axbcd"), key("cxbad"))
        self.assertEqual(key("abcd"), key("bcda"))
        self.assertNotEqual(key("abcd"), key("abcx"))

    def test_all_left_or_right_filters_only_active_receivers(self):
        for name in "abcd":
            self.add(name, tags=["Weapon"] if name in "ab" else [])
        tag = {"$type": "TCardConditionalTag", "Tags": ["Weapon"], "Operator": "All"}
        support = self.add("x")
        for side in ("AllLeftCards", "AllRightCards"):
            support["Auras"] = {"0": {"Action": {"Target": relative(side, Conditions=tag)}}}
            key = self.compile()
            self.assertEqual(key("acxdb"), key("axdcb"))
            self.assertEqual(key("abxcd"), key("baxcd"))
            self.assertNotEqual(key("acxdb"), key("abxcd"))

    def test_skill_targets_first_or_last_weapon_and_uses_live_permanent_tags(self):
        self.add("a", tags=["Weapon"])
        self.add("b")
        self.state["cards"][-1]["tags"] = ["Weapon"]
        self.add("c")
        self.add("d")
        skill = self.add("skill", kind="Skill")
        for side in ("LeftMostCard", "RightMostCard"):
            skill["Auras"] = {"0": {"Action": {"Target": edge(side, "Weapon")}}}
            key = self.compile()
            self.assertEqual(key("cabd"), key("acdb"))
            self.assertNotEqual(key("cabd"), key("cbad"))

    def test_a_tag_can_move_between_neighbors_and_change_the_first_qualifier(self):
        grant = self.add("g")
        grant["Auras"] = {"0": {"Action": {"$type": "TAuraActionCardAddTagsList",
                                           "Tags": ["Friend"], "Target": relative("Neighbor")}}}
        self.add("a")
        self.state["cards"][-1]["tags"] = ["Friend"]
        self.add("b")
        self.add("skill", edge("LeftMostCard", "Friend"), kind="Skill")
        key = self.compile()
        self.assertNotEqual(key("agb"), key("bga"))

    def test_random_neighbors_respect_gaps_and_width(self):
        self.add("x", {"$type": "TTargetCardRandom", "TargetSection": "SelfNeighbors"}, width=2)
        self.add("a")
        self.add("b")
        key = fx.make_key(self.state, self.widths)
        base = key([("a", 0), ("x", 1), ("b", 3)])
        self.assertEqual(base, key([("b", 2), ("x", 3), ("a", 5)]))
        self.assertNotEqual(base, key([("a", 0), ("x", 1), ("b", 4)]))

    def test_fixed_socket_distinguishes_occupant_and_not_unrelated_cards(self):
        self.add("a", width=2)
        self.add("b")
        self.add("c")
        self.add("note", {"$type": "TTargetCardOccupying"}, kind="SocketEffect", socket="Socket_1")
        key = self.compile()
        self.assertEqual(key("abc"), key("acb"))
        self.assertNotEqual(key("abc"), key("bca"))

    def test_enemy_own_edge_neighbors_and_random_rolls_do_not_restrict_player(self):
        self.add("a", tags=["Weapon"])
        self.add("b", tags=["Weapon"])
        self.add("c")
        enemies = [{"cards": [dict(id="boss", type="Item", tier="Gold")]}]
        target = edge("RightMostCard", "Weapon")
        self.templates["boss"] = {"Tiers": {"Gold": {}}, "Abilities": {
            "0": {"Action": {"Target": target}},
            "1": {"Action": {"Target": relative("LeftCard")}},
            "2": {"Action": {"Target": {"$type": "TTargetCardRandom", "TargetSection": "OpponentHand"}}}}}
        key = self.compile(enemies)
        self.assertEqual(len({key(order) for order in permutations("abc")}), 1)
        for section in ("OpponentHand", "AbsolutePlayerHand"):
            target["TargetSection"] = section
            key = self.compile(enemies)
            self.assertEqual(key("abc"), key("cab"))
            self.assertNotEqual(key("abc"), key("bac"))

    def test_same_tick_basic_hits_commute_until_something_listens(self):
        for name, cd in (("a", 3951), ("b", 4000), ("c", 4001)):
            self.add(name, cooldown=cd)["Abilities"] = {"0": {
                "Trigger": {"$type": "TTriggerOnCardFired"},
                "Action": {"$type": "TActionPlayerDamage"}}}
        key = self.compile()
        self.assertEqual(key("abc"), key("bac"))
        self.add("skill", kind="Skill")["Abilities"] = {"0": {
            "Trigger": {"$type": "TTriggerOnItemUsed"}, "Action": {"$type": "TActionCardCharge"}}}
        key = self.compile()
        self.assertNotEqual(key("abc"), key("bac"))
        self.assertEqual(key("abc"), key("cab"))

    def test_quest_positional_reward_is_recognized(self):
        self.add("a")
        self.add("b")
        self.add("x")["Quests"] = [{"Entries": [{"Reward": {"Auras": {
            "0": {"Action": {"Target": relative("LeftCard")}}}}}]}]
        key = self.compile()
        self.assertEqual(key("xab"), key("xba"))
        self.assertNotEqual(key("axb"), key("bxa"))

    def test_unknowns_keep_exact_layout_and_inactive_effects_do_not(self):
        for name in "abc":
            self.add(name)
        data = self.templates["a"]
        data["Abilities"] = {"0": {"Action": {"Target": relative("LeftCard")}},
                             "1": {"Action": {"Target": relative("Neighbor")}, "WorksIn": "OutOfCombatOnly"}}
        data["Tiers"]["Bronze"]["AbilityIds"] = ["1"]
        key = self.compile()
        self.assertEqual(len({key(order) for order in permutations("abc")}), 1)
        data["Abilities"]["1"] = {"Trigger": {"Subject": relative("Neighbor", Origin="TriggerSource")}}
        key = self.compile()
        self.assertEqual(len({key(order) for order in permutations("abc")}), 6)
        self.templates.pop("a")
        key = self.compile()
        self.assertEqual(len({key(order) for order in permutations("abc")}), 6)
