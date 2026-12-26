using System;
using System.Reflection;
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
        Console.WriteLine("PASS: "+stages+" stages, early open and cancellation, no new controls on open");
    }
}
