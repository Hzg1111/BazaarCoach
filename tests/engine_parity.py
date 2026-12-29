"""Check two compiled workers against the same offline Python pipeline and client.

python -B tests/engine_parity.py --game <game> --before <old.dll> --after <new.dll> [--quick]
This checks regression parity on synthetic boards, not agreement with the server.
"""
import argparse
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import reprlib
import sys
from unittest.mock import patch

from release_smoke import board, need

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "engine"))
import battle_engine
import card_stats
import simulation


LEGACY_PVE = frozenset(("wonMs", "peak", "fraction"))
CURRENT_PVE = LEGACY_PVE | {"minFraction"}


def check_progress(row, allow_legacy):
    """Accept a historical format only on the independent baseline side."""
    if allow_legacy and "pve" not in row:
        return frozenset()  # Workers predating all reward telemetry.
    p = row.get("pve")
    need(isinstance(p, dict), f"Missing PvE progress: {row}")
    fields = frozenset(p)
    need(fields == CURRENT_PVE or (allow_legacy and fields == LEGACY_PVE), f"Wrong PvE fields: {p}")
    outcomes = row["outcomes"]
    need(type(p["wonMs"]) is int and p["wonMs"] >= 0 and (p["wonMs"] > 0) == ("W" in outcomes),
         f"Inconsistent winning time: {outcomes} {p}")
    need(type(p["peak"]) is int and p["peak"] >= 0 and
         type(p["fraction"]) in (int, float) and 0 <= p["fraction"] <= 1, f"Invalid loss peak: {p}")
    failed = outcomes.count("L") + outcomes.count("D")
    if not failed:
        need(p["peak"] == p["fraction"] == 0, f"All wins credited a loss: {p}")
    if fields == CURRENT_PVE:
        low = p["minFraction"]
        need(type(low) in (int, float) and 0 <= low <= 1, f"Invalid PvE minimum: {p}")
        need(low <= p["fraction"] if failed else low == 1, f"Wrong PvE minimum: {outcomes} {p}")
        if failed == 1:
            need(low == p["fraction"], f"Single loss or draw produced two extrema: {p}")
    return fields


def compare(before, after, path, shared=CURRENT_PVE):
    """Find the first changed field, preserving sample order and numeric types."""
    if type(before) is type(after):
        # Keep complete worker results in the Python pipeline. Only project
        # the comparison onto the fields emitted by the historical worker.
        if shared != CURRENT_PVE and isinstance(after, dict) and isinstance(after.get("pve"), dict):
            after = after.copy()
            if shared:
                after["pve"] = {key: after["pve"][key] for key in shared}
            elif "pve" in before:
                after["pve"] = None  # _summary includes this key even for pre-telemetry workers.
            else:
                del after["pve"]
        if isinstance(before, dict) and before.keys() == after.keys():
            for key in before:
                compare(before[key], after[key], f"{path}.{key}", shared)
            return
        if isinstance(before, (tuple, list)) and len(before) == len(after):
            for i, (a, b) in enumerate(zip(before, after)):
                compare(a, b, f"{path}[{i}]", shared)
            return
        if not isinstance(before, (tuple, list, dict)) and before == after:
            return
    raise AssertionError(f"{path}: {reprlib.repr(before)} != {reprlib.repr(after)}")


def run(dll, fixtures, phases, *, allow_legacy=False):
    # The warm-worker key uses mtimes, so even distinct DLLs can share a key.
    battle_engine.close_idle_worker()
    battle_engine.HOME, battle_engine.WORKER = dll.parent, dll
    battle_engine.dependencies()
    worker = battle_engine.worker
    traces = {}
    formats = set()

    @contextmanager
    def record(packet, warnings, *, timeout):
        trace["packet"] = deepcopy(packet)
        with worker(packet, warnings, timeout=timeout) as execute:
            trace["warnings"] = list(warnings)

            def batch(request):
                rows = execute(request)
                if request.get("pveStats"):
                    for row in rows:
                        formats.add(check_progress(row, allow_legacy))
                # simulation._track_coverage merges earlier warnings into these rows.
                trace["batches"].append(deepcopy((request, rows)))
                return rows

            yield batch

    try:
        with patch.object(battle_engine, "worker", record):
            for mode, state in fixtures.items():
                for phase, options in phases.items():
                    trace = traces[f"{mode}/{phase}"] = dict(batches=[])
                    report = simulation.simulate(deepcopy(state), formation_review=mode == "formation",
                                                 timeout=240, **options)
                    report.pop("elapsed")  # Keep combat ms, killMs and per-trial times.
                    trace["report"] = report
    finally:
        battle_engine.close_idle_worker()
    need(len(formats) == 1, f"{dll}: absent or inconsistent PvE progress formats: {formats}")
    return traces, formats.pop()


def check(name, trace):
    layouts = trace["packet"]["layouts"]
    base = layouts[0].keys()
    need(any(x.keys() == base and x != layouts[0] for x in layouts), f"{name}: no pure move")
    need(any(x.keys() - base for x in layouts), f"{name}: no stash item")
    batches = trace["batches"]
    if name.startswith("pve/"):
        need(any(req.get("pveStats") and rows for req, rows in batches), f"{name}: no PvE validation")
    for benchmark in ([False, True] if name.startswith("formation/") else [False]):
        seeds = {req["seed"] for req, rows in batches if rows and bool(req.get("benchmark")) == benchmark}
        need(len(seeds) >= 2, f"{name}: missing probe or validation for benchmark={benchmark}")
    trials = unsupported = 0
    for req, rows in batches:
        n = req["samples"]
        need(len(rows) == len(req["pairs"]), f"{name}: incomplete batch")
        for pair, row in zip(req["pairs"], rows):
            need(tuple(pair) == (row["layout"], row["enemy"]), f"{name}: pair order changed")
            need(len(row["outcomes"]) == n and "X" not in row["outcomes"] and not row["errors"],
                 f"{name}: failed trial for {pair}: {row['errors']}")
            if req.get("benchmark"):
                need(len(row["times"]) == len(row["hits"]) == n, f"{name}: missing benchmark samples")
            trials += n
            unsupported += bool(row["unsupported"])
    print(f"{name}: {len(layouts)} layouts, {len(batches)} batches, {trials} fights, "
          f"{unsupported} rows with unsupported effects")
    return trials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--game", "--after"):
        parser.add_argument(flag, type=Path, required=True)
    baseline = parser.add_mutually_exclusive_group(required=True)
    baseline.add_argument("--before", type=Path, help="Independent baseline worker")
    baseline.add_argument("--repeat", action="store_true", help="Replay in two fresh processes of the same build")
    parser.add_argument("--pwsh", type=Path, help="Override the installed BazaarCoach PowerShell runtime")
    parser.add_argument("--quick", action="store_true", help="Use eight layouts and two validation samples")
    args = parser.parse_args()
    game = args.game.resolve()
    card_stats._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    battle_engine.MANAGED = game / "TheBazaar_Data/Managed"
    battle_engine.PWSH = (args.pwsh or game / "BepInEx/BazaarCoach/runtime/pwsh/pwsh.exe").resolve()
    fixtures = {mode: board(game, mode, "0" * 32) for mode in ("pve", "formation")}
    phases = dict(initial=dict(simulation.DEFAULTS), refine=dict(limit=64, samples=64, seed=75613))
    if args.quick:
        # On these fixtures the first pure move follows the stash candidates
        # at position seven. Exercise both paths, including the PvE telemetry.
        for options in phases.values():
            options.update(limit=8, samples=2)
    before, shared = run((args.after if args.repeat else args.before).resolve(), fixtures, phases,
                         allow_legacy=not args.repeat)
    after, _ = run(args.after.resolve(), fixtures, phases)
    compare(before, after, "traces", shared)
    total = sum(check(name, trace) for name, trace in before.items())
    scope = "per fresh process" if args.repeat else "per DLL"
    print(f"PASS: {total} fights {scope}, identical requests, ordered results and reports "
          f"(shared PvE fields: {', '.join(sorted(shared)) or 'none'})")


if __name__ == "__main__":
    main()
