#Requires -Version 7.0
param([string]$Python = 'python.exe')
$ErrorActionPreference = 'Stop'
$executable = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$src = Join-Path $PSScriptRoot '..\..\src\plugin'
$files = @('BoardPages','DamageChart','PveHud','PveView','PvePlugin','ReportPage','ReportSize','RuntimePaths','ReleaseUpdates') | ForEach-Object { Join-Path $src "$_.cs" }
$files += Join-Path $PSScriptRoot 'HudStubs.cs'
$files += Join-Path $PSScriptRoot 'HudPluginStubs.cs'
$files += Join-Path $PSScriptRoot 'HudPreparationTests.cs'
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object { $_.FullName })
$refs += [Newtonsoft.Json.Linq.JObject].Assembly.Location
Add-Type -Path $files -ReferencedAssemblies $refs -CompilerOptions '/nowarn:1701'
[HudPreparationTests]::Run()
$fixture = @'
import json, sys
from pathlib import Path
assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.utf8_mode
assert Path.cwd() == Path(__file__).parent
with open("events.txt", "a", encoding="utf8") as log:
    print(" ".join(sys.argv[1:]), file=log)
if len(sys.argv) == 2:
    print(json.dumps(dict(status="available", version="99.1.0", sha="a"*64, size=1048577)))
else:
    print(json.dumps(dict(status="queued")))
'@
[HudPreparationTests]::UpdateClient($fixture, $executable)
