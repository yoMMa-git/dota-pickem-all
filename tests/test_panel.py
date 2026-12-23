import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest

from draft.agents.mechanics import CATALOG, KNOWLEDGE, interactions
from draft.agents.strategy import profile, team
from draft.config import Config
from draft.coordination.contracts import AgentContext, DraftMemory
from draft.orchestrator import recommend
from draft.service import process
from draft.tools import TOOLS, ToolRegistry
from main import AnalysisContext, health, hero_names, lane_data, snapshot

draft = AnalysisContext(
    patch="7.42a",
    target_role="carry",
    allies=["lion"],
    enemies=["phantom_lancer"],
    bans=[],
)
cfg = Config(url="http://test", model="fake")


def response(req):
    system, user, *rest = json.loads(req.content)["messages"]
    context = json.loads(user["content"])
    heroes = list(context["ranking"])
    name = system["content"].split()[1].rstrip(".")

    def pick(i, field=None):
        h = heroes[i]
        return [
            h,
            next(
                k
                for k, (hero, f, _) in context["facts"].items()
                if hero == h and (not field or f == field)
            ),
        ]

    revised = any(m[0] == "REVISION" for m in context["messages"])
    if name == "CriticAgent":
        rows = [pick(2, "counter") + ["MetaAgent"]]
    elif name == "MetaAgent":
        rows = [pick(3 if context["messages"] else 2)]
    elif name == "ArbiterAgent":
        rows = [pick(0), pick(1), pick(3 if revised else 2)]
    elif name == "StrategyAgent":
        rows = []
    elif name in ("SynergyAgent", "CounterpickAgent"):
        rows = [pick(int(name == "SynergyAgent"))]
    else:
        rows = [pick(i) for i in range(3)]
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(rows)}}],
            "usage": {"total_tokens": 10},
        },
    )


def run(handler=response, config=cfg, d=draft, disabled=""):
    return asyncio.run(
        process(d, snapshot, lane_data, config, disabled, httpx.MockTransport(handler))
    )


def test_conflict():
    a = run()
    b = run(disabled="revision")
    assert a["actual_mode"] == b["actual_mode"] == "multi_agent"
    assert len(a["agents"]) == 9
    assert a["recommendations"][2]["hero"] == a["preliminary"][3].hero
    assert b["recommendations"][2]["hero"] == a["preliminary"][2].hero
    objection = next(m for m in a["messages"] if m.kind == "OBJECTION")
    revision = next(m for m in a["messages"] if m.kind == "REVISION")
    assert (
        objection.parent == revision.parent and objection.recipient == revision.sender
    )
    assert revision.choice.hero != objection.choice.hero
    assert all(r.status != "error" for r in a["agents"])


@pytest.mark.parametrize(
    "bad",
    [
        "garbage",
        '[["spectre","fake"]]',
        '[["spectre","f3"],["sven","f1"],["troll_warlord","f5"]]',
        "tool",
    ],
)
def test_bad(bad):
    def handler(req):
        msg = (
            {"content": bad}
            if bad != "tool"
            else {
                "tool_calls": [
                    {"id": "x", "function": {"name": "unknown", "arguments": "{}"}}
                ]
            }
        )
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    r = run(handler, d=draft.model_copy(update={"analysis_mode": "single_agent"}))
    assert r["actual_mode"] == "rules" and r["fallback"] and not r["messages"]


def test_timeout():
    async def slow(req):
        await asyncio.sleep(10)

    assert run(slow, cfg.model_copy(update={"seconds": 0.04}))["fallback"] == "timeout"
    assert run(config=Config())["fallback"] == "model_not_configured"


def test_tools():
    picks = recommend(draft, snapshot, lane_data["pairs"]).recommendations
    memory = DraftMemory(
        context=AgentContext(draft={}, version="v", eligible=[], ranking=picks)
    )
    reg = ToolRegistry(memory, draft, snapshot)
    for k, v in TOOLS.items():
        args = {"hero": picks[0].hero}
        facts = reg.call([v], k, args)
        assert all(f.hero == args["hero"] and f.source for f in facts)
        with pytest.raises(ValueError):
            reg.call([], k, args)
        with pytest.raises(ValueError):
            reg.call([v], k, {**args, "extra": True})
    assert len(memory.facts) == 10


def test_coverage():
    assert len(hero_names) == 127 and health()["heroes"] == 127
    for hero in hero_names:
        assert profile(hero, "v") and set(profile(hero, "v").values()) <= set(
            CATALOG["heroes"][hero]
        )
        assert Path(f"static/heroes/{hero}.png").read_bytes().startswith(b"\x89PNG")
    assert "контроль" in team(["antimage"], "v")["gaps"]
    assert "массовый урон" not in team(["sven"], "v")["gaps"]
    for rule in KNOWLEDGE["rules"]:
        assert rule["source"] and rule["condition"] and rule["patch"] == "7.42a"
        assert list(
            interactions({rule["effect"]: 1}, {rule["target"]: 2}, rule["kind"])
        )
        assert not list(interactions({rule["effect"]: 1}, {}, rule["kind"]))


def test_parallel():
    async def go():
        return await asyncio.gather(
            *(
                process(
                    draft.model_copy(update={"bans": [hero]}),
                    snapshot,
                    lane_data,
                    cfg,
                    transport=httpx.MockTransport(response),
                )
                for hero in ("spectre", "sven")
            )
        )

    a, b = asyncio.run(go())
    assert a["request_id"] != b["request_id"]
    for r, h in [(a, "spectre"), (b, "sven")]:
        assert r["facts"] and all(f.hero != h for f in r["facts"].values())


@pytest.mark.skipif(
    os.getenv("RUN_LIVE") != "1", reason="Требуется явный запуск с провайдером"
)
def test_live():
    r = asyncio.run(process(draft, snapshot, lane_data))
    print(
        r["elapsed_ms"],
        [(a.agent, a.status, a.trace.tokens) for a in r["agents"]],
        r["changes"],
    )
    assert r["actual_mode"] == "multi_agent" and all(
        a.status != "error" for a in r["agents"]
    )


def test_tool_roundtrip():
    def handler(req):
        messages = json.loads(req.content)["messages"]
        if len(messages) == 2:
            msg = {
                "role": "assistant",
                "tool_calls": [
                    dict(
                        id="1",
                        type="function",
                        function=dict(
                            name="get_meta_stats", arguments='{"hero":"spectre"}'
                        ),
                    )
                ],
            }
            return httpx.Response(200, json={"choices": [{"message": msg}]})
        fact = json.loads(messages[-1]["content"])[0]
        assert fact["hero"] == "spectre" and fact["sample"] > 0
        return response(req)

    r = run(handler, d=draft.model_copy(update={"analysis_mode": "single_agent"}))
    assert r["actual_mode"] == "single_agent"
    assert r["agents"][0].trace.requests == 2
    assert r["agents"][0].trace.requested_tools == ["get_meta_stats"]
    assert r["agents"][0].candidates[0].references == ["f1"]


def test_edge_cases():
    pool = list(snapshot["role_data"]["positions"]["carry"])
    for n in range(3):
        d = draft.model_copy(
            update={
                "allies": [],
                "enemies": [],
                "bans": pool[n:],
                "analysis_mode": "rules",
            }
        )
        assert len(run(d=d)["recommendations"]) == n
    assert (
        run(d=draft.model_copy(update={"allies": pool[:5]}))["reason"]
        == "Команда заполнена"
    )
    assert (
        run(d=draft.model_copy(update={"ally_positions": {"carry": "lion"}}))["reason"]
        == "Позиция занята"
    )


def test_partial_failure():
    def handler(req):
        if "StrategyAgent." in json.loads(req.content)["messages"][0]["content"]:
            return httpx.Response(503)
        return response(req)

    r = run(handler)
    assert r["actual_mode"] == "multi_agent" and r["agents"][3].status == "error"


def test_recorded_references():
    records = json.loads(Path("reports/demo.json").read_text())
    for record in records:
        for msg in record["messages"]:
            for ref in msg["choice"]["references"]:
                fact = record["facts"][ref]
                assert fact["hero"] == msg["choice"]["hero"]
                assert fact["available"] and fact["version"] == record["data_version"]
                assert fact["source"] and fact["text"]


def test_analysis_api():
    from main import app

    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            info = await client.get("/health")
            assert set(info.json()) == {
                "status",
                "version",
                "heroes",
                "model_configured",
            }
            for mode in ("rules", "auto", "single_agent", "multi_agent"):
                data = (
                    await client.post(
                        "/analysis", json={**draft.model_dump(), "analysis_mode": mode}
                    )
                ).json()
                assert data["actual_mode"] == "rules" and len(data["preliminary"]) == 10
            invalid = await client.post(
                "/analysis", json={**draft.model_dump(), "analysis_mode": "unknown"}
            )
            assert invalid.status_code == 422

    asyncio.run(request())


def test_explains_replacement_and_evidence_coverage():
    result = run()
    rejected = result["rejected"][0]
    assert rejected["hero"] == result["preliminary"][2].hero
    assert rejected["objections"]
    assert rejected["selected"] == result["recommendations"][2]["hero"]
    assert rejected["reason"] == result["rationale"][rejected["selected"]]["reason"]
    for agent in result["agents"]:
        if agent.candidates:
            assert 0 < agent.confidence <= 1
        else:
            assert agent.confidence is None


def test_compact_options_and_retry():
    attempts = []

    def handler(req):
        body = json.loads(req.content)
        ctx = json.loads(body["messages"][1]["content"])
        allowed = body["response_format"]["json_schema"]["schema"]["items"]["enum"]
        refs = {}
        for opt in allowed:
            hero, ref = ctx["options"][opt]
            refs.setdefault(hero, opt)
            assert ctx["facts"][ref][0] == hero
        attempts.append(allowed)
        rows = list(refs.values())[:3] if len(attempts) > 1 else [allowed[0]] * 3
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(rows)}}]}
        )

    r = run(
        handler,
        config=cfg.model_copy(update={"model": "qwen2.5:3b"}),
        d=draft.model_copy(update={"analysis_mode": "single_agent"}),
    )
    assert r["actual_mode"] == "single_agent"
    assert len(attempts) == 2
