"""Match verified effects between entities; unannotated effects provide no bonus."""
import json
from pathlib import Path

from draft.results import Signal

DATA = Path(__file__).resolve().parents[2] / "data"
CATALOG = json.loads((DATA / "catalog-7.42a.json").read_text(encoding="utf-8"))
KNOWLEDGE = json.loads((DATA / "mechanics-7.42a.json").read_text(encoding="utf-8"))
SOURCE = "OpenDota / " + KNOWLEDGE["version"]


def tags_for(keys, tagged):
    return {tag: key for tag, members in tagged.items() for key in keys if key in members}


HERO_EFFECTS = {hero: tags_for(abilities, KNOWLEDGE["ability_tags"])
                for hero, abilities in CATALOG["heroes"].items()}
ITEM_EFFECTS = {item: tags_for([item], KNOWLEDGE["item_tags"]) for item in CATALOG["items"]}


def interactions(left, right, relation):
    for rule in KNOWLEDGE["rules"]:
        if rule["kind"] == relation and rule["effect"] in left and rule["target"] in right:
            yield rule, left[rule["effect"]], right[rule["target"]]


def evaluate(name, allies, enemies):
    matched = {}
    evidence = []
    for peers, kind in ((allies, "with"), (enemies, "versus")):
        for peer in peers:
            for actor, target in ((name, peer), (peer, name)):
                sign = -1 if kind == "versus" and target == name else 1
                for rule, ability, other in interactions(HERO_EFFECTS[actor], HERO_EFFECTS[target], kind):
                    key = (rule["id"], sign)
                    if key in matched:
                        continue
                    matched[key] = sign
                    spells = CATALOG["abilities"]
                    direction = "Риск" if sign < 0 else "Преимущество"
                    evidence.append(f'{direction} · {actor}: {spells[ability]["dname"]} → {target}: {spells[other]["dname"]}. '
                                    f'{rule["condition"]} [{rule.get("source", SOURCE)}]')
    if not evidence:
        evidence.append("Для этого сочетания в справочнике нет подтверждённого взаимодействия.")
    return Signal(.5 + max(-.45, min(.45, .18 * sum(matched.values()))), SOURCE, evidence)
