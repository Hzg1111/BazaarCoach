using BazaarGameShared.Domain.Cards;
using BazaarGameShared.Domain.Cards.Interfaces;
using BazaarGameShared.Domain.Cards.Item;
using BazaarGameShared.Domain.Core;
using BazaarGameShared.Domain.Core.Types;
using BazaarGameShared.Domain.Effect;
using BazaarGameShared.Domain.Entity;
using BazaarGameShared.Domain.Players;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;

namespace BazaarSandbox.Runtime;

// One layer of a card's stats. A read-only template map is shared until the
// first write. Do not derive from Dictionary: a cast could bypass the write
// hooks and leave the cached clocks or aura comparison stale.
public sealed class CardAttributes : IReadOnlyDictionary<ECardAttributeType, int>
{
    private static readonly Dictionary<ECardAttributeType, int> Empty = new();
    private Dictionary<ECardAttributeType, int> _values;
    private bool _shared;
    private readonly CardInstance _card;
    private readonly bool _board;
    internal int Revision { get; private set; }
    // A trial runs synchronously on one worker. This counter invalidates its
    // fast path only; a bump always falls back to an exact layer comparison.
    [ThreadStatic] internal static long ReadGainChanges;

    internal CardAttributes(CardInstance card, bool board = false, Dictionary<ECardAttributeType, int>? source = null)
    {
        _card = card;
        _board = board;
        _values = source ?? Empty;
        _shared = true;
    }

    public int Count => _values.Count;
    public IEnumerable<ECardAttributeType> Keys => _values.Keys;
    public IEnumerable<int> Values => _values.Values;
    public bool ContainsKey(ECardAttributeType key) => _values.ContainsKey(key);
    public bool TryGetValue(ECardAttributeType key, out int value) => _values.TryGetValue(key, out value);
    public int GetValueOrDefault(ECardAttributeType key) => _values.TryGetValue(key, out int value) ? value : 0;
    public Dictionary<ECardAttributeType,int>.Enumerator GetEnumerator() => _values.GetEnumerator();
    IEnumerator<KeyValuePair<ECardAttributeType,int>> IEnumerable<KeyValuePair<ECardAttributeType,int>>.GetEnumerator() => GetEnumerator();
    System.Collections.IEnumerator System.Collections.IEnumerable.GetEnumerator() => GetEnumerator();

    private void EnsureWritable()
    {
        if (!_shared) return;
        _values = _values.Count == 0 ? new() : new(_values);
        _shared = false;
    }

    private void Changed(ECardAttributeType? type)
    {
        Revision++;
        if (_board) _card.MarkStructureChanged();
        else if (ReferenceEquals(this, _card.CombatGains) &&
                 (type is null || _card.InputMask.MightRead((int)type.Value))) ReadGainChanges++;
    }

    private bool TracksSize => ReferenceEquals(this, _card.CombatGains);

    public int this[ECardAttributeType key]
    {
        get => _values[key];
        set
        {
            EnsureWritable();
            ref int stored = ref CollectionsMarshal.GetValueRefOrAddDefault(_values, key, out bool present);
            if (present && stored == value) return;
            _card.Clocks.Add(key, unchecked(value - stored), present ? 0 : 1);
            stored = value;
            if (key == ECardAttributeType.Tiny && TracksSize) CardInstance.TargetGeneration++;
            Changed(key);
        }
    }

    public bool Remove(ECardAttributeType key)
    {
        if (_values.Count == 0) return false;
        EnsureWritable();
        if (!_values.Remove(key, out int before)) return false;
        _card.Clocks.Add(key, unchecked(-before), -1);
        if (key == ECardAttributeType.Tiny && TracksSize) CardInstance.TargetGeneration++;
        Changed(key);
        return true;
    }

    public void Clear()
    {
        if (_values.Count == 0) return;
        if (TracksSize && _values.ContainsKey(ECardAttributeType.Tiny)) CardInstance.TargetGeneration++;
        foreach (var (key, value) in _values) _card.Clocks.Add(key, unchecked(-value), -1);
        if (_shared) _values = Empty;
        else _values.Clear();
        Changed(null);
    }
}

// These six attributes are read at every clock step of every active item.
// Sum updates are exact modulo Int32, the same as summing four layers on read.
// Only CooldownMax distinguishes no value from a present zero. A quest can
// replace a printed attribute, so quest cards use the normal dynamic resolver.
internal struct CardClocks
{
    internal int Cooldown, CooldownLayers, Flat, Percent, Haste, Slow, Freeze;

    internal void Add(ECardAttributeType key, int delta, int layers)
    {
        unchecked
        {
            switch (key)
            {
                case ECardAttributeType.CooldownMax: Cooldown += delta; CooldownLayers += layers; break;
                case ECardAttributeType.FlatCooldownReduction: Flat += delta; break;
                case ECardAttributeType.PercentCooldownReduction: Percent += delta; break;
                case ECardAttributeType.Haste: Haste += delta; break;
                case ECardAttributeType.Slow: Slow += delta; break;
                case ECardAttributeType.Freeze: Freeze += delta; break;
            }
        }
    }
}

/// <summary>
/// One card sitting in a combatant's hand.
///
/// Implementing the shipped ICard interface is the whole point of this class:
/// it lets the game's own targeting, reference-value and conditional code run
/// against our state, so none of that logic has to be reimplemented or guessed.
/// </summary>
public sealed class CardInstance : ICard, ISocketable, IEnchantable
{
    private static int _nextId;
    // InstanceId.New() pulls in Nanoid for a random id; a deterministic
    // counter keeps runs byte-reproducible and drops the dependency.
    private readonly InstanceId _instanceId = new($"sbx_{Interlocked.Increment(ref _nextId)}");

    /// <summary>Tier attributes merged cumulatively, plus the enchantment overlay.</summary>
    public CardAttributes BaseAttributes { get; }
    internal CardClocks Clocks;
    internal FoldMask InputMask;
    private TierResolver.Definition _definition;
    // CombatEngine runs one fight synchronously on one worker. Keep cache
    // invalidation on that worker rather than contending with other fights.
    [ThreadStatic] internal static long TargetGeneration;
    internal int OnBoardRevision { get; private set; }
    internal int StructuralRevision { get; private set; }
    internal void MarkStructureChanged()
    {
        StructuralRevision++;
        MarkBoardChanged();
    }
    internal void MarkBoardChanged()
    {
        OnBoardRevision++;
        TargetGeneration++;
    }

    /// <summary>Per-tick aura contributions, rebuilt from scratch every frame.</summary>
    public CardAttributes AuraAttributes { get; }

    /// <summary>Permanent in-combat gains (e.g. "this gains 10 Damage" on trigger).</summary>
    public CardAttributes CombatGains { get; }

    /// <summary>
    /// Pre-combat tuning, set from the board spec or the editor. Deliberately a
    /// separate layer from BaseAttributes so it composes the way the game's own
    /// derived values do: when one attribute is written as a reference to another
    /// ("deal damage equal to this item's Shield"), nudging the referenced
    /// attribute moves the derived one too, and a nudge on the derived attribute
    /// stacks on top. Set +b on Shield and +a on the damage and the strike lands
    /// for Shield + b + a, which is the arithmetic the game performs.
    /// </summary>
    public CardAttributes Deltas { get; }

    /// <summary>
    /// Any card, not just an item. Skills carry the same Tiers / Abilities /
    /// Auras shape as items and run through the same executor; only the
    /// enchantment overlay is item-only, and that is guarded where it is read.
    /// </summary>
    public TCardBase Template { get; }

    /// <summary>
    /// Tier blocks live on IHasTierData rather than on TCardBase; both items and
    /// skills implement it, so this is the one cast needed to treat them alike.
    /// </summary>
    private IHasTierData Tiered => (IHasTierData)Template;

    /// <summary>Whether the card has a tier above its own (a Diamond, or a card printed only up to
    /// Gold, cannot be upgraded; an upgrade that picks it does nothing).</summary>
    public bool CanUpgrade => Array.IndexOf(UpgradeLadder, Tier) is var at and >= 0
                              && at + 1 < UpgradeLadder.Length && Tiered.Tiers.ContainsKey(UpgradeLadder[at + 1]);

    private static readonly ETier[] UpgradeLadder = { ETier.Bronze, ETier.Silver, ETier.Gold, ETier.Diamond };
    public EEnchantmentType? Enchantment { get; private set; }
    public ETier Tier { get; }

    /// <summary>Milliseconds of cooldown accumulated toward the next use.</summary>
    public int CooldownProgressMs;
    private int _ammo;
    private bool _hasAmmo;
    public int Ammo
    {
        get => _ammo;
        set { if (_ammo != value) { _ammo = value; MarkBoardChanged(); } }
    }
    public int FireCount;
    public bool HasAmmoAttribute
    {
        get => _hasAmmo;
        set { if (_hasAmmo != value) { _hasAmmo = value; MarkBoardChanged(); } }
    }

    public CardInstance(TCardBase template, ETier tier, EEnchantmentType? enchantment,
                        EContainerSocketId socket,
                        EInventorySection section = EInventorySection.Hand)
    {
        Template = template;
        Tier = tier;
        Enchantment = enchantment;
        LeftSocketId = socket;
        Section = section;
        State = ECardState.Alive;
        _definition = TierResolver.GetDefinition(template, tier, enchantment);
        Clocks = _definition.InitialClocks;
        BaseAttributes = new(this, board: true, source: _definition.Attributes);
        Deltas = new(this, board: true);
        CombatGains = new(this);
        AuraAttributes = new(this);
        BaseTags = new HashSet<ECardTag>(_definition.Tags);
        BaseHiddenTags = new HashSet<EHiddenTag>(_definition.HiddenTags);
        Tags = new HashSet<ECardTag>(BaseTags);
        HiddenTags = new HashSet<EHiddenTag>(BaseHiddenTags);

        _hasAmmo = BaseAttributes.TryGetValue(ECardAttributeType.AmmoMax, out _ammo);

        if (template is TCardItem { Quests: { Count: > 0 } quests })
        {
            QuestEntries = quests.SelectMany(group => group.Entries).ToList();
            _questCounters = QuestEntries.Select(entry => entry.AttributeType).ToHashSet();
        }
    }

    /// <summary>
    /// The card's quests (36 items: Waystones, Treasure Map, Eternal Torch...). Each entry counts
    /// on its own attribute (Quest_1, Quest_2...) when its trigger fires, and once the count
    /// reaches its target the reward is part of the card: abilities and auras (below), and
    /// attributes, which take the place of the card's own (Darkstone Engine's EnchantTargets goes
    /// from 1 to 2, not 3).
    /// </summary>
    public IReadOnlyList<BazaarGameShared.Domain.Cards.Quests.TQuestEntry> QuestEntries { get; }
        = Array.Empty<BazaarGameShared.Domain.Cards.Quests.TQuestEntry>();

    private readonly HashSet<ECardAttributeType>? _questCounters;

    public bool IsQuestCounter(ECardAttributeType type) => _questCounters?.Contains(type) == true;

    /// <summary>What a completed quest sets this attribute to, if one does.</summary>
    private int? QuestRewardValue(ECardAttributeType type)
    {
        if (_questCounters is null || _questCounters.Contains(type) || _overrides.ContainsKey(type)) return null;
        int? found = null;
        foreach (var entry in QuestEntries)
        {
            if (entry.Reward is not { } reward) continue;
            int? value = null;
            if (reward.Tiers is { } tiers && tiers.TryGetValue(Tier == ETier.Legendary ? ETier.Diamond : Tier, out var tier)
                && tier?.Attributes is { } tierAttributes && tierAttributes.TryGetValue(type, out var v))
                value = v;
            else if (reward.Attributes is { } attributes && attributes.TryGetValue(type, out var w))
                value = w;
            if (value is not null && entry.IsComplete(this)) found = value;
        }
        return found;
    }

    /// <summary>
    /// Replaces a resolved base attribute, for the board spec's {Attr=Value}
    /// override. Ammo is derived from AmmoMax at construction, so it is re-synced
    /// here; everything else is read through GetAttributeValue and needs nothing.
    /// </summary>
    public void Override(ECardAttributeType type, int value)
    {
        BaseAttributes[type] = value;
        if (!_overrides.ContainsKey(type)) MarkStructureChanged();
        _overrides[type] = value;
        Deltas.Remove(type);
        ResyncAmmo();
    }

    /// <summary>
    /// Board-spec overrides, kept separately from the resolved attributes only so
    /// that re-resolving (which a mid-combat enchant does) does not quietly throw
    /// away what the caller asked for.
    /// </summary>
    private readonly Dictionary<ECardAttributeType, int> _overrides = new();

    internal Dictionary<ECardAttributeType, int> Overrides => _overrides;

    /// <summary>
    /// Changes the card's enchantment during a fight.
    ///
    /// An enchantment is not a modifier sitting on top: it contributes attributes,
    /// tags, abilities and auras that the tier resolver folds in, so changing it
    /// means resolving the card again. Abilities and auras are read live from
    /// Enchantment, so only the resolved state has to be rebuilt here.
    /// </summary>
    /// <summary>
    /// The shipped "has an enchantment" conditional reads the card through IEnchantable;
    /// without it every card counted as neither enchanted nor plain. Neon Sign enchants the
    /// plain items at the start of a fight and shields for each enchanted one, and did
    /// neither (reference: 990 shield in 25 s, the sandbox 0).
    /// </summary>
    EEnchantmentType? IEnchantable.Enchantment
    {
        get => Enchantment;
        set => Reenchant(value);
    }

    public System.Collections.ObjectModel.ReadOnlyDictionary<EEnchantmentType, BazaarGameShared.Domain.Cards.Enchantments.TEnchantment> GetEnchantments()
        => new(Template is TCardItem { Enchantments: { } map }
            ? new Dictionary<EEnchantmentType, BazaarGameShared.Domain.Cards.Enchantments.TEnchantment>(map)
            : new Dictionary<EEnchantmentType, BazaarGameShared.Domain.Cards.Enchantments.TEnchantment>());

    // Kept separate so that granting and then removing an enchantment with
    // the same tag cannot erase an independently acquired permanent tag.
    private HashSet<ECardTag>? _grantedTags;
    internal void GrantBaseTag(ECardTag tag)
    {
        if (BaseTags.Add(tag)) (_grantedTags ??= new()).Add(tag);
    }

    public void Reenchant(EEnchantmentType? enchantment)
    {
        if (Enchantment == enchantment) return;
        Enchantment = enchantment;
        MarkStructureChanged();
        _definition = TierResolver.GetDefinition(Template, Tier, enchantment);

        BaseAttributes.Clear();
        foreach (var (key, value) in _definition.Attributes)
            BaseAttributes[key] = value;
        foreach (var (key, value) in _overrides) BaseAttributes[key] = value;

        BaseTags.Clear();
        foreach (var tag in _definition.Tags) BaseTags.Add(tag);
        if (_grantedTags is not null) BaseTags.UnionWith(_grantedTags);
        BaseHiddenTags.Clear();
        foreach (var tag in _definition.HiddenTags) BaseHiddenTags.Add(tag);
        ResetTagsToBase();
        // Enchanting changes the definition, not the rounds left in the item.
        // A live Sparkler enchanted by Bedazzler after its second activation
        // stayed at 0/2. Reload and opening refill have their own actions.
        ResyncAmmo(preserveRemaining: true);
    }

    /// <summary>Adds to whatever the card already has, rather than replacing it.</summary>
    public void Nudge(ECardAttributeType type, int delta)
    {
        if (delta == 0) return;
        Deltas[type] = Deltas.GetValueOrDefault(type) + delta;
        ResyncAmmo();
    }

    /// <summary>Board setup seeds Ammo from capacity. Keep the live count across enchant changes.</summary>
    private void ResyncAmmo(bool preserveRemaining = false)
    {
        bool hadAmmo = HasAmmoAttribute;
        HasAmmoAttribute = BaseAttributes.ContainsKey(ECardAttributeType.AmmoMax)
                           || Deltas.ContainsKey(ECardAttributeType.AmmoMax);
        if (preserveRemaining && hadAmmo && HasAmmoAttribute) return;
        Ammo = HasAmmoAttribute ? GetAttributeValue(ECardAttributeType.AmmoMax) ?? 0 : 0;
    }

    /// <summary>
    /// Whether an aura can write the attribute on this card. The server keeps some attributes on every card
    /// (crit, reductions, Heated, Multicast...) and the rest, the amounts, target counts and Custom_N, only
    /// where the card's own data, enchantment or completed quest has them. S20 pool, 73k cards on boards:
    /// an amount the card does not define is nonzero on 20 of 125k, a Custom_N or a target count on none, and
    /// all 409 boards' auras onto an undefined Custom_N of their own card show 0 (Neon Sign's, Puffer Jacket's
    /// text helpers), as does Violin Bow's +1 second of Haste on items that do not Haste.
    /// </summary>
    public bool Holds(ECardAttributeType type)
        => !OnlyWhereDefined.Contains(type) || BaseAttributes.ContainsKey(type) || Deltas.ContainsKey(type) || QuestRewardValue(type) is not null;

    private static readonly HashSet<ECardAttributeType> OnlyWhereDefined = Enum.GetValues<ECardAttributeType>()
        .Where(t => t.ToString() is var name && (name.EndsWith("Targets", StringComparison.Ordinal) || name.StartsWith("Custom_", StringComparison.Ordinal)
                                                 || name.EndsWith("Amount", StringComparison.Ordinal) || name == "AmmoMax")).ToHashSet();

    /// <summary>Every attribute this card carries, tuning included.</summary>
    public IEnumerable<ECardAttributeType> KnownAttributes
        => BaseAttributes.Keys.Concat(Deltas.Keys).Distinct();

    /// <summary>Template, enchantment and persistent tags, before any aura.</summary>
    public HashSet<ECardTag> BaseTags { get; }
    public HashSet<EHiddenTag> BaseHiddenTags { get; }

    /// <summary>
    /// Tag auras are transient like attribute auras, so the live sets are reset
    /// to the base sets at the start of every aura rebuild. Targeting filters on
    /// tags, so a stale entry here silently changes who gets hit.
    /// </summary>
    /// <summary>
    /// Tags granted by an action rather than an aura. Auras are recomputed from
    /// scratch every frame, so the reset below wipes the live sets; a tag an
    /// effect handed out is permanent and has to be re-applied afterwards.
    /// </summary>
    public HashSet<ECardTag> CombatTags { get; } = new();
    public HashSet<EHiddenTag> CombatHiddenTags { get; } = new();

    public void ResetTagsToBase()
    {
        if (_questCounters is null && CombatTags.Count == 0 && CombatHiddenTags.Count == 0)
        {
            if (ResetSet(Tags, BaseTags) | ResetSet(HiddenTags, BaseHiddenTags)) MarkBoardChanged();
            return;
        }
        // Reapply quest and action tags in order. Read completion at the
        // original point in the reset rather than freezing it at construction.
        Span<ECardTag> previous = Tags.Count <= 128 ? stackalloc ECardTag[Tags.Count] : new ECardTag[Tags.Count];
        Span<EHiddenTag> hidden = HiddenTags.Count <= 128 ? stackalloc EHiddenTag[HiddenTags.Count] : new EHiddenTag[HiddenTags.Count];
        int i = 0;
        foreach (var tag in Tags) previous[i++] = tag;
        i = 0;
        foreach (var tag in HiddenTags) hidden[i++] = tag;
        Tags.Clear();
        foreach (var tag in BaseTags) Tags.Add(tag);
        foreach (var reward in CompletedQuestRewards())
            foreach (var tag in reward.Tags) Tags.Add(tag);
        foreach (var tag in CombatTags) Tags.Add(tag);
        HiddenTags.Clear();
        foreach (var tag in BaseHiddenTags) HiddenTags.Add(tag);
        foreach (var reward in CompletedQuestRewards())
            foreach (var tag in reward.HiddenTags) HiddenTags.Add(tag);
        foreach (var tag in CombatHiddenTags) HiddenTags.Add(tag);
        if (!Matches(Tags, previous) || !Matches(HiddenTags, hidden)) MarkBoardChanged();
    }

    private static bool ResetSet<T>(HashSet<T> actual, HashSet<T> basis) where T : struct
    {
        if (actual.Count == basis.Count)
        {
            if (actual.Count == 0) return false;
            var present = actual.GetEnumerator();
            var wanted = basis.GetEnumerator();
            while (present.MoveNext() && wanted.MoveNext())
                if (!EqualityComparer<T>.Default.Equals(present.Current, wanted.Current)) goto Reset;
            return false;
        }
        Reset:
        actual.Clear();
        foreach (var tag in basis) actual.Add(tag);
        return true;
    }

    private static bool Matches<T>(HashSet<T> actual, ReadOnlySpan<T> previous) where T : struct
    {
        if (actual.Count != previous.Length) return false;
        int i = 0;
        foreach (var tag in actual)
            if (!EqualityComparer<T>.Default.Equals(tag, previous[i++])) return false;
        return true;
    }

    // ---- ICard ----
    public Guid TemplateId => Template.Id;
    public HashSet<EHero> Heroes => Template.Heroes;
    public HashSet<EHiddenTag> HiddenTags { get; }
    public string Name => Template.InternalName;
    /// <summary>One size less while Tiny (Season 20: Sizeinator, Tiny packages...): the board takes a
    /// Tiny Medium card on one socket and a Tiny Large one on two (S20 pool: 1084 and 517 such cards,
    /// no other), and the shipped code reads a card's size only here (RightSocketId, the size
    /// conditions). Prices stay the printed size's (a Tiny Gold Large still sells for 12).</summary>
    public ECardSize Size => IsTiny && Template.Size > ECardSize.Small ? Template.Size - 1 : Template.Size;

    public bool IsTiny => BaseAttributes.GetValueOrDefault(ECardAttributeType.Tiny) + Deltas.GetValueOrDefault(ECardAttributeType.Tiny)
                          + CombatGains.GetValueOrDefault(ECardAttributeType.Tiny) > 0;
    public HashSet<ECardTag> Tags { get; }
    public ECardType Type => Template.Type;
    private IPlayer? _owner;
    private EContainerSocketId? _leftSocketId;
    private EInventorySection? _section;
    private ECardState _state;
    public IPlayer? Owner
    {
        get => _owner;
        set { if (!ReferenceEquals(_owner, value)) { _owner = value; MarkStructureChanged(); } }
    }
    public EContainerSocketId? LeftSocketId
    {
        get => _leftSocketId;
        set { if (_leftSocketId != value) { _leftSocketId = value; MarkStructureChanged(); } }
    }
    public EInventorySection? Section
    {
        get => _section;
        set { if (_section != value) { _section = value; MarkStructureChanged(); } }
    }
    public ECardState State
    {
        get => _state;
        set { if (_state != value) { _state = value; MarkBoardChanged(); } }
    }

    public InstanceId GetInstanceId() => _instanceId;
    public ITCard GetTemplate() => Template;
    public EContainerSocketId? GetSocketId() => LeftSocketId;

    public ETier GetNextTier() => Tier == ETier.Legendary ? ETier.Legendary : Tier + 1;

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    public int? GetAttributeValue(ECardAttributeType type)
    {
        // Aura dependency tracing must observe both the cooldown and the
        // reductions it reads. Quests can replace the printed value outright.
        if (_questCounters is null && FoldReads.Current is null)
        {
            switch (type)
            {
                case ECardAttributeType.Haste: return Clocks.Haste;
                case ECardAttributeType.Slow: return Clocks.Slow;
                case ECardAttributeType.Freeze: return Clocks.Freeze;
                case ECardAttributeType.FlatCooldownReduction: return Clocks.Flat;
                case ECardAttributeType.PercentCooldownReduction: return Clocks.Percent;
                case ECardAttributeType.CooldownMax:
                    if (Clocks.CooldownLayers == 0) return null;
                    return Clocks.Cooldown > 0 ? ReducedCooldown(Clocks.Cooldown, Clocks.Flat, Clocks.Percent)
                                               : Clocks.Cooldown;
            }
        }
        return ResolveAttribute(type);
    }

    private int? ResolveAttribute(ECardAttributeType type)
    {
        // Ammo is live state rather than a static attribute.
        if (type == ECardAttributeType.Ammo)
        {
            FoldReads.Current?.Read(this, type);
            return HasAmmoAttribute ? Ammo : null;
        }

        // The game's CooldownMax is the cooldown the card runs on: its updates move
        // CooldownMax in the same frame as FlatCooldownReduction (Multitool 4000 ->
        // 3000 as the reduction goes 1000 -> 2000), and every condition and reference
        // reads that value. Hands of Time only picks a Tool whose CooldownMax is above
        // 1000, so live it never touches a 1-second Atomic Clock and stops taking
        // Multitool down at 1000; read printed, it ran Multitool to the 50ms floor.
        if (type == ECardAttributeType.CooldownMax)
        {
            var cooldown = PrintedCooldown;
            return cooldown is > 0 and var printed ? ReduceCooldown(printed) : cooldown;
        }
        if (type == ECardAttributeType.TempoCost)
        {
            var tempo = PrintedTempoCost;
            return tempo is > 0 and var cost
                ? ReducedTempoCost(cost, Layered(ECardAttributeType.FlatTempoCostReduction) ?? 0,
                                   Layered(ECardAttributeType.PercentTempoCostReduction) ?? 0)
                : tempo;
        }
        return Layered(type);
    }

    /// <summary>TempoCost before its reductions: the printed cost plus gains and auras (RunsTempo asks whether the card has one).</summary>
    public int? PrintedTempoCost => Layered(ECardAttributeType.TempoCost);

    /// <summary>
    /// The Tempo a card's ability costs with its FlatTempoCostReduction and PercentTempoCostReduction, flat first, then
    /// percent, as the cooldown's (ReducedCooldown) and the tempo clock's. Live the card's TempoCost is the reduced one
    /// (S20 pool, all 24 copies with a reduction): Disco Drone 8 at 50% is 4, Death Metal Drum Kit 4 at 50% is 2, Dragon's
    /// Breath Mints 5 less 3 is 2, Smokey 9 less 5 is 4, Shredder 3 less 2 is 1, Hover Pad 3 less 2 is 1. Read printed,
    /// a reduction was never paid less (and pool-gains wrote it as a negative TempoCost gain).
    /// </summary>
    public static int ReducedTempoCost(int printed, int flat, int percent)
    {
        var cost = printed - flat;
        if (percent != 0) cost = (int)(cost * (double)((100 - Math.Min(100, percent)) / 100f));
        return Math.Max(0, cost);
    }

    /// <summary>
    /// CooldownMax before flat and percent reduction: the printed value plus any
    /// override or nudge. The engine runs cards off this, not the game's reduced value.
    /// </summary>
    public int? PrintedCooldown => _questCounters is null && FoldReads.Current is null
        ? Clocks.CooldownLayers > 0 ? Clocks.Cooldown : null
        : Layered(ECardAttributeType.CooldownMax);

    /// <summary>
    /// Reduction never takes a cooldown under a second. No card prints less, the live
    /// frames never show a CooldownMax under 1000 (five frames sit at exactly 1000), and
    /// reference worker holds stacked reductions there: Magic Carpet and Bandana (-1 s
    /// per crit) and Bagpipes and Spiked Wraps (-50% per Enrage) settle at about one use
    /// a second, where the sandbox ran them every frame (Magic Carpet 376 uses in 25 s
    /// against 20). Haste stops at the same once-a-second pace (CombatRules.MinHastedCycleMs).
    /// </summary>
    public const int MinCooldownMs = 1_000;

    /// <summary>
    /// Flat reduction (milliseconds) comes off before percent (0-100), the order the
    /// tempo-gain reduction is worded in the same data. Both can be NEGATIVE: Atomic
    /// Clock subtracts from FlatCooldownReduction to make an enemy item slower.
    /// </summary>
    private int ReduceCooldown(int printed)
        => ReducedCooldown(printed, GetAttributeValue(ECardAttributeType.FlatCooldownReduction) ?? 0,
                           GetAttributeValue(ECardAttributeType.PercentCooldownReduction) ?? 0);

    /// <summary>The cooldown a printed CooldownMax (above 0) runs on with these reductions: the one
    /// formula, also for the RL observation's cooldown gain (EnvServer.Encoder).</summary>
    public static int ReducedCooldown(int printed, int flat, int percent)
    {
        var cooldown = printed - flat;
        // The factor is a single-precision (100 - percent) / 100 and the product is cut: 18,153 of the S20 pool's
        // 18,166 percent-reduced cooldowns come out so (10% of 3000 off leaves 2699, 9% of 2000 leaves 1820, 16% of
        // 5000 leaves 4199; 1 - percent / 100 misses the last two by one).
        if (percent != 0) cooldown = (int)(cooldown * (double)((100 - Math.Min(100, percent)) / 100f));
        return Math.Max(Math.Min(printed, MinCooldownMs), cooldown);
    }

    private int? Layered(ECardAttributeType type)
    {
        FoldReads.Current?.Read(this, type);
        var hasAny = false;
        var total = 0;
        if (QuestRewardValue(type) is { } reward) { total += reward; hasAny = true; }
        else if (BaseAttributes.TryGetValue(type, out var b)) { total += b; hasAny = true; }
        if (Deltas.TryGetValue(type, out var d)) { total += d; hasAny = true; }
        if (CombatGains.TryGetValue(type, out var g)) { total += g; hasAny = true; }
        if (AuraAttributes.TryGetValue(type, out var a)) { total += a; hasAny = true; }
        // Every item the server sends has its one shot, printed or not (S20 pool: 73,454 of 73,454 board items), and
        // what is added comes on top: Tomb of the Ancients (no Multicast printed, +1 per Relic) shows 2 with one Relic.
        if (hasAny && type == ECardAttributeType.Multicast && ImpliedShot(type)) total += 1;
        // Runtime counters and statuses are zero-initialized by CombatSim even
        // when the opening snapshot omits their zero value. Treating them as
        // absent breaks conditions such as Flying == 0 (Thrusters) and
        // Custom_3 == 0 (first-use skills). AmmoMax stays presence-sensitive.
        return hasAny ? total : HasImplicitZero(type) ? 0 : null;
    }

    private bool ImpliedShot(ECardAttributeType type)
        => Template is TCardItem && !BaseAttributes.ContainsKey(type) && QuestRewardValue(type) is null;

    /// <summary>
    /// Besides the statuses and first-use counters, every card the live server sends carries
    /// these at 0 (crit, lifesteal, the reductions, Heated, Chilled...). Fire Fly Trap heats
    /// itself only while "Heated == 0", so with Heated absent it never heated anything and
    /// never burned (reference: 152 burn in 25 s against 0). A live board did not help: its 0
    /// equals the derived value read as 0, so real-fight never wrote it either.
    /// </summary>
    private static bool HasImplicitZero(ECardAttributeType type) => type is
        ECardAttributeType.DestroyImmunity or ECardAttributeType.Lifesteal or
        ECardAttributeType.CritChance or ECardAttributeType.DamageCrit or
        ECardAttributeType.HealCrit or ECardAttributeType.ShieldCrit or
        ECardAttributeType.BurnCrit or ECardAttributeType.PoisonCrit or
        ECardAttributeType.FlatCooldownReduction or ECardAttributeType.PercentCooldownReduction or
        ECardAttributeType.PercentChargeReduction or ECardAttributeType.PercentHasteReduction or
        ECardAttributeType.PercentSlowReduction or ECardAttributeType.PercentFreezeReduction or
        ECardAttributeType.Heated or ECardAttributeType.Chilled or ECardAttributeType.CooldownDisabled or
        ECardAttributeType.Tiny or  // Sizeinator and the packages ask "Tiny == 0" of plain cards
        ECardAttributeType.Haste or ECardAttributeType.Slow or
        ECardAttributeType.Freeze or ECardAttributeType.Flying or
        ECardAttributeType.Custom_0 or ECardAttributeType.Custom_1 or
        ECardAttributeType.Custom_2 or ECardAttributeType.Custom_3 or
        ECardAttributeType.Custom_4 or ECardAttributeType.Custom_5 or
        ECardAttributeType.Custom_6 or ECardAttributeType.Custom_7 or
        ECardAttributeType.Custom_8;

    /// <summary>Value before aura contributions; used by *Unscaled reference values.</summary>
    public int? GetUnscaledAttributeValue(ECardAttributeType type)
    {
        FoldReads.Current?.Read(this, type);
        if (type == ECardAttributeType.Ammo) return HasAmmoAttribute ? Ammo : null;
        var hasAny = false;
        var total = 0;
        if (BaseAttributes.TryGetValue(type, out var b)) { total += b; hasAny = true; }
        if (Deltas.TryGetValue(type, out var d)) { total += d; hasAny = true; }
        if (CombatGains.TryGetValue(type, out var g)) { total += g; hasAny = true; }
        return hasAny ? total : null;
    }

    public bool TryGetAttributeValue(ECardAttributeType type, out int? value)
    {
        value = GetAttributeValue(type);
        return value.HasValue;
    }

    // Definitions include the exact ordered tier and enchantment entries.
    // Quest overlays stay live, since a trigger can complete a quest mid-fight.
    public IEnumerable<TCardAbility> GetActiveAbilities()
        => _questCounters is null ? _definition.Abilities : QuestAbilities();

    private IEnumerable<TCardAbility> QuestAbilities()
    {
        if (!Tiered.Tiers.TryGetValue(Tier, out var tierData)) yield break;
        foreach (var id in tierData.AbilityIds)
            if (Template.Abilities.TryGetValue(id, out var ability))
                yield return ability;

        if (Enchantment is { } e && Template is TCardItem { Enchantments: { } map }
            && map.TryGetValue(e, out var enchant) && enchant.Abilities is { } extra)
            foreach (var ability in extra.Values) yield return ability;

        // Completed quest rewards are runtime definition overlays. Their
        // numeric attributes are already present in an opening snapshot, but
        // their q* ability definitions are not serialized on the card instance.
        // Eternal Torch Quest_1 is the replay proof: Quest_1=6 unlocks q1,
        // which must react to Burn in frame 46.
        foreach (var reward in CompletedQuestRewards())
            foreach (var ability in reward.Abilities.Values) yield return ability;
    }

    public IEnumerable<TCardAura> GetActiveAuras()
        => _questCounters is null ? _definition.Auras : QuestAuras();

    private IEnumerable<TCardAura> QuestAuras()
    {
        if (!Tiered.Tiers.TryGetValue(Tier, out var tierData)) yield break;
        foreach (var id in tierData.AuraIds)
            if (Template.Auras.TryGetValue(id, out var aura))
                yield return aura;

        if (Enchantment is { } e && Template is TCardItem { Enchantments: { } map }
            && map.TryGetValue(e, out var enchant) && enchant.Auras is { } extra)
            foreach (var aura in extra.Values) yield return aura;

        foreach (var reward in CompletedQuestRewards())
            foreach (var aura in reward.Auras.Values) yield return aura;
    }

    private IEnumerable<BazaarGameShared.Domain.Cards.Quests.TQuestReward>
        CompletedQuestRewards()
    {
        if (Template is not TCardItem { Quests: { } quests }) yield break;
        foreach (var group in quests)
            foreach (var entry in group.Entries)
                if (entry.IsComplete(this))
                    yield return entry.Reward;
    }

    /// <summary>A card with no cooldown never fires on its own; it is passive.</summary>
    public bool IsPassive => _questCounters is null && FoldReads.Current is null
        ? Clocks.Cooldown <= 0
        : (PrintedCooldown ?? 0) <= 0;

    public override string ToString() => $"{Name}[{Tier}]";
}

// Every fight owns its cards and heroes, including their read masks. The
// masks are scoped to one pass and never shared through template definitions.
// Preserve first-read order in FoldReads and keep an explicit overflow path
// for game updates that introduce enum values outside the two masks.
internal struct FoldMask
{
    private FoldReads? _owner;
    private int _pass;
    private ulong _low, _high;

    // Cards never change owner between aura reads in a score-only trial.
    // A stale pass can leave extra bits, which only force a full comparison.
    // Large or negative enum IDs use the conservative path.
    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    internal readonly bool MightRead(int index) =>
        (uint)index >= 128 || (((index < 64 ? _low : _high) >> (index & 63)) & 1UL) != 0;

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    internal bool Add(FoldReads owner, int pass, int index)
    {
        if (_pass != pass || !ReferenceEquals(_owner, owner))
        {
            _owner = owner;
            _pass = pass;
            _low = _high = 0;
        }
        ref ulong word = ref (index < 64 ? ref _low : ref _high);
        ulong bit = 1UL << (index & 63);
        if ((word & bit) != 0) return false;
        word |= bit;
        return true;
    }
}

/// <summary>
/// The card and hero attributes an aura fold read, in first-read order (CombatEngine.RebuildAuras
/// compares just these between folds). Set for the length of a fold on the folding thread only.
/// </summary>
internal sealed class FoldReads
{
    [ThreadStatic] internal static FoldReads? Current;

    private int _pass;
    private HashSet<(CardInstance, ECardAttributeType)>? _otherCards;
    private HashSet<(Combatant, EPlayerAttributeType)>? _otherHeroes;
    internal readonly List<(CardInstance Card, ECardAttributeType Type)> Cards = new();
    internal ECardAttributeType? PositiveClock;
    internal readonly List<(CardInstance Card, ECardAttributeType Type, bool On)> ClockTests = new();
    internal readonly List<(Combatant Side, EPlayerAttributeType Type)> Heroes = new();

    internal void Clear()
    {
        _pass++;
        _otherCards?.Clear();
        _otherHeroes?.Clear();
        Cards.Clear();
        ClockTests.Clear();
        Heroes.Clear();
    }

    internal void Read(CardInstance card, ECardAttributeType type)
    {
        // This selector tests the sign of a pure combat countdown. A raw
        // read elsewhere still enters Cards and imposes the original rule.
        if (PositiveClock == type && card.QuestEntries.Count == 0 &&
            !card.BaseAttributes.ContainsKey(type) && !card.Deltas.ContainsKey(type) &&
            !card.AuraAttributes.ContainsKey(type) && !card.Overrides.ContainsKey(type))
        {
            ClockTests.Add((card,type,card.CombatGains.GetValueOrDefault(type)>0));
            return;
        }
        if ((uint)type < 128 ? card.InputMask.Add(this, _pass, (int)type)
                             : (_otherCards ??= new()).Add((card, type))) Cards.Add((card, type));
    }

    internal void Read(Combatant side, EPlayerAttributeType type)
    {
        if ((uint)type < 128 ? side.InputMask.Add(this, _pass, (int)type)
                             : (_otherHeroes ??= new()).Add((side, type))) Heroes.Add((side, type));
    }
}
