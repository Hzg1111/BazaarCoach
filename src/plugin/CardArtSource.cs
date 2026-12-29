using System;
using System.Linq;
using System.Threading.Tasks;
using UnityEngine;
using TheBazaar;
using BazaarGameShared.Domain.Cards;
using BazaarGameShared.Domain.Core.Types;

// Resolve held items and visible shop / encounter choices on the Unity main thread.
// All game meshes, materials, sprites and textures are borrowed read-only.
internal sealed class CardArtSource
{
    private static bool Valid(Texture t)
    {
        return t is Texture2D && t!=null && t.width>=16 && t.height>=16;
    }
    private static readonly string[] artProperties={"_CardArt","_ArtTex","_BaseMap","_MainTex","_Albedo"};
    private static Texture Artwork(Material material)
    {
        if(material==null) return null;
        foreach(string name in artProperties)
        {
            if(!material.HasProperty(name)) continue;
            var t=material.GetTexture(name);
            if(Valid(t)) return t;
        }
        var main=material.mainTexture;
        return Valid(main)?main:null;
    }

    // The game loads each encounter's ArtKey before registering its controller.
    // Borrow the sprite (including its atlas UVs and alpha), never its asset handle.
    internal Task<Sprite> LoadMonster(string template,int index,out Vector3 placement)
    {
        // XY is the centre in CardVisuals space. Z carries the largest side
        // in the same units, so a different portrait keeps its native scale.
        placement=new Vector3(.005f,.015f,2.74f);
        try
        {
            var encounter=MonsterController(template,index);
            if(encounter==null) return Task.FromResult<Sprite>(null);
            var asset=encounter.CurrentEncounterDataObject;
            var sprite=asset.portraitTextureReference;
            if(sprite==null || sprite.texture==null) return Task.FromResult<Sprite>(null);
            var offset=asset.portraitPositionOffset;
            var scale=asset.portraitScaleOffset;
            float size=Math.Max(sprite.rect.width*scale.x,sprite.rect.height*scale.y)/sprite.pixelsPerUnit;
            if(size>0 && size<=3 && Math.Abs(offset.x)<=.25f && Math.Abs(offset.y)<=.25f)
                placement=new Vector3(offset.x,offset.y,size);
            return Task.FromResult(sprite);
        }
        catch(Exception) { return Task.FromResult<Sprite>(null); }
    }

    private static EncounterController MonsterController(string template,int index)
    {
        Guid id;
        if(!Guid.TryParseExact(template,"D",out id) || id==Guid.Empty) return null;
        var choices=Data.CurrentState?.SelectionSet;
        if(Data.Run==null || Data.Entities==null || choices==null || index<1 || index>choices.Count)
            return null;
        // A template can occur twice. Resolve the exact one-based choice, then
        // verify both its template and its live instance before borrowing art.
        string instance=choices[index-1];
        if(string.IsNullOrEmpty(instance)) return null;
        var card=Data.GetCard(instance);
        if(card==null || card.InstanceId.Value!=instance || card.TemplateId!=id ||
           card.Type!=ECardType.CombatEncounter) return null;
        var controllers=Data.CardAndSkillLookup?.CardControllerDictionary;
        CardController controller;
        if(controllers==null || !controllers.TryGetValue(card,out controller)) return null;
        var encounter=controller as EncounterController;
        // Cleanup clears both fields before pooling. Reject a recycled view
        // instead of looking at a renderer that may still show the previous card.
        if(encounter==null || !ReferenceEquals(encounter.CardData,card) ||
           encounter.CurrentEncounterDataObject==null) return null;
        return encounter;
    }

    // The native rarity frames are non-readable meshes. Project their GPU
    // geometry and UVs in CardVisuals space, behind the separate portrait.
    private static bool DrawLayer(Material copy,Transform layer,Texture art)
    {
        if(layer==null || !Valid(art)) return false;
        var filter=layer.GetComponent<MeshFilter>();
        var mesh=filter==null?null:filter.sharedMesh;
        if(mesh==null || mesh.subMeshCount==0) return false;
        // The built-in composite interpolates between these two samplers.
        // Bind the same art to both for an unlit copy with depth and culling.
        if(copy.HasProperty("_Overlay"))
        {
            copy.SetTexture("_MainTex",art);
            copy.SetTexture("_Overlay",art);
        }
        else copy.SetTexture("_BaseMap",art);
        if(!copy.SetPass(0)) return false;
        var matrix=Matrix4x4.TRS(layer.localPosition,layer.localRotation,layer.localScale);
        for(int i=0;i<mesh.subMeshCount;i++) Graphics.DrawMeshNow(mesh,matrix,i);
        return true;
    }

    // Caller owns only the returned projection. No scene camera, clones of
    // the encounter, material changes on its renderers, or pixel readback.
    internal RenderTexture LoadMonsterFrame(string template,int index,string tier)
    {
        RenderTexture output=null;
        Material copy=null;
        bool ready=false;
        try
        {
            if(tier!="Bronze" && tier!="Silver" && tier!="Gold" &&
               tier!="Diamond" && tier!="Legendary") return null;
            var encounter=MonsterController(template,index);
            if(encounter==null || encounter.CardVisuals==null) return null;
            var root=encounter.CardVisuals.transform;
            var frame=root.Find("RarityFrame_"+tier+"_SM");
            if(frame==null) return null;
            var renderer=frame.GetComponent<MeshRenderer>();
            var material=renderer==null?null:renderer.sharedMaterial;
            if(material==null || !material.HasProperty("_Base_Color")) return null;
            var art=material.GetTexture("_Base_Color");
            if(!Valid(art)) return null;
            // A plain blit draws the opaque back of the frame over the scene.
            // Both passes below use LEqual, ZWrite and back-face culling.
            var shader=Shader.Find("Hidden/LayeredComposite");
            if(shader==null || !shader.isSupported) shader=Shader.Find("Universal Render Pipeline/Unlit");
            if(shader==null || !shader.isSupported || !SystemInfo.SupportsRenderTextureFormat(RenderTextureFormat.ARGB32))
                return null;
            copy=new Material(shader);
            if(!copy.HasProperty("_Overlay"))
            {
                if(!copy.HasProperty("_BaseMap")) return null;
                copy.SetFloat("_Cull",2f);
                copy.SetFloat("_ZWrite",1f);
            }
            output=new RenderTexture(160,160,16,RenderTextureFormat.ARGB32);
            if(!output.Create()) return null;
            var active=RenderTexture.active;
            bool srgb=GL.sRGBWrite;
            GL.PushMatrix();
            try
            {
                RenderTexture.active=output;
                GL.sRGBWrite=output.sRGB;
                GL.Clear(true,true,Color.clear);
                // Same view as the prefab's portrait plane. Local -Z faces
                // the viewer, while Unity camera space looks along -Z.
                GL.modelview=Matrix4x4.Scale(new Vector3(1,1,-1));
                GL.LoadProjectionMatrix(Matrix4x4.Ortho(-1.5f,1.5f,-1.5f,1.5f,-1,1));
                DrawLayer(copy,root.Find("RarityFrame_BGImage_SM"),encounter.CurrentEncounterDataObject.backgroundTextureReference);
                if(!DrawLayer(copy,frame,art)) return null;
            }
            finally
            {
                GL.PopMatrix();
                RenderTexture.active=active;
                GL.sRGBWrite=srgb;
            }
            ready=true;
            return output;
        }
        catch(Exception) { return null; }
        finally
        {
            if(copy!=null) UnityEngine.Object.Destroy(copy);
            if(!ready && output!=null)
            {
                output.Release();
                UnityEngine.Object.Destroy(output);
            }
        }
    }

    internal async Task<Texture> Load(string template)
    {
        try
        {
            Guid id;
            if(!Guid.TryParseExact(template,"D",out id)) return null;
            var run=Data.Run;
            if(run==null || run.Player==null || Data.Entities==null) return null;
            var lookup=Data.CardAndSkillLookup;
            if(lookup==null || lookup.CardControllerDictionary==null) return null;
            ITCard requested=null;
            ItemController loader=null;
            foreach(var card in Data.Entities.Values)
            {
                if(card==null || card.Template==null || card.Type.ToString()!="Item") continue;
                string section=card.Section.ToString();
                bool held=ReferenceEquals(card.Owner,run.Player) && (section=="Hand" || section=="Stash");
                if(!held && (card.TemplateId!=id || Data.CurrentState?.SelectionSet==null ||
                    !Data.CurrentState.SelectionSet.Any(x=>x.ToString()==card.InstanceId.ToString()))) continue;
                bool match=card.TemplateId==id;
                if(match) requested=card.Template;
                if(!match && loader!=null) continue;
                CardController controller;
                if(!lookup.CardControllerDictionary.TryGetValue(card,out controller)) continue;
                var candidate=controller as ItemController;
                if(candidate==null || candidate.VisualsController==null) continue;
                loader=candidate;
                if(match) break;
            }
            if(requested==null || loader==null || string.IsNullOrEmpty(requested.ArtKey) ||
               requested.ArtKey=="Invalid") return null;
            // Stashed items may have no live view. GetCardMaterial resolves its
            // argument's ArtKey using the shared asset loader, so a player's
            // existing view can fetch the requested template without rebinding.
            var material=await loader.VisualsController.GetCardMaterial(requested);
            return ReferenceEquals(run,Data.Run)?Artwork(material):null;
        }
        catch(Exception) { return null; } // A view can be pooled during loading.
    }
}
