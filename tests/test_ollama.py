import asyncio
import os

import pytest

from draft.coordination.coordinator import AgentCoordinator
from draft.llm.client import LLMClient, Settings
from main import DraftContext, lane_data, snapshot


@pytest.mark.skipif(os.getenv("RUN_OLLAMA_SMOKE") != "1", reason="Включается RUN_OLLAMA_SMOKE=1")
def test_real_ollama_function_call():
    config = Settings(base_url="http://127.0.0.1:11434/v1", model=os.getenv("OLLAMA_SMOKE_MODEL", "qwen3:8b"),
                      candidates=1, timeout=180, total_budget=360)
    draft = DraftContext(patch="7.42a", allies=[], enemies=[], bans=[], target_role="carry",
                         analysis_mode="single_agent")
    result = asyncio.run(AgentCoordinator(LLMClient(config), draft, snapshot, lane_data["pairs"]).run())
    print({k: result[k] for k in ("actual_mode", "fallback_reason", "model_calls", "tool_calls", "tokens")})
    assert result["actual_mode"] == "single_agent", result["agents"]
    assert len(result["model_calls"]) == 3 and all(c["status"] == "ok" for c in result["model_calls"])
    assert result["tool_calls"] and result["tool_calls"][0]["facts"]
    decision, = [m for m in result["messages"] if m.type == "DECISION"]
    assert all(result["facts"][fid].hero == decision.hero for fid in decision.facts)
