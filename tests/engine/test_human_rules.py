"""Mechanic-driven proposals use instances, empty sockets and current effects."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import board_rules
import human_rules
import placements


def relative(mode, condition=None):
    return {"$type":"TTargetCardPositional", "Origin":"Self", "TargetMode":mode, "Conditions":condition}


def tag(name, hidden=False):
    return {"$type":"TCardConditionalHiddenTag" if hidden else "TCardConditionalTag",
            "Tags":[name], "Operator":"Any"}


def random_haste():
    condition = {"$type":"TCardConditionalAttribute", "Attribute":"CooldownMax",
                 "ComparisonOperator":"GreaterThan", "ComparisonValue":{"$type":"TFixedValue", "Value":0}}
    return {"Action":{"$type":"TActionCardHaste", "Target":{"$type":"TTargetCardRandom",
            "TargetSection":"SelfNeighbors", "Conditions":condition}}}


class Experience(unittest.TestCase):
    def setUp(self):
        self.templates = {}
        self.state = dict(cards=[], state={"selection":[]}, player={"attributes":{"Level":5}})
        self.enterContext(patch.object(human_rules.client_text, "record", lambda c:self.templates[c["id"]]))

    def add(self, k, at=None, width=1, *, cd=3000, effects=(), tags=(), hidden=(), skill=False, **attrs):
        self.templates[k] = dict(Tags=list(tags), HiddenTags=list(hidden), Tiers={"Gold":{}},
                                 Abilities=dict(enumerate(effects)))
        card = dict(id=k, name=k, template=k, type="Skill" if skill else "Item", tier="Gold",
                    size=("", "Small", "Medium", "Large")[width], owner="player",
                    section="Stash" if at is None else "Hand", socket=f"Socket_{at or 0}",
                    attributes=dict(CooldownMax=cd, **attrs))
        self.state["cards"].append(card)
        return card

    def prepare(self):
        self.inv = inv = board_rules.Inventory(self.state)
        hand = list(dict(inv.original))
        links = placements._links(self.state, hand+inv.stash, hand, inv.widths)
        self.rules = human_rules.Rules(self.state, inv, links)
        return tuple(inv.original)

    def propose(self,b):
        layouts=list(self.rules.variants(b))
        self.assertTrue(layouts)
        self.assertNotIn(b,layouts)
        self.assertLessEqual(len(layouts),40)
        self.assertEqual(len(layouts),len(set(layouts)))
        self.assertTrue(all(self.inv.legal(a) and set(dict(a))==set(dict(b)) for a in layouts))
        self.assertEqual(layouts,list(self.rules.variants(b)))
        return layouts

    def test_split_recipients_real_width_gaps_stash_and_distinct_copies(self):
        self.add("a",1,2)["template"]="copy"
        self.add("h",3,effects=[random_haste()],HasteTargets=1)
        self.add("b",4,2)["template"]="copy"
        self.add("passive",6,cd=0)
        self.add("reserve",None,2)
        b=self.prepare()
        self.assertEqual(self.rules.targeted(b),{"h":("a","b")})
        targets = [self.rules.targeted(x)["h"] for x in self.propose(b)]
        self.assertIn(("a",),targets)
        self.assertIn(("b",),targets)
        gap = (("a",0),("h",3),("reserve",4),("passive",6))
        self.assertEqual(self.rules.targeted(gap),{"h":("reserve",)})
        self.assertEqual(self.rules.targeted((("a",0),("b",2))),{})

    def test_preserve_first_burn_and_neighbor_multicast_while_isolating_pet(self):
        self.state["player"]["attributes"]["Level"]=2
        self.add("vent",2,2,cd=6000,hidden=["Burn"],BurnApplyAmount=3,Multicast=3)
        self.add("h",4,tags=["Friend"],hidden=["Burn"],BurnApplyAmount=3,HasteTargets=1,effects=[random_haste()])
        self.add("pet",5,cd=8000,hidden=["Burn"],BurnApplyAmount=2,effects=[{"Action":{
            "$type":"TAuraActionCardModifyAttribute","AttributeType":"Multicast","Value":{
                "$type":"TReferenceValueCardCount","Target":relative("Neighbor",tag("Friend"))}}}])
        self.add("weed",6,cd=6000,HealAmount=5)
        self.add("flame",7,hidden=["Burn"],BurnApplyAmount=1)
        self.add("skill",skill=True,effects=[{"Action":{"Target":{"$type":"TTargetCardXMost",
             "TargetSection":"SelfHand","TargetMode":"LeftMostCard","Conditions":tag("Burn",True)}}}])
        b=self.prepare()
        top=self.propose(b)[0]
        self.assertEqual(list(dict(top)),["vent","weed","flame","pet","h"])
        self.assertEqual(self.rules.targeted(top),{"h":("pet",)})
        self.assertGreater(self.rules.score(top),self.rules.score(b))

    def test_double_size_gate_needs_both_ends_and_not_one(self):
        gate = {"$type":"TPrerequisiteCardCount","Subject":relative("Neighbor",{
            "$type":"TCardConditionalSize","Sizes":["Medium"]}),"Comparison":"GreaterThanOrEqual","Amount":2}
        self.add("a",0,2)
        self.add("x",2)
        self.add("s",3,effects=[{"Action":{},"Prerequisites":[gate]}])
        self.add("y",4)
        self.add("b",5,2)
        layout=self.prepare()
        self.assertIn("both",self.rules.kinds)
        best=self.propose(layout)[0]
        order=list(dict(best))
        i=order.index("s")
        self.assertEqual({order[i-1],order[i+1]},{"a","b"})
        self.assertGreater(self.rules.score(best),self.rules.score(layout))

    def test_center_by_count_not_physical_width(self):
        counts=[{"Action":{"AttributeType":key,"Value":{"$type":"TReferenceValueCardCount",
                    "Target":relative(mode)}}} for key,mode in (("x","AllLeftCards"),("y","AllRightCards"))]
        gate={"$type":"TPrerequisiteCardAttributeComparator","Comparison":"Equal",
              "Attribute":"x","AttributeOther":"y"}
        self.add("s",0,effects=counts+[{"Action":{},"Prerequisites":[gate]}])
        self.add("wide",1,3)
        self.add("n",4)
        b=self.prepare()
        self.assertIn("center",self.rules.kinds)
        self.assertEqual(list(dict(self.propose(b)[0]))[1],"s")

    def test_direction_and_filtered_edge(self):
        self.add("divider",0,effects=[{"Action":{"Target":relative("AllLeftCards",tag("Weapon"))}}])
        self.add("big",1,2,cd=1500,tags=["Weapon"])
        self.add("slow",3,cd=9000,tags=["Weapon"])
        self.add("skill",skill=True,effects=[{"Action":{"Target":{"$type":"TTargetCardXMost",
            "TargetSection":"SelfHand","TargetMode":"RightMostCard","Conditions":tag("Weapon")}}}])
        b=self.prepare()
        self.assertEqual(self.rules.kinds,{"rightmost","left_side"})
        self.assertGreater(self.rules.score(self.propose(b)[0]),self.rules.score(b))
        self.assertGreater(self.rules.score((("slow",0),("big",1),("divider",3))),
                           self.rules.score((("big",0),("slow",2),("divider",3))))

    def test_inactive_effects_do_not_leak_into_rules(self):
        self.add("s",0,effects=[dict(random_haste(),ActiveIn="StashOnly"),
                                dict(random_haste(),WorksIn="OutOfCombatOnly")],HasteTargets=1)
        self.add("b",1)
        self.add("merchant",None,effects=[random_haste()],HasteTargets=1)
        self.state["state"]["selection"]=["merchant"]
        b=self.prepare()
        self.assertFalse(self.rules.active)
        self.assertEqual(list(self.rules.variants(b)),[])
