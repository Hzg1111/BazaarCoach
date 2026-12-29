using System;
using System.Globalization;
using Newtonsoft.Json.Linq;

// Presentation and one-shot intent. No Unity references or I/O.
internal sealed class PveView
{
    internal sealed class Row
    {
        internal int Number, Health, Samples, Wins;
        internal long[] Curve;
        internal string HealthLabel(bool busy)
        {
            return Health > 0 ? "开战生命  " + Health : busy ? "开战生命  计算中…" : "开战生命  未核实";
        }
        internal double Win, Best;
        internal string Name, Board, Reason, ReasonCode, Estimate;
        internal bool Explain { get { return ReasonCode=="risk" || ReasonCode=="uncertain" || ReasonCode=="unverified"; } }
        internal bool Recommended;
        internal double Damage, Seconds;
        internal int Kills;
        internal string Metric, Moves, Gain;
        internal string Review;
        internal bool Searched;
        internal int BestWins, AuditWins, AuditDraws, AuditTotal;
        internal int OriginalTrials, OriginalWins;
        internal string Pace="", OriginalPace="";
        internal int LineCount { get { return (Pace.Length>0?1:0)+(OriginalPace.Length>0?1:0); } }
        internal static string BattleLine(JToken values, int wins, int samples, int totalXp)
        {
            if(!(values is JObject) || samples<=0 || wins<0 || wins>samples) return "";
            long ms=(long?)values["wonMs"]??-1;
            int peak=(int?)values["peak"]??-1, xp=(int?)values["maxXp"]??-1;
            if(ms<0 || peak<0) return "";
            string line=wins>0?"胜场均 "+(ms/(1000d*wins)).ToString("0.##",CultureInfo.InvariantCulture)+" 秒击杀":"";
            if(wins==samples) return line+(totalXp>0?"  ·  "+totalXp+" 格经验":"");
            if(wins>0) line+="  ·  未胜";
            else line="未击杀  ·  ";
            line+="最多打掉 "+peak+" 血";
            if(xp>=0 && totalXp>0) line+="  ·  经验 "+xp+"/"+totalXp+" 格";
            return line;
        }
        internal int VerifyDone, VerifyTotal;
        internal bool AuditFailed;
        internal bool Checking { get { return VerifyTotal>0; } }
        internal bool Audited { get { return AuditTotal>0; } }
        internal bool HasPlan
        {
            get
            {
                // A label left in an initial tied row is not a second plan.
                // A one-sided audit still needs its own neutral comparison.
                return Win>=0 && !String.IsNullOrEmpty(Board) &&
                    (Best>Win || Audited || (Best==Win && ReasonCode=="uncertain" && Review=="verify"));
            }
        }
        internal bool Better
        {
            get
            {
                if(!HasPlan) return false;
                if(Audited) return OriginalTrials==AuditTotal && OriginalWins>=0 &&
                    AuditWins<=AuditTotal && AuditWins>OriginalWins;
                return Best>Win && ReasonCode!="unverified";
            }
        }
        internal double ShownRate(bool plan)
        {
            if(Audited && plan==HasPlan) return 100.0*AuditWins/AuditTotal;
            if(!plan && OriginalTrials>0) return 100.0*OriginalWins/OriginalTrials;
            return plan && HasPlan ? Best : Win;
        }
        internal BoardLayout Layout;
        internal string Rate(bool recommended)
        {
            if(Checking || AuditFailed)
                return (recommended && HasPlan?BestWins:Wins)+"/"+Samples;
            if(Audited && recommended==HasPlan && AuditWins==AuditTotal)
                return AuditWins+"/"+AuditTotal;
            double value = ShownRate(recommended);
            if(value>99.9 && value<100) return ">99.9%";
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
    internal string Reviewing = "";
    internal bool ReviewError;
    internal bool Stale, ShowMessage, TargetPending, HealthReplayed;
    internal int ReportId;
    internal int Day, Samples, Tested, Selected, Count, TargetHp, AutoHp, BasisHp;
    internal static readonly int[] Limits={24,64,128,256,512};
    internal static readonly string[] TierNames={"快速","标准","深入","精算","极限"};
    internal int Limit=24, ReportLimit, Rosters;
    internal int MicroTested, MicroTotal;
    internal JObject Shop;
    internal bool ChangedTier { get { return ReportLimit>0 && ReportLimit!=Limit; } }
    internal bool HasCurve { get { return IsFormation && Rows[0]!=null && Rows[0].Curve!=null; } }
    internal bool Projection { get { return HasCurve && BasisHp!=DisplayHp; } }
    internal int DraftHp;
    internal int TargetRequest { get; private set; }
    private float targetDeadline;
    internal int DisplayHp { get { return DraftHp > 0 ? DraftHp : TargetHp; } }
    internal bool Adjusting { get { return DraftHp > 0; } }

    // Step by the scale of the day's opponent, keeping the estimate reachable
    // even when it falls between round numbers.
    internal void AdjustTarget(int direction, float now)
    {
        if (!IsFormation || Busy || TargetHp <= 0 || AutoHp <= 0) return;
        int step = AutoHp < 1000 ? 50 : AutoHp < 2400 ? 100 : AutoHp < 5000 ? 250 : 500;
        int hp = DisplayHp;
        int next = direction == 0 ? AutoHp : direction > 0 ? (hp/step+1)*step : (hp-1)/step*step;
        if (hp == AutoHp && Math.Abs(next-hp) < step/2) next += Math.Sign(direction)*step;
        if ((hp < AutoHp && next >= AutoHp-step/2) || (hp > AutoHp && next <= AutoHp+step/2)) next = AutoHp;
        next = Math.Max(100, Math.Min(100000, next));
        if (next == hp) return;
        DraftHp = next;
        ++TargetRequest;
        targetDeadline = now + 3f;
    }
    internal bool ExpireTarget(float now)
    {
        if(!Adjusting || TargetPending || now < targetDeadline) return false;
        DraftHp = 0;
        return true;
    }
    internal bool IsFormation { get; private set; }
    internal PveView ShopPair(Row free, Row plan)
    {
        var pair=new PveView {IsFormation=true, Status="ready", TargetHp=TargetHp, BasisHp=TargetHp,
            Samples=Samples, Count=2, Selected=1};
        pair.Rows[0]=free;
        pair.Rows[1]=plan;
        return pair;
    }
    internal readonly Row[] Rows = new Row[3];
    internal Row Current { get { return Rows[Selected]; } }
    internal bool Busy { get { return Status == "running" || Status == "opening"; } }
    internal bool Checking { get { return !Busy && !Stale && !ChangedTier && Current!=null && Current.Checking; } }
    internal bool PendingChecks { get { return Array.Exists(Rows,r=>r!=null && r.Checking); } }
    internal bool IsPage { get { return Key.Length != 0 && Count > 0; } }
    internal bool CanReview { get { return Status=="ready" && ReportId>0 && !Stale && !ChangedTier &&
        !Adjusting && Current!=null && (Current.Review=="verify" || Current.Review=="seek"); } }
    internal bool CanFold { get { return Status == "idle" || (Status == "ready" && !CanReview && !Stale && !Projection && !ChangedTier && Samples >= 64); } }
    private bool armed = true;

    internal void Disarm() { armed = false; }

    // A click grants one request for the first observed page only. Later
    // changes, including a new encounter while open, never re-arm it.
    internal string Receive(JObject packet)
    {
        string prior = Key;
        bool firstResult = Status != "ready";
        int priorReport=ReportId;
        Reviewing=Clean(packet["reviewing"]);
        ReviewError=(bool?)packet["reviewError"]==true;
        bool wasFormation = IsFormation;
        IsFormation = Clean(packet["mode"]) == "formation";
        TargetHp = (int?)packet["targetHp"] ?? 0;
        AutoHp = (int?)packet["autoHp"] ?? TargetHp;
        BasisHp = (int?)packet["basisHp"] ?? TargetHp;
        Key = Clean(packet["key"]);
        Status = Clean(packet["status"]);
        if (Status != "info" && Status != "running" && Status != "ready" &&
            Status != "idle" && Status != "error") Status = "error";
        Message = Clean(packet["message"]);
        ShowMessage = (bool?)packet["showMessage"] == true;
        ReportId = (int?)packet["reportId"] ?? 0;
        TargetPending = (bool?)packet["targetPending"] == true;
        HealthReplayed = (bool?)packet["healthReplayed"] == true;
        Stale = (bool?)packet["stale"] == true;
        Day = (int?)packet["day"] ?? 0;
        Samples = (int?)packet["samples"] ?? 0;
        Tested = (int?)packet["tested"] ?? 0;
        ReportLimit = (int?)packet["limit"] ?? 0;
        Rosters = (int?)packet["rosters"] ?? 0;
        MicroTested = (int?)packet["microTested"] ?? 0;
        MicroTotal = (int?)packet["microTotal"] ?? 0;
        Shop = IsFormation && !Stale ? packet["shop"] as JObject : null;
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
                    Layout = BoardLayout.Read(item["layout"] as JArray, packet),
                    Curve = IsFormation ? ReadCurve(item["curve"] as JArray) : null,
                    Number = n, Name = Clean(item["name"]), Health = (int?)item["hp"] ?? 0,
                    Samples = (int?)item["samples"] ?? Samples, Wins = (int?)item["wins"] ?? -1,
                    Review=Clean(item["review"]), Searched=(bool?)item["searched"]==true,
                    BestWins=(int?)item["bestWins"] ?? -1,
                    VerifyDone=(int?)item["verifying"] ?? 0,
                    VerifyTotal=(int?)item["verifyTotal"] ?? 0,
                    AuditFailed=(bool?)item["auditFailed"]==true,
                    OriginalTrials=(int?)item["originalAudit"]?["samples"] ?? 0,
                    OriginalWins=(int?)item["originalAudit"]?["wins"] ?? 0,
                    AuditTotal=(int?)item["audit"]?["samples"] ?? 0,
                    AuditWins=(int?)item["audit"]?["wins"] ?? 0,
                    AuditDraws=(int?)item["audit"]?["draws"] ?? 0,
                    Win = Rate(item["win"]), Best = Rate(item["best"]),
                    Gain = Clean(item["gain"]),
                    ReasonCode = Clean(item["reasonCode"]),
                    Reason = Clean(item["reason"]), Board = Clean(item["board"]), Estimate = Clean(item["estimate"]),
                    Recommended = IsFormation && (bool?)item["recommended"] == true,
                    Damage = (double?)item["damage"] ?? -1, Seconds = (double?)item["seconds"] ?? -1,
                    Kills = (int?)item["kills"] ?? -1, Metric = Clean(item["metric"]), Moves = Clean(item["moves"])
                };
                var row=Rows[n-1];
                if(!IsFormation && row.Win>=0)
                {
                    int xp=(int?)item["combatXp"]??-1;
                    int wins=row.Audited?row.AuditWins:row.HasPlan?row.BestWins:row.Wins;
                    row.Pace=Row.BattleLine(item["pve"],wins,row.Audited?row.AuditTotal:row.Samples,xp);
                    if(row.HasPlan)
                    {
                        row.OriginalPace=Row.BattleLine(item["originalPve"],row.OriginalTrials>0?row.OriginalWins:row.Wins,
                                                       row.OriginalTrials>0?row.OriginalTrials:row.Samples,xp);
                        if(row.OriginalPace.Length>0) row.OriginalPace="原位  "+row.OriginalPace;
                        if(row.Pace.Length>0) row.Pace="图中  "+row.Pace;
                    }
                }
                if (Rows[n-1].Recommended) recommended = n-1;
                ++Count;
            }
        }
        bool changed = prior != Key || wasFormation != IsFormation;
        // Consecutive +/− taps can revisit the same HP while replies are still
        // in flight. Only the most recent tap can commit the displayed value.
        if (changed || !HasCurve || (int?)packet["targetFailed"] == TargetRequest ||
            (TargetHp == DraftHp && (int?)packet["targetRequest"] == TargetRequest)) DraftHp = 0;
        if (changed || Current == null)
            Selected = !IsFormation && Rows[2] != null ? 2 : Rows[0] != null ? 0 : Rows[1] != null ? 1 : Rows[2] != null ? 2 : 0;
        // Highlight the recommendation once. A later stale or duplicate packet
        // must preserve the row the player selected for comparison.
        if (IsFormation && (changed || firstResult) && Status == "ready" && !Stale && recommended >= 0)
            Selected = recommended;
        int focus=(int?)packet["focus"] ?? 0;
        if(Status=="ready" && !Stale && ReportId!=priorReport && focus>=1 && focus<=3 && Rows[focus-1]!=null)
            Selected=focus-1;
        bool send = armed && Status == "info" && IsPage;
        armed = false;
        if (!send) return null;
        Status = "running";
        return Key;
    }

    internal static long[] ReadCurve(JArray points)
    {
        if(points==null || points.Count!=121) return null;
        var result=new long[points.Count];
        for(int i=0;i<result.Length;i++)
        {
            if(points[i].Type!=JTokenType.Integer) return null;
            result[i]=(long)points[i];
            if(result[i]<0 || (i>0 && result[i]<result[i-1])) return null;
        }
        return result;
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
            if (TargetPending) return "按新血量计算";
            if (Busy) return Reviewing=="verify"?"锁定所选方案":Reviewing=="seek"?"比较新组合":"正在模拟";
            if (ChangedTier) return "上次 "+Tested+" 套\n待重新模拟";
            if (Projection && HealthReplayed) return "血量联动已复算\n每套 "+Samples+" 场";
            if (Projection) return BasisHp+" 血轨迹\n"+Samples+" 场估算";
            if (Status == "error") return "暂不可用";
            if (Status != "ready") return "手动模拟";
            if (Checking) return Current.VerifyDone<0?"等待验证":"后台验证\n"+Current.VerifyDone+"/"+Current.VerifyTotal+" 场";
            if (Current!=null && Current.AuditFailed) return "验证中断\n可手动重试";
            if (Current!=null && Current.Audited) return "本阵已验证\n"+Current.AuditTotal+" 场";
            if (Rosters>0) return Rosters+"阵容 · "+Tested+"站位\n每套已测 "+(Current!=null && Current.Samples>0?Current.Samples:Samples)+" 场";
            return (Tested > 0 ? "初筛 " + Tested + " 套\n" : "") +
                (Samples > 0 ? "每套 " + Samples + " 场" : "已完成");
        }
    }
}
