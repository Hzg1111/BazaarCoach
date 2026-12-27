"""Compare the HUD's two passes against an independent, unpruned replay."""
import argparse
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", required=True, type=Path)
    parser.add_argument("--worker", required=True, type=Path)
    parser.add_argument("--limit", type=int, choices=[24,64,128,256,512], default=24)
    parser.add_argument("snapshots", nargs="+", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/engine"))
    import battle_engine as engine
    import card_stats
    import pve_bridge
    import simulation
    from reference_probe import ReferenceCache

    game = args.game.resolve()
    card_stats._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.PWSH = game / "BepInEx/BazaarCoach/runtime/pwsh/pwsh.exe"
    engine.WORKER = args.worker.resolve()
    engine.HOME = engine.WORKER.parent
    engine.dependencies()

    def run(state, info, samples, cache, limit, unpruned):
        formation = info["mode"] == "formation"
        options = dict(limit=limit, samples=samples, seed=41813 if samples == 16 else 75613,
                       probe_seed=75613 if formation else None, target_hp=info["targetHp"] if formation else None,
                       formation_review=formation, timeline=formation, timeout=300, current=lambda: True,
                       full_probe=unpruned, cache=cache)
        result = simulation.simulate(state, **options)
        report = pve_bridge._summary(info, result)
        if report["status"] != "ready":
            raise AssertionError(report["status"])
        # Full comparison includes exact traces, every reported metric, stable
        # flags, selected boards and per-enemy wins, not just a rounded score.
        return result["elapsed"], (result["comparison"], result["reports"], report["rows"])

    try:
        for path in args.snapshots:
            state = json.loads(path.read_bytes())
            # Older saved games strip session metadata before archiving.
            state.setdefault("session", "offline")
            state.setdefault("seq", 1)
            info = pve_bridge._information(state, "replay")
            if info["status"] != "info":
                raise ValueError(f"Unusable snapshot: {path.name}")
            cache = ReferenceCache()
            quick = {}
            for n in (16,64):
                quick[n] = run(state, info, n, cache, args.limit, False)
                print(path.name, args.limit, n, "optimized", quick[n][0], flush=True)
            for n in (16,64):
                seconds, expected = run(state, info, n, None, args.limit, True)
                if quick[n][1] != expected:
                    raise AssertionError(f"Different results: {path.name}, samples={n}")
                print(path.name, args.limit, n, "full", seconds, "identical", flush=True)
    finally:
        engine.close_idle_worker()


if __name__ == "__main__":
    main()
