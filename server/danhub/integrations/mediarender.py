"""Reconhece protocolos de mídia anunciados (Google Cast, DLNA, AirPlay, Android TV
Remote) e mostra o que eles possibilitam. A transmissão em si ainda está
pendente: a fase 2 prevê Google Cast (pychromecast) e DLNA (SetAVTransportURI)."""
from __future__ import annotations

from .base import Cap, Integration


class MediaDiscoveryIntegration(Integration):
    name = "media-discovery"
    label = "Protocolos de mídia"

    def capabilities(self, device: dict, ctx: dict) -> dict[str, Cap]:
        services = set(device.get("services") or [])
        st = " ".join((device.get("info", {}).get("ssdp") or {}).get("ssdp_st", [])).lower()
        found = []
        if "_googlecast._tcp" in services:
            found.append("Google Cast")
        if "mediarenderer" in st or "avtransport" in st:
            found.append("DLNA/UPnP")
        if "_airplay._tcp" in services:
            found.append("AirPlay")
        if "dial" in services:
            found.append("DIAL")
        caps: dict[str, Cap] = {}
        if found:
            caps["cast"] = Cap("pending", f"Detectado: {', '.join(found)}. Transmissão prevista para a fase 2.")
        if "_androidtvremote2._tcp" in services:
            note = "Android TV Remote v2 detectado (pareamento por código na TV) — fase 2."
            caps["navigation"] = Cap("pending", note)
            caps["volume"] = Cap("pending", note)
        return caps
