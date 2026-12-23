"""Standard 2–1–2 lanes, always reported from the allied perspective."""
from itertools import combinations, product

from draft.results import Signal

LANES = (
    ("safe", ("carry", "hard_support"), ("offlane", "soft_support")),
    ("mid", ("mid",), ("mid",)),
    ("off", ("offlane", "soft_support"), ("carry", "hard_support")),
)


def pair(hero, peer, relation, records):
    counts = records.get(hero, {}).get(relation, {}).get(peer)
    return {"hero": hero, "peer": peer, "relation": relation, "counts": counts}


def report(draft, records):
    reports = []
    for name, our_roles, their_roles in LANES:
        ours = [draft.ally_positions[r] for r in our_roles if r in draft.ally_positions]
        theirs = [draft.enemy_positions[r] for r in their_roles if r in draft.enemy_positions]
        if ours or theirs:
            pairs = [pair(a, b, "with", records) for a, b in combinations(ours, 2)]
            pairs += [pair(a, b, "with", records) for a, b in combinations(theirs, 2)]
            pairs += [pair(a, b, "versus", records) for a, b in product(ours, theirs)]
            reports.append({"lane": name, "allies": ours, "enemies": theirs, "pairs": pairs})
    return reports


def evaluate(hero, draft, records):
    for _, ours, theirs in LANES:
        if draft.target_role in ours:
            peers = [(draft.ally_positions[r], "with") for r in ours if r in draft.ally_positions]
            peers += [(draft.enemy_positions[r], "versus") for r in theirs if r in draft.enemy_positions]
            break
    if not peers:
        return None
    values = []
    evidence = []
    for peer, relation in peers:
        counts = records.get(hero, {}).get(relation, {}).get(peer)
        prefix = ("Вместе с " if relation == "with" else "Против ") + peer
        if not counts or not sum(counts):
            values.append(.5)
            evidence.append(f"{prefix}: нет данных линии.")
            continue
        wins, draws, losses = counts
        values.append((wins + draws / 2 + 25) / (sum(counts) + 50))
        evidence.append(f"{prefix}: {wins} побед, {draws} ничьих, {losses} поражений на линии.")
    return Signal(sum(values) / len(values), "STRATZ laneOutcome · 2969", evidence)
