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
        Console.WriteLine("PASS: "+stages+" stages, early open and cancellation, update controls, no new controls on open");
    }
}
