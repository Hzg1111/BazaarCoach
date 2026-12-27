using System;
using System.Diagnostics;
using System.Globalization;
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
    private bool notify, busy, queued, retry, dirty = true;
    private float checkAt;
    private float progress = -1f;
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
        retry = false;
        progress = install ? 0f : -1f;
        message = install ? "正在选择下载源…\n准备下载 v" + version : "正在检查更新…";
        var args = install ? " " + version + " " + sha : "";
        var worker = new Thread(() => {
            JObject reply;
            try { reply = Run(args, install ? 900000 : 25000); }
            catch { reply = new JObject { ["status"] = install ? "download_error" : "error" }; }
            Interlocked.Exchange(ref result, reply);
        }) { Name = "Coach release check", IsBackground = true };
        worker.Start();
    }

    private JObject Run(string args, int timeoutMs)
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
            try { return ReadOutput(proc, timeoutMs); }
            finally
            {
                if (!proc.HasExited) proc.Kill();
            }
        }
    }

    // Drain stdout while the child runs. Only the newest complete progress
    // line is needed between HUD polls. A final reply always wins.
    private JObject ReadOutput(Process proc, int timeoutMs)
    {
        var elapsed = Stopwatch.StartNew();
        JObject final = null;
        string firstSource = null, activeSource = null;
        while (true)
        {
            int left = timeoutMs - (int)elapsed.ElapsedMilliseconds;
            if (left <= 0) throw new TimeoutException();
            var read = proc.StandardOutput.ReadLineAsync();
            if (!read.Wait(left)) throw new TimeoutException();
            if (read.Result == null) break;
            if (final != null) continue;
            var line = JObject.Parse(read.Result);
            if ((string)line["status"] == "progress")
            {
                // A failed connection and the first bytes from the other source
                // can both arrive between polls. Keep the switch visible.
                activeSource = (string)line["source"];
                if (firstSource == null) firstSource = activeSource;
                if (activeSource != firstSource) line["switched"] = true;
                Interlocked.Exchange(ref result, line);
            }
            else
            {
                // The manifest and the verified ZIP may come from different hosts.
                if (activeSource != null) line["source"] = activeSource;
                final = line;
            }
        }
        if (!proc.WaitForExit(Math.Max(0,timeoutMs-(int)elapsed.ElapsedMilliseconds)))
            throw new TimeoutException();
        if (proc.ExitCode != 0 || final == null) throw new InvalidDataException();
        return final;
    }

    private static string SourceName(JObject reply)
    {
        switch (reply["source"]?.ToString())
        {
            case "github": return "GitHub";
            case "cnb": return "国内 CNB";
            default: return "";
        }
    }

    private static string Megabytes(long bytes)
    {
        return (bytes/1048576.0).ToString("0.0", CultureInfo.InvariantCulture);
    }

    private void ShowProgress(JObject reply)
    {
        if (version == null) return;
        string source = SourceName(reply);
        string suffix = source.Length == 0 ? "" : "  ·  " + source;
        bool switched = (bool?)reply["switched"] == true;
        switch (reply["phase"]?.ToString())
        {
            case "connecting":
                progress = 0f;
                message = "正在连接下载源" + suffix +
                    (switched ? "\n已切换线路，重新下载 v" : "\n准备下载 v") + version;
                break;
            case "downloading":
                long received, size;
                if (!long.TryParse(reply["received"]?.ToString(), out received) ||
                    !long.TryParse(reply["size"]?.ToString(), out size) ||
                    size <= 0 || received < 0 || received > size) return;
                progress = Math.Min(.99f, (float)((double)received / size));
                int percent = Math.Min(99, (int)(100.0 * received / size));
                message = (switched ? "已切换至 " + source + "  ·  重新下载" : "正在下载 v" + version + suffix) + "\n" +
                    Megabytes(received) + " / " + Megabytes(size) + " MB  ·  " + percent + "%";
                break;
            case "verifying":
                progress = 1f;
                message = "正在校验安装包" + suffix + "\n已下载 100%";
                break;
            default: return;
        }
        dirty = true;
    }

    private void Receive(JObject reply)
    {
        string status = reply["status"]?.ToString();
        if (status == "progress")
        {
            ShowProgress(reply);
            return;
        }
        string previous = version;
        string source = SourceName(reply);
        progress = -1f;
        busy = false;
        dirty = true;
        if (previous != null && (status == "download_error" || status == "offline" || status == "limited"))
        {
            retry = true;
            message = status == "limited" ? "下载请求受限，请稍后重试。" :
                "下载或准备安装失败。\n请检查网络和磁盘空间后重试。";
            return;
        }
        version = sha = null;
        switch (status)
        {
            case "available":
                string candidate = reply["version"]?.ToString() ?? "";
                string hash = reply["sha"]?.ToString() ?? "";
                Version target;
                long size;
                if (!Regex.IsMatch(candidate, @"\A[0-9]{1,5}(\.[0-9]{1,5}){2}\z") ||
                    !Version.TryParse(candidate, out target) || target <= new Version(RuntimePaths.Version) ||
                    !long.TryParse(reply["size"]?.ToString(), out size) || size <= 0 ||
                    !Regex.IsMatch(hash, @"\A[0-9a-f]{64}\z")) goto case "invalid";
                version = candidate;
                sha = hash;
                message = "发现新版 v" + version + "  ·  " + Megabytes(size) + " MB\n" +
                    (source.Length == 0 ? "" : "版本信息来自 " + source + "，") + "下载时自动选源。";
                break;
            case "current": message = "暂无更新。"; break;
            case "queued":
                if (previous == null) goto case "invalid";
                queued = true;
                message = "v" + previous + " 已下载并校验" + (source.Length == 0 ? "" : "  ·  " + source) +
                    "\n退出游戏后请等约 30 秒再启动。";
                savePending(previous);
                break;
            case "limited": message = "检查次数过多，请稍后重试。"; break;
            case "changed": message = "发布版本已变更，请重新检查。"; break;
            case "invalid": message = "发布包校验未通过，请稍后重试。"; break;
            default: message = "检查更新失败，请稍后重试。"; break;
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
        var button = queued ? "等待退出游戏" : busy ? (version != null ? "完成前请勿退出游戏" : "检查中…")
            : retry ? "重新下载 v" + version
            : version != null ? "下载 v" + version + "，退出后安装" : "检查更新";
        hud.ShowUpdates(message, button, version != null, busy || queued, notify, version != null, progress);
        dirty = false;
    }
}
