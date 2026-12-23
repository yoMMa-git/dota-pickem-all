"""Build the frozen catalog from OpenDota abilities, hero_abilities, items, Valve itemlist and OpenDota hero profile exports."""
import argparse
import json
from pathlib import Path


def build(abilities, heroes, items, valve, profiles):
    heroes = {key.removeprefix("npc_dota_hero_"): [a for a in h["abilities"] if a != "generic_hidden"]
              for key, h in heroes.items()}
    active = {a for names in heroes.values() for a in names}
    spells = {key: {field: abilities.get(key, {}).get(field) for field in
                    ("dname", "desc", "target_team", "target_type", "dispellable", "behavior")}
              for key in sorted(active)}
    shop = {}
    for entry in valve["result"]["data"]["itemabilities"]:
        key = entry["name"].removeprefix("item_")
        item = items.get(key, {})
        if entry["neutral_item_tier"] != -1:
            continue
        shop[key] = {"id": entry["id"], "name": entry["name_loc"], "cost": item.get("cost"),
                     "recipe": item.get("components") or [], "effects": item.get("abilities", [])}
    attack_type = {h["name"].removeprefix("npc_dota_hero_"): h["attack_type"] for h in profiles}
    return {"attack_type": attack_type, "patch": "7.42a", "heroes": heroes, "abilities": spells, "items": shop,
            "sources": ["https://api.opendota.com/api/constants", "https://www.dota2.com/datafeed/itemlist?language=english"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", type=Path, nargs=5)
    print(json.dumps(build(*(json.loads(path.read_text()) for path in parser.parse_args().exports)),
                     sort_keys=True, ensure_ascii=False))
