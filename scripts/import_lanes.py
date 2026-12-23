"""Export STRATZ lane pair outcomes for the full epoch week inside patch 7.42a."""
import json
from pathlib import Path
from time import sleep

from stratz import query

ROOT = Path(__file__).resolve().parents[1]
WEEK = 2969
FIELDS = "week heroId1 heroId2 matchCount winCount stompWinCount lossCount stompLossCount drawCount"


def main():
    heroes = json.loads((ROOT / "data/7.42a.json").read_text())["heroes"]
    names = {h["id"]: h["hero"] for h in heroes}
    pairs = {}
    for start in range(0, len(heroes), 4):
        batch = heroes[start:start + 4]
        queries = []
        for hero in batch:
            for field, flag in (("with", "true"), ("versus", "false")):
                queries.append(f'{field}{hero["id"]}: laneOutcome(heroId:{hero["id"]},'
                               f'isWith:{flag},week:{WEEK * 604800 + 86400}){{{FIELDS}}}')
        data = query("{heroStats{" + " ".join(queries) + "}}")["heroStats"]
        for hero in batch:
            section = {}
            for field in ("with", "versus"):
                outcomes = {}
                for row in data[f'{field}{hero["id"]}']:
                    if row["week"] != WEEK or row["heroId1"] != hero["id"]:
                        raise ValueError("Unexpected STRATZ week or hero")
                    other = names.get(row["heroId2"])
                    if not other:
                        continue
                    wins = row["winCount"] + row["stompWinCount"]
                    losses = row["lossCount"] + row["stompLossCount"]
                    draws = row["drawCount"]
                    if wins + losses + draws != row["matchCount"] or other in outcomes:
                        raise ValueError("Inconsistent lane counts")
                    outcomes[other] = [wins, draws, losses]
                section[field] = outcomes
            pairs[hero["hero"]] = section
        sleep(0.5)
    print(json.dumps({"patch":"7.42a", "week":WEEK, "source":"STRATZ laneOutcome",
                      "pairs":pairs}, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
