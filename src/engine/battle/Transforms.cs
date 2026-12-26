// Combat-only replacement pools assembled from the installed client by transforms.py.
using BazaarGameShared.Domain.Cards;
using BazaarGameShared.Domain.Cards.Interfaces;
using BazaarGameShared.Domain.Cards.Item;
using BazaarGameShared.Domain.Core.Types;
using BazaarSandbox.Engine;
using BazaarSandbox.Runtime;
using Newtonsoft.Json.Linq;

namespace CoachBattle;

static class Transforms
{
    // One session owns the worker. All seeds read the same immutable catalogs.
    public static void Install(JObject obj, Dictionary<string,TCardBase> templates)
    {
        CombatEngine.TransformContexts = new();
        CombatEngine.TransformPicker = null;
        CombatEngine.TransformEnchantment = null;
        if (obj["transforms"] is not JArray specs) return;
        var pools = new List<TCardBase[]>();
        var enchantments = new List<Dictionary<Guid, EEnchantmentType[]>>();
        foreach (var spec in specs.OfType<JObject>())
        {
            var pool = (spec["ids"] as JArray)?.Select(id => templates[(string)id]).ToArray() ?? [];
            var legal = new Dictionary<Guid, EEnchantmentType[]>();
            if (spec["enchantments"] is JArray names)
            {
                var requested = names.Select(t => Enum.Parse<EEnchantmentType>((string)t)).Distinct().ToArray();
                foreach (var card in pool)
                {
                    if (card is not TCardItem { Enchantments: { } options })
                        throw new InvalidDataException("Missing enchantment map");
                    var choices = requested.Where(e => options.ContainsKey(e)).ToArray();
                    if (choices.Length == 0) throw new InvalidDataException("No legal enchantment");
                    legal.Add(card.Id, choices);
                }
            }
            enchantments.Add(legal);
            var context = new JObject {
                ["pool"] = pools.Count,
                ["inherit"] = (bool?)spec["inherit"] ?? false,
                ["inheritEnchantment"] = (bool?)spec["inheritEnchantment"] ?? false,
                ["excludeLegendary"] = (bool?)spec["excludeLegendary"] ?? false,
                ["count"] = (int?)spec["count"] ?? 0,
                ["attribute"] = (string)spec["attribute"]
            };
            pools.Add(pool);
            CombatEngine.TransformContexts[(Guid.Parse((string)spec["host"]), (string)spec["ability"])] = context;
        }
        CombatEngine.TransformEnchantment = (context, target, template, rng) =>
        {
            if (enchantments[(int)context["pool"]].TryGetValue(template.Id, out var choices))
                return choices[rng.Next(choices.Length)];
            if ((bool)context["inheritEnchantment"] && target.Enchantment is { } source &&
                template is TCardItem { Enchantments: { } options } && options.ContainsKey(source))
                return source;
            return null;
        };
        CombatEngine.TransformPicker = (context, target, rng) =>
        {
            var result = new List<(TCardBase Template, ETier Tier)>();
            var pool = pools[(int)context["pool"]];
            // TSpawnFilterTarget is resolved by CombatEngine.Copies, using the actual board.
            if (pool.Length == 0) return result;
            // TransformDestroyed supplies Limit from the live host. Otherwise the only
            // dynamic count admitted by prepare is a reference to the target itself.
            int count = (int?)context["Limit"]?["Value"] ??
                        ((string)context["attribute"] == "Custom_0"
                         ? target.GetAttributeValue(ECardAttributeType.Custom_0) ?? 0
                         : (int)context["count"]);
            // All admitted replacements occupy one socket each.
            for (int i=0; i < Math.Min(count, (int)target.Size); i++)
            {
                var card = pool[rng.Next(pool.Length)];
                var tier = card.StartingTier;
                if ((bool)context["inherit"])
                {
                    var tiers = ((IHasTierData)card).Tiers.Keys
                        .Where(t => !(bool)context["excludeLegendary"] || t != ETier.Legendary);
                    // Inherit up to the target's tier, with the replacement's
                    // lowest legal tier as the floor (e.g. Virus has no Bronze).
                    tier = tiers.Where(t => t <= target.Tier).DefaultIfEmpty(tiers.Min()).Max();
                }
                result.Add((card, tier));
            }
            return result;
        };
    }
}
