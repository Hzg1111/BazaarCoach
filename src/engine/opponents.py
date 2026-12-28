"""Opponent presets for offline fights. Never read another player's live data."""
import json
import re
import sqlite3
from functools import lru_cache

import card_stats
import client_text
from card_stats import _record


# Combat grants are deltas on top of the resolved item tier, before auras.
# SellPrice and Tiny describe the actual item and are absolute values.
_MONSTER_BONUSES = frozenset(("DamageAmount", "ShieldApplyAmount", "RegenApplyAmount", "AmmoMax"))


def _unknown(index):
    return dict(name=f"未识别的第{index}项", index=index, hp=0, hero="Common",
                attrs={}, monster=True, cards=[], unknown=True)


def _monster(template, index, warnings):
    """The encounter, not its title, identifies a monster. Preserve preset overrides."""
    try:
        encounter = _record(template)
        kind = encounter["CombatantType"]
        if (encounter["Type"] != "CombatEncounter" or kind["$type"] != "TCombatantMonster"
                or kind.get("Level") == 0):
            raise ValueError
        preset = _record(kind["MonsterTemplateId"], monster=True)
        player = preset["Player"]
        attrs = player["Attributes"]
        hp = attrs["HealthMax"]
        if type(hp) is not int or hp <= 0:
            raise ValueError
        cards, estimates = [], []
        for category, rows in (("Item", player["Hand"]["Items"]),
                               ("Skill", player.get("Skills")),
                               ("SocketEffect", (player.get("Socket") or {}).get("Effects"))):
            for item in rows or []:
                key, tier = item["TemplateId"], item["Tier"]
                data = _record(key)
                if data.get("Type") != category or tier not in card_stats._TIERS:
                    raise ValueError
                if item.get("EnchantmentType") and item["EnchantmentType"] not in (data.get("Enchantments") or {}):
                    raise ValueError
                if tier not in data["Tiers"]:
                    # AlphaBazaar Program.AtCardTiers raises below-minimum presets.
                    lowest = next(t for t in card_stats._TIERS if t in data["Tiers"])
                    if card_stats._TIERS.index(tier) >= card_stats._TIERS.index(lowest):
                        raise ValueError
                    name = client_text.lookup(dict(template=key, type=category)).get("name") or data["InternalName"]
                    label = dict(Bronze="铜", Silver="银", Gold="金", Diamond="钻石", Legendary="传说")
                    estimates.append(f"{name}缺{label[tier]}级数据，按{label[lowest]}级估算")
                    tier = lowest
                # Some legendary cards retain an obsolete Diamond definition.
                # Live monster grants still respect the card's starting tier.
                floor = data.get("StartingTier")
                if (floor in card_stats._TIERS and floor in data["Tiers"]
                        and card_stats._TIERS.index(tier) < card_stats._TIERS.index(floor)):
                    tier = floor
                slot = 0
                if category != "Skill":
                    slot = int(re.fullmatch(r"Socket_([0-9])", item["SocketId"])[1])
                overrides, gains = {}, {}
                for field, value in (item.get("Attributes") or {}).items():
                    dest = gains if category == "Item" and field in _MONSTER_BONUSES else overrides
                    dest[field] = value
                cards.append(dict(id=f"e{index}-{len(cards)}", template=key, type=category, slot=slot,
                                  tier=tier, enchant=item.get("EnchantmentType"),
                                  overrides=overrides, gains=gains))
        if (player.get("Stash") or {}).get("Items") or player.get("Effects") or encounter.get("BoardOverride"):
            warnings.append(f"第{index}项另有未支持的仓库或额外效果，跳过该项。")
            return _unknown(index)
        xp = encounter.get("RewardCombatXp")
        return dict(name=preset["InternalName"], index=index, hp=hp, attrs=attrs,
                    combatXp=xp if type(xp) is int and xp>=0 else None,
                    hero="Common", monster=True, cards=cards, unknown=False, estimate=" · ".join(estimates))
    except (sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, StopIteration):
        warnings.append(f"第{index}项无法核实野怪预设，跳过该项。")
        return _unknown(index)


@lru_cache(maxsize=32)
def _pool(db, day):
    # The longest standard schedule excludes tutorial sets.
    # Use the actual day list, which includes monsters of several levels.
    with card_stats._LOCK:
        schedule = db.execute("""
            SELECT SetId FROM day_hours WHERE Day > 0
            GROUP BY SetId ORDER BY MAX(Day) DESC, COUNT(*) DESC, SetId LIMIT 1
        """).fetchone()
        if not schedule:
            return None, []
        mode = db.execute("""SELECT Data FROM game_modes
                             WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')='Base GameMode'
                             LIMIT 1""").fetchone()
        last_day = json.loads(mode[0]).get("NumberOfDays") if mode else None
        target = min(day, last_day) if type(last_day) is int and last_day > 0 else day
        rows = db.execute("""
            SELECT DISTINCT c.Id,
                   json_extract(CAST(c.Data AS TEXT),'$.CombatantType.Level') AS level
            FROM day_hours AS h, json_each(h.CardIds) AS j
            JOIN cards AS c ON c.Id=j.value
            WHERE h.SetId=? AND h.Day=?
              AND json_extract(CAST(c.Data AS TEXT),'$.Type')='CombatEncounter'
              AND json_extract(CAST(c.Data AS TEXT),'$.CombatantType.$type')='TCombatantMonster'
              AND json_extract(CAST(c.Data AS TEXT),'$.CombatantType.Level') > 0
              AND json_extract(CAST(c.Data AS TEXT),'$.SpawningEligibility')='Always'
            ORDER BY level, c.Id
        """, (schedule[0], target)).fetchall()
    if not rows:
        return None, []
    if day > target:
        high = min(day, max(level for _, level in rows))
        rows = [(key, level) for key, level in rows if level >= high]
    return target, [key for key, _ in rows]


def _stress(day, limit, warnings):
    warnings.append("本机野怪压力测试，结果不能当作玩家对战胜率。")
    with card_stats._LOCK:
        db = card_stats._database()
    try:
        last, ids = _pool(db, day) if db is not None else (None, [])
    except (sqlite3.Error, TypeError, ValueError):
        last, ids = None, []
    if not ids:
        warnings.append("未找到可用的客户端野怪日程。")
        return []
    if last != day:
        warnings.append(f"第{day}天没有明确野怪池，借用第{last}天的高等级预设。")
    count = min(len(ids), limit)
    # Cover a range of levels. Keep the same opponents across layout comparisons.
    positions = ([len(ids) // 2] if count == 1 else
                 [round(i * (len(ids) - 1) / (count - 1)) for i in range(count)])
    return [_monster(ids[p], i, warnings) for i, p in enumerate(positions, 1)]


def choose(state, limit=3):
    """Use visible encounters or compare owned layouts against same-day monster presets."""
    if type(limit) is not int or limit < 1:
        raise ValueError("对手数量必须为正整数。")
    warnings = []
    selection = (state.get("state") or {}).get("selection") or []
    choices = {c["id"]: c for c in state.get("cards", []) if c.get("id") in selection}
    if any(c.get("type") == "CombatEncounter" for c in choices.values()):
        enemies = [_monster(choices.get(key, {}).get("template"), i, warnings)
                   for i, key in enumerate(selection, 1)
                   if key not in choices or choices[key].get("type") == "CombatEncounter"]
        return dict(mode="pve", warnings=warnings, enemies=enemies)
    day = (state.get("run") or {}).get("day")
    if type(day) is not int or not 1 <= day < 2**31:
        return dict(mode="stress", warnings=["天数未知，无法选择参考对手。"], enemies=[])
    return dict(mode="stress", warnings=warnings, enemies=_stress(day, limit, warnings))
