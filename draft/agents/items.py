"""Role purchase aggregates and verified, conditional alternatives for finalists."""
import json
from functools import lru_cache

from draft.agents.mechanics import CATALOG, DATA, KNOWLEDGE, HERO_EFFECTS, ITEM_EFFECTS, interactions

ITEMS = CATALOG["items"]
BY_ID = {item["id"]: key for key, item in ITEMS.items()}
STAGES = {"start": "Старт", "boots": "Обувь", "core": "Основные предметы"}


@lru_cache(maxsize=1)
def purchase_snapshot():
    return json.loads((DATA / "purchases-7.42a.json").read_text(encoding="utf-8"))


def build(hero, draft):
    snapshot = purchase_snapshot()
    rows = snapshot["heroes"].get(hero, {}).get(draft.target_role, {})
    stages = {}
    popularity = {}
    for stage in STAGES:
        records = rows.get(stage, [])
        total = sum(row["count"] for row in records)
        choices = []
        for row in records:
            key = BY_ID.get(row["id"])
            if key is None:
                continue
            popularity[key] = max(popularity.get(key, 0), row["count"] / max(1, total))
            if len(choices) < 3 and not key.startswith("recipe_"):
                choices.append({"item": key, "name": ITEMS[key]["name"], "count": row["count"],
                                "observations": total, "minute": row["minute"]})
        stages[stage] = choices

    # Compare answers to the same need before comparing different needs.
    alternatives = {}
    team = [hero, *draft.allies]
    peers = [(enemy, "versus") for enemy in draft.enemies] + [(ally, "with") for ally in draft.allies]
    for key, tags in ITEM_EFFECTS.items():
        item = ITEMS[key]
        constraints = KNOWLEDGE["item_constraints"].get(key, {})
        if "attack_type" in constraints and CATALOG["attack_type"][hero] != constraints["attack_type"]:
            continue
        for peer, relation in peers:
            for rule, _, target in interactions(tags, HERO_EFFECTS[peer], relation):
                existing = [ally for ally in team if rule["effect"] in HERO_EFFECTS[ally]]
                option = {"item": key, "name": item["name"], "cost": item["cost"],
                          "components": [ITEMS.get(part, {}).get("name", part) for part in item["recipe"]], "peer": peer, "relation": relation,
                          "ability": CATALOG["abilities"][target]["dname"], "rule": rule["id"],
                          "condition": " ".join(filter(None, (rule["condition"], constraints.get("condition")))), "team_coverage": existing,
                          "source": "OpenDota · " + key, "popular": key in popularity}
                # An observed component makes the corresponding upgrade more practical.
                recipe_fit = max((popularity.get(k, 0) for k in item["recipe"]), default=0)
                priority = (not existing, popularity.get(key, 0) + recipe_fit, -(item["cost"] or 0))
                alternatives.setdefault((rule["id"], peer), []).append((priority, option))
    branches = []
    for options in alternatives.values():
        options.sort(key=lambda pair: pair[0], reverse=True)
        branches.extend(option for _, option in options[:2])
    return {"source": snapshot["source"], "week": snapshot["week"], "role": draft.target_role,
            "stages": stages, "alternatives": branches,
            "limitations": "Доли относятся к наблюдениям покупок внутри этапа. Тайминги отдельных предметов; порядок в одних и тех же матчах неизвестен."}


def facts(hero, build):
    result = []
    for stage, choices in build["stages"].items():
        if choices:
            item = choices[0]
            result.append(f'{hero} · {STAGES[stage]}: {item["name"]}, {item["count"]} из '
                          f'{item["observations"]} наблюдений покупок этапа ({build["source"]}).')
    for item in build["alternatives"]:
        relation = "вместе с" if item["relation"] == "with" else "против"
        result.append(f'{hero} · {item["name"]} {relation} {item["peer"]} ({item["ability"]}). '
                      f'{item["condition"]}')
    return result or [f"{hero} · Для этой позиции покупок в снимке недостаточно."]
