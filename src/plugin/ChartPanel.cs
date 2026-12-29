using System;
using UnityEngine;
using UnityEngine.UI;

internal sealed partial class PveHud
{
    private const int PlotX=54, PlotY=56, PlotWidth=268, PlotHeight=112;
    private const int TickY=PlotY+PlotHeight+3, GraphHeight=TickY+28;
    private const int LegendY=26, LegendHeight=20;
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
        graphButton=Label(graphToggle.transform,"伤害图",0,0,64,26,14,Body,TextAnchor.MiddleCenter);
        graphFrame=Face(p,"平均累计伤害",10,0,348,GraphHeight-5,Base,default(Color32),6);
        var frame=graphFrame.transform;
        Label(frame,"累计伤害",9,2,68,23,14,Body);
        graphDelta=Label(frame,"",77,3,182,23,13,Soft,TextAnchor.MiddleCenter);
        graphDelta.resizeTextMinSize=11;
        compareMode=Face(frame,"切换对比范围",265,3,75,24,Button,Line,5,delegate {
            if(lastView==null || !lastView.HasCurve) return;
            pairPreference=!graph.PairOnly;
            Paint(lastView);
        });
        compareLabel=Label(compareMode.transform,"仅看对比",0,0,75,24,13,Body,TextAnchor.MiddleCenter);
        graphTime=Label(frame,"",4,LegendY,58,LegendHeight,13,Soft,TextAnchor.MiddleCenter);
        graphTime.resizeTextMinSize=11;
        for(int i=0;i<3;i++)
        {
            graphValues[i]=Label(frame,"",62+94*i,LegendY,93,LegendHeight,14,DamageChart.Ink[i],TextAnchor.MiddleCenter);
            graphValues[i].resizeTextMinSize=11;
        }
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
        graphHigh.resizeTextMinSize=graphTarget.resizeTextMinSize=graphMiddle.resizeTextMinSize=11;
        Label(p,"0",1,PlotY+PlotHeight-9,48,18,13,Quiet,TextAnchor.MiddleRight);
        for(int i=0;i<graphTicks.Length;i++)
            graphTicks[i]=Label(p,"",0,TickY,50,19,13,Soft,TextAnchor.MiddleCenter);
    }
    private static string Amount(long n)
    {
        // Keep HP ticks and normal hits in the same units. Only abbreviate
        // extreme damage in the narrow legend, never the cursor difference.
        if(n>=1000000000000L) return n.ToString("0.###E+0");
        if(n>=100000000L) return (n/100000000d).ToString("0.##")+"亿";
        return n.ToString();
    }
    private void ShowDamage(int point)
    {
        var data=chartView??lastView;
        if(data==null) return;
        bool shop=data!=lastView;
        string baseline=shop?"持有":"原位";
        graphTime.text=(point*.25f).ToString("0.##")+" 秒";
        for(int i=0;i<3;i++)
        {
            if((shop && i==2) || (graph.PairOnly && graph.Compared!=0 && !graph.Draws(i))) continue;
            var curve=data.Rows[i]?.Curve;
            graphValues[i].text=(shop?(i==0?baseline:"所选"):shortNames[i])+" "+(curve==null?"—":Amount(curve[point]));
        }
        int idx=graph.Compared;
        var a=data.Rows[0]; var b=data.Rows[idx];
        string which=shop?"所选":shortNames[idx];
        bool paired=idx!=0 && a?.Curve!=null && b?.Curve!=null;
        Color32 ink=Soft;
        string value;
        if(paired && (graph.Inspecting || data.Adjusting || data.TargetPending ||
           (data.Projection && !data.HealthReplayed)))
        {
            long gap=b.Curve[point]-a.Curve[point];
            value=Math.Abs(gap)>=1000000000L ? which+(gap>0?" +":" −")+Math.Abs(gap) :
                gap==0?which+"与"+baseline+"伤害相同":
                which+"比"+baseline+(gap>0?"多 ":"少 ")+Math.Abs(gap).ToString("N0");
            ink=gap>0?Green:gap<0?Orange:Soft;
        }
        else
        {
            value=data.Stale?"上次":data.DisplayHp+" 血";
            if(paired && a.Kills>0 && b.Kills>0 && a.Seconds>=0 && b.Seconds>=0)
            {
                // Compare mean successful trial times at this one HP level.
                // Name the alternative only when both are shown.
                double diff=Math.Round(a.Seconds-b.Seconds,2);
                value+=" · "+(graph.Draws(1) && graph.Draws(2)?which:"")+
                    (diff==0?"持平":(diff>0?"快 ":"慢 ")+Math.Abs(diff).ToString("0.##")+" 秒");
                ink=diff>0?Green:diff<0?Orange:Soft;
            }
            else if(paired && a.Kills>=0 && b.Kills>=0 && (a.Kills==0 || b.Kills==0))
                value+=" · "+(a.Kills==0 && b.Kills==0?"均未达标":
                    a.Kills==0?"仅"+which+"达标":"仅"+baseline+"达标");
        }
        graphDelta.color=data.Stale?Quiet:ink;
        graphDelta.text=value;
    }
    private int PaintGraph(PveView v,int footer)
    {
        chartView=v;
        graphFrame.rectTransform.anchoredPosition=new Vector2(10,-footer);
        bool both=v.Rows[1]?.Curve!=null && v.Rows[2]?.Curve!=null;
        graph.PairOnly=both && (pairPreference ?? (v.Rows[1].Recommended || v.Rows[2].Recommended));
        graph.Bind(v);
        // Only the readout changes while dragging. Lay out the legend once
        // when the set of visible lines changes.
        bool shop=v!=lastView, two=graph.PairOnly && graph.Compared!=0;
        bool single=shop && !graph.Draws(1);
        int width=single?280:two||shop?140:94;
        for(int i=0;i<3;i++)
        {
            var label=graphValues[i];
            bool visible=shop?i==0 || (i==1 && !single):!two || graph.Draws(i);
            label.gameObject.SetActive(visible);
            if(!visible) continue;
            label.rectTransform.anchoredPosition=new Vector2(62+width*(two && i!=0?1:i),-LegendY);
            label.rectTransform.sizeDelta=new Vector2(width-1,LegendHeight);
        }
        graphDelta.rectTransform.sizeDelta=new Vector2(both?182:261,23);
        graphDelta.alignment=both?TextAnchor.MiddleCenter:TextAnchor.MiddleRight;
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
            label.text=(point*.25f).ToString("0.##")+(point==graph.End?"秒":"");
            label.rectTransform.anchoredPosition=new Vector2(PlotX-25+PlotWidth*(float)point/graph.End,-TickY);
        }
        return footer+GraphHeight;
    }
}
