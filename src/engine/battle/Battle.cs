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
    public int? CurrentAmmo;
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
    // Key by the actual candidate object. Prepare once before parallel trials.
    private readonly Dictionary<Dictionary<string,int>,Dictionary<string,int>> benches = new();

    internal void PrepareBenches(Dictionary<string,int>[] layouts, Dictionary<Card,CardInstance> inspected)
    {
        bool WasOnBoard(Card c) => layouts[0].ContainsKey(c.Id);
        var items = Cards.Where(c => c.Type == "Item")
            .OrderBy(WasOnBoard).ThenByDescending(c => WasOnBoard(c) ? (int)inspected[c].Size : 0)
            .ThenBy(c => c.Slot).ToArray();
        foreach (var layout in layouts)
        {
            var board = new Dictionary<string,int>();
            benches[layout] = board;
            int used = 0;
            // Keep the original stash neighbours. Cards leaving the hand fill
            // free spaces, largest first. Only compact a fragmented bench.
            var stored = items.Where(c => !layout.ContainsKey(c.Id)).ToArray();
            foreach (var c in stored)
            {
                int width = (int)inspected[c].Size;
                int mask = (1 << width) - 1;
                int slot = WasOnBoard(c) ? 0 : c.Slot;
                while (slot + width <= 10 && (used & (mask << slot)) != 0) slot++;
                if (slot + width > 10)
                {
                    int next = 0;
                    foreach (var item in stored)
                    {
                        board[item.Id] = next;
                        next += (int)inspected[item].Size;
                    }
                    break;
                }
                used |= mask << slot;
                board[c.Id] = slot;
            }
        }
    }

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
        var bench = layout == null ? null : benches.GetValueOrDefault(layout);
        foreach (var c in Cards.OrderBy(c => layout?.GetValueOrDefault(c.Id, c.Slot) ?? c.Slot))
        {
            bool stash = layout != null && c.Type == "Item" && !layout.ContainsKey(c.Id);
            // The bench is the complement of this candidate, including cards
            // just moved off the board. It can be queried without taking turns.
            int slot = layout?.GetValueOrDefault(c.Id, c.Slot) ?? c.Slot;
            if (stash && inspect == null && (bench == null || !bench.TryGetValue(c.Id, out slot))) continue;
            var instance = c.Create(p, slot, stash, inspect != null);
            if (inspect != null) inspect[c] = instance;
        }
        return p;
    }
}

sealed record Trial(int Win, int Ms, int Hp, int EnemyHp, int Shield, int Crits, int Storm,
                    long Offense, long Defense, string[] Unsupported, string Error = null, int OpeningEnemyHp = 0,
                    IReadOnlyList<long> Timeline = null, int Missing = 0, double Fraction = 0);

public sealed class Session
{
    private readonly Side player;
    private readonly Side[] enemies;
    private readonly Dictionary<string,int>[] layouts;
    private readonly CombatRules rules;
    private readonly uint day, hour;
    private readonly List<string> warnings = new();

    private sealed record StaticCard(TCardBase Data, bool NeedsStash);
    // Single-packet constructor retained for the offline effect probes.
    private Session(JObject obj) : this(obj,new Dictionary<string,StaticCard>()) {}
    private Session(JObject obj, Dictionary<string,StaticCard> catalog)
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
            SummaryOnly = true,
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
        var records = (JObject)obj["templates"];
        // Include quests, enchantments and transformation pools. A target
        // can read the stash even without a WorksFromStash tooltip. The
        // latter also covers passives like Signet Ring that target the hero.
        // Actual effect eligibility is checked by ActiveIn/WorksIn at runtime.
        bool needsStash = false;
        foreach (var pair in records)
        {
            StaticCard entry;
            if (pair.Value.Type == JTokenType.Null) {
                if (!catalog.TryGetValue(pair.Key,out entry)) throw new InvalidDataException("Unknown template reference");
            } else {
                var spec = (JObject)pair.Value;
                var parsed = spec.ToObject<TCardBase>(serializer);
                if (parsed.Id.ToString() != pair.Key) throw new InvalidDataException("Template mismatch");
                bool stash = spec.Descendants().OfType<JProperty>().Any(p =>
                    (p.Name == "TargetSection" && p.Value.Type == JTokenType.String &&
                     ((string)p.Value).EndsWith("Stash", StringComparison.Ordinal))
                    || (p.Name == "WorksFromStash" && p.Value.Type == JTokenType.Boolean && (bool)p.Value));
                catalog[pair.Key] = entry = new(parsed,stash);
            }
            var data = entry.Data;
            needsStash |= entry.NeedsStash;
            if (data.InternalName == "Base Rage Effect") RunContext.BaseRageEffect = data;
            templates[pair.Key] = data;
        }
        Transforms.Install(obj, templates);
        foreach (var side in enemies.Append(player))
            foreach (var c in side.Cards) c.Data = templates[c.Template];
        Solve(needsStash);
    }

    private RunContext Context(Combatant p, Combatant e = null) =>
        new() {Player = p, Opponent = e, Day = day, Hour = hour};

    // Only fit the original choice screen. Moving a card preserves its own permanent
    // modifiers while letting all neighbor and single-weapon auras change.
    private void Solve(bool needsStash)
    {
        var map = new Dictionary<Card, CardInstance>();
        var side = player.Build(true, layouts[0], map);
        // A fabricated opponent would make Scythe and Anchor absorb part
        // of their enemy-dependent damage into permanent inventory gains.
        var engine = new CombatEngine(Context(side), rules with {RunPhase = true}, 1);
        int targetHp = player.Hp;
        void Inspect()
        {
            // Nudge re-syncs ammo from the capacity. Each pass must evaluate
            // shop auras using the actual remaining rounds, including zero.
            // Fight builds fresh instances and refills from their new layout.
            foreach (var (spec, card) in map)
                if (spec.CurrentAmmo is int rounds && card.HasAmmoAttribute)
                    card.Ammo = rounds;
            engine.FoldAurasForInspection();
        }
        // Recover only unexplained persistent tags. A neighbour such as Piano
        // grants Friend while adjacent, including in the stash. Freezing this in
        // BaseTags would award an extra ally after Piano was moved or removed.
        if (map.Any(p => (p.Key.Tags ?? []).Any(tag =>
            Enum.TryParse<ECardTag>(tag, out var t) && !p.Value.BaseTags.Contains(t))))
        {
            Inspect();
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
            Inspect();
            bool changed = side.MoveBasesToward(targetHp, player.Attrs.GetValueOrDefault("HealthRegen"));
            // Income is also a displayed total. Open for Business counts
            // stored Properties, while Ring King Gauntlets adds income only
            // on the board. Remove the original aura before trying other hands.
            if (player.Attrs.TryGetValue("Income", out int income))
            {
                int own = income - side.AuraExtra.GetValueOrDefault(PA.Income);
                changed |= side.Extra.GetValueOrDefault(PA.Income) != own;
                side.Extra[PA.Income] = own;
            }
            foreach (var (spec, c) in map)
            foreach (var (key, value) in spec.Observed)
            {
                if (!Enum.TryParse<CA>(key, out var t) || key == "CooldownMax") continue;
                // Visible sell price includes shop auras such as Trader. Combat-only
                // multipliers are excluded by the inspection phase, like other stats.
                int current = c.GetAttributeValue(t) ?? 0;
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
            if (pass == 23)
            {
                // A contradictory display can oscillate under multipliers. The
                // last guess is not evidence of a permanent buff. Keep only
                // fields that settled and refresh dependent cooldowns.
                foreach (var ((item, attr), change) in previous)
                    if (change.Pass >= pass - 1) item.Deltas.Remove(attr);
                Inspect();
                warnings.Add("部分光环与牌面不符，已忽略无法确认的属性加成");
            }
        }
        foreach (var (spec, c) in map)
        {
            if (spec.Observed.TryGetValue("CooldownMax", out int cooldown) && cooldown > 0)
            {
                // Invert the same flat-then-percent reduction as the engine.
                // At the cap there may be no solution. Never add the residual
                // again on every pass and carry that correction to a new slot.
                if (Math.Abs(cooldown - CombatEngine.EffectiveCooldown(c, rules.FrameMs)) > 1)
                {
                    int flat = c.GetAttributeValue(CA.FlatCooldownReduction) ?? 0;
                    int pct = c.GetAttributeValue(CA.PercentCooldownReduction) ?? 0;
                    double scale = (100 - Math.Min(100, pct)) / 100f;
                    if (scale > 0 && c.PrintedCooldown is int printed && printed > 0)
                    {
                        int recovered = flat + (int)Math.Round(cooldown / scale);
                        if (recovered >= CardInstance.MinCooldownMs &&
                            Math.Abs(CardInstance.ReducedCooldown(recovered, flat, pct) - cooldown) <= 1)
                            c.Nudge(CA.CooldownMax, recovered - printed);
                    }
                    if (Math.Abs(cooldown - CombatEngine.EffectiveCooldown(c, rules.FrameMs)) > 1)
                        warnings.Add(c.Name + " 冷却与牌面不符，未计入永久修正");
                }
            }
            spec.Gains = c.Deltas.Where(p => p.Value != 0).ToDictionary(p => p.Key.ToString(), p => p.Value);
        }
        player.Hp = side.HealthMax;
        player.Attrs["HealthRegen"] = side.Regen;
        if (player.Attrs.ContainsKey("Income")) player.Attrs["Income"] = side.Extra[PA.Income];
        if (needsStash) player.PrepareBenches(layouts, map);
    }

    private Trial Fight(int layout, int enemy, int seed, bool benchmark, bool timeline, long previewHp,
                        int? targetHp, bool pveStats)
    {
        Trial result = null;
        try
        {
            var p = player.Build(true, layouts[layout]);
            var e = enemies[enemy].Build(false);
            // Override this trial only, before opening auras read the enemy.
            // The shared Side remains the basis for the other paired batches.
            if (targetHp.HasValue) e.Health = e.HealthMax = targetHp.Value;
            // A passive target measures board damage alone. Do not credit sandstorm kills.
            var policy = benchmark ? rules with {MaxCombatMs=30000, SandstormDamageStartMs=31000,
                                                 SandstormWarningMs=31000, TrainingTimeline=timeline} : rules;
            var combat = new CombatEngine(Context(p,e), policy, seed) {
                CaptureInteractions = false, TrackOpponentLoss = pveStats
            };
            var r = combat.Run();
            // Freeze all score fields before continuing. Only the timeline list
            // remains live while queued damage plays out after a training kill.
            result = new Trial(r.Winner == "self" ? 1 : r.Winner == "draw" ? -1 : 0, r.ElapsedMs,
                p.Health, e.Health, p.Shield, r.PlayerCrits, r.ReachedSandstorm ? 1 : 0,
                CombatEngine.Offense(r.PlayerOutput), CombatEngine.Defense(r.PlayerOutput),
                r.Coverage.Unsupported_.Keys.ToArray(), OpeningEnemyHp: combat.OpeningOpponentHealth,
                Timeline: combat.DamageTimeline, Missing: combat.PeakMissingHealth,
                Fraction: combat.PeakMissingFraction);
            if (timeline)
            {
                combat.ContinueTrainingTimeline(previewHp);
                // An unsupported effect after the kill invalidates the
                // extension only. Keep the measured fight score intact.
                if (r.Coverage.Unsupported_.Count != 0)
                    return result with {Timeline=null};
            }
            return result;
        }
        catch (Exception ex)
        {
            if (result != null) return result with {Timeline=null};
            return new Trial(-2,0,0,0,0,0,0,0,0,[],ex.Message);
        }
    }

    // The host sets DOTNET_PROCESSOR_COUNT before this process starts.
    private static readonly int Lanes = Math.Min(12, Environment.ProcessorCount);

    private object Batch(JObject args)
    {
        // Fresh copies only. These opening values describe the selected cards,
        // not temporary buffs acquired during a particular random fight.
        if (args["inspect"] is JArray indices)
            return indices.Values<int>().Distinct().Select(index => {
                var side = player.Build(true, layouts[index]);
                var engine = new CombatEngine(Context(side, enemies[^1].Build(false)), rules, 1);
                engine.FoldAurasForInspection();
                return new {layout=index, unsupported=Array.Empty<string>(),
                    stats=side.BoardCards.Select(c => new {
                        slot=(int)c.LeftSocketId, cd=CombatEngine.EffectiveCooldown(c,rules.FrameMs),
                        damage=c.GetAttributeValue(CA.DamageAmount) ?? 0
                    }).ToArray()};
            }).ToArray();
        int samples = (int)args["samples"], seed = (int)args["seed"];
        bool benchmark = (bool?)args["benchmark"] == true;
        bool timeline = benchmark && (bool?)args["timeline"] == true;
        bool pveStats = !benchmark && (bool?)args["pveStats"] == true;
        long previewHp = timeline && args["previewHp"]?.Type == JTokenType.Integer ? (long)args["previewHp"] : 0;
        var pairs = args["pairs"].ToObject<int[][]>();
        int? targetHp = null;
        if (args["targetHp"] is JToken hp)
        {
            if (!benchmark || hp.Type != JTokenType.Integer || (int)hp is < 1 or > 200000 ||
                pairs.Any(pair => enemies[pair[1]].Monster))
                throw new InvalidDataException("targetHp requires a training target and HP in 1..200000");
            targetHp = (int)hp;
        }
        var all = new Trial[checked(samples * pairs.Length)];
        int lanes = (bool?)args["background"] == true ? Math.Min(2, Lanes) : Lanes;
        Parallel.For(0, all.Length, new ParallelOptions {MaxDegreeOfParallelism = lanes},
            i => {
                var pair = pairs[i / samples];
                all[i] = Fight(pair[0],pair[1],unchecked(seed + (i % samples) * 7919 + (benchmark ? 0 : pair[1] * 1000003)),
                               benchmark, timeline && !enemies[pair[1]].Monster, previewHp, targetHp, pveStats);
            });
        return pairs.Select((pair,i) => {
            var trials = all.AsSpan(i*samples,samples).ToArray();
            var row = new {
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
            if (pveStats)
            {
                long wonMs = 0;
                int peak = 0;
                double fraction = 0;
                foreach (var t in trials)
                {
                    // The recorded duration counts the first frame at t=0 too.
                    if (t.Win == 1) wonMs += t.Ms + rules.FrameMs;
                    else if (t.Win == 0 || t.Win == -1)
                    {
                        peak = Math.Max(peak,t.Missing);
                        fraction = Math.Max(fraction,t.Fraction);
                    }
                }
                var details = JObject.FromObject(row);
                details["pve"] = JObject.FromObject(new { wonMs, peak, fraction });
                return (object)details;
            }
            if (!timeline || enemies[pair[1]].Monster) return (object)row;
            var output = JObject.FromObject(row);
            output["timelines"] = JArray.FromObject(trials.Select(t => t.Timeline));
            return output;
        }).ToArray();
    }

    public static void Listen()
    {
        ThreadPool.GetMinThreads(out var threads, out var io);
        ThreadPool.SetMinThreads(Math.Max(threads, Lanes), io);
        Session current = null;
        // Only immutable definitions are shared. Never reuse a calibrated
        // side, a roll or a score between two reports.
        var catalog = new Dictionary<string,StaticCard>();
        string line;
        while ((line = Console.ReadLine()) != null)
        {
            try {
                var obj = JObject.Parse(line);
                if (obj["templates"] != null) {
                    current = new Session(obj,catalog);
                    if (catalog.Count>512) catalog.Clear();
                    Console.WriteLine(JsonConvert.SerializeObject(new {ready=true, warnings=current.warnings,
                        templateCache=1, cached=catalog.Count, inspect=1}));
                }
                else Console.WriteLine(JsonConvert.SerializeObject(current.Batch(obj)));
            }
            catch (Exception ex) {
                catalog.Clear();
                current = null;
                Console.WriteLine(JsonConvert.SerializeObject(new {error=ex.GetBaseException().Message}));
            }
        }
    }
}
