using System;
using UnityEngine;
using UnityEngine.UI;

// Same ten sockets for both rows, including locked ends and empty spaces.
// The only interaction here is inspecting a card. Never request a simulation.
internal sealed partial class PveHud
{
    private const int Pitch=31, CellHeight=36, BoardLeft=38;
    private RectTransform comparison;
    private readonly Text[] sockets=new Text[10], captions=new Text[20], directions=new Text[10];
    private readonly CoachFace[] tiles=new CoachFace[20];
    private Text originalLabel, proposedLabel, moveHint;
    private BoardLayout shownLayout;
    private BoardLayout.Card inspected;

    private void BuildComparison()
    {
        comparison=Node(content.transform,"站位对照",10,0,348,136);
        comparison.gameObject.SetActive(false);
        for(int i=0;i<10;++i)
            sockets[i]=Label(comparison,i.ToString(),BoardLeft+i*Pitch,0,Pitch-2,17,
                             12,Quiet,TextAnchor.MiddleCenter);
        moveHint=Label(comparison,"",1,110,346,22,14,Body,TextAnchor.MiddleCenter);
    }

    // Allocate at most 12 objects per preparation step, even with a full stash.
    private void BuildCells(int step)
    {
        if(step==0)
        {
            originalLabel=Label(comparison,"原位",0,17,34,CellHeight,14,Soft,TextAnchor.MiddleCenter);
            proposedLabel=Label(comparison,"方案",0,56,34,CellHeight,14,Light,TextAnchor.MiddleCenter,true);
            return;
        }
        int first=step<3?(step-1)*5:10+(step-3)*4;
        int end=Math.Min(20,first+(step<3?5:4));
        for(int i=first;i<end;i++)
        {
            int index=i, slot=i%10;
            var f=tiles[i]=Face(comparison,"对照格 "+i,BoardLeft+slot*Pitch,i<10?17:56,
                               Pitch-2,CellHeight,Button,Line,5);
            f.Inspect=over=>InspectCard(index,over);
            captions[i]=Label(f.transform,"",0,0,Pitch-2,CellHeight,13,Soft,TextAnchor.MiddleCenter,false,true);
            if(i>=10)
                directions[slot]=Label(f.transform,"",0,CellHeight,Pitch-2,17,12,Blue,TextAnchor.MiddleCenter);
        }
    }

    private BoardLayout.Card CardAt(int index)
    {
        return index<10 ? shownLayout.Before[index] : shownLayout.After[index-10];
    }

    private void InspectCard(int index,bool over)
    {
        if(shownLayout==null || !comparison.gameObject.activeInHierarchy) return;
        var card=CardAt(index);
        if(card==null || (!over && inspected!=card)) return;
        inspected=over?card:null;
        for(int i=0;i<20;i++)
        {
            var item=CardAt(i);
            if(tiles[i].gameObject.activeSelf && item!=null)
                ColorTile(tiles[i],item);
        }
        SetMoveHint();
    }

    private void SetMoveHint()
    {
        moveHint.color=inspected==null?Body:Light;
        moveHint.text=inspected!=null?inspected.Caption:shownLayout.Summary;
    }

    private void ColorTile(CoachFace tile,BoardLayout.Card item)
    {
        bool focus=inspected==item;
        tile.Edge=focus?Light:!item.Changed?Line:item.To<0?Orange:item.From<0?Green:Blue;
        tile.color=focus?Selected:!item.Changed?Button:
                   item.To<0?C(0x4C2818):item.From<0?C(0x223C28):C(0x1B3346);
        tile.SetVerticesDirty();
    }

    private void PaintCell(int index)
    {
        var tile=tiles[index];
        bool after=index>=10;
        int slot=index%10;
        var item=CardAt(index);
        bool visible=(!after || shownLayout.Changed) && slot>=shownLayout.Start && slot<=shownLayout.End
            && (item==null || (after?item.To:item.From)==slot);
        tile.gameObject.SetActive(visible);
        if(!visible) return;
        int width=(item==null?1:item.Width)*Pitch-2;
        var size=new Vector2(width,CellHeight);
        tile.rectTransform.sizeDelta=captions[index].rectTransform.sizeDelta=size;
        tile.raycastTarget=item!=null;
        if(after)
        {
            var path=directions[slot];
            path.gameObject.SetActive(item!=null && item.Changed);
            if(item!=null && item.Changed)
            {
                path.rectTransform.sizeDelta=new Vector2(width,17);
                path.text=item.From<0?"换入":item.From+"→"+item.To;
                path.color=item.From<0?Green:Blue;
            }
        }
        var label=captions[index];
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
        label.color=!item.Changed?(shownLayout.Changed?Quiet:Body):
                    item.From<0?C(0xB4EFBA):item.To<0?C(0xFFB788):C(0xBBE4FF);
        string name=item.Short;
        if(item.Width==1 && name.Length>2 && !char.IsSurrogatePair(name,1))
            name=name.Insert(2,"\n");
        label.text=name;
    }

    private bool PaintComparison(PveView view,bool ready,ref int top)
    {
        var r=view.Current;
        bool show=ready && r.Layout!=null &&
            (view.IsFormation ? r.Damage>=0 && r.Samples>0 : r.Better);
        shownLayout=show?r.Layout:null;
        inspected=null;
        comparison.gameObject.SetActive(show);
        if(!show) return false;
        comparison.anchoredPosition=new Vector2(10,-top);
        bool changed=shownLayout.Changed;
        // Keep the two measured rows visible while the player carries out a
        // multi-step move. Neither row represents a live, half-moved board.
        originalLabel.text=view.Stale?"旧位":"原位";
        proposedLabel.gameObject.SetActive(changed);
        proposedLabel.text=view.Stale || view.Adjusting || (view.IsFormation && !r.Recommended)?"方案":"推荐";
        for(int i=0;i<10;i++)
        {
            var number=sockets[i];
            bool unlocked=i>=shownLayout.Start && i<=shownLayout.End;
            number.text=unlocked?i.ToString():"–";
            number.color=!unlocked?Line:shownLayout.Before[i]!=shownLayout.After[i]?Light:Quiet;
        }
        for(int i=0;i<20;i++) PaintCell(i);
        moveHint.rectTransform.anchoredPosition=new Vector2(1,changed?-110:-53);
        SetMoveHint();
        top+=changed?136:78;
        return true;
    }
}
