from draft.results import Signal


PRIOR_GAMES = 50


def meta(hero):
    return (hero["wins"] + PRIOR_GAMES / 2) / (hero["games"] + PRIOR_GAMES)


def evaluate(candidates, target_role, roles):
    positions = roles["positions"]
    role_wins = roles["wins"][target_role]
    prior = sum(role_wins.values()) / sum(positions[target_role].values())
    results = {}
    for hero in candidates:
        name = hero["hero"]
        games_on_role = positions[target_role][name]
        peak = max(counts.get(name, 0) for counts in positions.values())
        wins = role_wins[name]
        strength = (wins + PRIOR_GAMES * prior) / (games_on_role + PRIOR_GAMES)
        results[name] = {
            "meta": Signal(strength, roles["source"], [
                f'{wins}/{games_on_role} побед на {target_role}, после сглаживания {strength:.1%}.']),
            "role": Signal(games_on_role / peak, roles["source"], [
                f'{roles["segment"]}: {games_on_role} игр на {target_role}, '
                f'максимум среди опубликованных позиций героя — {peak}.']),
        }
    return results
