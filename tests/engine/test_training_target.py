"""Shape of the neutral opponent used only in formation reports."""
from pathlib import Path
import sys
import unittest
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/engine"))
import battle_engine


class TrainingTargetTests(unittest.TestCase):
    def test_shared_benchmark_does_not_change_monster_indices(self):
        for level, width, count in [(2, 6, 4), (3, 8, 5), (4, 10, 6), (20, 10, 6)]:
            monsters = [dict(hp=900, cards=[])]
            packet = dict(enemies=monsters, templates={})
            estimate = dict(hp=1234, level=level)
            self.assertEqual(battle_engine.add_training_target(packet, estimate), count)
            self.assertEqual(monsters, [dict(hp=900, cards=[])])
            self.assertEqual(packet["enemies"][:-1], monsters)
            target = packet["enemies"][-1]
            self.assertEqual(target["hp"], 1234)
            start = (10 - width) // 2
            slot = start
            cds, weapons = set(), set()
            for card in target["cards"]:
                self.assertEqual(card["slot"], slot)
                item = packet["templates"][card["template"]]
                self.assertEqual(str(UUID(card["template"])), item["Id"])
                slot += {"Small": 1, "Medium": 2, "Large": 3}[item["Size"]]
                self.assertFalse(item["Abilities"] or item["Auras"])
                cds.add(item["Tiers"]["Bronze"]["Attributes"]["CooldownMax"])
                weapons.add("Weapon" in item["Tags"])
            self.assertEqual(slot - start, width)
            self.assertEqual(weapons, {True, False})
            self.assertTrue(0 in cds and any(0 < cd <= 5000 for cd in cds) and max(cds) > 5000)
            with self.assertRaises(ValueError):
                battle_engine.add_training_target(packet, estimate)
