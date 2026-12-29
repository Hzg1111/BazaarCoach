// Local, read-only subset of the AlphaBazaar snapshot format (dgyzmyx649/AlphaBazaar).
// Reference license: https://polyformproject.org/licenses/noncommercial/1.0.0/
using System;
using System.Collections.Generic;
using System.Linq;
using BazaarGameClient.Domain.Models.Cards;
using BazaarGameShared.Domain.Core;
using BazaarGameShared.Domain.Core.Types;
using Newtonsoft.Json.Linq;
using TheBazaar;

// No plugin entry point here. The in-game controller calls Capture only while
// the user has requested a report. Game references never go to the worker.
internal static class CoachSnapshot
{
    private static readonly string[] Resources = {
        "Health", "HealthMax", "HealthRegen", "Gold", "Level", "Experience", "Prestige", "Income",
        "RageMax", "EnragedDurationMax", "GoldEarned", "GoldSpent", "UnlockedSlots",
        // Player counters (gold gained, weapons bought, reagents transformed).
        // Keep them separate from item Custom_* values and current gold.
        "Custom_3", "Custom_4", "Custom_9"
    };
    // Instance attributes on choice pages. Combat-only modifiers can be absent.
    private static readonly HashSet<string> CardStats = new HashSet<string> {
        "DamageAmount", "CritChance", "Multicast", "CooldownMax", "Ammo", "AmmoMax",
        "ShieldApplyAmount", "BurnApplyAmount", "PoisonApplyAmount", "HealAmount",
        "Lifesteal", "RegenApplyAmount", "ChargeAmount", "HasteAmount", "SlowAmount",
        "FreezeAmount", "ReloadAmount", "PercentCooldownReduction", "FlatCooldownReduction",
        "Tiny", "ChargeTargets", "SlowTargets", "FreezeTargets", "HasteTargets", "ReloadTargets",
        "DamageCrit", "HealCrit", "ShieldCrit", "BurnCrit", "PoisonCrit", "RegenCrit",
        "PercentSlowReduction", "PercentFreezeReduction", "RageApplyAmount", "TempoApplyAmount",
        "BurnRemoveAmount", "PoisonRemoveAmount", "DestroyImmunity", "CooldownDisabled",
        "FlyingTargets", "DisableTargets", "DestroyTargets", "ForceUseTargets",
        "RepairTargets", "TransformTargets", "EnchantTargets", "EnchantRemoveTargets",
        "ShieldRemoveAmount", "RegenRemoveAmount", "TempoRemoveAmount", "RageRemoveAmount",
        "TempoCost", "FlatTempoCostReduction", "PercentTempoCostReduction",
        "PercentChargeReduction", "PercentHasteReduction", "QuestCompletedCount"
    };

    internal static bool InRun()
    {
        var run = Data.Run;
        return run != null && run.Player != null;
    }

    internal static JObject Capture()
    {
        var run = Data.Run;
        var page = Data.CurrentState;
        if (run == null || run.Player == null || page == null || page.SelectionSet == null)
            return new JObject();
        string phase = page.StateName.ToString();
        if (phase != "Choice" && phase != "Encounter" && phase != "Loot" && phase != "LevelUp")
            return new JObject();
        var ids = page.SelectionSet.Select(x => x.ToString()).ToArray();
        if (ids.Length == 0) return new JObject();
        var choices = new HashSet<string>(ids);
        var list = new JArray();
        foreach (var card in Data.Entities.Values)
        {
            string id = card.InstanceId.ToString();
            bool mine = Object.ReferenceEquals(card.Owner, run.Player);
            bool offered = choices.Contains(id);
            if (!offered && !mine) continue;
            string kind = card.Type.ToString();
            string section = Convert.ToString(card.Section);
            if (!offered && kind != "Skill" && kind != "SocketEffect" &&
                !(kind == "Item" && (section == "Hand" || section == "Stash"))) continue;
            if (card.Template == null) continue;
            string enchant = null;
            if (kind == "Item")
            {
                try { enchant = Convert.ToString(card.GetEnchantment()); }
                catch (Exception) { enchant = null; } // Enchantment is optional during transitions.
            }
            var attributes = new JObject();
            if (card.Attributes != null)
                foreach (var pair in card.Attributes)
                {
                    string key = pair.Key.ToString();
                    if ((offered && key == "BuyPrice") || (mine && !offered && kind == "Item" && key == "SellPrice")
                        // Read skill stacks separately. The engine selects which
                        // counters belong to persistent skill auras.
                        || (mine && !offered && kind == "Skill" && key == "Custom_1")
                        || CardStats.Contains(key) || key.StartsWith("Quest_", StringComparison.Ordinal))
                        attributes[key] = pair.Value;
                }
            JArray tags=null;
            if(card.Tags!=null)
            {
                tags=new JArray();
                foreach(var tag in card.Tags) tags.Add(tag.ToString());
            }
            // Construct a single detached tree. FromObject used to walk and copy
            // every attributes object and then serialize all cards a second time.
            list.Add(new JObject {
                {"id",id}, {"template",card.TemplateId.ToString()}, {"name",card.Template.InternalName},
                {"type",kind}, {"tier",card.Tier.ToString()}, {"size",card.Size.ToString()},
                {"owner",mine ? "player" : null}, {"tags",tags}, {"section",section},
                {"socket",Convert.ToString(card.LeftSocketId)}, {"enchant",enchant}, {"attributes",attributes}
            });
        }
        var player = run.Player;
        var resources = new JObject();
        foreach (var pair in player.Attributes)
        {
            string key=pair.Key.ToString();
            if(Resources.Contains(key)) resources[key]=pair.Value;
        }
        return new JObject {
            {"source","coach_snapshot"},
            {"run",new JObject {{"day",run.Day}, {"hour",run.Hour}}},
            {"state",new JObject {
                {"name",phase}, {"selection",new JArray(ids)}, {"encounter_id",page.CurrentEncounterId},
                {"reroll_cost",page.RerollCost}, {"rerolls_remaining",page.RerollsRemaining}
            }},
            {"player",new JObject {{"hero",player.Hero.ToString()}, {"attributes",resources}}},
            {"cards",list}
        };
    }
}
