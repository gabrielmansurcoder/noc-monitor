"""Coordenador de varredura: paralelo, cancelável e sem concorrência dupla."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Awaitable, Callable, Optional, Sequence

from .models import Host
from .ping import ping_host

log = logging.getLogger(__name__)

PingFunc = Callable[[Host, int], Awaitable[tuple[bool, Optional[float]]]]
ProgressFunc = Callable[[Host, int, int], None]


class ScanAlreadyRunning(Exception):
    pass


@dataclass
class ScanResult:
    scope: str
    total: int
    completed: int
    cancelled: bool
    started_at: datetime
    finished_at: Optional[datetime] = None

    @property
    def is_complete(self) -> bool:
        return not self.cancelled and self.completed >= self.total

    @property
    def duration_seconds(self) -> float:
        if not self.finished_at:
            return 0.0
        return max(0.0, (self.finished_at - self.started_at).total_seconds())


class ScanCoordinator:
    """Uma varredura por vez, com até ``concurrency`` pings simultâneos."""

    def __init__(
        self,
        *,
        concurrency: int = 40,
        timeout_ms: int = 1000,
        ping_func: PingFunc = ping_host,
    ) -> None:
        self.concurrency = max(1, min(128, int(concurrency)))
        self.timeout_ms = max(200, int(timeout_ms))
        self._ping = ping_func
        self._scanning = False
        self._tasks: list[asyncio.Task] = []

    @property
    def is_scanning(self) -> bool:
        return self._scanning

    def cancel(self) -> None:
        """Cancela os pings em andamento de verdade, não só uma flag."""
        for task in self._tasks:
            task.cancel()

    async def scan(
        self,
        hosts: Sequence[Host],
        scope: str,
        progress: Optional[ProgressFunc] = None,
    ) -> ScanResult:
        if self._scanning:
            raise ScanAlreadyRunning("Já existe uma varredura em andamento.")
        self._scanning = True
        result = ScanResult(
            scope=scope,
            total=len(hosts),
            completed=0,
            cancelled=False,
            started_at=datetime.now(),
        )
        semaphore = asyncio.Semaphore(self.concurrency)

        async def worker(host: Host) -> None:
            async with semaphore:
                success, latency = await self._ping(host, self.timeout_ms)
                host.register_result(success, latency)
                result.completed += 1
                if progress is not None:
                    try:
                        progress(host, result.completed, result.total)
                    except Exception:  # callback de UI não derruba a varredura
                        log.exception("Erro no callback de progresso")

        self._tasks = [asyncio.create_task(worker(host)) for host in hosts]
        try:
            await asyncio.gather(*self._tasks)
        except asyncio.CancelledError:
            result.cancelled = True
            self.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
        finally:
            result.finished_at = datetime.now()
            self._tasks = []
            self._scanning = False
        log.info(
            "Varredura %s: %d/%d concluídos, cancelada=%s, %.1fs",
            scope,
            result.completed,
            result.total,
            result.cancelled,
            result.duration_seconds,
        )
        return result
