"""Compile position-dependent combat targets once per layout search."""
from collections import defaultdict

import card_stats
import client_text


def _nodes(value):
    if isinstance(value, dict):
        if "$type" in value:
            yield value
        for child in value.values():
            yield from _nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child)


def _effects(data, tier, extra):
    for group, field in (("Abilities", "AbilityIds"), ("Auras", "AuraIds")):
        entries = data.get(group) or {}
        for key in entries if tier.get(field) is None else tier[field]:
            yield entries[key]
        yield from (extra.get(group) or {}).values()
    yield from data.get("Quests") or ()


def _exact(layout):
    return tuple(map(tuple, layout))


_RELATIVE = {"LeftCard", "RightCard", "Neighbor", "AllLeftCards", "AllRightCards"}
_EDGE = {"LeftMostCard", "RightMostCard"}
_OTHER = {"TTargetCardSelf", "TTargetCardTriggerSource", "TTargetCardTriggerTarget"}
_OUTSIDE = {"TTriggerOnCardSold", "TTriggerOnCardPurchased", "TTriggerOnCardSelected",
            "TTriggerOnFightEnded", "TTriggerOnDayStarted", "TTriggerOnHourStarted",
            "TTriggerOnEncounterCardsDealt", "TTriggerOnEncounterEntered",
            "TTriggerOnEncounterSelected", "TTriggerOnRunStarted"}
_REACTIONS = {"TTriggerOnBeforeItemUsed", "TTriggerOnItemUsed", "TTriggerOnCardCritted",
              "TTriggerOnCardPerformedDamage", "TTriggerOnPlayerDamaged", "TTriggerOnPlayerDied",
              "TTriggerOnPlayerAttributeChanged", "TTriggerOnCardAttributeChanged"}


def _extra(card, data):
    enchant = card.get("enchant")
    return data["Enchantments"][enchant] if enchant and enchant != "None" else {}


def _active(data, tier, extra):
    for effect in _effects(data, tier, extra):
        trigger = effect.get("Trigger") or {}
        if (effect.get("WorksIn") != "OutOfCombatOnly" and effect.get("ActiveIn") != "StashOnly"
                and trigger.get("$type") not in _OUTSIDE):
            yield effect, list(_nodes(effect))


def _active_for(card, data, tier, extra):
    # Carts share the definitions, never the item's buffs, slot or targets.
    key = ("effects", data.get("Id"), card.get("tier"), card.get("enchant"))
    return card_stats.report_value(key, lambda: tuple(_active(data, tier, extra)), template=data)


def _enemy_targets(enemies, reactions):
    """An enemy's own neighbor/edge effects do not constrain our layout."""
    for enemy in enemies:
        if enemy.get("unknown"):
            continue
        for card in enemy.get("cards") or ():
            data = client_text.record(card)
            for effect, nodes in _active_for(card, data, data["Tiers"][card["tier"]], _extra(card, data)):
                subject = (effect.get("Trigger") or {}).get("Subject") or {}
                local = (subject.get("$type") == "TTargetCardSelf"
                         or subject.get("TargetSection") in ("SelfHand", "SelfBoard", "SelfNeighbors"))
                for node in nodes:
                    kind = node["$type"]
                    if kind in _REACTIONS and not local:
                        reactions.add(None)
                    if kind == "TTargetCardXMost":
                        section, mode = node.get("TargetSection"), node.get("TargetMode")
                        if section in ("OpponentHand", "AbsolutePlayerHand"):
                            if mode not in _EDGE:
                                raise ValueError("unknown opposing edge")
                            yield None, mode, node
                    elif not local and ((kind == "TTargetCardPositional"
                                         and node.get("Origin", "Self") != "Self")
                                        or node.get("TargetSection") == "TriggerSourceNeighbors"):
                        raise ValueError("opponent targets a dynamic neighbor")


def _plain_damage(effect):
    action = effect.get("Action") or {}
    return (action.get("$type") == "TActionPlayerDamage" and not action.get("ReferenceValue")
            and not action.get("Cost") and not effect.get("Prerequisites")
            and (action.get("Target") or {}).get("TargetMode", "Opponent") == "Opponent")


def _targets(nodes, source, item, socket):
    for node in nodes:
        kind = node["$type"]
        mode, section = node.get("TargetMode"), node.get("TargetSection")
        if kind in {"TActionCardTransform", "TActionCardMirrorTransform", "TActionCardTransformDestroyed"}:
            raise ValueError("replacement card may have its own position effects")
        if kind == "TTargetCardPositional":
            if not item or mode not in _RELATIVE or node.get("Origin", "Self") != "Self":
                raise ValueError("unknown relative position")
        elif kind == "TTargetCardXMost":
            if section not in ("SelfHand", "AbsolutePlayerHand") or mode not in _EDGE:
                raise ValueError("unknown edge")
        elif kind in ("TTargetCardSection", "TTargetCardRandom"):
            if section == "TriggerSourceNeighbors":
                raise ValueError("dynamic origin")
            if section != "SelfNeighbors":
                continue  # Random rolls over the whole hand are permutation-invariant.
            if not item:
                raise ValueError("unknown neighbor origin")
            mode = "Neighbor"
        elif kind == "TTargetCardOccupying" and socket:
            continue
        elif kind.startswith("TTargetCard") and kind not in _OTHER:
            raise ValueError("unknown target")
        else:
            continue
        yield source, mode, node


def _filter(node, source, tags, dynamic):
    """Return possible recipients and whether an edge scan can stop at the first one."""
    allowed = set(tags)
    if node.get("ExcludeSelf"):
        allowed.discard(source)
    cond = node.get("Conditions") or {}
    if not cond:
        return frozenset(allowed), True
    key = cond.get("$type")
    wanted = set(cond.get("Tags") or ())
    op = cond.get("Operator")
    if (key not in ("TCardConditionalTag", "TCardConditionalHiddenTag")
            or op not in ("Any", "All") or not wanted or "*" in dynamic or wanted & dynamic):
        # A grant, trigger, or changing attribute may qualify a different first card.
        return frozenset(allowed), False

    def matches(card):
        values = tags[card][key == "TCardConditionalHiddenTag"]
        valid = wanted <= values if op == "All" else bool(wanted & values)
        return valid != bool(cond.get("IsNot"))

    return frozenset(filter(matches, allowed)), True


def _compile(state, widths, enemies):
    tags, dynamic, sockets = {}, set(), set()
    sensitive, reactions = set(), set()
    targets = list(_enemy_targets(enemies, reactions))
    buckets = defaultdict(set)
    selected = set((state.get("state") or {}).get("selection") or ())
    for card in state["cards"]:
        source = card.get("id")
        item = source in widths
        socket = card.get("type") == "SocketEffect"
        if not item:
            if card.get("owner") != "player" or source in selected:
                continue
            if socket:
                position = card.get("socket", "").removeprefix("Socket_")
                if position not in set("0123456789"):
                    raise ValueError("unknown socket")
                sockets.add(int(position))
            elif card.get("type") != "Skill":
                continue
        data = client_text.record(card)
        tier = data["Tiers"][card["tier"]]
        extra = _extra(card, data)
        if item:
            visible = set(data.get("Tags") or ()) | set(extra.get("Tags") or ()) | set(card.get("tags") or ())
            hidden = set(data.get("HiddenTags") or ()) | set(extra.get("HiddenTags") or ())
            tags[source] = visible, hidden
            attrs, _ = client_text._tier_data(data, card["tier"], [])
            attrs.update(extra.get("Attributes") or {})
            attrs.update(card.get("attributes") or {})
            cooldown = attrs.get("CooldownMax") or 0
            if cooldown > 0:
                buckets[(cooldown + 49) // 50].add(source)
        # A quest reward may add tags or introduce a positional effect mid-fight.
        for quest in data.get("Quests") or ():
            for entry in quest.get("Entries") or ():
                reward = entry.get("Reward") or {}
                dynamic.update(reward.get("Tags") or ())
                dynamic.update(reward.get("HiddenTags") or ())
        for effect, nodes in _active_for(card, data, tier, extra):
            if item and not _plain_damage(effect):
                sensitive.add(source)
            for node in nodes:
                kind = node["$type"]
                # Opening effects and other listeners can share a dispatch
                # even with no cooldown at all. Equal priorities fire in
                # board order, so keep that relative order in the effect key.
                if item and (kind=="TTriggerOnFightStarted" or kind in _REACTIONS):
                    buckets[(kind, effect.get("Priority") or "Medium")].add(source)
                if kind in _REACTIONS:
                    reactions.add(source if item else None)
                if "AddTags" in node["$type"]:
                    dynamic.update(node.get("Tags") or ("*",))
            targets.extend(_targets(nodes, source, item, socket))
    if tags.keys() != widths.keys():
        raise ValueError("missing card")
    rules = [(source, mode, *_filter(node, source, tags, dynamic)) for source, mode, node in targets]
    ties = [group for group in buckets.values() if len(group) > 1]
    return tuple(dict.fromkeys(rules)), ties, sensitive, reactions, tuple(sorted(sockets))


def make_key(state, widths, enemies=()):
    """Key by active instances, actual target sets, and possible same-tick use order.

    Unknown mechanics keep their exact positions. A key is local to this snapshot.
    """
    try:
        rules, ties, sensitive, reactions, sockets = _compile(state, widths, enemies)
    except (AttributeError, KeyError, TypeError, ValueError):
        return _exact

    def key(layout):
        order = tuple(card for card, _ in layout)
        ids = frozenset(order)
        result = [ids]
        for position in sockets:
            result.append(next((card for card, slot in layout if slot <= position < slot + widths[card]), None))
        # Plain direct hits commute in the absence of on-use or on-hit listeners.
        reacts = None in reactions or not reactions.isdisjoint(ids)
        for group in ties:
            present = group & ids
            if len(present) > 1 and (reacts or not present.isdisjoint(sensitive)):
                result.append(tuple(card for card in order if card in group))
        for source, mode, eligible, first in rules:
            if source in widths and source not in ids:
                continue
            if mode in _EDGE:
                scan = order if mode == "LeftMostCard" else reversed(order)
                options = (card for card in scan if card in eligible)
                result.append(next(options, None) if first else tuple(options))
                continue
            i = order.index(source)
            if mode in ("AllLeftCards", "AllRightCards"):
                side = order[:i] if mode == "AllLeftCards" else order[i + 1:]
                result.append(eligible.intersection(side))
                continue
            neighbors = []
            slot = layout[i][1]
            if (mode != "RightCard" and i and layout[i - 1][1] + widths[order[i - 1]] == slot):
                neighbors.append(order[i - 1])
            if mode != "LeftCard" and i + 1 < len(order) and slot + widths[source] == layout[i + 1][1]:
                neighbors.append(order[i + 1])
            result.append(eligible.intersection(neighbors))
        return tuple(result)
    return key
