from collections import defaultdict

from pydantic import Field

from draft.agents import items, lanes, mechanics
from draft.coordination.models import Evidence, StrictModel


class Selection(StrictModel):
    heroes: list[str] = Field(default_factory=list, min_length=1, max_length=10)


DESCRIPTIONS = {
    "get_meta_stats": "Победы и размер выборки на всех позициях.",
    "get_role_stats": "Победы и пригодность на заданной позиции.",
    "get_synergies": "Матчи с каждым союзником и поправка пары.",
    "get_counter_stats": "Матчи против каждого соперника и поправка пары.",
    "get_lane_matchup": "Исходы назначенных пар на целевой линии.",
    "get_ability_interactions": "Проверенные связи способностей и риски.",
    "get_team_composition": "Покрытие функций союзниками и вклад кандидата.",
    "get_team_weaknesses": "Функции без подтверждённых способностей в составе.",
    "get_item_build": "Наиболее частые покупки по этапам на целевой позиции.",
    "get_situational_items": "Ситуативные предметы и условия применения.",
    "get_agent_findings": "Факты, опубликованные в сообщениях текущего анализа.",
}
PERMISSIONS = {
    "MetaAgent": ("get_role_stats", "get_meta_stats"),
    "SynergyAgent": ("get_synergies", "get_ability_interactions"),
    "CounterpickAgent": ("get_counter_stats", "get_lane_matchup", "get_ability_interactions"),
    "StrategyAgent": ("get_team_composition", "get_team_weaknesses"),
    "CriticAgent": tuple(DESCRIPTIONS)[:8] + ("get_agent_findings",),
    "ArbiterAgent": tuple(DESCRIPTIONS)[:8] + ("get_agent_findings",),
    "ItemAgent": ("get_item_build", "get_situational_items"),
    "ExplanationAgent": ("get_agent_findings", "get_role_stats", "get_ability_interactions"),
}
SIGNALS = {"get_role_stats": "meta", "get_synergies": "synergy", "get_counter_stats": "counter",
           "get_lane_matchup": "lane", "get_ability_interactions": "mechanics"}

FUNCTIONS = {
    "контроль": {"hold"}, "массовый урон": {"area_damage"},
    "выживаемость": {"heal", "death_save", "invisibility", "ally_strong_dispel"},
}
ABILITIES = {
    "инициация": {"axe_berserkers_call", "magnataur_reverse_polarity", "tidehunter_ravage",
                  "faceless_void_chronosphere", "centaur_hoof_stomp"},
    "мобильность": {"antimage_blink", "queenofpain_blink", "faceless_void_time_walk",
                    "slark_pounce", "morphling_waveform", "storm_spirit_ball_lightning"},
}


class ToolRegistry:
    def __init__(self, draft, picks, snapshot, lane_records, memory):
        self.draft = draft
        self.picks = {p.hero: p for p in picks}
        self.snapshot = snapshot
        self.heroes = {row["hero"]: row for row in snapshot["heroes"]}
        self.lanes = lane_records
        self.memory = memory
        self.builds = {}
        self.cache = {}

    def available(self, agent):
        missing = set()
        if not self.memory.published:
            missing.add("get_agent_findings")
        if not self.draft.allies:
            missing.add("get_synergies")
        if not self.draft.enemies:
            missing.add("get_counter_stats")
        if not self.draft.enemies and not self.draft.allies:
            missing.add("get_ability_interactions")
        if not self.draft.ally_positions and not self.draft.enemy_positions:
            missing.add("get_lane_matchup")
        allowed = [tool for tool in PERMISSIONS[agent] if tool not in missing]
        return allowed or list(PERMISSIONS[agent])

    def schema_for(self, name, candidates):
        return {"type": "function", "function": {"name": name, "description": DESCRIPTIONS[name]
                + " Используйте {} для всех кандидатов или массив heroes для подмножества.",
                "parameters": {"type": "object", "properties": {"heroes": {
                    "type": "array", "items": {"type": "string", "enum": candidates}, "minItems": 1, "maxItems": 10}},
                    "additionalProperties": False}}}

    def schemas(self, agent, candidates):
        return [self.schema_for(name, candidates) for name in self.available(agent)]

    def execute(self, agent, name, arguments, candidates):
        if name not in self.available(agent):
            raise ValueError("tool_denied")
        selection = Selection.model_validate_json(arguments)
        names = selection.heroes or candidates
        if not set(names) <= set(candidates) or len(names) != len(set(names)):
            raise ValueError("invalid_tool_hero")
        result = []
        for hero in names:
            if name == "get_agent_findings":
                result.extend(f for f in self.memory.facts.values()
                              if f.hero == hero and f.id in self.memory.published)
                continue
            key = (name, hero)
            if key not in self.cache:
                records = []
                for source, text, sample, kind in self.rows(name, hero):
                    fid = f"f{len(self.memory.facts) + 1}"
                    fact = Evidence(id=fid, hero=hero, tool=name, source=source,
                                    version=self.snapshot["data_version"], text=text,
                                    sample=sample, kind=kind)
                    self.memory.facts[fid] = fact
                    records.append(fact)
                self.cache[key] = records
            result.extend(self.cache[key])
        self.memory.tools.append({"agent": agent, "tool": name, "heroes": names,
                                  "facts": [f.id for f in result]})
        for hero in names:
            req = self.memory.send("REQUEST", agent, name, hero, [])
            self.memory.send("EVIDENCE", name, agent, hero, [f.id for f in result if f.hero == hero], req.id)
        return result

    def rows(self, name, hero):
        pick = self.picks[hero]
        if name == "get_meta_stats":
            yield "OpenDota", f"Все позиции: {pick.wins}/{pick.games} побед ({pick.win_rate:.1%}).", pick.games, "support"
        elif name in SIGNALS:
            yield from self.signal_rows(name, hero)
        elif name in {"get_team_composition", "get_team_weaknesses"}:
            yield from self.team_rows(name, hero)
        else:
            if hero not in self.builds:
                self.builds[hero] = items.build(hero, self.draft)
            build = self.builds[hero]
            if name == "get_item_build":
                for stage, choices in build["stages"].items():
                    for row in choices:
                        yield build["source"], (f'{items.STAGES[stage]}: {row["name"]}, '
                            f'{row["count"]}/{row["observations"]} покупок.'), row["observations"], "support"
                if not any(build["stages"].values()):
                    yield build["source"], "Покупки на позиции неизвестны.", None, "unknown"
            else:
                for option in build["alternatives"]:
                    yield option["source"], (f'{option["name"]} · {option["peer"]} '
                        f'({option["ability"]}). {option["condition"]}'), None, "support"
                if not build["alternatives"]:
                    yield mechanics.SOURCE, "Подтверждённых ситуативных веток нет.", None, "unknown"

    def signal_rows(self, name, hero):
        key = SIGNALS[name]
        pick = self.picks[hero]
        signal = pick.breakdown.get(key)
        if not signal:
            yield "Локальный снимок", "Нет данных для этого сочетания позиций и героев.", None, "unknown"
            return
        samples = []
        if key == "meta":
            count = self.snapshot["role_data"]["positions"][self.draft.target_role][hero]
            period = self.snapshot["role_data"]["period"]
            yield signal.source, f"{signal.evidence[0]} Период среза: {period}.", count, "support"
            role = pick.breakdown["role"]
            yield role.source, role.evidence[0], count, "context"
            return
        if key in {"synergy", "counter"}:
            side = "allies" if key == "synergy" else "enemies"
            samples = [self.heroes[hero][side].get(peer, (0, 0))[0] for peer in getattr(self.draft, side)]
        if key == "lane":
            for _, ours, theirs in lanes.LANES:
                if self.draft.target_role in ours:
                    peers = [(self.draft.ally_positions[r], "with") for r in ours if r in self.draft.ally_positions]
                    peers += [(self.draft.enemy_positions[r], "versus") for r in theirs if r in self.draft.enemy_positions]
                    samples = [sum(self.lanes.get(hero, {}).get(relation, {}).get(peer, [])) for peer, relation in peers]
        for i, text in enumerate(signal.evidence):
            sample = samples[i] if samples else None
            if sample == 0 or "нет подтверждённого" in text:
                kind = "unknown"
            elif text.startswith("Риск") or "поправка -" in text:
                kind = "risk"
            else:
                kind = "support" if key != "lane" else "context"
            yield signal.source, text, sample, kind

    def team_rows(self, name, hero):
        coverage = defaultdict(list)
        for member in [*self.draft.allies, hero]:
            tags = mechanics.HERO_EFFECTS[member]
            abilities = mechanics.CATALOG["heroes"][member]
            for function, keys in FUNCTIONS.items():
                coverage[function].extend((member, tags[k]) for k in sorted(keys & tags.keys()))
            for function, keys in ABILITIES.items():
                coverage[function].extend((member, k) for k in sorted(keys & set(abilities)))
        count = 0
        for function, members in coverage.items():
            if name == "get_team_composition" and members:
                detail = ", ".join(f"{h} ({ability})" for h, ability in members)
                yield mechanics.SOURCE, f"{function.capitalize()}: {detail}.", None, "support" if any(h == hero for h, _ in members) else "context"
                count += 1
            if name == "get_team_weaknesses" and not members:
                yield mechanics.SOURCE, f"В частичной разметке состава не подтверждена функция «{function}».", None, "risk"
                count += 1
        if not count:
            yield mechanics.SOURCE, "В справочнике нет дополнительных наблюдений для этого состава.", None, "unknown"
