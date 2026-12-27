"""Modelos de domínio do NOC Monitor.

Este módulo não depende de Qt. A regra de estado fica em um único lugar para
card, tabela, dashboard e PDF nunca divergirem.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Iterable, Mapping, Optional


class HostStatus(str, Enum):
    # Regra simples, a pedido do operador: respondeu ao ping = Online,
    # não respondeu = Offline. "Não verificado" é só o estado antes da
    # primeira verificação, para não afirmar offline sem ter testado.
    UNKNOWN = "unknown"      # ainda não verificado
    ONLINE = "online"        # último ping respondeu
    OFFLINE = "offline"      # último ping não respondeu

    @property
    def label(self) -> str:
        return {
            HostStatus.UNKNOWN: "Não verificado",
            HostStatus.ONLINE: "Online",
            HostStatus.OFFLINE: "Offline",
        }[self]


@dataclass
class Host:
    host_id: int
    name: str
    ip: str
    category: str  # nome limpo, sem "(N Ativos)"
    status: HostStatus = HostStatus.UNKNOWN
    latency_ms: Optional[float] = None
    consecutive_fails: int = 0
    drops_today: int = 0
    drops_date: Optional[date] = None
    last_checked: Optional[datetime] = None
    last_success: Optional[datetime] = None
    offline_since: Optional[datetime] = None

    @property
    def key(self) -> str:
        """Chave estável para histórico, sem depender só do IP (pode repetir)."""
        return f"{self.category}\x1f{self.name}\x1f{self.ip}"

    @property
    def is_checked(self) -> bool:
        return self.status is not HostStatus.UNKNOWN

    @property
    def is_online(self) -> bool:
        return self.status is HostStatus.ONLINE

    def _roll_drops_day(self, today: date) -> None:
        if self.drops_date != today:
            self.drops_date = today
            self.drops_today = 0

    def register_result(
        self,
        success: bool,
        latency_ms: Optional[float] = None,
        *,
        now: Optional[datetime] = None,
    ) -> HostStatus:
        """Registra um ping e devolve o novo estado.

        Respondeu = Online. Não respondeu = Offline, direto, sem estado
        intermediário. Latência 0/<1 ms não significa falha: quem decide
        é ``success``.
        """
        now = now or datetime.now()
        self._roll_drops_day(now.date())
        self.last_checked = now

        if success:
            self.consecutive_fails = 0
            self.latency_ms = latency_ms
            self.last_success = now
            self.offline_since = None
            self.status = HostStatus.ONLINE
        else:
            self.consecutive_fails += 1
            self.latency_ms = None
            if self.status is not HostStatus.OFFLINE:
                self.drops_today += 1
                self.offline_since = now
            self.status = HostStatus.OFFLINE
        return self.status


@dataclass
class Category:
    name: str
    hosts: list[Host] = field(default_factory=list)

    def count(self, status: HostStatus) -> int:
        return sum(1 for host in self.hosts if host.status is status)

    @property
    def total(self) -> int:
        return len(self.hosts)


@dataclass(frozen=True)
class Metrics:
    total: int
    checked: int
    online: int
    offline: int
    unknown: int
    availability_pct: Optional[float]  # None enquanto nada foi verificado
    weighted_availability_pct: Optional[float]
    latency_avg_ms: Optional[float]   # tempo de resposta médio
    latency_max_ms: Optional[float]   # maior tempo de resposta


def summarize(
    hosts: Iterable[Host],
    category_weights: Optional[Mapping[str, float]] = None,
) -> Metrics:
    hosts = list(hosts)
    counts = {status: 0 for status in HostStatus}
    for host in hosts:
        counts[host.status] += 1
    checked = len(hosts) - counts[HostStatus.UNKNOWN]

    availability = None
    weighted = None
    if checked:
        availability = counts[HostStatus.ONLINE] / checked * 100
        weights = category_weights or {}
        checked_weight = 0.0
        online_weight = 0.0
        for host in hosts:
            if not host.is_checked:
                continue
            weight = float(weights.get(host.category, 1.0) or 1.0)
            checked_weight += weight
            if host.is_online:
                online_weight += weight
        if checked_weight:
            weighted = online_weight / checked_weight * 100

    latencies = [
        float(host.latency_ms)
        for host in hosts
        if host.is_online and host.latency_ms is not None
    ]
    return Metrics(
        total=len(hosts),
        checked=checked,
        online=counts[HostStatus.ONLINE],
        offline=counts[HostStatus.OFFLINE],
        unknown=counts[HostStatus.UNKNOWN],
        availability_pct=availability,
        weighted_availability_pct=weighted,
        latency_avg_ms=statistics.fmean(latencies) if latencies else None,
        latency_max_ms=max(latencies) if latencies else None,
    )


def format_latency(latency_ms: Optional[float]) -> str:
    if latency_ms is None:
        return "—"
    if latency_ms < 1:
        return "<1 ms"
    return f"{latency_ms:.0f} ms"


def format_datetime(value: Optional[datetime]) -> str:
    return value.strftime("%d/%m/%Y %H:%M:%S") if value else "—"


def format_duration_since(
    start: Optional[datetime], now: Optional[datetime] = None
) -> str:
    if not start:
        return "—"
    seconds = max(0, int(((now or datetime.now()) - start).total_seconds()))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}min"
    if minutes:
        return f"{minutes}min {seconds}s"
    return f"{seconds}s"
