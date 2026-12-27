using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;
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
        Check(hud.Stage<32, "Preparation did not complete");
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
        graph.OnDrag(new UnityEngine.EventSystems.PointerEventData{position=new Vector2(140,20)});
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
            'samples':64,'limit':24,'rows':[{'index':1,'name':'原位','board':'3·A','damage':40},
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
            Check(view.ReportId==1 && view.CanFold && third.text.Contains("荐") &&
                  advisory.text.Contains("推荐") && VisibleBoard(hud).Contains("下 A → 上 B"),
                  "Baseline report did not commit");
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
        var values=Field<Text[]>(hud,"graphValues");
        var time=Field<Text>(hud,"graphTime");
        Check(graph.End==28 && graph.Cursor==28 && time.text=="7 秒" && ticks[7].text=="7s","Fast timeline");
        Check(graph.Ceiling<10000 && !graph.Clipped && values[2].text=="换阵 6972","Tail flattened chart");
        var mesh=new VertexHelper();
        typeof(DamageChart).GetMethod("OnPopulateMesh",BindingFlags.NonPublic|BindingFlags.Instance)
            .Invoke(graph,new object[]{mesh});
        Check(mesh.currentVertCount<1000 && mesh.currentVertCount>600,"Hidden samples still drawn");
        graph.OnDrag(new UnityEngine.EventSystems.PointerEventData{position=new Vector2(140,0)});
        Check(graph.Cursor==14 && time.text=="3.5 秒" && values[0].text=="原位 3458","Wrong zoomed readout");
        view.Selected=2;
        hud.Paint(view);
        Check(graph.Cursor==14,"Row selection jumped the cursor");
        graph.OnPointerExit(null);
        Check(graph.Cursor==28,"Pointer exit restored hidden tail");
        rows[1]["seconds"]=7.02;
        view.Receive(report); hud.Paint(view);
        Check(graph.End==29 && graph.Clipped && graph.Ceiling<=14000 && graph.Cursor==29,
              "Mean kill or outlier bound lost");
        Check(ticks[graph.Intervals].text=="7.25s" && !ticks[7].gameObject.activeSelf,"Stale tick label");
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
            for(int i=1;i<=graph.Intervals;i++)
                Check(graph.Tick(i)>graph.Tick(i-1) && ticks[i].gameObject.activeSelf,"Tick order");
        }
        Array.Clear(view.Rows[0].Curve,0,121);
        hud.Paint(view);
        Check(graph.End==120 && time.text=="30 秒" && values[1].text=="换位 —","No crossing fallback");
        Check(GameObject.Total==count,"Zoom created controls");
        hud.Dispose();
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
          {'index':2,'name':'仅换位','damage':332,'board':'3·武士刀 5·钢琴 7·食人鱼','recommended':true,
          'layout':[{'id':1,'name':'食人鱼','short':'食人鱼','width':1,'from':2,'to':7},
                    {'id':2,'name':'武士刀','short':'武士刀','width':2,'from':3,'to':3},
                    {'id':3,'name':'钢琴','short':'钢琴','width':2,'from':5,'to':5},
                    {'id':4,'name':'斧头','short':'斧头','width':1,'from':7,'to':2}]},
          {'index':3,'name':'仓库换阵','damage':330,'board':'5·食人鱼','layout':[
                    {'id':1,'name':'食人鱼','short':'金食人鱼','tier':'金','width':1,'from':2,'to':-1},
                    {'id':5,'name':'食人鱼','short':'铜食人鱼','tier':'铜','width':1,'from':-1,'to':5,'source':8}]}]}");
        view.Receive(report); hud.Open(view);
        var tiles=Field<CoachFace[]>(hud,"tiles");
        var dirs=Field<Text[]>(hud,"directions");
        var hint=Field<Text>(hud,"moveHint");
        var shown=Field<RectTransform>(hud,"comparison").gameObject;
        var proposed=Field<Text>(hud,"proposedLabel");
        Check(view.Selected==1 && proposed.text=="推荐" && hint.text.Contains("互换") &&
              dirs[7].text=="2→7" && dirs[2].text=="7→2","Swap label or direction");
        Check(!tiles[0].gameObject.activeSelf && !tiles[18].gameObject.activeSelf &&
              !tiles[4].gameObject.activeSelf && tiles[13].rectTransform.sizeDelta.x==60 &&
              !dirs[3].gameObject.activeSelf,"Locked slots, double width or static item");
        tiles[2].OnPointerEnter(null);
        Check(hint.text.Contains("食人鱼") && tiles[17].Edge.g==PveHud.Light.g &&
              tiles[12].Edge.g!=PveHud.Light.g,"Did not highlight exactly the same copy");
        tiles[2].OnPointerExit(null);
        Check(hint.text.Contains("互换"),"Lost default hint");
        Field<CoachFace>(hud,"details").Click();
        Check(VisibleBoard(hud).Contains("钢琴"),"Full board hidden in details");
        Field<CoachFace>(hud,"details").Click();
        view.Selected=2; hud.Paint(view);
        Check(proposed.text=="方案" && hint.text.Contains("收起 金食人鱼") && hint.text.Contains("换入 铜食人鱼") &&
              dirs[5].text=="换入" && !tiles[12].raycastTarget && tiles[15].raycastTarget,
              "Stash swap or blank cell");
        tiles[15].OnPointerEnter(null);
        Check(hint.text.Contains("仓库8 → 5"),"Missing stash source");
        view.Selected=0; hud.Paint(view);
        Check(!proposed.gameObject.activeSelf && !tiles[15].gameObject.activeSelf &&
              hint.text.Contains("悬停"),"Unchanged row retained previous result");
        view.Selected=1;
        report["stale"]=true; view.Receive(report); hud.Paint(view);
        Check(shown.activeInHierarchy && proposed.text=="方案" &&
              Field<Text>(hud,"originalLabel").text=="旧位" && dirs[7].text=="2→7" &&
              Field<Text>(hud,"advice").text.StartsWith("调整前战报"),
              "A partial move hid the measured plan or presented it as current");
        report["stale"]=false;
        var row=report["rows"][1];
        row["layout"][0]["to"]=4;
        view.Receive(report); hud.Paint(view);
        Check(view.Current.Layout==null && !shown.activeInHierarchy && VisibleBoard(hud).Contains("钢琴"),
              "Overlapping board did not fall back to text");
        row["layout"][0]["to"]=7;
        report["mode"]="pve"; report["key"]="pve";
        row["best"]=93; row["win"]=68;
        view.Receive(report); view.Selected=1; hud.Paint(view);
        Check(shown.activeInHierarchy && proposed.text=="推荐","Monster plan missing");
        row["best"]=68; view.Receive(report); hud.Paint(view);
        Check(!shown.activeInHierarchy && GameObject.Total==total,"PvE tie gave advice or allocated controls");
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
            'limit':24,'tested':17,'rosters':12,'targetHp':1700,'rows':[
            {'index':1,'name':'原位','kills':64,'recommended':true,'board':'A B','damage':2000}]}");
        view.Receive(report);
        hud.Open(view);
        var button=Field<CoachFace>(hud,"tierButton");
        var overlay=Field<CoachFace>(hud,"tierOverlay");
        var options=Field<CoachFace[]>(hud,"tierOptions");
        var hint=Field<Text>(hud,"hint");
        var label=Field<Text>(hud,"actionLabel");
        Check(view.CanFold && hint.text.Contains("12阵容") && hint.text.Contains("17站位"),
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
        Check(saved==128 && !view.CanFold,"PvE tier switch lost");
        report["status"]="running";
        view.Receive(report); hud.Paint(view);
        button.Click();
        Check(!button.raycastTarget && !overlay.gameObject.activeSelf && GameObject.Total==count,
              "Busy report switched tiers or rebuilt controls");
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
        CheckTiers();
        Console.WriteLine("PASS: "+stages+" stages, early open and cancellation, update controls, no new controls on open");
    }
}
