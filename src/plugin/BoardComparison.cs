using System;
using UnityEngine;
using UnityEngine.UI;

// Only the measured destination board is rendered. Previous sockets are used
// for validation and copy identity, never as a second set of instructions.
internal sealed partial class PveHud
{
    // Keep the frame as well as the art at 1:2, 1:1 or 3:2. Centre frames
    // over their socket spans so gutters never count as part of a card.
    private const int Pitch=34, BoardLeft=4, CardUnit=32, CellHeight=2*CardUnit;
    private const int CellTop=4, BoardHeight=CellTop+CellHeight+6;
    private RectTransform comparison;
    private readonly Text[] captions=new Text[10];
    private readonly CoachFace[] tiles=new CoachFace[10];
    private readonly RawImage[] pictures=new RawImage[10];
    private readonly CardThumbnails thumbnails=new CardThumbnails();
    private CoachFace cardTip;
    private Text moveHint;
    private BoardLayout shownLayout;
    private BoardLayout.Card inspected;

    private void BuildComparison()
    {
        comparison=Node(content.transform,"最终站位",10,0,348,BoardHeight);
        comparison.gameObject.SetActive(false);
        cardTip=Face(comparison,"物品信息",0,-26,348,26,Base,Border,5);
        cardTip.gameObject.SetActive(false);
    }

    // One hover label, then two tile/image/fallback sets per preparation step.
    private void BuildCells(int step)
    {
        if(step==0)
        {
            moveHint=Label(cardTip.transform,"",6,0,336,26,13,Body,TextAnchor.MiddleCenter);
            return;
        }
        int first=(step-1)*2;
        for(int i=first;i<first+2;i++)
        {
            int index=i;
            var f=tiles[i]=Face(comparison,"站位格 "+i,BoardLeft+i*Pitch,CellTop,
                               CardUnit,CellHeight,Button,Line,5);
            f.Inspect=over=>InspectCard(index,over);
            var image=pictures[i]=Node(f.transform,"牌图",1,2,CardUnit-2,CellHeight-4)
                                      .gameObject.AddComponent<RawImage>();
            image.raycastTarget=false;
            image.gameObject.SetActive(false);
            captions[i]=Label(f.transform,"",0,0,CardUnit,CellHeight,13,Soft,TextAnchor.MiddleCenter,false,true);
        }
    }

    private void InspectCard(int index,bool over)
    {
        if(shownLayout==null || !comparison.gameObject.activeInHierarchy) return;
        var card=shownLayout.After[index];
        if(card==null || (over ? inspected==card : inspected!=card)) return;
        var previous=inspected;
        inspected=over?card:null;
        if(previous!=null) ColorTile(tiles[previous.To],previous);
        if(inspected!=null) ColorTile(tiles[inspected.To],inspected);
        SetMoveHint();
    }

    // Replace a whole data band while hovering. The position of the last
    // visible row depends on how many opponents / offers this page contains.
    private void PlaceCardTip(bool twoLines)
    {
        float y,h;
        if(ShopVisible)
        {
            if(wide)
            {
                y=1-shopResult.anchoredPosition.y;
                h=34;
            }
            else
            {
                var row=buys[Math.Min(perPage,visiblePlans.Count-firstRow)-1].rectTransform;
                y=-shopTable.anchoredPosition.y-row.anchoredPosition.y-1;
                h=row.sizeDelta.y+2;
            }
        }
        else
        {
            int last=faces.Length-1;
            while(last>0 && !faces[last].gameObject.activeSelf) last--;
            var row=faces[last].rectTransform;
            y=-row.anchoredPosition.y;
            h=row.sizeDelta.y;
            if(last==lastView.Selected && statsStrip.gameObject.activeSelf)
            {
                float start=-(originalStrip.gameObject.activeSelf?originalStrip:statsStrip).anchoredPosition.y;
                float height=y+h-start;
                if(!twoLines || height>=32) { y=start; h=height; }
                else h=start-y;
            }
        }
        cardTip.rectTransform.anchoredPosition=new Vector2(0,-comparison.anchoredPosition.y-y);
        cardTip.rectTransform.sizeDelta=new Vector2(348,h);
        moveHint.rectTransform.sizeDelta=new Vector2(336,h);
    }

    private void SetMoveHint()
    {
        if(inspected==null)
        {
            cardTip.gameObject.SetActive(false);
            moveHint.text="";
            return;
        }
        var card=inspected;
        string caption=card.Caption;
        string source=card.Purchased?"商店":card.From>=0?"":
            card.Source<0?"仓库":"仓库 "+card.Source+" 格";
        string change=card.Change;
        if(source.Length>0)
        {
            if(caption.Length+source.Length<=27) caption=source+" · "+caption;
            else change=change.Length==0?source:source+"   "+change;
        }
        PlaceCardTip(change.Length>0);
        FitLine(moveHint,Append(caption,change));
        cardTip.gameObject.SetActive(true);
    }

    private void ColorTile(CoachFace tile,BoardLayout.Card item)
    {
        Color32 tier=item.Tier=="铜"?C(0xC28053):item.Tier=="银"?C(0xB1C6D8):
            item.Tier=="金"?Gold:item.Tier=="钻"?C(0x74D5F0):item.Tier=="传"?C(0xCF98FF):Border;
        tile.Edge=inspected==item?Body:tier;
        tile.color=inspected==item?Selected:Button;
        tile.SetVerticesDirty();
    }

    private void PaintCell(int slot)
    {
        var tile=tiles[slot];
        var item=shownLayout.After[slot];
        bool visible=slot>=shownLayout.Start && slot<=shownLayout.End && (item==null || item.To==slot);
        tile.gameObject.SetActive(visible);
        var label=captions[slot];
        var image=pictures[slot];
        image.gameObject.SetActive(false);
        image.texture=null;
        label.gameObject.SetActive(true);
        if(!visible) return;
        int span=item==null?1:item.Width;
        int width=span*CardUnit;
        tile.rectTransform.anchoredPosition=new Vector2(BoardLeft+slot*Pitch+(span*Pitch-width)/2f,-CellTop);
        var size=new Vector2(width,CellHeight);
        tile.rectTransform.sizeDelta=size;
        label.rectTransform.anchoredPosition=Vector2.zero;
        label.rectTransform.sizeDelta=size;
        tile.raycastTarget=item!=null;
        if(item==null)
        {
            tile.Edge=Line;
            tile.color=Base;
            tile.SetVerticesDirty();
            label.text="·";
            label.color=Quiet;
            return;
        }
        ColorTile(tile,item);
        label.color=Body;
        string name=item.Short;
        if(item.Width==1 && name.Length>2 && !char.IsSurrogatePair(name,1))
            name=name.Insert(2,"\n");
        label.text=name;
        if(!String.IsNullOrEmpty(item.Template))
            thumbnails.Bind(slot,item.Template);
    }

    private void ReleaseBoard()
    {
        shownLayout=null;
        inspected=null;
        if(moveHint!=null) SetMoveHint();
        foreach(var image in pictures) if(image!=null) image.texture=null;
        foreach(var image in offerArt) if(image!=null) image.texture=null;
        thumbnails.Clear();
    }

    private void RefreshBoardPictures()
    {
        bool hasBoard=shownLayout!=null && comparison.gameObject.activeInHierarchy;
        if(!hasBoard && !ShopVisible) return;
        if(!thumbnails.Pending && !thumbnails.CheckLive(Time.unscaledTime)) return;
        thumbnails.Tick(Time.unscaledTime);
        if(ShopVisible)
            for(int i=0;i<3;i++)
            {
                var texture=thumbnails.At(10+i);
                var picture=offerArt[i];
                if(texture==picture.texture) continue;
                picture.texture=texture;
                if(texture!=null) SizeOffer(i,texture);
                picture.gameObject.SetActive(texture!=null);
            }
        if(!hasBoard) return;
        for(int i=0;i<10;i++)
        {
            var image=pictures[i];
            if(!tiles[i].gameObject.activeSelf || !tiles[i].raycastTarget) continue;
            var texture=thumbnails.At(i);
            if(texture==null)
            {
                if(image.gameObject.activeSelf)
                {
                    image.texture=null;
                    image.gameObject.SetActive(false);
                    captions[i].gameObject.SetActive(true);
                }
                continue;
            }
            if(image.texture==texture && image.gameObject.activeSelf) continue;
            var item=shownLayout.After[i];
            float available=item.Width*(CardUnit-2), height=CellHeight-4;
            // Item materials store the entire illustration in a square map,
            // even for narrow and wide cards. The card plane sets its aspect.
            // Cropping those UVs zoomed in on the centre of small items.
            float aspect=available/height;
            float source=(float)texture.width/texture.height;
            bool cardMap=texture.width==texture.height;
            float u=cardMap?1f:Mathf.Min(1f,aspect/source);
            float v=cardMap?1f:Mathf.Min(1f,source/aspect);
            image.uvRect=new Rect((1f-u)*.5f,(1f-v)*.5f,u,v);
            image.rectTransform.anchoredPosition=new Vector2((item.Width*CardUnit-available)/2,(height-CellHeight)/2);
            image.rectTransform.sizeDelta=new Vector2(available,height);
            image.texture=texture;
            captions[i].gameObject.SetActive(false);
            image.gameObject.SetActive(true);
        }
    }

    private bool PaintComparison(PveView view,bool ready,ref int top)
    {
        var r=view.Current;
        bool show=ready && r!=null && r.Layout!=null &&
            (view.IsFormation ? r.Damage>=0 && r.Samples>0 : r.HasPlan);
        shownLayout=show?r.Layout:null;
        inspected=null;
        thumbnails.BeginBoard();
        comparison.gameObject.SetActive(show);
        if(!show) { ReleaseBoard(); return false; }
        comparison.anchoredPosition=new Vector2(10,-top);
        for(int i=0;i<10;i++) PaintCell(i);
        SetMoveHint();
        top+=BoardHeight;
        return true;
    }
}
