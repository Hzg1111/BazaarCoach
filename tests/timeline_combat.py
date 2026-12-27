"""Compare sparse training damage curves with same-seed ordinary combat scores."""
import argparse
from functools import lru_cache
from pathlib import Path
import sys


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def check(game, app, worker):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/engine"))
    import battle_engine as engine
    import card_stats

    card_stats._ARCHIVE = game / "TheBazaar_Data/StreamingAssets/GameData.db.zip"
    engine.MANAGED = game / "TheBazaar_Data/Managed"
    engine.PWSH = app / "runtime/pwsh/pwsh.exe"
    engine.WORKER = worker
    engine.HOME = worker.parent
    engine.dependencies()
    db = card_stats._database()

    @lru_cache(maxsize=None)
    def template(name):
        row = db.execute("""SELECT Id FROM cards
            WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
            AND json_extract(CAST(Data AS TEXT),'$.Type')='Item'""", (name,)).fetchone()
        require(row, f"Missing item: {name}")
        return card_stats._record(row[0])

    def compare(*items, hp=40, preview_hps=()):
        templates, cards = {}, []

        def item(name, slot, **attrs):
            data = template(name)
            templates[data["Id"]] = data
            return dict(id=str(slot), slot=slot, type="Item", template=data["Id"],
                        tier=data["StartingTier"], overrides=attrs, observed={})

        slot = 0
        for spec in items:
            name, attrs = (spec, {}) if isinstance(spec, str) else spec
            cards.append(item(name, slot, **attrs))
            slot += {"Small": 1, "Medium": 2, "Large": 3}[template(name)["Size"]]
        require(slot <= 10, items)
        packet = dict(day=5, hour=3, mode=engine.game_mode(), templates=templates,
                      player=dict(hp=1000, hero="Vanessa", attrs={}, cards=cards),
                      layouts=[{c["id"]: c["slot"] for c in cards}], enemies=[])
        engine.add_training_target(packet, dict(level=6, hp=hp))
        target = packet["enemies"][0]
        # None of these player builds scale with enemy health. A surviving
        # reference target must give the same curve as continuing after a kill.
        reference = dict(target, hp=10_000_000)
        lethal = dict(reference, cards=[item("Dog", 0, DamageAmount=2000, CooldownMax=3000)])
        packet["enemies"].extend([reference, dict(target, monster=True), lethal])
        batch = dict(samples=8, seed=1234, pairs=[[0, i] for i in range(4)])
        with engine.worker(packet, []) as send:
            require(send(batch) == send(dict(batch, timeline=True, previewHp=hp)), "Non-benchmark response changed")
            batch.update(benchmark=True)
            baseline = send(batch)
            extended = send(dict(batch, timeline=True))
            if preview_hps:
                require(send(dict(batch, previewHp=hp)) == baseline, "Preview without timeline changed combat")
            previews = {goal: send(dict(batch, timeline=True, previewHp=goal)) for goal in preview_hps}
        require(len(extended) == len(baseline) == 4, "Incomplete batch")
        require(all("timelines" not in r for r in baseline + [extended[2]]), "Unexpected timeline")
        curves = {}
        for i in (0, 1, 3):
            curves[i] = extended[i].pop("timelines")
            require(len(curves[i]) == batch["samples"], items)
            for points, ms, score in zip(curves[i], baseline[i]["times"], baseline[i]["hits"], strict=True):
                require(isinstance(points, list) and len(points) % 2 == 0, (items, points))
                times, totals = points[::2], points[1::2]
                require(all(type(x) is int for x in points) and times == sorted(set(times))
                        and all(0 <= t < 30000 and t % 50 == 0 for t in times)
                        and totals == sorted(set(totals)) and all(v > 0 for v in totals), (items, points))
                prefix = max((v for t, v in zip(times, totals) if t <= ms), default=0)
                require(prefix == score, (items, ms, score, prefix))
        require(extended == baseline, f"First-fight statistics changed for {items}")
        for goal, rows in previews.items():
            for i, full in curves.items():
                short = rows[i].pop("timelines")
                for points, prefix, ms in zip(full, short, baseline[i]["times"], strict=True):
                    # Preserve the ordinary combat in full even if it already
                    # crossed the preview goal. Only trim post-kill frames.
                    stop = next((j+2 for j in range(0, len(points), 2)
                                 if points[j] >= ms and points[j+1] >= goal), len(points))
                    require(prefix == points[:stop], (items, goal, ms, points, prefix))
            require(rows == baseline, f"Preview changed first-fight statistics or monster response for {items}")
        require(all(not r["errors"] and not r["unsupported"] for r in baseline), baseline)
        require(curves[0] == curves[1], f"Seed order or post-kill continuation changed for {items}")
        require(baseline[3]["outcomes"] == "L" * batch["samples"] and
                all(not p or p[-2] <= 3000 for p in curves[3]), "Player death did not stop combat")
        return baseline[0], curves[0]

    try:
        _, empty = compare("Bandages")
        require(all(p == [] for p in empty), "Healing or shielding counted as damage")
        score, simultaneous = compare("Katana", "Katana", preview_hps=(1, 60, 61, 90, 500))
        require((score["killMs"], score["offense"]) == (4000, 60), "Missing overkill")
        expected = [v for n in range(1, 15) for v in (n * 2000, n * 30)]
        require(all(p == expected for p in simultaneous), "Same-frame hits must share one point")
        _, casts = compare("Cutlass", hp=1)
        require(all(p[:4] == [4000, 10, 4250, 20] for p in casts), "Lost queued multicast")
        # Match the cutoff fixture in timing_combat.py. Each passive still has
        # two pending reactions when the 6.60 s Katana hit kills the target.
        score, queues = compare(("Catfish", dict(CooldownMax=9000)), "IllusoRay", "Dog", "Grappling Hook",
                                "Bolas", "Proboscis", "Proboscis", ("Katana", dict(CooldownMax=6600)), hp=119,
                                preview_hps=(135,))
        require((score["killMs"], score["offense"]) == (6600, 119), "Pending hits affected the kill")
        require(all(p[12:18] == [6600, 119, 6800, 135, 7050, 151] for p in queues), "Lost passive queue")
        _, critical = compare(("Katana", dict(CritChance=50)), "Bandages", preview_hps=(80,))
        require(len({tuple(p) for p in critical}) > 1, "Different seeds produced no variation")
        _, dots = compare("Burnacuda", "Catfish", "Piranha")
        require(all(p[:6] == [3500, 3, 4000, 5, 4500, 6] for p in dots), "Missing burn ticks")
        print("Passed first-kill parity, sparse frame totals, preview prefixes, continuation, seed order and combat isolation")
    finally:
        engine.close_idle_worker()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path, help="Extracted BepInEx/BazaarCoach directory")
    parser.add_argument("--worker", type=Path, help="CoachBattle.dll to test")
    args = parser.parse_args()
    game = args.game.resolve()
    app = args.app.resolve() if args.app else game / "BepInEx/BazaarCoach"
    check(game, app, args.worker.resolve() if args.worker else app / "engine/battle/CoachBattle.dll")
