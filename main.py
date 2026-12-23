import hashlib
import json
from pathlib import Path
from typing import Literal

from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from draft.agents import items, lanes
from draft.orchestrator import recommend
from draft.results import DraftRecommendations


data_dir = Path(__file__).parent / "data"
snapshot = json.loads((data_dir / "7.42a.json").read_text())
# The ranking and final card share one snapshot identity across all agent inputs.
digest = hashlib.sha256(snapshot["data_version"].encode())
for part in ("lanes", "mechanics", "catalog", "purchases"):
    digest.update((data_dir / f"{part}-7.42a.json").read_bytes())
snapshot["data_version"] = f'7.42a-{digest.hexdigest()[:12]}'
hero_names = {h["hero"] for h in snapshot["heroes"]}
app = FastAPI(title="Dota Pick’em All")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


Role = Literal["carry", "mid", "offlane", "soft_support", "hard_support"]
lane_data = json.loads((Path(__file__).parent / "data/lanes-7.42a.json").read_text())


class DraftContext(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {
        "patch": "7.42a", "allies": [], "enemies": [], "bans": [], "target_role": "carry"
    }})
    patch: Literal["7.42a"]
    allies: list[str] = Field(max_length=5)
    enemies: list[str] = Field(max_length=5)
    bans: list[str]
    method: Literal["draft_score", "win_rate"] = "draft_score"
    target_role: Role
    ally_positions: dict[Role, str] = Field(default_factory=dict)
    enemy_positions: dict[Role, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_positions(self):
        for positions, selected in ((self.ally_positions, self.allies), (self.enemy_positions, self.enemies)):
            heroes = list(positions.values())
            if len(heroes) != len(set(heroes)) or not set(heroes).issubset(selected):
                raise ValueError("На каждой позиции должен быть отдельный герой выбранной команды.")
        return self

    @field_validator("allies", "enemies", "bans")
    @classmethod
    def validate_heroes(cls, values: list[str], info: ValidationInfo) -> list[str]:
        taken = set()
        for field in ("allies", "enemies", "bans"):
            taken.update(info.data.get(field, []))
        for hero in values:
            if hero not in hero_names:
                raise ValueError(f"Неизвестный герой: {hero}")
            if hero in taken:
                raise ValueError(f"Герой уже указан: {hero}")
            taken.add(hero)
        return values


@app.post("/recommendations")
async def recommendations(draft: DraftContext) -> DraftRecommendations:
    """Топ-3 по роли и драфту. Для сравнения выберите win_rate."""
    return recommend(draft, snapshot, lane_data["pairs"])


@app.post("/analysis")
async def analysis(draft: DraftContext):
    from draft.review import analyze
    ranking = recommend(draft, snapshot, lane_data["pairs"])
    builds = {p.hero: items.build(p.hero, draft) for p in ranking.recommendations} if draft.method == "draft_score" else {}
    reviews = await analyze(draft, ranking, builds) if builds else []
    return {**ranking.model_dump(), "reviews": reviews, "builds": builds, "lanes": lanes.report(draft, lane_data["pairs"]),
            "lane_week": lane_data["week"]}


@app.get("/heroes")
def heroes():
    return sorted(hero_names)


@app.get("/", include_in_schema=False)
def interface():
    from fastapi.responses import FileResponse
    return FileResponse(Path(__file__).parent / "ui.html")
