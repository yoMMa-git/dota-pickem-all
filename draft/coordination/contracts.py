from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from draft.results import DraftPick


class AgentContext(BaseModel):
    draft: dict
    version: str
    eligible: list[str]
    ranking: list[DraftPick]


class Evidence(BaseModel):
    id: str
    hero: str
    related: list[str]
    source: str
    version: str
    tool: str
    sample: int | None = None
    text: str
    value: float | None = None
    available: bool = True


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hero: str
    references: list[str] = Field(min_length=1, max_length=6)
    target: str = ""
    risks: list[str] = Field(default_factory=list, max_length=3)


class AgentMessage(BaseModel):
    id: str
    kind: Literal[
        "PROPOSAL", "EVIDENCE", "REQUEST", "OBJECTION", "REVISION", "DECISION"
    ]
    sender: str
    recipient: str
    parent: str | None = None
    choice: Choice


class AgentTrace(BaseModel):
    agent: str
    elapsed_ms: float = 0
    tokens: int | None = None
    requests: int = 0
    actions: list[str] = []
    requested_tools: list[str] = []
    error: str | None = None


class AgentResult(BaseModel):
    agent: str
    status: Literal["ok", "unknown", "error"]
    candidates: list[Choice] = []
    arguments: list[str] = []
    risks: list[str] = []
    confidence: float | None = Field(None, ge=0, le=1)
    trace: AgentTrace


class DraftMemory(BaseModel):
    context: AgentContext
    facts: dict[str, Evidence] = {}
    messages: list[AgentMessage] = []
    results: list[AgentResult] = []
    decision: list[str] = []

    def publish(self, result, kind, recipient="all"):
        for choice in result.candidates:
            parent = None
            if kind in ("OBJECTION", "REVISION", "REQUEST"):
                if kind == "REVISION":
                    parent = next(
                        m.parent
                        for m in self.messages
                        if m.kind == "REQUEST" and m.recipient == result.agent
                    )
                else:
                    parent = next(
                        m.id
                        for m in self.messages
                        if m.kind == "PROPOSAL"
                        and m.sender == (choice.target or result.agent)
                        and m.choice.hero == choice.hero
                    )
            self.messages.append(
                AgentMessage(
                    id=f"m{len(self.messages) + 1}",
                    kind=kind,
                    sender=result.agent,
                    recipient=choice.target or recipient,
                    parent=parent,
                    choice=choice,
                )
            )
