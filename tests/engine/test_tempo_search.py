"""Independent oracle: exercise the production generator, not its own move list."""
from itertools import combinations, permutations
from pathlib import Path
from random import Random
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import placements
import simulation
import pve_bridge
import tempo_search


def oracle(cells, widths, low=0):
    def pack(order):
        slot = low
        result = []
        for key in order:
            if key is not None:
                result.append((key, slot))
            slot += widths.get(key, 1)
        return tuple(result)
    expected = set()
    positions = range(len(cells))
    for i, j in combinations(positions, 2):
        swapped = cells[:i] + [cells[j]] + cells[i+1:j] + [cells[i]] + cells[j+1:]
        expected.add(pack(swapped))
    for i, j in permutations(positions, 2):
        if cells[i] is not None:
            rest = cells[:i] + cells[i+1:]
            expected.add(pack(rest[:j] + [cells[i]] + rest[j:]))
    expected.discard(pack(cells))
    return expected


class LocalCoverage(unittest.TestCase):
    def check(self, sizes, mode, salt, low=0):
        rng = Random(salt)
        cards, ids, widths, data = [], [], {}, {}
        slot = low
        for i, size in enumerate(sizes + [1]*10):
            if not size:
                ids.append(None)
                slot += 1
                continue
            active = i < len(sizes)
            k = "item-%s-%s" % (salt, i)
            c = dict(id=k, type="Item", owner="player", section="Hand" if active else "Stash",
                     tier=("Silver" if i%2 else "Gold"), name="copy", template="copy"+str(i%4),
                     socket="Socket_"+str(slot if active else i-len(sizes)), size=["","Small","Medium","Large"][size],
                     attributes={"DamageAmount": 17+i})
            widths[k] = size
            data[k] = {"Tiers": {c["tier"]: {}}, "Tags": ["Weapon"]}
            if i == 0 and mode:
                action = {"AttributeType": "PercentCooldownReduction",
                          "Target": {"$type":"TTargetCardPositional", "TargetMode": mode, "Origin":"Self"}}
                data[k]["Auras"] = {"a":{"Action":action}}
            if active:
                ids.append(k)
                slot += size
            cards.append(c)
        rng.shuffle(cards)
        state = {"cards":cards, "state":{"selection":[]}, "player":{"attributes":{"UnlockedSlots":
                 sum(1<<i for i in range(low, slot))}}}
        expected = oracle(ids, widths, low)
        seen = []
        with patch.object(placements.client_text, "record", lambda c: data[c["id"]]), \
             patch.object(placements.placement_effects, "make_key", return_value=lambda b: tuple(map(tuple,b))):
            for depth in (24,32,64,128,256,512):
                result = placements.generate(state, depth)
                boards = simulation._review_boards(state,result)
                self.assertEqual(boards[:len(seen)], seen)
                self.assertEqual(len(boards), len(result["layouts"]))
                self.assertLessEqual(len(boards),depth)
                actual = {tuple(map(tuple, b)) for b in boards}
                self.assertEqual(len(actual),len(boards))
                self.assertEqual(result["microTotal"],len(expected))
                self.assertEqual(result["microTested"],len(expected & actual))
                for b in boards:
                    cells = [j for k,s in b for j in range(s,s+widths[k])]
                    self.assertEqual(len(cells),len(set(cells)))
                    self.assertTrue(all(low<=j<slot for j in cells))
                seen = boards
        self.assertFalse(expected-actual)
        if len(ids)==10:
            self.assertEqual(len(expected),117)
        if len(ids)==9 and None not in ids:
            self.assertEqual(len(expected),92)
        return boards

    def test_no_ability_lookup_needed_for_full_coverage(self):
        self.check([1]*10,None,19)
        self.check([1,0,2,0,1,0,3],None,42)
        self.check([1,1,2,0,1],"RightCard",7,2)

    def test_all_divider_positions_and_different_instances(self):
        for i in range(9):
            self.check([1]*i+[2]+[1]*(8-i),("AllLeftCards","AllRightCards","Neighbor")[i%3],i)

    def test_unlucky_first_two_rolls_cannot_evict_adjacent_exchange(self):
        boards=self.check([1]*10,"AllLeftCards",47)
        rows=[dict(layout=i, outcomes="LL" if i else "WW", hp=i,enemy_hp=0,ms=1,errors=[],unsupported=[])
              for i in range(len(boards))]
        finals=simulation._finalists(rows,boards)
        ids=[k for k,s in boards[0]]
        for i in range(9):
            order=ids.copy()
            order[i:i+2]=reversed(order[i:i+2])
            self.assertIn(order,[[k for k,s in boards[j]] for j in finals])

    def test_plain_damage_without_target_or_reaction_is_not_retested(self):
        cards=[dict(id=str(i), name="simple", owner="player", type="Item", tier="Gold",
                    section="Hand", socket=f"Socket_{i}",size="Small",attributes={"DamageAmount":20})
               for i in range(10)]
        s=dict(cards=cards,state={},player=dict(attributes={"Level":5}))
        with patch.object(placements.client_text, "record",return_value={"Tiers":{"Gold":{}}}):
            r=placements.generate(s,512)
        self.assertEqual((r["microTotal"],r["microTested"]),(0,0))

    def test_last_control_source_includes_skills_and_excludes_shop_and_self(self):
        state = {"state":{"selection":["offer"]},"cards":[]}
        for x in ("ice","spare","self","offer","skill"):
            state["cards"].append(dict(id=x,owner="player",type="Skill" if x=="skill" else "Item"))
        def effects(c):
            yield {"Action":{"$type":"TActionCardFreeze",
                             "Target":{"TargetSection":"SelfHand" if c["id"]=="self" else "OpponentHand"}}}
        with patch.object(tempo_search.formation,"_entries", effects):
            old, swap = [("ice",0)], [("self",0)]
            self.assertFalse(tempo_search.lost_control(tempo_search.control_sources(state),old,swap))
            state["cards"].pop()
            sources=tempo_search.control_sources(state)
            self.assertEqual(sources,{"冻结":{"ice","spare"}})
            self.assertEqual(tempo_search.lost_control(sources,old,swap),"冻结")
            self.assertEqual(tempo_search.lost_control(sources,old,[("spare",0)]),"")

    def test_damage_only_when_all_references_are_saturated(self):
        info=pve_bridge._formation_info(dict(pve_bridge._idle(),day=7))
        base=dict(id=0,board="0·甲",wins=48,kills=16,seconds=8,damage=2100,off=[],on=[])
        swap=dict(base,id=1,board="0·乙",seconds=7.4,stable=True,lostControl="冻结")
        data=dict(formation_review=True,samples=16,n=48,base=base,
                  groups=[dict(name="仓库换阵",best=swap,fast=swap)])
        result=dict(mode="stress",comparison=data,damage=dict(hp=info["targetHp"]),samples=16,tested=512)
        rows=pve_bridge._formation_summary(info,result)["rows"]
        self.assertTrue(rows[0]["recommended"])
        self.assertFalse(rows[2]["recommended"])
        self.assertIn("冻结",rows[2]["reason"])
        self.assertEqual(rows[2]["board"],"0·乙")
        base["wins"]=41
        self.assertTrue(pve_bridge._formation_summary(info,result)["rows"][2]["recommended"])
