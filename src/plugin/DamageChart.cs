using System;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

// One retained mesh for the three staircase plots, reference HP and cursor.
// No Update loop, per-point objects, bitmap uploads or combat work on drag.
internal sealed class DamageChart : MaskableGraphic, IPointerDownHandler, IDragHandler, IPointerExitHandler
{
    internal const int Last=120;
    internal static readonly Color32[] Ink={
        PveHud.Light, new Color32(114,195,253,255), new Color32(116,222,165,255)
    };
    internal static readonly Color32 Threshold=new Color32(253,145,115,255);
    private static readonly Color32 Grid=new Color32(162,139,102,56);
    private static readonly Color32 Guide=new Color32(255,236,196,160);
    internal Action<int> Readout;
    internal int Cursor { get; private set; } = Last;
    internal float Ceiling { get; private set; }
    internal float TargetFraction { get { return target/Ceiling; } }
    private readonly long[][] series=new long[3][];
    private int target, selected;

    internal void Bind(PveView view)
    {
        selected=view.Selected;
        target=view.DisplayHp;
        long high=Math.Max(1,target);
        for(int i=0;i<series.Length;i++)
        {
            series[i]=view.Rows[i]?.Curve;
            if(series[i]!=null) high=Math.Max(high,series[i][Last]);
        }
        // Keep a little space for the HP label and round the top tick.
        double unit=Math.Pow(10,Math.Floor(Math.Log10(high))-1);
        Ceiling=(float)(Math.Ceiling(Math.Max(high*1.04,target*1.28)/unit)*unit);
        Readout?.Invoke(Cursor);
        SetVerticesDirty();
    }

    internal void Seek(int index)
    {
        index=Math.Max(0,Math.Min(Last,index));
        if(Cursor==index) return;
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
            Seek(Mathf.RoundToInt(Last*(p.x-r.xMin)/r.width));
    }
    public void OnDrag(PointerEventData e) { OnPointerDown(e); }
    public void OnPointerExit(PointerEventData e) { Seek(Last); }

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
        float dx=r.width/Last, dy=r.height/Ceiling;
        for(int tick=0;tick<=6;tick++)
        {
            float x=r.xMin+tick*r.width/6;
            Box(v,x-.4f,r.yMin,x+.4f,r.yMax,Grid);
        }
        for(int tick=0;tick<=2;tick++)
        {
            float y=r.yMin+tick*r.height/2;
            Box(v,r.xMin,y-.4f,r.xMax,y+.4f,Grid);
        }
        // Stroke only the changes. The selected row is drawn last if lines coincide.
        for(int pass=1;pass<=3;pass++)
        {
            int i=(selected+pass)%3;
            var line=series[i];
            if(line==null) continue;
            float w=i==selected?1.1f:.78f;
            float start=r.xMin, y=r.yMin+line[0]*dy;
            for(int j=1;j<=Last;j++)
            {
                if(line[j]==line[j-1]) continue;
                float x=r.xMin+j*dx, next=r.yMin+line[j]*dy;
                Box(v,start,y-w,x+w,y+w,Ink[i]);
                Box(v,x-w,y-w,x+w,next+w,Ink[i]);
                start=x; y=next;
            }
            if(start<r.xMax) Box(v,start,y-w,r.xMax,y+w,Ink[i]);
        }
        float hp=r.yMin+target*dy;
        for(float x=r.xMin;x<r.xMax;x+=8)
            Box(v,x,hp-.65f,Mathf.Min(x+4,r.xMax),hp+.65f,Threshold);
        float cursor=r.xMin+Cursor*dx;
        if(Cursor!=Last) Box(v,cursor-.55f,r.yMin,cursor+.55f,r.yMax,Guide);
        for(int i=0;i<3;i++)
        {
            if(series[i]==null) continue;
            float y=r.yMin+series[i][Cursor]*dy;
            Box(v,cursor-2,y-2,cursor+2,y+2,Ink[i]);
        }
    }
}
