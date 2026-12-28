using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using UnityEngine;

// The game owns its source textures. Only dispose of our small GPU copies.
// Tasks have no references to cells, so late completions cannot paint a different row.
internal sealed class CardThumbnails
{
    private sealed class Entry
    {
        internal RenderTexture Texture;
        internal Task<Texture> Request;
        internal int Attempts;
        internal float RetryAt;
    }
    private readonly Dictionary<string,Entry> byTemplate=new Dictionary<string,Entry>();
    private readonly string[] wanted=new string[13];
    private readonly CardArtSource source=new CardArtSource();
    private static readonly RenderTextureFormat[] ColorFormats={
        RenderTextureFormat.RGB111110Float, RenderTextureFormat.RGB565
    };
    private static void Release(RenderTexture preview)
    {
        if(preview==null) return;
        preview.Release();
        UnityEngine.Object.Destroy(preview);
    }
    private static RenderTexture Preview(Texture art)
    {
        if(art==null || art.width<1 || art.height<1) return null;
        // The card shader uses alpha as an effects mask. RawImage would treat
        // it as opacity. A single RGB-only GPU blit preserves the whole face.
        float scale=Mathf.Min(1f,320f/Math.Max(art.width,art.height));
        int w=Math.Max(1,Mathf.RoundToInt(art.width*scale));
        int h=Math.Max(1,Mathf.RoundToInt(art.height*scale));
        var active=RenderTexture.active;
        foreach(var format in ColorFormats)
        {
            if(!SystemInfo.SupportsRenderTextureFormat(format)) continue;
            RenderTexture preview=null;
            bool ready=false;
            try
            {
                preview=new RenderTexture(w,h,0,format);
                if(!preview.Create() || preview.format!=format) continue;
                Graphics.Blit(art,preview);
                ready=true;
                return preview;
            }
            catch(Exception) { /* Try another RGB target or use the short label. */ }
            finally
            {
                RenderTexture.active=active;
                if(!ready) Release(preview);
            }
        }
        return null;
    }
    private bool settled;
    private float nextCheck;
    internal bool Pending { get { return !settled; } }
    internal bool CheckLive(float now)
    {
        if(now<nextCheck) return false;
        nextCheck=now+.5f;
        return true;
    }
    internal void BeginBoard()
    {
        Array.Clear(wanted,0,wanted.Length);
        settled=false;
        if(byTemplate.Count>40) Clear();
    }
    internal void Clear()
    {
        foreach(var e in byTemplate.Values) Release(e.Texture);
        byTemplate.Clear();
        Array.Clear(wanted,0,wanted.Length);
        settled=true;
    }
    internal void Bind(int slot,string template)
    {
        wanted[slot]=template;
        if(!byTemplate.ContainsKey(template)) byTemplate.Add(template,new Entry());
        settled=false;
    }
    internal Texture At(int slot)
    {
        Entry e;
        string key=wanted[slot];
        if(key==null || !byTemplate.TryGetValue(key,out e)) return null;
        if(e.Texture!=null && !e.Texture.IsCreated())
        {
            Release(e.Texture);
            e.Texture=null;
            e.Attempts=0;
            settled=false;
        }
        return e.Texture;
    }
    internal void Tick(float now)
    {
        if(settled) return;
        int pending=0;
        foreach(var e in byTemplate.Values)
        {
            var task=e.Request;
            if(task==null) continue;
            if(!task.IsCompleted)
            {
                // If an asset stalls, let other slots finish and keep its text fallback.
                if(now >= e.RetryAt+3f) { e.Request=null; e.Attempts=2; }
                else ++pending;
                continue;
            }
            e.Request=null;
            if(task.Status==TaskStatus.RanToCompletion) e.Texture=Preview(task.Result);
            else if(task.IsFaulted) { var ignored=task.Exception; }
        }
        settled=true;
        for(int i=0;i<wanted.Length;i++)
        {
            string id=wanted[i];
            if(id==null) continue;
            var e=byTemplate[id];
            if(e.Texture!=null || (e.Attempts>=2 && e.Request==null)) continue;
            settled=false;
            if(e.Request!=null || pending>=2 || now<e.RetryAt) continue;
            e.Attempts++;
            e.RetryAt=now+1f;
            try { e.Request=source.Load(id); } catch(Exception) { e.Request=null; }
            break; // at most one new lookup per frame
        }
    }
}
