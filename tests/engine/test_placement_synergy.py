"""Offline proposal tests using small synthetic templates, without combat."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import placements


def positional(mode, condition=None):
    return {"$type": "TTargetCardPositional", "Origin": "Self", "TargetMode": mode,
            "IncludeOrigin": False, "Conditions": condition}


def aura(target, attr="DamageAmount", **extra):
    action = {"$type": "TAuraActionCardModifyAttribute", "Target": target, "AttributeType": attr}
    return dict(Action=action, **extra)


def tag(value):
    return {"$type": "TCardConditionalTag", "Tags": [value], "Operator": "Any"}


def reduction(side):
    prereq = {"$type": "TPrerequisiteCardCount", "Comparison": "Equal", "Amount": 1,
              "Subject": positional(side, tag("Aquatic"))}
    return aura({"$type": "TTargetCardSelf"}, "FlatCooldownReduction", Prerequisites=[prereq])


class PlacementSynergy(unittest.TestCase):
    def setUp(self):
        self.templates = {}
        self.hand, self.ids = [], []
        self.state = dict(player=dict(attributes=dict(Level=6)), state=dict(selection=[]), cards=[])
        records = patch.object(placements.client_text, "record", lambda c: self.templates[c["id"]])
        records.start()
        self.addCleanup(records.stop)

    def add(self, key, slot=None, *, size="Small", tags=(), attrs=None, effects=(), skill=False):
        kind = "Skill" if skill else "Item"
        card = dict(id=key, type=kind, owner="player", name=key, size=size, tier="Silver",
                    tags=list(tags), attributes=attrs or {}, socket=f"Socket_{slot}",
                    section="Hand" if slot is not None else "Stash")
        self.state["cards"].append(card)
        self.templates[key] = dict(Tags=list(tags), Tiers={"Silver": {}},
                                   Auras={str(i):e for i,e in enumerate(effects)})
        if not skill:
            self.ids.append(key)
            if slot is not None:
                self.hand.append(key)
        return card

    def links(self):
        return placements._links(self.state, self.ids, self.hand)

    def test_same_socket_swaps_survive_quick_and_deep_search(self):
        # Four small and three medium cards, two matching reserves of each
        # size, and one three-slot reserve. Only one card has a neighbor proc.
        for key, slot in zip("abcdefg", (0, 2, 3, 5, 7, 8, 9)):
            self.add(key, slot, size="Medium" if key in "acd" else "Small",
                     effects=[aura(positional("Neighbor"))] if key == "b" else ())
        for key, size in zip("ijklm", ("Small", "Small", "Medium", "Large", "Medium")):
            self.add(key, size=size)
        quick, deep = (placements.generate(self.state, n)["layouts"] for n in (24, 64))
        self.assertEqual(quick, deep[:len(quick)])
        self.assertLessEqual(len(quick), 24)
        self.assertLessEqual(len(deep), 64)
        for old, new in (("befg", "ij"), ("acd", "km")):
            for off in old:
                for on in new:
                    self.assertIn([[on if k == off else k, p] for k, p in quick[0]], quick)
        self.assertTrue(any("l" in dict(layout) for layout in quick))

    def test_equivalent_positions_and_gaps(self):
        self.add("a", 0)
        self.add("b", 4)
        self.add("c", 7, size="Medium")
        self.add("d")
        for n in (24, 64):
            layouts = placements.generate(self.state, n)["layouts"]
            ids = [frozenset(dict(board)) for board in layouts]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertIn([["a", 0], ["d", 4], ["c", 7]], layouts)
        # Small exhaustive path must also keep the original representative.
        self.state["cards"] = self.state["cards"][:2]
        self.state["cards"][0]["socket"] = "Socket_3"
        self.state["player"]["attributes"]["Level"] = 1
        small = placements.generate(self.state, 24)
        self.assertTrue(small["exhaustive"])
        self.assertEqual(len(small["layouts"]), 3)
        self.assertEqual(small["layouts"][0], [["a", 3], ["b", 4]])

    def test_oversubscribed_swaps_rotate_both_sides_and_obey_cap(self):
        for i in range(10):
            self.add(f"a{i}", i)
            self.add(f"b{i}")
        for n in (1, 2, 4, 24, 64):
            layouts = placements.generate(self.state, n)["layouts"]
            self.assertEqual(len(layouts), n)
            if n >= 24:
                hands = [set(dict(b)) for b in layouts[:11]]
                self.assertEqual(set.union(*hands), set(self.ids))
                self.assertFalse(set.intersection(*hands))

    def test_directional_targets_and_prerequisites(self):
        self.add("a", 0, tags=["Weapon"])
        self.add("b", 1, tags=["Aquatic"])
        self.add("c", 2, effects=[aura(positional("RightCard", tag("Weapon"))),
                                  reduction("LeftCard")])
        self.add("d", 3)
        links = self.links()
        self.assertEqual(set(links.edges), {("c","a"), ("b","c")})
        orders = [list(dict(b)) for b in placements.generate(self.state, 24)["layouts"]]
        self.assertTrue(any("bca" in "".join(order) and len(order)==4 for order in orders))

    def test_skill_tag_follows_the_endpoint_and_native_tags_survive(self):
        left = {"$type": "TTargetCardXMost", "TargetSection": "SelfHand", "TargetMode": "LeftMostCard"}
        grant = {"$type": "TAuraActionCardAddTagsList", "Target": left, "Tags": ["Aquatic"]}
        self.add("skill", skill=True, effects=[dict(Action=grant)])
        self.add("temporary", 0)["tags"] = ["Aquatic"]  # only observed in this socket
        self.add("pair", 1, effects=[reduction("LeftCard"), reduction("RightCard")])
        self.add("native", 2, tags=["Aquatic"])
        self.add("new", 3)
        links = self.links()
        self.assertEqual(set(links.edges), {("native","pair"), ("pair","native")})
        self.assertIn(("new","pair"), links.bonus[0])
        self.assertIn(("temporary","pair"), links.bonus[0])
        self.assertNotIn(("pair","temporary"), links.bonus[1])
        self.templates["temporary"]["Tags"] = ["Aquatic"]
        self.assertIn(("pair","temporary"), self.links().edges)

    def test_opposite_flanks_and_filtered_skills(self):
        left = {"$type": "TTargetCardXMost", "TargetSection": "SelfHand",
                "TargetMode": "LeftMostCard", "Conditions": tag("Weapon")}
        self.add("skill", skill=True, effects=[aura(left)])
        self.add("boost", 0, effects=[aura(positional("AllLeftCards"))])
        self.add("x", 1, tags=["Weapon"])
        self.add("y", 2, tags=["Weapon"])
        self.add("z", 3)
        links = self.links()
        self.assertGreater(links.flanks[1]["boost"], 0)
        self.assertEqual(links.flanks[0]["boost"], 0)
        orders = [list(dict(b)) for b in placements.generate(self.state, 24)["layouts"]
                  if len(b)==4 and b[-1][0]=="boost"]
        self.assertEqual({next(k for k in order if k in ("x","y")) for order in orders}, {"x","y"})

    def test_rightmost_tag_and_active_enchantment_only(self):
        right = {"$type":"TTargetCardXMost", "TargetSection":"SelfHand", "TargetMode":"RightMostCard"}
        add = {"$type":"TAuraActionCardAddTagsList", "Target":right, "Tags":["Aquatic"]}
        self.add("skill", skill=True, effects=[dict(Action=add)])
        item = self.add("support", 0, effects=[aura(positional("LeftCard"), WorksIn="OutOfCombatOnly")])
        self.add("other", 1)["tags"] = ["Aquatic"]
        self.add("spare")
        self.templates["support"]["Enchantments"] = {"variant":{"Auras":{"x":reduction("RightCard")}}}
        self.assertFalse(any(self.links().bonus))
        item["enchant"] = "variant"
        links = self.links()
        self.assertFalse(links.edges)
        self.assertFalse(links.bonus[0])
        self.assertIn(("support","other"), links.bonus[1])
        self.assertIn(("support","spare"), links.bonus[1])

    def test_two_sided_links_random_neighbors_and_stash_share_budget(self):
        left = {"$type": "TTargetCardXMost", "TargetSection": "SelfHand", "TargetMode": "LeftMostCard"}
        grant = {"$type": "TAuraActionCardAddTagsList", "Target": left, "Tags": ["Aquatic"]}
        self.add("skill", skill=True, effects=[dict(Action=grant), aura(left, "PercentCooldownReduction")])
        self.add("shield", 0, attrs=dict(CooldownMax=2000,ShieldApplyAmount=30))["tags"] = ["Aquatic"]
        self.add("support", 1, attrs=dict(CooldownMax=8000),
                 effects=[reduction("LeftCard"), reduction("RightCard")])
        self.add("buffer", 2, size="Medium",
                 effects=[aura(positional("Neighbor"), "PercentCooldownReduction"),
                          aura(positional("Neighbor", {"$type":"TCardConditionalCanCrit"}), "CritChance")])
        self.add("heavy", 4, size="Large", tags=["Weapon"], attrs=dict(CooldownMax=9000,DamageAmount=200))
        active = {"$type":"TCardConditionalAttribute", "Attribute":"CooldownMax",
                  "ComparisonOperator":"GreaterThan", "ComparisonValue":{"$type":"TFixedValue","Value":0}}
        random = {"$type":"TTargetCardRandom", "TargetSection":"SelfNeighbors", "Conditions":active}
        self.add("haste", 7, tags=["Aquatic"], attrs=dict(CooldownMax=3000,HasteTargets=1,BurnApplyAmount=3),
                 effects=[dict(Action={"$type":"TActionCardHaste","Target":random})])
        self.add("passive", 8, size="Medium")
        self.add("reserve", tags=["Weapon"], attrs=dict(CooldownMax=4000,DamageAmount=30))
        self.add("spare", size="Medium", tags=["Aquatic"])
        self.add("offered", tags=["Weapon"])
        self.state["state"]["selection"] = ["offered"]
        self.ids.remove("offered")
        links = self.links()
        self.assertNotIn(("haste","passive"), links.edges)
        self.assertGreater(links.split["heavy","haste","support"], 0)
        quick = placements.generate(self.state, 24)["layouts"]
        deep = placements.generate(self.state, 64)["layouts"]
        self.assertEqual(quick, deep[:24])
        self.assertEqual((len(quick), len(deep)), (24,64))
        self.assertEqual(list(dict(quick[0])), self.hand)
        self.assertEqual({k for b in quick for k,_ in b}, set(self.ids))
        pure = [list(dict(b)) for b in quick if set(dict(b)) == set(self.hand)]
        self.assertTrue(any(p[:5] == ["shield","support","haste","buffer","heavy"] for p in pure))
        self.assertTrue(any(p[0]=="heavy" for p in pure))
        self.assertTrue(any(abs(p.index("haste")-p.index("heavy"))==1 for p in pure))
        self.assertEqual(len({tuple(map(tuple,b)) for b in deep}), len(deep))
        widths = {c["id"]:placements._width(c) for c in self.state["cards"] if c["id"] in self.ids}
        for board in deep:
            cells = [j for k,i in board for j in range(i,i+widths[k])]
            self.assertTrue(set(cells) <= set(range(10)))
            self.assertEqual(len(cells),len(set(cells)))
            self.assertLessEqual(sum(widths.values())-len(cells),10)
