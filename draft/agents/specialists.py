import json
from typing import ClassVar

from draft.coordination.models import ProposalBatch
from draft.llm.client import ProviderError


def output_schema(context, visible, addressed, agent):
    fields = {"hero": {"type": "string", "enum": context.candidates},
              "facts": {"type": "array", "minItems": 1, "maxItems": 6,
                        "items": {"type": "string", **({"enum": list(visible)} if visible else {})}}}
    if addressed:
        if agent == "CriticAgent":
            targets = [m.id for m in context.messages if m.type == "PROPOSAL"]
        else:
            targets = [m.target for m in context.messages if m.type == "OBJECTION" and m.recipient == agent]
        fields["target"] = {"type": "string", "enum": targets}
    fields["confidence"] = {"type": "number", "minimum": 0, "maximum": 1}
    maximum = min(3, len(targets)) if context.task.startswith('Revise') else 3
    count = None
    if context.task.startswith("Rank exactly"):
        count = int(context.task.split()[2])
    if context.task.startswith("Cover all finalists"):
        count = len(context.candidates)
    variants = []
    for hero in context.candidates:
        ids = [f.id for f in visible.values() if f.hero == hero]
        if ids:
            props = {**fields, "hero": {"type": "string", "enum": [hero]},
                     "facts": {**fields["facts"], "items": {"type": "string", "enum": ids}}}
            if agent == "CriticAgent":
                links = [m.id for m in context.messages if m.type == "PROPOSAL" and m.hero == hero]
                if not links:
                    continue
                props["target"] = {"type": "string", "enum": links}
            variants.append({"type": "object", "properties": props, "required": list(props),
                             "additionalProperties": False})
    row = {"anyOf": variants} if variants else {"type": "object", "properties": fields,
                "required": list(fields), "additionalProperties": False}
    return {"type": "object", "properties": {"proposals": {"type": "array", "items": row, "maxItems": count or maximum, "minItems": count or 0}},
            "required": ["proposals"], "additionalProperties": False}


class BaseAgent:
    instruction: ClassVar[str]

    @property
    def name(self):
        return type(self).__name__

    async def run(self, llm, http, registry, context):
        memory = registry.memory
        system = (f"/no_think\nYou are {self.name}. {self.instruction} "
                  "First call one or more listed tools. With {} a tool inspects ALL candidates. "
                  "Then return structured JSON only. Cite exact fact IDs for the same hero. "
                  "Do not report private reasoning. Unknown evidence cannot support promotion.")
        messages = [{"role": "system", "content": system + " Your next response must call a function."},
                    {"role": "user", "content": context.model_dump_json(exclude_none=True, exclude={"facts"}) + "\nGather evidence using a tool now. /no_think"}]
        schema = registry.schemas(self.name, context.candidates)
        reply = await llm.chat(http, memory, self.name, messages, schema)
        calls = reply.get("tool_calls")
        if not isinstance(calls, list) or not 1 <= len(calls) <= 10:
            raise ProviderError("function_call_required")
        clean = []
        tool_messages = []
        visible = {}
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise ProviderError("invalid_tool_call")
            cid = call.get("id")
            function = call["function"]
            if not isinstance(cid, str) or not cid or any(c["id"] == cid for c in clean):
                raise ProviderError("invalid_tool_id")
            name = function.get("name")
            args = function.get("arguments")
            if not isinstance(name, str) or not isinstance(args, str):
                raise ProviderError("invalid_tool_arguments")
            facts = registry.execute(self.name, name, args, context.candidates)
            clean.append({"type": "function", "id": cid, "function": {"name": name, "arguments": args}})
            visible.update((f.id, f) for f in facts)
            rows = [f.model_dump(include={"id", "hero", "text", "kind", "sample"}, exclude_none=True) for f in facts]
            tool_messages.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(rows, ensure_ascii=False)})
        messages.append({"role": "assistant", "content": None, "tool_calls": clean})
        messages.extend(tool_messages)
        messages.append({"role": "user", "content":
            'Return {"proposals":[{"hero":"candidate_id","facts":["fact_id"]}]} now. '
            'Use at most three distinct heroes. Optional confidence 0..1. '
            'For objections include target (original proposal message ID); cite a risk for that hero. '
            'For revision include the original proposal ID as target. For other tasks omit target. '
            'Task: ' + context.task + '. Use each hero at most once. Candidates: ' + ", ".join(context.candidates) + '. /no_think'})
        if context.facts:
            shared = [{"id": f.id, "hero": f.hero, "text": f.text, "kind": f.kind}
                      for f in context.facts if f.id not in visible]
            if shared:
                messages[-1]["content"] += "\nPublished evidence: " + json.dumps(shared, ensure_ascii=False)
            visible.update((f.id, f) for f in context.facts)
        addressed = self.name == "CriticAgent" or context.task.startswith("Revise")
        if self.name == "ItemAgent":
            visible = {k: f for k, f in visible.items() if f.tool in {"get_item_build", "get_situational_items"}}
        reply = await llm.chat(http, memory, self.name, messages, schema, output_schema(context, visible, addressed, self.name))
        if not isinstance(reply.get("content"), str) or reply.get("tool_calls"):
            raise ProviderError("invalid_result")
        result = ProposalBatch.model_validate_json(reply["content"])
        heroes = [p.hero for p in result.proposals]
        if len(set(heroes)) != len(heroes) or not set(heroes) <= set(context.candidates):
            raise ProviderError("invalid_hero")
        for p in result.proposals:
            if p.target and not addressed:
                raise ProviderError("unexpected_target")
            if any(ref not in visible or visible[ref].hero != p.hero for ref in p.facts):
                raise ProviderError("invalid_citation")
        return result


class MetaAgent(BaseAgent):
    instruction = "Propose up to three picks by role win rate, sample size, period and role fit."


class SynergyAgent(BaseAgent):
    instruction = "Propose up to three picks with allied pair statistics and verified ability combinations."


class CounterpickAgent(BaseAgent):
    instruction = "Propose up to three picks by enemy matchup, lane, interactions and risks."


class StrategyAgent(BaseAgent):
    instruction = "Propose up to three picks addressing gaps in the allied composition using verified coverage."


class CriticAgent(BaseAgent):
    instruction = ("Review published proposals. Object only to a concrete proposal using a fact of kind risk "
                   "for that hero. Include its message ID in target. If none are justified return an empty list.")


class ArbiterAgent(BaseAgent):
    instruction = ("Return exactly the requested number of ranked finalists. Compare baseline scores, "
                   "proposals, objections and revisions. Promote only picks with affirmative evidence "
                   "and an active specialist endorsement if specialists participated.")


class ItemAgent(BaseAgent):
    instruction = ("For EACH finalist in order select facts for suitable purchases from available tools. "
                   "Consider role, enemies and conditions. Preserve finalist order.")


class ExplanationAgent(BaseAgent):
    instruction = ("For EACH finalist in order select published Russian facts explaining the decision, "
                   "risk and purchase. The server renders your selection verbatim. Preserve finalist order.")
