"""Контрольный набор. Составы реальны, порядок раскрытия и баны синтетические."""

import json
import random
from pathlib import Path

from main import AnalysisContext, hero_names


def controls():
    rng = random.Random(741)
    rows = json.loads(Path("tests/fixtures/control-20261209.json").read_text())
    seen = {
        x["match"]
        for x in json.loads(Path("tests/fixtures/drafts-20261208.json").read_text())
    }
    for i, x in enumerate(rows):
        assert x["match"] not in seen and 1796774400 <= x["start"] < 1796860800
        seen.add(x["match"])
        role = list(x["allies"])[i % 5]
        actual = x["allies"].pop(role)
        others = sorted(
            hero_names
            - {actual}
            - set(x["allies"].values())
            - set(x["enemies"].values())
        )
        n = (i // 5 + 7) % 10
        a, b = [
            dict(rng.sample(list(x[k].items()), count))
            for k, count in (("allies", n // 2), ("enemies", n - n // 2))
        ]
        yield (
            AnalysisContext(
                patch="7.42a",
                target_role=role,
                allies=list(a.values()),
                enemies=list(b.values()),
                bans=rng.sample(others, 1 + i % 6),
                ally_positions=a if i % 3 else {},
                enemy_positions=b if i % 4 else {},
            ),
            actual,
        )
