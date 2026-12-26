using System;
using System.Globalization;
using Newtonsoft.Json.Linq;

// Presentation and one-shot intent. No Unity references or I/O.
internal sealed class PveView
{
    internal sealed class Row
    {
        internal int Number, Health, Samples, Wins;
        internal string HealthLabel(bool busy)
        {
            return Health > 0 ? "开战生命  " + Health : busy ? "开战生命  计算中…" : "开战生命  未核实";
        }
        internal double Win, Best;
        internal string Name, Board, Reason, Estimate;
        internal bool Recommended;
        internal double Damage, Seconds;
        internal int Kills;
        internal string Metric, Moves;
        internal bool Better { get { return Win >= 0 && Best > Win && Board.Length > 0; } }
        internal string Rate(bool recommended)
        {
            double value = recommended && Better ? Best : Win;
            return value < 0 ? "—" : value.ToString("0.#", CultureInfo.InvariantCulture) + "%";
        }
        internal string DamageLabel
        {
            get { return Damage >= 0 ? Damage.ToString("0.#", CultureInfo.InvariantCulture) : "—"; }
        }
        internal string KillTime
        {
            get
            {
                if (Seconds >= 0 && Kills > 0) return Seconds.ToString("0.##", CultureInfo.InvariantCulture) + " 秒";
                return Damage >= 0 && Kills == 0 ? "未击杀" : "—";
            }
        }
    }

    internal string Status = "opening", Key = "", Message = "";
    internal bool Stale;
    internal int Day, Samples, Tested, Selected, Count, TargetHp;
    internal bool IsFormation { get; private set; }
    internal readonly Row[] Rows = new Row[3];
    internal Row Current { get { return Rows[Selected]; } }
    internal bool Busy { get { return Status == "running" || Status == "opening"; } }
    internal bool IsPage { get { return Key.Length != 0 && Count > 0; } }
    internal bool CanFold { get { return Status == "idle" || (Status == "ready" && !Stale && Samples >= 64); } }
    private bool armed = true;

    internal void Disarm() { armed = false; }

    // A click grants one request for the first observed page only. Later
    // changes, including a new encounter while open, never re-arm it.
    internal string Receive(JObject packet)
    {
        string prior = Key;
        bool firstResult = Status != "ready";
        bool wasFormation = IsFormation;
        IsFormation = Clean(packet["mode"]) == "formation";
        TargetHp = (int?)packet["targetHp"] ?? 0;
        Key = Clean(packet["key"]);
        Status = Clean(packet["status"]);
        if (Status != "info" && Status != "running" && Status != "ready" &&
            Status != "idle" && Status != "error") Status = "error";
        Message = Clean(packet["message"]);
        Stale = (bool?)packet["stale"] == true;
        Day = (int?)packet["day"] ?? 0;
        Samples = (int?)packet["samples"] ?? 0;
        Tested = (int?)packet["tested"] ?? 0;
        Count = 0;
        int recommended = -1;
        Array.Clear(Rows, 0, Rows.Length);
        var rows = packet["rows"] as JArray;
        if (Key.Length != 0 && rows != null)
        {
            foreach (JToken item in rows)
            {
                int n = (int?)item["index"] ?? 0;
                if (n < 1 || n > 3 || Rows[n-1] != null) continue;
                Rows[n-1] = new Row {
                    Number = n, Name = Clean(item["name"]), Health = (int?)item["hp"] ?? 0,
                    Samples = (int?)item["samples"] ?? Samples, Wins = (int?)item["wins"] ?? -1,
                    Win = Rate(item["win"]), Best = Rate(item["best"]),
                    Reason = Clean(item["reason"]), Board = Clean(item["board"]), Estimate = Clean(item["estimate"]),
                    Recommended = IsFormation && (bool?)item["recommended"] == true,
                    Damage = (double?)item["damage"] ?? -1, Seconds = (double?)item["seconds"] ?? -1,
                    Kills = (int?)item["kills"] ?? -1, Metric = Clean(item["metric"]), Moves = Clean(item["moves"])
                };
                if (Rows[n-1].Recommended) recommended = n-1;
                ++Count;
            }
        }
        bool changed = prior != Key || wasFormation != IsFormation;
        if (changed || Current == null)
            Selected = !IsFormation && Rows[2] != null ? 2 : Rows[0] != null ? 0 : Rows[1] != null ? 1 : Rows[2] != null ? 2 : 0;
        // Highlight the recommendation once. A later stale or duplicate packet
        // must preserve the row the player selected for comparison.
        if (IsFormation && (changed || firstResult) && Status == "ready" && !Stale && recommended >= 0)
            Selected = recommended;
        bool send = armed && Status == "info" && IsPage;
        armed = false;
        if (!send) return null;
        Status = "running";
        return Key;
    }

    private static double Rate(JToken token)
    {
        double value = (double?)token ?? -1;
        return value >= 0 && value <= 100 ? value : -1;
    }

    private static string Clean(JToken value)
    {
        return ((string)value ?? "").Replace('\r', ' ').Replace('\n', ' ').Trim();
    }

    internal string SampleLabel
    {
        get
        {
            if (Stale) return "调整前战报";
            if (Busy) return "正在模拟";
            if (Status == "error") return "暂不可用";
            if (Status != "ready") return "手动模拟";
            return (Tested > 0 ? "初筛 " + Tested + " 套   " : "") +
                (Samples > 0 ? "每套 " + Samples + " 场" : "已完成");
        }
    }
}
