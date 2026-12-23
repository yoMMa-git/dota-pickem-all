import asyncio
import json
from weakref import WeakKeyDictionary

import httpx

_limits = WeakKeyDictionary()


class LLMClient:
    def __init__(self, cfg, transport=None):
        self.cfg = cfg
        self.limit = _limits.setdefault(
            asyncio.get_running_loop(), asyncio.Semaphore(cfg.parallel)
        )
        headers = (
            {"Authorization": "Bearer " + cfg.key.get_secret_value()} if cfg.key else {}
        )
        self.http = httpx.AsyncClient(
            headers=headers, transport=transport, timeout=cfg.seconds, trust_env=False
        )

    async def ask(self, instruction, context, schemas, invoke, trace):
        messages = [
            dict(role="system", content=instruction),
            dict(role="user", content=json.dumps(context, ensure_ascii=False)),
        ]
        for step in range(self.cfg.calls):
            body = dict(
                model=self.cfg.model,
                temperature=0,
                messages=messages,
                tools=schemas,
                tool_choice="none" if step == self.cfg.calls - 1 else "auto",
            )
            if self.cfg.model.startswith(("muse-glimmer", "draft-study-742a")):
                body["reasoning_effort"] = "none"
            if self.cfg.model == "qwen2.5:3b":
                # Ограничиваем ответ маленькой модели опубликованными вариантами.
                options = context.get("options", {})
                if not options:
                    return []
                exact = trace.agent in (
                    "SingleAgent",
                    "ArbiterAgent",
                    "ItemAgent",
                    "ExplanationAgent",
                )
                limit = context["limit"]
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "choices",
                        "strict": True,
                        "schema": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(options)},
                            "minItems": limit if exact else 0,
                            "maxItems": limit,
                        },
                    },
                }
                body["max_tokens"] = 120
            async with self.limit:
                trace.requests += 1
                response = await self.http.post(
                    self.cfg.url.rstrip("/") + "/chat/completions", json=body
                )
            response.raise_for_status()
            data = response.json()
            if "usage" in data:
                trace.tokens = (trace.tokens or 0) + data["usage"]["total_tokens"]
            msg = data["choices"][0]["message"]
            if not msg.get("tool_calls"):
                rows = json.loads(
                    msg["content"].strip().removeprefix("```json").removesuffix("```")
                )
                if self.cfg.model == "qwen2.5:3b" and isinstance(rows, list):
                    heroes = [options[key][0] for key in rows]
                    if len(heroes) != len(set(heroes)) and step + 1 < self.cfg.calls:
                        messages.append(
                            dict(role="assistant", content=json.dumps(rows))
                        )
                        messages.append(
                            dict(
                                role="user",
                                content="Герои повторяются. Верни список с разными героями.",
                            )
                        )
                        continue
                return rows
            messages.append(
                dict(role="assistant", content=None, tool_calls=msg["tool_calls"])
            )
            for call in msg["tool_calls"]:
                fn = call["function"]
                facts = invoke(fn["name"], json.loads(fn["arguments"]))
                trace.requested_tools.append(fn["name"])
                messages.append(
                    dict(
                        role="tool",
                        tool_call_id=call["id"],
                        content=json.dumps(facts, ensure_ascii=False),
                    )
                )
        raise ValueError("budget")
