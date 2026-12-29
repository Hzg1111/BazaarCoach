#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
if ($PSVersionTable.PSEdition -ne 'Desktop') {
    & $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $PSCommandPath
    exit $LASTEXITCODE
}
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$temp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
$root = "$temp\Coach update $([Guid]::NewGuid().ToString('N'))"
$previousLocal = $env:LOCALAPPDATA
$updates = "$root\BazaarCoach\updates"
$game = "$root\The Bazaar"
$version = "$game\BepInEx\BazaarCoach\VERSION"
$exe = "$game\TheBazaar.exe"

function Assert-Condition([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw "$case - $Message" }
}

function Add-TestEntry([string]$Name, [string]$Content) {
    $writer = [IO.StreamWriter]::new($zip.CreateEntry($Name).Open())
    try { $writer.Write($Content) } finally { $writer.Dispose() }
}

function Test-Update([string]$case, [string]$reason) {
    $job = "$updates\$case"
    [void][IO.Directory]::CreateDirectory($job)
    [IO.File]::Copy("$PSScriptRoot\..\..\src\engine\install_update.ps1", "$job\install_update.ps1")
    [IO.File]::WriteAllText($version, '2.1.4')
    [IO.File]::Delete("$game\exit")
    [IO.File]::Delete("$game\called")
    $package = "$job\package.zip"
    $zip = [IO.Compression.ZipFile]::Open($package, 'Create')
    try {
        $target = if ($case -eq 'mismatch') { '2.1.6' } else { '2.1.5' }
        Add-TestEntry 'payload/BepInEx/BazaarCoach/VERSION' $target
        Add-TestEntry 'setup.ps1' @'
param([string]$Action, [string]$Game, [switch]$NonInteractive)
$ErrorActionPreference = 'Stop'
if ($Action -ne 'Install' -or !$NonInteractive) { exit 8 }
[IO.File]::WriteAllText("$Game\called", "setup")
$version = "$Game\BepInEx\BazaarCoach\VERSION"
$prior = [IO.File]::ReadAllText($version)
[IO.File]::Copy("$PSScriptRoot\payload\BepInEx\BazaarCoach\VERSION", $version, $true)
if ([IO.File]::Exists("$PSScriptRoot\rollback")) {
    [IO.File]::WriteAllText($version, $prior)
    Write-Host 'pwsh.exe 0x80131506 CET'
    1..5 | ForEach-Object { Write-Host "Recovery check $_" }
    Write-Host 'Rolled back.'
    exit 7
}
exit 0
'@
        if ($case -eq 'traversal') { Add-TestEntry '../escape' 'x' }
        if ($case -eq 'rollback') { Add-TestEntry 'rollback' 'x' }
    } finally { $zip.Dispose() }
    $hash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant()
    $owner = Start-Process -FilePath $exe -WorkingDirectory $game -WindowStyle Hidden -PassThru
    try {
        $params = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{0}\install_update.ps1" -Game "{1}" -OwnerId {2} -CurrentVersion 2.1.4 -TargetVersion 2.1.5 -Sha256 {3}' -f $job, $game, $owner.Id, $hash
        $helper = Start-Process -FilePath $ps -ArgumentList $params -WorkingDirectory $updates -WindowStyle Hidden -PassThru
        $timer = [Diagnostics.Stopwatch]::StartNew()
        while (![IO.File]::Exists("$job\ready") -and !$helper.HasExited -and $timer.ElapsedMilliseconds -lt 10000) {
            Start-Sleep -Milliseconds 40
        }
        Assert-Condition ([IO.File]::Exists("$job\ready")) 'missing ready handshake'
        Start-Sleep -Milliseconds 120
        Assert-Condition (!$owner.HasExited -and !$helper.HasExited -and ![IO.File]::Exists("$job\result.txt") -and ![IO.File]::Exists("$game\called")) 'did not wait for the owner'
        if ($case -eq 'stale') { [IO.File]::WriteAllText($version, '2.1.6') }
        if ($case -eq 'tampered') { [IO.File]::AppendAllText($package, 'x') }
    } finally {
        [IO.File]::WriteAllText("$game\exit", 'exit')
        Assert-Condition ($owner.WaitForExit(5000) -and $owner.ExitCode -eq 0) 'owner failed to exit naturally'
        if ($helper) { Assert-Condition ($helper.WaitForExit(15000)) 'helper timed out' }
    }
    $log = [IO.File]::ReadAllText("$job\install.log")
    $expected = if ($case -eq 'success') { 'success' } else { 'failed' }
    $installed = if ($case -eq 'success') { '2.1.5' } elseif ($case -eq 'stale') { '2.1.6' } else { '2.1.4' }
    Assert-Condition ([IO.File]::ReadAllText("$job\result.txt") -ceq $expected) $log
    Assert-Condition (($helper.ExitCode -eq 0) -eq ($case -eq 'success')) $log
    Assert-Condition ([IO.File]::ReadAllText($version) -eq $installed) $log
    Assert-Condition ([IO.File]::Exists("$game\called") -eq ($case -in 'success','rollback')) $log
    Assert-Condition ($log.Contains($reason)) $log
    if ($case -eq 'rollback') { Assert-Condition ($log.Contains('0x80131506 CET')) 'Missing engine exit code' }
    Assert-Condition (![IO.File]::Exists("$job\escape") -and ![IO.File]::Exists($package) -and ![IO.Directory]::Exists("$job\unpack")) 'unexpected extraction artifacts'
    Assert-Condition ([IO.File]::ReadAllText("$updates\other\package.zip") -eq 'keep') 'unrelated download changed'
    Write-Host "PASS $case"
}

try {
    $env:LOCALAPPDATA = $root
    [void][IO.Directory]::CreateDirectory("$updates\other")
    [IO.File]::WriteAllText("$updates\other\package.zip", 'keep')
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($version))
    # Only this disposable process is used as the PID. No Steam or game needed.
    Add-Type -OutputAssembly $exe -OutputType ConsoleApplication -TypeDefinition @'
using System.IO;
using System.Threading;
class TestOwner {
    public static int Main() {
        for (int i = 0; i < 800; ++i) {
            if (File.Exists("exit")) return 0;
            Thread.Sleep(25);
        }
        return 1;
    }
}
'@
    Test-Update success 'success'
    Test-Update stale 'Installed version changed'
    Test-Update tampered 'SHA256'
    Test-Update traversal 'Unsafe package entry'
    Test-Update mismatch 'Package version mismatch'
    Test-Update rollback 'Rolled back.'
} finally {
    $env:LOCALAPPDATA = $previousLocal
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($root)) -eq $temp -and
        [IO.Path]::GetFileName($root) -match '^Coach update [0-9a-f]{32}$' -and [IO.Directory]::Exists($root)) {
        [IO.Directory]::Delete($root, $true)
    }
}
