using System;
using Stopwatch = System.Diagnostics.Stopwatch;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

[BepInPlugin("local.bazaar.coach", "BazaarCoach", RuntimePaths.Version)]
[BepInDependency("BazaarPlusPlus", BepInDependency.DependencyFlags.HardDependency)]
[BepInIncompatibility("local.bazaar.coach.snapshot")]
[BepInIncompatibility("local.bazaar.coach.pve")]
public sealed class PvePlugin : BaseUnityPlugin
{
    private PveHud hud;
    private PveView view;
    private ReportPage page;
    private PveTransport bridge;
    private SnapshotWriter writer;
    private RuntimePaths paths;
    private ReleaseUpdates updates;
    private Key shortcut;
    private ConfigEntry<int> reportScale, searchLimit;
    private ConfigEntry<string> panelFrame;
    private BaseUnityPlugin bpp;
    private string session, pendingKey;
    private int reviewRow, reviewId;
    private float captureAt;
    private const float ConfirmDelay = .25f;
    private long pendingTicket;
    private bool shown, animating, stopped;
    private float dockAt, hiddenUntil, deadline;
    private int faults;
    private long fontTicks, maxBuildTicks, captureTicks, beginTicks, openTicks;
    private int slowestStep;
    private bool measured, logOpening;

    private static double ElapsedMs(long ticks)
    {
        return ticks*1000.0/Stopwatch.Frequency;
    }

    private void Start()
    {
        PluginInfo dependency;
        if(!Chainloader.PluginInfos.TryGetValue("BazaarPlusPlus",out dependency) ||
            dependency.Instance==null || !dependency.Instance.isActiveAndEnabled)
        {
            Logger.LogWarning("BazaarPlusPlus unavailable. In-game tools disabled.");
            enabled=false;
            return;
        }
        bpp=dependency.Instance;
        paths=new RuntimePaths(Paths.BepInExRootPath,
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData));
        var configured=Config.Bind("Controls","ToggleKey","F9",
            new ConfigDescription("打开或收起战报，修改后重启游戏。Toggle the in-game report (restart required).",
                new AcceptableValueList<string>("F9","F1","F2","F3","F4","F5","F6",
                    "F7","F8","F10","F11","F12"))).Value;
        shortcut=(Key)Enum.Parse(typeof(Key),configured);
        searchLimit=Config.Bind("Simulation","CandidateLimit",PveView.Limits[0],
            new ConfigDescription("站位和野怪模拟的候选上限，可在战报左下角切换。",
                new AcceptableValueList<int>(PveView.Limits)));
        if(searchLimit.Value==24) searchLimit.Value=PveView.Limits[0];
        panelFrame=Config.Bind("Display","PanelFrame","","记住面板位置、商店宽度和高度，双击边框复位。");
        reportScale=Config.Bind("Display","ReportScale",ReportSize.Default,
            new ConfigDescription("拖动边框缩放战报，双击标题栏或边框复位。Report size in percent.",
                new AcceptableValueRange<int>(ReportSize.Min,ReportSize.Max)));
        var auto=Config.Bind("Updates","CheckOnStartup",false,"游戏启动后检查一次正式版，仅提醒，不自动下载。");
        var pending=Config.Bind("Updates","PendingVersion","","等待退出游戏后安装的版本。");
        updates=new ReleaseUpdates(paths,auto.Value,Time.unscaledTime,pending.Value,
                                   enabled => auto.Value=enabled, value => pending.Value=value);
        if(pending.Value.Length!=0) pending.Value="";
        dockAt=Time.unscaledTime+2f;
        // Font creation uses Unity APIs and must run on the main thread. Do it
        // once during startup, before the first interactive game screen.
        try { EnsureHud(); PrepareHud(); }
        catch(Exception ex) { Failed(ex); }
        Logger.LogInfo("In-game PvE and formations ready with BPP "+dependency.Metadata.Version+
            ". Shortcut: "+shortcut+". No capture or simulation until requested.");
    }

    private void PrepareHud()
    {
        int step=hud.Stage;
        long start=Stopwatch.GetTimestamp();
        hud.PrepareStep();
        long elapsed=Stopwatch.GetTimestamp()-start;
        if(step==0) fontTicks=elapsed;
        else if(elapsed>maxBuildTicks) { maxBuildTicks=elapsed; slowestStep=step; }
        if(hud.Prepared)
            Logger.LogInfo(String.Format(System.Globalization.CultureInfo.InvariantCulture,
                "HUD prepared: font={0:F2}ms peakStep={1} stepTime={2:F2}ms",
                ElapsedMs(fontTicks),slowestStep,ElapsedMs(maxBuildTicks)));
    }

    private void Update()
    {
        if (stopped) return;
        try
        {
            float now=Time.unscaledTime;
            if(logOpening)
            {
                logOpening=false;
                Logger.LogInfo(String.Format(System.Globalization.CultureInfo.InvariantCulture,
                    "First open: capture={0:F2}ms publish={1:F2}ms open={2:F2}ms",
                    ElapsedMs(captureTicks),ElapsedMs(beginTicks),ElapsedMs(openTicks)));
            }
            if(hud!=null && !hud.Prepared) PrepareHud();
            var keyboard=Keyboard.current;
            if (keyboard!=null && keyboard[shortcut].wasPressedThisFrame && Application.isFocused) Toggle();
            if(now>=dockAt)
            {
                dockAt=now+.35f;
                updates.Poll(hud,now);
                if(!Available())
                {
                    if(shown || session!=null) { Hide(); Release(); }
                    if(hud!=null) hud.Park();
                    view=null;
                    return;
                }
                EnsureHud(); hud.Tick(now);
            }
            if(shown && hud!=null && hud.Prepared) hud.RefreshPictures();
            if(animating) animating=hud.Animate(now);
            if(session==null) return;
            if(!shown)
            {
                if(now>=hiddenUntil) Release();
                return;
            }
            if(shown && view.ExpireTarget(now)) hud.Paint(view);
            if(page.Reading)
            {
                if(now>=deadline) { ReportError("牌面仍在变化，落位后请重试。"); return; }
                if(now<captureAt) return;
                var read=CoachSnapshot.Capture();
                if(!CheckPage(read)) return;
                if(!page.ConfirmRead(read)) { captureAt=now+ConfirmDelay; return; }
                pendingTicket=Publish(read);
                captureAt=now+.60f;
            }
            if(now>=captureAt)
            {
                var frame=CoachSnapshot.Capture();
                if(!CheckPage(frame)) return;
                captureAt=now+.60f;
                // Don't overwrite a confirmed input during cold starts or slow writes.
                if(view.Status!="opening" && pendingTicket==0) Publish(frame);
            }
            string error=writer.TakeError();
            if(error!=null)
            {
                Logger.LogWarning("Snapshot publication failed: "+error);
                ReportError("无法写入牌面，请检查本地应用数据目录的写入权限。");
                return;
            }
            if((pendingTicket!=0 || view.Busy) && now>=deadline)
            {
                ReportError("模拟超时，请重新读取牌面。");
                return;
            }
            if(pendingTicket!=0)
            {
                if(writer.Published<pendingTicket) return;
                pendingTicket=0;
                if(bridge==null) bridge=new PveTransport(paths,session);
                else if(pendingKey!=null && !Send(pendingKey)) return;
                pendingKey=null;
            }
            if(bridge==null) return;
            var msg=bridge.TakeLatest();
            if(msg!=null)
            {
                string prior=view.Key;
                string request=view.Receive(msg);
                if(view.Status=="ready") page.Commit(view.ReportId);
                // An in-flight response can predate the capture made on
                // reopening. It must not revive advice for a sold item.
                if(view.ReportId>0 && page.Changed) view.Stale=true;
                if(shown && request!=null && !Send(request)) return;
                if(prior.Length!=0 && prior!=view.Key && (view.Status!="error" || view.Key.Length>0))
                {
                    // The page closed. No popups or calculations at the next event.
                    Hide(); Release(); return;
                }
                page.BindPortraits(view);
                if(shown) hud.Paint(view);
                if(view.Status=="idle" || view.Status=="error") Release();
            }
        }
        catch(Exception ex) { Failed(ex); }
    }

    private bool Available()
    {
        return bpp!=null && bpp.isActiveAndEnabled && CoachSnapshot.InRun();
    }
    private bool CheckPage(JObject frame)
    {
        if(page!=null && page.Matches(frame)) return true;
        Hide(); Release();
        return false;
    }
    private long Publish(JObject frame)
    {
        page.Observe(frame);
        if(shown && view.Status=="ready" && page.Changed && !view.Stale)
        {
            view.Stale=true;
            hud.Paint(view);
        }
        return writer.Post(frame, DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(), session);
    }
    private void ReportError(string message)
    {
        Release();
        view.Receive(new JObject {{"status","error"},{"message",message}});
        if(shown) hud.Paint(view);
    }
    private void EnsureHud()
    {
        if(hud!=null) return;
        hud=new PveHud(Toggle,Refresh,Select,shortcut.ToString(),reportScale.Value,
            value => reportScale.Value=value, AdjustTarget, value => searchLimit.Value=value);
        hud.RestoreFrame(panelFrame.Value,value=>panelFrame.Value=value);
        updates.Bind(hud);
    }
    private void Begin(JObject frame)
    {
        Release();
        view=new PveView { Limit=searchLimit.Value };
        page=ReportPage.Bind(frame);
        if(page==null)
        {
            view.Receive(new JObject {{"status","idle"}});
            return;
        }
        if(writer==null) writer=new SnapshotWriter(paths.Snapshot);
        session=Guid.NewGuid().ToString("N");
        deadline=Time.unscaledTime+24;
        captureAt=Time.unscaledTime+ConfirmDelay;
        page.BeginRead(frame);
    }
    private void Toggle()
    {
        try
        {
            if(shown) { Hide(); return; }
            if(!Available()) return;
            EnsureHud();
            long tick=Stopwatch.GetTimestamp();
            var frame=CoachSnapshot.Capture();
            long captured=Stopwatch.GetTimestamp();
            if(bridge==null || view==null || !view.IsPage || page==null || !page.Matches(frame))
                Begin(frame);
            else
            {
                // The window was asleep. Mark the old board before painting it,
                // then let the bridge acknowledge the just-captured heartbeat.
                view.Stale=!page.SameBoard(frame);
                pendingTicket=Publish(frame);
                deadline=Time.unscaledTime+24;
                captureAt=Time.unscaledTime+.60f;
            }
            shown=true;
            long published=Stopwatch.GetTimestamp();
            hud.Open(view);
            if(!measured && hud.Prepared)
            {
                captureTicks=captured-tick;
                beginTicks=published-captured;
                openTicks=Stopwatch.GetTimestamp()-published;
                measured=logOpening=true;
            }
            animating=true;
        }
        catch(Exception ex) { Failed(ex); }
    }
    private void Hide()
    {
        shown=animating=false;
        if(view!=null) { view.Disarm(); view.DraftHp=0; }
        if(hud!=null) hud.Hide();
        hiddenUntil=Time.unscaledTime+15f;
        if(view==null || view.Status!="ready" || view.PendingChecks) Release();
    }
    private void Select(int index)
    {
        if(!shown || view==null || view.Rows[index]==null) return;
        view.Selected=index;
        hud.Paint(view);
    }
    private bool Send(string key)
    {
        if(!Available() || !CheckPage(CoachSnapshot.Capture()))
        {
            if(session!=null) { Hide(); Release(); }
            return false;
        }
        deadline=Time.unscaledTime+(view.Limit>=256 ? 205 : 115);
        view.Status="running";
        if(reviewRow!=0 && !page.Changed)
            bridge.RequestRefresh(key,reviewRow:reviewRow,reportId:reviewId);
        else bridge.RequestRefresh(key,limit:view.Limit);
        reviewRow=reviewId=0;
        return true;
    }
    private void AdjustTarget(int direction)
    {
        if(!shown || bridge==null || view==null || !view.HasCurve || view.Busy || pendingTicket!=0) return;
        int before=view.DisplayHp;
        view.AdjustTarget(direction,Time.unscaledTime);
        if(view.DisplayHp==before) return;
        // HP-sensitive items remeasure only the displayed boards.
        deadline=Time.unscaledTime+75;
        bridge.RequestRefresh(view.Key,view.DisplayHp,view.TargetRequest);
        hud.Paint(view);
    }
    private void Refresh()
    {
        if(!shown || view==null || view.Busy || view.Checking || view.Adjusting || pendingTicket!=0) return;
        try
        {
            if(view.CanFold || !Available()) { Hide(); return; }
            var frame=CoachSnapshot.Capture();
            if(bridge==null || !view.IsPage) Begin(frame);
            else
            {
                if(!CheckPage(frame)) return;
                pendingKey=view.Key;
                if(view.CanReview && page.SameBoard(frame))
                {
                    reviewRow=view.Current.Number;
                    reviewId=view.ReportId;
                    view.Reviewing=view.Current.Review;
                }
                deadline=Time.unscaledTime+24;
                captureAt=Time.unscaledTime+ConfirmDelay;
                page.BeginRead(frame);
                view.Status="running";
            }
            hud.Paint(view);
        }
        catch(Exception ex) { Failed(ex); }
    }
    private void Release()
    {
        var old=bridge;
        bridge=null;
        pendingKey=null; pendingTicket=0;
        reviewRow=reviewId=0;
        if(session!=null && writer!=null)
            writer.Post(new JObject(),DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),session);
        session=null; page=null;
        if(old!=null) old.Stop(0);
    }
    private void Failed(Exception ex)
    {
        Logger.LogWarning("Manual PvE paused: "+ex);
        Release();
        if(hud!=null) hud.Dispose();
        hud=null; shown=animating=false;
        dockAt=Time.unscaledTime+15;
        if(++faults>=2) enabled=false;
    }
    private void Shutdown()
    {
        if(stopped) return;
        stopped=true; Release();
        if(writer!=null) { writer.Stop(150); writer=null; }
        if(hud!=null) hud.Dispose();
        hud=null;
    }
    private void OnApplicationQuit() { Shutdown(); }
    private void OnDestroy() { Shutdown(); }
}
