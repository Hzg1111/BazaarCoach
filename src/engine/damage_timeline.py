"""Project fixed training-target lineups from paired, cumulative damage traces."""
from bisect import bisect_left
from itertools import accumulate

_FRAME = 50
_STEP = 250
_END = 30_000


def validate(timelines, samples):
    """Each trial contains only frames where total damage increased."""
    if (type(samples) is not int or samples <= 0
            or not isinstance(timelines, list) or len(timelines) != samples):
        return False
    for trial in timelines:
        if not isinstance(trial, list) or len(trial) % 2 or len(trial) > 2 * (_END // _FRAME):
            return False
        last_ms, last_damage = -1, 0
        for i in range(0, len(trial), 2):
            ms, damage = trial[i], trial[i+1]
            if (type(ms) is not int or not last_ms < ms < _END or ms % _FRAME
                    or type(damage) is not int or damage <= last_damage):
                return False
            last_ms, last_damage = ms, damage
    return True


def _samples(timelines):
    if not isinstance(timelines, list) or not validate(timelines, len(timelines)):
        raise ValueError("伤害时间数据不完整")
    return len(timelines)


class _Curve(list):
    # Only curves built here carry a validation marker. JSON contains just
    # the display points, with no references to the underlying damage data.
    __slots__ = ("source",)


def curve(timelines):
    """Mean cumulative damage at 0, 250, ..., 30000 ms, including the endpoint."""
    samples = _samples(timelines)
    changes = [0] * (_END // _STEP + 1)
    for trial in timelines:
        previous = 0
        for i in range(0, len(trial), 2):
            ms, damage = trial[i], trial[i+1]
            changes[(ms + _STEP - 1) // _STEP] += damage - previous
            previous = damage
    points = _Curve(total // samples for total in accumulate(changes))
    points.source = id(timelines)
    return points


def project(timelines, hp):
    """Use exact frames per seed. The averaged display curve cannot predict kills."""
    _samples(timelines)
    return _project(timelines, hp)


def _project(timelines, hp):
    if type(hp) is not int or hp <= 0:
        raise ValueError("目标生命值必须是正整数")
    outcomes, times, hits = [], [], []
    kills = kill_ms = 0
    for trial in timelines:
        if not trial or trial[-1] < hp:
            outcomes.append("D")
            times.append(_END)
            hits.append(trial[-1] if trial else 0)
            continue
        # Odd positions hold cumulative damage. Search without slicing each trial.
        offsets = range(1, len(trial), 2)
        i = offsets[bisect_left(offsets, hp, key=trial.__getitem__)]
        outcomes.append("W")
        times.append(trial[i-1])
        hits.append(trial[i])
        kills += 1
        kill_ms += trial[i-1]
    return dict(outcomes="".join(outcomes), times=times, hits=hits,
                killMs=kill_ms / kills if kills else None, offense=sum(hits) // len(timelines),
                errors=[], unsupported=[], storm=0)


def _levels(hp):
    return [(hp * n + 3) // 4 for n in range(4, 9)]


def profile(timelines, samples, hp):
    """One paired observation per seed, never five independent trials.

    Read first crossings from the same frames at 100, 125, 150, 175 and
    200 percent of the day estimate. Unreached thresholds time out at 30s.
    A probe may end as soon as its last threshold has been reached.
    """
    if not validate(timelines, samples):
        return None
    levels = _levels(hp)
    costs = []
    for trial in timelines:
        offsets = range(1, len(trial), 2)
        start, total = 0, 0
        for i, level in enumerate(levels):
            start = bisect_left(offsets, level, lo=start, key=trial.__getitem__)
            if start == len(offsets):
                total += _END * (len(levels) - i)
                break
            total += trial[offsets[start] - 1]
        costs.append(total // len(levels))
    return costs


def _times(row, samples):
    """A death at a lower max HP may occur before nominal damage reaches the line."""
    if (row["errors"] or row["unsupported"] or row["storm"]
            or len(row["outcomes"]) != samples or len(row["times"]) != samples
            or "X" in row["outcomes"]):
        return None
    return [ms if result == "W" else _END for ms, result in zip(row["times"], row["outcomes"])]


def measured_profiles(rows, hp, samples, run, seed, dominated=None):
    """Pair five actual fights per seed for lineups that interact with target HP.

    The first level is already measured. Secondary levels need no damage curves.
    A missing effect in one of these fights excludes just that candidate.
    """
    levels = _levels(hp)
    totals = {row["layout"]: _times(row, samples) for row in rows}
    # Start with the largest HP when checking a lower bound. Each fight
    # starts from scratch with identical seeds regardless of level order.
    for level in (levels[:0:-1] if dominated else levels[1:]):
        pairs = []
        for row in rows:
            i = row["layout"]
            if i not in totals or totals[i] is None:
                continue
            if dominated and dominated(row, sum(t // len(levels) for t in totals[i]) / samples):
                row["screened"] = True
                del totals[i]
                continue
            pairs.append([i, row["enemy"]])
        if not pairs:
            break
        trials = run(dict(pairs=pairs, samples=samples, seed=seed, benchmark=True, targetHp=level))
        by_layout = {row["layout"]: row for row in trials}
        for layout, costs in totals.items():
            if costs is None:
                continue
            result = by_layout.get(layout)
            times = _times(result, samples) if result else None
            totals[layout] = [a+b for a, b in zip(costs, times)] if times is not None else None
    for row in rows:
        if not row.get("screened") and totals[row["layout"]] is None:
            row["errors"] = [*row["errors"], "部分血量档位复测不完整"]
    return {i: [t // len(levels) for t in costs] for i, costs in totals.items() if costs is not None}


def _picks(comparison):
    yield comparison["base"]
    for group in comparison["groups"]:
        for key in ("fast", "best"):
            if group.get(key) is not None:
                yield group[key]


def requires_battle(comparison):
    return any(row.get("health_dependent") for row in _picks(comparison))


def reproject(comparison, hp, *, run=None, seed=None, auto=False):
    """Remeasure only HP-sensitive boards. Keep all reference battles and pairing."""
    from lineup_compare import _profiles, reliable_gain

    if type(hp) is not int or hp <= 0:
        raise ValueError("目标生命值必须是正整数")
    samples = comparison["samples"]
    selected = {row["id"]: row for row in _picks(comparison)}
    dependent = {i for i, row in selected.items() if row.get("health_dependent")}
    trials = {}
    if dependent:
        if run is None or seed is None:
            raise ValueError("此阵容受敌方生命影响，需要按目标血量复测")
        target = comparison["n"] // samples
        pairs = [[i, target] for i in sorted(dependent)]
        trials = {r["layout"]: r for r in run(dict(pairs=pairs, samples=samples, seed=seed,
                                                   benchmark=True, timeline=True, targetHp=hp))}
        if trials.keys() != dependent or any(_times(r, samples) is None for r in trials.values()):
            raise ValueError("目标血量复测未完成")

    for i, row in selected.items():
        if i in dependent:
            continue
        traces, cached = row.get("timelines"), row.get("cached_curve")
        if not isinstance(traces, list) or not traces or len(traces) != samples:
            raise ValueError("伤害时间数据与复测场数不符")
        if isinstance(cached, _Curve) and cached.source == id(traces):
            trial = _project(traces, hp)
        else:
            trial = project(traces, hp)
        trials[i] = dict(trial, layout=i, timelines=traces)

    if auto:
        _profiles(list(trials.values()), hp, samples, dependent=dependent, run=run, seed=seed)
        if any("profile_ms" not in row for row in trials.values()):
            raise ValueError("部分血量档位复测不完整")
    original = comparison["base"]
    base_trial = trials[original["id"]]
    cache = {}

    def update(row):
        if id(row) in cache:
            return cache[id(row)]
        trial = trials[row["id"]]
        stable = (row["id"] != 0 and row["wins"] >= original["wins"]
                  and reliable_gain(base_trial, trial, comparison["comparisons"]))
        seconds = round(trial["killMs"] / 1000, 2) if trial["killMs"] is not None else None
        updated = dict(row, stable=stable, seconds=seconds, kills=trial["outcomes"].count("W"),
                       damage=trial["offense"])
        if row["id"] in dependent:
            traces = trial.get("timelines")
            if not validate(traces, samples):
                raise ValueError("目标血量的伤害轨迹不完整")
            updated.update(timelines=traces, cached_curve=curve(traces))
        if auto:
            updated["profile_ms"] = trial["profile_ms"]
        else:
            updated.pop("profile_ms", None)
        cache[id(row)] = updated
        return updated

    base = update(original)
    groups = []
    for group in comparison["groups"]:
        result = dict(group)
        for key in ("fast", "best"):
            if group.get(key) is not None:
                result[key] = update(group[key])
        groups.append(result)
    return dict(comparison, base=base, groups=groups)
