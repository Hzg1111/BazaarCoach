"""Search many sets first, then challenge strong orders without displacing them."""
from collections import Counter
from itertools import chain

import human_rules
import position_priors


def members(board):
    return frozenset(dict(board))


class Plan:
    """Lives for one immutable snapshot, never stores combat outcomes."""
    def __init__(self, *, quick=False):
        # Only the quick request gets a wider one-pair wave. Deep runs still
        # freeze their established 24 and 64 anchors in exactly the same order.
        self.first_wave = 32 if quick else 24
        self.pairs = []
        self.kinds = []
        self.breadth = self.depth = self.community = 0
        self.active = False
        self.probed = 0
        self.guarded = False

    def start(self, state, inv, links, key_for):
        self.inv, self.key_for = inv, key_for
        self.rules = human_rules.Rules(state, inv, links)
        templates = {c["id"]: str(c.get("template") or "").lower()
                     for c in state["cards"] if c.get("id") in inv.widths}
        self.adj, self.before, self.left, self.right = position_priors.edges(templates)
        self.learned = any((self.adj, self.before, self.left, self.right))
        self.active = self.rules.active or self.learned
        self.kinds = sorted(self.rules.kinds)

    def preference(self, board):
        """Similar orders get a small nudge. No prior is used by combat ranking."""
        if not self.learned or not board:
            return 0.
        slots = dict(board)
        n = self.left.get(board[0][0], 0.) + self.right.get(board[-1][0], 0.)
        for (a, p), (b, q) in zip(board, board[1:]):
            if p + self.inv.widths[a] == q:
                n += self.adj.get((a,b), 0.)
        for (a,b), value in self.before.items():
            if a in slots and b in slots and slots[a] < slots[b]:
                n += value * .5
        return n

    def _prior_moves(self, board):
        """Preserve the gap tokens while applying one empirical position rule."""
        if not self.learned:
            return
        widths = self.inv.widths
        seq, pos = [], self.inv.low
        for k, slot in board:
            seq += [None] * (slot-pos)
            seq.append(k)
            pos = slot + widths[k]
        seq += [None] * (self.inv.high+1-pos)
        def packed(order):
            result, pos = [], self.inv.low
            for k in order:
                if k is not None:
                    result.append((k,pos))
                pos += widths[k] if k is not None else 1
            return tuple(result)
        for k, _ in board:
            if k in self.left or k in self.right:
                tail = [v for v in seq if v != k]
                if k in self.left:
                    yield packed([k, *tail])
                if k in self.right:
                    yield packed([*tail, k])
        for a,b in dict.fromkeys(chain(self.adj, self.before)):
            if a in seq and b in seq:
                for moving, fixed in ((a,b), (b,a)):
                    rest = seq.copy()
                    rest.remove(moving)
                    rest.insert(rest.index(fixed) + int(moving == b), moving)
                    yield packed(rest)

    def _ranked(self, board):
        old = self.rules.score(board)
        prior = self.preference(board)
        targets = self.rules.targeted(board)
        found = {board}
        scored = []
        for layout in chain(self.rules.variants(board), self._prior_moves(board)):
            if layout in found or not self.inv.legal(layout):
                continue
            found.add(layout)
            mech = self.rules.score(layout)
            popularity = self.preference(layout)
            # A single random haste can have two legitimate beneficiaries.
            # Retain the two hypotheses separately, including if an edge buff
            # makes the mechanically optimal order different for each.
            aimed = tuple((k, ids[0]) for k,ids in self.rules.targeted(layout).items()
                          if len(ids)==1 and targets.get(k)!=ids)
            if not aimed and mech <= old and popularity <= prior:
                continue
            # A frequently seen orientation cannot erase a broken trigger chain.
            rank = mech + min(.8, .35*popularity)
            scored.append((rank, layout, aimed, popularity > prior))
        scored.sort(key=lambda z:-z[0])
        yielded, tried = set(), set()
        for _, layout, aimed, data in scored:
            if aimed and not tried.intersection(aimed):
                tried.update(aimed)
                yielded.add(layout)
                yield layout, 'target', data
        for _, layout, _, data in scored:
            if layout not in yielded:
                yield layout, 'pattern' if data else 'rule', data

    def guard(self, initial, options):
        """Pin the stock discovery path, before selecting additional proposals.

        Freeze the discovery prefix and reserve the local expansion stream,
        pure moves and direct swaps. Equivalent effects can already be in
        a previous wave. No saved replay or enemy is consulted.
        """
        self.guarded = True
        self.options = options
        self.initial = initial
        self.original = members(self.inv.original)
        self.locked = set()
        self.aimed = 0
        self.changed = set()
        self.restored = 0
        self.queued = set()

    def _is_anchor(self, i, board, key):
        from tempo_search import PREFIX, _replaceable
        # _replaceable identifies the stream of local 2.4.1 extensions.
        return (i < PREFIX or members(board) == self.original or key in self.direct
                or (self.initial and _replaceable(i, board, dict(self.inv.original))))

    def _isolate(self, board):
        """A cheap same-roster proposal for a *new*, unprobed loadout.

        Never rotate an anchor. Retain an original receiver and all other
        links whenever possible. The complete challenger pass can preserve
        either orientation even if this conservative test rejects a move.
        """
        source = self.rules.targeted(board)
        split = [(k,v) for k,v in source.items() if len(v)==2]
        if not split:
            return
        widths = self.inv.widths
        order = []
        pos = self.inv.low
        for k,start in board:
            order.extend([None]*(start-pos))
            order.append(k)
            pos = start+widths[k]
        order.extend([None]*(self.inv.high+1-pos))
        def moves(src, pair):
            i = order.index(src)
            for j,k in enumerate(order):
                if k not in self.rules.single[src] and k != src:
                    for a in (i-1, i+1):
                        seq = order.copy()
                        seq[a],seq[j] = seq[j],seq[a]
                        yield seq
            for receiver in pair:
                rest = [k for k in order if k not in (src,receiver)]
                yield [src,receiver,*rest]
                yield [*rest,receiver,src]
        best, value = None, self.rules.score(board)
        for src,pair in split:
            for seq in moves(src,pair):
                pos, items = self.inv.low, []
                for k in seq:
                    if k is not None:
                        items.append((k,pos))
                    pos += widths[k] if k is not None else 1
                other = tuple(items)
                score = self.rules.score(other)
                if score > value and self.inv.legal(other):
                    best,value = other,score
        return best

    def _allocate(self, boards, floor, seats, parked):
        """Admit distinct rosters only after setting aside protected slots."""
        keys = {self.key_for(b) for b in boards}
        seen = {members(b) for b in boards[:floor]}
        repeated, spare = [], []
        for i in range(floor,len(boards)):
            board = boards[i]
            roster, key = members(board), self.key_for(board)
            if self._is_anchor(i,board,key):
                self.locked.add(i)
            elif roster in seen:
                repeated.append(i)
            else:
                spare.append(i)
            seen.add(roster)
        budget = max(0, seats-len(self.pairs))
        # Prefer repeat visits. At most one new (non-anchor) set per wave
        # may be traded when no repeat is available.
        self.seats = list(reversed(repeated))[:budget]
        if budget and not self.seats and spare:
            self.seats = [min(spare, key=lambda i:(self.rules.score(boards[i]), -i))]
        self.allowance = seats
        def replace(i, other):
            key = self.key_for(other)
            if key in keys or key in parked or key in self.direct:
                return False
            prev = self.key_for(boards[i])
            keys.remove(prev)
            parked[prev] = boards[i]
            keys.add(key)
            boards[i] = other
            self.changed.add(i)
            return True
        if self.rules.single and repeated:
            # A proven source may be split between two receivers. Nominate
            # an alternate without modifying the protected order, before
            # spending the other duplicate slots on new equipment.
            waiting = {}
            served = set()
            for i,b in enumerate(boards):
                if i in self.seats:
                    continue
                for src,hits in self.rules.targeted(b).items():
                    pair = members(b),src
                    if len(hits)==1:
                        served.add(pair)
                    elif len(hits)==2 and pair not in self.queued:
                        waiting.setdefault(pair,b)
            backlog = (b for pair,b in waiting.items() if pair not in served)
            for i in [j for j in repeated if j not in self.seats][::3]:
                for b in backlog:
                    self.queued.update((members(b),k) for k in self.rules.targeted(b))
                    other = self._isolate(b)
                    if other and replace(i,other):
                        self.aimed += 1
                        break
        if self.options is not None:
            for i in repeated:
                if i in self.seats or i in self.changed:
                    continue
                for b in self.options:
                    ids = members(b)
                    if ids not in seen and self.inv.legal(b) and replace(i, b):
                        seen.add(ids)
                        self.breadth += 1
                        break
                else:
                    self.options = None
                    break
        if self.rules.single:
            # Re-orient only untested, unprotected proposals without another
            # representative in this wave. No extra battle is consumed.
            counts = Counter(members(b) for b in boards)
            for i in spare:
                if i in self.seats or counts[members(boards[i])] != 1:
                    continue
                other = self._isolate(boards[i])
                if other and replace(i,other):
                    self.aimed += 1

    def reserve(self, generated, protected, floor, allowance):
        """Only seats not sent to the worker can be reused by the deep pass."""
        self.seats = []
        if not self.active or len(generated)<3:
            return
        self.allowance = allowance
        counts = Counter(members(b) for b in generated)
        original = members(self.inv.original)
        end = max(floor, min(len(generated)//2, 256), 1)
        candidates = [(i,members(b)) for i,b in enumerate(generated)
                      if i>=end and members(b)!=original and self.key_for(b) not in protected]
        # Use redundant supports before taking the last general slots.
        for repeated in (True,False):
            for i,roster in reversed(candidates):
                if len(self.seats)>=self.allowance-len(self.pairs):
                    break
                if i in self.seats or (counts[roster]>1)!=repeated:
                    continue
                if not repeated and len(generated)<24:
                    continue
                self.seats.append(i)
                counts[roster]-=1
        self.seats.sort(reverse=True)

    def deepen(self, generated, leaders, parked):
        """Pair independent algorithm leaders with one or more legal challenges."""
        boards = list(generated)
        index = {self.key_for(b):i for i,b in enumerate(boards)}
        seats = list(self.seats)
        reserved = set(seats)
        anchors = set(leaders)
        children = {b for _,b,_ in self.pairs}
        streams = []
        attempts = Counter(a for a,_,_ in self.pairs)
        for parent in leaders:
            if boards[parent] and (not self.guarded or attempts[parent]<2):
                streams.append((parent, self._ranked(boards[parent])))
        # One chance per strong family before giving any a second orientation.
        for _ in range(3):
            if not streams:
                break
            more = []
            for parent,stream in streams:
                if len(self.pairs)>=self.allowance:
                    break
                for board,kind,learned in stream:
                    key = self.key_for(board)
                    child = index.get(key)
                    if key in parked or child in children or child in anchors or child==0:
                        continue
                    if child is None:
                        if not seats:
                            continue
                        child = seats.pop()
                        reserved.remove(child)
                        removed = self.key_for(boards[child])
                        parked[removed] = boards[child]
                        del index[removed]
                        boards[child] = board
                        index[key] = child
                        self.depth += 1
                        if self.guarded:
                            self.changed.add(child)
                    elif child in reserved:
                        seats.remove(child)
                        reserved.remove(child)
                    self.pairs.append((parent,child,kind))
                    self.community += int(learned)
                    children.add(child)
                    attempts[parent] += 1
                    if not self.guarded or attempts[parent]<2:
                        more.append((parent,stream))
                    break
            streams = more
        return boards

    def waves(self, generated, direct, probe=None, initial=0):
        """Freeze each lower level before probing any of the next level.

        The first two levels can match existing orders without displacing
        the 64-way batch. Later levels use measured, distinct leaders.
        Identical effects in the future reclaim the displaced reserve slot.
        """
        if not self.active or len(generated)<3:
            return generated
        self.pairs, self.depth, self.community = [], 0, 0
        raw, boards, parked, keys = list(generated), [], {}, set()
        done = set(range(initial))
        protected = {self.key_for(b) for b in direct}
        if self.guarded:
            self.direct = protected
        for end, seats in ((self.first_wave,1),(64,2),(128,3),(256,4),(512,6),(2048,9)):
            floor = len(boards)
            if floor>=len(raw):
                break
            for b in raw[floor:end]:
                key = self.key_for(b)
                if key in keys:
                    key,b = parked.popitem()
                    if self.guarded:
                        self.restored += 1
                boards.append(b)
                keys.add(key)
            if len(boards)<3:
                continue
            if self.guarded:
                self._allocate(boards, floor, seats, parked)
            else:
                self.reserve(boards, protected, floor, seats)
            if end<=64 or probe is None:
                # Always keep the reference layout. Static scores order
                # nominations only; all pairs still go through confirmation.
                seen = {members(boards[a]) for a,_,_ in self.pairs}
                leaders = []
                for i, b in enumerate(boards):
                    if i not in self.seats and b and members(b) not in seen:
                        leaders.append(i)
                        seen.add(members(b))
                    if len(leaders)>=6:
                        break
            else:
                ids = [i for i in range(len(boards)) if i not in done and i not in self.seats]
                if not ids:
                    continue
                leaders = probe(boards, ids)
                done.update(ids)
            boards = self.deepen(boards,leaders,parked)
            keys = {self.key_for(b) for b in boards}
        self.probed = len(done)
        return dict.fromkeys(boards)

    def required(self):
        return {i for a,b,_ in self.pairs for i in (a,b)}

    def report(self):
        return dict(anchors=len(getattr(self, 'locked', ())), oriented=getattr(self, 'aimed', 0),
                    restored=getattr(self, 'restored', 0), pairs=self.pairs, proposals=self.depth, community=self.community,
                    extraRosters=self.breadth, kinds=self.kinds, broadTested=self.probed)
