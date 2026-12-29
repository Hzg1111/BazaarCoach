"""Compare adding shop items to the build. Only the player makes purchases."""
from copy import deepcopy
from itertools import chain, combinations, islice, permutations

import battle_engine
import card_stats
import client_text
import damage_timeline
import engine_host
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
             and c.get("section") not in ("Hand", "Stash")}
    stock = [items[k] for k in page["selection"] if k in items]
    if not stock:
        return []
    # A merchant can offer free cards or publish prices after the selection.
    # On older snapshots a priced item identifies the page, never which
    # products may be tried. A free reward on its own is not a store.
    merchant = client_text.record(dict(type="EventEncounter", template=page.get("encounter_id")))
    if "Merchant" in (merchant.get("Tags") or ()):
        return stock
    for item in stock:
        price = (item.get("attributes") or {}).get("BuyPrice")
        if item.get("section") == "Shop" or (type(price) is int and price > 0):
            return stock
    return []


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


def purchase(state, cart, prices, positions=None):
    """Stage one or two products outside the player's real inventory."""
    ids = [c["id"] for c in cart]
    if positions is None:
        positions = {c["id"]: i for i,c in enumerate(offers(state))}
    if not 1 <= len(ids) <= 2 or len(ids)!=len(set(ids)) or not set(ids) <= positions.keys():
        return None
    frame = deepcopy(state)
    attrs = frame["player"]["attributes"]
    # Use the same wallet and spending history as the owned comparison.
    # Weapon-count bonuses still include each new weapon exactly once.
    before = {"Custom_4":attrs["Custom_4"]} if type(attrs.get("Custom_4")) is int else {}
    frame["_purchase"] = dict(ids=ids, before=before, indices={k:positions[k] for k in ids})
    stock = {c["id"]: c for c in frame["cards"]}
    for key in ids:
        c = stock[key]
        if not placements._width(c):
            return None
        frame["state"]["selection"].remove(key)
        c.update(owner="player", section="ShopPreview", socket=None)
        a = c["attributes"] = c.get("attributes") or {}
        a.pop("BuyPrice",None)
        data = client_text.record(c) or {}
        if "SellPrice" not in a:
            # This hint is for search only. Let TierResolver recover the
            # combat value from the printed size, tier chain and enchantment.
            price = _sale(c,data,prices)
            if type(price) is int:
                a["SellPrice"] = price
                c["_estimatedSale"] = True
        if "Weapon" in (c.get("tags") or data.get("Tags") or ()) and "Custom_4" in before:
            attrs["Custom_4"] += 1
    return frame


def candidates(frame, cart, seeds, enemies, cap, owned=(), best=0):
    """Try both orders, direct substitutions and different owned rosters."""
    need = [c["id"] for c in cart]
    inv = placements.Inventory(frame)
    low, high, widths = inv.low, inv.high, inv.widths
    key = placement_effects.make_key(frame,widths,enemies)
    span = sum(widths[k] for k in need)
    if span + sum(widths[k] for k in inv.locked) > inv.capacity:
        return [seeds[0]]
    originals = set(dict(inv.original))
    def removals(ids, minimum):
        # Try an exact fit first. The first removal on a stash challenger
        # should not just undo the swap that made it a strong starting point.
        eligible = [i for i,k in enumerate(ids) if k not in inv.locked]
        if not minimum:
            yield (),0
        for n in range(max(1,(minimum+2)//3), min(len(eligible),span)+1):
            groups = {}
            for drop in combinations(eligible,n):
                width = sum(widths[ids[i]] for i in drop)
                if minimum<=width<span+3:
                    groups.setdefault((width,sum(ids[i] not in originals for i in drop)),{}).setdefault(
                        drop[0],[]).append((drop,width))
            for score in sorted(groups):
                yield from placements._round_robin([iter(g) for g in groups[score].values()])

    def changes(seed):
        ids = [k for k,_ in seed]
        fill = sum(widths[k] for k in ids)
        for drop,removed in removals(ids,max(0,fill+span-inv.capacity)):
            size = fill+span-removed
            for incoming in permutations(need):
                seq = [k for i,k in enumerate(ids) if i not in drop]
                for j,k in enumerate(incoming):
                    seq.insert(drop[j] if j<len(drop) else len(seq), k)
                yield placements._pack(seq,widths,min(seed[0][1] if seed else low,high+1-size))
    def filled():
        # The normal generator enumerates a ten-cell physical bench. For
        # larger trial pools, interleave the legal rosters it already found
        # for the owned cards instead of rejecting the merchant or selling.
        if sum(widths[k] for k in inv.stash) > 10:
            seen_rosters = {frozenset(dict(b)) for b in seeds}
            alternatives = []
            for board in owned:
                roster = frozenset(dict(board))
                if roster not in seen_rosters:
                    seen_rosters.add(roster)
                    alternatives.append(changes(board))
                    if len(alternatives)>=cap:
                        break
            yield from placements._round_robin(alternatives)
            return
        search = placements.generate(frame, limit=max(64, cap*3), enemies=enemies)
        for board in search["layouts"]:
            if set(need).issubset(dict(board)):
                yield tuple(map(tuple,board))
    boards, seen = [seeds[0]], set()
    starts = [seeds[best]]+[b for b in seeds if b!=seeds[best]]
    direct = placements._round_robin([changes(seed) for seed in starts])
    # Allow the newly added item to benefit from a neighbouring card even
    # when a full board only admits one legal choice of which item to swap.
    def moves():
        for seed in starts:
            layout = next((b for b in changes(seed) if inv.legal(b)),None)
            if layout:
                near = tempo_search.sources(frame,layout)
                yield from islice(tempo_search.local_moves(layout,widths,low,high,*near),cap)
    for board in chain(placements._round_robin([direct,filled()]),moves()):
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
            for key, index in frame["_purchase"]["indices"].items():
                items[key].update(purchased=True,source=index)
            groups = [dict(fast=dict(id=r["layout"])) for r in valid]
            displays = simulation._display_layouts(boards,items,dict(groups=groups),[])
            # Use the real owned board before applying the new item's effects.
            simulation._opening_changes(displays, execute, original=original_opening or {})
            for r in valid:
                r["cards"]=displays[r["layout"]]
        return valid


def panel(stock, result, message=""):
    """The merchant is a page. A comparison is optional content on that page."""
    return dict(tested=0, samples=result["samples"], boardStart=result.get("boardStart",0),
                boardEnd=result.get("boardEnd",9), rows=[], message=message,
                offers=[dict(name=client_text.lookup(c).get("name") or c["name"],
                             width=placements._width(c) or 0, template=c.get("template"))
                        for c in stock])


@card_stats.report_records()
def compare(state,result,hp,current,layout):
    stock = offers(state)
    if not stock:
        return None
    report = panel(stock,result,"缺少可对比的战斗数据")
    if not result.get("_packet") or not result.get("_boards"):
        return report
    info = result["comparison"]
    if not info.get("base"):
        return report
    prices = result["_packet"]["mode"]["StandardPrices"]["ItemSellPrices"]
    enemies = [e for e in result["_packet"]["enemies"][:-1]]
    if not enemies:
        return report
    names = {0:"原位"}
    for group in info["groups"]:
        for k in ("fast","best"):
            if group.get(k):
                names[group[k]["id"]]=group["name"]
    seeds = [result["_boards"][i] for i in names]
    samples,seed = result["samples"], result["seed"]
    cap = {24:10,32:10,64:14,128:20,256:28,512:40}.get(result["limit"],12)
    calibration = result.get("_fit") or battle_engine.Calibration()
    opening = {}
    free = evaluate(state,seeds,enemies,hp,samples,seed,current,buying=False,
                    calibration=calibration,original_opening=opening)
    if not free or free[0]["layout"] != 0:
        return report
    def tradeoff(r):
        return bool(r["lostControl"] and r["wins"] == free[0]["wins"] == samples*len(enemies))
    base = min((r for r in free if r["wins"]>=free[0]["wins"] and not tradeoff(r)),key=ranking.speed_key)
    def entry(r, label, cards, stable=False):
        return dict(name=label,stable=stable,layout=cards,control=r["lostControl"] if tradeoff(r) else "",
                    mean=round(r["profile_ms"]/1000,3),kills=r["outcomes"].count("W"),
                    damage=r["offense"],seconds=(r["killMs"] or 0)/1000,
                    curve=damage_timeline.curve(r["timelines"]))
    # Other owned-only alternatives already have their own tab. Use the
    # strongest comparable owned result as the single reference for all rows.
    reference = list(names)[base["layout"]]
    held = entry(base,names[reference],layout(result,dict(id=reference)))
    plans = []
    report["message"] = ""
    # Do not discard the other offers if one product has incomplete data.
    indices = []
    positions = {c["id"]:i for i,c in enumerate(stock)}
    for i,c in enumerate(stock):
        data = client_text.record(c)
        if (not report["offers"][i]["width"] or c.get("tier") not in (data.get("Tiers") or {})
                or c.get("enchant") not in (None,"","None") and
                c["enchant"] not in (data.get("Enchantments") or {})):
            report["offers"][i]["issue"] = "数据不全"
        else:
            indices.append(i)
    carts = [ix for n in (1,2) for ix in combinations(indices,n)]
    for ix in carts:
        if current and not current():
            raise battle_engine.Superseded("局面已变化")
        cart = [stock[i] for i in ix]
        try:
            frame = purchase(state,cart,prices,positions)
            boards = candidates(frame,cart,seeds,enemies,cap,result["_boards"],base["layout"]) if frame else []
            if len(boards)<2:
                if len(ix)==1:
                    report["offers"][ix[0]]["issue"]="无可用站位"
                continue
            report["tested"]+=len(boards)-1
            choices=evaluate(frame,boards,enemies,hp,samples,seed,current,buying=True,
                             calibration=calibration,original_opening=opening)
        except (battle_engine.Superseded,engine_host.HostFailure):
            raise
        except (ValueError,KeyError,TypeError):
            # Baseline was already checked. Only this combination is invalid.
            choices = []
        if not choices:
            if len(ix)==1:
                report["offers"][ix[0]]["issue"]="效果未核实"
            continue
        def qualifies(r):
            return (not tradeoff(r) and not r["uncertain"] and not base["uncertain"] and r["wins"]>=base["wins"]
                    and ranking.speed_key(r)<ranking.speed_key(base)
                    and ranking.reliable_gain(base,r,2*len(carts)))
        pick = min(choices,key=lambda r:(not qualifies(r),r["wins"]<base["wins"],ranking.speed_key(r)))
        cards=layout(dict(layouts={0:pick["cards"]}),dict(id=0))
        title=" + ".join(report["offers"][i]["name"] for i in ix)
        row=entry(pick,title,cards,qualifies(pick))
        row["offers"]=list(ix)
        row["risk"]=pick["wins"]<base["wins"] or pick["uncertain"]
        plans.append(row)
    plans.sort(key=lambda x:(not x["stable"],-x["kills"],x["mean"],-x["damage"]))
    report["rows"]=[held,*plans]
    return report
