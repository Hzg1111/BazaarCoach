"""Card ability filters used to seed the layout search."""
import client_text


def _entries(card):
    data = client_text.record(card)
    tier = (data.get("Tiers") or {}).get(card.get("tier"))
    if tier is None:
        return
    extra = (data.get("Enchantments") or {}).get(card.get("enchant")) or {}
    for group, field in (("Abilities", "AbilityIds"), ("Auras", "AuraIds")):
        entries = data.get(group) or {}
        for key in tier.get(field, entries) or []:
            if key in entries:
                yield entries[key]
        yield from (extra.get(group) or {}).values()


def ammo_multicast(card):
    """An out-of-fight ammo reading cannot calibrate a per-ammo multicast aura."""
    for entry in _entries(card):
        action = entry.get("Action") or {}
        value = action.get("Value") or {}
        if (action.get("$type") == "TAuraActionCardModifyAttribute"
                and action.get("AttributeType") == "Multicast"
                and (action.get("Target") or {}).get("$type") == "TTargetCardSelf"
                and value.get("$type") == "TReferenceValueCardAttribute"
                and value.get("AttributeType") == "Ammo"
                and (value.get("Target") or {}).get("$type") == "TTargetCardSelf"):
            return True
    return False


def _only_weapon(rule):
    subject = rule.get("Subject") or {}
    condition = subject.get("Conditions") or {}
    return (rule.get("$type") == "TPrerequisiteCardCount" and rule.get("Amount") == 1
            and rule.get("Comparison") == "Equal" and subject.get("TargetSection") == "SelfHand"
            and not subject.get("ExcludeSelf") and condition.get("$type") == "TCardConditionalTag"
            and condition.get("Tags") == ["Weapon"] and condition.get("Operator") in ("Any", "All"))
