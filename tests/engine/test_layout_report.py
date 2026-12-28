"""The comparison graphic must describe the exact board the engine validated."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import damage_timeline
import pve_bridge as bridge
import simulation


def item(key, slot, name="食人鱼", *, section="Hand", size="Small", tier="Silver", enchant=None):
    return dict(id=key, socket=f"Socket_{slot}", name=name, type="Item", size=size,
                section=section, tier=tier, enchant=enchant)


class LayoutReport(unittest.TestCase):
    def setUp(self):
        self.cards = [item("bench", 0, section="Stash", tier="Gold"),
                      item("wide", 4, "恐龙小锯", size="Medium"),
                      item("second", 6), item("first", 2),
                      item("unused", 3, "长名字的备用牌", section="Stash", size="Large")]
        self.boards = [[("first", 2), ("wide", 4), ("second", 6)],
                       [("second", 2), ("wide", 4), ("first", 6)],
                       [("bench", 2), ("second", 3), ("wide", 5)],
                       [("unused", 4)]]
        self.names, self.items = simulation._board_items(dict(cards=self.cards), self.boards)

    def formation(self):
        def pick(i):
            return dict(id=i, board=f"board{i}", wins=16, damage=200, kills=16,
                        seconds=3-i, stable=True, timelines=[[(3-i)*1000, 200]]*16)
        base, move, swap = map(pick, range(3))
        comparison = dict(base=base, samples=16, n=16, comparisons=2, formation_review=True,
                          groups=[dict(name="仅换位", fast=move, best=move),
                                  dict(name="仓库换阵", fast=swap, best=swap)])
        result = dict(mode="stress", samples=16, tested=4, comparison=comparison,
                      boardStart=2, boardEnd=7, damage=dict(hp=100),
                      layouts=simulation._display_layouts(self.boards, self.items, comparison, []))
        return bridge._formation_info(dict(day=1), 100), result

    def test_duplicate_instance_swap_and_mixed_overlay(self):
        info, result = self.formation()
        self.assertEqual(set(result["layouts"]), {0, 1, 2})
        self.assertEqual(self.names["first"], "食人鱼(场2)")
        self.assertEqual(self.names["bench"], "食人鱼(仓0)")
        report, cached = bridge._cache_formation(info, result)
        self.assertEqual((report["boardStart"], report["boardEnd"]), (2, 7))
        original, move, swap = [r["layout"] for r in report["rows"]]
        self.assertTrue(report["rows"][2]["recommended"])
        self.assertTrue(all(c["from"] == c["to"] for c in original))
        self.assertEqual([c["id"] for c in original], [c["id"] for c in move])
        self.assertEqual([(c["from"], c["to"], c["width"]) for c in move],
                         [(2, 6, 1), (4, 4, 2), (6, 2, 1)])
        self.assertEqual([c["short"] for c in move], ["食人鱼2", "恐龙小锯", "食人鱼6"])
        self.assertEqual([(c["id"], c["from"], c["to"]) for c in swap],
                         [(1, 2, -1), (2, 4, 5), (3, 6, 3), (4, -1, 2)])
        self.assertEqual((swap[-1]["source"], swap[-1]["short"]), (0, "金食人鱼"))
        for key in self.items:
            self.assertNotIn(key, json.dumps(swap))
        self.assertEqual(self.items, simulation._board_items(dict(cards=self.cards[::-1]), self.boards)[1])
        # Reprojecting cached traces must not replace the old board with live cards.
        rerun = damage_timeline.reproject(cached["comparison"], 150)
        adjusted = bridge._summary(bridge._formation_info(info, 150),
                                   dict(cached, comparison=rerun, damage=dict(hp=150)))
        self.assertEqual([r["layout"] for r in adjusted["rows"]], [original, move, swap])

    def test_final_slots_keep_template_but_not_instance_identifiers(self):
        uid = "abcdef01-2345-4678-9123-456789abcdef"
        for card in self.cards:
            if card["name"] == "食人鱼":
                card["template"] = uid.upper()
        self.names, self.items = simulation._board_items(dict(cards=self.cards), self.boards)
        info, result = self.formation()
        swap = bridge._summary(info, result)["rows"][2]["layout"]
        final = {c["to"]: c for c in swap if c["to"] >= 0}
        self.assertEqual((final[2]["template"], final[3]["template"]), (uid, uid))
        self.assertNotEqual(final[2]["id"], final[3]["id"])
        self.assertNotIn("template", final[5])
        self.assertNotIn("bench", json.dumps(swap))
        self.assertNotIn("second", json.dumps(swap))

    def test_bad_template_falls_back_to_text(self):
        for invalid in (None, "bad/path", "00000000-0000-0000-0000-000000000000", 42):
            self.cards[0]["template"] = invalid
            self.names, self.items = simulation._board_items(dict(cards=self.cards), self.boards)
            info, result = self.formation()
            swap = bridge._summary(info, result)["rows"][2]["layout"]
            self.assertNotIn("template", swap[-1])
            self.assertEqual((swap[-1]["name"], swap[-1]["to"]), ("食人鱼", 2))

    def test_pve_uses_verified_recommendation_only(self):
        def pick(i):
            return dict(id=i, board=f"board{i}", wins=i+1, win_pct=25*(i+1))
        entries = [dict(index=i, preset_hp=100, hp=120, results=list(map(pick, range(3))),
                        recommended=chosen) for i, chosen in enumerate((2, 0, None), 1)]
        info = dict(mode="pve", rows=[dict(index=i, preset_hp=100) for i in range(1, 4)])
        layouts = simulation._display_layouts(self.boards, self.items, {}, entries)
        self.assertEqual(set(layouts), {0, 2})
        rows = bridge._summary(info, dict(mode="pve", samples=4, tested=4,
                                          reports=entries, layouts=layouts))["rows"]
        self.assertEqual(rows[0]["layout"][-1]["to"], 2)
        self.assertEqual(rows[0]["board"], "board2")
        self.assertTrue(all(c["from"] == c["to"] for c in rows[1]["layout"]))
        self.assertNotIn("layout", rows[2])

    def test_enchants_and_same_socket_in_different_zones(self):
        self.items["first"]["enchant"] = "Fiery"
        self.items["second"]["enchant"] = "Heavy"
        info, result = self.formation()
        move = bridge._summary(info, result)["rows"][1]["layout"]
        self.assertEqual([c["short"] for c in move], ["烈食人鱼", "恐龙小锯", "沉食人鱼"])
        self.assertEqual([c["enchant"] for c in move], ["烈焰", "", "沉重"])
        self.items["bench"].update(tier="Silver", source=2)
        self.items["first"]["enchant"] = "None"
        info, result = self.formation()
        swap = bridge._summary(info, result)["rows"][2]["layout"]
        self.assertNotEqual(swap[0]["short"], swap[-1]["short"])
        self.assertIn("仓2", swap[-1]["short"])
        self.assertTrue(all(0 < len(c["short"]) <= 4 for c in swap))

    def test_empty_board_can_bring_in_a_large_item(self):
        layouts = simulation._display_layouts([[], self.boards[-1]], self.items, {}, [dict(recommended=1)])
        self.assertEqual(layouts[0], [])
        card, = bridge._layout(dict(layouts=layouts), dict(id=1))
        self.assertEqual((card["from"], card["to"], card["width"]), (-1, 4, 3))
        self.assertEqual(card["name"], "长名字的备用牌")
        self.assertEqual(len(card["short"]), 4)
