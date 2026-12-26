using System;
using System.IO;
using System.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

// The game thread hands off a detached tree. This class holds no Unity objects
// and never calls Unity or BepInEx, even when a write fails.
internal sealed class SnapshotWriter
{
    private readonly object gate = new object();
    private readonly string file;
    private readonly Action<string, string> write;
    private readonly Thread thread;
    private readonly string session = Guid.NewGuid().ToString("N");
    private JObject pending;
    private string pendingSession, publishedSession;
    private long ticket, published;
    private long pendingMs;
    private bool stopping;
    private string error;

    // Only the writer touches these. Commit them after a successful rename.
    private JObject previous;
    private long sequence;
    private long lastWriteMs;

    internal SnapshotWriter(string file, Action<string, string> write = null)
    {
        this.file = file;
        this.write = write ?? WriteAtomically;
        thread = new Thread(Work) { IsBackground = true, Name = "Coach snapshot writer" };
        thread.Start();
    }

    // One slot, not a backlog. No serialization or file operations under gate.
    internal long Post(JObject snapshot, long capturedMs, string requestedSession = null)
    {
        lock (gate)
        {
            if (stopping) return 0;
            pending = snapshot;
            pendingSession = requestedSession ?? session;
            pendingMs = capturedMs;
            Monitor.Pulse(gate);
            return ++ticket;
        }
    }

    // Poll on the main thread instead of waiting for a slow disk.
    internal long Published { get { return Interlocked.Read(ref published); } }

    internal string TakeError()
    {
        return Interlocked.Exchange(ref error, null);
    }

    internal void Stop(int timeoutMs)
    {
        lock (gate)
        {
            stopping = true;
            Monitor.Pulse(gate);
        }
        thread.Join(timeoutMs);
    }

    private void Work()
    {
        bool warned = false;
        while (true)
        {
            JObject snapshot;
            string key;
            long capturedMs, number;
            lock (gate)
            {
                while (pending == null && !stopping) Monitor.Wait(gate);
                if (pending == null) return;
                snapshot = pending;
                key = pendingSession;
                number = ticket;
                capturedMs = pendingMs;
                pending = null;
            }
            try
            {
                Publish(snapshot, capturedMs, key);
                Interlocked.Exchange(ref published, number);
                warned = false;
            }
            catch (Exception ex)
            {
                // The next capture retries the latest state, never an older page.
                if (!warned) Interlocked.Exchange(ref error, ex.GetType().Name);
                warned = true;
            }
        }
    }

    private void Publish(JObject snapshot, long capturedMs, string key)
    {
        bool changed = key != publishedSession || !JToken.DeepEquals(previous, snapshot);
        long age = capturedMs - lastWriteMs;
        if (!changed && age >= 0 && age < 5000) return;

        var output = (JObject)snapshot.DeepClone();
        output["session"] = key;
        output["seq"] = changed ? sequence + 1 : sequence;
        // A slow disk must never make an old capture appear fresh.
        output["t"] = capturedMs;
        write(file, output.ToString(Formatting.None));
        publishedSession = key;
        if (changed) ++sequence;
        previous = snapshot;
        lastWriteMs = capturedMs;
    }

    private static void WriteAtomically(string file, string contents)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(file));
        string tmp = file + ".tmp";
        File.WriteAllText(tmp, contents);
        for (int attempt = 0; ; ++attempt)
        {
            try
            {
                if (File.Exists(file)) File.Replace(tmp, file, null);
                else File.Move(tmp, file);
                return;
            }
            catch (IOException ex)
            {
                // A reader can be finishing an open without delete sharing.
                // Retry only that short conflict and only on this worker.
                int code = ex.HResult & 0xffff;
                if ((code != 32 && code != 33) || attempt == 2) throw;
                Thread.Sleep(attempt == 0 ? 4 : 12);
            }
        }
    }
}
