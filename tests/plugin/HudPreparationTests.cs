using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

// Verify allocation boundaries and early input with the production HUD.
// The stubs cannot measure Unity rendering time or OS font loading latency.
public static class HudPreparationTests
{
    private static void Check(bool ok, string reason)
    {
        if(!ok) throw new Exception(reason);
    }
    private static T Field<T>(object target,string name)
    {
        return (T)target.GetType().GetField(name, BindingFlags.NonPublic|BindingFlags.Instance).GetValue(target);
    }
    private static string VisibleBoard(PveHud hud)
    {
        string text="";
        foreach(var line in Field<Text[]>(hud,"boardLines"))
            if(line.gameObject.activeInHierarchy) text+=line.text;
        return text;
    }
    private static void Step(PveHud hud)
    {
        int count=GameObject.Total;
        hud.PrepareStep();
        Check(GameObject.Total-count<=12, "Too many new objects in one frame");
        Check(hud.Stage<40, "Preparation did not complete");
    }
    private static PveHud Create()
    {
        Action unexpected=()=>{throw new Exception("Unrequested action");};
        return new PveHud(unexpected,unexpected,i=>unexpected(),"F9",100,i=>unexpected());
    }
    private static void CheckUpdates(PveView view)
    {
        var hud=Create();
        int checks=0, installs=0, toggles=0;
        hud.BindUpdates(()=>checks++,()=>installs++,()=>toggles++);
        hud.ShowUpdates("发现新版本","下载",true,false,true,true);
        while(!hud.Prepared) Step(hud);
        int count=GameObject.Total;
        var panel=Field<GameObject>(hud,"updatePage");
        var tab=Field<CoachFace>(hud,"updateTab");
        var button=Field<CoachFace>(hud,"updateAction");
        var content=Field<GameObject>(hud,"content");
        var dot=Field<GameObject>(hud,"dockDot");
        var badge=Field<GameObject>(hud,"tabDot");
        hud.Tick(1);
        Check(dot.activeInHierarchy && !panel.activeSelf && !tab.gameObject.activeInHierarchy,
              "Notification opened the window or lost the dock indicator");
        hud.Open(new PveView());
        Check(badge.activeInHierarchy && !panel.activeSelf,"Missing header badge");
        tab.Click();
        hud.Paint(view);
        Check(panel.activeInHierarchy && !content.activeSelf && !badge.activeInHierarchy,
              "Incoming battle report interrupted updates");
        Check(Field<Text>(hud,"updateStatus").text=="发现新版本","Lost early update state");
        Check(checks+installs+toggles==0,"Opening updates started work");
        button.Click();
        hud.ShowUpdates("正在下载","下载中",true,true,true,true);
        button.Click();
        Check(installs==1 && !button.raycastTarget,"Duplicate install");
        hud.ShowUpdates("","检查更新",false,false,false,false);
        Check(!Field<Text>(hud,"updateStatus").gameObject.activeInHierarchy &&
              Field<RectTransform>(hud,"window").sizeDelta.y<180,
              "Idle updater reserved a blank progress area");
        button.Click();
        Field<CoachFace>(hud,"notification").Click();
        Check(checks==1 && toggles==1 && !dot.activeSelf,"Update controls not routed");
        tab.Click();
        Check(content.activeInHierarchy && Field<Text>(hud,"title").text=="站位优化",
              "Return did not restore the newest report");
        tab.Click();
        hud.Hide();
        hud.Open(view);
        Check(!panel.activeSelf && content.activeInHierarchy,"Update page leaked into the next event");
        Check(GameObject.Total==count,"Update navigation allocated new controls");
        hud.Dispose();
    }
    private static void AwaitStatus(ReleaseUpdates client,PveHud hud,string text)
    {
        var status=Field<Text>(hud,"updateStatus");
        var watch=Stopwatch.StartNew();
        do
        {
            client.Poll(hud,200);
            if(status.text.Contains(text)) return;
            Thread.Sleep(10);
        } while(watch.ElapsedMilliseconds<10000);
        throw new Exception("Expected "+text+", received "+status.text);
    }
    public static void UpdateClient(string fixture, string python)
    {
        string root=Path.Combine(Path.GetTempPath(),"Coach 更新 "+Guid.NewGuid().ToString("N"));
        var paths=new RuntimePaths(root,root,python);
        var hud=Create();
        try
        {
            Directory.CreateDirectory(paths.Engine);
            File.WriteAllText(Path.Combine(paths.Engine,"release_update.py"),fixture);
            string events=Path.Combine(paths.Engine,"events.txt");
            bool auto=false;
            string pending=null;
            Func<ReleaseUpdates> start=()=> {
                var c=new ReleaseUpdates(paths,auto,0,pending,enabled=>auto=enabled,v=>pending=v);
                c.Bind(hud);
                return c;
            };
            while(!hud.Prepared) Step(hud);
            var client=start();
            client.Poll(hud,100);
            hud.Open(new PveView());
            Field<CoachFace>(hud,"updateTab").Click();
            var button=Field<CoachFace>(hud,"updateAction");
            var label=Field<Text>(hud,"updateLabel");
            Check(label.text=="检查更新" && !File.Exists(events),"Checked without opt-in");
            Field<CoachFace>(hud,"notification").Click();
            Check(auto,"Startup preference lost");
            button.Click(); button.Click();
            AwaitStatus(client,hud,"发现新版 v99.1.0");
            Check(Field<Text>(hud,"updateStatus").text.Contains("版本信息来自 国内 CNB"),"Wrong manifest source");
            Check(label.text.Contains("下载") && File.ReadAllLines(events).Length==1,"Manual check duplicated");
            button.Click(); button.Click();
            AwaitStatus(client,hud,"下载或准备安装失败");
            var track=Field<CoachFace>(hud,"progressTrack");
            var fill=Field<CoachFace>(hud,"progressFill").rectTransform;
            var status=Field<Text>(hud,"updateStatus");
            Check(!track.gameObject.activeSelf && button.raycastTarget && label.text.Contains("重新下载") &&
                  pending==null, "Download failure left a stale bar or blocked retry");
            button.Click(); button.Click();
            AwaitStatus(client,hud,"50%");
            Check(track.gameObject.activeInHierarchy && fill.sizeDelta.x==167 &&
                  status.text.Contains("GitHub") && status.text.Contains("2.0 / 4.0 MB") &&
                  !button.raycastTarget && pending==null,"Missing midpoint or early install");
            File.WriteAllText(Path.Combine(paths.Engine,"half"),"");
            AwaitStatus(client,hud,"正在连接下载源");
            Check(status.text.Contains("国内 CNB") && status.text.Contains("已切换") &&
                  fill.sizeDelta.x==0,"Previous source progress survived");
            File.WriteAllText(Path.Combine(paths.Engine,"restarted"),"");
            AwaitStatus(client,hud,"25%");
            Check(status.text.Contains("已切换至 国内 CNB") && status.text.Contains("1.0 / 4.0 MB") &&
                  fill.sizeDelta.x==83.5f, "Wrong progress for replacement source");
            File.WriteAllText(Path.Combine(paths.Engine,"quarter"),"");
            AwaitStatus(client,hud,"正在校验");
            Check(fill.sizeDelta.x==334 && pending==null,"Install queued before verification");
            File.WriteAllText(Path.Combine(paths.Engine,"verified"),"");
            AwaitStatus(client,hud,"已下载并校验");
            Check(status.text.Contains("国内 CNB"),"Completed update lost the actual route");
            Check(!button.raycastTarget && !track.gameObject.activeSelf &&
                  pending=="99.1.0" && label.text=="等待退出游戏","Queue not persisted");
            var lines=File.ReadAllLines(events);
            using(var host=Process.GetCurrentProcess())
                Check(lines.Length==3 && lines[0]==RuntimePaths.Version && lines[1]==lines[2] &&
                      lines[1]==lines[0]+" 99.1.0 "+new string('a',64)+" "+host.Id,"Wrong install arguments");
            hud.Hide();
            client=start();
            client.Poll(hud,11);
            Check(Field<Text>(hud,"updateStatus").text.Contains("上次更新未完成") &&
                  File.ReadAllLines(events).Length==3,"Pending update not reported or startup check too early");
            client.Poll(hud,12);
            AwaitStatus(client,hud,"发现新版 v99.1.0");
            Check(File.ReadAllLines(events).Length==4 && Field<GameObject>(hud,"dockDot").activeSelf &&
                  !Field<RectTransform>(hud,"window").gameObject.activeSelf,"Startup check should only set a badge");
            File.WriteAllText(Path.Combine(paths.Engine,"release_update.py"),
                "import time\nprint('{', end='', flush=True)\ntime.sleep(12)\n");
            try
            {
                typeof(ReleaseUpdates).GetMethod("Run",BindingFlags.Instance|BindingFlags.NonPublic)
                    .Invoke(client,new object[]{"",250});
                throw new Exception("Unterminated progress line should time out");
            }
            catch(TargetInvocationException e) when (e.InnerException is TimeoutException) {}
            Console.WriteLine("PASS: manual and startup checks, progress stream, source switch, retry, verified install, timeout");
        }
        finally
        {
            hud.Dispose();
            if(Directory.Exists(root)) Directory.Delete(root,true);
        }
    }
    private static void CheckTarget()
    {
        var view=new PveView();
        var hud=new PveHud(()=>{},()=>{},i=>{},"F9",100,i=>{},i=>view.AdjustTarget(i,10f));
        while(!hud.Prepared) Step(hud);
        var report=JObject.Parse(@"{'status':'ready','key':'a','mode':'formation','samples':64,
          'targetHp':2760,'autoHp':2760,'rows':[{'index':1,'name':'Original','kills':64,'recommended':true,'board':'AB','damage':2800}]}");
        var rows=(JArray)report["rows"];
        for(int i=0;i<3;i++)
        {
            if(i>0) rows.Add(new JObject {{"index",i+1},{"name","Alt"}});
            var points=new JArray();
            for(int j=0;j<=120;j++) points.Add(j*(30+i));
            rows[i]["curve"]=points;
        }
        rows[0]["gain"]="五档平均快 0.42 秒";
        view.Receive(report);
        hud.Open(view);
        Check(Field<Text>(hud,"advice").text.Contains("五档平均快 0.42 秒"),"Missing multi-HP gain");
        Check(!Field<CoachFace>(hud,"graphFrame").gameObject.activeInHierarchy &&
              Field<Text>(hud,"graphButton").text=="伤害图","Chart needs a compact, discoverable default");
        Field<CoachFace>(hud,"graphToggle").Click();
        int count=GameObject.Total;
        var add=Field<CoachFace>(hud,"targetPlus");
        var sub=Field<CoachFace>(hud,"targetMinus");
        var reset=Field<CoachFace>(hud,"targetReset");
        var label=Field<Text>(hud,"targetLabel");
        Check(add.gameObject.activeInHierarchy && label.text=="估血 2760","Day estimate missing");
        var graph=Field<DamageChart>(hud,"graph");
        var mesh=new VertexHelper();
        typeof(DamageChart).GetMethod("OnPopulateMesh",BindingFlags.NonPublic|BindingFlags.Instance)
            .Invoke(graph,new object[]{mesh});
        Check(mesh.currentVertCount>2000 && mesh.currentVertCount<4000,"Graph mesh size");
        var values=Field<Text[]>(hud,"graphValues");
        Check(values[2].text=="换阵 2944" && graph.End==92 && graph.Cursor==92,"Latest crossing wrong");
        graph.OnDrag(new UnityEngine.EventSystems.PointerEventData{
            position=new Vector2(graph.rectTransform.rect.width/2,20)});
        Check(values[0].text=="原位 1380" && values[1].text=="换位 1426" && graph.Cursor==46,"Drag readout");
        graph.OnPointerExit(null);
        var chartSwitch=Field<CoachFace>(hud,"graphToggle");
        chartSwitch.Click(); Check(!graph.gameObject.activeInHierarchy,"Chart would not collapse");
        chartSwitch.Click(); Check(graph.gameObject.activeInHierarchy,"Chart would not reopen");
        add.Click(); sub.Click(); add.Click();
        report["targetHp"]=3000; report["targetRequest"]=1;
        view.Receive(report);
        report["targetHp"]=2760; report["targetRequest"]=2;
        view.Receive(report);
        add.Click(); hud.Paint(view);
        Check(view.DraftHp==3250 && label.text=="血线 3250","Repeated adjustment failed");
        Check(graph.End==109 && graph.Cursor==109,"Draft HP did not expand chart");
        Check(Field<Text[]>(hud,"hp")[0].text=="—","Old kills shown under new HP");
        Check(!Field<Text>(hud,"advice").text.Contains("推荐") && !Field<CoachFace>(hud,"action").raycastTarget,
              "Stale projection still allowed a recommendation or a retry");
        report["targetHp"]=3250; report["basisHp"]=2760; report["targetRequest"]=4;
        view.Receive(report); hud.Paint(view);
        Check(!view.Adjusting && view.Projection && !view.CanFold && Field<Text>(hud,"hpHeading").text=="达标","Threshold presented as real kill");
        reset.Click(); report["targetHp"]=2760; report["targetRequest"]=5;
        view.Receive(report); hud.Paint(view);
        Check(!view.Adjusting && view.DisplayHp==2760 && view.CanFold,"Reset failed");
        Check(graph.End==92 && graph.Cursor==92,"Reset kept previous chart scale");
        sub.Click(); hud.Paint(view);
        Check(view.DraftHp==2500,"Lower target failed");
        Check(!view.ExpireTarget(12) && view.ExpireTarget(13) && view.DisplayHp==2760,"Lost reply left HUD locked");
        sub.Click();
        var pending=(JObject)report.DeepClone();
        pending["status"]="running"; pending["targetPending"]=true;
        view.Receive(pending); hud.Paint(view);
        Check(view.TargetPending && view.Busy && view.Adjusting && view.DisplayHp==2500 &&
              !view.ExpireTarget(19) && !add.raycastTarget && !sub.raycastTarget &&
              Field<Text>(hud,"hint").text=="按新血量计算","Slow target recomputation lost its intent");
        report["targetFailed"]=view.TargetRequest-1;
        view.Receive(report);
        Check(view.Adjusting,"Late failure cancelled a newer target");
        report["targetFailed"]=view.TargetRequest;
        view.Receive(report); hud.Paint(view);
        Check(!view.Adjusting && !view.TargetPending && view.DisplayHp==2760 && add.raycastTarget,
              "Failed target did not restore the last valid measurement");
        report.Remove("targetFailed");
        sub.Click();
        view.Receive(pending); hud.Paint(view);
        report["targetHp"]=2500; report["targetRequest"]=view.TargetRequest;
        view.Receive(report); hud.Paint(view);
        Check(!view.TargetPending && !view.Adjusting && view.DisplayHp==2500 && add.raycastTarget,
              "Finished recomputation left HP controls disabled");
        add.Click();
        report["targetHp"]=2760; report["targetRequest"]=view.TargetRequest; report["status"]="running";
        view.Receive(report); hud.Paint(view);
        Check(!view.Adjusting && !add.raycastTarget,"Busy target accepted edits");
        report["mode"]="pve"; report["key"]="b"; report["status"]="ready";
        view.Receive(report); hud.Paint(view);
        Check(!add.gameObject.activeInHierarchy && Field<Text>(hud,"nameHeading").text=="野怪",
              "Target controls leaked onto monster report");
        Check(!graph.gameObject.activeInHierarchy,"Chart leaked onto monster report");
        Check(GameObject.Total==count,"Changing HP allocated new controls");
        hud.Dispose();
    }
    private static void CheckStructuredMessages()
    {
        var hud=Create();
        while(!hud.Prepared) Step(hud);
        foreach(string mode in new[]{"formation","pve"})
        {
            var view=new PveView();
            var report=JObject.Parse(@"{'status':'ready','key':'a','samples':16,
                'message':'Note','rows':[{'index':1,'name':'A','board':'0·B','damage':80,
                'win':50,'wins':8,'best':88,'kills':8,'reason':'样本不足，提升不够稳定'}]}");
            report["mode"]=mode;
            var row=report["rows"][0];
            view.Receive(report); hud.Open(view);
            Check(!VisibleBoard(hud).Contains("样本不足") && !VisibleBoard(hud).Contains("Note"),
                  "HUD inferred visibility from translated copy");
            report["showMessage"]=true;
            row["reason"]="Localized";
            foreach(string code in new[]{"risk","uncertain","unverified"})
            {
                row["reasonCode"]=code;
                view.Receive(report); hud.Paint(view);
                Check(VisibleBoard(hud).Contains("Localized") && VisibleBoard(hud).Contains("Note"),
                      "Missing structured warning "+code+" in "+mode);
            }
            report["stale"]=true;
            view.Receive(report); hud.Paint(view);
            Check(Field<Text>(hud,"advice").text.StartsWith("调整前战报") && VisibleBoard(hud)=="0·B",
                  "Stale "+mode+" report issued fresh instructions");
            hud.Hide();
        }
        hud.Dispose();
    }

    private static void CheckReopen()
    {
        var plugin=new PvePlugin();
        Action<string> call=name=>typeof(PvePlugin).GetMethod(name,
            BindingFlags.NonPublic|BindingFlags.Instance).Invoke(plugin,null);
        Action<float> tick=seconds=>{ Time.unscaledTime+=seconds; call("Update"); };
        var original=JObject.Parse(@"{'run':{'day':2,'hour':3},'player':{'hero':'Vanessa'},
            'state':{'selection':['shop']},'cards':[{'id':'shop','type':'Event','template':'x'},
            {'id':'a','socket':'Socket_3'},{'id':'b','section':'Stash'}]}");
        var sold=(JObject)original.DeepClone();
        ((JArray)sold["cards"]).RemoveAt(2);
        var report=JObject.Parse(@"{'status':'ready','key':'shop','reportId':1,'mode':'formation',
            'samples':64,'limit':32,'rows':[{'index':1,'name':'原位','board':'3·A','damage':40},
            {'index':3,'name':'仓库换阵','recommended':true,'moves':'下 A → 上 B','board':'3·B','damage':80}]}");
        float before=Time.unscaledTime;
        try
        {
            CoachSnapshot.Frame=original;
            call("Start");
            var hud=Field<PveHud>(plugin,"hud");
            while(!hud.Prepared) Step(hud);
            call("Toggle"); tick(.3f);
            var pipe=Field<PveTransport>(plugin,"bridge");
            pipe.Next=JObject.Parse(@"{'status':'info','key':'shop','mode':'formation','rows':[{'index':1}]}");
            tick(.01f);
            pipe.Next=report; tick(.01f);
            var view=Field<PveView>(plugin,"view");
            var advisory=Field<Text>(hud,"advice");
            var third=Field<Text[]>(hud,"names")[2];
            Check(third.text=="仓库换阵 · 荐" && !third.resizeTextForBestFit && third.fontSize<=16 &&
                  third.horizontalOverflow==HorizontalWrapMode.Overflow &&
                  third.verticalOverflow==VerticalWrapMode.Overflow,
                  "Formation row title can wrap or be clipped");
            Check(view.ReportId==1 && view.CanFold && third.text.Contains("荐") &&
                  !Field<RectTransform>(hud,"comparison").gameObject.activeInHierarchy &&
                  VisibleBoard(hud)=="3·B" && !Field<CoachFace>(hud,"details").gameObject.activeInHierarchy,
                  "Legacy report needs the final placement once, without an empty details button");
            call("Toggle");
            int captures=CoachSnapshot.Captures;
            CoachSnapshot.Frame=sold;
            for(int i=0;i<20;i++) tick(.65f);
            Check(CoachSnapshot.Captures==captures && !pipe.Stopped,"Hidden HUD captured or released early");
            call("Toggle");
            Check(view.Stale && !third.text.Contains("荐") && advisory.text.StartsWith("调整前战报") &&
                  VisibleBoard(hud)=="3·B" && Field<Text>(hud,"actionLabel").text=="重新模拟" &&
                  pipe.Requests==1,"Reopen painted obsolete advice or requested a battle");
            // A delayed projection from before Hide() can still be waiting
            // in the pipe when the new capture is posted after reopening.
            var late=(JObject)report.DeepClone();
            late["targetRequest"]=1;
            late["stale"]=false;
            pipe.Next=late; tick(.01f);
            Check(view.Stale && !third.text.Contains("荐") && VisibleBoard(hud)=="3·B",
                  "Late reply restored obsolete advice after a sale");
            call("Refresh"); tick(.3f);
            var failure=(JObject)report.DeepClone();
            failure["stale"]=true; failure["showMessage"]=true;
            failure["message"]="模拟失败";
            pipe.Next=failure; tick(.01f);
            Check(pipe.Requests==2 && view.ReportId==1 && view.Stale,"Failed refresh committed a new report");
            call("Toggle"); call("Toggle");
            Check(view.Stale && !third.text.Contains("荐"),"Failed refresh certified the sold board");
            pipe.Next=late; tick(.01f);
            Check(view.Stale && !third.text.Contains("荐"),"Late reply committed a failed refresh");
            call("Toggle");
            CoachSnapshot.Frame=original;
            call("Toggle");
            Check(!view.Stale && view.CanFold && third.text.Contains("荐") && pipe.Requests==2,
                  "Restoring the measured board lost the 64-sample result");
            call("Toggle");
            CoachSnapshot.Frame=sold;
            call("Toggle"); tick(.01f);
            call("Refresh"); tick(.3f);
            var replacement=(JObject)report.DeepClone();
            replacement["reportId"]=2;
            replacement["rows"][0]["recommended"]=true;
            ((JArray)replacement["rows"]).RemoveAt(1);
            pipe.Next=replacement; tick(.01f);
            call("Toggle"); call("Toggle");
            Check(!view.Stale && view.ReportId==2 && view.CanFold && pipe.Requests==3,
                  "Successful retry failed to replace the measured board");
            call("Toggle"); tick(16f);
            Check(pipe.Stopped,"Hidden report was not released");
            Console.WriteLine("PASS: hidden capture, immediate stale state, failed refresh and board restoration");
        }
        finally { call("Shutdown"); Time.unscaledTime=before; }
    }
    private static void CheckChartScale(DamageChart graph,Text[] ticks)
    {
        Check(graph.Intervals>=1 && graph.Intervals<5 && graph.Tick(0)==0 &&
              graph.Tick(graph.Intervals)==graph.End,"Missing endpoint or crowded time scale");
        for(int i=0;i<ticks.Length;i++)
        {
            Check(ticks[i].gameObject.activeSelf==(i<=graph.Intervals),"Stale tick visibility");
            if(i>0 && i<=graph.Intervals)
                Check(268*(graph.Tick(i)-graph.Tick(i-1))>=52*graph.End,
                      "Time labels collide at sample "+graph.End);
        }
        Check((1-graph.TargetFraction)*112>=22 && graph.TargetFraction*112>=22,
              "Reference HP overlaps an axis label");
        if(graph.MidFraction>0)
            Check(graph.MidFraction*112>=22 &&
                  (graph.TargetFraction-graph.MidFraction)*112>=22,
                  "Intermediate grid line overlaps a label");
    }

    private static void CheckChartWindow()
    {
        var view=new PveView();
        var report=JObject.Parse(@"{'status':'ready','key':'fast','mode':'formation','samples':16,
          'targetHp':6650,'rows':[
          {'index':1,'name':'原位','kills':16,'seconds':6.75,'damage':7490},
          {'index':2,'name':'换位','kills':16,'seconds':6.94,'damage':7387},
          {'index':3,'name':'换阵','kills':16,'seconds':6.74,'damage':7753}]}");
        var rows=(JArray)report["rows"];
        for(int i=0;i<3;i++)
        {
            var points=new JArray();
            for(int j=0;j<=120;j++)
                points.Add(j<=28 ? j*(247+i) : 3900000000L+j);
            rows[i]["curve"]=points;
        }
        view.Receive(report);
        var hud=Create();
        while(!hud.Prepared) Step(hud);
        hud.Open(view);
        int count=GameObject.Total;
        var graph=Field<DamageChart>(hud,"graph");
        var ticks=Field<Text[]>(hud,"graphTicks");
        Field<CoachFace>(hud,"graphToggle").Click();
        var values=Field<Text[]>(hud,"graphValues");
        var time=Field<Text>(hud,"graphTime");
        Check(graph.End==28 && graph.Cursor==28 && time.text=="7 秒" &&
              ticks[graph.Intervals].text=="7秒","Fast timeline");
        CheckChartScale(graph,ticks);
        var delta=Field<Text>(hud,"graphDelta");
        Check(delta.text.Contains("慢 0.19"),"Incorrect time delta: "+delta.text);
        view.Rows[1].Recommended=true;
        hud.Paint(view);
        Check(graph.PairOnly && graph.Draws(0) && graph.Draws(1) && !graph.Draws(2),
              "A recommendation should focus its comparison against the original automatically");
        view.Rows[1].Recommended=false;
        hud.Paint(view);
        Check(!graph.PairOnly && graph.Draws(0) && graph.Draws(1) && graph.Draws(2) &&
              graph.Compared==1,"Expected all three curves and the first alternative by default");
        Check(graph.Ceiling<10000 && !graph.Clipped && values[2].text=="换阵 6972","Tail flattened chart");
        var mesh=new VertexHelper();
        typeof(DamageChart).GetMethod("OnPopulateMesh",BindingFlags.NonPublic|BindingFlags.Instance)
            .Invoke(graph,new object[]{mesh});
        Check(mesh.currentVertCount<1000 && mesh.currentVertCount>600,"Hidden samples still drawn");
        graph.OnDrag(new UnityEngine.EventSystems.PointerEventData{
            position=new Vector2(graph.rectTransform.rect.width/2,0)});
        Check(graph.Cursor==14 && time.text=="3.5 秒" && values[0].text=="原位 3458","Wrong zoomed readout");
        view.Selected=2;
        hud.Paint(view);
        Check(graph.Cursor==14,"Row selection jumped the cursor");
        Check(delta.text=="换阵比原位多 28","Drag did not update exact damage delta");
        var toggle=Field<CoachFace>(hud,"compareMode");
        toggle.Click();
        Check(graph.PairOnly && !values[1].gameObject.activeSelf && values[2].gameObject.activeSelf &&
              graph.Cursor==14 && graph.Draws(2) && !graph.Draws(1),"Compare toggle kept the third series");
        toggle.Click();
        Check(!graph.PairOnly && values[1].gameObject.activeSelf,"Full chart not restored");
        graph.OnPointerUp(new UnityEngine.EventSystems.PointerEventData());
        Check(graph.Cursor==28 && delta.text.Contains("快 0.01"),"Release did not restore time comparison");
        graph.OnPointerDown(new UnityEngine.EventSystems.PointerEventData{position=new Vector2(268,10)});
        Check(delta.text=="换阵比原位多 56","Rightmost sample must also expose its exact damage difference");
        graph.OnPointerExit(null);
        rows[1]["seconds"]=7.02;
        view.Receive(report); hud.Paint(view);
        Check(graph.End==29 && graph.Clipped && graph.Ceiling<=14000 && graph.Cursor==29,
              "Mean kill or outlier bound lost");
        Check(ticks[graph.Intervals].text=="7.25秒","Fractional end was rounded");
        CheckChartScale(graph,ticks);
        // Hidden curves must not enlarge the viewport or lose their samples.
        long[] saved=view.Rows[1].Curve;
        view.Rows[1].Recommended=true;
        graph.PairOnly=true;
        graph.Bind(view);
        Check(graph.Compared==2 && graph.Draws(0) && !graph.Draws(1) && graph.Draws(2) &&
              graph.End==27 && !graph.Clipped,"A hidden curve still affected the selected pair");
        view.Selected=0;
        graph.Bind(view);
        Check(graph.Compared==1 && graph.Draws(0) && graph.Draws(1) && !graph.Draws(2) &&
              graph.End==29 && graph.Clipped,"Pair ignored the recommended alternative");
        view.Rows[1].Recommended=false;
        view.Rows[2].Recommended=true;
        graph.Bind(view);
        Check(graph.Compared==2 && !graph.Draws(1),"Recommendation lost to first alternative");
        graph.PairOnly=false;
        hud.Paint(view);
        Check(graph.Draws(1) && graph.Draws(2) && view.Rows[1].Curve==saved &&
              saved[29]==3900000029L,"Toggling the comparison modified the source curve");
        for(int i=0;i<3;i++) {rows[i]["kills"]=0;rows[i]["seconds"]=-1;}
        rows.RemoveAt(2);
        rows.RemoveAt(1);
        view.Receive(report);
        for(int end=1;end<=120;end++)
        {
            var line=view.Rows[0].Curve;
            for(int j=0;j<=120;j++) line[j]=j<end?0:6700;
            hud.Paint(view);
            Check(graph.End==end && graph.Cursor==end && graph.Tick(graph.Intervals)==end,"Bad span "+end);
            CheckChartScale(graph,ticks);
        }
        Array.Clear(view.Rows[0].Curve,0,121);
        hud.Paint(view);
        Check(graph.End==120 && time.text=="30 秒" && values[1].text=="换位 —","No crossing fallback");
        Check(graph.Intervals==3 && graph.Tick(1)==40 && graph.Tick(2)==80,
              "Full-length time axis must retain natural ten-second steps");
        graph.PairOnly=true;
        graph.Bind(view);
        Check(graph.Compared==0 && graph.Draws(0) && !graph.Draws(1) && !graph.Draws(2),
              "A missing comparison must leave the baseline intact");
        Check(GameObject.Total==count,"Zoom created controls");
        hud.Dispose();
    }
    private static void CheckThumbnails()
    {
        var deferred=new System.Threading.Tasks.TaskCompletionSource<Texture>();
        var t1=new Texture{width=96,height=128};
        var t2=new Texture{width=120,height=60};
        int calls=0;
        CardArtSource.Fetch=key=>{
            calls++;
            return key.StartsWith("1")?deferred.Task:
                System.Threading.Tasks.Task.FromResult(key.StartsWith("2")?t2:null);
        };
        var hud=Create();
        try
        {
            var view=new PveView();
            var report=JObject.Parse(@"{'status':'ready','key':'art','mode':'formation','samples':16,
             'rows':[{'index':1,'name':'当前','damage':300,'board':'0·甲',
              'layout':[{'id':1,'name':'甲','short':'甲','template':'11111111-1111-1111-1111-111111111111','width':1,'from':0,'to':0}]},
              {'index':2,'name':'推荐','damage':320,'board':'2·乙',
              'layout':[{'id':2,'name':'乙','short':'乙','enchant':'烈焰','template':'22222222-2222-2222-2222-222222222222','width':2,'from':0,'to':2},
              {'id':3,'name':'乙','short':'乙','template':'22222222-2222-2222-2222-222222222222','width':2,'from':4,'to':5},
              {'id':4,'name':'丙','short':'丙','template':'33333333-3333-3333-3333-333333333333','width':1,'from':6,'to':7}]}]}");
            view.Receive(report);
            while(!hud.Prepared) Step(hud);
            hud.Open(view); hud.RefreshPictures();
            var pics=Field<RawImage[]>(hud,"pictures");
            var text=Field<Text[]>(hud,"captions");
            Check(calls==1 && text[0].gameObject.activeInHierarchy,"Missing fallback while loading");
            view.Selected=1; hud.Paint(view);
            hud.RefreshPictures(); hud.RefreshPictures(); deferred.SetResult(t1); hud.RefreshPictures();
            Check(calls==3 && pics[2].texture is RenderTexture copy && copy.Source==t2 &&
                  pics[5].texture==pics[2].texture && pics[0].texture==null &&
                  !text[2].gameObject.activeSelf && text[7].gameObject.activeSelf,"Async thumbnail identity or fallback");
            var enchanted=Field<CoachFace[]>(hud,"tiles")[2];
            enchanted.OnPointerEnter(null);
            Check(!pics[2].raycastTarget && Field<Text>(hud,"moveHint").text.Contains("烈焰") &&
                  Field<Text>(hud,"moveHint").text.Contains("2–3"),"Missing enchantment or art intercepts hover");
            enchanted.OnPointerExit(null);
            Check(!Field<CoachFace>(hud,"cardTip").gameObject.activeInHierarchy,"Tooltip persisted");
            Check(pics[2].rectTransform.sizeDelta.x==pics[2].rectTransform.sizeDelta.y &&
                  pics[2].uvRect.xMin==.25f && pics[2].uvRect.width==.5f,"Stretched image");
            hud.Hide();
            Check(pics[2].texture==null && pics[5].texture==null && RenderTexture.Live==0,"Retained closed board textures");
        }
        finally { CardArtSource.Fetch=null; hud.Dispose(); }
    }

    private static void CheckThumbnailAspect()
    {
        var hud=Create();
        CardArtSource.Fetch=key=>System.Threading.Tasks.Task.FromResult(
            new Texture{width=(key[0]-'0')*256,height=512});
        try
        {
            var view=new PveView();
            view.Receive(JObject.Parse(@"{'status':'ready','key':'sizes','mode':'formation','samples':16,
              'rows':[{'index':1,'name':'当前','damage':300,'board':'0·甲 1·乙 7·丙','layout':[
              {'id':1,'name':'甲','short':'甲','template':'11111111-1111-1111-1111-111111111111','width':1,'from':0,'to':0},
              {'id':2,'name':'乙','short':'乙','template':'22222222-2222-2222-2222-222222222222','width':2,'from':1,'to':1},
              {'id':3,'name':'丙','short':'丙','template':'33333333-3333-3333-3333-333333333333','width':3,'from':7,'to':7}]}]}"));
            while(!hud.Prepared) Step(hud);
            hud.Open(view);
            for(int pass=0;pass<4;pass++) hud.RefreshPictures();
            var images=Field<RawImage[]>(hud,"pictures");
            var tiles=Field<CoachFace[]>(hud,"tiles");
            var layout=Field<RectTransform>(hud,"comparison");
            int span=0;
            foreach(int slot in new[]{0,1,7})
            {
                ++span;
                var frame=tiles[slot].rectTransform;
                var image=images[slot].rectTransform;
                Check(frame.sizeDelta.x*2==frame.sizeDelta.y*span &&
                      frame.sizeDelta.y==tiles[0].rectTransform.sizeDelta.y,
                      "Card frames must span one, two or three units and stand two units tall");
                Check(image.gameObject.activeInHierarchy && image.sizeDelta.x*2==image.sizeDelta.y*span &&
                      image.sizeDelta.y==images[0].rectTransform.sizeDelta.y &&
                      image.anchoredPosition.x*2+image.sizeDelta.x==frame.sizeDelta.x &&
                      image.sizeDelta.y-2*image.anchoredPosition.y==frame.sizeDelta.y,
                      "Art must be centered and preserve native aspect ratios");
                // Rounding 3:2 to a 320×213 GPU target can lose a fraction of one texel.
                Check(images[slot].uvRect.width>=.997f && images[slot].uvRect.height>=.997f,
                      "Unnecessary crop on art matching card geometry");
                Check(frame.anchoredPosition.x>=4+34*slot &&
                      frame.anchoredPosition.x+frame.sizeDelta.x<=4+34*(slot+span) &&
                      frame.anchoredPosition.x+frame.sizeDelta.x/2==4+34*(slot+span*.5f) &&
                      frame.sizeDelta.y-frame.anchoredPosition.y<layout.sizeDelta.y,
                      "Card intrudes into the adjacent socket or damage chart");
            }
            hud.Hide();
            Check(RenderTexture.Live==0,"Leaked preview targets on close");
            CardArtSource.Fetch=key=>System.Threading.Tasks.Task.FromResult(new Texture{width=1024,height=1024});
            int before=Graphics.Blits;
            hud.Open(view);
            for(int i=0;i<20;i++) hud.RefreshPictures();
            var small=images[0].uvRect;
            var medium=images[1].uvRect;
            var large=images[7].uvRect;
            foreach(var uv in new[]{small,medium,large})
                Check(uv.xMin==0 && uv.yMin==0 && uv.width==1 && uv.height==1,
                      "Card maps must keep all edges, including the small item's left and right sides");
            Check(images[0].texture is RenderTexture rgb && rgb.width==320 && rgb.height==320 &&
                  rgb.format==RenderTextureFormat.RGB111110Float && RenderTexture.active==null &&
                  Graphics.Blits-before==3 && RenderTexture.Live==3,"Expected one cached RGB copy per template");
            hud.Hide();
            SystemInfo.Float=false;
            hud.Open(view);
            for(int i=0;i<5;i++) hud.RefreshPictures();
            Check(images[0].texture is RenderTexture packed && packed.format==RenderTextureFormat.RGB565,
                  "RGB565 fallback missing");
            hud.Hide();
            SystemInfo.Packed=false;
            hud.Open(view);
            for(int i=0;i<5;i++) hud.RefreshPictures();
            Check(images[0].texture==null && Field<Text[]>(hud,"captions")[0].gameObject.activeInHierarchy &&
                  RenderTexture.Live==0,"Unsupported device should show the localized name");
        }
        finally { SystemInfo.Float=SystemInfo.Packed=true; CardArtSource.Fetch=null; hud.Dispose(); }
    }

    private static void CheckComparison()
    {
        var hud=Create();
        while(!hud.Prepared) Step(hud);
        int total=GameObject.Total;
        var view=new PveView();
        var report=JObject.Parse(@"{'key':'fish','mode':'formation','status':'ready','samples':16,
          'boardStart':2,'boardEnd':7,'rows':[{'index':1,'name':'原位','damage':300,'board':'2·食人鱼',
          'layout':[{'id':1,'name':'食人鱼','short':'食人鱼','width':1,'from':2,'to':2}]},
          {'index':2,'name':'仅换位','damage':332,'board':'2·斧头 3·武士刀 5·钢琴 7·食人鱼','recommended':true,
          'moves':'2→7 7→2',
          'layout':[{'id':1,'name':'食人鱼','short':'食人鱼','width':1,'from':2,'to':7},
                    {'id':2,'name':'武士刀','short':'武士刀','width':2,'from':3,'to':3},
                    {'id':3,'name':'钢琴','short':'钢琴','width':2,'from':5,'to':5},
                    {'id':4,'name':'斧头','short':'斧头','width':1,'from':7,'to':2}]},
          {'index':3,'name':'仓库换阵','damage':330,'board':'5·食人鱼','layout':[
                    {'id':1,'name':'食人鱼','short':'金食人鱼','tier':'金','width':1,'from':2,'to':-1},
                    {'id':5,'name':'食人鱼','short':'铜食人鱼','tier':'铜','width':1,'from':-1,'to':5,'source':8}]}]}");
        view.Receive(report); hud.Open(view);
        var tiles=Field<CoachFace[]>(hud,"tiles");
        var captions=Field<Text[]>(hud,"captions");
        var hint=Field<Text>(hud,"moveHint");
        var shown=Field<RectTransform>(hud,"comparison").gameObject;
        var popup=Field<CoachFace>(hud,"cardTip");
        var outcome=Field<Text[]>(hud,"recommended")[1];
        Check(tiles.Length==10 && captions.Length==10 && shown.transform.sizeDelta.y==74 &&
              shown.transform.children.Count==11 && !popup.gameObject.activeSelf,
              "Expected a single ten-slot board");
        Check(Field<Text[]>(hud,"names")[1].text=="仅换位 · 荐","Missing recommended position label");
        var normal=tiles[3].Edge.Hex;
        var neighbour=tiles[5].Edge.Hex;
        tiles[3].OnPointerEnter(null);
        Check(tiles[3].Edge.Hex!=normal && tiles[5].Edge.Hex==neighbour &&
              popup.gameObject.activeInHierarchy && !popup.raycastTarget && !hint.raycastTarget &&
              hint.text.Contains("武士刀") && hint.text.Contains("3–4"),"Hover lost a socket or highlighted the next card");
        tiles[3].OnPointerExit(null);
        Check(tiles[3].Edge.Hex==normal && !popup.gameObject.activeInHierarchy,
              "Wide card hover persisted");
        Check(view.Selected==1 && shown.activeInHierarchy && outcome.fontStyle==FontStyle.Bold &&
              hint.text=="" && VisibleBoard(hud)=="","An idle board repeated its title, slots, or move list");
        Check(!tiles[0].gameObject.activeSelf && !tiles[8].gameObject.activeSelf &&
              !tiles[4].gameObject.activeSelf && !tiles[6].gameObject.activeSelf &&
              tiles[3].rectTransform.sizeDelta.x>tiles[2].rectTransform.sizeDelta.x*1.8f &&
              tiles[3].rectTransform.anchoredPosition.y==tiles[2].rectTransform.anchoredPosition.y,
              "Locked slots, double width or single-row alignment");
        // No art references in this old packet. Fallback labels must follow the
        // final sockets, including both ends of the swap.
        Check(captions[2].gameObject.activeInHierarchy && captions[2].text.Replace("\n","")=="斧头" &&
              captions[7].gameObject.activeInHierarchy && captions[7].text.Replace("\n","")=="食人鱼" &&
              tiles[2].rectTransform.anchoredPosition.x==73 && tiles[7].rectTransform.anchoredPosition.x==243,
              "Final placement fallback missing or reversed");
        string defaultHint=hint.text;
        tiles[7].OnPointerEnter(null);
        Check(hint.text.Contains("食人鱼") && hint.text.Contains("7") && !hint.text.Contains("→"),
              "Hover must identify the final card and its destination only");
        tiles[7].OnPointerExit(null);
        Check(hint.text==defaultHint,"Lost default hint");
        tiles[5].OnPointerEnter(null);
        Check(!Field<CoachFace>(hud,"details").gameObject.activeInHierarchy && hint.text.Contains("钢琴") &&
              hint.text.Contains("5–6") && !hint.text.Contains("→"),"Final choices must be inspectable without a text copy");
        view.DraftHp=2500; hud.Paint(view);
        Check(!Field<Text[]>(hud,"names")[1].text.Contains("荐") && outcome.fontStyle==FontStyle.Normal &&
              !popup.gameObject.activeSelf,"Draft threshold presented as a fresh recommendation");
        view.DraftHp=0;
        view.Selected=2; hud.Paint(view);
        Check(!Field<Text[]>(hud,"names")[2].text.Contains("荐") && !hint.text.Contains("金食人鱼") &&
              !tiles[2].raycastTarget && tiles[5].raycastTarget &&
              captions[5].text.Replace("\n","")=="铜食人鱼",
              "Comparison must contain the incoming copy only");
        tiles[5].OnPointerEnter(null);
        Check(hint.text.Contains("铜") && hint.text.Contains("食人鱼") && hint.text.Contains("5") &&
              !hint.text.Contains("→"),"Stash item needs the correct copy and final socket");
        view.Selected=0; hud.Paint(view);
        Check(!view.Current.Layout.Changed && !tiles[5].raycastTarget && tiles[2].raycastTarget &&
              !hint.text.Contains("铜食人鱼"),"Unchanged row retained previous result");
        view.Selected=1;
        report["stale"]=true; view.Receive(report); hud.Paint(view);
        Check(shown.activeInHierarchy && outcome.fontStyle==FontStyle.Normal && !Field<Text>(hud,"hint").gameObject.activeSelf &&
              captions[7].text.Replace("\n","")=="食人鱼" &&
              Field<Text>(hud,"advice").text.StartsWith("调整前战报"),
              "A partial move hid the measured plan or presented it as current");
        report["stale"]=false;
        var row=report["rows"][1];
        row["layout"][0]["to"]=4;
        view.Receive(report); hud.Paint(view);
        Check(view.Current.Layout==null && !shown.activeInHierarchy && VisibleBoard(hud).Contains("钢琴") &&
              !VisibleBoard(hud).Contains("→") &&
              Field<Text[]>(hud,"names")[1].text.Contains("荐") && VisibleBoard(hud)==(string)row["board"],
              "Overlapping board did not fall back to text");
        row["layout"][0]["to"]=7;
        report["mode"]="pve"; report["key"]="pve";
        row["best"]=93; row["win"]=68;
        view.Receive(report); view.Selected=1; hud.Paint(view);
        Check(shown.activeInHierarchy && outcome.fontStyle==FontStyle.Bold && outcome.text=="93%","Monster plan missing");
        row["verifyTotal"]=256;
        view.Receive(report); hud.Paint(view);
        Check(outcome.fontStyle==FontStyle.Normal && Field<Text>(hud,"actionLabel").text.Contains("验证") &&
              !Field<CoachFace>(hud,"action").raycastTarget,
              "Pending verification presented as a confirmed recommendation");
        ((JObject)row).Remove("verifyTotal");
        row["best"]=68; view.Receive(report); hud.Paint(view);
        Check(!shown.activeInHierarchy && GameObject.Total==total,"PvE tie gave advice or allocated controls");
        row["audit"]=JObject.Parse(@"{'wins':245,'samples':256,'draws':0,'losses':11}");
        view.Receive(report); hud.Paint(view);
        Check(shown.activeInHierarchy && outcome.fontStyle==FontStyle.Normal && !view.Current.Better,
              "Unpaired evidence must stay a comparison even when the initial row tied");
        row["originalAudit"]=JObject.Parse(@"{'wins':220,'samples':256,'draws':0,'losses':36}");
        view.Receive(report); hud.Paint(view);
        Check(view.Current.Better && outcome.fontStyle==FontStyle.Bold && outcome.text==view.Current.Rate(true) && GameObject.Total==total,
              "Paired evidence must supersede an initial tie without rebuilding controls");
        hud.Dispose();
    }
    // Feed the bridge's actual serialized results through the same code as a fresh HUD.
    public static string ReviewTitles(string reports)
    {
        var observations = new JArray();
        var hud=Create();
        while(!hud.Prepared) Step(hud);
        foreach (JObject report in JArray.Parse(reports))
        {
            var view = new PveView();
            view.Receive(report);
            var row = view.Current;
            Check(row != null && row.Audited && view.Status == "ready", "Missing audited row");
            hud.Open(view);
            var plan=Field<Text[]>(hud,"recommended")[view.Selected];
            var original=Field<Text[]>(hud,"current")[view.Selected];
            Check(original.text==row.Rate(false) && (row.HasPlan?plan.text==row.Rate(true):plan.text=="—"),
                  "Rendered rates do not match the audited row");
            observations.Add(JObject.FromObject(new {
                optimized = plan.gameObject.activeInHierarchy && plan.fontStyle==FontStyle.Bold,
                rate = row.ShownRate(row.Better), samples = row.AuditTotal
            }));
        }
        hud.Dispose();
        return observations.ToString(Newtonsoft.Json.Formatting.None);
    }

    private static void CheckVerification()
    {
        var partial=JObject.Parse(@"{'wonMs':16100,'peak':2532,'minXp':1,'maxXp':3}");
        var mixed=PveView.Row.BattleLine(partial,2,16,3);
        Check(mixed.Time=="8.05 秒" && mixed.Peak=="未胜最多打掉 2532 血" && mixed.Experience=="经验 1–3 格",
              "Win time must exclude losses and show failed-trial XP");
        var won=PveView.Row.BattleLine(partial,2,2,3);
        var lost=PveView.Row.BattleLine(partial,0,16,3);
        Check(won.Peak==null && won.Experience=="经验 3 格" && lost.Time=="未击杀" &&
              lost.Peak=="最多打掉 2532 血" && lost.Experience==mixed.Experience &&
              !PveView.Row.BattleLine(partial,17,16,3).Visible,"Misleading times or losing progress");
        var losses=JObject.Parse(@"{'wonMs':0,'peak':310,'minXp':0,'maxXp':2}");
        Check(PveView.Row.BattleLine(losses,0,16,4).Experience=="经验 0–2 格",
              "Zero XP is an observed outcome, not missing telemetry");
        losses["maxXp"]=0;
        Check(PveView.Row.BattleLine(losses,0,16,4).Experience=="经验 0 格" &&
              PveView.Row.BattleLine(losses,0,16,0).Experience==null &&
              PveView.Row.BattleLine(losses,0,16,-1).Experience==null,"Zero range or no reward");
        losses.Remove("minXp");
        losses["maxXp"]=2;
        Check(PveView.Row.BattleLine(losses,0,16,4).Experience=="经验最高 2 格",
              "Legacy maximum shown as a minimum");
        losses["minXp"]=3;
        Check(PveView.Row.BattleLine(losses,0,16,4).Experience=="经验最高 2 格",
              "Reversed range shown");
        losses.Remove("maxXp");
        Check(PveView.Row.BattleLine(losses,0,16,4).Experience==null,
              "Incomplete progress manufactured a reward");
        var hud=Create();
        while(!hud.Prepared) Step(hud);
        var view=new PveView();
        var packet=JObject.Parse(@"{'status':'ready','mode':'pve','key':'a','reportId':1,
          'samples':16,'rows':[{'index':2,'name':'B','review':'seek','win':93.75,'best':93.75,'wins':15},
          {'index':3,'name':'C','wins':3,'win':18.75,'best':100,'bestWins':16,'board':'1·武士刀','review':'verify'}]}");
        view.Receive(packet); hud.Open(view);
        var label=Field<Text>(hud,"actionLabel");
        var detail=Field<Text>(hud,"advice");
        var more=Field<CoachFace>(hud,"details");
        more.Click();
        Check(view.CanReview && label.text=="验证此阵" && VisibleBoard(hud).Contains("原位 3/16") &&
              VisibleBoard(hud).Contains("图中方案 16/16"), "Displayed win rate belongs to the wrong board");
        more.Click();
        var pending=(JObject)packet["rows"][1];
        pending["verifying"]=64;
        pending["verifyTotal"]=256;
        view.Receive(packet); hud.Paint(view);
        Check(!view.Busy && view.Checking && !Field<CoachFace>(hud,"action").raycastTarget &&
              view.Current.Rate(true)=="16/16" && label.text.Contains("64/256"),
              "Initial 16/16 must be readable while a second sample is pending");
        pending.Remove("verifying"); pending.Remove("verifyTotal");
        view.Receive(packet);
        view.Selected=1; hud.Paint(view);
        Check(label.text=="找全胜阵容","A non-perfect monster needs a new search");
        packet["focus"]=3; packet["reportId"]=2;
        var selected=packet["rows"][1];
        selected["review"]="seek";
        selected["audit"]=JObject.Parse(@"{'wins':254,'samples':256,'draws':1,'losses':1}");
        view.Receive(packet); hud.Paint(view);
        more.Click();
        Check(view.Selected==2 && !view.CanFold && label.text=="找全胜阵容" &&
              VisibleBoard(hud).Contains("1 负 1 平") && view.Current.Rate(true)=="99.2%" &&
              view.Current.Rate(false)=="18.8%", "A missed trial was hidden or changed the original result");
        more.Click();
        packet["stale"]=true; view.Receive(packet); hud.Paint(view);
        Check(!view.CanReview && label.text=="重新模拟" && detail.text.Contains("当前站位未测") &&
              Field<Text>(hud,"rightHeading").text=="旧方案", "Moved board still claimed a verified win rate");
        packet["stale"]=false; packet["mode"]="formation"; packet["samples"]=64;
        selected["damage"]=783; selected["kills"]=64; selected["review"]="verify";
        selected["audit"]=JObject.Parse(@"{'wins':256,'samples':256,'draws':0,'losses':0}");
        packet["reportId"]=3;
        view.Receive(packet); hud.Paint(view);
        Check(!view.CanFold && label.text=="再次验证" && detail.text.Contains("256/256 达标"),
              "A full benchmark must offer a new locked run, not close the panel");
        hud.Dispose();
    }

    private static void CheckTiers()
    {
        int calls=0, saved=0;
        var hud=new PveHud(()=>{},()=>calls++,i=>{},"F9",100,i=>{},null,i=>saved=i);
        while(!hud.Prepared) Step(hud);
        int count=GameObject.Total;
        var view=new PveView();
        var report=JObject.Parse(@"{'status':'ready','key':'a','mode':'formation','samples':64,
            'limit':32,'tested':17,'rosters':12,'targetHp':1700,'rows':[
            {'index':1,'name':'原位','kills':64,'recommended':true,'board':'A B','damage':2000}]}");
        view.Receive(report);
        hud.Open(view);
        var button=Field<CoachFace>(hud,"tierButton");
        var overlay=Field<CoachFace>(hud,"tierOverlay");
        var options=Field<CoachFace[]>(hud,"tierOptions");
        var hint=Field<Text>(hud,"hint");
        var label=Field<Text>(hud,"actionLabel");
        Check(view.CanFold && !hint.gameObject.activeInHierarchy && view.Rosters==12 && view.Tested==17 &&
              !Field<CoachFace>(hud,"details").gameObject.activeInHierarchy && VisibleBoard(hud)=="A B" &&
              Field<Text>(hud,"tierLabel").text.Contains("32"),
              "Confused the real number of combinations with the requested budget");
        for(int i=options.Length-1;i>=0;i--)
        {
            button.Click();
            Check(overlay.gameObject.activeInHierarchy,"Menu did not open");
            options[i].Click();
            Check(!overlay.gameObject.activeSelf && saved==PveView.Limits[i] &&
                  view.Limit==saved && calls==0 && view.Current.Board=="A B","Tier triggered an implicit simulation");
            Check(view.CanFold==(i==0) && (i==0 || label.text=="按此档模拟"),"Wrong tier refresh action");
        }
        button.Click();
        hud.Hide();
        hud.Open(view);
        Check(!overlay.gameObject.activeSelf,"Stale tier popup");
        report["mode"]="pve"; report["key"]="b";
        view.Receive(report); hud.Paint(view);
        button.Click(); options[2].Click();
        Check(saved==128 && !view.CanFold && Field<Text>(hud,"advice").gameObject.activeInHierarchy &&
              Field<Text>(hud,"advice").text.Contains("32 档"),"PvE tier switch lost the reported budget");
        report["status"]="running";
        view.Receive(report); hud.Paint(view);
        button.Click();
        Check(!button.raycastTarget && !overlay.gameObject.activeSelf && GameObject.Total==count,
              "Busy report switched tiers or rebuilt controls");
        hud.Dispose();
    }
    private static void CheckWindow()
    {
        int oldWidth=Screen.width,oldHeight=Screen.height;
        int closed=0,requested=0,saved=130;
        string frame=null;
        var hud=new PveHud(()=>closed++,()=>requested++,i=>requested++,"F9",130,i=>saved=i);
        hud.RestoreFrame("8888,-8888,920,1,1",s=>frame=s);
        hud.BindUpdates(()=>{},()=>{},()=>{});
        try
        {
            while(!hud.Prepared) Step(hud);
            int count=GameObject.Total;
            hud.Open(new PveView());
            var win=Field<RectTransform>(hud,"window");
            var bar=Field<Transform>(hud,"header").gameObject.GetComponent<CoachFace>();
            var hint=Field<Text>(hud,"sizeHint");
            var edges=Field<CoachFace[]>(hud,"grips");
            var tools=Field<RectTransform>(hud,"toolsBar");
            var tab=Field<CoachFace>(hud,"updateTab");
            CoachFace close=null;
            foreach(var child in tools.children)
            {
                var face=child.gameObject.GetComponent<CoachFace>();
                if(face==null || face==tab) continue;
                Check(face.gameObject.name=="收起" && close==null,"Extra zoom button in the title bar");
                close=face;
            }
            Check(win.sizeDelta.y<100 && !Field<CoachFace>(hud,"action").gameObject.activeInHierarchy &&
                  !hint.gameObject.activeInHierarchy && !hint.raycastTarget && tab.raycastTarget && close!=null &&
                  close.raycastTarget && close.rectTransform.anchoredPosition.x>=
                    tab.rectTransform.anchoredPosition.x+tab.rectTransform.sizeDelta.x+4,
                  "Loading controls, close, or update hit area");
            hud.Paint(new PveView {Status="idle"});
            Check(win.sizeDelta.y<140 && Field<Text>(hud,"emptyDesc").text.Contains("F9"),
                  "Idle page lost the configured shortcut");
            var v=new PveView();
            var report=JObject.Parse(@"{'key':'long','status':'ready','mode':'pve','samples':16,'rows':[
                {'index':1,'name':'极其漫长的中文野怪名称用于核对布局和边界','hp':100000,'wins':3,
                 'win':18.75,'best':100,'board':'1·甲','bestWins':16,'combatXp':3,
                 'pve':{'wonMs':160000,'peak':0,'minXp':3,'maxXp':3},
                 'originalPve':{'wonMs':37500,'peak':98765,'minXp':1,'maxXp':3}},
                {'index':2,'name':'乙','win':50,'wins':8}]}");
            v.Receive(report); hud.Paint(v);
            var rows=Field<CoachFace[]>(hud,"faces");
            var name=Field<Text[]>(hud,"names")[0];
            var stats=Field<Text[]>(hud,"paceLines");
            var hp=Field<Text[]>(hud,"hp")[0];
            Check(name.text.Contains("\n") && name.text.Replace("\n","")==v.Rows[0].Name &&
                  hp.text=="100000" && hp.rectTransform.anchoredPosition.x>=
                    name.rectTransform.anchoredPosition.x+name.rectTransform.sizeDelta.x &&
                  -rows[0].rectTransform.anchoredPosition.y+rows[0].rectTransform.sizeDelta.y<=
                    -rows[1].rectTransform.anchoredPosition.y,"Long name overlaps a number or the next row");
            Check(stats[0].text.Contains("10 秒") && stats[1].text=="" && stats[2].text=="经验 3 格" &&
                  stats[0].gameObject.activeInHierarchy && !Field<Text>(hud,"advice").gameObject.activeInHierarchy,
                  "Compact selection must show only the plan metrics");
            Field<CoachFace>(hud,"details").Click();
            var original=Field<Text[]>(hud,"originalLines");
            Check(original[0].gameObject.activeInHierarchy && original[0].text.Contains("原位  12.5 秒") &&
                  original[1].text.Contains("98765") && original[2].text=="经验 1–3 格" &&
                  stats[0].text.Contains("方案  10 秒") && stats[2].text=="经验 3 格","Lost paired results in details");
            Field<CoachFace>(hud,"details").Click();
            v.Selected=1; hud.Paint(v);
            Check(!stats[0].gameObject.activeInHierarchy,"Previous monster metrics survived row selection");
            v.Selected=0; hud.Paint(v);
            foreach(int h in new[]{720,900,1080,1440,2160})
            {
                Screen.width=h*16/9; Screen.height=h; hud.Tick(1);
                float scale=Field<Canvas>(hud,"canvas").scaleFactor;
                var origin=win.anchoredPosition;
                Check((origin.x+win.sizeDelta.x*win.localScale.x)*scale<=Screen.width+.01f &&
                      (-origin.y+win.sizeDelta.y*win.localScale.y)*scale<=Screen.height+.01f &&
                      origin.x>=0 && origin.y<=0 && scale>=.8f &&
                      (2*368+18)*scale<=Screen.width*.5f,"Viewport fit failed at "+h);
            }
            var twice=new UnityEngine.EventSystems.PointerEventData{clickCount=2};
            foreach(var control in new[]{bar,edges[7]})
            {
                control.OnPointerEnter(null);
                Check(hint.gameObject.activeInHierarchy && hint.text.Contains("双击复位"),"Reset hint missing");
                control.OnPointerClick(twice);
                control.OnPointerExit(null);
                Check(saved==100 && frame=="" && !hint.gameObject.activeInHierarchy && win.localScale.x==1 &&
                      win.anchoredPosition.x==18 && win.anchoredPosition.y==-36,"Frame reset or hover exit failed");
                edges[1].Drag(new Vector2(160,0)); edges[1].Release();
                Check(saved>100 && !string.IsNullOrEmpty(frame),"Resize preference not persisted");
            }
            close.OnPointerClick(new UnityEngine.EventSystems.PointerEventData{clickCount=1});
            Check(closed==1 && requested==0 && GameObject.Total==count,"Frame change started a request or allocated controls");
        }
        finally { hud.Dispose(); Screen.width=oldWidth; Screen.height=oldHeight; }
    }
    private static Image PortraitAt(PveHud hud,int index)
    {
        foreach(var t in Field<CoachFace[]>(hud,"faces")[index].transform.children)
        {
            var pic=t.gameObject.GetComponent<Image>();
            if(pic!=null) return pic;
        }
        throw new Exception("Missing portrait slot");
    }
    private static RawImage FrameAt(PveHud hud,int index)
    {
        foreach(var t in Field<CoachFace[]>(hud,"faces")[index].transform.children)
        {
            var frame=t.gameObject.GetComponent<RawImage>();
            if(frame!=null && t.gameObject.name=="事件框") return frame;
        }
        throw new Exception("Missing encounter frame");
    }
    private static void CheckMonsterPortraits()
    {
        var frame=JObject.Parse(@"{'run':'fixture','player':{'hero':'A'},'state':{'selection':['a','b','c']},
          'cards':[{'id':'c','tier':'Gold','type':'CombatEncounter','template':'33333333-3333-3333-3333-333333333333'},
                   {'id':'a','tier':'Silver','type':'CombatEncounter','template':'11111111-1111-1111-1111-111111111111'},
                   {'id':'b','tier':'Diamond','type':'CombatEncounter','template':'22222222-2222-2222-2222-222222222222'}]}");
        var packet=JObject.Parse(@"{'key':'pve','status':'ready','samples':16,'rows':[
          {'index':3,'name':'金宝箱怪','hp':300,'win':50,'wins':8,'best':75,'bestWins':12,
           'board':'0·甲','reason':'配对复测有明确改善','reasonCode':'improved',
           'layout':[{'id':1,'name':'甲','short':'甲','width':1,'from':1,'to':0}],
           'audit':{'samples':256,'wins':250},'originalAudit':{'samples':256,'wins':96},
           'pve':{'wonMs':3589400,'peak':641,'maxXp':3},'originalPve':{'wonMs':1497600,'peak':648,'maxXp':3},
           'combatXp':3},
          {'index':1,'name':'银宝箱怪','hp':100,'win':100,'wins':16},
          {'index':2,'name':'乙','hp':200,'win':75,'wins':12}]}");
        var view=new PveView();
        var hud=new PveHud(()=>{},()=>{},i=>view.Selected=i,"F9",100,_=>{});
        var first=ReportPage.Bind(frame);
        var shared=new Sprite{texture=new Texture(),rect=new Rect(0,0,512,512)};
        var other=new Sprite{texture=new Texture(),rect=new Rect(0,0,256,512)};
        int calls=0,projections=0,initial=RenderTexture.Live;
        var expected=new[]{"Silver","Diamond","Gold"};
        var borders=new RenderTexture[3];
        bool mapped=true;
        float oldTime=Time.unscaledTime;
        Action settle=()=>{for(int i=0;i<30;i++) {Time.unscaledTime+=.2f; hud.RefreshPictures();}};
        try
        {
            CardArtSource.FetchFrame=(id,i,tier)=>{
                projections++;
                mapped&=expected[i-1]==tier;
                var rt=new RenderTexture(128,128,0,RenderTextureFormat.RGB565);
                rt.Create();
                return borders[i-1]=rt;
            };
            CardArtSource.FetchMonster=(id,i)=>{
                calls++;
                mapped&=id[0]==('0'+i);
                return Task.FromResult(i==2?other:shared);
            };
            while(!hud.Prepared) Step(hud);
            view.Receive(packet); first.BindPortraits(view);
            Check(calls==0,"Fetched before opening an encounter");
            hud.Open(view); settle();
            var faces=Field<CoachFace[]>(hud,"faces");
            var names=Field<Text[]>(hud,"names");
            var heading=Field<Text>(hud,"nameHeading");
            var details=Field<CoachFace>(hud,"details");
            Check(mapped && calls==3 && projections==3 && view.Selected==2 && view.Current.Health==300 &&
                  Field<Text[]>(hud,"recommended")[2].text=="97.7%","Wire order changed the selected plan");
            for(int i=0;i<3;i++)
            {
                var picture=PortraitAt(hud,i);
                var border=FrameAt(hud,i);
                Check(border.gameObject.activeInHierarchy && !border.raycastTarget && border.texture==borders[i] &&
                      border.transform.parent==picture.transform.parent && border.transform.parent.children.IndexOf(border.transform)<
                      border.transform.parent.children.IndexOf(picture.transform),"Wrong event frame or portrait layer order");
                Check(picture.sprite==(i==1?other:shared) && picture.preserveAspect && !picture.raycastTarget &&
                      picture.gameObject.activeInHierarchy && !names[i].gameObject.activeSelf &&
                      Field<Text[]>(hud,"hp")[i].text==((i+1)*100).ToString(),"Art bled into another choice");
                faces[i].OnPointerEnter(null);
                Check(heading.text==view.Rows[i].Name,"Shared portrait lost its own name");
                faces[i].OnPointerExit(null);
                Check(heading.text=="野怪","Monster hover persisted");
                faces[i].Click(); hud.Paint(view); settle();
                Check(view.Selected==i && view.Current.Health==(i+1)*100 &&
                      (Field<RectTransform>(hud,"comparison").gameObject.activeInHierarchy==(i==2)),
                      "Selecting a shared illustration switched the wrong plan");
            }
            Check(calls==3 && projections==3 && RenderTexture.Live==initial+3,
                  "Row switches reloaded or shared the wrong event frames");
            details.Click();
            Check(VisibleBoard(hud)=="图中方案 250 胜 6 负" &&
                  !Field<RectTransform>(hud,"navigation").gameObject.activeInHierarchy &&
                  Field<Text[]>(hud,"originalLines")[1].text.Contains("648") &&
                  Field<Text[]>(hud,"paceLines")[1].text.Contains("641"),"Verbose text or lost audited stats");
            var tile=Field<CoachFace[]>(hud,"tiles")[0];
            tile.OnPointerEnter(null);
            var tip=Field<CoachFace>(hud,"cardTip").rectTransform;
            var board=Field<RectTransform>(hud,"comparison");
            float top=-board.anchoredPosition.y-tip.anchoredPosition.y;
            foreach(string field in new[]{"originalStrip","statsStrip"})
            {
                var band=Field<RectTransform>(hud,field);
                Check(top<=-band.anchoredPosition.y && top+tip.sizeDelta.y>=-band.anchoredPosition.y+band.sizeDelta.y,
                      "A popup cut a stat row in half");
            }
            tile.OnPointerExit(null);
            Check(!tip.gameObject.activeInHierarchy && Field<RectTransform>(hud,"statsStrip").gameObject.activeInHierarchy,
                  "Hover did not restore statistics");

            var late=new TaskCompletionSource<Sprite>();
            CardArtSource.FetchMonster=(id,i)=>late.Task;
            packet["key"]="waiting";
            view.Receive(packet); first.BindPortraits(view); hud.Paint(view); hud.RefreshPictures();
            Check(PortraitAt(hud,0).sprite==null && names[0].gameObject.activeInHierarchy &&
                  RenderTexture.Live==initial && FrameAt(hud,0).texture==null,"Missing loading fallback or stale frame");
            frame=(JObject)frame.DeepClone();
            frame["state"]["selection"]=new JArray("b");
            Check(!first.Matches(frame),"Reordered event retained its old identity");
            var next=ReportPage.Bind(frame);
            expected[0]="Diamond";
            packet["key"]="single";
            packet["rows"]=new JArray(new JObject{{"index",1},{"name","单选"},{"hp",200}});
            CardArtSource.FetchMonster=(id,i)=>Task.FromResult(id.StartsWith("2") && i==1?other:null);
            view.Receive(packet); next.BindPortraits(view); hud.Paint(view);
            late.SetResult(shared); settle();
            Check(mapped && PortraitAt(hud,0).sprite==other && PortraitAt(hud,1).sprite==null &&
                  projections==4 && FrameAt(hud,0).texture==borders[0] && FrameAt(hud,1).texture==null &&
                  !faces[2].gameObject.activeSelf && !details.gameObject.activeSelf &&
                  !Field<bool>(hud,"expanded"),"Late image or details leaked across events");
            borders[0].Release(); settle();
            Check(projections==5 && RenderTexture.Live==initial+1 && borders[0].IsCreated(),
                  "Lost projection did not recover");
            expected[0]="Legendary";
            frame=(JObject)frame.DeepClone();
            frame["cards"][2]["tier"]="Legendary";
            Check(!next.Matches(frame),"Tier change retained an obsolete event frame");
            packet["key"]="legendary";
            view.Receive(packet); ReportPage.Bind(frame).BindPortraits(view); hud.Paint(view); settle();
            Check(mapped && projections==6 && FrameAt(hud,0).texture==borders[0] && RenderTexture.Live==initial+1,
                  "Legendary single-choice frame inherited a different tier");
            hud.Hide();
            Check(PortraitAt(hud,0).sprite==null && other.texture!=null && RenderTexture.Live==initial,
                  "Closed HUD retained the frame or destroyed borrowed art");
            CardArtSource.FetchFrame=(id,i,tier)=>null;
            hud.Open(view); settle();
            Check(!FrameAt(hud,0).gameObject.activeSelf && PortraitAt(hud,0).sprite==other,
                  "A missing frame suppressed a valid portrait");
            hud.Hide();
            int failed=0;
            CardArtSource.FetchMonster=(id,i)=>{failed++;return Task.FromException<Sprite>(new Exception("missing"));};
            hud.Open(view); settle(); settle();
            Check(failed==4 && names[0].gameObject.activeInHierarchy && PortraitAt(hud,0).sprite==null,
                  "No fallback or unlimited retries after failure");
            Console.WriteLine("PASS: 3/1/2, shared art, selected metrics, hover, single choice, replacement and retries");
        }
        finally { hud.Dispose(); Time.unscaledTime=oldTime; CardArtSource.FetchMonster=null; CardArtSource.FetchFrame=null; }
    }
    private static void CheckShop()
    {
        int requests=0; string saved=null;
        var hud=new PveHud(()=>{},()=>requests++,i=>requests++,"F9",100,i=>{});
        hud.RestoreFrame("",s=>saved=s);
        while(!hud.Prepared) Step(hud);
        var view=new PveView();
        var packet=JObject.Parse(@"{'status':'ready','mode':'formation','reportId':12,'key':'store',
          'day':4,'targetHp':1000,'samples':16,'limit':512,'microTested':92,'microTotal':92,
          'rows':[{'index':1,'name':'原位','samples':16,'damage':1234,'board':'0·鱼',
          'layout':[{'id':1,'short':'鱼','name':'食人鱼','width':1,'from':0,'to':0}]}],
          'shop':{'samples':16,'offers':[{'name':'鲸'}],'rows':[
          {'name':'原位','mean':11.2,'seconds':8,'kills':16,'damage':1120,'stable':false,
           'layout':[{'id':1,'short':'鱼','name':'鱼','width':1,'from':0,'to':0}]},
          {'name':'鲸','mean':10.3,'seconds':7,'kills':16,'damage':1070,'stable':true,'offers':[0],
           'layout':[{'id':1,'short':'鱼','name':'鱼','width':1,'from':0,'to':1,
            'cdBefore':4600,'cdAfter':3849,'hitBefore':185,'hitAfter':135},
           {'id':2,'short':'鲸','name':'鲸','width':1,'from':-1,'to':0,'purchased':true}]}]}}");
        foreach(JObject row in packet["shop"]["rows"])
        {
            var c=new JArray();
            for(int i=0;i<121;i++) c.Add(i*42);
            row["curve"]=c;
        }
        int count=GameObject.Total;
        view.Limit=512; view.Receive(packet); hud.Open(view);
        var panel=Field<RectTransform>(hud,"window");
        var title=Field<Text>(hud,"title");
        Check(title.text=="商店配阵" && panel.sizeDelta.x==368 && Field<Text>(hud,"shopSummary").text=="鲸",
              "Wrong item comparison");
        Check(Field<Text[]>(hud,"itemGains")[0].text=="快 0.90 秒" &&
              !Field<Text[]>(hud,"reached")[1].gameObject.activeInHierarchy &&
              Field<CoachFace[]>(hud,"stocks")[0].rectTransform.anchoredPosition.y==-46,
              "Missing per-item gains or a gap before the store");
        Check(!Field<CoachFace>(hud,"graphFrame").gameObject.activeInHierarchy &&
              !Field<Text>(hud,"shopMoves").gameObject.activeInHierarchy,"Tall shop extras shown by default");
        Field<CoachFace>(hud,"shopDetail").Click();
        Check(Field<Text>(hud,"shopMoves").text.Contains("1000～2000 血") &&
              Field<Text>(hud,"shopMoves").text.Contains("每档 16 场"),"Shop sample details not recoverable");
        Field<CoachFace>(hud,"shopDetail").Click();
        Field<CoachFace>(hud,"chartToggle").Click();
        Check(Field<CoachFace>(hud,"graphFrame").gameObject.activeInHierarchy,"Shop chart did not open");
        Check(Field<Text>(hud,"shopSteps").text.Contains("五档平均快 0.90 秒") &&
              Field<Text>(hud,"graphDelta").text.Contains("1000 血 · 快 1 秒") &&
              Field<Text[]>(hud,"graphValues")[0].text.Contains("持有") && Field<Text[]>(hud,"graphValues")[1].text.Contains("所选"),
              "Five-level comparison mixed with the single HP line");
        Check(Field<RectTransform>(hud,"shopResult").anchoredPosition.y>Field<RectTransform>(hud,"shopTable").anchoredPosition.y,
              "Purchase decision is below the narrow table");
        Field<CoachFace[]>(hud,"tiles")[0].Inspect(true);
        Check(Field<Text>(hud,"moveHint").text.Contains("商店") && Field<Text>(hud,"moveHint").text.Contains("鲸"),
              "Missing purchased card source");
        Field<CoachFace[]>(hud,"tiles")[1].Inspect(true);
        Check(Field<Text>(hud,"moveHint").text.Contains("4.6→3.85") &&
              Field<Text>(hud,"moveHint").text.Contains("185→135"),"Cooldown or damage change missing");
        Field<CoachFace[]>(hud,"buys")[0].Click();
        Check(Field<Text>(hud,"shopSummary").text=="持有最优 · 原位","Wrong owned baseline");
        Check(!Field<Text[]>(hud,"graphValues")[1].gameObject.activeSelf &&
              !Field<DamageChart>(hud,"graph").Draws(1),"No-buy baseline compared with itself");
        Field<CoachFace[]>(hud,"buys")[1].Click();
        Check(Field<Text>(hud,"shopSummary").text=="鲸","Could not reselect item");
        Field<CoachFace[]>(hud,"stocks")[0].Click();
        var grip=Field<CoachFace[]>(hud,"grips")[1];
        var curve=Field<PveView>(hud,"chartView");
        grip.Drag(new Vector2(40,0));
        Check(curve==Field<PveView>(hud,"chartView"),"Resizing within a column re-read the curves");
        grip.Drag(new Vector2(368,0)); grip.Release();
        Check(panel.sizeDelta.x==736 && !string.IsNullOrEmpty(saved),"Horizontal drag did not produce saved columns");
        var below=Field<CoachFace[]>(hud,"grips")[3];
        below.Drag(new Vector2(0,440)); below.Release();
        Check(!Field<CoachFace>(hud,"graphFrame").gameObject.activeSelf,"Short report still draws graph");
        grip.DoubleClick();
        Check(panel.sizeDelta.x==368 && saved=="","Frame was not reset");
        Field<CoachFace>(hud,"shopTab").Click();
        Check(title.text=="站位优化" && Field<Text>(hud,"moveHint").text=="","Could not return to held report");
        Check(view.MicroTested==92 && view.MicroTotal==92 && VisibleBoard(hud)=="" &&
              !Field<CoachFace>(hud,"details").gameObject.activeInHierarchy,
              "Micro-test metadata was lost or leaked onto the held report");
        Field<CoachFace>(hud,"shopTab").Click();
        // A held copy can have Tiny. Source the offer geometry from the bought
        // copy in its own plan. Also exercise the second page of stock.
        var shop=(JObject)packet["shop"];
        var offers=(JArray)shop["offers"];
        var plans=(JArray)shop["rows"];
        string longName="收容所谢尔比的包裹与长名称商品";
        for(int i=0;i<4;i++)
        {
            if(i>0)
            {
                offers.Add(offers[0].DeepClone());
                plans.Add(plans[1].DeepClone());
            }
            string id="00000000-0000-0000-0000-00000000000"+(i+1);
            offers[i]["template"]=id;
            var plan=plans[i+1];
            plan["offers"]=new JArray(i);
            plan["layout"][0]["template"]=id;
            plan["layout"][0]["to"]=4;
            plan["layout"][1]["template"]=id;
            plan["layout"][1]["width"]=i%3+1;
        }
        offers[3]["name"]=longName;
        packet["reportId"]=13;
        CardArtSource.Fetch=id=>System.Threading.Tasks.Task.FromResult(new Texture{width=256,height=256});
        try
        {
            view.Receive(packet); hud.Paint(view);
            for(int pass=0;pass<12;pass++) hud.RefreshPictures();
            for(int i=0;i<3;i++)
            {
                var picture=Field<RawImage[]>(hud,"offerArt")[i];
                var size=picture.rectTransform.sizeDelta;
                Check(picture.gameObject.activeInHierarchy && !picture.raycastTarget &&
                      Math.Abs(size.x*2-size.y*(i+1))<.001f,"Incorrect purchased card aspect");
            }
            Field<CoachFace>(hud,"shopMore").Click();
            var offer=Field<CoachFace[]>(hud,"stocks")[0];
            offer.OnPointerEnter(null);
            var full=Field<Text>(hud,"offerName");
            Check(full.gameObject.activeInHierarchy && !full.raycastTarget && full.text==longName &&
                  Field<Text[]>(hud,"itemNames")[0].text.EndsWith("…"),"Missing full stock name on hover");
            offer.OnPointerExit(null);
            offer.Click();
            Check(!full.gameObject.activeInHierarchy && Field<JObject>(hud,"picked")==plans[4] &&
                  !Field<CoachFace[]>(hud,"buys")[2].gameObject.activeSelf,"Wrong second-page offer filter");
        }
        finally { CardArtSource.Fetch=null; }
        packet["reportId"]=14;
        foreach(JObject r in plans) {r["kills"]=0; r["mean"]=30; r["seconds"]=0;}
        plans[0]["damage"]=640;plans[1]["damage"]=770;
        view.Receive(packet); hud.Paint(view);
        Check(Field<Text>(hud,"metricHeading").text=="30秒伤害" &&
              Field<Text[]>(hud,"itemGains")[0].text=="+130 伤害" &&
              Field<Text[]>(hud,"deltaLabel")[1].text=="+130","All misses hid damage gains");
        packet["reportId"]=15;
        plans[1]["kills"]=8;
        view.Receive(packet); hud.Paint(view);
        Check(Field<Text[]>(hud,"reached")[1].gameObject.activeInHierarchy &&
              Field<Text[]>(hud,"reached")[1].text=="8/16" &&
              Field<Text>(hud,"metricHeading").text=="均时(秒)","Mixed samples missed hit counts");
        packet["reportId"]=16;
        plans.Clear();
        shop["message"]="缺少可对比的战斗数据";
        view.Receive(packet); hud.Paint(view);
        Check(title.text=="商店配阵" && Field<Text>(hud,"shopEmpty").gameObject.activeInHierarchy &&
              !Field<CoachFace>(hud,"graphFrame").gameObject.activeInHierarchy &&
              !Field<RectTransform>(hud,"comparison").gameObject.activeInHierarchy &&
              !Field<RectTransform>(hud,"shopTable").gameObject.activeInHierarchy,
              "A store without measured rows disappeared or showed stale combat numbers");
        Field<CoachFace>(hud,"shopTab").Click();
        Check(title.text=="站位优化","Missing owned tab for empty store");
        Field<CoachFace>(hud,"shopTab").Click();
        Check(title.text=="商店配阵","Missing return tab for empty store");
        packet["stale"]=true; view.Receive(packet); hud.Paint(view);
        Check(!Field<RectTransform>(hud,"shopRoot").gameObject.activeInHierarchy,"Old shopping list left active");
        Check(requests==0 && count==GameObject.Total,"Shop display change issued a simulation or rebuilt UI");
        hud.Dispose();
    }
    public static void Run()
    {
        var hud=Create();
        while(!hud.Prepared)
        {
            Step(hud);
            var root=Field<RectTransform>(hud,"window");
            Check(root==null || !root.gameObject.activeInHierarchy,"Visible during preparation");
        }
        int count=GameObject.Total, fonts=Font.Created, stages=hud.Stage;
        var view=new PveView();
        hud.Open(view);
        Check(Field<RectTransform>(hud,"window").gameObject.activeInHierarchy,"First open lost");
        view.Receive(JObject.Parse(@"{'status':'ready','key':'x','mode':'formation','samples':16,
          'rows':[{'index':1,'name':'Original','kills':16,'board':'A B C','damage':304}]}"));
        hud.Paint(view);
        hud.Park();
        hud.Open(view);
        Check(GameObject.Total==count && Font.Created==fonts,"Open or paint constructed controls");
        hud.Dispose();
        for(int at=0;at<stages;++at)
        {
            foreach(bool close in new[]{false,true})
            {
                hud=Create();
                for(int i=0;i<at;i++) Step(hud);
                hud.Open(new PveView());
                hud.Paint(view);
                if(close) hud.Hide();
                while(!hud.Prepared) Step(hud);
                Check(Field<RectTransform>(hud,"window").gameObject.activeInHierarchy!=close,
                      "Early open/close misapplied at step "+at);
                if(!close) Check(Field<Text>(hud,"title").text=="站位优化","Lost latest view");
                hud.Dispose();
            }
        }
        CheckUpdates(view);
        CheckTarget();
        CheckStructuredMessages();
        CheckReopen();
        CheckChartWindow();
        CheckComparison();
        CheckThumbnails();
        CheckThumbnailAspect();
        CheckTiers();
        CheckVerification();
        CheckWindow();
        CheckMonsterPortraits();
        CheckShop();
        Console.WriteLine("PASS: "+stages+" stages, early open and cancellation, update controls, no new controls on open");
    }
}
