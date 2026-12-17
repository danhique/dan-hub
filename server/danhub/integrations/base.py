"""Contrato das integrações e modelo de capacidades.

Cada integração (agente Dan Hub, ADB, Cast/DLNA, ...) declara, para um
dispositivo, quais capacidades oferece e em que nível. O registro combina as
respostas e fica com o melhor nível de cada capacidade. Uma nova integração é
um arquivo novo nesta pasta, registrado em ``integrations/__init__.py``.
"""
from __future__ import annotations

from dataclasses import dataclass

# Ordem do melhor para o pior
STATUS_ORDER = ["available", "limited", "setup", "pending", "unavailable"]
STATUS_LABELS = {
    "available": "Disponível",
    "limited": "Limitado",
    "setup": "Requer configuração",
    "pending": "Pendente no Dan Hub",
    "unavailable": "Indisponível",
}

CAPABILITIES = {
    "monitoring": "Monitoramento",
    "files": "Transferência de arquivos",
    "screen": "Compartilhamento de tela",
    "remote_input": "Controle de mouse/teclado",
    "volume": "Controle de volume",
    "media": "Controle de mídia",
    "navigation": "Navegação (controle remoto)",
    "power": "Ligar / desligar / reiniciar",
    "commands": "Comandos autorizados",
    "cast": "Transmitir mídia",
    "notifications": "Notificações",
    "battery": "Bateria",
}


@dataclass
class Cap:
    status: str
    note: str = ""
    via: str = ""

    def as_dict(self) -> dict:
        return {"status": self.status, "label": STATUS_LABELS[self.status], "note": self.note, "via": self.via}


class Integration:
    name = "base"
    label = "Base"

    def context(self, device: dict) -> dict:
        """Estado extra que a integração quer expor (ex.: agente conectado)."""
        return {}

    def capabilities(self, device: dict, ctx: dict) -> dict[str, Cap]:
        return {}

    async def start(self) -> None:  # tarefas de fundo, se houver
        pass

    async def stop(self) -> None:
        pass
