from abc import ABC, abstractmethod

from draft.coordination.contracts import AgentResult, DraftMemory


class BaseAgent(ABC):
    @abstractmethod
    async def run(
        self, memory: DraftMemory, client, registry, *, revision=False
    ) -> AgentResult:
        """Получить проверяемое предложение без публикации другим агентам."""
