using System;
using System.Diagnostics;
using System.Text;
using System.Threading;
using Newtonsoft.Json.Linq;

// No Unity calls. One background supervisor owns the child process and all
// writes. Pipe readers publish only complete messages to the game's UI.
internal sealed class PveTransport
{
    private const string Owner = @"Local\BazaarCoach.PveBridge";
    private static readonly Encoding Utf8 = new UTF8Encoding(false);
    private readonly RuntimePaths paths;
    private readonly string owner, session;
    private readonly object gate = new object();
    private readonly Thread worker;
    private JObject latest;
    private Process active;
    private volatile bool stopping;
    private bool received, closed;
    private string refresh;

    internal PveTransport(RuntimePaths paths, string session, string owner = Owner)
    {
        Guid parsed;
        if (!Guid.TryParseExact(session, "N", out parsed))
            throw new ArgumentException("Invalid panel session");
        this.session = session;
        this.paths = paths;
        this.owner = owner;
        worker = new Thread(Supervise) { IsBackground = true, Name = "Coach PvE bridge" };
        worker.Start();
    }

    internal JObject TakeLatest()
    {
        return Interlocked.Exchange(ref latest, null);
    }

    internal void RequestRefresh(string key, int targetHp = 0, int targetRequest = 0, int limit = 0,
                                 int reviewRow = 0, int reportId = 0)
    {
        lock (gate)
        {
            if (stopping || active == null || closed) return;
            if (string.IsNullOrEmpty(key) || key.Length > 256) return;
            foreach (char c in key) if (char.IsWhiteSpace(c) || char.IsControl(c)) return;
            if(limit!=0 && (targetHp!=0 || Array.IndexOf(PveView.Limits,limit)<0)) return;
            if((reviewRow!=0 || reportId!=0) && (reviewRow<1 || reviewRow>3 ||
               reportId<1 || reportId>999999999 || limit!=0 || targetHp!=0 || targetRequest!=0)) return;
            refresh = targetHp > 0 ? key+" "+targetHp.ToString(System.Globalization.CultureInfo.InvariantCulture) : key;
            if(reviewRow>0) refresh+=string.Format(System.Globalization.CultureInfo.InvariantCulture,
                " review={0}:{1}",reportId,reviewRow);
            if(limit>0) refresh += " limit="+limit.ToString(System.Globalization.CultureInfo.InvariantCulture);
            if(targetHp > 0 && targetRequest > 0)
                refresh += " "+targetRequest.ToString(System.Globalization.CultureInfo.InvariantCulture);
            Monitor.Pulse(gate);
        }
    }

    internal void Stop(int timeoutMs)
    {
        lock (gate)
        {
            stopping = true;
            Monitor.Pulse(gate);
        }
        worker.Join(Math.Max(0, timeoutMs));
    }

    private void Supervise()
    {
        string reason = "对战服务已断开，请重试或检查安装。";
        try
        {
            using (var lease = new Mutex(false, owner))
            {
                bool acquired;
                // A previous window can still be draining after Stop(0).
                try { acquired = lease.WaitOne(1800); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) reason = "对战服务仍在运行，请稍后重试。";
                else
                {
                    try
                    {
                        string problem = paths.Problem();
                        if (problem != null) reason = problem;
                        else if (!stopping) Serve();
                    }
                    finally { lease.ReleaseMutex(); }
                }
            }
        }
        catch (TimeoutException) { reason = "对战服务启动超时，请重试。"; }
        catch (Exception ex) { reason = "对战服务启动失败，请检查安装 (" + ex.GetType().Name + ")"; }
        if (stopping) return;
        // A fresh user click opens a new transport. Never relaunch in the
        // background or replay an old request after a crash or missing file.
        Interlocked.Exchange(ref latest, new JObject(
            new JProperty("status", "error"), new JProperty("key", ""),
            new JProperty("rows", new JArray()), new JProperty("message", reason)));
    }

    private ProcessStartInfo StartInfo()
    {
        // Neither the shell nor a system-wide Python installation is involved.
        var start = new ProcessStartInfo {
            FileName = paths.Python, WorkingDirectory = paths.Engine,
            Arguments = "-E -s -B -u -X utf8 \"" + paths.Script + "\" --stdio --session " + session,
            CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden, UseShellExecute = false,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Utf8, StandardErrorEncoding = Utf8
        };
        start.EnvironmentVariables["BAZAARCOACH_SNAPSHOT"] = paths.Snapshot;
        return start;
    }

    private void Serve()
    {
        using (var child = new Process { StartInfo = StartInfo() })
        {
            child.OutputDataReceived += OnLine;
            // Drain diagnostics separately. Only protocol messages can reach the UI.
            child.ErrorDataReceived += delegate { };
            if (stopping || !child.Start()) return;
            try
            {
                lock (gate)
                {
                    active = child;
                    closed = received = false;
                }
                child.BeginErrorReadLine();
                child.BeginOutputReadLine();
                var boot = Stopwatch.StartNew();
                while (!stopping)
                {
                    string command = null;
                    lock (gate)
                    {
                        if (!stopping && !closed && refresh == null)
                            Monitor.Wait(gate, 5000);
                        if (stopping || closed) break;
                        if (!received && boot.ElapsedMilliseconds >= 20000) throw new TimeoutException();
                        if (refresh != null)
                        {
                            command = "refresh " + refresh;
                            refresh = null;
                        }
                    }
                    if (child.HasExited) break;
                    if (command != null) Send(child, command);
                }
            }
            finally
            {
                lock (gate)
                {
                    active = null;
                    refresh = null; // Never replay a request on the next page or process.
                }
                EndChild(child);
            }
        }
    }

    private void OnLine(object sender, DataReceivedEventArgs args)
    {
        JObject packet = null;
        if (args.Data != null && args.Data.Length <= 1024 * 1024)
        {
            try { packet = JObject.Parse(args.Data); }
            catch (Exception) { /* An invalid wire message ends this session. */ }
        }
        lock (gate)
        {
            if (stopping || active != sender || closed) return;
            if (packet == null || packet["status"] == null || packet["status"].Type != JTokenType.String)
            {
                closed = true;
                Monitor.Pulse(gate);
                return;
            }
            received = true;
            Interlocked.Exchange(ref latest, packet);
        }
    }

    private static void Send(Process child, string command)
    {
        // Mono's default StandardInput encoding depends on the system locale.
        byte[] bytes = Utf8.GetBytes(command + "\n");
        var stream = child.StandardInput.BaseStream;
        stream.Write(bytes, 0, bytes.Length);
        stream.Flush();
    }

    private static void EndChild(Process child)
    {
        try { if (!child.HasExited) Send(child, "stop"); }
        catch (Exception) { /* It may already have closed its pipe. */ }
        try { child.StandardInput.Close(); }
        catch (Exception) { }
        // Only the process created here can be terminated, and only on this
        // background thread. If the game exits first the bridge observes EOF.
        if (!child.WaitForExit(1500))
        {
            child.Kill();
            child.WaitForExit(1000);
        }
    }
}
