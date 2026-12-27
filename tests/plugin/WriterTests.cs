using System;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Threading;
using Newtonsoft.Json.Linq;

// Compiled alongside the real writer, without loading any Unity assemblies.
public static class WriterTests
{
    const int TimeoutMs = 5000;
    const long Start = 1700000000000L;

    static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    static JObject Frame(int n)
    {
        return new JObject { ["source"] = "coach_snapshot", ["frame"] = n };
    }

    static JObject Take(BlockingCollection<string> log)
    {
        Check(log.TryTake(out var json, TimeoutMs), "No snapshot arrived");
        return JObject.Parse(json);
    }

    static void Verify(JObject result, int frame, long timestamp, long seq)
    {
        Check((int?)result["frame"] == frame, "Unexpected frame or stale snapshot");
        Check((long?)result["t"] == timestamp, "Expected capture timestamp");
        Check((long?)result["seq"] == seq, "Unexpected sequence");
        Check(!string.IsNullOrEmpty((string)result["session"]), "No session");
    }

    static void Heartbeat(int delay)
    {
        using var log = new BlockingCollection<string>();
        var writer = new SnapshotWriter("unused", (p, json) => log.Add(json));
        try
        {
            writer.Post(Frame(1), Start);
            var first = Take(log);
            Verify(first, 1, Start, 1);
            writer.Post(Frame(1), Start + delay);
            writer.Stop(TimeoutMs); // Drain pending work, including a possible heartbeat.
            if (delay >= 5000)
            {
                var next = Take(log);
                Verify(next, 1, Start + delay, 1);
                Check((string)first["session"] == (string)next["session"], "Session changed");
            }
            Check(log.Count == 0, "Duplicate within the heartbeat interval");
        }
        finally { writer.Stop(TimeoutMs); }
    }

    static void NewRequestOnSameBoard()
    {
        using var log = new BlockingCollection<string>();
        var writer = new SnapshotWriter("memory", (path, value) => log.Add(value));
        try
        {
            long first = writer.Post(Frame(1), Start, "session-a");
            var a = Take(log);
            long second = writer.Post(Frame(1), Start + 1, "session-b");
            var b = Take(log);
            long same = writer.Post(Frame(1), Start + 2, "session-b");
            writer.Stop(TimeoutMs);
            Check((string)a["session"]=="session-a" && (string)b["session"]=="session-b",
                  "Stale session survived closing and reopening on an identical board");
            Check(first<second && second<same && writer.Published==same, "Missing publication barrier");
            Check(log.Count==0,"Duplicate update written before heartbeat");
        }
        finally { writer.Stop(TimeoutMs); }
    }

    static void SlowDisk()
    {
        const int Burst = 3000;
        using var log = new BlockingCollection<string>();
        using var gate = new ManualResetEventSlim(false);
        int worker = 0;
        var writer = new SnapshotWriter("unused", (p, json) =>
        {
            worker = Thread.CurrentThread.ManagedThreadId;
            log.Add(json);
            gate.Wait(TimeoutMs);
        });
        try
        {
            writer.Post(Frame(0), Start);
            Verify(Take(log), 0, Start, 1);
            Check(worker != Thread.CurrentThread.ManagedThreadId, "Disk work on producer thread");
            var sw = Stopwatch.StartNew();
            for (int i = 1; i <= Burst; i++) writer.Post(Frame(i), Start + i);
            sw.Stop();
            Check(sw.ElapsedMilliseconds < TimeoutMs / 2, "Posting blocked on disk");
            Check(log.Count == 0, "Another write started before the first finished");
            gate.Set();
            Verify(Take(log), Burst, Start + Burst, 2);
            writer.Post(new JObject(), Start + Burst + 1);
            writer.Stop(TimeoutMs);
            var last = Take(log);
            Check(last["frame"] == null && last["source"] == null &&
                  (long)last["seq"] == 3, "Final idle snapshot was lost");
            Check(log.Count == 0, "Unexpected backlog");
            Console.WriteLine("Blocked disk: {0} posts in {1:F2} ms, only newest pending frame written",
                              Burst, sw.Elapsed.TotalMilliseconds);
        }
        finally { gate.Set(); writer.Stop(TimeoutMs); }
    }

    static void BoundedStop()
    {
        using var started = new ManualResetEventSlim(false);
        using var gate = new ManualResetEventSlim(false);
        using var finished = new ManualResetEventSlim(false);
        var writer = new SnapshotWriter("unused", (p, json) =>
        {
            started.Set();
            gate.Wait(TimeoutMs);
            finished.Set();
        });
        try
        {
            writer.Post(Frame(1), Start);
            Check(started.Wait(TimeoutMs), "Writer did not start");
            var sw = Stopwatch.StartNew();
            writer.Stop(20);
            sw.Stop();
            Check(sw.ElapsedMilliseconds < 1000 && !finished.IsSet, "Unbounded shutdown");
            Console.WriteLine("Blocked disk: Stop(20) returned in {0:F2} ms", sw.Elapsed.TotalMilliseconds);
        }
        finally { gate.Set(); writer.Stop(TimeoutMs); }
        Check(finished.Wait(TimeoutMs), "Writer failed to finish after release");
    }

    static void Recovery()
    {
        using var failed = new ManualResetEventSlim(false);
        using var log = new BlockingCollection<string>();
        int attempts = 0;
        var writer = new SnapshotWriter("unused", (p, json) =>
        {
            if (++attempts == 2)
            {
                failed.Set();
                throw new IOException("Synthetic disk error");
            }
            log.Add(json);
        });
        try
        {
            writer.Post(Frame(1), Start);
            Verify(Take(log), 1, Start, 1);
            writer.Post(Frame(2), Start + 600);
            Check(failed.Wait(TimeoutMs), "Expected failed write");
            writer.Post(Frame(2), Start + 1200);
            Verify(Take(log), 2, Start + 1200, 2);
            Check(writer.TakeError() == nameof(IOException) && writer.TakeError() == null,
                  "The disk error should be surfaced once, without exception details");
            writer.Post(Frame(3), Start + 1800);
            Verify(Take(log), 3, Start + 1800, 3);
        }
        finally { writer.Stop(TimeoutMs); }
    }

    static T WithFileAccess<T>(Func<T> action, bool replacing = false)
    {
        // Use the normal test timeout for transient Windows sharing/lock
        // errors. Only a poll during replacement may retry a missing name.
        var wait = Stopwatch.StartNew();
        for (int i = 0; ; i++)
        {
            try
            {
                return action();
            }
            catch (IOException ex) when (wait.ElapsedMilliseconds < TimeoutMs &&
                   ((ex.HResult & 0xffff) == 32 || (ex.HResult & 0xffff) == 33 ||
                    (i < 2 && replacing && ex is FileNotFoundException)))
            {
                Thread.Sleep(i < 2 ? 2 : i < 8 ? 10 : 25);
            }
        }
    }

    static FileStream Open(string file, bool replacing = false)
    {
        return WithFileAccess(() => new FileStream(
            file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete), replacing);
    }

    static int Read(FileStream stream)
    {
        // A lock can also interrupt a read. Rewind the SAME handle, so the
        // old-handle assertion cannot accidentally read a newer file by name.
        string json = WithFileAccess(() =>
        {
            stream.Position = 0;
            using var reader = new StreamReader(stream, leaveOpen: true);
            return reader.ReadToEnd();
        });
        var data = JObject.Parse(json);
        int n = (int)data["frame"];
        Verify(data, n, Start + n, n + 1);
        Check((string)data["payload"] == new string((char)('A' + n % 26), 32768),
              "Torn snapshot payload");
        return n;
    }

    static void AtomicFiles()
    {
        const int Frames = 64;
        string dir = Path.Combine(Path.GetTempPath(), "CoachWriterTest-" + Guid.NewGuid().ToString("N"));
        string file = Path.Combine(dir, "snapshot.json");
        var writer = new SnapshotWriter(file);
        int reads = 0;
        try
        {
            for (int i = 0; i < Frames; ++i)
            {
                using var previous = i == 0 ? null : Open(file);
                var frame = Frame(i);
                frame["payload"] = new string((char)('A' + i % 26), 32768);
                long ticket = writer.Post(frame, Start + i);
                var timeout = Stopwatch.StartNew();
                int seen = i - 1;
                while (writer.Published < ticket)
                {
                    string failure = writer.TakeError();
                    Check(failure == null, $"Snapshot writer failed at frame {i}: {failure}");
                    Check(timeout.ElapsedMilliseconds < TimeoutMs, $"Frame {i} was not published");
                    if (i > 0 && seen < i)
                    {
                        using var current = Open(file, replacing: true);
                        seen = Read(current);
                        reads++;
                        Check(seen == i - 1 || seen == i, $"Unexpected frame {seen} during replacement {i}");
                    }
                    if (writer.Published < ticket) Thread.Sleep(1);
                }
                // Like the game, require a fresh open after the writer's publication barrier.
                using (var committed = Open(file))
                    Check(Read(committed) == i, $"Published frame {i} was not readable");
                reads++;
                if (previous != null)
                    Check(Read(previous) == i - 1, "Open file was overwritten in place");
            }
            writer.Stop(TimeoutMs);
            using (var final = Open(file))
                Check(Read(final) == Frames-1, "Missing final committed snapshot");
            Check(Directory.GetFiles(dir).Length == 1, "Temporary files left after shutdown");
            Console.WriteLine("Atomic files: {0} frames, {1} reads, {2} old handles intact",
                              Frames, reads, Frames - 1);
        }
        finally
        {
            writer.Stop(TimeoutMs);
            WithFileAccess(() =>
            {
                File.Delete(file);
                // A failed rename can leave this behind. Keep the original
                // assertion visible instead of failing on a nonempty folder.
                File.Delete(file + ".tmp");
                if (Directory.Exists(dir)) Directory.Delete(dir, false);
                return true;
            });
        }
    }

    public static void Run()
    {
        Heartbeat(4999);
        Heartbeat(5000);
        NewRequestOnSameBoard();
        SlowDisk();
        BoundedStop();
        Recovery();
        AtomicFiles();
        Console.WriteLine("SnapshotWriter: all checks passed");
    }
}
