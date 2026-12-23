"""Run from the root with python -m scripts.evaluate_drafts."""
import json
from collections import Counter
from pathlib import Path

from main import DraftContext, lane_data, snapshot
from draft.orchestrator import recommend


def evaluate():
    path = Path(__file__).resolve().parents[1] / "tests/fixtures/drafts-20261208.json"
    counts = Counter()
    for example in json.loads(path.read_text()):
        allies, enemies = example["ally_positions"], example["enemy_positions"]
        draft = DraftContext(patch="7.42a", target_role=example["target_role"], bans=[],
                             allies=list(allies.values()), enemies=list(enemies.values()),
                             ally_positions=allies, enemy_positions=enemies)
        n = len(allies) + len(enemies)
        counts[n, "scenarios"] += 1
        for curve in ("linear", "sqrt"):
            result = recommend(draft, snapshot, lane_data["pairs"], curve=curve)
            picks = result.recommendations
            assert len(picks) == 3 and not ({p.hero for p in picks} & set(draft.allies + draft.enemies))
            assert all(abs(sum(c.weight for c in p.breakdown.values()) - 1) < 1e-8 for p in picks)
            counts[n, curve] += example["actual"] in {p.hero for p in picks}
    return {n: {key: counts[n, key] for key in ("scenarios", "linear", "sqrt")} for n in (1, 4, 9)}


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
