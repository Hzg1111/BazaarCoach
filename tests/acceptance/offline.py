"""P0 contracts exercised without game assets. Only external inputs are substituted."""
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from inspect import signature
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import placements
import pve_bridge
import review_trials
import shop_compare
import simulation


def item(key, section, slot, width=1, *, locked=False):
    return dict(id=key, name=key, type="Item", template=key, tier="Gold",
                size=("Small", "Medium", "Large")[width-1], owner="player",
                section=section, socket=f"Socket_{slot}", attributes={},
                tags=["Unstashable"] if locked else [])


def frame(cards, level=1):
    event = dict(id="event", type="EventEncounter", template="e", name="Shop")
    return dict(source="coach_snapshot", session="a"*32, seq=1, run=dict(day=1, hour=2),
                state=dict(name="Choice", selection=["event"]), cards=cards+[event],
                player=dict(hero="Vanessa", attributes=dict(Level=level, HealthMax=300, Gold=50)))


def valid_sockets(check):
    # Independent finite model. One legal item in the opposite container is allowed
    # to occupy the same socket. Classify out-of-bounds before checking overlaps.
    for section, other in (("Stash", "Hand"), ("Hand", "Stash")):
        counts = Counter()
        for w1, w2, x, y in product((1, 2, 3), (1, 2, 3), range(10), range(10)):
            a, b = set(range(x, x+w1)), set(range(y, y+w2))
            kind = "bounds" if max(a | b) >= 10 else "overlap" if a & b else "legal"
            counts[kind] += 1
            state = frame([item("C", other, 3), item("A", section, x, w1),
                           item("B", section, y, w2)], level=4)
            ready = pve_bridge._settled(state)
            accepted = pve_bridge._event(state) is not None
            check.equal(section+"-"+kind, dict(settled=ready, accepted=accepted),
                        dict(settled=kind == "legal", accepted=kind == "legal"),
                        start=[x, y], width=[w1, w2])
        check.equal("counts", dict(counts), dict(legal=516, overlap=213, bounds=171), section=section)
    for key, slot, expected in (("B", 3, True), ("B", None, False), ("A", 1, False), ("B", 0, True)):
        state = frame([item("A", "Hand", 3), item(key, "Stash", slot)])
        check.equal("transition", pve_bridge._event(state) is not None, expected, id=key, slot=slot)


def locked_items(check):
    # The small oracle permits gaps and rearrangement without sharing production
    # width, rank, deduplication or placement helpers. Check a subset, not equality.
    legal = {tuple(sorted((k, s) for k, s in zip("AB", pair) if s >= 0))
             for pair in product((-1, 3, 4, 5, 6), repeat=2)
             if pair[0] >= 0 and pair[0] != pair[1]}
    check.equal("domain", len(legal), 16)

    def record(card):
        hidden = ["Unstashable"] if mode == "hidden" and card["id"] == "A" else []
        tier = dict(Attributes=card["attributes"])
        return dict(Size=card["size"], Tiers={card["tier"]: tier}, Tags=card["tags"], HiddenTags=hidden)

    def audit(label, boards, cap, *, small=False):
        if not boards:
            raise RuntimeError(f"Empty candidate list at {label}")
        bad = next((b for b in boards if ("A" not in dict(b) or
                    (small and tuple(sorted(map(tuple, b))) not in legal))), None)
        check.equal(label, bad is None, True, mode=mode, cap=cap, firstInvalid=bad, locked="A")

    for mode in ("visible", "hidden", "unlocked"):
        original = item("A", "Hand", 3, locked=mode == "visible")
        state = frame([original, item("B", "Stash", 0)])
        offer = dict(item("B", "", 0), owner=None, attributes={"BuyPrice": 3})
        store = frame([original, offer])
        store["state"] = dict(name="Encounter", selection=["B"])
        cart = shop_compare.offers(store)
        bought = shop_compare.purchase(store, cart, {"Small": {"Gold": 2}})
        with patch.object(placements.client_text, "record", record):
            for cap, shop_cap in ((24, 10), (64, 14), (128, 20), (256, 28), (512, 40)):
                search = placements.generate(state, limit=cap)
                boards = simulation._review_boards(state, search)
                check.equal("baseline", dict(boards[0]), {"A": 3}, cap=cap, mode=mode)
                check.equal("alternative", any("B" in dict(b) for b in boards), True, cap=cap, mode=mode)
                paid = shop_compare.candidates(bought, cart, [[("A", 3)]], [], shop_cap)[1:]
                check.equal("offers", bool(paid) and all("B" in dict(b) for b in paid), True, cap=cap)
                if mode == "unlocked":
                    check.equal(mode, any(dict(b) == {"B": 3} for b in boards), True, cap=cap)
                    continue
                audit(mode, search["layouts"], cap, small=True)
                audit("review", boards, cap, small=True)
                audit("shop", paid, cap, small=True)
                retry = dict(seed=1234, board=[("A", 3), ("B", 4)])
                audit("retry", placements.generate(state, limit=cap, retry=retry)["layouts"], cap, small=True)
                copy = dict(item("B", "Stash", 0), template="A", tier="Diamond")
                peers = placements.generate(frame([original, copy]), limit=cap)
                audit("copies", peers["layouts"], cap, small=True)

            if mode == "unlocked":
                continue
            # Exercise the real prefix callback before _review_boards and the
            # subsequent neighborhood expansion. The starting layouts are valid.
            cards = [item(k, "Hand" if i < 10 else "Stash", i % 10,
                          locked=k == "A" and mode == "visible")
                     for i, k in enumerate("ABCDEFGHIJKLMNOP")]
            for i, card in enumerate(cards):
                card["attributes"] = dict(DamageAmount=i+1, CooldownMax=3000)
            def leaders(prefix):
                audit("prefix", prefix, 512)
                return [i for i, b in enumerate(prefix) if "A" in dict(b)][:6]
            if "probe_leaders" in signature(placements.generate).parameters:
                deep = placements.generate(frame(cards, 5), limit=512, probe_leaders=leaders)
                check.equal("depth-path", deep.get("expanded", 0) > 0, True, mode=mode, path="multistart")
            else:
                # The stable search has no prefix callback. Check the same
                # inventory at depth 512 and its separately generated 64 prefix.
                head = placements.generate(frame(cards, 5), limit=64)
                deep = placements.generate(frame(cards, 5), limit=512)
                audit("prefix", head["layouts"], 64)
                check.equal("depth-path", len(deep["layouts"]) > 64 and
                            deep["layouts"][:64] == head["layouts"], True, mode=mode, path="stable")
            audit("deep", deep["layouts"], 512)


def paired_review(check):
    reports, expected = [], []
    for background, (prior, challenger) in product((False, True), ((250, 230), (230, 230), (110, 250))):
        n = 16 if background else 64
        def result(i):
            return dict(layout=i, enemy=0, outcomes="W"*n if i else "W"*(n-1)+"L",
                        opening_hp=600, ms=1000, hp=200, enemy_hp=0, shield=0,
                        crits=0, storm=0, unsupported=[], errors=[])
        monster = dict(index=3, name="Target", hp=600, unknown=False)
        boards = [[("A", 3)], [("B", 3)]]
        entry = simulation._report(monster, [result(0), result(1)], ["A", "B"], seeking=True)
        info = dict(mode="pve", key="test", rows=[dict(index=3, name="Target", preset_hp=600, hp=0)])
        cards = [dict(id=i+1, name=k, tier="Gold", enchant=None, width=1, source=3 if not i else 0,
                      **{"from": -1 if i else 3, "to": 3 if i else -1}) for i, k in enumerate("AB")]
        report = pve_bridge._summary(info, dict(mode="pve", tested=2, samples=n, layouts={1: cards},
                                               _boards=boards, reports=[entry]))
        report["reportId"] = 1
        tracker = review_trials.Reviews()
        tracker.seed = 123456789
        tracker.bind(report, boards)
        req = tracker.request(report, 3)
        if not req or not req.verify or dict(req.board) != {"B": 3}:
            raise RuntimeError("Fixture did not reach the review of the selected challenger")
        seeds = [[], []]

        @contextmanager
        def worker(packet, warnings, timeout):
            def run(batch):
                rows = []
                for i, enemy in batch["pairs"]:
                    count = batch["samples"]
                    offset = len(seeds[i])
                    seeds[i].extend(batch["seed"]+j*7919 for j in range(count))
                    wins = (prior, challenger)[i]
                    outcomes = "".join("W" if t < wins else "L" for t in range(offset, offset+count))
                    rows.append(dict(layout=i, enemy=enemy, outcomes=outcomes, errors=[], unsupported=[], storm=0))
                return rows
            yield run

        state = frame([item("A", "Hand", 3), item("B", "Stash", 0)])
        with patch.object(review_trials.opponents, "choose", return_value=dict(mode="pve", enemies=[monster])), \
             patch.object(review_trials.battle_engine, "request", return_value={}), \
             patch.object(review_trials.battle_engine, "worker", worker):
            result_row = review_trials.verify(state, req, lambda: True,
                                              progress=(lambda _: None) if background else None)
        mode = "background" if background else "manual"
        check.equal(mode, dict(original=len(seeds[0]), candidate=len(set(seeds[1])), paired=seeds[0] == seeds[1]),
                    dict(original=256, candidate=256, paired=True), originalWins=prior, candidateWins=challenger)
        if not background and prior == 250:
            # Older wire packets can contain only a single-board audit.
            legacy = deepcopy(report)
            legacy["rows"][0]["audit"] = dict(samples=256, wins=230, draws=0, losses=26)
            reports.append(legacy)
            expected.append(("unpaired", False, None, "legacy"))
        tracker.apply(report, req, result_row)
        keep = challenger > prior
        check.equal("retain" if keep else "withdraw", dict(tracker.plans[3]),
                    {"B" if keep else "A": 3}, mode=mode, original=prior, candidate=challenger)
        reports.append(report)
        expected.append(("view", keep, max(prior, challenger), mode))

    cmd = ["pwsh", "-NoProfile", "-NonInteractive", "-File",
           str(Path(__file__).resolve().parents[1]/"plugin/test_hud.ps1"), "-Python", sys.executable, "-ReviewProbe"]
    observed = json.loads(subprocess.check_output(cmd, input=json.dumps(reports), encoding="utf8", timeout=60))
    for view, (label, optimized, wins, mode) in zip(observed, expected, strict=True):
        check.equal(label, view["optimized"], optimized, mode=mode, wins=wins)
        if wins is not None:
            check.equal("display", [view["samples"], view["rate"]], [256, 100*wins/256], mode=mode)
