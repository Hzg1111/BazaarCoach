#Requires -Version 5.1
# Install from an extracted release. No downloads, no game launch, no changes to BPP.
[CmdletBinding()]
param(
    [ValidateSet('Install','Check','Uninstall')][string]$Action = 'Check',
    [string]$Game,
    [switch]$NonInteractive
)
$ErrorActionPreference = 'Stop'
$pluginName = 'plugins/BazaarCoach.dll'
$legacyHash = 'FEA0A9C3C77D77816756C90C9FE7B9C58F9ADD2C2139B5B98902B272FEF41B2A'
$receipt = '.installed-sha256'

function Find-SteamGames {
    $roots = @(
        (Get-ItemProperty -LiteralPath 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
        (Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam' -ErrorAction SilentlyContinue).InstallPath
        (Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Valve\Steam' -ErrorAction SilentlyContinue).InstallPath
        "$env:ProgramFiles\Steam"
        ([Environment]::GetFolderPath('ProgramFilesX86') + '\Steam')
    )
    $libraries = foreach ($root in ($roots | Where-Object { $_ } | Sort-Object -Unique)) {
        $root
        $vdf = "$root\steamapps\libraryfolders.vdf"
        if ([IO.File]::Exists($vdf)) {
            foreach ($line in [IO.File]::ReadLines($vdf)) {
                if ($line -match '^\s*"path"\s+"([^"]+)"') { $Matches[1].Replace('\\','\') }
            }
        }
    }
    foreach ($library in ($libraries | Sort-Object -Unique)) {
        if ($library -notmatch '^[A-Z]:[\\/]') { continue }
        $apps = "$library\steamapps"
        $folder = 'The Bazaar'
        $acf = "$apps\appmanifest_1617400.acf"
        if ([IO.File]::Exists($acf) -and [IO.File]::ReadAllText($acf) -match '(?m)^\s*"installdir"\s+"([^"/\\:]+)"') {
            $folder = $Matches[1]
        }
        $path = [IO.Path]::GetFullPath("$apps\common\$folder")
        if ([IO.File]::Exists("$path\TheBazaar.exe")) { $path }
    }
}

function Resolve-GameDirectory {
    $path = $Game
    if ([string]::IsNullOrWhiteSpace($path)) {
        $options = @(Find-SteamGames | Sort-Object -Unique)
        if ($options.Count -eq 1) { $path = $options[0] }
        elseif (!$NonInteractive) {
            foreach ($option in $options) { Write-Host "  $option" }
            $path = Read-Host '请粘贴 Steam 游戏目录或 TheBazaar.exe 完整路径'
        }
    }
    if ([string]::IsNullOrWhiteSpace($path)) { throw '未能确定游戏目录。请用 -Game 指定本机游戏路径。' }
    $path = $path.Trim().Trim('"').Replace('/','\').TrimEnd('\')
    if ($path -notmatch '^[A-Z]:\\') { throw '请提供本机磁盘的绝对路径。' }
    $path = [IO.Path]::GetFullPath($path)
    if ([IO.Path]::GetFileName($path) -eq 'TheBazaar.exe') { $path = [IO.Path]::GetDirectoryName($path) }
    if (![IO.File]::Exists("$path\TheBazaar.exe")) { throw "缺少 TheBazaar.exe，请在 Steam 中浏览本地文件。$path" }
    return $path
}

function Assert-LocalDirectory([string]$Path) {
    $dir = [IO.DirectoryInfo]::new($Path)
    if (!$dir.Exists) { throw "找不到目录 $Path" }
    while ($null -ne $dir) {
        if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "请使用无链接的实际目录 $($dir.FullName)" }
        $dir = $dir.Parent
    }
}

function Assert-GameStopped {
    foreach ($process in @(Get-Process -Name TheBazaar -ErrorAction SilentlyContinue)) {
        if ($process.Path -eq "$gameRoot\TheBazaar.exe") { throw '请先正常退出《大巴扎》，再安装或卸载。' }
    }
    # The owner of a process started in a different Windows session may be
    # unavailable. BepInEx keeps this installation's own log open while running.
    if ([IO.File]::Exists("$bep\LogOutput.log")) {
        try {
            $log = [IO.File]::Open("$bep\LogOutput.log",'Open','Read','None')
            $log.Dispose()
        } catch { throw '当前游戏目录正在使用。请退出游戏并关闭占用 BepInEx 日志的程序。' }
    }
}

function Get-Sha256([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
    finally { $sha.Dispose(); $stream.Dispose() }
}

function Get-TreeFiles([string]$Path) {
    $queue = [Collections.Generic.Queue[IO.DirectoryInfo]]::new()
    $queue.Enqueue([IO.DirectoryInfo]::new($Path))
    while ($queue.Count) {
        foreach ($item in $queue.Dequeue().EnumerateFileSystemInfos()) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "不接受链接 $($item.FullName)" }
            if ($item -is [IO.DirectoryInfo]) { $queue.Enqueue($item) }
            else { $item.FullName }
        }
    }
}

function Read-FileList([string]$Manifest) {
    if (![IO.File]::Exists($Manifest)) { throw "缺少校验清单 $Manifest" }
    if ([IO.File]::GetAttributes($Manifest) -band [IO.FileAttributes]::ReparsePoint) { throw "清单不能是链接 $Manifest" }
    $entries = @{}
    foreach ($line in [IO.File]::ReadLines($Manifest)) {
        if (!$line.Trim()) { continue }
        if ($line -notmatch '^([0-9a-f]{64})  (.+)$') { throw '校验清单格式错误，请重新解压完整发布包。' }
        $hash = $Matches[1]
        $key = $Matches[2]
        # Only the two fixed targets are eligible, even if the list is edited.
        if (!$key.StartsWith('payload/')) { continue }
        if ($key -cnotmatch '^payload/BepInEx/(plugins/BazaarCoach\.dll|BazaarCoach/[^<>:"\\|?*\x00-\x1f]+)$') {
            throw "清单包含非助手文件 $key"
        }
        $key = $Matches[1]
        if ($key -match '(^|/)([. ]*|[^/]*[. ]|CON|PRN|AUX|NUL|COM\d|LPT\d)(/|$)' -or
            $key -eq "BazaarCoach/$receipt" -or $entries.ContainsKey($key)) {
            throw "清单路径冲突 $key"
        }
        $entries[$key] = $hash
    }
    foreach ($key in @($pluginName,'BazaarCoach/VERSION','BazaarCoach/engine/pve_bridge.py','BazaarCoach/engine/healthcheck.py',
                       'BazaarCoach/runtime/python/python.exe','BazaarCoach/runtime/pwsh/pwsh.exe','BazaarCoach/engine/battle/CoachBattle.dll')) {
        if (!$entries.ContainsKey($key)) { throw "清单缺少 $key" }
    }
    return $entries
}

function Assert-InstalledFiles([hashtable]$Entries) {
    $count = 0
    if ((Get-Sha256 $target) -ne $Entries[$pluginName]) { throw '已安装的 BazaarCoach.dll 与安装清单不符。请先核对来源。' }
    foreach ($file in Get-TreeFiles $app) {
        if ($file -eq "$app\$receipt") { continue }
        $key = $file.Substring($bep.Length+1).Replace('\','/')
        if (!$Entries.ContainsKey($key)) { throw "发现未知文件，未改动安装目录。$file" }
        if ((Get-Sha256 $file) -ne $Entries[$key]) { throw "文件校验失败 $file" }
        $count++
    }
    if ($count -ne $Entries.Count - 1) { throw '安装文件不完整，请保留原目录并核对安装清单。' }
}

function New-StagedCopy([hashtable]$Entries, [string]$Stage) {
    $source = "$PSScriptRoot\payload\BepInEx"
    Assert-LocalDirectory $source
    if ($PSVersionTable.PSVersion.Major -lt 6) {
        foreach ($key in $Entries.Keys) {
            foreach ($prefix in $source,$Stage) {
                if (($prefix.Length + 1 + $key.Length) -ge 260 -or
                    ($prefix.Length + 1 + $key.LastIndexOf('/')) -ge 248) {
                    throw 'Windows PowerShell 的文件路径过长。请将发布包解压到短路径，或用 PowerShell 7 运行 setup.ps1。'
                }
            }
        }
    }
    [void][IO.Directory]::CreateDirectory($Stage)
    $count = 0
    foreach ($file in Get-TreeFiles $source) {
        $key = $file.Substring($source.Length+1).Replace('\','/')
        if (!$Entries.ContainsKey($key)) { throw "安装包中有清单外文件 $file" }
        $copy = [IO.Path]::GetFullPath("$Stage\$key")
        if (!$copy.StartsWith("$Stage\", [StringComparison]::OrdinalIgnoreCase)) { throw '暂存目录异常。' }
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy))
        [IO.File]::Copy($file,$copy,$false)
        if ((Get-Sha256 $copy) -ne $Entries[$key]) { throw "发布包文件校验失败 $file" }
        $count++
    }
    if ($count -ne $Entries.Count) { throw '发布包不完整，请重新下载并完整解压。' }
    # BepInEx 5 caches plugin metadata by DLL write time. Releases share a
    # fixed ZIP timestamp, so stamp only the verified copy before activation.
    [IO.File]::SetLastWriteTimeUtc("$Stage\plugins\BazaarCoach.dll", [DateTime]::UtcNow)
    $lines = foreach ($key in $Entries.Keys) { "$($Entries[$key])  payload/BepInEx/$key" }
    [IO.File]::WriteAllLines("$Stage\BazaarCoach\$receipt",[string[]]$lines,[Text.UTF8Encoding]::new($false))
}

function Read-PluginMetadata([string]$Path) {
    # Cecil reads attribute data without loading third-party plugins into PowerShell.
    try { $assembly = [Mono.Cecil.AssemblyDefinition]::ReadAssembly($Path,$reader) }
    catch [BadImageFormatException] { return } # A native dependency.
    try {
        foreach ($type in $assembly.MainModule.Types) {
            foreach ($attribute in $type.CustomAttributes) {
                if ($attribute.AttributeType.FullName -ne 'BepInEx.BepInPlugin') { continue }
                $guid = $attribute.ConstructorArguments[0].Value
                if ($guid -notin @('BazaarPlusPlus','local.bazaar.coach','local.bazaar.coach.pve','local.bazaar.coach.snapshot')) { continue }
                if ($guid -ceq 'local.bazaar.coach') {
                    $hard = $false
                    foreach ($other in $type.CustomAttributes) {
                        if ($other.AttributeType.FullName -eq 'BepInEx.BepInDependency' -and
                            $other.ConstructorArguments[0].Value -ceq 'BazaarPlusPlus' -and
                            $other.ConstructorArguments[1].Value -eq 1) { $hard = $true }
                    }
                    if (!$hard) { throw "缺少对 BPP 的硬依赖 $Path" }
                }
                [pscustomobject]@{ Path=$Path; Guid=$guid; Version=$attribute.ConstructorArguments[2].Value }
            }
        }
    } finally { $assembly.Dispose() }
}

function Assert-PluginFile([string]$Dll,[string]$Directory) {
    $metadata = @(Read-PluginMetadata $Dll)
    if ($metadata.Count -ne 1 -or $metadata[0].Guid -cne 'local.bazaar.coach' -or
        $metadata[0].Version -cne [IO.File]::ReadAllText("$Directory\VERSION").Trim()) {
        throw '插件身份或配套版本不匹配。'
    }
    Write-Host "BazaarCoach $($metadata[0].Version)"
}

function Get-HostPlugin {
    foreach ($file in @('TheBazaarRuntime','BazaarGameClient','BazaarGameShared','MessagePack','MessagePack.Annotations','Nanoid','BazaarBattleService')) {
        if (![IO.File]::Exists("$managed\$file.dll")) { throw "缺少 $file.dll，请在 Steam 验证游戏文件。" }
    }
    if (![IO.File]::Exists("$gameRoot\TheBazaar_Data\StreamingAssets\GameData.db.zip")) {
        throw '未找到 GameData.db.zip，请在 Steam 验证游戏文件。'
    }
    Assert-LocalDirectory "$bep\core"
    foreach ($name in 'BepInEx','Mono.Cecil') {
        $path = "$bep\core\$name.dll"
        if (![IO.File]::Exists($path) -or ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint)) {
            throw '缺少 BepInEx 5 组件，请先修复 BPP 及其加载器。'
        }
    }
    $version = [Reflection.AssemblyName]::GetAssemblyName("$bep\core\BepInEx.dll").Version
    if ($version.Major -ne 5) { throw "当前仅支持 BepInEx 5，检测到 $version" }
    [void][Reflection.Assembly]::LoadFrom("$bep\core\Mono.Cecil.dll")
    $script:resolver = [Mono.Cecil.DefaultAssemblyResolver]::new()
    $resolver.AddSearchDirectory("$bep\core")
    $resolver.AddSearchDirectory($managed)
    $script:reader = [Mono.Cecil.ReaderParameters]::new()
    $reader.AssemblyResolver = $resolver
    $hosts = @()
    $copies = 0
    foreach ($dll in Get-TreeFiles $plugins) {
        if ($dll -notlike '*.dll') { continue }
        $name = [IO.Path]::GetFileName($dll)
        if ($name -in @('CoachSnapshot.dll','CoachPve.dll') -or ($name -eq 'BazaarCoach.dll' -and $dll -ne $target)) {
            throw "检测到旧版或重复插件。请先核对并移出 plugins 目录 $dll"
        }
        foreach ($plugin in Read-PluginMetadata $dll) {
            if ($plugin.Guid -ceq 'BazaarPlusPlus') { $hosts += $plugin }
            elseif ($plugin.Guid -ceq 'local.bazaar.coach' -and $plugin.Path -eq $target) { $copies++ }
            else { throw "检测到冲突的助手插件 $dll" }
        }
    }
    if ($copies -ne [int][IO.File]::Exists($target)) { throw 'BazaarCoach.dll 身份不匹配或存在重复插件。' }
    if (!$hosts.Count) { throw '未检测到 BazaarPlusPlus 插件，请先安装并确认 BPP 正常工作。' }
    if ($hosts.Count -gt 1) { throw '检测到多个 BPP，请仅保留一个可正常加载的副本。' }
    Write-Host "BepInEx $version | BazaarPlusPlus $($hosts[0].Version)"
    return $hosts[0].Path
}

function Invoke-HealthCheck([string]$EngineRoot = $app) {
    $previousEncoding = [Console]::OutputEncoding
    try {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        $output = & "$EngineRoot\runtime\python\python.exe" -E -s -B -X utf8 "$EngineRoot\engine\healthcheck.py" --game $gameRoot
        $healthCode = $LASTEXITCODE
    } finally { [Console]::OutputEncoding = $previousEncoding }
    if ($healthCode -ne 0) {
        $output | Select-Object -SkipLast 1 | ForEach-Object { Write-Host $_ }
        $last = $output | Select-Object -Last 1
        throw "离线战斗自检失败（Python 退出码 $healthCode）。$last"
    }
    foreach ($line in $output) { Write-Host $line }
}

function Get-InstalledState {
    foreach ($item in [IO.Directory]::EnumerateFileSystemEntries($bep)) {
        if ([IO.Path]::GetFileName($item) -in @('BazaarCoach','BazaarCoach-backups','plugins') -and
            ([IO.File]::GetAttributes($item) -band [IO.FileAttributes]::ReparsePoint)) { throw "不接受链接 $item" }
    }
    foreach ($item in Get-TreeFiles $plugins) {
        $name = [IO.Path]::GetFileName($item)
        if ($name -ne 'BazaarCoach.dll' -and $name -ne 'BazaarPlusPlus.managed-manifest.txt') { continue }
        if ([IO.File]::GetAttributes($item) -band [IO.FileAttributes]::ReparsePoint) { throw "不接受链接 $item" }
        if ($name -eq 'BazaarPlusPlus.managed-manifest.txt' -and
            [IO.File]::ReadAllText($item) -match '(?im)(?:^|[\s\\/])(?:BazaarCoach\.dll(?:\s|$)|BazaarCoach[\\/])') {
            throw '目标已由 BPP 管理，请先核对 BPP 的文件清单。'
        }
    }
    if ([IO.Directory]::Exists($target) -or [IO.File]::Exists($app)) { throw '安装目录存在同名文件冲突。' }
    if (![IO.Directory]::Exists($app)) {
        if (![IO.File]::Exists($target)) { return 'Absent' }
        if ((Get-Sha256 $target) -eq $legacyHash) { return 'Legacy' }
        throw '发现未知的 BazaarCoach.dll，已停止。请核对文件来源。'
    }
    if (![IO.File]::Exists($target)) { throw '发现不完整或未知的 BazaarCoach 目录，请先核对。' }
    Write-Host '正在校验已安装的插件及运行环境…'
    $script:installed = Read-FileList "$app\$receipt"
    Assert-InstalledFiles $installed
    return 'Installed'
}

function New-BackupDirectory {
    $stamp = [DateTime]::Now.ToString('yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0,4)
    $path = "$bep\BazaarCoach-backups\$stamp"
    if ([IO.Directory]::Exists($path)) { throw '备份目录冲突。' }
    [void][IO.Directory]::CreateDirectory($path)
    Assert-LocalDirectory $path
    return $path
}

function Clear-EmptyStage([string]$Backup,[bool]$FirstInstall) {
    # Only remove empty directories created by this invocation. Never recurse.
    if ([IO.Path]::GetDirectoryName($Backup) -ne "$bep\BazaarCoach-backups") { return }
    try {
        [IO.Directory]::Delete("$Backup\new\plugins")
        [IO.Directory]::Delete("$Backup\new")
        if ($FirstInstall) { [IO.Directory]::Delete($Backup) }
    } catch { Write-Warning "安装成功，可保留暂存目录 $Backup" }
}

function Move-CoachEntry([string]$From, [string]$To, [switch]$Folder) {
    # A scanner or a just-exited child can transiently hold a handle.
    # These moves are on one volume and must never overwrite another file.
    $delays = @(100, 200, 400, 800, 1200)
    for ($n = 0; ; $n++) {
        try {
            if ($Folder) { [IO.Directory]::Move($From,$To) }
            else { [IO.File]::Move($From,$To) }
            return
        } catch {
            $cause = $_.Exception.GetBaseException()
            if ($n -ge $delays.Count -or ($cause.HResult -band 0xffff) -notin 5,32,33) { throw }
            Start-Sleep -Milliseconds $delays[$n]
        }
    }
}

function Restore-CoachInstall {
    # Undo only successful moves from this transaction. Never activate a DLL
    # next to a different version's engine, even when a handle stays locked.
    $errors = [Collections.Generic.List[string]]::new()
    $dllClear = !$newDll
    $appClear = !$newApp
    $appRestored = !$oldApp
    if ($newDll) {
        try {
            Move-CoachEntry $target "$backup\rejected.dll"
            $dllClear = $true
        } catch { $errors.Add("移出新 DLL 失败：$($_.Exception.GetBaseException().Message)") }
    }
    if ($newApp -and $dllClear) {
        try {
            Move-CoachEntry $app "$backup\rejected" -Folder
            $appClear = $true
        } catch { $errors.Add("移出新引擎失败：$($_.Exception.GetBaseException().Message)") }
    }
    if ($oldApp -and $appClear -and $dllClear) {
        try {
            Move-CoachEntry "$backup\BazaarCoach" $app -Folder
            $appRestored = $true
        } catch { $errors.Add("恢复旧引擎失败：$($_.Exception.GetBaseException().Message)") }
    }
    if ($oldDll -and $dllClear -and $appClear -and $appRestored) {
        try {
            Move-CoachEntry "$backup\BazaarCoach.dll" $target
        } catch { $errors.Add("恢复旧 DLL 失败：$($_.Exception.GetBaseException().Message)") }
    }
    # Verify the actual pair, including cases where the old engine never moved.
    try {
        if ($previous -eq 'Installed') { Assert-InstalledFiles $installed }
        elseif ($previous -eq 'Legacy') {
            if ([IO.Directory]::Exists($app) -or (Get-Sha256 $target) -ne $legacyHash) {
                throw '单 DLL 旧版未恢复。'
            }
        } elseif ([IO.Directory]::Exists($app) -or [IO.File]::Exists($target)) {
            throw '初次安装留下了未完成的文件。'
        }
    } catch { $errors.Add("回滚后校验失败：$($_.Exception.GetBaseException().Message)") }
    if ($errors.Count) {
        $dllState = if ([IO.File]::Exists($target)) { '存在' } else { '缺失' }
        $appState = if ([IO.Directory]::Exists($app)) { '存在' } else { '缺失' }
        $guide = "先退出游戏并解除目录占用。请保留 $backup 。"
        if ($previous -eq 'Installed') {
            $guide += "从该备份恢复 BazaarCoach 文件夹到 BepInEx，再恢复 BazaarCoach.dll 到 BepInEx\plugins；已恢复的部分不要重复移动。目标非空时先移开冲突项，切勿混用版本。"
        } elseif ($previous -eq 'Legacy') {
            $guide += "移开本次新增的助手目录，再将备份中的旧 DLL 恢复到 BepInEx\plugins。"
        } else {
            $guide += "核对并移开本次新增的助手文件后重新安装。"
        }
        throw "回滚未完成（DLL $dllState，引擎 $appState）。$($errors -join ' ') $guide 运行 Check.cmd 核实后再启动游戏。"
    }
}

function Invoke-Installation {
    $previous = Get-InstalledState
    if ($Action -eq 'Uninstall' -and $previous -eq 'Absent') { Write-Host '未安装 BazaarCoach，无需移除。'; return }
    if ($Action -ne 'Uninstall') {
        $bppDll = Get-HostPlugin
        $bppDigest = Get-Sha256 $bppDll
    }
    if ($Action -eq 'Check') {
        if ($previous -ne 'Installed') { throw '未找到完整安装，请使用 Install.cmd 安装或升级。' }
        Assert-PluginFile $target $app
        Invoke-HealthCheck
        Write-Host '依赖、安装文件与本机战斗引擎检查通过。'
        return
    }
    Assert-GameStopped
    if ($Action -eq 'Install') {
        $entries = Read-FileList "$PSScriptRoot\SHA256SUMS"
        if ($previous -eq 'Installed' -and $entries.Count -eq $installed.Count) {
            $changed = $false
            foreach ($key in $entries.Keys) {
                if ($entries[$key] -ne $installed[$key]) { $changed = $true; break }
            }
            if (!$changed) {
                Assert-PluginFile $target $app
                Invoke-HealthCheck
                Write-Host '相同版本已完整安装，无需更改。'
                return
            }
        }
        Write-Host '正在复制并校验离线依赖，请稍候…'
    }
    $backup = New-BackupDirectory
    $stage = "$backup\new"
    $oldDll = $oldApp = $newApp = $newDll = $false
    $phase = '准备'
    try {
        if ($Action -eq 'Install') {
            $phase = '暂存校验'
            New-StagedCopy $entries $stage
            Assert-PluginFile "$stage\plugins\BazaarCoach.dll" "$stage\BazaarCoach"
            $phase = '暂存引擎自检'
            Write-Host '正在暂存目录试运行新版引擎，尚未替换原安装…'
            Invoke-HealthCheck "$stage\BazaarCoach"
            # Prove the tested directory can be renamed before touching the
            # previous installation. No child processes run during activation.
            Move-CoachEntry "$stage\BazaarCoach" "$stage\ready" -Folder
            if ((Get-Sha256 $bppDll) -ne $bppDigest) { throw 'BPP 在自检期间发生更新，请稍后重试。' }
        }
        $phase = '切换前检查'
        Assert-GameStopped
        if ($previous -ne 'Absent') {
            $phase = '备份原 DLL'
            Move-CoachEntry $target "$backup\BazaarCoach.dll"
            $oldDll = $true
        }
        if ($previous -eq 'Installed') {
            $phase = '备份原引擎'
            Move-CoachEntry $app "$backup\BazaarCoach" -Folder
            $oldApp = $true
        }
        if ($Action -eq 'Install') {
            $phase = '启用新引擎'
            Move-CoachEntry "$stage\ready" $app -Folder
            $newApp = $true
            Assert-GameStopped
            if ((Get-Sha256 $bppDll) -ne $bppDigest) { throw 'BPP 在安装过程中发生更新，请稍后重试。' }
            $phase = '启用新 DLL'
            Move-CoachEntry "$stage\plugins\BazaarCoach.dll" $target
            $newDll = $true
            $phase = '最终文件校验'
            Assert-InstalledFiles $entries
            Assert-PluginFile $target $app
            Clear-EmptyStage $backup (!$oldDll)
            Write-Host '安装完成。通过 Steam 进入对局，默认按 F9 打开模拟。'
        } else {
            Write-Host '已移出 BazaarCoach。保留 BPP、配置和本机用户数据。'
        }
        if ($oldDll) { Write-Host "备份目录 $backup" }
    } catch {
        $reason = "[$phase] $($_.Exception.Message)"
        if (!$oldDll -and !$oldApp -and !$newDll -and !$newApp) {
            throw "$reason 原安装未改动。暂存目录 $backup"
        }
        try { Restore-CoachInstall }
        catch { throw "$reason $($_.Exception.Message)" }
        throw "$reason 已回滚并核实原安装状态。暂存目录 $backup"
    }
}

$resolver = $null
try {
    if (![Environment]::Is64BitOperatingSystem -or $env:OS -ne 'Windows_NT' -or
        ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64')) {
        throw '当前版本仅支持 Windows x64。'
    }
    $gameRoot = Resolve-GameDirectory
    Write-Host "The Bazaar  $gameRoot"
    $managed = "$gameRoot\TheBazaar_Data\Managed"
    $bep = "$gameRoot\BepInEx"
    $plugins = "$bep\plugins"
    $target = "$plugins\BazaarCoach.dll"
    $app = "$bep\BazaarCoach"
    if (![IO.Directory]::Exists($plugins)) { throw '缺少 BepInEx\plugins，请先安装 BPP 并正常启动一次游戏。' }
    Assert-LocalDirectory $plugins
    Invoke-Installation
} catch {
    Write-Host "[失败] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    if ($null -ne $resolver) { $resolver.Dispose() }
}
exit 0
