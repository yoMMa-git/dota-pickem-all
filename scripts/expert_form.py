"""Автономная слепая анкета. Модель и ключ перестановки в HTML не попадают."""

import argparse
import csv
import json
from pathlib import Path


def build(root):
    drafts = json.loads((root / "control.json").read_text())
    facts = json.loads((root / "materials.json").read_text())
    cases = []
    with (root / "blind.csv").open() as fp:
        for record in csv.DictReader(fp):
            d = drafts[int(record["case"])]
            cases.append(
                dict(
                    id=record["id"],
                    case=record["case"],
                    draft={
                        k: d[k]
                        for k in (
                            "target_role",
                            "allies",
                            "enemies",
                            "bans",
                            "ally_positions",
                            "enemy_positions",
                        )
                    },
                    picks=record["picks"],
                    facts=facts[record["id"]],
                )
            )
    template = Path("docs/assessment.template.html").read_text()
    content = json.dumps(cases, ensure_ascii=False).replace("<", "\\u003c")
    (root / "expert.html").write_text(template.replace("/*DATA*/", content))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("root", type=Path, nargs="?", default=Path("reports/control"))
    build(cli.parse_args().root)
