import csv
import json
from collections import Counter
from pathlib import Path
import pytest
from draft.agents.strategy import DURATION, resources, context_lines
from draft.agents.mechanics import evaluate
from scripts.control import controls
from scripts.study_report import assess
from main import hero_names


def test_time_split_and_holdout():
    examples = list(controls())
    assert len(examples) == 50
    assert set(Counter(d.target_role for d, _ in examples).values()) == {10}
    assert set(range(10)) == {len(d.allies + d.enemies) for d, _ in examples}
    assert all(target not in d.allies + d.enemies + d.bans for d, target in examples)
    assert (
        len(
            {
                r["match"]
                for r in json.loads(
                    Path("tests/fixtures/control-20261209.json").read_text()
                )
            }
        )
        == 50
    )


def test_stage_totals():
    assert set(DURATION["heroes"]) == hero_names
    for i in range(3):
        assert sum(rows[i][0] for rows in DURATION["heroes"].values()) == 2 * sum(
            rows[i][1] for rows in DURATION["heroes"].values()
        )
    assert (
        sum(sum(c[0] for c in rows) for rows in DURATION["heroes"].values())
        == 10 * DURATION["matches"]
    )
    assert resources("spectre", "carry", "v")["mean_cost"] > 0
    assert any("мин" in line for line in context_lines("spectre", "carry", "v"))


@pytest.mark.parametrize(
    "hero,target,negative",
    [
        ("viper", "bristleback", "axe"),
        ("juggernaut", "silencer", "spectre"),
        ("life_stealer", "silencer", "axe"),
    ],
)
def test_specific_rules(hero, target, negative):
    assert evaluate(hero, [], [target]).value > 0.5
    assert evaluate(target, [], [hero]).value < 0.5
    assert evaluate(hero, [], [negative]).value == 0.5


def test_blank_is_not_score(tmp_path):
    root = Path("reports/control")
    assert assess(root / "blind.csv", root) == {}
    with (root / "blind.csv").open() as fp:
        row = next(csv.DictReader(fp))
    path = tmp_path / "test.csv"
    row.update(role="6")
    with path.open("w") as fp:
        w = csv.DictWriter(fp, fieldnames=row)
        w.writeheader()
        w.writerow(row)
    with pytest.raises(ValueError):
        assess(path, root)


def test_no_method_leaks_in_expert_form():
    text = Path("reports/control/expert.html").read_text()
    assert all(
        x not in text
        for x in (
            "draft_score",
            "win_rate",
            "multi_agent",
            "single_agent",
            "llm",
            "prompt_version",
        )
    )
    with Path("reports/control/blind.csv").open() as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == len({r["id"] for r in rows}) == 150


def test_controls_and_local_ranking():
    from main import snapshot, lane_data
    from draft.orchestrator import recommend

    data = json.loads(Path("reports/control/results.json").read_text())
    local = [r for r in data if r["method"] == "draft_score"]
    assert len(local) == 50
    for (d, target), row in zip(controls(), local, strict=True):
        heroes = [
            p.hero
            for p in recommend(
                d, snapshot, lane_data["pairs"], limit=None
            ).recommendations
        ]
        assert row["picks"].split() == heroes[:3]
        assert row["hit3"] == (target in heroes[:3])
        assert row["recall10"] == (target in heroes[:10])
