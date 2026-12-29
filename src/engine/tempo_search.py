"""Stable, bounded proposals for timing-sensitive boards. Scores come from combat."""
from collections import deque
from itertools import combinations, islice
import formation


# A fixed, shared prefix makes the same evidence available at every deep
# setting. The probes also count towards the final shortlist, exactly once.
PREFIX = 64


def _neighbors(board, widths, low, high, links):
    """Move around a proven start, preserving gaps and the width of an exchange."""
    keys = dict(board)
    directional = set(links.flanks[0]) | set(links.flanks[1])
    near = {k for edge in links.edges for k in edge}
    moves = local_moves(board, widths, low, high, directional, near)
    reserves = sorted(k for k in widths if k not in keys)
    fixed = {k for k in keys if "Unstashable" in links.targets[k][0]
             or "Unstashable" in links.targets[k][3]}

    def exchanges():
        # Replace a consecutive span in situ. An early one-for-many swap
        # can retain a strong adjacency chain on either side of that span.
        for n, m in ((1, 2), (2, 1), (1, 1)):
            for i in range(len(board) - n + 1):
                old = board[i:i+n]
                start = old[0][1]
                size = sum(widths[k] for k, _ in old)
                if (any(k in fixed for k, _ in old)
                        or start + size != old[-1][1] + widths[old[-1][0]]):
                    continue
                for new in combinations(reserves, m):
                    if sum(widths[k] for k in new) != size:
                        continue
                    middle = ((new[0], start),)
                    if m == 2:
                        middle += ((new[1], start + widths[new[0]]),)
                    yield board[:i] + middle + board[i+n:]
                    if m == 2:
                        flipped = ((new[1], start), (new[0], start + widths[new[1]]))
                        yield board[:i] + flipped + board[i+n:]

    swaps = exchanges()
    for move in moves:
        yield move
        yield from islice(swaps, 1)
    yield from swaps


def _replaceable(index, board, original):
    # Different stride from the knapsack stream. Replacing every third
    # proposal can remove almost all its entries on a full ten-item board.
    if index < PREFIX or index % 5 != 1:
        return False
    active = dict(board)
    if active.keys() == original.keys():
        return False
    return not (len(active) == len(original) and len(active.keys() - original.keys()) == 1
                and sorted(active.values()) == sorted(original.values())
                and all(active[k] == original[k] for k in active.keys() & original.keys()))


def has_room(generated):
    if len(generated) <= PREFIX:
        return False
    original = dict(next(iter(generated)))
    return any(_replaceable(i, board, original) for i, board in enumerate(generated))


def expand(generated, key_for, starts, widths, low, high, links, *, legal=None):
    """Spend part of the existing swap budget around diverse probe winners.

    Never displace a pure move or a direct swap. If a proposed neighbor is
    encountered later in the original stream, restore the displaced board.
    Only look backwards for duplicates so the result is nested across limits.
    """
    if not starts:
        return generated, 0
    original = dict(next(iter(generated)))
    direct_keys = set()
    for other in sorted(widths.keys() - original.keys()):
        for old in original:
            if widths[old] == widths[other]:
                layout = tuple((other if k == old else k, pos) for k, pos in original.items())
                direct_keys.add(key_for(layout))
    streams = deque(_neighbors(b, widths, low, high, links) for b in starts if b)
    result, used, pending = {}, set(), {}
    def offer():
        while streams:
            gen = streams.popleft()
            candidate = next(gen, None)
            if candidate is not None:
                streams.append(gen)
                if dict(candidate).keys() == original.keys() or (legal and not legal(candidate)):
                    continue
                key = key_for(candidate)
                if key not in used and key not in pending and key not in direct_keys:
                    return key, candidate
        return None

    for index, board in enumerate(generated):
        key = key_for(board)
        if key in used:
            key, board = pending.popitem()
        elif _replaceable(index, board, original):
            neighbor = offer()
            if neighbor and neighbor[0] != key:
                pending[key] = board
                key, board = neighbor
        used.add(key)
        result[board] = None
    return result, len(pending)


def control_sources(state):
    """Find control and death protection a passive target cannot measure."""
    actions = {"TActionCardFreeze": "冻结", "TActionCardSlow": "减速", "TActionCardDestroy": "摧毁",
               "TActionCardDisable": "摧毁", "TActionPlayerReviveHeal": "复活"}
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
            target = action.get("Target") or {}
            if action.get("$type") == "TActionPlayerReviveHeal":
                if target.get("TargetMode") != "Self":
                    continue
            elif target.get("TargetSection") not in ("OpponentHand", "AllHands"):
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


def weave(state, original, widths, generated, key_for, limit, search, *, micro_keys=None):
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
    if micro_keys is not None:
        micro_keys.update(pool)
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
