import asyncio
import json

import httpx
import pytest

from draft.coordination.coordinator import AgentCoordinator
from draft.llm.client import LLMClient, Settings
from draft.tools.registry import PERMISSIONS
from main import DraftContext, app, lane_data, snapshot


def test_provider_with_required_key():
    options = dict(base_url="https://api.groq.com/openai/v1", model="openai/gpt-oss-120b",
                   require_api_key=True)
    assert not Settings(**options).enabled
    assert not Settings(**options, api_key=" ").enabled
    assert Settings(**options, api_key="test-key").enabled


def draft(**changes):
    values = dict(patch="7.42a", allies=[], enemies=["abyssal_underlord"], bans=[],
                  target_role="carry", analysis_mode="multi_agent")
    return DraftContext(**{**values, **changes})


class Provider:
    tools = {"MetaAgent": "get_role_stats", "SynergyAgent": "get_ability_interactions",
             "CounterpickAgent": "get_counter_stats", "StrategyAgent": "get_team_composition",
             "CriticAgent": "get_counter_stats", "ArbiterAgent": "get_role_stats",
             "ItemAgent": "get_item_build", "ExplanationAgent": "get_agent_findings"}

    def __init__(self, fault=None):
        self.fault = fault
        self.active = self.peak = 0

    async def __call__(self, request):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.fault == "slow":
                await asyncio.sleep(.2)
            else:
                await asyncio.sleep(.001)
            if self.fault == "timeout":
                raise httpx.ReadTimeout("timeout")
            if self.fault == "unavailable":
                return httpx.Response(503)
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "test"}]})
            payload = json.loads(request.content)
            msgs = payload["messages"]
            agent = next(a for a in self.tools if "You are " + a + "." in msgs[0]["content"])
            context, _ = json.JSONDecoder().raw_decode(msgs[1]["content"])
            if "tools" in payload:
                tool = self.tools[agent]
                assert tool in {t["function"]["name"] for t in payload["tools"]}
                if self.fault == "unknown":
                    tool = "unlisted"
                msg = {"tool_calls": [{"id": "call", "function": {"name": tool, "arguments": "{}"}}]}
            else:
                facts = json.loads(next(m["content"] for m in msgs if m["role"] == "tool"))
                proposals = self.proposals(agent, context, facts)
                value = json.dumps({"proposals": proposals})
                msg = {"content": "{" if self.fault == "json" else value}
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", **msg}}],
                                            "usage": {"total_tokens": 10}})
        finally:
            self.active -= 1

    def proposals(self, agent, ctx, facts):
        names = ctx["candidates"]
        messages = ctx["messages"]
        hero = names[0]
        target = None
        if agent == "CriticAgent":
            proposal = next(m for m in messages if m["sender"] == "MetaAgent" and m["hero"] == names[2])
            hero, target = proposal["hero"], proposal["id"]
            facts = [f for f in facts if f["kind"] == "risk"]
        elif ctx["task"].startswith("Revise"):
            hero = names[3]
            target = next(m["target"] for m in messages if m["type"] == "OBJECTION")
        elif agent == "MetaAgent":
            hero = names[2]
        elif agent == "CounterpickAgent":
            hero = names[1]
        chosen = [hero]
        if agent == "ArbiterAgent":
            chosen = names[:3]
            revisions = [m for m in messages if m["type"] == "REVISION"]
            if revisions:
                chosen[-1] = revisions[0]["hero"]
        if agent in {"ItemAgent", "ExplanationAgent"}:
            chosen = names
        result = []
        for hero in chosen:
            fid = next(f["id"] for f in facts if f["hero"] == hero)
            if self.fault == "fake":
                fid = "not-a-fact"
            if self.fault == "wrong_hero":
                fid = next(f["id"] for f in facts if f["hero"] != hero)
            result.append({"hero": "axe" if self.fault == "outside" else hero, "facts": [fid], "target": target})
        return result


def client(provider, **config):
    return LLMClient(Settings(base_url="http://provider/v1", model="test", **config),
                     httpx.MockTransport(provider))


def coordinator(llm, context):
    return AgentCoordinator(llm, context, snapshot, lane_data["pairs"])


def test_revision_changes_membership_and_round_trip(monkeypatch):
    async def send(revisions):
        provider = Provider()
        monkeypatch.setitem(app.state._state, "llm", client(provider, revisions=revisions))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            response = await api.post("/analysis", json=draft().model_dump())
            response.raise_for_status()
        assert provider.peak == 2
        return response.json()

    control = asyncio.run(send(0))
    result = asyncio.run(send(1))
    assert result["actual_mode"] == control["actual_mode"] == "multi_agent"
    assert control["final_top3"] == ["spectre", "troll_warlord", "riki"]
    assert result["final_top3"] == ["spectre", "troll_warlord", "bloodseeker"]
    assert {a["agent"] for a in result["agents"] if a["status"] == "ok"} == set(PERMISSIONS)
    assert all(r["mode"] == "llm" for r in result["reviews"])
    messages = result["messages"]
    objection, = [m for m in messages if m["type"] == "OBJECTION"]
    revision, = [m for m in messages if m["type"] == "REVISION"]
    assert objection["recipient"] == revision["sender"] == "MetaAgent"
    assert objection["target"] == revision["target"]
    assert result["facts"][objection["facts"][0]]["kind"] == "risk"
    assert revision["hero"] == "bloodseeker"
    assert result["tokens"] == 180
    assert {m["type"] for m in messages} == {"PROPOSAL", "OBJECTION", "REVISION", "DECISION", "REQUEST", "EVIDENCE"}
    assert len(result["initial_ranking"]) == 10
    assert result["recommendations"][2]["score"] == result["initial_ranking"][3]["score"]


@pytest.mark.parametrize(("fault", "reason"), [
    ("slow", "total_budget_exceeded"), ("timeout", "provider_timeout"), ("unavailable", "http_503"),
    ("json", "invalid_structured_result"), ("unknown", "invalid_structured_result"),
    ("fake", "invalid_citation"), ("wrong_hero", "invalid_citation"), ("outside", "invalid_hero"),
])
def test_failure_returns_local_cards(fault, reason):
    provider = Provider(fault)
    llm = client(provider, total_budget=.03 if fault == "slow" else 45)
    result = asyncio.run(coordinator(llm, draft(analysis_mode="single_agent")).run())
    assert result["actual_mode"] == "rules" and result["fallback_reason"] == reason
    assert result["final_top3"] == [p["hero"] for p in result["initial_ranking"][:3]]
    assert result["builds"] and result["reviews"]
    assert provider.active == 0


def test_parallel_requests_share_only_transport_limits():
    async def run():
        provider = Provider()
        llm = client(provider)
        a, b = await asyncio.gather(*(coordinator(llm, draft(analysis_mode="single_agent", bans=bans)).run()
                                      for bans in ([], ["spectre"])))
        assert a["request_id"] != b["request_id"]
        assert provider.peak <= 2
        assert "spectre" in a["final_top3"] and "spectre" not in b["final_top3"]
        assert all(f.hero != "spectre" for f in b["facts"].values())
        assert all(r["actual_mode"] == "single_agent" for r in [a, b])
    asyncio.run(run())


def test_registry_schemas_sources_and_permissions():
    c = coordinator(client(Provider()), draft(allies=["lion"], ally_positions={"soft_support": "lion"},
                                             enemy_positions={"offlane": "abyssal_underlord"}))
    hero = c.initial[0]
    tested = set()
    for agent in PERMISSIONS:
        for tool in c.registry.schemas(agent, c.initial):
            name = tool["function"]["name"]
            assert tool["function"]["parameters"]["properties"]["heroes"]["items"]["enum"] == c.initial
            facts = c.registry.execute(agent, name, json.dumps({"heroes": [hero]}), c.initial)
            assert all(f.source and f.version == snapshot["data_version"] and f.hero == hero for f in facts)
            if facts:
                c.memory.send("PROPOSAL", agent, "CriticAgent", hero, [facts[0].id])
            tested.add(name)
    assert tested == {name for tools in PERMISSIONS.values() for name in tools}
    for name, args in [("get_item_build", "{}"), ("get_role_stats", '{"heroes":["lion"]}'),
                       ("get_role_stats", '{"other":1}'), ("get_role_stats", '{"heroes":[]}')]:
        with pytest.raises(ValueError):
            c.registry.execute("MetaAgent", name, args, c.initial)


def test_rate_and_agent_limits():
    c = coordinator(client(Provider(), requests_per_minute=1), draft(analysis_mode="single_agent"))
    result = asyncio.run(c.run())
    assert result["fallback_reason"] == "request_rate_limit"
    c = coordinator(client(Provider(), max_agent_calls=2), draft())
    result = asyncio.run(c.run())
    assert all(sum(x["agent"] == a for x in result["model_calls"]) <= 2 for a in PERMISSIONS)
    assert any(a.reason == "agent_call_limit" for a in result["agents"])


@pytest.mark.parametrize("changes", [{"analysis_mode": "rules"}, {"method": "win_rate"},
    {"allies": ["axe"], "ally_positions": {"carry": "axe"}}])
def test_local_paths_make_no_provider_requests(changes):
    result = asyncio.run(coordinator(client(Provider()), draft(**changes)).run())
    assert result["actual_mode"] == "rules" and result["model_calls"] == []


def test_public_preview_requires_authentication(monkeypatch):
    monkeypatch.setenv("TEST_ACCESS_PASSWORD", "preview-test")
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
            assert (await api.get("/health")).status_code == 200
            for path in ["/", "/docs", "/static/heroes.json", "/heroes"]:
                assert (await api.get(path)).status_code == 401
            assert (await api.post("/analysis", json=draft().model_dump())).status_code == 401
            assert (await api.get("/heroes", auth=("tester", "preview-test"))).status_code == 200
    asyncio.run(run())


def test_arbiter_rejects_reordering_without_positive_evidence():
    class UnsupportedChange(Provider):
        def proposals(self, agent, ctx, facts):
            if agent == "ArbiterAgent":
                picks = ctx["candidates"][:3]
                picks.reverse()
                return [{"hero": h, "facts": [next(f["id"] for f in facts
                         if f["hero"] == h and f["kind"] == "context")]} for h in picks]
            return super().proposals(agent, ctx, facts)
    result = asyncio.run(coordinator(client(UnsupportedChange()), draft(analysis_mode="single_agent")).run())
    assert result["fallback_reason"] == "unsupported_change"
    assert result["arbiter_decision"] == []


@pytest.mark.parametrize("body, reason", [
    (b"not-json", "invalid_response"), (b"[]", "invalid_response"),
    (b'{"data":[]}', "model_unavailable"),
])
def test_model_probe_validates_provider_json(body, reason):
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=body))
    llm = LLMClient(Settings(base_url="http://provider/v1", model="test"), transport)
    result = asyncio.run(coordinator(llm, draft()).run())
    assert result["fallback_reason"] == reason
    assert len(result["model_calls"]) == 1 and not result["tool_calls"]


def test_single_candidate_keeps_card_and_full_team_has_no_calls():
    roles = snapshot["role_data"]["positions"]["carry"]
    solo = draft(analysis_mode="single_agent", enemies=[], bans=[h for h in roles if h != "spectre"])
    result = asyncio.run(coordinator(client(Provider()), solo).run())
    assert result["actual_mode"] == "single_agent"
    assert result["final_top3"] == ["spectre"] and result["rank_changes"]["spectre"]["final"] == 1
    full = draft(allies=["axe", "lion", "riki", "puck", "luna"])
    result = asyncio.run(coordinator(client(Provider()), full).run())
    assert not result["final_top3"] and not result["model_calls"]


def test_secret_absent_from_trace_and_provider_failure(caplog):
    def fail(request):
        assert request.headers["authorization"] == "Bearer mock-private-value"
        return httpx.Response(401, text="mock-private-value")
    cfg = Settings(base_url="http://provider/v1", model="test", api_key="mock-private-value")
    result = asyncio.run(coordinator(LLMClient(cfg, httpx.MockTransport(fail)), draft()).run())
    assert "mock-private-value" not in repr(result) + caplog.text
    assert result["fallback_reason"] == "http_401"


@pytest.mark.parametrize("failures, expected", [(1, "single_agent"), (5, "rules")])
def test_provider_rate_limit_obeys_agent_budget(failures, expected):
    provider = Provider()
    attempts = []

    async def limited(request):
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["max_completion_tokens"] == 1024
            attempts.append(payload)
            if len(attempts) <= failures:
                return httpx.Response(429, headers={"retry-after": "0"})
        return await provider(request)

    result = asyncio.run(coordinator(client(limited, max_completion_tokens=1024),
                                     draft(analysis_mode="single_agent")).run())
    assert result["actual_mode"] == expected
    assert len(attempts) == (3 if failures == 1 else 4)
    if expected == "rules":
        assert result["fallback_reason"] == "http_429"


def test_rules_have_citations_without_simulating_tools():
    result = asyncio.run(coordinator(client(Provider()), draft(analysis_mode="rules")).run())
    assert result["tool_calls"] == result["model_calls"] == []
    for review in result["reviews"]:
        assert list(review.citations.values()) == list(dict.fromkeys(review.findings))
        for ref, line in review.citations.items():
            f = result["facts"][ref]
            assert line.startswith(f.hero + " · ") and f.source and f.version
