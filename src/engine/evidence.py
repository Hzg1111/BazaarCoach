"""Compare only independently confirmed F9 finalists before HUD compression."""


def members(board):
    return frozenset(k for k, _ in board)


def control_links(contacts, controls):
    """The only active recipient of a roll also supplies disruption."""
    reactive = {k for name, ids in controls.items() if name != "复活"
                for k in ids if k is not None}
    return {src: ids[0] for src, ids in contacts.items()
            if len(ids) == 1 and ids[0] in reactive}


def evaluate(measured, boards, speed, tradeoff, rules, controls):
    """Use the existing target rules without changing the search or shortlist."""
    receivers = {}
    if rules and rules.single:
        receivers = {i: v for i in measured
                     if (v := control_links(rules.targeted(boards[i]), controls))}
    return screen(measured, boards, speed, tradeoff, receivers)


def screen(measured, boards, speed, tradeoff, receivers):
    """Keep a viable peer when the mean conceals a concrete loss.

    Apply after the original held-out test and before compressing the HUD
    choices. A blocked board cannot be re-selected via 'best' or cached HP
    re-projection. No weaker or statistically unconfirmed move gets promoted.
    """
    if not tradeoff or 0 not in measured:
        return []
    base = members(boards[0])
    stable = [i for i,m in measured.items() if m["stable"]]
    if len(stable)<2:
        return []
    roster = {i:members(boards[i]) for i in stable}
    lost = {i:tradeoff(i) for i in stable}
    preserve = [i for i in stable if not lost[i]]
    decisions = []
    # A complete loss of control must be compensated by better survival
    # against at least one reference, even if the references are not perfect.
    for i in stable:
        if not lost[i]:
            continue
        for j in preserve:
            if (roster[i]==base) != (roster[j]==base):
                continue
            if measured[j]["kills"] >= measured[i]["kills"] and all(
                    b >= a for a,b in zip(measured[i]["per_enemy"],measured[j]["per_enemy"])):
                decisions.append((i,j,"control"))
                break
    # Same loadout, different haste recipient. Do not sacrifice a faster
    # primary kill and control activation for a better mean at higher HP.
    baseline = measured[0]["per_enemy"]
    for i in preserve:
        here = speed[i].get("killMs")
        if here is None:
            continue
        for j in preserve:
            if i==j or roster[i]!=roster[j] or not receivers.get(j):
                continue
            if not any(receivers.get(i,{}).get(src)!=k for src,k in receivers[j].items()):
                continue
            there = speed[j].get("killMs")
            if there is None or here-there <= max(200, .02*there):
                continue
            if measured[j]["kills"] < measured[i]["kills"] or not all(
                    b >= a for a,b in zip(baseline,measured[j]["per_enemy"])):
                continue
            decisions.append((i,j,"tempo"))
            break
    return decisions
