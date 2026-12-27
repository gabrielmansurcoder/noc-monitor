"""Ping assíncrono sem shell.

O IP já foi validado na carga do config e o comando é executado como lista
de argumentos (create_subprocess_exec), nunca como string de shell.
"""
from __future__ import annotations

import asyncio
import logging
import platform
import re
import subprocess
from typing import Optional

from .models import Host

log = logging.getLogger(__name__)

_LATENCY_RE = re.compile(
    r"(?:tempo|time)\s*([=<])\s*(\d+(?:[.,]\d+)?)\s*ms", re.IGNORECASE
)
_UNREACHABLE_HINTS = (
    "inacessível",
    "inacessivel",
    "unreachable",
    "esgotado o tempo",
    "request timed out",
    "100% de perda",
    "100% packet loss",
    "100% loss",
)


def parse_ping_output(output: str, returncode: Optional[int]) -> Optional[float]:
    """Devolve a latência em ms, ou None se não houve resposta válida.

    Exige o campo TTL na resposta: no Windows, "host de destino inacessível"
    pode voltar com código de saída 0, e só o TTL distingue resposta real.
    "tempo<1ms" vira 0.5 ms, exibido como "<1 ms".
    """
    lowered = output.casefold()
    if any(hint in lowered for hint in _UNREACHABLE_HINTS):
        return None
    match = _LATENCY_RE.search(output)
    if not match or "ttl=" not in lowered.replace(" ", ""):
        return None
    value = float(match.group(2).replace(",", "."))
    if match.group(1) == "<" and value <= 1:
        return 0.5
    return value


def build_ping_command(ip: str, timeout_ms: int, system: Optional[str] = None) -> list[str]:
    system = system or platform.system()
    if system == "Windows":
        return ["ping", "-n", "1", "-w", str(timeout_ms), ip]
    # Linux/macOS: -W é em segundos (Linux) — arredonda para cima, mínimo 1.
    wait_seconds = max(1, -(-timeout_ms // 1000))
    return ["ping", "-c", "1", "-W", str(wait_seconds), ip]


def subprocess_kwargs(system: Optional[str] = None) -> dict:
    """No Windows, impede que cada ping abra uma janela de console.

    Sem CREATE_NO_WINDOW, dezenas de janelas pretas piscam na tela durante
    a varredura — era o "bug" visual herdado da versão anterior.
    """
    if (system or platform.system()) == "Windows":
        kwargs: dict = {
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        }
        if hasattr(subprocess, "STARTUPINFO"):
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            kwargs["startupinfo"] = startup
        return kwargs
    return {}


async def ping_host(host: Host, timeout_ms: int = 1000) -> tuple[bool, Optional[float]]:
    command = build_ping_command(host.ip, timeout_ms)
    proc: Optional[asyncio.subprocess.Process] = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **subprocess_kwargs(),
        )
        # Teto externo: mesmo que o ping trave, a varredura não trava junto.
        stdout, _ = await asyncio.wait_for(
            proc.communicate(), timeout=timeout_ms / 1000 + 2.0
        )
    except asyncio.CancelledError:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    except (asyncio.TimeoutError, OSError) as exc:
        log.warning("Ping falhou para %s (%s): %s", host.name, host.ip, exc)
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
        return False, None

    encoding = "cp850" if platform.system() == "Windows" else "utf-8"
    output = stdout.decode(encoding, errors="replace")
    latency = parse_ping_output(output, proc.returncode)
    return (latency is not None), latency
