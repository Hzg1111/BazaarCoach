"""Opponent-HP mechanisms must use actual wins rather than damage thresholds."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import damage_timeline as dt
from health_effects import dependent_layouts
from lineup_compare import compare


def node(kind, **attrs):
    return {"$type": kind, **attrs}


def reference(mode="Opponent", attr="HealthMax"):
    return node("TReferenceValuePlayerAttribute", AttributeType=attr,
                Target=node("TTargetPlayerRelative", TargetMode=mode))


def packet(effect, *, kind="Item"):
    card = dict(id="percent", type=kind, tier="Bronze", template="card", observed={})
    data = dict(Tiers=dict(Bronze=dict(AuraIds=["a"])), Auras={"a": effect})
    return dict(player=dict(cards=[card]), layouts=[dict(plain=0), dict(percent=0)],
                templates={"card": data})


class HealthEffects(unittest.TestCase):
    def test_equipped_tier_enchant_and_completed_quest_only(self):
        sensitive = dict(Action=reference())
        p = packet(dict(Action=reference("Self")))
        data, card = p["templates"]["card"], p["player"]["cards"][0]
        data["Auras"]["locked"] = sensitive
        data["Enchantments"] = {"Extra": dict(Abilities={"e": sensitive})}
        data["Quests"] = [dict(Entries=[dict(Target=3, AttributeType="Quest_0",
                                            Reward=dict(Auras={"q": sensitive}))])]
        self.assertEqual(dependent_layouts(p), set())
        card["enchant"] = "Extra"
        self.assertEqual(dependent_layouts(p), {1})
        card["enchant"] = None
        card["observed"]["Quest_0"] = 3
        self.assertEqual(dependent_layouts(p), {1})
        card["observed"]["Quest_0"] = 2
        self.assertEqual(dependent_layouts(p), set())
        data["Tiers"]["Bronze"]["AuraIds"].append("locked")
        self.assertEqual(dependent_layouts(p), {1})

    def test_scope_and_enemy_conditions(self):
        target = node("TTargetPlayerRelative", TargetMode="Opponent")
        when = node("TPlayerConditionalAttribute", Attribute="Health", ComparisonValue=reference("Self"))
        nested = dict(Action=node("TActionCardCharge"), Prerequisites=[
            node("TPrerequisitePlayer", Subject=dict(target, Conditions=when))])
        self.assertEqual(dependent_layouts(packet(nested)), {1})
        self.assertEqual(dependent_layouts(packet(nested, kind="Skill")), {0, 1})
        self.assertEqual(dependent_layouts(packet(dict(nested, ActiveIn="StashOnly"))), {0})
        self.assertEqual(dependent_layouts(packet(dict(nested, ActiveIn="HandAndStash"))), {0, 1})
        self.assertEqual(dependent_layouts(packet(dict(nested, WorksIn="OutOfCombatOnly"))), set())
        self.assertEqual(dependent_layouts(packet(dict(nested, Trigger=node("TTriggerOnCardSold")))), set())
        for action in ("TActionPlayerModifyAttribute", "TAuraActionPlayerModifyAttribute",
                       "TReferenceValuePlayerAttributeUnscaled"):
            effect = dict(Action=node(action, Target=target, AttributeType="HealthMax"))
            self.assertEqual(dependent_layouts(packet(effect)), {1})
        for action in ("TActionPlayerShieldApply", "TActionPlayerHeal", "TActionPlayerRegenApply"):
            self.assertEqual(dependent_layouts(packet(dict(Action=node(action, Target=target)))), {1})
        self.assertEqual(dependent_layouts(packet(dict(Action=reference(attr="Poison")))), set())
        self.assertEqual(dependent_layouts(packet(dict(Action=node("TActionPlayerDamage", Target=target)))), set())


class HealthProfiles(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.packet = packet(dict(Action=reference()))

    def run_batch(self, batch):
        self.requests.append(batch)
        results = []
        n = batch["samples"]
        for i, enemy in batch["pairs"]:
            if enemy == 0:
                row = dict(hp=100, enemy_hp=0, ms=5000, outcomes="W"*n, errors=[], unsupported=[], storm=0)
            else:
                hp = batch.get("targetHp", 1200)
                # Direct percentage damage kills at 21s for every target.
                # A flat weapon, in contrast, can cross later lines on one trace.
                timeline = ([7000, hp//3, 14000, 2*hp//3, 21000, hp] if i else
                            [5000, 400, 10000, 800, 15000, 1200, 20000, 1600, 25000, 2000, 29950, 2400])
                traces = [timeline] * n
                row = dt.project(traces, hp)
                if batch.get("timeline"):
                    row["timelines"] = traces
            results.append(dict(row, layout=i, enemy=enemy))
        return results

    def compare(self):
        def preview(trials, formations):
            self.assertEqual(trials[1]["profile_ms"], 21000)
            self.assertEqual(formations[1]["indices"], [1])
            return self.run_batch(dict(samples=2, seed=10, pairs=[[0, 0], [1, 0]]))
        return compare(self.run_batch, ["plain", "percent"], [{}], 16, 2, 10, preview, None,
                       [list(layout.items()) for layout in self.packet["layouts"]],
                       dict(plain="A", percent="B"), timeline=True, profile_hp=1200, packet=self.packet)

    def test_extra_levels_use_paired_trials_only_for_sensitive_boards(self):
        result = self.compare()
        self.assertTrue(dt.requires_battle(result))
        self.assertEqual(result["groups"][0]["fast"]["profile_ms"], 21000)
        self.assertEqual(result["base"]["profile_ms"], 23980)
        extra = [b for b in self.requests if "targetHp" in b]
        self.assertEqual([b["targetHp"] for b in extra], [1500, 1800, 2100, 2400] * 2)
        self.assertEqual([b["seed"] for b in extra], [10]*4 + [1013904233]*4)
        self.assertTrue(all(b["pairs"] == [[1, 1]] and not b.get("timeline") for b in extra))

    def test_reprojection_refreshes_percent_curve_and_restores_auto_profile(self):
        source = self.compare()
        before = deepcopy(source)
        self.requests.clear()
        with self.assertRaises(ValueError):
            dt.reproject(source, 2400)
        manual = dt.reproject(source, 2400, run=self.run_batch, seed=1013904233)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0]["pairs"], [[1, 1]])
        fast = manual["groups"][0]["fast"]
        self.assertEqual((fast["kills"], fast["seconds"], fast["cached_curve"][-1]), (16, 21, 2400))
        self.assertNotIn("profile_ms", fast)
        self.assertIs(manual["base"]["timelines"], source["base"]["timelines"])
        self.assertEqual(source, before)
        auto = dt.reproject(manual, 1200, run=self.run_batch, seed=1013904233, auto=True)
        for row in ("fast", "best"):
            self.assertEqual(auto["groups"][0][row]["profile_ms"], 21000)
        self.assertEqual(auto["base"]["profile_ms"], source["base"]["profile_ms"])

    def test_missing_mechanic_in_extra_fight_is_not_a_timeout(self):
        source = self.compare()
        def broken(batch):
            result = self.run_batch(batch)
            if batch.get("targetHp") == 1500:
                result[0]["unsupported"] = ["unknown"]
            return result
        with self.assertRaises(ValueError):
            dt.reproject(source, 1200, run=broken, seed=1013904233, auto=True)

    def test_max_hp_reduction_uses_death_and_timeout_per_seed(self):
        # A 400 HP target dies at 360 after -10% max HP. No other line is reached.
        row = dict(layout=0, enemy=1, times=[24000, 25000], outcomes="WL",
                   errors=[], unsupported=[], storm=0)
        times = dt.measured_profiles([row], 400, 2,
                                     lambda batch: [dict(row, outcomes="DD", times=[0, 0])], 42)
        self.assertEqual(times, {0: [28800, 30000]})


if __name__ == "__main__":
    unittest.main()
