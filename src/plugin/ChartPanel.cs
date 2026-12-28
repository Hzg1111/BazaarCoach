using System;
using UnityEngine;
using UnityEngine.UI;

internal sealed partial class PveHud
{
    private const int PlotX=54, PlotY=63, PlotWidth=268, PlotHeight=112;
    private CoachFace compareMode;
    private bool? pairPreference;
    private Text compareLabel, graphDelta, graphMiddle;

    private void BuildGraph()
    {
        var p=content.transform;
        graphToggle=Face(p,"切换伤害曲线",226,182,64,26,Button,Line,6,delegate {
            graphHidden=!graphHidden;
            if(lastView!=null) Paint(lastView);
        });
        graphButton=Label(graphToggle.transform,"伤害图",0,0,64,26,14,Gold,TextAnchor.MiddleCenter);
        graphFrame=Face(p,"平均累计伤害",10,0,348,206,Base,Line,8);
        var frame=graphFrame.transform;
        Label(frame,"累计伤害",10,4,68,23,15,Body,TextAnchor.MiddleLeft,true);
        graphDelta=Label(frame,"",79,4,180,23,13,Soft,TextAnchor.MiddleCenter);
        compareMode=Face(frame,"切换对比范围",265,4,75,24,Button,Border,5,delegate {
            if(lastView==null || !lastView.HasCurve) return;
            pairPreference=!graph.PairOnly;
            Paint(lastView);
        });
        compareLabel=Label(compareMode.transform,"仅看对比",0,0,75,24,13,Light,TextAnchor.MiddleCenter);
        graphTime=Label(frame,"",4,29,58,23,13,Soft,TextAnchor.MiddleCenter);
        for(int i=0;i<3;i++)
            graphValues[i]=Label(frame,"",62+94*i,29,93,23,13,DamageChart.Ink[i],TextAnchor.MiddleCenter,true);
        graph=Node(frame,"按住拖动查看累计伤害",PlotX,PlotY,PlotWidth,PlotHeight).gameObject.AddComponent<DamageChart>();
        graph.raycastTarget=true;
        graph.Readout=ShowDamage;
    }
    private void BuildGraphScale()
    {
        var p=graphFrame.transform;
        graphHigh=Label(p,"",1,PlotY-9,48,18,13,Quiet,TextAnchor.MiddleRight);
        graphTarget=Label(p,"",1,0,48,18,13,DamageChart.Threshold,TextAnchor.MiddleRight);
        graphMiddle=Label(p,"",1,0,48,18,13,Quiet,TextAnchor.MiddleRight);
        Label(p,"0",1,PlotY+PlotHeight-9,48,18,13,Quiet,TextAnchor.MiddleRight);
        for(int i=0;i<graphTicks.Length;i++)
            graphTicks[i]=Label(p,"",0,181,50,19,13,Soft,TextAnchor.MiddleCenter);
    }
    private static string Amount(long n)
    {
        if(n>=1000000) return (n/1000000.0).ToString("0.#")+"M";
        return n>=10000?(n/1000.0).ToString("0.#")+"k":n.ToString();
    }
    private void ShowDamage(int point)
    {
        var data=chartView??lastView;
        bool shop=data!=null && data!=lastView;
        string baseline=shop?"不买":"原位";
        graphTime.text=(point*.25f).ToString("0.##")+" 秒";
        bool two=graph.PairOnly && graph.Compared!=0;
        for(int i=0;i<3;i++)
        {
            var curve=data?.Rows[i]?.Curve;
            var label=graphValues[i];
            label.gameObject.SetActive(!(shop && i==2) && (!two || graph.Draws(i)));
            if((shop && i==2) || (two && !graph.Draws(i))) continue;
            int width=two||shop?140:94;
            label.rectTransform.anchoredPosition=new Vector2(62+width*(two && i!=0?1:i),-29);
            label.rectTransform.sizeDelta=new Vector2(width-1,23);
            label.text=(shop?(i==0?baseline:"所选"):shortNames[i])+" "+(curve==null?"—":curve[point].ToString());
        }
        int idx=graph.Compared;
        graphDelta.color=Soft;
        graphDelta.text="按住曲线拖动";
        if(idx==0 || !graph.Draws(0)) return;
        var a=data.Rows[0]; var b=data.Rows[idx];
        string which=shop?"所选":shortNames[idx];
        if(graph.Inspecting || lastView.Adjusting || lastView.TargetPending ||
           (lastView.Projection && !lastView.HealthReplayed))
        {
            long gap=b.Curve[point]-a.Curve[point];
            graphDelta.text=gap==0?which+"与"+baseline+"伤害相同":
                which+"比"+baseline+(gap>0?"多 ":"少 ")+Math.Abs(gap).ToString("N0");
            graphDelta.color=gap>0?Green:gap<0?Orange:Soft;
        }
        else if(a.Kills>0 && b.Kills>0 && a.Seconds>=0 && b.Seconds>=0)
        {
            // The crossing of a mean curve is not the mean time of successful trials.
            double diff=Math.Round(a.Seconds-b.Seconds,2);
            graphDelta.text=diff==0?which+"与"+baseline+"达标均时相同":
                which+"达标平均"+(diff>0?"快 ":"慢 ")+Math.Abs(diff).ToString("0.##")+" 秒";
            graphDelta.color=diff>0?Green:diff<0?Orange:Soft;
        }
        else if(a.Kills>=0 && b.Kills>=0)
            graphDelta.text=a.Kills==0 && b.Kills==0?"两套均未达标":a.Kills==0?"仅"+which+"达标":"仅原位达标";
    }
    private int PaintGraph(PveView v,int footer)
    {
        chartView=v;
        graphFrame.rectTransform.anchoredPosition=new Vector2(10,-footer);
        bool both=v.Rows[1]?.Curve!=null && v.Rows[2]?.Curve!=null;
        graph.PairOnly=both && (pairPreference ?? (v.Rows[1].Recommended || v.Rows[2].Recommended));
        graph.Bind(v);
        compareMode.gameObject.SetActive(both);
        compareLabel.text=graph.PairOnly?"显示全部":"仅看对比";
        compareMode.color=graph.PairOnly?Selected:Button;
        graphTarget.text=v.DisplayHp.ToString();
        graphTarget.rectTransform.anchoredPosition=new Vector2(1,-(PlotY-9+PlotHeight*(1-graph.TargetFraction)));
        graphMiddle.gameObject.SetActive(graph.MidFraction>0);
        if(graph.MidFraction>0)
        {
            graphMiddle.text=Amount((long)Math.Round(graph.Ceiling*graph.MidFraction));
            graphMiddle.rectTransform.anchoredPosition=new Vector2(1,-(PlotY-9+PlotHeight*(1-graph.MidFraction)));
        }
        graphHigh.text=Amount((long)graph.Ceiling)+(graph.Clipped?"+":"");
        for(int i=0;i<graphTicks.Length;i++)
        {
            var label=graphTicks[i];
            label.gameObject.SetActive(i<=graph.Intervals);
            if(i>graph.Intervals) continue;
            int point=graph.Tick(i);
            label.text=(point*.25f).ToString("0.##")+(point==graph.End?"s":"");
            label.rectTransform.anchoredPosition=new Vector2(PlotX-25+PlotWidth*(float)point/graph.End,-181);
        }
        return footer+211;
    }
}
