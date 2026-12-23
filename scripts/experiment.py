"""Сравнение на фиксированных составах. Полный эксперимент с LLM запускается явно."""

import argparse
import asyncio
import csv
import hashlib
import json
import random
from itertools import combinations
from math import ceil
from pathlib import Path
from statistics import mean
from time import perf_counter

from draft.agents.panel import SPECIALISTS
from draft.agents.strategy import TRAITS, profile
from draft.config import Config
from draft.orchestrator import recommend
from draft.service import process
from main import AnalysisContext, hero_names, lane_data, snapshot
from scripts.control import controls

roles = list(snapshot["role_data"]["positions"])
methods = [
    "win_rate",
    "win_rate_matchups",
    "draft_score",
    "single_agent",
    "multi_agent",
]
version = snapshot["data_version"]


def development():
    rows = []
    for e in json.loads(Path("tests/fixtures/drafts-20261208.json").read_text()):
        a, b = e["ally_positions"], e["enemy_positions"]
        d = AnalysisContext(
            patch="7.42a",
            target_role=e["target_role"],
            allies=list(a.values()),
            enemies=list(b.values()),
            ally_positions=a,
            enemy_positions=b,
            bans=[],
        )
        picks = recommend(d, snapshot, lane_data["pairs"], limit=None).recommendations
        rows.append((d, next((p.rank for p in picks if p.hero == e["actual"]), 999)))
    return rows


def scenarios():
    rng = random.Random(7421)
    for i in range(50):
        role = roles[i % 5]
        n = i // 5
        a = min(4, n // 2)
        pool = rng.sample(sorted(hero_names), n + 1 + i % 6)
        allies, enemies = pool[:a], pool[a:n]
        yield AnalysisContext(
            patch="7.42a",
            target_role=role,
            allies=allies,
            enemies=enemies,
            bans=pool[n:],
            ally_positions={}
            if i % 3 == 0
            else dict(zip([r for r in roles if r != role], allies)),
            enemy_positions={} if i % 4 == 0 else dict(zip(roles, enemies)),
        )


def write_csv(path, rows):
    with path.open("w") as fp:
        w = csv.DictWriter(fp, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def distribution(values):
    rng = random.Random(42)
    samples = sorted(mean(rng.choices(values, k=len(values))) for _ in range(1000))
    return dict(
        p50=sorted(values)[ceil(len(values) * 0.5) - 1],
        p95=sorted(values)[ceil(len(values) * 0.95) - 1],
        mean_ci95=[samples[24], samples[974]],
    )


async def experiment(live, out, control=False):
    out.mkdir(exist_ok=True, parents=True)
    cfg = Config.load() if live else Config()
    if live and not cfg.enabled:
        raise ValueError("Нет конфигурации модели")
    dev = development()
    drafts, targets = zip(*controls()) if control else (list(scenarios()), [None] * 50)
    manifest = dict(
        data=version,
        control=control,
        model=cfg.model,
        temperature=0,
        config=cfg.model_dump(exclude={"url", "key"}),
        fingerprint=hashlib.sha256(
            b"".join(
                p.read_bytes()
                for p in sorted(
                    [
                        *Path("draft").rglob("*.py"),
                        Path(__file__),
                        Path("scripts/control.py"),
                        Path("tests/fixtures/control-20261209.json"),
                    ]
                )
            )
        ).hexdigest(),
    )
    meta = out / "manifest.json"
    if meta.exists() and live and json.loads(meta.read_text()) != manifest:
        raise ValueError("Изменились условия. Нужен отдельный каталог.")
    meta.write_text(json.dumps(manifest, indent=2))
    checkpoints = out / "checkpoints"
    if live:
        checkpoints.mkdir(exist_ok=True)

    def key(d):
        return d.target_role, tuple(sorted(d.allies)), tuple(sorted(d.enemies))

    assert len(set(map(key, drafts))) == 50 and not set(map(key, drafts)).intersection(
        key(d) for d, _ in dev
    )
    audit = []
    for hero in sorted(hero_names):
        labels = profile(hero, version)
        audit.append(
            dict(
                hero=hero,
                evidence=json.dumps(labels, ensure_ascii=False),
                unknown=", ".join(sorted(TRAITS.keys() - labels.keys())),
            )
        )
    write_csv(out / "coverage.csv", audit)
    (out / ("control.json" if control else "synthetic.json")).write_text(
        json.dumps([d.model_dump() for d in drafts], indent=1)
    )
    rows = []
    blind = []
    variants = [(m, "") for m in methods]
    if live:
        variants.extend(
            ("multi_agent", a) for a in [*SPECIALISTS, "CriticAgent", "revision"]
        )
    jobs = [
        (m, a, j, i)
        for j in range(3 if live else 1)
        for i in range(len(drafts))
        for m, a in variants
        if j == 0 or m in methods[-2:]
    ]
    jobs.sort(key=lambda job: job[0] in methods[-2:])
    outages = 0
    for method, disabled, repeat, i in jobs:
        d = drafts[i]
        cache = checkpoints / f"{method}-{disabled}-{repeat}-{i}.json"
        if live and cache.exists():
            saved = json.loads(cache.read_text())
            rows.append(saved["row"])
            blind.append(saved["blind"])
            continue
        events = []
        facts = {}
        t = perf_counter()
        picks = recommend(d, snapshot, lane_data["pairs"], limit=None).recommendations
        allowed = {p.hero for p in picks}
        agents = []
        material = "Н/П"
        fallback = None
        actual = method
        changed = False
        if method in methods[:2]:

            def metric(p):
                adjustments = [
                    p.breakdown[k].value - 0.5
                    for k in ("synergy", "counter")
                    if k in p.breakdown
                ]
                return p.win_rate + (
                    mean(adjustments)
                    if adjustments and method == "win_rate_matchups"
                    else 0
                )

            ranked = [p.hero for p in sorted(picks, key=lambda p: (-metric(p), p.hero))]
            heroes = ranked[:3]
            ms = (perf_counter() - t) * 1000
        else:
            r = await process(
                d.model_copy(
                    update={
                        "analysis_mode": method if method in methods[-2:] else "rules"
                    }
                ),
                snapshot,
                lane_data,
                cfg,
                disabled,
            )
            heroes = [p["hero"] for p in r["recommendations"]]
            ranked = heroes + [p.hero for p in picks if p.hero not in heroes]
            events = [m.model_dump() for m in r["messages"]]
            facts = {
                ref: r["facts"][ref].model_dump()
                for m in r["messages"]
                for ref in m.choice.references
            }
            agents = r["agents"]
            material = json.dumps(
                {
                    h: {
                        "основания": [
                            f
                            for review in r["reviews"]
                            for f in review.findings
                            if f.startswith(h + " · ")
                        ],
                        "советы": [
                            e.text
                            for review in r["reviews"]
                            for e in review.explanations
                            if e.hero == h
                        ],
                    }
                    for h in heroes
                },
                ensure_ascii=False,
            )
            actual = r["actual_mode"]
            fallback = r["fallback"]
            changed = bool(r["changes"])
            ms = r["elapsed_ms"]
        votes = [
            {c.hero for c in a.candidates}
            for a in agents[: len(SPECIALISTS)]
            if a.agent in SPECIALISTS and a.candidates
        ]
        pairs = [len(a & b) / len(a | b) for a, b in combinations(votes, 2)]
        row = dict(
            hit3=targets[i] in heroes if control else None,
            recall10=targets[i] in ranked[:10] if control else None,
            shortlist=targets[i] in [p.hero for p in picks[: cfg.candidates]]
            if control
            else None,
            revised=any(e["kind"] == "REVISION" for e in events),
            errors=sum(a.status == "error" for a in agents),
            case=i,
            repeat=repeat,
            method=method,
            disabled=disabled,
            actual=actual,
            fallback=fallback,
            picks=" ".join(heroes),
            valid=len(heroes) == len(set(heroes)) == min(3, len(allowed))
            and set(heroes) <= allowed,
            ms=round(ms, 3),
            tokens=sum(a.trace.tokens or 0 for a in agents) if agents else None,
            changed=changed,
            agreement=mean(pairs) if pairs else None,
        )
        rows.append(row)
        blind.append(
            dict(
                material=material,
                case=i,
                picks=row["picks"],
                role="",
                synergy="",
                counter="",
                strategy="",
                explanation="",
                items="",
            )
        )
        if live:
            part = cache.with_suffix(".tmp")
            part.write_text(
                json.dumps(
                    dict(row=row, blind=blind[-1], events=events, facts=facts),
                    ensure_ascii=False,
                )
            )
            part.replace(cache)
            outages = outages + 1 if fallback else 0
            if outages >= 5:
                raise RuntimeError(
                    "Пять резервных ответов подряд. Проверьте провайдера перед продолжением."
                )
            print(
                len(rows),
                len(jobs),
                method,
                disabled,
                repeat,
                i,
                actual,
                fallback,
                flush=True,
            )
    write_csv(out / "results.csv", rows)
    order = list(range(len(rows)))
    random.Random(197).shuffle(order)
    (out / "materials.json").write_text(
        json.dumps(
            {
                j: json.loads(blind[k]["material"])
                if blind[k]["material"] != "Н/П"
                else None
                for j, k in enumerate(order)
                if not rows[k]["fallback"]
            },
            ensure_ascii=False,
        )
    )
    write_csv(
        out / "blind.csv",
        [
            dict(id=j, **{a: b for a, b in blind[k].items() if a != "material"})
            for j, k in enumerate(order)
            if not rows[k]["fallback"]
        ],
    )
    (out / "key.json").write_text(json.dumps(order))

    prompt_version = hashlib.sha256(
        Path("draft/agents/panel.py").read_bytes()
    ).hexdigest()[:12]
    summary = dict(
        version=version,
        prompt_version=prompt_version,
        model=cfg.model or None,
        temperature=0,
        config=cfg.model_dump(exclude={"url", "key"}),
        dev_hits={k: sum(rank <= k for _, rank in dev) for k in [3, 10, 20, 127]},
        groups={},
    )
    bars = []
    scale = 390 / max(r["ms"] for r in rows)
    for method, disabled in variants:
        group = [r for r in rows if (r["method"], r["disabled"]) == (method, disabled)]
        for status in ("success", "fallback"):
            selected = [
                r for r in group if bool(r["fallback"]) == (status == "fallback")
            ]
            if not selected:
                continue
            label = " ".join([method, disabled, status])
            stats = distribution([r["ms"] for r in selected])
            summary["groups"][label] = dict(
                **stats,
                n=len(selected),
                hit3=sum(r["hit3"] for r in selected) if control else None,
                recall10=sum(r["recall10"] for r in selected) if control else None,
                shortlist=sum(r["shortlist"] for r in selected) if control else None,
                revised=sum(r["revised"] for r in selected),
                tokens=sum(r["tokens"] or 0 for r in selected),
                fallback_rate=sum(bool(r["fallback"]) for r in group) / len(group),
                valid=sum(r["valid"] for r in selected),
                changed=sum(r["changed"] for r in selected),
            )
            y = 30 + len(bars) * 24
            bars.append(
                f'<text x="0" y="{y}">{label}</text><rect x="520" y="{y - 13}" width="{stats["p95"] * scale}" height="14" fill="teal"/><text x="930" y="{y}">{stats["p95"]:.2f} мс</text>'
            )
    (out / "p95.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="{50 + 24 * len(bars)}">'
        + "".join(bars)
        + "</svg>"
    )
    for name, obj in [("results", rows), ("summary", summary)]:
        (out / (name + ".json")).write_text(
            json.dumps(obj, indent=2, ensure_ascii=False)
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--control", action="store_true")
    args = parser.parse_args()
    asyncio.run(
        experiment(
            args.live,
            Path(
                "reports/live"
                if args.live
                else "reports/control"
                if args.control
                else "reports"
            ),
            args.control,
        )
    )
