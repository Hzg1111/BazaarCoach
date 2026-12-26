"""Base values from the installed client's card templates, before run modifiers."""
import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from threading import Lock
from zipfile import ZipFile

# Installed layout is <game>/BepInEx/BazaarCoach/engine.
_ENGINE = Path(__file__).resolve().parent
_ROOT = _ENGINE.parent
_DATA = _ROOT.parents[1] / "TheBazaar_Data"
_ARCHIVE = _DATA / "StreamingAssets" / "GameData.db.zip"
_GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.ASCII | re.I)
_TIERS = ("Bronze", "Silver", "Gold", "Diamond", "Legendary")
_FIELDS = frozenset("""
    AmmoMax DamageAmount CooldownMax Multicast CritChance Lifesteal
    HealAmount ShieldApplyAmount BurnApplyAmount PoisonApplyAmount RegenApplyAmount
    BurnRemoveAmount PoisonRemoveAmount RageApplyAmount TempoApplyAmount
    SlowAmount SlowTargets HasteAmount HasteTargets FreezeAmount FreezeTargets
    ChargeAmount ChargeTargets ReloadAmount ReloadTargets
    FlyingTargets DisableTargets DestroyTargets ForceUseTargets
    PercentSlowReduction PercentFreezeReduction DestroyImmunity CooldownDisabled
""".split())
_LOCK = Lock()


@lru_cache(maxsize=1)
def _database():
    # Called under _LOCK, including the first access. Cache failure as well.
    try:
        with ZipFile(_ARCHIVE) as archive:
            image = archive.read("GameData.db")
        db = sqlite3.connect(":memory:", check_same_thread=False)
        db.deserialize(image)
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA query_only=ON")
        return db
    except Exception:
        return None


def _record(template, *, monster=False):
    if not isinstance(template, str) or not _GUID.fullmatch(template):
        return {}
    key = template.lower()
    sql = "SELECT Data FROM monsters WHERE Id=?" if monster else "SELECT Data FROM cards WHERE Id=?"
    with _LOCK:
        db = _database()
        if db is None:
            return {}
        row = db.execute(sql, (key,)).fetchone()
    record = json.loads(row[0]) if row else {}
    return record if record.get("Id") == key else {}
