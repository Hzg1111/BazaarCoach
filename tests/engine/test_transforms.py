"""Pure, synthetic combat transformation query tests. No installed client needed."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/engine"))

import transforms


def ability(enchanted=False):
    constraints = [{"$type": "ConstraintTag", "Tags": ["Potion"]},
                   {"$type": "ConstraintSize", "Sizes": ["Small"]}]
    if not enchanted:
        constraints.append({"$type": "ConstraintEnchantmentEligible", "Enchantments": ["Fiery", "Icy"]})
    group = {"SelectionMethod": "Random", "Filters": [{"$type": "TSpawnFilterQuery",
             "Constraints": {"$type": "ConstraintAnd", "Constraints": constraints}}]}
    context = {"$type": "TSpawnContextQuery", "Groups": [group],
               "Limit": {"$type": "TFixedValue", "Value": 2},
               "Behaviors": [{"$type": "TSpawnBehaviorAllowDuplicates", "AllowDuplicates": True},
                             {"$type": "TSpawnBehaviorIgnoreHero", "IgnoreHero": True},
                             {"$type": "TSpawnBehaviorInheritTier", "Inherits": True}]}
    condition = {"$type": "TCardConditionalHasEnchantment", "Enchantment": None, "IsNot": enchanted}
    req = {"$type": "TPrerequisiteCardCount", "Comparison": "GreaterThanOrEqual", "Amount": 1,
           "Subject": {"$type": "TTargetCardSelf", "Conditions": condition}}
    return {"Trigger": {"$type": "TTriggerOnCardFired"}, "Prerequisites": [req],
            "Action": {"$type": "TActionCardTransform", "SpawnContext": context,
                       "Target": {"$type": "TTargetCardSelf"}}}


class TransformPools(unittest.TestCase):
    def setUp(self):
        item = dict(Id="fire", Type="Item", Size="Small", Tags=["Potion"],
                    Tiers={"Bronze": {}}, StartingTier="Bronze", Enchantments={"Fiery": {}})
        rows = [item, dict(item, Id="poison", Enchantments={"Toxic": {}}),
                dict(item, Id="big", Size="Large"), dict(item, Id="other", Tags=["Weapon"])]
        self.enterContext(patch.object(transforms.card_stats, "_database", return_value=object()))
        self.enterContext(patch.object(transforms, "_items", return_value=rows))

    def test_only_the_post_fight_reward_is_out_of_scope(self):
        active = ability()
        reward = deepcopy(active)
        reward["Trigger"] = {"$type": "TTriggerOnFightEnded", "CombatOutcome": "Win"}
        packet = {"templates": {"host": dict(Id="host", Abilities={"0": reward, "1": active})}}
        transforms.prepare(packet)
        spec, = packet["transforms"]
        self.assertEqual(spec["ability"], "1")
        self.assertEqual(spec["ids"], ["fire"])
        self.assertEqual(spec["enchantments"], ["Fiery", "Icy"])
        self.assertNotIn("inheritEnchantment", spec)

    def test_inherit_only_for_enchanted_self_branch(self):
        active = ability(enchanted=True)
        spec, _ = transforms._query(active)
        self.assertEqual(spec["ids"], ["fire", "poison"])
        self.assertTrue(spec["inheritEnchantment"])
        self.assertNotIn("enchantments", spec)
        active["Action"]["SpawnContext"]["Behaviors"].append(
            {"$type": "TSpawnBehaviorInheritEnchantment", "Inherits": False})
        self.assertNotIn("inheritEnchantment", transforms._query(active)[0])

    def test_unknown_or_negated_enchant_rule_stays_unsupported(self):
        for extra in ({"IsNot": True}, {"Enchantments": []}, {"$type": "UnknownConstraint"}):
            active = ability()
            where = active["Action"]["SpawnContext"]["Groups"][0]["Filters"][0]["Constraints"]
            where["Constraints"][-1].update(extra)
            self.assertIsNone(transforms._query(active))


if __name__ == "__main__":
    unittest.main()
