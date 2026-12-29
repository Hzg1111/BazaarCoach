"""Follow-up trials for the exact selected monster or damage benchmark."""
from dataclasses import dataclass
import secrets

import battle_engine
import hero_hp
import opponents
import placements

# Each verification is an independent set of outcomes. A draw is not a win.
TRIALS = 256
_BATCH = 64
_BACKGROUND_BATCH = 32


def xp_steps(total, fraction):
    """The first and last XP marks are 10% and 90%, with even steps between."""
    if type(total) is not int or total < 0:
        return None
    return sum(fraction + 1e-6 >= .1 + .8*i/max(1,total-1) for i in range(total))


def _fraction(value):
    return type(value) in (int, float) and 0 <= value <= 1


def _has_progress(data):
    return (isinstance(data, dict) and type(data.get("wonMs")) is int and data["wonMs"] >= 0
            and type(data.get("peak")) is int and data["peak"] >= 0)


def progress_info(data, total, wins=None):
    if not _has_progress(data):
        return None
    result = dict(wonMs=data["wonMs"], peak=data["peak"])
    if type(total) is not int or total <= 0:
        return result
    # fraction and peak still describe non-wins only. The XP range spans
    # every trial, so even one victory puts the top at the full reward.
    has_win = wins > 0 if wins is not None else data["wonMs"] > 0
    high = 1 if has_win else data.get("fraction")
    low = data.get("minFraction")
    if _fraction(high):
        result["maxXp"] = xp_steps(total, high)
        if _fraction(low) and low <= high:
            result["minXp"] = xp_steps(total, low)
    return result


def merge_progress(parts):
    if not parts or not all(map(_has_progress, parts)):
        return None
    merged = dict(wonMs=sum(p["wonMs"] for p in parts), peak=max(p["peak"] for p in parts))
    # Missing telemetry in any batch must stay unknown on subsequent clicks.
    # Zero is valid and is never filtered out by truthiness.
    if all(_fraction(p.get("fraction")) for p in parts):
        merged["fraction"] = max(p["fraction"] for p in parts)
    if all(_fraction(p.get("minFraction")) for p in parts):
        merged["minFraction"] = min(p["minFraction"] for p in parts)
    return merged


def _accumulate(previous, sample):
    values = {k:previous.get(k, 0) + sample[k] for k in ("samples", "wins", "draws", "losses")}
    series = ([previous.get("pve")] if previous else []) + [sample.get("pve")]
    progress = merge_progress(series)
    if progress:
        values["pve"] = progress
    return values


@dataclass(frozen=True)
class Request:
    index: int
    board: tuple
    target: int | None
    seed: int
    verify: bool
    missed: frozenset = frozenset()


def _record_key(index, board, hp):
    return index, tuple(sorted(board)), hp


class Reviews:
    """One observation set per board, opponent and HP, scoped to one page."""
    def __init__(self):
        self.plans = {}
        self.original = ()
        self.tallies = {}
        # Original scores used as a control belong to one challenger only.
        # An earlier search may have tested a different roster or seed set.
        self.controls = {}
        self.seed = 100_000_000 + secrets.randbelow(100_000_000)

    def bind(self, report, boards, only=None):
        # The report-local display IDs do not identify a real owned copy.
        # Keep the exact instance IDs only here, never in the HUD message.
        hp = report.get("targetHp") if report["mode"] == "formation" else None
        if only is None:
            self.plans.clear()
        if boards:
            self.original = tuple(map(tuple, boards[0]))
        for row in report["rows"]:
            layout = row.pop("_layoutId", None)
            i = row["index"]
            if only is not None and i != only:
                continue
            self.plans.pop(i, None)
            if layout is None or not boards or not 0 <= layout < len(boards):
                continue
            board = tuple(map(tuple, boards[layout]))
            self.plans[i] = board
            self._annotate(row, board, hp)

    def _annotate(self, row, board, hp):
        total = row.get("samples", 0)
        wins = row.get("kills" if hp is not None else "bestWins", -1)
        if total <= 0 or not 0 <= wins <= total:
            return
        key = _record_key(row["index"], board, hp)
        audit = self.tallies.get(key)
        if hp is None and audit and dict(board) != dict(self.original):
            original_key = _record_key(row["index"], self.original, None)
            control = self.controls.get((original_key,key))
            if control and control["samples"] == audit["samples"]:
                if audit["wins"] <= control["wins"]:
                    self.plans[row["index"]] = self.original
                    # The comparison must use matched seeds only. Once the
                    # original is back on screen, show all of its own trials,
                    # including any earlier loss against this monster.
                    audit = self.tallies.get(original_key, control)
                    wins = row["wins"]
                    row.pop("originalAudit",None)
                    row.update(best=row["win"],bestWins=wins,board="",layout=[],
                               reasonCode="original",reason="配对验证未超过原位，保留原位")
                else:
                    row["originalAudit"] = control
                    row["originalPve"] = progress_info(control.get("pve"),row.get("combatXp"),control["wins"])
            else:
                row.pop("originalAudit",None)
                row.update(reasonCode="unverified",reason="缺少同批原位结果，仅作对照")
        full = wins == total
        if audit:
            row["audit"] = audit
            if hp is None:
                row["pve"] = progress_info(audit.get("pve"),row.get("combatXp"),audit["wins"])
            full = full and audit["wins"] == audit["samples"]
        row["review"] = "verify" if full else "seek"

    def request(self, report, index):
        row = next((r for r in report["rows"] if r["index"] == index), None)
        if not row or not row.get("review") or index not in self.plans:
            return None
        # The combat worker strides by 7,919 per trial. Start each click
        # in a separate band, including after a cancelled attempt.
        self.seed += 3_000_000
        if self.seed > 990_000_000:
            self.seed = 100_000_000 + secrets.randbelow(100_000_000)
        hp = report["targetHp"] if report["mode"] == "formation" else None
        missed = frozenset(board for (idx, board, target), audit in self.tallies.items()
                           if target == hp and (hp is not None or idx == index)
                           and audit["wins"] < audit["samples"])
        return Request(index, self.plans[index], hp, self.seed, row["review"] == "verify", missed)

    def apply(self, report, req, result):
        row = next(r for r in report["rows"] if r["index"] == req.index)
        key = _record_key(req.index,req.board,req.target)
        if dict(self.plans[req.index]) != dict(req.board):
            raise ValueError("待验证方案已变化")
        if req.target is None and dict(req.board) != dict(self.original):
            original = result.get("original")
            if not original or original["samples"] != result["samples"]:
                raise ValueError("缺少同批原位验证结果")
            origin = _record_key(req.index,self.original,None)
            pair = (origin,key)
            control = _accumulate(self.controls.get(pair,{}),original)
            candidate = _accumulate(self.tallies.get(key,{}) if pair in self.controls else {},result)
            baseline = _accumulate(self.tallies.get(origin,{}),original)
            self.controls[pair] = control
            self.tallies[origin] = baseline
            self.tallies[key] = candidate
        else:
            self.tallies[key] = _accumulate(self.tallies.get(key,{}),result)
        row.pop("auditFailed", None)
        self._annotate(row, self.plans[req.index], req.target)


def verify(state, request, current, *, progress=None):
    """Compare a changed PvE board to the same original on the same seeds."""
    training = request.target is not None
    pool = opponents.choose(state, limit=3)
    if pool["mode"] != ("stress" if training else "pve"):
        raise ValueError("对手已变化，请重新模拟")
    enemies = [e for e in pool["enemies"] if not e["unknown"]]
    enemies.sort(key=lambda enemy: enemy["index"] != 3)
    original = sorted([(c["id"], placements._slot(c)) for c in state["cards"]
                       if c.get("owner") == "player" and c["type"] == "Item" and c["section"] == "Hand"
                       and c["id"] not in state["state"]["selection"]], key=lambda item: item[1])
    layouts = [original]
    if dict(original) != dict(request.board):
        layouts.append(request.board)
    inv = placements.Inventory(state)
    if not inv.legal(request.board):
        raise ValueError("复核的站位已失效，请重新模拟")
    warnings = []
    packet = battle_engine.request(state, layouts, enemies, warnings)
    if training:
        target = len(enemies)
        estimate = hero_hp.estimate(state["run"]["day"])
        battle_engine.add_training_target(packet, dict(estimate, hp=request.target))
    else:
        target = next((i for i, e in enumerate(enemies) if e["index"] == request.index), None)
        if target is None:
            raise ValueError("未找到选中的野怪")
    pair = [len(layouts)-1, target]
    background = progress is not None
    pairs = [pair]
    if not training and len(layouts)>1:
        pairs.append([0,target])
    batch_size = _BACKGROUND_BATCH if background else _BATCH
    outcomes = [""] * len(pairs)
    details = [[] for _ in pairs]
    with battle_engine.worker(packet, warnings, timeout=90) as run:
        for offset in range(0, TRIALS, batch_size):
            if not current():
                raise battle_engine.Superseded("站位已变动")
            n = min(batch_size, TRIALS-offset)
            rows = run(dict(pairs=pairs, samples=n, seed=request.seed+offset*7919,
                            benchmark=training, background=background,pveStats=not training))
            for j,(row,expected) in enumerate(zip(rows,pairs,strict=True)):
                value = row["outcomes"]
                if ([row["layout"], row["enemy"]] != expected or row["errors"] or row["unsupported"]
                        or len(value) != n or set(value) - set("WLD") or (training and row["storm"])):
                    raise ValueError("验证不完整，保留原战报")
                outcomes[j] += value
                if not training:
                    details[j].append(row.get("pve"))
            if background and (offset+n)%64==0 and offset+n<TRIALS:
                progress(offset+n)
    def count(j):
        values = outcomes[j]
        tally = dict(samples=len(values), wins=values.count("W"), draws=values.count("D"),
                     losses=values.count("L"))
        merged = merge_progress(details[j])
        if merged:
            tally["pve"] = merged
        return tally
    result = count(0)
    if len(pairs)>1:
        result["original"] = count(1)
    return result
