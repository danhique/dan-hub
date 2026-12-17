"""Verificação de presença (ICMP + TCP) e sondagem de portas conhecidas."""
from __future__ import annotations

import asyncio
import errno
import socket

from .netinfo import IS_WINDOWS

_CREATE_NO_WINDOW = 0x08000000


async def icmp_ping(ip: str, timeout: float = 1.0) -> bool:
    """Ping usando o utilitário do sistema (não exige privilégios de administrador)."""
    if IS_WINDOWS:
        args = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), ip]
        kwargs = {"creationflags": _CREATE_NO_WINDOW}
    else:
        args = ["ping", "-c", "1", "-W", str(max(1, int(timeout))), ip]
        kwargs = {}
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, **kwargs)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout + 2)
    except (asyncio.TimeoutError, FileNotFoundError, PermissionError):
        return False
    if proc.returncode != 0:
        return False
    # No Windows, "Destination host unreachable" retorna 0; exige TTL= na resposta
    return (b"TTL=" in out.upper()) if IS_WINDOWS else True


async def tcp_probe(ip: str, port: int, timeout: float = 0.6) -> str:
    """'open', 'closed' (RST = host vivo, porta fechada) ou 'filtered'."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return "open"
    except ConnectionRefusedError:
        return "closed"
    except OSError as exc:
        if exc.errno in (errno.ECONNREFUSED, 10061):
            return "closed"
        return "filtered"
    except asyncio.TimeoutError:
        return "filtered"


ALIVE_PORTS = (80, 443, 445, 22, 8008, 62078, 5555)


async def is_alive(ip: str) -> str | None:
    """ICMP primeiro; se bloqueado (Windows bloqueia ping por padrão), tenta TCP:
    uma conexão recusada (RST) também indica um host. Retorna o método que
    confirmou a presença ('icmp', 'tcp-open', 'tcp-rst') ou None. O chamador
    valida respostas TCP com a tabela ARP, porque alguns roteadores/firewalls
    respondem RST em nome de endereços inexistentes."""
    if await icmp_ping(ip):
        return "icmp"
    results = await asyncio.gather(*(tcp_probe(ip, p, 0.4) for p in ALIVE_PORTS))
    if "open" in results:
        return "tcp-open"
    if "closed" in results:
        return "tcp-rst"
    return None


async def open_ports(ip: str, ports: list[int]) -> list[int]:
    results = await asyncio.gather(*(tcp_probe(ip, p) for p in ports))
    return sorted(p for p, r in zip(ports, results) if r == "open")


async def reverse_dns(ip: str, timeout: float = 1.5) -> str | None:
    loop = asyncio.get_running_loop()
    try:
        name, _, _ = await asyncio.wait_for(loop.run_in_executor(None, socket.gethostbyaddr, ip), timeout)
    except Exception:
        return None
    if not name or name == ip:
        return None
    return name.rstrip(".")
