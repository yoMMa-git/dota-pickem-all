"""Export weekly STRATZ aggregates per position. stdout is a complete JSON snapshot."""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

from stratz import query

ROLES = ("carry", "mid", "offlane", "soft_support", "hard_support")
WEEK = 2969
SERIES = {
    "start": ("itemStartingPurchase", "wasGiven"),
    "boots": ("itemBootPurchase", "timeAverage"),
    "core": ("itemFullPurchase", "time"),
}


def purchases(hero_id):
    fields = []
    for pos in range(1, 6):
        for stage, (operation, extra) in SERIES.items():
            fields.append(f"{stage}{pos}:{operation}(heroId:{hero_id},week:{WEEK*604800+86400},"
                          f"positionIds:[POSITION_{pos}]){{week itemId instance matchCount {extra}}}")
    return query("{heroStats{" + " ".join(fields) + "}}")["heroStats"]


def summarize(rows, stage):
    counts = defaultdict(int)
    minutes = defaultdict(float)
    for row in rows:
        if row["week"] != WEEK:
            raise ValueError("Unexpected purchase week")
        if row["instance"] or row.get("wasGiven") or not row["matchCount"]:
            continue
        key = row["itemId"]
        count = row["matchCount"]
        counts[key] += count
        if stage == "core":
            minutes[key] += row["time"] * count
        elif stage == "boots":
            minutes[key] += row["timeAverage"] * count / 60
    return [{"id": key, "count": count, "minute": round(minutes[key] / count, 1) if stage != "start" else None}
            for key, count in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))]


if __name__ == "__main__":
    catalog = json.loads((Path(__file__).resolve().parents[1] / "data/7.42a.json").read_text())
    output = {"patch": "7.42a", "week": WEEK, "source": "STRATZ heroStats", "heroes": {}}
    for hero in catalog["heroes"]:
        for attempt in range(4):
            try:
                data = purchases(hero["id"])
                break
            except SystemExit as error:
                if attempt == 3:
                    raise
                print(error, file=sys.stderr)
                time.sleep(8 * (attempt + 1))
        output["heroes"][hero["hero"]] = {
            role: {stage: summarize(data[f"{stage}{pos}"], stage) for stage in SERIES}
            for pos, role in enumerate(ROLES, 1)}
        time.sleep(1.05)
    print(json.dumps(output, separators=(",", ":"), sort_keys=True))
