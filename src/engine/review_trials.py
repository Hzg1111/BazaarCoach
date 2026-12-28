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


def progress_info(data, total):
    if not data:
        return None
    return dict(wonMs=data["wonMs"],peak=data["peak"],maxXp=xp_steps(total,data["fraction"]))


def merge_progress(parts):
    if not parts or not all(parts):
        return None
    return dict(wonMs=sum(p["wonMs"] for p in parts),peak=max(p["peak"] for p in parts),
                fraction=max(p["fraction"] for p in parts))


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
            if hp is None and layout != 0:
                prior = self.tallies.get(_record_key(i, tuple(map(tuple, boards[0])), None))
                if prior:
                    row["originalAudit"] = prior
                    row["originalPve"] = progress_info(prior.get("pve"),row.get("combatXp"))
            self._annotate(row, board, hp)

    def _annotate(self, row, board, hp):
        total = row.get("samples", 0)
        wins = row.get("kills" if hp is not None else "bestWins", -1)
        if total <= 0 or not 0 <= wins <= total:
            return
        key = _record_key(row["index"], board, hp)
        audit = self.tallies.get(key)
        full = wins == total
        if audit:
            row["audit"] = audit
            if hp is None:
                row["pve"] = progress_info(audit.get("pve"),row.get("combatXp"))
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
        def add(board, tally):
            key = _record_key(req.index, board, req.target)
            previous = self.tallies.get(key, {})
            self.tallies[key] = {k: previous.get(k, 0) + tally[k] for k in ("samples", "wins", "draws", "losses")}
            parts = [tally.get("pve")]
            if previous:
                parts.append(previous.get("pve"))
            merged = merge_progress(parts)
            if merged:
                self.tallies[key]["pve"] = merged
            return self.tallies[key]
        add(req.board, result)
        row.pop("auditFailed", None)
        if "original" in result:
            # Same seed pairs for a different board. Withdraw a lucky change
            # when it no longer beats the unchanged hand in the larger test.
            row["originalAudit"] = add(self.original, result["original"])
            row["originalPve"] = progress_info(row["originalAudit"].get("pve"),row.get("combatXp"))
            if result["wins"] <= result["original"]["wins"]:
                self.plans[req.index] = self.original
                row.pop("originalAudit")
                row.update(best=row["win"], bestWins=row["wins"], board="",layout=[],
                           reasonCode="original",reason="追加验证未超过原位，保留原位")
        self._annotate(row, self.plans[req.index], req.target)


def verify(state, request, current, *, progress=None):
    """Calibrate against actual hand first. Fight only the chosen layout."""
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
    if background and not training and len(layouts)>1:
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
