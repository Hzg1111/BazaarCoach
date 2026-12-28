"""Stable, bounded proposals for timing-sensitive boards. Scores come from combat."""
from itertools import combinations
import formation


def control_sources(state):
    """Read explicit enemy-item control from active tiers, skills and enchants."""
    actions = {"TActionCardFreeze": "冻结", "TActionCardSlow": "减速", "TActionCardDestroy": "摧毁"}
    sources = {}
    selected = set((state.get("state") or {}).get("selection") or ())
    for card in state.get("cards", ()):
        if card.get("owner") != "player" or card.get("id") in selected:
            continue
        for entry in formation._entries(card):
            action = entry.get("Action") or {}
            effect = actions.get(action.get("$type"))
            if not effect or entry.get("WorksIn") == "OutOfCombatOnly":
                continue
            if (action.get("Target") or {}).get("TargetSection") != "OpponentHand":
                continue
            active = entry.get("ActiveIn")
            if active == "StashOnly":
                continue
            always = card.get("type") != "Item" or entry.get("WorksFromStash") or active == "HandAndStash"
            sources.setdefault(effect, set()).add(None if always else card["id"])
    return sources


def lost_control(sources, original, alternative):
    """Only flag removal of the last explicit source, never count by name."""
    before, after = set(dict(original)), set(dict(alternative))
    return "、".join(sorted(label for label, ids in sources.items()
                         if None not in ids and not ids.isdisjoint(before) and ids.isdisjoint(after)))


def sources(state, original):
    # Only occupied slots can seed a move. An item waiting in the stash
    # participates through the separate roster generator.
    ids = {k for k, _ in original}
    directional, neighbor = set(), set()
    for card in state["cards"]:
        uid = card.get("id")
        if uid not in ids:
            continue
        for entry in formation._entries(card):
            if entry.get("WorksIn") == "OutOfCombatOnly" or entry.get("ActiveIn") == "StashOnly":
                continue
            action = entry.get("Action") or {}
            target = action.get("Target") or {}
            cd = action.get("AttributeType") in ("FlatCooldownReduction", "PercentCooldownReduction")
            if not (cd or action.get("$type") in ("TActionCardHaste", "TActionCardCharge")):
                continue
            if target.get("TargetMode") in ("AllLeftCards", "AllRightCards"):
                directional.add(uid)
            elif (target.get("TargetMode") in ("Neighbor", "LeftCard", "RightCard")
                  or target.get("TargetSection") == "SelfNeighbors"):
                neighbor.add(uid)
    return directional, neighbor


def local_moves(original, widths, low, high, directional, neighbor):
    """Move one item across each cut or swap two items. Other items keep order.

    Keep gaps as explicit cells. Exchanging a two-slot buffer with a one-slot
    weapon must shift the intervening group without creating a collision.
    """
    if not original:
        return
    cells, start = [], low
    for key, slot in original:
        cells.extend([None] * (slot-start))
        cells.append(key)
        start = slot + widths[key]
    cells.extend([None] * (high + 1 - start))
    orders = {}

    def offer(seq, score):
        seq = tuple(seq)
        orders[seq] = min(score, orders.get(seq, score))
    last = len(cells) - 1
    for i, j in combinations(range(len(cells)), 2):
        if cells[i] is None and cells[j] is None:
            continue
        distance = j-i
        pair = {cells[i], cells[j]}
        near = bool(pair & neighbor)
        divider = bool(pair & directional)
        swapped = cells[:]
        swapped[i], swapped[j] = swapped[j], swapped[i]
        offer(swapped, (0 if near and distance == 1 else 4 if divider else 6, distance))
        for a, b in ((i, j), (j, i)):
            if cells[a] is None:
                continue
            shifted = cells[:]
            shifted.insert(b, shifted.pop(a))
            if cells[a] in directional:
                # Test both ends AND partial splits. All-CD loses the other flank.
                priority = 1 if b == 0 or b == last else 2
            elif cells[a] in neighbor:
                priority = 3
            else:
                priority = 5
            offer(shifted, (priority, distance))

    for seq in sorted(orders, key=orders.get):
        pos, layout = low, []
        for key in seq:
            if key is not None:
                layout.append((key, pos))
                pos += widths[key]
            else:
                pos += 1
        yield tuple(layout)


def weave(state, original, widths, generated, key_for, limit, search):
    """Reserve 128 places by depth 512, regardless of card definitions.

    n <= 10 tokens, including empty sockets. There are at most n(n-1)/2
    swaps + (n-1)^2 inserts - (n-1) adjacent overlaps = 117 proposals.
    Mechanics only change priority. Duplicate effects release their places.
    """
    from itertools import chain
    directional, neighbor = sources(state, original)
    timing = bool(directional or neighbor)
    pool = {}
    baseline = key_for(tuple(original))
    for board in local_moves(original, widths, search["low"], search["high"], directional, neighbor):
        key = key_for(board)
        if key != baseline:
            pool.setdefault(key, board)
    search["microTotal"] = len(pool)
    if not pool:
        search["microTested"] = 0
        return generated
    nearby, general = iter(pool.values()), iter(generated)
    seen, result = set(), {}
    for i in range(limit):
        reserved = i % 4 == 1 if timing else i >= 256 and i % 2 == 1
        a, b = (nearby, general) if reserved else (general, nearby)
        for seq in chain(a, b):
            if seq in result:
                continue
            signature = key_for(seq)
            if signature not in seen:
                seen.add(signature)
                result[seq] = None
                break
        else:
            break
    search["microTested"] = len(seen.intersection(pool))
    return result
