from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "engine"))
import shop_compare as shop


def card(i, slot=None, section="Hand", size="Small", price=3):
    return dict(id=str(i), name=str(i), type="Item", owner="player" if slot is not None else None,
                section=section if slot is not None else "", tier="Silver", size=size,
                socket="Socket_"+str(slot),tags=["Weapon"],
                attributes={} if slot is not None else {"BuyPrice":price})


class ShopTest(unittest.TestCase):
    def setUp(self):
        self.s = dict(state=dict(name="Encounter",selection=["m","s","unknown","free"]),
                      player=dict(attributes={"Level":6,"Gold":7,"Custom_4":8,"GoldSpent":4}),
                      cards=[card(i,i)for i in range(10)]+[card("bench",0,"Stash"),card("m",size="Medium",price=4),
                          card("s"),card("unknown",price=None),card("free",price=0)])
        self.prices={"Small":{"Silver":2},"Medium":{"Silver":4}}

    def test_only_priced_current_shop_options(self):
        self.assertEqual([c["id"] for c in shop.offers(self.s)],["m","s"])
        self.s["state"]["name"]="Loot"
        self.assertFalse(shop.offers(self.s))

    def test_no_sale_borrowing_or_mutation(self):
        cart=shop.offers(self.s)
        original=deepcopy(self.s)
        frame=shop.purchase(self.s,cart,self.prices)
        self.assertEqual(self.s,original)
        self.assertEqual(frame["state"]["selection"],["unknown","free"])
        self.assertEqual(frame["player"]["attributes"],dict(Level=6,Gold=0,Custom_4=10,GoldSpent=11))
        bought=[c for c in frame["cards"] if c["id"]in ("m","s")]
        self.assertEqual([(c["socket"],c["attributes"])for c in bought],
                         [("Socket_1",{"SellPrice":4}),("Socket_3",{"SellPrice":2})])
        self.s["player"]["attributes"]["Gold"]=6
        self.assertIsNone(shop.purchase(self.s,cart,self.prices))
        self.s["player"]["attributes"]["Gold"]=7
        self.s["cards"].extend(card("x"+str(i),i,"Stash")for i in range(2,10,2))
        self.assertIsNone(shop.purchase(self.s,cart,self.prices))

    def test_mandatory_pair_can_combine_with_stash_under_cap(self):
        cart=shop.offers(self.s)
        frame=shop.purchase(self.s,cart,self.prices)
        first=[(str(i),i)for i in range(10)]
        seed=[("bench",0)]+first[1:]
        with patch.object(shop.client_text,"record",return_value={"Tiers":{"Silver":{}},"Tags":["Weapon"]}):
            boards=shop.candidates(frame,cart,[first,seed],[],14)
        self.assertEqual(boards[0],first)
        self.assertTrue(1<len(boards)<=15)
        self.assertTrue(any("bench" in dict(b) for b in boards[1:]))
        for b in boards[1:]:
            self.assertTrue({"s","m"}<=dict(b).keys())
            cells=[i for k,s in b for i in range(s,s+(2 if k=="m" else 1))]
            self.assertEqual(len(set(cells)),len(cells))
            self.assertTrue(all(0<=i<=9 for i in cells))
            self.assertFalse({"unknown","free"}.intersection(dict(b)))
