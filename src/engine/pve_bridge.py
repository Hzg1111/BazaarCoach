"""Manual PvE and owned-board reports for the in-game panel, over private stdio pipes.

The parent may request the visible encounter with "refresh <key>" or quit
with "stop". There is no command path back to the game, model or network.
"""
import argparse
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
import hero_hp
from card_stats import _record
import placements
import simulation


def _idle():
    return dict(key="", session="", seq=0, day=0, hour=0, status="idle",
                mode="", targetHp=0, stale=False, samples=0, tested=0,
                message="等待野怪选项或可调整的阵容", rows=[])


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
    # A heartbeat updates the timestamp without changing the committed layout.
    payload = dict(state)
    if payload.get("source") == "coach_snapshot":
        payload.pop("t", None)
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


def _formation_info(info):
    target = hero_hp.estimate(info["day"])["hp"]
    rows = [dict(index=i, name=name, win=-1, best=-1, samples=0, wins=0, hp=target,
                 recommended=i == 1, damage=-1, seconds=-1, kills=0, metric="待测",
                 board="", reason="", moves="")
            for i, name in enumerate(("原位", "仅换位", "仓库换阵"), 1)]
    return dict(info, mode="formation", targetHp=target, rows=rows, message="可比较当前持有的阵容")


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


def _formation_summary(info, result):
    """Only compare held boards with validated, same-seed benchmark results."""
    data, damage = result.get("comparison") or {}, result.get("damage") or {}
    samples = data.get("samples", 0)
    if (result.get("mode") != "stress" or not data.get("formation_review")
            or not samples or samples != result.get("samples") or damage.get("error")
            or damage.get("hp") != info["targetHp"]):
        raise ValueError("同日估血靶复测不完整，暂不推荐调整")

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
        return row["kills"], -row["seconds"] if row["kills"] else row["damage"]

    base = data.get("base")
    if not valid(base) or base.get("id") != 0:
        raise ValueError("原位缺少完整的战斗对照，暂不推荐调整")
    groups = {g["name"]: g for g in data["groups"]}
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
                row.update(metric="未核实" if missing else "无候选",
                           reason="未获得完整复测" if missing else "本次未找到可行的替代方案")
                continue
            # Do not promote faster target kills that cost reference fights.
            safe = [r for r in choices if r["wins"] >= base["wins"] and output(r) >= output(base)]
            stable = [r for r in safe if r.get("stable") is True]
            pick = max(stable or safe or choices, key=lambda r: (output(r), r["wins"]))
        if pick is base or (pick.get("stable") is True and pick["wins"] >= base["wins"]
                            and output(pick) > output(base)):
            candidates[row["index"]] = pick
        kills, seconds, dealt = pick["kills"], pick["seconds"], pick["damage"]
        metric = f"击杀 {seconds:g} 秒" if kills else f"伤害 {dealt:g}"
        parts = [f"击杀 {kills}/{samples} 场", f"场均伤害 {dealt:g}" if kills else "30 秒未击杀"]
        if pick is not base:
            if kills != base["kills"]:
                parts.append(f"击杀 {kills-base['kills']:+d} 场")
            elif kills and seconds != base["seconds"]:
                diff = base["seconds"] - seconds
                parts.append(f"比原位{'快' if diff > 0 else '慢'} {abs(diff):g} 秒")
            elif not kills and dealt != base["damage"]:
                parts.append(f"伤害 {dealt-base['damage']:+g}")
            if pick["wins"] < base["wins"]:
                parts.append("参考野怪胜场下降")
            elif output(pick) > output(base) and pick.get("stable") is not True:
                parts.append("提升不够稳定，保留原位")
        moves = "  →  ".join(label + " " + "、".join(pick[k])
                              for k, label in (("off", "下"), ("on", "上")) if pick.get(k))
        row.update(board=pick["board"], moves=moves, metric=metric, reason=" · ".join(parts),
                   samples=samples, kills=kills, seconds=seconds if kills else -1, damage=dealt)
    # On ties keep the current position, then prefer moving to swapping items.
    leader = max(candidates, key=lambda i: output(candidates[i]))
    rows[leader-1]["recommended"] = True
    equipment = f" · {damage['items']} 件模拟装备" if damage.get("items") else ""
    notes = [f"同日估血 {info['targetHp']}{equipment} · 无防御靶 · 仅比较输出"]
    notes += [w for w in result.get("warnings") or [] if "本机野怪压力测试" not in w]
    return dict(info, status="ready", rows=rows, samples=samples,
                tested=result["tested"], message=" · ".join(notes)[:125])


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
                   best=base["win_pct"], reason=entry.get("reason") or "保留原位")
        # Only the engine's paired comparison may recommend a different board.
        chosen = results.get(entry.get("recommended"))
        if not chosen or not _usable(chosen):
            row["reason"] = "推荐结果未核实，暂不建议调整"
        elif chosen["id"]:
            row.update(best=chosen["win_pct"], board=chosen["board"])
        elif not any(r.get("wins") for r in results.values() if _usable(r)):
            row["reason"] = "有效复测未见胜局，风险高"
    warnings = result.get("warnings") or []
    return dict(info, status="ready", rows=rows, samples=result["samples"],
                tested=result["tested"], message=" · ".join(warnings)[:125] or "模拟完成")


class Bridge:
    """One current event, one worker. All presentation changes stay on the poller."""
    def __init__(self, path, session):
        self.path = path
        self.session = session
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.task = None
        self.event = self.token = self.requested = self.stamp = None
        self.dragging = False
        self.expires = 0
        self.info = self.output = _idle()

    def _cancel(self):
        if self.task:
            cancel, future = self.task
            cancel.set()
            future.cancel()
            self.task = None

    def close(self):
        self._cancel()
        self.pool.shutdown(wait=True, cancel_futures=True)
        battle_engine.close_idle_worker()

    def _run(self, state, event, cancel, refine, formation):
        def current():
            if cancel.is_set():
                return False
            try:
                latest = _snapshot(self.path, self.session)
                return _event(latest, check_board=False) == event
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                return False
        options = dict(limit=64, samples=64, seed=75613) if refine else simulation.DEFAULTS
        return simulation.simulate(state, **options, formation_review=formation, current=current)

    def _observe(self):
        stamp = _read_frame_file(self.path.stat).st_mtime_ns
        if stamp == self.stamp and self.expires - 17 <= time.time() <= self.expires:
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
            self.stamp = stamp
            return
        if token != self.token:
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
            self._observe()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._cancel()
            self.event = self.token = self.requested = self.stamp = None
            self.dragging = False
            self.info = self.output = _idle()
        if self.info["status"] != "info":
            return self.output
        if self.dragging:
            return dict(self.output, stale=True, message="等待物品落位")
        if command == "refresh " + self.info["key"] and not self.task:
            refine = self.requested == self.token and self.output["status"] == "ready"
            if refine and self.output["samples"] >= 64:
                return dict(self.output, seq=self.state["seq"])
            self.requested = self.token
            cancel = Event()
            formation = self.info["mode"] == "formation"
            self.task = cancel, self.pool.submit(self._run, self.state, self.event,
                                                 cancel, refine, formation)
            if not refine:
                self.output = dict(self.info, status="running",
                                   message="正在比较阵容和站位" if formation else "正在模拟当前野怪")
        elif self.task and self.task[1].done():
            _, future = self.task
            self.task = None
            try:
                self.output = _summary(self.info, future.result())
            except Exception as exc:
                # Never put a traceback, file path or malformed engine response on the HUD.
                reason = str(exc)[:90] if isinstance(exc, ValueError) else "模拟器暂不可用，请重试"
                if self.output["status"] == "ready":
                    self.output = dict(self.output, message="保留初测 · " + reason)
                else:
                    self.output = dict(self.info, status="error", message=reason)
        if self.task and self.output["status"] == "ready":
            return dict(self.output, status="running", seq=self.state["seq"],
                        stale=self.requested != self.token, message="每套复测 64 场")
        return dict(self.output, seq=self.state["seq"],
                    stale=bool(self.requested and self.requested != self.token))


def serve(path, session):
    commands = Queue()

    def read_commands():
        try:
            for line in sys.stdin:
                if line.strip() == "stop":
                    break
                if line.startswith("refresh ") and len(line) <= 270:
                    commands.put(line.strip())
        finally:
            commands.put("stop")  # EOF also covers an abnormal parent exit.

    stream = sys.stdout
    bridge = Bridge(path, session)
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
                if data != previous or command:
                    print(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                          file=stream, flush=True)
                    previous = data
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
