using System;
using System.IO;

// Keep the portable runtime outside the BepInEx plugin scanner. All paths are
// anchored to folders provided by the host, never the working directory or PATH.
internal sealed class RuntimePaths
{
    internal const string Version = "2.1.3";
    internal readonly string Root, Engine, Script, Python, Shell, Snapshot;

    internal RuntimePaths(string bepInEx, string appData, string testPython = null)
    {
        if (string.IsNullOrEmpty(bepInEx) || string.IsNullOrEmpty(appData))
            throw new InvalidOperationException("Missing host or profile directory");
        Root = Path.Combine(bepInEx, "BazaarCoach");
        Engine = Path.Combine(Root, "engine");
        Script = Path.Combine(Engine, "pve_bridge.py");
        Python = testPython ?? Path.Combine(Root, "runtime", "python", "python.exe");
        Shell = Path.Combine(Root, "runtime", "pwsh", "pwsh.exe");
        Snapshot = Path.Combine(appData, "BazaarCoach", "live", "snapshot.json");
    }

    // Only the supervisor thread may check the disk. Messages are safe for
    // display without appending exception text or exposing personal directories.
    internal string Problem()
    {
        var version = Path.Combine(Root, "VERSION");
        if (!File.Exists(version))
            return "未找到配套文件。请安装完整的 BazaarCoach 发布包。";
        if (File.ReadAllText(version).Trim() != Version)
            return "插件与模拟器版本不一致，请重新安装 " + Version + " 完整包。";
        if (!File.Exists(Python))
            return "缺少内置 Python，请重新安装完整包。";
        if (!File.Exists(Shell))
            return "缺少内置 PowerShell，请重新安装完整包。";
        if (!File.Exists(Script) || !File.Exists(Path.Combine(Engine, "battle", "CoachBattle.dll")))
            return "缺少对战引擎文件，请重新安装完整包。";
        return null;
    }
}
