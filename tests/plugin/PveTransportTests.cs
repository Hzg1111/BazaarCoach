using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using Newtonsoft.Json.Linq;

public static class PveTransportTests
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    private static JObject Wait(PveTransport pipe, string status, int timeout = 8000, bool first = false)
    {
        var deadline = Stopwatch.StartNew();
        JObject last = null;
        while (deadline.ElapsedMilliseconds < timeout)
        {
            last = pipe.TakeLatest() ?? last;
            if ((string)last?["status"] == status) return last;
            if (first && last != null) throw new InvalidOperationException("Unexpected first packet " + last);
            Thread.Sleep(10);
        }
        throw new TimeoutException($"Expected {status}, last packet {last}");
    }

    private static void InWorkspace(Action<string, string> test)
    {
        var id = Guid.NewGuid().ToString("N");
        var folder = Path.Combine(Path.GetTempPath(), "Coach 模拟 " + id);
        Directory.CreateDirectory(folder);
        try { test(folder, @"Local\Coach.PveTests." + id); }
        finally
        {
            foreach (var file in Directory.GetFiles(folder, "*", SearchOption.AllDirectories))
                File.Delete(file);
            foreach (var path in Directory.GetDirectories(folder, "*", SearchOption.AllDirectories)
                                          .OrderByDescending(s => s.Length))
                Directory.Delete(path, false);
            Directory.Delete(folder, false);
        }
    }

    public static void Run(string source, string python)
    {
        TestView(false);
        TestView(true);
        TestReportPage();
        TestBoardPages();
        InWorkspace((root, owner) =>
        {
            var host = Path.Combine(root, "BepInEx");
            var user = Path.Combine(root, "用户目录");
            var package = new RuntimePaths(host, user);
            var paths = new RuntimePaths(host, user, python);
            var version = Path.Combine(paths.Root, "VERSION");
            var session = Guid.NewGuid().ToString("N");
            var log = Path.Combine(paths.Engine, "events.txt");
            Check(paths.Snapshot == Path.Combine(user, "BazaarCoach", "live", "snapshot.json"),
                  "Snapshot must be in the user profile");
            Check(package.Python == Path.Combine(host, "BazaarCoach", "runtime", "python", "python.exe") &&
                  paths.Shell == Path.Combine(host, "BazaarCoach", "runtime", "pwsh", "pwsh.exe"),
                  "Portable runtime paths");
            Check(package.Problem()?.Contains("完整") == true, "Missing distribution");
            Directory.CreateDirectory(Path.Combine(paths.Engine, "battle"));
            File.WriteAllText(version, "0.1.2");
            Check(package.Problem()?.Contains("版本") == true, "Version mismatch");
            File.WriteAllText(version, RuntimePaths.Version + "\n");
            Check(package.Problem()?.Contains("Python") == true, "Missing portable Python");
            Check(paths.Problem()?.Contains("PowerShell") == true, "Missing portable PowerShell");
            Directory.CreateDirectory(Path.GetDirectoryName(paths.Shell));
            File.WriteAllText(paths.Shell, "fixture");
            File.WriteAllText(Path.Combine(paths.Engine, "battle", "CoachBattle.dll"), "fixture");
            var pipe = new PveTransport(paths, session, owner);
            try
            {
                var issue = Wait(pipe, "error");
                Check(((string)issue["message"]).Contains("引擎"), "Missing script");
                File.WriteAllText(paths.Script, source);
                Check(paths.Problem() == null, "Complete distribution rejected");
                pipe.Stop(3000);
                pipe = new PveTransport(paths, session, owner);
                var info = Wait(pipe, "info");
                Check((string)info["key"] == "事件42", "UTF8 startup message");
                Check((string)info["session"] == session && (string)info["snapshot"] == paths.Snapshot,
                      "Snapshot path or session did not reach the child");
                Check(pipe.TakeLatest() == null, "A message was returned twice");
                var duplicate = new PveTransport(paths, session, owner);
                try { Wait(duplicate, "error"); }
                finally { duplicate.Stop(4000); }
                Check(File.ReadAllLines(log).SequenceEqual(new[] { "start" }), "Duplicate child");
                pipe.RequestRefresh("x\nstop");
                pipe.RequestRefresh((string)info["key"]);
                var result = Wait(pipe, "ready");
                Check((string)result["message"] == "三只野怪", "UTF8 response");
                Check(File.ReadAllLines(log).SequenceEqual(new[] { "start", "refresh 事件42" }),
                      "Unexpected or automatic command");
                pipe.RequestRefresh((string)info["key"],3250,4);
                var threshold=Wait(pipe, "ready");
                Check((int)threshold["targetHp"] == 3250 && (int)threshold["targetRequest"] == 4,
                      "Lost training HP or request number in transit");
                var parsed = new PveView();
                parsed.Receive(threshold);
                Check(parsed.ReportId == 2 && parsed.ShowMessage && parsed.Current.Explain &&
                      parsed.Current.ReasonCode == "uncertain", "Structured report fields lost in transit");
                foreach(int limit in PveView.Limits)
                {
                    pipe.RequestRefresh((string)info["key"],limit:limit);
                    var response=Wait(pipe,"ready");
                    Check((int)response["limit"]==limit && response["targetHp"]==null,
                          "Search limit was interpreted as training HP");
                }
                pipe.RequestRefresh("事件42",reviewRow:3,reportId:7);
                var review=Wait(pipe,"ready");
                Check((int)review["reportId"]==8 && (int)review["focus"]==3,
                      "The selected row and its report must travel together");
                pipe.RequestRefresh("crash");
                Wait(pipe, "error");
                pipe.Stop(3000);
                pipe = new PveTransport(paths, session, owner);
                var restarted = Wait(pipe, "info");
                Check((int)restarted["pid"] != (int)info["pid"], "No crash recovery");
                pipe.RequestRefresh("invalid");
                Wait(pipe, "error");
                pipe.Stop(3000);
                pipe = new PveTransport(paths, session, owner);
                Wait(pipe, "info");
                pipe.RequestRefresh("slow");
                Wait(pipe, "running");
                var timer = Stopwatch.StartNew();
                pipe.Stop(0);
                Check(timer.ElapsedMilliseconds < 300, "Stop blocked on child");
                Console.WriteLine("Stop(0) during busy child returned in {0:F2} ms", timer.Elapsed.TotalMilliseconds);
            }
            finally { pipe.Stop(5000); }
            var events = File.ReadAllLines(log);
            Check(events.Last() == "stop" && events.Count(s => s == "refresh crash") == 1 &&
                  events.Count(s => s == "start") == 3,
                  "Missing graceful stop or replayed command");
            Console.WriteLine("PveTransport checks passed");
        });
    }

    private static void TestReportPage()
    {
        var input = JObject.Parse(@"{
          'run':{'day':1,'hour':2},'state':{'name':'Choice','selection':['a'],'encounter_id':'shop'},
          'player':{'hero':'Vanessa','attributes':{'Gold':2}},
          'cards':[{'id':'a','type':'CombatEncounter','template':'wolf'},
                   {'id':'item','socket':'Socket_1'}, {'id':'item2','socket':'Socket_3'}]}");
        Check(ReportPage.Bind(new JObject()) == null, "Empty click reserved for next page");
        var next = (JObject)input.DeepClone();
        ((JArray)next["cards"]).RemoveAt(0);
        Check(ReportPage.Bind(next) == null, "Incomplete click reserved for next page");
        var page = ReportPage.Bind(input);
        Check(!page.SameBoard(input), "Click was treated as a completed simulation");
        page.BeginRead(input);
        Check(page.ConfirmRead((JObject)input.DeepClone()) && !page.SameBoard(input),
              "Confirmed input was treated as a completed simulation");
        page.Observe(input);
        page.Commit(1);
        Check(!page.Changed && page.SameBoard((JObject)input.DeepClone()), "Reopened snapshot lost the completed report");
        var moved = (JObject)input.DeepClone();
        moved["cards"][1]["socket"] = "Socket_0";
        Check(page.Matches(moved) && !page.SameBoard(moved), "Changed slots reused a fresh report");
        page.BeginRead(moved);
        var settled = (JObject)moved.DeepClone();
        settled["cards"][1]["attributes"] = new JObject { {"CritChance",58}, {"PercentCooldownReduction",13} };
        Check(!page.ConfirmRead(settled) && page.Reading, "Calibrated before a moved card's stats arrived");
        Check(page.ConfirmRead((JObject)settled.DeepClone()) && !page.Reading, "Stable read never completed");
        Check(!page.ConfirmRead(settled), "Dragging alone scheduled another calculation");
        page.Observe(settled);
        page.Commit(0);
        page.Commit(1);
        Check(page.Changed && !page.SameBoard(settled) && page.SameBoard(input),
              "A pending or failed refresh overwrote the last successful board");
        page.Commit(2);
        Check(!page.Changed && page.SameBoard(settled) && !page.SameBoard(moved) && !page.SameBoard(input),
              "Committed snapshot ignored a socket or aura change");
        var restored = (JObject)moved.DeepClone();
        restored["cards"][1]["attributes"] = settled["cards"][1]["attributes"].DeepClone();
        Check(page.SameBoard(restored), "Returning to the same slots and attributes stayed stale");
        page.BeginRead(input);
        Check(!page.ConfirmRead(new JObject()), "Read leaked into a different event");
        next = (JObject)input.DeepClone();
        next["cards"][1]["socket"] = "Socket_5";
        ((JArray)next["cards"]).RemoveAt(2);
        next["player"]["attributes"]["Gold"] = 4;
        Check(page.Matches(next), "Sale or movement closed this page");
        next["run"]["hour"] = 3;
        Check(!page.Matches(next), "Slow launch may target next hour");
        next["run"]["hour"] = 2;
        next["cards"][0]["template"] = "different";
        Check(!page.Matches(next), "Reused instance changed monster");
        next["cards"][0]["template"] = "wolf";
        next["state"]["encounter_id"] = "other";
        Check(!page.Matches(next), "Refresh may target a different encounter");
        Check(!page.Matches(new JObject()), "Battle retained a choice request");
        Console.WriteLine("Click binding and page transitions passed");
    }

    private static void TestBoardPages()
    {
        var reader = new BoardPages();
        Func<string,float> width = s => s.Sum(c => c < 128 ? 8f : 16f);
        string ten = string.Join(" ",Enumerable.Range(0,10).Select(i=>i+"·远洋巡航舰(仓"+i+")"));
        string moves = "下 远洋巡航舰(场0)、The Captain's Instruments (场2)  →  上 " +
                       "神奇的长名称(仓3)、" + new string('M',95) + " (仓4)";
        string english = string.Join(" ",Enumerable.Range(0,10).Select(i=>i+"·The Mighty Sailor (Stash "+i+")"));
        foreach (string example in new[]{ten,moves+"\n"+english})
        {
            reader.Set(example,2f,384f,width);
            Check(reader.Page==0, "New choice didn't start at page one");
            if (example.Contains("Captain")) Check(reader.Count>1, "Missing navigation for a long plan");
            string joined="";
            for(int p=0;p<reader.Count;p++)
            {
                Check(reader.Page==p,"Skipping reader page");
                for(int i=0;i<BoardPages.Capacity;i++)
                {
                    string line = reader.Line(i);
                    Check(width(line)<=384, "Reader line overflow");
                    joined+=line;
                }
                reader.Turn(1);
            }
            Check(joined==example.Replace("\n",""), "Lost a slot, swap, or part of a long name");
            reader.Set(example,2f,384f,width);
            Check(reader.Page==reader.Count-1, "Heartbeat lost current page");
            reader.Turn(-100);
            Check(reader.Page==0, "Backward navigation failed");
        }
        Console.WriteLine("Complete Chinese/English boards and inventory moves passed");
    }

    private static void TestView(bool formation)
    {
        var ui = new PveView();
        var packet = new JObject
        {
            ["key"] = "one", ["status"] = "info", ["mode"] = formation ? "formation" : "pve",
            ["rows"] = new JArray(new JObject { ["index"] = 1 },
                                  new JObject { ["index"] = 2, ["recommended"] = formation },
                                  new JObject { ["index"] = 3, ["win"] = 75.0 })
        };
        Check(ui.Receive(packet) == "one" && ui.Current.Number == (formation ? 1 : 3),
              "Initial page must grant a single manual request");
        if (!formation) Check(ui.Current.HealthLabel(ui.Busy).Contains("计算中"), "No base health while waiting");
        packet["rows"][2]["hp"] = 5760;
        packet["rows"][2]["preset_hp"] = 2550;
        packet["status"] = "ready";
        packet["samples"] = 16;
        Check(ui.Receive(packet) == null && ui.Current.Number == (formation ? 2 : 3),
              "Failed to highlight the appropriate row");
        if (!formation) Check(ui.Current.Rate(false) == "75%", "Invalid win rate");
        if (!formation) Check(ui.Current.HealthLabel(ui.Busy)=="开战生命  5760", "Wrong opening HP on HUD");
        ui.Selected = 0;
        packet["stale"] = true;
        Check(ui.Receive(packet) == null && ui.Stale && ui.Selected == 0 && ui.Samples == 16,
              "Changed board should retain the previous report");
        packet["key"] = "two";
        packet["status"] = "info";
        Check(ui.Receive(packet) == null, "Replayed click on next event");
    }
}
