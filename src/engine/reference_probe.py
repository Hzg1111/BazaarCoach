"""Exact reference screening for formation comparisons, never for live PvE offers."""
import lineup_compare as ranking


class ReferenceCache:
    """One immutable input page/board per cache. Only store valid probe rows.

    Layout indices can change with search depth. The actual assignment and
    probe seeds identify the fight. Validation always runs on fresh seeds.
    """
    def __init__(self):
        self.rows = {}
        self.health = {}

    def training(self, batch, boards, hp, run):
        """Extend the same paired HP trials when going from an initial test
        to a wider probe. Store individual hits/times, never rounded means.
        Only the probe reads this cache. Validation uses a disjoint seed.
        """
        from collections import defaultdict
        groups = defaultdict(list)
        keys, out = {}, {}
        n = batch["samples"]
        level = batch.get("targetHp", hp)
        for i, enemy in batch["pairs"]:
            key = (tuple(map(tuple, boards[i])), enemy, level, batch["seed"])
            keys[i] = key
            prior = self.health.get(key)
            have = min(n, len(prior[0])) if prior else 0
            groups[have].append((i, enemy))
        for have, pairs in groups.items():
            fresh = {}
            if have < n:
                # This stride is part of the Session.Batch paired-seed protocol.
                part = dict(batch, pairs=pairs, samples=n-have, seed=batch["seed"]+have*7919)
                fresh = {r["layout"]: r for r in run(part)}
            for i, enemy in pairs:
                key = keys[i]
                raw = fresh.get(i)
                if raw is not None and (not ranking.valid(raw) or raw["storm"]):
                    out[i] = raw
                    continue
                outcomes, times, hits = self.health.get(key, ("", [], []))
                if raw is not None:
                    outcomes += raw["outcomes"]
                    times = times + raw["times"]
                    hits = hits + raw["hits"]
                    self.health[key] = outcomes, times, hits
                wins = [t for t, w in zip(times[:n], outcomes[:n]) if w == "W"]
                out[i] = dict(layout=i, enemy=enemy, outcomes=outcomes[:n],
                              times=times[:n], hits=hits[:n], offense=sum(hits[:n])//n,
                              killMs=sum(wins)/len(wins) if wins else None,
                              errors=[], unsupported=[], storm=0)
        return [out[i] for i, _ in batch["pairs"]]

    def fetch(self, batch, boards, run):
        keys = [tuple(map(tuple, layout)) for layout in boards]
        def key(pair):
            i, enemy = pair
            return keys[i], enemy, batch["seed"], batch["samples"]
        missing = [pair for pair in batch["pairs"] if key(pair) not in self.rows]
        fresh = {}
        if missing:
            for row in run(dict(batch, pairs=missing)):
                k = key((row["layout"], row["enemy"]))
                fresh[k] = row
                if ranking.valid(row):
                    self.rows[k] = row
        return [dict(fresh.get(key(pair)) or self.rows[key(pair)], layout=pair[0])
                for pair in batch["pairs"]]


def profile_bound(references, first, costs, boards, families, weapons, samples, *, protected=()):
    """Prove that a partially scored alternative cannot enter the shortlist.

    No monotonic damage assumption: even an instant kill on every remaining
    target cannot beat the already measured distinct, undefeated cores.
    """
    original = dict(boards[0])
    possible = {i for i, b in enumerate(boards) if dict(b).keys() != original.keys()}
    required = set(protected)
    cores = {}
    for i in possible:
        roster, core = families[i]
        if cores.setdefault(roster, core) != core:
            return None
    budget = ranking.swap_budget(len(boards))
    ordered = sorted(((-len(costs[i]), sum(costs[i])/len(costs[i])), i)
                     for r in first if (i := r["layout"]) in possible and i in costs
                     and r["outcomes"] == "W" * len(costs[i]))
    if len({families[i][1] for _, i in ordered}) < budget:
        return None
    qualified = {0, *(i for _, i in ordered)}
    for r in references(sorted(qualified)):
        if not ranking.valid(r) or r["outcomes"] != "W" * samples:
            qualified.discard(r["layout"])
    if 0 not in qualified:
        return None
    seen, proven = set(), {0}
    for cutoff, i in ordered:
        if i in qualified:
            proven.add(i)
            seen.add(families[i][1])
            if len(seen) == budget:
                break
    else:
        return None
    for group in ranking._weapon_groups(weapons, len(boards)):
        if proven.isdisjoint(group["indices"]):
            possible.difference_update(group["indices"])
    def dominated(r, minimum_ms):
        i = r["layout"]
        return (i not in required and i in possible and not ranking._direct(original, boards[i])
                and (-r["outcomes"].count("W"), minimum_ms) > cutoff)
    return dominated


def screen(references, trials, formations, boards, families, weapons, samples, *, protected=()):
    """Skip a suffix only when it cannot win *any* protected shortlist slot.

    When the baseline is perfect against every reference, a winning swap must
    also be perfect to rank ahead of the protected prefix. Among such swaps
    damage speed sorts first. Include ties, every pure move, every direct swap
    and the single/multiple weapon routes. Otherwise fall back to all boards.
    """
    count = len(boards)
    if count <= 24:
        return references(range(count))
    original = dict(boards[0])
    swaps = set(formations[1]["indices"])
    forced = set(range(count)) - swaps
    forced.update(protected)
    forced.update(i for i in swaps if ranking._direct(original, boards[i]))
    # If copies of one roster can have different output cores, an earlier
    # representative might exclude another. Require the full comparison.
    cores = {}
    for i in swaps:
        roster, core = families[i]
        if cores.setdefault(roster, core) != core:
            return references(range(count))
    eligible = {i for i in swaps if ranking.valid(trials[i]) and not trials[i]["storm"]}
    speed = {i: ranking.speed_key(trials[i]) for i in eligible}
    pending = sorted(eligible - forced, key=lambda i: (speed[i], i))
    if len(pending) < 16 or not ranking.valid(trials[0]) or trials[0]["storm"]:
        return references(range(count))

    budget = ranking.swap_budget(count)
    routes = [set(g["indices"]) for g in ranking._weapon_groups(weapons, count)]
    rows, perfect = [], set()

    def check(indices):
        batch = references(sorted(indices))
        rows.extend(batch)
        failed = {r["layout"] for r in batch
                  if not ranking.valid(r) or r["outcomes"] != "W" * samples}
        perfect.update(i for i in indices if i not in failed
                       and ranking.valid(trials[i]) and not trials[i]["storm"])

    size = 16
    while pending:
        stop = min(size, len(pending))
        while stop < len(pending) and speed[pending[stop]] == speed[pending[stop - 1]]:
            stop += 1
        bound = speed[pending[stop-1]]
        check(forced.union(pending[:stop]))
        forced.clear()
        pending = pending[stop:]
        if not pending:
            break
        if 0 not in perfect:
            check(pending)
            break
        # All possible priorities (original, direct swap, max wins) are
        # known. The diverse pass first takes a new core, then a new roster.
        prefix = {i for i in perfect & eligible if speed[i] <= bound}
        distinct = {families[i][1] for i in prefix}
        enough = len(distinct) >= budget or (
            len({families[i][0] for i in prefix}) >= budget and
            all(families[i][1] in distinct for i in pending))
        if enough:
            # A protected weapon route can still have a better representative
            # in the suffix when none of its faster trials won every fight.
            required = set()
            for route in routes:
                if 0 not in route and not route.intersection(prefix):
                    required.update(route.intersection(pending))
            if required:
                check(required)
            break
        size *= 2
    return rows
