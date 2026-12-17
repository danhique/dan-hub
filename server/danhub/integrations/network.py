"""Integração base: o que é possível só pela rede, sem nada instalado no aparelho.

* Presença (online/offline) e informações de identificação.
* Wake-on-LAN para ligar computadores (se habilitado na BIOS/placa de rede).
* Indicações honestas do que falta para cada tipo de aparelho.
"""
from __future__ import annotations

import socket

from .base import Cap, Integration

PC_TYPES = {"computer", "laptop", "nas"}
MOBILE_TYPES = {"phone", "tablet"}
TV_TYPES = {"tv", "tvbox"}


class NetworkIntegration(Integration):
    name = "network"
    label = "Rede (sem agente)"

    def capabilities(self, device: dict, ctx: dict) -> dict[str, Cap]:
        t = device.get("device_type") or "unknown"
        caps: dict[str, Cap] = {
            "monitoring": Cap("limited", "Presença, IP, MAC e serviços detectados pela rede."),
        }
        if device.get("info", {}).get("is_hub"):
            caps["monitoring"] = Cap("available", "Este é o servidor Dan Hub (ver Monitoramento).")
            return caps
        if t in PC_TYPES:
            need = "Instale o agente Dan Hub neste computador."
            caps.update({
                "files": Cap("setup", need), "screen": Cap("setup", need), "volume": Cap("setup", need),
                "media": Cap("setup", need), "commands": Cap("setup", need),
                "remote_input": Cap("pending", "Planejado para a fase 2 (WebRTC + consentimento separado)."),
                "power": Cap("limited", "Ligar via Wake-on-LAN, se habilitado na placa de rede.") if device.get("mac")
                else Cap("setup", need),
            })
        elif t in MOBILE_TYPES:
            caps.update({
                "files": Cap("setup", "Abra o Dan Hub no navegador do aparelho para enviar e baixar arquivos."),
                "screen": Cap("pending", "Requer o app Android complementar (MediaProjection) — fase 2."),
                "battery": Cap("pending", "Requer o app Android complementar ou ADB sem fio."),
                "notifications": Cap("pending", "Requer o app Android complementar com permissão de notificações."),
                "media": Cap("pending", "Requer o app Android complementar."),
            })
        elif t in TV_TYPES:
            caps.update({
                "navigation": Cap("pending", "Requer ADB autorizado ou protocolo do fabricante."),
                "volume": Cap("pending", "Requer ADB autorizado ou protocolo do fabricante."),
                "power": Cap("pending", "Requer ADB autorizado, HDMI-CEC ou protocolo do fabricante."),
            })
        return caps


def send_wol(mac: str, broadcast: str = "255.255.255.255") -> None:
    payload = bytes.fromhex("FF" * 6 + mac.replace(":", "") * 16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for port in (9, 7):
            s.sendto(payload, (broadcast, port))
