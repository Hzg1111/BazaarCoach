// Local, offline adapter for AlphaBazaar's CombatEngine. No controller or game connection.
using BazaarGameShared.Domain.Cards;
using BazaarGameShared.Domain.Core.Types;
using BazaarGameShared.Infra.Serialization;
using BazaarSandbox.Engine;
using BazaarSandbox.Runtime;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using CA = BazaarGameShared.Domain.Core.Types.ECardAttributeType;
using PA = BazaarGameShared.Domain.Core.Types.EPlayerAttributeType;

namespace CoachBattle;

sealed class Card
{
    public string Id, Template, Type, Tier, Enchant;
    public int Slot;
    public string[] Tags = [];
    public Dictionary<string,int> Overrides = new(), Observed = new(), Gains = new();
    public TCardBase Data;

    public CardInstance Create(Combatant owner, int slot, bool stash, bool inspecting = false)
    {
        EEnchantmentType? extra = string.IsNullOrEmpty(Enchant) ? null : Enum.Parse<EEnchantmentType>(Enchant);
        ETier tier = Enum.Parse<ETier>(Tier);
        var card = new CardInstance(Data, tier, extra, (EContainerSocketId)slot,
            stash ? EInventorySection.Stash : EInventorySection.Hand) {Owner = owner};
        foreach (var (k,v) in Overrides) if (Enum.TryParse<CA>(k, out var t)) card.Override(t,v);
        foreach (var (k,v) in Gains) if (Enum.TryParse<CA>(k, out var t)) card.Nudge(t,v);
        // The snapshot contains the effective tag set. During calibration start
        // with the template and enchantment only; both are already on the instance.
        if (!inspecting)
            foreach (var tag in Tags ?? []) if (Enum.TryParse<ECardTag>(tag, out var t)) card.BaseTags.Add(t);
        card.ResetTagsToBase();
        if (Type == "Skill") owner.Skills.Add(card);
        else if (Type == "SocketEffect") owner.SocketInventory.AddItem(card, (EContainerSocketId)slot, true);
        else if (stash) owner.StashInventory.AddItem(card, (EContainerSocketId)slot, true);
        else owner.HandInventory.AddItem(card, (EContainerSocketId)slot, true);
        return card;
    }
}

sealed class Side
{
    public int Hp;
    public string Hero;
    public bool Monster;
    public Dictionary<string,int> Attrs = new();
    public Card[] Cards;
    public Combatant Build(bool mine, Dictionary<string,int> layout = null,
                           Dictionary<Card,CardInstance> inspect = null)
    {
        var p = new Combatant {
            Label = mine ? "self" : "enemy", HealthMax = Hp, Health = Hp, IsMonsterBoard = Monster,
            CombatantId = mine ? ECombatantId.Player : ECombatantId.Opponent,
            Hero = Enum.TryParse<EHero>(Hero, out var h) ? h : EHero.Common,
            RageMax = Attrs.GetValueOrDefault("RageMax") is > 0 and var rage ? rage : null,
            EnragedDurationMaxMs = Attrs.GetValueOrDefault("EnragedDurationMax") is > 0 and var dur ? dur : null,
            Regen = Attrs.GetValueOrDefault("HealthRegen")
        };
        foreach (var (k,v) in Attrs)
            if (k is not ("Health" or "HealthMax" or "HealthRegen") && Enum.TryParse<PA>(k, out var t))
                p.Extra[t] = v;
        foreach (var c in Cards.OrderBy(c => layout?.GetValueOrDefault(c.Id, c.Slot) ?? c.Slot))
        {
            bool stash = layout != null && c.Type == "Item" && !layout.ContainsKey(c.Id);
            // Stash items are inspected to recover persistent gains. In combat
            // only the current candidate's fielded items should participate.
            if (stash && inspect == null) continue;
            int slot = layout?.GetValueOrDefault(c.Id, c.Slot) ?? c.Slot;
            var instance = c.Create(p, slot, stash, inspect != null);
            if (inspect != null) inspect[c] = instance;
        }
        return p;
    }
}

sealed record Trial(int Win, int Ms, int Hp, int EnemyHp, int Shield, int Crits, int Storm,
                    long Offense, long Defense, string[] Unsupported, string Error = null, int OpeningEnemyHp = 0);

public sealed class Session
{
    private readonly Side player;
    private readonly Side[] enemies;
    private readonly Dictionary<string,int>[] layouts;
    private readonly CombatRules rules;
    private readonly uint day, hour;
    private readonly List<string> warnings = new();

    private Session(JObject obj)
    {
        day = (uint)obj["day"];
        hour = (uint)obj["hour"];
        player = obj["player"].ToObject<Side>();
        enemies = obj["enemies"].ToObject<Side[]>();
        layouts = obj["layouts"].ToObject<Dictionary<string,int>[]>();
        var mode = (JObject)obj["mode"];
        var sand = (JObject)mode["Sandstorm"];
        TierResolver.StandardPrices = (JObject)mode["StandardPrices"];
        rules = new CombatRules {
            ResolvePostFightRewards = false, // Forecast this fight only. No post-win card transformations.
            MutualKnockoutGoesToPlayer = true,
            CritBaseBonusPercent = (int)mode["CritPercentMultiplier"] - 100,
            BurnDecayPercent = (int)mode["BurnDecrementByAsPercentage"],
            MulticastDelayMs = (int)mode["CombatSimEffectDelay"],
            SandstormWarningMs = (int)sand["CountdownStartTime"],
            SandstormDamageStartMs = (int)sand["CountdownStartTime"] + (int)sand["CountdownDuration"],
            SandstormBaseTickFrames = (int)sand["BaseTickRate"] / 50,
            SandstormTickFrameFloor = (int)sand["TickRateFloor"] / 50,
            SandstormBaseDamage = (int)sand["BaseDamage"],
            SandstormDamageScalar = (int)sand["AdditiveScalar"]
        };
        var serializer = JsonSerializer.Create(new JsonSerializerSettings {
            Converters = {new BazaarJsonDerivedTypeConverter()}
        });
        var templates = new Dictionary<string, TCardBase>();
        RunContext.BaseRageEffect = null;
        foreach (var pair in (JObject)obj["templates"])
        {
            var data = pair.Value.ToObject<TCardBase>(serializer);
            if (data.Id.ToString() != pair.Key) throw new InvalidDataException("Template mismatch");
            if (data.InternalName == "Base Rage Effect") RunContext.BaseRageEffect = data;
            templates[pair.Key] = data;
        }
        Transforms.Install(obj, templates);
        foreach (var side in enemies.Append(player))
            foreach (var c in side.Cards) c.Data = templates[c.Template];
        Solve();
    }

    private RunContext Context(Combatant p, Combatant e) =>
        new() {Player = p, Opponent = e, Day = day, Hour = hour};

    // Only fit the original choice screen. Moving a card preserves its own permanent
    // modifiers while letting all neighbor and single-weapon auras change.
    private void Solve()
    {
        var map = new Dictionary<Card, CardInstance>();
        var side = player.Build(true, layouts[0], map);
        var dummy = new Combatant {CombatantId = ECombatantId.Opponent, Health = 100, HealthMax = 100};
        var engine = new CombatEngine(Context(side, dummy), rules with {RunPhase = true}, 1);
        int targetHp = player.Hp;
        // Recover only unexplained persistent tags. A neighbour such as Piano
        // grants Friend while adjacent, including in the stash. Freezing this in
        // BaseTags would award an extra ally after Piano was moved or removed.
        if (map.Any(p => (p.Key.Tags ?? []).Any(tag =>
            Enum.TryParse<ECardTag>(tag, out var t) && !p.Value.BaseTags.Contains(t))))
        {
            engine.FoldAurasForInspection();
            foreach (var (spec, card) in map)
            {
                spec.Tags = (spec.Tags ?? []).Where(tag =>
                    Enum.TryParse<ECardTag>(tag, out var t) && !card.Tags.Contains(t)).ToArray();
                foreach (var tag in spec.Tags) card.BaseTags.Add(Enum.Parse<ECardTag>(tag));
            }
        }
        // The displayed stat may be multiplied after permanent changes. A full
        // displayed correction would oscillate forever for a 2x enchantment.
        // Track only consecutive adjustments to the same card and stat.
        var previous = new Dictionary<(CardInstance, CA), (int Pass, int Seen, int Step)>();
        for (int pass = 0; pass < 24; pass++)
        {
            engine.FoldAurasForInspection();
            bool changed = side.MoveBasesToward(targetHp, player.Attrs.GetValueOrDefault("HealthRegen"));
            foreach (var (spec, c) in map)
            foreach (var (key, value) in spec.Observed)
            {
                if (!Enum.TryParse<CA>(key, out var t) || key == "CooldownMax") continue;
                int current = key == "SellPrice" ? c.BaseAttributes.GetValueOrDefault(t) + c.Deltas.GetValueOrDefault(t)
                                                : c.GetAttributeValue(t) ?? 0;
                if (value == current || (key == "Multicast" && value <= 1 && current <= 1)) continue;
                if (key == "CritChance" && value == 100 && current >= 100) continue;
                int step = value-current;
                if (previous.TryGetValue((c, t), out var last) && last.Pass == pass-1 &&
                    Math.Sign(step) != Math.Sign(last.Step))
                {
                    double slope = ((double)current-last.Seen)/last.Step;
                    if (slope > 1)
                    {
                        int scaled = (int)Math.Round(step/slope);
                        step = scaled != 0 ? scaled : Math.Sign(step);
                    }
                }
                previous[(c, t)] = (pass, current, step);
                c.Nudge(t, step);
                changed = true;
            }
            if (!changed) break;
            if (pass == 23) warnings.Add("原站位光环未完全收敛，属性为估算");
        }
        foreach (var (spec, c) in map)
        {
            if (spec.Observed.TryGetValue("CooldownMax", out int cooldown) && cooldown > 0)
            {
                for (int i = 0; i < 24; i++)
                {
                    int diff = cooldown - CombatEngine.EffectiveCooldown(c, rules.FrameMs);
                    if (Math.Abs(diff) <= 1) break;
                    c.Nudge(CA.CooldownMax, diff);
                    if (i == 23) warnings.Add(c.Name + " 冷却未完全收敛");
                }
            }
            spec.Gains = c.Deltas.Where(p => p.Value != 0).ToDictionary(p => p.Key.ToString(), p => p.Value);
        }
        player.Hp = side.HealthMax;
        player.Attrs["HealthRegen"] = side.Regen;
    }

    private Trial Fight(int layout, int enemy, int seed, bool benchmark)
    {
        try
        {
            var p = player.Build(true, layouts[layout]);
            var e = enemies[enemy].Build(false);
            // A passive target measures board damage alone. Do not credit sandstorm kills.
            var policy = benchmark ? rules with {MaxCombatMs=30000, SandstormDamageStartMs=31000,
                                                 SandstormWarningMs=31000} : rules;
            var combat = new CombatEngine(Context(p,e), policy, seed);
            var r = combat.Run();
            return new Trial(r.Winner == "self" ? 1 : r.Winner == "draw" ? -1 : 0, r.ElapsedMs,
                p.Health, e.Health, p.Shield, r.PlayerCrits, r.ReachedSandstorm ? 1 : 0,
                CombatEngine.Offense(r.PlayerOutput), CombatEngine.Defense(r.PlayerOutput),
                r.Coverage.Unsupported_.Keys.ToArray(), OpeningEnemyHp: combat.OpeningOpponentHealth);
        }
        catch (Exception ex) { return new Trial(-2,0,0,0,0,0,0,0,0,[],ex.Message); }
    }

    private object Batch(JObject args)
    {
        int samples = (int)args["samples"], seed = (int)args["seed"];
        bool benchmark = (bool?)args["benchmark"] == true;
        var pairs = args["pairs"].ToObject<int[][]>();
        var all = new Trial[checked(samples * pairs.Length)];
        Parallel.For(0, all.Length, new ParallelOptions {MaxDegreeOfParallelism = Math.Min(2, Environment.ProcessorCount)},
            i => {
                var pair = pairs[i / samples];
                all[i] = Fight(pair[0],pair[1],unchecked(seed + (i % samples) * 7919 + (benchmark ? 0 : pair[1] * 1000003)),
                               benchmark);
            });
        return pairs.Select((pair,i) => {
            var trials = all.AsSpan(i*samples,samples).ToArray();
            return new {
                layout = pair[0], enemy = pair[1],
                opening_hp = trials.All(t => t.OpeningEnemyHp == trials[0].OpeningEnemyHp)
                    ? trials[0].OpeningEnemyHp : 0,
                outcomes = string.Concat(trials.Select(t => t.Win switch {1 => 'W',0 => 'L', -1 => 'D',_ => 'X'})),
                ms = (int)trials.Average(t => t.Ms), hp = (int)trials.Average(t => t.Hp),
                enemy_hp = (int)trials.Average(t => t.EnemyHp), shield = (int)trials.Average(t => t.Shield),
                crits = Math.Round(trials.Average(t => t.Crits),2), storm = trials.Sum(t => t.Storm),
                offense = (long)trials.Average(t => t.Offense), defense = (long)trials.Average(t => t.Defense),
                killMs = benchmark ? trials.Where(t => t.Win == 1 && t.Storm == 0).Select(t => (int?)t.Ms).Average() : null,
                // Keep seed order, so swapping an item requires paired evidence
                // rather than a small difference between two averages.
                times = benchmark ? trials.Select(t => t.Ms).ToArray() : null,
                hits = benchmark ? trials.Select(t => t.Offense).ToArray() : null,
                unsupported = trials.SelectMany(t => t.Unsupported).Distinct().Take(12).ToArray(),
                errors = trials.Select(t => t.Error).Where(e => e != null).Distinct().Take(3).ToArray()
            };
        }).ToArray();
    }

    public static void Listen()
    {
        Session current = null;
        string line;
        while ((line = Console.ReadLine()) != null)
        {
            try {
                var obj = JObject.Parse(line);
                if (obj["templates"] != null) {
                    current = new Session(obj);
                    Console.WriteLine(JsonConvert.SerializeObject(new {ready=true, warnings=current.warnings}));
                }
                else Console.WriteLine(JsonConvert.SerializeObject(current.Batch(obj)));
            }
            catch (Exception ex) {Console.WriteLine(JsonConvert.SerializeObject(new {error=ex.GetBaseException().Message}));}
        }
    }
}
