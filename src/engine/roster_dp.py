"""Bounded 0/1 knapsack proposals for changing multiple items at once.

Scores here only buy entries in the candidate pool. The battle worker and
independent trials, never these weights, decide what to recommend.
"""
from collections import Counter
from itertools import zip_longest
from random import Random

import formation
import placement_effects


_KEEP = 16  # Per occupied width and number of incoming items (0, 1, 2+).


def _usable(card, facts):
    """Don't spend joint exchanges on sell/day rewards and stash-only effects."""
    entries = list(formation._entries(card))
    if not entries:
        # Missing templates can still have a live combat panel.
        return facts[2] or bool(facts[1].get("CooldownMax"))
    for entry in entries:
        active = entry.get("ActiveIn")
        if (entry.get("WorksIn") == "OutOfCombatOnly" or active == "StashOnly"
                or (entry.get("Trigger") or {}).get("$type") in placement_effects._OUTSIDE):
            continue
        # A passive that already works from the stash (quest tracking, shop
        # discount, etc.) doesn't need a board slot. Keep positional auras:
        # moving Star Chart or Figurehead changes who benefits.
        if ((active == "HandAndStash" or entry.get("WorksFromStash"))
                and not facts[1].get("CooldownMax")
                and not any(n.get("$type") == "TTargetCardPositional"
                            or n.get("TargetSection") == "SelfNeighbors"
                            for n in placement_effects._nodes(entry))):
            continue
        return True
    return False


def _priorities(keys, links):
    """Several additive views: pressure, sustain, activation/control and links.

    Scale each channel to the current inventory. Link value is potential only:
    the actual selected partners and directions are resolved after packing.
    """
    potential = Counter()
    for edges in (links.edges, *links.bonus):
        for (a, b), weight in edges.items():
            if a in keys and b in keys:
                for k in (a, b):
                    potential[k] = max(potential[k], weight)

    values = []
    for k in keys:
        attrs = links.targets[k][1]
        def amount(name):
            return max(0, attrs.get(name) or 0)

        # Relative rates only. A triggered item without a timer gets a neutral
        # rate, not infinite activations. The simulator resolves the trigger.
        rate = max(1, amount("Multicast")) * 1000 / max(250, amount("CooldownMax") or 5000)
        crit = 1 + min(100, amount("CritChance")) / 100
        damage = amount("DamageAmount") + 4 * (amount("BurnApplyAmount") + amount("PoisonApplyAmount"))
        defense = amount("ShieldApplyAmount") + amount("HealAmount") + 4 * amount("RegenApplyAmount")
        tempo = sum(amount(kind + "Amount") * max(1, amount(kind + "Targets"))
                    for kind in ("Haste", "Charge", "Slow", "Freeze"))
        tempo += 1000 * (amount("DestroyTargets") + amount("ReloadAmount"))
        relation = potential[k] + max(links.flanks[0][k], links.flanks[1][k])
        values.append((damage * rate * crit, defense * rate * crit, tempo * rate, relation))

    scale = [max(column) or 1 for column in zip(*values)]
    return [tuple(v / s for v, s in zip(row, scale)) for row in values]


def _knapsack(keys, widths, scores, space, stash):
    # Descending capacity prevents selecting an instance twice. Keeping 2+
    # incoming items separate prevents easy one-for-ones crowding out bundles.
    best = [[[], [], []] for _ in range(space + 1)]
    best[0][0] = [(0, 0)]
    for i, (k, gain) in enumerate(zip(keys, scores)):
        width = widths[k]
        incoming = int(k in stash)
        bit = 1 << i
        for used in range(space - width, -1, -1):
            for count, rows in enumerate(best[used]):
                if not rows:
                    continue
                target = best[used + width][min(2, count + incoming)]
                target.extend((score + gain, mask | bit) for score, mask in rows)
                target.sort(reverse=True)
                del target[_KEEP:]
    return best


def propose(state, original, widths, low, capacity, links, limit=96):
    """Yield a stable prefix of distinct legal rosters as (id, left slot) pairs."""
    from placements import _connect, _pack

    hand = dict(original)
    stash = widths.keys() - hand.keys()
    if not stash or limit <= 0:
        return
    cards = {c["id"]: c for c in state["cards"] if c.get("id") in stash}
    eligible = [k for k in sorted(stash) if _usable(cards[k], links.targets[k])]
    if not eligible:
        return
    fixed = {k for k in hand if "Unstashable" in links.targets[k][0] or
             "Unstashable" in links.targets[k][3]}
    space = capacity - sum(widths[k] for k in fixed)
    if space < min(widths[k] for k in eligible):
        return
    keys = [k for k in hand if k not in fixed] + eligible
    priorities = _priorities(keys, links)
    # Each pass solves the same capacity constraints. Slight seeded jitter in
    # later views explores different partners without depending on limit.
    rng = Random(719)
    views = ((1, .2, .3, .2), (.8, .8, .3, .2), (.7, .2, .7, .7),
             (1, .1, .2, .1), (.7, .4, .5, .5), (.5, .6, .6, .4))
    solutions = []
    for i, view in enumerate(views):
        scores = [sum(w * value for w, value in zip(view, row))
                  + (.05 * widths[k] if k in hand else 0)
                  + (rng.uniform(-.25, .25) if i >= 3 else 0)
                  for k, row in zip(keys, priorities)]
        solutions.append(_knapsack(keys, widths, scores, space, stash))

    # Even ignored reserves consume stash space. Try a single empty socket
    # only after the fullest legal exchanges are exhausted.
    minimum = max(1, sum(widths.values()) - 10) - (capacity - space)
    full = max(size for size, banks in enumerate(solutions[0]) if any(banks))
    start = original[0][1] if original else low
    seen, uses = set(), Counter()
    for size in range(full, max(minimum, full - 1) - 1, -1):
        for count in (2, 1):
            for row in zip_longest(*(table[size][count] for table in solutions)):
                for entry in row:
                    if not entry or entry[1] in seen:
                        continue
                    mask = entry[1]
                    members = fixed | {k for i, k in enumerate(keys) if mask & (1 << i)}
                    if links.attack and links.attack.isdisjoint(members):
                        continue
                    seen.add(mask)
                    order = [k for k in hand if k in members] + [k for k in eligible if k in members]
                    order = _connect(order, links, hand, uses)
                    uses[0, order[0]] += 1
                    uses[1, order[-1]] += 1
                    uses.update(zip(order, order[1:]))
                    yield _pack(order, widths, min(start, low + space - size))
                    if len(seen) >= limit:
                        return
