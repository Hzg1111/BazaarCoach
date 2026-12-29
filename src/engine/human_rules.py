"""Propose legal rotations from active card mechanics. Only paired combat can decide."""
from collections import defaultdict
from operator import eq, ne, gt, lt, ge, le

import client_text
from health_effects import active_effects
from placement_effects import _nodes

_MODES = {"Neighbor": "adjacent", "LeftCard": "left", "RightCard": "right",
          "AllLeftCards": "left_side", "AllRightCards": "right_side"}
_ENDS = {"LeftMostCard": "leftmost", "RightMostCard": "rightmost"}
_COMPARE = {"Equal": eq, "NotEqual": ne, "GreaterThan": gt, "LessThan": lt,
            "GreaterThanOrEqual": ge, "LessThanOrEqual": le}
_SIZE = ("", "Small", "Medium", "Large")
# Don't propose placing a valuable target next to a self-destructive effect.
_UNSAFE = {"TActionCardSlow", "TActionCardFreeze", "TActionCardDisable", "TActionCardDestroy",
           "TActionCardFlyingStop", "TActionCardTransform", "TActionCardRepair"}


def _matches(test, card, facts, width):
    """Unknown dynamic conditions do not give static credits, even under negation."""
    if not test:
        return True
    tags, attrs, output, hidden = facts
    kind = test.get("$type")
    if kind in ("TCardConditionalAnd", "TCardConditionalOr"):
        flags = [_matches(t, card, facts, width) for t in test["Conditions"]]
        if None in flags:
            return None
        match = all(flags) if kind == "TCardConditionalAnd" else any(flags)
    elif kind in ("TCardConditionalTag", "TCardConditionalHiddenTag"):
        allowed = hidden if kind == "TCardConditionalHiddenTag" else tags
        want = set(test["Tags"])
        match = {"All": want <= allowed, "Any": not want.isdisjoint(allowed),
                 "None": want.isdisjoint(allowed)}.get(test.get("Operator"))
    elif kind == "TCardConditionalAttribute":
        value = test.get("ComparisonValue") or {}
        op = _COMPARE.get(test.get("ComparisonOperator"))
        if not op or value.get("$type") != "TFixedValue" or value.get("Value") is None:
            return None
        match = op(attrs.get(test["Attribute"], 0), value["Value"])
    elif kind == "TCardConditionalSize":
        match = _SIZE[width] in test["Sizes"]
    elif kind == "TCardConditionalCanCrit":
        match = output
    elif kind == "TCardConditionalId":
        match = test.get("Id") == card.get("template")
    elif kind == "TCardConditionalTier":
        match = card.get("tier") in test["Tiers"]
    elif kind == "TCardConditionalHasEnchantment":
        ench = card.get("enchant")
        match = bool(ench and ench != "None") and test.get("Enchantment") in (None, ench)
    else:
        return None
    return None if match is None else match != bool(test.get("IsNot"))


def _mode(node, action, attrs):
    kind = node["$type"]
    if kind == "TTargetCardXMost" and node.get("TargetSection") == "SelfHand":
        return _ENDS.get(node.get("TargetMode"))
    if kind == "TTargetCardPositional" and node.get("Origin") == "Self":
        return _MODES.get(node.get("TargetMode"))
    if node.get("TargetSection") != "SelfNeighbors":
        return None
    if kind == "TTargetCardSection":
        return "adjacent"
    if kind != "TTargetCardRandom" or node is not action.get("Target"):
        return None
    key = {"TActionCardHaste": "HasteTargets", "TActionCardCharge": "ChargeTargets"}.get(action.get("$type"))
    fixed = action.get("TargetCount")
    count = attrs.get(key) if fixed is None else (
        fixed.get("Value") if fixed.get("$type") == "TFixedValue" else None)
    if count == 1:
        return "single"
    return "adjacent" if count and count >= 2 else None


class Rules:
    """Compile once from the entire inventory; membership changes on every board."""

    def __init__(self, state, inv, links):
        self.inv = inv
        self.kinds = set()
        self.rules = []
        self.single = {}
        ids = links.targets
        excluded = set(state.get("state", {}).get("selection") or ())
        cards = {c["id"]: c for c in state["cards"] if c.get("owner") == "player"
                 and c.get("id") not in excluded and (c.get("id") in ids or c.get("type") == "Skill")}
        # A multiplier buff on a fast multicast weapon can be worth more than
        # the same buff on a single-shot item. Only used to prioritize recipients.
        self.rate = {}
        for k, (_, attrs, output, _) in ids.items():
            casts = max(1, attrs.get("Multicast", 1))
            cd = attrs.get("CooldownMax", 0)
            self.rate[k] = 1 + .15 * output + (.25 * min(4, 3000*casts/cd) if cd else 0)
        for source, card in sorted(cards.items()):
            data = client_text.record(card)
            if card.get("tier") not in (data.get("Tiers") or {}):
                continue
            owner = source if source in ids else None
            attrs = ids[source][1] if owner is not None else {}
            counters, comparisons = {}, []
            for entry in active_effects(dict(card, observed=card.get("attributes") or {}), data):
                if entry.get("ActiveIn") == "StashOnly":
                    continue
                action = entry.get("Action") or {}
                if action.get("$type") in _UNSAFE:
                    continue
                for node in _nodes(entry):
                    if node["$type"] == "TPrerequisiteCardAttributeComparator" and node.get("Comparison") == "Equal":
                        comparisons.append((node.get("Attribute"), node.get("AttributeOther")))
                    mode = _mode(node, action, attrs)
                    if not mode or (owner is None and mode not in _ENDS.values()):
                        continue
                    # Count gates do not score like a pair of independent links.
                    if mode == "adjacent":
                        for gate in entry.get("Prerequisites") or ():
                            if gate.get("$type") != "TPrerequisiteCardCount" or gate.get("Subject") is not node:
                                continue
                            if gate.get("Comparison") == "Equal" and gate.get("Amount") == 0:
                                mode = "isolated"
                            elif gate.get("Comparison") == "GreaterThanOrEqual" and gate.get("Amount") == 2:
                                mode = "both"
                    if mode in ("left_side", "right_side") and (action.get("Value") or {}).get("$type") == "TReferenceValueCardCount":
                        counters[action.get("AttributeType")] = mode
                    targets = {k: self.rate[k] for k, facts in ids.items()
                               if (k != owner or (mode in _ENDS.values() and not node.get("ExcludeSelf")))
                               and (action.get("$type") != "TActionCardReload" or k in links.ammo)
                               and _matches(node.get("Conditions"), cards[k], facts, inv.widths[k])}
                    if targets:
                        self.kinds.add(mode)
                        self.rules.append((owner, mode, targets))
                        if mode == "single" and action.get("$type") == "TActionCardHaste":
                            self.single[source] = frozenset(targets)
            if owner is not None and any({counters.get(a), counters.get(b)} == {"left_side", "right_side"}
                                         for a,b in comparisons):
                self.rules.append((owner, "center", {}))
                self.kinds.add("center")
        self.active = bool(self.rules)

    def targeted(self, board):
        """Visible targets at placement time, in physical order. Stash sources are absent."""
        found = {}
        if self.single:
            slots = dict(board)
            for source, eligible in self.single.items():
                if source not in slots:
                    continue
                pos = slots[source]
                end = pos + self.inv.widths[source]
                found[source] = tuple(k for k, start in board if k in eligible
                                      and (start == end or start + self.inv.widths[k] == pos))
        return found

    def score(self, board):
        if not self.active or not board:
            return 0.
        order = [k for k, _ in board]
        indices = {k:i for i,k in enumerate(order)}
        touch = [board[i][1] + self.inv.widths[k] == board[i+1][1]
                 for i,k in enumerate(order[:-1])]
        total = 0.
        for src, mode, targets in self.rules:
            if src is not None and src not in indices:
                continue
            if mode in ("leftmost", "rightmost"):
                scan = order if mode == "leftmost" else reversed(order)
                total += 2 * next((targets[k] for k in scan if k in targets), 0)
                continue
            i = indices[src]
            if mode == "center":
                total += 3 * (i * 2 == len(board)-1)
            elif mode in ("left_side", "right_side"):
                side = order[:i] if mode == "left_side" else order[i+1:]
                total += sum(targets.get(k,0) for k in side)
            else:
                left = targets.get(order[i-1],0) if i and touch[i-1] else 0
                right = targets.get(order[i+1],0) if i<len(touch) and touch[i] else 0
                if mode == "single":
                    # One roll among valid neighbors. Never credit both.
                    total += (left+right)/2 if left and right else (left+right)*1.15
                elif mode == "both":
                    total += (left+right) if left and right else 0
                elif mode == "isolated":
                    total -= left+right
                else:
                    total += (left if mode!="right" else 0) + (right if mode!="left" else 0)
        return total

    def variants(self, board):
        """Keep gaps as cells and order changes local; also try both ends of a chain."""
        if not self.active or len(board)<2:
            return
        board = tuple(map(tuple,board))
        tokens, pos = [], self.inv.low
        for k, start in board:
            tokens.extend([None]*(start-pos))
            tokens.append(k)
            pos = start + self.inv.widths[k]
        tokens.extend([None]*(self.inv.high+1-pos))
        placed = set(tokens)
        layouts = {tuple(tokens): None}
        def move(key, destination):
            seq = tokens.copy()
            seq.remove(key)
            seq.insert(destination,key)
            layouts.setdefault(tuple(seq),None)

        by_source = defaultdict(set)
        for src, mode, targets in self.rules:
            if src is not None and src not in placed:
                continue
            useful = [k for k in tokens if k in targets]
            if mode in ("leftmost","rightmost"):
                if len(useful)>1:
                    for key in sorted(useful,key=targets.get,reverse=True):
                        move(key,0 if mode=="leftmost" else len(tokens)-1)
                continue
            if mode!="center" and not useful:
                continue
            by_source[src].add(mode)
            i = tokens.index(src)
            if mode == "single":
                # Move the pair together. Each orientation keeps one possible
                # receiver isolated even if other items at both ends lack a CD.
                for key in useful:
                    rest = [k for k in tokens if k not in (src,key)]
                    layouts.setdefault((src,key,*rest),None)
                    layouts.setdefault((*rest,key,src),None)
                for gap, k in enumerate(tokens):
                    if k not in targets and abs(gap-i)>1:
                        for j in (i-1,i+1):
                            if 0<=j<len(tokens) and tokens[j] in targets:
                                seq=tokens.copy()
                                seq[j],seq[gap]=seq[gap],seq[j]
                                layouts.setdefault(tuple(seq),None)
            elif mode in ("left","right","adjacent","both"):
                for key in useful:
                    rest = tokens.copy()
                    rest.remove(key)
                    at = rest.index(src)
                    if mode!="right":
                        move(key,at)
                    if mode!="left":
                        move(key,at+1)
                if mode in ("adjacent","both") and len(useful)>=2:
                    # Neither neighbor may qualify in the starting layout. One
                    # insertion would then miss two-sided activation entirely.
                    a,b = sorted(useful,key=targets.get,reverse=True)[:2]
                    tail = [k for k in tokens if k not in (a,src,b)]
                    j = max(0,min(i-1,len(tail)))
                    layouts.setdefault((*tail[:j],a,src,b,*tail[j:]),None)
                    layouts.setdefault((*tail[:j],b,src,a,*tail[j:]),None)
        for src in by_source:
            for j in range(len(tokens)):
                move(src,j)

        layouts.pop(tuple(tokens))
        ranked = []
        for seq in layouts:
            pos, candidate = self.inv.low, []
            for k in seq:
                if k is not None:
                    candidate.append((k,pos))
                pos += self.inv.widths[k] if k is not None else 1
            layout = tuple(candidate)
            if self.inv.legal(layout):
                ranked.append((self.score(layout),layout))
        ranked.sort(key=lambda p:-p[0])
        for _,layout in ranked[:40]:
            yield layout
