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


def count(n, condition=None, comparison="GreaterThanOrEqual", *, exclude=False, adjacent=False):
    subject = (positional("Neighbor", condition) if adjacent else
               {"$type": "TTargetCardSection", "TargetSection": "SelfHand",
                "ExcludeSelf": exclude, "Conditions": condition})
    return {"$type": "TPrerequisiteCardCount", "Subject": subject,
            "Amount": n, "Comparison": comparison}


def gated(*conditions):
    return aura({"$type": "TTargetCardSelf"}, Prerequisites=list(conditions))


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
        if slot is None and not skill:
            pos = sum(placements._width(c) for c in self.state["cards"]
                      if c["type"]=="Item" and c["section"]=="Stash")
            card["socket"] = f"Socket_{pos}"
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

    def proposals(self):
        widths = {c["id"]: placements._width(c) for c in self.state["cards"] if c["id"] in self.ids}
        links = placements._links(self.state, self.ids, self.hand, widths)
        original = [(c["id"], placements._slot(c)) for c in self.state["cards"] if c["id"] in self.hand]
        stash = [k for k in self.ids if k not in self.hand]
        return list(placements.count_search.seeds(
            links.counts, original, placements._direct_swaps(original, stash, widths), stash,
            widths, links.attack, 0, 10, max(1, sum(widths.values()) - 10), placements._pack))

    def test_third_other_item_keeps_saw_and_all_weapons_even_in_quick_search(self):
        self.state["player"]["attributes"]["Level"] = 3
        labels = ["Dinosaur", "Relic", "Tool"]
        rule = count(3, dict(tag("Tool"), Tags=labels), exclude=True)
        self.add("pig", 1)
        self.add("claws", 2, size="Medium", tags=["Weapon"])
        self.add("knife", 4, tags=["Weapon", "Tool", "Relic"])
        self.add("cutlass", 5, size="Medium", tags=["Weapon"])
        self.add("sharpener", 7, tags=["Tool"])
        self.add("saw", 8, tags=labels + ["Weapon"], effects=[gated(rule)])
        for i in range(8):
            self.add(f"filler{i}")
        self.add("ring", tags=["Relic"])
        self.add("horn", tags=["Tool"])
        quick = placements.generate(self.state, 24)["layouts"]
        for name in ("ring", "horn"):
            self.assertIn([[name if k == "pig" else k, p] for k, p in quick[0]], quick[:3])
        self.assertEqual(quick, placements.generate(self.state, 512)["layouts"][:24])
        self.state["player"]["attributes"]["Level"] = 4
        roomy = placements.generate(self.state, 24)["layouts"]
        for name in ("ring", "horn"):
            self.assertIn([[name, 0], *quick[0]], roomy[:3])
        self.templates["saw"]["Auras"]["0"]["ActiveIn"] = "StashOnly"
        self.assertFalse(self.proposals())

    def test_dual_wield_and_pacifist_can_remove_multiple_weapons(self):
        for i in range(4):
            self.add(f"w{i}", i, tags=["Weapon"])
        self.add("burner", 4, attrs={"BurnApplyAmount": 5})
        self.add("skill", skill=True, effects=[gated(count(2, tag("Weapon"), "Equal")),
                                               gated(count(0, tag("Weapon"), "Equal"))])
        proposals = self.proposals()
        self.assertEqual({len(b) for b in proposals}, {1, 3})
        self.assertTrue(all("burner" in dict(b) for b in proposals))
        self.assertTrue(all(list(map(list, b)) in placements.generate(self.state, 24)["layouts"]
                            for b in proposals))

    def test_leftmost_dinosaur_grant_moves_and_never_counts_a_relic_twice(self):
        labels = ["Dinosaur", "Tool", "Relic"]
        self.add("skill", skill=True, effects=[{"Action": {"$type":"TAuraActionCardAddTagsList",
                 "Tags": ["Dinosaur"], "Target": {"$type":"TTargetCardXMost",
                 "TargetSection":"SelfHand", "TargetMode":"LeftMostCard"}}}])
        self.add("pig", 0)["tags"] = ["Dinosaur"]
        self.add("knife", 1, tags=["Tool"])
        self.add("filler", 2)
        self.add("saw", 3, tags=labels, effects=[gated(count(3, dict(tag("Tool"), Tags=labels),
                                                            exclude=True))])
        for i in range(4, 10):
            self.add(f"w{i}", i, tags=["Weapon"])
        self.add("ring", tags=["Relic"])
        candidates = [dict(b) for b in self.proposals()]
        self.assertEqual(len(candidates), 1)
        self.assertEqual((candidates[0]["pig"], candidates[0]["ring"]), (0, 2))

    def test_piano_friend_tag_follows_neighbors(self):
        self.add("solo", skill=True, effects=[gated(count(1, tag("Friend"), "Equal"))])
        self.add("a", 0)["tags"] = ["Friend"]
        self.add("piano", 1, effects=[{"Action": {"$type":"TAuraActionCardAddTagsList",
                 "Tags": ["Friend"], "Target": positional("Neighbor")}}])
        self.add("b", 2)["tags"] = ["Friend"]
        self.add("c", 3)
        first = dict(self.proposals()[0])
        self.assertEqual(set(first), {"a", "piano", "b", "c"})
        self.assertIn(first["piano"], (0, 3))

    def test_total_items_and_size_count_cross_widths_without_overflow(self):
        for i in range(4):
            self.add(f"m{i}", 2*i, size="Medium")
        self.add("a", 8)
        self.add("b", 9)
        self.add("x")
        self.add("y")
        self.add("few", skill=True, effects=[gated(count(5, comparison="LessThanOrEqual"))])
        self.add("many", skill=True, effects=[gated(count(7))])
        self.add("pair", skill=True, effects=[gated(count(2, {"$type":"TCardConditionalSize",
                                                               "Sizes":["Medium"]}, "Equal"))])
        cases = self.proposals()
        self.assertTrue(any(len(b) == 5 for b in cases))
        self.assertTrue(any(len(b) == 7 for b in cases))
        self.assertTrue(any(sum(k.startswith("m") for k, _ in b) == 2 for b in cases))
        self.assertTrue(all(sum(1 + k.startswith("m") for k, _ in b) <= 10 for b in cases))

    def test_hidden_tags_only_from_active_enchantment_and_distinct_cards(self):
        hidden = {"$type": "TCardConditionalHiddenTag", "Tags": ["Burn"], "Operator": "Any"}
        box = self.add("showcase", 0)
        self.templates["showcase"]["Enchantments"] = {
            "Fiery": {"Auras":{"x": gated(count(2, hidden))}, "HiddenTags":["BurnReference"]}}
        self.add("a", 1)
        self.add("b", 2)
        self.add("torch")
        self.templates["torch"]["HiddenTags"] = ["Burn"]
        self.add("flame")
        self.templates["flame"]["HiddenTags"] = ["Burn"]
        self.assertFalse(self.proposals())
        box["enchant"] = "Fiery"
        self.assertTrue(any({"torch","flame","showcase"} <= set(dict(b)) for b in self.proposals()))

    def test_two_counts_in_one_ability_must_both_be_met(self):
        def category(name):
            return {"$type": "TCardConditionalAnd", "Conditions": [
                {"$type": "TCardConditionalType", "CardType": "Item"}, tag(name)]}
        self.add("band", skill=True, effects=[gated(count(2, category("Friend")),
                                                    count(2, category("Instrument")))])
        self.add("both", 0, tags=["Instrument", "Friend"])
        self.add("drum", tags=["Instrument"])
        self.add("other", 1)
        self.assertFalse(self.proposals())
        self.add("pet", tags=["Friend"])
        self.assertTrue(any({"pet", "drum", "both"} <= set(dict(b)) for b in self.proposals()))

    def test_two_neighbors_and_adjacent_only_friend(self):
        size = {"$type":"TCardConditionalSize", "Sizes":["Medium"]}
        self.add("scale", 0, size="Medium", effects=[gated(count(2, size, adjacent=True))])
        self.add("left", 2, size="Medium")
        self.add("right", 4, size="Medium")
        self.add("rifle", 6, effects=[gated(count(1, tag("Friend"), "Equal"),
                                          count(1, tag("Friend"), adjacent=True))])
        self.add("spare", 7)
        self.add("pet", 8, tags=["Friend"])
        self.add("buddy", 9, tags=["Friend"])
        boards = [dict(b) for b in self.proposals()]
        self.assertTrue(any({b["left"], b["right"]} == {b["scale"]-2, b["scale"]+2} for b in boards))
        self.assertTrue(any(len(keys := {"pet","buddy"} & b.keys()) == 1 and
                            abs(b[next(iter(keys))] - b["rifle"]) == 1 for b in boards))

    def test_three_large_swaps_and_impossible_extra_source(self):
        self.add("saw", 0, tags=["Tool"], effects=[gated(count(3, tag("Tool"), exclude=True))])
        for i in range(3):
            self.add(f"t{i}", size="Large", tags=["Tool"])
        self.add("spare")
        self.add("large", 1, size="Large")
        self.add("second", 4, size="Large")
        self.add("last", 7, size="Large")
        self.assertEqual([set(dict(b)) for b in self.proposals()], [{"saw", "t0", "t1", "t2"}])
        # Requiring a fourth, distinct Tool would take eleven board sockets.
        self.templates["saw"]["Auras"]["0"]["Prerequisites"][0]["Amount"] = 4
        self.templates["spare"]["Tags"] = ["Tool"]
        self.assertFalse(self.proposals())

    def test_new_effects_before_another_variant_and_avoid_breaking_an_active_pair(self):
        self.add("weapon", 0, tags=["Weapon"])
        self.add("core", 1, tags=["Weapon"])
        self.add("filler", 2)
        self.add("rest", 3)
        for i in range(4):
            self.add(f"tool{i}", tags=["Tool"])
        self.add("pet", tags=["Friend"])
        self.add("skill", skill=True, effects=[gated(count(1, tag("Tool"))),
                                               gated(count(1, tag("Friend"))),
                                               gated(count(2, tag("Weapon"), "Equal"))])
        quick = placements.generate(self.state, 24)["layouts"]
        self.assertIn("pet", set(dict(quick[1])) | set(dict(quick[2])))
        self.assertTrue(all({"weapon", "core"} <= set(dict(b)) for b in quick[:3]))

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
