#Requires -Version 5.1
# Runs from a private update directory so setup can replace the entire plugin.
param(
    [Parameter(Mandatory)][string]$Game,
    [Parameter(Mandatory)][int]$OwnerId,
    [Parameter(Mandatory)][string]$CurrentVersion,
    [Parameter(Mandatory)][string]$TargetVersion,
    [Parameter(Mandatory)][string]$Sha256
)
$ErrorActionPreference = 'Stop'
$work = [IO.DirectoryInfo]::new($PSScriptRoot)
$updates = [IO.Path]::GetFullPath("$env:LOCALAPPDATA\BazaarCoach\updates")
if ($work.Parent.FullName -ne $updates) { exit 1 }
for ($dir = $work; $null -ne $dir; $dir = $dir.Parent) {
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { exit 1 }
}
$package = "$PSScriptRoot\package.zip"
$stage = "$PSScriptRoot\unpack"
$log = "$PSScriptRoot\install.log"
$result = 'failed'
$createdStage = $false

function Write-UpdateLog([string]$Message) {
    [IO.File]::AppendAllText($log, "$([DateTime]::Now.ToString('s')) $Message" + [Environment]::NewLine)
}

function Expand-Update {
    Add-Type -AssemblyName System.IO.Compression
    # Keep the same handle from verification through extraction.
    $stream = [IO.File]::OpenRead($package)
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        if ($stream.Length -gt 256MB -or [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','') -ne $Sha256) {
            throw 'Package SHA256 or size mismatch.'
        }
        $stream.Position = 0
        $zip = [IO.Compression.ZipArchive]::new($stream, 'Read', $true)
        if ($zip.Entries.Count -gt 20000) { throw 'Too many package entries.' }
        $total = 0L
        $buffer = [byte[]]::new(65536)
        foreach ($entry in $zip.Entries) {
            # Release archives contain regular files, using forward slashes.
            $name = $entry.FullName
            if ($name -notmatch '^[a-z0-9_./+-]+$' -or $name -match '(^|/)(/|$)|\.(?:/|$)|(^|/)(con|prn|aux|nul|com[0-9]|lpt[0-9])([./]|$)' -or
                ($entry.ExternalAttributes -band 0x400) -or (($entry.ExternalAttributes -shr 16) -band 0xf000) -eq 0xa000) {
                throw 'Unsafe package entry.'
            }
            $path = [IO.Path]::GetFullPath("$stage\$name")
            $total += $entry.Length
            if (!$path.StartsWith("$stage\", [StringComparison]::OrdinalIgnoreCase) -or $total -gt 1GB) {
                throw 'Invalid extraction path or size.'
            }
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
            $output = [IO.File]::Open($path, 'CreateNew', 'Write', 'None')
            try {
                $source = $entry.Open()
                $remaining = $entry.Length
                while (($count = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
                    $remaining -= $count
                    if ($remaining -lt 0) { throw 'Unexpected expanded size.' }
                    $output.Write($buffer, 0, $count)
                }
                if ($remaining -ne 0) { throw 'Truncated package entry.' }
            } finally {
                if ($source) { $source.Dispose() }
                $output.Dispose()
            }
        }
    } finally {
        if ($zip) { $zip.Dispose() }
        $hash.Dispose()
        $stream.Dispose()
    }
}

# Only one helper may own this download and its result.
[IO.File]::Open($log, 'CreateNew').Dispose()
try {
    if ($Game -notmatch '^[a-z]:[\\/]' -or $Sha256 -notmatch '^[0-9a-f]{64}$' -or
        $CurrentVersion -notmatch '^\d+\.\d+\.\d+$' -or $TargetVersion -notmatch '^\d+\.\d+\.\d+$' -or
        [version]$TargetVersion -le [version]$CurrentVersion) { throw 'Invalid update arguments.' }
    $Game = [IO.Path]::GetFullPath($Game).TrimEnd('\')
    $installed = "$Game\BepInEx\BazaarCoach\VERSION"
    $owner = [Diagnostics.Process]::GetProcessById($OwnerId)
    try {
        if ($owner.MainModule.FileName -ne "$Game\TheBazaar.exe") { throw 'Unexpected owner process.' }
        Write-UpdateLog "Waiting for PID $OwnerId to exit. $CurrentVersion -> $TargetVersion"
        [IO.File]::Open("$PSScriptRoot\ready", 'CreateNew').Dispose()
        $owner.WaitForExit()
    } finally { $owner.Dispose() }

    if ([IO.File]::ReadAllText($installed).Trim() -ne $CurrentVersion) { throw 'Installed version changed.' }
    if ([IO.Directory]::Exists($stage)) { throw 'Extraction directory already exists.' }
    [void][IO.Directory]::CreateDirectory($stage)
    $createdStage = $true
    Expand-Update
    if ([IO.File]::ReadAllText("$stage\payload\BepInEx\BazaarCoach\VERSION").Trim() -ne $TargetVersion) {
        throw 'Package version mismatch.'
    }
    if ([IO.File]::ReadAllText($installed).Trim() -ne $CurrentVersion) { throw 'Installed version changed.' }
    # setup.ps1 owns the game lock checks, verification, backup and rollback.
    Write-UpdateLog 'Running installer.'
    $ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    # The child may print the real host error before reporting a rollback.
    # Keep both the first diagnostics and the final recovery instructions.
    $tail = & $ps -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$stage\setup.ps1" -Action Install -Game $Game -NonInteractive 2>&1
    $code = $LASTEXITCODE
    foreach ($line in $tail) {
        $text = [string]$line
        Write-UpdateLog $text.Substring(0,[Math]::Min(4096,$text.Length))
    }
    if ($code -ne 0 -or [IO.File]::ReadAllText($installed).Trim() -ne $TargetVersion) { throw "Installer failed (exit $code)." }
    $result = 'success'
} catch {
    Write-UpdateLog $_.Exception.Message
} finally {
    try {
        if ($createdStage -and [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($stage)) -eq $work.FullName) {
            [IO.Directory]::Delete($stage, $true)
        }
        [IO.File]::Delete($package)
    } catch { Write-UpdateLog 'Temporary files could not be fully removed.' }
    Write-UpdateLog $result
    [IO.File]::WriteAllText("$PSScriptRoot\result.tmp", $result, [Text.Encoding]::ASCII)
    [IO.File]::Move("$PSScriptRoot\result.tmp", "$PSScriptRoot\result.txt")
}
if ($result -ne 'success') { exit 1 }
exit 0
