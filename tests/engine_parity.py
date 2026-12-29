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


def compare(before, after, path):
    """Find the first changed field, preserving sample order and numeric types."""
    if type(before) is type(after):
        if isinstance(before, dict) and before.keys() == after.keys():
            for key in before:
                compare(before[key], after[key], f"{path}.{key}")
            return
        if isinstance(before, (tuple, list)) and len(before) == len(after):
            for i, (a, b) in enumerate(zip(before, after)):
                compare(a, b, f"{path}[{i}]")
            return
        if not isinstance(before, (tuple, list, dict)) and before == after:
            return
    raise AssertionError(f"{path}: {reprlib.repr(before)} != {reprlib.repr(after)}")


def run(dll, fixtures, phases):
    # The warm-worker key uses mtimes, so even distinct DLLs can share a key.
    battle_engine.close_idle_worker()
    battle_engine.HOME, battle_engine.WORKER = dll.parent, dll
    battle_engine.dependencies()
    worker = battle_engine.worker
    traces = {}

    @contextmanager
    def record(packet, warnings, *, timeout):
        trace["packet"] = deepcopy(packet)
        with worker(packet, warnings, timeout=timeout) as execute:
            trace["warnings"] = list(warnings)

            def batch(request):
                rows = execute(request)
                # Older workers have no optional reward telemetry. Check it
                # against the paired outcomes, then compare every shared field.
                if request.get("pveStats"):
                    for row in rows:
                        progress = row.pop("pve", None)
                        if progress is not None:
                            assert set(progress)=={"wonMs","peak","fraction"}
                            assert (progress["wonMs"]>0)==("W" in row["outcomes"])
                            assert progress["peak"]>=0 and 0<=progress["fraction"]<=1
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
    return traces


def check(name, trace):
    layouts = trace["packet"]["layouts"]
    base = layouts[0].keys()
    need(any(x.keys() == base and x != layouts[0] for x in layouts), f"{name}: no pure move")
    need(any(x.keys() - base for x in layouts), f"{name}: no stash item")
    batches = trace["batches"]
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
    parser.add_argument("--quick", action="store_true", help="Use four layouts and two validation samples")
    args = parser.parse_args()
    game = args.game.resolve()
    card_stats._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    battle_engine.MANAGED = game / "TheBazaar_Data/Managed"
    battle_engine.PWSH = (args.pwsh or game / "BepInEx/BazaarCoach/runtime/pwsh/pwsh.exe").resolve()
    fixtures = {mode: board(game, mode, "0" * 32) for mode in ("pve", "formation")}
    phases = dict(initial=dict(simulation.DEFAULTS), refine=dict(limit=64, samples=64, seed=75613))
    if args.quick:
        for options in phases.values():
            options.update(limit=4, samples=2)
    before = run((args.after if args.repeat else args.before).resolve(), fixtures, phases)
    after = run(args.after.resolve(), fixtures, phases)
    compare(before, after, "traces")
    total = sum(check(name, trace) for name, trace in before.items())
    scope = "per fresh process" if args.repeat else "per DLL"
    print(f"PASS: {total} fights {scope}, identical requests, ordered results and reports")


if __name__ == "__main__":
    main()
