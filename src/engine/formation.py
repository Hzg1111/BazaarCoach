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


def ammo_outputs(card):
    """Outputs that cannot be fitted from an old snapshot missing current ammo."""
    for entry in _entries(card):
        action = entry.get("Action") or {}
        value = action.get("Value") or {}
        if (action.get("$type") == "TAuraActionCardModifyAttribute"
                and value.get("AttributeType") == "Ammo" and entry.get("WorksIn") != "CombatOnly"):
            target = action.get("Target") or {}
            if (value.get("$type") == "TReferenceValueCardAttribute"
                    and (value.get("Target") or {}).get("$type") == "TTargetCardSelf"
                    and target.get("$type") == "TTargetCardSelf"):
                yield "self", action.get("AttributeType")
            elif (value.get("$type") == "TReferenceValueCardAttributeAggregate"
                  and (value.get("Target") or {}).get("TargetSection") == "SelfHand"
                  and target.get("TargetSection") == "SelfHand"):
                yield "hand", action.get("AttributeType")


def _only_weapon(rule):
    subject = rule.get("Subject") or {}
    condition = subject.get("Conditions") or {}
    return (rule.get("$type") == "TPrerequisiteCardCount" and rule.get("Amount") == 1
            and rule.get("Comparison") == "Equal" and subject.get("TargetSection") == "SelfHand"
            and not subject.get("ExcludeSelf") and condition.get("$type") == "TCardConditionalTag"
            and condition.get("Tags") == ["Weapon"] and condition.get("Operator") in ("Any", "All"))
