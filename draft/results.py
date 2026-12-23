from typing import Literal, NamedTuple

from pydantic import BaseModel


class Signal(NamedTuple):
    value: float
    source: str
    evidence: list[str]


class Recommendation(BaseModel):
    hero: str
    rank: int
    wins: int
    games: int
    win_rate: float


class Component(BaseModel):
    value: float
    weight: float
    contribution: float
    source: str
    evidence: list[str]


class DraftPick(Recommendation):
    score: float
    breakdown: dict[str, Component]


class DraftRecommendations(BaseModel):
    rules_version: str
    patch: Literal["7.42a"]
    data_version: str
    method: Literal["draft_score", "win_rate"]
    recommendations: list[DraftPick | Recommendation]
