"""Registro de integrações (arquitetura de plugins)."""
from __future__ import annotations

from .base import CAPABILITIES, STATUS_ORDER, Cap, Integration


class Registry:
    def __init__(self) -> None:
        self.integrations: list[Integration] = []

    def register(self, integration: Integration) -> None:
        self.integrations.append(integration)

    def context_for(self, device: dict) -> dict:
        ctx: dict = {}
        for integ in self.integrations:
            ctx.update(integ.context(device))
        return ctx

    def capabilities(self, device: dict, ctx: dict | None = None) -> dict:
        ctx = ctx if ctx is not None else self.context_for(device)
        best: dict[str, Cap] = {}
        for integ in self.integrations:
            for key, cap in integ.capabilities(device, ctx).items():
                cap.via = cap.via or integ.label
                cur = best.get(key)
                if cur is None:
                    best[key] = cap
                    continue
                new_rank, cur_rank = STATUS_ORDER.index(cap.status), STATUS_ORDER.index(cur.status)
                # empate: a integração mais específica (registrada depois da base de rede) vence
                if new_rank < cur_rank or (new_rank == cur_rank and cur.via == self.integrations[0].label):
                    best[key] = cap
        return {k: {"key": k, "name": CAPABILITIES[k], **best[k].as_dict()} for k in CAPABILITIES if k in best}

    @staticmethod
    def integration_level(caps: dict) -> str:
        """'integrated' se ao menos uma capacidade de controle real está disponível."""
        control = {"files", "screen", "volume", "media", "navigation", "power", "commands", "cast"}
        if any(c["status"] in ("available", "limited") for k, c in caps.items() if k in control):
            return "integrated"
        if any(c["status"] == "setup" for c in caps.values()):
            return "integrable"
        return "discovered"

    async def start(self) -> None:
        for i in self.integrations:
            await i.start()

    async def stop(self) -> None:
        for i in self.integrations:
            await i.stop()


registry = Registry()


def load_builtin() -> None:
    from .agent import AgentIntegration
    from .adb import AdbIntegration
    from .network import NetworkIntegration
    from .mediarender import MediaDiscoveryIntegration

    for integ in (NetworkIntegration(), AgentIntegration(), AdbIntegration(), MediaDiscoveryIntegration()):
        registry.register(integ)
