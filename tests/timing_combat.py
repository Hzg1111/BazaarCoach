"""Offline frame timing checks against a built CoachBattle.dll and local card data."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


# Session.Listen only reports aggregates. Reuse Session's actual deserializer,
# rules, board builder and calibration, then inspect CombatResult before averaging.
PROBE = r"""
$flags = [Reflection.BindingFlags]'NonPublic,Instance'
$type = [CoachBattle.Session]
$ctor = $type.GetConstructors($flags)[0]
while ($line = [Console]::ReadLine()) {
    $req = [Newtonsoft.Json.Linq.JObject]::Parse($line)
    $session = $ctor.Invoke([object[]]@(,$req))
    $layout = $type.GetField('layouts',$flags).GetValue($session)[[int]$req['layoutIndex']]
    $player = $type.GetField('player',$flags).GetValue($session).Build($true,$layout)
    $enemy = $type.GetField('enemies',$flags).GetValue($session)[0].Build($false)
    $rules = $type.GetField('rules',$flags).GetValue($session)
    $rules.MaxCombatMs = [int]$req['limit']
    if ($req['periodic']) {
        $enemy.Burn = 10
        $enemy.Poison = 7
        $enemy.Regen = 3
    }
    if ($req['customClocks']) {
        $rules.PoisonBypassesShield = $false
        $rules.RegenIntervalMs = 500
        $enemy.Shield = 5
        $enemy.Poison = 10
        $enemy.Regen = 1
    }
    if ([int]$req['burn'] -gt 0) { $player.Burn = [int]$req['burn'] }
    $run = $type.GetMethod('Context',$flags).Invoke($session,[object[]]@($player,$enemy))
    if ($req['inspectEnemy']) {
        # Isolate tier, enchantment and opening aura math from attacks at frame zero.
        $probe=[BazaarSandbox.Engine.CombatEngine]::new($run,$rules,42)
        $probe.GetType().GetMethod('AttachPlayerEffects',$flags).Invoke($probe,$null)
        $fold=$probe.GetType().GetMethod('FoldAurasForInspection',$flags)
        $fold.Invoke($probe,$null)
        foreach($card in @($player.BoardCards)+@($enemy.BoardCards)) {
            if($card.HasAmmoAttribute){ $card.Ammo=$card.GetAttributeValue('AmmoMax') }
        }
        $fold.Invoke($probe,$null)
        $out=@{unsupported=@(); hp=$enemy.EffectiveHealthMax; inventory=@{}}
        foreach($card in $enemy.BoardCards) {
            $stats=@{name=$card.Name;Ammo=$card.Ammo}
            foreach($attr in $req['inspectEnemy']) {
                $stats[[string]$attr]=$card.GetAttributeValue([string]$attr)
            }
            $out.inventory[[string][int]$card.LeftSocketId]=$stats
        }
        [Console]::WriteLine([Newtonsoft.Json.JsonConvert]::SerializeObject($out))
        continue
    }
    $battle = [BazaarSandbox.Engine.CombatEngine]::new($run,$rules,42)
    $result = $battle.Run()
    $out = @{ events=$result.Events; edges=$result.Interactions; unsupported=$result.Coverage.Unsupported_
              hp=$enemy.Health; ms=$result.ElapsedMs; winner=$result.Winner }
    if ($req['customClocks']) { $out.shield=$enemy.Shield }
    if ($req['pendingShots']) {
        $out.pending=$battle.GetType().GetField('_scheduledUses',$flags).GetValue($battle).Count
    }
    if ($req['unknownCases']) {
        $probe=[BazaarSandbox.Engine.CombatEngine]::new($run,$rules,42)
        $kind=$probe.GetType()
        $hostCard=@($player.BoardCards)[0]
        $cost=[BazaarGameShared.Domain.Effect.Actions.Costs.TActionCostCardAttribute]::new()
        $op=[Enum]::ToObject([BazaarGameShared.Domain.Core.Types.EAttributeModifierOperation],999)
        $out.paid=$kind.GetMethod('TryPayCost',$flags).Invoke($probe,@($cost,$hostCard))
        $out.match=$kind.GetMethod('FilterMatches',$flags).Invoke($probe,@("unknown",$hostCard,$null,$null))
        $out.delta=$kind.GetMethod('ModifierDelta',$flags).Invoke($probe,@($op,20,[float]5))
        $out.missing=$kind.GetProperty('RunCoverage',$flags).GetValue($probe).Unsupported_
    }
    if ($req['inspectInventory']) {
        $out.income = $player.GetAttributeValue('Income')
        $out.regen = $player.GetAttributeValue('HealthRegen')
        $out.healthMax = $player.GetAttributeValue('HealthMax')
        $out.inventory = @{}
        foreach ($card in @($player.BoardCards) + @($player.StashInventory.Cards)) {
            $stats = @{ name=$card.Name; width=[int]$card.Size; uses=$card.FireCount }
            foreach ($attr in $req['inspectInventory']) {
                $stats[[string]$attr] = $card.GetAttributeValue([string]$attr)
            }
            $out.inventory["$($card.Section)-$([int]$card.LeftSocketId)"] = $stats
        }
    }
    [Console]::WriteLine([Newtonsoft.Json.JsonConvert]::SerializeObject($out))
}
"""


def run(engine, packets):
    bootstrap, marker, _ = engine._COMMAND.partition("[CoachBattle.Session]::Listen()")
    if not marker:
        raise RuntimeError("Check the worker bootstrap before running the timing probe")
    proc = subprocess.run(
        [engine.PWSH, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", bootstrap + PROBE],
        input="".join(json.dumps(packet) + "\n" for packet in packets),
        encoding="utf8", capture_output=True, timeout=60, cwd=engine.HOME,
        env=dict(os.environ, BAZAARCOACH_MANAGED=str(engine.MANAGED),
                 BAZAARCOACH_WORKER=str(engine.WORKER), POWERSHELL_TELEMETRY_OPTOUT="1",
                 POWERSHELL_UPDATECHECK="Off"),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise RuntimeError(proc.stderr)
    results = [json.loads(row) for row in proc.stdout.splitlines()]
    if len(results) != len(packets) or any(r["unsupported"] for r in results):
        raise AssertionError((len(results), [r["unsupported"] for r in results], proc.stderr))
    return results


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

    def packet(cards, limit, hp=1000):
        templates, board = {}, []
        slot = 0
        for name, attrs in cards:
            key, = db.execute("""SELECT Id FROM cards
                WHERE json_extract(CAST(Data AS TEXT),'$.InternalName')=?
                AND json_extract(CAST(Data AS TEXT),'$.Type')='Item'""", (name,)).fetchone()
            item = templates[key] = card_stats._record(key)
            board.append(dict(id=str(slot), template=key, slot=slot, type="Item",
                              tier=item["StartingTier"], overrides=attrs))
            slot += {"Small": 1, "Medium": 2, "Large": 3}[item["Size"]]
        if slot > 10:
            raise AssertionError("Fixture exceeds board size")
        packet = dict(day=5, hour=3, mode=engine.game_mode(), templates=templates,
                      player=dict(hp=1000, hero="Vanessa", cards=board, attrs={}),
                      layouts=[{item["id"]: item["slot"] for item in board}],
                      enemies=[], limit=limit)
        engine.add_training_target(packet, dict(level=1, hp=hp))
        return packet

    # Three casts from the two adjacent Friends. At 6 s, IllusoRay and the
    # two-target hook feed both copies of Proboscis in the very same frame.
    burst = [("Catfish", dict(CooldownMax=9000)), ("IllusoRay", {}), ("Dog", {}), ("Grappling Hook", {}),
             ("Bolas", {}), ("Proboscis", {}), ("Proboscis", {}),
             ("Katana", dict(CooldownMax=6600))]
    # Four separate drones each fill the only flying target in consecutive frames.
    rapid = [("Katana", dict(Flying=1, CooldownMax=8000))]
    rapid += [("Delivery Drone", dict(CooldownMax=t, ChargeAmount=10000))
              for t in (2000, 2050, 2100, 2150)]
    ticks, full, cutoff, charged, immune = run(engine, [
        dict(packet([], 3050), periodic=True), packet(burst, 7100),
        packet(burst, 7100, hp=119), packet(rapid, 3050),
        dict(packet([("Invulnerability Potion", {})], 8550), burn=24)])

    def expect(label, actual, expected):
        if actual != expected:
            raise AssertionError(f"{label}: expected {expected}, got {actual}")

    def damage(result, source):
        return [(e["Ms"], e["Amount"]) for e in result["edges"]
                if e["Kind"] == "damage" and e["Source"]["Slot"] == source]

    # The first periodic pass is at frame zero. Regen does not cleanse stacks.
    for detail, period, amounts in (("burn", 500, [10, 9, 8, 7, 6, 5, 4]),
                                    ("poison", 1000, [7] * 4), ("regen", 1000, [3] * 4)):
        actual = [(e["Ms"], e["Amount"]) for e in ticks["events"] if e["Detail"] == detail]
        expect(detail, actual, [(i * period, v) for i, v in enumerate(amounts)])
    expect("periodic HP", ticks["hp"], 935)

    clocks, bounded = run(engine, [
        dict(packet([], 2050), customClocks=True),
        dict(packet([("Katana", dict(CooldownMax=2000, Multicast=10000))], 2300),
             pendingShots=True,unknownCases=True)])
    expect("independent clocks and absorbed poison", (clocks["hp"], clocks["shield"]), (980,0))
    expect("regeneration clock", [e["Ms"] for e in clocks["events"] if e["Detail"]=="regen"],
           [0,500,1000,1500,2000])
    expect("cast horizon", (bounded["pending"],[e["Ms"] for e in bounded["events"]
           if e["Kind"]=="use" and e["Detail"]=="Katana"]), (0,[2000,2250]))
    expect("unimplemented actions", (bounded["paid"],bounded["match"],bounded["delta"]),
           (False,False,0))
    expect("unimplemented coverage", set(bounded["missing"]),
           {"cost:TActionCostCardAttribute","triggerFilter:String","modifier:999"})

    # Make an otherwise real Chilled aura switch itself off whenever it is
    # active. Even benching the source cannot rescue an invalid initial fit.
    from copy import deepcopy
    import lineup_compare
    oscillating = deepcopy(packet([("Refrigerator",{}), ("Katana",{})], 3000))
    first, second = oscillating["player"]["cards"]
    tpl = oscillating["templates"][first["template"]]
    aura = tpl["Auras"]["3"]
    tpl["Tiers"][first["tier"]]["AuraIds"] = ["3"]
    aura["Action"].update(Target={"$type":"TTargetCardSelf","Conditions":None},
                          Value={"$type":"TFixedValue","Value":1})
    aura["Prerequisites"][0]["Subject"]["Conditions"]["ComparisonOperator"] = "Equal"
    oscillating["layouts"].append({second["id"]:0})
    oscillating["captureFit"] = True
    overflow = packet([("Katana",dict(CooldownMax=2000,Multicast=100000000))],3000)
    try:
        for request, reason in ((oscillating,"aura:unsettledState"),(overflow,"multicast:timeOverflow")):
            for c in request["player"]["cards"]:
                c["observed"] = {}
            indices = list(range(len(request["layouts"])))
            with engine.worker(request, [], timeout=10) as execute:
                if request is oscillating:
                    expect("oscillating prefit",execute.fit,None)
                    for stat in execute(dict(inspect=indices)):
                        expect("uncertain preview",stat["unsupported"],[reason])
                rows = execute(dict(pairs=[[i,0] for i in indices],samples=2,seed=42))
                expect("bounded samples",len(rows),len(indices))
                for row in rows:
                    expect("unknown coverage",(row["unsupported"],row["errors"]),([reason],[]))
                    expect("no stable recommendation",bool(lineup_compare.valid(row)),False)
    finally:
        engine.close_idle_worker()

    for result in (full, cutoff):
        slows = [e["Ms"] for e in result["edges"] if e["Detail"] == "Slow" and e["Amount"] > 0]
        expect("slow applications", slows, [4000, 6000, 6000, 6000, 6250, 6500])
        casts = [e["Ms"] for e in result["events"] if e["Kind"] == "use" and e["Detail"] == "IllusoRay"]
        expect("multicast", casts, [6000, 6250, 6500])
    # One frame of initial delay, then a separate 250 ms queue per item.
    hits = [(t, 8) for t in (4050, 6050, 6300, 6550, 6800, 7050)]
    for slot in (6, 7):
        expect(f"passive {slot}", damage(full, slot), hits)
        expect(f"cutoff {slot}", damage(cutoff, slot), hits[:4])
    expect("fight ends before queued damage", (cutoff["ms"], cutoff["winner"]), (6600, "self"))

    fills = [e["Ms"] for e in charged["edges"] if e["Kind"] == "charge"]
    expect("charge arrivals", fills, [2000, 2050, 2100, 2150])
    expect("charged weapon", damage(charged, 0), [(t, 15) for t in (2050, 2300, 2550, 2800)])
    # Potion activates after the 7s tick. Both the protected 7.5s tick
    # and the exact expiry tick at 8s must leave the stack untouched.
    burns = [(e["Ms"], e["Amount"]) for e in immune["events"]
             if e["Detail"] == "burn" and e["Ms"] >= 7000]
    expect("invulnerability expiry", burns, [(7000, 10), (8500, 9)])
    print("Passed periodic clocks, shield handling, unknown costs and filters, unstable auras, "
          "invulnerability expiry, passive queues, multicast bounds, death cutoff and rapid charge")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--app", type=Path, help="Extracted BepInEx/BazaarCoach directory")
    parser.add_argument("--worker", type=Path, help="CoachBattle.dll to test")
    args = parser.parse_args()
    game = args.game.resolve()
    app = args.app.resolve() if args.app else game / "BepInEx/BazaarCoach"
    check(game, app, args.worker.resolve() if args.worker else app / "engine/battle/CoachBattle.dll")
