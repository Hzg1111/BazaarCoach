"""Synthetic counter, aura and stash regressions. No game files or real runs."""
from contextlib import nullcontext
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "engine"))
import battle_engine as engine


def effect(key="Custom_4"):
    return dict(ActiveIn="HandOnly", WorksIn="Anywhere",
                Action=dict(Value={"$type": "TReferenceValuePlayerAttribute",
                                   "AttributeType": key, "Target": {"TargetMode": "Self"}}))


def fixture(**attrs):
    def card(uid, slot, section="Hand", kind="Item"):
        return dict(id=uid, name=uid, type=kind, tier="Silver", owner="player",
                    template=uid, section=section, socket=f"Socket_{slot}",
                    attributes={"DamageAmount": 40, "Custom_4": 123})

    state = dict(player=dict(hero="Common", attributes=dict(HealthMax=1650, Gold=11, **attrs)),
                 state=dict(selection=[]), cards=[card("a", 0), card("b", 2),
                     card("c", 0, "Stash"), card("skill", 0, kind="Skill")])
    templates = {c["id"]: dict(Tiers={"Silver": {"AuraIds": ["1"]}}) for c in state["cards"]}
    return dict(player=engine.player_side(state, []), templates=templates,
                layouts=[{"a": 0, "b": 2}, {"a": 2, "b": 0}, {"c": 0, "b": 2}])


class CounterTests(unittest.TestCase):
    def test_legacy_growth_stack_is_not_guessed_from_a_fielded_item(self):
        for name, stat in (("Augmented Weaponry", "伤害"), ("Augmented Defenses", "护盾")):
            packet = fixture(Custom_3=5, Custom_4=2, Custom_9=7)
            skill = packet["player"]["cards"][-1]
            skill["name"] = name
            self.assertEqual(engine._counter_gaps(packet), {2: "缺少技能累计" + stat})
            skill["overrides"] = {"Custom_1": 0}
            self.assertFalse(engine._counter_gaps(packet))

    def test_legacy_aggregate_ammo_effect_does_not_modify_stored_damage(self):
        cards = [dict(c, owner="player", section="Stash" if c["id"]=="c" else "Hand",
                      attributes={"DamageAmount":25}) for c in fixture()["player"]["cards"]]
        cards[0]["attributes"]["AmmoMax"] = 4
        state = dict(player=dict(hero="Vanessa", attributes=dict(HealthMax=300)),
                     state=dict(selection=[]), cards=cards)
        def outputs(card):
            return [("hand","DamageAmount")] if card["type"] == "Skill" else []
        with patch.object(engine.formation, "ammo_outputs", outputs):
            warnings = []
            old = engine.player_side(state, warnings)["cards"]
            self.assertTrue(warnings)
            self.assertTrue(all("DamageAmount" not in c["observed"] for c in old[:2]))
            self.assertEqual(old[2]["observed"]["DamageAmount"], 25)
            cards[0]["attributes"]["Ammo"] = 0
            current = engine.player_side(state, [])["cards"]
            self.assertEqual(current[0]["currentAmmo"], 0)
            self.assertEqual(current[0]["observed"]["DamageAmount"], 25)

    def test_growth_stays_on_skill_and_missing_stacks_exclude_only_stash(self):
        packet = fixture(Custom_3=5, Custom_4=2, Custom_9=7)
        cards = packet["player"]["cards"]
        cards[-1]["name"] = "Inexorable"
        raw = [dict(c, owner="player", section="Hand", attributes={"Custom_1": 8}) for c in cards]
        state = dict(player=dict(hero="Vanessa", attributes=dict(HealthMax=300)),
                     state=dict(selection=[]), cards=raw)
        fitted = engine.player_side(state, [])["cards"]
        self.assertEqual(fitted[-1]["overrides"], {"Custom_1": 8})
        self.assertTrue(all("overrides" not in c for c in fitted[:-1]))
        self.assertEqual(engine._counter_gaps(packet), {2: "缺少技能累计暴击"})
        cards[-1] = fitted[-1]
        self.assertEqual(engine._counter_gaps(packet), {})
        raw[-1]["attributes"]["Custom_1"] = 0
        self.assertEqual(engine.player_side(state, [])["cards"][-1]["overrides"], {"Custom_1": 0})
        raw[-1]["attributes"]["Custom_1"] = True
        self.assertNotIn("overrides", engine.player_side(state, [])["cards"][-1])

    def test_player_counters_reach_worker_without_becoming_item_gains(self):
        counters = dict(Custom_3=40, Custom_4=10, Custom_9=0)
        packet = fixture(**counters)
        self.assertEqual(packet["player"]["attrs"], dict(counters, Gold=11))
        for card in packet["player"]["cards"]:
            self.assertNotIn("Custom_4", card["observed"])
        # Guard both ends of the Unity-to-worker attribute allowlist.
        source = (ROOT / "src/plugin/CoachSnapshot.cs").read_text(encoding="utf8")
        resources = source.split("Resources =", 1)[1].split("};", 1)[0]
        for key in counters:
            self.assertIn(f'"{key}"', resources)

    def test_leftmost_weapon_bonus_needs_weapon_purchase_count(self):
        for invalid in (None, False, -1, "10"):
            packet = fixture(Custom_4=invalid)
            packet["templates"]["skill"]["Auras"] = {"1": effect()}
            with self.assertRaisesRegex(ValueError, "累计购入武器数"):
                engine._counter_gaps(packet)
        for count in (0, 10):
            packet = fixture(Custom_4=count)
            packet["templates"]["skill"]["Auras"] = {"1": effect()}
            self.assertEqual(engine._counter_gaps(packet), {})

    def test_stash_only_invalidates_layouts_using_it(self):
        packet = fixture()
        packet["templates"]["c"]["Abilities"] = {"0": effect("Custom_3")}
        self.assertEqual(engine._counter_gaps(packet), {2: "缺少累计获得金币"})
        process = Mock(stdin=io.StringIO(), stdout=io.StringIO(
            '{"ready":true}\n[{"layout":0,"unsupported":[]},{"layout":1,"unsupported":[]},'
            '{"layout":2,"unsupported":[]}]\n'))
        warnings = []
        with patch.object(engine, "dependencies"), patch.object(engine, "_lease", return_value=nullcontext(process)):
            with engine.worker(packet, warnings) as run:
                trials = run(dict(pairs=[[0, 0], [1, 0], [2, 0]], samples=16, seed=1))
        self.assertEqual([t["unsupported"] for t in trials], [[], [], ["缺少累计获得金币"]])
        self.assertIn("仓库", warnings[0])
        packet["layouts"].pop()
        self.assertEqual(engine._counter_gaps(packet), {})

    def test_inactive_variants_and_incomplete_quests_do_not_block(self):
        packet = fixture()
        template = packet["templates"]["a"]
        template["Auras"] = {"1": dict(effect(), WorksIn="OutOfCombatOnly"), "locked": effect()}
        template["Enchantments"] = {"Fiery": {"Auras": {"e1": effect()}}}
        template["Quests"] = [dict(Entries=[dict(AttributeType="Quest_4", Target=1,
                                                Reward={"Auras": {"q4": effect("Custom_3")}})])]
        self.assertEqual(engine._counter_gaps(packet), {})
        item = packet["player"]["cards"][0]
        item["observed"]["Quest_4"] = 1
        with self.assertRaisesRegex(ValueError, "累计获得金币"):
            engine._counter_gaps(packet)
        item["observed"]["Quest_4"] = 0
        item["enchant"] = "Fiery"
        with self.assertRaisesRegex(ValueError, "累计购入武器数"):
            engine._counter_gaps(packet)

    def test_reagents_are_independent_of_gold_and_weapon_counts(self):
        packet = fixture(Custom_3=40, Custom_4=10)
        packet["templates"]["a"]["Auras"] = {"1": effect("Custom_9")}
        with self.assertRaisesRegex(ValueError, "累计转化试剂数"):
            engine._counter_gaps(packet)

    def test_stored_only_counter_uses_the_actual_container(self):
        packet = fixture()
        packet["templates"]["a"]["Auras"] = {"1":dict(effect(),ActiveIn="StashOnly")}
        self.assertEqual(engine._counter_gaps(packet),{2:"缺少累计购入武器数"})
        packet["templates"]["c"]["Auras"] = {"1":dict(effect(),ActiveIn="HandAndStash")}
        with self.assertRaisesRegex(ValueError,"累计购入武器数"):
            engine._counter_gaps(packet)


if __name__ == "__main__":
    unittest.main()
