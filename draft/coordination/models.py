from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(StrictModel):
    id: str
    hero: str
    tool: str
    source: str
    version: str
    text: str
    sample: int | None = None
    kind: Literal["support", "risk", "context", "unknown"]


class Proposal(StrictModel):
    hero: str
    facts: list[str] = Field(min_length=1, max_length=6)
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    target: str | None = None


class ProposalBatch(StrictModel):
    proposals: list[Proposal] = Field(max_length=3)


class AgentResult(StrictModel):
    agent: str
    task: str
    status: Literal["ok", "abstained", "cancelled", "rejected"] = "cancelled"
    proposals: list[Proposal] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    reason: str | None = None


class AgentMessage(StrictModel):
    id: str
    type: Literal["PROPOSAL", "EVIDENCE", "REQUEST", "OBJECTION", "REVISION", "DECISION"]
    sender: str
    recipient: str
    hero: str
    facts: list[str]
    target: str | None = None
    confidence: float | None = None


class AgentContext(StrictModel):
    task: str
    draft: dict
    candidates: list[str]
    scores: dict[str, float]
    messages: list[AgentMessage]
    facts: list[Evidence]


@dataclass
class DraftMemory:
    request_id: str = field(default_factory=lambda: uuid4().hex)
    facts: dict[str, Evidence] = field(default_factory=dict)
    messages: list[AgentMessage] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    agents: list[AgentResult] = field(default_factory=list)
    published: set[str] = field(default_factory=set)

    def send(self, kind, sender, recipient, hero, facts, target=None, confidence=None):
        msg = AgentMessage(id=f"m{len(self.messages) + 1}", type=kind, sender=sender,
                           recipient=recipient, hero=hero, facts=facts,
                           target=target, confidence=confidence)
        self.messages.append(msg)
        if kind in {"PROPOSAL", "OBJECTION", "REVISION", "DECISION"}:
            self.published.update(facts)
        return msg
