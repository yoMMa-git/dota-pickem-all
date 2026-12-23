from draft.agents import lanes, matchups, mechanics, meta
from draft.results import Component, DraftPick, DraftRecommendations, Recommendation


def rank_heroes(heroes, excluded: set[str]) -> list[Recommendation]:
    candidates = [h for h in heroes if h["games"] and h["hero"] not in excluded]
    candidates.sort(key=lambda h: (-h["wins"] / h["games"], h["id"]))
    return [
        Recommendation(hero=h["hero"], rank=rank, wins=h["wins"], games=h["games"],
                       win_rate=h["wins"] / h["games"])
        for rank, h in enumerate(candidates[:3], start=1)
    ]


def score_weights(n, fields, curve="linear"):
    phase = n / 9
    if curve == "sqrt":
        phase = phase ** .5
    meta_weight = 1 - .75 * phase
    context = {"mechanics": .5, "lane": .2}
    pairs = fields & {"synergy", "counter"}
    context.update({field: .3 / len(pairs) for field in pairs})
    active = {field: value for field, value in context.items() if field in fields}
    if not active:
        meta_weight = 1
    weights = {"meta": .9 * meta_weight, "role": .1 * meta_weight}
    for key, value in active.items():
        weights[key] = (1 - meta_weight) * value / sum(active.values())
    return weights


def score_candidates(candidates, meta_results, matchup_results, n, curve, limit=3):
    ranked = []
    if not candidates:
        return []
    fields = meta_results[candidates[0]["hero"]].keys() | matchup_results[candidates[0]["hero"]].keys()
    weights = score_weights(n, fields, curve)
    for hero in candidates:
        name = hero["hero"]
        signals = {**meta_results[name], **matchup_results[name]}
        breakdown = {}
        for key, (value, source, evidence) in signals.items():
            weight = weights[key]
            breakdown[key] = Component(value=value, weight=weight, contribution=weight * value,
                                       source=source, evidence=evidence)
        score = sum(part.contribution for part in breakdown.values())
        ranked.append((score, hero["id"], hero, breakdown))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [
        DraftPick(hero=h["hero"], rank=i, wins=h["wins"], games=h["games"],
                  win_rate=h["wins"] / h["games"], score=score, breakdown=breakdown)
        for i, (score, _, h, breakdown) in enumerate(ranked[:limit], start=1)
    ]


def recommend(draft, data, lane_records=None, *, curve="linear", limit=3):
    excluded = set(draft.allies + draft.enemies + draft.bans)
    if len(draft.allies) == 5 or draft.target_role in draft.ally_positions:
        picks = []
    elif draft.method == "win_rate":
        picks = rank_heroes(data["heroes"], excluded)
    else:
        catalog = {hero["hero"]: hero for hero in data["heroes"]}
        roles = data["role_data"]
        candidates = [catalog[name] for name in roles["positions"][draft.target_role]
                      if name not in excluded and catalog[name]["games"]]
        meta_results = meta.evaluate(candidates, draft.target_role, roles)
        matchup_results = matchups.evaluate(candidates, draft.allies, draft.enemies, catalog)
        if lane_records and (draft.ally_positions or draft.enemy_positions):
            for hero in candidates:
                signal = lanes.evaluate(hero["hero"], draft, lane_records)
                if signal:
                    matchup_results[hero["hero"]]["lane"] = signal
        n = len(draft.allies) + len(draft.enemies)
        if n:
            for hero in candidates:
                name = hero["hero"]
                matchup_results[name]["mechanics"] = mechanics.evaluate(name, draft.allies, draft.enemies)
        picks = score_candidates(candidates, meta_results, matchup_results, n, curve, limit)
    return DraftRecommendations(rules_version=mechanics.KNOWLEDGE["version"], patch=data["patch"], data_version=data["data_version"],
                                method=draft.method, recommendations=picks)
