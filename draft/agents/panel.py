import json
import logging
from time import perf_counter

from draft.agents.base import BaseAgent
from draft.coordination.contracts import AgentResult, AgentTrace, Choice
from draft.tools import TOOLS

SPECIALISTS = {
    "MetaAgent": ("Оцени силу на позиции и размер выборки.", "meta role"),
    "SynergyAgent": ("Выбери лучшие пары с союзниками.", "synergy"),
    "CounterpickAgent": (
        "Учти противников, линию, механики и риски.",
        "counter lane mechanics",
    ),
    "StrategyAgent": (
        "Закрой пробелы состава, учитывай контроль, урон, ресурсы и стадии лишь при наличии данных.",
        "team gaps",
    ),
}
ALL = "meta role synergy counter lane mechanics team gaps"
ROLES = {
    **SPECIALISTS,
    "CriticAgent": (
        "Найди самое слабое предложение, проверь отрицательную поправку или риск. Возражай только при подтвержденном риске, укажи ровно одно возражение. Строка [герой, ID факта риска, имя автора предложения]. Без возражений верни [].",
        ALL,
    ),
    "ArbiterAgent": (
        "Сопоставь оценки, возражения и пересмотры. Учитывай исходный порядок. Для перестановки выбери решающий факт.",
        ALL,
    ),
    "ItemAgent": (
        "Подбери покупки по позиции и угрозам, учитывай имеющиеся ответы.",
        "stages alternatives",
    ),
    "ExplanationAgent": (
        "Выбери главные основания пика и покупки по порядку финалистов.",
        ALL + " stages alternatives",
    ),
    "SingleAgent": (
        "Самостоятельно оцени роль, союзников, угрозы и потребности команды.",
        ALL,
    ),
}


class PanelAgent(BaseAgent):
    def __init__(self, name, limit):
        self.name = name
        self.limit = limit

    async def run(self, memory, client, registry, *, revision=False):
        start = perf_counter()
        name = self.name
        trace = AgentTrace(agent=name)
        instruction, fields = ROLES[name]
        allowed = fields.split()
        if (name not in SPECIALISTS and name != "ItemAgent") or revision:
            allowed.append("messages")
        heroes = memory.decision or list(registry.picks)
        visible = {}

        def invoke(tool, args):
            if args["hero"] not in heroes:
                raise ValueError
            facts = registry.call(allowed, tool, args)
            trace.actions.append(tool + "(" + args["hero"] + ")")
            visible.update({f.id: f for f in facts if f.available})
            return [f.model_dump() for f in facts]

        try:
            for h in heroes:
                for tool, field in TOOLS.items():
                    if field in allowed and (field != "messages" or memory.messages):
                        invoke(tool, {"hero": h})
            context = dict(
                draft=memory.context.draft,
                ranking={h: round(registry.picks[h].score, 4) for h in heroes},
                facts={
                    k: [f.hero, TOOLS[f.tool], f.text[:240]] for k, f in visible.items()
                },
                messages=[
                    [m.kind, m.sender, m.recipient, m.choice.hero, m.choice.references]
                    for m in memory.messages
                ],
            )
            prompt = f"Ты {name}. {instruction} Верни только JSON массив до {self.limit} строк. Используй ID вида f1 только для соответствующего героя. Данные уже в facts. Если достаточно, сразу ответь без вызовов. Не добавляй комментарии. "
            if name != "CriticAgent":
                prompt += ' Верни плоский JSON-массив строк ID фактов, например ["f1","f3"]. Один факт на героя. Имена героев не выводи.'
            if name in ("ArbiterAgent", "SingleAgent"):
                prompt += (
                    f" Обязательно ровно {self.limit} героев в порядке предпочтения."
                )
            if name == "SynergyAgent":
                prompt += " Бери только ID, у которых первый элемент facts совпадает с героем, а поправка положительна."
            if memory.decision:
                prompt += " Сохрани порядок и состав ranking."
            if revision:
                prompt += (
                    " Пересмотри предложение с учётом адресованных тебе возражений."
                )
            options = {}
            if client.cfg.model == "qwen2.5:3b":
                if name == "CriticAgent":
                    for msg in memory.messages:
                        for f in visible.values():
                            if msg.kind != "PROPOSAL" or f.hero != msg.choice.hero:
                                continue
                            if "Риск" in f.text or (
                                f.tool
                                in {
                                    "get_counter_stats",
                                    "get_synergies",
                                    "get_lane_matchup",
                                }
                                and f.value is not None
                                and f.value < 0.5
                            ):
                                options[msg.id + "-" + f.id] = [
                                    f.hero,
                                    f.id,
                                    msg.sender,
                                ]
                    prompt = "Ты CriticAgent. Из options выбери ID одного обоснованного возражения к предложению или верни []. Ответ — массив строк. Значения — герой, факт, автор."
                else:
                    options = {
                        f.hero + "/" + ref: [f.hero, ref]
                        for ref, f in visible.items()
                        if not (
                            name == "SynergyAgent"
                            and f.value is not None
                            and f.value <= 0.5
                        )
                    }
                    prompt = prompt.replace(
                        'Верни плоский JSON-массив строк ID фактов, например ["f1","f3"]. Один факт на героя. Имена героев не выводи.',
                        "Выбери ключи options в формате герой/факт. Каждый герой может встречаться лишь один раз.",
                    )
                    if revision:
                        prompt += " Если возражение подтверждено, замени спорного героя другим кандидатом."
                    if name == "ArbiterAgent":
                        prompt += " При наличии REVISION учитывай обновлённое предложение вместо исходного."
                context.update(
                    options=options, limit=1 if name == "CriticAgent" else self.limit
                )
            rows = (
                await client.ask(
                    prompt, context, registry.schemas(allowed), invoke, trace
                )
                if visible
                else []
            )
            if not isinstance(rows, list) or len(rows) > self.limit:
                raise ValueError
            if options:
                rows = [options[ref] for ref in rows]
            choices = []
            for row in rows:
                if isinstance(row, str) and name != "CriticAgent":
                    row = [visible[row].hero, row]
                if not isinstance(row, list) or len(row) != (
                    3 if name == "CriticAgent" else 2
                ):
                    raise ValueError
                hero, ref, *target = row
                if hero not in heroes or visible[ref].hero != hero:
                    raise ValueError
                if target and not any(
                    m.kind == "PROPOSAL"
                    and m.sender == target[0]
                    and m.choice.hero == hero
                    for m in memory.messages
                ):
                    raise ValueError
                choices.append(
                    Choice(
                        hero=hero, references=[ref], target=target[0] if target else ""
                    )
                )
            selected = [c.hero for c in choices]
            if name != "CriticAgent" and len(set(selected)) != len(selected):
                raise ValueError
            if name in ("ArbiterAgent", "SingleAgent") and len(rows) != self.limit:
                raise ValueError
            if memory.decision:
                if set(selected) != set(heroes):
                    raise ValueError
                choices.sort(key=lambda c: heroes.index(c.hero))
            texts = [visible[c.references[0]].text for c in choices]
            # Покрытие данных для выбранных героев, со сглаживанием малых выборок.
            support = []
            for choice in choices:
                f = visible[choice.references[0]]
                coverage = len(
                    {
                        v.tool
                        for v in visible.values()
                        if v.hero == choice.hero and TOOLS[v.tool] in fields.split()
                    }
                ) / len(fields.split())
                support.append(
                    coverage
                    * (f.sample / (f.sample + 50) if f.sample is not None else 1)
                )
            return AgentResult(
                confidence=round(sum(support) / len(support), 3) if support else None,
                agent=name,
                status="ok" if choices or name == "CriticAgent" else "unknown",
                candidates=choices,
                arguments=texts,
                risks=texts
                if name == "CriticAgent"
                else [s for s in texts if "Риск" in s],
                trace=trace,
            )
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            trace.error = "invalid_response"
        except Exception as exc:
            trace.error = type(exc).__name__
        finally:
            trace.elapsed_ms = round((perf_counter() - start) * 1000, 2)
            logging.getLogger("uvicorn.error").info(
                json.dumps(
                    dict(
                        request_id=registry.request_id,
                        **trace.model_dump(exclude={"actions"}),
                    )
                )
            )
        return AgentResult(agent=name, status="error", trace=trace)
