"""One legal inventory for snapshot ingestion, search, shops and paired replays."""
import re

import client_text

_WIDTH = {"Small": 1, "Medium": 2, "Large": 3}
_STASH = 10


def _width(card):
    # Coach exports card.Size, already adjusted for Tiny. If only a template
    # size is available, shrink it once, never shrink an observed size twice.
    seen = _WIDTH.get(card.get("size"))
    tiny = (card.get("attributes") or {}).get("Tiny", 0)
    if seen is not None and not tiny:
        return seen
    base = _WIDTH.get(client_text.record(card).get("Size"))
    if not base:
        return seen
    if tiny:
        base = max(1, base - 1)
    return min(seen, base) if seen is not None else base


def _slot(card):
    m = re.fullmatch(r"Socket_([0-9])", str(card.get("socket")))
    return int(m[1]) if m else None


def _bounds(attrs, occupied, warnings):
    # Some Alpha snapshots also include a bit mask (120 = sockets 3..6).
    mask = attrs.get("UnlockedSlots")
    if type(mask) is int and 0 < mask < 1024:
        slots = [i for i in range(10) if mask & (1 << i)]
        if len(slots) == slots[-1] - slots[0] + 1:
            return slots[0], slots[-1]
    level = attrs.get("Level")
    if type(level) is int and level >= 1:
        return max(0, 4 - level), min(9, 5 + level)
    warnings.append("等级未知，仅使用能从原站位和初始棋盘确认的格子")
    # Board unlocks are symmetric. Each observed slot proves its mirror too.
    low = min([3] + [min(i, 9 - i) for i in occupied])
    return low, 9 - low


def locked(card):
    """A non-stashable card may move, but that exact instance must stay equipped."""
    data = client_text.record(card) or {}
    extra = (data.get("Enchantments") or {}).get(card.get("enchant")) or {}
    return any("Unstashable" in (source.get(field) or ())
               for source in (card, data, extra)
               for field in ("tags", "hiddenTags", "Tags", "HiddenTags"))


def _occupy(used, start, width, low=0, high=9):
    if type(start) is not int or not width or start < low or start + width > high + 1:
        return None
    mask = ((1 << width) - 1) << start
    return None if used & mask else used | mask


class Inventory:
    def __init__(self, state, *, check_locks=True):
        selected = set((state.get("state") or {}).get("selection") or ())
        # Shop trials add candidates, not physical stash slots. The worker
        # still uses the actual ten-slot bench for effects during combat.
        trials = set(state.get("_purchase", {}).get("ids", ()))
        self.widths, self.original, self.stash, self.locked = {}, [], [], set()
        self.trials = set()
        self.warnings = []
        hand, reserve = 0, 0
        for c in state.get("cards") or ():
            key = c.get("id")
            if c.get("owner") != "player" or c.get("type") != "Item" or key in selected:
                continue
            width, slot = _width(c), _slot(c)
            if not isinstance(key,str) or not key or key in self.widths or not width:
                raise ValueError("物品实例编号或尺寸不明确")
            self.widths[key] = width
            if c.get("section") == "Hand":
                hand = _occupy(hand, slot, width)
                if hand is None:
                    raise ValueError("场上位置缺失、重叠或越界")
                self.original.append((key, slot))
                if check_locks and locked(c):
                    self.locked.add(key)
            elif c.get("section") == "ShopPreview" and key in trials:
                self.trials.add(key)
                self.stash.append(key)
            elif c.get("section") == "Stash":
                reserve = _occupy(reserve, slot, width)
                if reserve is None:
                    raise ValueError("仓库位置缺失、重叠或越界")
                self.stash.append(key)
            else:
                raise ValueError("等待物品落位")
        self.original.sort(key=lambda pair:pair[1])
        occupied = {i for i in range(10) if hand & (1 << i)}
        attrs = (state.get("player") or {}).get("attributes") or {}
        self.low, self.high = _bounds(attrs, occupied, self.warnings)
        if not occupied.issubset(range(self.low, self.high+1)):
            raise ValueError("站位超出当前已解锁范围")
        self.capacity = self.high - self.low + 1
        self.hand_used = hand.bit_count()
        self.reserve = reserve
        self.minimum = max(0, self.hand_used + reserve.bit_count() - _STASH)
        if trials != self.trials:
            raise ValueError("商店候选与实际物品不一致")

    def legal(self, board):
        """Check distinct owned instances, real widths, container limits and locks."""
        occupied, seen = 0, set()
        for k, slot in board:
            if k in seen:
                return False
            seen.add(k)
            occupied = _occupy(occupied, slot, self.widths.get(k), self.low, self.high)
            if occupied is None:
                return False
        # In a comparison the player decides which displaced cards to keep.
        # Regular formation searches retain the physical storage constraint.
        return self.locked <= seen and (occupied.bit_count() >= self.minimum or
                                        bool(self.trials) and self.trials <= seen)


def space_available(state):
    try:
        inventory = Inventory(state,check_locks=False)
    except ValueError:
        return {}
    return dict(capacity=inventory.capacity,used=inventory.hand_used,
                free=inventory.capacity-inventory.hand_used,estimated=bool(inventory.warnings),
                stash_free=_STASH-inventory.reserve.bit_count())
