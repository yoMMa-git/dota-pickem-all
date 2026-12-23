"""Сбор обезличенных снимков OpenDota. Сетевой доступ нужен только для пересборки."""

import json
from collections import defaultdict
from itertools import permutations
from math import prod
from pathlib import Path

import httpx

API = "https://api.opendota.com/api/"
heroes = json.loads(Path("data/7.42a.json").read_text())
names = {h["id"]: h["hero"] for h in heroes["heroes"]}
roles = heroes["role_data"]["positions"]


def assign(team):
    # Оценка по частотам ролевых назначений, без использования винрейта.
    return dict(
        zip(
            roles,
            max(
                permutations(team),
                key=lambda p: prod(roles[r].get(h, 0) for h, r in zip(p, roles)),
            ),
        )
    )


def valid(row):
    a, b = row["radiant_team"] or [], row["dire_team"] or []
    return (
        len(a) == len(b) == 5 and len(set(a + b)) == 10 and set(a + b) <= names.keys()
    )


def control(pages):
    pool = []
    for page in pages:
        for x in page:
            if not (
                valid(x)
                and x["game_mode"] == 22
                and x["lobby_type"] == 7
                and 1796774400 <= x["start_time"] < 1796860800
            ):
                continue
            ours, theirs = [
                assign([names[h] for h in x[k]]) for k in ("radiant_team", "dire_team")
            ]
            if not all(
                h in roles[r] for side in [ours, theirs] for r, h in side.items()
            ):
                continue
            pool.append(
                dict(
                    match=x["match_id"],
                    start=x["start_time"],
                    allies=ours,
                    enemies=theirs,
                )
            )
    if len(pool) < 50:
        raise ValueError(len(pool))
    return pool[:50]


def stages(pages):
    counts = defaultdict(lambda: [[0, 0] for _ in range(3)])
    seen = set()
    for page in pages:
        for x in page["rows"]:
            if not (
                valid(x)
                and x["match_id"] not in seen
                and 1796428800 <= x["start_time"] < 1796688000
                and x["duration"] >= 600
                and type(x["radiant_win"]) == bool
            ):
                continue
            seen.add(x["match_id"])
            stage = sum(x["duration"] >= s for s in (1800, 2700))
            for key in ("radiant_team", "dire_team"):
                for h in x[key]:
                    pair = counts[names[h]][stage]
                    pair[0] += 1
                    pair[1] += x["radiant_win"] == (key == "radiant_team")
    if len(counts) != 127:
        raise ValueError(len(counts))
    return dict(
        source=API + "explorer",
        matches=len(seen),
        period="2026-12-05/07 UTC",
        patch="7.42a",
        heroes=counts,
    )


def save(pages, history):
    for path, obj in [
        ("data/duration-7.42a.json", stages(history)),
        ("tests/fixtures/control-20261209.json", control(pages)),
    ]:
        Path(path).write_text(
            json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=1) + "\n"
        )


def fetch(endpoint, **params):
    r = httpx.get(API + endpoint, params=params, timeout=60)
    r.raise_for_status()
    return r.json()


if __name__ == "__main__":
    pages = [
        fetch("publicMatches", less_than_match_id=9130500000 + i * 100000)
        for i in range(4)
    ]
    history = []
    for i in range(5):
        base = 9123000000 + i * 500000
        sql = f"SELECT match_id,start_time,duration,radiant_win,radiant_team,dire_team FROM public_matches WHERE match_id BETWEEN {base} AND {base + 4999} AND game_mode=22 AND lobby_type=7 LIMIT 1000"
        history.append(fetch("explorer", sql=sql))
    save(pages, history)
