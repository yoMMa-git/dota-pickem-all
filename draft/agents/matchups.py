from draft.agents.meta import PRIOR_GAMES, meta
from draft.results import Signal


def bounded(value):
    return max(0.0, min(1.0, value))


def pair_signal(hero, peers, field, catalog):
    adjustments = []
    evidence = []
    for peer in peers:
        games, wins = hero[field].get(peer, (0, 0))
        if not games:
            adjustments.append(0.0)
            evidence.append(f"{peer}: в снимке нет игр пары, поправка 0.")
            continue
        peer_strength = meta(catalog[peer]) - 0.5
        direction = 1 if field == "allies" else -1
        expected = bounded(meta(hero) + direction * peer_strength)
        adjustment = (wins - games * expected) / (games + PRIOR_GAMES)
        adjustments.append(adjustment)
        evidence.append(f"{peer}: {wins}/{games} побед, ожидание {expected:.1%}, "
                        f"поправка {adjustment * 100:+.2f} п.п.")
    return Signal(bounded(0.5 + sum(adjustments) / len(peers)), "OpenDota", evidence)


def evaluate(candidates, allies, enemies, catalog):
    results = {}
    for hero in candidates:
        signals = {}
        if allies:
            signals["synergy"] = pair_signal(hero, allies, "allies", catalog)
        if enemies:
            signals["counter"] = pair_signal(hero, enemies, "enemies", catalog)
        results[hero["hero"]] = signals
    return results
