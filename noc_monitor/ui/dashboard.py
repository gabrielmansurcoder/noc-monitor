"""Dashboard: KPIs, saúde por categoria, busca navegável e incidentes."""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    Host,
    HostStatus,
    format_datetime,
    format_duration_since,
    format_latency,
    summarize,
)
from ..scanner import ScanResult
from .common import host_id_at, make_host_menu, make_table, set_cell, status_text
from .theme import DARK
from .widgets import AvailabilityChart

_SEVERITY = {HostStatus.OFFLINE: 0}


def _metric_card(title: str) -> tuple[QWidget, QLabel]:
    card = QWidget()
    card.setObjectName("MetricCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 12, 16, 12)
    label_title = QLabel(title)
    label_title.setObjectName("Muted")
    label_title.setAlignment(Qt.AlignCenter)
    value = QLabel("—")
    value.setFont(QFont("Segoe UI", 15, QFont.Bold))
    value.setAlignment(Qt.AlignCenter)
    value.setWordWrap(True)
    layout.addWidget(label_title)
    layout.addStretch()
    layout.addWidget(value)
    layout.addStretch()
    return card, value


class DashboardPage(QWidget):
    scan_requested = Signal()
    export_requested = Signal()
    open_reports_requested = Signal()
    warnings_requested = Signal()
    navigate_host = Signal(object)  # Host
    navigate_category = Signal(str)  # nome da categoria

    def __init__(
        self,
        hosts: list[Host],
        *,
        notify: Callable[[str], None],
        category_weights: Optional[dict[str, float]] = None,
        warnings: Sequence[str] = (),
    ) -> None:
        super().__init__()
        self.hosts = hosts
        self._hosts_by_id = {host.host_id: host for host in hosts}
        self._notify = notify
        self._weights = category_weights or {}
        self._tokens = DARK
        self._build_ui(warnings)
        self.refresh()

    def _build_ui(self, warnings: Sequence[str]) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel("Dashboard de Conectividade")
        title.setFont(QFont("Segoe UI", 21, QFont.Bold))
        header.addWidget(title)
        header.addStretch()
        self.btn_reports = QPushButton("Pasta de relatórios")
        self.btn_reports.setObjectName("BtnSecondary")
        self.btn_reports.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_reports.clicked.connect(self.open_reports_requested.emit)
        self.btn_scan = QPushButton("Varredura completa")
        self.btn_scan.setObjectName("BtnGlobalScan")
        self.btn_scan.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_scan.clicked.connect(self.scan_requested.emit)
        self.btn_pdf = QPushButton("Gerar PDF")
        self.btn_pdf.setObjectName("BtnPDF")
        self.btn_pdf.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_pdf.setToolTip("Gera o relatório com o estado atual da tela")
        self.btn_pdf.clicked.connect(self.export_requested.emit)
        header.addWidget(self.btn_reports)
        header.addWidget(self.btn_scan)
        header.addWidget(self.btn_pdf)
        layout.addLayout(header)

        self.lbl_scan_info = QLabel("Nenhuma varredura nesta sessão ainda.")
        self.lbl_scan_info.setObjectName("Muted")
        layout.addWidget(self.lbl_scan_info)

        if warnings:
            banner = QWidget()
            banner.setObjectName("WarningBanner")
            banner_layout = QHBoxLayout(banner)
            banner_layout.setContentsMargins(14, 8, 14, 8)
            text = QLabel(
                f"⚠ {len(warnings)} aviso(s) de configuração no config.json "
                "(duplicidades/suspeitas). O monitoramento funciona, mas confira."
            )
            text.setObjectName("WarningText")
            text.setWordWrap(True)
            btn = QPushButton("Ver avisos")
            btn.setFixedWidth(140)
            btn.setObjectName("BtnSecondary")
            btn.setCursor(QCursor(Qt.PointingHandCursor))
            btn.clicked.connect(self.warnings_requested.emit)
            banner_layout.addWidget(text, 1)
            banner_layout.addWidget(btn)
            layout.addWidget(banner)

        self.search_bar = QLineEdit()
        self.search_bar.setPlaceholderText("Pesquisar dispositivo ou IP...")
        self.search_bar.setClearButtonEnabled(True)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)  # debounce
        self._search_timer.timeout.connect(self._run_search)
        self.search_bar.textChanged.connect(lambda _t: self._search_timer.start())
        layout.addWidget(self.search_bar)

        self.search_table = make_table(
            ["Dispositivo", "Endereço IP", "Categoria", "Status"]
        )
        self.search_table.setMaximumHeight(190)
        self.search_table.hide()
        self.search_table.customContextMenuRequested.connect(
            lambda pos: self._table_menu(self.search_table, pos)
        )
        self.search_table.cellDoubleClicked.connect(
            lambda row, _col: self._navigate_from(self.search_table, row)
        )
        layout.addWidget(self.search_table)

        metrics = QHBoxLayout()
        metrics.setSpacing(16)

        availability_card = QWidget()
        availability_card.setObjectName("MetricCard")
        availability_layout = QHBoxLayout(availability_card)
        self.chart = AvailabilityChart()
        availability_text = QVBoxLayout()
        self.lbl_availability = QLabel("Disponibilidade\n—")
        self.lbl_availability.setFont(QFont("Segoe UI", 14, QFont.Bold))
        self.lbl_availability.setAlignment(Qt.AlignCenter)
        self.lbl_availability_detail = QLabel("Aguardando primeira verificação")
        self.lbl_availability_detail.setObjectName("Muted")
        self.lbl_availability_detail.setAlignment(Qt.AlignCenter)
        self.lbl_availability_detail.setWordWrap(True)
        availability_text.addWidget(self.lbl_availability)
        availability_text.addWidget(self.lbl_availability_detail)
        availability_layout.addWidget(self.chart)
        availability_layout.addLayout(availability_text)
        metrics.addWidget(availability_card, 2)

        counts_card, self.lbl_counts = _metric_card(
            "Online / Offline / Não verificados"
        )
        metrics.addWidget(counts_card, 2)
        latency_card, self.lbl_latency = _metric_card(
            "Tempo de resposta médio / maior tempo"
        )
        metrics.addWidget(latency_card, 2)
        layout.addLayout(metrics)

        category_card = QWidget()
        category_card.setObjectName("MetricCard")
        category_layout = QVBoxLayout(category_card)
        category_layout.setContentsMargins(14, 10, 14, 10)
        category_title = QLabel(
            "Saúde por categoria — pior primeiro. Clique duplo numa linha "
            "para abrir a categoria."
        )
        category_title.setObjectName("Muted")
        category_title.setWordWrap(True)
        self.category_table = make_table(
            ["Categoria", "Ativos", "Online", "Offline",
             "Não verificados", "Disponibilidade"]
        )
        self.category_table.setMaximumHeight(238)
        self.category_table.verticalHeader().setDefaultSectionSize(24)
        self.category_table.cellDoubleClicked.connect(
            self._navigate_category_row
        )
        category_layout.addWidget(category_title)
        category_layout.addWidget(self.category_table)
        layout.addWidget(category_card)

        self.lbl_incidents_title = QLabel("Offline")
        self.lbl_incidents_title.setFont(QFont("Segoe UI", 14, QFont.Bold))
        layout.addWidget(self.lbl_incidents_title)

        self.incident_table = make_table(
            ["Status", "Dispositivo", "Endereço IP", "Categoria",
             "Verificado em"]
        )
        self.incident_table.customContextMenuRequested.connect(
            lambda pos: self._table_menu(self.incident_table, pos)
        )
        self.incident_table.cellDoubleClicked.connect(
            lambda row, _col: self._navigate_from(self.incident_table, row)
        )
        layout.addWidget(self.incident_table, 1)

    # -- dados ------------------------------------------------------------
    def set_tokens(self, tokens: dict[str, str]) -> None:
        self._tokens = tokens
        self.refresh()

    def refresh(
        self,
        *,
        last_result: Optional[ScanResult] = None,
        next_schedule: str = "",
    ) -> None:
        metrics = summarize(self.hosts, self._weights)
        self.chart.set_data(
            metrics.online, metrics.offline,
            metrics.unknown, self._tokens,
        )
        if metrics.availability_pct is None:
            self.lbl_availability.setText("Disponibilidade\n—")
            self.lbl_availability_detail.setText(
                "Aguardando primeira verificação"
            )
        else:
            self.lbl_availability.setText(
                f"Disponibilidade\n{metrics.availability_pct:.1f}%"
            )
            detail = (
                f"{metrics.online} online de {metrics.checked} verificados "
                f"({metrics.total} cadastrados)"
            )
            if self._weights and metrics.weighted_availability_pct is not None:
                detail += (
                    f"\nPonderada por categoria: "
                    f"{metrics.weighted_availability_pct:.1f}%"
                )
            self.lbl_availability_detail.setText(detail)
        self.lbl_counts.setText(
            f"{metrics.online} / {metrics.offline} / {metrics.unknown}"
        )
        self.lbl_latency.setText(
            f"{format_latency(metrics.latency_avg_ms)} / "
            f"{format_latency(metrics.latency_max_ms)}"
        )

        if last_result is not None:
            state = "completa" if last_result.is_complete else "PARCIAL/cancelada"
            info = (
                f"Última varredura ({last_result.scope}, {state}): "
                f"{last_result.completed}/{last_result.total} em "
                f"{last_result.duration_seconds:.0f}s, "
                f"terminou às {format_datetime(last_result.finished_at)}."
            )
            if next_schedule:
                info += f"  Próximo relatório automático: {next_schedule}."
            self.lbl_scan_info.setText(info)
        elif next_schedule:
            self.lbl_scan_info.setText(
                f"Nenhuma varredura nesta sessão ainda. "
                f"Próximo relatório automático: {next_schedule}."
            )

        self._refresh_categories()
        self._refresh_incidents()
        if self.search_bar.text().strip():
            self._run_search()

    def _refresh_incidents(self) -> None:
        incidents = sorted(
            [h for h in self.hosts if h.status in _SEVERITY],
            key=lambda h: (_SEVERITY[h.status], h.category.casefold(),
                           h.name.casefold()),
        )
        if not incidents:
            checked = any(host.is_checked for host in self.hosts)
            self.lbl_incidents_title.setText(
                "Offline — nenhum no momento" if checked
                else "Offline — aguardando primeira verificação"
            )
        else:
            self.lbl_incidents_title.setText(
                f"Offline ({len(incidents)}) — clique duplo para ir ao dispositivo"
            )
        table = self.incident_table
        table.setSortingEnabled(False)
        table.setRowCount(len(incidents))
        for row, host in enumerate(incidents):
            set_cell(table, row, 0, status_text(host), host.status.value,
                     host.host_id)
            set_cell(table, row, 1, host.name, host.name.casefold())
            set_cell(table, row, 2, host.ip, host.ip)
            set_cell(table, row, 3, host.category, host.category.casefold())
            set_cell(table, row, 4, format_datetime(host.last_checked),
                     host.last_checked.timestamp() if host.last_checked else 0)
        table.setSortingEnabled(True)

    def _refresh_categories(self) -> None:
        """Resumo imediato por categoria, útil desde a primeira varredura."""
        groups: dict[str, list[Host]] = {}
        for host in self.hosts:
            groups.setdefault(host.category, []).append(host)
        rows = []
        for category, group in groups.items():
            metrics = summarize(group, self._weights)
            rows.append((category, metrics))
        # Pior primeiro: mais offline, depois nome.
        rows.sort(
            key=lambda item: (
                -item[1].offline,
                item[0].casefold(),
            )
        )
        table = self.category_table
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for row, (category, metrics) in enumerate(rows):
            availability = (
                "—" if metrics.availability_pct is None
                else f"{metrics.availability_pct:.1f}%"
            )
            set_cell(table, row, 0, category, category.casefold())
            set_cell(table, row, 1, str(metrics.total), metrics.total)
            set_cell(table, row, 2, str(metrics.online), metrics.online)
            set_cell(table, row, 3, str(metrics.offline), metrics.offline)
            set_cell(table, row, 4, str(metrics.unknown), metrics.unknown)
            set_cell(
                table, row, 5, availability,
                metrics.availability_pct
                if metrics.availability_pct is not None else -1,
            )
        table.setSortingEnabled(True)

    def _navigate_category_row(self, row: int, _column: int) -> None:
        item = self.category_table.item(row, 0)
        if item is not None:
            self.navigate_category.emit(item.text())

    # -- busca e menus ------------------------------------------------------
    def _run_search(self) -> None:
        text = self.search_bar.text().strip().casefold()
        if not text:
            self.search_table.hide()
            return
        results = [
            host for host in self.hosts
            if text in host.name.casefold() or text in host.ip
        ]
        table = self.search_table
        table.setSortingEnabled(False)
        table.setRowCount(len(results))
        for row, host in enumerate(results):
            set_cell(table, row, 0, host.name, host.name.casefold(), host.host_id)
            set_cell(table, row, 1, host.ip, host.ip)
            set_cell(table, row, 2, host.category, host.category.casefold())
            set_cell(table, row, 3, status_text(host), host.status.value)
        table.setSortingEnabled(True)
        table.setVisible(bool(results))

    def _host_from(self, table, row: int) -> Optional[Host]:
        host_id = host_id_at(table, row)
        return self._hosts_by_id.get(host_id) if host_id else None

    def _navigate_from(self, table, row: int) -> None:
        host = self._host_from(table, row)
        if host is not None:
            self.navigate_host.emit(host)

    def _table_menu(self, table, pos) -> None:
        item = table.itemAt(pos)
        if item is None:
            return
        host = self._host_from(table, item.row())
        if host is None:
            return
        menu = make_host_menu(
            table, host, self._notify,
            on_navigate=lambda h: self.navigate_host.emit(h),
        )
        menu.exec(table.viewport().mapToGlobal(pos))

    def set_scanning(self, scanning: bool) -> None:
        self.btn_scan.setEnabled(not scanning)
        # PDF durante a varredura sairia com retrato inconsistente.
        self.btn_pdf.setEnabled(not scanning)
        self.btn_pdf.setToolTip(
            "Aguarde a varredura terminar para gerar o PDF"
            if scanning else "Gera o relatório com o estado atual da tela"
        )
