#Requires -Version 7.0
# Run in a fresh pwsh process. No Unity, game or installed plugin is needed.
$ErrorActionPreference = 'Stop'
$sources = @(
    (Join-Path $PSScriptRoot '..\..\src\plugin\SnapshotWriter.cs')
    (Join-Path $PSScriptRoot 'WriterTests.cs')
)
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' |
    ForEach-Object { $_.FullName })
$refs += [Newtonsoft.Json.Linq.JObject].Assembly.Location
# pwsh bundles Newtonsoft.Json built for an older System.Runtime than its host.
Add-Type -Path $sources -ReferencedAssemblies $refs -CompilerOptions '/nowarn:1701'
try {
    [WriterTests]::Run()
} catch {
    # PowerShell normally hides the failing C# method and the Win32 error code.
    $cause = $_.Exception.GetBaseException()
    Write-Host ('Snapshot test failed (0x{0:X8}) {1}' -f $cause.HResult, $cause.ToString())
    throw
}
