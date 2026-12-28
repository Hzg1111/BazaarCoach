using System;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

// One retained mesh for the three staircase plots, reference HP and cursor.
// No Update loop, per-point objects, bitmap uploads or combat work on drag.
internal sealed class DamageChart : MaskableGraphic, IPointerDownHandler, IPointerUpHandler, IDragHandler, IPointerExitHandler
{
    // The cached series always covers 30 s. Only the viewport follows HP.
    private const int Last=120;
    // All indices are in quarters of a second. Labels never replace samples.
    internal const int MaxTicks=5;
    private static readonly int[] TimeSteps={1,2,4,6,8,10,12,16,20,24,30,40};
    internal int End { get; private set; } = Last;
    private int tickStep=40;
    internal int Intervals { get; private set; } = 3;
    internal int Tick(int i) { return i==Intervals?End:i*tickStep; }
    internal bool Clipped { get; private set; }
    internal static readonly Color32[] Ink={
        PveHud.Light, new Color32(114,195,253,255), new Color32(116,222,165,255)
    };
    internal static readonly Color32 Threshold=new Color32(253,145,115,255);
    private static readonly Color32 Grid=new Color32(162,139,102,45);
    private static readonly Color32 Guide=new Color32(255,236,196,160);
    internal Action<int> Readout;
    internal int Cursor { get; private set; } = Last;
    internal bool Inspecting { get; private set; }
    internal float Ceiling { get; private set; }
    internal float TargetFraction { get { return target/Ceiling; } }
    internal float MidFraction { get; private set; }
    internal bool PairOnly;
    internal int Compared { get; private set; }
    private readonly long[][] series=new long[3][];
    private int target, selected;

    internal bool Draws(int i) { return i>=0 && i<series.Length && series[i]!=null; }

    private void TimeScale()
    {
        // Reserve at least 52 of the 268 screen pixels for the last interval.
        // Prefer regular spacings and whole seconds without rounding off End.
        int gap=(End*52+267)/268;
        tickStep=End;
        Intervals=1;
        double best=double.MaxValue;
        foreach(int step in TimeSteps)
        {
            if(step<gap) continue;
            int inside=(End-gap)/step;
            if(inside<1 || inside>MaxTicks-2) continue;
            int tail=End-inside*step;
            double score=Math.Abs(tail-step)/(double)step + (MaxTicks-2-inside)*.08;
            if(step>4 && step%4!=0) score+=.10;
            if(score>=best) continue;
            best=score;
            tickStep=step;
            Intervals=inside+1;
        }
    }

    private void DamageScale(long high)
    {
        // 20% headroom leaves at least 22 px between labels on a 112 px plot.
        // Keep excess damage in the readout, even when clipping a long tail.
        double top=Math.Max(target*1.25,Math.Min(high*1.04,target*2.0));
        double decade=Math.Pow(10,Math.Floor(Math.Log10(top)));
        double unit=Math.Max(1,decade*(top<2*decade ? 0.2 : 0.5));
        Ceiling=(float)(Math.Ceiling(top/unit)*unit);
        Clipped=high>Ceiling;
        float mid=(float)(Math.Round(target*.5/unit)*unit);
        float gap=Ceiling*.2f;
        MidFraction=mid>=gap && target-mid>=gap ? mid/Ceiling : 0;
    }

    internal void Bind(PveView view)
    {
        Compared=0;
        for(int i=1;i<series.Length;i++)
        {
            var row=view.Rows[i];
            if(row?.Curve==null) continue;
            if(Compared==0 || row.Recommended || view.Selected==i) Compared=i;
            if(view.Selected==i) break;
        }
        selected=PairOnly ? Compared : view.Selected;
        target=Math.Max(1,view.DisplayHp);
        bool atEnd=Cursor==End;
        int latest=-1;
        for(int i=0;i<series.Length;i++)
        {
            var row=view.Rows[i];
            var line=series[i]=PairOnly && Compared!=0 && i!=0 && i!=Compared ? null : row?.Curve;
            if(line==null) continue;
            // A mean curve can cross before or after the mean of individual
            // kill times. Show both, and ignore stale times during HP edits.
            for(int j=0;j<=Last;j++)
                if(line[j]>=target) {latest=Math.Max(latest,j);break;}
            if(!view.Adjusting && row.Kills>0 && row.Seconds>=0 && row.Seconds<=30)
                latest=Math.Max(latest,(int)Math.Ceiling(row.Seconds*4));
        }
        End=latest<0?Last:Math.Max(1,latest);
        Cursor=atEnd?End:Math.Min(Cursor,End);
        TimeScale();
        long high=Math.Max(1,target);
        foreach(var line in series) if(line!=null) high=Math.Max(high,line[End]);
        DamageScale(high);
        Readout?.Invoke(Cursor);
        SetVerticesDirty();
    }

    private void Seek(int index,bool probing)
    {
        index=Math.Max(0,Math.Min(End,index));
        if(Cursor==index && Inspecting==probing) return;
        Inspecting=probing;
        Cursor=index;
        Readout?.Invoke(Cursor);
        SetVerticesDirty();
    }

    public void OnPointerDown(PointerEventData e)
    {
        if(e.button!=PointerEventData.InputButton.Left) return;
        Vector2 p;
        var r=rectTransform.rect;
        if(r.width>0 && RectTransformUtility.ScreenPointToLocalPointInRectangle(
            rectTransform,e.position,e.pressEventCamera,out p))
            Seek(Mathf.RoundToInt(End*(p.x-r.xMin)/r.width),true);
    }
    public void OnDrag(PointerEventData e) { OnPointerDown(e); }
    public void OnPointerUp(PointerEventData e)
    {
        if(e.button==PointerEventData.InputButton.Left) Seek(End,false);
    }
    public void OnPointerExit(PointerEventData e) { Seek(End,false); }

    protected override void OnDisable()
    {
        Inspecting=false;
        Cursor=End;
        base.OnDisable();
    }

    private static void Box(VertexHelper v,float x0,float y0,float x1,float y1,Color32 color)
    {
        int i=v.currentVertCount;
        v.AddVert(new Vector3(x0,y0),color,Vector2.zero);
        v.AddVert(new Vector3(x0,y1),color,Vector2.zero);
        v.AddVert(new Vector3(x1,y1),color,Vector2.zero);
        v.AddVert(new Vector3(x1,y0),color,Vector2.zero);
        v.AddTriangle(i,i+1,i+2);
        v.AddTriangle(i,i+2,i+3);
    }

    protected override void OnPopulateMesh(VertexHelper v)
    {
        v.Clear();
        if(Ceiling<=0) return;
        var r=rectTransform.rect;
        float dx=r.width/End, dy=r.height/Ceiling;
        for(int tick=0;tick<=Intervals;tick++)
        {
            float x=r.xMin+Tick(tick)*dx;
            Box(v,x-.4f,r.yMin,x+.4f,r.yMax,Grid);
        }
        Box(v,r.xMin,r.yMin-.4f,r.xMax,r.yMin+.4f,Grid);
        Box(v,r.xMin,r.yMax-.4f,r.xMax,r.yMax+.4f,Grid);
        if(MidFraction>0)
        {
            float y=r.yMin+MidFraction*r.height;
            Box(v,r.xMin,y-.4f,r.xMax,y+.4f,Grid);
        }
        float hp=r.yMin+target*dy;
        for(float x=r.xMin;x<r.xMax;x+=9)
            Box(v,x,hp-.65f,Mathf.Min(x+5,r.xMax),hp+.65f,Threshold);
        // Stroke only the changes. The selected row is drawn last if lines coincide.
        for(int pass=1;pass<=3;pass++)
        {
            int i=(selected+pass)%3;
            var line=series[i];
            if(line==null) continue;
            bool focus=i==selected;
            float w=focus?1.2f:.75f;
            Color32 ink=Ink[i];
            if(!focus) ink.a=183;
            float start=r.xMin, y=r.yMin+Mathf.Min(line[0],Ceiling)*dy;
            for(int j=1;j<=End;j++)
            {
                if(line[j]==line[j-1]) continue;
                float x=r.xMin+j*dx, next=r.yMin+Mathf.Min(line[j],Ceiling)*dy;
                Box(v,start,y-w,x+w,y+w,ink);
                Box(v,x-w,y-w,x+w,next+w,ink);
                start=x; y=next;
                if(line[j]>=Ceiling) break;
            }
            if(start<r.xMax && line[End]<Ceiling) Box(v,start,y-w,r.xMax,y+w,ink);
        }
        // The ordinary endpoint is already labelled. Only mark an active probe.
        if(!Inspecting) return;
        float cursor=r.xMin+Cursor*dx;
        Box(v,cursor-.55f,r.yMin,cursor+.55f,r.yMax,Guide);
        for(int pass=1;pass<=3;pass++)
        {
            int i=(selected+pass)%3;
            if(series[i]==null) continue;
            float y=r.yMin+Mathf.Min(series[i][Cursor],Ceiling)*dy;
            Box(v,cursor-2,y-2,cursor+2,y+2,Ink[i]);
        }
    }
}
