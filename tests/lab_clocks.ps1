#Requires -Version 7.4
<#
Run with the release's runtime/pwsh/pwsh.exe. Its adjacent Python and PowerShell
runtimes start an isolated process per worker. No live snapshots are required.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Game,
    [Parameter(Mandatory)][string]$Before,
    [Parameter(Mandatory)][string]$After
)
$ErrorActionPreference = 'Stop'
$app = Split-Path -Parent (Split-Path -Parent $PSHOME)
$python = Join-Path $app 'runtime/python/python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Run lab_clocks.ps1 using the extracted release runtime/pwsh/pwsh.exe.'
}
$gameDir = (Resolve-Path -LiteralPath $Game).Path
$baseline = (Resolve-Path -LiteralPath $Before).Path
$candidate = (Resolve-Path -LiteralPath $After).Path
$probe = @'
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import sys

tests, game, app, before, after = map(Path, sys.argv[1:])
sys.path.insert(0, str(tests))
import timing_combat as timing

# Reuse the five synthetic boards, including the original frame assertions.
fixtures = []
execute = timing.run
def capture(engine, packets):
    fixtures.extend(deepcopy(packets))
    return execute(engine, packets)

with patch.object(timing, "run", capture):
    timing.check(game, app, after)
if len(fixtures) != 5:
    raise AssertionError("The timing fixture set changed; review the sweep.")
import battle_engine

# Apply the same randomized timers to both engines after aura calibration.
# Include values on either side of frame boundaries and non-grid timeouts.
marker = "$result = [BazaarSandbox.Engine.CombatEngine]::new($run,$rules,42).Run()"
if timing.PROBE.count(marker) != 1:
    raise AssertionError("The timing probe changed; update the clock injection point.")
timing.PROBE = timing.PROBE.replace(marker, r"""
    $n = [int]$req['test']
    $rng = [Random]::new($n)
    $durations = @(0,0,0,0,1,49,50,51,100,150,201,250,499,500,500,501,950,1000,1051,1600,1849,3333,7350)
    if ($n % 3 -eq 0) {
        $rules.SandstormWarningMs = 5500
        $rules.SandstormDamageStartMs = 6000
    }
    if ($n % 7 -eq 0) { $rules.MaxCombatMs = 10034 }
    if ($n % 11 -eq 0) { $rules.MaxCombatMs = 3851 }
    if ($n % 2 -eq 0) {
        $player.Extra['Enraged'] = 1
        $player.Extra['EnragedDuration'] = 3750
    }
    foreach ($card in @($enemy.BoardCards) + @($player.BoardCards)) {
        foreach ($attribute in 'Haste','Slow','Freeze') {
            $ticks = $durations[$rng.Next($durations.Length)]
            if ($ticks -gt 0) { $card.CombatGains[$attribute] = $ticks }
        }
    }
    $result = [BazaarSandbox.Engine.CombatEngine]::new($run,$rules,$n).Run()
""")
samples = [dict(deepcopy(fixtures[i % len(fixtures)]), test=i) for i in range(90)]

def replay(dll):
    battle_engine.WORKER = dll
    battle_engine.HOME = dll.parent
    return execute(battle_engine, samples)

original, optimized = replay(before), replay(after)
for i, (a, b) in enumerate(zip(original, optimized, strict=True)):
    if a == b:
        continue
    for key in sorted(a.keys() | b.keys()):
        if key in a and key in b and a[key] == b[key]:
            continue
        x, y = a.get(key), b.get(key)
        if isinstance(x, list) and isinstance(y, list):
            for j, (left, right) in enumerate(zip(x, y)):
                if left != right:
                    raise AssertionError(f"seed={i} {key}[{j}] {left!r} != {right!r}")
            raise AssertionError(f"seed={i} {key} length {len(x)} != {len(y)}")
        raise AssertionError(f"seed={i} {key} {x!r} != {y!r}")
print(f"PASS: {len(original)} matched fights, {sum(len(r['events']) for r in original)} events, "
      f"{sum(len(r['edges']) for r in original)} interactions")
'@
& $python -I -B -X utf8 -c $probe $PSScriptRoot $gameDir $app $baseline $candidate
if ($LASTEXITCODE -ne 0) { throw "Clock parity test failed with exit code $LASTEXITCODE." }
