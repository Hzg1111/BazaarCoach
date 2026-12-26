"""Resolve combat transformation queries against the installed card table.

本场模拟覆盖战中变形，不模拟胜负已定后的奖励。仙女雕像的战后变形
不能改变这场战斗的结果，详见 CombatRules.ResolvePostFightRewards。
"""
from functools import lru_cache
import json
import sqlite3

import card_stats
from card_stats import _record


_ACTIONS = {"TActionCardTransform", "TActionCardTransformDestroyed"}
_TRIGGERS = {"TTriggerOnCardFired", "TTriggerOnItemUsed", "TTriggerOnBeforeCardDestroyed",
             "TTriggerOnFightStarted"}
_BEHAVIORS = {"TSpawnBehaviorIgnoreTierTable": "IgnoreTierTable",
              "TSpawnBehaviorIgnoreHero": "IgnoreHero",
              "TSpawnBehaviorAllowDuplicates": "AllowDuplicates",
              "TSpawnBehaviorInheritTier": "Inherits",
              "TSpawnBehaviorInheritEnchantment": "Inherits"}
_FIELDS = {"ConstraintTag": ("Tags", "Tags"), "ConstraintSize": ("Sizes", "Size"),
           "ConstraintHero": ("Heroes", "Heroes"), "ConstraintCardType": ("Types", "Type")}


@lru_cache(maxsize=1)
def _items(db):
    # Read the large table only if this fight actually needs random replacements.
    with card_stats._LOCK:
        rows = db.execute("""SELECT Data FROM cards
            WHERE json_extract(CAST(Data AS TEXT), '$.Type')='Item'
              AND json_extract(CAST(Data AS TEXT), '$.SpawningEligibility')='Always'
            ORDER BY Id""").fetchall()
    return [json.loads(data) for data, in rows]


def _pool(where):
    # Fail closed on additional predicates. The engine marks an unregistered action
    # unsupported when it actually fires, rather than rolling from the wrong pool.
    if where.get("$type") != "ConstraintAnd" or where.get("IsNot"):
        return []
    filters = []
    for rule in where["Constraints"]:
        kind = rule["$type"]
        if kind == "ConstraintTier":
            if rule.get("Tiers") != ["Legendary"] or not rule.get("IsNot"):
                return []
            filters.append(("Tiers", {"Legendary"}, True))
        elif kind == "ConstraintEnchantmentEligible":
            if rule.get("IsNot") or not rule.get("Enchantments"):
                return []
            # An enchanted drop must accept at least one of the requested effects.
            filters.append(("Enchantments", set(rule["Enchantments"]), False))
        elif kind in _FIELDS:
            src, dest = _FIELDS[kind]
            filters.append((dest, set(rule[src]), bool(rule.get("IsNot"))))
        else:
            return []
    if not filters:
        return []
    with card_stats._LOCK:
        db = card_stats._database()
    if db is None:
        return []

    def matches(card, attr, values, invert):
        if attr == "Tiers":
            return any(t not in values for t in card[attr])
        if attr == "Enchantments":
            return bool(values.intersection(card.get(attr) or {}))
        field = card[attr]
        return (field in values if isinstance(field, str) else bool(values.intersection(field))) != invert

    return [d for d in _items(db) if all(matches(d, *rule) for rule in filters)]


def _prereqs_implied(group, ability):
    for req in group.get("Prerequisites") or []:
        if req in (ability.get("Prerequisites") or []):
            continue
        # Blender's group requires a matching neighbor. The callback only runs
        # after the engine has actually found that neighbor.
        subject, target = req.get("Subject") or {}, ability["Action"].get("Target") or {}
        if not (req.get("$type") == "TPrerequisiteCardCount" and req.get("Amount") == 1
                and req.get("Comparison") == "GreaterThanOrEqual"
                and subject.get("$type") == "TTargetCardPositional"
                and subject.get("TargetMode") == "Neighbor" and subject.get("Origin") == "Self"
                and target.get("TargetSection") == "SelfNeighbors"
                and target.get("Conditions") == subject.get("Conditions")):
            return False
    return True


def _query(ability):
    action = ability["Action"]
    ctx = action["SpawnContext"]
    if ctx.get("$type") != "TSpawnContextQuery" or len(ctx["Groups"]) != 1:
        return None
    group, = ctx["Groups"]
    if (group.get("Behaviors") or group.get("SelectionMethod") != "Random"
            or len(group["Filters"]) != 1 or not _prereqs_implied(group, ability)):
        return None
    rule, = group["Filters"]
    if rule["$type"] == "TSpawnFilterTarget":
        # CombatEngine.Copies resolves these directly with the game's targeting.
        return {"copy": True}, []
    if group.get("Limit") is not None:
        return None
    flags = {b["$type"]: b[_BEHAVIORS[b["$type"]]] for b in ctx["Behaviors"]}
    inherit = flags.get("TSpawnBehaviorInheritTier", False)
    if (not flags.get("TSpawnBehaviorIgnoreHero") or not flags.get("TSpawnBehaviorAllowDuplicates")
            or flags.get("TSpawnBehaviorInheritEnchantment")
            or not (inherit or flags.get("TSpawnBehaviorIgnoreTierTable"))):
        return None
    limit = ctx["Limit"]
    spec = {"inherit": inherit}
    if limit["$type"] == "TFixedValue" and limit["Value"] in (1, 2, 3):
        spec["count"] = int(limit["Value"])
    elif (limit["$type"] == "TReferenceValueCardAttribute" and not limit.get("Modifier")
          and limit["Target"]["$type"] == "TTargetCardSelf"
          and action["Target"]["$type"] == "TTargetCardSelf"
          and limit["AttributeType"] == "Custom_0"):
        spec["attribute"] = "Custom_0"
    else:
        return None
    if rule["$type"] == "TSpawnFilterIdList":
        # Explicit IDs may reference drops that cannot spawn normally.
        pool = [_record(key) for key in rule["Ids"]]
    elif rule["$type"] == "TSpawnFilterQuery":
        pool = _pool(rule["Constraints"])
        clauses = rule["Constraints"]["Constraints"]
        if any(c.get("$type") == "ConstraintTier" for c in clauses):
            spec["excludeLegendary"] = True
        eligible = [c for c in clauses if c.get("$type") == "ConstraintEnchantmentEligible"]
        if eligible:
            if len(eligible) != 1 or action["$type"] != "TActionCardTransform":
                return None
            spec["enchantments"] = list(dict.fromkeys(eligible[0]["Enchantments"]))
        elif ("TSpawnBehaviorInheritEnchantment" not in flags
              and action["$type"] == "TActionCardTransform" and action["Target"]["$type"] == "TTargetCardSelf"
              and any(c.get("$type") == "ConstraintTag" and c.get("Tags") == ["Potion"]
                      and not c.get("IsNot") for c in clauses)):
            # Potion Potion has separate self-transform branches. The unenchanted
            # branch above rolls an eligible enchantment; an enchanted source
            # keeps its enchantment when possible (including the Tiny variant).
            for req in ability.get("Prerequisites") or []:
                subject = req.get("Subject") or {}
                test = subject.get("Conditions") or {}
                if (req.get("$type") == "TPrerequisiteCardCount" and req.get("Amount") == 1
                        and req.get("Comparison") == "GreaterThanOrEqual"
                        and subject.get("$type") == "TTargetCardSelf"
                        and test.get("$type") == "TCardConditionalHasEnchantment"
                        and test.get("Enchantment") is None and test.get("IsNot") is True):
                    spec["inheritEnchantment"] = True
    else:
        return None
    if not pool or any(d.get("Type") != "Item" or d.get("Size") != "Small"
                       or d.get("StartingTier") not in d.get("Tiers", {}) for d in pool):
        return None
    spec["ids"] = [d["Id"] for d in pool]
    return spec, pool


def prepare(packet):
    """Add only reachable combat transformations. No reads for ordinary boards."""
    templates = packet["templates"]
    pending = list(templates.values())
    specs = []
    while pending:
        data = pending.pop()
        for key, ability in (data.get("Abilities") or {}).items():
            if ((ability.get("Action") or {}).get("$type") not in _ACTIONS
                    or (ability.get("Trigger") or {}).get("$type") not in _TRIGGERS):
                continue
            try:
                resolved = _query(ability)
            except (KeyError, TypeError, ValueError, AttributeError, sqlite3.Error):
                continue
            if not resolved:
                continue
            spec, pool = resolved
            specs.append(dict(spec, host=data["Id"], ability=key))
            for row in pool:
                if row["Id"] not in templates:
                    templates[row["Id"]] = row
                    pending.append(row)
    if specs:
        packet["transforms"] = specs
