using System;
using UnityEngine;

// Resize in root canvas units. Never rescale individual cards or start a simulation.
internal sealed partial class PveHud
{
    private readonly CoachFace[] grips=new CoachFace[8];
    private RectTransform headerLine,toolsBar;
    private bool pinnedRight,wide,stretching;
    private float desiredWidth,desiredHeight=922;
    private Action<string> saveFrame;
    private void BuildEdges()
    {
        for(int i=0;i<grips.Length;i++)
        {
            int dx=i==0 || i==4 || i==6?-1:i==1 || i==5 || i==7?1:0;
            int dy=i==2 || i==4 || i==5?1:i==3 || i==6 || i==7?-1:0;
            var edge=grips[i]=Face(window,"拖动边框调整大小",0,0,7,7,
                i==7?Gold:new Color32(255,210,120,1),default(Color32),3);
            edge.raycastTarget=true;
            edge.Click=delegate{};
            edge.Hover=Gold;
            edge.Inspect=ShowSizeHint;
            edge.Drag=d=>Stretch(dx,dy,d);
            edge.Release=FinishStretch;
            edge.DoubleClick=ResetFrame;
        }
        tierOverlay.transform.SetAsLastSibling();
    }

    private void ShowSizeHint(bool show)
    {
        sizeHint.gameObject.SetActive(show);
    }

    private void PlaceEdges()
    {
        if(grips[7]==null) return;
        float w=window.sizeDelta.x,h=window.sizeDelta.y;
        ((RectTransform)header).sizeDelta=new Vector2(w-4,38);
        toolsBar.anchoredPosition=new Vector2(w-W,0);
        headerLine.sizeDelta=new Vector2(w-20,1);
        for(int i=0;i<8;i++)
        {
            var t=grips[i].rectTransform;
            bool right=i==1||i==5||i==7, bottom=i==3||i>=6;
            float a=i<2?7:i<4?w-20:10, b=i<2?h-20:i<4?7:10;
            t.anchoredPosition=new Vector2(right?w-a:i==2||i==3?10:0,bottom?b-h:i<2?-10:0);
            t.sizeDelta=new Vector2(a,b);
        }
    }

    internal void RestoreFrame(string value,Action<string> save)
    {
        saveFrame=save;
        string[] parts=(value??"").Split(',');
        int x,y,h;
        if(parts.Length!=5 || !int.TryParse(parts[0],out x) || !int.TryParse(parts[1],out y)
           || !int.TryParse(parts[2],out h)) return;
        moved=true;
        position=new Vector2(x,y);
        desiredHeight=Math.Max(420,Math.Min(1040,h));
        wide=parts[3]=="1"; pinnedRight=parts[4]=="1";
    }
    private void SaveFrame()
    {
        saveFrame?.Invoke(Mathf.RoundToInt(position.x)+","+Mathf.RoundToInt(position.y)+","+
            Mathf.RoundToInt(desiredHeight)+","+(wide?1:0)+","+(pinnedRight?1:0));
    }
    private void SnapWindow()
    {
        float vw=width/canvas.scaleFactor;
        pinnedRight=vw-position.x-window.sizeDelta.x*window.localScale.x<=30;
        if(position.x<30) position.x=12;
        Place();
        SaveFrame();
    }
    private void ResetFrame()
    {
        wide=moved=pinnedRight=stretching=verticalChart=false;
        desiredHeight=922;
        if(percent!=ReportSize.Default)
        {
            percent=ReportSize.Default;
            savePercent?.Invoke(percent);
        }
        if(lastView!=null) Paint(lastView);
        Place();
        saveFrame?.Invoke("");
    }
    private void FinishStretch()
    {
        if(!stretching) return;
        stretching=false;
        savePercent?.Invoke(percent);
        SnapWindow();
    }
    private void Stretch(int dx,int dy,Vector2 delta)
    {
        float w=window.sizeDelta.x*window.localScale.x,h=window.sizeDelta.y*window.localScale.x;
        if(!stretching) desiredWidth=w;
        moved=stretching=true;
        pinnedRight=false;
        var d=delta/canvas.scaleFactor;
        bool shop=ShopVisible && !updatePage.activeSelf;
        bool wasWide=wide;
        bool compact=desiredHeight<600;
        int oldPercent=percent;
        if(shop && dy!=0) desiredHeight=Math.Max(420,Math.Min(1040,desiredHeight+dy*d.y/window.localScale.x));
        if(dx!=0 || !shop)
        {
            desiredWidth+=dx!=0?dx*d.x:dy*d.y*w/h;
            desiredWidth=Math.Max(W*.70f,Math.Min((shop?2:1)*W*1.30f,desiredWidth));
            if(shop) wide=desiredWidth>=W*1.37f;
            percent=ReportSize.Normalize(Mathf.RoundToInt(100*desiredWidth/(shop && wide?2*W:W)));
        }
        // Avoid re-parsing the two shop layouts and curves on every pixel of
        // a drag. Only column, chart and pagination changes need a repaint.
        bool layout=shop && (wasWide!=wide || compact!=(desiredHeight<600) ||
                            perPage!=RowsPerPage(Mathf.RoundToInt(shopResult.sizeDelta.y)));
        if(!layout && oldPercent==percent) return;
        if(layout) Paint(lastView);
        else Place();
        if(dx>=0 && dy<=0) return;
        if(dx<0) position.x+=w-window.sizeDelta.x*window.localScale.x;
        if(dy>0) position.y+=window.sizeDelta.y*window.localScale.x-h;
        Place();
    }
}
