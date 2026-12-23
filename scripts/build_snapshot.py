"""Build the 7.42a snapshot from OpenDota exports (see README)."""
import argparse
import hashlib
import json
from pathlib import Path

START = 1796428800  # 2026-12-05 00:00 UTC
END = START + 3 * 86400
SQL = f"""SELECT match_id,start_time,radiant_win,radiant_team,dire_team
FROM public_matches WHERE match_id BETWEEN 9000000000 AND 9130000000
AND start_time >= {START} AND start_time < {END} AND mod(match_id,250)=0
AND lobby_type=7 AND game_mode IN (1,22) ORDER BY match_id"""


def build_snapshot(rows, catalog, roles=None):
    heroes = {
        h["id"]: {"id": h["id"], "hero": h["name"].removeprefix("npc_dota_hero_"),
                  "games": 0, "wins": 0}
        for h in catalog
    }
    for hero in heroes.values():
        hero.update(allies={}, enemies={})
    seen = set()
    for row in rows:
        radiant = row["radiant_team"] or []
        dire = row["dire_team"] or []
        picks = set(radiant + dire)
        if (row["match_id"] in seen or not START <= row["start_time"] < END
                or type(row["radiant_win"]) is not bool
                or len(radiant) != 5 or len(dire) != 5
                or len(picks) != 10 or not picks.issubset(heroes)):
            continue
        seen.add(row["match_id"])
        winners = radiant if row["radiant_win"] else dire
        for hero_id in picks:
            heroes[hero_id]["games"] += 1
            won = hero_id in winners
            hero = heroes[hero_id]
            hero["wins"] += won
            own, opposing = (radiant, dire) if hero_id in radiant else (dire, radiant)
            for field, team in (("allies", own), ("enemies", opposing)):
                for other in team:
                    if other != hero_id:
                        counts = hero[field].setdefault(heroes[other]["hero"], [0, 0])
                        counts[0] += 1
                        counts[1] += won
    if not seen:
        raise ValueError("No complete matches in the target period")
    result = {
        "patch": "7.42a", "source": "https://api.opendota.com/api/explorer",
        "query": SQL, "period_start": "2026-12-05T00:00:00Z",
        "period_end_exclusive": "2026-12-08T00:00:00Z", "match_count": len(seen),
        "segment": "ranked pubs, all ranks",
        "heroes": sorted(heroes.values(), key=lambda h: h["id"]),
    }
    if roles is not None:
        known = {hero["hero"] for hero in heroes.values()}
        if roles["patch"] != result["patch"] or any(
            name not in known or games <= 0
            for counts in roles["positions"].values() for name, games in counts.items()
        ):
            raise ValueError("Invalid positional data")
        result["role_data"] = roles
    digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    result["data_version"] = f"7.42a-20261207-{digest[:12]}"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matches", type=Path)
    parser.add_argument("heroes", type=Path)
    parser.add_argument("--roles", type=Path, default=Path(__file__).resolve().parents[1] / "data/roles-7.42a.json")
    args = parser.parse_args()
    snapshot = build_snapshot(json.loads(args.matches.read_text())["rows"],
                              json.loads(args.heroes.read_text()),
                              json.loads(args.roles.read_text()))
    print(json.dumps(snapshot, sort_keys=True, separators=(",", ":")))
