"""Compare owned rosters with identical targets and paired seeds."""
from math import comb

import damage_timeline
import health_effects


def valid(row):
    return not (row.get("screened") or row["errors"] or row["unsupported"] or "X" in row["outcomes"])


def speed_key(row):
    kills = row["outcomes"].count("W")
    return (-kills, row.get("profile_ms", row["killMs"]) if kills else -row["offense"])


def _profiles(rows, hp, samples, *, dependent=(), run=None, seed=None, bound=None):
    """Never compare a multi-threshold time against a single kill time."""
    eligible = [r for r in rows if valid(r) and not r["storm"]]
    direct = [r for r in eligible if r.get("layout") in dependent]
    costs = {}
    if (bound and len(direct) >= 64 and len(direct) == len(eligible)
            and valid(rows[0]) and not rows[0]["storm"]):
        choose, prove = bound
        first = choose(sorted(direct, key=speed_key))
        costs = damage_timeline.measured_profiles(first, hp, samples, run, seed)
        skip = prove(first, costs) if 0 in costs else None
        first_ids = {r["layout"] for r in first}
        direct = [r for r in direct if r["layout"] not in first_ids]
    else:
        skip = None
    if direct:
        costs.update(damage_timeline.measured_profiles(direct, hp, samples, run, seed, skip))
    timings = [(r, costs[r["layout"]] if r.get("layout") in dependent else
                damage_timeline.profile(r.get("timelines"), samples, hp))
               for r in eligible if valid(r)]
    if any(times is None for _, times in timings):
        return
    for row, times in timings:
        row["profile"] = times
        row["profile_ms"] = sum(times) / samples


def reliable_gain(base, alt, comparisons):
    """Require a practical improvement and a one-sided paired sign test.

    Single targets use only paired kills. For a day estimate, each pair
    contributes one mean crossing time, including any timed-out levels.
    """
    if not valid(base) or not valid(alt) or base["storm"] or alt["storm"]:
        return False
    a, b = base["outcomes"], alt["outcomes"]
    if not a or len(a) != len(b):
        return False
    n, m = a.count("W"), b.count("W")
    if n != m:
        if n > m:
            return False
        deltas = [(y == "W") - (x == "W") for x, y in zip(a, b)]
    elif n:
        if base.get("killMs") is None or alt.get("killMs") is None:
            return False
        if alt["killMs"] - base["killMs"] > max(200, .02 * base["killMs"]):
            return False
        multi = "profile_ms" in base and "profile_ms" in alt
        key = "profile_ms" if multi else "killMs"
        if base[key] - alt[key] < max(200, .02 * base[key]):
            return False
        times = [r.get("profile" if multi else "times") or [] for r in (base, alt)]
        if any(len(t) != len(a) for t in times):
            return False
        deltas = [x-y for x, y, p, q in zip(*times, a, b) if multi or p == q == "W"]
    else:
        if alt["offense"] - base["offense"] < max(1, .02 * base["offense"]):
            return False
        hits = [r.get("hits") or [] for r in (base, alt)]
        if any(len(t) != len(a) for t in hits):
            return False
        deltas = [y-x for x, y in zip(*hits)]
    gain = sum(d > 0 for d in deltas)
    loss = sum(d < 0 for d in deltas)
    count = gain + loss
    if gain <= loss:
        return False
    tail = sum(comb(count, j) for j in range(loss+1))
    return tail * max(1, comparisons) * 20 <= 1 << count


def field_key(rows):
    return (-sum(r["outcomes"].count("W") for r in rows),
            -sum(r["hp"] - r["enemy_hp"] for r in rows),
            sum(r["ms"] for r in rows))


def _weapon_groups(weapon_counts, original_count):
    """Only compare actual weapon routes among currently owned layouts."""
    if weapon_counts is None or len(weapon_counts) < original_count:
        return []
    single, multi = [], []
    for i, count in enumerate(weapon_counts[:original_count]):
        if type(count) is not int or count < 0:
            return []
        if count == 1:
            single.append(i)
        elif count > 1:
            multi.append(i)
    if not single or not multi:
        return []
    return [dict(name="单武器", indices=single), dict(name="多武器", indices=multi)]


def _formation_groups(boards):
    """Split positions by item instance, including distinct copies of one card."""
    original = dict(boards[0])
    moves, swaps = [], []
    for i, board in enumerate(boards):
        current = dict(board)
        if current == original:
            continue
        (moves if current.keys() == original.keys() else swaps).append(i)
    return [dict(name="仅换位", indices=moves), dict(name="仓库换阵", indices=swaps)]


def extra_slots(count):
    """Wider searches can validate a few more builds on fresh seeds."""
    return sum(count > n for n in (64, 128, 256))


def swap_budget(count):
    return 3 + extra_slots(count)


def adjacent_trials(boards):
    """Protect each immediate neighbor exchange from noisy two-run probes."""
    original = tuple(k for k, _ in boards[0])
    orders = set()
    for j in range(1, len(original)):
        orders.add(original[:j-1] + (original[j], original[j-1]) + original[j+1:])
    for i, board in enumerate(boards):
        order = tuple(k for k, _ in board)
        if order in orders:
            yield i
            orders.remove(order)


def diverse(ranked, families, budget, *, priority=()):
    """Use each changed roster once. Rotate damage sources before supports.

    Keep the strongest probe and any protected choices. If only the support
    package differs, use remaining slots in combat rank order. Pure moves
    have a separate budget because they share the original roster by design.
    """
    if not ranked or budget <= 0:
        return []
    if families is None:
        return list(dict.fromkeys([ranked[0], *priority, *ranked]))[:budget]
    kept, rosters, cores = [], set(), set()

    def add(i):
        roster, core = families[i]
        if roster not in rosters and len(kept) < budget:
            kept.append(i)
            rosters.add(roster)
            cores.add(core)

    add(ranked[0])
    for i in priority:
        add(i)
    for i in ranked:
        if len(kept) >= budget:
            return kept
        if families[i][1] not in cores:
            add(i)
    for i in ranked:
        if len(kept) >= budget:
            break
        add(i)
    return kept


def _direct(original, board):
    current = dict(board)
    return (len(current) == len(original) and len(original.keys() - current.keys()) == 1
            and sorted(current.values()) == sorted(original.values())
            and all(current[k] == original[k] for k in current.keys() & original.keys()))


def _same_fight(base, other, refs, others):
    """Last check for a positional effect that never actually fired.

    Only hide a move if all full traces match exactly and the reference
    opponents agree as well. Equal averages alone are not evidence.
    """
    if not base.get("timelines") or any(t is None for t in base["timelines"]):
        return False
    def equal(a, b):
        return a.keys() == b.keys() and all(a[k] == b[k] for k in a if k != "layout")
    return (equal(base, other) and len(refs) == len(others)
            and all(equal(a, b) for a, b in zip(refs, others)))


def include_copies(selected, peers):
    # Compare all same-slot variants of the shortlist on the same fresh seeds.
    keep = dict.fromkeys(selected)
    if peers:
        for i in list(keep):
            keep.update(dict.fromkeys(peers.get(i, ())))
    return list(keep)


def offense_probe(run, indices, target, probe, seed, profile_hp, dependent):
    """First pass only. The prefix and remainder must use the same protocol."""
    batch = dict(pairs=[[i, target] for i in indices], samples=probe,
                 seed=seed, benchmark=True)
    if profile_hp:
        batch.update(timeline=True, previewHp=2 * profile_hp, samples=min(6, probe))
    if not profile_hp or not dependent:
        return run(batch)
    # HP-dependent items must fight to the actual kill at each level.
    regular = [pair for pair in batch["pairs"] if pair[0] not in dependent]
    exact = [pair for pair in batch["pairs"] if pair[0] in dependent]
    rows = run(dict(batch, pairs=regular)) if regular else []
    if exact:
        rows.extend(run(dict(pairs=exact, samples=batch["samples"], seed=seed, benchmark=True)))
    return sorted(rows, key=lambda row: row["layout"])


def compare(run, names, enemies, samples, probe, seed, preview,
            weapon_counts, review_boards, source_names, *, timeline=False, profile_hp=None, families=None,
            packet=None, bound=None, probe_seed=None, peers=None, seeking=False, protect_adjacent=False,
            prefix=(), tradeoff=None, duels=(), final_filter=None):
    """Shortlist for both damage and survival, using only owned equipment."""
    count = len(names)
    target = len(enemies)
    if not count or count != len(review_boards):
        raise ValueError("站位和物品来源不符")
    formations = _formation_groups(review_boards)
    original = dict(review_boards[0])
    dependent = health_effects.dependent_layouts(packet) if timeline and packet else set()
    probe_seed = seed if probe_seed is None else probe_seed

    # Run offense probes for *all* candidates, not just winners against monsters.
    trials = list(prefix)
    done = {r["layout"] for r in prefix}
    if len(done)<count:
        trials.extend(offense_probe(run, [i for i in range(count) if i not in done],
                                    target, probe, probe_seed, profile_hp, dependent))
    trials.sort(key=lambda r:r["layout"])
    probe_samples = min(6, probe) if profile_hp else probe
    if profile_hp:
        _profiles(trials, profile_hp, probe_samples, dependent=dependent, run=run, seed=probe_seed, bound=bound)
    if callable(preview):
        preview = preview(trials, formations)
    checks = {i:[] for i in range(count)}
    for row in preview:
        checks[row["layout"]].append(row)

    # Use the same shortlist for the target and all reference opponents.
    # Keep an equal-slot exchange even if a noisy probe favors a full reshuffle.
    field = {i:field_key(rows) for i, rows in checks.items()
             if len(rows) == target and all(map(valid, rows))
             and valid(trials[i]) and not trials[i]["storm"]}

    def rank(i):
        # Weapon routes use sets. Break exact ties independently of how many
        # slower candidates were eliminated before this comparison.
        first = seeking and trials[i]["outcomes"].count("W") < probe_samples
        return (first, field[i][0] > field.get(0, (0,))[0], speed_key(trials[i]), field[i], i)

    selected = {0}
    for group in formations:
        fast = sorted((i for i in group["indices"] if i in field), key=rank)
        if not fast:
            continue
        safe = min(fast, key=field.get)
        priority = []
        swap = group["name"] == "仓库换阵"
        if swap:
            direct = next((i for i in fast if _direct(original, review_boards[i])), None)
            if direct is not None:
                priority.append(direct)
        if field[safe][0] < field[fast[0]][0]:
            priority.append(safe)
        if swap:
            selected.update(diverse(fast, families, swap_budget(count), priority=priority))
        else:
            selected.update(diverse(fast, None, 2 + extra_slots(count), priority=priority))
    for group in _weapon_groups(weapon_counts, count):
        ids = set(group["indices"]) & field.keys()
        if ids and not ids.intersection(selected):
            selected.add(min(ids, key=rank))

    if protect_adjacent or count >= 512:
        selected.update(i for i in adjacent_trials(review_boards) if i in field)
    # Pair comparisons bypass roster deduplication. The unmodified seed and
    # its challengers always face the same fresh draws and reference enemies.
    for parent, other, _ in duels:
        if parent in field and other in field:
            selected.update((parent, other))
    selected.update(i for i in include_copies(sorted(selected), peers) if i in field)
    validation_seed = seed + 1013904223
    batch = dict(pairs=[[i,target] for i in sorted(selected)], samples=samples,
                 seed=validation_seed, benchmark=True)
    if timeline:
        batch["timeline"] = True
    bench = run(batch)
    if profile_hp:
        _profiles(bench, profile_hp, samples, dependent=dependent, run=run, seed=validation_seed)
    pairs = [[i,e] for i in sorted(selected) for e in range(target)]
    tested = {(r["layout"],r["enemy"]):r
              for r in run(dict(pairs=pairs, samples=samples, seed=validation_seed))}
    measured = {}
    for row in bench:
        i = row["layout"]
        checks[i] = [tested[i,e] for e in range(target)]
        if not valid(row) or row["storm"] or not all(map(valid,checks[i])):
            continue
        measured[i] = dict(id=i, board=names[i], seconds=round(row["killMs"]/1000,2)
                           if row.get("killMs") is not None else None, kills=row["outcomes"].count("W"),
                           damage=row["offense"], wins=sum(r["outcomes"].count("W") for r in checks[i]),
                           per_enemy=[r["outcomes"].count("W") for r in checks[i]])
        if timeline:
            measured[i]["timelines"] = row.get("timelines")
            if i in dependent:
                measured[i]["health_dependent"] = True
        if "profile_ms" in row:
            measured[i]["profile_ms"] = row["profile_ms"]
        current = dict(review_boards[i])
        measured[i].update(
            off=[name for k, name in source_names.items() if k in original and k not in current],
            on=[name for k, name in source_names.items() if k in current and k not in original])
    speed = {r["layout"]:r for r in bench}
    comparison_count = max(1, len(measured) - 1)
    moves = selected.intersection(formations[0]["indices"])
    if timeline and 0 in measured:
        identical = {i for i in moves if i in measured
                     and _same_fight(speed[0], speed[i], checks[0], checks[i])}
        for i in identical:
            del measured[i]
        if identical and identical == moves:
            formations[0]["indices"] = []
    for i, row in measured.items():
        row["stable"] = bool(i and 0 in measured and row["wins"] >= measured[0]["wins"]
                             and reliable_gain(speed[0], speed[i], comparison_count))
    # All probes, confirmations and stability checks have finished.
    # Apply the same exclusions to both routes into the HUD and its cache.
    blocked = final_filter(measured, speed) if final_filter else []
    excluded = {i for i, _, _ in blocked}
    comparisons = []
    for group in formations:
        choices = [i for i in group["indices"] if i in measured and i not in excluded]
        if not choices:
            continue
        # Prefer the fastest option that does not lose reference wins, even
        # when the absolute fastest and most resilient layouts differ.
        floor = measured.get(0, {}).get("wins", 0)
        safe = [i for i in choices if measured[i]["wins"] >= floor]
        stable = [i for i in safe if measured[i]["stable"]]
        # The HUD rejects losing the last source of control or a revive
        # against saturated references. A faster rejected swap must not
        # hide a second, independently validated, safe improvement.
        if tradeoff and floor == samples * target:
            stable = [i for i in stable if not tradeoff(i)] or stable
        perfect = [i for i in choices if measured[i]["kills"] == samples] if seeking else []
        fast = min(perfect or stable or safe or choices, key=lambda i:speed_key(speed[i]))
        best = min(choices, key=lambda i:(-measured[i]["wins"], speed_key(speed[i])))
        comparisons.append(dict(name=group["name"], fast=measured[fast], best=measured[best]))
    comparison = dict(base=measured.get(0), groups=comparisons, samples=samples, n=target*samples,
                      formation_review=True, review_counts={g["name"]:len(g["indices"]) for g in formations})
    if timeline:
        comparison["comparisons"] = comparison_count
    if blocked:
        comparison["review"] = dict(blocked=blocked)
    return comparison
