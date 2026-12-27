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
    private static T Field<T>(PveHud hud,string name)
    {
        return (T)typeof(PveHud).GetField(name, BindingFlags.NonPublic|BindingFlags.Instance).GetValue(hud);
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
            Check(label.text.Contains("下载") && File.ReadAllLines(events).Length==1,"Manual check duplicated");
            button.Click(); button.Click();
            AwaitStatus(client,hud,"已下载并校验");
            Check(!button.raycastTarget && pending=="99.1.0" && label.text=="等待退出游戏","Queue not persisted");
            var lines=File.ReadAllLines(events);
            using(var host=Process.GetCurrentProcess())
                Check(lines.Length==2 && lines[0]==RuntimePaths.Version &&
                      lines[1]==lines[0]+" 99.1.0 "+new string('a',64)+" "+host.Id,"Wrong install arguments");
            hud.Hide();
            client=start();
            client.Poll(hud,11);
            Check(Field<Text>(hud,"updateStatus").text.Contains("上次更新未完成") &&
                  File.ReadAllLines(events).Length==2,"Pending update not reported or startup check too early");
            client.Poll(hud,12);
            AwaitStatus(client,hud,"发现新版 v99.1.0");
            Check(File.ReadAllLines(events).Length==3 && Field<GameObject>(hud,"dockDot").activeSelf &&
                  !Field<RectTransform>(hud,"window").gameObject.activeSelf,"Startup check should only set a badge");
            Console.WriteLine("PASS: offline update client, opt-in, manual and startup checks, queued install, retry");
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
        Check(values[2].text=="换阵 3840" && graph.Cursor==120,"30 second totals wrong");
        graph.OnDrag(new UnityEngine.EventSystems.PointerEventData{position=new Vector2(140,20)});
        Check(values[0].text=="原位 1800" && values[1].text=="换位 1860" && graph.Cursor==60,"Drag readout");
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
        Check(Field<Text[]>(hud,"hp")[0].text=="—","Old kills shown under new HP");
        Check(!Field<Text>(hud,"advice").text.Contains("推荐") && !Field<CoachFace>(hud,"action").raycastTarget,
              "Stale projection still allowed a recommendation or a retry");
        report["targetHp"]=3250; report["basisHp"]=2760; report["targetRequest"]=4;
        view.Receive(report); hud.Paint(view);
        Check(!view.Adjusting && view.Projection && !view.CanFold && Field<Text>(hud,"hpHeading").text=="达标","Threshold presented as real kill");
        reset.Click(); report["targetHp"]=2760; report["targetRequest"]=5;
        view.Receive(report); hud.Paint(view);
        Check(!view.Adjusting && view.DisplayHp==2760 && view.CanFold,"Reset failed");
        sub.Click(); hud.Paint(view);
        Check(view.DraftHp==2500,"Lower target failed");
        Check(!view.ExpireTarget(12) && view.ExpireTarget(13) && view.DisplayHp==2760,"Lost reply left HUD locked");
        sub.Click();
        report["targetHp"]=2500; report["targetRequest"]=view.TargetRequest; report["status"]="running";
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
        CheckTiers();
        Console.WriteLine("PASS: "+stages+" stages, early open and cancellation, update controls, no new controls on open");
    }
}
