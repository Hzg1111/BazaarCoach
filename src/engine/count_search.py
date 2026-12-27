"""Propose small changes that cross a card-count threshold.

These are search hints. The combat worker decides which auras actually apply
after tags, enchantments, sockets and combat state have been resolved.
"""
from typing import NamedTuple

_WIDTH = {"Small": 1, "Medium": 2, "Large": 3}


class Count(NamedTuple):
    cards: frozenset
    low: int
    high: int
    grants: tuple = ()


class Requirement(NamedTuple):
    source: str | None  # Skills don't occupy a board slot.
    counts: tuple
    neighbor: Count | None


def _eligible(test, cards, targets, widths):
    """Return distinct qualifying instances, or None for a combat-time test."""
    if not test:
        return frozenset(targets)
    kind = test.get("$type")
    if kind in ("TCardConditionalAnd", "TCardConditionalOr"):
        parts = [_eligible(c, cards, targets, widths) for c in test.get("Conditions") or ()]
        if not parts or None in parts:
            return None
        combine = frozenset.intersection if kind == "TCardConditionalAnd" else frozenset.union
        result = combine(*parts)
    elif kind in ("TCardConditionalTag", "TCardConditionalHiddenTag"):
        wanted = set(test.get("Tags") or ())
        if not wanted or test.get("Operator") not in ("Any", "All"):
            return None
        index = 0 if kind == "TCardConditionalTag" else 3
        match = wanted.issubset if test["Operator"] == "All" else wanted.intersection
        result = frozenset(k for k, facts in targets.items() if match(facts[index]))
    elif kind == "TCardConditionalSize":
        sizes = {_WIDTH.get(size) for size in test.get("Sizes") or ()}
        result = frozenset(k for k in targets if widths[k] in sizes)
    elif kind == "TCardConditionalType" and test.get("CardType") == "Item":
        result = frozenset(targets)
    elif kind == "TCardConditionalHasEnchantment":
        result = frozenset(k for k in targets if (cards[k].get("enchant") or "None")
                           == (test.get("Enchantment") or "None"))
    elif (kind == "TCardConditionalAttribute" and test.get("Attribute") in ("CooldownMax", "AmmoMax")
          and test.get("ComparisonOperator") == "GreaterThan"
          and (test.get("ComparisonValue") or {}).get("$type") == "TFixedValue"):
        limit = test["ComparisonValue"].get("Value")
        if not isinstance(limit, (int, float)):
            return None
        result = frozenset(k for k, facts in targets.items() if facts[1].get(test["Attribute"], 0) > limit)
    else:
        return None
    return frozenset(targets) - result if test.get("IsNot") else result


def _recipients(source, mode, allowed, layout, widths):
    slots = dict(layout)
    if source and source not in slots:
        return set()
    if mode in ("LeftMostCard", "RightMostCard"):
        scan = layout if mode == "LeftMostCard" else reversed(layout)
        first = next((k for k, _ in scan if k in allowed), None)
        return {first} if first is not None else set()
    if mode == "SelfHand":
        return allowed.intersection(slots)
    start = slots[source]
    return {k for k, slot in layout if k in allowed and (
        (mode != "RightCard" and slot + widths[k] == start) or
        (mode != "LeftCard" and slot == start + widths[source]))}


def _movable_tags(entries, cards, targets, widths, native):
    """Separate observed grants from the recipient's own permanent tags."""
    grants = []
    base = dict(targets)
    layouts = {"Hand": [], "Stash": []}
    for key in targets:
        slot = str(cards[key].get("socket", "")).removeprefix("Socket_")
        section = cards[key].get("section")
        if section in layouts and slot in set("0123456789"):
            layouts[section].append((key, int(slot)))
    for layout in layouts.values():
        layout.sort(key=lambda pair: pair[1])
    for source, entry in entries:
        action = entry.get("Action") or {}
        if action.get("$type") != "TAuraActionCardAddTagsList" or entry.get("Prerequisites"):
            continue
        rule = action.get("Target") or {}
        mode = rule.get("TargetMode")
        if rule.get("TargetSection") == "SelfHand" and rule.get("$type") == "TTargetCardSection":
            mode = "SelfHand"
        elif not ((rule.get("TargetSection") == "SelfHand" and mode in ("LeftMostCard", "RightMostCard"))
                  or (source in targets and rule.get("Origin") == "Self"
                      and mode in ("Neighbor", "LeftCard", "RightCard"))):
            continue
        allowed = _eligible(rule.get("Conditions"), cards, targets, widths)
        if allowed is None:
            continue
        if rule.get("ExcludeSelf"):
            allowed -= {source}
        tags = frozenset(action.get("Tags") or ())
        grant = (source if source in targets else None, mode, allowed)
        grants.append((grant, tags))
        sections = ("Hand", "Stash") if entry.get("ActiveIn") == "HandAndStash" else ("Hand",)
        for section in sections:
            for k in _recipients(*grant, layouts[section], widths):
                base[k] = (base[k][0] - (tags - native[k]), *base[k][1:])
    return base, grants


def requirements(entries, cards, targets, widths, native):
    """Keep AND clauses of one effect together, including tier and enchant effects."""
    if not any(req.get("$type") == "TPrerequisiteCardCount" and
               ((req.get("Subject") or {}).get("TargetSection") == "SelfHand" or
                (req.get("Subject") or {}).get("TargetMode") == "Neighbor")
               for _, entry in entries for req in entry.get("Prerequisites") or ()):
        return ()
    targets, grants = _movable_tags(entries, cards, targets, widths, native)
    variants = [(grant, {k: (facts[0] | tags, *facts[1:]) for k, facts in targets.items()})
                for grant, tags in grants]
    rules = {}
    for source, entry in entries:
        counts, adjacent = [], None
        for req in entry.get("Prerequisites") or ():
            subject = req.get("Subject") or {}
            near = (subject.get("$type") == "TTargetCardPositional" and source in targets
                    and subject.get("Origin") == "Self" and subject.get("TargetMode") == "Neighbor"
                    and not subject.get("IncludeOrigin"))
            if (req.get("$type") != "TPrerequisiteCardCount" or type(req.get("Amount")) is not int
                    or not (near or (subject.get("$type") == "TTargetCardSection"
                                     and subject.get("TargetSection") == "SelfHand"))):
                break
            n = req["Amount"]
            bounds = {"Equal": (n, n), "GreaterThanOrEqual": (n, 10), "GreaterThan": (n+1, 10),
                      "LessThanOrEqual": (0, n), "LessThan": (0, n-1)}.get(req.get("Comparison"))
            test = subject.get("Conditions")
            eligible = _eligible(test, cards, targets, widths)
            if bounds is None or eligible is None:
                break
            extras = []
            exclude = {source} if near or subject.get("ExcludeSelf") else set()
            eligible -= exclude
            for grant, tagged in variants:
                added = _eligible(test, cards, tagged, widths) - eligible - exclude
                if added:
                    extras.append((grant, added))
            if not extras and len(eligible) < bounds[0]:
                break
            count = Count(eligible, *bounds, tuple(extras))
            if near:
                adjacent = count
            else:
                counts.append(count)
        else:
            # A single positive neighbor is handled by the existing link search.
            if counts or (adjacent and (adjacent.low == 2 or adjacent.high == 0)):
                rules[Requirement(source if source in targets else None, tuple(counts), adjacent)] = None
    return tuple(rules)


def _matching(count, layout, widths):
    matches = count.cards
    for grant, added in count.grants:
        matches = matches | (added & _recipients(*grant, layout, widths))
    return matches


def _met(rule, members, layout, widths):
    if rule.source is not None and rule.source not in members:
        return False
    if any(not c.low <= len(_matching(c, layout, widths) & members) <= c.high for c in rule.counts):
        return False
    if rule.neighbor is None:
        return True
    start = dict(layout)[rule.source]
    end = start + widths[rule.source]
    eligible = _matching(rule.neighbor, layout, widths)
    n = sum(k in eligible and (pos + widths[k] == start or pos == end) for k, pos in layout)
    return rule.neighbor.low <= n <= rule.neighbor.high


def _fit(rule, hand, stash, widths, attack, minimum, capacity):
    """Bounded knapsack. Keep one low-disruption lineup per width and count vector."""
    limits = list(rule.counts)
    if rule.neighbor:
        near = rule.neighbor
        if near.low:
            limits.append(Count(near.cards, near.low, 10))
        elif near.high == 0:
            # Put the source at the end next to a non-qualifying item.
            limits.append(Count(frozenset(widths) - near.cards - {rule.source}, 1, 10))
    goal = tuple(c.low for c in limits)
    best = {(0, (0,) * len(limits)): (0, 0, ())}
    for key in hand + stash:
        previous = best
        best = {} if key == rule.source else previous.copy()
        flags = tuple(int(key in c.cards) for c in limits)
        for (used, counts), (retained, weapons, order) in previous.items():
            size = used + widths[key]
            if size > capacity:
                continue
            values = tuple(a + b for a, b in zip(counts, flags))
            if any(n > c.high for n, c in zip(values, limits)):
                continue
            # No need to remember excess for lower bounds. An exact or upper
            # bound must still distinguish all counts up to its ceiling.
            state = size, tuple(min(n, c.low) if c.high == 10 else n for n, c in zip(values, limits))
            value = retained + (key in hand), weapons + (key in hand and key in attack), order + (key,)
            if state not in best or value[:2] > best[state][:2]:
                best[state] = value
    options = [(size, retained, weapons, order)
               for (size, counts), (retained, weapons, order) in best.items()
               if size >= minimum and all(a >= b for a, b in zip(counts, goal))]
    if not options:
        return ()
    order = list(max(options, key=lambda x: x[:3])[3])
    if rule.neighbor:
        order.remove(rule.source)
        group = [k for k in order if (k in near.cards) == bool(near.low)][:max(1, near.low)]
        for k in group:
            order.remove(k)
        group.insert(1, rule.source)
        order.extend(group)
    return order


def seeds(rules, original, direct, stash, widths, attack, low, capacity, minimum, pack):
    """Prioritize enabling distinct passives without locking an item into the final result."""
    hand = [k for k, _ in original]
    base = frozenset(hand)
    active = {r for r in rules if _met(r, base, original, widths)}
    missing = [r for r in rules if r not in active]
    if not missing:
        return
    choices, covered = {}, set()

    def offer(layout):
        members = frozenset(k for k, _ in layout)
        gains = tuple(r for r in missing if _met(r, members, layout, widths))
        if not gains:
            return
        covered.update(gains)
        off = base - members
        lost = sum(not _met(r, members, layout, widths) for r in active)
        score = (lost - len(gains), lost, len(off & attack), len(off))
        # Keep alternative enablers (e.g. ring or powder horn), not ten
        # ways to insert exactly the same enabler.
        key = (gains, members - base)
        if key not in choices or score < choices[key][0]:
            choices[key] = score, layout

    # Add an enabler to an unlocked gap before considering a trade. Keep
    # socket effects, neighbors and every surviving position unchanged.
    previous = low
    for key, slot in [*original, (None, low + capacity)]:
        for incoming in stash:
            if widths[incoming] <= slot - previous:
                offer(tuple(sorted([*original, (incoming, previous)], key=lambda p: p[1])))
        if key is not None:
            previous = slot + widths[key]
    for layout in direct:
        offer(layout)
    # A moving grant can fill a missing tag without benching an item.
    if any(c.grants for r in missing for c in r.counts):
        for i in range(len(hand)):
            for j in range(i + 1, len(hand)):
                order = hand.copy()
                order[i], order[j] = order[j], order[i]
                offer(pack(order, widths, original[0][1]))
    for rule in missing:
        if rule not in covered:
            # Use the current recipients for the fit, then verify the actual
            # recipients of the proposed layout in offer().
            counts = tuple(c._replace(cards=_matching(c, original, widths)) for c in rule.counts)
            order = _fit(rule._replace(counts=counts), hand, stash, widths, attack, minimum, capacity)
            if order:
                offer(pack(order, widths, low))
    # Try each new effect before spending the remaining budget on variants.
    covered.clear()
    variants = []
    for (gains, _), (_, layout) in sorted(choices.items(), key=lambda pair: pair[1][0]):
        if covered.issuperset(gains):
            variants.append(layout)
        else:
            covered.update(gains)
            yield layout
    yield from variants
