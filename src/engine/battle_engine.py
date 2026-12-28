"""Build independent sides from local data. Only the offline combat worker gets these records."""
import atexit
from contextlib import contextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
from threading import Lock, Timer

import card_stats
import client_text
import formation
import health_effects
import transforms

HOME = Path(__file__).resolve().parent / "battle"
PWSH = card_stats._ROOT / "runtime" / "pwsh" / "pwsh.exe"
WORKER = HOME / "CoachBattle.dll"
MANAGED = card_stats._DATA / "Managed"
DEPENDENCIES = ("MessagePack.Annotations", "MessagePack", "Nanoid", "BazaarGameShared")
# Only static startup code is evaluated. No paths, snapshot fields or data from
# the game are interpolated. Keep the command independent of execution policy
# for .ps1 files and avoid using the user's PowerShell profile.
_COMMAND = """
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
foreach ($name in 'MessagePack.Annotations','MessagePack','Nanoid','BazaarGameShared') {
    [void][Reflection.Assembly]::LoadFrom([IO.Path]::Combine($env:BAZAARCOACH_MANAGED, $name + '.dll'))
}
[void][Reflection.Assembly]::LoadFrom($env:BAZAARCOACH_WORKER)
[CoachBattle.Session]::Listen()
"""

_OBSERVED = card_stats._FIELDS | {"SellPrice", "PercentCooldownReduction", "FlatCooldownReduction",
                                 "Tiny", "DamageCrit", "HealCrit", "ShieldCrit", "BurnCrit",
                                 "PoisonCrit", "RegenCrit"} | {f"Quest_{n}" for n in range(1, 13)}
_RAGE = "4472da8a-26a3-4e10-bd9a-e93c2e22f19c"
_COUNTERS = {"Custom_3": "累计获得金币", "Custom_4": "累计购入武器数", "Custom_9": "累计转化试剂数"}
_GROWTH_SKILLS = {"Inexorable": "暴击", "Augmented Weaponry": "伤害", "Augmented Defenses": "护盾"}


@lru_cache(maxsize=1)
def game_mode():
    with card_stats._LOCK:
        db = card_stats._database()
        if db is None:
            raise ValueError("找不到本机 GameData.db")
        modes = [json.loads(r[0]) for r in db.execute("SELECT Data FROM game_modes")]
    mode = next((m for m in modes if m.get("InternalName") == "Base GameMode"), None)
    if not mode:
        raise ValueError("无法确认标准战斗规则")
    return {k: mode[k] for k in ("CritPercentMultiplier", "BurnDecrementByAsPercentage",
                                  "CombatSimEffectDelay", "StandardPrices", "Sandstorm")}


def player_side(state, warnings):
    attrs = state["player"]["attributes"]
    hp = attrs.get("HealthMax") or attrs.get("Health")
    if type(hp) is not int or hp < 1:
        raise ValueError("缺少己方生命值")
    selected = set(state["state"]["selection"])
    cards = []
    hand = []
    missing_ammo = False
    hand_outputs = set()
    for c in state["cards"]:
        if c.get("owner") != "player" or c["id"] in selected:
            continue
        kind = c["type"]
        if kind not in ("Skill", "Item", "SocketEffect"):
            continue
        if kind == "Item" and c.get("section") not in ("Hand", "Stash"):
            continue
        slot = re.fullmatch(r"Socket_([0-9])", str(c.get("socket")))
        if kind == "SocketEffect" and not slot:
            raise ValueError("格子效果位置缺失")
        observed = {k: v for k, v in (c.get("attributes") or {}).items()
                    if type(v) is int and k in _OBSERVED}
        # The snapshot shows the ammo *before* combat refill. Keep it separate
        # from permanent modifiers. In particular, zero is not a missing value.
        ammo = (c.get("attributes") or {}).get("Ammo")
        has_ammo = type(ammo) is int and ammo >= 0
        in_hand = kind == "Item" and c.get("section") == "Hand"
        if in_hand:
            hand.append(observed)
            missing_ammo |= not has_ammo and observed.get("AmmoMax", 0) > 0
        if not has_ammo or kind == "Skill":
            for scope, key in formation.ammo_outputs(c):
                if scope == "self" and not has_ammo:
                    observed.pop(key, None)
                elif scope == "hand" and (in_hand or kind == "Skill"):
                    hand_outputs.add(key)
        cards.append(dict(id=c["id"], template=str(c.get("template") or "").lower(),
                          type=kind, tier=c.get("tier"), name=c["name"],
                          slot=int(slot[1]) if slot else 0, tags=c.get("tags") or [],
                          enchant=None if c.get("enchant") == "None" else c.get("enchant"),
                          observed=observed))
        if has_ammo:
            cards[-1]["currentAmmo"] = ammo
        if kind == "Skill" and c["name"] in _GROWTH_SKILLS:
            # Its aura reads the accumulated counter before the opening trigger.
            # Install it before fitting the original board, never per item.
            stack = (c.get("attributes") or {}).get("Custom_1")
            if type(stack) is int and stack >= 0:
                cards[-1]["overrides"] = {"Custom_1": stack}
    if missing_ammo and hand_outputs:
        # Legacy aggregate ammo bonuses affect the field, not stored items.
        for attrs_seen in hand:
            for key in hand_outputs:
                attrs_seen.pop(key, None)
        warnings.append("旧快照缺少当前弹药，不能区分弹药加成与永久加成")
    if not any(c["type"] == "Item" for c in cards):
        raise ValueError("没有可比较的场上或仓库物品")
    if not any(c["observed"] for c in cards):
        warnings.append("未提供额外属性，按基础品质、附魔和技能计算")
    hero = state["player"]["hero"]
    if hero in ("Jules", "TheDragons") and not any(c["type"] == "SocketEffect" for c in cards):
        warnings.append("快照未提供专属格子效果，战果可能有偏差")
    keep = ("Level", "Income", "Prestige", "Gold", "Experience", "HealthRegen", "RageMax",
            "EnragedDurationMax", "GoldEarned", "GoldSpent")
    values = {k: v for k, v in attrs.items() if k in keep and type(v) is int}
    # Zero is a valid counter. A missing counter must not be inferred from an
    # item's displayed damage, gold balance or a previous run.
    values.update({k: attrs[k] for k in _COUNTERS if type(attrs.get(k)) is int and attrs[k] >= 0})
    return dict(hp=hp, hero=hero, attrs=values, cards=cards)


def _counter_refs(card, template):
    """Only inspect the equipped tier, enchantment and completed quest rewards."""
    for effect in health_effects.active_effects(card, template):
        if effect.get("ActiveIn") == "StashOnly":
            continue
        value = (effect.get("Action") or {}).get("Value") or {}
        if (isinstance(value, dict) and value.get("$type") == "TReferenceValuePlayerAttribute"
                and (value.get("Target") or {}).get("TargetMode") == "Self"
                and value.get("AttributeType") in _COUNTERS):
            yield value["AttributeType"]


def _counter_gaps(packet):
    """Protect the baseline fit and exclude only affected stash alternatives."""
    player, layouts = packet["player"], packet["layouts"]
    gaps = {}
    missing = [_GROWTH_SKILLS[c["name"]] for c in player["cards"]
               if c["type"] == "Skill" and c.get("name") in _GROWTH_SKILLS
               and "Custom_1" not in c.get("overrides", {})]
    if layouts and missing:
        # Legacy snapshots still carry the original items' displayed value.
        # It cannot establish how much a different item would inherit.
        for i, board in enumerate(layouts):
            if board.keys() - layouts[0].keys():
                gaps[i] = "缺少技能累计" + "、".join(missing)
    if _COUNTERS.keys() <= player["attrs"].keys():
        return gaps
    for card in player["cards"]:
        affected = [i for i, board in enumerate(layouts) if card["type"] != "Item" or card["id"] in board]
        if not affected:
            continue
        for key in _counter_refs(card, packet["templates"][card["template"]]):
            if key in player["attrs"]:
                continue
            # The solver infers permanent modifiers from the original display.
            # An unknown baseline aura would stay glued to its former target.
            if 0 in affected:
                raise ValueError(f"原阵缺少{_COUNTERS[key]}，无法核实加成，请重新读取牌面")
            for i in affected:
                gaps[i] = "缺少" + _COUNTERS[key]
    return gaps


def request(state, layouts, enemies, warnings):
    player = player_side(state, warnings)
    templates = {}
    rage = client_text.record(dict(template=_RAGE, type="PlayerEffect"))
    if rage:
        templates[_RAGE] = rage
    else:
        warnings.append("未核实基础怒气效果")
    for side in [player, *enemies]:
        for c in side["cards"]:
            uid = c["template"].lower()
            c["template"] = uid
            if uid not in templates:
                templates[uid] = client_text.record(c)
            d = templates[uid]
            if not d or d.get("Type") != c["type"]:
                raise ValueError(f"未知卡牌模板 {c.get('name') or uid}，本次不推算")
            tier = c.get("tier")
            if tier not in (d.get("Tiers") or {}) or tier not in card_stats._TIERS:
                raise ValueError(f"{d['InternalName']} 品质 {tier} 未核实")
            if c.get("enchant") and c["enchant"] not in (d.get("Enchantments") or {}):
                raise ValueError(f"{d['InternalName']} 附魔未核实")
    packet = dict(mode=game_mode(), day=state["run"]["day"], hour=state["run"].get("hour", 1),
                  player=player, enemies=enemies, layouts=[dict(l) for l in layouts], templates=templates)
    transforms.prepare(packet)
    return packet


def add_training_target(packet, estimate):
    """Give the output benchmark actual targets, without borrowing a monster's abilities."""
    # Same profile for every candidate and seed. The day estimate uses level
    # day+1, unlocking 6, 8, then 10 centered sockets. Include one passive,
    # different cooldowns and sizes, and both weapon and non-weapon targets.
    # The gear cycles without attacks or defenses. Its uses are real events
    # for Tripwire, Iceberg and Trapping Pit. Slow, freeze and destruction
    # affect the next use through the usual engine, not a fixed proc rate.
    level = estimate["level"]
    gear = [("Small", 4000, True), ("Medium", 7000, False), ("Small", 0, False)]
    if level >= 3:
        gear.extend([("Large", 9000, True), ("Small", 3000, False)])
    if level == 2 or level >= 4:
        gear.append(("Medium", 5000, True))
    slot = max(0, 4 - level)
    cards = []
    for i, (size, cooldown, weapon) in enumerate(gear):
        # Synthetic items live only in this request, outside the client's card
        # table and random transformation pools. Never overwrite a real item.
        uid = f"00000000-0000-4000-8000-baa0000000{i:02d}"
        if uid in packet["templates"]:
            raise ValueError("训练靶与已有物品编号冲突")
        tier = dict(Attributes=dict(CooldownMax=cooldown, SellPrice=0, BuyPrice=0),
                    AbilityIds=[], AuraIds=[], TooltipIds=[])
        packet["templates"][uid] = {
            "$type": "TCardItem", "Type": "Item", "Id": uid, "InternalName": f"Target {i}",
            "Size": size, "StartingTier": "Bronze", "Tiers": {"Bronze": tier},
            "Tags": ["Weapon"] if weapon else [], "HiddenTags": [], "Heroes": [],
            "Abilities": {}, "Auras": {}, "Enchantments": {},
        }
        cards.append(dict(id=f"target-{i}", template=uid, type="Item", tier="Bronze", slot=slot))
        slot += {"Small": 1, "Medium": 2, "Large": 3}[size]
    target = dict(name="无防御目标", hp=estimate["hp"], attrs={}, hero="Common",
                  monster=False, cards=cards)
    # lineup_compare uses len(enemies) as the benchmark index. Keep that list intact.
    packet["enemies"] = [*packet["enemies"], target]
    return len(cards)


_idle_lock = Lock()
_idle = None
_KEEP_WARM_SECONDS = 90


class Superseded(ValueError):
    """Raised only *between* fully acknowledged batches, never during pipe I/O."""


def _dispose(process):
    with process:
        if process.poll() is None:
            process.kill()


def _take_idle(ticket=None):
    global _idle
    with _idle_lock:
        if _idle is None or (ticket is not None and _idle[2] is not ticket):
            return None
        key, process, _, timer = _idle
        _idle = None
        timer.cancel()
        return key, process


@atexit.register
def close_idle_worker(ticket=None):
    item = _take_idle(ticket)
    if item:
        _dispose(item[1])


def _keep_warm(key, process):
    global _idle
    # A timer from a previous lease must never kill a re-used worker.
    ticket = object()
    timer = Timer(_KEEP_WARM_SECONDS, close_idle_worker, (ticket,))
    timer.daemon = True
    with _idle_lock:
        if _idle is not None:
            return False
        timer.start()
        _idle = key, process, ticket, timer
        return True


@contextmanager
def _lease(args):
    # A warm process may keep immutable definitions. Every packet still
    # rebuilds its own Session with fresh cards, rules and formations.
    key = (WORKER.stat().st_mtime_ns, card_stats._ARCHIVE.stat().st_mtime_ns)
    process = None
    item = _take_idle()
    if item:
        if item[0] == key and item[1].poll() is None:
            process = item[1]
        else:
            _dispose(item[1])
    if process is None:
        process = _launch(args)
    clean = False
    try:
        yield process
        clean = True
    except Superseded:
        clean = True
        raise
    finally:
        if not (clean and process.poll() is None and _keep_warm(key, process)):
            _dispose(process)


def _launch(args):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    # Leave a quarter of the logical processors free for Unity and the OS.
    lanes = max(1, min(12, (os.cpu_count() or 2) * 3 // 4))
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT=str(lanes), POWERSHELL_TELEMETRY_OPTOUT="1",
               POWERSHELL_UPDATECHECK="Off", BAZAARCOACH_MANAGED=str(MANAGED), BAZAARCOACH_WORKER=str(WORKER))
    if lanes > 2:
        env["DOTNET_gcServer"] = "1"
    return subprocess.Popen(args, cwd=HOME, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                            creationflags=flags, env=env)


def dependencies():
    for path in (PWSH, WORKER, card_stats._ARCHIVE, *(MANAGED / (name + ".dll") for name in DEPENDENCIES)):
        if not path.is_file():
            raise ValueError(f"缺少 {path.name}，请检查游戏和插件安装")


@contextmanager
def worker(packet, warnings, *, timeout=90):
    """Line-delimited JSON. One assembly host per active report, with a watchdog."""
    dependencies()
    gaps = _counter_gaps(packet)
    if gaps:
        warnings.append("、".join(dict.fromkeys(gaps.values())) + "，已排除相关仓库换阵")
    args = [str(PWSH), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _COMMAND]
    with _lease(args) as process:
        def exchange(message):
            process.stdin.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            if not line:
                raise ValueError("战斗引擎超时或已退出")
            try:
                out = json.loads(line)
            except ValueError as exc:
                raise ValueError("战斗引擎响应格式无效，请检查插件版本") from exc
            if isinstance(out, dict) and "error" in out:
                raise ValueError("战斗计算失败，游戏数据或插件版本可能不兼容")
            if gaps and isinstance(out, list):
                for row in out:
                    if row["layout"] in gaps:
                        row["unsupported"].append(gaps[row["layout"]])
            return out

        timer = Timer(timeout, process.kill)
        timer.daemon = True
        timer.start()
        try:
            # Send the complete packet to a new worker. Only omit definitions
            # acknowledged by this exact process. A training card can share
            # its ID across different days, so compare the full JSON as well.
            cache = getattr(process, "_coach_specs", {})
            templates = packet["templates"]
            specs = {key: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                     for key, value in templates.items()}
            wire = packet
            if cache:
                wire = dict(packet, templates={key: None if cache.get(key) == specs[key] else value
                                               for key, value in templates.items()})
            ready = exchange(wire)
            if not isinstance(ready, dict) or ready.get("ready") is not True:
                raise ValueError("无法确认战斗引擎状态")
            if ready.get("templateCache") == 1 and ready.get("cached", 0) > 0:
                cache.update(specs)
                process._coach_specs = cache
            else:
                cache.clear()
            warnings.extend(ready.get("warnings", []))
            exchange.inspect = ready.get("inspect") == 1
            yield exchange
        finally:
            timer.cancel()
            timer.join()
