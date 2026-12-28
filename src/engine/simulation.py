"""Rank legal boards using paired randomized battles, then re-test on fresh seeds."""
from collections import Counter, defaultdict
import math
import time

import battle_engine
import card_stats
import client_text
import hero_hp
import lineup_compare
import opponents
import placements
import reference_probe
import tempo_search

DEFAULTS = dict(limit=24, samples=16, seed=41813)


def interval(wins, n):
    # Conditional on this particular opponent and engine, not on the matchmaking pool.
    z = 1.96
    p = wins / n
    center = (p + z*z / (2*n)) / (1 + z*z / n)
    half = z * math.sqrt((p*(1-p) + z*z / (4*n)) / n) / (1 + z*z / n)
    return [round(max(0, center-half)*100, 1), round(min(1, center+half)*100, 1)]


def _rank(row):
    outcomes = row["outcomes"]
    wins = outcomes.count("W")
    # Favor a faster win or lasting longer on a loss at equal win rates.
    return (not (row["errors"] or row["unsupported"]), wins, outcomes.count("D"),
            row["hp"] - row["enemy_hp"], -row["ms"] if wins else row["ms"], -row["layout"])


def _track_coverage(rows, seen, benchmark=False):
    """Keep evidence of uncovered effects even if they only happened during the probe."""
    for row in rows:
        key = (benchmark, row["layout"], row["enemy"])
        if key not in seen and not row["unsupported"] and not row["errors"] and "X" not in row["outcomes"]:
            continue
        missing, errors = seen.setdefault(key, (set(), set()))
        missing.update(row["unsupported"])
        errors.update(row["errors"])
        if "X" in row["outcomes"] and not errors:
            errors.add("未完成的战斗")
        row.update(unsupported=sorted(missing), errors=sorted(errors))
    return rows


def _families(state, boards, outputs=None):
    """Count item combinations separately from layouts, even with duplicate copies."""
    if outputs is None:
        outputs = placements.output_ids(state)
    templates = {c["id"]: placements.copy_signature(c)
                 for c in state["cards"] if c.get("type") == "Item" and c.get("id")}
    def signature(keys):
        return tuple(sorted(templates[k] for k in keys))
    families = []
    for board in boards:
        roster, core = placements.formation_group(board, outputs)
        families.append((signature(roster), signature(core)))
    return families


def _finalists(rows, layouts, families=None, *, protect_adjacent=False):
    """Keep the original and a real move, then test distinct changes of equipment."""
    baseline = set(dict(layouts[0]))
    candidates = sorted(rows, key=_rank, reverse=True)
    moves, swaps = [], []
    for row in candidates:
        i = row["layout"]
        if i and not row["errors"] and not row["unsupported"] and "X" not in row["outcomes"]:
            (moves if set(dict(layouts[i])) == baseline else swaps).append(i)
    budget = 4 + lineup_compare.extra_slots(len(layouts))
    # Do not let one lucky 2-run move consume the entire movement shortlist.
    # Extra checks do not take any of the diverse equipment slots away.
    keep = [0, *moves[:1]]
    keep.extend(lineup_compare.diverse(swaps, families, budget - len(keep)))
    keep.extend(moves[1:1 + budget - len(keep)])
    if len(layouts) >= 64:
        keep.extend(i for i in moves[1:2 + lineup_compare.extra_slots(len(layouts))] if i not in keep)
    if protect_adjacent or len(layouts) >= 512:
        keep.extend(i for i in lineup_compare.adjacent_trials(layouts) if i in moves and i not in keep)
    return keep


def _summary(row, baseline, label):
    outcomes = row["outcomes"]
    n = len(outcomes)
    if row["errors"] or "X" in outcomes:
        return dict(id=row["layout"], board=label, error="部分对战计算失败，跳过", unsupported=row["errors"])
    w, d = outcomes.count("W"), outcomes.count("D")
    paired = [(a == "W", b == "W") for a, b in zip(outcomes, baseline)]
    gain = paired.count((True, False))
    loss = paired.count((False, True))
    return dict(id=row["layout"], board=label, wins=w, draws=d, losses=n-w-d,
                win_pct=round(100*w/n, 2), interval95=interval(w,n), better=gain, worse=loss,
                seconds=round(row["ms"]/1000, 2), remaining_hp=row["hp"],
                enemy_hp=row["enemy_hp"], shield=row["shield"], mean_crits=row["crits"],
                sandstorms=row["storm"], unsupported=row["unsupported"], pve=row.get("pve"))


def _report(enemy, rows, labels, *, seeking=False, missed=()):
    base = rows[0]
    tested = [_summary(row, base["outcomes"], labels[row["layout"]]) for row in rows]
    # Incomplete effects and exceptions are never allowed to win by omission.
    verified = [r for r in tested if not r["unsupported"] and "error" not in r]
    # Test each eligible alternative. A faster but noisy tie must not veto
    # another layout that reliably wins more often on the same seed pairs.
    comparisons = max(1, len(verified) - 1)
    def passes(row):
        b, w = row["better"], row["worse"]
        if b <= w:
            return False
        tail = sum(math.comb(b+w, k) for k in range(w+1))
        return 40 * comparisons * tail < 1 << (b+w)

    if not any(r["id"] == 0 for r in verified):
        recommendation, reason = None, "基准战斗有未覆盖效果，暂停自动排序"
        code = "unverified"
    else:
        best = max((r for r in verified if passes(r)),
                   key=lambda r: (r["wins"], -r["seconds"]), default=None)
        recommendation = best["id"] if best else 0
        if best:
            code, reason = "improved", "配对复测有明确改善"
        elif any(r["better"] > r["worse"] for r in verified):
            code, reason = "uncertain", "有更高点估计，样本不足以确定换位收益"
        else:
            code, reason = "original", "未发现复测胜率更高的站位"
        if seeking and (0 in missed or base["outcomes"].count("W") < len(base["outcomes"])):
            perfect = [r for r in verified if r["wins"] == len(base["outcomes"]) and r["id"] not in missed]
            if perfect:
                choice = min(perfect, key=lambda r: (r["seconds"], r["id"]))
                recommendation = choice["id"]
                if not passes(choice):
                    code, reason = "uncertain", "找到样本全胜候选，提升幅度仍待验证"
    # Never feed this value back into Build(): that would apply the same aura twice.
    return dict(index=enemy["index"], name=enemy.get("zh") or enemy["name"], results=tested,
                preset_hp=enemy["hp"], hp=base.get("opening_hp", 0),
                estimate=enemy.get("estimate", ""),
                recommended=recommendation, reason=reason, reasonCode=code)


def _board_items(state, layouts):
    ids = {i for board in layouts for i,_ in board}
    items = {}
    # Stable source order for bench/bring-in lists, independent of snapshot
    # enumeration and of the order in which the candidate fields the cards.
    cards = [c for c in state["cards"] if c.get("id") in ids]
    cards.sort(key=lambda c: (c.get("section") == "Stash", placements._slot(c) or 0))
    for i, card in enumerate(cards, 1):
        name = client_text.lookup(card).get("name") or card["name"]
        items[card["id"]] = dict(id=i, name=name, width=placements._width(card),
                                 source=placements._slot(card), tier=card.get("tier"),
                                 enchant=card.get("enchant"))
        # Artwork uses the shared template. Keep the report-local id separate
        # so two copies of one item can occupy different sockets.
        template = card.get("template")
        if (isinstance(template, str) and card_stats._GUID.fullmatch(template)
                and template != "00000000-0000-0000-0000-000000000000"):
            items[card["id"]]["template"] = template.lower()
    names = {k: v["name"] for k,v in items.items()}
    counts = Counter(names.values())
    for c in cards:
        if counts[names[c["id"]]] > 1:
            area = "仓" if c.get("section") == "Stash" else "场"
            names[c["id"]] += f"({area}{str(c.get('socket')).split('_')[-1]})"
    return names, items


def _display_layouts(boards, items, comparison, reports):
    """Join by instance before discarding private IDs. Only materialize finalists."""
    indices = {0}
    for group in comparison.get("groups", ()):
        indices.update(group[k]["id"] for k in ("fast", "best") if group.get(k))
    indices.update(r["recommended"] for r in reports if r.get("recommended") is not None)
    original = dict(boards[0])
    layouts = {}
    for i in sorted(indices):
        target = dict(boards[i])
        layouts[i] = [{**item, "from": original.get(k, -1), "to": target.get(k, -1)}
                      for k, item in items.items() if k in original or k in target]
    return layouts


def _opening_changes(layouts, execute):
    """Socket IDs address one board, report IDs identify copies across boards."""
    if len(layouts) < 2 or not getattr(execute, "inspect", False):
        return
    stats = {r["layout"]: {v["slot"]: v for v in r["stats"]}
             for r in execute(dict(inspect=list(layouts))) if not r["unsupported"]}
    for i, layout in layouts.items():
        if i == 0:
            continue
        for item in layout:
            before = stats.get(0, {}).get(item["from"])
            after = stats.get(i, {}).get(item["to"])
            if not before or not after:
                continue
            if before["cd"] != after["cd"]:
                item.update(cdBefore=before["cd"], cdAfter=after["cd"])
            if before["damage"] != after["damage"]:
                item.update(hitBefore=before["damage"], hitAfter=after["damage"])


def _review_boards(state, search):
    """Check final inventory capacity before sending a manual trial to the engine."""
    selected = set(state["state"]["selection"])
    owned = [c for c in state["cards"] if c.get("owner") == "player" and c.get("type") == "Item"
             and c.get("section") in ("Hand", "Stash") and c.get("id") not in selected]
    widths = {c["id"]: placements._width(c) for c in owned}
    original = {c["id"]: placements._slot(c) for c in owned if c["section"] == "Hand"}
    if len(widths) != len(owned) or not all(widths.values()) or dict(search["layouts"][0]) != original:
        raise ValueError("无法核对当前上场物品和尺寸")
    total = sum(widths.values())
    kept = []
    for board in search["layouts"]:
        layout = dict(board)
        if len(layout) != len(board) or not layout.keys() <= widths.keys():
            continue
        if total - sum(widths[k] for k in layout) > placements._STASH:
            continue
        kept.append(board)
    if not kept or dict(kept[0]) != original:
        raise ValueError("原阵与仓库容量不符，暂不比较")
    return kept


def _weapon_counts(state, boards):
    used = {key for board in boards for key, _ in board}
    weapons = set()
    for card in state["cards"]:
        if card.get("id") not in used:
            continue
        tags = card.get("tags")
        if not isinstance(tags, list):
            tags = client_text.lookup(card).get("tags")
        if not isinstance(tags, list):
            return None
        if "Weapon" in tags:
            weapons.add(card["id"])
    return [sum(key in weapons for key, _ in board) for board in boards]


@card_stats.report_records()
def simulate(state, *, limit=24, samples=16, seed=41813, timeout=80,
             formation_review=False, current=None, target_hp=None, timeline=False,
             cache=None, retain_packet=False, full_probe=False, probe_seed=None, retry=None):
    if target_hp is not None and (not formation_review or type(target_hp) is not int
                                  or not 100 <= target_hp <= hero_hp.MAX_TARGET):
        raise ValueError("靶血仅用于站位优化，范围为 100 到 100000")
    if not (1 <= limit <= 2048 and 1 <= samples <= 2048 and 0 <= seed <= 1000000000):
        raise ValueError("站位数和样本数须在 1–2048，种子须在 0–1000000000")
    start = time.monotonic()
    pool = opponents.choose(state, limit=3)
    enemies = [e for e in pool["enemies"] if not e["unknown"]]
    search = placements.generate(state, limit=limit, enemies=enemies, **({"retry": retry} if retry else {}))
    boards = search["layouts"]
    if not boards:
        raise ValueError("；".join(search["warnings"]) or "无可行站位")
    boards = _review_boards(state, search)
    if len(boards) != len(search["layouts"]):
        search["warnings"].append("已排除持有物品或仓库容量不符的站位")
        search["exhaustive"] = False
    if pool["mode"] != ("stress" if formation_review else "pve"):
        raise ValueError("事件已变化，请重新打开模拟")
    warnings = [*search["warnings"], *pool["warnings"]]
    if not enemies:
        raise ValueError(" ".join(warnings) or "没有可匹配的参考敌阵")
    if pool["mode"] == "pve":
        selected = state["state"]["selection"]
        by_id = {c["id"]:c for c in state["cards"] if c.get("id") in selected}
        for enemy in enemies:
            card = by_id[selected[enemy["index"]-1]]
            enemy["zh"] = client_text.lookup(card).get("name")
        enemies.sort(key=lambda e: e["index"] != 3)
    targets = list(range(len(enemies)))
    if retry and not formation_review:
        targets = [i for i, e in enumerate(enemies) if e["index"] == retry["index"]]
        if len(targets) != 1:
            raise ValueError("选中的野怪已变化")
    names, items_by_id = _board_items(state, boards)
    families = _families(state, boards, search.get("outputs"))
    peers = search.get("peers") if len(boards) == len(search["layouts"]) else None
    labels = [" ".join(f"{pos}·{names[k]}" for k, pos in board) or "空场" for board in boards]
    # Only the formation report needs a neutral target. Avoid benchmarking
    # every PvE encounter or testing cards that the player does not own.
    packet = battle_engine.request(state, boards, enemies, warnings)
    estimate = {}
    if formation_review:
        estimate = hero_hp.estimate(state["run"]["day"])
        if target_hp is not None:
            estimate["hp"] = target_hp
        estimate["items"] = battle_engine.add_training_target(packet, estimate)
    probe = max(2, min(12, samples//8))
    initial_seed = seed if probe_seed is None else probe_seed
    if current is not None and not current():
        raise battle_engine.Superseded("局面已变化")
    with battle_engine.worker(packet, warnings, timeout=timeout) as execute:
        coverage = {}
        def run(batch):
            # A large probe may cover 512 boards against three opponents.
            # Keep seed pairs intact while letting a page change cancel it.
            pairs = batch["pairs"]
            step = max(1, 1024 // batch["samples"]) if current else len(pairs)
            results = []
            for offset in range(0, len(pairs), step):
                if current is not None and not current():
                    raise battle_engine.Superseded("局面已变化")
                part = batch if step >= len(pairs) else dict(batch, pairs=pairs[offset:offset+step])
                results.extend(_track_coverage(execute(part), coverage, batch.get("benchmark", False)))
            return results

        if full_probe:
            cache = None
        session_cache = cache
        if cache is None and not full_probe:
            cache = reference_probe.ReferenceCache()
        def references(indices):
            pairs = [(i, e) for e in targets for i in indices]
            batch = dict(pairs=pairs, samples=probe, seed=initial_seed)
            rows = run(batch) if cache is None else cache.fetch(batch, boards, run)
            if any(r["unsupported"] or r["errors"] for r in rows):
                warnings.append("部分初筛战斗有未覆盖效果或计算失败")
            return rows

        compare = {}
        if formation_review:
            auto = timeline and estimate["hp"] == hero_hp.training_hp(state["run"]["day"])
            weapons = _weapon_counts(state, boards)
            def training(batch):
                if (auto and session_cache is not None and batch.get("benchmark")
                        and not batch.get("timeline") and batch["seed"] == initial_seed):
                    return session_cache.training(batch, boards, estimate["hp"], run)
                return run(batch)
            def choose(ranked):
                hand = dict(boards[0]).keys()
                ids = [r["layout"] for r in ranked if dict(boards[r["layout"]]).keys() != hand]
                keep = set(lineup_compare.diverse(ids, families, 24))
                keep.add(0)
                return [r for r in ranked if r["layout"] in keep]
            def bound(first, costs):
                return reference_probe.profile_bound(references, first, costs, boards, families, weapons, probe)
            def preview(trials, formations):
                if full_probe or peers:
                    return references(range(len(boards)))
                return reference_probe.screen(references, trials, formations, boards,
                                              families, weapons, probe)
            compare = lineup_compare.compare(training, labels, enemies, samples, probe, seed,
                                             preview, weapons, boards, names, packet=packet,
                                             probe_seed=initial_seed,
                                             bound=None if full_probe or peers else (choose, bound),
                                             timeline=timeline, profile_hp=estimate["hp"] if auto else None,
                                             peers=peers, seeking=bool(retry),
                                             families=families, protect_adjacent=limit>=512)
            controls = tempo_search.control_sources(state)
            for group in compare.get("groups", ()):
                for key in ("best", "fast"):
                    pick = group.get(key)
                    if pick:
                        lost = tempo_search.lost_control(controls, boards[0], boards[pick["id"]])
                        if lost:
                            pick["lostControl"] = lost
            displayed = _display_layouts(boards, items_by_id, compare, [])
            if retain_packet and timeline:
                _opening_changes(displayed, execute)
        else:
            grouped = defaultdict(list)
            for r in references(range(len(boards))):
                grouped[r["enemy"]].append(r)
            finals = []
            for i in targets:
                selected = _finalists(grouped[i], boards, families, protect_adjacent=limit>=512)
                if retry:
                    # An undefeated option need not be among the fastest. Give
                    # every such probe a chance before the independent holdout.
                    unbeaten = [r for r in grouped[i] if lineup_compare.valid(r)
                                and r["outcomes"] == "W" * probe]
                    if unbeaten:
                        contenders = run(dict(pairs=[(r["layout"], i) for r in unbeaten],
                                              samples=16, seed=seed+probe*7919))
                        ranked = sorted((r for r in contenders if lineup_compare.valid(r)
                                         and r["outcomes"] == "W"*16), key=_rank, reverse=True)
                        selected.extend(lineup_compare.diverse([r["layout"] for r in ranked], families, 8))
                finals.extend((li, i) for li in lineup_compare.include_copies(selected, peers))
            validation = run(dict(pairs=finals, samples=samples, seed=seed+1013904223,pveStats=True))
    reports = []
    if not formation_review:
        for i in targets:
            enemy = enemies[i]
            items = [r for r in validation if r["enemy"] == i]
            missed = {li for li, board in enumerate(boards)
                      if retry and tuple(sorted(map(tuple, board))) in retry.get("missed", ())}
            report = _report(enemy, items, labels, seeking=bool(retry), missed=missed)
            report["combatXp"] = enemy.get("combatXp")
            reports.append(report)
            if any("error" in row or row["unsupported"] for row in report["results"]):
                warnings.append("部分复测结果受未覆盖机制影响")
    result = dict(mode=pool["mode"], tested=len(boards), limit=limit, rosters=len({r for r, _ in families}),
                total=search["total"], exhaustive=search["exhaustive"],
                microTested=search.get("microTested", 0), microTotal=search.get("microTotal", 0),
                boardStart=search["low"], boardEnd=search["high"],
                layouts=displayed if formation_review else _display_layouts(boards, items_by_id, compare, reports),
                probe=probe, samples=samples, seed=seed, damage=estimate, comparison=compare,
                reports=reports, warnings=list(dict.fromkeys(warnings)),
                elapsed=round(time.monotonic()-start, 3))
    if retain_packet:
        result["_boards"] = boards
        if formation_review and timeline:
            result["_packet"] = packet
    return result
