#Requires -Version 7.0
param([string]$Python = 'python.exe', [switch]$ReviewProbe)
$ErrorActionPreference = 'Stop'
$executable = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$src = Join-Path $PSScriptRoot '..\..\src\plugin'
$files = @('BoardPages','BoardLayout','BoardComparison','CardThumbnails','ChartPanel','DamageChart','PveHud','ShopPanel','WindowEdges','PveView','PvePlugin','ReportPage','ReportSize','RuntimePaths','ReleaseUpdates') | ForEach-Object { Join-Path $src "$_.cs" }
$files += Join-Path $src 'MonsterPortraits.cs'
$files += Join-Path $PSScriptRoot 'HudStubs.cs'
$files += Join-Path $PSScriptRoot 'HudPluginStubs.cs'
$files += Join-Path $PSScriptRoot 'HudPreparationTests.cs'
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object { $_.FullName })
$refs += [Newtonsoft.Json.Linq.JObject].Assembly.Location
Add-Type -Path $files -ReferencedAssemblies $refs -CompilerOptions '/nowarn:1701'
if ($ReviewProbe) {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    [Console]::WriteLine([HudPreparationTests]::ReviewTitles([Console]::In.ReadToEnd()))
    return
}
[HudPreparationTests]::Run()
$fixture = @'
import json, sys, time
from pathlib import Path
assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode
assert Path.cwd() == Path(__file__).parent
with open("events.txt", "a", encoding="utf8") as log:
    print(" ".join(sys.argv[1:]), file=log)
def progress(phase, source, received=0):
    print(json.dumps(dict(status="progress",phase=phase,source=source,received=received,size=4194304)),flush=True)

def wait_for_hud(name):
    end=time.monotonic()+15
    while not Path(name).exists():
        if time.monotonic() > end: raise TimeoutError(name)
        time.sleep(.01)

if len(sys.argv) == 2:
    # This manifest comes from CNB, but the download starts on GitHub.
    print(json.dumps(dict(status="available", source="cnb", version="99.1.0", sha="a"*64, size=4194304)))
elif not Path("retry").exists():
    Path("retry").touch()
    print(json.dumps(dict(status="download_error")))
else:
    # More data than an OS pipe can hold. The UI must coalesce these updates.
    for i in range(1025):
        progress("downloading", "github", i*2048)
    wait_for_hud("half")
    progress("connecting", "cnb")
    wait_for_hud("restarted")
    progress("downloading", "cnb", 1048576)
    wait_for_hud("quarter")
    progress("verifying", "cnb", 4194304)
    wait_for_hud("verified")
    print(json.dumps(dict(status="queued")))
    progress("downloading", "github", 1)
'@
[HudPreparationTests]::UpdateClient($fixture, $executable)
