"""Локальная серия на одном драфте для защиты."""

import asyncio
import json
from pathlib import Path

from fastapi.encoders import jsonable_encoder

from draft.config import Config
from draft.service import process
from main import AnalysisContext, lane_data, snapshot


async def main():
    cfg = Config.load()
    if not cfg.enabled:
        raise ValueError("Укажите модель")
    results = []
    for i in range(3):
        for mode in ("single_agent", "multi_agent"):
            draft = AnalysisContext(
                patch="7.42a",
                target_role="carry",
                allies=["lion"],
                enemies=["phantom_lancer"],
                bans=[],
                analysis_mode=mode,
            )
            r = await process(draft, snapshot, lane_data, cfg)
            row = {
                k: r[k]
                for k in (
                    "actual_mode",
                    "fallback",
                    "elapsed_ms",
                    "changes",
                    "messages",
                    "data_version",
                )
            }
            row.update(
                repeat=i,
                requested=mode,
                model=cfg.model,
                picks=[p["hero"] for p in r["recommendations"]],
                agents=[[a.agent, a.status, a.trace.tokens] for a in r["agents"]],
                facts={
                    ref: r["facts"][ref]
                    for m in r["messages"]
                    for ref in m.choice.references
                },
            )
            results.append(jsonable_encoder(row))
            print(mode, i, r["elapsed_ms"], r["fallback"], row["agents"], flush=True)
            Path("reports/demo.json").write_text(
                json.dumps(results, ensure_ascii=False, indent=1)
            )


if __name__ == "__main__":
    asyncio.run(main())
