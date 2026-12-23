"""Convert a saved winDay response to the snapshot role format."""
import argparse
import json
from pathlib import Path

from build_snapshot import START, END


def convert(data, catalog):
    days = set(range(START, END, 86400))
    names = {h["id"]: h["name"].removeprefix("npc_dota_hero_") for h in catalog}
    positions = {}
    wins = {}
    for role in ("carry", "mid", "offlane", "soft_support", "hard_support"):
        counts = {}
        victories = {}
        seen = set()
        for row in data["heroStats"][role]:
            key = row["day"], row["heroId"]
            if row["day"] not in days:
                continue
            if key in seen or not 0 <= row["winCount"] <= row["matchCount"]:
                raise ValueError(f"Invalid counts for {role} {key}")
            seen.add(key)
            hero = names[row["heroId"]]
            victories[hero] = victories.get(hero, 0) + row["winCount"]
            counts[hero] = counts.get(hero, 0) + row["matchCount"]
        if len(seen) != len(names) * len(days):
            raise ValueError(f"Incomplete 5–7 December export for {role}")
        wins[role] = victories
        positions[role] = {name: n for name, n in counts.items() if n > 0}
    return {"source": "STRATZ", "url": "https://api.stratz.com/graphql",
            "patch": "7.42a", "segment": "Ranked All Pick, all ranks",
            "period": "2026-12-05 through 2026-12-07 UTC", "positions": positions, "wins": wins}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response", type=Path)
    parser.add_argument("catalog", type=Path)
    args = parser.parse_args()
    print(json.dumps(convert(json.loads(args.response.read_text()),
                             json.loads(args.catalog.read_text())), indent=2, sort_keys=True))
