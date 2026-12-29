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
    private const int CellTop=42, BoardHeight=CellTop+CellHeight+6;
    private RectTransform comparison;
    private readonly Text[] sockets=new Text[10], captions=new Text[10], badges=new Text[10];
    private readonly CoachFace[] tiles=new CoachFace[10], badgePlates=new CoachFace[10];
    private readonly RawImage[] pictures=new RawImage[10];
    private readonly CardThumbnails thumbnails=new CardThumbnails();
    private Text layoutTitle, moveHint;
    private string restingTitle, restingHint;
    private BoardLayout shownLayout;
    private BoardLayout.Card inspected;

    private void BuildComparison()
    {
        comparison=Node(content.transform,"最终站位",10,0,348,BoardHeight);
        comparison.gameObject.SetActive(false);
        for(int i=0;i<10;++i)
            sockets[i]=Label(comparison,i.ToString(),BoardLeft+i*Pitch,23,Pitch,18,
                             13,Quiet,TextAnchor.MiddleCenter);
        layoutTitle=Label(comparison,"优化后站位",5,0,108,23,16,Light,TextAnchor.MiddleLeft,true);
    }

    // One label, then two five-element tiles per preparation step.
    private void BuildCells(int step)
    {
        if(step==0)
        {
            moveHint=Label(comparison,"",112,0,231,23,13,Soft,TextAnchor.MiddleRight);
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
            var plate=badgePlates[i]=Face(f.transform,"附魔标记",2,2,16,16,Base,Gold,4);
            plate.raycastTarget=false;
            badges[i]=Label(plate.transform,"",0,0,16,16,12,Light,TextAnchor.MiddleCenter,true);
            plate.gameObject.SetActive(false);
        }
    }

    private void InspectCard(int index,bool over)
    {
        if(shownLayout==null || !comparison.gameObject.activeInHierarchy) return;
        var card=shownLayout.After[index];
        if(card==null || (!over && inspected!=card)) return;
        inspected=over?card:null;
        for(int i=0;i<10;i++)
        {
            var item=shownLayout.After[i];
            if(tiles[i].gameObject.activeSelf && item!=null) ColorTile(tiles[i],item);
        }
        SetMoveHint();
    }

    private void SetMoveHint()
    {
        moveHint.color=inspected==null?Soft:Light;
        string change=inspected==null?"":inspected.Change;
        layoutTitle.text=change.Length==0?restingTitle:inspected.To+"格 "+inspected.Short;
        moveHint.fontSize=change.Length>18?11:13;
        moveHint.text=inspected==null?restingHint:change.Length==0?inspected.Caption:change;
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
        badgePlates[slot].gameObject.SetActive(false);
        badges[slot].color=Light;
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
        tile.rectTransform.sizeDelta=label.rectTransform.sizeDelta=size;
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
        ShopBadge(slot,item);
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
        foreach(var image in pictures) if(image!=null) image.texture=null;
        foreach(var image in offerArt) if(image!=null) image.texture=null;
        thumbnails.Clear();
    }

    internal void RefreshPictures()
    {
        if(shownLayout==null || !comparison.gameObject.activeInHierarchy) return;
        if(!thumbnails.Pending && !thumbnails.CheckLive(Time.unscaledTime)) return;
        thumbnails.Tick(Time.unscaledTime);
        if(ShopVisible)
            for(int i=0;i<3;i++)
            {
                var texture=thumbnails.At(10+i);
                var picture=offerArt[i];
                if(texture==picture.texture) continue;
                picture.texture=texture;
                picture.gameObject.SetActive(texture!=null);
            }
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
                    badgePlates[i].gameObject.SetActive(false);
                    ShopBadge(i,shownLayout.After[i]);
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
            bool hasEnchant=!String.IsNullOrEmpty(item.Enchant) && item.Enchant!="None";
            if(ShopBadge(i,item)) continue;
            if(hasEnchant)
            {
                badges[i].text=item.Enchant.Substring(0,char.IsSurrogatePair(item.Enchant,0)?2:1);
                badgePlates[i].gameObject.SetActive(true);
            }
        }
    }

    private bool ShopBadge(int slot,BoardLayout.Card item)
    {
        if(shopRoot==null || !shopRoot.gameObject.activeSelf || item.From>=0) return false;
        badges[slot].text=item.Purchased?"店":"仓";
        badges[slot].color=item.Purchased?Light:Green;
        badgePlates[slot].gameObject.SetActive(true);
        return true;
    }

    private static string LayoutTitle(PveView v)
    {
        var row=v.Current;
        if(v.Stale) return "调整前战报";
        if(v.Adjusting || v.TargetPending) return "预览站位";
        if(!v.IsFormation) return row.Better?"优化后站位":row.HasPlan?"对照站位":"当前站位";
        if(row.Layout!=null?!row.Layout.Changed:row.Number==1) return "当前站位";
        return row.Recommended?"优化后站位":"对照站位";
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
        layoutTitle.text=restingTitle=LayoutTitle(view);
        restingHint=view.MicroTotal>0 && !view.Stale
            ?"单步微调 "+view.MicroTested+"/"+view.MicroTotal+"  ·  悬停看变化":"悬停查看牌名和格位";
        layoutTitle.color=view.Stale?Orange:layoutTitle.text=="优化后站位"?Light:Soft;
        for(int i=0;i<10;i++)
        {
            bool unlocked=i>=shownLayout.Start && i<=shownLayout.End;
            sockets[i].text=unlocked?i.ToString():"–";
            sockets[i].color=unlocked?Soft:Line;
            PaintCell(i);
        }
        SetMoveHint();
        top+=BoardHeight;
        return true;
    }
}
