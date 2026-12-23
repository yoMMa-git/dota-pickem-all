import asyncio
import logging
from time import monotonic

from draft.agents import items
from draft.agents.specialists import (ArbiterAgent, CounterpickAgent, CriticAgent, ExplanationAgent,
                                     ItemAgent, MetaAgent, StrategyAgent, SynergyAgent)
from draft.coordination.models import AgentContext, AgentResult, DraftMemory, Evidence
from draft.llm.client import ProviderError
from draft.orchestrator import recommend
from draft.review import Explanation, Review, analyze
from draft.tools.registry import ToolRegistry

SPECIALISTS = (MetaAgent, SynergyAgent, CounterpickAgent, StrategyAgent)
logger = logging.getLogger(__name__)


class AgentCoordinator:
    def __init__(self, client, draft, snapshot, lane_records):
        self.started = monotonic()
        self.client = client
        self.draft = draft
        self.memory = DraftMemory()
        self.ranking = recommend(draft, snapshot, lane_records, limit=client.config.candidates)
        self.picks = {p.hero: p for p in self.ranking.recommendations}
        self.registry = ToolRegistry(draft, self.ranking.recommendations, snapshot, lane_records, self.memory)
        self.initial = list(self.picks)[:client.config.finalists]
        self.final = self.initial
        self.mode = "rules"
        self.reason = None
        self.reviews = {}

    def context(self, task, candidates, shared):
        memory = self.memory
        messages = [m for m in memory.messages if m.type not in {"REQUEST", "EVIDENCE"} or m.sender == "ItemAgent"] if shared else []
        ids = {ref for m in messages for ref in m.facts}
        return AgentContext(task=task, draft=self.draft.model_dump(), candidates=candidates,
                            scores={h: self.picks[h].score for h in candidates},
                            messages=messages, facts=[f for f in memory.facts.values() if f.id in ids])

    async def invoke(self, http, agent, context, check=None):
        trace = AgentResult(agent=agent.name, task=context.task)
        self.memory.agents.append(trace)
        try:
            result = await agent.run(self.client, http, self.registry, context)
            if check:
                check(result)
            trace.status = "ok" if result.proposals else "abstained"
            trace.proposals = result.proposals
            trace.evidence = list(dict.fromkeys(f for p in result.proposals for f in p.facts))
            trace.risks = [f for f in trace.evidence if self.memory.facts[f].kind == "risk"]
            return result
        except (ValueError, TypeError) as exc:
            code = str(exc) if isinstance(exc, ProviderError) else "invalid_structured_result"
            trace.status = "rejected"
            trace.reason = code
            logger.info("agent rejected request=%s agent=%s reason=%s", self.memory.request_id, agent.name, code)
            return None

    def publish(self, kind, sender, recipient, rows):
        return [self.memory.send(kind, sender, recipient, p.hero, p.facts, p.target, p.confidence) for p in rows]

    async def deliberate(self, http):
        candidates = list(self.picks)
        context = self.context("Independent proposals", candidates, False)
        results = await asyncio.gather(*(self.invoke(http, role(), context) for role in SPECIALISTS))
        proposals = {}
        for role, result in zip(SPECIALISTS, results):
            if result:
                for m in self.publish("PROPOSAL", role.__name__, "CriticAgent", result.proposals):
                    proposals[m.id] = m
        if not proposals:
            raise ProviderError("no_specialist_proposals")

        def validate_objections(result):
            for p in result.proposals:
                origin = proposals.get(p.target)
                if not origin or origin.hero != p.hero or not any(self.memory.facts[f].kind == "risk" for f in p.facts):
                    raise ProviderError("unconfirmed_objection")

        critic = await self.invoke(http, CriticAgent(), self.context("Review proposals", candidates, True),
                                   validate_objections)
        objections = {}
        if critic:
            for p in critic.proposals:
                owner = proposals[p.target].sender
                self.publish("OBJECTION", "CriticAgent", owner, [p])
                objections.setdefault(owner, []).append(p.target)
        active = dict(proposals)
        if self.client.config.revisions:
            for role in SPECIALISTS:
                targets = objections.get(role.__name__)
                if not targets:
                    continue

                def validate_revision(result):
                    links = [p.target for p in result.proposals]
                    if any(link not in targets for link in links) or len(set(links)) != len(links):
                        raise ProviderError("invalid_revision")

                revised = await self.invoke(http, role(), self.context(
                    "Revise addressed proposals " + ", ".join(targets), candidates, True), validate_revision)
                if revised:
                    for m in self.publish("REVISION", role.__name__, "ArbiterAgent", revised.proposals):
                        active.pop(m.target)
                        active[m.id] = m
        return {m.hero for m in active.values()}

    async def decide(self, http, mode):
        await self.client.check_model(http, self.memory)
        active = await self.deliberate(http) if mode == "multi_agent" else None
        size = len(self.initial)

        def validate(result):
            if len(result.proposals) != size:
                raise ProviderError("invalid_finalist_count")
            for pos, p in enumerate(result.proposals):
                if p.hero != self.initial[pos]:
                    if active is not None and p.hero not in active:
                        raise ProviderError("unendorsed_change")
                    if not any(self.memory.facts[f].kind == "support" for f in p.facts):
                        raise ProviderError("unsupported_change")

        task = f"Rank exactly {size} finalists"
        decision = await self.invoke(http, ArbiterAgent(), self.context(task, list(self.picks), True), validate)
        if decision is None:
            raise ProviderError(self.memory.agents[-1].reason)
        self.publish("DECISION", "ArbiterAgent", "coordinator", decision.proposals)
        finalists = [p.hero for p in decision.proposals]
        if mode == "multi_agent":
            await self.finish(http, finalists)
        self.final = finalists
        self.mode = mode

    async def finish(self, http, finalists):
        def validate(result):
            if [p.hero for p in result.proposals] != finalists:
                raise ProviderError("finalist_order")
            if isinstance(agent, ItemAgent) and any(self.memory.facts[f].tool not in
                    {"get_item_build", "get_situational_items"} for p in result.proposals for f in p.facts):
                raise ProviderError("invalid_item_reference")

        for agent, label in ((ItemAgent(), "Советник по предметам"), (ExplanationAgent(), "Финальный агент")):
            result = await self.invoke(http, agent, self.context("Cover all finalists in order", finalists, isinstance(agent, ExplanationAgent)), validate)
            if result:
                recipient = "ExplanationAgent" if isinstance(agent, ItemAgent) else "coordinator"
                messages = self.publish("EVIDENCE", agent.name, recipient, result.proposals)
                for msg in messages:
                    self.memory.published.update(msg.facts)
                citations = {ref: self.memory.facts[ref].text for p in result.proposals for ref in p.facts}
                self.reviews[label] = Review(agent=label, mode="llm",
                    calls=[c["tool"] for c in self.memory.tools if c["agent"] == agent.name],
                    findings=list(citations.values()), citations=citations, explanations=[
                        Explanation(hero=p.hero, text=" ".join(citations[f] for f in p.facts)[:750],
                                    references=p.facts) for p in result.proposals])

    def cite_local_reviews(self, reviews, builds):
        references = {}
        for review in reviews:
            if review.mode != "rules":
                continue
            for line in review.findings:
                if line not in references:
                    hero, _, detail = line.partition(" · ")
                    source, separator, _ = detail.partition(" · вес ")
                    if separator:
                        origin = "local_score"
                    else:
                        build = builds[hero]
                        source = next((o["source"] for o in build["alternatives"]
                                       if detail.startswith(o["name"] + " ")), build["source"])
                        origin = "local_items"
                    fid = f"f{len(self.memory.facts) + 1}"
                    kind = "risk" if "Риск ·" in line or "поправка -" in line else "context"
                    self.memory.facts[fid] = Evidence(id=fid, hero=hero, source=source, version=self.ranking.data_version,
                                                     tool=origin, text=detail, kind=kind)
                    references[line] = fid
                review.citations[references[line]] = line

    async def run(self):
        mode = self.draft.analysis_mode
        if self.initial and self.draft.method == "draft_score" and mode != "rules":
            if self.client.config.enabled:
                try:
                    async with asyncio.timeout(self.client.config.total_budget), self.client.session() as http:
                        await self.decide(http, "multi_agent" if mode == "auto" else mode)
                except TimeoutError:
                    self.reason = "total_budget_exceeded"
                except ProviderError as exc:
                    self.reason = str(exc)
            else:
                self.reason = "model_not_configured"
        ranking = self.ranking.model_copy(update={"recommendations": [
            self.picks[h].model_copy(update={"rank": i}) for i, h in enumerate(self.final, 1)]})
        builds = {h: items.build(h, self.draft) for h in self.final} if self.draft.method == "draft_score" else {}
        reviews = await analyze(self.draft, ranking, builds, local_only=True) if builds else []
        if self.mode == "multi_agent":
            reviews = [self.reviews.get(r.agent, r) for r in reviews]
        self.cite_local_reviews(reviews, builds)
        tokens = [c["tokens"] for c in self.memory.calls if c["tokens"] is not None]
        return {**ranking.model_dump(), "reviews": reviews, "builds": builds,
                "initial_ranking": self.ranking.model_dump()["recommendations"], "final_top3": self.final,
                "actual_mode": self.mode, "fallback_reason": self.reason,
                "request_id": self.memory.request_id, "tool_calls": self.memory.tools,
                "model_calls": self.memory.calls, "agents": self.memory.agents,
                "messages": self.memory.messages, "facts": self.memory.facts,
                "proposals": [m for m in self.memory.messages if m.type == "PROPOSAL"],
                "objections": [m for m in self.memory.messages if m.type == "OBJECTION"],
                "revisions": [m for m in self.memory.messages if m.type == "REVISION"],
                "arbiter_decision": [m for m in self.memory.messages if m.type == "DECISION"],
                "rank_changes": {h: {"initial": p.rank, "final": self.final.index(h) + 1 if h in self.final else None}
                                 for h, p in self.picks.items()},
                "duration_ms": round((monotonic() - self.started) * 1000), "tokens": sum(tokens) if tokens else None}
