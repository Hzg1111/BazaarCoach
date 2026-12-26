"""Generate distinct, legal board candidates from a read-only Coach snapshot.

AlphaBazaar RunSim/SocketBoard.cs unlocks the middle four sockets at level 1
and a further pair per level. PlayServer.PlayArrange and RunPhase.StashCells
check final stash occupancy (10), including every item taken off the board.
"""
import re
from collections import Counter
from functools import lru_cache
from itertools import chain, combinations, islice, zip_longest
from random import Random

import client_text
import formation


_WIDTH = {"Small": 1, "Medium": 2, "Large": 3}
_STASH = 10


def _width(card):
    # Coach exports card.Size, already adjusted for Tiny. If only a template
    # size is available, shrink it once, never shrink an observed size twice.
    seen = _WIDTH.get(card.get("size"))
    tiny = (card.get("attributes") or {}).get("Tiny", 0)
    if seen is not None and not tiny:
        return seen
    base = _WIDTH.get(client_text.record(card).get("Size"))
    if not base:
        return seen
    if tiny:
        base = max(1, base - 1)
    return min(seen, base) if seen is not None else base


def _slot(card):
    m = re.fullmatch(r"Socket_([0-9])", str(card.get("socket")))
    return int(m[1]) if m else None


def _bounds(attrs, occupied, warnings):
    # Some Alpha snapshots also include a bit mask (120 = sockets 3..6).
    mask = attrs.get("UnlockedSlots")
    if type(mask) is int and 0 < mask < 1024:
        slots = [i for i in range(10) if mask & (1 << i)]
        if len(slots) == slots[-1] - slots[0] + 1:
            return slots[0], slots[-1]
    level = attrs.get("Level")
    if type(level) is int and level >= 1:
        return max(0, 4 - level), min(9, 5 + level)
    warnings.append("等级未知，仅使用能从原站位和初始棋盘确认的格子")
    # Board unlocks are symmetric. Each observed slot proves its mirror too.
    low = min([3] + [min(i, 9 - i) for i in occupied])
    return low, 9 - low


def space_available(state):
    """Use the layout generator's size and unlock rules. Never price in unknown space."""
    selected = set(state["state"].get("selection") or [])
    occupied, stash = set(), 0
    hand_known = stash_known = True
    for card in state["cards"]:
        if (card.get("owner") != "player" or card.get("type") != "Item"
                or card.get("id") in selected):
            continue
        width = _width(card)
        if card.get("section") == "Stash":
            stash_known &= bool(width)
            stash += width or 0
        elif card.get("section") == "Hand":
            slot = _slot(card)
            if slot is None or not width or slot + width > 10:
                hand_known = False
                continue
            cells = set(range(slot, slot + width))
            if cells & occupied:
                hand_known = False
            occupied.update(cells)
    out = {"stash_free": _STASH - stash} if stash_known and stash <= _STASH else {}
    warnings = []
    low, high = _bounds(state["player"].get("attributes") or {}, occupied, warnings)
    if hand_known and all(low <= i <= high for i in occupied):
        capacity = high - low + 1
        out.update(capacity=capacity, used=len(occupied), free=capacity - len(occupied),
                   estimated=bool(warnings))
    return out


def _take(counts, i):
    return counts[:i] + (counts[i] - 1,) + counts[i+1:]


@lru_cache(maxsize=8192)
def _count(space, counts, fill):
    """Number of ways to occupy exactly fill cells with labeled instances."""
    if fill == 0:
        return 1
    if fill > space or fill > sum(w*n for w, n in enumerate(counts, 1)):
        return 0
    ways = _count(space - 1, counts, fill) if space > fill else 0
    for i, n in enumerate(counts):
        width = i + 1
        if n and width <= fill:
            ways += n * _count(space - width, _take(counts, i), fill - width)
    return ways


def _unrank(rank, groups, start, space, fill):
    """Jump directly to one legal layout. No permutation tree is materialized."""
    pools = [list(group) for group in groups]
    counts = tuple(map(len, pools))
    placed = []
    while fill:
        gaps = _count(space - 1, counts, fill) if space > fill else 0
        if rank < gaps:
            start += 1
            space -= 1
            continue
        rank -= gaps
        for i, n in enumerate(counts):
            width = i + 1
            if n and width <= fill:
                rest = _take(counts, i)
                ways = _count(space - width, rest, fill - width)
                if rank < n * ways:
                    index, rank = divmod(rank, ways)
                    placed.append((pools[i].pop(index), start))
                    start += width
                    space -= width
                    fill -= width
                    counts = rest
                    break
                rank -= n * ways
    return tuple(placed)


def _draw(ids, widths, low, capacity, fills, limit, rng):
    groups = [[key for key in ids if widths[key] == w] for w in (1, 2, 3)]
    counts = tuple(map(len, groups))
    bands = [(fill, _count(capacity, counts, fill)) for fill in fills]
    total = sum(n for _, n in bands)
    ranks = range(total) if total <= limit else rng.sample(range(total), limit)
    for rank in ranks:
        for fill, count in bands:
            if rank < count:
                yield _unrank(rank, groups, low, capacity, fill)
                break
            rank -= count


def _pack(ids, widths, start):
    result = []
    for key in ids:
        result.append((key, start))
        start += widths[key]
    return tuple(result)


def _nearby(hand, widths, start):
    for distance in range(1, len(hand)):
        for i in range(len(hand) - distance):
            order = hand.copy()
            j = i + distance
            order[i], order[j] = order[j], order[i]
            yield _pack(order, widths, start)


def _turnover(hand, stash, widths, low, capacity):
    """Cover every removable board card and every usable reserve, if feasible.

    A separate knapsack for each pass keeps just one subset per occupied width.
    At a fixed width, take as many not-yet-tried reserves and omit as many
    not-yet-benched originals as possible. No beam or combat score locks a card.
    """
    needed_out, needed_in = set(hand), set(stash)
    minimum = max(1, sum(widths.values()) - _STASH)
    while needed_out or needed_in:
        best = {0: (0, ())}
        for key in hand + stash:
            gain = int(key in needed_in) - int(key in needed_out)
            for used, (score, order) in list(best.items()):
                size = used + widths[key]
                if size <= capacity and (size not in best or best[size][0] < score + gain):
                    best[size] = score + gain, order + (key,)
        options = [(size, order) for size, (score, order) in best.items()
                   if size >= minimum and score + len(needed_out) > 0]
        if not options:
            return
        _, order = max(options)
        needed_out.intersection_update(order)
        needed_in.difference_update(order)
        yield _pack(order, widths, low)


def _replacement_seeds(state, hand, stash, widths, low, capacity):
    """Direct swaps, both ends for directional effects, and multi-card benches.

    Keep the relative order of every surviving card, including existing
    weapon/trigger pairs. Rotate removals so the first reserve of a given
    width cannot spend the whole budget testing a single outgoing item.
    """
    if not stash:
        return
    cards = {c["id"]: c for c in state["cards"] if c.get("id") in widths}
    ends = {}
    for key in stash:
        modes = set()
        for entry in formation._entries(cards[key]):
            for target in ((entry.get("Action") or {}).get("Target") or {},
                           (entry.get("Trigger") or {}).get("Subject") or {}):
                if target.get("Origin") == "Self":
                    modes.add(target.get("TargetMode"))
        if modes & {"AllLeftCards", "AllRightCards"}:
            ends[key] = "AllRightCards" in modes

    by_width = {width: [] for width in (1, 2, 3)}
    free = capacity - sum(widths[k] for k in hand)
    for n in range(1, min(3, len(hand)) + 1):
        for group in combinations(hand, n):
            width = sum(widths[k] for k in group)
            if width in by_width:
                by_width[width].append(group)

    def alternatives(key, rotation):
        width = widths[key]
        # First try adding the card without dropping anything if there is room.
        if width <= free:
            yield _pack([key, *hand] if ends.get(key) else [*hand, key], widths, low)
        direct = [g for g in by_width[width] if len(g) == 1]
        multiple = [g for g in by_width[width] if len(g) > 1]
        for groups in (direct, multiple):
            if groups:
                offset = rotation % len(groups)
                groups[:] = groups[offset:] + groups[:offset]
        # Include both a one-for-one and a one-for-many candidate early.
        for batch in zip_longest(direct, multiple):
            for group in batch:
                if not group:
                    continue
                rest = [k for k in hand if k not in group]
                position = hand.index(group[0])
                slots = (position, 0, len(rest))
                if key in ends:
                    slots = (0, len(rest), position) if ends[key] else (len(rest), 0, position)
                for slot in dict.fromkeys(slots):
                    yield _pack(rest[:slot] + [key] + rest[slot:], widths, low)

    counters = Counter()
    streams = []
    for key in sorted(stash, key=lambda k: (k not in ends, -widths[k], k)):
        stream = alternatives(key, counters[widths[key]])
        counters[widths[key]] += 1
        if key in ends:
            # Try both flanks against every equal-width outgoing card plus
            # the first multi-card bench. Others join the round robin below.
            for group in by_width[widths[key]]:
                rest = [k for k in hand if k not in group]
                for left in (ends[key], not ends[key]):
                    yield _pack([key, *rest] if left else [*rest, key], widths, low)
                if len(group) > 1:
                    break
        streams.append(stream)
    for batch in zip_longest(*streams):
        yield from (layout for layout in batch if layout is not None)


def _matches(condition, tags, attrs, output):
    """Conservative target hints. Combat resolves all conditions independently."""
    if not condition:
        return True
    kind = condition.get("$type")
    if condition.get("IsNot"):
        return False
    if kind == "TCardConditionalTag":
        required = set(condition.get("Tags") or ())
        if condition.get("Operator") == "All":
            return required <= tags
        return condition.get("Operator") == "Any" and bool(required & tags)
    if kind in ("TCardConditionalOr", "TCardConditionalAnd"):
        combine = any if kind == "TCardConditionalOr" else all
        return combine(_matches(c, tags, attrs, output) for c in condition.get("Conditions") or ())
    if kind == "TCardConditionalCanCrit":
        return output
    if kind == "TCardConditionalAttribute":
        ref = condition.get("ComparisonValue") or {}
        return (ref.get("$type") == "TFixedValue" and condition.get("ComparisonOperator") == "GreaterThan"
                and attrs.get(condition.get("Attribute"), 0) > ref["Value"])
    return False


def _guided(state, ids, hand, widths, start, low, capacity):
    """Seed promising links, then insert cards around them. Never assign wins here."""
    selected = set((state.get("state") or {}).get("selection") or ())
    owned = {c["id"]: c for c in state["cards"] if c.get("owner") == "player"
             and c.get("id") not in selected and (c.get("id") in widths or c.get("type") == "Skill")}
    targets, weapons, ammo, single = {}, set(), set(), set()
    for key in ids:
        card = owned[key]
        info = client_text.lookup(card)
        tags = set(card.get("tags") if isinstance(card.get("tags"), list) else info.get("tags", ()))
        attrs = {**info.get("attrs", {}), **info.get("enchant_attrs", {}), **(card.get("attributes") or {})}
        if "Weapon" in tags:
            weapons.add(key)
        if attrs.get("AmmoMax", 0) > 0:
            ammo.add(key)
        output = key in weapons or any(attrs.get(k, 0) > 0 for k in
                                       ("DamageAmount", "ShieldApplyAmount", "HealAmount",
                                        "PoisonApplyAmount", "BurnApplyAmount"))
        targets[key] = tags, attrs, output

    edges, reloads = Counter(), {}
    for source, card in sorted(owned.items()):
        for entry in formation._entries(card):
            if any(formation._only_weapon(r) for r in entry.get("Prerequisites") or ()):
                single.add(source)
            if source not in widths:
                continue
            action = entry.get("Action") or {}
            trigger = entry.get("Trigger") or {}
            for rule in (trigger.get("Subject") or {}, action.get("Target") or {}):
                mode = rule.get("TargetMode")
                if (rule.get("$type") != "TTargetCardPositional" or rule.get("Origin") != "Self"
                        or mode not in ("LeftCard", "RightCard", "Neighbor") or rule.get("IncludeOrigin")):
                    continue
                reload = action.get("$type") == "TActionCardReload" and rule is action.get("Target")
                for dest in ids:
                    if dest == source or (reload and dest not in ammo):
                        continue
                    if not _matches(rule.get("Conditions"), *targets[dest]):
                        continue
                    pairs = [(dest, source)] if mode == "LeftCard" else [(source, dest)]
                    if mode == "Neighbor":
                        pairs.append((dest, source))
                    for pair in pairs:
                        edges[pair] += 1
                        if reload:
                            reloads[pair] = source

    # Protect a sole weapon even when another weapon currently occupies a hand
    # slot. Try forced reload pairs and directional bonuses in separate layouts.
    cores = [key for key in ids if key in weapons and single]
    cores.sort(key=lambda k: (k in single, k in hand, sum(n for p, n in edges.items() if k in p)),
               reverse=True)
    seeds = [[(k,) for k in cores], list(reloads),
             [pair for pair, _ in edges.most_common() if pair not in reloads]]
    minimum = max(1, sum(widths.values()) - _STASH)
    reloaders = set(reloads.values())
    for batch in zip_longest(*seeds):
        for seed in batch:
            if not seed:
                continue
            protect = len(seed) == 1
            order = list(seed)
            used = sum(widths[k] for k in seed)
            if used > capacity:
                continue
            pool = [k for k in ids if k not in seed and not (protect and k in weapons)]
            if not ammo.intersection(order + pool):
                pool = [k for k in pool if k not in reloaders]
            while used < capacity:
                best = None
                for key in pool:
                    if used + widths[key] > capacity:
                        continue
                    for i in range(len(order) + 1):
                        left = order[i-1] if i else None
                        right = order[i] if i < len(order) else None
                        if (left, right) == seed:
                            continue  # Never break the link being evaluated.
                        gain = edges[left, key] + edges[key, right] - edges[left, right]
                        priority = (gain, protect and key in single, targets[key][2], key in hand)
                        if best is None or priority > best[0]:
                            best = priority, key, i
                if best is None:
                    break
                _, key, i = best
                order.insert(i, key)
                pool.remove(key)
                used += widths[key]
            if used >= minimum:
                yield _pack(order, widths, min(start, low + capacity - used))


def _exchange(hand, stash, widths, start, low, capacity, incoming_count, rng):
    """Try each incoming group before trying another bench for that group."""
    if len(stash) < incoming_count:
        return
    hand_size = sum(widths[i] for i in hand)
    stash_size = sum(widths[i] for i in stash)
    removals = [[] for _ in range(hand_size + 1)]
    for n in range(len(hand) + 1):
        for group in combinations(hand, n):
            removals[sum(widths[i] for i in group)].append(group)
    incoming = list(combinations(stash, incoming_count))
    rng.shuffle(incoming)

    def swaps(add):
        added = sum(widths[i] for i in add)
        minimum = max(0, hand_size + added - capacity)
        maximum = min(hand_size, _STASH - stash_size + added)
        for size in range(minimum, maximum + 1):
            moves = removals[size]
            if not moves:
                continue
            shift = rng.randrange(len(moves))
            for remove in moves[shift:] + moves[:shift]:
                order = [k for k in hand if k not in remove]
                at = hand.index(remove[0]) if remove else len(order)
                order[at:at] = add
                left = min(start, low + capacity - (hand_size + added - size))
                yield _pack(order, widths, left)

    # Round robin with a bounded number of generators (at most 45 pairs).
    for batch in zip_longest(*(swaps(add) for add in incoming)):
        yield from (layout for layout in batch if layout is not None)


def _bench_one(hand, stash, widths, start, low, capacity, tried):
    """Remove one incumbent at a time without breaking unrelated links."""
    free = capacity - sum(widths[k] for k in hand)
    storage = _STASH - sum(widths[k] for k in stash)
    groups = [(group, sum(widths[k] for k in group))
              for n in (1, 2, 3) for group in combinations(stash, n)]
    used = Counter()
    for i, key in enumerate(hand):
        rest = hand[:i] + hand[i+1:]
        if rest and widths[key] <= storage:
            yield _pack(rest, widths, start)
        # The quick search already emphasizes equal-width direct swaps. Try
        # several smaller items in a large slot, or trade across widths when
        # there is room. Both the board and the final stash must fit.
        survivors = frozenset(rest)
        eligible = [(abs(size - widths[key]), sum(used[k] for k in group), group, size)
                    for group, size in groups
                    if widths[key] - storage <= size <= widths[key] + free
                    and not (size == widths[key] and len(group) == 1)
                    and survivors.union(group) not in tried]
        if eligible:
            _, _, group, size = min(eligible)
            used.update(group)
            left = min(start, low + free + widths[key] - size)
            yield _pack(hand[:i] + list(group) + hand[i+1:], widths, left)


def _deepen(seen, remaining, hand, stash, widths, start, low, capacity, available, limit):
    """Extend the quick shortlist without letting either type of search crowd out the other."""
    rng = Random(572)
    original = frozenset(hand)
    tried = [frozenset(k for k, _ in layout) for layout in seen]
    same = tried.count(original)
    target = limit // 4
    filled = sum(widths[k] for k in hand)

    def rearrangements():
        # Translate existing gaps too, so adjacent effects can be left disabled.
        baseline = next(iter(seen))
        last, end = baseline[-1]
        span = end + widths[last] - start
        if span > filled:
            for left in range(low, low + capacity - span + 1):
                yield tuple((k, pos + left - start) for k, pos in baseline)
        yield _pack(reversed(hand), widths, start)
        for i in range(1, len(hand)):
            yield _pack(hand[i:] + hand[:i], widths, start)
        yield from _draw(hand, widths, low, capacity, [filled], target, rng)

    if hand:
        # A lone item or intact chain may benefit from a different socket.
        for left in range(low, low + capacity - filled + 1):
            layout = _pack(hand, widths, left)
            if layout not in seen:
                seen[layout] = None
                same += 1
        for layout in rearrangements():
            if same >= target:
                break
            if layout not in seen:
                seen[layout] = None
                same += 1

    benches = _bench_one(hand, stash, widths, start, low, capacity, set(tried))
    fallback = _draw(hand + stash, widths, low, capacity, available, limit, rng)
    spare = {}
    for layout in chain(benches, remaining, fallback):
        if not layout or layout in seen:
            continue
        if stash and len(layout) == len(hand) and all(k in original for k, _ in layout):
            spare[layout] = None
            continue
        seen[layout] = None
        if len(seen) == limit:
            return
    # A small warehouse may not offer enough distinct swaps to use the budget.
    seen.update(dict.fromkeys(islice(spare, limit - len(seen))))


def generate(state, limit=64):
    """Return board placements as [instance_id, absolute_left_socket] pairs.

    The baseline comes first, including an empty original board. Alternatives
    use at least one card. Unfielded items stay in the stash. Large searches
    mix pairs from live client targeting rules, targeted exchanges, full boards,
    local moves and a uniform sample of all legal layouts. A fixed seed makes
    identical snapshots reproducible.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError("候选上限必须是正整数")
    selected = set((state.get("state") or {}).get("selection") or [])
    attrs = (state.get("player") or {}).get("attributes") or {}
    warnings, original, stash, widths, occupied = [], [], [], {}, set()
    result = dict(layouts=[], capacity=0, exhaustive=False, warnings=warnings, total=None)
    for card in state.get("cards") or []:
        key = card.get("id")
        if (card.get("owner") != "player" or card.get("type") != "Item"
                or card.get("section") not in ("Hand", "Stash") or key in selected):
            continue
        width = _width(card)
        if not isinstance(key, str) or not key or key in widths or not width:
            warnings.append("物品实例编号或尺寸不明确，暂不推算站位")
            return result
        widths[key] = width
        if card["section"] == "Stash":
            stash.append(key)
            continue
        slot = _slot(card)
        if slot is None or slot + width > 10 or occupied.intersection(range(slot, slot + width)):
            warnings.append("场上位置缺失、重叠或越界，暂不推算站位")
            return result
        occupied.update(range(slot, slot + width))
        original.append((key, slot))
    low, high = _bounds(attrs, occupied, warnings)
    capacity = high - low + 1
    result.update(capacity=capacity, low=low, high=high)
    if not occupied.issubset(range(low, high + 1)) or sum(widths[k] for k in stash) > _STASH:
        warnings.append("原站位与已知棋盘或仓库容量冲突，暂不推算站位")
        return result
    original.sort(key=lambda pair: pair[1])
    hand = [key for key, slot in original]
    start = original[0][1] if hand else low
    ids = hand + sorted(stash)
    fills = range(max(1, sum(widths.values()) - _STASH), capacity + 1)
    counts = tuple(list(widths.values()).count(w) for w in (1, 2, 3))
    available = [fill for fill in fills if _count(capacity, counts, fill)]
    total = sum(_count(capacity, counts, fill) for fill in available) + int(not hand)
    result["total"] = total
    seen = {tuple(original): None}
    if limit > 1 and total > 1:
        # Sampling a different number of ranks changes the random sequence.
        # Keep the exact quick prefix, then use a separate deep-search budget.
        deep = total > limit >= 64
        sample = 24 if deep else limit
        rng = Random(838)
        all_layouts = _draw(ids, widths, low, capacity, available, sample, rng)
        streams = [all_layouts]
        if total > limit:
            # Keep early positions for a sole-weapon seed, a reload seed and
            # a pure rearrangement. Cover each replaceable card before the
            # remaining random and guided candidates compete for the budget.
            guided = _guided(state, ids, hand, widths, start, low, capacity)
            nearby = _nearby(hand, widths, start)
            stash.sort()
            replacements = _replacement_seeds(state, hand, stash, widths, low, capacity)
            early = chain(islice(guided, 2), islice(nearby, 1),
                          _turnover(hand, stash, widths, low, capacity),
                          islice(replacements, 10))
            for layout in early:
                seen[layout] = None
                if len(seen) == limit:
                    break
            streams = [
                guided, guided,
                nearby, replacements, replacements,
                _exchange(hand, stash, widths, start, low, capacity, 1, rng),
                _exchange(hand, stash, widths, start, low, capacity, 2, rng),
                _draw(ids, widths, low, capacity, [available[-1]], sample, rng),
                _draw(hand, widths, low, capacity, [len(occupied)], sample, rng),
                all_layouts,
            ]
            if len(seen) == limit:
                streams = []
        remaining = chain.from_iterable(zip_longest(*streams))
        for layout in remaining:
            if layout is not None:
                seen[layout] = None
            if len(seen) >= sample:
                break
        if deep:
            _deepen(seen, remaining, hand, stash, widths, start, low, capacity, available, limit)
    result["layouts"] = [[list(pair) for pair in layout] for layout in seen]
    result["exhaustive"] = len(seen) == total and not warnings
    return result
