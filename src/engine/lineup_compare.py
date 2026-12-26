"""Compare owned rosters with identical targets and paired seeds."""
from math import comb


def valid(row):
    return not (row["errors"] or row["unsupported"] or "X" in row["outcomes"])


def speed_key(row):
    kills = row["outcomes"].count("W")
    return (-kills, row["killMs"] if kills else -row["offense"])


def reliable_gain(base, alt, comparisons):
    """Require a practical improvement and a one-sided paired sign test.

    Ignore overkill once a target dies. For equal kill counts only compare
    durations for seeds on which both boards killed. Missing data abstains.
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
        if base["killMs"] - alt["killMs"] < max(200, .02 * base["killMs"]):
            return False
        times = [r.get("times") or [] for r in (base, alt)]
        if any(len(t) != len(a) for t in times):
            return False
        deltas = [x-y for x, y, p, q in zip(*times, a, b) if p == q == "W"]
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


def compare(run, names, enemies, samples, probe, seed, preview, results,
            weapon_counts, review_boards, source_names):
    """Shortlist for both damage and survival, using only owned equipment."""
    count = len(names)
    target = len(enemies)
    if not count or count != len(review_boards):
        raise ValueError("站位和物品来源不符")
    formations = _formation_groups(review_boards)
    original = dict(review_boards[0])

    # Run offense probes for *all* candidates, not just winners against monsters.
    trials = run(dict(pairs=[[i,target] for i in range(count)], samples=probe,
                      seed=seed, benchmark=True))
    checks = {i:[] for i in range(count)}
    for row in preview:
        checks[row["layout"]].append(row)

    def shortlist(ids, burst_count):
        fast = sorted((i for i in ids if valid(trials[i]) and not trials[i]["storm"]),
                      key=lambda i:speed_key(trials[i]))
        safe = sorted((i for i in ids if len(checks[i]) == target and all(map(valid,checks[i]))),
                      key=lambda i:field_key(checks[i]))
        return list(dict.fromkeys(fast[:burst_count] + safe[:1]))

    selected = {0, *shortlist(range(count), 2)}
    selected.update(r["layout"] for r in results)
    # Preserve search diversity in sole-weapon and multi-weapon builds.
    for group in _weapon_groups(weapon_counts, count):
        selected.update(shortlist(group["indices"], 1))
    for group in formations:
        selected.update(shortlist(group["indices"], 2))

    # The original battle finalists already have fresh-seed validation results.
    validation_seed = seed + 1013904223
    bench = run(dict(pairs=[[i,target] for i in sorted(selected)], samples=samples,
                     seed=validation_seed, benchmark=True))
    tested = {(r["layout"],r["enemy"]):r for r in results}
    missing = [[i,e] for i in sorted(selected) for e in range(target) if (i,e) not in tested]
    if missing:
        for row in run(dict(pairs=missing, samples=samples, seed=validation_seed)):
            tested[row["layout"],row["enemy"]] = row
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
        current = dict(review_boards[i])
        measured[i].update(
            off=[name for k, name in source_names.items() if k in original and k not in current],
            on=[name for k, name in source_names.items() if k in current and k not in original])
    speed = {r["layout"]:r for r in bench}
    for i, row in measured.items():
        row["stable"] = bool(i and 0 in measured and row["wins"] >= measured[0]["wins"]
                             and reliable_gain(speed[0], speed[i], len(measured)-1))
    comparisons = []
    for group in formations:
        choices = [i for i in group["indices"] if i in measured]
        if not choices:
            continue
        # Prefer the fastest option that does not lose reference wins, even
        # when the absolute fastest and most resilient layouts differ.
        floor = measured.get(0, {}).get("wins", 0)
        safe = [i for i in choices if measured[i]["wins"] >= floor]
        stable = [i for i in safe if measured[i]["stable"]]
        fast = min(stable or safe or choices, key=lambda i:speed_key(speed[i]))
        best = min(choices, key=lambda i:(-measured[i]["wins"], speed_key(speed[i])))
        comparisons.append(dict(name=group["name"], fast=measured[fast], best=measured[best]))
    return dict(base=measured.get(0), groups=comparisons, samples=samples, n=target*samples,
                formation_review=True, review_counts={g["name"]:len(g["indices"]) for g in formations})
