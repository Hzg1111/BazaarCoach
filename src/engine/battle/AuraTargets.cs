using BazaarGameShared.Domain.Cards;
using BazaarGameShared.Domain.Core.Types;
using BazaarGameShared.Domain.Prerequisites.Conditionals;
using BazaarGameShared.Domain.Targeting;
using BazaarGameShared.Domain.Values;
using BazaarGameShared.Domain.Values.ReferenceValues;
using BazaarSandbox.Runtime;

namespace BazaarSandbox.Engine;

public sealed partial class CombatEngine
{
    // Target selection is still performed by the client's own rules. Retain its
    // ordered list only for well-understood, structural queries in this fight.
    // A conditional which can depend on a buff, HP, RNG or an event never hits.
    private readonly Dictionary<TTargetCardBase, (CardInstance owner, long epoch, List<ICard> targets)>
        _selections = new(ReferenceEqualityComparer.Instance);

    private static bool OnlyTags(object? test)
    {
        if (test is null or TCardConditionalTag or TCardConditionalHiddenTag
            or TCardConditionalId or TCardConditionalHasEnchantment) return true;
        if (test is TCardConditionalAnd {Conditions: {} terms})
        {
            foreach (var child in terms) if (!OnlyTags(child)) return false;
            return true;
        }
        return false;
    }
    private static bool IsStructural(TTargetCardBase query) => query switch
    {
        TTargetCardSection section when section.TargetSection != ETargetCardSectionTargetSection.SelectionSet
            => OnlyTags(section.Conditions),
        TTargetCardXMost edge => OnlyTags(edge.Conditions),
        TTargetCardPositional {Origin:ETargetCardPositionalOriginType.Self} pos => OnlyTags(pos.Conditions),
        TTargetCardOccupying tile => OnlyTags(tile.Conditions),
        TTargetCardSelf self => OnlyTags(self.Conditions),
        _ => false
    };
    private List<ICard> AuraTargets(TTargetCardBase query, CardInstance host)
    {
        if (!_inFight || !_rules.SummaryOnly || _rules.RunPhase)
            return query.GetTargets(Targeting(host));
        long revision = CardInstance.TargetGeneration;
        if (_selections.TryGetValue(query, out var hit) &&
            ReferenceEquals(host,hit.owner) && revision==hit.epoch) return hit.targets;
        var draws = _run.RandomDraws;
        var result = query.GetTargets(Targeting(host));
        if (result != null && draws==_run.RandomDraws && revision==CardInstance.TargetGeneration &&
            IsStructural(query)) _selections[query] = (host,revision,result);
        return result!;
    }

    // These forms read exactly one property. Use normal live attribute access
    // (including FoldReads), not a memoized value. Defer modifiers to the client.
    private float ReadValue(ITValue value, CardInstance host)
    {
        if (value is TFixedValue fixedValue) return fixedValue.Value;
        if (_inFight && _rules.SummaryOnly && !_rules.RunPhase && host.State==ECardState.Alive)
        {
            if (value is TReferenceValueCardAttribute {Target:TTargetCardSelf {Conditions:null}} self)
            {
                float raw = host.GetAttributeValue(self.AttributeType) ?? self.DefaultValue;
                return self.Modifier?.GetModifiedValue(raw,Values(host)) ?? raw;
            }
            if (value is TReferenceValueCardCount {Target:{} query} count && IsStructural(query))
            {
                int n = AuraTargets(query,host).Count;
                if (n > 0) return count.Modifier?.GetModifiedValue(n,Values(host)) ?? n;
            }
            if (value is TReferenceValueCardCount {Target:TTargetCardSection {
                TargetSection:ETargetCardSectionTargetSection.AllHands,
                Conditions:TCardConditionalAttribute {
                    Attribute:ECardAttributeType.Freeze or ECardAttributeType.Slow,
                    ComparisonOperator:EComparisonOperator.GreaterThan,ComparisonValue:TFixedValue {Value:0}
                } gate }} counted && FoldReads.Current is {} reads &&
                (counted.Modifier == null || counted.Modifier.Value is TFixedValue ||
                 counted.Modifier.Value is TReferenceValueCardAttribute {
                    Target:TTargetCardSelf {Conditions:null}, Modifier:null
                 } mod && mod.AttributeType != gate.Attribute))
            {
                // The client counts affected cards, never the milliseconds remaining.
                // Keep using its selector. Narrow tracking only for this exact query.
                var prior=reads.PositiveClock;
                reads.PositiveClock=gate.Attribute;
                try { return value.GetValue(Values(host)); }
                finally { reads.PositiveClock=prior; }
            }
            if (value is TReferenceValuePlayerAttribute {
                    Target:TTargetPlayerRelative {TargetMode:ETargetPlayerRelativeTargetMode.Self, Conditions:null}
                } player && host.Owner is Combatant owner)
            {
                float raw = owner.GetAttributeValue(player.AttributeType) ?? player.DefaultValue;
                return player.Modifier?.GetModifiedValue(raw,Values(host)) ?? raw;
            }
        }
        return value.GetValue(Values(host));
    }
}
