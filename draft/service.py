import asyncio
import json
import logging
import uuid
from time import perf_counter

from draft.agents import items, lanes
from draft.agents.strategy import team
from draft.config import Config
from draft.coordination.contracts import AgentContext, DraftMemory
from draft.coordination.coordinator import AgentCoordinator
from draft.orchestrator import recommend
from draft.review import Explanation, analyze
from draft.tools import ToolRegistry


async def process(draft, data, records, cfg=None, disabled="", transport=None):
    start = perf_counter()
    cfg = cfg or Config.load()
    ranking = recommend(draft, data, records["pairs"], limit=None)
    score = draft.method == "draft_score"
    initial = ranking.recommendations[: cfg.candidates] if score else []
    mode = getattr(draft, "analysis_mode", "auto") if score and initial else "rules"
    memory = DraftMemory(
        context=AgentContext(
            draft=draft.model_dump(),
            version=data["data_version"],
            eligible=[p.hero for p in ranking.recommendations] if score else [],
            ranking=initial,
        )
    )
    registry = ToolRegistry(memory, draft, data)
    registry.request_id = uuid.uuid4().hex
    fallback = None
    if mode != "rules":
        if not cfg.enabled:
            fallback = "model_not_configured"
        else:
            if mode == "auto":
                mode = "multi_agent"
            try:
                async with asyncio.timeout_at(
                    asyncio.get_running_loop().time()
                    + cfg.seconds
                    - (perf_counter() - start)
                ):
                    fallback = await AgentCoordinator(
                        cfg, registry, disabled, transport
                    ).run(mode)
            except TimeoutError:
                fallback = "timeout"
    if fallback:
        mode = "rules"
        memory.decision = []
    picks = ranking.recommendations[: cfg.finalists if score else 3]
    if memory.decision:
        picks = [
            registry.picks[h].model_copy(update={"rank": i})
            for i, h in enumerate(memory.decision, 1)
        ]
    ranking.recommendations = picks
    builds = {p.hero: items.build(p.hero, draft) for p in picks} if score else {}
    reviews = await analyze(draft, ranking, builds, local=True) if builds else []
    if memory.decision:
        for r in memory.results:
            if r.agent in ("ItemAgent", "ExplanationAgent") and r.status == "ok":
                review = reviews[int(r.agent == "ExplanationAgent")]
                review.mode = "llm"
                review.calls = r.trace.actions
                review.citations = {
                    i: memory.facts[i].text for c in r.candidates for i in c.references
                }
                review.explanations = [
                    Explanation(
                        hero=c.hero,
                        text=review.citations[c.references[0]][:750],
                        references=c.references,
                    )
                    for c in r.candidates
                ]
    positions = {p.hero: p.rank for p in picks}
    changes = [
        dict(hero=p.hero, before=p.rank, after=positions.get(p.hero))
        for p in initial
        if p.rank != positions.get(p.hero)
        and (p.rank <= len(picks) or p.hero in positions)
    ]
    reason = (
        None
        if picks
        else (
            "Команда заполнена"
            if len(draft.allies) == 5
            else "Позиция занята"
            if draft.target_role in draft.ally_positions
            else "Нет доступных героев"
        )
    )
    elapsed = round((perf_counter() - start) * 1000, 2)
    logging.getLogger("uvicorn.error").info(
        json.dumps(
            dict(
                request_id=registry.request_id,
                elapsed_ms=elapsed,
                mode=mode,
                fallback=fallback,
            )
        )
    )
    rationale = {}
    for pick in picks if score else []:
        risks = []
        for key, part in pick.breakdown.items():
            if key == "mechanics":
                risks.extend(t for t in part.evidence if t.startswith("Риск"))
            elif key in ("synergy", "counter", "lane") and part.value < 0.5:
                risks.append(
                    {
                        "synergy": "Союзные пары ниже ожиданий",
                        "counter": "Поправка против соперников отрицательная",
                        "lane": "Оценка линии ниже 50%",
                    }[key]
                )
        decision = next(
            (
                m
                for m in memory.messages
                if memory.decision
                and m.kind == "DECISION"
                and m.choice.hero == pick.hero
            ),
            None,
        )
        reason_text = (
            memory.facts[decision.choice.references[0]].text
            if decision
            else pick.breakdown["meta"].evidence[0]
        )
        rationale[pick.hero] = dict(
            reason=reason_text,
            risks=risks,
            alternatives=[
                o["name"] + " — " + o["condition"]
                for o in builds[pick.hero]["alternatives"][:2]
            ],
        )
    alternatives = []
    if memory.decision:
        for p in initial:
            proposals = [
                m
                for m in memory.messages
                if m.choice.hero == p.hero and m.kind in {"PROPOSAL", "REVISION"}
            ]
            if p.hero in positions or (p.rank > len(picks) and not proposals):
                continue
            objections = [
                memory.facts[m.choice.references[0]].text
                for m in memory.messages
                if m.kind == "OBJECTION" and m.choice.hero == p.hero
            ]
            replacement = next(
                (x for x in picks if registry.picks[x.hero].rank > len(picks)),
                picks[-1],
            )
            alternatives.append(
                dict(
                    hero=p.hero,
                    rank=p.rank,
                    proposed_by=list(dict.fromkeys(m.sender for m in proposals)),
                    objections=objections,
                    selected=replacement.hero,
                    reason=rationale[replacement.hero]["reason"],
                )
            )
    return dict(
        rejected=alternatives,
        rationale=rationale,
        **ranking.model_dump(),
        reviews=reviews,
        builds=builds,
        lanes=lanes.report(draft, records["pairs"]),
        lane_week=records["week"],
        preliminary=initial,
        actual_mode=mode,
        fallback=fallback,
        reason=reason,
        agents=memory.results,
        messages=memory.messages,
        facts=memory.facts,
        changes=changes,
        team=team(draft.allies, data["data_version"]),
        request_id=registry.request_id,
        elapsed_ms=elapsed,
    )
