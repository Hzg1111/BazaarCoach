"""Manual PvE and owned-board reports for the in-game panel, over private stdio pipes.

The parent requests a simulation with "refresh <key> [limit=N]" or a targeted
review with "refresh <key> review=<report id>:<row index>". A numeric
argument instead moves the HP threshold on the cached report. Quit with
"stop". There is no command path back to the game, model or network.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from hashlib import blake2s
import json
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sys
from threading import Event, Thread
import time

import battle_engine
import client_text
import damage_timeline
import hero_hp
from card_stats import _record
import placements
from reference_probe import ReferenceCache
import simulation
import shop_compare
import review_trials


_LIMITS = {f"limit={n}": n for n in (24, 32, 64, 128, 256, 512)}
_TIERS = {"Bronze": "铜", "Silver": "银", "Gold": "金", "Diamond": "钻", "Legendary": "传"}
_ENCHANTS = {"Deadly": "致命", "Fiery": "烈焰", "Golden": "黄金", "Heavy": "沉重",
             "Icy": "冰冻", "Mossy": "苔藓", "Obsidian": "黑曜石", "Radiant": "光耀",
             "Restorative": "恢复", "Shielded": "护盾", "Shiny": "闪亮", "Toxic": "剧毒",
             "Turbo": "加速", "None": "", None: ""}


def _idle():
    return dict(key="", session="", seq=0, day=0, hour=0, status="idle",
                mode="", targetHp=0, stale=False, samples=0, limit=0, tested=0, rosters=0,
                message="等待野怪选项或可调整的阵容", rows=[])


def _counts(result):
    """A search cap, distinct layouts and distinct sets of cards can all differ."""
    return dict(limit=result.get("limit", 0), tested=result["tested"],
                microTested=result.get("microTested", 0), microTotal=result.get("microTotal", 0),
                boardStart=result.get("boardStart", 0), boardEnd=result.get("boardEnd", 9),
                rosters=result.get("rosters", result["tested"]))


def _short(name, size):
    text = "".join(name.split())
    if len(text) <= size or text.isascii():
        return text[:size]
    return text[:size//2] + text[-(size-size//2):]


def _layout(result, pick):
    """A single list describes both boards. Missing cells are empty, -1 is stash."""
    cards = []
    for item in result.get("layouts", {}).get(pick["id"], ()):
        cards.append(dict(item, short=_short(item["name"], 4),
                          tier=_TIERS.get(item["tier"], ""),
                          enchant=_ENCHANTS.get(item["enchant"], item["enchant"])))
    names = Counter(c["short"] for c in cards)
    tiers = Counter((c["short"], c["tier"]) for c in cards)
    enchants = Counter((c["short"], c["enchant"]) for c in cards)
    for card in cards:
        name, tier, enchant = card["short"], card["tier"], card["enchant"]
        if names[name] == 1:
            continue
        if tier and tiers[name, tier] == 1:
            card["short"] = tier + _short(name, 3)
        elif enchant and enchants[name, enchant] == 1:
            card["short"] = enchant[0] + _short(name, 3)
        else:
            # Identical copies can move independently. Keep the original socket
            # on both labels so a swap is visible even when the names match.
            suffix = ("店" if card.get("purchased") else "仓" if card["from"] < 0 else "") + str(card["source"])
            card["short"] = _short(name, 4-len(suffix)) + suffix
    return cards


def _read_frame_file(read):
    # Windows can briefly report a missing name or a sharing conflict during
    # replacement. Retry both stat and open on this background reader only.
    for attempt in range(3):
        try:
            return read()
        except OSError as exc:
            transient = isinstance(exc, FileNotFoundError) or getattr(exc, "winerror", None) in (32, 33)
            if not transient or attempt == 2:
                raise
            time.sleep(.002)


def _snapshot(path, session):
    state = json.loads(_read_frame_file(lambda: path.read_text(encoding="utf-8-sig")))
    if (not isinstance(state, dict) or state.get("demo")
            or state.get("session") != session
            or type(state.get("t")) is not int or not -2 <= time.time() - state["t"] / 1000 <= 15):
        raise ValueError("快照过期或会话不匹配")
    return state


def _token(state):
    # Transport sequence and capture time cannot change a battle. Keep card
    # order, skills, counters, tags and all attributes in the fingerprint.
    payload = dict(state)
    if payload.get("source") == "coach_snapshot":
        payload.pop("t", None)
        payload.pop("seq", None)
    return blake2s(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode(),
                   digest_size=10).hexdigest()


def _usable(row):
    pct = row.get("win_pct")
    return (not row.get("unsupported") and "error" not in row
            and type(pct) in (int, float) and 0 <= pct <= 100)


def _settled(state):
    """A transition can leave one card floating between hand and stash."""
    selection = state["state"]["selection"]
    offered = set(selection)
    if (len(offered) != len(selection) or not all(isinstance(k, str) and k for k in offered)
            or not state["player"]["hero"]
            or not all(type(state["run"][k]) is int for k in ("day", "hour"))):
        return False
    seen = set()
    for card in state["cards"]:
        key = card.get("id")
        kind = card.get("type")
        if key not in offered and card.get("owner") != "player":
            continue
        if not isinstance(key, str) or not key or key in seen or not card.get("name") or not kind:
            return False
        seen.add(key)
        if kind in ("Item", "Skill", "SocketEffect") and not card.get("tier"):
            return False
        if (kind == "Item" and key not in offered
                and (card.get("section") not in ("Hand", "Stash") or placements._slot(card) is None)):
            return False
    if not offered <= seen:
        return False
    space = placements.space_available(state)
    return "used" in space and "stash_free" in space


def _event(state, *, check_board=True):
    """Identity is independent of board sockets, owned cards and balance."""
    page = state.get("state") or {}
    if (state.get("source") != "coach_snapshot" or state.get("demo")
            or type(state.get("seq")) is not int or state["seq"] < 1
            or page.get("name") not in ("Choice", "Encounter", "Loot", "LevelUp")
            or not page.get("selection") or (check_board and not _settled(state))):
        return None
    by_id = {c["id"]: c for c in state["cards"] if c.get("id") in page["selection"]}
    if not all(k in by_id for k in page["selection"]):
        return None
    offered = [by_id[k] for k in page["selection"]]
    if check_board:
        attrs = state["player"]["attributes"]
        hp = attrs.get("HealthMax") or attrs.get("Health")
        if (type(hp) is not int or hp <= 0 or state["run"]["day"] < 1
                or not any(c.get("type") == "Item" and c.get("owner") == "player"
                           and c.get("section") in ("Hand", "Stash")
                           and c.get("id") not in by_id for c in state["cards"])):
            return None
    identity = [state["session"], state["run"], state["player"]["hero"], page,
                [(c["id"], c["type"], c.get("template")) for c in offered]]
    return blake2s(json.dumps(identity, sort_keys=True).encode(), digest_size=12).hexdigest()


def _formation_info(info, target=None):
    default = hero_hp.training_hp(info["day"])
    if target is None:
        target = default
    rows = [dict(index=i, name=name, win=-1, best=-1, samples=0, wins=0, hp=target,
                 recommended=i == 1, damage=-1, seconds=-1, kills=0, metric="待测",
                 board="", reason="", moves="")
            for i, name in enumerate(("原位", "仅换位", "仓库换阵"), 1)]
    return dict(info, mode="formation", targetHp=target, autoHp=default, rows=rows, message="可比较当前持有的阵容")


def _information(state, key):
    """Look up just HP and name. Never substitute a different day's preset."""
    rows = []
    page = state["state"]["selection"]
    cards = {c["id"]: c for c in state["cards"] if c.get("type") == "CombatEncounter"}
    info = dict(_idle(), key=key, session=state["session"], seq=state["seq"],
                day=state["run"]["day"], hour=state["run"]["hour"], status="info")
    if not any(uid in cards for uid in page):
        return _formation_info(info)
    for index, uid in enumerate(page, 1):
        card = cards.get(uid)
        if not card:
            continue
        preset = _record(card.get("template"))
        kind = preset.get("CombatantType") or {}
        if preset and (kind.get("$type") != "TCombatantMonster" or kind.get("Level") == 0):
            continue  # Includes the end-of-day PvP placeholder.
        enemy = _record(kind.get("MonsterTemplateId"), monster=True)
        hp = (enemy.get("Player") or {}).get("Attributes", {}).get("HealthMax")
        known = type(hp) is int and hp > 0
        name = client_text.lookup(card).get("name") or card["name"]
        rows.append(dict(index=index, name=name, preset_hp=hp if known else 0, hp=0, win=-1, best=-1,
                         wins=0, samples=0, board="", reason="" if known else "未核实野怪预设"))
    if not rows:
        return _idle()
    info.update(mode="pve", message="可模拟当前野怪",
                rows=sorted(rows, key=lambda r: (r["index"] != 3, r["index"])))
    if not any(r["preset_hp"] for r in rows):
        info.update(status="error", message="缺少野怪预设，暂不估算胜率")
    return info


def _formation_summary(info, result, selected=None):
    """Only compare held boards with validated, same-seed benchmark results."""
    data, damage = result.get("comparison") or {}, result.get("damage") or {}
    samples = data.get("samples", 0)
    if (result.get("mode") != "stress" or not data.get("formation_review")
            or not samples or samples != result.get("samples") or damage.get("error")
            or damage.get("hp") != info["targetHp"]):
        raise ValueError("当前血量的复测不完整，暂不推荐调整")

    def valid(row):
        if not row or row.get("unsupported") or row.get("error") or not row.get("board"):
            return False
        kills, seconds = row.get("kills"), row.get("seconds")
        return (type(kills) is int and 0 <= kills <= samples
                and type(row.get("wins")) is int and 0 <= row["wins"] <= data["n"]
                and type(row.get("damage")) in (int, float)
                and math.isfinite(row["damage"]) and row["damage"] >= 0
                and (not kills or type(seconds) in (float, int) and 0 <= seconds <= 30))

    def output(row):
        # Overkill is not a speed gain. Damage ranks only nonlethal trials.
        return row["kills"], -row.get("profile_ms", row["seconds"] * 1000) if row["kills"] else row["damage"]

    base = data.get("base")
    if not valid(base) or base.get("id") != 0:
        raise ValueError("原位缺少完整的战斗对照，暂不推荐调整")
    def tradeoff(pick):
        # Saturated references cannot price the loss of the last control item.
        # Keep the faster option visible without inferring PvP value from DPS.
        return pick.get("lostControl") and pick["wins"] == base["wins"] == data["n"]
    groups = {g["name"]: g for g in data["groups"]}
    projected = result.get("basisHp",info["targetHp"]) != info["targetHp"]
    measured = projected and damage_timeline.requires_battle(data)
    verb = "达标" if projected and not measured else "击杀"
    rows, candidates = [], {}
    for src in info["rows"]:
        row = dict(src, recommended=False)
        rows.append(row)
        name = row["name"]
        if row["index"] == 1:
            pick = base
        else:
            group = groups.get(name, {})
            choices = [group[k] for k in ("fast", "best") if valid(group.get(k))]
            if not choices:
                missing = data.get("review_counts", {}).get(name)
                if name == "仅换位" and missing == 0:
                    row.update(metric="无需换位", reason="这次没有找到能改变战斗结果的换位")
                else:
                    row.update(metric="未核实" if missing else "无候选",
                               reason="未获得完整复测" if missing else "本次未找到可行的替代方案")
                continue
            # Do not promote faster target kills that cost reference fights.
            safe = [r for r in choices if r["wins"] >= base["wins"] and output(r) >= output(base)]
            stable = [r for r in safe if r.get("stable") is True and not tradeoff(r)]
            perfect = [r for r in choices if r["kills"] == samples] if result.get("_seeking") else []
            pick = max(perfect or stable or safe or choices, key=lambda r: (output(r), r["wins"]))
        if pick is base or (pick.get("stable") is True and not tradeoff(pick) and pick["wins"] >= base["wins"]
                            and output(pick) > output(base)):
            candidates[row["index"]] = pick
        if selected is not None:
            selected[name] = pick
        if "_boards" in result:
            row["_layoutId"] = pick["id"]
        if "cached_curve" in pick:
            row["curve"] = pick["cached_curve"]
        kills, seconds, dealt = pick["kills"], pick["seconds"], pick["damage"]
        metric = f"{verb} {seconds:g} 秒" if kills else f"伤害 {dealt:g}"
        parts = [f"{verb} {kills}/{samples} 场", f"场均伤害 {dealt:g}" if kills else f"30 秒未{verb}"]
        if pick is not base:
            if "profile_ms" in pick and kills == base["kills"] and kills:
                gain = (base["profile_ms"] - pick["profile_ms"]) / 1000
                if abs(gain) >= .01:
                    row["gain"] = f"五档平均{'快' if gain > 0 else '慢'} {abs(gain):.2f} 秒"
                    parts.insert(0, row["gain"])
            if kills != base["kills"]:
                parts.append(f"{verb} {kills-base['kills']:+d} 场")
            elif kills and seconds != base["seconds"]:
                diff = base["seconds"] - seconds
                parts.append(f"比原位{'快' if diff > 0 else '慢'} {abs(diff):g} 秒")
            elif not kills and dealt != base["damage"]:
                parts.append(f"伤害 {dealt-base['damage']:+g}")
            if tradeoff(pick):
                row["reasonCode"] = "risk"
                parts.insert(0, "换阵失去"+pick["lostControl"]+"，两套打参考怪都全胜，仅作对照")
            elif pick["wins"] < base["wins"]:
                row["reasonCode"] = "risk"
                parts.append("参考野怪胜场下降")
            elif output(pick) > output(base) and pick.get("stable") is not True:
                row["reasonCode"] = "uncertain"
                parts.append("提升不够稳定，保留原位")
        moves = "  →  ".join(label + " " + "、".join(pick[k])
                              for k, label in (("off", "下"), ("on", "上")) if pick.get(k))
        row.update(board=pick["board"], layout=_layout(result, pick),
                   moves=moves, metric=metric, reason=" · ".join(parts),
                   samples=samples, kills=kills, seconds=seconds if kills else -1, damage=dealt)
    # On ties keep the current position, then prefer moving to swapping items.
    leader = max(candidates, key=lambda i: output(candidates[i]))
    rows[leader-1]["recommended"] = True
    equipment = f" · {damage['items']} 件模拟装备" if damage.get("items") else ""
    label = ("联动已复算" if measured else "参考血线") if projected else (
        "同日估血" if info.get("autoHp") == info["targetHp"] else "自选靶血")
    notes = [f"{label} {info['targetHp']}{equipment} · 无防御靶 · 仅比较输出"]
    if "profile_ms" in base:
        notes.insert(0, f"按 {info['targetHp']}～{2 * info['targetHp']} 血五档综合推荐")
    notes += [w for w in result.get("warnings") or [] if "本机野怪压力测试" not in w]
    return dict(info, status="ready", rows=rows, samples=samples, basisHp=result.get("basisHp", info["targetHp"]),
                healthReplayed=measured, showMessage=any("本机野怪压力测试" not in w for w in result.get("warnings", [])),
                message=" · ".join(notes)[:125], **_counts(result))


def _cache_formation(info, result):
    """Keep only the displayed lineups and full seed traces in this process."""
    selected = {}
    report = _formation_summary(info, result, selected)
    result.pop("_fit",None)
    if result.get("shop"):
        report["shop"] = result["shop"]
    samples = report["samples"]
    if not all(damage_timeline.validate(pick.get("timelines"), samples) for pick in selected.values()):
        report["message"] = "延长模拟数据不完整，只显示原始成绩"
        return report, None
    groups = []
    for row in report["rows"]:
        pick = selected.get(row["name"])
        if pick is None:
            continue
        row["curve"] = pick["cached_curve"] = damage_timeline.curve(pick["timelines"])
        if row["index"] != 1:
            groups.append(dict(name=row["name"], fast=pick, best=pick))
    frozen = dict(result["comparison"], groups=groups)
    if not damage_timeline.requires_battle(frozen):
        result.pop("_packet", None)
    return report, dict(result, comparison=frozen, basisHp=info["targetHp"])


def _summary(info, result):
    if info.get("mode") == "formation":
        return _formation_summary(info, result)
    if result.get("mode") != "pve" or not result.get("samples"):
        raise ValueError("缺少当前野怪的对战结果")
    reports = {entry["index"]: entry for entry in result["reports"]}
    rows = []
    for original in info["rows"]:
        row = original.copy()
        rows.append(row)
        entry = reports.get(row["index"])
        if not entry or not row["preset_hp"] or row["preset_hp"] != entry.get("preset_hp"):
            row["reason"] = "未核实野怪预设"
            continue
        row["estimate"] = entry.get("estimate", "")
        if type(entry.get("hp")) is int and entry["hp"] > 0:
            row["hp"] = entry["hp"]
        results = {r["id"]: r for r in entry["results"]}
        base = results.get(0) or {}
        if not _usable(base):
            effects = "、".join(map(str, base.get("unsupported") or ()))
            row["reason"] = ("未覆盖 " + effects[:55] if effects else
                             base.get("error") or "原位结果不完整")
            continue
        if not row["hp"]:
            row["reason"] = "开战生命未能核实"
            continue
        row.update(win=base["win_pct"], wins=base["wins"], samples=result["samples"],
                   reasonCode=entry.get("reasonCode", ""),
                   best=base["win_pct"], reason=entry.get("reason") or "保留原位")
        row["combatXp"] = entry.get("combatXp")
        row["originalPve"] = review_trials.progress_info(base.get("pve"), row["combatXp"], base["wins"])
        row["pve"] = row["originalPve"]
        # Only the engine's paired comparison may recommend a different board.
        chosen = results.get(entry.get("recommended"))
        if not chosen or not _usable(chosen):
            row["reasonCode"] = "unverified"
            row["reason"] = "推荐结果未核实，暂不建议调整"
        else:
            row["layout"] = _layout(result, chosen)
            row["pve"] = review_trials.progress_info(chosen.get("pve"), row["combatXp"], chosen["wins"])
            if "_boards" in result:
                row.update(_layoutId=chosen["id"], bestWins=chosen["wins"])
            if chosen["id"]:
                row.update(best=chosen["win_pct"], board=chosen["board"])
            elif not any(r.get("wins") for r in results.values() if _usable(r)):
                row["reason"] = "有效复测未见胜局，风险高"
    warnings = result.get("warnings") or []
    return dict(info, status="ready", rows=rows, samples=result["samples"], showMessage=bool(warnings),
                message=" · ".join(warnings)[:125] or "模拟完成", **_counts(result))


class Bridge:
    """One current event, one worker. All presentation changes stay on the poller."""
    def __init__(self, path, session, wake=None):
        self.path = path
        self.session = session
        self.wake = wake
        self.report_id = 0
        self.reviews = review_trials.Reviews()
        self.review = None
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.task = None
        self.validation = None
        self.projecting = None
        self.projections = {}
        self.references = None
        self.event = self.token = self.requested = self.stamp = None
        self.dragging = False
        self.expires = 0
        self.cached = None
        self.info = self.output = _idle()

    def _cancel(self):
        self._stop_validation()
        self.reviews = review_trials.Reviews()
        self.review = None
        self.cached = None
        self.references = None
        self.projections.clear()
        self._stop_projection()
        if self.task:
            cancel, future, _, _ = self.task
            cancel.set()
            future.cancel()
            self.task = None

    def _submit(self, fn, *args):
        future = self.pool.submit(fn, *args)
        if self.wake is not None:
            future.add_done_callback(lambda _: self.wake())
        return future

    def _stop_validation(self):
        if self.validation is not None:
            _, cancel, _, future = self.validation
            cancel.set()
            future.cancel()
            self.validation = None

    def _validate(self, state, token, request, cancel, progress):
        def current():
            if cancel.is_set():
                return False
            try:
                return _token(_snapshot(self.path, self.session)) == token
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                return False
        def publish(n):
            progress[0] = n
            if self.wake:
                self.wake()
        return review_trials.verify(state, request, current, progress=publish)

    def _with_validation(self):
        """Publish a ready report first. Only one extra monster can run at a time."""
        if (self.output["status"] != "ready" or self.output["mode"] != "pve"
                or self.requested != self.token or self.dragging):
            self._stop_validation()
            return self.output
        if self.validation is not None:
            req, _, _, future = self.validation
            if future.done():
                self.validation = None
                # Old packets may still be held by the stdout change detector.
                updated = dict(self.output, rows=[dict(r) for r in self.output["rows"]])
                try:
                    self.reviews.apply(updated, req, future.result())
                except Exception:
                    row = next(r for r in updated["rows"] if r["index"]==req.index)
                    row["auditFailed"] = True
                self.output = updated
        pending = [r["index"] for r in self.output["rows"]
                   if r.get("samples")==simulation.DEFAULTS["samples"] and r.get("review")=="verify"
                   and not r.get("audit") and not r.get("auditFailed")]
        if not pending:
            return self.output
        if self.validation is None:
            # The HUD opens on the third option. Finish it before either other
            # one. A foreground action can interrupt at the next small batch.
            req = self.reviews.request(self.output, 3 if 3 in pending else pending[0])
            if not req:
                return self.output
            cancel, progress = Event(), [0]
            future = self._submit(self._validate, self.state, self.token, req, cancel, progress)
            self.validation = req, cancel, progress, future
        req, _, progress, _ = self.validation
        return dict(self.output, rows=[
            dict(r, verifying=progress[0] if r["index"]==req.index else -1,
                 verifyTotal=review_trials.TRIALS) if r["index"] in pending else r
            for r in self.output["rows"]])

    def _stop_projection(self):
        if self.projecting is not None:
            future, cancel, _, _ = self.projecting
            cancel.set()
            future.cancel()
            self.projecting = None

    @staticmethod
    def _project(result, hp, auto, cancel):
        # The saved request includes the original inventory and calibration.
        # A sale on the same page must not silently change this old report.
        with battle_engine.worker(result["_packet"], [], timeout=60) as execute:
            def run(batch):
                if cancel.is_set():
                    raise battle_engine.Superseded("血线已变化")
                return execute(batch)
            return damage_timeline.reproject(result["comparison"], hp, run=run,
                                            seed=result["seed"]+1013904223, auto=auto)

    def _show_target(self, hp, serial, comparison):
        info = dict(self.info, targetHp=hp, rows=[dict(row, hp=hp) for row in self.info["rows"]])
        result = dict(self.cached, comparison=comparison, damage=dict(self.cached["damage"], hp=hp))
        report = _formation_summary(info, result)
        if hp == self.cached["basisHp"] and self.cached.get("shop"):
            report["shop"] = self.cached["shop"]
        self.reviews.bind(report, result.get("_boards"))
        report["reportId"] = self.report_id
        if serial:
            report["targetRequest"] = serial
        self.info, self.output = info, report

    def _target(self, hp, serial):
        self._stop_projection()
        original = self.cached["comparison"]
        if hp == self.cached["basisHp"]:
            comparison = original
        elif hp in self.projections:
            comparison = self.projections[hp]
        elif damage_timeline.requires_battle(original):
            cancel = Event()
            future = self._submit(self._project, self.cached, hp, hp == self.info["autoHp"], cancel)
            self.projecting = future, cancel, hp, serial
            return
        else:
            comparison = damage_timeline.reproject(original, hp, auto=hp == self.info["autoHp"])
        self._show_target(hp, serial, comparison)

    def close(self):
        self._cancel()
        self.pool.shutdown(wait=True, cancel_futures=True)
        battle_engine.close_idle_worker()

    def _run(self, state, event, cancel, refine, target_hp, limit, references, review=None):
        def current():
            if cancel.is_set():
                return False
            try:
                latest = _snapshot(self.path, self.session)
                return (_event(latest, check_board=False) == event and
                        (not review or _token(latest) == _token(state)))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                return False
        if review and review.verify:
            return review_trials.verify(state, review, current)
        options = dict(limit=limit, samples=64, seed=75613) if refine else dict(simulation.DEFAULTS, limit=limit)
        if review:
            options.update(seed=review.seed, retry=dict(index=review.index, board=review.board,
                                                        seed=review.seed, missed=review.missed))
        result = simulation.simulate(state, **options, formation_review=target_hp is not None,
                                     probe_seed=options["seed"] if review else 75613 if target_hp is not None else None,
                                     cache=references, retain_packet=True, timeout=180 if limit>=256 else 90,
                                     target_hp=target_hp, current=current, timeline=target_hp is not None)
        if review:
            result["_seeking"] = True
        # Seeking a new formation replaces the report. Compare the store on
        # the same seeds and sample count instead of losing its tab.
        if target_hp and (stock := shop_compare.offers(state)):
            try:
                if not current():
                    raise battle_engine.Superseded("局面已变化")
                result["shop"] = shop_compare.compare(state,result,target_hp,current,_layout)
            except battle_engine.Superseded:
                raise
            except (ValueError,KeyError,TypeError,OSError):
                result["shop"] = shop_compare.panel(stock,result,"商店对比失败")
        return dict(result, limit=result.get("limit", limit))

    def _observe(self, active=False):
        stamp = _read_frame_file(self.path.stat).st_mtime_ns
        # A hidden, completed HUD stops capturing for up to 15 s. Its previous
        # heartbeat can already be 5 s old. Never compute from an expired input.
        grace = 6 if not active and self.output["status"] == "ready" and not self.task and not self.projecting else 0
        if stamp == self.stamp and self.expires - 17 <= time.time() <= self.expires + grace:
            return
        state = _snapshot(self.path, self.session)
        self.expires = state.get("t", 0) / 1000 + 15
        if not self.expires - 17 <= time.time() <= self.expires:
            raise ValueError("快照过期")
        token = _token(state)
        # Some moves have an intermediate snapshot with a card off its socket.
        # Preserve the last report only when the full selection is still identical.
        self.dragging = bool(self.event and not _settled(state)
                             and _event(state, check_board=False) == self.event)
        if self.dragging:
            self._stop_validation()
            self.stamp = stamp
            return
        if token != self.token:
            self._stop_validation()
            event = _event(state)
            if event != self.event:
                self._cancel()
                self.requested = None
                # Even a re-opened page with the same IDs needs a fresh click.
                key = f"{event}-{state['seq']}" if event else ""
                info = _information(state, key) if event else _idle()
                self.info = self.output = info
                self.event = event
        self.token, self.state = token, state
        self.stamp = stamp

    def poll(self, command=""):
        try:
            self._observe(bool(command))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._cancel()
            self.event = self.token = self.requested = self.stamp = None
            self.dragging = False
            self.info = self.output = _idle()
        if self.info["status"] != "info":
            return self.output
        request = "refresh " + self.info["key"]
        formation = self.info["mode"] == "formation"
        target = self.info["targetHp"] if formation else None
        argument = command[len(request) + 1:] if command.startswith(request + " ") else ""
        if formation and self.cached is not None and not self.task and argument:
            match = re.fullmatch(r"([1-9][0-9]{2,5})(?: ([1-9][0-9]{0,9}))?", argument)
            if match and int(match[1]) <= hero_hp.MAX_TARGET:
                self._target(int(match[1]), int(match[2] or 0))
        if self.projecting:
            future, _, hp, serial = self.projecting
            if not future.done():
                return dict(self.output, status="running", targetPending=True,
                            stale=self.dragging or self.requested != self.token,
                            message="正在按新血量计算联动效果")
            self.projecting = None
            try:
                comparison = future.result()
                self._show_target(hp, serial, comparison)
                if len(self.projections) >= 6:
                    del self.projections[next(iter(self.projections))]
                self.projections[hp] = comparison
            except Exception:
                self.output = dict(self.output, showMessage=True, targetFailed=serial,
                                   message="新血量复测失败，显示上次结果")
        if self.dragging:
            return dict(self.output, stale=True, status="running" if self.task else self.output["status"],
                        message="等待物品落位")
        limit = _LIMITS.get(argument)
        review = None
        match = re.fullmatch(r"review=([1-9][0-9]{0,8}):([1-3])", argument)
        if match and not self.task and self.output["status"] == "ready":
            if int(match[1]) == self.report_id and self.requested == self.token:
                review = self.reviews.request(self.output, int(match[2]))
            if not review:
                return dict(self.output, stale=self.requested != self.token, showMessage=True,
                            message="战报或牌面已变化，请重新模拟", reviewError=True)
            limit = self.output["limit"]
        if (command == request or limit is not None) and not self.task:
            # Legacy requests increase search breadth on refinement. An explicit
            # cap stays fixed, even when very few distinct boards were legal.
            ready = self.output["status"] == "ready"
            refine = (ready and self.requested == self.token
                      and (limit is None or limit == self.output["limit"]))
            if not review and refine and self.output["samples"] >= 64 and self.output.get("basisHp") == target:
                return dict(self.output, seq=self.state["seq"])
            if limit is None:
                limit = 64 if refine else simulation.DEFAULTS["limit"]
            self._stop_validation()
            cancel = Event()
            if not self.references or self.references[0] != self.token:
                self.references = self.token, ReferenceCache()
            self.review = review
            future = self._submit(self._run, self.state, self.event, cancel, refine, target, limit,
                                  None if review else self.references[1], review)
            # Commit the new board token only with a valid replacement. A failed
            # retry after a sale must leave the old report visibly stale.
            self.task = cancel, future, self.token, refine
            if not ready:
                self.output = dict(self.info, status="running", limit=limit)
        elif self.task and self.task[1].done():
            _, future, token, _ = self.task
            self.task = None
            active, self.review = self.review, None
            try:
                result = future.result()
                if active and token != self.token:
                    return dict(self.output, stale=True)
                if active and active.verify:
                    self.reviews.apply(self.output, active, result)
                    self.output["focus"] = active.index
                else:
                    if formation:
                        updated, self.cached = _cache_formation(self.info, result)
                        self.projections.clear()
                    else:
                        updated = _summary(self.info, result)
                    if self.requested != token:
                        self.reviews = review_trials.Reviews()
                    self.reviews.bind(updated, result.get("_boards"), active.index if active and not formation else None)
                    if active and not formation:
                        prior = {r["index"]: r for r in self.output["rows"]}
                        updated["rows"] = [r if r["index"] == active.index else prior[r["index"]]
                                           for r in updated["rows"]]
                    if active:
                        focus = active.index
                        if formation:
                            full = [r for r in updated["rows"] if r.get("review") == "verify"]
                            focus = next((r["index"] for r in full if r["recommended"]),
                                         full[0]["index"] if full else next(
                                             r["index"] for r in updated["rows"] if r["recommended"]))
                        updated["focus"] = focus
                        for row in updated["rows"]:
                            if row["index"] == focus:
                                row["searched"] = True
                    self.output = updated
                self.output.pop("reviewError", None)
                self.requested = token
                self.report_id += 1
                self.output["reportId"] = self.report_id
            except Exception as exc:
                # Never put a traceback, file path or malformed engine response on the HUD.
                reason = str(exc)[:90] if isinstance(exc, ValueError) else "模拟器暂不可用，请重试"
                if self.output["status"] == "ready":
                    self.output = dict(self.output, showMessage=True, message="保留上次战报 · " + reason,
                                       reviewError=bool(active))
                else:
                    self.output = dict(self.info, status="error", message=reason)
        if self.task:
            _, _, token, refine = self.task
            phase = ("verify" if self.review.verify else "seek") if self.review else ""
            message = {"verify": "正在验证所选站位", "seek": "正在比较新组合"}.get(
                phase, "正在复测" if refine else "每套初测 16 场")
            return dict(self.output, status="running", seq=self.state["seq"],
                        stale=(self.requested or token) != self.token,
                        reviewing=phase, message=message)
        return dict(self._with_validation(), seq=self.state["seq"],
                    stale=bool(self.requested and self.requested != self.token))


def serve(path, session):
    commands = Queue()

    def read_commands():
        try:
            for line in sys.stdin:
                if line.strip() == "stop":
                    break
                if line.startswith("refresh ") and len(line) <= 288:
                    commands.put(line.rstrip("\r\n"))
        finally:
            commands.put("stop")  # EOF also covers an abnormal parent exit.

    stream = sys.stdout
    bridge = Bridge(path, session, wake=lambda: commands.put(""))
    Thread(target=read_commands, daemon=True).start()
    previous = None
    try:
        # The host reserves stdout for complete JSON Lines. Even accidental
        # diagnostics in imported tools must never turn into a HUD message.
        with redirect_stdout(sys.stderr):
            # Publication is confirmed by the host before launch. An invalid
            # input frame consumes the click immediately, even during startup.
            command = ""
            while command != "stop":
                data = bridge.poll(command)
                # Snapshot heartbeats change seq only. Don't send all the graph
                # points back through Unity when the displayed report is unchanged.
                visible = dict(data, seq=0)
                if visible != previous or command:
                    print(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                          file=stream, flush=True)
                    previous = visible
                try:
                    command = commands.get(timeout=.25)
                except Empty:
                    command = ""
    except BrokenPipeError:
        pass
    finally:
        bridge.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdio", required=True, action="store_true")
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-fA-F0-9]{32}", args.session):
        parser.error("Expected a 32-digit hex session")
    path = Path(os.environ.get("BAZAARCOACH_SNAPSHOT", ""))
    if not path.is_absolute():
        parser.error("Expected an absolute BAZAARCOACH_SNAPSHOT path")
    serve(path, args.session)
