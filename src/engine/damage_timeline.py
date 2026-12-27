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


def profile(timelines, samples, hp):
    """One paired observation per seed, never five independent trials.

    Read first crossings from the same frames at 100, 125, 150, 175 and
    200 percent of the day estimate. Unreached thresholds time out at 30s.
    A probe may end as soon as its last threshold has been reached.
    """
    if not validate(timelines, samples):
        return None
    levels = [(hp * n + 3) // 4 for n in range(4, 9)]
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


def reproject(comparison, hp):
    """Keep the chosen boards and reference wins. Share their cached traces read-only."""
    from lineup_compare import reliable_gain

    original = comparison["base"]

    def measure(row):
        traces, cached = row.get("timelines"), row.get("cached_curve")
        if not isinstance(traces, list) or not traces or len(traces) != comparison["samples"]:
            raise ValueError("伤害时间数据与复测场数不符")
        if isinstance(cached, _Curve) and cached.source == id(traces):
            return _project(traces, hp)
        return project(traces, hp)

    base_trial = measure(original)
    cache = {}

    def update(row):
        if id(row) in cache:
            return cache[id(row)]
        trial = base_trial if row is original else measure(row)
        stable = (row["id"] != 0 and row["wins"] >= original["wins"]
                  and reliable_gain(base_trial, trial, comparison["comparisons"]))
        seconds = round(trial["killMs"] / 1000, 2) if trial["killMs"] is not None else None
        updated = dict(row, stable=stable, seconds=seconds, kills=trial["outcomes"].count("W"),
                       damage=trial["offense"])
        # A manually selected threshold asks a single-HP question. Returning
        # to the day estimate restores the original cached comparison.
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
