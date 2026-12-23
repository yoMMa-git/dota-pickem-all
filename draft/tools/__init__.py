from pydantic import BaseModel, ConfigDict

from draft.agents import items
from draft.agents.strategy import context_lines, profile, team
from draft.coordination.contracts import Evidence

TOOLS = dict(
    get_meta_stats="meta",
    get_role_stats="role",
    get_synergies="synergy",
    get_counter_stats="counter",
    get_lane_matchup="lane",
    get_ability_interactions="mechanics",
    get_team_composition="team",
    get_team_weaknesses="gaps",
    get_item_build="stages",
    get_situational_items="alternatives",
    get_agent_findings="messages",
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hero: str


class ToolRegistry:
    def __init__(self, memory, draft, snapshot):
        self.memory = memory
        self.draft = draft
        self.data = snapshot
        self.picks = {p.hero: p for p in memory.context.ranking}
        self.cache = {}
        self.catalog = {h["hero"]: h for h in snapshot["heroes"]}

    def schemas(self, allowed):
        return [
            dict(
                type="function",
                function=dict(
                    name=k,
                    description="Данные кандидата: " + v,
                    parameters=Input.model_json_schema(),
                ),
            )
            for k, v in TOOLS.items()
            if v in allowed
        ]

    def call(self, allowed, name, args):
        hero = Input.model_validate(args).hero
        field = TOOLS[name]
        if field not in allowed or hero not in self.picks:
            raise ValueError("tool")
        m = self.memory
        if field == "messages":
            return [
                m.facts[i]
                for msg in m.messages
                if msg.choice.hero == hero
                for i in msg.choice.references
            ]
        if (hero, name) in self.cache:
            return self.cache[hero, name]
        p = self.picks[hero]
        d = self.draft
        version = m.context.version
        peers = []
        sample = None
        value = None
        available = True
        source = "OpenDota constants"
        if field in p.breakdown:
            part = p.breakdown[field]
            source = part.source
            value = part.value
            lines = part.evidence
            if field in ("meta", "role"):
                sample = self.data["role_data"]["positions"][d.target_role][hero]
            elif field == "synergy":
                peers = d.allies
            elif field == "counter":
                peers = d.enemies
            else:
                peers = d.allies + d.enemies
            if field in ("synergy", "counter"):
                pairs = self.catalog[hero][
                    "allies" if field == "synergy" else "enemies"
                ]
                sample = sum(pairs.get(h, [0])[0] for h in peers)
                available = sample > 0
            elif field == "lane":
                available = any("нет данных линии" not in line for line in lines)
            elif field == "mechanics":
                available = any(
                    line.startswith(("Риск", "Преимущество")) for line in lines
                )
        elif field in ("team", "gaps"):
            peers = d.allies
            traits = profile(hero, version)
            gaps = team(peers, version)["gaps"]
            lines = [
                f"{k} ({v})" for k, v in traits.items() if field == "team" or k in gaps
            ]
            if field == "team":
                lines = context_lines(hero, d.target_role, version) + lines
                source = "OpenDota constants и Explorer, STRATZ purchases"
        elif field in ("stages", "alternatives"):
            build = items.build(hero, d)
            source = build["source"] if field == "stages" else source
            if field == "alternatives":
                peers = d.allies + d.enemies
            else:
                sample = sum(
                    rows[0]["observations"] for rows in build["stages"].values() if rows
                )
            lines = items.facts(
                hero,
                {
                    **build,
                    ("stages" if field == "alternatives" else "alternatives"): {}
                    if field == "alternatives"
                    else [],
                },
            )
            available = bool(
                build["alternatives"]
                if field == "alternatives"
                else any(build["stages"].values())
            )
        else:
            lines = []
        fact = Evidence(
            id=f"f{len(m.facts) + 1}",
            hero=hero,
            related=peers,
            source=source,
            version=version,
            tool=name,
            sample=sample,
            text=" ".join(lines) if lines and available else "Недостаточно данных",
            value=value,
            available=bool(lines and available),
        )
        m.facts[fact.id] = fact
        self.cache[hero, name] = [fact]
        return [fact]
