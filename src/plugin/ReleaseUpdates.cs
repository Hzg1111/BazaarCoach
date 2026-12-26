using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Newtonsoft.Json.Linq;

// Only Poll touches the HUD. The network client is separate from the simulator,
// and is only launched on demand or once at startup when explicitly enabled.
internal sealed class ReleaseUpdates
{
    private readonly RuntimePaths paths;
    private readonly Action<bool> savePreference;
    private readonly Action<string> savePending;
    private string message = "检查 BazaarCoach 正式版更新。";
    private string version, sha;
    private bool notify, busy, queued, dirty = true;
    private float checkAt;
    private JObject result;

    internal ReleaseUpdates(RuntimePaths paths, bool auto, float now, string pending,
                            Action<bool> preference, Action<string> remember)
    {
        this.paths = paths;
        notify = auto;
        savePreference = preference;
        savePending = remember;
        checkAt = auto ? now + 12f : -1f;
        Version target;
        if (Version.TryParse(pending, out target) && target > new Version(RuntimePaths.Version))
            message = "上次更新未完成。请重新检查更新。";
    }

    internal void Bind(PveHud hud)
    {
        hud.BindUpdates(() => Begin(false), () => Begin(true), () => {
            notify = !notify;
            if (!notify) checkAt = -1f;
            dirty = true;
            savePreference(notify);
        });
        dirty = true;
    }

    private void Begin(bool install)
    {
        if (busy || queued || install != (version != null)) return;
        checkAt = -1f;
        busy = dirty = true;
        message = install ? "正在下载并校验 v" + version + "。\n请等下载完成再退出游戏。" : "正在检查更新…";
        var args = install ? " " + version + " " + sha : "";
        var worker = new Thread(() => {
            JObject reply;
            try { reply = Run(args); }
            catch { reply = new JObject { ["status"] = "error" }; }
            Interlocked.Exchange(ref result, reply);
        }) { Name = "Coach release check", IsBackground = true };
        worker.Start();
    }

    private JObject Run(string args)
    {
        if (args.Length > 0)
            using (var self = Process.GetCurrentProcess()) args += " " + self.Id;
        var start = new ProcessStartInfo {
            FileName = paths.Python, WorkingDirectory = paths.Engine,
            Arguments = "-I -B -X utf8 \"" + Path.Combine(paths.Engine,"release_update.py") +
                        "\" " + RuntimePaths.Version + args,
            CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden, UseShellExecute = false,
            RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8
        };
        using (var proc = Process.Start(start))
        {
            // The child returns one small JSON record and never writes progress to stdout.
            if (!proc.WaitForExit(args.Length > 0 ? 900000 : 25000))
            {
                proc.Kill();
                throw new TimeoutException();
            }
            return JObject.Parse(proc.StandardOutput.ReadToEnd());
        }
    }

    private void Receive(JObject reply)
    {
        string previous = version;
        busy = false;
        dirty = true;
        version = sha = null;
        switch ((string)reply["status"])
        {
            case "available":
                string candidate = (string)reply["version"] ?? "";
                string hash = (string)reply["sha"] ?? "";
                Version target;
                if (!Regex.IsMatch(candidate, @"\A[0-9]{1,5}(\.[0-9]{1,5}){2}\z") ||
                    !Version.TryParse(candidate, out target) || target <= new Version(RuntimePaths.Version) ||
                    !Regex.IsMatch(hash, @"\A[0-9a-f]{64}\z")) goto case "invalid";
                version = candidate;
                sha = hash;
                message = "发现新版 v" + version + "  ·  " +
                    Math.Ceiling((double)reply["size"]/1048576) + " MB\n现在下载，退出游戏后安装。";
                break;
            case "current": message = "暂无更新。"; break;
            case "queued":
                queued = true;
                message = "v" + previous + " 已下载并校验。\n退出游戏后请等约 30 秒再启动。";
                savePending(previous);
                break;
            case "limited": message = "检查次数过多，请稍后重试。"; break;
            case "changed": message = "发布版本已变更，请重新检查。"; break;
            case "invalid": message = "发布包校验未通过，请稍后重试。"; break;
            case "download_error": message = "下载或准备安装失败，请检查网络和可用空间后重试。"; break;
            default: message = "暂时无法检查更新，请稍后重试。"; break;
        }
    }

    internal void Poll(PveHud hud, float now)
    {
        if (checkAt >= 0 && now >= checkAt) Begin(false);
        if (busy)
        {
            var reply = Interlocked.Exchange(ref result, null);
            if (reply != null) Receive(reply);
        }
        if (!dirty || hud == null) return;
        var button = queued ? "等待退出游戏" : busy ? (version != null ? "下载中…" : "检查中…")
            : version != null ? "下载 v" + version + "，退出后安装" : "检查更新";
        hud.ShowUpdates(message, button, version != null, busy || queued, notify, version != null);
        dirty = false;
    }
}
