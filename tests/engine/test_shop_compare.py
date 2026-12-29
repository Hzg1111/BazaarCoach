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
        self.s = dict(state=dict(name="Encounter",selection=["m","s"]),
                      player=dict(attributes={"Level":6,"Gold":7,"Custom_4":8,"GoldSpent":4}),
                      cards=[card(i,i)for i in range(10)]+[card("bench",0,"Stash"),card("m",size="Medium",price=4),
                          card("s"),card("unknown",price=None),card("free",price=0)])
        self.prices={"Small":{"Silver":2},"Medium":{"Silver":4}}

    def test_price_identifies_the_store_but_does_not_filter_its_other_items(self):
        self.s["state"]["selection"]+=["unknown","free"]
        self.assertEqual([c["id"] for c in shop.offers(self.s)],["m","s","unknown","free"])
        self.s["state"]["name"]="Loot"
        self.assertFalse(shop.offers(self.s))

    def test_merchant_tag_allows_free_and_unpriced_items_but_not_rewards_or_owned_copies(self):
        self.s["state"]["encounter_id"]="merchant"
        self.s["state"]["selection"]+=["unknown","free"]
        for c in self.s["cards"][-4:]:
            c["attributes"].pop("BuyPrice")
        with patch.object(shop.client_text,"record",return_value={"Tags":["Merchant"]}):
            self.assertEqual(len(shop.offers(self.s)),4)
            self.s["cards"][-1]["section"]="Stash"
            self.assertEqual([c["id"] for c in shop.offers(self.s)],["m","s","unknown"])
            self.s["state"]["name"]="Choice"
            self.assertEqual(shop.offers(self.s),[])
        self.s["state"]["name"]="Encounter"
        self.assertEqual(shop.offers(self.s),[])

    def test_report_cache_is_scoped_to_the_real_template_and_exact_variant(self):
        from unittest.mock import Mock
        stats=shop.card_stats
        data={"Id":"a","Tiers":{"Bronze":{"AbilityIds":["0"]},"Silver":{"AbilityIds":["1"]}},
              "Abilities":{"0":{"Action":{"$type":"bronze"}},"1":{"Action":{"$type":"silver"}}},
              "Enchantments":{"Icy":{"Abilities":{"2":{"Action":{"$type":"ice"}}}}}}
        fx=shop.placement_effects
        def effects(tier="Bronze",enchant=None,template=data):
            return fx._active_for(dict(tier=tier,enchant=enchant),template,template["Tiers"][tier],
                                  template["Enchantments"].get(enchant,{}))
        calls=Mock(side_effect=["original","custom","new report"])
        with stats.report_records():
            stats._REPORT.get()["a",False]=data
            self.assertIs(effects(),effects())
            self.assertEqual(effects("Silver")[0][0]["Action"]["$type"],"silver")
            self.assertEqual(len(effects("Bronze","Icy")),2)
            self.assertEqual(len(effects()),1)
            for _ in range(2):
                self.assertEqual(stats.report_value(("wire","a"),calls,template=data),"original")
            custom=deepcopy(data)
            custom["Abilities"]["0"]["Action"]["$type"]="custom"
            self.assertEqual(effects(template=custom)[0][0]["Action"]["$type"],"custom")
            self.assertEqual(stats.report_value(("wire","a"),calls,template=custom),"custom")
        with stats.report_records():
            stats._REPORT.get()["a",False]=data
            self.assertEqual(stats.report_value(("wire","a"),calls,template=data),"new report")
        self.assertEqual(calls.call_count,3)

    def test_shop_uses_the_same_gold_even_if_missing_and_preserves_weapon_bonuses(self):
        cart=shop.offers(self.s)
        original=deepcopy(self.s)
        frame=shop.purchase(self.s,cart,self.prices)
        self.assertEqual(self.s,original)
        self.assertEqual(frame["state"]["selection"],[])
        self.assertEqual(frame["player"]["attributes"],dict(Level=6,Gold=7,Custom_4=10,GoldSpent=4))
        bought=[c for c in frame["cards"] if c["id"]in ("m","s")]
        self.assertEqual([(c["section"],c["attributes"])for c in bought],
                         [("ShopPreview",{"SellPrice":4}),("ShopPreview",{"SellPrice":2})])
        attrs=self.s["player"]["attributes"]
        for gold in (0,6,100,None):
            if gold is None:
                attrs.pop("Gold")
            else:
                attrs["Gold"]=gold
            after=shop.purchase(self.s,cart,self.prices)
            self.assertEqual(after["player"]["attributes"],dict(attrs,Custom_4=10))
        self.assertIsNone(shop.purchase(self.s,cart[:1]*2,self.prices))
        self.assertIsNone(shop.purchase(self.s,[self.s["cards"][0]],self.prices))

    def test_full_stash_and_fragmentation_do_not_block_new_candidates_or_expand_board(self):
        for cells in (range(2,10,2),range(1,10)):
            s=deepcopy(self.s)
            s["cards"].extend(card("x"+str(i),i,"Stash")for i in cells)
            s["player"]["attributes"]["Gold"]=0
            cart=shop.offers(s)
            frozen=deepcopy(s)
            trial=shop.purchase(s,cart,self.prices)
            owned=shop.placements.Inventory(s)
            inv=shop.placements.Inventory(trial)
            self.assertEqual(owned.reserve,inv.reserve)
            self.assertEqual(inv.trials,{"m","s"})
            self.assertEqual(owned.original,inv.original)
            self.assertFalse(owned.legal([("m",1)]))
            self.assertFalse(inv.legal([("m",1),("s",2)]))
            self.assertFalse(inv.legal([("m",9),("s",5)]))
            alt=[("bench",0)]+owned.original[1:]
            with patch.object(shop.client_text,"record",return_value={"Tiers":{"Silver":{}},"Tags":["Weapon"]}):
                boards=shop.candidates(trial,cart,[owned.original,alt],[],14)
            self.assertTrue(1<len(boards)<=15)
            self.assertEqual(boards[0],owned.original)
            self.assertTrue(all(inv.legal(b) and inv.trials <= set(dict(b)) for b in boards[1:]))
            self.assertTrue(any("bench" in dict(b) for b in boards[1:]))
            self.assertEqual(s,frozen)

    def test_shop_only_respects_locked_and_unlocked_board_cells(self):
        self.s["cards"]=[c for c in self.s["cards"] if c["section"]!="Hand" or 3<=int(c["id"])<=6]
        self.s["player"]["attributes"]["Level"]=1
        for c in self.s["cards"][:3]:c["tags"].append("Unstashable")
        cart=shop.offers(self.s)
        original=shop.placements.Inventory(self.s).original
        trial=shop.purchase(self.s,cart,self.prices)
        self.assertEqual(shop.candidates(trial,cart,[original],[],10),[original])
        trial=shop.purchase(self.s,cart[1:],self.prices)
        boards=shop.candidates(trial,cart[1:],[original],[],10)
        self.assertGreater(len(boards),1)
        for row in boards[1:]:
            self.assertEqual(set(dict(row)),{"3","4","5","s"})
            self.assertEqual(set(dict(row).values()),set(range(3,7)))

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

    def test_cart_must_be_equipped_and_cannot_leak_into_normal_inventory(self):
        cart=shop.offers(self.s)
        frame=shop.purchase(self.s,cart,self.prices)
        original=shop.placements.Inventory(self.s).original
        with self.assertRaisesRegex(ValueError,"站位"):
            shop.battle_engine.request(frame,[original,[("m",0)]],[],[])
        forged=deepcopy(frame)
        del forged["_purchase"]
        with self.assertRaises(ValueError):
            shop.placements.Inventory(forged)

    def test_shop_and_offer_width_survive_an_empty_comparison(self):
        result=dict(samples=16,boardStart=0,boardEnd=9)
        self.s["player"]["attributes"].pop("Gold")
        view=shop.compare(self.s,result,1000,None,None)
        self.assertEqual([o["width"] for o in view["offers"]],[2,1])
        self.assertEqual(view["rows"],[])
        self.assertTrue(view["message"])
        self.assertNotIn("gold",view)
        self.assertTrue(all("cost" not in o for o in view["offers"]))
        self.s["state"]["name"]="Loot"
        self.assertIsNone(shop.compare(self.s,result,1000,None,None))

    def test_selling_uses_template_size_inheritance_and_actual_observations(self):
        item = shop.offers(self.s)[1]
        item['attributes']['Tiny']=1
        tpl={"Size":"Medium","Tiers":{"Bronze":{"Attributes":{"SellPrice":0}},"Silver":{}},
             "Enchantments":{"Special":{"Attributes":{"SellPrice":9}}}}
        self.assertEqual(shop._sale(item,tpl,self.prices),0)
        self.assertEqual(shop._sale(item,{"Size":"Medium"},self.prices),4)
        self.assertEqual(shop._sale(dict(item,enchant="Special"),tpl,self.prices),9)
        with patch.object(shop.client_text,"record",return_value=tpl):
            hypothetical=shop.purchase(self.s,[item],self.prices)
            card=next(c for c in hypothetical["cards"] if c["id"]==item["id"])
            self.assertEqual(card["attributes"]["SellPrice"],0)
            self.assertTrue(card["_estimatedSale"])
            item["attributes"]["SellPrice"]=7
            real=next(c for c in shop.purchase(self.s,[item],self.prices)["cards"] if c["id"]==item["id"])
            self.assertEqual(real["attributes"]["SellPrice"],7)
            self.assertNotIn("_estimatedSale",real)
