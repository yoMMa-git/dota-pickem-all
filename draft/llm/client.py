import asyncio
from collections import deque
import json
import logging
from pathlib import Path
from time import monotonic
import os

import httpx
from pydantic import BaseModel, Field, SecretStr

logger = logging.getLogger(__name__)


class Settings(BaseModel):
    base_url: str = ""
    model: str = ""
    api_key: SecretStr = SecretStr("")
    timeout: float = Field(default=45, gt=0, le=600)
    concurrency: int = Field(default=2, ge=1, le=16)
    json_schema: bool = True
    requests_per_minute: int = Field(default=120, ge=1, le=10000)
    max_agent_calls: int = Field(default=4, ge=2, le=4)
    total_budget: float = Field(default=45, gt=0, le=1800)
    candidates: int = Field(default=10, ge=1, le=10)
    finalists: int = Field(default=3, ge=1, le=3)
    revisions: int = Field(default=1, ge=0, le=1)

    @property
    def enabled(self):
        return bool(self.model and self.base_url)


def settings():
    root = Path(__file__).resolve().parents[2]
    values = {}
    for path in (root / "env", root / ".env"):
        if path.is_file():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, sep, value = line.strip().removeprefix("export ").partition("=")
                if sep and key.startswith("LLM_"):
                    values[key.strip()] = value.strip().strip("\"'")
    return {**values, **os.environ}


def configuration():
    env = settings()
    names = {"concurrency": "MAX_CONCURRENCY", "candidates": "MAX_CANDIDATES",
             "finalists": "MAX_FINALISTS", "revisions": "REVISION_ROUNDS"}
    values = {}
    for field in Settings.model_fields:
        value = env.get("LLM_" + names.get(field, field.upper()))
        if value:
            values[field] = value
    return Settings(**values)


class ProviderError(ValueError):
    pass


class LLMClient:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport
        self.recent = deque()
        self.slots = asyncio.Semaphore(config.concurrency)

    def session(self):
        return httpx.AsyncClient(base_url=self.config.base_url.rstrip("/") + "/",
                                 timeout=self.config.timeout, transport=self.transport)

    async def request(self, http, memory, agent, endpoint, payload=None):
        async with self.slots:
            start = monotonic()
            while self.recent and start - self.recent[0] >= 60:
                self.recent.popleft()
            if len(self.recent) >= self.config.requests_per_minute:
                raise ProviderError("request_rate_limit")
            self.recent.append(start)
            event = {"agent": agent, "endpoint": endpoint, "status": "cancelled", "tokens": None}
            memory.calls.append(event)
            try:
                url = self.config.base_url.rstrip("/") + "/" + endpoint
                key = self.config.api_key.get_secret_value()
                headers = {"Authorization": "Bearer " + key} if key else {}
                response = (await http.get(url, headers=headers) if payload is None else
                            await http.post(url, json=payload, headers=headers))
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict):
                    raise ProviderError("invalid_response")
                usage = body.get("usage")
                if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
                    event["tokens"] = usage["total_tokens"]
                event["status"] = "ok"
                return body
            except httpx.HTTPStatusError as exc:
                event["status"] = f"http_{exc.response.status_code}"
            except httpx.TimeoutException:
                event["status"] = "provider_timeout"
            except httpx.RequestError:
                event["status"] = "provider_unavailable"
            except ValueError:
                event["status"] = "invalid_response"
            finally:
                event["duration_ms"] = round((monotonic() - start) * 1000)
                logger.info("llm %s", json.dumps({"request_id": memory.request_id, **event}))
            raise ProviderError(event["status"])

    async def check_model(self, http, memory):
        body = await self.request(http, memory, "coordinator", "models")
        rows = body.get("data")
        if not isinstance(rows, list) or not any(isinstance(r, dict) and
                r.get("id") == self.config.model for r in rows):
            raise ProviderError("model_unavailable")

    async def chat(self, http, memory, agent, messages, schemas, output_schema=None):
        count = sum(c["agent"] == agent for c in memory.calls)
        if count >= self.config.max_agent_calls:
            raise ProviderError("agent_call_limit")
        payload = {"model": self.config.model, "messages": messages, "temperature": 0}
        if output_schema is not None:
            payload["response_format"] = ({"type": "json_schema", "json_schema": {
                "name": "agent_result", "strict": True, "schema": output_schema}}
                if self.config.json_schema else {"type": "json_object"})
        else:
            payload["tools"] = schemas
            payload["tool_choice"] = "required"
        body = await self.request(http, memory, agent, "chat/completions", payload)
        try:
            msg = body["choices"][0]["message"]
            if not isinstance(msg, dict) or msg.get("role") != "assistant":
                raise ValueError
            return msg
        except (ValueError, KeyError, TypeError, IndexError):
            raise ProviderError("invalid_message") from None
