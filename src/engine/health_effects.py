"""Identify training lineups that need a fresh fight at each target HP."""
from placement_effects import _nodes, _OUTSIDE


def active_effects(card, template):
    """Resolve the owned tier, equipped enchant and completed quest rewards.

    The caller chooses hand/stash scope because a card can move for each trial.
    """
    tier = template["Tiers"][card["tier"]]
    extra = [(template.get("Enchantments") or {}).get(card.get("enchant")) or {}]
    for group in template.get("Quests") or ():
        for entry in group.get("Entries") or ():
            target = entry.get("Target")
            if type(target) is int and card["observed"].get(entry.get("AttributeType"), 0) >= target:
                extra.append(entry.get("Reward") or {})
    for field, ids in (("Auras", "AuraIds"), ("Abilities", "AbilityIds")):
        for source in (template, *extra):
            for key, effect in (source.get(field) or {}).items():
                if source is template and tier.get(ids) is not None and key not in tier[ids]:
                    continue
                if (effect.get("WorksIn") != "OutOfCombatOnly"
                        and (effect.get("Trigger") or {}).get("$type") not in _OUTSIDE):
                    yield effect


_VITALS = {"Health", "HealthMax", "HealthRegen", "Shield"}
_TARGET_EFFECTS = {"TTriggerOnPlayerDied", "TActionPlayerReviveHeal", "TActionPlayerHeal",
                   "TActionPlayerShieldApply", "TActionPlayerRegenApply"}
_TRANSFORMS = {"TActionCardTransform", "TActionCardMirrorTransform", "TActionCardTransformDestroyed"}


def _depends(effect):
    # A damage ledger cannot represent a change in max HP, healing or shields.
    # Scan nested modifiers and conditions too, e.g. a comparison of the hero's
    # HP against a reference to the opponent's current HP.
    for node in _nodes(effect):
        kind = node["$type"]
        if kind in _TRANSFORMS:
            # A replacement can introduce a new HP-dependent ability mid-fight.
            return True
        if kind.startswith("TTargetPlayer") and node.get("TargetMode") not in ("Self", "Player"):
            if any(test.get("Attribute") in _VITALS for test in _nodes(node.get("Conditions"))):
                return True
        target = node.get("Target") or node.get("Subject")
        if not isinstance(target, dict) or target.get("TargetMode") in ("Self", "Player"):
            continue
        if kind in _TARGET_EFFECTS or node.get("AttributeType") in _VITALS:
            return True
    return False


def dependent_layouts(packet):
    """Return indices whose training results cannot be projected from one trace."""
    hand, stash = set(), set()
    for card in packet["player"]["cards"]:
        template = packet["templates"][card["template"]]
        for effect in active_effects(card, template):
            if not _depends(effect):
                continue
            location = effect.get("ActiveIn", "HandOnly")
            if card["type"] != "Item":
                if location != "StashOnly":
                    return set(range(len(packet["layouts"])))
                continue
            if location != "StashOnly":
                hand.add(card["id"])
            if location != "HandOnly":
                stash.add(card["id"])
    if not hand and not stash:
        return set()
    return {i for i, board in enumerate(packet["layouts"])
            if not hand.isdisjoint(board) or not stash.issubset(board)}
