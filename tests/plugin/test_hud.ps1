#Requires -Version 7.0
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot '..\..\src\plugin'
$files = @('BoardPages','PveHud','PveView','ReportSize') | ForEach-Object { Join-Path $src "$_.cs" }
$files += Join-Path $PSScriptRoot 'HudStubs.cs'
$files += Join-Path $PSScriptRoot 'HudPreparationTests.cs'
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | ForEach-Object { $_.FullName })
$refs += [Newtonsoft.Json.Linq.JObject].Assembly.Location
Add-Type -Path $files -ReferencedAssemblies $refs -CompilerOptions '/nowarn:1701'
[HudPreparationTests]::Run()
