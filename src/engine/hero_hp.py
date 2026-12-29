"""Estimate pre-PvP base HP by day, without reading another player's board."""
import json
import sqlite3

import card_stats


# Client 5.0.0 level_ups.HealthIncrease. Entry 1 applies when going from
# level 1 to 2. The client only defines the first 30 increases.
_DEFAULT = (100, 150, 200, 250, 300, 350, 450, 500, 600, 700) + (800,) * 20
_START_HP = 300

# Rounded difference between opening HP and the day+1 level curve in a local
# PvP sample (26–64 fights/day). No replay access is needed at runtime. Later
# days had too few observations, so use two additional levels as a proxy.
_BONUS = (0, 0, 0, 0, 0, 30, 50, 50, 160, 340, 800, 920, 1150, 1720)
MAX_TARGET = 100000


def _growth():
    gains = list(_DEFAULT)
    try:
        with card_stats._LOCK:
            db = card_stats._database()
            if db is None:
                return gains
            rows = db.execute("SELECT Data FROM level_ups ORDER BY Id LIMIT ?",
                              (len(gains),)).fetchall()
    except (sqlite3.Error, OSError):
        return gains
    for (data,) in rows:
        try:
            row = json.loads(data)
            level, gain = row["Level"], row["HealthIncrease"]
        except (KeyError, TypeError, ValueError):
            continue
        if (type(level) is int and 1 <= level <= len(gains)
                and type(gain) is int and 0 <= gain <= 100000):
            gains[level - 1] = gain
    return gains


def estimate(day: int) -> dict:
    """Return a baseline and adjacent-level comparisons, excluding bonus HP.

    AlphaBazaar's RunSimulator starts with 2 XP. Four ordinary encounters
    and a 3 XP monster give 7 XP before PvP. PvP pays 1 XP after the fight.
    At 8 XP per level, the baseline enters PvP at level day + 1.
    """
    gains = card_stats.report_value("level_growth", _growth)
    day = max(1, min(day, len(gains))) if type(day) is int else 1
    hp = _START_HP + sum(gains[:day])
    return dict(day=day, level=day + 1, hp=hp, low=hp - gains[day - 1],
                high=hp + gains[day] if day < len(gains) else hp)


def training_hp(day):
    """Default for the neutral formation target, never for preset encounters."""
    base = estimate(day)
    day = base["day"]
    if day >= len(_BONUS):
        return min(MAX_TARGET, estimate(day + 2)["hp"])
    return min(MAX_TARGET, base["hp"] + _BONUS[day])
