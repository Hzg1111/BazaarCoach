using System;
using System.Threading.Tasks;
using UnityEngine;
using TheBazaar;
using BazaarGameShared.Domain.Cards;

// Resolve just the selected player's own items, on the Unity main thread.
// No files, exports, screen captures, materials instantiated by the HUD or network clients.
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
                if(card==null || !ReferenceEquals(card.Owner,run.Player) ||
                   card.Template==null || card.Type.ToString()!="Item") continue;
                string section=card.Section.ToString();
                if(section!="Hand" && section!="Stash") continue;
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
