import asyncio

import httpx
import pytest

from draft.orchestrator import rank_heroes
from main import app, snapshot
from scripts.build_snapshot import START, build_snapshot

def post_draft(payload):
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as client:
            return await client.post("/recommendations", json=payload)

    return asyncio.run(request())


draft = {"patch": "7.42a", "allies": [], "enemies": [], "bans": [], "target_role": "carry"}


def test_snapshot_and_draft():
    heroes = snapshot["heroes"]
    assert sum(h["games"] for h in heroes) == 10 * snapshot["match_count"]
    assert sum(h["wins"] for h in heroes) == 5 * snapshot["match_count"]
    ordered = rank_heroes(heroes, set())
    first = post_draft({**draft, "method": "win_rate"}).json()
    assert first["recommendations"] == [r.model_dump() for r in ordered]
    assert len(ordered) == 3
    for field in ("allies", "enemies", "bans"):
        changed = post_draft({**draft, "method": "win_rate", field: [ordered[0].hero]}).json()
        picks = [r["hero"] for r in changed["recommendations"]]
        assert len(picks) == 3 and ordered[0].hero not in picks
        assert picks[:2] == [r.hero for r in ordered[1:]]
        assert changed["data_version"] == first["data_version"] == snapshot["data_version"]
        assert changed["patch"] == first["patch"] == "7.42a"


@pytest.mark.parametrize(("changes", "field"), [
    ({"allies": ["unknown"]}, "allies"), ({"enemies": ["axe", "axe"]}, "enemies"),
    ({"allies": ["axe"], "bans": ["axe"]}, "bans"), ({"patch": "7.42"}, "patch"),
    ({"target_role": "all"}, "target_role"),
])
def test_invalid_draft(changes, field):
    response = post_draft({**draft, **changes})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == field


def test_small_ranking():
    heroes = [
        {"id": 2, "hero": "b", "games": 4, "wins": 2},
        {"id": 1, "hero": "a", "games": 2, "wins": 1},
        {"id": 3, "hero": "c", "games": 0, "wins": 0},
    ]
    assert [(r.hero, r.rank, r.win_rate) for r in rank_heroes(heroes, set())] == [
        ("a", 1, 0.5), ("b", 2, 0.5)]
    assert rank_heroes(heroes, {"a", "b"}) == []


def test_import_filters_and_counts_both_sides():
    catalog = [{"id": i, "name": f"npc_dota_hero_h{i}"} for i in range(1, 11)]
    match = {"match_id": 1, "radiant_team": [1, 2, 3, 4, 5], "dire_team": [6, 7, 8, 9, 10],
             "start_time": START, "radiant_win": False}
    rows = [match, match, {**match, "match_id": 2, "radiant_win": True},
            {**match, "match_id": 3, "start_time": START - 1},
            {**match, "match_id": 4, "radiant_team": [0] * 5},
            {**match, "match_id": 5, "radiant_win": None}]
    result = build_snapshot(rows, catalog)
    assert result["match_count"] == 2
    assert all((h["games"], h["wins"]) == (2, 1) for h in result["heroes"])


def test_draft_score_by_role_and_opponent():
    first = post_draft(draft).json()
    assert first["method"] == "draft_score"
    assert first == post_draft(draft).json()
    carry = first["recommendations"][0]
    assert set(carry["breakdown"]) == {"meta", "role"}
    assert carry["breakdown"]["meta"]["weight"] == pytest.approx(.9)
    assert carry["score"] == pytest.approx(sum(c["contribution"] for c in carry["breakdown"].values()))
    assert carry["hero"] == "spectre"
    for role, enemies, leader in [
        ("hard_support", [], "dazzle"), ("carry", ["axe"], "spectre"),
        ("carry", ["phantom_lancer"], "spectre"),
    ]:
        picks = post_draft({**draft, "target_role": role, "enemies": enemies}).json()["recommendations"]
        assert picks[0]["hero"] == leader
        assert ("counter" in picks[0]["breakdown"]) == bool(enemies)
    positions = snapshot["role_data"]["positions"]["carry"]
    assert post_draft({**draft, "bans": list(positions)}).json()["recommendations"] == []


def test_pair_adjustments():
    from draft.agents.matchups import pair_signal

    peer = {"games": 100, "wins": 50}
    hero = {**peer, "allies": {"axe": [1, 1]}, "enemies": {"axe": [100, 25]}}
    catalog = {"axe": peer, "puck": peer}
    small = pair_signal(hero, ["axe"], "allies", catalog)[0]
    assert small == pytest.approx(.5 + .5 / 51)
    hero["allies"]["axe"] = [100, 100]
    assert pair_signal(hero, ["axe"], "allies", catalog)[0] > small
    assert pair_signal(hero, ["axe", "puck"], "enemies", catalog)[0] == pytest.approx(.5 - 25/150/2)
    assert pair_signal(hero, ["puck"], "enemies", catalog)[0] == .5


def test_role_fit_and_snapshot_pair_totals():
    picks = post_draft({**draft, "target_role": "mid",
                        "bans": sorted(set(snapshot["role_data"]["positions"]["mid"]) - {"monkey_king", "axe"}),
                        "allies": ["axe"]}).json()["recommendations"]
    assert len(picks) == 1
    assert picks[0]["breakdown"]["role"]["value"] == pytest.approx(27765 / 106556)
    assert picks[0]["breakdown"]["synergy"]["source"] == "OpenDota"
    for h in snapshot["heroes"]:
        for field, peers in (("allies", 4), ("enemies", 5)):
            assert sum(games for games, _ in h[field].values()) == h["games"] * peers
            assert sum(wins for _, wins in h[field].values()) == h["wins"] * peers


def test_orchestrator_uses_agent_evidence(monkeypatch):
    from draft.agents import matchups
    from draft.results import Signal

    def evaluate(candidates, allies, enemies, catalog):
        assert allies == ["axe"] and enemies == []
        assert all(candidate["hero"] != "axe" for candidate in candidates)
        return {hero["hero"]: {"synergy": Signal(0.75, "fixture", ["pair evidence"])}
                for hero in candidates}

    monkeypatch.setattr(matchups, "evaluate", evaluate)
    picks = post_draft({**draft, "allies": ["axe"]}).json()["recommendations"]
    assert len(picks) == 3
    for pick in picks:
        synergy = pick["breakdown"]["synergy"]
        assert synergy["evidence"] == ["pair evidence"]
        assert synergy["contribution"] == pytest.approx(.75 * (.75 / 9) * .30 / .80)


def test_full_analysis(monkeypatch):
    from draft import review
    monkeypatch.setattr(review, "settings", lambda: {})
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post("/analysis", json={**draft, "enemies": ["phantom_lancer"]})
    data = asyncio.run(request()).json()
    assert len(data["recommendations"]) == 3
    assert [r["mode"] for r in data["reviews"]] == ["rules", "rules"]
    assert all(r["findings"] for r in data["reviews"])


def test_model_reviewer_calls_tool():
    from draft.review import review_agent
    def reply(request):
        import json
        messages = json.loads(request.content)["messages"]
        if messages[-1]["role"] == "tool":
            msg = {"role": "assistant", "content": '["inspect_0"]'}
        else:
            msg = {"role": "assistant", "tool_calls": [{"id": "call", "type": "function",
                   "function": {"name": "inspect", "arguments": "{}"}}]}
        return httpx.Response(200, json={"choices": [{"message": msg}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            return await review_agent(client, {"LLM_BASE_URL":"http://test", "LLM_MODEL":"test"},
                                      "reviewer", {"inspect":["fact"]}, {})
    result = asyncio.run(run())
    assert (result.mode, result.calls, result.findings) == ("llm", ["inspect"], ["fact"])


def test_lane_assignments_and_open_position():
    from main import DraftContext, analysis
    context = {**draft, "target_role": "soft_support", "allies": ["axe"],
               "enemies": ["phantom_lancer", "lion", "puck"],
               "ally_positions": {"offlane": "axe"},
               "enemy_positions": {"carry": "phantom_lancer", "hard_support": "lion", "mid": "puck"}}
    result = asyncio.run(analysis(DraftContext(**context)))
    off = next(lane for lane in result["lanes"] if lane["lane"] == "off")
    assert off["allies"] == ["axe"] and off["enemies"] == ["phantom_lancer", "lion"]
    assert len(off["pairs"]) == 3
    assert all(sum(pair["counts"]) for pair in off["pairs"])
    assert len(result["recommendations"]) == 3
    for hero in result["recommendations"]:
        facts = hero["breakdown"]["lane"]["evidence"]
        assert len(facts) == 3 and not any("puck" in msg for msg in facts)
    occupied = asyncio.run(analysis(DraftContext(**{**context, "target_role": "offlane"})))
    assert not occupied["recommendations"] and occupied["lanes"]
    assert post_draft({**context, "ally_positions": {"offlane": "axe", "mid": "axe"}}).status_code == 422
    assert post_draft({**context, "ally_positions": {"offlane": "lion"}}).status_code == 422
