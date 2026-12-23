import pytest

from draft.agents import mechanics, items
from draft.orchestrator import score_weights
from main import DraftContext


def test_dynamic_weights():
    fields = {"meta", "role", "mechanics", "synergy", "counter", "lane"}
    for n in range(10):
        weights = score_weights(n, fields)
        assert weights["role"] + weights["meta"] == pytest.approx(1 - .75*n/9)
        assert sum(weights.values()) == pytest.approx(1)
    assert score_weights(9, {"meta", "role"})["meta"] == .9


def test_generalization_and_cleanse_strength():
    # Held-out pairing, inferred by composing ability tags at request time.
    signal = mechanics.evaluate("kunkka", ["crystal_maiden"], [])
    assert signal.value > .5 and "Torrent" in " ".join(signal.evidence)
    assert mechanics.evaluate("crystal_maiden", [], ["kunkka"]).value == .5
    positive = mechanics.evaluate("abaddon", [], ["lion"])
    assert positive.value > .5 and "Aphotic Shield" in " ".join(positive.evidence)
    for target, expected in (("strong_debuff", False), ("basic_debuff", True)):
        assert bool(list(mechanics.interactions({"ally_basic_dispel":"test"}, {target:"debuff"}, "versus"))) == expected
    assert mechanics.evaluate("dazzle", [], ["axe"]).value < .5


def test_duplicate_evidence_and_unknown():
    both = mechanics.evaluate("axe", [], ["oracle", "dazzle"])
    assert both.value == mechanics.evaluate("axe", [], ["dazzle"]).value
    assert mechanics.evaluate("axe", [], []).value == .5


def test_purchase_branch_sources():
    draft = DraftContext(patch="7.42a", target_role="soft_support", allies=[], enemies=["riki","necrolyte"], bans=[])
    build = items.build("phoenix", draft)
    assert all(build["stages"].values())
    assert all(0 < item["count"] <= item["observations"] for stage in build["stages"].values() for item in stage)
    assert {"vision","recovery"} <= {r["rule"] for r in build["alternatives"]}
    for alt in build["alternatives"]:
        assert alt["source"] and alt["ability"] and alt["condition"]


def test_situational_role_and_target_constraints():
    draft = DraftContext(patch="7.42a", target_role="soft_support", allies=["kunkka"],
                         enemies=["phantom_lancer"], bans=[])
    options = items.build("phoenix", draft)["alternatives"]
    assert any(o["relation"] == "with" and o["ability"] == "Torrent" for o in options)
    assert "bfury" not in {o["item"] for o in options}


def test_pinned_catalog_integrity():
    heroes = set(mechanics.CATALOG["heroes"])
    assert heroes == set(items.purchase_snapshot()["heroes"])
    assert heroes == set(mechanics.CATALOG["attack_type"])
    for tag, abilities in mechanics.KNOWLEDGE["ability_tags"].items():
        assert set(abilities) <= mechanics.CATALOG["abilities"].keys(), tag
    for tag, keys in mechanics.KNOWLEDGE["item_tags"].items():
        assert set(keys) <= items.ITEMS.keys(), tag


def test_final_reviewer_requires_grounded_references():
    import asyncio
    import json
    import httpx
    from draft.review import review_agent

    async def request(ref):
        def reply(request):
            messages = json.loads(request.content)["messages"]
            if messages[-1]["role"] == "tool":
                content = json.dumps([{"hero": "phoenix", "text": "Рассмотрите Urn.",
                                       "references": [ref]}])
                message = {"role": "assistant", "content": content}
            else:
                message = {"role": "assistant", "tool_calls": [{"id": "test", "function": {"name": "items"}}]}
            return httpx.Response(200, json={"choices": [{"message": message}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            return await review_agent(client, {"LLM_BASE_URL": "http://test", "LLM_MODEL": "test"},
                                      "Финальный агент", {"items": ["phoenix · Urn"]}, {"finalists": ["phoenix"]})
    good = asyncio.run(request("items_0"))
    assert good.explanations[0].hero == "phoenix" and good.citations == {"items_0": "phoenix · Urn"}
    assert asyncio.run(request("unknown")).mode == "rules_after_model_error"
