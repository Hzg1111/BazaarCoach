#Requires -Version 7.4
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Game,
    [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$version = (Get-Content (Join-Path $root 'VERSION') -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Bad VERSION' }
$plugin = Join-Path $root 'src/plugin'
if (!(Get-Content -LiteralPath (Join-Path $plugin 'RuntimePaths.cs') -Raw).Contains('const string Version = "'+$version+'";')) {
    throw 'Version mismatch in RuntimePaths.cs'
}
$gameDir = (Resolve-Path -LiteralPath $Game).Path
$managed = Join-Path $gameDir 'TheBazaar_Data/Managed'
$core = Join-Path $gameDir 'BepInEx/core'
if (!(Test-Path -LiteralPath (Join-Path $core 'BepInEx.dll') -PathType Leaf)) { throw 'Missing BepInEx 5' }
$dest = [IO.Path]::GetFullPath($OutDir)
if (($dest+'\').StartsWith(($gameDir+'\'), [StringComparison]::OrdinalIgnoreCase)) { throw 'Use a separate build directory' }
[void][IO.Directory]::CreateDirectory($dest)
# Use exactly the compiler, runtime and reference assemblies from the release runtime.
Add-Type -LiteralPath (Join-Path $PSHOME 'Microsoft.CodeAnalysis.dll')
Add-Type -LiteralPath (Join-Path $PSHOME 'Microsoft.CodeAnalysis.CSharp.dll')

function Build-CoachAssembly([string]$Name, [string[]]$Files, [string[]]$References, [string]$Prelude = '') {
    $attrs = '[assembly: System.Reflection.AssemblyVersion("' + $version + '.0")]'
    $sources = @($Prelude + $attrs) + @($Files | ForEach-Object { [IO.File]::ReadAllText($_) })
    $refs = [Microsoft.CodeAnalysis.MetadataReference[]]@($References | ForEach-Object {
        [Microsoft.CodeAnalysis.MetadataReference]::CreateFromFile($_)
    })
    $trees = [Microsoft.CodeAnalysis.SyntaxTree[]]@($sources | ForEach-Object {
        [Microsoft.CodeAnalysis.CSharp.CSharpSyntaxTree]::ParseText([string]$_)
    })
    $options = [Microsoft.CodeAnalysis.CSharp.CSharpCompilationOptions]::new(
        [Microsoft.CodeAnalysis.OutputKind]::DynamicallyLinkedLibrary
    ).WithOptimizationLevel([Microsoft.CodeAnalysis.OptimizationLevel]::Release).WithDeterministic($true)
    $assembly = [Microsoft.CodeAnalysis.CSharp.CSharpCompilation]::Create($Name, $trees, $refs, $options)
    $stream = [IO.MemoryStream]::new()
    try {
        $result = $assembly.Emit($stream)
        if (!$result.Success) {
            $result.Diagnostics | Where-Object Severity -eq Error | Select-Object -First 20 | ForEach-Object { Write-Host $_.ToString() }
            throw "Compilation failed for $Name"
        }
        [IO.File]::WriteAllBytes((Join-Path $dest "$Name.dll"), $stream.ToArray())
        Write-Host "$Name $version ($($stream.Length) bytes)"
    } finally { $stream.Dispose() }
}

# Use only game reference assemblies for the Unity/Mono plugin, never BPP internals.
$refs = @('mscorlib', 'System', 'System.Core', 'netstandard', 'UnityEngine',
    'UnityEngine.CoreModule', 'UnityEngine.UIModule', 'UnityEngine.UI',
    'UnityEngine.TextRenderingModule', 'Unity.InputSystem', 'TheBazaarRuntime',
    'BazaarGameClient', 'BazaarGameShared', 'BazaarBattleService', 'Newtonsoft.Json') |
    ForEach-Object { Join-Path $managed "$_.dll" }
$refs += Join-Path $core 'BepInEx.dll'
$files = @(Get-ChildItem -LiteralPath $plugin -File -Filter '*.cs' | Sort-Object Name | ForEach-Object FullName)
Build-CoachAssembly 'BazaarCoach' $files $refs

$sandbox = Join-Path $root 'vendor/AlphaBazaar/bridge/sandbox'
$files = @('Runtime/CardInstance.cs','Runtime/Combatant.cs','Runtime/RunContext.cs',
    'Runtime/TierResolver.cs','Engine/CombatEngine.cs','Engine/ActionExecutor.cs',
    'Engine/ActionExecutor.Parameters.cs','Engine/Coverage.cs','Engine/CombatRules.cs') |
    ForEach-Object { Join-Path $sandbox $_ }
$files += @('Battle.cs','Transforms.cs','AuraTargets.cs') | ForEach-Object { Join-Path $root "src/engine/battle/$_" }
$refs = @(Get-ChildItem -LiteralPath (Join-Path $PSHOME 'ref') -Filter '*.dll' | Sort-Object Name | ForEach-Object FullName)
$refs += Join-Path $PSHOME 'Newtonsoft.Json.dll'
$refs += @('BazaarGameShared','MessagePack','MessagePack.Annotations','Nanoid') | ForEach-Object { Join-Path $managed "$_.dll" }
$prelude = 'global using System; global using System.IO; global using System.Collections.Generic; global using System.Linq; global using System.Threading; global using System.Threading.Tasks;'
Build-CoachAssembly 'CoachBattle' $files $refs $prelude
