import asyncio

from draft.agents.panel import SPECIALISTS, PanelAgent
from draft.llm import LLMClient


class AgentCoordinator:
    def __init__(self, cfg, registry, disabled="", transport=None):
        self.cfg = cfg
        self.registry = registry
        self.disabled = disabled
        self.client = LLMClient(cfg, transport)

    async def run(self, mode):
        m = self.registry.memory
        n = min(self.cfg.finalists, len(m.context.ranking))

        async def run(name, limit=n, revision=False):
            return await PanelAgent(name, limit).run(
                m, self.client, self.registry, revision=revision
            )

        try:
            if mode == "multi_agent":
                results = await asyncio.gather(
                    *(
                        run(a, self.cfg.proposals)
                        for a in SPECIALISTS
                        if a != self.disabled
                    )
                )
                m.results.extend(results)
                for r in results:
                    m.publish(r, "PROPOSAL")
                if not m.messages:
                    return "no_proposals"
                if self.disabled != "CriticAgent":
                    critic = await run("CriticAgent", 3)
                    m.results.append(critic)
                    m.publish(critic, "OBJECTION")
                    if (
                        self.cfg.revisions
                        and self.disabled != "revision"
                        and critic.candidates
                    ):
                        m.publish(critic, "REQUEST")
                        revised = await asyncio.gather(
                            *(
                                run(a, self.cfg.proposals, True)
                                for a in dict.fromkeys(
                                    c.target for c in critic.candidates
                                )
                            )
                        )
                        for r in revised:
                            m.results.append(r)
                            m.publish(r, "REVISION", "ArbiterAgent")
            decision = await run(
                "ArbiterAgent" if mode == "multi_agent" else "SingleAgent"
            )
            m.results.append(decision)
            if not decision.candidates:
                return decision.trace.error or "no_decision"
            m.decision = [c.hero for c in decision.candidates]
            m.publish(decision, "DECISION")
            if mode == "multi_agent":
                for name in ("ItemAgent", "ExplanationAgent"):
                    result = await run(name)
                    m.results.append(result)
                    m.publish(result, "EVIDENCE")
        finally:
            await self.client.http.aclose()
