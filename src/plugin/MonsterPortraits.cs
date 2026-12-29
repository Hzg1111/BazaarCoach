using System;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.UI;

// Portraits are borrowed sprites owned by the visible encounter controllers.
// A request belongs to one event and one slot, not to a name or shared ArtKey.
internal sealed partial class PveHud
{
    private const int PortraitRowHeight=56;
    private const float FrameSide=52f, CenterX=78f;
    private sealed class Portrait
    {
        internal Image Image;
        internal RawImage Frame;
        internal Vector3 Placement;
        internal string Template,Tier;
        internal Task<Sprite> Request;
        internal float RetryAt,FrameRetryAt;
        internal int Tries,FrameTries;
    }

    private readonly CardArtSource portraitSource=new CardArtSource();
    private readonly Portrait[] portraits=new Portrait[3];
    private string portraitEvent;
    private int hoveredMonster=-1;
    private float portraitCheck;
    private bool portraitsPending;

    private void BuildPortrait(int index)
    {
        var row=faces[index];
        row.Inspect=over=>InspectMonster(index,over);
        var frame=Node(row.transform,"事件框",CenterX-FrameSide/2,(PortraitRowHeight-FrameSide)/2,
                       FrameSide,FrameSide).gameObject.AddComponent<RawImage>();
        frame.raycastTarget=false;
        frame.gameObject.SetActive(false);
        var image=Node(row.transform,"野怪肖像",0,0,46,46).gameObject.AddComponent<Image>();
        image.raycastTarget=false;
        image.preserveAspect=true;
        image.gameObject.SetActive(false);
        portraits[index]=new Portrait{Image=image,Frame=frame};
    }

    private void InspectMonster(int index,bool over)
    {
        if(portraitEvent==null || (!over && index!=hoveredMonster)) return;
        hoveredMonster=over?index:-1;
        ShowMonsterName();
    }

    private void ShowMonsterName()
    {
        var row=hoveredMonster>=0?lastView.Rows[hoveredMonster]:null;
        bool show=row!=null && !string.IsNullOrEmpty(row.Name);
        nameHeading.color=show?Light:Soft;
        FitLine(nameHeading,show?row.Name:"野怪");
    }

    // The frame is our small projection. The portrait and all source assets
    // belong to the game, so release only the projection.
    private static void ReleaseFrame(Portrait p)
    {
        var frame=p.Frame.texture as RenderTexture;
        p.Frame.gameObject.SetActive(false);
        p.Frame.texture=null;
        if(frame==null) return;
        frame.Release();
        UnityEngine.Object.Destroy(frame);
    }

    private void ResetPortrait(int i,string template,string tier=null)
    {
        var p=portraits[i];
        // Drop the pending reference. No continuation ever writes into this
        // slot, even if an old request finishes after a switch or a reopen.
        p.Request=null;
        p.Template=template;
        p.Tier=tier;
        p.Tries=p.FrameTries=0;
        p.RetryAt=p.FrameRetryAt=0;
        ReleaseFrame(p);
        p.Image.gameObject.SetActive(false);
        p.Image.sprite=null;
        names[i].gameObject.SetActive(true);
        if(template!=null) portraitsPending=true;
    }

    private void ClearPortraits()
    {
        if(portraitEvent==null) return;
        for(int i=0;i<portraits.Length;i++) ResetPortrait(i,null);
        portraitEvent=null;
        hoveredMonster=-1;
        portraitsPending=false;
    }

    private void BindPortraits(PveView v)
    {
        if(v.IsFormation || !v.IsPage) { ClearPortraits(); return; }
        if(portraitEvent!=v.Key) ClearPortraits();
        portraitEvent=v.Key;
        for(int i=0;i<portraits.Length;i++)
        {
            string id=v.Rows[i]?.EncounterTemplate;
            string tier=v.Rows[i]?.EncounterTier;
            if(portraits[i].Template!=id || portraits[i].Tier!=tier) ResetPortrait(i,id,tier);
        }
        ShowMonsterName();
    }

    private void RefreshFrame(int i,float now,ref bool projected)
    {
        var p=portraits[i];
        if(string.IsNullOrEmpty(p.Tier)) return;
        if(p.Frame.gameObject.activeSelf)
        {
            var current=p.Frame.texture as RenderTexture;
            if(current!=null && current.IsCreated()) return;
            ReleaseFrame(p);
            p.FrameTries=0;
        }
        if(p.FrameTries>=2) return;
        if(projected || now<p.FrameRetryAt) { portraitsPending=true; return; }
        projected=true;
        p.FrameTries++;
        p.FrameRetryAt=now+.7f;
        RenderTexture texture=null;
        try { texture=portraitSource.LoadMonsterFrame(p.Template,i+1,p.Tier); }
        catch(Exception) { /* Portrait alone if the controller went away. */ }
        if(texture==null) { portraitsPending=true; return; }
        p.Frame.texture=texture;
        p.Frame.gameObject.SetActive(true);
    }

    private void RefreshPortraits(float now)
    {
        if(portraitEvent==null || (!portraitsPending && now<portraitCheck) ||
           !regular.gameObject.activeInHierarchy) return;
        portraitCheck=now+.5f;
        portraitsPending=false;
        bool requested=false,projected=false;
        for(int i=0;i<portraits.Length;i++)
        {
            var p=portraits[i];
            if(p.Template==null) continue;
            if(p.Image.gameObject.activeSelf)
            {
                if(p.Image.sprite!=null && p.Image.sprite.texture!=null)
                {
                    RefreshFrame(i,now,ref projected);
                    continue;
                }
                ResetPortrait(i,p.Template,p.Tier);
            }
            if(p.Request==null && p.Tries<4)
            {
                if(requested || now<p.RetryAt) { portraitsPending=true; continue; }
                requested=true;
                p.RetryAt=now+.35f*++p.Tries;
                try { p.Request=portraitSource.LoadMonster(p.Template,i+1,out p.Placement); }
                catch(Exception) { p.Request=null; }
            }
            var task=p.Request;
            if(task!=null && !task.IsCompleted && now<p.RetryAt+3f)
            {
                portraitsPending=true;
                continue;
            }
            p.Request=null;
            var sprite=task?.Status==TaskStatus.RanToCompletion?task.Result:null;
            if(task!=null && task.IsFaulted) { var ignored=task.Exception; }
            if(sprite==null || sprite.texture==null || sprite.rect.width<1 || sprite.rect.height<1)
            {
                if(p.Tries<4) portraitsPending=true;
                continue;
            }
            p.Image.sprite=sprite;
            // UI.Image preserves aspect relative to its pivot. This HUD has a
            // top-left pivot, so center the fitted rectangle explicitly.
            // Use the encounter's offsets inside the frame's 3-unit viewport.
            float unit=FrameSide/3f;
            float scale=unit*p.Placement.z/Mathf.Max(sprite.rect.width,sprite.rect.height);
            float w=scale*sprite.rect.width,h=scale*sprite.rect.height;
            p.Image.rectTransform.sizeDelta=new Vector2(w,h);
            p.Image.rectTransform.anchoredPosition=new Vector2(CenterX+p.Placement.x*unit-w/2,
                (h-PortraitRowHeight)/2+p.Placement.y*unit);
            names[i].gameObject.SetActive(false);
            p.Image.gameObject.SetActive(true);
            RefreshFrame(i,now,ref projected);
        }
    }

    internal void RefreshPictures()
    {
        RefreshPortraits(Time.unscaledTime);
        RefreshBoardPictures();
    }
}
