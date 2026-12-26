"""Resolve card text exclusively from the installed client's two databases."""
import json
import sqlite3
from contextlib import closing
from functools import lru_cache

import card_stats


@lru_cache(maxsize=1)
def _translations():
    path = card_stats._ARCHIVE.parent / "translations" / "zh-CN.bytes"
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(path.read_bytes())
            db.execute("PRAGMA query_only=ON")
            return dict(db.execute("SELECT hash, text FROM translation"))
    except (OSError, sqlite3.Error, AttributeError):
        return {}


def record(card):
    """Return a fresh client template only for an exact ID and type match."""
    if not isinstance(card, dict):
        return {}
    key, kind = card.get("template"), card.get("type")
    if not isinstance(key, str) or not card_stats._GUID.fullmatch(key) or not kind:
        return {}
    key = key.lower()
    try:
        with card_stats._LOCK:
            db = card_stats._database()
            if db is None:
                return {}
            row = db.execute("SELECT Data FROM cards WHERE Id = ?", (key,)).fetchone()
        data = json.loads(row[0]) if row else {}
        if isinstance(data, dict) and data.get("Id") == key and data.get("Type") == kind:
            return data
    except (sqlite3.Error, ValueError, TypeError):
        pass
    return {}


def _attributes(raw):
    return {k: v for k, v in (raw or {}).items()
            if k not in ("BuyPrice", "SellPrice") and type(v) in (int, float)}


def _tier_data(data, tier, tips):
    tiers = data.get("Tiers") or {}
    if not tiers:
        return _attributes(data.get("Attributes")), tips
    tier = tier.title() if isinstance(tier, str) else None
    if tier in tiers and tier in card_stats._TIERS:
        attrs = {}
        for level in card_stats._TIERS:
            attrs.update(_attributes(tiers.get(level, {}).get("Attributes")))
            if level == tier:
                break
        ids = tiers[tier].get("TooltipIds")
        if ids is None:
            return attrs, tips
        return attrs, [tips[i] for i in ids if type(i) is int and 0 <= i < len(tips)]
    # No known tier: only show effects shared across every possible tier.
    common = set(range(len(tips)))
    for entry in tiers.values():
        if entry.get("TooltipIds") is not None:
            common.intersection_update(entry["TooltipIds"])
    return {}, [tips[i] for i in sorted(common)]


def lookup(card):
    """Return original effect placeholders for the caller to resolve, or {}."""
    data = record(card)
    if not data:
        return {}
    translations = _translations()
    languages = set()

    def text(field, fallback=""):
        field = field or {}
        zh = translations.get(field.get("Key"))
        if zh and zh.strip():
            languages.add("zh-CN")
            return zh.strip()
        en = (field.get("Text") or fallback).strip()
        if en:
            languages.add("en")
        return en

    internal = data.get("InternalName") or ""
    loc = data.get("Localization") or {}
    name = text(loc.get("Title"), internal)
    description = text(loc.get("Description"))
    attrs, raw_tips = _tier_data(data, card.get("tier"), loc.get("Tooltips") or [])
    enchant = card.get("enchant")
    variants = data.get("Enchantments") or {}
    known = isinstance(enchant, str) and enchant in variants
    extra = (variants[enchant] or {}) if known else {}
    added = (extra.get("Localization") or {}).get("Tooltips") or []
    tips = [value for tip in raw_tips + added if (value := text(tip.get("Content")))]
    tags = list(dict.fromkeys((data.get("Tags") or []) + (extra.get("Tags") or [])))
    return {"name": name, "description": description, "tips": tips,
            "language": "mixed" if len(languages) > 1 else next(iter(languages), "en"),
            "internal": internal, "tags": tags, "attrs": attrs, "size": data.get("Size"),
            "enchant_known": known,
            "enchant_attrs": _attributes(extra.get("Attributes"))}
