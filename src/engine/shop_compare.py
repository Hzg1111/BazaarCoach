"""Local shop what-ifs. Purchased cards exist only in a copy of the snapshot."""
from copy import deepcopy
from itertools import combinations, permutations

import battle_engine
import card_stats
import client_text
import damage_timeline
import health_effects
import hero_hp
import lineup_compare as ranking
import placement_effects
import placements
import simulation
import tempo_search


def offers(state):
    page = state.get("state", {})
    if page.get("name") != "Encounter":
        return []
    items = {c["id"]: c for c in state["cards"] if c.get("type") == "Item"
             and c.get("section") not in ("Hand", "Stash") and placements._width(c)}
    def priced(c):
        price = (c.get("attributes") or {}).get("BuyPrice")
        return type(price) is int and price > 0
    return [items[k] for k in page["selection"] if k in items and priced(items[k])]


def _sale(card, template, prices):
    # client_text._tier_data deliberately discards commerce fields. Use the
    # raw tier chain, including an explicit zero inherited by a higher tier.
    default = prices.get(template.get("Size") or card["size"],{}).get(card["tier"])
    value = default
    tiers = template.get("Tiers") or {}
    for tier in card_stats._TIERS:
        attrs = (tiers.get(tier) or {}).get("Attributes") or {}
        value = attrs.get("SellPrice",value)
        if tier==card["tier"]:
            break
    enchant = (template.get("Enchantments") or {}).get(card.get("enchant")) or {}
    return (enchant.get("Attributes") or {}).get("SellPrice",value)


def purchase(state, cart, prices):
    ids = [c["id"] for c in cart]
    if (not ids or len(ids)!=len(set(ids)) or not set(ids).issubset(state["state"]["selection"])
            or any(type(c["attributes"].get("BuyPrice")) is not int or c["attributes"]["BuyPrice"]<=0 for c in cart)):
        return None
    try:
        inv = placements.Inventory(state,check_locks=False)
    except ValueError:
        return None
    cost = sum(c["attributes"]["BuyPrice"] for c in cart)
    gold = state["player"]["attributes"].get("Gold")
    if type(gold) is not int or gold < cost:
        return None
    frame = deepcopy(state)
    attrs = frame["player"]["attributes"]
    # The overlay is local to this hypothetical transaction. Calibration sees
    # the original counters and inventory, fights see the post-purchase values.
    frame["_purchase"] = dict(ids=ids, before={k:attrs[k] for k in ("Gold","GoldSpent","Custom_4")
                                             if type(attrs.get(k)) is int})
    attrs["Gold"] -= cost
    if "GoldSpent" in attrs:
        attrs["GoldSpent"] += cost
    stock = {c["id"]: c for c in frame["cards"]}
    occupied = {slot for slot in range(10) if inv.reserve & (1 << slot)}
    # Larger cards first. Never sell anything to invent room for a purchase.
    for original in sorted(cart, key=placements._width, reverse=True):
        c = stock[original["id"]]
        width = placements._width(c)
        slot = next((i for i in range(11-width) if occupied.isdisjoint(range(i, i+width))), None)
        if slot is None:
            return None
        occupied.update(range(slot, slot+width))
        frame["state"]["selection"].remove(c["id"])
        c.update(owner="player", section="Stash", socket=f"Socket_{slot}")
        a = c["attributes"]
        a.pop("BuyPrice")
        data = client_text.record(c) or {}
        if "SellPrice" not in a:
            # This hint is for search only. Let TierResolver recover the
            # combat value from the printed size, tier chain and enchantment.
            price = _sale(c,data,prices)
            if type(price) is int:
                a["SellPrice"] = price
                c["_estimatedSale"] = True
        if "Weapon" in (c.get("tags") or data.get("Tags") or ()) and "Custom_4" in attrs:
            attrs["Custom_4"] += 1
    return frame


def candidates(frame, cart, seeds, enemies, cap):
    """Always try the purchase itself, including both orders of a two-card buy."""
    need = [c["id"] for c in cart]
    inv = placements.Inventory(frame)
    search = placements.generate(frame, limit=max(64, cap*3), enemies=enemies)
    low, high, widths = inv.low, inv.high, inv.widths
    key = placement_effects.make_key(frame,widths,enemies)
    space = sum(widths.values())
    cost = sum(widths[k] for k in need)
    def changes(seed):
        ids = [k for k,_ in seed]
        fill = sum(widths[k] for k in ids)
        for n in range(min(len(ids),cost)+1):
            for drop in combinations(range(len(ids)),n):
                removed = sum(widths[ids[i]] for i in drop)
                size = fill+cost-removed
                if size > high-low+1 or space-size > 10 or removed>=cost+3:
                    continue
                for incoming in permutations(need):
                    seq = [k for i,k in enumerate(ids) if i not in drop]
                    for j,k in enumerate(incoming):
                        seq.insert(drop[j] if j<len(drop) else len(seq), k)
                    yield placements._pack(seq,widths,min(seed[0][1] if seed else low,high+1-size))
    def filled():
        for board in search["layouts"]:
            if set(need).issubset(dict(board)):
                yield tuple(map(tuple,board))
    boards, seen = [seeds[0]], set()
    direct = placements._round_robin([changes(seed) for seed in seeds])
    for board in placements._round_robin([direct,filled()]):
        if not inv.legal(board):
            continue
        signature = key(board)
        if signature in seen:
            continue
        seen.add(signature)
        boards.append(board)
        if len(seen)>=cap:
            break
    return boards


def evaluate(frame, boards, enemies, hp, samples, seed, current, *, buying, calibration=None,
             original_opening=None):
    """Same held-out trials and reference enemies for free and paid finalists."""
    notes = []
    packet = battle_engine.request(frame, boards, deepcopy(enemies), notes)
    if calibration:
        calibration.prepare(packet,notes)
    battle_engine.add_training_target(packet,dict(hero_hp.estimate(frame["run"]["day"]),hp=hp))
    target = len(enemies)
    dependent = health_effects.dependent_layouts(packet)
    with battle_engine.worker(packet,notes,timeout=55) as execute:
        if calibration:
            calibration.remember(packet,execute)
        def run(batch):
            if current and not current():
                raise battle_engine.Superseded("局面已变化")
            return execute(batch)
        def score(indices, n, start, final):
            args = dict(pairs=[[i,target] for i in indices], samples=n, seed=start,
                        benchmark=True,timeline=True)
            if not final:
                args["previewHp"] = hp*2
            rows = run(args)
            ranking._profiles(rows,hp,n,dependent=dependent,run=run,seed=start)
            return [r for r in rows if ranking.valid(r) and not r["storm"] and "profile_ms" in r]
        if buying:
            trials = score(range(1,len(boards)),2,seed,False)
            chosen = [r["layout"] for r in sorted(trials,key=ranking.speed_key)[:2]]
        else:
            chosen = list(range(len(boards)))
        if not chosen:
            return []
        start = seed + 1013904223
        final = score(chosen,samples,start,True)
        refs = run(dict(pairs=[[i,j] for i in chosen for j in range(target)],seed=start,samples=samples))
        valid = []
        controls = tempo_search.control_sources(frame)
        for r in final:
            i = r["layout"]
            checked = [x for x in refs if x["layout"]==i]
            if len(checked)!=target or not all(map(ranking.valid,checked)):
                continue
            if not damage_timeline.validate(r.get("timelines"),samples):
                continue
            r["wins"] = sum(x["outcomes"].count("W") for x in checked)
            r["lostControl"] = tempo_search.lost_control(controls, boards[0], boards[i])
            r["uncertain"] = bool(notes)
            valid.append(r)
        if not buying and valid and original_opening is not None:
            original_opening.update(simulation._opening_stats(execute, [0]).get(0, {}))
        if buying and valid:
            _,items = simulation._board_items(frame, boards)
            groups = [dict(fast=dict(id=r["layout"])) for r in valid]
            displays = simulation._display_layouts(boards,items,dict(groups=groups),[])
            # A stored purchase can already buff the first board. Only the
            # unmodified, free session describes the real pre-purchase state.
            simulation._opening_changes(displays, execute, original=original_opening or {})
            for r in valid:
                r["cards"]=displays[r["layout"]]
        return valid


@card_stats.report_records()
def compare(state,result,hp,current,layout):
    stock = offers(state)
    gold = state["player"]["attributes"].get("Gold")
    if not stock or type(gold) is not int or hp != hero_hp.training_hp(state["run"]["day"]):
        return None
    if not result.get("_packet") or not result.get("_boards"):
        return None
    info = result["comparison"]
    if not info.get("base"):
        return None
    prices = result["_packet"]["mode"]["StandardPrices"]["ItemSellPrices"]
    enemies = [e for e in result["_packet"]["enemies"][:-1]]
    if not enemies:
        return None
    names = {0:"原位"}
    for group in info["groups"]:
        for k in ("fast","best"):
            if group.get(k):
                names[group[k]["id"]]=group["name"]
    seeds = [result["_boards"][i] for i in names]
    samples,seed = result["samples"], result["seed"]
    cap = {24:10,64:14,128:20,256:28,512:40}.get(result["limit"],12)
    carts = []
    for n in (1,2):
        for cart in combinations(stock,n):
            frame = purchase(state,cart,prices)
            if frame is not None:
                carts.append((cart,frame))
    if not carts:
        return None
    calibration = result.get("_fit") or battle_engine.Calibration()
    opening = {}
    free = evaluate(state,seeds,enemies,hp,samples,seed,current,buying=False,
                    calibration=calibration,original_opening=opening)
    if not free or free[0]["layout"] != 0:
        return None
    def tradeoff(r):
        return bool(r["lostControl"] and r["wins"] == free[0]["wins"] == samples*len(enemies))
    base = min((r for r in free if r["wins"]>=free[0]["wins"] and not tradeoff(r)),key=ranking.speed_key)
    def entry(r, label, cards, cost=0, stable=False):
        return dict(name=label,cost=cost,stable=stable,layout=cards,control=r["lostControl"] if tradeoff(r) else "",
                    mean=round(r["profile_ms"]/1000,3),kills=r["outcomes"].count("W"),
                    damage=r["offense"],seconds=(r["killMs"] or 0)/1000,
                    curve=damage_timeline.curve(r["timelines"]))
    def free_entry(r):
        i = list(names)[r["layout"]]
        return entry(r,names[i],layout(result,dict(id=i)))
    held = [free_entry(base)]
    for r in free:
        if r is not base and list(names.values())[r["layout"]] not in [a["name"] for a in held]:
            held.append(free_entry(r))
    paid, tests = [], 0
    for cart,frame in carts:
        if current and not current():
            raise battle_engine.Superseded("局面已变化")
        boards = candidates(frame,cart,seeds,enemies,cap)
        if len(boards)<2:
            continue
        tests+=len(boards)-1
        choices=evaluate(frame,boards,enemies,hp,samples,seed,current,buying=True,
                         calibration=calibration,original_opening=opening)
        if not choices:
            continue
        def qualifies(r):
            return (not tradeoff(r) and not r["uncertain"] and not base["uncertain"] and r["wins"]>=base["wins"]
                    and ranking.speed_key(r)<ranking.speed_key(base)
                    and ranking.reliable_gain(base,r,2*len(carts)))
        pick = min(choices,key=lambda r:(not qualifies(r),r["wins"]<base["wins"],ranking.speed_key(r)))
        price=sum(c["attributes"]["BuyPrice"] for c in cart)
        bought = {c["id"] for c in cart}
        incoming = {placements._slot(c) for c in frame["cards"] if c["id"] in bought}
        cards=layout(dict(layouts={0:pick["cards"]}),dict(id=0))
        for c in cards:
            if c["from"]<0 and c["source"] in incoming:
                c["purchased"]=True
        title=" + ".join(client_text.lookup(c).get("name") or c["name"] for c in cart)
        row=entry(pick,title,cards,price,qualifies(pick))
        row["offers"]=[i for i,c in enumerate(stock) if c["id"] in bought]
        row["risk"]=pick["wins"]<base["wins"] or pick["uncertain"]
        paid.append(row)
    if not paid:
        return None
    paid.sort(key=lambda x:(not x["stable"],-x["kills"],x["mean"],x["cost"]))
    return dict(gold=gold,tested=tests,samples=samples,boardStart=result["boardStart"],boardEnd=result["boardEnd"],
                rows=[held[0],*paid,*held[1:]],
                offers=[dict(name=client_text.lookup(c).get("name") or c["name"],
                             cost=c["attributes"]["BuyPrice"],template=c.get("template")) for c in stock])
