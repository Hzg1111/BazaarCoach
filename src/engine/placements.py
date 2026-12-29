"""Generate distinct, legal board candidates from a read-only Coach snapshot.

AlphaBazaar RunSim/SocketBoard.cs unlocks the middle four sockets at level 1
and a further pair per level. PlayServer.PlayArrange and RunPhase.StashCells
check final stash occupancy (10), including every item taken off the board.
"""
from collections import Counter, namedtuple
from functools import lru_cache
from itertools import chain, combinations, islice, zip_longest
from random import Random

import client_text
import count_search
import formation
import placement_effects
import roster_dp
import tempo_search
from board_rules import Inventory, _STASH, _width, _slot, space_available

_TIERS = ("Bronze", "Silver", "Gold", "Diamond", "Legendary")
_Links = namedtuple("_Links", "targets weapons ammo single edges reloads flanks bonus filtered split attack broad counts")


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


def _nearby(hand, widths, start, original=None):
    """Exchange each pair once. Alternate the flanks and adjacent cards.

    Keep gaps between positions when swapping a pair on a partially filled
    board. A swap of equal-width items must not move a third item.
    """
    gaps = []
    if original:
        packed = _pack(hand, widths, start)
        if packed != tuple(original):
            gaps = [slot - pos for (_, slot), (_, pos) in zip(original, packed)]
    n = len(hand)
    for step in range(n - 1):
        distance = step // 2 + 1 if step % 2 else n - 1 - step // 2
        for i in range(len(hand) - distance):
            order = hand.copy()
            j = i + distance
            order[i], order[j] = order[j], order[i]
            layout = _pack(order, widths, start)
            if gaps:
                layout = tuple((key, pos + gap) for (key, pos), gap in zip(layout, gaps))
            yield layout


def _round_robin(streams):
    """Pull one layout at a time. A quick-pass cutoff cannot skip a pending swap."""
    while streams:
        active = []
        for stream in streams:
            layout = next(stream, None)
            if layout is not None:
                active.append(stream)
                yield layout
        streams = active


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


def _direct_swaps(original, stash, widths):
    """Try each equal-size substitution without packing gaps or moving survivors."""
    outgoing = {w: [k for k, _ in original if widths[k] == w] for w in (1, 2, 3)}
    # Cycle both the incoming and outgoing card when the full product exceeds
    # the shortlist. In particular, don't spend the budget on one reserve.
    offsets = Counter()
    pairs = []
    for key in stash:
        w = widths[key]
        if outgoing[w]:
            pairs.append((key, outgoing[w], offsets[w]))
            offsets[w] += 1
    for step in range(max(map(len, outgoing.values()))):
        for key, options, offset in pairs:
            if step < len(options):
                off = options[(step + offset) % len(options)]
                yield tuple((key if k == off else k, slot) for k, slot in original)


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


def _matches(condition, tags, attrs, output, hidden=()):
    """Conservative target hints. Combat resolves all conditions independently."""
    if not condition:
        return True
    kind = condition.get("$type")
    if condition.get("IsNot"):
        return False
    if kind in ("TCardConditionalTag", "TCardConditionalHiddenTag"):
        if kind == "TCardConditionalHiddenTag":
            tags = hidden
        required = set(condition.get("Tags") or ())
        if condition.get("Operator") == "All":
            return required <= tags
        return condition.get("Operator") == "Any" and bool(required & tags)
    if kind in ("TCardConditionalOr", "TCardConditionalAnd"):
        combine = any if kind == "TCardConditionalOr" else all
        return combine(_matches(c, tags, attrs, output, hidden) for c in condition.get("Conditions") or ())
    if kind == "TCardConditionalCanCrit":
        return output
    if kind == "TCardConditionalAttribute":
        ref = condition.get("ComparisonValue") or {}
        return (ref.get("$type") == "TFixedValue" and condition.get("ComparisonOperator") == "GreaterThan"
                and attrs.get(condition.get("Attribute"), 0) > ref["Value"])
    return False


def _position_rules(entry):
    """A self buff may depend on the card next to it, not the action target."""
    yield "target", (entry.get("Action") or {}).get("Target") or {}
    yield "trigger", (entry.get("Trigger") or {}).get("Subject") or {}
    for req in entry.get("Prerequisites") or ():
        if (req.get("$type") == "TPrerequisiteCardCount" and
                (req.get("Comparison"), req.get("Amount")) in
                (("Equal", 1), ("GreaterThan", 0), ("GreaterThanOrEqual", 1))):
            yield "required", req.get("Subject") or {}


def _links(state, ids, hand, widths=None):
    """Read active tiers, enchants and skill effects once for the candidate search."""
    selected = set((state.get("state") or {}).get("selection") or ())
    owned = {c["id"]: c for c in state["cards"] if c.get("owner") == "player"
             and c.get("id") not in selected and (c.get("id") in ids or c.get("type") == "Skill")}
    entries = [(source, entry) for source, card in sorted(owned.items())
               for entry in formation._entries(card)
               if entry.get("WorksIn") != "OutOfCombatOnly" and entry.get("ActiveIn") != "StashOnly"
               and (entry.get("Trigger") or {}).get("$type") not in placement_effects._OUTSIDE]
    # An unconditional skill can grant a tag to whichever item is now first
    # or last. The live tag on the former recipient must not follow that item.
    grants = [set(), set()]
    ends = ("LeftMostCard", "RightMostCard")
    for source, entry in entries:
        action = entry.get("Action") or {}
        rule = action.get("Target") or {}
        if (source not in ids and not entry.get("Prerequisites")
                and action.get("$type") == "TAuraActionCardAddTagsList"
                and rule.get("$type") == "TTargetCardXMost" and rule.get("TargetSection") == "SelfHand"
                and not rule.get("Conditions") and rule.get("TargetMode") in ends):
            grants[ends.index(rule["TargetMode"])].update(action.get("Tags") or ())

    targets, weapons, ammo, single, attack = {}, set(), set(), set(), set()
    intrinsic = {}
    for key in ids:
        card = owned[key]
        data = client_text.record(card)
        extra = (data.get("Enchantments") or {}).get(card.get("enchant")) or {}
        native = set(data.get("Tags") or ()) | set(extra.get("Tags") or ())
        intrinsic[key] = native
        tags = native | set(card.get("tags") or ())
        if hand and data:
            for side, end in enumerate((hand[0], hand[-1])):
                if end == key:
                    tags -= grants[side] - native
        hidden = set(data.get("HiddenTags") or ()) | set(extra.get("HiddenTags") or ())
        attrs, _ = client_text._tier_data(data, card.get("tier"), [])
        attrs.update(extra.get("Attributes") or {})
        attrs.update(card.get("attributes") or {})
        if "Weapon" in tags:
            weapons.add(key)
        if attrs.get("AmmoMax", 0) > 0:
            ammo.add(key)
        if key in weapons or any(attrs.get(k, 0) > 0 for k in ("DamageAmount", "PoisonApplyAmount", "BurnApplyAmount")):
            attack.add(key)
        output = key in attack or any(attrs.get(k, 0) > 0 for k in ("ShieldApplyAmount", "HealAmount"))
        targets[key] = tags, attrs, output, hidden

    impact = max((attrs.get("DamageAmount", 0) for _, attrs, _, _ in targets.values()), default=0)
    edges, reloads = Counter(), {}
    flanks, bonus = [Counter(), Counter()], [Counter(), Counter()]
    filtered, broad, split = [], [], Counter()
    for source, entry in entries:
        if any(formation._only_weapon(r) for r in entry.get("Prerequisites") or ()):
            single.add(source)
        action = entry.get("Action") or {}
        for role, rule in _position_rules(entry):
            mode = rule.get("TargetMode")
            if rule.get("TargetSection") == "SelfNeighbors":
                mode = "Neighbor"
            elif rule.get("$type") == "TTargetCardXMost" and rule.get("TargetSection") == "SelfHand":
                if mode not in ends:
                    continue
            elif (rule.get("$type") != "TTargetCardPositional" or rule.get("Origin") != "Self"
                  or mode not in ("LeftCard", "RightCard", "Neighbor", "AllLeftCards", "AllRightCards")):
                continue
            if source not in targets and mode not in ends:
                continue
            reload = role == "target" and action.get("$type") == "TActionCardReload"
            random_haste = (rule.get("$type") == "TTargetCardRandom" and mode == "Neighbor"
                            and action.get("$type") == "TActionCardHaste"
                            and targets[source][1].get("HasteTargets") == 1)
            eligible = {}
            for dest in ids:
                if dest == source or (reload and dest not in ammo):
                    continue
                tags, attrs, output, hidden = targets[dest]
                if (role == "target" and action.get("AttributeType") in
                        ("PercentCooldownReduction", "FlatCooldownReduction") and not attrs.get("CooldownMax")):
                    continue
                condition = rule.get("Conditions")
                match = _matches(condition, tags, attrs, output, hidden)
                # Include a proposal supporting the biggest direct hit. This
                # is only a seed; multicast and status builds still compete.
                heavy = impact > 0 and attrs.get("DamageAmount") == impact
                weight = 3 if role == "required" else 1 + (dest in attack) + heavy
                if mode in ends:
                    if match and action.get("$type") != "TAuraActionCardAddTagsList":
                        if condition or source in targets:
                            eligible[dest] = weight
                        else:
                            flanks[ends.index(mode)][dest] += weight
                    continue
                if mode in ("AllLeftCards", "AllRightCards"):
                    if match and dest in hand:
                        flanks[int(mode == "AllLeftCards")][source] += 1
                    continue
                if random_haste and match and dest in hand:
                    eligible[dest] = weight
                for side in (0, 1):
                    if mode == ("RightCard", "LeftCard")[side]:
                        continue
                    pair = (dest, source) if side == 0 else (source, dest)
                    if match:
                        edges[pair] += weight
                        if reload:
                            reloads[pair] = source
                    elif grants[side] and _matches(condition, tags | grants[side], attrs, output, hidden):
                        bonus[side][pair] += weight
            # Leftmost weapon means the first qualifying item, not socket 0.
            if random_haste:
                # One random target split between two eligible neighbors is
                # not two independent haste effects. Credit their mean.
                for a, b in combinations(eligible, 2):
                    split[a, source, b] += (eligible[a] + eligible[b]) / 2
                    split[b, source, a] += (eligible[a] + eligible[b]) / 2
            elif len(eligible) > 1:
                side = ends.index(mode)
                broad.append((source, side, eligible))
                current = {k: v for k, v in eligible.items() if k in hand}
                if len(current) > 1 and (source in hand or source not in targets):
                    filtered.append((side, current))
    counts = count_search.requirements(entries, owned, targets, widths, intrinsic) if widths else ()
    return _Links(targets, weapons, ammo, single, edges, reloads, flanks, bonus, filtered, split,
                  frozenset(attack), broad, counts)


def output_ids(state):
    """Weapon and direct damage/burn/poison instances, including reserve items."""
    selected = set((state.get("state") or {}).get("selection") or ())
    cards = [c for c in state.get("cards") or () if c.get("owner") == "player"
             and c.get("type") == "Item" and c.get("section") in ("Hand", "Stash")
             and c.get("id") not in selected]
    hand = sorted((c for c in cards if c["section"] == "Hand"), key=lambda c: _slot(c) or 0)
    return _links(state, [c["id"] for c in cards], [c["id"] for c in hand]).attack


def formation_group(layout, outputs):
    """Use the same member and output-core definitions during search and refinement."""
    members = frozenset(key for key, _ in layout)
    return members, members.intersection(outputs)


def _linked_orders(hand, widths, start, links):
    """Bounded path search for two-sided links and competing end effects.

    The score orders proposals only. Keep different neighbors and different
    recipients of directional skills rather than many copies of one chain.
    """
    edges, flanks, bonus = links.edges, links.flanks, links.bonus
    if len(hand) < 2 or not (edges or any(flanks) or any(bonus) or links.filtered):
        return
    paths = [(flanks[0][k], (k,)) for k in hand]
    for step in range(1, len(hand)):
        last = step == len(hand)-1
        choices = []
        for score, path in paths:
            for k in hand:
                if k in path:
                    continue
                pair = path[-1], k
                value = score + edges[pair]
                if step == 1:
                    value += bonus[0][pair]
                elif links.split:
                    value -= links.split[path[-2], path[-1], k]
                if last:
                    value += flanks[1][k] + bonus[1][pair]
                choices.append((value, path + (k,)))
        choices.sort(key=lambda p: -p[0])
        paths = choices[:64]
    ranked = []
    for score, order in paths:
        effects = set()
        for a, b in zip(order, order[1:]):
            if edges[a,b]:
                effects.add((a, b) if edges[a,b] != edges[b,a] else frozenset((a,b)))
        for side, pair in enumerate((order[:2], order[-2:])):
            if bonus[side][pair]:
                effects.add(pair)
            if flanks[side][pair[side]]:
                effects.add((side, pair[side]))
        for i, (side, eligible) in enumerate(links.filtered):
            candidates = reversed(order) if side else order
            key = next(k for k in candidates if k in eligible)
            score += eligible[key]
            effects.add((i + 2, key))
        ranked.append((score, order, frozenset(effects)))
    previous, covered, reserve = set(), set(), []
    for score, order, effects in sorted(ranked, key=lambda r: -r[0]):
        if score <= 0:
            break
        if effects in previous:
            continue
        previous.add(effects)
        if effects - covered:
            covered.update(effects)
            yield _pack(order, widths, start)
        else:
            reserve.append(order)
    for order in reserve:
        yield _pack(order, widths, start)


def _guided(links, ids, hand, widths, start, low, capacity):
    """Seed promising links, then insert cards around them. Never assign wins here."""
    targets, weapons, ammo = links.targets, links.weapons, links.ammo
    single, edges, reloads = links.single, links.edges, links.reloads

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


def _subsets(items, widths):
    """At most 2**10 subsets per side, never the full hand/stash product."""
    groups = [[] for _ in range(_STASH + 1)]
    for n in range(len(items) + 1):
        for group in combinations(items, n):
            groups[sum(widths[k] for k in group)].append(group)
    return groups


def _rosters(keep, incoming, fill, known, links, rng):
    """Take one representative per roster, rotating across output cores first."""
    bands = [(keep[fill - w], incoming[w]) for w in range(1, fill + 1)
             if keep[fill - w] and incoming[w]]
    total = sum(len(left) * len(right) for left, right in bands)
    # A full 10+10 inventory can make 184,756 full rosters. Sample ranks
    # directly with a fixed budget so each depth sees exactly the same stream.
    ranks = rng.sample(range(total), min(total, 1024))
    usage = Counter(members & links.attack for members in known)
    by_core = {}
    for rank in ranks:
        for left, right in bands:
            count = len(left) * len(right)
            if rank < count:
                i, j = divmod(rank, len(right))
                order = left[i] + right[j]
                members = frozenset(order)
                core = members & links.attack
                if members not in known and (core or not links.attack):
                    by_core.setdefault(core, []).append((len(right[j]), order))
                break
            rank -= count
    # Preserve diversity even within a core: start with a small trade, then
    # let other output combinations have their turn before another support swap.
    queue = []
    for core, options in by_core.items():
        options.sort(key=lambda pair: pair[0])
        for i, (changes, order) in enumerate(options):
            queue.append((usage[core] + i, changes, order))
    queue.sort(key=lambda row: row[:2])
    for _, _, order in queue:
        yield order


def _connect(order, links, original, uses, alternate=False):
    """Join directed pairs into disjoint chains, reserving first/last skill targets.

    No permutation tree. Each card can have one predecessor and one successor.
    Subsequent rosters rotate eligible endpoints and equally good neighbors.
    """
    members = set(order)
    ends = [Counter(), Counter()]
    for side in (0, 1):
        for k in order:
            if links.flanks[side][k]:
                ends[side][k] += links.flanks[side][k]
        for pair, weight in links.bonus[side].items():
            if pair[0] in members and pair[1] in members:
                ends[side][pair[side]] += weight
    for source, side, eligible in links.broad:
        if source not in links.targets or source in members:
            for k in order:
                if k in eligible:
                    ends[side][k] += eligible[k]
    pins = []
    for side, options in enumerate(ends):
        chosen = max((k for k in options if k not in pins),
                     key=lambda k: (-uses[side, k], k not in original, options[k]), default=None)
        pins.append(chosen)

    chains = {k: (k,) for k in order}
    possible = dict.fromkeys(chain(links.edges, *links.bonus)) if any(links.bonus) else links.edges
    pairs = [(a, b) for a, b in possible if a in members and b in members
             and a != pins[1] and b != pins[0]]

    def score(pair):
        a, b = pair
        value = links.edges[pair]
        if a == pins[0]:
            value += links.bonus[0][pair]
        if b == pins[1]:
            value += links.bonus[1][pair]
        return (-uses[pair], value) if alternate else (value, -uses[pair])

    for a, b in sorted(pairs, key=score, reverse=True):
        left, right = chains[a], chains[b]
        if left is right or left[-1] != a or right[0] != b:
            continue
        if not links.edges[a,b] and not (a == pins[0] or b == pins[1]):
            continue
        if left[0] == pins[0] and right[-1] == pins[1] and len(left) + len(right) < len(order):
            continue
        joined = left + right
        for k in joined:
            chains[k] = joined
    groups = [chains[k] for k in order if chains[k][0] == k]
    groups.sort(key=lambda group: (group[0] != pins[0], group[-1] == pins[1]))
    return tuple(chain.from_iterable(groups))


def _link_signature(layout, widths, links):
    """For extra trials of a roster require a change in useful recipients."""
    order = tuple(k for k, _ in layout)
    effects = set()
    for i, ((a, pos), (b, other)) in enumerate(zip(layout, layout[1:])):
        if pos + widths[a] != other:
            continue
        if links.edges[a,b]:
            effects.add((a, b) if links.edges[a,b] != links.edges[b,a] else frozenset((a, b)))
        if (i == 0 and links.bonus[0][a,b]) or (i == len(order)-2 and links.bonus[1][a,b]):
            effects.add((a, b))
    for side, k in enumerate((order[0], order[-1])):
        if links.flanks[side][k]:
            effects.add((side, k))
    for i, (source, side, eligible) in enumerate(links.broad):
        if source not in links.targets or source in order:
            scan = reversed(order) if side else order
            effects.add((i + 2, next((k for k in scan if k in eligible), None)))
    return frozenset(effects)


def _deepen(seen, add, linked, nearby, direct, links, hand, stash, widths,
            start, low, capacity, available, limit, bundles):
    """Extend the fixed quick prefix with new rosters and distinct trigger targets."""
    rng = Random(572)
    original = frozenset(hand)
    known, uses, signatures = Counter(), Counter(), set()
    positional = links.edges or links.broad or any(links.flanks) or any(links.bonus)

    def offer(layout, baseline=False, simple=False):
        order = tuple(k for k, _ in layout)
        members = frozenset(order)
        if positional:
            signature = members, _link_signature(layout, widths, links)
            # A pair exchange can change same-tick order, a socket effect,
            # or the enemy's targets even when our own links look identical.
            # Let the full effect key in add() decide these bounded trials.
            if not baseline and not simple and signature in signatures:
                return
            signatures.add(signature)
        if not baseline and not add(layout):
            return
        known[members] += 1
        uses[0, order[0]] += 1
        uses[1, order[-1]] += 1
        uses.update(zip(order, order[1:]))
        return True

    for layout in seen:
        if layout:
            offer(layout, baseline=True)

    def reshuffles():
        if not hand:
            return
        filled = sum(widths[k] for k in hand)
        for left in range(low, low + capacity - filled + 1):
            yield _pack(hand, widths, left)
        yield from linked
        yield _pack(reversed(hand), widths, start)
        yield from _draw(hand, widths, low, capacity, [filled], 128, Random(361))

    moves = reshuffles()

    def rearrange(target):
        while known[original] < target and len(seen) < limit:
            layout = next(moves, None)
            if layout is None:
                return
            offer(layout)

    def propose(order, alternate=False):
        used = sum(widths[k] for k in order)
        order = _connect(order, links, original, uses, alternate)
        offer(_pack(order, widths, min(start, low + capacity - used)))

    def advance(stream):
        for layout in stream:
            if offer(layout, simple=True):
                return True
        return False

    # Resume the quick pass instead of discarding the remaining swaps.
    # Interleave them with new output cores so neither an inventory of
    # ten reserves nor a long sequence of linked orders crowds out the rest.
    if not stash or len(seen) >= limit:
        for layout in nearby:
            if len(seen) >= limit:
                return
            offer(layout, simple=True)
        rearrange(24)
        return
    keep, incoming = _subsets(hand, widths), _subsets(stash, widths)
    full = available[-1]
    # Allow one free socket only after full rosters are exhausted. Every
    # proposal adds a reserve. Do not fill a larger budget by benching cards.
    for fill in (full, full - 1):
        if fill not in available:
            continue
        orders = _rosters(keep, incoming, fill, known, links, rng)
        if fill != full:
            orders = islice(orders, min(64, 8 + len(known) // 4))
        for index, order in enumerate(orders):
            advance(direct)
            if len(seen) >= limit:
                return
            # Keep at least seven in ten placements on different rosters
            # while the pool is large enough. Once it runs out, finish all
            # pending single exchanges before repeating a reserve roster.
            if len(seen) - len(known) < (len(seen) + 1) * 3 // 10:
                if not advance(nearby):
                    rearrange(min(24, 8 + len(seen) // 12))
            if len(seen) >= limit:
                return
            if frozenset(order) in known:
                continue
            # Use one of every three general roster slots for a high-value
            # bundle. Keep the separate move and exact substitution streams.
            if fill == full and len(seen) >= 64 and index % 3 == 0:
                if any(offer(bundle) for bundle in bundles
                       if sum(widths[k] for k, _ in bundle) == full
                       and frozenset(dict(bundle)) not in known):
                    if len(seen) >= limit:
                        return
                    continue
            propose(order)
            if len(seen) >= limit:
                return

    # Small pools can exhaust their new rosters before all moves were tried.
    for layout in chain(nearby, direct):
        if len(seen) >= limit:
            return
        offer(layout, simple=True)

    # Revisit a full roster only for a distinct link or first/last recipient.
    # Limit repeat visits even when random rolls make two trials look different.
    if positional:
        for layout in tuple(seen):
            members, _ = formation_group(layout, links.attack)
            if members == original or known[members] > 1 or sum(widths[k] for k in members) != full:
                continue
            propose(tuple(k for k, _ in layout), alternate=True)
            if len(seen) >= limit:
                return
    rearrange(24)


def copy_signature(card):
    """Group interchangeable copies, never just the printed card name."""
    attrs = card.get("attributes") or {}
    return (card.get("template") or card["id"], card.get("tier") or "",
            card.get("enchant") or "", card.get("size") or "",
            tuple(sorted(card.get("tags") or ())),
            tuple(sorted((k, v) for k, v in attrs.items() if type(v) is int)))


def _copies(state, widths):
    """Order the available copies before the search spends a candidate slot."""
    groups = {}
    items = {c["id"]: c for c in state["cards"] if c.get("id") in widths}
    for key, c in items.items():
        if c.get("template"):
            groups.setdefault((c["template"], widths[key]), []).append(key)

    def priority(key):
        card = items[key]
        a = card.get("attributes") or {}
        tier = card.get("tier")
        return (_TIERS.index(tier) if tier in _TIERS else -1,
                bool(card.get("enchant") not in (None, "", "None")),
                -(a.get("CooldownMax") or 0), a.get("DamageAmount") or 0,
                a.get("CritChance") or 0)

    variants = {}
    for keys in groups.values():
        if len(keys) < 2:
            continue
        ordered = sorted(keys, key=priority, reverse=True)
        signatures = {k: copy_signature(items[k]) for k in ordered}
        for k in ordered:
            alternatives = tuple(i for i in ordered if signatures[i] != signatures[k])
            if alternatives:
                variants[k] = (alternatives, priority(alternatives[0]) > priority(k))
    return variants


def _substitutions(layout, variants):
    """Same sockets, one substitution at a time. Never use an instance twice."""
    present = {k for k, _ in layout}
    for index, (k, slot) in enumerate(layout):
        if k not in variants:
            continue
        options, preferred = variants[k]
        for other in options:
            if other not in present:
                yield layout[:index] + ((other, slot),) + layout[index+1:], preferred and other == options[0]


def _comparable_variants(state, variants):
    """Only spend spare probes on known differences between owned copies."""
    cards = {c["id"]: c for c in state["cards"] if c.get("id") in variants}

    def differs(a, b):
        if a.get("tier") != b.get("tier") or set(a.get("tags") or ()) != set(b.get("tags") or ()):
            return True
        if (a.get("enchant") or "None") != (b.get("enchant") or "None"):
            return True
        left, right = a.get("attributes") or {}, b.get("attributes") or {}
        # Stored copies can omit fields. Neither a missing observation nor
        # the price originally paid proves a combat difference.
        return any(left[k] != right[k] for k in left.keys() & right.keys()
                   if k not in ("BuyPrice", "Cooldown") and type(left[k]) is int and type(right[k]) is int)

    comparable = {}
    for k, (options, _) in variants.items():
        choices = tuple(other for other in options if differs(cards[k], cards[other]))
        if choices:
            comparable[k] = (choices, False)
    return comparable


def _restore_pairs(original, chosen, variants, key_for, limit):
    """An extra roster can displace one or both sides of a same-slot trial.

    Append only candidates already legal in the source pool, without moving
    earlier probes or assigning any extra reserved confirmation slots.
    """
    if not variants or len(chosen) >= limit:
        return
    occupied = {key_for(board) for board in chosen}
    prior = {key_for(board): board for board in original}
    pairs = []
    for key, board in prior.items():
        if key in occupied:
            continue
        for other, _ in _substitutions(board, variants):
            peer = key_for(other)
            if peer in occupied:
                chosen[board] = None
                occupied.add(key)
                if len(chosen) >= limit:
                    return
                break
            if peer in prior and peer != key:
                pairs.append((key, peer))

    # When both were displaced, admit them as a unit or leave both out.
    for pair in pairs:
        missing = [key for key in pair if key not in occupied]
        if len(chosen) + len(missing) > limit:
            break
        for key in missing:
            chosen[prior[key]] = None
            occupied.add(key)


def generate(state, limit=64, *, enemies=(), retry=None, probe_leaders=None, plan=None):
    """Return board placements as [instance_id, absolute_left_socket] pairs.

    The baseline comes first, including an empty original board. Alternatives
    use at least one card. Unfielded items stay in the stash. Large searches
    mix pairs from live client targeting rules, targeted exchanges, full boards,
    local moves and a uniform sample of all legal layouts. A fixed seed makes
    identical snapshots reproducible.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError("候选上限必须是正整数")
    result = dict(layouts=[], capacity=0, exhaustive=False, warnings=[], total=None)
    try:
        inv = Inventory(state)
    except ValueError as exc:
        result["warnings"].append(str(exc))
        return result
    warnings, original, stash, widths = inv.warnings, inv.original, inv.stash, inv.widths
    low, high, capacity = inv.low, inv.high, inv.capacity
    result.update(capacity=capacity, low=low, high=high, warnings=warnings)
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
        key_for = placement_effects.make_key(state, widths, enemies)
        effects = {key_for(tuple(original))}
        variants = _copies(state, widths)
        sample = 24

        def add(layout):
            if not layout or len(seen) >= limit or layout in seen or not inv.legal(layout):
                return False
            key = key_for(layout)
            if key in effects:
                return False
            effects.add(key)
            seen[layout] = None
            return True

        if retry:
            # Keep a legal challenger from the current report. The remainder
            # mixes new owned rosters and the usual link-aware candidates.
            previous = tuple(map(tuple, retry["board"]))
            if all(k in widths for k, _ in previous):
                add(previous)
        # Keep one deterministic stream across depths, even when a larger
        # tier can exhaust all legal layouts.
        rng = Random(retry["seed"] if retry else 838)
        all_layouts = _draw(ids, widths, low, capacity, available, sample, rng)
        stash.sort()
        direct = _direct_swaps(original, stash, widths)
        remaining = chain(direct, all_layouts)
        if total > sample:
            # Keep early positions for a sole-weapon seed, a reload seed and
            # a pure rearrangement. Cover each replaceable card before the
            # remaining random and guided candidates compete for the budget.
            links = _links(state, ids, hand, widths)
            bundles = roster_dp.propose(state, original, widths, low, capacity, links)
            first_bundles = islice(bundles, 3)
            result["outputs"] = sorted(links.attack)
            unlocks = count_search.seeds(links.counts, original, _direct_swaps(original, stash, widths),
                                         stash, widths, links.attack, low, capacity, fills.start, _pack)
            guided = _guided(links, ids, hand, widths, start, low, capacity)
            linked = _linked_orders(hand, widths, start, links)
            nearby = _nearby(hand, widths, start, original)
            replacements = _replacement_seeds(state, hand, stash, widths, low, capacity)
            turnover = _turnover(hand, stash, widths, low, capacity)
            moves = islice((x for x in linked if x not in seen), 3)
            # Reserve room for synergies and cross-size exchanges. Keep the
            # exact one-for-one trials ahead of repacked arrangements.
            early = chain(islice(unlocks, 3), islice(direct, sample - 10), islice(guided, 2),
                          islice(nearby, 1), islice(moves, 2), islice(nearby, 1), moves,
                          islice(turnover, 2), direct, first_bundles)
            streams = [
                turnover, linked,
                guided, guided,
                nearby, replacements, replacements,
                _exchange(hand, stash, widths, start, low, capacity, 1, rng),
                _exchange(hand, stash, widths, start, low, capacity, 2, rng),
                _draw(ids, widths, low, capacity, [available[-1]], sample, rng),
                _draw(hand, widths, low, capacity, [inv.hand_used], sample, rng),
                all_layouts,
            ]
            remaining = chain(early, _round_robin(streams))
        if retry:
            # Avoid replaying the same deterministic prefix at every click.
            pool = _draw(ids, widths, low, capacity, available[-2:], 96, rng)
            remaining = _round_robin([remaining, pool, remaining])
        for layout in remaining:
            add(layout)
            if len(seen) >= min(sample, limit):
                break
        if total > sample and limit > sample:
            if retry:
                for layout in _draw(ids, widths, low, capacity, available[-2:], limit, rng):
                    if len(seen) >= sample + (limit - sample) // 3:
                        break
                    add(layout)
            for layout in islice(unlocks, 8):
                add(layout)
            # A full set of same-slot swaps may consume all quick slots.
            # Include joint exchanges in the discovery prefix in that case.
            if len(seen) < limit:
                for layout in first_bundles:
                    add(layout)
            _deepen(seen, add, linked, nearby, direct, links, hand, stash, widths,
                    start, low, capacity, available, limit, bundles)
            if total <= limit:
                # Lower tiers fill any unused suffix with single moves in
                # weave(). Finish that same suffix before exhaustive fill.
                directional, near = tempo_search.sources(state, original)
                for layout in tempo_search.local_moves(original, widths, low, high, directional, near):
                    add(layout)
                for layout in _draw(ids, widths, low, capacity, available, limit, rng):
                    add(layout)
        if variants:
            # Expand each seed before any fight. Keep this out of _deepen's
            # roster counters: a second copy must not suppress a new link.
            indexed = {}
            candidates = {}
            def include(layout):
                if not inv.legal(layout):
                    return None
                key = key_for(layout)
                if key not in indexed and len(candidates) < limit:
                    indexed[key] = len(candidates)
                    candidates[layout] = None
                return indexed.get(key)
            include(tuple(original))
            for layout in seen:
                variants_for_layout = list(_substitutions(layout, variants))
                for other, preferred in variants_for_layout:
                    if preferred:
                        include(other)
                include(layout)
                for other, _ in variants_for_layout:
                    include(other)
                if len(candidates) >= limit:
                    break
            seen = candidates
        if plan is not None and total > sample:
            plan.start(state, inv, links, key_for)
        use_plan = plan is not None and plan.active
        micro_keys = set() if use_plan else None
        seen = tempo_search.weave(state, original, widths, seen, key_for, limit, result,
                                   micro_keys=micro_keys)

        def unused():
            keep, incoming = _subsets(hand, widths), _subsets(stash, widths)
            uses, rng = Counter(), Random(47117)
            old = frozenset(hand)
            for fill in reversed(available[-2:]):
                for seq in _rosters(keep, incoming, fill, {}, links, rng):
                    order = _connect(seq, links, old, uses)
                    uses.update(zip(order, order[1:]))
                    yield _pack(order, widths, min(start, low+capacity-fill))

        initial = 0
        if probe_leaders and stash and total > 512 and tempo_search.has_room(seen):
            # Feed the unchanged base prefix to expansion before *any*
            # roster substitutions. Different starts change all later orders.
            prefix = list(islice(seen, tempo_search.PREFIX))
            starts = probe_leaders(prefix)
            initial = len(prefix)
            seen, changed = tempo_search.expand(
                seen, key_for, [prefix[i] for i in starts], widths, low, high, links, legal=inv.legal)
            result["expanded"] = changed
        if use_plan:
            plan.guard(initial, unused() if stash and total > 512 else None)
            original_pool = seen
            seen = plan.waves(seen, _direct_swaps(original, stash, widths), probe_leaders, initial)
            if variants and len(seen) < limit and plan.changed:
                _restore_pairs(original_pool, seen, _comparable_variants(state, variants), key_for, limit)
            if result["microTested"] < result["microTotal"]:
                # A newly paired challenger can also be a one-step move.
                result["microTested"] = sum(key_for(b) in micro_keys for b in seen)
        if variants:
            # Variants must not push required same-roster moves out of the
            # budget. Re-index peers after interleaving the two streams.
            indexed = {key_for(board): i for i, board in enumerate(seen)}
            peers = {}
            for i, layout in enumerate(seen):
                for other, _ in _substitutions(layout, variants):
                    j = indexed.get(key_for(other))
                    if j is not None and i != j:
                        peers.setdefault(i, []).append(j)
            result["peers"] = peers
    result["layouts"] = [[list(pair) for pair in layout] for layout in seen]
    result["exhaustive"] = total <= limit and not warnings
    return result
