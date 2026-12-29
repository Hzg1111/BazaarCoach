#Requires -Version 5.1
# Run the production switch and recovery code on disposable text fixtures.
# No BPP, .NET CLI, Steam, or user directories are needed.
$ErrorActionPreference = 'Stop'
$path = Join-Path $PSScriptRoot '..\..\scripts\installer\setup.ps1'
$errors = $null
$tree = [Management.Automation.Language.Parser]::ParseInput(
    [IO.File]::ReadAllText($path), [ref]$null, [ref]$errors)
if ($errors) { throw ($errors | Out-String) }
$names = 'Get-Sha256','Get-TreeFiles','Assert-InstalledFiles','Clear-EmptyStage',
         'Move-CoachEntry','Restore-CoachInstall','Invoke-Installation'
foreach ($definition in $tree.FindAll({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -in $names
}, $false)) { . ([scriptblock]::Create($definition.Extent.Text)) }

$original = [IO.Directory]::GetCurrentDirectory()
$temp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
$root = Join-Path $temp ('CoachTx-' + [guid]::NewGuid().ToString('N'))
$pluginName = 'plugins/BazaarCoach.dll'
$receipt = '.installed-sha256'

function Assert-Fixture([bool]$condition,[string]$message) {
    if (!$condition) { throw "$case - $message" }
}

function Get-InstalledState { return 'Installed' }
function Get-HostPlugin { return "$bep\plugins\BPP.dll" }
function Assert-GameStopped {}
function New-BackupDirectory {
    [void][IO.Directory]::CreateDirectory("$bep\BazaarCoach-backups\fixture")
    return "$bep\BazaarCoach-backups\fixture"
}
function Read-FileList([string]$manifest) {
    return @{ $pluginName = Get-Sha256 "$root\replacement"; 'BazaarCoach/VERSION' = Get-Sha256 "$root\replacement" }
}
function New-StagedCopy([hashtable]$entries,[string]$where) {
    [void][IO.Directory]::CreateDirectory("$where\plugins")
    [void][IO.Directory]::CreateDirectory("$where\BazaarCoach")
    [IO.File]::WriteAllText("$where\plugins\BazaarCoach.dll",'new')
    [IO.File]::WriteAllText("$where\BazaarCoach\VERSION",'new')
}
function Invoke-HealthCheck([string]$engineRoot) {
    $script:checks++
    Assert-Fixture ($engineRoot -eq "$backup\new\BazaarCoach") 'not testing staged engine'
    Assert-Fixture ([IO.File]::ReadAllText($target) -eq 'old') 'DLL moved before test'
    Assert-Fixture ([IO.File]::ReadAllText("$app\VERSION") -eq 'old') 'engine moved before test'
    Assert-Fixture ([IO.File]::ReadAllText("$engineRoot\VERSION") -eq 'new') 'tested wrong engine'
    if ($case -eq 'cet') {
        [IO.Directory]::SetCurrentDirectory($engineRoot)
        throw 'CET 0x80131506'
    }
    if ($case -eq 'stage-locked') { [IO.Directory]::SetCurrentDirectory($engineRoot) }
    if ($case -eq 'old-locked') { [IO.Directory]::SetCurrentDirectory($app) }
    if ($case -eq 'bpp-changed') { [IO.File]::WriteAllText("$bep\plugins\BPP.dll",'changed') }
}
function Assert-PluginFile([string]$dll,[string]$directory) {
    if ($dll -ne $target) { return }
    if ($case -in 'rollback-locked','retry-recovery') { [IO.Directory]::SetCurrentDirectory($app) }
    if ($case -in 'final-failure','rollback-locked','retry-recovery') { throw 'final verification failed' }
}

# Simulate the release of a transient file lock on the first retry.
function Start-Sleep([int]$Milliseconds) {
    $script:retries++
    if ($case -eq 'retry-activation') { $script:handle.Dispose() }
    if ($case -eq 'retry-recovery') { [IO.Directory]::SetCurrentDirectory($original) }
}

function Test-Transaction([string]$case) {
    $Action = 'Install'
    $bep = Join-Path $root $case
    $app = "$bep\BazaarCoach"
    $target = "$bep\plugins\BazaarCoach.dll"
    $store = "$bep\BazaarCoach-backups\fixture"
    [void][IO.Directory]::CreateDirectory("$bep\plugins")
    [void][IO.Directory]::CreateDirectory($app)
    [IO.File]::WriteAllText($target,'old')
    [IO.File]::WriteAllText("$app\VERSION",'old')
    [IO.File]::WriteAllText("$bep\plugins\BPP.dll",'BPP')
    $installed = @{ $pluginName = Get-Sha256 $target; 'BazaarCoach/VERSION' = Get-Sha256 "$app\VERSION" }
    $script:checks = $script:retries = 0
    $failure = ''
    try {
        if ($case -eq 'retry-activation') {
            $script:handle = [IO.File]::Open($target,'Open','Read','Read')
        }
        Invoke-Installation
    } catch { $failure = $_.Exception.Message }
    finally {
        [IO.Directory]::SetCurrentDirectory($original)
        if ($script:handle) { $script:handle.Dispose(); $script:handle=$null }
    }
    Assert-Fixture ($script:checks -eq 1) "preflight count / $failure"
    if ($case -eq 'rollback-locked') {
        Assert-Fixture ($failure.Contains($store) -and $failure.Contains('Check.cmd') -and
                        $failure.Contains('final verification failed')) 'recovery info not preserved'
        Assert-Fixture (![IO.File]::Exists($target)) 'a mismatched DLL was activated'
        Assert-Fixture ([IO.File]::ReadAllText("$store\BazaarCoach.dll") -eq 'old' -and
                        [IO.File]::ReadAllText("$store\BazaarCoach\VERSION") -eq 'old') 'old pair lost'
    } elseif ($case -in 'success','retry-activation') {
        Assert-Fixture (!$failure) $failure
        Assert-Fixture ([IO.File]::ReadAllText($target) -eq 'new' -and
                        [IO.File]::ReadAllText("$app\VERSION") -eq 'new') 'activation incomplete'
        Assert-Fixture ([IO.File]::ReadAllText("$store\BazaarCoach.dll") -eq 'old' -and
                        [IO.File]::ReadAllText("$store\BazaarCoach\VERSION") -eq 'old') 'backup missing'
    } else {
        Assert-Fixture ($failure.Length -gt 0) 'unexpected success'
        if ($case -eq 'cet') { Assert-Fixture ($failure.Contains('0x80131506')) 'CET detail lost' }
        if ($case -in 'final-failure','retry-recovery') {
            Assert-Fixture ($failure.Contains('final verification failed')) 'wrong failure'
        }
        Assert-InstalledFiles $installed
        Assert-Fixture (![IO.File]::Exists("$store\BazaarCoach.dll")) 'DLL not restored'
    }
    if ($case -in 'stage-locked','old-locked','rollback-locked') {
        Assert-Fixture ($script:retries -eq 5) 'lock retry count'
    }
    if ($case -in 'retry-activation','retry-recovery') {
        Assert-Fixture ($script:retries -eq 1) 'transient lock did not clear'
    }
    Write-Host "PASS $case"
}

try {
    [void][IO.Directory]::CreateDirectory($root)
    [IO.File]::WriteAllText("$root\replacement",'new')
    foreach ($test in 'cet','stage-locked','old-locked','bpp-changed','final-failure',
                       'retry-activation','retry-recovery','rollback-locked','success') {
        Test-Transaction $test
    }
} finally {
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($root)) -eq $temp -and
        [IO.Path]::GetFileName($root) -match '^CoachTx-[0-9a-f]{32}$' -and
        [IO.Directory]::Exists($root) -and
        !([IO.File]::GetAttributes($root) -band [IO.FileAttributes]::ReparsePoint)) {
        [IO.Directory]::Delete($root,$true)
    }
}
