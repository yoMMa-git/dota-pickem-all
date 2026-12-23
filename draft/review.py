"""Two independent tool-using reviewers over evidence from a single draft."""
import json
from draft.coordination.models import DraftMemory
from draft.llm.client import LLMClient, Settings, settings

import httpx
from pydantic import BaseModel, Field

from draft.agents.items import facts


class Explanation(BaseModel):
    hero: str
    text: str = Field(min_length=1, max_length=750)
    references: list[str] = Field(min_length=1)


class Review(BaseModel):
    agent: str
    mode: str
    calls: list[str]
    findings: list[str]
    citations: dict[str, str] = Field(default_factory=dict)
    explanations: list[Explanation] = Field(default_factory=list)


async def review_agent(client, cfg, agent, tools, context):
    fallback = [fact for facts in tools.values() for fact in facts]
    final = agent == "Финальный агент"
    calls = []
    mode = "rules"
    if cfg.get("LLM_MODEL") and cfg.get("LLM_BASE_URL"):
        runtime = LLMClient(Settings(base_url=cfg["LLM_BASE_URL"], model=cfg["LLM_MODEL"],
                                     api_key=cfg.get("LLM_API_KEY", "")))
        memory = DraftMemory()
        mode = "rules_after_model_error"
        instruction = (
            'Для каждого финалиста дай краткий вывод по-русски: основание пика, риск и покупка '
            'при наличии фактов. Сохрани порядок. Используй только сведения из вызванных инструментов. '
            'Верни JSON-массив объектов {"hero":"id", "text":"вывод", "references":["ID факта"]}.'
            if final else "Верни JSON-массив идентификаторов фактов покупок по каждому финалисту."
        )
        messages = [
            {"role": "system", "content": f"Ты {agent}. Запрашивай факты инструментами. " + instruction},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ]
        schema = [{"type": "function", "function": {"name": name, "description": name,
                   "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}
                  for name in tools]
        evidence = {}
        try:
            for step in range(4):
                payload = {"model": cfg["LLM_MODEL"], "messages": messages, "tools": schema,
                           "tool_choice": "none" if step == 3 else "auto"}
                body = await runtime.request(client, memory, agent, "chat/completions", payload)
                msg = body["choices"][0]["message"]
                messages.append(msg)
                if not msg.get("tool_calls"):
                    ids = json.loads(msg["content"])
                    if final:
                        explanations = [Explanation.model_validate(row) for row in ids]
                        if [row.hero for row in explanations] != context["finalists"]:
                            break
                        if any(not evidence.get(ref, "").startswith(row.hero + " · ")
                               for row in explanations for ref in row.references):
                            break
                        references = dict.fromkeys(ref for row in explanations for ref in row.references)
                        return Review(agent=agent, mode="llm", calls=calls, explanations=explanations,
                                      findings=[evidence[ref] for ref in references],
                                      citations={ref: evidence[ref] for ref in references})
                    if isinstance(ids, list) and ids and all(isinstance(k, str) and k in evidence for k in ids):
                        return Review(agent=agent, mode="llm", calls=calls,
                                      findings=[evidence[k] for k in dict.fromkeys(ids)])
                    break
                for call in msg["tool_calls"]:
                    name = call["function"]["name"]
                    if name not in tools or json.loads(call["function"].get("arguments", "{}")) != {}:
                        raise ValueError("invalid_tool_call")
                    facts = {f"{name}_{i}": fact for i, fact in enumerate(tools[name])}
                    calls.append(name)
                    evidence.update(facts)
                    messages.append({"role":"tool", "tool_call_id":call["id"],
                                     "content":json.dumps(facts, ensure_ascii=False)})
        except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
            pass
    return Review(agent=agent, mode=mode, calls=calls, findings=fallback)


async def analyze(draft, ranking, builds, *, local_only=False):
    picks = ranking.recommendations
    if not picks:
        return []
    evidence = {}
    items = []
    for pick in picks:
        for factor, part in pick.breakdown.items():
            evidence.setdefault("inspect_" + factor, []).extend(
                f"{pick.hero} · {part.source} · вес {part.weight:.1%}, оценка {part.value:.3f} · {fact}" for fact in part.evidence)
        items.extend(facts(pick.hero, builds[pick.hero]))
    context = {"draft": draft.model_dump(), "finalists": [p.hero for p in picks]}
    if local_only:
        return [Review(agent="Советник по предметам", mode="rules", calls=[], findings=items),
                Review(agent="Финальный агент", mode="rules", calls=[],
                       findings=[f for values in evidence.values() for f in values] + items)]
    cfg = settings()
    async with httpx.AsyncClient(timeout=15) as client:
        item_review = await review_agent(client, cfg, "Советник по предметам",
                                         {"inspect_purchases_and_rules": items}, context)
        evidence["inspect_item_advice"] = item_review.findings
        final = await review_agent(client, cfg, "Финальный агент", evidence, context)
        return [item_review, final]
